"""Lane E collector integration contracts.

The SQLite reader has its own focused fixtures below this module in the Lane E
implementation.  These tests deliberately isolate the terminal transaction:
the reader is replaced with one already-validated ``RolloutUsage`` fact.
"""
from __future__ import annotations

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
                    "agent_session": None, "agent_args": ["--standalone"], "phase": phase,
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
                "UPDATE message SET data=zeroblob(1048577)",
                "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<4096)"
                " INSERT INTO message SELECT 'm'||i,'ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ',1200,1500,'{}' FROM n",
                "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<17)"
                " INSERT INTO message SELECT 'm'||i,'ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ',1200,1500,zeroblob(1000000) FROM n"):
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
