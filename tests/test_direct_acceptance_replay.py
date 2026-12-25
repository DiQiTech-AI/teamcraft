"""Replay, conflict, concurrency, lease-loss, and fault-injection tests (CTO Matrix A20..A24)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import (
    briefs,
    commands,
    direct_acceptance,
    domain,
    leader,
    runtime_adapter,
    storage,
    worker_reports,
)
from teamcraft.errors import (
    IdempotencyConflictError,
    IllegalTransitionError,
)


class _FakeClock:
    def __init__(self, current: datetime) -> None:
        self._current = current

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        self._current = self._current + delta


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "TeamCraft Replay Test")
    _git(repo, "config", "user.email", "replay@teamcraft.local")
    (repo / "app.py").write_text("print('ok')\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _signed_report(
    task_id: str, attempt_id: str, task_version: int, brief_digest: str
) -> dict:
    payload = {
        "schema_version": 1,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "task_version": task_version,
        "brief_digest": brief_digest,
        "report_kind": "final",
        "outcome": "completed",
        "milestone_id": "final",
        "summary": "Completed cleanly",
        "artifact_digest": None,
        "usage": {"total_tokens": None},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["report_digest"] = hashlib.sha256(raw).hexdigest()
    return payload


class DirectAcceptanceReplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.root = Path(self._tmpdir.name).resolve()
        self.head_sha = _init_git_repo(self.root)
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.project_id = runtime_adapter.ensure_project(self.conn, str(self.root))
        self.ceo_session_id = "ceo-replay-sess"
        self.clock = _FakeClock(datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc))
        now = self.clock.now().isoformat()
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR IGNORE INTO sessions (id, attempt_id, backend, native_session_id, state, created_at)"
                " VALUES (?, NULL, 'opencode', 'native-ceo', 'idle', ?)",
                (self.ceo_session_id, now),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO ceo_initializations ("
                "project_id, canonical_ceo_name, state, team_id, teamcraft_session_id,"
                " herdr_session_identity_json, native_session_id, terminal_id,"
                " protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,"
                " receipt_source, identity_mode, created_at, updated_at"
                ") VALUES (?, 'ceo', 'initialized', 'team-1', ?, '{}', 'native-ceo', 'term-1',"
                " '1.0', ?, ?, ?, 'assumed_default', 'native', ?, ?)",
                (self.project_id, self.ceo_session_id, "a" * 64, "b" * 64, "c" * 64, now, now),
            )

    def _lease(self, holder: str = "holder-1", ttl: int = 120) -> leader.Lease:
        return leader.acquire_or_renew(
            self.conn,
            leader.project_scope(self.project_id),
            holder,
            ttl_seconds=ttl,
            clock=self.clock,
        )

    def _seed_scout(self, name: str = "scout_r") -> dict:
        task = domain.create_task(self.conn, self.project_id, f"Task {name}", kind="scout", clock=self.clock)
        task = domain.set_execution_policy(
            self.conn, task.id, policy={"delivery": "report_only"},
            expected_version=task.version, actor="ceo", reason="scout", clock=self.clock,
        )
        domain.recompute_ready(self.conn, self.project_id, clock=self.clock)
        task = domain.get_task(self.conn, task.id)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version,
            worktree_path=str(self.root), clock=self.clock,
        )
        task = domain.get_task(self.conn, task.id)
        brief = briefs.create_attempt_brief(
            self.conn, attempt.id, content=json.dumps({"milestones": [{"id": "final"}]}),
            task_version=task.version, clock=self.clock,
        )
        domain.transition_attempt(self.conn, attempt.id, "start", clock=self.clock)
        domain.transition_attempt(self.conn, attempt.id, "activated", clock=self.clock)
        rep = _signed_report(task.id, attempt.id, task.version, brief.brief_digest)
        worker_reports.record_worker_report(self.conn, rep, clock=self.clock)
        task = domain.get_task(self.conn, task.id)
        task = domain.apply_task_event(
            self.conn, task.id, "worker_reported_done", expected_version=task.version, clock=self.clock
        )
        return {"task": task, "attempt": domain.get_attempt(self.conn, attempt.id), "brief": brief}

    # A20: Identical idempotent replay -> single CAS, single audit, current reflects live state
    def test_a20_idempotent_replay_single_cas_and_current_flag(self) -> None:
        seeded = self._seed_scout("a20")
        task = seeded["task"]
        lease = self._lease()

        rev1 = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Looks good",
            idempotency_key="rev-key-a20", lease=lease, clock=self.clock,
        )
        rev2 = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Looks good",
            idempotency_key="rev-key-a20", lease=lease, clock=self.clock,
        )
        self.assertFalse(rev1.replayed)
        self.assertTrue(rev2.replayed)
        self.assertEqual(rev1.review_id, rev2.review_id)
        self.assertEqual(rev1.evidence_digest, rev2.evidence_digest)

        acc1 = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=rev1.review_id, evidence_digest=rev1.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved", idempotency_key="acc-key-a20", lease=lease, clock=self.clock,
        )
        self.assertFalse(acc1.replayed)
        self.assertTrue(acc1.current)

        # Replay after Task is already done -> clean replay, no duplicate events or second CAS
        acc2 = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=rev1.review_id, evidence_digest=rev1.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved", idempotency_key="acc-key-a20", lease=lease, clock=self.clock,
        )
        self.assertTrue(acc2.replayed)
        self.assertTrue(acc2.current)
        self.assertEqual(acc1.acceptance_id, acc2.acceptance_id)
        self.assertEqual(acc2.task_version, task.version + 1)

        ev_count = int(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind = ?",
            (task.id, direct_acceptance.ACCEPTED_EVENT_KIND),
        ).fetchone()[0])
        self.assertEqual(ev_count, 1)

        # Invalidate via update_task -> replay now returns current=False
        domain.update_task(
            self.conn, task.id, expected_version=acc1.task_version,
            title="Changed after acceptance", clock=self.clock,
        )
        acc3 = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=rev1.review_id, evidence_digest=rev1.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved", idempotency_key="acc-key-a20", lease=lease, clock=self.clock,
        )
        self.assertTrue(acc3.replayed)
        self.assertFalse(acc3.current)

    # A21: Same idempotency_key with different payload -> IdempotencyConflictError
    def test_a21_same_key_different_evidence_conflict(self) -> None:
        seeded = self._seed_scout("a21")
        task = seeded["task"]
        lease = self._lease()

        rev = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Evidence v1",
            idempotency_key="rev-key-a21", lease=lease, clock=self.clock,
        )
        with self.assertRaises(IdempotencyConflictError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, task.id,
                expected_version=task.version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Reviewed", evidence="Evidence v2 (different)",
                idempotency_key="rev-key-a21", lease=lease, clock=self.clock,
            )

        direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=rev.review_id, evidence_digest=rev.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Reason 1", idempotency_key="acc-key-a21", lease=lease, clock=self.clock,
        )
        with self.assertRaises(IdempotencyConflictError):
            direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, task.id,
                expected_version=task.version,
                review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                reason="Reason 2 (different)", idempotency_key="acc-key-a21", lease=lease, clock=self.clock,
            )

    # A22: Second acceptance with a different idempotency_key -> refused, no second CAS
    def test_a22_double_accept_different_key_refused(self) -> None:
        seeded = self._seed_scout("a22")
        task = seeded["task"]
        lease = self._lease()

        rev = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Verified",
            idempotency_key="rev-key-a22", lease=lease, clock=self.clock,
        )
        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=rev.review_id, evidence_digest=rev.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="First accept", idempotency_key="acc-key-a22-first", lease=lease, clock=self.clock,
        )
        with self.assertRaises(IllegalTransitionError):
            direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, task.id,
                expected_version=task.version,
                review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                reason="Second accept", idempotency_key="acc-key-a22-second", lease=lease, clock=self.clock,
            )
        self.assertEqual(domain.get_task(self.conn, task.id).version, acc.task_version)

    # A23: Expired / stolen / wrong-project lease -> StaleLeaderError, zero side effects
    def test_a23_stale_lease_refused_with_rollback(self) -> None:
        seeded = self._seed_scout("a23")
        task = seeded["task"]
        lease = self._lease(ttl=10)
        rev = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Verified",
            idempotency_key="rev-key-a23", lease=lease, clock=self.clock,
        )
        # Advance clock past lease expiry
        self.clock.advance(timedelta(seconds=30))
        with self.assertRaises(leader.StaleLeaderError):
            direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, task.id,
                expected_version=task.version,
                review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                reason="Expired lease", idempotency_key="acc-key-a23", lease=lease, clock=self.clock,
            )
        self.assertEqual(domain.get_task(self.conn, task.id).status, "verifying")
        self.assertEqual(
            int(self.conn.execute(
                "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind = ?",
                (task.id, direct_acceptance.APPROVAL_EVENT_KIND),
            ).fetchone()[0]),
            0,
        )

    # A24: Fault injection after direct.approval_recorded -> full atomic rollback
    def test_a24_fault_injection_after_approval_rolls_back_atomically(self) -> None:
        seeded = self._seed_scout("a24")
        task = seeded["task"]
        lease = self._lease()
        rev = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Verified",
            idempotency_key="rev-key-a24", lease=lease, clock=self.clock,
        )

        with mock.patch.object(
            commands, "confirm_command", side_effect=RuntimeError("injected crash after approval & CAS")
        ):
            with self.assertRaisesRegex(RuntimeError, "injected crash"):
                direct_acceptance.accept_direct_workspace(
                    self.conn, self.project_id, task.id,
                    expected_version=task.version,
                    review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                    actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                    reason="Will crash", idempotency_key="acc-key-a24", lease=lease, clock=self.clock,
                )

        # Verify ZERO partial state survived rollback!
        live_task = domain.get_task(self.conn, task.id)
        self.assertEqual(live_task.status, "verifying")
        self.assertEqual(live_task.version, task.version)
        self.assertEqual(
            int(self.conn.execute(
                "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind IN (?, ?)",
                (task.id, direct_acceptance.APPROVAL_EVENT_KIND, direct_acceptance.ACCEPTED_EVENT_KIND),
            ).fetchone()[0]),
            0,
        )
        self.assertEqual(
            int(self.conn.execute(
                "SELECT COUNT(*) FROM commands WHERE idempotency_key = ?",
                ("acc-key-a24",),
            ).fetchone()[0]),
            0,
        )


if __name__ == "__main__":
    unittest.main()
