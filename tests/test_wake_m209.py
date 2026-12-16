"""M2-09 durable Wake inbox tests; no Herdr prompts are sent."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from teamcraft import (
    ceo_initialization as init,
    domain,
    events,
    leader,
    runtime_adapter,
    scheduler,
    storage,
    wake,
)


class Clock:
    def __init__(self):
        self.value = datetime(2026, 11, 6, 12, tzinfo=timezone.utc)

    def now(self):
        return self.value

    def advance(self, seconds=1):
        self.value += timedelta(seconds=seconds)


class WakeM209Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-m209-")
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = Clock()
        project = domain.create_project(self.conn, "wake-test", str(Path(self.tmp.name) / "repo"),
                                        clock=self.clock)
        self.project_id = project.id
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id), "wake-test", ttl_seconds=60,
            clock=self.clock,
        )

    def event(self, kind, *, priority=None, dedupe_key=None, task_id=None, seconds=0):
        if seconds:
            self.clock.advance(seconds)
        payload = {}
        if priority is not None:
            payload["priority"] = priority
        if dedupe_key is not None:
            payload["dedupe_key"] = dedupe_key
        return events.append_event(
            self.conn, kind, project_id=self.project_id, task_id=task_id,
            payload_json=json.dumps(payload), clock=self.clock,
        )

    def test_schema_v10_is_complete_and_wake_integrity_triggers_are_present(self):
        self.assertEqual(storage.SCHEMA_VERSION, 17)
        audit = storage.verify_database(self.db)
        self.assertTrue(audit["at_head"])
        self.assertTrue({"wake_cursors", "wakes", "wake_events"} <= set(audit["tables"]))
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('trigger','index')"
        ).fetchall()
        names = {str(row[0]) for row in rows}
        self.assertTrue(storage._V10_TRIGGERS <= names)
        self.assertTrue(storage._V10_INDEXES <= names)

    def test_v11_database_migrates_forward_to_head(self):
        # Build a genuine v11 database by replaying the forward-only ladder,
        # then prove every later step applies cleanly from true v11 physical
        # state.
        v11_db = Path(self.tmp.name) / "v11-forward.db"
        raw = sqlite3.connect(v11_db)
        try:
            for version, statements in storage._MIGRATION_STEPS:
                if version > 11:
                    break
                for statement in statements:
                    raw.execute(statement)
                raw.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, "2026-11-06T00:00:00+00:00"),
                )
                raw.execute(f"PRAGMA user_version={version}")
            raw.commit()
        finally:
            raw.close()
        result = storage.migrate_to_head(v11_db, allow_unverified_location=True)
        self.assertEqual((result.from_version, result.to_version, result.applied),
                         (11, storage.SCHEMA_VERSION,
                          tuple(range(12, storage.SCHEMA_VERSION + 1))))
        self.assertTrue(storage.verify_database(v11_db)["at_head"])

    def test_ingest_merges_same_dedupe_window_and_keeps_highest_priority(self):
        first = self.event("watch.task_progress", priority=20, dedupe_key="task:abc")
        self.clock.advance(2)
        second = self.event("recovery.escalated", priority=100, dedupe_key="task:abc")
        result = wake.ingest_events(self.conn, self.project_id, self.lease,
                                    window_seconds=30, clock=self.clock)
        self.assertEqual((result.scanned_events, result.created_wakes, result.merged_events), (2, 1, 1))
        self.assertEqual(result.cursor.scanned_seq, second.seq)
        self.assertEqual(result.cursor.acknowledged_seq, 0)
        self.assertEqual(result.cursor.processed_seq, 0)
        self.assertEqual(len(result.wakes), 2)
        item = result.wakes[-1]
        self.assertEqual((item.first_seq, item.last_seq, item.event_count, item.priority),
                         (first.seq, second.seq, 2, 100))
        self.assertEqual(item.state, "pending")
        links = self.conn.execute(
            "SELECT event_seq FROM wake_events WHERE wake_id=? ORDER BY event_seq", (item.id,),
        ).fetchall()
        self.assertEqual([int(row[0]) for row in links], [first.seq, second.seq])

    def test_replay_and_restart_do_not_duplicate_wakes_or_event_links(self):
        self.event("task.updated", dedupe_key="task:1")
        first = wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)
        self.conn.close()
        self.conn = storage.connect(self.db)
        second = wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)
        self.assertEqual(first.created_wakes, 1)
        self.assertEqual((second.scanned_events, second.created_wakes, second.merged_events), (0, 0, 0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wakes").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wake_events").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0], 0)

    def test_different_time_windows_create_separate_wakes_and_ineligible_events_advance_cursor(self):
        first = self.event("task.updated", dedupe_key="task:1")
        self.clock.advance(31)
        second = self.event("task.updated", dedupe_key="task:1")
        ignored = self.event("wake.acknowledged", dedupe_key="internal")
        result = wake.ingest_events(self.conn, self.project_id, self.lease,
                                    window_seconds=30, clock=self.clock)
        self.assertEqual(result.cursor.scanned_seq, ignored.seq)
        self.assertEqual((result.created_wakes, result.merged_events), (2, 0))
        rows = wake.list_wakes(self.conn, self.project_id)
        self.assertEqual([item.first_seq for item in rows], [first.seq, second.seq])
        self.assertEqual({item.last_seq for item in rows}, {first.seq, second.seq})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wake_events").fetchone()[0], 2)

    def test_usage_bookkeeping_events_advance_cursor_without_creating_wakes(self):
        self.event("usage.session_binding", dedupe_key="usage:binding")
        self.event("usage.recorded", dedupe_key="usage:recorded")
        self.event("usage.price_snapshot", dedupe_key="usage:price")
        observed = self.event("watch.task_progress", dedupe_key="task:observed")

        result = wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)

        self.assertEqual(result.cursor.scanned_seq, observed.seq)
        self.assertEqual((result.scanned_events, result.created_wakes, result.merged_events),
                         (4, 1, 0))
        rows = wake.list_wakes(self.conn, self.project_id)
        self.assertEqual([(item.first_seq, item.last_seq) for item in rows],
                         [(observed.seq, observed.seq)])

    def test_page_limit_persists_cursor_and_next_tick_finishes_remaining_events(self):
        self.event("task.updated", dedupe_key="one")
        self.clock.advance(1)
        self.event("task.updated", dedupe_key="two")
        first = wake.ingest_events(self.conn, self.project_id, self.lease, limit=1, clock=self.clock)
        second = wake.ingest_events(self.conn, self.project_id, self.lease, limit=1, clock=self.clock)
        self.assertEqual((first.scanned_events, second.scanned_events), (1, 1))
        self.assertLess(first.cursor.scanned_seq, second.cursor.scanned_seq)
        self.assertEqual(second.cursor.scanned_seq, events.current_seq(self.conn))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wake_events").fetchone()[0], 2)

    def test_stale_leader_rolls_back_new_wakes_and_scan_cursor(self):
        self.event("task.updated", dedupe_key="task:1")
        old = self.lease
        self.clock.advance(61)
        renewed = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id), "new-leader", ttl_seconds=60,
            clock=self.clock,
        )
        self.assertGreater(renewed.epoch, old.epoch)
        with self.assertRaises(leader.StaleLeaderError):
            wake.ingest_events(self.conn, self.project_id, old, clock=self.clock)
        self.assertIsNone(wake.get_cursor(self.conn, self.project_id))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wakes").fetchone()[0], 0)

    def test_cursor_schema_rejects_regression_and_out_of_order_ack_processing(self):
        wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)
        with self.assertRaises(sqlite3.IntegrityError):
            with storage.transaction(self.conn):
                self.conn.execute(
                    "UPDATE wake_cursors SET acknowledged_seq=1 WHERE project_id=?",
                    (self.project_id,),
                )
        with self.assertRaises(sqlite3.IntegrityError):
            with storage.transaction(self.conn):
                self.conn.execute(
                    "UPDATE wake_cursors SET scanned_seq=-1 WHERE project_id=?",
                    (self.project_id,),
                )

    def test_acknowledgement_and_processing_fail_closed_without_m208_receipt(self):
        self.event("task.updated", dedupe_key="task:1")
        result = wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)
        wake_id = result.wakes[0].id
        with self.assertRaises(Exception) as ack_error:
            wake.acknowledge_wake(self.conn, self.project_id, wake_id, self.lease,
                                  target_session_id="native", acknowledged_through_seq=1,
                                  clock=self.clock)
        self.assertIn("initialization", str(ack_error.exception).lower())
        with self.assertRaises(Exception) as process_error:
            wake.mark_processed(self.conn, self.project_id, wake_id, self.lease, clock=self.clock)
        self.assertIn("initialization", str(process_error.exception).lower())
        self.assertEqual(wake.list_wakes(self.conn, self.project_id)[0].state, "pending")
        cursor = wake.get_cursor(self.conn, self.project_id)
        self.assertEqual((cursor.acknowledged_seq, cursor.processed_seq), (0, 0))

    def test_admission_fails_closed_before_command_creation_without_m208_receipt(self):
        self.event("task.updated", dedupe_key="task:1")
        result = wake.ingest_events(self.conn, self.project_id, self.lease, clock=self.clock)
        wake_id = result.wakes[0].id
        with self.assertRaisesRegex(Exception, "initialization"):
            wake.admit_pending_wake(self.conn, self.project_id, wake_id, self.lease, clock=self.clock)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0], 0)
        item = wake.list_wakes(self.conn, self.project_id)[0]
        self.assertEqual((item.state, item.target_session_id, item.command_id), ("pending", None, None))

    def test_scheduler_tick_persists_event_intake_before_ceo_gate_refusal(self):
        source = self.event("task.updated", dedupe_key="task:tick")
        runner = scheduler.Scheduler(self.conn, self.project_id, "wake-test",
                                     concurrency_limit=1, clock=self.clock)
        with self.assertRaises(Exception):
            runner.tick()
        cursor = wake.get_cursor(self.conn, self.project_id)
        self.assertEqual(cursor.scanned_seq, source.seq)
        self.assertEqual(wake.list_wakes(self.conn, self.project_id)[0].last_seq, source.seq)


class WakeInterruptedSubmissionM209Tests(unittest.TestCase):
    """A Leader lost during transport leaves UNKNOWN and never resends.

    This is the offline fault matrix's ``sending -> unknown`` boundary: the
    previous executor cannot prove that Herdr did not deliver the Prompt, the
    takeover Leader only records ambiguity, and the dispatcher may not create
    a second Command for the same Wake.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="teamcraft-m209-unknown-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.root.mkdir()
        source = Path(__file__).resolve().parents[1] / ".agents" / "skills"
        for tree in (".agents", ".claude"):
            shutil.copytree(source / "teamcraft-ceo",
                            self.root / tree / "skills/teamcraft-ceo")
            skill = self.root / tree / "skills/teamcraft"
            skill.mkdir(parents=True)
            shutil.copy2(source / "teamcraft/SKILL.md", skill / "SKILL.md")
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.clock = Clock()
        state = {
            "version": runtime_adapter.STATE_VERSION,
            "team_id": "team-m209-unknown",
            "project_root": str(self.root),
            "herdr_session": {"server_id": "srv-m209-unknown",
                             "socket_path": "/tmp/herdr-m209-unknown.sock"},
            "created_at": 1,
            "members": {"ceo": {
                "name": "ceo", "role": "ceo", "responsibility": "lead",
                "kind": "codex", "task": "initialize project",
                "ownership": [], "read_only": True, "cwd": str(self.root),
                "from_pane_id": "w1:p1", "pane_id": "w1:p1",
                "terminal_id": "terminal-m209-unknown",
                "agent_session": {"kind": "native", "value": "native-m209"},
                "agent_args": [], "opencode_config_content": None,
                "direction": None, "start_timeout_ms": 30_000,
                "phase": "prompt_submitted",
                "prompt_may_have_been_delivered": True,
                "live_state": "working", "error": None, "task_id": None,
                "attempt_id": None, "session_id": None,
                "created_at": 1, "updated_at": 1,
            }},
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        self.project_id = runtime_adapter.project_id_for_root(
            self.conn, str(self.root))
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id), "m209-test",
            ttl_seconds=60, clock=self.clock)
        _, nonce = init.discover_and_issue(
            self.conn, self.project_id, "ceo", nonce_ttl_seconds=300,
            clock=self.clock)
        init.mark_bootstrap_unknown(
            self.conn, self.project_id, nonce, lease=self.lease,
            clock=self.clock)
        init.record_bootstrap_submitted_assumed(
            self.conn, self.project_id, nonce,
            native_session_id="native-m209", session_state="idle",
            lease=self.lease, clock=self.clock)

    def count(self, sql, *params):
        return int(self.conn.execute(sql, params).fetchone()[0])

    def sending_wake(self):
        events.append_event(
            self.conn, "task.updated", project_id=self.project_id,
            payload_json=json.dumps({"dedupe_key": "task:interrupted"}),
            clock=self.clock,
        )
        item = wake.ingest_events(
            self.conn, self.project_id, self.lease, clock=self.clock).wakes[0]
        admitted = wake.admit_pending_wake(
            self.conn, self.project_id, item.id, self.lease, clock=self.clock)
        self.assertEqual(
            (admitted.wake.state, admitted.command.state), ("sending", "running"))
        return item, admitted

    def test_interrupted_sending_becomes_unknown_and_is_never_auto_resent(self):
        item, admitted = self.sending_wake()
        command_id = admitted.command.id
        self.assertEqual(self.count("SELECT COUNT(*) FROM commands"), 1)

        # A takeover Leader proves the old executor is fenced, but the old
        # Herdr call may already have happened: recovery records ambiguity.
        old_lease = self.lease
        self.clock.advance(61)
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "recovery-leader", ttl_seconds=60, clock=self.clock)
        self.assertGreater(self.lease.epoch, old_lease.epoch)

        recovered = wake.recover_interrupted_submissions(
            self.conn, self.project_id, self.lease, clock=self.clock)
        self.assertEqual([row.id for row in recovered], [item.id])
        unknown = recovered[0]
        self.assertEqual(unknown.state, "unknown")
        self.assertEqual(unknown.command_id, command_id)
        self.assertIn("inspect Herdr", unknown.detail or "")
        self.assertEqual(
            self.conn.execute(
                "SELECT state FROM commands WHERE id=?", (command_id,)
            ).fetchone()[0],
            "unknown",
        )
        cursor = wake.get_cursor(self.conn, self.project_id)
        self.assertEqual((cursor.acknowledged_seq, cursor.processed_seq), (0, 0))
        self.assertEqual(self.count("SELECT COUNT(*) FROM commands"), 1)
        self.assertEqual(
            self.count("SELECT COUNT(*) FROM events WHERE kind='wake.unknown'"), 1)

        # No automatic retry: the row is no longer pending, so admission is
        # refused before any second Command or Prompt reservation can exist.
        with self.assertRaisesRegex(Exception, "only pending Wakes"):
            wake.admit_pending_wake(
                self.conn, self.project_id, item.id, self.lease, clock=self.clock)
        self.assertEqual(self.count("SELECT COUNT(*) FROM commands"), 1)
        self.assertEqual(
            self.count("SELECT COUNT(*) FROM events WHERE kind='wake.sending'"), 1)

        # CAS/idempotency: a repeated recovery cannot write a second UNKNOWN
        # record or emit another recovery event for an already-settled row.
        self.assertEqual(
            wake.recover_interrupted_submissions(
                self.conn, self.project_id, self.lease, clock=self.clock),
            (),
        )
        self.assertEqual(
            self.count("SELECT COUNT(*) FROM events WHERE kind='wake.unknown'"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM commands"), 1)

        # The transport result slot is closed; only explicit reconciliation
        # may settle UNKNOWN, and it never creates a replacement Command.
        with self.assertRaisesRegex(Exception, "only a sending Wake"):
            wake.record_submission_result(
                self.conn, self.project_id, item.id, self.lease,
                outcome="submitted", receipt_json='{"accepted":true}',
                clock=self.clock)
        settled = wake.reconcile_wake_delivery(
            self.conn, self.project_id, item.id, self.lease, delivered=True,
            actor="operator", note="Herdr pane history shows the prompt",
            evidence_json='{"observed_prompt":true}', clock=self.clock)
        self.assertEqual(settled.state, "submitted")
        self.assertEqual(
            self.conn.execute(
                "SELECT state FROM commands WHERE id=?", (command_id,)
            ).fetchone()[0],
            "confirmed",
        )
        self.assertEqual(self.count("SELECT COUNT(*) FROM commands"), 1)
        self.assertEqual(
            self.count("SELECT COUNT(*) FROM events WHERE kind='wake.sending'"), 1)
        with self.assertRaisesRegex(Exception, "only an UNKNOWN Wake"):
            wake.reconcile_wake_delivery(
                self.conn, self.project_id, item.id, self.lease, delivered=False,
                actor="operator", note="second inspection",
                evidence_json='{"observed_prompt":false}', clock=self.clock)


if __name__ == "__main__":
    unittest.main()
