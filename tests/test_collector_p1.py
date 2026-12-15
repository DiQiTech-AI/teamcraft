"""Focused P1 acceptance tests for terminal collection requests."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import (briefs, domain, harness_usage, runtime_adapter, scheduler,
                       storage, usage, worker_reports)
from teamcraft.errors import ValidationError


class _Clock:
    def now(self):
        return datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


class TerminalCollectionRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-p1-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.db = root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = _Clock()
        self.project = domain.create_project(self.conn, "p1", str(root), clock=self.clock)

    def _attempt(self):
        task = domain.create_task(self.conn, self.project.id, "work", clock=self.clock)
        task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied", expected_version=task.version, clock=self.clock)
        return domain.create_attempt(self.conn, task.id, expected_version=task.version, clock=self.clock)

    def _requests(self, attempt_id):
        return self.conn.execute("SELECT event_id, payload_json FROM events WHERE kind=? AND attempt_id=?", ("usage.collection_requested", attempt_id)).fetchall()

    def test_every_real_terminal_transition_enqueues_one_canonical_request(self):
        cases = (("created", "abandon"), ("starting", "start_failed"), ("active", "finish"), ("active", "fail"), ("unknown", "reconciled_cancelled"))
        for start, finish in cases:
            attempt = self._attempt()
            if start in {"starting", "active", "unknown"}:
                domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            if start in {"active", "unknown"}:
                domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
            if start == "unknown":
                domain.transition_attempt(self.conn, attempt.id, "runtime_lost", clock=self.clock)
            domain.transition_attempt(self.conn, attempt.id, finish, clock=self.clock)
            rows = self._requests(attempt.id)
            self.assertEqual(len(rows), 1)
            event_id, payload_json = rows[0]
            self.assertEqual(event_id, "evt-ucq-" + hashlib.sha256(json.dumps(attempt.id, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()[:40])
            payload = json.loads(payload_json)
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(payload["attempt_id"], attempt.id)
            self.assertIn(payload["status"], domain.TERMINAL_ATTEMPT_STATUSES)
            self.assertEqual(payload["finished_at"], self.clock.now().isoformat())

    def test_unknown_is_not_a_terminal_collection_request(self):
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
        domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
        domain.transition_attempt(self.conn, attempt.id, "runtime_lost", clock=self.clock)
        self.assertEqual(self._requests(attempt.id), [])

    def test_request_rolls_back_with_failed_outer_transaction(self):
        attempt = self._attempt()
        with self.assertRaises(RuntimeError):
            with storage.transaction(self.conn):
                domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
                raise RuntimeError("inject rollback")
        self.assertEqual(self._requests(attempt.id), [])
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "created")

    def test_missing_confirmed_native_identity_is_sealed_unavailable(self):
        """A terminal request cannot guess the native id from a file name."""
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
        root = Path(self.tmp.name).resolve()
        final = harness_usage.collect_terminal_usage(
            self.conn, self.project.id, attempt.id, sessions_root=root,
            clock=self.clock)
        self.assertEqual(final.kind, "usage.collection_finalized")
        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["reason_code"], "identity_missing")
        self.assertIsNone(payload["binding_event_id"])
        self.assertIsNone(payload["ledger_digest"])
        self.assertIsNone(payload["usage_id"])
        self.assertEqual(final, harness_usage.collect_terminal_usage(
            self.conn, self.project.id, attempt.id, sessions_root=root,
            clock=self.clock))

    def test_drain_requires_positive_limit(self):
        root = Path(self.tmp.name).resolve()
        for value in (0, -1, True, "1"):
            with self.assertRaises(ValidationError):
                harness_usage.drain_terminal_usage(
                    self.conn, self.project.id, sessions_root=root, limit=value,
                    clock=self.clock)

    def _runtime_state(self, attempt, phase, live_state=None):
        return {
            "team_id": "team-p1", "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-p1"}, "created_at": 1,
            "members": {"dev": {
                "name": "dev", "role": "developer", "responsibility": "test",
                "kind": "codex", "task": "test", "ownership": [],
                "read_only": False, "cwd": self.project.repo_path,
                "from_pane_id": "from", "pane_id": "pane", "terminal_id": "term",
                "agent_session": {"value": "00000000-0000-0000-0000-000000000001"},
                "agent_args": [], "phase": phase, "live_state": live_state,
                "task_id": attempt.task_id, "attempt_id": attempt.id,
                "session_id": None,
            }},
        }

    def test_final_worker_report_enters_terminal_request_once(self):
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
        domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
        brief = briefs.create_attempt_brief(self.conn, attempt.id,
                                            content={"milestones": [{"id": "final"}]})
        report = {"schema_version": 1, "task_id": attempt.task_id,
                  "attempt_id": attempt.id, "task_version": brief.task_version,
                  "brief_digest": brief.brief_digest, "report_kind": "final",
                  "outcome": "completed", "milestone_id": "final",
                  "summary": "done", "usage": {"total_tokens": None}}
        worker_reports.record_worker_report(self.conn, report, clock=self.clock)
        worker_reports.record_worker_report(self.conn, report, clock=self.clock)
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "finished")
        self.assertEqual(len(self._requests(attempt.id)), 1)

        self.assertEqual(self._final_count(attempt.id), 1)

    def test_runtime_completed_enters_request_and_idle_does_not(self):
        idle = self._attempt()
        runtime_adapter.sync_state(self.conn, self._runtime_state(idle, "start_requested"), clock=self.clock)
        runtime_adapter.sync_state(self.conn, self._runtime_state(idle, "agent_started", "idle"), clock=self.clock)
        self.assertEqual(domain.get_attempt(self.conn, idle.id).status, "active")
        self.assertEqual(self._requests(idle.id), [])
        runtime_adapter.sync_state(self.conn, self._runtime_state(idle, "completed", "done"), clock=self.clock)
        self.assertEqual(domain.get_attempt(self.conn, idle.id).status, "finished")
        self.assertEqual(len(self._requests(idle.id)), 1)

        self.assertEqual(self._final_count(idle.id), 1)

    def test_release_starting_attempt_abandons_once(self):
        attempt = self._attempt()
        state = self._runtime_state(attempt, "start_requested")
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        state["members"]["dev"]["phase"] = "released"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        self.assertEqual(len(self._requests(attempt.id)), 1)

    def test_runtime_bundle_drains_only_after_successful_commit(self):
        attempt = self._attempt()
        state = self._runtime_state(attempt, "start_requested")
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        state["members"]["dev"]["phase"] = "released"

        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with runtime_adapter.storage.transaction(self.conn):
                runtime_adapter.sync_state(self.conn, state, clock=self.clock)
                self.assertEqual(self._final_count(attempt.id), 0)
                raise RuntimeError("rollback")
        self.assertEqual(self._requests(attempt.id), [])
        with runtime_adapter.storage.transaction(self.conn):
            runtime_adapter.sync_state(self.conn, state, clock=self.clock)
            self.assertEqual(self._final_count(attempt.id), 0)
        self.assertEqual(self._final_count(attempt.id), 1)

    def test_recovery_cancel_after_unknown(self):
        from teamcraft import commands, leader, recovery

        attempt = self._attempt()
        state = self._runtime_state(attempt, "start_requested")
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        domain.transition_attempt(self.conn, attempt.id, "runtime_lost", clock=self.clock)
        self.assertEqual(self._requests(attempt.id), [])
        command = recovery.request_action(
            self.conn, task_id=attempt.task_id, attempt_id=attempt.id, action="cancel",
            actor="human", reason="inspect", idempotency_key="p1-cancel", clock=self.clock)
        commands.claim_command(self.conn, command.id, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id), "leader",
            ttl_seconds=60, clock=self.clock)
        recovery.confirm_cancellation(
            self.conn, attempt.id, command_id=command.id, lease=lease, clock=self.clock,
            evidence={"identity_verified": True, "process_alive": False,
                      "terminal_id": "term", "native_session_id":
                          state["members"]["dev"]["agent_session"]["value"]})
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "cancelled")
        self.assertEqual(len(self._requests(attempt.id)), 1)

    def test_drain_consumes_committed_requests_in_order(self):
        attempts = [self._attempt() for _ in range(3)]
        root = self.db.parent
        with self.assertRaises(ValidationError):
            harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempts[0].id, sessions_root=root)
        for attempt in reversed(attempts):
            with storage.transaction(self.conn):
                domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
                with self.assertRaises(ValidationError):
                    harness_usage.collect_terminal_usage(
                        self.conn, self.project.id, attempt.id, sessions_root=root)
        page = harness_usage.drain_terminal_usage(
            self.conn, self.project.id, sessions_root=root, limit=2)
        self.assertEqual([e.attempt_id for e in page], [attempts[2].id, attempts[1].id])

    def test_collect_leaves_a_native_observation_window_pending(self):
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
        with mock.patch.object(
                harness_usage, "_identity",
                return_value=harness_usage._Identity("codex", reason="native_pending")):
            with self.assertRaises(harness_usage.CollectionPending):
                harness_usage.collect_terminal_usage(
                    self.conn, self.project.id, attempt.id, sessions_root=self.db.parent,
                    clock=self.clock)
        self.assertEqual(self._final_count(attempt.id), 0)

    def test_drain_skips_pending_window_and_continues_page(self):
        first, second = self._attempt(), self._attempt()
        domain.transition_attempt(self.conn, first.id, "abandon", clock=self.clock)
        domain.transition_attempt(self.conn, second.id, "abandon", clock=self.clock)
        marker = object()
        with mock.patch.object(
                harness_usage, "collect_terminal_usage",
                side_effect=[harness_usage.CollectionPending("pending"), marker]) as collect:
            result = harness_usage.drain_terminal_usage(
                self.conn, self.project.id, sessions_root=self.db.parent, limit=2,
                clock=self.clock)
        self.assertEqual(result, (marker,))
        self.assertEqual([call.args[2] for call in collect.call_args_list], [first.id, second.id])
        self.assertEqual(self._final_count(first.id), 0)

    def test_collect_retries_once_when_missing_identity_becomes_verified(self):
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
        missing = harness_usage._Identity("codex", reason="identity_missing")
        verified = harness_usage._Identity(
            "codex", "00000000-0000-0000-0000-000000000123",
            session="session", terminal="term", pane="pane")
        with mock.patch.object(harness_usage, "_identity",
                               side_effect=[missing, verified, verified, verified]) as identity:
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id, sessions_root=self.db.parent,
                clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(identity.call_count, 4)
        self.assertEqual(payload["native_session_id"], verified.native)
        self.assertEqual(payload["reason_code"], "ledger_missing")

    def test_scheduler_tick_drains_crash_recovery_requests_before_dispatch(self):
        attempt = self._attempt()
        domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
        root = self.db.parent
        service = scheduler.Scheduler(self.conn, self.project.id, "p1-scheduler",
                                      concurrency_limit=1, clock=self.clock)
        def dispatch(*args, **kwargs):
            self.assertEqual(self._final_count(attempt.id), 1)

        with mock.patch.object(harness_usage, "default_sessions_root", return_value=root), \
             mock.patch.object(scheduler, "dispatch_ready", side_effect=dispatch) as reserve:
            service.tick()
            reserve.assert_called_once()

    def _final_count(self, attempt_id):
        return self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE attempt_id=? "
            "AND kind='usage.collection_finalized'", (attempt_id,),
        ).fetchone()[0]

    def _claimed_worker(self, *, ttl=120):
        from teamcraft import leader

        self.worker = self._attempt()
        state = self._runtime_state(self.worker, "start_requested")
        state["members"]["dev"]["agent_session"] = None
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id), "dev-test",
            ttl_seconds=ttl, clock=self.clock)
        claim = dict(team_id="team-p1", member="dev", task_id=self.worker.task_id,
                     attempt_id=self.worker.id, lease=self.lease, clock=self.clock)
        self.coords = dict(pane_id="pane", terminal_id="term")
        self.start = runtime_adapter.stage_claim(self.conn, stage="agent.start", **claim)
        runtime_adapter.stage_confirm(self.conn, self.start.id, lease=self.lease,
                                      evidence=self.coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        self.prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt", payload=dict(wait=True, timeout_ms=30000), **claim)

    def _submitted_worker(self):
        runtime_adapter.record_prompt_delivery(self.conn, self.prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(
            self.conn, self.prompt.id, lease=self.lease, clock=self.clock,
            evidence=dict(self.coords, transport="submitted", agent_session=None))

    def _observation(self, value="00000000-0000-0000-0000-000000000123", **extra):
        return runtime_adapter.record_worker_native(
            self.conn, self.project.id, attempt_id=self.worker.id, command_id=self.prompt.id,
            agent=dict(self.coords, name="dev", agent="codex",
                       agent_session=dict(value=value, source="herdr:codex", **extra)),
            outcome="verified", lease=self.lease, clock=self.clock)

    def test_crashed_window_expires_without_starving_the_next_request(self):
        self._claimed_worker()
        domain.transition_attempt(self.conn, self.worker.id, "finish", clock=self.clock)
        ready = self._attempt()
        domain.transition_attempt(self.conn, ready.id, "abandon", clock=self.clock)
        options = dict(limit=1, sessions_root=self.db.parent, clock=self.clock)
        with mock.patch.object(harness_usage, "_discover", side_effect=AssertionError):
            result, = harness_usage.drain_terminal_usage(self.conn, self.project.id, **options)
            self.assertEqual(result.attempt_id, ready.id)
            self.assertEqual(self._final_count(self.worker.id), 0)
            expiry = self.clock.now() + timedelta(seconds=60)
            with mock.patch.object(self.clock, "now", return_value=expiry):
                result, = harness_usage.drain_terminal_usage(self.conn, self.project.id, **options)
            self.assertEqual(result.attempt_id, self.worker.id)
            self.assertEqual(json.loads(result.payload_json)["reason_code"], "identity_missing")

    def test_member_only_is_never_a_proof_after_window_expiry(self):
        self._claimed_worker()
        self._submitted_worker()
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET agent_session_json=? WHERE name='dev'",
                              (json.dumps({"value": "00000000-0000-0000-0000-000000000123"}),))
        domain.transition_attempt(self.conn, self.worker.id, "finish", clock=self.clock)
        after = self.clock.now() + timedelta(seconds=61)
        with mock.patch.object(self.clock, "now", return_value=after), \
                mock.patch.object(harness_usage, "_discover", side_effect=AssertionError):
            result, = harness_usage.drain_terminal_usage(
                self.conn, self.project.id, sessions_root=self.db.parent, clock=self.clock)
            self.assertEqual(json.loads(result.payload_json)["reason_code"], "identity_missing")
            self.assertEqual(self._observation(), "sealed")
        self.assertFalse(usage.list_usage(self.conn, self.project.id))

    def test_late_inspect_after_window_can_verify_reconciled_transport(self):
        self._claimed_worker()
        runtime_adapter.record_prompt_delivery(self.conn, self.prompt.id, "submitted", clock=self.clock)
        runtime_adapter.reconcile_submitted_prompt(
            self.conn, self.prompt.id, member="dev", lease=self.lease, actor="human",
            reason="inspect", clock=self.clock)
        after = self.clock.now() + timedelta(seconds=61)
        with mock.patch.object(self.clock, "now", return_value=after):
            self.assertEqual(self._observation(), "verified")
            self.assertEqual(harness_usage._identity(
                self.conn, self.project.id, self.worker, clock=self.clock).native,
                "00000000-0000-0000-0000-000000000123")

    def test_two_drains_recheck_verified_identity_and_seal_one_marker(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self._claimed_worker()
        self._submitted_worker()
        self.assertEqual(self._observation(), "verified")
        domain.transition_attempt(self.conn, self.worker.id, "finish", clock=self.clock)
        barrier = Barrier(2)

        def observe(identity, root):
            barrier.wait(timeout=5)
            return None, "ledger_missing"

        def drain():
            conn = storage.connect(self.db)
            try:
                return harness_usage.drain_terminal_usage(
                    conn, self.project.id, sessions_root=self.db.parent, clock=self.clock)
            finally:
                conn.close()

        with mock.patch.object(harness_usage, "_observe", side_effect=observe), \
                ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(drain), pool.submit(drain)
            self.assertEqual(a.result(), b.result())
        self.assertEqual(self._final_count(self.worker.id), 1)

    def test_short_lease_rolls_back_claim_delivery_and_window(self):
        with self.assertRaisesRegex(runtime_adapter.RuntimeAdapterError, "lease too short"):
            self._claimed_worker(ttl=59)
        for table, clause in (("commands", "kind='agent.prompt'"),
                              ("prompt_deliveries", "1"),
                              ("events", "kind='member.native_window'")):
            self.assertFalse(self.conn.execute(f"SELECT 1 FROM {table} WHERE {clause}").fetchone())

    def test_worker_cas_rollback_lease_and_idempotence(self):
        from teamcraft import events, leader, wake

        self._claimed_worker()
        self._submitted_worker()
        before = runtime_adapter.team_view(self.conn)["members"]["dev"]
        with mock.patch.object(events, "append_event_idempotent", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self._observation()
        self.assertEqual(runtime_adapter.team_view(self.conn)["members"]["dev"], before)
        self.assertEqual(self._observation(secret="discard"), "verified")
        changes = self.conn.total_changes
        self.assertEqual(self._observation(), "verified")
        self.assertEqual(changes, self.conn.total_changes)
        self.assertEqual(self._observation("00000000-0000-0000-0000-000000000124"), "conflict")
        after = runtime_adapter.team_view(self.conn)["members"]["dev"]
        self.assertEqual(after.pop("agent_session"), dict(
            value="00000000-0000-0000-0000-000000000123", source="herdr:codex"))
        before.pop("agent_session")
        self.assertEqual(before, after)
        self.assertEqual(harness_usage._worker_native_evidence(
            self.conn, self.project.id, self.worker), ("conflict", None))
        suffix = hashlib.sha256(json.dumps(
            [self.worker.id, self.prompt.id], separators=(",", ":")).encode()).hexdigest()[:40]
        for prefix in ("wnw", "wnr", "wnc"):
            event = events.get_event(self.conn, "evt-" + prefix + "-" + suffix)
            self.assertIsNone(wake._candidate(event, 60))
            self.assertNotIn("discard", event.payload_json)
        leader.release(self.conn, self.lease.scope, self.lease.holder_id, clock=self.clock)
        with self.assertRaises(leader.StaleLeaderError):
            self._observation()

    def test_wait_terminal_before_submit_then_observation_drains_once(self):
        self._claimed_worker()
        domain.transition_attempt(self.conn, self.worker.id, "finish", clock=self.clock)
        with self.assertRaises(harness_usage.CollectionPending):
            harness_usage.collect_terminal_usage(
                self.conn, self.project.id, self.worker.id, sessions_root=self.db.parent, clock=self.clock)
        self.assertEqual(self._final_count(self.worker.id), 0)
        self._submitted_worker()
        with mock.patch.object(harness_usage, "default_sessions_root", return_value=self.db.parent):
            self.assertEqual(self._observation(), "verified")
        self.assertEqual(self._final_count(self.worker.id), 1)
        with mock.patch.object(harness_usage, "_observe", side_effect=AssertionError):
            self.assertEqual(self._observation(), "sealed")
            marker = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, self.worker.id, sessions_root=self.db.parent, clock=self.clock)
        self.assertEqual(json.loads(marker.payload_json)["reason_code"], "ledger_missing")

    def test_other_teamcraft_session_or_shared_native_never_accepted(self):
        self._claimed_worker()
        self._submitted_worker()
        other = self._attempt()
        session = domain.register_session(self.conn, other.id, "codex", pane_id="other",
                                          state="unknown", clock=self.clock)
        self.assertEqual(self._observation(session.id), "conflict")
        self.assertIsNone(runtime_adapter.team_view(self.conn)["members"]["dev"]["agent_session"])

    def test_cross_attempt_verified_veto_survives_removed_member(self):
        from teamcraft import events
        self._claimed_worker()
        self._submitted_worker()
        other = self._attempt()
        events.append_event(self.conn, "member.native_verified", project_id=self.project.id,
                            task_id=other.task_id, attempt_id=other.id,
                            payload_json=json.dumps(dict(native_session_id=
                                "00000000-0000-0000-0000-000000000123")), clock=self.clock)
        self.assertEqual(self._observation(), "conflict")

    def test_evidence_rejects_forged_verified_payload_and_wrong_selection(self):
        from teamcraft import events

        self._claimed_worker()
        self._submitted_worker()
        self.assertEqual(self._observation(), "verified")
        # The event key alone must never be accepted as proof.  A forged
        # payload no longer agrees with the member CAS value and is a veto.
        events.append_event(self.conn, "member.native_verified", project_id=self.project.id,
                            task_id=self.worker.task_id, attempt_id=self.worker.id,
                            event_id="forged-native-proof",
                            payload_json=json.dumps({"native_session_id": "forged"}), clock=self.clock)
        self.assertEqual(harness_usage._worker_native_evidence(
            self.conn, self.project.id, self.worker), ("conflict", None))

    def test_evidence_rejects_wrong_route_selection(self):
        from teamcraft import events

        self._claimed_worker()
        # A route selection for a different harness invalidates the whole
        # proof chain before any late native value is trusted.
        events.append_event(self.conn, "route.decided", project_id=self.project.id,
                            task_id=self.worker.task_id, attempt_id=self.worker.id,
                            payload_json=json.dumps({"attempt_id": self.worker.id,
                                                     "selection": {"harness": "opencode"}}), clock=self.clock)
        self.assertEqual(harness_usage._worker_native_evidence(
            self.conn, self.project.id, self.worker), ("conflict", None))

    def test_evidence_rejects_forked_worker_even_after_verified_event(self):
        self._claimed_worker()
        self._submitted_worker()
        self.assertEqual(self._observation(), "verified")
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET agent_args_json=? WHERE attempt_id=?",
                              (json.dumps(["fork"]), self.worker.id))
        self.assertEqual(harness_usage._worker_native_evidence(
            self.conn, self.project.id, self.worker), ("conflict", None))

    def test_pending_and_unavailable_override_known_budget_dimensions(self):
        attempt = self._attempt()
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact",
            locality="local", price_version="v1",
            task_id=attempt.task_id, attempt_id=attempt.id,
            input_tokens=10, output_tokens=5, total_tokens=15,
            cost_microunits=3, currency="USD", recorded_at=self.clock.now().isoformat(),
        ))

        def dimensions():
            used = usage.task_token_usage(self.conn, self.project.id, attempt.task_id)
            return used.input_tokens, used.output_tokens, used.cost_microunits

        self.assertEqual(dimensions(), (10, 5, 3))
        domain.transition_attempt(self.conn, attempt.id, "abandon", clock=self.clock)
        self.assertEqual(dimensions(), (None, None, None))
        final = harness_usage.collect_terminal_usage(
            self.conn, self.project.id, attempt.id, sessions_root=self.db.parent,
            clock=self.clock)
        self.assertEqual(json.loads(final.payload_json)["status"], "unavailable")
        self.assertEqual(dimensions(), (None, None, None))
