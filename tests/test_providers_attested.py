"""B1 cloud attestation acceptance coverage."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import dispatch_routing as routing, domain, experiment, providers, storage
from teamcraft.errors import ConflictError, ValidationError


SESSION = "11111111-2222-3333-4444-555555555555"
T = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


class FixedClock:
    def __init__(self, value):
        self.value = value

    def now(self):
        return self.value


def usage_line(stamp=T.isoformat()):
    return {"timestamp": stamp, "type": "token_usage_record", "payload": {
        "usage": {"input_tokens": 1, "cached_input_tokens": 0,
                  "cache_write_input_tokens": 0, "output_tokens": 2,
                  "reasoning_output_tokens": 0, "total_tokens": 3}}}


class AttestedProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-attested-")
        self.addCleanup(self.tmp.cleanup)
        # /var is a symlink to /private/var on macOS.  The safety reader
        # intentionally refuses symlink path components, including this one.
        self.root = Path(self.tmp.name).resolve()
        self.sessions = self.root / "sessions"
        self.path = self.sessions / "2026" / "12" / "14" / f"rollout-test-{SESSION}.jsonl"
        self.path.parent.mkdir(parents=True)
        self.clock = FixedClock(T)
        self.db = self.root / "db.sqlite"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(self.conn, "attested", str(self.root), clock=self.clock)

    def write(self, *, provider="openai", model="gpt-6", fork=None, response_time=T.isoformat(), extra=()):
        meta = {"id": SESSION, "session_id": SESSION, "model_provider": provider}
        if fork:
            meta["forked_from_id"] = fork
        lines = [
            {"timestamp": (T - timedelta(seconds=2)).isoformat(), "type": "session_meta", "payload": meta},
            {"timestamp": (T - timedelta(seconds=1)).isoformat(), "type": "turn_context", "payload": {"model": model}},
            usage_line(response_time), *extra,
        ]
        self.path.write_text("".join(json.dumps(item) + "\n" for item in lines), encoding="utf-8")

    def probe(self, **kwargs):
        return providers.probe_attested_provider("codex", "openai", ledger_path=self.path,
            sessions_root=self.sessions, clock=self.clock, **kwargs)

    def test_complete_response_has_shape_and_deduplicates(self):
        self.write(extra=({"timestamp": (T + timedelta(hours=1)).isoformat(), "type": "response_item", "payload": {}},))
        snapshot = self.probe()
        self.assertEqual(snapshot.entity_type, "provider")
        self.assertEqual(snapshot.name, "openai")
        self.assertEqual(snapshot.provider, "openai")
        self.assertIsNone(snapshot.version)
        self.assertEqual(snapshot.models, ("gpt-6",))
        self.assertEqual(snapshot.discovery, {"model_catalog": "unknown", "session_ledger": "supported"})
        self.assertEqual(snapshot.capabilities, {"inference_request": "supported", "event_stream": "unknown", "prompt_ack": "unknown"})
        self.assertEqual((snapshot.health, snapshot.reason_code), ("healthy", "ledger_attested"))
        self.assertEqual(snapshot.observed_at, T.isoformat())
        self.assertEqual(snapshot.valid_until, (T + timedelta(seconds=300)).isoformat())
        one = providers.record_capability_probe(self.conn, self.project.id, snapshot)
        self.assertEqual(snapshot.source, "harness_ledger/codex/" +
                         hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.clock.value += timedelta(hours=1)
        renewed = self.probe()
        self.assertEqual(renewed, snapshot)
        self.assertEqual(renewed.effective_health(now=self.clock.value)["status"], "stale")
        two = providers.record_capability_probe(self.conn, self.project.id, renewed)
        for query in ("SELECT COUNT(*) FROM attempts",
                      "SELECT COUNT(*) FROM events WHERE kind='usage.recorded'"):
            self.assertEqual(self.conn.execute(query).fetchone()[0], 0)
        self.assertEqual(one.event_id, two.event_id)
        self.assertEqual(self.conn.execute("select count(*) from events where kind=?", (providers.CAPABILITY_PROBE_EVENT,)).fetchone()[0], 1)

    def test_non_attestable_variants_stay_unknown(self):
        for changes in (
            {"provider": "anthropic"}, {"model": ""}, {"fork": SESSION},
            {"response_time": (T + timedelta(seconds=1)).isoformat()},
        ):
            self.write(**changes)
            snapshot = self.probe()
            self.assertNotEqual(snapshot.health, "healthy", changes)
        self.write(extra=({"timestamp": T.isoformat(), "type": "turn_context", "payload": {"model": "other"}}, usage_line()))
        self.assertNotEqual(self.probe().health, "healthy")

    @mock.patch("os.open", side_effect=AssertionError)
    def test_validation_and_reserved_reader_semantics(self, opened):
        for seconds in (True, 0, 301, 1.5):
            with self.assertRaises(ValidationError):
                self.probe(ttl_seconds=seconds)
        with self.assertRaises(ValidationError):
            providers.probe_attested_provider("codex", "anthropic", ledger_path=self.path,
                sessions_root=self.sessions, clock=self.clock)
        for pair in (("other", "openai"), ("opencode", ""), ("opencode", "omlx"),
                     ("opencode", "omlx-inference"), ("claude", "openai")):
            with self.assertRaises(ValidationError):
                providers.probe_attested_provider(*pair, ledger_path=self.path,
                    sessions_root=self.sessions, clock=self.clock)
        for harness, provider in (("claude", "anthropic"), ("opencode", "anything")):
            result = providers.probe_attested_provider(harness, provider, ledger_path=self.path,
                sessions_root=self.sessions, clock=self.clock)
            self.assertEqual((result.health, result.reason_code), ("unsupported", "reader_unavailable"))

    @mock.patch("os.fdopen", side_effect=AssertionError)
    def test_credential_and_symlink_paths_are_refused(self, opened):
        bad = self.sessions / "2026" / "12" / "14" / "token.json"
        with self.assertRaises(ValidationError):
            providers.probe_attested_provider("codex", "openai", ledger_path=bad,
                sessions_root=self.sessions, clock=self.clock)
        self.write()
        linked = self.path.with_name("rollout-test-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.jsonl")
        linked.symlink_to(self.path)
        with self.assertRaises(ValidationError):
            providers.probe_attested_provider("codex", "openai", ledger_path=linked,
                sessions_root=self.sessions, clock=self.clock)

    def register(self, snapshot):
        providers.record_capability_probe(self.conn, self.project.id, snapshot)
        return snapshot

    def attempt(self):
        task = domain.create_task(self.conn, self.project.id, "route", clock=self.clock)
        task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied",
                                       expected_version=task.version, clock=self.clock)
        return domain.create_attempt(self.conn, task.id, expected_version=task.version,
                                     clock=self.clock)

    def harness(self):
        return self.register(providers.probe_harness(
            "codex", self.root, clock=self.clock, ttl_seconds=600,
            runner=lambda *args: (0, "codex 1.0")))

    def decide(self, locality="cloud", model="gpt-6"):
        entry = routing.CatalogEntry("codex", "openai", model, locality, 3, 0)
        return routing.decide(self.conn, self.project.id, catalog=[entry], now=self.clock.now())

    def test_boundary_and_replay(self):
        harness = self.harness()
        with self.assertRaises(routing.RouteUnavailable):
            self.decide()
        self.write()
        provider = self.register(self.probe())
        attempt = self.attempt()
        self.clock.value += timedelta(seconds=300)
        outcome = self.decide()
        self.assertEqual(outcome.locality, "cloud")
        event = routing.commit(self.conn, attempt.id, outcome, clock=self.clock)
        self.assertEqual(json.loads(event.payload_json)["locality"], "cloud")
        self.assertEqual(routing.commit(self.conn, attempt.id, outcome, clock=self.clock), event)
        self.write(extra=(usage_line(self.clock.now().isoformat()),))
        replacement = self.probe()
        self.assertEqual(replacement.observed_at, self.clock.now().isoformat())
        for change in (dict(provider=replacement), dict(locality="local"),
                       dict(catalog_digest="a"*64), dict(harness=replace(harness, version="2"))):
            with self.assertRaises(ConflictError):
                routing.commit(self.conn, attempt.id, replace(outcome, **change), clock=self.clock)
        self.clock.value += timedelta(microseconds=1)
        with self.assertRaises(routing.RouteUnavailable):
            self.decide()
        with self.assertRaises(ValidationError):
            providers.bind_attempt_capabilities(self.conn, attempt.id, harness=harness,
                provider=provider, model="gpt-6", locality="cloud", clock=self.clock)

    def test_mismatches_and_incomplete_ledger(self):
        harness = self.harness()
        self.write()
        provider = self.register(self.probe())
        attempt = self.attempt()
        claude = self.register(replace(harness, name="claude"))
        for adapter, locality, model in ((claude, None, "gpt-6"), (harness, "local", "gpt-6"),
                                         (harness, "cloud", "unknown")):
            with self.assertRaises(ValidationError):
                providers.bind_attempt_capabilities(self.conn, attempt.id, harness=adapter,
                    provider=provider, model=model, locality=locality, clock=self.clock)
        self.assertIsNone(providers.get_attempt_capabilities(self.conn, attempt.id))
        with self.assertRaises(ValidationError):
            self.decide("local")
        with self.assertRaises(routing.RouteUnavailable):
            self.decide(model="unknown")
        self.register(replace(provider, source="static"))
        with self.assertRaises(routing.RouteUnavailable):
            self.decide()
        with self.path.open("ab") as stream:
            stream.write(b'{"payload":')
        self.assertEqual(self.register(self.probe()).reason_code, "ledger_unavailable")
        with self.assertRaises(routing.RouteUnavailable):
            self.decide()

    def test_nested_commit_rolls_back_binding_on_audit_failure(self):
        self.harness()
        self.write()
        self.register(self.probe())
        attempt = self.attempt()
        outcome = self.decide()
        append = routing.events.append_event_idempotent

        def fail_audit(conn, kind, **kwargs):
            if kind == routing.ROUTE_DECIDED_EVENT:
                raise ValidationError("failed audit")
            return append(conn, kind, **kwargs)

        with storage.transaction(self.conn), mock.patch.object(
                routing.events, "append_event_idempotent", side_effect=fail_audit):
            with self.assertRaisesRegex(ValidationError, "failed audit"):
                routing.commit(self.conn, attempt.id, outcome, clock=self.clock)
            self.assertIsNone(providers.get_attempt_capabilities(self.conn, attempt.id))

    def test_response_order_and_naive_clock(self):
        for extra in ((usage_line((T - timedelta(seconds=1)).isoformat()),),
                      (usage_line("2026-12-14T12:00:00"),),
                      ({"type": "turn_context", "payload": {"model": "other"}},)):
            self.write(extra=extra)
            self.assertEqual(self.probe().reason_code, "ledger_unattributed")
        self.clock.value = T.replace(tzinfo=None)
        with self.assertRaises(ValidationError):
            self.probe()

    def test_only_safe_descriptor_is_read(self):
        self.write()
        with mock.patch("os.open", wraps=os.open) as opened, mock.patch(
                "socket.socket", side_effect=AssertionError), mock.patch(
                "subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(self.probe().health, "healthy")
            files = [call.args for call in opened.call_args_list if not call.args[1] & os.O_DIRECTORY]
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0][0], self.path.name)
            self.assertEqual(files[0][1] & os.O_ACCMODE, os.O_RDONLY)

    def test_experiment_evidence(self):
        self.harness()
        self.write()
        task_id = self.attempt().task_id
        plan = experiment.ExperimentPlan(
            "attestation", experiment.AcceptanceRules("v1", ("check",)),
            (experiment.PinnedTask(task_id, "a"*64),),
            (experiment.ArmSpec("cloud_only", "codex", ("openai",), ("gpt-6",)),
             experiment.ArmSpec("mixed", "claude", ("omlx", "anthropic"), ("other",))),
            T.isoformat())

        def statuses():
            result = experiment.live_requirements(self.conn, self.project.id, plan, clock=self.clock)
            return {item.subject: item.status for item in result.requirements
                    if item.kind == "provider_adapter"}

        self.assertEqual(statuses()["anthropic"], "unsupported")
        self.assertEqual(statuses()["openai"], "missing")
        self.register(self.probe())
        self.clock.value += timedelta(seconds=300)
        self.assertEqual(statuses()["openai"], "satisfied")
        self.clock.value += timedelta(microseconds=1)
        self.assertEqual(statuses()["openai"], "stale")
        plan = replace(plan, arms=(plan.arm_spec("cloud_only"),
                                  experiment.ArmSpec("mixed", "codex", ("omlx",), ("local",))))
        self.assertEqual(statuses()["cloud"], "missing")

    def test_tampered_stored_digest_conflicts(self):
        self.write()
        snapshot = self.probe()
        event = providers.record_capability_probe(self.conn, self.project.id, snapshot)
        payload = json.loads(self.conn.execute("select payload_json from events where event_id=?", (event.event_id,)).fetchone()[0])
        payload["snapshot_digest"] = "0" * 64
        # Corruption is an out-of-band storage fault.  The normal facade
        # correctly keeps events append-only, so simulate it through a fresh
        # SQLite connection after removing only this isolated test DB trigger.
        raw = sqlite3.connect(self.db)
        for (name,) in raw.execute("select name from sqlite_master where type='trigger' and tbl_name='events'"):
            raw.execute(f' drop trigger "{name}"')
        raw.execute("update events set payload_json=? where event_id=?", (json.dumps(payload), event.event_id))
        raw.commit()
        raw.close()
        with self.assertRaises(ConflictError):
            providers.latest_capability_probes(self.conn, self.project.id)


if __name__ == "__main__":
    unittest.main()
