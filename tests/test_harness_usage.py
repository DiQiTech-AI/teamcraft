"""Lane A1 acceptance: codex session-ledger usage collector.

Pins the contract in :mod:`teamcraft.harness_usage` against fixtures shaped
exactly like real codex rollout ledgers (``session_meta`` / ``turn_context`` /
``token_usage_record`` / ``event_msg(token_count)`` / ``compacted`` entries):

* per-response usage sums, subset normalization (cached ⊆ input,
  reasoning ⊆ output) and ``total = input + output``;
* ``thread_token_usage`` and ``token_count`` events are CROSS-CHECK
  references only (including the fork anomaly — noted, never merged);
* the first ``session_meta`` is the file's own session identity;
* ``usage.session_binding`` events with idempotency key
  ``(attempt_id, consumed ledger digest)``;
* Lane B P2 parameterization: ``harness`` is carried onto binding payloads
  and record projections (codex/opencode/claude allowed, anything else
  rejected), ``read_session_ledger`` routes per harness (codex through the
  SAME parser; OpenCode ``None`` with ZERO file reads), and binding
  validates the Attempt -> Task -> Project chain (omitted task_id binds the
  Attempt's REAL Task; legacy NULL-task envelopes replay);
* ``split_strict_advisory`` demotes ``ADVISORY_USAGE_SOURCES`` (worker
  self-reports) out of strict totals;
* malformed / missing-field / absent ledgers degrade to ``unavailable``
  (NULL, never zero); bounded reads fail closed; the collector is read-only
  and never opens credential files.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teamcraft import commands, domain, events, harness_usage, storage, usage
from teamcraft.errors import ConflictError, NotFoundError, ValidationError

SESSION_ID = "01a1a5af-37f7-7dd3-943e-e1957340ad82"
PARENT_ID = "01a1a471-124d-7b73-8796-2b9c15e336f6"
GRANDPARENT_ID = "01a1a116-a47b-7893-bf62-0f69061c2432"
TS_META = "2026-11-04T08:31:26.282Z"
TS_TURN = "2026-11-04T08:31:26.900Z"
TS_R1 = "2026-11-04T08:31:37.544Z"
TS_R2 = "2026-11-04T08:32:01.100Z"
TS_R3 = "2026-11-04T08:32:44.000Z"
TS_COUNT = "2026-11-04T08:32:44.500Z"
TS_LAST = "2026-11-04T08:33:00.000Z"
TS_LAST_ISO = "2026-11-04T08:33:00+00:00"
EXPLICIT_TS = "2026-12-01T00:00:00+00:00"

# The standard fixture's cumulative thread usage after each response; the
# final one is the ledger's own cross-check reference for the whole session.
THREAD_R1 = {"input_tokens": 1000, "cached_input_tokens": 400,
             "cache_write_input_tokens": 50, "output_tokens": 250,
             "reasoning_output_tokens": 100, "total_tokens": 1250}
THREAD_R2 = {"input_tokens": 3000, "cached_input_tokens": 1900,
             "cache_write_input_tokens": 150, "output_tokens": 750,
             "reasoning_output_tokens": 300, "total_tokens": 3750}
THREAD_R3 = {"input_tokens": 3500, "cached_input_tokens": 1900,
             "cache_write_input_tokens": 150, "output_tokens": 850,
             "reasoning_output_tokens": 300, "total_tokens": 4350}


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


# -- fixture builders (real rollout entry shapes) ---------------------------

def _session_meta(*, session_id=SESSION_ID, forked_from=None,
                  provider="openai", ts=TS_META):
    payload = {
        "creator_user_id": "user-test",
        "session_id": session_id,
        "id": session_id,
        "timestamp": ts,
        "cwd": "/repo",
        "runtime_workspace_roots": ["/repo"],
        "originator": "codex-tui",
        "cli_version": "0.166.0",
        "model_provider": provider,
        # A large field the collector must simply ignore.
        "base_instructions": {"text": "You are Codex. " * 20},
    }
    if forked_from is not None:
        payload["forked_from_id"] = forked_from
        payload["thread_source"] = "subagent"
    return {"timestamp": ts, "ordinal": 0, "type": "session_meta",
            "payload": payload}


def _lineage_meta():
    """A LATER session_meta: the parent thread of a fork (lineage, not self)."""

    return {"timestamp": TS_META, "ordinal": 1, "type": "session_meta",
            "payload": {"id": PARENT_ID, "session_id": PARENT_ID,
                        "forked_from_id": GRANDPARENT_ID,
                        "thread_source": "user", "model_provider": "openai"}}


def _turn_context(model="gpt-6-luna", ts=TS_TURN):
    return {"timestamp": ts, "type": "turn_context",
            "payload": {"model": model, "cwd": "/repo",
                        "approval_policy": "never"}}


def _message_entry(ts):
    return {"timestamp": ts, "type": "response_item",
            "payload": {"type": "message", "role": "user",
                        "content": [{"type": "input_text",
                                     "text": "do the thing"}]}}


def _usage_record(input_tokens, cached, cache_write, output, reasoning, *,
                  thread=None, ts, turn, response, declare_total=True):
    usage_obj = {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": cache_write,
        "output_tokens": output,
        "reasoning_output_tokens": reasoning,
    }
    if declare_total:
        usage_obj["total_tokens"] = input_tokens + output
    payload = {
        "thread_id": SESSION_ID,
        "turn_id": turn,
        "session_id": PARENT_ID,
        "root_turn_id": turn,
        "response_id": response,
        "usage": usage_obj,
    }
    if thread is not None:
        payload["thread_token_usage"] = thread
    return {"timestamp": ts, "type": "token_usage_record", "payload": payload}


def _token_count_event(total_usage, ts=TS_COUNT):
    return {"timestamp": ts, "type": "event_msg",
            "payload": {"type": "token_count",
                        "info": {"total_token_usage": total_usage,
                                 "last_token_usage": total_usage,
                                 "model_context_window": 258400},
                        "rate_limits": {"limit_id": "codex",
                                        "plan_type": "plus"}}}


def _compacted_entry(replayed_payload, ts):
    return {"timestamp": ts, "type": "compacted",
            "payload": {"message": "context compacted",
                        "latest_token_usage_record": replayed_payload}}


def _standard_lines(*, forked_from=None, thread_mismatch=False,
                    token_count_total=None, r3_declares_total=True):
    """The canonical fixture: one realistic rollout with three responses.

    Sums: input 3500, output 850, total 4350 (= input+output), cached 1900,
    cache-write 150, reasoning 300.  Carries a token_count event, a compacted
    replay entry, and ignorable response_item lines.
    """

    thread_r3 = THREAD_R3
    if thread_mismatch:
        # The observed fork anomaly: the ledger's thread reference names
        # different facts than the per-response sum.
        thread_r3 = dict(THREAD_R3, input_tokens=999999,
                         total_tokens=1000849)
    count_total = (token_count_total if token_count_total is not None
                   else thread_r3)
    r3 = _usage_record(500, 0, 0, 100, 0, ts=TS_R3, turn="turn-3",
                       response="resp-3", thread=thread_r3,
                       declare_total=r3_declares_total)
    return [
        _session_meta(forked_from=forked_from),
        _turn_context(),
        _message_entry(TS_R1),
        _usage_record(1000, 400, 50, 250, 100, ts=TS_R1, turn="turn-1",
                      response="resp-1", thread=THREAD_R1),
        _usage_record(2000, 1500, 100, 500, 200, ts=TS_R2, turn="turn-2",
                      response="resp-2", thread=THREAD_R2),
        _token_count_event(count_total),
        r3,
        # A compaction replaying the last usage record: must never be
        # double-counted.
        _compacted_entry(dict(r3["payload"]), TS_LAST),
        _message_entry(TS_LAST),
    ]


class RolloutFixtureMixin:
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-harness-usage-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def _write(self, name: str, lines) -> Path:
        path = self.root / name
        text = "".join(json.dumps(line, ensure_ascii=False) + "\n"
                       for line in lines)
        path.write_text(text, encoding="utf-8")
        return path

    def _write_raw(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path


# -- parsing -----------------------------------------------------------------

class ParseCodexRolloutTests(RolloutFixtureMixin, unittest.TestCase):
    def test_realistic_rollout_projects_exact_tokens(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertTrue(parsed.available)
        self.assertIsNone(parsed.reason)
        # Per-response sums (1000+2000+500 / 250+500+100 / totals 4350).
        self.assertEqual(
            (parsed.input_tokens, parsed.output_tokens, parsed.total_tokens),
            (3500, 850, 4350))
        self.assertEqual(
            (parsed.cached_input_tokens, parsed.cache_write_input_tokens,
             parsed.reasoning_output_tokens), (1900, 150, 300))
        self.assertEqual(parsed.response_count, 3)
        # First session_meta is the file's own identity.
        self.assertEqual(parsed.session_id, SESSION_ID)
        self.assertEqual(parsed.model, "gpt-6-luna")
        self.assertEqual(parsed.provider, "openai")
        self.assertIsNone(parsed.forked_from_id)
        # Bounded consumption identity: sha256 of the exact bytes read.
        self.assertEqual(parsed.bytes_consumed, path.stat().st_size)
        self.assertEqual(parsed.ledger_digest,
                         hashlib.sha256(path.read_bytes()).hexdigest())
        # recorded_at defaults to the ledger's own last timestamp.
        self.assertEqual(parsed.recorded_at, TS_LAST_ISO)

        record = parsed.to_record(task_id="task-abc", attempt_id="att-abc")
        self.assertEqual(record.source, usage.HARNESS_SESSION_LEDGER_SOURCE)
        self.assertEqual(record.precision, "exact")
        self.assertEqual(record.harness, "codex")
        self.assertEqual((record.input_tokens, record.output_tokens,
                          record.total_tokens), (3500, 850, 4350))
        # The cache dimension IS cached_input_tokens (a subset of input).
        self.assertEqual(record.cache_tokens, 1900)
        self.assertEqual(record.response_count, 3)
        self.assertEqual((record.task_id, record.attempt_id),
                         ("task-abc", "att-abc"))
        self.assertEqual(record.recorded_at, TS_LAST_ISO)
        # Dimensions the ledger does not report stay NULL, never zero.
        self.assertIsNone(record.locality)
        self.assertIsNone(record.wake_count)
        self.assertIsNone(record.elapsed_ms)
        self.assertIsNone(record.cost_microunits)
        self.assertIsNone(record.currency)
        self.assertIsNone(record.price_version)

    def test_normalization_cached_and_reasoning_are_subsets_total_is_parts(
            self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        parsed = harness_usage.parse_codex_rollout(path)
        # cached_input_tokens ⊆ input_tokens; reasoning ⊆ output_tokens.
        self.assertLessEqual(parsed.cached_input_tokens, parsed.input_tokens)
        self.assertLessEqual(parsed.reasoning_output_tokens,
                             parsed.output_tokens)
        # total = input + output (the measured 5935/5935 contract).
        self.assertEqual(parsed.total_tokens,
                         parsed.input_tokens + parsed.output_tokens)
        record = parsed.to_record()
        self.assertEqual(record.total_tokens,
                         record.input_tokens + record.output_tokens)
        # Decompositions never inflate the parts: input is NOT 3500+1900 and
        # output is NOT 850+300.
        self.assertEqual(record.input_tokens, 3500)
        self.assertEqual(record.output_tokens, 850)

    def test_thread_token_usage_match_is_a_cross_check_note(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        parsed = harness_usage.parse_codex_rollout(path)
        notes = " ".join(parsed.cross_check_notes)
        self.assertIn("thread_token_usage matches the per-response sum",
                      notes)
        self.assertIn("aggregate total_tokens equals input+output", notes)

    def test_fork_thread_usage_mismatch_is_noted_never_merged(self) -> None:
        path = self._write("rollout-fork.jsonl",
                           _standard_lines(forked_from=PARENT_ID,
                                                thread_mismatch=True))
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertTrue(parsed.available)
        self.assertEqual(parsed.forked_from_id, PARENT_ID)
        # The per-response sum stays the recorded figure; the mismatching
        # thread reference is a note only — never merged, never corrected.
        self.assertEqual(parsed.input_tokens, 3500)
        self.assertEqual(parsed.total_tokens, 4350)
        notes = " ".join(parsed.cross_check_notes)
        self.assertIn("fork", notes)
        self.assertIn("MISMATCHES", notes)
        self.assertIn("never merged", notes)

    def test_first_session_meta_wins_over_lineage_metas(self) -> None:
        lines = _standard_lines()
        lines.append(_lineage_meta())
        path = self._write("rollout-resume.jsonl", lines)
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertEqual(parsed.session_id, SESSION_ID,
                         "the file's own session, not the parent lineage")
        self.assertIsNone(parsed.forked_from_id)

    def test_token_count_events_never_enter_token_dimensions(self) -> None:
        divergent = {"input_tokens": 11111, "cached_input_tokens": 0,
                     "cache_write_input_tokens": 0, "output_tokens": 22222,
                     "reasoning_output_tokens": 0, "total_tokens": 33333}
        path = self._write("rollout-count.jsonl",
                           _standard_lines(token_count_total=divergent))
        parsed = harness_usage.parse_codex_rollout(path)
        # Tokens come ONLY from the per-response usage records.
        self.assertEqual(parsed.input_tokens, 3500)
        self.assertEqual(parsed.output_tokens, 850)
        # The reference is still carried for cross-check.
        self.assertEqual(parsed.token_count_totals["input_tokens"], 11111)
        notes = " ".join(parsed.cross_check_notes)
        self.assertIn("token_count event(s) seen", notes)
        self.assertIn("never in token dimensions", notes)

    def test_compacted_replay_is_excluded_from_sums(self) -> None:
        path = self._write("rollout-compact.jsonl", _standard_lines())
        parsed = harness_usage.parse_codex_rollout(path)
        # The fixture carries ONE compacted replay of the last usage record;
        # summing it would have added 500 input / 100 output.
        self.assertEqual(parsed.input_tokens, 3500)
        self.assertEqual(parsed.output_tokens, 850)
        self.assertEqual(parsed.response_count, 3)
        notes = " ".join(parsed.cross_check_notes)
        self.assertIn("compacted", notes)
        self.assertIn("double counting", notes)

    def test_partial_total_declarations_keep_aggregate_total_null(self) -> None:
        path = self._write("rollout-partial.jsonl",
                           _standard_lines(r3_declares_total=False))
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertTrue(parsed.available)
        # Two of three records declared a total: the aggregate total is NOT
        # derived out of thin air — it stays NULL while parts stand.
        self.assertIsNone(parsed.total_tokens)
        self.assertEqual(parsed.input_tokens, 3500)
        self.assertEqual(parsed.output_tokens, 850)
        notes = " ".join(parsed.cross_check_notes)
        self.assertIn("only some usage records declared total_tokens", notes)
        record = parsed.to_record()
        self.assertEqual(record.precision, "exact")
        self.assertIsNone(record.total_tokens)

    def test_missing_file_degrades_to_unavailable(self) -> None:
        parsed = harness_usage.parse_codex_rollout(self.root / "absent.jsonl")
        self.assertFalse(parsed.available)
        self.assertTrue(parsed.reason)
        self.assertIsNone(parsed.ledger_digest)
        record = parsed.to_record(recorded_at=EXPLICIT_TS)
        self.assertEqual(record.precision, "unavailable")
        for name in usage.USAGE_DIMENSIONS:
            self.assertIsNone(getattr(record, name))
        # Without any timestamp the projection refuses instead of inventing
        # one: unknown stays unknown.
        with self.assertRaises(ValidationError):
            parsed.to_record()

    def test_malformed_and_missing_field_ledgers_degrade_to_unavailable(
            self) -> None:
        cases = {
            "broken_json": ("raw", "{not json at all\n"),
            "not_an_object": ("raw", "[1, 2, 3]\n"),
            "empty_file": ("raw", ""),
            "missing_usage_field": (
                "mutate", lambda lines: lines[3]["payload"]["usage"].pop(
                    "cache_write_input_tokens")),
            "negative_quantity": (
                "mutate", lambda lines: lines[4]["payload"]["usage"].__setitem__(
                    "input_tokens", -1)),
            "string_quantity": (
                "mutate", lambda lines: lines[3]["payload"]["usage"].__setitem__(
                    "cached_input_tokens", "400")),
            "boolean_quantity": (
                "mutate", lambda lines: lines[3]["payload"]["usage"].__setitem__(
                    "output_tokens", True)),
            "no_usage_object": (
                "mutate", lambda lines: lines[3]["payload"].pop("usage")),
            "malformed_known_payload": (
                "mutate", lambda lines: lines[0].__setitem__("payload", None)),
            "no_usage_observations": (
                "lines", [_session_meta(), _turn_context(),
                          _message_entry(TS_R1)]),
        }
        for name, (kind, payload) in cases.items():
            with self.subTest(case=name):
                if kind == "raw":
                    path = self._write_raw(f"rollout-{name}.jsonl", payload)
                elif kind == "lines":
                    path = self._write(f"rollout-{name}.jsonl", payload)
                else:
                    lines = _standard_lines()
                    payload(lines)
                    path = self._write(f"rollout-{name}.jsonl", lines)
                parsed = harness_usage.parse_codex_rollout(path)
                self.assertFalse(parsed.available, name)
                self.assertTrue(parsed.reason, name)
                self.assertIsNone(parsed.ledger_digest, name)
                record = parsed.to_record(recorded_at=EXPLICIT_TS)
                self.assertEqual(record.precision, "unavailable", name)
                for dimension in usage.USAGE_DIMENSIONS:
                    self.assertIsNone(getattr(record, dimension),
                                      f"{name}:{dimension}")
        # The missing-field reason names the field (stable, no content leak).
        lines = _standard_lines()
        lines[3]["payload"]["usage"].pop("cache_write_input_tokens")
        path = self._write("rollout-named.jsonl", lines)
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertIn("cache_write_input_tokens", parsed.reason or "")

    def test_directory_path_degrades_to_unavailable(self) -> None:
        parsed = harness_usage.parse_codex_rollout(self.root)
        self.assertFalse(parsed.available)
        self.assertTrue(parsed.reason)

    def test_bounds_fail_closed(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        size = path.stat().st_size
        under = harness_usage.parse_codex_rollout(path, max_bytes=size - 1)
        self.assertFalse(under.available)
        self.assertIn("bounded read limit", under.reason or "")
        short_line = harness_usage.parse_codex_rollout(path, max_line_bytes=10)
        self.assertFalse(short_line.available)
        self.assertIn("bounded line size", short_line.reason or "")
        few_lines = harness_usage.parse_codex_rollout(path, max_lines=2)
        self.assertFalse(few_lines.available)
        self.assertIn("bounded line count", few_lines.reason or "")
        # A partial sum is never presented as whole: no digest, no record.
        self.assertIsNone(under.ledger_digest)
        # Generous explicit bounds still parse the same ledger.
        ok = harness_usage.parse_codex_rollout(
            path, max_bytes=size, max_lines=100, max_line_bytes=1 << 20)
        self.assertTrue(ok.available)
        self.assertEqual(ok.input_tokens, 3500)
        for bound in ({"max_bytes": 0}, {"max_lines": True},
                      {"max_line_bytes": -1}, {"max_bytes": 1.5}):
            with self.subTest(bound=bound):
                with self.assertRaises(ValidationError):
                    harness_usage.parse_codex_rollout(path, **bound)

    def test_parse_is_read_only(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        before_stat = path.stat()
        before_bytes = path.read_bytes()
        before_dir = sorted(os.listdir(self.root))
        harness_usage.parse_codex_rollout(path)
        harness_usage.parse_codex_rollout(path)
        self.assertEqual(path.stat().st_mtime_ns, before_stat.st_mtime_ns)
        self.assertEqual(path.stat().st_size, before_stat.st_size)
        self.assertEqual(path.read_bytes(), before_bytes)
        self.assertEqual(sorted(os.listdir(self.root)), before_dir,
                         "parsing must not create sibling files")
        # A read-only ledger parses fine (read-only open only).
        os.chmod(path, 0o444)
        self.addCleanup(os.chmod, path, 0o644)
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertTrue(parsed.available)

    def test_credential_paths_are_refused_before_any_open(self) -> None:
        for name in ("auth.json", "credentials.json", ".credentials.json",
                     "tokens.json", ".env"):
            path = self.root / name
            path.write_text('{"api_key": "never-read"}', encoding="utf-8")
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValidationError,
                                            "credential-shaped path"):
                    harness_usage.parse_codex_rollout(path)
        nested = self.root / "sessions"
        nested.mkdir()
        nested_auth = nested / "auth.json"
        nested_auth.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValidationError):
            harness_usage.parse_codex_rollout(nested_auth)
        # No false positives: a rollout whose name merely CONTAINS "auth".
        ok = self._write_raw("rollout-auth-note.jsonl", "")
        parsed = harness_usage.parse_codex_rollout(ok)
        self.assertFalse(parsed.available)
        self.assertIn("no usage observations", parsed.reason or "")

    def test_credential_shaped_ledger_facts_are_rejected(self) -> None:
        lines = _standard_lines()
        lines[0]["payload"]["id"] = "sk-ant0123456789abcdef"
        lines[0]["payload"]["session_id"] = "sk-ant0123456789abcdef"
        path = self._write("rollout-secret-session.jsonl", lines)
        with self.assertRaisesRegex(ValidationError, "credential-shaped"):
            harness_usage.parse_codex_rollout(path)
        # A credential-shaped model label that survives normalization also
        # fails closed.
        lines = _standard_lines()
        lines[1]["payload"]["model"] = "sk-ant0123456789abcdef"
        path = self._write("rollout-secret-model.jsonl", lines)
        with self.assertRaises(ValidationError):
            harness_usage.parse_codex_rollout(path)

    def test_ledger_digest_is_content_identity(self) -> None:
        lines = _standard_lines()
        path = self._write("rollout-std.jsonl", lines)
        digest_a = harness_usage.parse_codex_rollout(path).ledger_digest
        digest_b = harness_usage.parse_codex_rollout(str(path)).ledger_digest
        self.assertEqual(digest_a, digest_b)
        # An identical copy has the identical consumed-digest.
        copy = self._write("rollout-copy.jsonl", lines)
        self.assertEqual(
            harness_usage.parse_codex_rollout(copy).ledger_digest, digest_a)
        # Appending changes the ledger's identity.
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(_message_entry(TS_LAST)) + "\n")
        self.assertNotEqual(
            harness_usage.parse_codex_rollout(path).ledger_digest, digest_a)

    def test_projection_is_deterministic(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        first = harness_usage.parse_codex_rollout(path).to_record()
        second = harness_usage.parse_codex_rollout(path).to_record()
        self.assertEqual(first.usage_id, second.usage_id)
        self.assertEqual(first.record_digest, second.record_digest)
        # An explicit recorded_at override is honored (caller's clock).
        overridden = harness_usage.parse_codex_rollout(
            path).to_record(recorded_at=EXPLICIT_TS)
        self.assertEqual(overridden.recorded_at, EXPLICIT_TS)
        self.assertNotEqual(overridden.record_digest, first.record_digest)

    def test_to_record_carries_harness_on_both_branches(self) -> None:
        # Lane B P2: keyword-only ``harness`` defaults to codex (the
        # historical call shape) and is carried onto BOTH projections.
        path = self._write("rollout-std.jsonl", _standard_lines())
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertEqual(parsed.to_record().harness, "codex")
        exact = parsed.to_record(harness="claude")
        self.assertEqual(exact.precision, "exact")
        self.assertEqual(exact.harness, "claude")
        self.assertEqual((exact.input_tokens, exact.output_tokens,
                          exact.total_tokens), (3500, 850, 4350))
        # The unavailable branch carries the harness too — all quantities
        # stay NULL (unknown is never zero).
        missing = harness_usage.parse_codex_rollout(self.root / "absent.jsonl")
        record = missing.to_record(recorded_at=EXPLICIT_TS,
                                   harness="opencode")
        self.assertEqual(record.precision, "unavailable")
        self.assertEqual(record.harness, "opencode")
        for dimension in usage.USAGE_DIMENSIONS:
            self.assertIsNone(getattr(record, dimension))


# -- session binding ----------------------------------------------------------

class BindingFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-harness-bind-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock(datetime(2026, 11, 21, 9, 0,
                                         tzinfo=timezone.utc))
        self.project = domain.create_project(
            self.conn, "harness-bind", str(self.root / "repo"),
            clock=self.clock)
        self.task = domain.create_task(
            self.conn, self.project.id, "bound", clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, self.task.id, "dependencies_satisfied",
            expected_version=self.task.version, clock=self.clock)
        self.attempt = domain.create_attempt(
            self.conn, self.task.id, expected_version=self.task.version,
            clock=self.clock)
        self.other_task = domain.create_task(
            self.conn, self.project.id, "other", clock=self.clock)
        self.other_task = domain.apply_task_event(
            self.conn, self.other_task.id, "dependencies_satisfied",
            expected_version=self.other_task.version, clock=self.clock)
        self.other_attempt = domain.create_attempt(
            self.conn, self.other_task.id,
            expected_version=self.other_task.version, clock=self.clock)

    def _bind(self, **overrides):
        kwargs = dict(attempt_id=self.attempt.id,
                      native_session_id=SESSION_ID,
                      ledger_path=str(self.root / "rollout-1.jsonl"),
                      ledger_digest="a" * 64,
                      clock=self.clock)
        kwargs.update(overrides)
        return harness_usage.emit_session_binding(self.conn, self.project.id,
                                                  **kwargs)

    def _binding_rows(self):
        return self.conn.execute(
            "SELECT payload_json FROM events WHERE kind = ?",
            (harness_usage.SESSION_BINDING_EVENT,)).fetchall()


class SessionBindingTests(BindingFixture):
    def test_binding_event_shape(self) -> None:
        event = self._bind(task_id=self.task.id)
        self.assertEqual(event.kind, "usage.session_binding")
        self.assertEqual(event.attempt_id, self.attempt.id)
        self.assertEqual(event.task_id, self.task.id)
        payload = json.loads(event.payload_json)
        self.assertEqual(
            set(payload),
            {"schema_version", "attempt_id", "harness", "native_session_id",
             "ledger_ref", "collected_at"})
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["attempt_id"], self.attempt.id)
        self.assertEqual(payload["harness"], "codex")
        self.assertEqual(payload["native_session_id"], SESSION_ID)
        self.assertEqual(payload["ledger_ref"],
                         {"path": str(self.root / "rollout-1.jsonl"),
                          "digest": "a" * 64})
        self.assertEqual(payload["collected_at"],
                         self.clock.now().isoformat())
        self.assertEqual(len(self._binding_rows()), 1)

    def test_replay_same_key_is_idempotent(self) -> None:
        first = self._bind()
        replay = self._bind()
        self.assertEqual(replay.event_id, first.event_id)
        self.assertEqual(len(self._binding_rows()), 1)
        # Even under a LATER clock: still one row; collected_at stays the
        # first-write provenance (the key is (attempt_id, digest), not time).
        later = FixedClock(datetime(2027, 1, 1, tzinfo=timezone.utc))
        again = self._bind(clock=later)
        self.assertEqual(again.event_id, first.event_id)
        self.assertEqual(len(self._binding_rows()), 1)
        self.assertEqual(
            json.loads(again.payload_json)["collected_at"],
            json.loads(first.payload_json)["collected_at"])

    def test_idempotency_key_is_attempt_plus_digest(self) -> None:
        self._bind()  # (attempt, digest-a)
        self._bind(ledger_digest="b" * 64)  # same attempt, new digest
        self._bind(attempt_id=self.other_attempt.id)  # new attempt, digest-a
        self.assertEqual(len(self._binding_rows()), 3,
                         "each key component change is a distinct binding")

    def test_same_key_naming_different_facts_fails_loudly(self) -> None:
        self._bind()
        with self.assertRaisesRegex(ConflictError, "different facts"):
            self._bind(native_session_id="01a1a5af-0000-4000-8000-"
                                       "000000000000")
        with self.assertRaisesRegex(ConflictError, "different facts"):
            self._bind(ledger_path=str(self.root / "other-rollout.jsonl"))
        self.assertEqual(len(self._binding_rows()), 1,
                         "a collision writes nothing")

    def test_input_validation_writes_nothing(self) -> None:
        before = len(self._binding_rows())
        invalid = (
            {"native_session_id": ""},
            {"native_session_id": "   "},
            {"ledger_path": ""},
            {"ledger_digest": "xyz"},
            {"ledger_digest": "a" * 63},
            {"ledger_digest": "A" * 64},
            {"native_session_id": "sk-ant0123456789abcdef"},
            {"ledger_path": str(self.root / "auth.json")},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValidationError):
                    self._bind(**overrides)
        self.assertEqual(len(self._binding_rows()), before)

    def test_end_to_end_parse_then_bind(self) -> None:
        path = self.root / "rollout-e2e.jsonl"
        text = "".join(json.dumps(line) + "\n"
                       for line in _standard_lines())
        path.write_text(text, encoding="utf-8")
        parsed = harness_usage.parse_codex_rollout(path)
        self.assertTrue(parsed.available)
        event = self._bind(native_session_id=parsed.session_id,
                           ledger_path=str(path),
                           ledger_digest=parsed.ledger_digest)
        payload = json.loads(event.payload_json)
        self.assertEqual(payload["native_session_id"], SESSION_ID)
        self.assertEqual(payload["ledger_ref"]["digest"], parsed.ledger_digest)
        # The same collection replays to the same event.
        again = self._bind(native_session_id=parsed.session_id,
                           ledger_path=str(path),
                           ledger_digest=parsed.ledger_digest)
        self.assertEqual(again.event_id, event.event_id)
        # An unavailable ledger carries no digest and cannot be bound.
        missing = harness_usage.parse_codex_rollout(self.root / "absent.jsonl")
        self.assertIsNone(missing.ledger_digest)
        with self.assertRaises(ValidationError):
            self._bind(ledger_digest=missing.ledger_digest)

    # -- Lane B P2: harness parameterization ---------------------------------

    def test_payload_harness_is_the_argument(self) -> None:
        # All three registered harnesses bind; payload.harness is the
        # caller's argument (schema_version and the key stay unchanged).
        self.assertEqual(harness_usage.SUPPORTED_HARNESSES,
                         frozenset({"codex", "opencode", "claude", "agy"}))
        digests = {name: hashlib.sha256(name.encode("utf-8")).hexdigest()
                   for name in ("codex", "opencode", "claude", "agy")}
        for harness in ("codex", "opencode", "claude", "agy"):
            with self.subTest(harness=harness):
                event = self._bind(harness=harness,
                                   ledger_digest=digests[harness])
                payload = json.loads(event.payload_json)
                self.assertEqual(payload["harness"], harness)
                self.assertEqual(payload["schema_version"], 1)
                self.assertEqual(payload["attempt_id"], self.attempt.id)
        self.assertEqual(len(self._binding_rows()), 4,
                         "distinct digests are distinct bindings")

    def test_unknown_harness_is_rejected_before_anything_is_written(
            self) -> None:
        before = len(self._binding_rows())
        for bad in ("gemini", "", "  ", "Codex", "CODEX", None, 3,
                    ["codex"]):
            with self.subTest(harness=bad):
                with self.assertRaises(ValidationError):
                    self._bind(harness=bad)
        self.assertEqual(len(self._binding_rows()), before,
                         "a rejected harness writes nothing")

    def test_same_key_different_harness_is_a_conflict(self) -> None:
        # The idempotency key stays (attempt_id, digest); harness is one of
        # the facts it protects — the same key naming another harness is a
        # different fact and must fail loudly.
        self._bind(harness="codex")
        with self.assertRaisesRegex(ConflictError, "different facts"):
            self._bind(harness="claude")
        with self.assertRaisesRegex(ConflictError, "different facts"):
            self._bind(harness="opencode")
        self.assertEqual(len(self._binding_rows()), 1,
                         "a harness collision writes nothing")

    def test_binding_without_a_digest_is_refused(self) -> None:
        before = len(self._binding_rows())
        for bad in (None, "", "not-a-digest", "a" * 63, "A" * 64):
            with self.subTest(digest=bad):
                with self.assertRaises(ValidationError):
                    self._bind(ledger_digest=bad)
        self.assertEqual(len(self._binding_rows()), before)

    # -- Lane B P2: Attempt -> Task -> Project chain -------------------------

    def test_task_id_omitted_binds_the_real_task(self) -> None:
        event = self._bind()  # task_id omitted
        self.assertEqual(event.task_id, self.task.id,
                         "omitted task_id binds the Attempt's REAL Task")
        replay = self._bind()
        self.assertEqual(replay.event_id, event.event_id)
        self.assertEqual(len(self._binding_rows()), 1)

    def test_explicit_task_id_must_be_the_attempts_own_task(self) -> None:
        with self.assertRaises(ValidationError):
            self._bind(task_id=self.other_task.id)
        self.assertEqual(len(self._binding_rows()), 0,
                         "a foreign task_id writes nothing")
        event = self._bind(task_id=self.task.id)
        self.assertEqual(event.task_id, self.task.id)

    def test_unknown_attempt_or_foreign_project_is_not_found(self) -> None:
        # Attempt -> Task -> Project is verified BEFORE any write or replay.
        with self.assertRaises(NotFoundError):
            self._bind(attempt_id="att-does-not-exist")
        other_project = domain.create_project(
            self.conn, "harness-bind-other", str(self.root / "repo-2"),
            clock=self.clock)
        with self.assertRaises(NotFoundError):
            harness_usage.emit_session_binding(
                self.conn, other_project.id,
                attempt_id=self.attempt.id, native_session_id=SESSION_ID,
                ledger_path=str(self.root / "rollout-1.jsonl"),
                ledger_digest="a" * 64, clock=self.clock)
        self.assertEqual(len(self._binding_rows()), 0)

    def _insert_legacy_binding(self, *, task_id, digest) -> str:
        """Store a binding event directly, as a pre-P2 writer would have."""

        key_digest = harness_usage._digest(
            {"attempt_id": self.attempt.id, "ledger_digest": digest})
        event_id = "evt-session-binding-" + key_digest[:40]
        payload = {
            "schema_version": 1,
            "attempt_id": self.attempt.id,
            "harness": "codex",
            "native_session_id": SESSION_ID,
            "ledger_ref": {"path": str(self.root / "rollout-1.jsonl"),
                           "digest": digest},
            "collected_at": "2026-11-21T09:00:00+00:00",
        }
        events.append_event(
            self.conn, harness_usage.SESSION_BINDING_EVENT,
            project_id=self.project.id, task_id=task_id,
            attempt_id=self.attempt.id,
            payload_json=harness_usage._canonical(payload),
            event_id=event_id, clock=self.clock)
        return event_id

    def test_legacy_null_task_id_envelope_replays_into_same_task(self) -> None:
        # A legacy envelope with task_id NULL replays: the reverse lookup
        # resolves the Attempt's REAL Task, and the envelope stays untouched.
        digest = "c" * 64
        event_id = self._insert_legacy_binding(task_id=None, digest=digest)
        replayed = self._bind(ledger_digest=digest)
        self.assertEqual(replayed.event_id, event_id)
        self.assertIsNone(replayed.task_id,
                          "the legacy envelope is not rewritten")
        self.assertEqual(len(self._binding_rows()), 1)

    def test_stored_envelope_naming_another_task_is_a_conflict(self) -> None:
        # A stored envelope naming a DIFFERENT task is a different fact —
        # the NULL exemption is only for envelopes that carry no task.
        digest = "d" * 64
        self._insert_legacy_binding(task_id=self.other_task.id,
                                    digest=digest)
        with self.assertRaisesRegex(ConflictError, "different facts"):
            self._bind(ledger_digest=digest)
        self.assertEqual(len(self._binding_rows()), 1,
                         "a task conflict writes nothing")


# -- harness-aware ledger reading (Lane B P2) --------------------------------

class ReadSessionLedgerTests(RolloutFixtureMixin, unittest.TestCase):
    def test_codex_reads_through_the_same_parser(self) -> None:
        day = self.root / "2026/12/14"
        day.mkdir(parents=True)
        path = self._write(f"2026/12/14/rollout-std-{SESSION_ID}.jsonl", _standard_lines())
        via_reader = harness_usage.read_session_ledger(
            "codex", path, sessions_root=self.root)
        direct = harness_usage.parse_codex_rollout(path)
        self.assertEqual(via_reader, direct,
                         "codex must use the SAME parser, bounds included")
        self.assertTrue(via_reader.available)
        self.assertEqual(via_reader.input_tokens, 3500)
        # A missing ledger still degrades THROUGH the parser (unavailable,
        # never None): None is reserved for harnesses without a reader.
        missing = harness_usage.read_session_ledger(
            "codex", day / f"rollout-absent-{SESSION_ID}.jsonl", sessions_root=self.root)
        self.assertIsNotNone(missing)
        self.assertFalse(missing.available)
        self.assertTrue(missing.reason)

    def test_opencode_returns_none_with_zero_file_reads(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        for target in (path, self.root / "absent.jsonl"):
            with self.subTest(path=str(target)), (
                mock.patch("builtins.open", side_effect=AssertionError("file read"))
            ), mock.patch("os.open", side_effect=AssertionError("descriptor opened")):
                self.assertIsNone(harness_usage.read_session_ledger(
                    "opencode", target, sessions_root=self.root))

    def test_unknown_harness_is_rejected(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        for bad in ("gemini", "", "Codex", None, 7):
            with self.subTest(harness=bad):
                with self.assertRaises(ValidationError):
                    harness_usage.read_session_ledger(
                        bad, path, sessions_root=self.root)

    def test_sessions_root_is_keyword_only_and_never_redirects(self) -> None:
        path = self._write("rollout-std.jsonl", _standard_lines())
        with self.assertRaises(TypeError):
            harness_usage.read_session_ledger("codex", path)
        with self.assertRaises(ValidationError):
            harness_usage.read_session_ledger(
                "codex", path, sessions_root=self.root / "elsewhere")


class ClaudeAttestationCliTests(unittest.TestCase):
    """The public CLI is pinned here with the harness ledger contract."""

    @classmethod
    def setUpClass(cls) -> None:
        script = (Path(__file__).resolve().parents[1]
                  / ".agents/skills/teamcraft/scripts/teamctl.py")
        spec = importlib.util.spec_from_file_location(
            "teamctl_claude_attestation_test", script)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        cls.addClassCleanup(sys.modules.pop, spec.name)
        cls.teamctl = module

    def test_claude_option_is_unique_and_mutually_exclusive(self) -> None:
        parser = self.teamctl.build_parser()
        for argv in (
            ("providers-probe", "--attest-claude-rollout"),
            ("providers-probe", "--attest-codex-rollout", "one", "--attest-codex-rollout", "two"),
            ("providers-probe", "--attest-claude-rollout", "one",
             "--attest-claude-rollout", "two"),
            ("providers-probe", "--attest-claude-rollout", "one",
             "--attest-codex-rollout", "two"),
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as exit_code:
                with contextlib.redirect_stderr(io.StringIO()):
                    parser.parse_args(argv)
            self.assertEqual(exit_code.exception.code, 2)

    def test_mixed_probes_fail_before_store_or_process(self):
        for flags in (["--harness", "claude"], ["--omlx-url", "http://localhost"],
                      ["--inference"], ["--inference-model", "sample"]):
            with (self.subTest(flags=flags), contextlib.redirect_stderr(io.StringIO()),
                  mock.patch.object(self.teamctl, "StateStore", side_effect=AssertionError),
                  mock.patch("subprocess.Popen", side_effect=AssertionError)):
                self.assertEqual(self.teamctl.main(
                    ["providers-probe", "--attest-claude-rollout", "file", *flags]), 1)

    def test_claude_handler_uses_fixed_reader_and_sanitizes_failures(self) -> None:
        class Store:
            def ensure_project(self):
                return "project"

            def _connect(self):
                return types.SimpleNamespace(close=lambda: None)

        snapshot = types.SimpleNamespace(
            entity_type="provider", name="anthropic", health="healthy",
            reason_code="ledger_attested", models=("claude-test",),
            snapshot_digest="a" * 64,
        )
        temp = tempfile.TemporaryDirectory(prefix="tc-claude-cli-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        args = ["providers-probe", "--attest-claude-rollout", "relative.jsonl",
                "--cwd", str(root)]
        with mock.patch.object(self.teamctl, "StateStore", return_value=Store()), \
             mock.patch.object(harness_usage, "default_claude_sessions_root",
                               return_value=root / "sessions") as sessions_root, \
             mock.patch.object(self.teamctl._providers, "probe_attested_provider",
                               return_value=snapshot) as probe, \
             mock.patch.object(self.teamctl._providers, "record_capability_probe"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(self.teamctl.main(args), 0)
        self.assertEqual(probe.call_args.args[:2], ("claude", "anthropic"))
        self.assertEqual(probe.call_args.kwargs["ledger_path"], Path("relative.jsonl"))
        self.assertEqual(probe.call_args.kwargs["sessions_root"], root / "sessions")
        sessions_root.assert_called_once_with()
        self.assertIn('"name": "anthropic"', out.getvalue())

        with mock.patch.object(self.teamctl, "StateStore", return_value=Store()), \
             mock.patch.object(harness_usage, "default_claude_sessions_root",
                               side_effect=OSError("/private/credential/path")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(self.teamctl.main(args), 1)
        self.assertIn("cannot attest claude rollout", err.getvalue())
        self.assertNotIn("credential", err.getvalue())

        with mock.patch.object(self.teamctl, "StateStore", return_value=Store()), \
             mock.patch.object(harness_usage, "default_claude_sessions_root",
                               return_value=root / "sessions"), \
             mock.patch.object(self.teamctl._providers, "probe_attested_provider",
                               return_value=snapshot), \
             mock.patch.object(self.teamctl._providers, "record_capability_probe",
                               side_effect=OSError("/private/credential/database")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(self.teamctl.main(args), 1)
        self.assertIn("cannot attest claude rollout", err.getvalue())
        self.assertNotIn("credential", err.getvalue())


# -- strict / advisory split ---------------------------------------------------

class SplitStrictAdvisoryTests(unittest.TestCase):
    def _record(self, source: str) -> usage.UsageRecord:
        return usage.UsageRecord(
            role="worker", source=source, precision="exact",
            input_tokens=100, output_tokens=50, total_tokens=150,
            recorded_at="2026-11-21T09:00:00+00:00")

    def test_advisory_sources_are_demoted_everything_else_stays_strict(
            self) -> None:
        rows = [
            self._record("worker_report"),
            self._record(usage.HARNESS_SESSION_LEDGER_SOURCE),
            self._record("provider_billing"),
            self._record("wake_ledger"),
            self._record("verification_run"),
        ]
        strict, advisory = harness_usage.split_strict_advisory(rows)
        self.assertEqual([r.source for r in advisory], ["worker_report"])
        self.assertEqual(len(strict), 4)
        # The split is driven by the usage.py policy constant, not hardcoded.
        self.assertIn("worker_report", usage.ADVISORY_USAGE_SOURCES)
        for source in usage.ADVISORY_USAGE_SOURCES:
            _, demoted = harness_usage.split_strict_advisory([self._record(source)])
            self.assertEqual(len(demoted), 1)
            strict_only, _ = harness_usage.split_strict_advisory(
                [self._record(source)])
            self.assertEqual(strict_only, ())

    def test_advisory_never_enters_strict_totals(self) -> None:
        rows = [
            self._record(usage.HARNESS_SESSION_LEDGER_SOURCE),
            self._record("provider_billing"),
            self._record("worker_report"),
        ]
        strict, advisory = harness_usage.split_strict_advisory(rows)
        strict_totals = usage.UsageTotals.compute(strict)
        self.assertEqual(strict_totals.dimension("input_tokens").known_sum,
                         200)  # 2 strict records; the worker report excluded
        advisory_totals = usage.UsageTotals.compute(advisory)
        self.assertEqual(advisory_totals.dimension("input_tokens").known_sum,
                         100)
        # Advisory records are RETURNED (demoted, never dropped).
        self.assertEqual(len(advisory), 1)

    def test_empty_and_invalid_inputs(self) -> None:
        self.assertEqual(harness_usage.split_strict_advisory([]), ((), ()))
        self.assertEqual(harness_usage.split_strict_advisory(()), ((), ()))
        with self.assertRaises(ValidationError):
            harness_usage.split_strict_advisory(self._record("worker_report"))
        with self.assertRaises(ValidationError):
            harness_usage.split_strict_advisory(["worker_report"])
        with self.assertRaises(ValidationError):
            harness_usage.split_strict_advisory("worker_report")


# -- module hygiene ------------------------------------------------------------

class ModuleHygieneTests(unittest.TestCase):
    def test_public_api_surface(self) -> None:
        for name in harness_usage.__all__:
            self.assertTrue(hasattr(harness_usage, name), name)
        self.assertEqual(harness_usage.SESSION_BINDING_EVENT,
                         "usage.session_binding")
        self.assertEqual(harness_usage.HARNESS_CODEX, "codex")
        self.assertEqual(harness_usage.HARNESS_AGY, "agy")
        # Lane B P2: the registered harness set and the reader seam.
        self.assertEqual(harness_usage.HARNESS_OPENCODE, "opencode")
        self.assertEqual(harness_usage.HARNESS_CLAUDE, "claude")
        self.assertEqual(harness_usage.SUPPORTED_HARNESSES,
                         frozenset({"codex", "opencode", "claude", "agy"}))
        self.assertIn("read_session_ledger", harness_usage.__all__)
        self.assertIn("auth.json", harness_usage.REFUSED_CREDENTIAL_BASENAMES)

    def test_policy_constants_are_read_from_usage_module(self) -> None:
        # The collector consumes the M5-04 policy constants; it never
        # redefines them (usage.py stays the single source of truth).
        self.assertEqual(usage.HARNESS_SESSION_LEDGER_SOURCE,
                         "harness_session_ledger")
        self.assertEqual(usage.ADVISORY_USAGE_SOURCES,
                         frozenset({"worker_report"}))
        record = harness_usage.RolloutUsage(
            path="x", available=False, reason=None, session_id=None,
            forked_from_id=None, model=None, provider=None,
            input_tokens=None, output_tokens=None, total_tokens=None,
            cached_input_tokens=None, cache_write_input_tokens=None,
            reasoning_output_tokens=None, response_count=None,
            ledger_digest=None, bytes_consumed=0, recorded_at=None,
            thread_token_usage=None, token_count_totals=None,
            cross_check_notes=())
        projected = record.to_record(recorded_at="2026-12-01T00:00:00+00:00")
        self.assertEqual(projected.source, usage.HARNESS_SESSION_LEDGER_SOURCE)


class TerminalLedgerTests(BindingFixture):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve() / "sessions"
        self.day = self.root / "2026/11/04"
        self.day.mkdir(parents=True)
        self.path = self.day / f"rollout-test-{SESSION_ID}.jsonl"

    def _confirmed(self, harness="codex", prompt=None):
        session = domain.register_session(
            self.conn, self.attempt.id, harness, pane_id="pane", clock=self.clock)
        with storage.transaction(self.conn):
            self.conn.execute(
                """INSERT INTO members(name,role,responsibility,kind,task,cwd,pane_id,
                   terminal_id,phase,task_id,attempt_id,session_id,created_at,updated_at)
                   VALUES ('dev','developer','test',?,'work','.','pane','term',
                           'completed',?,?,?,1,1)""",
                (harness, self.task.id, self.attempt.id, session.id))
        for stage, native in (("agent.start", SESSION_ID), ("agent.prompt", prompt)):
            if not native:
                continue
            evidence = dict(task_id=self.task.id,
                            task_version=domain.get_task(self.conn, self.task.id).version,
                            attempt_id=self.attempt.id, attempt_no=self.attempt.attempt_no)
            command = commands.submit_command(
                self.conn, idempotency_key=stage, kind=stage, clock=self.clock,
                payload_json=json.dumps({"member": "dev"}),
                evidence_json=json.dumps(evidence)).command
            commands.claim_command(self.conn, command.id, clock=self.clock)
            commands.confirm_command(
                self.conn, command.id, clock=self.clock,
                result_json=json.dumps({"evidence": {
                    "terminal_id": "term", "pane_id": "pane",
                    "agent_session": {"value": native}}}))
        for event in ("start", "activated", "finish"):
            domain.transition_attempt(self.conn, self.attempt.id, event, clock=self.clock)

    def _write_count(self, count, **meta):
        lines = [_session_meta(**meta), _usage_record(
            count, 0, 0, 0, 0, ts=TS_R1, turn="one", response="one")]
        self.path.write_text("".join(json.dumps(row) + "\n" for row in lines))

    def _collect(self, conn=None):
        return harness_usage.collect_terminal_usage(
            conn or self.conn, self.project.id, self.attempt.id,
            sessions_root=self.root, clock=self.clock)

    def _reason(self, reason):
        final = json.loads(self._collect().payload_json)
        self.assertEqual(final["reason_code"], reason)
        self.assertEqual(final["status"], "unavailable")
        for key in ("usage_id", "binding_event_id", "ledger_digest"):
            self.assertIsNone(final[key])

    def test_concurrent_collection_commits_only_one_group(self):
        self._confirmed()
        self._write_count(70)
        barrier = Barrier(2)
        original = harness_usage.read_session_ledger

        def read(*args, **kwargs):
            barrier.wait(timeout=5)
            return original(*args, **kwargs)

        def collect():
            conn = storage.connect(self.db)
            try:
                return self._collect(conn)
            finally:
                conn.close()

        with mock.patch.object(harness_usage, "read_session_ledger", side_effect=read):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = [pool.submit(collect) for _ in range(2)]
                self.assertEqual(first.result(), second.result())
        self.assertEqual(len(self._binding_rows()), 1)
        self.assertEqual(len(usage.list_usage(self.conn, self.project.id)), 1)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM events WHERE kind='usage.collection_finalized'"
        ).fetchone()[0], 1)

    def test_failure_after_binding_rolls_back_and_drain_recovers(self):
        self._confirmed()
        self._write_count(70)
        with mock.patch.object(usage, "record_usage", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self._collect()
        self.assertEqual(self._binding_rows(), [])
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())
        drain = harness_usage.drain_terminal_usage
        finals = drain(self.conn, self.project.id, sessions_root=self.root)
        self.assertEqual(json.loads(finals[0].payload_json)["status"], "exact")
        self.assertEqual(drain(self.conn, self.project.id, sessions_root=self.root), ())

    def test_history_and_advisory_are_preserved_but_marker_pins_d2(self):
        self._confirmed()
        self._write_count(40)
        old = harness_usage.parse_codex_rollout(self.path)
        self._bind(ledger_path=str(self.path), ledger_digest=old.ledger_digest)
        usage.record_usage(self.conn, self.project.id, old.to_record(
            task_id=self.task.id, attempt_id=self.attempt.id))
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact", total_tokens=99,
            task_id=self.task.id, attempt_id=self.attempt.id, recorded_at=TS_LAST_ISO))
        self._write_count(70)
        marker = self._collect()
        final = json.loads(marker.payload_json)
        self.assertEqual(final["ledger_digest"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        records = usage.list_usage(self.conn, self.project.id)
        self.assertEqual([r.total_tokens for r in records], [40, 99, 70])
        self.assertIsNone(records[-1].model)
        self.assertEqual(records[-1].usage_id, final["usage_id"])
        self._write_count(80)
        with mock.patch.object(os, "scandir", side_effect=AssertionError):
            self.assertEqual(self._collect(), marker)

    def test_two_candidates_rejected_before_read(self):
        self._confirmed()
        self._write_count(70)
        (self.day / f"rollout-other-{SESSION_ID}.jsonl").touch()
        with mock.patch.object(os, "fdopen", side_effect=AssertionError):
            self._reason("ambiguous_session")

    def test_conflicting_prompt(self):
        self._confirmed(prompt=PARENT_ID)
        self._reason("ambiguous_session")

    def test_parent(self):
        self._confirmed()
        self._write_count(70, session_id=PARENT_ID)
        self._reason("ambiguous_session")

    def test_fork(self):
        self._confirmed()
        self._write_count(70, forked_from=PARENT_ID)
        self._reason("ambiguous_session")

    def test_unrelated_binding(self):
        self._confirmed()
        self._write_count(70)
        self._bind(native_session_id=PARENT_ID)
        self._reason("binding_conflict")

    def test_shared_native_is_refused_before_read(self):
        self._confirmed()
        domain.register_session(self.conn, self.other_attempt.id, "codex",
                                native_session_id=SESSION_ID, pane_id="other")
        with mock.patch.object(os, "scandir", side_effect=AssertionError):
            self._reason("ambiguous_session")

    def test_missing_rollout(self):
        self._confirmed()
        self._reason("ledger_missing")

    def test_unsupported_cloud_reader(self):
        self._confirmed("gemini")
        events.append_event(
            self.conn, "scheduler.cloud_reserved", project_id=self.project.id,
            task_id=self.task.id, attempt_id=self.attempt.id,
            payload_json=json.dumps({"attempt_id": self.attempt.id,
                                     "selection": {"harness": "gemini"}}))
        with mock.patch.object(os, "scandir", side_effect=AssertionError):
            self._reason("reader_unavailable")

    def test_role_locality_and_frozen_fallback_time(self):
        self._confirmed()
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET role='ceo' WHERE name='dev'")
        events.append_event(
            self.conn, "route.decided", project_id=self.project.id,
            task_id=self.task.id, attempt_id=self.attempt.id,
            payload_json=json.dumps({"attempt_id": self.attempt.id,
                                     "catalog_digest": "a" * 64, "locality": "cloud",
                                     "selection": {"harness": "codex"}}))
        self._write_count(70)
        lines = [json.loads(line) for line in self.path.read_text().splitlines()]
        for line in lines:
            del line["timestamp"]
        self.path.write_text("\n".join(json.dumps(line) for line in lines))
        self._collect()
        record, = usage.list_usage(self.conn, self.project.id)
        self.assertEqual((record.role, record.locality), ("ceo", "cloud"))
        self.assertEqual(record.recorded_at, self.clock.now().isoformat())

    def test_bad_line(self):
        self._confirmed()
        self.path.write_text("bad")
        self._reason("ledger_invalid")

    def test_unsupported_local_reader(self):
        self._confirmed("gemini")
        with mock.patch.object(os, "scandir", side_effect=AssertionError):
            final = json.loads(self._collect().payload_json)
        self.assertEqual(final["status"], "not_applicable")
        self.assertEqual(final["reason_code"], "reader_unavailable")

    def test_credential_and_links_rejected_before_open(self):
        self._confirmed()
        auth = self.day / "auth.json"
        auth.touch()
        with mock.patch.object(os, "fdopen", side_effect=AssertionError):
            for path in (auth, self.day / ".." / "04" / self.path.name):
                with self.assertRaises(ValidationError):
                    harness_usage.read_session_ledger("codex", path, sessions_root=self.root)
            os.link(auth, self.path)
            with self.assertRaises(ValidationError):
                harness_usage.read_session_ledger("codex", self.path, sessions_root=self.root)
            self.path.unlink()
            self.path.symlink_to(auth)
            self._reason("ledger_refused")

    def test_change_during_parse(self):
        self._confirmed()
        self._write_count(70)
        parse = harness_usage._parse_handle

        def changing(*args, **kwargs):
            result = parse(*args, **kwargs)
            with self.path.open("a") as stream:
                stream.write("\n")
            return result

        with mock.patch.object(harness_usage, "_parse_handle", side_effect=changing):
            self._reason("ledger_changed")


class AgyWorkerSelectionAndLedgerTests(unittest.TestCase):
    """Routed vs non-routed agy selection derivation, window plumbing, and gate."""

    native = "conv_opaque.agy-01"

    def setUp(self) -> None:
        from datetime import timedelta

        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-agy-harness-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.brain_root = self.root / "brain"
        self.brain_root.mkdir()
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)

        class _StepClock:
            def __init__(self, current: datetime) -> None:
                self.current = current

            def now(self) -> datetime:
                return self.current

            def advance(self, seconds: int) -> None:
                self.current = self.current + timedelta(seconds=seconds)

        self.clock = _StepClock(datetime(2026, 12, 19, 3, 0, 0, tzinfo=timezone.utc))
        self.project = domain.create_project(
            self.conn, "agy-proj", str(self.root), clock=self.clock)
        task = domain.create_task(
            self.conn, self.project.id, "agy usage", clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        self.attempt = domain.create_attempt(
            self.conn, self.task.id, expected_version=self.task.version,
            clock=self.clock)

    def _managed_terminal(self, *, agent_args: list[str],
                          route_selection: dict[str, str] | None = None,
                          include_argv: bool = True):
        from teamcraft import leader, runtime_adapter

        state = {
            "team_id": "team-agy",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-agy"},
            "created_at": 1,
            "members": {
                "dev": {
                    "name": "dev", "role": "developer",
                    "responsibility": "usage", "kind": "agy",
                    "task": "agy usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term", "agent_session": None,
                    "agent_args": list(agent_args), "phase": "start_requested",
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id),
            "agy-test", ttl_seconds=600, clock=self.clock)
        claim = dict(
            team_id="team-agy", member="dev", task_id=self.task.id,
            attempt_id=self.attempt.id, lease=lease, clock=self.clock)
        start_payload: dict[str, object] = {}
        if include_argv:
            argv = ["agent", "start", "dev", "--kind", "agy", "--pane", "pane"]
            if agent_args:
                argv.extend(["--", *agent_args])
            start_payload["argv"] = argv
        start = runtime_adapter.stage_claim(
            self.conn, stage="agent.start", payload=start_payload, **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(
            self.conn, start.id, lease=lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        if route_selection is not None:
            decision = {"selection": route_selection}
            events.append_event(
                self.conn, "route.decided", project_id=self.project.id,
                task_id=self.task.id, attempt_id=self.attempt.id,
                event_id="agy-route-" + self.attempt.id,
                payload_json=json.dumps({
                    "attempt_id": self.attempt.id,
                    "selection": route_selection,
                    "decision": decision,
                    "decision_digest": harness_usage._digest(decision),
                    "catalog_digest": "c" * 64,
                    "locality": "cloud",
                }), clock=self.clock)
        prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt",
            payload={"wait": False, "timeout_ms": 30000}, **claim)
        runtime_adapter.record_prompt_delivery(
            self.conn, prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(
            self.conn, prompt.id, lease=lease,
            evidence={**coords, "transport": "submitted", "agent_session": None},
            clock=self.clock)
        self.assertEqual(
            runtime_adapter.record_worker_native(
                self.conn, self.project.id, attempt_id=self.attempt.id,
                command_id=prompt.id,
                agent={
                    **coords, "name": "dev", "agent": "agy",
                    "agent_session": {
                        "agent": "agy", "kind": "id",
                        "value": self.native,
                        "source": "herdr:antigravity_cli",
                    },
                },
                outcome="verified", lease=lease, clock=self.clock),
            "verified")
        self.clock.advance(600)
        domain.transition_attempt(
            self.conn, self.attempt.id, "finish", clock=self.clock)
        return domain.get_attempt(self.conn, self.attempt.id)

    def _write_transcript(self, rows: list[dict[str, object]]) -> Path:
        path = (self.brain_root / self.native
                / ".system_generated" / "logs" / "transcript.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(item) + "\n" for item in rows),
            encoding="utf-8")
        return path

    def test_non_routed_agy_derives_selection_for_binding_identity_and_ledger(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"])
        expected = {
            "harness": "agy", "provider": "google",
            "model": "gemini-4-neon-high",
        }
        binding = harness_usage._worker_binding(
            self.conn, self.project.id, attempt)
        self.assertEqual(binding.selection, expected)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.selection, expected)
        self.assertEqual(identity.started_at, attempt.started_at)
        self.assertEqual(identity.finished_at, attempt.finished_at)

        with mock.patch.object(
            agy_usage, "read_agy_session",
            return_value=agy_usage._unavailable("reader_unavailable"),
        ) as reader:
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        reader.assert_called_once_with(
            self.native, started_at=attempt.started_at,
            finished_at=attempt.finished_at, selection=expected)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("unavailable", "reader_unavailable"))

    def test_non_routed_agy_accepts_equals_form_and_empty_args_without_guessing(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(
            agent_args=["--model=gemini-helium-medium"])
        expected = {
            "harness": "agy", "provider": "google",
            "model": "gemini-helium-medium",
        }
        self.assertEqual(
            harness_usage._worker_binding(
                self.conn, self.project.id, attempt).selection,
            expected)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.selection, expected)

    def test_non_routed_agy_accepts_model_with_optional_no_server(self):
        expected = {
            "harness": "agy", "provider": "google",
            "model": "gemini-4-neon-high",
        }
        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high", "--no-server"],
            include_argv=False)
        for args in (
            ["--model", "gemini-4-neon-high"],
            ["--model", "gemini-4-neon-high", "--no-server"],
            ["--no-server", "--model", "gemini-4-neon-high"],
            ["--model=gemini-4-neon-high", "--no-server"],
            ["--no-server", "--model=gemini-4-neon-high"],
        ):
            with self.subTest(args=args):
                with storage.transaction(self.conn):
                    self.conn.execute(
                        "UPDATE members SET agent_args_json=? WHERE name='dev'",
                        (json.dumps(args),))
                binding = harness_usage._worker_binding(
                    self.conn, self.project.id, attempt)
                self.assertEqual(binding.selection, expected)
                identity = harness_usage._identity(
                    self.conn, self.project.id, attempt, clock=self.clock)
                self.assertIsNone(identity.reason)
                self.assertEqual(identity.selection, expected)

    def test_non_routed_agy_no_server_only_keeps_selection_none_and_fails_closed(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(agent_args=["--no-server"])
        binding = harness_usage._worker_binding(
            self.conn, self.project.id, attempt)
        self.assertIsNone(binding.selection)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertIsNone(identity.selection)
        self._write_transcript([{
            "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
            "created_at": "2026-12-19T03:02:00Z",
            "model": "gemini-4-neon-high",
            "input_tokens": 10, "cache_read_tokens": 2, "output_tokens": 3,
        }])
        with mock.patch.object(agy_usage, "default_agy_brain_root",
                               return_value=self.brain_root):
            result = harness_usage._agy_worker_ledger(identity, self.root)
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_refused")

    def test_non_routed_agy_empty_args_keeps_selection_none_and_fails_closed(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(agent_args=[])
        binding = harness_usage._worker_binding(
            self.conn, self.project.id, attempt)
        self.assertIsNone(binding.selection)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertIsNone(identity.selection)
        self._write_transcript([{
            "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
            "created_at": "2026-12-19T03:02:00Z",
            "model": "gemini-4-neon-high",
            "input_tokens": 10, "cache_read_tokens": 2, "output_tokens": 3,
        }])
        with mock.patch.object(agy_usage, "default_agy_brain_root",
                               return_value=self.brain_root):
            result = harness_usage._agy_worker_ledger(identity, self.root)
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_refused")

    def test_routed_agy_precedence_rejects_conflicting_or_mutated_args(self):
        routed = {
            "harness": "agy", "provider": "google",
            "model": "gemini-4-neon-high",
        }
        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"],
            route_selection=routed, include_argv=False)
        self.assertEqual(
            harness_usage._worker_binding(
                self.conn, self.project.id, attempt).selection,
            routed)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.selection, routed)
        self.assertEqual(identity.locality, "cloud")

        for mutated in (
            ["--model", "gemini-helium-medium"],
            ["--model=gemini-4-neon-high"],
            ["--model", "gemini-4-neon-high", "--no-server"],
            ["--model", "gemini-4-neon-high", "--resume", "conv-old"],
            [],
        ):
            with self.subTest(mutated=mutated):
                with storage.transaction(self.conn):
                    self.conn.execute(
                        "UPDATE members SET agent_args_json=? WHERE name='dev'",
                        (json.dumps(mutated),))
                with self.assertRaises(ValueError):
                    harness_usage._worker_binding(
                        self.conn, self.project.id, attempt)
                self.assertEqual(
                    harness_usage._identity(
                        self.conn, self.project.id, attempt,
                        clock=self.clock).reason,
                    "ambiguous_session")

    def test_non_routed_agy_rejects_conflicting_ambiguous_or_unsafe_args(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"], include_argv=False)
        bad_args = [
            ["--model", "gemini-4-neon-high", "--model", "gemini-helium-medium"],
            ["--model=gemini-4-neon-high", "--model=gemini-helium-medium"],
            ["--model", "gemini-4-neon-high", "--model=gemini-4-neon-high", "--no-server"],
            ["--no-server", "--no-server"],
            ["--model", "gemini-4-neon-high", "--no-server", "--no-server"],
            ["--model=gemini-4-neon-high", "--no-server", "--no-server"],
            ["--model", "gemini-4-neon-high", "--no-server=true"],
            ["--model", "--no-server"],
            ["--model", "gemini-4-neon-high", "--no-server", "--unknown"],
            ["--model", "gemini-4-neon-high", "--resume", "other"],
            ["--model", "gemini-4-neon-high", "--continue"],
            ["--model", "gemini-4-neon-high", "--effort", "high"],
            ["--model", "gemini-4-neon-high", "--mode", "auto"],
            ["--model", "gpt-5"],
            ["--model", "../escape"],
            ["--model", ""],
            ["--model"],
            ["--model="],
            ["-m", "gemini-4-neon-high"],
            ["--resume", "conv-1"],
            ["--dangerously-skip-permissions"],
        ]
        for args in bad_args:
            with self.subTest(args=args):
                with storage.transaction(self.conn):
                    self.conn.execute(
                        "UPDATE members SET agent_args_json=? WHERE name='dev'",
                        (json.dumps(args),))
                with self.assertRaises(ValueError):
                    harness_usage._worker_binding(
                        self.conn, self.project.id, attempt)
                self.assertEqual(
                    harness_usage._identity(
                        self.conn, self.project.id, attempt,
                        clock=self.clock).reason,
                    "ambiguous_session")
        with mock.patch.object(
            agy_usage, "read_agy_session", side_effect=AssertionError,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("unavailable", "ambiguous_session"))

    def test_gated_production_reader_stays_closed_with_null_usage_and_cost(self):
        from teamcraft import agy_usage
        from teamcraft.query import QueryService

        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"])
        self._write_transcript([{
            "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
            "created_at": "2026-12-19T03:02:00Z",
            "model": "gemini-4-neon-high",
            "input_tokens": 100, "cache_read_tokens": 20, "output_tokens": 30,
        }])
        with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False), \
                mock.patch.object(agy_usage, "default_agy_brain_root",
                                  return_value=self.brain_root):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("unavailable", "reader_unavailable"))
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())
        strict = usage.strict_task_records(
            self.conn, self.project.id, self.task.id)
        self.assertEqual(len(strict), 1)
        self.assertEqual(strict[0].precision, "unavailable")
        self.assertEqual(strict[0].harness, "agy")
        self.assertEqual(strict[0].provider, "google")
        self.assertEqual(strict[0].model, "gemini-4-neon-high")
        self.assertEqual(strict[0].locality, "cloud")
        self.assertIsNone(strict[0].total_tokens)
        self.assertIsNone(strict[0].cost_microunits)
        view = QueryService(self.db).get_task_usage(self.task.id)
        self.assertIsNone(
            view["totals"]["dimensions"]["total_tokens"]["known_sum"])
        self.assertEqual(view["items"][0]["locality_label"], "cloud")
        self.assertEqual(view["items"][0]["harness"], "agy")
        self.assertEqual(view["items"][0]["provider"], "google")
        self.assertEqual(view["items"][0]["model"], "gemini-4-neon-high")
        self.assertIsNone(
            view["items"][0]["quantities"]["cost_microunits"]["value"])

    def test_gate_patched_agy_worker_ledger_collects_windowed_usage_with_null_price(self):
        from teamcraft import agy_usage, model_prices
        from teamcraft.query import QueryService

        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"])
        self._write_transcript([
            {
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T02:59:00Z",
                "model": "gemini-helium-medium",
                "input_tokens": 999, "cache_read_tokens": 0, "output_tokens": 999,
            },
            {
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T03:02:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 100, "cache_read_tokens": 25, "output_tokens": 40,
            },
            {
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T03:15:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 500, "cache_read_tokens": 0, "output_tokens": 500,
            },
        ])
        with mock.patch.object(agy_usage, "default_agy_brain_root",
                               return_value=self.brain_root):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("exact", "collected"))
        record, = usage.strict_task_records(
            self.conn, self.project.id, self.task.id)
        self.assertEqual(record.harness, "agy")
        self.assertEqual(record.provider, "google")
        self.assertEqual(record.model, "gemini-4-neon-high")
        self.assertEqual(record.locality, "cloud")
        self.assertEqual(record.input_tokens, 100)
        self.assertEqual(record.cache_tokens, 25)
        self.assertEqual(record.output_tokens, 40)
        self.assertEqual(record.total_tokens, 140)
        self.assertIsNone(record.cost_microunits)
        neon = model_prices.default_price_snapshot("gemini-4-neon-high")
        self.assertIsNotNone(neon)
        assert neon is not None
        self.assertEqual(
            dict(neon.rates),
            {"input": 3_000_000, "output": 15_000_000, "cache": 150_000})
        self.assertIsNone(
            model_prices.default_price_snapshot("gemini-pro-orchestrator"))
        self.assertIsNone(
            model_prices.default_price_snapshot("gemini-pro-orchestrator-neon"))
        view = QueryService(self.db).get_task_usage(self.task.id)
        self.assertEqual(
            view["totals"]["dimensions"]["total_tokens"]["known_sum"], 140)
        self.assertIsNone(
            view["totals"]["dimensions"]["cost_microunits"]["known_sum"])
        self.assertEqual(view["items"][0]["locality_label"], "cloud")
        self.assertIsNone(view["items"][0]["price_version"])

    def test_gate_patched_routed_agy_rejects_mismatched_transcript_model(self):
        from teamcraft import agy_usage

        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        routed = {
            "harness": "agy", "provider": "google",
            "model": "gemini-4-neon-high",
        }
        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"],
            route_selection=routed)
        self._write_transcript([{
            "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
            "created_at": "2026-12-19T03:02:00Z",
            "model": "gemini-helium-medium",
            "input_tokens": 10, "cache_read_tokens": 0, "output_tokens": 5,
        }])
        with mock.patch.object(agy_usage, "default_agy_brain_root",
                               return_value=self.brain_root):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("unavailable", "ambiguous_session"))
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

    def test_worktree_backed_agy_identity_accepted_and_collects_raw_sums(self):
        from teamcraft import agy_usage

        attempt = self._managed_terminal(
            agent_args=["--model", "gemini-4-neon-high"])
        worktree = str(self.root / ".teamcraft" / "worktrees" / attempt.id)
        for bad_worktree in (
            ".teamcraft/worktrees/relative",
            "",
            str(self.root / ".." / "escape"),
        ):
            with self.subTest(bad_worktree=bad_worktree):
                with storage.transaction(self.conn):
                    self.conn.execute(
                        "UPDATE attempts SET worktree_path=? WHERE id=?",
                        (bad_worktree, attempt.id))
                bad_attempt = domain.get_attempt(self.conn, attempt.id)
                self.assertEqual(
                    harness_usage._identity(
                        self.conn, self.project.id, bad_attempt,
                        clock=self.clock).reason,
                    "ambiguous_session")

        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE attempts SET worktree_path=? WHERE id=?",
                (worktree, attempt.id))
        wt_attempt = domain.get_attempt(self.conn, attempt.id)
        self.assertEqual(wt_attempt.worktree_path, worktree)
        self.assertNotEqual(wt_attempt.worktree_path, self.project.repo_path)
        identity = harness_usage._identity(
            self.conn, self.project.id, wt_attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.native, self.native)

        self._write_transcript([
            {
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T03:01:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 12475, "cache_read_tokens": 10175,
                "output_tokens": 906,
            },
            {
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T03:03:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 20000, "cache_read_tokens": 20000,
                "output_tokens": 1000,
            },
        ])
        with mock.patch.object(agy_usage, "default_agy_brain_root",
                               return_value=self.brain_root):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(
            (payload["status"], payload["reason_code"]),
            ("exact", "collected"))
        record, = usage.strict_task_records(
            self.conn, self.project.id, self.task.id)
        self.assertEqual(record.input_tokens, 32475)
        self.assertEqual(record.cache_tokens, 30175)
        self.assertEqual(record.output_tokens, 1906)
        self.assertEqual(record.total_tokens, 34381)

    def test_agy_in_window_error_and_running_rows_seal_ledger_invalid(self):
        from teamcraft import agy_usage

        for bad_status in ("ERROR", "RUNNING"):
            with self.subTest(status=bad_status):
                self.setUp()
                attempt = self._managed_terminal(
                    agent_args=["--model", "gemini-4-neon-high"])
                self._write_transcript([
                    {
                        "type": "PLANNER_RESPONSE", "source": "MODEL",
                        "status": "DONE", "created_at": "2026-12-19T03:01:00Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 10, "cache_read_tokens": 2,
                        "output_tokens": 5,
                    },
                    {
                        "type": "PLANNER_RESPONSE", "source": "MODEL",
                        "status": bad_status, "created_at": "2026-12-19T03:02:00Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 10, "cache_read_tokens": 2,
                        "output_tokens": 5,
                    },
                ])
                with mock.patch.object(agy_usage, "default_agy_brain_root",
                                       return_value=self.brain_root):
                    final = harness_usage.collect_terminal_usage(
                        self.conn, self.project.id, attempt.id,
                        sessions_root=self.root, clock=self.clock)
                payload = json.loads(final.payload_json)
                self.assertEqual(
                    (payload["status"], payload["reason_code"]),
                    ("unavailable", "ledger_invalid"))
                self.assertEqual(usage.list_usage(self.conn, self.project.id), ())


if __name__ == "__main__":
    unittest.main()
