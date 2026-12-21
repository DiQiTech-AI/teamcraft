"""Offline tests for pre-attempt NEEDS_HUMAN human reconciliation (A7 recovery).

Covers Core (`recovery.reconcile_needs_human`), CLI
(`teamctl.py recovery-reconcile-needs-human`), and API
(`POST /api/v1/tasks/{task_id}/commands` with `action=human_reconcile`)
using temporary SQLite stores only, with zero external/network/Herdr calls.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from teamcraft.api import create_app
    from teamcraft.api.command import (
        CommandService,
        IDEMPOTENCY_HEADER,
        REPLAY_HEADER,
    )
    _WEB_OK = True
except ImportError:
    _WEB_OK = False

from teamcraft import commands, domain, fresh_start, leader, recovery, storage
from teamcraft.errors import (
    ConflictError,
    IdempotencyConflictError,
    IllegalTransitionError,
    ValidationError,
    VersionConflictError,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TEAMCTL_PATH = REPO_ROOT / ".agents/skills/teamcraft/scripts/teamctl.py"


class FixedClock:
    def __init__(self) -> None:
        self.value = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value = self.value + timedelta(seconds=seconds)


class CoreReconcileNeedsHumanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = str(Path(self.temp.name).resolve())
        self.db = Path(self.temp.name) / "state.sqlite"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock()
        self.project = domain.create_project(
            self.conn, "a7-test-project", self.root, clock=self.clock
        )

    def lease(self, project_id: str | None = None, holder: str = "test-owner") -> leader.Lease:
        pid = project_id or self.project.id
        return leader.acquire_or_renew(
            self.conn,
            leader.project_scope(pid),
            holder,
            ttl_seconds=60,
            clock=self.clock,
        )

    def counts(self) -> dict[str, int]:
        return {
            "commands": int(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0]),
            "events": int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]),
            "attempts": int(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]),
        }

    def make_pre_attempt_needs_human(self, title: str = "scout-a7", kind: str = "scout") -> domain.Task:
        task = domain.create_task(
            self.conn, self.project.id, title, kind=kind, clock=self.clock
        )
        task = domain.apply_task_event(
            self.conn,
            task.id,
            "dependencies_satisfied",
            expected_version=task.version,
            clock=self.clock,
        )
        task = domain.apply_task_event(
            self.conn,
            task.id,
            "cloud_review_requested",
            expected_version=task.version,
            clock=self.clock,
        )
        self.assertEqual(task.status, "needs_human")
        return task

    def make_attempt(self, task: domain.Task, target_status: str) -> tuple[domain.Task, domain.Attempt]:
        """Move a ready task through an Attempt to the desired attempt status."""
        attempt = domain.create_attempt(
            self.conn,
            task.id,
            expected_version=task.version,
            worktree_path=self.root,
            clock=self.clock,
        )
        if target_status == "created":
            pass
        elif target_status == "starting":
            attempt = domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
        elif target_status == "active":
            domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            attempt = domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
        elif target_status == "unknown":
            domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
            attempt = domain.transition_attempt(self.conn, attempt.id, "runtime_lost", clock=self.clock)
        elif target_status == "failed":
            domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
            attempt = domain.transition_attempt(self.conn, attempt.id, "fail", clock=self.clock)
        elif target_status == "cancelled":
            domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
            attempt = domain.transition_attempt(self.conn, attempt.id, "cancel_confirmed", clock=self.clock)
        elif target_status == "finished":
            domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
            domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
            attempt = domain.transition_attempt(self.conn, attempt.id, "finish", clock=self.clock)
        else:
            raise AssertionError(f"unsupported target_status: {target_status}")
        live_task = domain.get_task(self.conn, task.id)
        return live_task, attempt

    # -- Positive cases --------------------------------------------------------

    def test_zero_attempt_needs_human_reconciles_to_all_allowed_resolutions(self) -> None:
        for resolution in ("ready", "blocked", "failed"):
            with self.subTest(resolution=resolution):
                task = self.make_pre_attempt_needs_human(title=f"task-{resolution}")
                # Seed a stale PENDING command bound to task.version to verify
                # domain._cas_task invalidates it on transition.
                stale_cmd = commands.submit_command(
                    self.conn,
                    idempotency_key=f"stale-pending-{resolution}",
                    kind="recovery.wait",
                    payload_json=json.dumps({"task_id": task.id, "task_version": task.version}),
                    evidence_json=json.dumps({"task_id": task.id, "task_version": task.version}),
                    clock=self.clock,
                ).command
                key = f"reconcile-{resolution}-1"
                updated = recovery.reconcile_needs_human(
                    self.conn,
                    task.id,
                    resolution=resolution,
                    expected_version=task.version,
                    actor="operator",
                    reason=f"human decided {resolution}",
                    idempotency_key=key,
                    lease=self.lease(),
                    clock=self.clock,
                )
                self.assertEqual(updated.status, resolution)
                self.assertEqual(updated.version, task.version + 1)
                self.assertEqual(
                    int(self.conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,)).fetchone()[0]),
                    0,
                )
                # Stale PENDING command was expired by CAS.
                self.assertEqual(commands.get_command(self.conn, stale_cmd.id).state, "expired")
                # Confirmed Command row with expected kind, payload, result.
                cmd_row = self.conn.execute(
                    "SELECT id, kind, state, payload_json, evidence_json, result_json "
                    "FROM commands WHERE idempotency_key=?",
                    (key,),
                ).fetchone()
                self.assertIsNotNone(cmd_row)
                assert cmd_row is not None
                self.assertEqual(str(cmd_row[1]), recovery.NEEDS_HUMAN_RECONCILE_COMMAND)
                self.assertEqual(str(cmd_row[2]), "confirmed")
                self.assertEqual(
                    json.loads(str(cmd_row[3])),
                    {
                        "task_id": task.id,
                        "task_version": task.version,
                        "resolution": resolution,
                        "actor": "operator",
                        "reason": f"human decided {resolution}",
                    },
                )
                self.assertEqual(
                    json.loads(str(cmd_row[4])),
                    {
                        "task_id": task.id,
                        "task_version": task.version,
                    },
                )
                self.assertEqual(
                    json.loads(str(cmd_row[5])),
                    {
                        "task_id": task.id,
                        "source_task_version": task.version,
                        "task_version": updated.version,
                        "task_status": resolution,
                        "resolution": resolution,
                    },
                )
                # Audit event written with full metadata.
                ev_row = self.conn.execute(
                    "SELECT project_id, task_id, payload_json FROM events "
                    "WHERE kind=? AND task_id=? ORDER BY seq DESC LIMIT 1",
                    (recovery.NEEDS_HUMAN_RECONCILE_EVENT, task.id),
                ).fetchone()
                self.assertIsNotNone(ev_row)
                assert ev_row is not None
                self.assertEqual(str(ev_row[0]), self.project.id)
                self.assertEqual(str(ev_row[1]), task.id)
                self.assertEqual(
                    json.loads(str(ev_row[2])),
                    {
                        "command_id": str(cmd_row[0]),
                        "source_task_version": task.version,
                        "task_version": updated.version,
                        "task_status": resolution,
                        "resolution": resolution,
                        "actor": "operator",
                        "reason": f"human decided {resolution}",
                    },
                )

    def test_terminal_prior_attempt_allows_blocked_and_failed(self) -> None:
        for attempt_status in ("failed", "cancelled", "finished"):
            for resolution in ("blocked", "failed"):
                with self.subTest(attempt_status=attempt_status, resolution=resolution):
                    task = domain.create_task(
                        self.conn, self.project.id, f"term-{attempt_status}-{resolution}",
                        clock=self.clock,
                    )
                    task = domain.apply_task_event(
                        self.conn, task.id, "dependencies_satisfied",
                        expected_version=task.version, clock=self.clock,
                    )
                    task, _ = self.make_attempt(task, attempt_status)
                    task = domain.apply_task_event(
                        self.conn, task.id, "recovery_escalated",
                        expected_version=task.version, clock=self.clock,
                    )
                    updated = recovery.reconcile_needs_human(
                        self.conn,
                        task.id,
                        resolution=resolution,
                        expected_version=task.version,
                        actor="operator",
                        reason="close after terminal attempt",
                        idempotency_key=f"term-{attempt_status}-{resolution}",
                        lease=self.lease(),
                        clock=self.clock,
                    )
                    self.assertEqual(updated.status, resolution)
                    self.assertEqual(updated.version, task.version + 1)

    def test_idempotent_replay_returns_current_task_with_zero_writes(self) -> None:
        task = self.make_pre_attempt_needs_human()
        key = "reconcile-replay-key"
        first = recovery.reconcile_needs_human(
            self.conn,
            task.id,
            resolution="ready",
            expected_version=task.version,
            actor="operator",
            reason="approved by human",
            idempotency_key=key,
            lease=self.lease(),
            clock=self.clock,
        )
        before_counts = self.counts()
        replayed = recovery.reconcile_needs_human(
            self.conn,
            task.id,
            resolution="ready",
            expected_version=task.version,
            actor="operator",
            reason="approved by human",
            idempotency_key=key,
            lease=self.lease(),
            clock=self.clock,
        )
        self.assertEqual(replayed, first)
        self.assertEqual(self.counts(), before_counts)

        # Even if task evolves afterwards, replay still returns live task with zero writes.
        evolved = domain.apply_task_event(
            self.conn, first.id, "user_cancel", expected_version=first.version, clock=self.clock
        )
        after_evolve_counts = self.counts()
        replayed_after = recovery.reconcile_needs_human(
            self.conn,
            task.id,
            resolution="ready",
            expected_version=task.version,
            actor="operator",
            reason="approved by human",
            idempotency_key=key,
            lease=self.lease(),
            clock=self.clock,
        )
        self.assertEqual(replayed_after, evolved)
        self.assertEqual(self.counts(), after_evolve_counts)

    # -- Negative cases (zero DB residue) --------------------------------------

    def test_rejects_stale_expected_version_with_zero_residue(self) -> None:
        task = self.make_pre_attempt_needs_human()
        before = self.counts()
        with self.assertRaises(VersionConflictError) as ctx:
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version - 1,
                actor="operator",
                reason="stale",
                idempotency_key="stale-ver-key",
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(ctx.exception.entity_id, task.id)
        self.assertEqual(ctx.exception.expected, task.version - 1)
        self.assertEqual(ctx.exception.found, task.version)
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

    def test_rejects_non_needs_human_status_with_zero_residue(self) -> None:
        task = domain.create_task(self.conn, self.project.id, "queued-task", clock=self.clock)
        before = self.counts()
        with self.assertRaises(IllegalTransitionError) as ctx:
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version,
                actor="operator",
                reason="wrong status",
                idempotency_key="wrong-status-key",
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(ctx.exception.entity, "task")
        self.assertEqual(ctx.exception.current, "pending")
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

    def test_rejects_invalid_inputs_before_writes(self) -> None:
        task = self.make_pre_attempt_needs_human()
        before = self.counts()
        cases = [
            {"resolution": "done", "expected_version": task.version, "actor": "op", "reason": "r"},
            {"resolution": "", "expected_version": task.version, "actor": "op", "reason": "r"},
            {"resolution": "ready", "expected_version": task.version, "actor": "  ", "reason": "r"},
            {"resolution": "ready", "expected_version": task.version, "actor": "op", "reason": ""},
            {"resolution": "ready", "expected_version": -1, "actor": "op", "reason": "r"},
            {"resolution": "ready", "expected_version": True, "actor": "op", "reason": "r"},
        ]
        for idx, kwargs in enumerate(cases):
            with self.subTest(case=idx, kwargs=kwargs):
                with self.assertRaises(ValidationError):
                    recovery.reconcile_needs_human(
                        self.conn,
                        task.id,
                        idempotency_key=f"invalid-input-{idx}",
                        lease=self.lease(),
                        clock=self.clock,
                        **kwargs,
                    )
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

    def test_rejects_occupying_attempt_with_zero_residue(self) -> None:
        for attempt_status in ("created", "active", "unknown"):
            for resolution in ("ready", "blocked", "failed"):
                with self.subTest(attempt_status=attempt_status, resolution=resolution):
                    task = domain.create_task(
                        self.conn, self.project.id, f"occ-{attempt_status}-{resolution}",
                        clock=self.clock,
                    )
                    task = domain.apply_task_event(
                        self.conn, task.id, "dependencies_satisfied",
                        expected_version=task.version, clock=self.clock,
                    )
                    task, _ = self.make_attempt(task, attempt_status)
                    task = domain.apply_task_event(
                        self.conn, task.id, "recovery_escalated",
                        expected_version=task.version, clock=self.clock,
                    )
                    before = self.counts()
                    with self.assertRaises(IllegalTransitionError) as ctx:
                        recovery.reconcile_needs_human(
                            self.conn,
                            task.id,
                            resolution=resolution,
                            expected_version=task.version,
                            actor="operator",
                            reason="attempt still occupying",
                            idempotency_key=f"occ-{attempt_status}-{resolution}",
                            lease=self.lease(),
                            clock=self.clock,
                        )
                    self.assertEqual(ctx.exception.reason_code, "ATTEMPT_OCCUPYING")
                    self.assertEqual(domain.get_task(self.conn, task.id), task)
                    self.assertEqual(self.counts(), before)

    def test_rejects_ready_when_prior_attempt_exists(self) -> None:
        task = domain.create_task(self.conn, self.project.id, "has-prior", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock,
        )
        task, _ = self.make_attempt(task, "failed")
        task = domain.apply_task_event(
            self.conn, task.id, "cloud_review_requested",
            expected_version=task.version, clock=self.clock,
        )
        before = self.counts()
        with self.assertRaises(IllegalTransitionError) as ctx:
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version,
                actor="operator",
                reason="try bypass approve_retry",
                idempotency_key="prior-attempt-ready",
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(ctx.exception.reason_code, "PRIOR_ATTEMPT_USE_APPROVE_RETRY")
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

    def test_rejects_ready_when_dependencies_not_done(self) -> None:
        upstream = domain.create_task(self.conn, self.project.id, "upstream", clock=self.clock)
        task = self.make_pre_attempt_needs_human(title="downstream")
        # Add dependency directly via DB or before transitioning; here insert edge
        # to simulate an upstream dependency that is not DONE.
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO task_dependencies (task_id, depends_on_id, created_at) VALUES (?, ?, ?)",
                (task.id, upstream.id, self.clock.now().isoformat()),
            )
        before = self.counts()
        with self.assertRaises(IllegalTransitionError) as ctx:
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version,
                actor="operator",
                reason="deps not done",
                idempotency_key="unsatisfied-dep-ready",
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(ctx.exception.reason_code, "DEPENDENCIES_NOT_SATISFIED")
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

    def test_rejects_idempotency_key_conflict_and_non_confirmed_command(self) -> None:
        task = self.make_pre_attempt_needs_human()
        key = "conflict-key"
        recovery.reconcile_needs_human(
            self.conn,
            task.id,
            resolution="blocked",
            expected_version=task.version,
            actor="operator",
            reason="initial reason",
            idempotency_key=key,
            lease=self.lease(),
            clock=self.clock,
        )
        before = self.counts()
        with self.assertRaises(IdempotencyConflictError):
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="failed",
                expected_version=task.version,
                actor="operator",
                reason="initial reason",
                idempotency_key=key,
                lease=self.lease(),
                clock=self.clock,
            )
        with self.assertRaises(ConflictError):
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="blocked",
                expected_version=task.version,
                actor="other-actor",
                reason="initial reason",
                idempotency_key=key,
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(self.counts(), before)

        # Non-confirmed existing command with matching payload -> IllegalTransitionError
        task2 = self.make_pre_attempt_needs_human(title="pending-cmd-task")
        pending_key = "pending-reconcile-key"
        commands.submit_command(
            self.conn,
            idempotency_key=pending_key,
            kind=recovery.NEEDS_HUMAN_RECONCILE_COMMAND,
            payload_json=json.dumps(
                {
                    "task_id": task2.id,
                    "task_version": task2.version,
                    "resolution": "ready",
                    "actor": "operator",
                    "reason": "still pending",
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            evidence_json=json.dumps(
                {"task_id": task2.id, "task_version": task2.version},
                sort_keys=True,
                separators=(",", ":"),
            ),
            clock=self.clock,
        )
        before_pending = self.counts()
        with self.assertRaises(IllegalTransitionError) as ctx:
            recovery.reconcile_needs_human(
                self.conn,
                task2.id,
                resolution="ready",
                expected_version=task2.version,
                actor="operator",
                reason="still pending",
                idempotency_key=pending_key,
                lease=self.lease(),
                clock=self.clock,
            )
        self.assertEqual(ctx.exception.entity, "command")
        self.assertEqual(domain.get_task(self.conn, task2.id), task2)
        self.assertEqual(self.counts(), before_pending)

    def test_rejects_expired_and_cross_project_lease(self) -> None:
        task = self.make_pre_attempt_needs_human()
        expired_lease = self.lease()
        self.clock.advance(120)
        before = self.counts()
        with self.assertRaises(leader.StaleLeaderError):
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version,
                actor="operator",
                reason="expired lease",
                idempotency_key="expired-lease-key",
                lease=expired_lease,
                clock=self.clock,
            )
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before)

        other_project = domain.create_project(
            self.conn, "other-project", str(Path(self.root) / "other"), clock=self.clock
        )
        other_lease = self.lease(project_id=other_project.id)
        before_cross = self.counts()
        with self.assertRaises(leader.StaleLeaderError):
            recovery.reconcile_needs_human(
                self.conn,
                task.id,
                resolution="ready",
                expected_version=task.version,
                actor="operator",
                reason="cross project lease",
                idempotency_key="cross-project-key",
                lease=other_lease,
                clock=self.clock,
            )
        self.assertEqual(domain.get_task(self.conn, task.id), task)
        self.assertEqual(self.counts(), before_cross)


class CliReconcileNeedsHumanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        runtime_dir = self.root / fresh_start.RUNTIME_DIRNAME
        runtime_dir.mkdir(parents=True, exist_ok=True)
        self.db = runtime_dir / fresh_start.DATABASE_FILENAME
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(self.conn, "cli-project", str(self.root))

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Explicitly unset Herdr env vars to prove CLI does not depend on Herdr.
        for key in list(env):
            if key.startswith("HERDR"):
                env.pop(key, None)
        return subprocess.run(
            [sys.executable, "-B", str(TEAMCTL_PATH), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def _make_needs_human(self, title: str = "cli-a7") -> domain.Task:
        task = domain.create_task(self.conn, self.project.id, title, kind="scout")
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied", expected_version=task.version
        )
        task = domain.apply_task_event(
            self.conn, task.id, "cloud_review_requested", expected_version=task.version
        )
        return task

    def test_cli_succeeds_for_all_resolutions_and_replay(self) -> None:
        for resolution in ("ready", "blocked", "failed"):
            with self.subTest(resolution=resolution):
                task = self._make_needs_human(title=f"cli-{resolution}")
                key = f"cli-key-{resolution}"
                args = (
                    "recovery-reconcile-needs-human",
                    "--cwd", str(self.root),
                    "--task-id", task.id,
                    "--expected-version", str(task.version),
                    "--resolution", resolution,
                    "--actor", "operator",
                    "--reason", f"cli {resolution}",
                    "--idempotency-key", key,
                )
                first = self._run_cli(*args)
                self.assertEqual(first.returncode, 0, first.stderr)
                payload = json.loads(first.stdout)
                self.assertEqual(
                    set(payload.keys()),
                    {"command_id", "replayed", "resolution", "task_id", "task_status", "task_version"},
                )
                self.assertFalse(payload["replayed"])
                self.assertEqual(payload["resolution"], resolution)
                self.assertEqual(payload["task_id"], task.id)
                self.assertEqual(payload["task_status"], resolution)
                self.assertEqual(payload["task_version"], task.version + 1)
                self.assertTrue(payload["command_id"])

                # Replay returns exit 0 with replayed=True and same command_id.
                replay = self._run_cli(*args)
                self.assertEqual(replay.returncode, 0, replay.stderr)
                replay_payload = json.loads(replay.stdout)
                self.assertTrue(replay_payload["replayed"])
                self.assertEqual(replay_payload["command_id"], payload["command_id"])
                self.assertEqual(replay_payload["task_status"], resolution)

    def test_cli_validation_errors_exit_2(self) -> None:
        task = self._make_needs_human("cli-bad-args")
        missing_resolution = self._run_cli(
            "recovery-reconcile-needs-human",
            "--cwd", str(self.root),
            "--task-id", task.id,
            "--expected-version", str(task.version),
            "--actor", "operator",
            "--reason", "missing",
            "--idempotency-key", "k1",
        )
        self.assertEqual(missing_resolution.returncode, 2)

        invalid_resolution = self._run_cli(
            "recovery-reconcile-needs-human",
            "--cwd", str(self.root),
            "--task-id", task.id,
            "--expected-version", str(task.version),
            "--resolution", "done",
            "--actor", "operator",
            "--reason", "invalid",
            "--idempotency-key", "k2",
        )
        self.assertEqual(invalid_resolution.returncode, 2)

    def test_cli_refusals_exit_1_without_traceback(self) -> None:
        task = self._make_needs_human("cli-stale")
        stale = self._run_cli(
            "recovery-reconcile-needs-human",
            "--cwd", str(self.root),
            "--task-id", task.id,
            "--expected-version", str(task.version + 99),
            "--resolution", "ready",
            "--actor", "operator",
            "--reason", "stale",
            "--idempotency-key", "cli-stale-key",
        )
        self.assertEqual(stale.returncode, 1)
        self.assertIn("teamctl:", stale.stderr)
        self.assertNotIn("Traceback", stale.stderr)

        queued = domain.create_task(self.conn, self.project.id, "cli-queued")
        wrong_state = self._run_cli(
            "recovery-reconcile-needs-human",
            "--cwd", str(self.root),
            "--task-id", queued.id,
            "--expected-version", str(queued.version),
            "--resolution", "blocked",
            "--actor", "operator",
            "--reason", "wrong state",
            "--idempotency-key", "cli-wrong-state",
        )
        self.assertEqual(wrong_state.returncode, 1)
        self.assertIn("teamctl:", wrong_state.stderr)
        self.assertNotIn("Traceback", wrong_state.stderr)

        # Prior terminal Attempt + --resolution ready -> exit 1 without traceback
        with_prior = domain.create_task(self.conn, self.project.id, "cli-prior-attempt")
        with_prior = domain.apply_task_event(
            self.conn, with_prior.id, "dependencies_satisfied", expected_version=with_prior.version
        )
        attempt = domain.create_attempt(
            self.conn, with_prior.id, expected_version=with_prior.version,
            worktree_path=str(self.root),
        )
        domain.transition_attempt(self.conn, attempt.id, "start")
        domain.transition_attempt(self.conn, attempt.id, "activated")
        domain.transition_attempt(self.conn, attempt.id, "fail")
        with_prior = domain.apply_task_event(
            self.conn, with_prior.id, "recovery_escalated",
            expected_version=domain.get_task(self.conn, with_prior.id).version,
        )
        prior_ready = self._run_cli(
            "recovery-reconcile-needs-human",
            "--cwd", str(self.root),
            "--task-id", with_prior.id,
            "--expected-version", str(with_prior.version),
            "--resolution", "ready",
            "--actor", "operator",
            "--reason", "try ready with prior attempt",
            "--idempotency-key", "cli-prior-ready",
        )
        self.assertEqual(prior_ready.returncode, 1)
        self.assertIn("teamctl:", prior_ready.stderr)
        self.assertIn("PRIOR_ATTEMPT_USE_APPROVE_RETRY", prior_ready.stderr)
        self.assertNotIn("Traceback", prior_ready.stderr)


@unittest.skipUnless(_WEB_OK, "FastAPI test stack unavailable")
class ApiReconcileNeedsHumanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = str(Path(self.temp.name).resolve())
        self.db = Path(self.temp.name) / "state.sqlite"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(self.conn, "api-project", self.root)
        self.service = CommandService(str(self.db))
        self.app = create_app(command_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

    def _headers(self, key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "X-CSRF-Token": self.token,
            IDEMPOTENCY_HEADER: key,
        }

    def _counts(self) -> dict[str, int]:
        return {
            "commands": int(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0]),
            "events": int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]),
            "attempts": int(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]),
        }

    def _make_needs_human(self, title: str = "api-a7") -> domain.Task:
        task = domain.create_task(self.conn, self.project.id, title, kind="scout")
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied", expected_version=task.version
        )
        task = domain.apply_task_event(
            self.conn, task.id, "cloud_review_requested", expected_version=task.version
        )
        return task

    def test_api_human_reconcile_all_resolutions_and_replay(self) -> None:
        for resolution in ("ready", "blocked", "failed"):
            with self.subTest(resolution=resolution):
                task = self._make_needs_human(f"api-{resolution}")
                path = f"/api/v1/tasks/{task.id}/commands"
                body = {
                    "action": "human_reconcile",
                    "expected_version": task.version,
                    "actor": "web-op",
                    "reason": f"api {resolution}",
                    "resolution": resolution,
                }
                headers = self._headers(f"api-hr-{resolution}")
                first = self.client.post(path, headers=headers, json=body)
                self.assertEqual(first.status_code, 200, first.text)
                self.assertNotIn(REPLAY_HEADER, first.headers)
                data = first.json()
                self.assertEqual(data["execution"], "applied")
                self.assertEqual(data["resolution"], resolution)
                self.assertFalse(data["replayed"])
                self.assertEqual(data["task"]["status"], resolution)
                self.assertEqual(data["task"]["version"], task.version + 1)
                self.assertEqual(data["command"]["kind"], recovery.NEEDS_HUMAN_RECONCILE_COMMAND)
                self.assertEqual(data["command"]["state"], "confirmed")

                counts_after_first = self._counts()
                replay = self.client.post(path, headers=headers, json=body)
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.headers.get(REPLAY_HEADER), "true")
                replay_data = replay.json()
                self.assertTrue(replay_data["replayed"])
                self.assertEqual(replay_data["resolution"], resolution)
                self.assertEqual(replay_data["command"]["command_id"], data["command"]["command_id"])
                self.assertEqual(self._counts(), counts_after_first)

                # Same key + different content -> 409
                divergent = self.client.post(
                    path, headers=headers, json=dict(body, reason="different reason")
                )
                self.assertEqual(divergent.status_code, 409, divergent.text)
                self.assertEqual(self._counts(), counts_after_first)

    def test_api_validation_422_cases(self) -> None:
        task = self._make_needs_human("api-422")
        path = f"/api/v1/tasks/{task.id}/commands"
        before = self._counts()

        # Missing resolution
        r1 = self.client.post(
            path,
            headers=self._headers("hr-missing-res"),
            json={
                "action": "human_reconcile",
                "expected_version": task.version,
                "actor": "web-op",
                "reason": "no res",
            },
        )
        self.assertEqual(r1.status_code, 422, r1.text)

        # Invalid resolution
        r2 = self.client.post(
            path,
            headers=self._headers("hr-bad-res"),
            json={
                "action": "human_reconcile",
                "expected_version": task.version,
                "actor": "web-op",
                "reason": "bad res",
                "resolution": "done",
            },
        )
        self.assertEqual(r2.status_code, 422, r2.text)

        # attempt_id forbidden for human_reconcile
        r3 = self.client.post(
            path,
            headers=self._headers("hr-with-attempt"),
            json={
                "action": "human_reconcile",
                "expected_version": task.version,
                "actor": "web-op",
                "reason": "has attempt",
                "resolution": "ready",
                "attempt_id": "att-123",
            },
        )
        self.assertEqual(r3.status_code, 422, r3.text)

        # Other actions must reject resolution with 422
        for other_action in ("pause", "cancel", "retry"):
            r4 = self.client.post(
                path,
                headers=self._headers(f"other-{other_action}-with-res"),
                json={
                    "action": other_action,
                    "expected_version": task.version,
                    "actor": "web-op",
                    "reason": "bad extra",
                    "resolution": "ready",
                },
            )
            self.assertEqual(r4.status_code, 422, r4.text)

        self.assertEqual(self._counts(), before)

    def test_api_stale_version_and_leader_busy_409(self) -> None:
        task = self._make_needs_human("api-409")
        path = f"/api/v1/tasks/{task.id}/commands"
        before = self._counts()

        stale = self.client.post(
            path,
            headers=self._headers("hr-stale"),
            json={
                "action": "human_reconcile",
                "expected_version": task.version + 5,
                "actor": "web-op",
                "reason": "stale",
                "resolution": "ready",
            },
        )
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["details"]["reason_code"], "VERSION_CONFLICT")
        self.assertEqual(self._counts(), before)

        # Hold project lease as runtime scheduler -> 409 LEADER_BUSY
        runtime_lease = leader.acquire_or_renew(
            self.conn,
            leader.project_scope(self.project.id),
            "runtime-scheduler",
            ttl_seconds=60,
        )
        try:
            busy = self.client.post(
                path,
                headers=self._headers("hr-busy"),
                json={
                    "action": "human_reconcile",
                    "expected_version": task.version,
                    "actor": "web-op",
                    "reason": "busy",
                    "resolution": "ready",
                },
            )
            self.assertEqual(busy.status_code, 409, busy.text)
            self.assertEqual(busy.json()["details"]["reason_code"], "LEADER_BUSY")
            self.assertEqual(self._counts(), before)
        finally:
            leader.release(self.conn, runtime_lease.scope, runtime_lease.holder_id)

    def test_api_other_actions_non_regression(self) -> None:
        task = domain.create_task(self.conn, self.project.id, "api-other-ok", kind="scout")
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied", expected_version=task.version
        )
        path = f"/api/v1/tasks/{task.id}/commands"
        paused = self.client.post(
            path,
            headers=self._headers("other-pause-ok"),
            json={
                "action": "pause",
                "expected_version": task.version,
                "actor": "web-op",
                "reason": "pause still works",
            },
        )
        self.assertEqual(paused.status_code, 200, paused.text)
        self.assertTrue(paused.json()["paused"])


if __name__ == "__main__":
    unittest.main()
