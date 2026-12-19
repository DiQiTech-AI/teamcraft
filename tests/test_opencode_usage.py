"""Lane E collector integration contracts.

The SQLite reader has its own focused fixtures below this module in the Lane E
implementation.  These tests deliberately isolate the terminal transaction:
the reader is replaced with one already-validated ``RolloutUsage`` fact.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teamcraft import domain, events, harness_usage, leader, runtime_adapter, storage, usage
from teamcraft.query import QueryService


class _Clock:
    def now(self):
        return datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


class OpenCodeTerminalCollectionTests(unittest.TestCase):
    """Pin the same binding/record/final transaction used by Codex."""

    native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-opencode-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = _Clock()
        self.project = domain.create_project(self.conn, "opencode", str(self.root), clock=self.clock)
        task = domain.create_task(self.conn, self.project.id, "read usage", clock=self.clock)
        task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied", expected_version=task.version, clock=self.clock)
        self.task = task
        self.attempt = domain.create_attempt(self.conn, task.id, expected_version=task.version, clock=self.clock)

    def _state(self, phase):
        return {"team_id": "team-opencode", "project_root": self.project.repo_path,
                "herdr_session": {"id": "herdr-opencode"}, "created_at": 1,
                "members": {"dev": {
                    "name": "dev", "role": "developer", "responsibility": "usage",
                    "kind": "opencode", "task": "read usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane", "terminal_id": "term",
                    "agent_session": None, "agent_args": ["--auto"], "phase": phase,
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None}}}

    def _managed_terminal(self):
        state = self._state("start_requested")
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        self.lease = leader.acquire_or_renew(self.conn, leader.project_scope(self.project.id),
                                             "opencode-test", ttl_seconds=120, clock=self.clock)
        claim = dict(team_id="team-opencode", member="dev", task_id=self.task.id,
                     attempt_id=self.attempt.id, lease=self.lease, clock=self.clock)
        start = runtime_adapter.stage_claim(self.conn, stage="agent.start", **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(self.conn, start.id, lease=self.lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        prompt = runtime_adapter.stage_claim(self.conn, stage="agent.prompt",
                                             payload={"wait": True, "timeout_ms": 30000}, **claim)
        runtime_adapter.record_prompt_delivery(self.conn, prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(self.conn, prompt.id, lease=self.lease,
                                      evidence={**coords, "transport": "submitted", "agent_session": None},
                                      clock=self.clock)
        selection = {"harness": "opencode", "provider": "qwen4", "model": "Qwen4-35B-A3B"}
        decision = {"selection": selection}
        events.append_event(self.conn, "route.decided", project_id=self.project.id,
                            task_id=self.task.id, attempt_id=self.attempt.id,
                            event_id="opencode-route-" + self.attempt.id,
                            payload_json=json.dumps({"attempt_id": self.attempt.id,
                                                     "selection": selection, "decision": decision,
                                                     "decision_digest": harness_usage._digest(decision),
                                                     "locality": "local"}), clock=self.clock)
        self.assertEqual(runtime_adapter.record_worker_native(
            self.conn, self.project.id, attempt_id=self.attempt.id, command_id=prompt.id,
            agent={**coords, "name": "dev", "agent": "opencode",
                   "agent_session": {"agent": "opencode", "kind": "id", "value": self.native,
                                     "source": "herdr:opencode"}}, outcome="verified",
            lease=self.lease, clock=self.clock), "verified")
        domain.transition_attempt(self.conn, self.attempt.id, "finish", clock=self.clock)

    def _ledger(self):
        return harness_usage.RolloutUsage(
            path=str(self.root / "opencode.db"), available=True, reason=None,
            session_id=self.native, forked_from_id=None, model="Qwen4-35B-A3B",
            provider="qwen4", input_tokens=18, output_tokens=7, total_tokens=25,
            cached_input_tokens=8, cache_write_input_tokens=0,
            reasoning_output_tokens=3, response_count=1,
            ledger_digest="a" * 64, bytes_consumed=123,
            recorded_at="2026-12-16T12:00:00+00:00", thread_token_usage=None,
            token_count_totals=None, cross_check_notes=())

    def _collect(self):
        return harness_usage.collect_terminal_usage(
            self.conn, self.project.id, self.attempt.id,
            sessions_root=self.root, clock=self.clock)

    def _reader(self, value=None):
        """Patch the sole SQLite entrance.  Identity remains real."""
        return mock.patch("teamcraft.opencode_usage.read_opencode_session",
                          return_value=value if value is not None else self._ledger())

    def test_exact_reader_fact_binds_records_and_seals_once(self):
        self._managed_terminal()
        with self._reader():
            final = self._collect()
        payload = json.loads(final.payload_json)
        self.assertEqual((payload["status"], payload["reason_code"]), ("exact", "collected"))
        self.assertEqual(payload["ledger_digest"], "a" * 64)
        records = usage.list_usage(self.conn, self.project.id)
        self.assertEqual(len(records), 1)
        self.assertEqual((records[0].harness, records[0].input_tokens,
                          records[0].output_tokens, records[0].total_tokens,
                          records[0].cache_tokens), ("opencode", 18, 7, 25, 8))
        self.assertEqual(self._collect(), final)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM events WHERE kind='usage.session_binding'").fetchone()[0], 1)

    def test_record_failure_rolls_back_binding_and_final_marker(self):
        self._managed_terminal()
        with self._reader(), \
             mock.patch.object(usage, "record_usage", side_effect=RuntimeError("injected")):
            with self.assertRaises(RuntimeError):
                self._collect()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM events WHERE kind='usage.session_binding'").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM events WHERE kind='usage.collection_finalized'").fetchone()[0], 0)

    def test_unavailable_reader_never_projects_zero_usage(self):
        self._managed_terminal()
        unavailable = harness_usage._unavailable("", "ledger_invalid")
        with self._reader(unavailable):
            final = harness_usage.collect_terminal_usage(self.conn, self.project.id, self.attempt.id,
                                                         sessions_root=self.root, clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual((payload["status"], payload["reason_code"]), ("unavailable", "ledger_invalid"))
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())
        self.assertIsNone(usage.task_token_usage(self.conn, self.project.id, self.task.id).total_tokens)

    def test_exact_opencode_ledger_stays_strict_when_worker_report_is_advisory(self):
        self._managed_terminal()
        with self._reader():
            self._collect()
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact", harness="opencode",
            input_tokens=900, output_tokens=100, total_tokens=1000,
            task_id=self.task.id, attempt_id=self.attempt.id,
            recorded_at="2026-12-16T12:00:00+00:00"))
        strict, advisory = harness_usage.split_strict_advisory(
            usage.list_usage(self.conn, self.project.id))
        used = usage.task_token_usage(self.conn, self.project.id, self.task.id)
        self.assertEqual((used.input_tokens, used.output_tokens, used.total_tokens,
                          used.cost_microunits), (18, 7, 25, None))
        projected = usage.strict_task_records(self.conn, self.project.id, self.task.id,
            usage_ids=frozenset(r.usage_id for r in (*strict, *advisory)))
        self.assertEqual(usage.strict_token_total(projected).strict_total, 25)
        from teamcraft import experiment
        plan = experiment.ExperimentPlan(
            title="usage", pinned_at=self.clock.now().isoformat(),
            acceptance=experiment.AcceptanceRules("v1", ("tests",), "a"*64),
            tasks=(experiment.PinnedTask(self.task.id, acceptance_digest="a"*64, difficulty="low"),),
            arms=tuple(experiment.ArmSpec(arm=arm, harness="opencode", providers=("qwen4",),
                                         models=("Qwen4-35B-A3B",))
                       for arm in ("cloud_only", "mixed")))
        observation = experiment.TaskObservation(
            arm="mixed", task_id=self.task.id, data_origin="synthetic", outcome="verified",
            evidence_ref="fixture:usage", observed_at=self.clock.now().isoformat(),
            attempts=(experiment.AttemptEvidence(self.attempt.id, "succeeded", locality="local"),),
            usage_ids=tuple(r.usage_id for r in (*strict, *advisory)), synthetic_note="fixture",
            elapsed_ms=1000, intervention_count=0, recovery_count=0)
        summary = experiment._summarize_arm(self.conn, self.project.id, plan, "mixed", [observation])
        self.assertEqual(summary.usage_totals.dimension("total_tokens").strict_total, 25)
        self.assertEqual(len(advisory), 1)
        self.assertEqual(usage.UsageTotals.compute(strict).dimension("total_tokens").known_sum, 25)
        self.assertEqual(usage.UsageTotals.compute(advisory).dimension("total_tokens").known_sum, 1000)

    def test_pending_window_has_no_reader_io_or_final_marker(self):
        state = self._state("start_requested")
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        self.lease = leader.acquire_or_renew(self.conn, leader.project_scope(self.project.id),
                                             "opencode-pending", ttl_seconds=120, clock=self.clock)
        claim = dict(team_id="team-opencode", member="dev", task_id=self.task.id,
                     attempt_id=self.attempt.id, lease=self.lease, clock=self.clock)
        start = runtime_adapter.stage_claim(self.conn, stage="agent.start", **claim)
        runtime_adapter.stage_confirm(self.conn, start.id, lease=self.lease,
                                      evidence={"pane_id": "pane", "terminal_id": "term"}, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        runtime_adapter.stage_claim(self.conn, stage="agent.prompt",
                                    payload={"wait": True, "timeout_ms": 30000}, **claim)
        domain.transition_attempt(self.conn, self.attempt.id, "finish", clock=self.clock)
        with self._reader() as reader:
            with self.assertRaises(harness_usage.CollectionPending):
                self._collect()
        reader.assert_not_called()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM events WHERE kind='usage.collection_finalized'").fetchone()[0], 0)

    def test_corrupt_post_submit_member_identity_seals_ambiguous_without_reader(self):
        self._managed_terminal()
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET agent_session_json=? WHERE name='dev'",
                              (json.dumps({"agent": "opencode", "kind": "id", "value": self.native,
                                           "source": "herdr:codex"}),))
        with self._reader() as reader:
            final = self._collect()
        reader.assert_not_called()
        payload = json.loads(final.payload_json)
        self.assertEqual((payload["status"], payload["reason_code"]), ("unavailable", "ambiguous_session"))

    def test_sealed_final_never_rereads_when_native_facts_are_appended(self):
        self._managed_terminal()
        with self._reader() as reader:
            final = self._collect()
        with self._reader() as reread:
            self.assertEqual(self._collect(), final)
        reread.assert_not_called()

    def test_task_and_project_usage_api_keep_exact_opencode_in_the_same_window(self):
        self._managed_terminal()
        with self._reader():
            self._collect()
        service = QueryService(self.db)
        project = service.get_project_usage(
            self.project.id, since="2026-12-16T11:59:00+00:00",
            until="2026-12-16T12:01:00+00:00")
        task = service.get_task_usage(self.task.id)
        for view in (project, task):
            self.assertEqual(view["record_count"], 1)
            self.assertEqual(view["totals"]["dimensions"]["total_tokens"]["known_sum"], 25)
            body = json.dumps(view, sort_keys=True)
            self.assertNotIn(self.native, body)
            self.assertNotIn("opencode.db", body)

    def test_two_drains_serialize_one_exact_triple(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self._managed_terminal()
        barrier = Barrier(2)

        def observe(*args, **kwargs):
            barrier.wait(timeout=5)
            return self._ledger()

        def drain():
            conn = storage.connect(self.db)
            try:
                return harness_usage.drain_terminal_usage(
                    conn, self.project.id, sessions_root=self.root, clock=self.clock)
            finally:
                conn.close()

        with self._reader() as reader, ThreadPoolExecutor(2) as pool:
            reader.side_effect = observe
            left, right = pool.submit(drain), pool.submit(drain)
            self.assertEqual(left.result(), right.result())
        self.assertEqual(self.conn.execute(
            "SELECT kind FROM events WHERE kind LIKE 'usage.%' ORDER BY seq").fetchall(),
            [(k,) for k in ("usage.collection_requested", "usage.session_binding",
                            "usage.recorded", "usage.collection_finalized")])

    def test_final_failure_rolls_back_then_drain_recovers(self):
        self._managed_terminal()
        append = events.append_event_idempotent

        def fail(conn, kind, **kwargs):
            if kind == "usage.collection_finalized":
                raise RuntimeError("injected")
            return append(conn, kind, **kwargs)

        with self._reader(), mock.patch.object(events, "append_event_idempotent", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self._collect()
        self.assertEqual(self.conn.execute(
            "SELECT kind FROM events WHERE kind LIKE 'usage.%'").fetchall(),
            [("usage.collection_requested",)])
        with self._reader():
            final, = harness_usage.drain_terminal_usage(
                self.conn, self.project.id, sessions_root=self.root, clock=self.clock)
        self.assertEqual(json.loads(final.payload_json)["status"], "exact")

    def test_reused_session_arguments_disable_collection_only(self):
        self._managed_terminal()
        attempt = domain.get_attempt(self.conn, self.attempt.id)
        for arg in ("--continue", "-c", "--session=x", "-sfoo", "--fork", "--",
                    "attach", "--server", "prompt", "--new-option"):
            with self.subTest(arg=arg), storage.transaction(self.conn):
                self.conn.execute("UPDATE members SET agent_args_json=?", (json.dumps([arg]),))
                self.assertEqual(harness_usage._identity(
                    self.conn, self.project.id, attempt, clock=self.clock).reason, "ambiguous_session")
        with self._reader() as reader:
            self.assertEqual(json.loads(self._collect().payload_json)["status"], "unavailable")
        reader.assert_not_called()

    def test_legacy_standalone_arguments_still_validate_identity(self):
        """Historical records launched with --standalone must still collect.

        Current launches record --auto (OpenCode 1.18.29 dropped
        --standalone), but the reader keeps accepting the legacy form so
        pre-existing terminal records do not lose their usage.
        """
        self._managed_terminal()
        attempt = domain.get_attempt(self.conn, self.attempt.id)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET agent_args_json=?",
                              (json.dumps(["--standalone"]),))
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.native, self.native)
        with self._reader():
            final = self._collect()
        self.assertEqual(json.loads(final.payload_json)["status"], "exact")

    def test_opencode_rejects_worktree_path_different_from_project_root(self):
        self._managed_terminal()
        worktree = str(self.root / ".teamcraft" / "worktrees" / self.attempt.id)
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE attempts SET worktree_path=? WHERE id=?",
                (worktree, self.attempt.id))
        attempt = domain.get_attempt(self.conn, self.attempt.id)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertEqual(identity.reason, "ambiguous_session")

    def test_identity_change_after_read_discards_usage(self):
        self._managed_terminal()
        def change(*args, **kwargs):
            self.assertFalse(self.conn.in_transaction)
            with storage.transaction(self.conn):
                self.conn.execute("UPDATE members SET terminal_id='changed'")
            return self._ledger()
        with self._reader() as reader:
            reader.side_effect = change
            payload = json.loads(self._collect().payload_json)
        self.assertEqual(payload["reason_code"], "ambiguous_session")
        self.assertIsNone(payload["usage_id"])

    def test_different_digest_does_not_create_second_binding(self):
        self._managed_terminal()
        harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=self.attempt.id, task_id=self.task.id,
            native_session_id=self.native, harness="opencode", ledger_path=self._ledger().path,
            ledger_digest="b"*64, clock=self.clock)
        with self._reader():
            payload = json.loads(self._collect().payload_json)
        self.assertEqual(payload["reason_code"], "binding_conflict")
        self.assertIsNone(payload["binding_event_id"])
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM events WHERE kind='usage.session_binding'").fetchone(), (1,))

    def test_strict_native_object(self):
        valid = dict(kind="id", source="herdr:opencode", value=self.native)
        self.assertEqual(harness_usage._worker_session_fields(valid, "opencode"), valid)
        for invalid in (dict(valid, agent="codex"), dict(valid, kind="native"),
                        dict(valid, value=self.native+" "), dict(valid, value="ses_"+"é"*26),
                        dict(valid, source=None), {"source": valid["source"], "value": self.native}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                harness_usage._worker_session_fields(invalid, "opencode")


class OpenCodeSandboxTests(unittest.TestCase):
    def test_framework_ancestors_only_get_metadata(self):
        from teamcraft import opencode_usage as reader

        prefix = Path("/Library/Frameworks/Python.framework/Versions/3.13")
        with mock.patch.object(reader.sys, "base_prefix", str(prefix)):
            command = reader._command(Path("/tmp/opencode.db"))
        profile = command[command.index("-p") + 1]
        self.assertIn("(deny default)", profile)
        self.assertNotIn("file-write", profile)
        metadata = profile.split("(allow file-read-metadata")[1].split("(allow")[0]
        for n, parent in enumerate(prefix.resolve().parents):
            key = f"PREFIX_PARENT{n}"
            self.assertIn(f"{key}={parent}", command)
            self.assertIn(f'(literal (param "{key}"))', metadata)
            self.assertEqual(profile.count(f'"{key}"'), 1)

    def test_sqlite_limits(self):
        from teamcraft import opencode_usage as reader

        conn = reader._connect(":memory:")
        self.addCleanup(conn.close)
        # The length limit tracks the bounded session-data constant, so real
        # OpenCode 1.18 messages stay readable while oversized values are cut.
        with self.assertRaisesRegex(reader.sqlite3.Error, "too big"):
            conn.execute("SELECT zeroblob(%d)"
                         % (reader.MAX_SESSION_DATA_BYTES + 1)).fetchone()
        with self.assertRaisesRegex(reader.sqlite3.Error, "too many attached"):
            conn.execute("ATTACH ':memory:' AS extra")


class OpenCodeReaderTests(unittest.TestCase):
    native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def setUp(self):
        import sqlite3
        import sys
        from teamcraft import opencode_usage
        self.reader = opencode_usage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.store = self.root / "store"
        self.store.mkdir()
        self.db = self.store / "opencode.db"
        mock_root = mock.patch.object(self.reader, "_default_root", return_value=self.store)
        mock_root.start()
        self.addCleanup(mock_root.stop)
        self.writer = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(self.writer.close)
        self.writer.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=0;
            CREATE TABLE project(id TEXT PRIMARY KEY,worktree TEXT);
            CREATE TABLE session(id TEXT PRIMARY KEY, project_id, directory, workspace_id,
              parent_id, revert, time_compacting, time_created, time_updated,
              tokens_input, tokens_output, tokens_reasoning, tokens_cache_read, tokens_cache_write);
            CREATE INDEX session_parent_idx ON session(parent_id);
            CREATE TABLE message(id TEXT, session_id TEXT, time_created, time_updated, data);
            CREATE INDEX message_session_time_created_id_idx ON message(session_id,time_created,id);
            CREATE TABLE part(data);
            INSERT INTO part VALUES('not a message');
            INSERT INTO project VALUES('global','/');
            PRAGMA wal_checkpoint(TRUNCATE);
        """)
        self.writer.execute("INSERT INTO session VALUES(?, 'global', ?, NULL, NULL, NULL, NULL,"
                            "1000, 1800, 10,4,3,8,0)", (self.native, str(self.root)))
        self.data = dict(role="assistant", time=dict(created=1200, completed=1500),
                         finish="tool-calls", providerID="qwen4", modelID="Qwen4-35B-A3B",
                         tokens=dict(input=10, output=4, reasoning=3,
                                     cache=dict(read=8, write=0), total=25))
        self.add("user", '{"role":"user"}')
        self.add("answer")
        self.mac = sys.platform == "darwin"

    def add(self, mid, data=None):
        self.writer.execute("INSERT INTO message VALUES(?,?,1200,1600,?)",
                            (mid, self.native, data or json.dumps(self.data)))

    def read(self, **kwargs):
        return self.reader.read_opencode_session(
            self.native, project_root=self.root, started_at="1970-01-01T00:00:01+00:00",
            finished_at="1970-01-01T00:00:02+00:00", **kwargs)

    def snapshot(self):
        import hashlib
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in self.store.iterdir()}

    def test_committed_wal_only_and_denied_mutations(self):
        import subprocess
        if not self.mac:
            self.assertEqual(self.read().reason, "reader_unavailable")
            return
        self.writer.execute("BEGIN")
        self.writer.execute("DELETE FROM message")
        before = self.snapshot()
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual((result.input_tokens, result.output_tokens, result.total_tokens,
                          result.cached_input_tokens, result.reasoning_output_tokens,
                          result.cache_write_input_tokens, result.response_count),
                         (18, 7, 25, 8, 3, 0, 1))
        self.assertEqual(result.recorded_at, "1970-01-01T00:00:01.500000+00:00")
        self.assertEqual(usage.strict_token_total([result.to_record(harness="opencode")]).strict_total, 25)
        probe = """import os,sys
for path in sys.argv[1:]:
    try:
        os.open(path,os.O_WRONLY|os.O_CREAT)
    except PermissionError:
        continue
    sys.exit(1)
"""
        subprocess.run([*self.reader._command(self.db)[:-1], "-c", probe, self.db,
                        str(self.db)+"-wal", str(self.db)+"-shm", self.store/"sentinel"],
                       env={}, check=True, timeout=2)
        self.assertEqual(before, self.snapshot())

    def test_digest_scope_summary_and_repeated_tool_turns(self):
        if not self.mac:
            return
        first = self.read()
        self.writer.execute("INSERT INTO message VALUES('extra','other',0,0,'invalid')")
        self.assertEqual(first, self.read())
        self.data["summary"] = True
        self.add("answer2")
        self.writer.execute("UPDATE session SET tokens_input=20,tokens_output=8,"
                            "tokens_reasoning=6,tokens_cache_read=16")
        second = self.read()
        self.assertEqual((second.total_tokens, second.response_count), (50, 2))
        self.assertNotEqual(first.ledger_digest, second.ledger_digest)
        self.writer.execute("UPDATE message SET data=json_set(data,'$.modelID','other') "
                            "WHERE id='answer2'")
        self.assertEqual(self.read().reason, "ambiguous_session")

    def test_invalid_json_or_partial_accounting_never_projects_prefix(self):
        if not self.mac:
            return
        raw = json.dumps(self.data)
        cases = [raw.replace('"total": 25', '"total": '+v)
                 for v in ("null", "false", "0", "-1", "14", "25.0", str(2**63))]
        cases += [raw.replace('"input": 10', '"input": 10,"input": 10'),
                  raw.replace('"write": 0', '"write": false'),
                  raw.replace('"read": 8', '"read": 7').replace('"write": 0', '"write": 1'),
                  raw.replace('"total"', '"unknown"'), raw.replace('"cache"', '"unknown"'),
                  raw.replace('"assistant"', '"unknown"'), raw.replace('"finish"', '"other"'),
                  raw.replace('"completed"', '"other"'), "{}", "not JSON",
                  json.dumps(dict(self.data, error={"message": "DO_NOT_LOG"})),
                  json.dumps(dict(self.data, tokens=dict(input=0, output=0, reasoning=0,
                                  cache=dict(read=0, write=0), total=0)))]
        for n, data in enumerate(cases):
            with self.subTest(case=n):
                self.writer.execute("UPDATE message SET data=? WHERE id='answer'", (data,))
                result = self.read()
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.total_tokens)
                self.assertNotIn("DO_NOT_LOG", repr(result))

    def test_v1_large_summary_object_message_accepted(self):
        """OpenCode 1.18 compatibility on the legacy (v1) path.

        The compacted user message carries an opaque summary object with
        diffs[].patch and exceeds the historical 1 MiB per-message cap. The
        object is accepted as opaque metadata: its content is never echoed,
        while data beyond the bounded cap still fails closed.
        """
        if not self.mac:
            return
        patch = "x" * (2 * self.reader._MIB)
        user = {"role": "user", "time": {"created": 1100},
                "summary": {"diffs": [{"patch": patch}]},
                "content": [{"type": "text", "text": "SECRET_SUMMARY"}]}
        self.writer.execute("UPDATE message SET data=? WHERE id='user'",
                            (json.dumps(user),))
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual((result.total_tokens, result.response_count), (25, 1))
        self.assertNotIn("SECRET_SUMMARY", repr(result))
        # Beyond the bounded per-message cap the ledger fails closed.
        oversized = {"role": "user",
                     "summary": {"diffs": [{"patch": "y" * self.reader.MAX_MESSAGE_DATA_BYTES}]}}
        self.writer.execute("UPDATE message SET data=? WHERE id='user'",
                            (json.dumps(oversized),))
        result = self.read()
        self.assertEqual(result.reason, "ledger_invalid")
        self.assertIsNone(result.total_tokens)

    def test_rejects_ambiguous_session_or_schema(self):
        if not self.mac:
            return
        self.assertEqual(self.read(selection={"provider": "other"}).reason, "ambiguous_session")
        for statement in (
                "UPDATE session SET directory='/'", "UPDATE session SET parent_id='other'",
                "UPDATE session SET workspace_id='remote'", "UPDATE session SET revert='{}'",
                "UPDATE session SET time_compacting=1500", "UPDATE session SET time_created=999",
                "UPDATE session SET time_updated=3000", "UPDATE message SET time_created=999",
                "UPDATE project SET worktree='/other'",
                "INSERT INTO session(id,parent_id) SELECT 'child',id FROM session",
                "UPDATE session SET tokens_output=5", "UPDATE session SET tokens_output=NULL",
                "INSERT INTO message SELECT * FROM message WHERE id='answer'",
                "DROP INDEX message_session_time_created_id_idx",
                "DROP INDEX session_parent_idx", "ALTER TABLE session DROP COLUMN revert",
                "UPDATE message SET data=zeroblob(%d)"
                % (self.reader.MAX_MESSAGE_DATA_BYTES + 1),
                "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<4096)"
                " INSERT INTO message SELECT 'm'||i,'ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ',1200,1500,'{}' FROM n",
                "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<17)"
                " INSERT INTO message SELECT 'm'||i,'ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ',1200,1500,"
                "zeroblob(%d) FROM n" % (self.reader.MAX_SESSION_DATA_BYTES // 17 + 1)):
            with self.subTest(statement=statement):
                fixture = OpenCodeReaderTests()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                try:
                    fixture.writer.execute(statement)
                    self.assertFalse(fixture.read().available)
                finally:
                    fixture.doCleanups()
        self.writer.executescript("DROP TABLE message; CREATE VIEW message AS SELECT 1 AS id")
        self.assertEqual(self.read().reason, "ledger_invalid")

    def test_preflight_never_opens_unsafe_store(self):
        import os
        if not self.mac:
            return
        with mock.patch.object(self.reader, "_run", side_effect=AssertionError):
            for suffix in ("", "-wal", "-shm"):
                path = Path(str(self.db)+suffix)
                saved = self.root/"saved"
                path.rename(saved)
                try:
                    self.assertEqual(self.read().reason,
                                     "reader_unavailable" if suffix else "ledger_missing")
                    path.symlink_to(saved)
                    self.assertEqual(self.read().reason, "ledger_refused")
                    path.unlink()
                    os.link(saved, path)
                    self.assertEqual(self.read().reason, "ledger_refused")
                    path.unlink()
                    os.mkfifo(path)
                    self.assertEqual(self.read().reason, "ledger_refused")
                finally:
                    path.unlink(missing_ok=True)
                    saved.rename(path)
            (self.store/"opencode.db-journal").touch()
            self.assertEqual(self.read().reason, "ledger_refused")
            (self.root/"alias").symlink_to(self.store)
            for name in ("alias", "auth.json", ".."):
                with mock.patch.object(self.reader, "_default_root", return_value=self.root/name):
                    self.assertEqual(self.read().reason, "ledger_refused")

    def test_concurrent_commit_cannot_escape_snapshot_guard(self):
        if not self.mac:
            return
        run = self.reader._run
        def race(*args):
            value = run(*args)
            self.writer.execute("INSERT INTO part VALUES(1)")
            return value
        with mock.patch.object(self.reader, "_run", side_effect=race) as call:
            self.assertEqual(self.read().reason, "ledger_changed")
            self.assertEqual(call.call_count, 2)


class OpenCodeReaderV2Tests(unittest.TestCase):
    native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    other = "ses_" + "B" * 26
    third = "ses_" + "C" * 26

    def setUp(self):
        import sqlite3
        import sys
        from teamcraft import opencode_usage
        self.reader = opencode_usage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.store = self.root / "store"
        self.store.mkdir()
        self.db = self.store / "opencode.db"
        mock_root = mock.patch.object(self.reader, "_default_root", return_value=self.store)
        mock_root.start()
        self.addCleanup(mock_root.stop)
        self.writer = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(self.writer.close)
        self.writer.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=0;
            CREATE TABLE project(id TEXT PRIMARY KEY, worktree TEXT, name TEXT, vcs TEXT);
            CREATE TABLE session_v2(
              id TEXT PRIMARY KEY, project_id TEXT NOT NULL, workspace_id TEXT,
              parent_id TEXT, fork_session_id TEXT, fork_boundary INTEGER, slug TEXT,
              directory TEXT NOT NULL, path TEXT, title TEXT, version TEXT,
              share_url TEXT, summary_additions INTEGER, summary_deletions INTEGER,
              summary_files INTEGER, summary_diffs TEXT, metadata TEXT, cost REAL,
              tokens_input INTEGER DEFAULT 0 NOT NULL,
              tokens_output INTEGER DEFAULT 0 NOT NULL,
              tokens_reasoning INTEGER DEFAULT 0 NOT NULL,
              tokens_cache_read INTEGER DEFAULT 0 NOT NULL,
              tokens_cache_write INTEGER DEFAULT 0 NOT NULL,
              revert TEXT, permission TEXT, agent TEXT, model TEXT,
              time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL,
              time_compacting INTEGER, time_archived INTEGER, time_suspended INTEGER,
              resume_attempts INTEGER, time_idle INTEGER, time_viewed INTEGER,
              idle_outcome TEXT, time_busy INTEGER);
            CREATE INDEX session_v2_parent_idx ON session_v2(parent_id);
            CREATE INDEX session_v2_project_idx ON session_v2(project_id);
            CREATE INDEX session_v2_workspace_idx ON session_v2(workspace_id);
            CREATE INDEX session_v2_time_suspended_idx ON session_v2(time_suspended)
              WHERE time_suspended IS NOT NULL;
            CREATE TABLE session_message(
              id TEXT PRIMARY KEY, session_id TEXT NOT NULL, type TEXT NOT NULL,
              seq INTEGER NOT NULL, time_created INTEGER NOT NULL,
              time_updated INTEGER NOT NULL, data TEXT NOT NULL);
            CREATE UNIQUE INDEX session_message_session_seq_idx
              ON session_message(session_id,seq);
            CREATE INDEX session_message_session_time_created_id_idx
              ON session_message(session_id,time_created,id);
            CREATE INDEX session_message_session_type_seq_idx
              ON session_message(session_id,type,seq);
            CREATE INDEX session_message_time_created_idx ON session_message(time_created);
            CREATE TABLE session_part(id TEXT PRIMARY KEY, message_id TEXT, data TEXT);
            INSERT INTO session_part VALUES('part1','answer','SECRET_PART');
            CREATE TABLE part(data);
            INSERT INTO part VALUES('SECRET_V1_PART');
        """)
        self.writer.execute("INSERT INTO project VALUES('proj1', ?, 'name', 'git')",
                            (str(self.root),))
        self.writer.execute("INSERT INTO project VALUES('global', '/', 'global', NULL)")
        self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.data = self._default_data()
        self.reset()
        self.mac = sys.platform == "darwin"

    def _default_data(self):
        return {
            "time": {"created": 1200, "completed": 1500},
            "finish": "tool-calls",
            "model": {"id": "deepseek-flash", "providerID": "deepseek",
                      "variant": "default"},
            "tokens": {"input": 10, "output": 4, "reasoning": 3,
                       "cache": {"read": 8, "write": 0}},
            "agent": "herdr-developer",
            "content": [{"type": "text", "text": "SECRET_BODY"}],
            "cost": 0.01,
            "rawFinish": "tool_calls",
            "providerState": {"x": "SECRET_STATE"},
            "native": {"x": 1},
            "error": None,
        }

    def insert_session(self, **overrides):
        values = dict(
            id=self.native, project_id="proj1", directory=str(self.root),
            workspace_id=None, parent_id=None, fork_session_id=None,
            fork_boundary=None, revert=None, time_compacting=None,
            time_archived=None, time_suspended=None,
            time_created=1000, time_updated=1800,
            tokens_input=10, tokens_output=4, tokens_reasoning=3,
            tokens_cache_read=8, tokens_cache_write=0,
            model=json.dumps({"id": "deepseek-flash", "providerID": "deepseek"}))
        values.update(overrides)
        columns = list(values)
        self.writer.execute(
            f"INSERT INTO session_v2({','.join(columns)}) "
            f"VALUES({','.join('?' * len(columns))})",
            tuple(values[column] for column in columns))

    def add(self, mid, data=None, *, kind="assistant", seq=None, first=None,
            last=1600, sid=None):
        sid = self.native if sid is None else sid
        if seq is None:
            seq = self.writer.execute(
                "SELECT coalesce(max(seq),0)+1 FROM session_message WHERE session_id=?",
                (sid,)).fetchone()[0]
        if first is None:
            first = 1200 + seq
        if data is None:
            raw = json.dumps(self.data if kind == "assistant" else {"role": kind})
        elif isinstance(data, str):
            raw = data
        else:
            raw = json.dumps(data)
        self.writer.execute(
            "INSERT INTO session_message VALUES(?,?,?,?,?,?,?)",
            (mid, sid, kind, seq, first, last, raw))

    def reset(self):
        self.writer.execute("DELETE FROM session_message")
        self.writer.execute("DELETE FROM session_v2")
        self.insert_session()
        self.writer.execute(
            "INSERT INTO session_message VALUES(?,?,?,?,?,?,?)",
            ("question", self.native, "user", 1, 1100, 1100,
             json.dumps({"role": "user", "text": "SECRET_PROMPT"})))
        self.writer.execute(
            "INSERT INTO session_message VALUES(?,?,?,?,?,?,?)",
            ("answer", self.native, "assistant", 2, 1200, 1600,
             json.dumps(self.data)))

    def set_answer(self, value):
        raw = value if isinstance(value, str) else json.dumps(value)
        self.writer.execute("UPDATE session_message SET data=? WHERE id='answer'",
                            (raw,))

    def read(self, native=None, **kwargs):
        return self.reader.read_opencode_session(
            native or self.native, project_root=self.root,
            started_at="1970-01-01T00:00:01+00:00",
            finished_at="1970-01-01T00:00:02+00:00", **kwargs)

    def snapshot(self):
        import hashlib
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in self.store.iterdir()}

    def test_v2_projection_without_total_key(self):
        if not self.mac:
            return
        self.assertTrue(self.reader._PRODUCTION_VERIFIED)
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual((result.provider, result.model),
                         ("deepseek", "deepseek-flash"))
        self.assertEqual((result.input_tokens, result.output_tokens,
                          result.total_tokens, result.cached_input_tokens,
                          result.reasoning_output_tokens,
                          result.cache_write_input_tokens, result.response_count),
                         (18, 7, 25, 8, 3, 0, 1))
        self.assertEqual(result.recorded_at, "1970-01-01T00:00:01.500000+00:00")
        self.assertEqual(result.cross_check_notes, ())
        self.assertEqual(usage.strict_token_total(
            [result.to_record(harness="opencode")]).strict_total, 25)
        self.add("answer2", seq=3, first=1300)
        self.writer.execute("UPDATE session_v2 SET tokens_input=20,tokens_output=8,"
                            "tokens_reasoning=6,tokens_cache_read=16")
        second = self.read()
        self.assertTrue(second.available, second.reason)
        self.assertEqual((second.total_tokens, second.response_count), (50, 2))
        self.assertNotEqual(result.ledger_digest, second.ledger_digest)

    def test_hidden_aux_delta_and_negative_delta(self):
        if not self.mac:
            return
        self.writer.execute("UPDATE session_v2 SET tokens_input=970,tokens_output=9,"
                            "tokens_reasoning=3,tokens_cache_read=264,"
                            "tokens_cache_write=0")
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual((result.input_tokens, result.output_tokens,
                          result.total_tokens, result.cached_input_tokens,
                          result.reasoning_output_tokens, result.response_count),
                         (18, 7, 25, 8, 3, 1))
        self.assertEqual(result.cross_check_notes, ())
        for field, value in (("tokens_input", 9), ("tokens_output", 3),
                             ("tokens_reasoning", 2), ("tokens_cache_read", 7)):
            with self.subTest(negative_delta=field):
                self.reset()
                self.writer.execute(f"UPDATE session_v2 SET {field}=?", (value,))
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)
        for field, value in (("tokens_input", -1), ("tokens_input", 10.5),
                             ("tokens_input", "ten"),
                             ("tokens_input", "9223372036854775808")):
            with self.subTest(invalid_session_token=(field, value)):
                self.reset()
                self.writer.execute(f"UPDATE session_v2 SET {field}=?", (value,))
                result = self.read()
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.total_tokens)

    def test_assistant_invalid_records_fail_closed(self):
        if not self.mac:
            return
        base = json.dumps(self.data)

        def mutate(fn):
            value = copy.deepcopy(self.data)
            fn(value)
            return value

        duplicate_model = (
            '{"time":{"created":1200,"completed":1500},"finish":"tool-calls",'
            '"model":{"id":"deepseek-flash","id":"deepseek-flash",'
            '"providerID":"deepseek"},"tokens":{"input":10,"output":4,'
            '"reasoning":3,"cache":{"read":8,"write":0}}}')
        duplicate_time = (
            '{"time":{"created":1200,"created":1200,"completed":1500},'
            '"finish":"tool-calls","model":{"id":"deepseek-flash",'
            '"providerID":"deepseek"},"tokens":{"input":10,"output":4,'
            '"reasoning":3,"cache":{"read":8,"write":0}}}')
        cases = {
            "error_object": mutate(lambda d: d.update(
                error={"message": "DO_NOT_LOG"})),
            "error_text": mutate(lambda d: d.update(error="DO_NOT_LOG")),
            "finish_error": mutate(lambda d: d.update(finish="error")),
            "finish_empty": mutate(lambda d: d.update(finish="")),
            "finish_blank": mutate(lambda d: d.update(finish="   ")),
            "finish_missing": mutate(lambda d: d.pop("finish")),
            "completed_missing": mutate(lambda d: d["time"].pop("completed")),
            "created_missing": mutate(lambda d: d["time"].pop("created")),
            "tokens_missing": mutate(lambda d: d.pop("tokens")),
            "cache_missing": mutate(lambda d: d["tokens"].pop("cache")),
            "input_missing": mutate(lambda d: d["tokens"].pop("input")),
            "all_zero": mutate(lambda d: d.update(tokens=dict(
                input=0, output=0, reasoning=0,
                cache=dict(read=0, write=0)))),
            "cache_write": mutate(lambda d: d["tokens"]["cache"].update(write=1)),
            "negative": mutate(lambda d: d["tokens"].update(input=-1)),
            "bool": mutate(lambda d: d["tokens"].update(input=True)),
            "float": mutate(lambda d: d["tokens"].update(input=1.0)),
            "overflow": mutate(lambda d: d["tokens"].update(input=2**63)),
            "retry": mutate(lambda d: d.update(retry={"attempt": 1})),
            "retry_false": mutate(lambda d: d.update(retry=False)),
            "duplicate_model": duplicate_model,
            "duplicate_time": duplicate_time,
            "duplicate_tokens": base.replace(
                '"input": 10', '"input": 10, "input": 10'),
            "not_json": "not JSON",
            "empty_object": "{}",
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                self.reset()
                self.set_answer(data)
                result = self.read()
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.total_tokens)
                self.assertNotIn("DO_NOT_LOG", repr(result))
                self.assertNotIn("SECRET_BODY", repr(result))
        # A single token value can be in range while the summed total overflows.
        self.reset()
        overflow = copy.deepcopy(self.data)
        overflow["tokens"] = dict(input=2**63 - 1, output=1, reasoning=0,
                                  cache=dict(read=0, write=0))
        self.set_answer(overflow)
        self.writer.execute("UPDATE session_v2 SET tokens_input=?,tokens_output=1,"
                            "tokens_reasoning=0,tokens_cache_read=0",
                            (2**63 - 1,))
        self.assertEqual(self.read().reason, "ledger_invalid")
        # Non-text and oversized data.
        self.reset()
        self.writer.execute("UPDATE session_message SET data=zeroblob(8) WHERE id='answer'")
        self.assertEqual(self.read().reason, "ledger_invalid")
        self.reset()
        self.writer.execute("UPDATE session_message SET data=? WHERE id='answer'",
                            ("x" * (self.reader.MAX_MESSAGE_DATA_BYTES + 1),))
        self.assertEqual(self.read().reason, "ledger_invalid")

    def test_model_cross_checks_and_selection(self):
        if not self.mac:
            return
        # Missing / invalid session model falls back to the assistant message.
        for model in (None, "{not json",
                      json.dumps({"id": 1, "providerID": "deepseek"})):
            with self.subTest(session_model=model):
                self.reset()
                self.writer.execute("UPDATE session_v2 SET model=?", (model,))
                result = self.read()
                self.assertTrue(result.available, result.reason)
                self.assertEqual((result.provider, result.model),
                                 ("deepseek", "deepseek-flash"))
        # Matching session model with an extra variant is fine; raw JSON still digests.
        self.reset()
        self.writer.execute("UPDATE session_v2 SET model=?",
                            (json.dumps({"id": "deepseek-flash",
                                         "providerID": "deepseek",
                                         "variant": "default"}),))
        self.assertTrue(self.read().available)
        for mismatch in ({"id": "other", "providerID": "deepseek"},
                         {"id": "deepseek-flash", "providerID": "other"}):
            with self.subTest(session_model_mismatch=mismatch):
                self.reset()
                self.writer.execute("UPDATE session_v2 SET model=?",
                                    (json.dumps(mismatch),))
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)
        # Two assistant models in one session are ambiguous.
        for key, value in (("id", "other-model"), ("providerID", "other-provider")):
            with self.subTest(multi_model=key):
                self.reset()
                self.writer.execute("UPDATE session_v2 SET tokens_input=20,"
                                    "tokens_output=8,tokens_reasoning=6,"
                                    "tokens_cache_read=16")
                data = copy.deepcopy(self.data)
                data["model"][key] = value
                self.add("answer2", data, seq=3, first=1300)
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)
        # Frozen selection is still enforced.
        self.reset()
        self.assertEqual(self.read(selection={"provider": "other"}).reason,
                         "ambiguous_session")
        self.assertTrue(self.read(selection={"provider": "deepseek",
                                             "model": "deepseek-flash"}).available)
        # Credential-shaped labels fail closed and never echo.
        self.reset()
        secret_data = copy.deepcopy(self.data)
        secret_data["model"]["providerID"] = "sk-1234567890"
        self.set_answer(secret_data)
        self.writer.execute("UPDATE session_v2 SET model=?",
                            (json.dumps({"id": "deepseek-flash",
                                         "providerID": "sk-1234567890"}),))
        result = self.read()
        self.assertEqual(result.reason, "ledger_refused")
        self.assertNotIn("sk-1234567890", repr(result))

    def test_non_assistant_rows_digest_only_and_unknown_type(self):
        if not self.mac:
            return
        first = self.read()
        previous = first.ledger_digest
        seq = 3
        for kind in ("idle", "synthetic", "system", "compaction",
                     "model-switched", "agent-switched"):
            with self.subTest(kind=kind):
                data = ({"tokens": {"input": 99, "output": 1, "reasoning": 0,
                                    "cache": {"read": 0, "write": 0}}}
                        if kind == "compaction" else {"text": "SECRET_NOTE"})
                self.add(f"row-{kind}", data, kind=kind, seq=seq,
                         first=1300 + seq, last=1300 + seq)
                seq += 1
                result = self.read()
                self.assertTrue(result.available, result.reason)
                self.assertEqual((result.total_tokens, result.response_count),
                                 (25, 1))
                self.assertNotEqual(result.ledger_digest, previous)
                previous = result.ledger_digest
        for index, kind in enumerate(("mystery", "assistant2")):
            with self.subTest(unknown=kind):
                self.writer.execute("DELETE FROM session_message WHERE id=?",
                                    (f"row-{kind}",))
                self.add(f"row-{kind}", {"x": 1}, kind=kind, seq=99 - index,
                         first=1999, last=1999)
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)

    def test_session_ownership_children_and_windows(self):
        if not self.mac:
            return
        for field, value in (
                ("workspace_id", "remote"), ("parent_id", "other"),
                ("fork_session_id", "fork"), ("fork_boundary", 1234),
                ("revert", "{}"), ("time_compacting", 1500),
                ("time_archived", 1500), ("time_suspended", 1500)):
            with self.subTest(non_null=field):
                self.reset()
                self.writer.execute(f"UPDATE session_v2 SET {field}=?",
                                    (value,))
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)
        with self.subTest(case="child_session"):
            self.reset()
            self.insert_session(id=self.third, parent_id=self.native)
            self.assertEqual(self.read().reason, "ambiguous_session")
            self.assertEqual(self.read(self.third).reason, "ambiguous_session")
        for statement in (
                "UPDATE session_v2 SET directory='/other'",
                "UPDATE project SET worktree='/other' WHERE id='proj1'",
                "UPDATE session_v2 SET time_created=999",
                "UPDATE session_v2 SET time_updated=3000",
                "UPDATE session_message SET time_created=999 WHERE id='answer'",
                "UPDATE session_message SET time_updated=2001 WHERE id='answer'",
                "UPDATE session_message SET data=json_set(data,'$.time.completed',2100) WHERE id='answer'",
                "UPDATE session_message SET data=json_set(data,'$.time.completed',1100) WHERE id='answer'"):
            with self.subTest(statement=statement):
                self.reset()
                self.writer.execute(statement)
                result = self.read()
                self.assertEqual(result.reason, "ambiguous_session")
                self.assertIsNone(result.total_tokens)
        # The old global v1 rule is retained, while a migrated global v2 row is
        # rejected because its directory no longer matches the project root.
        self.reset()
        self.insert_session(id=self.other, project_id="global", directory="/old")
        self.assertEqual(self.read(self.other).reason, "ambiguous_session")

    def test_dual_table_selection_prefers_v2_and_falls_back_to_v1(self):
        if not self.mac:
            return
        self.writer.executescript("""
            CREATE TABLE session(id TEXT PRIMARY KEY, project_id, directory, workspace_id,
              parent_id, revert, time_compacting, time_created, time_updated,
              tokens_input, tokens_output, tokens_reasoning,
              tokens_cache_read, tokens_cache_write);
            CREATE INDEX session_parent_idx ON session(parent_id);
            CREATE TABLE message(id TEXT, session_id TEXT, time_created, time_updated, data);
            CREATE INDEX message_session_time_created_id_idx
              ON message(session_id,time_created,id);
        """)
        # Target id exists only in session_v2.
        self.reset()
        self.assertTrue(self.read().available)
        # Target id exists only in the legacy tables.
        legacy = dict(role="assistant", time=dict(created=1200, completed=1500),
                      finish="stop", providerID="qwen4", modelID="Qwen4-35B-A3B",
                      tokens=dict(input=20, output=5, reasoning=3,
                                  cache=dict(read=8, write=0), total=36))
        self.writer.execute("INSERT INTO session VALUES(?, 'proj1', ?, NULL, NULL, NULL,"
                            " NULL, 1000, 1800, 20, 5, 3, 8, 0)",
                            (self.other, str(self.root)))
        self.writer.execute("INSERT INTO message VALUES(?,?,1200,1600,?)",
                            ("legacy-answer", self.other, json.dumps(legacy)))
        result = self.read(self.other)
        self.assertTrue(result.available, result.reason)
        self.assertEqual((result.input_tokens, result.output_tokens,
                          result.total_tokens, result.response_count),
                         (28, 8, 36, 1))
        # Same id in both tables: v2 wins even if the legacy copy is corrupt.
        self.writer.execute("INSERT INTO session VALUES(?, 'proj1', ?, NULL, NULL, NULL,"
                            " NULL, 1000, 1800, 90, 4, 3, 8, 0)",
                            (self.native, str(self.root)))
        self.writer.execute("INSERT INTO message VALUES(?,?,1200,1600,'not JSON')",
                            ("legacy-native", self.native))
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.total_tokens, 25)
        # Neither table has the id.
        self.assertEqual(self.read(self.third).reason, "ledger_missing")

    def test_v2_renamed_parent_index_shape_accepted(self):
        if not self.mac:
            return
        # OpenCode 1.18 ships session_v2_parent_time_updated_idx instead of
        # the legacy session_v2_parent_idx. The renamed index must be accepted
        # once its verified leading key column is parent_id in BINARY
        # collation, and the resolved name must satisfy INDEXED BY.
        self.writer.executescript(
            "DROP INDEX session_v2_parent_idx;"
            " CREATE INDEX session_v2_parent_time_updated_idx"
            " ON session_v2(parent_id,time_updated);")
        names = {row[1] for row in self.writer.execute("PRAGMA index_list(session_v2)")}
        self.assertNotIn("session_v2_parent_idx", names)
        self.assertIn("session_v2_parent_time_updated_idx", names)
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.total_tokens, 25)
        # A decoy legacy index whose leading column is not parent_id is
        # skipped, while the validated current-shape index is still selected.
        self.writer.execute(
            "CREATE INDEX session_v2_parent_idx ON session_v2(project_id)")
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.total_tokens, 25)

    def test_v2_large_message_within_limit_accepted(self):
        if not self.mac:
            return
        # OpenCode 1.18 sessions can carry multi-megabyte message payloads
        # (for example summary objects with diffs[].patch). Anything within
        # the bounded per-message cap stays readable.
        data = copy.deepcopy(self.data)
        data["content"] = [{"type": "text", "text": "z" * (4 * self.reader._MIB)}]
        self.set_answer(data)
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.total_tokens, 25)
        self.assertNotIn("SECRET_BODY", repr(result))

    def test_v2_schema_failures_are_ledger_invalid(self):
        if not self.mac:
            return
        for statement in (
                "DROP INDEX session_message_session_time_created_id_idx",
                "DROP INDEX session_message_session_seq_idx",
                "DROP INDEX session_v2_parent_idx",
                "ALTER TABLE session_v2 DROP COLUMN fork_session_id",
                "ALTER TABLE session_v2 DROP COLUMN fork_boundary",
                "ALTER TABLE session_v2 DROP COLUMN time_archived",
                "DROP INDEX session_v2_time_suspended_idx;"
                " ALTER TABLE session_v2 DROP COLUMN time_suspended",
                "ALTER TABLE session_v2 DROP COLUMN model",
                "DROP INDEX session_message_session_type_seq_idx;"
                " ALTER TABLE session_message DROP COLUMN type",
                "DROP INDEX session_message_session_seq_idx;"
                " DROP INDEX session_message_session_type_seq_idx;"
                " ALTER TABLE session_message DROP COLUMN seq",
                "ALTER TABLE project DROP COLUMN worktree",
                "DROP TABLE session_message; CREATE VIEW session_message AS SELECT 1 AS id",
                "DROP TABLE session_v2; CREATE VIEW session_v2 AS SELECT 1 AS id",
                "DROP TABLE project; CREATE VIEW project AS "
                "SELECT 'proj1' AS id, '/' AS worktree",
                "DROP INDEX session_message_session_time_created_id_idx;"
                " CREATE INDEX session_message_session_time_created_id_idx"
                " ON session_message(time_created,id,session_id)",
                "DROP INDEX session_v2_parent_idx;"
                " CREATE INDEX session_v2_parent_idx ON session_v2(project_id)",
                "DROP INDEX session_v2_parent_idx;"
                " CREATE INDEX session_v2_parent_time_updated_idx"
                " ON session_v2(project_id,time_updated)",
                "DROP INDEX session_v2_parent_idx;"
                " CREATE INDEX session_v2_parent_time_updated_idx"
                " ON session_v2(time_updated,parent_id)",
                "DROP INDEX session_message_session_seq_idx;"
                " CREATE UNIQUE INDEX session_message_session_seq_idx"
                " ON session_message(session_id,seq) WHERE seq IS NOT NULL"):
            with self.subTest(statement=statement):
                fixture = OpenCodeReaderV2Tests()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                try:
                    fixture.writer.executescript(statement)
                    result = fixture.read()
                    self.assertFalse(result.available)
                    self.assertEqual(result.reason, "ledger_invalid")
                finally:
                    fixture.doCleanups()

    def test_authorizer_sandbox_and_preflight(self):
        import sqlite3
        import subprocess
        if not self.mac:
            return
        reader = self.reader
        for table, column in (("session_part", "data"), ("part", "data"),
                              ("session_v2", "title"), ("session_v2", "cost"),
                              ("session_v2", "metadata"), ("session_v2", "content"),
                              ("session_message", "content")):
            with self.subTest(denied=(table, column)):
                self.assertEqual(reader._authorize(
                    sqlite3.SQLITE_READ, table, column, "main", None),
                    sqlite3.SQLITE_DENY)
        for table, column in (("session_v2", "model"), ("session_v2", "tokens_input"),
                              ("session_message", "type"), ("session_message", "seq"),
                              ("session_message", "data"), ("project", "worktree")):
            self.assertEqual(reader._authorize(
                sqlite3.SQLITE_READ, table, column, "main", None),
                sqlite3.SQLITE_OK)
        self.assertNotIn("session_part", reader._COLUMNS)
        self.assertNotIn("part", reader._COLUMNS)
        for forbidden in ("content", "title", "cost", "metadata", "agent"):
            self.assertNotIn(forbidden, reader._COLUMNS["session_v2"])
            self.assertNotIn(forbidden, " ".join(reader._FIELDS_V2))
        # Private fields are never projected or echoed.
        self.reset()
        self.writer.execute(
            "UPDATE session_v2 SET title='SECRET_TITLE', slug='SECRET_SLUG',"
            " path='SECRET_PATH', share_url='SECRET_URL', cost=9.5,"
            " summary_diffs='SECRET_DIFF', metadata='SECRET_META',"
            " permission='SECRET_PERM', agent='SECRET_AGENT' WHERE id=?",
            (self.native,))
        self.writer.execute("UPDATE session_part SET data='SECRET_PART_2'")
        result = self.read()
        self.assertTrue(result.available, result.reason)
        for secret in ("SECRET_TITLE", "SECRET_SLUG", "SECRET_PATH", "SECRET_URL",
                       "SECRET_DIFF", "SECRET_META", "SECRET_PERM", "SECRET_AGENT",
                       "SECRET_PART", "SECRET_BODY", "SECRET_PROMPT",
                       "SECRET_STATE"):
            self.assertNotIn(secret, repr(result))
        # Sandbox denies writes to the DB/WAL/SHM and creates nothing.
        self.writer.execute("BEGIN")
        self.writer.execute("DELETE FROM session_message")
        before = self.snapshot()
        self.assertTrue(self.read().available)
        probe = """import os,sys
for path in sys.argv[1:]:
    try:
        os.open(path,os.O_WRONLY|os.O_CREAT)
    except PermissionError:
        continue
    sys.exit(1)
"""
        subprocess.run([*reader._command(self.db)[:-1], "-c", probe, self.db,
                        str(self.db) + "-wal", str(self.db) + "-shm",
                        self.store / "sentinel"], env={}, check=True, timeout=2)
        self.assertEqual(before, self.snapshot())
        self.writer.execute("ROLLBACK")
        # Symlink, hard link, FIFO and journal files are refused before SQLite opens.
        with mock.patch.object(reader, "_run", side_effect=AssertionError):
            for suffix in ("", "-wal", "-shm"):
                path = Path(str(self.db) + suffix)
                saved = self.root / "saved"
                path.rename(saved)
                try:
                    self.assertEqual(self.read().reason,
                                     "reader_unavailable" if suffix else "ledger_missing")
                    path.symlink_to(saved)
                    self.assertEqual(self.read().reason, "ledger_refused")
                    path.unlink()
                    import os
                    os.link(saved, path)
                    self.assertEqual(self.read().reason, "ledger_refused")
                    path.unlink()
                    os.mkfifo(path)
                    self.assertEqual(self.read().reason, "ledger_refused")
                finally:
                    path.unlink(missing_ok=True)
                    saved.rename(path)
            (self.store / "opencode.db-journal").touch()
            self.assertEqual(self.read().reason, "ledger_refused")
            (self.store / "opencode.db-journal").unlink()
            import os
            os.chmod(self.db, 0o666)
            try:
                self.assertEqual(self.read().reason, "ledger_refused")
            finally:
                os.chmod(self.db, 0o600)
            (self.root / "alias").symlink_to(self.store)
            for name in ("alias", "auth.json", ".."):
                with mock.patch.object(reader, "_default_root",
                                       return_value=self.root / name):
                    self.assertEqual(self.read().reason, "ledger_refused")

    def test_v2_digest_stability_and_projection_changes(self):
        if not self.mac:
            return
        first = self.read()
        self.assertTrue(first.available, first.reason)
        baseline = first.ledger_digest
        self.assertEqual(self.read().ledger_digest, baseline)
        # Unrelated session and non-whitelisted fields do not alter the digest.
        self.writer.execute(
            "UPDATE session_v2 SET title='TITLE2', slug='SLUG2', path='/P2',"
            " share_url='U2', cost=99.0, summary_additions=7, summary_diffs='D2',"
            " metadata='M2', permission='P', agent='A2', version='9.9.9',"
            " time_idle=1, time_viewed=2, time_busy=3, idle_outcome='x',"
            " resume_attempts=4 WHERE id=?", (self.native,))
        changed = copy.deepcopy(self.data)
        changed["content"] = [{"type": "text", "text": "DIFFERENT_SECRET"}]
        changed["cost"] = 42.0
        changed["agent"] = "different-agent"
        changed["rawFinish"] = "stop"
        changed["providerState"] = {"changed": True}
        self.set_answer(changed)
        self.writer.execute("UPDATE session_message SET data=? WHERE id='question'",
                            (json.dumps({"role": "user", "text": "CHANGED"}),))
        self.writer.execute("UPDATE session_part SET data='CHANGED_PART'")
        self.insert_session(id=self.other)
        self.add("other-answer", sid=self.other, seq=1, first=1200)
        second = self.read()
        self.assertTrue(second.available, second.reason)
        self.assertEqual(second.ledger_digest, baseline)
        self.writer.execute("DELETE FROM session_message WHERE session_id=?", (self.other,))
        self.writer.execute("DELETE FROM session_v2 WHERE id=?", (self.other,))
        # Each whitelisted projection change yields a new digest and restoring
        # the value restores the baseline digest.
        mutations = (
            ("UPDATE session_v2 SET tokens_input=11",
             "UPDATE session_v2 SET tokens_input=10"),
            ("UPDATE session_v2 SET model=?",
             "UPDATE session_v2 SET model=?"),
            ("UPDATE session_message SET data=json_set(data,'$.tokens.input',11)"
             " WHERE id='answer'",
             "UPDATE session_message SET data=json_set(data,'$.tokens.input',10)"
             " WHERE id='answer'"),
            ("UPDATE session_message SET data=json_set(data,'$.finish','stop')"
             " WHERE id='answer'",
             "UPDATE session_message SET data=json_set(data,'$.finish','tool-calls')"
             " WHERE id='answer'"),
            ("UPDATE session_message SET id='answer-renamed' WHERE id='answer'",
             "UPDATE session_message SET id='answer' WHERE id='answer-renamed'"),
            ("UPDATE session_message SET seq=5 WHERE id='answer'",
             "UPDATE session_message SET seq=2 WHERE id='answer'"),
            ("UPDATE session_message SET type='idle' WHERE id='question'",
             "UPDATE session_message SET type='user' WHERE id='question'"),
            ("UPDATE session_message SET time_updated=1601 WHERE id='question'",
             "UPDATE session_message SET time_updated=1100 WHERE id='question'"),
        )
        model_a = json.dumps({"id": "deepseek-flash", "providerID": "deepseek"})
        model_b = json.dumps({"id": "deepseek-flash", "providerID": "deepseek",
                              "variant": "v2"})
        for apply_sql, restore_sql in mutations:
            with self.subTest(mutation=apply_sql):
                params = ()
                if apply_sql.startswith("UPDATE session_v2 SET model"):
                    params = (model_b,)
                self.writer.execute(apply_sql, params)
                if "tokens.input',11" in apply_sql:
                    self.writer.execute("UPDATE session_v2 SET tokens_input=11")
                result = self.read()
                self.assertTrue(result.available, result.reason)
                self.assertNotEqual(result.ledger_digest, baseline)
                if apply_sql.startswith("UPDATE session_v2 SET model"):
                    self.writer.execute(restore_sql, (model_a,))
                else:
                    self.writer.execute(restore_sql)
                if "tokens.input',11" in apply_sql:
                    self.writer.execute("UPDATE session_v2 SET tokens_input=10")
                self.assertEqual(self.read().ledger_digest, baseline)


class OpenCodeProductionGateTests(unittest.TestCase):
    """Pin the release gate without touching any real OpenCode store."""

    def setUp(self):
        from teamcraft import opencode_usage
        self.reader = opencode_usage

    def test_production_gate_enabled_and_default_root_is_uid_home(self):
        import os
        import pwd
        from types import SimpleNamespace
        self.assertIs(self.reader._PRODUCTION_VERIFIED, True)
        expected_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        self.assertEqual(self.reader._default_root(),
                         expected_home / ".local/share/opencode")
        fake = SimpleNamespace(pw_dir="/nonexistent/uid-home")
        with mock.patch.object(pwd, "getpwuid", return_value=fake) as lookup:
            self.assertEqual(self.reader._default_root(),
                             Path("/nonexistent/uid-home/.local/share/opencode"))
        lookup.assert_called_once_with(os.getuid())

    def test_disabled_gate_rejects_before_any_store_access(self):
        import pwd
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with mock.patch.object(self.reader, "_PRODUCTION_VERIFIED", False), \
                 mock.patch.object(pwd, "getpwuid", side_effect=AssertionError("pwd")), \
                 mock.patch.object(self.reader, "_snapshot",
                                   side_effect=AssertionError("snapshot")), \
                 mock.patch.object(self.reader, "_run",
                                   side_effect=AssertionError("run")), \
                 mock.patch.object(self.reader.sys, "platform", "darwin"), \
                 mock.patch.object(self.reader.os, "access", return_value=True):
                with self.assertRaises(self.reader._Failure) as caught:
                    self.reader._default_root()
                self.assertEqual(str(caught.exception), "reader_unavailable")
                result = self.reader.read_opencode_session(
                    "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ", project_root=str(root),
                    started_at="1970-01-01T00:00:01+00:00",
                    finished_at="1970-01-01T00:00:02+00:00")
                self.assertFalse(result.available)
                self.assertEqual(result.reason, "reader_unavailable")
                self.assertIsNone(result.total_tokens)
