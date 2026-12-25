"""Tests for CEO self-echo Wake noise suppression and audited wake-dismiss."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import (
    ceo_initialization as init,
    domain,
    events,
    leader,
    runtime_adapter,
    storage,
    wake,
)
from teamcraft.errors import NotFoundError, ValidationError

TEAMCTL_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / ".agents"
    / "skills"
    / "teamcraft"
    / "scripts"
    / "teamctl.py"
)


def _load_teamctl():
    spec = importlib.util.spec_from_file_location(
        "teamctl_wake_noise_dismiss", TEAMCTL_SCRIPT,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEAMCTL = _load_teamctl()


class _Clock:
    def __init__(self) -> None:
        self.value = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.value

    def advance(self, seconds: int = 1) -> None:
        self.value += timedelta(seconds=seconds)


def _bootstrap_initialized_project(
    root: Path, *, clock: _Clock | None = None,
) -> tuple[storage.TeamCraftConnection, str, leader.Lease]:
    """Provision a real TeamCraft project with a properly initialized CEO."""
    root.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parents[1] / ".agents" / "skills"
    ceo_dst = root / ".agents" / "skills" / "teamcraft-ceo"
    if not ceo_dst.exists():
        shutil.copytree(source / "teamcraft-ceo", ceo_dst)
    skill_dst = root / ".agents" / "skills" / "teamcraft"
    skill_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source / "teamcraft" / "SKILL.md", skill_dst / "SKILL.md")

    conn, _ = runtime_adapter.open_runtime(root)
    state = {
        "version": runtime_adapter.STATE_VERSION,
        "team_id": "team-wake-noise",
        "project_root": str(root),
        "herdr_session": {
            "server_id": "srv-wake-noise",
            "socket_path": str(root / "herdr.sock"),
        },
        "created_at": 1,
        "members": {
            "ceo": {
                "name": "ceo",
                "role": "ceo",
                "responsibility": "lead",
                "kind": "codex",
                "task": "lead the project",
                "ownership": [],
                "read_only": True,
                "cwd": str(root),
                "from_pane_id": "w1:p1",
                "pane_id": "w1:p1",
                "terminal_id": "term-wake-noise",
                "agent_session": {"kind": "native", "value": "native-ceo-1"},
                "agent_args": [],
                "opencode_config_content": None,
                "direction": None,
                "start_timeout_ms": 30_000,
                "phase": "prompt_submitted",
                "prompt_may_have_been_delivered": True,
                "live_state": "idle",
                "error": None,
                "task_id": None,
                "attempt_id": None,
                "session_id": None,
                "created_at": 1,
                "updated_at": 1,
            },
        },
    }
    runtime_adapter.sync_state(conn, state)
    project_id = runtime_adapter.project_id_for_root(conn, str(root))
    assert project_id is not None
    lease = leader.acquire_or_renew(
        conn,
        leader.project_scope(project_id),
        "wake-noise-holder",
        ttl_seconds=3600,
        clock=clock,
    )
    _, nonce = init.discover_and_issue(
        conn, project_id, "ceo", nonce_ttl_seconds=300, clock=clock,
    )
    init.mark_bootstrap_unknown(
        conn, project_id, nonce, lease=lease, clock=clock,
    )
    initialized = init.record_bootstrap_submitted_assumed(
        conn,
        project_id,
        nonce,
        native_session_id="native-ceo-1",
        session_state="idle",
        lease=lease,
        clock=clock,
    )
    with storage.transaction(conn):
        conn.execute(
            "UPDATE members SET session_id=? WHERE name='ceo'",
            (initialized.teamcraft_session_id,),
        )
    return conn, project_id, lease


class WakeNoiseAndDismissTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-wake-noise-")
        self.addCleanup(self.tmp.cleanup)
        self.clock = _Clock()
        self.root = Path(self.tmp.name).resolve() / "repo"
        self.conn, self.project_id, self.lease = _bootstrap_initialized_project(
            self.root, clock=self.clock,
        )
        self.addCleanup(self.conn.close)
        # Advance cursor past bootstrap events so each test starts cleanly.
        wake.ingest_events(
            self.conn, self.project_id, self.lease, clock=self.clock,
        )

    def _append(
        self,
        kind: str,
        payload: dict,
        *,
        task_id: str | None = None,
        seconds: int = 1,
    ) -> events.Event:
        self.clock.advance(seconds)
        return events.append_event(
            self.conn,
            kind,
            project_id=self.project_id,
            task_id=task_id,
            payload_json=json.dumps(payload, sort_keys=True),
            clock=self.clock,
        )

    def _seed_task(self, title: str, status: str) -> str:
        task = domain.create_task(
            self.conn,
            self.project_id,
            title,
            clock=self.clock,
        )
        if status != "queued":
            now = self.clock.now().isoformat()
            with storage.transaction(self.conn):
                self.conn.execute(
                    "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (status, now, task.id),
                )
        return task.id

    def _seed_legacy_pending_wake(
        self,
        ev: events.Event,
        *,
        priority: int = 50,
        dedupe_key: str | None = None,
    ) -> str:
        """Insert a pending Wake directly as historical pre-filter DB state."""
        wake_id = f"wake_hist_{ev.seq}"
        now = self.clock.now().isoformat()
        digest = wake._event_digest(None, ev)
        key = dedupe_key or f"{ev.kind}:{ev.task_id or '-'}:-"
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO wakes (id, project_id, target_ceo_name, target_session_id, "
                "dedupe_key, window_start, priority, state, first_seq, last_seq, "
                "event_count, event_digest, created_at, updated_at) "
                "VALUES (?, ?, 'ceo', NULL, ?, ?, ?, 'pending', ?, ?, 1, ?, ?, ?)",
                (wake_id, self.project_id, key, now, priority, ev.seq, ev.seq, digest, now, now),
            )
            self.conn.execute(
                "INSERT INTO wake_events (wake_id, event_seq, linked_at) VALUES (?, ?, ?)",
                (wake_id, ev.seq, now),
            )
            cursor = self.conn.execute(
                "SELECT scanned_seq FROM wake_cursors WHERE project_id=? AND target_ceo_name='ceo'",
                (self.project_id,),
            ).fetchone()
            if cursor is None:
                self.conn.execute(
                    "INSERT INTO wake_cursors (project_id, target_ceo_name, scanned_seq, "
                    "acknowledged_seq, processed_seq, created_at, updated_at) "
                    "VALUES (?, 'ceo', ?, 0, 0, ?, ?)",
                    (self.project_id, ev.seq, now, now),
                )
            elif ev.seq > int(cursor[0]):
                self.conn.execute(
                    "UPDATE wake_cursors SET scanned_seq=?, updated_at=? "
                    "WHERE project_id=? AND target_ceo_name='ceo'",
                    (ev.seq, now, self.project_id),
                )
        return wake_id

    # ------------------------------------------------------------------
    # 1. CEO self-echo suppression during ingest_events
    # ------------------------------------------------------------------

    def test_ingest_suppresses_ceo_self_echo_events_and_advances_scanned_seq(self) -> None:
        self._append("task.cancelled", {"actor": "ceo", "reason": "cleanup"})
        self._append("task.cancelled", {"actor": "ceo:9080d054-1234", "reason": "cleanup"})
        self._append("task.policy_updated", {"actor": "ceo", "policy": "strict"})
        self._append(
            "direct.historical_report_attested",
            {"recorded_by": "ceo:9080d054-abcd"},
        )
        self._append(
            "direct.historical_reverification",
            {"recorded_by": "ceo:9080d054-ef01"},
        )
        self._append("direct.review_recorded", {"recorded_by": "ceo:sess-1"})
        self._append("direct.review_recorded", {"actor": "ceo"})
        self._append("direct.approval_recorded", {"actor": "ceo"})
        self._append(
            "direct.approval_recorded",
            {"approver_identity": "ceo:9080d054-9999"},
        )
        self._append("direct.accepted", {"actor": "ceo"})
        last = self._append("direct.accepted", {"approver_identity": "ceo"})

        result = wake.ingest_events(
            self.conn, self.project_id, self.lease, clock=self.clock,
        )
        self.assertEqual(result.scanned_events, 11)
        self.assertEqual(result.created_wakes, 0)
        self.assertEqual(result.merged_events, 0)
        self.assertEqual(result.wakes, ())
        self.assertEqual(result.cursor.scanned_seq, last.seq)
        self.assertEqual(wake.list_wakes(self.conn, self.project_id), ())

    def test_ingest_preserves_non_ceo_and_critical_events(self) -> None:
        ev_cancel_human = self._append(
            "task.cancelled", {"actor": "human", "reason": "user abort"},
        )
        ev_policy_op = self._append(
            "task.policy_updated", {"actor": "operator"},
        )
        ev_review_cto = self._append(
            "direct.review_recorded", {"recorded_by": "cto:sess-1"},
        )
        ev_approve_human = self._append(
            "direct.approval_recorded",
            {"actor": "human", "approver_identity": "ceo"},
        )
        ev_invalidated = self._append(
            "direct.approval_invalidated", {"actor": "ceo"},
        )
        ev_settled = self._append(
            "watch.worker_settled", {"member": "dev1", "live_state": "idle"},
        )
        ev_escalated = self._append(
            "escalation.cloud_needs_human", {"reason": "quota"},
        )
        ev_finished = self._append(
            "attempt.execution_finished", {"attempt_id": "att-1"},
        )

        result = wake.ingest_events(
            self.conn, self.project_id, self.lease, clock=self.clock,
        )
        self.assertEqual(result.scanned_events, 8)
        self.assertEqual(result.created_wakes, 8)
        self.assertEqual(result.cursor.scanned_seq, ev_finished.seq)

        wakes = wake.list_wakes(self.conn, self.project_id)
        self.assertEqual(len(wakes), 8)
        seen_seqs = {w.first_seq for w in wakes}
        self.assertEqual(
            seen_seqs,
            {
                ev_cancel_human.seq,
                ev_policy_op.seq,
                ev_review_cto.seq,
                ev_approve_human.seq,
                ev_invalidated.seq,
                ev_settled.seq,
                ev_escalated.seq,
                ev_finished.seq,
            },
        )

    # ------------------------------------------------------------------
    # 2. dismiss_pending_wakes(mode="obsolete")
    # ------------------------------------------------------------------

    def test_dismiss_obsolete_dry_run_and_apply_and_idempotency(self) -> None:
        done_task = self._seed_task("Done task", "done")
        cancelled_task = self._seed_task("Cancelled task", "cancelled")
        running_task = self._seed_task("Running task", "running")
        verifying_task = self._seed_task("Verifying task", "verifying")

        # 1) Historical CEO self-echo wake (seeded directly as pre-filter pending)
        ev_echo = self._append(
            "direct.accepted", {"actor": "ceo"}, task_id=done_task,
        )
        w_echo = self._seed_legacy_pending_wake(ev_echo, priority=50)

        # 2) Ordinary wake on a terminal done task
        ev_done = self._append(
            "watch.task_progress", {"msg": "old progress"}, task_id=done_task,
        )
        w_done = self._seed_legacy_pending_wake(ev_done, priority=25)

        # 3) Ordinary wake on a terminal cancelled task
        ev_cancelled = self._append(
            "watch.worker_settled", {"member": "dev1"}, task_id=cancelled_task,
        )
        w_cancelled = self._seed_legacy_pending_wake(ev_cancelled, priority=50)

        # 4) Active running task wake -> MUST be skipped
        ev_running = self._append(
            "watch.worker_settled", {"member": "dev2"}, task_id=running_task,
        )
        w_running = self._seed_legacy_pending_wake(ev_running, priority=50)

        # 5) Active verifying task wake -> MUST be skipped
        ev_verifying = self._append(
            "attempt.execution_finished", {"member": "dev3"}, task_id=verifying_task,
        )
        w_verifying = self._seed_legacy_pending_wake(ev_verifying, priority=50)

        # 6) High-priority escalation on a done task -> MUST be skipped
        ev_esc = self._append(
            "escalation.cloud_needs_human", {"reason": "human check"}, task_id=done_task,
        )
        w_esc = self._seed_legacy_pending_wake(ev_esc, priority=100)

        # 7) Recovery event with priority < 80 on a done task -> MUST be skipped
        ev_rec = self._append(
            "recovery.cancelled", {"reason": "reconcile"}, task_id=done_task,
        )
        w_rec = self._seed_legacy_pending_wake(ev_rec, priority=50)

        # 8) A submitted wake and a blocked wake -> MUST NEVER be touched
        ev_sub = self._append("watch.task_progress", {"n": 1}, task_id=done_task)
        w_sub = self._seed_legacy_pending_wake(ev_sub, priority=25, dedupe_key="sub:1")
        adm = wake.admit_pending_wake(
            self.conn, self.project_id, w_sub, self.lease, clock=self.clock,
        )
        self.assertIsNotNone(adm.command)
        wake.record_submission_result(
            self.conn, self.project_id, w_sub, self.lease,
            outcome="submitted", receipt_json="{}", clock=self.clock,
        )

        ev_blk = self._append("escalation.cloud_needs_human", {"n": 2}, task_id=done_task)
        w_blk = self._seed_legacy_pending_wake(ev_blk, priority=100, dedupe_key="blk:1")
        wake.record_urgent_wake_escalation(
            self.conn, self.project_id, w_blk, self.lease,
            detail="urgent_wake_budget_exhausted:1/1", clock=self.clock,
        )

        # Dry run (no lease required, zero writes)
        events_before = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        dry = wake.dismiss_pending_wakes(
            self.conn,
            self.project_id,
            None,
            actor="ceo",
            reason="prune historical noise",
            mode="obsolete",
            dry_run=True,
            clock=self.clock,
        )
        self.assertTrue(dry.dry_run)
        self.assertEqual(dry.mode, "obsolete")
        self.assertEqual(
            [(d.wake_id, d.basis) for d in dry.dismissed],
            [
                (w_echo, "ceo_self_echo"),
                (w_done, "terminal_task"),
                (w_cancelled, "terminal_task"),
            ],
        )
        self.assertEqual(dry.skipped_count, 4)
        events_after_dry = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(events_before, events_after_dry)
        # All 3 eligible wakes are still pending after dry_run
        pending_ids = {
            w.id for w in wake.list_wakes(self.conn, self.project_id, states=("pending",))
        }
        self.assertTrue({w_echo, w_done, w_cancelled} <= pending_ids)

        # Real execution
        applied = wake.dismiss_pending_wakes(
            self.conn,
            self.project_id,
            self.lease,
            actor="ceo",
            reason="prune historical noise",
            mode="obsolete",
            dry_run=False,
            clock=self.clock,
        )
        self.assertFalse(applied.dry_run)
        self.assertEqual(
            [(d.wake_id, d.basis) for d in applied.dismissed],
            [
                (w_echo, "ceo_self_echo"),
                (w_done, "terminal_task"),
                (w_cancelled, "terminal_task"),
            ],
        )
        self.assertEqual(applied.skipped_count, 4)
        # Because w_echo/w_done/w_cancelled precede w_running, cursor advances safely
        # to max_dismissed_last_seq == ev_cancelled.seq!
        assert applied.cursor is not None
        self.assertEqual(applied.cursor.processed_seq, ev_cancelled.seq)
        self.assertEqual(applied.cursor.acknowledged_seq, ev_cancelled.seq)

        # Verify persisted wake rows
        all_wakes = {w.id: w for w in wake.list_wakes(self.conn, self.project_id)}
        for wid in (w_echo, w_done, w_cancelled):
            self.assertEqual(all_wakes[wid].state, "processed")
            self.assertIsNone(all_wakes[wid].submitted_at)
            self.assertIsNotNone(all_wakes[wid].processed_at)
            self.assertEqual(all_wakes[wid].detail, "dismissed:prune historical noise")
        for wid in (w_running, w_verifying, w_esc, w_rec):
            self.assertEqual(all_wakes[wid].state, "pending")
        self.assertEqual(all_wakes[w_sub].state, "submitted")
        self.assertEqual(all_wakes[w_blk].state, "blocked")

        # Verify wake.dismissed audit events
        dismiss_events = self.conn.execute(
            "SELECT payload_json FROM events WHERE project_id=? AND kind=? ORDER BY seq ASC",
            (self.project_id, wake.WAKE_DISMISSED_EVENT),
        ).fetchall()
        self.assertEqual(len(dismiss_events), 3)
        payloads = [json.loads(row[0]) for row in dismiss_events]
        self.assertEqual([p["wake_id"] for p in payloads], [w_echo, w_done, w_cancelled])
        self.assertEqual(payloads[0]["actor"], "ceo")
        self.assertEqual(payloads[0]["reason"], "prune historical noise")
        self.assertEqual(payloads[0]["state_before"], "pending")
        self.assertEqual(payloads[0]["state_after"], "processed")

        # Idempotent replay: 0 new dismissals, 0 new audit events
        replay = wake.dismiss_pending_wakes(
            self.conn,
            self.project_id,
            self.lease,
            actor="ceo",
            reason="prune historical noise",
            mode="obsolete",
            dry_run=False,
            clock=self.clock,
        )
        self.assertEqual(replay.dismissed, ())
        self.assertEqual(replay.skipped_count, 4)
        count_after_replay = self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE project_id=? AND kind=?",
            (self.project_id, wake.WAKE_DISMISSED_EVENT),
        ).fetchone()[0]
        self.assertEqual(count_after_replay, 3)

    def test_dismiss_cursor_does_not_leapfrog_earlier_unprocessed_wake(self) -> None:
        running_task = self._seed_task("Active", "running")
        done_task = self._seed_task("Done", "done")

        ev_early = self._append("watch.worker_settled", {"m": "a"}, task_id=running_task)
        w_early = self._seed_legacy_pending_wake(ev_early, priority=50)

        ev_late = self._append("watch.task_progress", {"m": "b"}, task_id=done_task)
        w_late = self._seed_legacy_pending_wake(ev_late, priority=25)

        res = wake.dismiss_pending_wakes(
            self.conn,
            self.project_id,
            self.lease,
            actor="ceo",
            reason="dismiss late only",
            mode="obsolete",
            clock=self.clock,
        )
        self.assertEqual([d.wake_id for d in res.dismissed], [w_late])
        self.assertEqual(res.skipped_count, 1)
        assert res.cursor is not None
        # Must NOT advance processed_seq past w_early!
        self.assertEqual(res.cursor.processed_seq, 0)
        self.assertEqual(res.cursor.acknowledged_seq, 0)
        remaining = wake.list_wakes(self.conn, self.project_id, states=("pending",))
        self.assertEqual([w.id for w in remaining], [w_early])

    # ------------------------------------------------------------------
    # 3. M5-03 Wake Budget protection
    # ------------------------------------------------------------------

    def test_dismissed_wakes_do_not_consume_m503_budget_or_block_real_wake(self) -> None:
        wake.record_wake_budget(
            self.conn,
            self.project_id,
            self.lease,
            max_wakes_per_window=1,
            window_seconds=3600,
            actor="ceo",
            reason="tight budget",
            clock=self.clock,
        )
        done_task = self._seed_task("Finished", "done")
        active_task = self._seed_task("Active", "running")

        for idx in range(3):
            ev = self._append(
                "direct.accepted", {"actor": "ceo", "idx": idx}, task_id=done_task,
            )
            self._seed_legacy_pending_wake(ev, priority=50, dedupe_key=f"echo:{idx}")

        dismissed = wake.dismiss_pending_wakes(
            self.conn,
            self.project_id,
            self.lease,
            actor="ceo",
            reason="clear legacy echoes",
            mode="obsolete",
            clock=self.clock,
        )
        self.assertEqual(len(dismissed.dismissed), 3)

        # Budget usage MUST remain 0
        used = wake.wake_budget_usage(
            self.conn,
            self.project_id,
            window_seconds=3600,
            clock=self.clock,
        )
        self.assertEqual(used, 0)

        # A real pending wake is admitted without budget deferral
        real_ev = self._append(
            "watch.worker_settled", {"member": "dev1"}, task_id=active_task,
        )
        ingest = wake.ingest_events(
            self.conn, self.project_id, self.lease, clock=self.clock,
        )
        self.assertEqual(ingest.created_wakes, 1)
        real_wake_id = ingest.wakes[0].id
        self.assertEqual(ingest.wakes[0].first_seq, real_ev.seq)

        admission = wake.admit_pending_wake(
            self.conn, self.project_id, real_wake_id, self.lease, clock=self.clock,
        )
        self.assertIsNone(admission.deferred_reason)
        self.assertIsNotNone(admission.command)
        self.assertEqual(admission.wake.state, "sending")

    # ------------------------------------------------------------------
    # 4. dismiss_pending_wakes(mode="explicit")
    # ------------------------------------------------------------------

    def test_dismiss_explicit_accepts_ordinary_pending_and_rejects_urgent_or_non_pending(self) -> None:
        active_task = self._seed_task("Active", "running")

        ev_ordinary = self._append(
            "watch.worker_settled", {"member": "dev1"}, task_id=active_task,
        )
        w_ordinary = self._seed_legacy_pending_wake(ev_ordinary, priority=50)

        ev_urgent = self._append(
            "watch.no_progress_threshold", {"member": "dev1"}, task_id=active_task,
        )
        w_urgent = self._seed_legacy_pending_wake(ev_urgent, priority=90)

        ev_recovery = self._append(
            "recovery.cancelled", {"member": "dev1"}, task_id=active_task,
        )
        w_recovery = self._seed_legacy_pending_wake(ev_recovery, priority=50)

        # Empty wake_ids rejected
        with self.assertRaises(ValidationError):
            wake.dismiss_pending_wakes(
                self.conn, self.project_id, self.lease,
                actor="ceo", reason="bad", mode="explicit", wake_ids=[],
                clock=self.clock,
            )

        # Non-existent wake_id rejected
        with self.assertRaises(NotFoundError):
            wake.dismiss_pending_wakes(
                self.conn, self.project_id, self.lease,
                actor="ceo", reason="missing", mode="explicit",
                wake_ids=["wake_does_not_exist"], clock=self.clock,
            )

        # Priority >= 90 rejected
        with self.assertRaises(ValidationError):
            wake.dismiss_pending_wakes(
                self.conn, self.project_id, self.lease,
                actor="ceo", reason="try urgent", mode="explicit",
                wake_ids=[w_urgent], clock=self.clock,
            )

        # Recovery/escalation event rejected even at priority < 90
        with self.assertRaises(ValidationError):
            wake.dismiss_pending_wakes(
                self.conn, self.project_id, self.lease,
                actor="ceo", reason="try recovery", mode="explicit",
                wake_ids=[w_recovery], clock=self.clock,
            )

        # Ordinary pending wake succeeds
        res = wake.dismiss_pending_wakes(
            self.conn, self.project_id, self.lease,
            actor="ceo", reason="manual convergence", mode="explicit",
            wake_ids=[w_ordinary], clock=self.clock,
        )
        self.assertEqual([(d.wake_id, d.basis) for d in res.dismissed], [(w_ordinary, "explicit")])

        # Re-dismissing the now-processed wake in explicit mode fails
        with self.assertRaises(ValidationError):
            wake.dismiss_pending_wakes(
                self.conn, self.project_id, self.lease,
                actor="ceo", reason="second attempt", mode="explicit",
                wake_ids=[w_ordinary], clock=self.clock,
            )


class WakeDismissCliTests(unittest.TestCase):
    """End-to-end CLI tests for ``teamctl.py wake-dismiss``."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-cli-dismiss-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "repo"
        self.conn, self.project_id, setup_lease = _bootstrap_initialized_project(
            self.root,
        )
        self.addCleanup(self.conn.close)
        # Release the setup lease so teamctl wake-dismiss can acquire its own.
        leader.release(
            self.conn,
            setup_lease.scope,
            setup_lease.holder_id,
            epoch=setup_lease.epoch,
        )

    def _run_cli(self, *argv: str) -> tuple[int, dict | None, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = TEAMCTL.main(list(argv))
        out = stdout.getvalue().strip()
        payload = json.loads(out) if out else None
        return code, payload, stderr.getvalue()

    def test_cli_wake_dismiss_dry_run_and_apply(self) -> None:
        clock = _Clock()
        done_task = domain.create_task(
            self.conn, self.project_id, "Completed task", clock=clock,
        )
        running_task = domain.create_task(
            self.conn, self.project_id, "Running task", clock=clock,
        )
        now = clock.now().isoformat()
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE tasks SET status='done', updated_at=? WHERE id=?",
                (now, done_task.id),
            )
            self.conn.execute(
                "UPDATE tasks SET status='running', updated_at=? WHERE id=?",
                (now, running_task.id),
            )

        ev_echo = events.append_event(
            self.conn,
            "direct.accepted",
            project_id=self.project_id,
            task_id=done_task.id,
            payload_json=json.dumps({"actor": "ceo"}),
            clock=clock,
        )
        clock.advance(1)
        ev_active = events.append_event(
            self.conn,
            "watch.worker_settled",
            project_id=self.project_id,
            task_id=running_task.id,
            payload_json=json.dumps({"member": "dev1"}),
            clock=clock,
        )

        # Seed both as pending wakes directly (simulating pre-filter backlog)
        with storage.transaction(self.conn):
            for wid, ev in (("wake_cli_echo", ev_echo), ("wake_cli_active", ev_active)):
                digest = wake._event_digest(None, ev)
                self.conn.execute(
                    "INSERT INTO wakes (id, project_id, target_ceo_name, target_session_id, "
                    "dedupe_key, window_start, priority, state, first_seq, last_seq, "
                    "event_count, event_digest, created_at, updated_at) "
                    "VALUES (?, ?, 'ceo', NULL, ?, ?, 50, 'pending', ?, ?, 1, ?, ?, ?)",
                    (wid, self.project_id, f"k:{wid}", now, ev.seq, ev.seq, digest, now, now),
                )
                self.conn.execute(
                    "INSERT INTO wake_events (wake_id, event_seq, linked_at) VALUES (?, ?, ?)",
                    (wid, ev.seq, now),
                )
            self.conn.execute(
                "INSERT INTO wake_cursors (project_id, target_ceo_name, scanned_seq, "
                "acknowledged_seq, processed_seq, created_at, updated_at) "
                "VALUES (?, 'ceo', ?, 0, 0, ?, ?)",
                (self.project_id, ev_active.seq, now, now),
            )

        # 1) --dry-run
        code, payload, _ = self._run_cli(
            "wake-dismiss",
            "--cwd", str(self.root),
            "--actor", "ceo",
            "--reason", "cli dry run check",
            "--mode", "obsolete",
            "--dry-run",
        )
        self.assertEqual(code, 0)
        assert payload is not None
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["dismissed_count"], 1)
        self.assertEqual(payload["skipped_count"], 1)
        self.assertEqual(payload["dismissed"][0]["wake_id"], "wake_cli_echo")
        self.assertEqual(payload["dismissed"][0]["basis"], "ceo_self_echo")
        # Still pending in DB
        self.assertEqual(
            len(wake.list_wakes(self.conn, self.project_id, states=("pending",))), 2,
        )

        # 2) Real obsolete apply
        code, payload, _ = self._run_cli(
            "wake-dismiss",
            "--cwd", str(self.root),
            "--actor", "ceo",
            "--reason", "cli converge obsolete",
            "--mode", "obsolete",
        )
        self.assertEqual(code, 0)
        assert payload is not None
        self.assertFalse(payload["dry_run"])
        self.assertEqual(payload["dismissed_count"], 1)
        self.assertEqual(payload["skipped_count"], 1)
        self.assertEqual(payload["dismissed"][0]["wake_id"], "wake_cli_echo")
        self.assertEqual(payload["cursor"]["processed_seq"], ev_echo.seq)

        # 3) Explicit dismiss of the remaining ordinary wake
        code, payload, _ = self._run_cli(
            "wake-dismiss",
            "--cwd", str(self.root),
            "--actor", "ceo",
            "--reason", "cli explicit converge",
            "--mode", "explicit",
            "--wake-id", "wake_cli_active",
        )
        self.assertEqual(code, 0)
        assert payload is not None
        self.assertEqual(payload["dismissed_count"], 1)
        self.assertEqual(payload["dismissed"][0]["wake_id"], "wake_cli_active")
        self.assertEqual(payload["dismissed"][0]["basis"], "explicit")
        self.assertEqual(
            wake.list_wakes(self.conn, self.project_id, states=("pending",)), (),
        )


if __name__ == "__main__":
    unittest.main()
