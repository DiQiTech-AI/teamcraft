"""Member lifecycle closing loop tests (CLI-01..CLI-12, RUN-01..RUN-03).

Covers:
- CLI-01: Legacy complete/release, --force, output contract compatibility
- CLI-02: Read-only default launch and legacy --delivery report_only unchanged
- CLI-03: Explicit launch --read-only --task-kind scout --delivery report_only
- CLI-04: Scout passing Verification + complete --accept-report -> DONE
- CLI-05: Missing report, stale verification, wrong member/config, --force rejection
- CLI-06: Ship task requesting complete --accept-report -> rejected
- CLI-07: Ship local_only M4-04 delivery-accept preserves full evidence gates
- CLI-08: task-cancel on unoccupied Tasks (no Attempt, finished/failed/cancelled)
- CLI-09: task-cancel refuses occupying Attempts (created/starting/active/unknown)
- CLI-10: UNKNOWN recovery requires verified stop; missing/reused identity refuses
- CLI-11: Version conflict, stale leader lease, concurrent/second cancel
- CLI-12: task-cancel idempotent replay & same-key payload conflict
- RUN-01: 51 historical tasks + 1 protected CEO exact whitelist closure
- RUN-02: 2 UNKNOWN lacking stop proof -> 49 closed, 2 preserved UNKNOWN
- RUN-03: New member, retried Attempt, dependency guard -> no scope expansion
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from teamcraft import (
    briefs,
    commands,
    delivery,
    domain,
    leader,
    recovery,
    runtime_adapter,
    storage,
    verification,
    worker_reports,
)
from teamcraft.errors import (
    ConflictError,
    IllegalTransitionError,
    ValidationError,
)

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / ".agents"
    / "skills"
    / "teamcraft"
    / "scripts"
    / "teamctl.py"
)


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_member_lifecycle_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(teamctl, argv: list[str]) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = teamctl.main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


def _signed_report(
    task_id: str,
    attempt_id: str,
    task_version: int,
    brief_digest: str,
    *,
    summary: str = "Scout report complete",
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
        "summary": summary,
        "artifact_digest": None,
        "usage": {"total_tokens": None},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["report_digest"] = hashlib.sha256(raw).hexdigest()
    return payload


class _LifecycleTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.teamctl = _load_teamctl()

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.root = Path(self._tmpdir.name).resolve()
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.project_id = runtime_adapter.ensure_project(self.conn, str(self.root))
        self.herdr_session = {"server_id": "srv-1", "workspace_id": "ws-1", "tab_id": "tab-1"}
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta"
                " (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-lc', ?, ?, 1000)",
                (str(self.root), json.dumps(self.herdr_session, sort_keys=True)),
            )

    def _acquire_lease(self, owner: str = "test-leader") -> leader.Lease:
        lease = leader.acquire_or_renew(
            self.conn,
            leader.project_scope(self.project_id),
            owner,
            ttl_seconds=60,
        )
        assert lease is not None
        return lease

    def _release_lease(self, lease: leader.Lease) -> None:
        leader.release(
            self.conn,
            lease.scope,
            lease.holder_id,
            epoch=lease.epoch,
        )

    def _insert_member(
        self,
        name: str,
        *,
        role: str = "developer",
        phase: str = "prompt_submitted",
        read_only: bool = False,
        task_id: str | None = None,
        attempt_id: str | None = None,
        session_id: str | None = None,
        pane_id: str | None = None,
        terminal_id: str | None = "term-1",
        native_session_id: str | None = None,
        live_state: str = "idle",
    ) -> None:
        agent_session_json = (
            json.dumps({"value": native_session_id, "source": "herdr"})
            if native_session_id
            else None
        )
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES (?, ?, 'resp', 'codex', 'work', '[]', ?, ?, 'wA:p2', ?, ?, ?, '[]',"
                " NULL, 'right', 15000, ?, 1, ?, NULL, ?, ?, ?, 1000, 1000)",
                (
                    name,
                    role,
                    1 if read_only else 0,
                    str(self.root),
                    pane_id or f"p-{name}",
                    terminal_id,
                    agent_session_json,
                    phase,
                    live_state,
                    task_id,
                    attempt_id,
                    session_id,
                ),
            )

    def _seed_scout_ready_for_accept(
        self,
        member_name: str = "scout_1",
        *,
        task_kind: str = "scout",
        member_phase: str = "completed",
        with_report: bool = True,
        with_verification: bool = True,
        verifier_code: str = "print('pass')",
    ) -> dict[str, str]:
        task = domain.create_task(
            self.conn,
            self.project_id,
            f"{member_name}: review",
            description="review",
            kind=task_kind,
        )
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied", expected_version=task.version
        )
        if task_kind == "scout":
            task = domain.set_execution_policy(
                self.conn,
                task.id,
                expected_version=task.version,
                policy={"delivery": "report_only"},
            )
        attempt = domain.create_attempt(self.conn, task.id, expected_version=task.version)
        attempt = domain.transition_attempt(self.conn, attempt.id, "start")
        attempt = domain.transition_attempt(self.conn, attempt.id, "activated")
        task = domain.get_task(self.conn, task.id)
        brief = briefs.create_attempt_brief(
            self.conn,
            attempt.id,
            content={"assignment": "review", "read_only": True, "milestones": [{"id": "final"}]},
            task_version=task.version,
        )
        if with_report:
            report = _signed_report(task.id, attempt.id, task.version, brief.brief_digest)
            worker_reports.record_worker_report(self.conn, report)
            task = domain.get_task(self.conn, task.id)
            if task.status == "running":
                task = domain.apply_task_event(
                    self.conn, task.id, "worker_reported_done", expected_version=task.version
                )
        else:
            attempt = domain.transition_attempt(self.conn, attempt.id, "finish")
            task = domain.apply_task_event(
                self.conn, task.id, "worker_reported_done", expected_version=task.version
            )
        self._insert_member(
            member_name,
            role="cto",
            phase=member_phase,
            read_only=(task_kind == "scout"),
            task_id=task.id,
            attempt_id=attempt.id,
        )
        ver_id = ""
        if with_verification:
            lease = self._acquire_lease("verifier-setup")
            try:
                verification.configure_verifier(
                    self.conn,
                    self.project_id,
                    argv=[sys.executable, "-c", verifier_code],
                    rules_version="v1",
                    timeout_seconds=60,
                    actor="ceo",
                    idempotency_key=f"cfg-{member_name}-{verifier_code}",
                    lease=lease,
                )
                ver = verification.run_verification(
                    self.conn,
                    attempt.id,
                    idempotency_key=f"ver-{member_name}",
                    lease=lease,
                )
                ver_id = ver.id
            finally:
                self._release_lease(lease)
        return {
            "task_id": task.id,
            "attempt_id": attempt.id,
            "verification_id": ver_id,
            "brief_digest": brief.brief_digest,
        }


class CliMemberLifecycleTests(_LifecycleTestBase):
    def test_cli01_legacy_complete_and_release_contract_preserved(self) -> None:
        task = domain.create_task(self.conn, self.project_id, "legacy work")
        task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied", expected_version=task.version)
        att = domain.create_attempt(self.conn, task.id, expected_version=task.version)
        att = domain.transition_attempt(self.conn, att.id, "start")
        att = domain.transition_attempt(self.conn, att.id, "activated")
        self._insert_member(
            "dev_legacy",
            phase="prompt_submitted",
            task_id=task.id,
            attempt_id=att.id,
            pane_id="p-leg",
            terminal_id="term-leg",
        )
        fake_agent = {"pane_id": "p-leg", "terminal_id": "term-leg", "name": "dev_legacy", "agent": "codex", "status": "working"}
        with mock.patch.object(self.teamctl, "require_herdr"), \
             mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session), \
             mock.patch.object(self.teamctl, "verify_recorded_occupant", return_value=(fake_agent, fake_agent)):
            # Without --force, working member is refused
            rc, _out, err = _run_cli(self.teamctl, ["complete", "dev_legacy", "--cwd", str(self.root)])
            self.assertEqual(rc, 1)
            self.assertIn("--force", err)
            # With --force, transitions to completed and task -> verifying
            rc, out, err = _run_cli(self.teamctl, ["complete", "dev_legacy", "--force", "--cwd", str(self.root)])
            self.assertEqual(rc, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["phase"], "completed")
            self.assertEqual(payload["ownership"], [])
            self.assertIs(payload["pane_closed"], False)
            self.assertEqual(domain.get_task(self.conn, task.id).status, "verifying")

    def test_cli02_and_cli03_launch_task_kind_scout_vs_legacy(self) -> None:
        # CLI-02: legacy --read-only without --task-kind defaults to ship
        legacy_ns = types.SimpleNamespace(read_only=True, delivery="report_only")
        self.assertEqual(self.teamctl._validate_launch_task_kind(legacy_ns), "ship")

        # CLI-03: --task-kind scout requires both --read-only and --delivery report_only
        with self.assertRaises(self.teamctl.TeamctlError):
            self.teamctl._validate_launch_task_kind(
                types.SimpleNamespace(task_kind="scout", read_only=False, delivery="report_only")
            )
        with self.assertRaises(self.teamctl.TeamctlError):
            self.teamctl._validate_launch_task_kind(
                types.SimpleNamespace(task_kind="scout", read_only=True, delivery=None)
            )
        with self.assertRaises(self.teamctl.TeamctlError):
            self.teamctl._validate_launch_task_kind(
                types.SimpleNamespace(task_kind="scout", read_only=True, delivery="local_only")
            )
        self.assertEqual(
            self.teamctl._validate_launch_task_kind(
                types.SimpleNamespace(task_kind="scout", read_only=True, delivery="report_only")
            ),
            "scout",
        )

        # CLI-03: sync_state creates Task with kind="scout" on first domain.create_task
        state = {
            "version": 1,
            "team_id": "team-lc",
            "project_root": str(self.root),
            "herdr_session": self.herdr_session,
            "created_at": 1000,
            "members": {
                "advisor_1": {
                    "name": "advisor_1",
                    "role": "cto",
                    "responsibility": "review",
                    "kind": "codex",
                    "task": "Review architecture",
                    "task_kind": "scout",
                    "ownership": [],
                    "read_only": True,
                    "cwd": str(self.root),
                    "from_pane_id": "wA:p2",
                    "pane_id": None,
                    "terminal_id": None,
                    "agent_session": None,
                    "agent_args": [],
                    "opencode_config_content": None,
                    "direction": "right",
                    "start_timeout_ms": 15000,
                    "phase": "reserved",
                    "prompt_may_have_been_delivered": False,
                    "live_state": "missing",
                    "created_at": 1000,
                    "updated_at": 1000,
                    "error": None,
                },
                "ro_legacy": {
                    "name": "ro_legacy",
                    "role": "cto",
                    "responsibility": "review",
                    "kind": "codex",
                    "task": "Legacy readonly",
                    "ownership": [],
                    "read_only": True,
                    "cwd": str(self.root),
                    "from_pane_id": "wA:p2",
                    "pane_id": None,
                    "terminal_id": None,
                    "agent_session": None,
                    "agent_args": [],
                    "opencode_config_content": None,
                    "direction": "right",
                    "start_timeout_ms": 15000,
                    "phase": "reserved",
                    "prompt_may_have_been_delivered": False,
                    "live_state": "missing",
                    "created_at": 1000,
                    "updated_at": 1000,
                    "error": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state)
        scout_task = domain.get_task(self.conn, state["members"]["advisor_1"]["task_id"])
        legacy_task = domain.get_task(self.conn, state["members"]["ro_legacy"]["task_id"])
        self.assertEqual(scout_task.kind, "scout")
        self.assertEqual(legacy_task.kind, "ship")

        # Existing Task kind cannot be mutated via task_kind
        state["members"]["ro_legacy"]["task_kind"] = "scout"
        with self.assertRaises(runtime_adapter.RuntimeAdapterError):
            runtime_adapter.sync_state(self.conn, state)

        # Scheduled launch refuses --task-kind override
        with mock.patch.object(self.teamctl, "require_herdr"):
            rc, _out, err = _run_cli(
                self.teamctl,
                [
                    "launch", "--name", "sched_1", "--role", "dev", "--kind", "codex",
                    "--route", "--scheduled-task-id", scout_task.id,
                    "--task-kind", "scout", "--cwd", str(self.root),
                ],
            )
        self.assertEqual(rc, 1)
        self.assertIn("refuses Task or route overrides", err)

    def test_cli04_scout_accept_report_transitions_to_done_and_replays(self) -> None:
        ids = self._seed_scout_ready_for_accept("scout_ok")
        argv = [
            "complete", "scout_ok",
            "--accept-report",
            "--verification-id", ids["verification_id"],
            "--actor", "ceo",
            "--reason", "all checks passed",
            "--idempotency-key", "accept-scout-ok-1",
            "--cwd", str(self.root),
        ]
        rc, out, err = _run_cli(self.teamctl, argv)
        self.assertEqual(rc, 0, err)
        res = json.loads(out)
        self.assertEqual(res["task_status"], "done")
        self.assertEqual(res["task_kind"], "scout")
        self.assertEqual(res["decision"], "accept")
        self.assertFalse(res["replayed"])
        self.assertEqual(domain.get_task(self.conn, ids["task_id"]).status, "done")

        # Exactly one verification.approval_accepted event
        ev_count = self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind = 'verification.approval_accepted'",
            (ids["task_id"],),
        ).fetchone()[0]
        self.assertEqual(ev_count, 1)

        # Exact idempotent replay succeeds without double-writing
        rc2, out2, err2 = _run_cli(self.teamctl, argv)
        self.assertEqual(rc2, 0, err2)
        res2 = json.loads(out2)
        self.assertTrue(res2["replayed"])
        self.assertEqual(res2["approval_id"], res["approval_id"])

    def test_cli05_and_cli06_accept_report_refusals_and_ship_guard(self) -> None:
        # CLI-05a: --force combined with --accept-report refused
        ids = self._seed_scout_ready_for_accept("scout_force")
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "complete", "scout_force", "--force", "--accept-report",
                "--verification-id", ids["verification_id"],
                "--actor", "ceo", "--reason", "bad", "--idempotency-key", "k-force",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("--force", err)

        # CLI-05b: member not completed refused
        ids_run = self._seed_scout_ready_for_accept("scout_not_done", member_phase="prompt_submitted")
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "complete", "scout_not_done", "--accept-report",
                "--verification-id", ids_run["verification_id"],
                "--actor", "ceo", "--reason", "premature", "--idempotency-key", "k-not-done",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("not 'completed'", err)
        self.assertEqual(domain.get_task(self.conn, ids_run["task_id"]).status, "verifying")

        # CLI-05c: wrong member for verification_id refused
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "complete", "scout_force", "--accept-report",
                "--verification-id", ids_run["verification_id"],
                "--actor", "ceo", "--reason", "wrong", "--idempotency-key", "k-wrong-mem",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("does not match", err)

        # CLI-05d: stale verifier config refused
        lease = self._acquire_lease("cfg-bump")
        try:
            verification.configure_verifier(
                self.conn,
                self.project_id,
                argv=[sys.executable, "-c", "print('v2')"],
                rules_version="v2",
                timeout_seconds=60,
                actor="ceo",
                idempotency_key="cfg-bump-v2",
                lease=lease,
            )
        finally:
            self._release_lease(lease)
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "complete", "scout_force", "--accept-report",
                "--verification-id", ids["verification_id"],
                "--actor", "ceo", "--reason", "stale", "--idempotency-key", "k-stale",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("stale", err.lower())
        self.assertEqual(domain.get_task(self.conn, ids["task_id"]).status, "verifying")

        # CLI-06: ship task requesting --accept-report refused with M4_EVIDENCE_REQUIRED
        ids_ship = self._seed_scout_ready_for_accept("ship_worker", task_kind="ship", with_verification=False)
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "complete", "ship_worker", "--accept-report",
                "--verification-id", ids["verification_id"],
                "--actor", "ceo", "--reason", "shortcut", "--idempotency-key", "k-ship",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("M4_EVIDENCE_REQUIRED", err)
        self.assertEqual(domain.get_task(self.conn, ids_ship["task_id"]).status, "verifying")

    def test_cli07_ship_local_only_delivery_accept_preserves_m404_gates(self) -> None:
        ids_ship = self._seed_scout_ready_for_accept("ship_m404", task_kind="ship", with_verification=False)
        # Missing ship evidence -> refused by M4-04 delivery-accept
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "delivery-accept",
                "--member", "ship_m404",
                "--ship-evidence-id", "ev-nonexistent",
                "--commit-sha", "0" * 40,
                "--branch", "tc/fake",
                "--actor", "ceo",
                "--reason", "no evidence",
                "--idempotency-key", "k-m404-miss",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertTrue(err.strip())
        self.assertEqual(domain.get_task(self.conn, ids_ship["task_id"]).status, "verifying")

    def test_cli08_task_cancel_unoccupied_attempts_and_audit(self) -> None:
        # 1. No Attempt (ready)
        t_none = domain.create_task(self.conn, self.project_id, "No attempt task")
        t_none = domain.apply_task_event(self.conn, t_none.id, "dependencies_satisfied", expected_version=t_none.version)
        self._insert_member("m_none", phase="released", task_id=t_none.id, attempt_id=None)

        rc, out, err = _run_cli(
            self.teamctl,
            [
                "task-cancel",
                "--task-id", t_none.id,
                "--expected-version", str(t_none.version),
                "--actor", "ceo",
                "--reason", "released_assignment_abandoned",
                "--idempotency-key", "cancel-none-1",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 0, err)
        res = json.loads(out)
        self.assertEqual(res["status"], "cancelled")
        self.assertEqual(res["previous_status"], "ready")
        self.assertFalse(res["replayed"])
        # Member phase untouched
        phase = self.conn.execute("SELECT phase FROM members WHERE name = 'm_none'").fetchone()[0]
        self.assertEqual(phase, "released")
        # Audit event task.cancelled recorded with command_id, actor, reason, versions
        ev = self.conn.execute(
            "SELECT payload_json FROM events WHERE task_id = ? AND kind = 'task.cancelled'",
            (t_none.id,),
        ).fetchone()
        self.assertIsNotNone(ev)
        ev_payload = json.loads(ev[0])
        self.assertEqual(ev_payload["actor"], "ceo")
        self.assertEqual(ev_payload["reason"], "released_assignment_abandoned")
        self.assertEqual(ev_payload["command_id"], res["command_id"])
        self.assertEqual(ev_payload["previous_version"], t_none.version)
        self.assertEqual(ev_payload["version"], res["version"])

        # 2. Terminal Attempts: finished, failed, cancelled
        for label, term_event in (("fin", "finish"), ("fail", "fail"), ("canc", "cancel_confirmed")):
            t = domain.create_task(self.conn, self.project_id, f"Term {label}")
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
            att = domain.transition_attempt(self.conn, att.id, "start")
            att = domain.transition_attempt(self.conn, att.id, "activated")
            domain.transition_attempt(self.conn, att.id, term_event)
            t = domain.get_task(self.conn, t.id)
            rc, out, err = _run_cli(
                self.teamctl,
                [
                    "task-cancel",
                    "--task-id", t.id,
                    "--expected-version", str(t.version),
                    "--actor", "ceo",
                    "--reason", f"closed_{label}",
                    "--idempotency-key", f"cancel-{label}",
                    "--cwd", str(self.root),
                ],
            )
            self.assertEqual(rc, 0, err)
            self.assertEqual(domain.get_task(self.conn, t.id).status, "cancelled")

    def test_cli09_task_cancel_refuses_all_occupying_attempts(self) -> None:
        for status_target in ("created", "starting", "active", "unknown"):
            t = domain.create_task(self.conn, self.project_id, f"Occ {status_target}")
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
            if status_target in ("starting", "active", "unknown"):
                att = domain.transition_attempt(self.conn, att.id, "start")
            if status_target in ("active", "unknown"):
                att = domain.transition_attempt(self.conn, att.id, "activated")
            if status_target == "unknown":
                att = domain.transition_attempt(self.conn, att.id, "runtime_lost")
            t = domain.get_task(self.conn, t.id)
            rc, _out, err = _run_cli(
                self.teamctl,
                [
                    "task-cancel",
                    "--task-id", t.id,
                    "--expected-version", str(t.version),
                    "--actor", "ceo",
                    "--reason", "should fail",
                    "--idempotency-key", f"cancel-occ-{status_target}",
                    "--cwd", str(self.root),
                ],
            )
            self.assertEqual(rc, 1)
            self.assertIn("occupying Attempt", err)
            self.assertEqual(domain.get_task(self.conn, t.id).status, "running")
            # Zero leaked commands for refused cancel
            cmd_cnt = self.conn.execute(
                "SELECT COUNT(*) FROM commands WHERE idempotency_key = ?",
                (f"cancel-occ-{status_target}",),
            ).fetchone()[0]
            self.assertEqual(cmd_cnt, 0)

    def test_cli10_unknown_recovery_gate_then_task_cancel(self) -> None:
        t = domain.create_task(self.conn, self.project_id, "Unknown task")
        t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
        att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
        att = domain.transition_attempt(self.conn, att.id, "start")
        att = domain.transition_attempt(self.conn, att.id, "activated")
        sess = domain.register_session(
            self.conn, att.id, "codex", native_session_id="ns-unk-1", pane_id="p-unk-1", state="working"
        )
        att = domain.transition_attempt(self.conn, att.id, "runtime_lost")
        self._insert_member(
            "unk_mem",
            phase="released",
            task_id=t.id,
            attempt_id=att.id,
            session_id=sess.id,
            pane_id="p-unk-1",
            terminal_id="term-unk-1",
            native_session_id="ns-unk-1",
        )
        t = domain.get_task(self.conn, t.id)

        # Direct task-cancel refused while UNKNOWN
        rc, _out, err = _run_cli(
            self.teamctl,
            [
                "task-cancel",
                "--task-id", t.id,
                "--expected-version", str(t.version),
                "--actor", "ceo",
                "--reason", "try direct",
                "--idempotency-key", "cancel-unk-direct",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 1)
        self.assertIn("reconcile", err)

        # Formal recovery-request --action reconcile
        rc, out, err = _run_cli(
            self.teamctl,
            [
                "recovery-request",
                "--task-id", t.id,
                "--attempt-id", att.id,
                "--action", "reconcile",
                "--actor", "ceo",
                "--reason", "verified stopped",
                "--idempotency-key", "rec-req-unk-1",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 0, err)
        cmd_id = json.loads(out)["command_id"]

        # Reconcile refuses missing identity or active process, succeeds only with verified stop
        lease = self._acquire_lease("rec-exec")
        try:
            commands.claim_command(self.conn, cmd_id)
            with self.assertRaises(ValidationError):
                recovery.resolve_unknown(
                    self.conn,
                    att.id,
                    command_id=cmd_id,
                    resolution="cancelled",
                    actor="ceo",
                    reason="verified stopped",
                    evidence={"identity_verified": False, "process_alive": False},
                    lease=lease,
                )
            with self.assertRaises(ValidationError):
                recovery.resolve_unknown(
                    self.conn,
                    att.id,
                    command_id=cmd_id,
                    resolution="cancelled",
                    actor="ceo",
                    reason="verified stopped",
                    evidence={"identity_verified": True, "process_alive": True},
                    lease=lease,
                )
            resolved = recovery.resolve_unknown(
                self.conn,
                att.id,
                command_id=cmd_id,
                resolution="cancelled",
                actor="ceo",
                reason="verified stopped",
                evidence={
                    "identity_verified": True,
                    "process_alive": False,
                    "terminal_id": "term-unk-1",
                    "native_session_id": "ns-unk-1",
                    "pane_absent": True,
                },
                lease=lease,
            )
            self.assertEqual(resolved.status, "cancelled")
        finally:
            self._release_lease(lease)

        # Now task-cancel succeeds
        t_after = domain.get_task(self.conn, t.id)
        rc, out, err = _run_cli(
            self.teamctl,
            [
                "task-cancel",
                "--task-id", t_after.id,
                "--expected-version", str(t_after.version),
                "--actor", "ceo",
                "--reason", "reconciled_abandoned_assignment",
                "--idempotency-key", "cancel-unk-after",
                "--cwd", str(self.root),
            ],
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(domain.get_task(self.conn, t.id).status, "cancelled")

    def test_cli11_and_cli12_version_conflict_stale_lease_and_idempotency(self) -> None:
        t = domain.create_task(self.conn, self.project_id, "CAS & idempotency")
        t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)

        # CLI-11a: Version mismatch refused
        lease = self._acquire_lease("cas-test")
        try:
            with self.assertRaises(ConflictError):
                runtime_adapter.cancel_unoccupied_task(
                    self.conn,
                    self.project_id,
                    t.id,
                    expected_version=t.version + 99,
                    actor="ceo",
                    reason="stale version",
                    idempotency_key="k-bad-ver",
                    lease=lease,
                )
        finally:
            self._release_lease(lease)

        # CLI-11b: Stale / released lease refused
        with self.assertRaises(leader.StaleLeaderError):
            runtime_adapter.cancel_unoccupied_task(
                self.conn,
                self.project_id,
                t.id,
                expected_version=t.version,
                actor="ceo",
                reason="stale lease",
                idempotency_key="k-stale-lease",
                lease=lease,
            )

        # CLI-12a: Valid cancel -> exact replay returns replayed=True
        lease2 = self._acquire_lease("cas-test-2")
        try:
            r1 = runtime_adapter.cancel_unoccupied_task(
                self.conn,
                self.project_id,
                t.id,
                expected_version=t.version,
                actor="ceo",
                reason="close task",
                idempotency_key="k-idem-1",
                lease=lease2,
            )
            self.assertFalse(r1["replayed"])
            self.assertEqual(r1["status"], "cancelled")

            r2 = runtime_adapter.cancel_unoccupied_task(
                self.conn,
                self.project_id,
                t.id,
                expected_version=t.version,
                actor="ceo",
                reason="close task",
                idempotency_key="k-idem-1",
                lease=lease2,
            )
            self.assertTrue(r2["replayed"])
            self.assertEqual(r2["command_id"], r1["command_id"])

            # CLI-12b: Same key with different payload raises ConflictError
            with self.assertRaises(ConflictError):
                runtime_adapter.cancel_unoccupied_task(
                    self.conn,
                    self.project_id,
                    t.id,
                    expected_version=t.version,
                    actor="ceo",
                    reason="DIFFERENT reason",
                    idempotency_key="k-idem-1",
                    lease=lease2,
                )

            # CLI-11c: Second cancel with NEW key on already-cancelled task refused
            live = domain.get_task(self.conn, t.id)
            with self.assertRaises(IllegalTransitionError):
                runtime_adapter.cancel_unoccupied_task(
                    self.conn,
                    self.project_id,
                    t.id,
                    expected_version=live.version,
                    actor="ceo",
                    reason="second cancel",
                    idempotency_key="k-idem-2",
                    lease=lease2,
                )
        finally:
            self._release_lease(lease2)


class RunbookHistoricalCleanupTests(_LifecycleTestBase):
    def _seed_51_historical_plus_ceo(self) -> tuple[str, list[str], list[tuple[str, str]]]:
        """Reproduce the exact 51 historical + 1 active CEO snapshot from CTO §3."""
        # Protected CEO
        ceo_task = domain.create_task(self.conn, self.project_id, "CEO orchestration")
        ceo_task = domain.apply_task_event(self.conn, ceo_task.id, "dependencies_satisfied", expected_version=ceo_task.version)
        ceo_att = domain.create_attempt(self.conn, ceo_task.id, expected_version=ceo_task.version)
        ceo_att = domain.transition_attempt(self.conn, ceo_att.id, "start")
        ceo_att = domain.transition_attempt(self.conn, ceo_att.id, "activated")
        ceo_sess = domain.register_session(
            self.conn, ceo_att.id, "codex", native_session_id="ns-ceo", pane_id="wA:p2", state="working"
        )
        self._insert_member(
            "ceo",
            role="ceo",
            phase="prompt_submitted",
            task_id=ceo_task.id,
            attempt_id=ceo_att.id,
            session_id=ceo_sess.id,
            pane_id="wA:p2",
            terminal_id="term-ceo",
            native_session_id="ns-ceo",
        )

        historical_ids: list[str] = []
        unknown_pairs: list[tuple[str, str]] = []

        def _add_hist(name: str, phase: str, ro: bool, task_status: str, att_status: str | None, *, unk_idx: int = 0):
            t = domain.create_task(self.conn, self.project_id, f"{name}: hist")
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            aid = None
            sid = None
            term_id = f"term-ru-{unk_idx}" if unk_idx else "term-1"
            ns_id = f"ns-ru-{unk_idx}" if unk_idx else None
            if att_status is not None:
                att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
                att = domain.transition_attempt(self.conn, att.id, "start")
                att = domain.transition_attempt(self.conn, att.id, "activated")
                if att_status == "finished":
                    att = domain.transition_attempt(self.conn, att.id, "finish")
                elif att_status == "unknown":
                    sess = domain.register_session(
                        self.conn, att.id, "codex", native_session_id=ns_id,
                        pane_id=f"p-{name}", state="working",
                    )
                    sid = sess.id
                    att = domain.transition_attempt(self.conn, att.id, "runtime_lost")
                    unknown_pairs.append((t.id, att.id))
                aid = att.id
                if task_status == "verifying":
                    t = domain.get_task(self.conn, t.id)
                    domain.apply_task_event(self.conn, t.id, "worker_reported_done", expected_version=t.version)
            self._insert_member(
                name,
                phase=phase,
                read_only=ro,
                task_id=t.id,
                attempt_id=aid,
                session_id=sid,
                terminal_id=term_id,
                native_session_id=ns_id,
            )
            historical_ids.append(t.id)

        for i in range(1, 22):
            _add_hist(f"cw_{i:02d}", "completed", False, "verifying", "finished")
        for i in range(1, 22):
            _add_hist(f"cro_{i:02d}", "completed", True, "verifying", "finished")
        _add_hist("rr_01", "released", False, "ready", None)
        for i in range(1, 7):
            _add_hist(f"rf_{i:02d}", "released", False, "running", "finished")
        for i in range(1, 3):
            _add_hist(f"ru_{i:02d}", "released", False, "running", "unknown", unk_idx=i)

        self.assertEqual(len(historical_ids), 51)
        self.assertEqual(len(set(historical_ids)), 51)
        self.assertNotIn(ceo_task.id, historical_ids)
        return ceo_task.id, historical_ids, unknown_pairs

    def test_run01_full_51_historical_cleanup_protects_ceo(self) -> None:
        ceo_task_id, historical_ids, unknown_pairs = self._seed_51_historical_plus_ceo()
        ceo_before = domain.get_task(self.conn, ceo_task_id)
        # First reconcile the 2 UNKNOWN with verified stop proof
        rec_cmd_ids: list[tuple[str, str]] = []
        for idx, (tid, aid) in enumerate(unknown_pairs, start=1):
            rc, out, err = _run_cli(
                self.teamctl,
                [
                    "recovery-request",
                    "--task-id", tid,
                    "--attempt-id", aid,
                    "--action", "reconcile",
                    "--actor", "ceo",
                    "--reason", "verified stopped",
                    "--idempotency-key", f"run01-rec-{idx}",
                    "--cwd", str(self.root),
                ],
            )
            self.assertEqual(rc, 0, err)
            rec_cmd_ids.append((aid, json.loads(out)["command_id"]))

        lease = self._acquire_lease("run01")
        try:
            for idx, (aid, cid) in enumerate(rec_cmd_ids, start=1):
                commands.claim_command(self.conn, cid)
                recovery.resolve_unknown(
                    self.conn,
                    aid,
                    command_id=cid,
                    resolution="cancelled",
                    actor="ceo",
                    reason="verified stopped",
                    evidence={
                        "identity_verified": True,
                        "process_alive": False,
                        "terminal_id": f"term-ru-{idx}",
                        "native_session_id": f"ns-ru-{idx}",
                        "pane_absent": True,
                    },
                    lease=lease,
                )
            # Cancel all 51 whitelisted historical tasks
            for idx, tid in enumerate(historical_ids, start=1):
                t = domain.get_task(self.conn, tid)
                runtime_adapter.cancel_unoccupied_task(
                    self.conn,
                    self.project_id,
                    tid,
                    expected_version=t.version,
                    actor="ceo",
                    reason="historical_delivery_record_closed",
                    idempotency_key=f"run01-cancel-{idx}",
                    lease=lease,
                )
        finally:
            self._release_lease(lease)

        # Post-runbook verification (CTO §3.5)
        non_terminal = self.conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE id IN (" + ",".join("?" * len(historical_ids)) + ")"
            " AND status NOT IN ('done', 'cancelled')",
            historical_ids,
        ).fetchone()[0]
        self.assertEqual(non_terminal, 0)
        occupying = self.conn.execute(
            "SELECT COUNT(*) FROM attempts WHERE task_id IN (" + ",".join("?" * len(historical_ids)) + ")"
            " AND status IN ('created', 'starting', 'active', 'unknown')",
            historical_ids,
        ).fetchone()[0]
        self.assertEqual(occupying, 0)
        member_count = self.conn.execute("SELECT COUNT(*) FROM members").fetchone()[0]
        self.assertEqual(member_count, 52)
        ceo_after = domain.get_task(self.conn, ceo_task_id)
        self.assertEqual(ceo_after.status, ceo_before.status)
        self.assertEqual(ceo_after.version, ceo_before.version)
        cancel_events = self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind = 'task.cancelled'"
        ).fetchone()[0]
        self.assertEqual(cancel_events, 51)

    def test_run02_insufficient_unknown_proof_closes_49_preserves_2(self) -> None:
        ceo_task_id, historical_ids, unknown_pairs = self._seed_51_historical_plus_ceo()
        unknown_tids = {tid for tid, _ in unknown_pairs}
        closed = 0
        kept_unknown = 0
        lease = self._acquire_lease("run02")
        try:
            for idx, tid in enumerate(historical_ids, start=1):
                t = domain.get_task(self.conn, tid)
                try:
                    runtime_adapter.cancel_unoccupied_task(
                        self.conn,
                        self.project_id,
                        tid,
                        expected_version=t.version,
                        actor="ceo",
                        reason="historical_cleanup",
                        idempotency_key=f"run02-cancel-{idx}",
                        lease=lease,
                    )
                    closed += 1
                except ConflictError:
                    self.assertIn(tid, unknown_tids)
                    kept_unknown += 1
        finally:
            self._release_lease(lease)
        self.assertEqual(closed, 49)
        self.assertEqual(kept_unknown, 2)
        self.assertEqual(domain.get_task(self.conn, ceo_task_id).status, "running")

    def test_run03_new_member_and_retried_attempt_do_not_expand_scope(self) -> None:
        ceo_task_id, historical_ids, _unknown_pairs = self._seed_51_historical_plus_ceo()
        whitelist = set(historical_ids)

        # New member created during execution window must stay outside whitelist
        new_task = domain.create_task(self.conn, self.project_id, "New concurrent task")
        new_task = domain.apply_task_event(self.conn, new_task.id, "dependencies_satisfied", expected_version=new_task.version)
        self._insert_member("new_worker", phase="prompt_submitted", task_id=new_task.id)
        self.assertNotIn(new_task.id, whitelist)

        # Retried/newly-dispatched Attempt on a whitelisted task creates an occupying Attempt -> task-cancel refuses!
        retry_tid = historical_ids[42]  # rr_01: released, ready, no prior attempt
        t0 = domain.get_task(self.conn, retry_tid)
        retry_att = domain.create_attempt(self.conn, retry_tid, expected_version=t0.version)
        retry_att = domain.transition_attempt(self.conn, retry_att.id, "start")
        t0 = domain.get_task(self.conn, retry_tid)

        lease = self._acquire_lease("run03")
        try:
            with self.assertRaises(ConflictError):
                runtime_adapter.cancel_unoccupied_task(
                    self.conn,
                    self.project_id,
                    retry_tid,
                    expected_version=t0.version,
                    actor="ceo",
                    reason="should refuse active retry",
                    idempotency_key="run03-retry-refuse",
                    lease=lease,
                )
        finally:
            self._release_lease(lease)

        # New task and CEO remain untouched
        self.assertEqual(domain.get_task(self.conn, new_task.id).status, "ready")
        self.assertEqual(domain.get_task(self.conn, ceo_task_id).status, "running")


if __name__ == "__main__":
    unittest.main()
