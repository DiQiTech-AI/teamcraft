"""CLI tests for direct-status, direct-review, direct-accept, worker-report-submit, and complete guidance."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from teamcraft import (
    briefs,
    ceo_protocol,
    domain,
    runtime_adapter,
    storage,
    worker_reports,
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
    spec = importlib.util.spec_from_file_location("teamctl_direct_acceptance_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    # Register BEFORE exec_module for Python 3.10/3.13 dataclass compatibility.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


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
    _git(repo, "config", "user.name", "TeamCraft CLI Test")
    _git(repo, "config", "user.email", "cli@teamcraft.local")
    (repo / "main.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "main.py")
    _git(repo, "commit", "-m", "initial")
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
        "summary": "CLI report complete",
        "artifact_digest": None,
        "usage": {"total_tokens": None},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["report_digest"] = hashlib.sha256(raw).hexdigest()
    return payload


class TeamctlDirectAcceptanceTests(unittest.TestCase):
    _HERDR_ENV_VARS: tuple[str, ...] = (
        "HERDR_ENV",
        "HERDR_SOCKET_PATH",
        "HERDR_PANE_ID",
    )

    @classmethod
    def setUpClass(cls) -> None:
        cls.teamctl = _load_teamctl()

    def _isolate_herdr_env(self, *, register_cleanup: bool = True):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        if register_cleanup:
            self.addCleanup(patcher.stop)
        for key in self._HERDR_ENV_VARS:
            os.environ.pop(key, None)
        return patcher

    def setUp(self) -> None:
        self._isolate_herdr_env()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.root = Path(self._tmpdir.name).resolve()
        self.head_sha = _init_git_repo(self.root)
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.project_id = runtime_adapter.ensure_project(self.conn, str(self.root))
        self.ceo_session_id = "ceo-cli-sess-1"
        self._seed_ceo_init()

    def _seed_ceo_init(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        for rel in (
            Path(".agents/skills/teamcraft-ceo"),
            Path(".agents/skills/teamcraft/SKILL.md"),
        ):
            src = repo_root / rel
            dst = self.root / rel
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        proto = ceo_protocol.discover_protocol(str(self.root), "opencode")
        runtime_skill_hash = hashlib.sha256(
            (self.root / ".agents/skills/teamcraft/SKILL.md").read_bytes()
        ).hexdigest()
        now = "2026-12-25T00:00:00+00:00"
        now_ts = int(time.time())
        ceo_task = domain.create_task(self.conn, self.project_id, "CEO lead", kind="scout")
        domain.recompute_ready(self.conn, self.project_id)
        ceo_task = domain.get_task(self.conn, ceo_task.id)
        ceo_att = domain.create_attempt(
            self.conn, ceo_task.id, expected_version=ceo_task.version,
            worktree_path=str(self.root),
            protocol_version=proto.version, protocol_hash=proto.sha256,
        )
        herdr_session = {"server_id": "srv-1", "workspace_id": "ws-1", "tab_id": "tab-1"}
        herdr_json = json.dumps(herdr_session, sort_keys=True, separators=(",", ":"))
        snapshot_digest = hashlib.sha256(
            json.dumps(
                {
                    "canonical_ceo_name": "ceo",
                    "herdr_session_identity_json": herdr_json,
                    "native_session_id": "native-ceo-cli",
                    "project_id": self.project_id,
                    "protocol_hash": proto.sha256,
                    "protocol_version": proto.version,
                    "runtime_skill_hash": runtime_skill_hash,
                    "team_id": "team-cli",
                    "teamcraft_session_id": self.ceo_session_id,
                    "terminal_id": "term-1",
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta"
                " (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-cli', ?, ?, ?)",
                (str(self.root), herdr_json, now_ts),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO sessions (id, attempt_id, backend, native_session_id, state, created_at)"
                " VALUES (?, ?, 'opencode', 'native-ceo-cli', 'idle', ?)",
                (self.ceo_session_id, ceo_att.id, now),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO members ("
                "name, role, responsibility, kind, task, ownership_json, read_only,"
                " cwd, pane_id, terminal_id, agent_session_json, phase,"
                " task_id, attempt_id, session_id, created_at, updated_at"
                ") VALUES ('ceo', 'ceo', 'Lead project', 'opencode', 'CEO', '[]', 0,"
                " ?, 'w1:p0', 'term-1', ?, 'prompt_submitted', ?, ?, ?, ?, ?)",
                (
                    str(self.root),
                    json.dumps({"value": "native-ceo-cli"}),
                    ceo_task.id,
                    ceo_att.id,
                    self.ceo_session_id,
                    now_ts,
                    now_ts,
                ),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO ceo_initializations ("
                "project_id, canonical_ceo_name, state, team_id, teamcraft_session_id,"
                " herdr_session_identity_json, native_session_id, terminal_id,"
                " protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,"
                " nonce_hash, nonce_expires_at, nonce_consumed_at,"
                " receipt_source, identity_mode, created_at, updated_at"
                ") VALUES (?, 'ceo', 'initialized', 'team-cli', ?, ?, 'native-ceo-cli', 'term-1',"
                " ?, ?, ?, ?, ?, ?, ?, 'assumed_default', 'native', ?, ?)",
                (
                    self.project_id, self.ceo_session_id, herdr_json,
                    proto.version, proto.sha256, runtime_skill_hash, snapshot_digest,
                    "d" * 64, "2026-12-25T01:00:00+00:00", now, now, now,
                ),
            )

    def _run_cli(self, argv: list[str]) -> tuple[int, dict | str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = self.teamctl.main(argv + ["--cwd", str(self.root)])
            except SystemExit as exc:
                rc = int(exc.code or 0)
        raw = out.getvalue().strip()
        try:
            parsed = json.loads(raw) if raw else ""
        except json.JSONDecodeError:
            parsed = raw
        return rc, parsed, err.getvalue()

    def _seed_task(
        self,
        *,
        kind: str = "ship",
        member_name: str = "dev_cli",
        active_only: bool = False,
        with_report: bool = False,
        policy: dict | None = None,
    ) -> dict:
        task = domain.create_task(self.conn, self.project_id, f"Task {member_name}", kind=kind)
        if policy is not None:
            task = domain.set_execution_policy(
                self.conn, task.id, policy=policy, expected_version=task.version,
                actor="ceo", reason="policy",
            )
        elif kind == "scout":
            task = domain.set_execution_policy(
                self.conn, task.id, policy={"delivery": "report_only"},
                expected_version=task.version, actor="ceo", reason="scout",
            )
        domain.recompute_ready(self.conn, self.project_id)
        task = domain.get_task(self.conn, task.id)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version,
            worktree_path=str(self.root),
        )
        task = domain.get_task(self.conn, task.id)
        brief = briefs.create_attempt_brief(
            self.conn, attempt.id, content=json.dumps({"milestones": [{"id": "final"}]}),
            task_version=task.version,
        )
        domain.transition_attempt(self.conn, attempt.id, "start")
        domain.transition_attempt(self.conn, attempt.id, "activated")
        sess = domain.register_session(
            self.conn, attempt.id, backend="opencode", state="working"
        )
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
                    task.title,
                    1 if kind == "scout" else 0,
                    str(self.root),
                    "prompt_submitted" if active_only else "completed",
                    task.id,
                    attempt.id,
                    sess.id,
                    now_ts,
                    now_ts,
                ),
            )
        rep = _signed_report(task.id, attempt.id, task.version, brief.brief_digest)
        if not active_only:
            if with_report:
                worker_reports.record_worker_report(self.conn, rep)
            else:
                domain.transition_attempt(self.conn, attempt.id, "finish")
            task = domain.get_task(self.conn, task.id)
            task = domain.apply_task_event(
                self.conn, task.id, "worker_reported_done", expected_version=task.version
            )
        return {"task": task, "attempt": domain.get_attempt(self.conn, attempt.id), "report": rep}

    def test_direct_status_is_strictly_readonly(self) -> None:
        seeded = self._seed_task(kind="ship", member_name="ro_dev", with_report=False)
        events_before = int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        cmds_before = int(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0])
        leases_before = int(self.conn.execute("SELECT COUNT(*) FROM leader_lease").fetchone()[0])

        rc, data, err = self._run_cli(["direct-status", "--task-id", seeded["task"].id])
        self.assertEqual(rc, 0, err)
        assert isinstance(data, dict)
        self.assertEqual(data["task_id"], seeded["task"].id)
        self.assertEqual(data["workspace_mode"], "project_root")
        self.assertTrue(data["eligible_for_review"])
        self.assertFalse(data["eligible_for_acceptance"])
        self.assertFalse(data["worker_report_present"])
        self.assertIn("historical_report", data["required_evidence"])
        self.assertIn("commit_binding", data["required_evidence"])

        # Zero DB mutations
        self.assertEqual(int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]), events_before)
        self.assertEqual(int(self.conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0]), cmds_before)
        self.assertEqual(int(self.conn.execute("SELECT COUNT(*) FROM leader_lease").fetchone()[0]), leases_before)

    def test_direct_review_and_accept_end_to_end_and_no_force_flags(self) -> None:
        # Verify --force / --skip-verification / --accept-all are NOT accepted by direct-accept
        for bad_flag in ("--force", "--skip-verification", "--accept-all"):
            rc, _, _ = self._run_cli([
                "direct-accept",
                "--task-id", "t1", "--expected-version", "1",
                "--review-id", "r1", "--evidence-digest", "a" * 64,
                "--actor", "ceo", "--reason", "test",
                "--idempotency-key", "k1", bad_flag,
            ])
            self.assertNotEqual(rc, 0)

        verifier = self._seed_task(kind="scout", member_name="tester_cli", with_report=True)
        ship = self._seed_task(kind="ship", member_name="dev_cli_1", with_report=False)
        rep_file = self.root / "hist_report.json"
        rep_file.write_text(json.dumps(ship["report"]), encoding="utf-8")

        rc, rev, err = self._run_cli([
            "direct-review",
            "--task-id", ship["task"].id,
            "--expected-version", str(ship["task"].version),
            "--actor", "ceo",
            "--reason", "Reviewed historical ship delivery",
            "--evidence", "Verified commit and independent tester task",
            "--commit-sha", self.head_sha,
            "--verifier-task-id", verifier["task"].id,
            "--report-source", "historical",
            "--report-file", str(rep_file),
            "--idempotency-key", "cli-rev-1",
        ])
        self.assertEqual(rc, 0, err)
        assert isinstance(rev, dict)
        self.assertEqual(rev["recorded_by"], f"ceo:{self.ceo_session_id}")

        rc2, acc, err2 = self._run_cli([
            "direct-accept",
            "--task-id", ship["task"].id,
            "--expected-version", str(ship["task"].version),
            "--review-id", rev["review_id"],
            "--evidence-digest", rev["evidence_digest"],
            "--actor", "ceo",
            "--reason", "Approved direct workspace closure",
            "--idempotency-key", "cli-acc-1",
        ])
        self.assertEqual(rc2, 0, err2)
        assert isinstance(acc, dict)
        self.assertEqual(acc["task_status"], "done")
        self.assertEqual(acc["approver_identity"], f"ceo:{self.ceo_session_id}")
        self.assertEqual(acc["delivery_mode"], "direct_workspace")
        self.assertFalse(acc["replayed"])
        self.assertTrue(acc["current"])

        # Zero held leases left behind
        held = int(self.conn.execute("SELECT COUNT(*) FROM leader_lease WHERE state = 'held'").fetchone()[0])
        self.assertEqual(held, 0)

    def test_forged_or_uninitialized_ceo_rejected_by_cli(self) -> None:
        # Fresh project with NO CEO initialization record
        with tempfile.TemporaryDirectory() as tmp2:
            root2 = Path(tmp2).resolve()
            _init_git_repo(root2)
            conn2, _ = runtime_adapter.open_runtime(root2)
            try:
                pid2 = runtime_adapter.ensure_project(conn2, str(root2))
                task = domain.create_task(conn2, pid2, "Uninit scout", kind="scout")
                task = domain.set_execution_policy(
                    conn2, task.id, policy={"delivery": "report_only"},
                    expected_version=task.version, actor="ceo", reason="scout",
                )
                domain.recompute_ready(conn2, pid2)
                task = domain.get_task(conn2, task.id)
                att = domain.create_attempt(
                    conn2, task.id, expected_version=task.version, worktree_path=str(root2)
                )
                task = domain.get_task(conn2, task.id)
                brief = briefs.create_attempt_brief(
                    conn2, att.id, content=json.dumps({"milestones": [{"id": "final"}]}),
                    task_version=task.version,
                )
                domain.transition_attempt(conn2, att.id, "start")
                domain.transition_attempt(conn2, att.id, "activated")
                worker_reports.record_worker_report(
                    conn2, _signed_report(task.id, att.id, task.version, brief.brief_digest)
                )
                task = domain.get_task(conn2, task.id)
                task = domain.apply_task_event(
                    conn2, task.id, "worker_reported_done", expected_version=task.version
                )
            finally:
                conn2.close()
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = self.teamctl.main([
                    "direct-review",
                    "--task-id", task.id,
                    "--expected-version", str(task.version),
                    "--actor", "ceo",
                    "--reason", "Uninit CEO",
                    "--evidence", "Should fail",
                    "--idempotency-key", "cli-uninit-1",
                    "--cwd", str(root2),
                ])
            self.assertEqual(rc, 1)
            self.assertTrue(err.getvalue().strip())

    def test_worker_report_submit_cli_and_replay(self) -> None:
        seeded = self._seed_task(kind="ship", member_name="active_dev", active_only=True)
        rep_file = self.root / "final_report.json"
        rep_file.write_text(json.dumps(seeded["report"]), encoding="utf-8")

        rc, out1, err = self._run_cli([
            "worker-report-submit",
            "--attempt-id", seeded["attempt"].id,
            "--report-file", str(rep_file),
            "--idempotency-key", "wrs-1",
        ])
        self.assertEqual(rc, 0, err)
        assert isinstance(out1, dict)
        self.assertFalse(out1["replayed"])
        self.assertEqual(out1["report_digest"], seeded["report"]["report_digest"])
        self.assertEqual(domain.get_attempt(self.conn, seeded["attempt"].id).status, "finished")

        # Idempotent replay succeeds cleanly even though attempt is now finished
        rc2, out2, err2 = self._run_cli([
            "worker-report-submit",
            "--attempt-id", seeded["attempt"].id,
            "--report-file", str(rep_file),
            "--idempotency-key", "wrs-1",
        ])
        self.assertEqual(rc2, 0, err2)
        assert isinstance(out2, dict)
        self.assertTrue(out2["replayed"])
        self.assertEqual(out2["report_digest"], out1["report_digest"])

    def test_complete_task_guidance_direct_and_m4(self) -> None:
        direct_t = self._seed_task(kind="ship", member_name="guide_direct", with_report=False)
        g1 = runtime_adapter.complete_task_guidance(self.conn, self.project_id, direct_t["task"].id)
        assert g1 is not None
        self.assertEqual(g1["task_id"], direct_t["task"].id)
        self.assertEqual(g1["task_status"], "verifying")
        self.assertEqual(g1["task_version"], direct_t["task"].version)
        self.assertIn("MISSING_FINAL_REPORT", g1["next_actions"])
        self.assertIn("direct-status", g1["next_actions"])
        self.assertIn("direct-review", g1["next_actions"])
        self.assertIn("direct-accept", g1["next_actions"])

        m4_t = self._seed_task(
            kind="ship", member_name="guide_m4",
            policy={"delivery": "local_only"}, with_report=True,
        )
        g2 = runtime_adapter.complete_task_guidance(self.conn, self.project_id, m4_t["task"].id)
        assert g2 is not None
        self.assertIn("delivery-accept", g2["next_actions"])
        self.assertNotIn("direct-accept", g2["next_actions"])

    def test_herdr_env_isolation_prevents_live_daemon_probe_and_allows_explicit_mock(self) -> None:
        # setUp must already have stripped host Herdr env vars.
        self.assertNotIn("HERDR_ENV", os.environ)
        self.assertNotIn("HERDR_SOCKET_PATH", os.environ)

        seeded = self._seed_task(kind="scout", member_name="hermetic_scout", with_report=True)
        with mock.patch.dict(
            os.environ,
            {
                "HERDR_ENV": "1",
                "HERDR_SOCKET_PATH": "/tmp/nonexistent-herdr.sock",
            },
            clear=False,
        ):
            patcher = self._isolate_herdr_env(register_cleanup=False)
            try:
                self.assertNotIn("HERDR_ENV", os.environ)
                self.assertNotIn("HERDR_SOCKET_PATH", os.environ)
                with mock.patch.object(
                    self.teamctl,
                    "_cloud_decide_ceo_identity",
                    side_effect=AssertionError(
                        "live Herdr daemon probe must not run under hermetic isolation"
                    ),
                ) as mock_probe:
                    rc, rev, err = self._run_cli([
                        "direct-review",
                        "--task-id", seeded["task"].id,
                        "--expected-version", str(seeded["task"].version),
                        "--actor", "ceo",
                        "--reason", "Hermetic review check",
                        "--evidence", "Verified without live Herdr probe",
                        "--idempotency-key", "cli-hermetic-rev-1",
                    ])
                self.assertEqual(rc, 0, err)
                assert isinstance(rev, dict)
                self.assertEqual(rev["recorded_by"], f"ceo:{self.ceo_session_id}")
                mock_probe.assert_not_called()
            finally:
                patcher.stop()

            # Cleanup restores the simulated parent Herdr environment verbatim.
            self.assertEqual(os.environ.get("HERDR_ENV"), "1")
            self.assertEqual(os.environ.get("HERDR_SOCKET_PATH"), "/tmp/nonexistent-herdr.sock")

            # Explicit Herdr-mocked tests continue to work without interference.
            with mock.patch.object(
                self.teamctl,
                "_cloud_decide_ceo_identity",
                return_value=(f"ceo:{self.ceo_session_id}", {"source": "mock_herdr"}),
            ) as mock_explicit:
                rc2, acc, err2 = self._run_cli([
                    "direct-accept",
                    "--task-id", seeded["task"].id,
                    "--expected-version", str(seeded["task"].version),
                    "--review-id", rev["review_id"],
                    "--evidence-digest", rev["evidence_digest"],
                    "--actor", "ceo",
                    "--reason", "Approved under explicit Herdr mock",
                    "--idempotency-key", "cli-hermetic-acc-1",
                ])
            self.assertEqual(rc2, 0, err2)
            assert isinstance(acc, dict)
            self.assertEqual(acc["task_status"], "done")
            self.assertEqual(acc["approver_identity"], f"ceo:{self.ceo_session_id}")
            mock_explicit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
