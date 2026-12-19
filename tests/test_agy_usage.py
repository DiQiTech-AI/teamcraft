from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from teamcraft import agy_usage


SESSION = "00000000-0000-4000-8000-000000000001"
START = "2026-12-19T03:00:00Z"
FINISH = "2026-12-19T03:10:00Z"
SELECTION = {"model": "gemini-4-neon-high"}


def row(**changes):
    value = {
        "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
        "created_at": "2026-12-19T03:01:23Z",
        "model": "gemini-4-neon-high", "input_tokens": 10,
        "cache_read_tokens": 3, "output_tokens": 2,
        "content": "private", "thinking": "private", "tool_calls": ["private"],
    }
    value.update(changes)
    return value


class AgyUsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agy-usage-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.path = (self.root / SESSION
                     / ".system_generated/logs/transcript.jsonl")
        self.path.parent.mkdir(parents=True)

    def write(self, rows):
        self.path.write_text(
            "".join(json.dumps(item) + "\n" for item in rows),
            encoding="utf-8")

    def read(self, **limits):
        return agy_usage.read_agy_session(
            SESSION, brain_root=self.root, started_at=START,
            finished_at=FINISH, selection=SELECTION, **limits)

    def test_production_gate_is_open_and_kill_switch_fails_closed(self):
        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)
        with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
            result = agy_usage.read_agy_session(SESSION, brain_root=self.root)
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "reader_unavailable")

    def test_valid_rows_aggregate_only_numeric_metadata(self):
        self.write([
            {"type": "USER", "content": "ignored"},
            row(),
            row(created_at="2026-12-19T02:59:00Z",
                model="gemini-3.8-flash", status="ERROR", error_code=99),
            row(created_at="2026-12-19T03:02:23Z", input_tokens=4,
                cache_read_tokens=1, output_tokens=5,
                truncated_fields=["content", "thinking", "tool_calls"]),
        ])
        result = self.read()
        self.assertTrue(result.available)
        self.assertEqual(result.session_id, SESSION)
        self.assertEqual(result.provider, "google")
        self.assertEqual(result.model, "gemini-4-neon-high")
        self.assertEqual(result.input_tokens, 14)
        self.assertEqual(result.cached_input_tokens, 4)
        self.assertEqual(result.output_tokens, 7)
        self.assertEqual(result.total_tokens, 21)
        self.assertIsNone(result.cache_write_input_tokens)
        self.assertIsNone(result.reasoning_output_tokens)
        self.assertEqual(result.response_count, 2)
        self.assertRegex(result.ledger_digest or "", r"^[0-9a-f]{64}$")
        self.assertEqual(result.attested_response_at,
                         "2026-12-19T03:02:23+00:00")
        self.assertNotIn("private", repr(result))

    def test_done_transcript_raw_sums_exclude_cache_from_input_and_total(self):
        # Matches verified headless CLI reconciliation:
        # input_tokens=32475, cache_read_tokens=30175, output_tokens=1906,
        # total_tokens=34381 (input + output; cache_read is a separate additive
        # cost dimension).
        self.write([
            row(created_at="2026-12-19T03:01:00Z",
                input_tokens=12475, cache_read_tokens=10175, output_tokens=906),
            row(created_at="2026-12-19T03:02:00Z",
                input_tokens=20000, cache_read_tokens=20000, output_tokens=1000),
        ])
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.input_tokens, 32475)
        self.assertEqual(result.cached_input_tokens, 30175)
        self.assertEqual(result.output_tokens, 1906)
        self.assertEqual(result.total_tokens, 34381)
        self.assertIsNone(result.cache_write_input_tokens)
        self.assertIsNone(result.reasoning_output_tokens)
        self.assertEqual(result.response_count, 2)
        record = result.to_record(task_id="t-1", attempt_id="a-1")
        self.assertEqual(record.input_tokens, 32475)
        self.assertEqual(record.cache_tokens, 30175)
        self.assertEqual(record.output_tokens, 1906)
        self.assertEqual(record.total_tokens, 34381)

        # Clean zero-cache run matching headless CLI verification.
        self.write([
            row(created_at="2026-12-19T03:03:00Z",
                input_tokens=10529, cache_read_tokens=0, output_tokens=28),
        ])
        clean = self.read()
        self.assertTrue(clean.available, clean.reason)
        self.assertEqual(clean.input_tokens, 10529)
        self.assertEqual(clean.cached_input_tokens, 0)
        self.assertEqual(clean.output_tokens, 28)
        self.assertEqual(clean.total_tokens, 10557)
        self.assertIsNone(clean.cache_write_input_tokens)
        self.assertIsNone(clean.reasoning_output_tokens)

    def test_missing_invalid_and_multiple_model_transcripts_fail_closed(self):
        self.assertEqual(self.read().reason, "ledger_missing")
        cases = [
            (row(status="RUNNING"), "ledger_invalid"),
            (row(status="ERROR"), "ledger_invalid"),
            (row(input_tokens=-1), "ledger_invalid"),
            (row(input_tokens=True), "ledger_invalid"),
            (row(input_tokens=1.5), "ledger_invalid"),
            (row(error="failed"), "ledger_invalid"),
            (row(error_code=True), "ledger_invalid"),
            (row(error_code=1), "ledger_invalid"),
            (row(exit_code=True), "ledger_invalid"),
            (row(exit_code=1), "ledger_invalid"),
            (row(step_index=True), "ledger_invalid"),
            (row(step_index=-1), "ledger_invalid"),
            (row(truncated_fields=["model"]), "ledger_invalid"),
        ]
        for invalid, reason in cases:
            with self.subTest(invalid=invalid):
                self.write([invalid])
                result = self.read()
                self.assertFalse(result.available)
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.total_tokens)
        self.write([row(step_index=2), row(step_index=1)])
        self.assertEqual(self.read().reason, "ledger_invalid")
        for bad_status in ("ERROR", "RUNNING"):
            with self.subTest(mixed_status=bad_status):
                self.write([
                    row(created_at="2026-12-19T03:01:00Z", status="DONE"),
                    row(created_at="2026-12-19T03:02:00Z", status=bad_status),
                ])
                mixed = self.read()
                self.assertFalse(mixed.available)
                self.assertEqual(mixed.reason, "ledger_invalid")
                self.assertIsNone(mixed.total_tokens)
        self.write([row(), row(model="gemini-3.8-flash")])
        self.assertEqual(self.read().reason, "multiple_models")
        self.write([row(error_code=0, exit_code=0, step_index=1)])
        self.assertTrue(self.read().available)

    def test_duplicate_keys_invalid_json_and_empty_usage_fail_closed(self):
        self.path.write_text(
            '{"type":"PLANNER_RESPONSE","type":"PLANNER_RESPONSE"}\n',
            encoding="utf-8")
        self.assertEqual(self.read().reason, "ledger_invalid")
        self.path.write_bytes(b"{bad json}\n")
        self.assertEqual(self.read().reason, "ledger_invalid")
        self.write([{"type": "USER", "content": "ignored"}])
        self.assertEqual(self.read().reason, "ledger_unattributed")

    def test_symlink_hardlink_and_bounds_are_refused(self):
        outside = self.root / "outside.jsonl"
        outside.write_text(json.dumps(row()) + "\n", encoding="utf-8")
        self.path.symlink_to(outside)
        self.assertEqual(self.read().reason, "ledger_refused")
        self.path.unlink()
        os.link(outside, self.path)
        self.assertEqual(self.read().reason, "ledger_refused")
        self.path.unlink()
        self.write([row()])
        self.assertEqual(self.read(max_bytes=1).reason, "ledger_invalid")
        self.assertEqual(self.read(max_lines=1, max_line_bytes=5).reason,
                         "ledger_invalid")

    def test_strict_id_and_attestation_path_shape(self):
        refused = agy_usage.read_agy_session(
            "../" + SESSION, brain_root=self.root)
        short = agy_usage.read_agy_attestation(
            self.root / "transcript.jsonl", brain_root=self.root)
        credential = agy_usage.read_agy_session(
            SESSION, brain_root=self.root / "auth.json",
            started_at=START, finished_at=FINISH, selection=SELECTION)
        self.assertEqual(refused.reason, "ledger_refused")
        self.assertEqual(short.reason, "ledger_refused")
        self.assertEqual(credential.reason, "ledger_refused")

    def test_attestation_obeys_gate_then_reads_exact_layout(self):
        self.write([row()])
        with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
            closed = agy_usage.read_agy_attestation(
                self.path, brain_root=self.root)
        self.assertEqual(closed.reason, "reader_unavailable")
        result = agy_usage.read_agy_attestation(
            self.path, brain_root=self.root, started_at=START,
            finished_at=FINISH, selection=SELECTION)
        self.assertTrue(result.available)
        self.assertEqual(result.attested_model, "gemini-4-neon-high")
        self.assertEqual(result.input_tokens, 10)
        self.assertEqual(result.cached_input_tokens, 3)
        self.assertEqual(result.output_tokens, 2)
        self.assertEqual(result.total_tokens, 12)

    def test_opaque_safe_conversation_id_and_refused_components(self):
        self.write([row()])
        opaque = self.root / "conversation_abc-123"
        opaque_transcript = opaque / ".system_generated/logs/transcript.jsonl"
        opaque_transcript.parent.mkdir(parents=True)
        opaque_transcript.write_text(json.dumps(row()) + "\n", encoding="utf-8")
        result = agy_usage.read_agy_session(
            "conversation_abc-123", brain_root=self.root,
            started_at=START, finished_at=FINISH, selection=SELECTION)
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.session_id, "conversation_abc-123")
        for bad in ("..", ".", "a/b", "", "a\\b"):
            self.assertEqual(
                agy_usage.read_agy_session(
                    bad, brain_root=self.root, started_at=START,
                    finished_at=FINISH, selection=SELECTION).reason,
                "ledger_refused", bad)

    def test_selection_and_attempt_window_are_mandatory(self):
        self.write([row()])
        missing = agy_usage.read_agy_session(SESSION, brain_root=self.root)
        wrong = agy_usage.read_agy_session(
            SESSION, brain_root=self.root, started_at=START,
            finished_at=FINISH, selection={"model": "gemini-3.8-flash"})
        self.assertEqual(missing.reason, "ledger_refused")
        self.assertEqual(wrong.reason, "ambiguous_session")

    def test_file_mutation_during_read_fails_closed(self):
        self.write([row()])
        original = agy_usage._parse_handle

        def mutate(stream, *args, **kwargs):
            result = original(stream, *args, **kwargs)
            with self.path.open("ab") as target:
                target.write(b"\n")
            return result

        with mock.patch.object(agy_usage, "_parse_handle", side_effect=mutate):
            result = agy_usage.read_agy_session(
                SESSION, brain_root=self.root, started_at=START,
                finished_at=FINISH, selection=SELECTION)
        self.assertEqual(result.reason, "ledger_changed")

    def test_session_path_crosscheck_and_relative_attestation_refusal(self):
        self.write([row()])
        wrong_path = (self.root / "other-conversation"
                      / ".system_generated/logs/transcript.jsonl")
        self.assertEqual(
            agy_usage.read_agy_session(
                SESSION, brain_root=self.root, session_path=wrong_path,
                started_at=START, finished_at=FINISH, selection=SELECTION).reason,
            "ledger_refused")
        self.assertEqual(
            agy_usage.read_agy_attestation(
                Path(SESSION) / ".system_generated/logs/transcript.jsonl",
                brain_root=Path(".")).reason,
            "ledger_refused")
        ok = agy_usage.read_agy_session(
            SESSION, brain_root=self.root, session_path=self.path,
            started_at=START, finished_at=FINISH, selection=SELECTION)
        conflict = agy_usage.read_agy_session(
            SESSION, brain_root=self.root, session_path=wrong_path,
            started_at=START, finished_at=FINISH, selection=SELECTION)
        self.assertTrue(ok.available, ok.reason)
        self.assertEqual(conflict.reason, "ledger_refused")

    def test_to_record_projects_exact_and_unavailable_with_null_cost(self):
        from teamcraft.errors import ValidationError

        self.write([row()])
        exact = self.read()
        record = exact.to_record(task_id="t-1", attempt_id="a-1")
        self.assertEqual(record.harness, "agy")
        self.assertEqual(record.provider, "google")
        self.assertEqual(record.model, "gemini-4-neon-high")
        self.assertEqual(record.precision, "exact")
        self.assertEqual(record.input_tokens, 10)
        self.assertEqual(record.cache_tokens, 3)
        self.assertEqual(record.output_tokens, 2)
        self.assertEqual(record.total_tokens, 12)
        self.assertIsNone(record.cost_microunits)
        self.assertIsNone(record.currency)
        self.assertIsNone(record.price_version)

        with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
            closed = agy_usage.read_agy_session(SESSION, brain_root=self.root)
        with self.assertRaises(ValidationError):
            closed.to_record()
        unavailable = closed.to_record(recorded_at=FINISH)
        self.assertEqual(unavailable.precision, "unavailable")
        self.assertEqual(unavailable.harness, "agy")
        self.assertIsNone(unavailable.total_tokens)
        self.assertIsNone(unavailable.cost_microunits)


if __name__ == "__main__":
    unittest.main()
