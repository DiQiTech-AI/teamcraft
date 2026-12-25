"""Core tests for audited direct-workspace closure (CTO Matrix A01..A19, A25..A28)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from teamcraft import (
    briefs,
    commands,
    direct_acceptance,
    domain,
    events,
    leader,
    milestones,
    runtime_adapter,
    storage,
    worker_reports,
)
from teamcraft.errors import (
    ConflictError,
    IllegalTransitionError,
    ValidationError,
    VersionConflictError,
)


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
    _git(repo, "config", "user.name", "TeamCraft Test")
    _git(repo, "config", "user.email", "test@teamcraft.local")
    (repo / "README.md").write_text("# test repo\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial commit")
    return _git(repo, "rev-parse", "HEAD")


def _signed_report(
    task_id: str,
    attempt_id: str,
    task_version: int,
    brief_digest: str,
    *,
    outcome: str = "completed",
    summary: str = "Direct workspace deliverable completed",
) -> dict:
    payload = {
        "schema_version": 1,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "task_version": task_version,
        "brief_digest": brief_digest,
        "report_kind": "final",
        "outcome": outcome,
        "milestone_id": "final",
        "summary": summary,
        "artifact_digest": None,
        "usage": {"total_tokens": None},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["report_digest"] = hashlib.sha256(raw).hexdigest()
    return payload


class DirectAcceptanceCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.root = Path(self._tmpdir.name).resolve()
        self.head_sha = _init_git_repo(self.root)
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.project_id = runtime_adapter.ensure_project(self.conn, str(self.root))
        self.ceo_session_id = "ceo-sess-001"
        self._seed_ceo_initialized(self.project_id, self.ceo_session_id)

    def _lease(self, project_id: str | None = None, holder: str = "tester-holder") -> leader.Lease:
        pid = project_id or self.project_id
        return leader.acquire_or_renew(self.conn, leader.project_scope(pid), holder, ttl_seconds=120)

    def _seed_ceo_initialized(self, project_id: str, session_id: str) -> None:
        now = "2026-12-25T00:00:00+00:00"
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR IGNORE INTO sessions (id, attempt_id, backend, native_session_id, state, created_at)"
                " VALUES (?, NULL, 'opencode', 'native-ceo-1', 'idle', ?)",
                (session_id, now),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO ceo_initializations ("
                "project_id, canonical_ceo_name, state, team_id, teamcraft_session_id,"
                " herdr_session_identity_json, native_session_id, terminal_id,"
                " protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,"
                " receipt_source, identity_mode, created_at, updated_at"
                ") VALUES (?, 'ceo', 'initialized', 'team-1', ?, '{}', 'native-ceo-1', 'term-1',"
                " '1.0', ?, ?, ?, 'assumed_default', 'native', ?, ?)",
                (project_id, session_id, "a" * 64, "b" * 64, "c" * 64, now, now),
            )

    def _seed_verifying_task(
        self,
        *,
        kind: str = "ship",
        title: str = "Direct task",
        project_id: str | None = None,
        with_report: bool = True,
        report_outcome: str = "completed",
        member_name: str | None = "dev_worker",
        member_phase: str = "completed",
        session_id: str | None = None,
        policy: dict | None = None,
        worktree_path: str | None = None,
        branch: str | None = None,
        attempt_final_status: str = "finished",
    ) -> dict:
        pid = project_id or self.project_id
        repo_path = domain.get_project(self.conn, pid).repo_path
        task = domain.create_task(self.conn, pid, title, kind=kind)
        if policy is not None:
            task = domain.set_execution_policy(
                self.conn, task.id, policy=policy, expected_version=task.version,
                actor="ceo", reason="test policy",
            )
        elif kind == "scout":
            task = domain.set_execution_policy(
                self.conn, task.id, policy={"delivery": "report_only"},
                expected_version=task.version, actor="ceo", reason="scout report_only",
            )
        domain.recompute_ready(self.conn, pid)
        task = domain.get_task(self.conn, task.id)
        attempt = domain.create_attempt(
            self.conn,
            task.id,
            expected_version=task.version,
            worktree_path=repo_path if worktree_path is None else worktree_path,
            branch=branch,
        )
        task = domain.get_task(self.conn, task.id)
        dispatch_version = task.version
        brief_content = json.dumps({"milestones": [{"id": "final"}]})
        brief = briefs.create_attempt_brief(
            self.conn, attempt.id, content=brief_content, task_version=dispatch_version
        )
        domain.transition_attempt(self.conn, attempt.id, "start")
        domain.transition_attempt(self.conn, attempt.id, "activated")

        sess = domain.register_session(
            self.conn, attempt.id, backend="opencode", state="working",
            native_session_id=f"native-{attempt.id[:8]}",
        )
        if member_name is not None:
            now_ts = int(time.time())
            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO members ("
                    "name, role, responsibility, kind, task, ownership_json, read_only,"
                    " cwd, phase, task_id, attempt_id, session_id, created_at, updated_at"
                    ") VALUES (?, ?, 'resp', 'opencode', ?, '[]', ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        member_name,
                        "tester" if kind == "scout" else "developer",
                        title,
                        1 if kind == "scout" else 0,
                        repo_path,
                        member_phase,
                        task.id,
                        attempt.id,
                        sess.id,
                        now_ts,
                        now_ts,
                    ),
                )

        report_dict = _signed_report(
            task.id, attempt.id, dispatch_version, brief.brief_digest,
            outcome=report_outcome,
        )
        if with_report:
            worker_reports.record_worker_report(self.conn, report_dict)
        else:
            if attempt_final_status == "finished":
                domain.transition_attempt(self.conn, attempt.id, "finish")
            elif attempt_final_status == "failed":
                domain.transition_attempt(self.conn, attempt.id, "fail")
            elif attempt_final_status == "cancelled":
                domain.transition_attempt(self.conn, attempt.id, "cancel_confirmed")
            elif attempt_final_status == "unknown":
                domain.transition_attempt(self.conn, attempt.id, "runtime_lost")
            elif attempt_final_status == "active":
                pass

        task = domain.get_task(self.conn, task.id)
        if attempt_final_status == "finished":
            task = domain.apply_task_event(
                self.conn, task.id, "worker_reported_done", expected_version=task.version
            )
        return {
            "task": task,
            "attempt": domain.get_attempt(self.conn, attempt.id),
            "brief": brief,
            "report": report_dict,
            "session_id": sess.id,
            "member_name": member_name,
        }

    # A01: Normal scout report + independent CEO review -> done
    def test_a01_scout_recorded_report_to_done(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="scout_1", with_report=True)
        task = seeded["task"]
        insp = direct_acceptance.inspect_direct_acceptance(self.conn, self.project_id, task.id)
        self.assertTrue(insp.eligible_for_review)
        self.assertFalse(insp.eligible_for_acceptance)
        self.assertTrue(insp.worker_report_present)

        lease = self._lease()
        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="CEO reviewed scout report",
            evidence="Verified architecture conclusions against codebase.",
            idempotency_key="rev-a01", lease=lease,
        )
        self.assertEqual(review.decision, "pass")
        self.assertEqual(review.report_source, "recorded")

        insp2 = direct_acceptance.inspect_direct_acceptance(self.conn, self.project_id, task.id)
        self.assertTrue(insp2.eligible_for_acceptance)

        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=review.review_id,
            evidence_digest=review.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved scout deliverables",
            idempotency_key="acc-a01", lease=lease,
        )
        self.assertEqual(acc.previous_status, "verifying")
        self.assertEqual(acc.task_status, "done")
        self.assertEqual(acc.task_version, task.version + 1)
        self.assertTrue(acc.current)
        self.assertTrue(direct_acceptance.direct_acceptance_is_current(self.conn, acc.acceptance_id))
        self.assertEqual(domain.get_task(self.conn, task.id).status, "done")

    # A02: Normal ship at project root with full commit SHA + verifier task -> done
    def test_a02_ship_recorded_report_with_verifier_to_done(self) -> None:
        verifier = self._seed_verifying_task(kind="scout", title="Independent tester", member_name="tester_1")
        ship = self._seed_verifying_task(kind="ship", title="Core ship", member_name="dev_1")
        lease = self._lease()

        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, ship["task"].id,
            expected_version=ship["task"].version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Verified ship commit and independent test run",
            evidence="All unit tests passed against commit.",
            commit_sha=self.head_sha,
            verifier_task_id=verifier["task"].id,
            idempotency_key="rev-a02", lease=lease,
        )
        self.assertEqual(review.commit_sha, self.head_sha)
        self.assertEqual(review.verifier_task_id, verifier["task"].id)
        self.assertIn("README.md", review.changed_files)

        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, ship["task"].id,
            expected_version=ship["task"].version,
            review_id=review.review_id,
            evidence_digest=review.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved ship delivery",
            idempotency_key="acc-a02", lease=lease,
        )
        self.assertEqual(acc.task_status, "done")
        self.assertEqual(acc.delivery_mode, "direct_workspace")

    # A03 & A26: Historical report attestation -> done, no worker_reports insert, no usage double-count
    def test_a03_a26_historical_report_attestation_and_no_usage_projection(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="hist_scout", with_report=False)
        task = seeded["task"]
        usage_before = int(
            self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'usage.recorded'").fetchone()[0]
        )
        lease = self._lease()

        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Attested historical final WorkerReport",
            evidence="Original final JSON recovered from worker transcript.",
            report_source="historical",
            report_json=json.dumps(seeded["report"]),
            idempotency_key="rev-a03", lease=lease,
        )
        self.assertEqual(review.report_source, "historical")
        self.assertEqual(review.worker_report_digest, seeded["report"]["report_digest"])

        # Must NOT insert into worker_reports or usage_ledger
        wr_count = int(self.conn.execute(
            "SELECT COUNT(*) FROM worker_reports WHERE attempt_id = ?", (seeded["attempt"].id,)
        ).fetchone()[0])
        self.assertEqual(wr_count, 0)
        usage_after = int(
            self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'usage.recorded'").fetchone()[0]
        )
        self.assertEqual(usage_before, usage_after)

        # Must emit direct.historical_report_attested
        ev = self.conn.execute(
            "SELECT kind FROM events WHERE task_id = ? AND kind = ?",
            (task.id, direct_acceptance.HISTORICAL_REPORT_EVENT_KIND),
        ).fetchone()
        self.assertIsNotNone(ev)

        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, task.id,
            expected_version=task.version,
            review_id=review.review_id,
            evidence_digest=review.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved historical attested scout",
            idempotency_key="acc-a03", lease=lease,
        )
        self.assertEqual(acc.task_status, "done")

    # A04: Historical independent reverification -> explicit event, done
    def test_a04_historical_reverification(self) -> None:
        seeded = self._seed_verifying_task(kind="ship", member_name="hist_dev", with_report=False)
        lease = self._lease()
        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, seeded["task"].id,
            expected_version=seeded["task"].version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Original report unavailable; independently reverified",
            evidence="Re-ran full test suite against commit SHA; all tests passed.",
            commit_sha=self.head_sha,
            report_source="reverified",
            reviewer_identity="independent_auditor_1",
            idempotency_key="rev-a04", lease=lease,
        )
        self.assertEqual(review.report_source, "reverified")
        self.assertIsNone(review.worker_report_digest)
        ev = self.conn.execute(
            "SELECT payload_json FROM events WHERE task_id = ? AND kind = ?",
            (seeded["task"].id, direct_acceptance.HISTORICAL_REVERIFICATION_EVENT_KIND),
        ).fetchone()
        self.assertIsNotNone(ev)
        self.assertTrue(json.loads(str(ev[0]))["original_report_missing"])

        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, seeded["task"].id,
            expected_version=seeded["task"].version,
            review_id=review.review_id,
            evidence_digest=review.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Accepted historical reverification gap",
            idempotency_key="acc-a04", lease=lease,
        )
        self.assertEqual(acc.task_status, "done")

    # A05 & A06: Missing report with default recorded source -> rejected
    def test_a05_a06_missing_report_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="no_rep", with_report=False)
        lease = self._lease()
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Attempting without report",
                evidence="Member completed only.",
                report_source="recorded",
                idempotency_key="rev-a05", lease=lease,
            )

    # A07: failed / blocked WorkerReport -> rejected
    def test_a07_failed_or_blocked_report_rejected(self) -> None:
        lease = self._lease()
        for bad_outcome in ("failed", "blocked"):
            seeded = self._seed_verifying_task(
                kind="scout", member_name=f"bad_{bad_outcome}",
                with_report=True, report_outcome=bad_outcome,
            )
            with self.assertRaises(ValidationError):
                direct_acceptance.record_direct_review(
                    self.conn, self.project_id, seeded["task"].id,
                    expected_version=seeded["task"].version,
                    actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                    reason="Trying failed report",
                    evidence="Summary",
                    idempotency_key=f"rev-a07-{bad_outcome}", lease=lease,
                )

    # A08: Version or Brief digest drift -> rejected
    def test_a08_version_and_brief_digest_drift_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="drift_w", with_report=False)
        lease = self._lease()
        # Wrong expected_version
        with self.assertRaises(VersionConflictError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version + 5,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Stale version", evidence="Ev",
                report_source="historical", report_json=json.dumps(seeded["report"]),
                idempotency_key="rev-a08-ver", lease=lease,
            )
        # Mismatched brief_digest in historical report
        bad_report = _signed_report(
            seeded["task"].id, seeded["attempt"].id, seeded["brief"].task_version,
            "0" * 64,
        )
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Bad brief digest", evidence="Ev",
                report_source="historical", report_json=json.dumps(bad_report),
                idempotency_key="rev-a08-brief", lease=lease,
            )

    # A09 & A10: Occupying/unknown/failed/cancelled attempt -> rejected
    def test_a09_a10_non_finished_attempts_rejected(self) -> None:
        lease = self._lease()
        for bad_status in ("active", "unknown", "failed", "cancelled"):
            seeded = self._seed_verifying_task(
                kind="scout", member_name=f"att_{bad_status}",
                with_report=False, attempt_final_status=bad_status,
            )
            insp = direct_acceptance.inspect_direct_acceptance(
                self.conn, self.project_id, seeded["task"].id
            )
            self.assertFalse(insp.eligible_for_review)
            with self.assertRaises((IllegalTransitionError, ConflictError)):
                direct_acceptance.record_direct_review(
                    self.conn, self.project_id, seeded["task"].id,
                    expected_version=seeded["task"].version,
                    actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                    reason="Non-finished attempt", evidence="Ev",
                    report_source="reverified", reviewer_identity="auditor_1",
                    idempotency_key=f"rev-a09-{bad_status}", lease=lease,
                )

    # A11: Target worker self-approval -> rejected
    def test_a11_worker_self_approval_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="alice_worker", with_report=True)
        lease = self._lease()
        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, seeded["task"].id,
            expected_version=seeded["task"].version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="CEO reviewed", evidence="Verified",
            idempotency_key="rev-a11", lease=lease,
        )
        with self.assertRaises(ValidationError):
            direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                review_id=review.review_id,
                evidence_digest=review.evidence_digest,
                actor="alice_worker", approver_identity="member:alice_worker",
                reason="Self-approving",
                idempotency_key="acc-a11", lease=lease,
            )

    # A12: Same worker/session as independent verifier -> rejected
    def test_a12_self_verification_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="ship", member_name="dev_self", with_report=True)
        lease = self._lease()
        # Self-referencing verifier_task_id
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Self verifier", evidence="Ev",
                commit_sha=self.head_sha,
                verifier_task_id=seeded["task"].id,
                idempotency_key="rev-a12-self", lease=lease,
            )
        # Same reviewer_identity as worker
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Same reviewer", evidence="Ev",
                commit_sha=self.head_sha,
                reviewer_identity="dev_self",
                idempotency_key="rev-a12-id", lease=lease,
            )

    # A13: Forged CEO actor or uninitialized CEO session -> rejected
    def test_a13_forged_ceo_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="scout_a13", with_report=True)
        lease = self._lease()
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by="ceo:forged-session",
                reason="Forged CEO", evidence="Ev",
                idempotency_key="rev-a13-forged", lease=lease,
            )
        # Bare "ceo" without bound session id
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=None,
                reason="Unbound CEO", evidence="Ev",
                idempotency_key="rev-a13-bare", lease=lease,
            )

    # A14: Cross-project Task or Reviewer -> rejected
    def test_a14_cross_project_rejected(self) -> None:
        other_root = self.root / "other_proj"
        other_root.mkdir()
        other_proj = domain.create_project(self.conn, "other", str(other_root))
        other_verifier = self._seed_verifying_task(
            kind="scout", project_id=other_proj.id, member_name="other_tester", with_report=True
        )
        ship = self._seed_verifying_task(kind="ship", member_name="dev_a14", with_report=True)
        lease = self._lease()
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, ship["task"].id,
                expected_version=ship["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Cross-project verifier", evidence="Ev",
                commit_sha=self.head_sha,
                verifier_task_id=other_verifier["task"].id,
                idempotency_key="rev-a14-ver", lease=lease,
            )
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, other_proj.id, ship["task"].id,
                expected_version=ship["task"].version,
                actor="reviewer_x", reason="Cross-project task", evidence="Ev",
                commit_sha=self.head_sha, reviewer_identity="reviewer_x",
                idempotency_key="rev-a14-task", lease=self._lease(other_proj.id),
            )

    # A15: Short, invalid, or unreachable commit SHA -> rejected
    def test_a15_invalid_or_unreachable_commit_sha_rejected(self) -> None:
        ship = self._seed_verifying_task(kind="ship", member_name="dev_a15", with_report=True)
        lease = self._lease()
        # Short SHA
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, ship["task"].id,
                expected_version=ship["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Short sha", evidence="Ev",
                commit_sha=self.head_sha[:12], reviewer_identity="auditor_1",
                idempotency_key="rev-a15-short", lease=lease,
            )
        # Non-existent 40-char SHA
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, ship["task"].id,
                expected_version=ship["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Fake sha", evidence="Ev",
                commit_sha="f" * 40, reviewer_identity="auditor_1",
                idempotency_key="rev-a15-fake", lease=lease,
            )
        # Unreachable commit on a separate branch not merged into HEAD
        _git(self.root, "checkout", "-b", "side-branch")
        (self.root / "side.txt").write_text("side\n", encoding="utf-8")
        _git(self.root, "add", "side.txt")
        _git(self.root, "commit", "-m", "side commit")
        side_sha = _git(self.root, "rev-parse", "HEAD")
        _git(self.root, "checkout", "main")
        with self.assertRaises(ValidationError):
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, ship["task"].id,
                expected_version=ship["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Unreachable sha", evidence="Ev",
                commit_sha=side_sha, reviewer_identity="auditor_1",
                idempotency_key="rev-a15-side", lease=lease,
            )

    # A16, A17, A18: M4 exclusivity (allocated, local_only/direct_pr, cleaned worktree) -> rejected
    def test_a16_a17_a18_m4_exclusivity_and_policies_rejected(self) -> None:
        lease = self._lease()
        # A17: local_only & direct_pr policies
        for mode in ("local_only", "direct_pr"):
            seeded = self._seed_verifying_task(
                kind="ship", member_name=f"dev_{mode}", policy={"delivery": mode}, with_report=True
            )
            with self.assertRaises(ConflictError):
                direct_acceptance.record_direct_review(
                    self.conn, self.project_id, seeded["task"].id,
                    expected_version=seeded["task"].version,
                    actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                    reason="M4 policy", evidence="Ev",
                    commit_sha=self.head_sha, reviewer_identity="auditor_1",
                    idempotency_key=f"rev-a17-{mode}", lease=lease,
                )
        # A16 & A18: worktree_allocated and worktree_cleaned events
        for ev_kind in ("worktree_allocated", "worktree_cleaned", "delivery_commit_evidence"):
            seeded = self._seed_verifying_task(
                kind="ship", member_name=f"dev_{ev_kind}", with_report=True
            )
            with storage.transaction(self.conn):
                events.append_event(
                    self.conn, ev_kind,
                    project_id=self.project_id,
                    task_id=seeded["task"].id,
                    attempt_id=seeded["attempt"].id,
                    payload_json="{}",
                )
            insp = direct_acceptance.inspect_direct_acceptance(
                self.conn, self.project_id, seeded["task"].id
            )
            self.assertTrue(insp.m4_evidence_present)
            self.assertFalse(insp.eligible_for_review)
            with self.assertRaises(ConflictError):
                direct_acceptance.record_direct_review(
                    self.conn, self.project_id, seeded["task"].id,
                    expected_version=seeded["task"].version,
                    actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                    reason="M4 event", evidence="Ev",
                    commit_sha=self.head_sha, reviewer_identity="auditor_1",
                    idempotency_key=f"rev-{ev_kind}", lease=lease,
                )

    # A19: Direct call to domain.apply_task_event(DIRECT_WORKSPACE_ACCEPT_EVENT) without chain -> rejected
    def test_a19_direct_domain_event_bypass_rejected(self) -> None:
        seeded = self._seed_verifying_task(kind="ship", member_name="dev_a19", with_report=True)
        with self.assertRaises(IllegalTransitionError) as ctx:
            domain.apply_task_event(
                self.conn,
                seeded["task"].id,
                domain.DIRECT_WORKSPACE_ACCEPT_EVENT,
                expected_version=seeded["task"].version,
            )
        self.assertEqual(ctx.exception.reason_code, "DIRECT_ACCEPT_COMMAND_REQUIRED")
        self.assertEqual(domain.get_task(self.conn, seeded["task"].id).status, "verifying")

    # A25: Post-acceptance update_task -> needs_human + direct.approval_invalidated
    def test_a25_task_mutation_invalidates_direct_acceptance(self) -> None:
        seeded = self._seed_verifying_task(kind="scout", member_name="scout_a25", with_report=True)
        lease = self._lease()
        review = direct_acceptance.record_direct_review(
            self.conn, self.project_id, seeded["task"].id,
            expected_version=seeded["task"].version,
            actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
            reason="Reviewed", evidence="Verified",
            idempotency_key="rev-a25", lease=lease,
        )
        acc = direct_acceptance.accept_direct_workspace(
            self.conn, self.project_id, seeded["task"].id,
            expected_version=seeded["task"].version,
            review_id=review.review_id, evidence_digest=review.evidence_digest,
            actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
            reason="Approved", idempotency_key="acc-a25", lease=lease,
        )
        self.assertTrue(direct_acceptance.direct_acceptance_is_current(self.conn, acc.acceptance_id))

        reopened = domain.update_task(
            self.conn, seeded["task"].id,
            expected_version=acc.task_version,
            title="Mutated title after acceptance",
        )
        self.assertEqual(reopened.status, "needs_human")
        self.assertFalse(direct_acceptance.direct_acceptance_is_current(self.conn, acc.acceptance_id))
        inv = self.conn.execute(
            "SELECT kind FROM events WHERE task_id = ? AND kind = ?",
            (seeded["task"].id, domain.DIRECT_APPROVAL_INVALIDATED_EVENT_KIND),
        ).fetchone()
        self.assertIsNotNone(inv)

    # A27: Simulated Milestone 30 (10 ship + 4 scout) -> 14/14 (100%)
    def test_a27_simulated_milestone_14_of_14(self) -> None:
        lease = self._lease()
        ms = milestones.create_milestone(
            self.conn, self.project_id, title="Milestone 30 Sim",
        )
        scouts = [
            self._seed_verifying_task(kind="scout", title=f"Scout {i}", member_name=f"scout_m30_{i}", with_report=False)
            for i in range(4)
        ]
        ships = [
            self._seed_verifying_task(kind="ship", title=f"Ship {i}", member_name=f"ship_m30_{i}", with_report=False)
            for i in range(10)
        ]
        all_items = scouts + ships
        for item in all_items:
            milestones.assign_task(self.conn, self.project_id, ms.id, item["task"].id)

        # Close 4 scouts via historical report attestation
        for idx, item in enumerate(scouts):
            rev = direct_acceptance.record_direct_review(
                self.conn, self.project_id, item["task"].id,
                expected_version=item["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Historical scout review", evidence="Scout report verified.",
                report_source="historical", report_json=json.dumps(item["report"]),
                idempotency_key=f"rev-m30-scout-{idx}", lease=lease,
            )
            acc = direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, item["task"].id,
                expected_version=item["task"].version,
                review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                reason="Approved scout", idempotency_key=f"acc-m30-scout-{idx}", lease=lease,
            )
            self.assertEqual(acc.task_status, "done")

        # Close 10 ships referencing independent scout verifier + shared commit SHA
        verifier_tid = scouts[0]["task"].id
        for idx, item in enumerate(ships):
            rev = direct_acceptance.record_direct_review(
                self.conn, self.project_id, item["task"].id,
                expected_version=item["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="Historical ship review", evidence=f"Verified ship {idx} slice in commit.",
                commit_sha=self.head_sha, verifier_task_id=verifier_tid,
                report_source="historical", report_json=json.dumps(item["report"]),
                idempotency_key=f"rev-m30-ship-{idx}", lease=lease,
            )
            acc = direct_acceptance.accept_direct_workspace(
                self.conn, self.project_id, item["task"].id,
                expected_version=item["task"].version,
                review_id=rev.review_id, evidence_digest=rev.evidence_digest,
                actor="ceo", approver_identity=f"ceo:{self.ceo_session_id}",
                reason="Approved ship", idempotency_key=f"acc-m30-ship-{idx}", lease=lease,
            )
            self.assertEqual(acc.task_status, "done")

        done_count = sum(
            1 for item in all_items
            if domain.get_task(self.conn, item["task"].id).status == "done"
        )
        self.assertEqual(done_count, 14)

    # A28 / D15: Hard dependency unfinished -> refused; state machine guards preserved
    def test_a28_d15_unfinished_dependency_refused(self) -> None:
        dep = domain.create_task(self.conn, self.project_id, "Prerequisite")
        seeded = self._seed_verifying_task(kind="scout", member_name="dep_scout", with_report=True)
        # Insert dependency directly since task is verifying (simulating pre-existing unfinished dep)
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO task_dependencies (task_id, depends_on_id, created_at)"
                " VALUES (?, ?, '2026-12-25T00:00:00+00:00')",
                (seeded["task"].id, dep.id),
            )
        insp = direct_acceptance.inspect_direct_acceptance(
            self.conn, self.project_id, seeded["task"].id
        )
        self.assertFalse(insp.eligible_for_review)
        self.assertTrue(any(r.startswith("unfinished_dependencies:") for r in insp.blocking_reasons))
        with self.assertRaises(IllegalTransitionError) as ctx:
            direct_acceptance.record_direct_review(
                self.conn, self.project_id, seeded["task"].id,
                expected_version=seeded["task"].version,
                actor="ceo", recorded_by=f"ceo:{self.ceo_session_id}",
                reason="With unfinished dep", evidence="Ev",
                idempotency_key="rev-d15", lease=self._lease(),
            )
        self.assertEqual(ctx.exception.reason_code, "DEPENDENCIES_NOT_SATISFIED")
        # Transition table refuses non-verifying states
        self.assertEqual(domain.task_transition_targets("running", domain.DIRECT_WORKSPACE_ACCEPT_EVENT, "ship"), ())
        self.assertEqual(domain.task_transition_targets("done", domain.DIRECT_WORKSPACE_ACCEPT_EVENT, "ship"), ())
        self.assertEqual(domain.task_transition_targets("verifying", domain.DIRECT_WORKSPACE_ACCEPT_EVENT, "ship"), ("done",))
        self.assertEqual(domain.task_transition_targets("verifying", domain.DIRECT_WORKSPACE_ACCEPT_EVENT, "scout"), ("done",))


if __name__ == "__main__":
    unittest.main()
