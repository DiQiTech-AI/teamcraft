"""CLI tests for teamctl milestone commands, task-create --milestone-id, task-ready, and launch --milestone."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from teamcraft import domain, leader, milestones, storage

REPO_ROOT = Path(__file__).resolve().parent.parent
TEAMCTL_PATH = REPO_ROOT / ".agents" / "skills" / "teamcraft" / "scripts" / "teamctl.py"


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_milestones_under_test", TEAMCTL_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TeamctlMilestonesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.teamctl = _load_teamctl()

    def setUp(self) -> None:
        self.tempdir = TemporaryDirectory()
        self.root = Path(self.tempdir.name) / "proj"
        self.root.mkdir(parents=True)
        self.db_path = self.root / ".teamcraft" / "teamcraft.db"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _run(self, *argv: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = self.teamctl.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code) if isinstance(exc.code, int) else 1
        return code, stdout.getvalue(), stderr.getvalue()

    def _run_json(self, *argv: str) -> dict:
        code, out, err = self._run(*argv)
        self.assertEqual(code, 0, f"expected rc=0, got {code}; stdout={out!r}; stderr={err!r}")
        return json.loads(out)

    def _init_project(self) -> str:
        store = self.teamctl.StateStore(self.root)
        return store.ensure_project()

    def test_milestone_list_readonly_refuses_missing_db(self) -> None:
        # L01: milestone-list must fail clearly and NOT create .teamcraft or DB
        code, _out, err = self._run("milestone-list", "--cwd", str(self.root))
        self.assertNotEqual(code, 0)
        self.assertIn("no TeamCraft runtime database", err)
        self.assertFalse((self.root / ".teamcraft").exists())

    def test_milestone_crud_replay_conflict_and_table(self) -> None:
        # L02, L03, L04, L05
        self._init_project()

        # Create
        created = self._run_json(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Foundation",
            "--description", "Core & Query",
            "--status", "planned",
            "--position", "10",
            "--idempotency-key", "ms-c-1",
        )
        self.assertFalse(created["replayed"])
        self.assertEqual(created["state"], "confirmed")
        ms_id = created["milestone_id"]

        # Replay same key + same payload
        replayed = self._run_json(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Foundation",
            "--description", "Core & Query",
            "--status", "planned",
            "--position", "10",
            "--idempotency-key", "ms-c-1",
        )
        self.assertTrue(replayed["replayed"])
        self.assertEqual(replayed["milestone_id"], ms_id)

        # Same key + different payload -> rejected
        code, _out, _err = self._run(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Different",
            "--idempotency-key", "ms-c-1",
        )
        self.assertNotEqual(code, 0)

        # Update description to "" and position to 0
        updated = self._run_json(
            "milestone-update", "--cwd", str(self.root),
            "--milestone-id", ms_id,
            "--description", "",
            "--position", "0",
            "--status", "active",
            "--idempotency-key", "ms-u-1",
        )
        self.assertFalse(updated["replayed"])

        # Update with no fields -> rejected
        code, _out, _err = self._run(
            "milestone-update", "--cwd", str(self.root),
            "--milestone-id", ms_id,
            "--idempotency-key", "ms-u-empty",
        )
        self.assertNotEqual(code, 0)

        # Create second milestone + task, assign, reassign, unassign
        ms2 = self._run_json(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Delivery",
            "--position", "20",
            "--idempotency-key", "ms-c-2",
        )["milestone_id"]

        t1 = self._run_json(
            "task-create", "--cwd", str(self.root),
            "--title", "Task One",
            "--idempotency-key", "tc-1",
        )["task"]["task_id"]

        a1 = self._run_json(
            "milestone-assign", "--cwd", str(self.root),
            "--milestone-id", ms_id,
            "--task-id", t1,
            "--idempotency-key", "ma-1",
        )
        self.assertTrue(a1["changed"])

        # Same-milestone assign with new key -> changed=False (no duplicate event)
        a1_noop = self._run_json(
            "milestone-assign", "--cwd", str(self.root),
            "--milestone-id", ms_id,
            "--task-id", t1,
            "--idempotency-key", "ma-1-noop",
        )
        self.assertFalse(a1_noop["changed"])

        # Reassign to ms2
        a2 = self._run_json(
            "milestone-assign", "--cwd", str(self.root),
            "--milestone-id", ms2,
            "--task-id", t1,
            "--idempotency-key", "ma-2",
        )
        self.assertTrue(a2["changed"])

        # Stale unassign from ms_id -> rejected
        code, _out, _err = self._run(
            "milestone-unassign", "--cwd", str(self.root),
            "--milestone-id", ms_id,
            "--task-id", t1,
            "--idempotency-key", "mu-stale",
        )
        self.assertNotEqual(code, 0)

        # Unassign from ms2 -> changed=True
        u1 = self._run_json(
            "milestone-unassign", "--cwd", str(self.root),
            "--milestone-id", ms2,
            "--task-id", t1,
            "--idempotency-key", "mu-1",
        )
        self.assertTrue(u1["changed"])

        # Repeat unassign -> changed=False
        u2 = self._run_json(
            "milestone-unassign", "--cwd", str(self.root),
            "--milestone-id", ms2,
            "--task-id", t1,
            "--idempotency-key", "mu-2",
        )
        self.assertFalse(u2["changed"])

        # List JSON & table
        listed = self._run_json("milestone-list", "--cwd", str(self.root))
        self.assertEqual(listed["total"], 2)
        self.assertEqual(listed["summary"]["unassigned_count"], 1)
        code, table_out, _err = self._run(
            "milestone-list", "--cwd", str(self.root), "--format", "table", "--filter", "not-done",
        )
        self.assertEqual(code, 0)
        self.assertIn("PROJECT MILESTONES", table_out)
        self.assertIn("Foundation", table_out)

    def test_leader_lease_contention_blocks_milestone_write(self) -> None:
        # L06: busy leader lease prevents milestone write
        project_id = self._init_project()
        conn = storage.connect(self.db_path)
        try:
            leader.acquire_or_renew(
                conn, leader.project_scope(project_id), "foreign-holder", ttl_seconds=120,
            )
        finally:
            conn.close()

        code, _out, err = self._run(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Blocked Stage",
            "--idempotency-key", "ms-busy",
        )
        self.assertNotEqual(code, 0)
        self.assertIn("leader lease", err.lower())

    def test_task_create_with_milestone_and_atomic_rollback(self) -> None:
        # L07, L08, L09
        self._init_project()
        ms_id = self._run_json(
            "milestone-create", "--cwd", str(self.root),
            "--title", "Stage 1",
            "--idempotency-key", "ms-tc-1",
        )["milestone_id"]

        up = self._run_json(
            "task-create", "--cwd", str(self.root),
            "--title", "Upstream",
            "--milestone-id", ms_id,
            "--idempotency-key", "tc-up",
        )
        self.assertEqual(up["milestone_id"], ms_id)
        up_id = up["task"]["task_id"]

        down = self._run_json(
            "task-create", "--cwd", str(self.root),
            "--title", "Downstream",
            "--milestone-id", ms_id,
            "--depends-on", up_id,
            "--idempotency-key", "tc-down",
        )
        self.assertEqual(down["milestone_id"], ms_id)
        self.assertEqual(down["dependencies"], [up_id])

        # Invalid dependency rolls back task creation AND milestone assignment
        code, _out, _err = self._run(
            "task-create", "--cwd", str(self.root),
            "--title", "Should Rollback",
            "--milestone-id", ms_id,
            "--depends-on", "nonexistent-task-id",
            "--idempotency-key", "tc-bad-dep",
        )
        self.assertNotEqual(code, 0)

        # Invalid milestone rolls back task creation
        code, _out, _err = self._run(
            "task-create", "--cwd", str(self.root),
            "--title", "Should Also Rollback",
            "--milestone-id", "nonexistent-milestone",
            "--idempotency-key", "tc-bad-ms",
        )
        self.assertNotEqual(code, 0)

        # Verify only 2 tasks exist and zero members/attempts
        conn = storage.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM members").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
        finally:
            conn.close()

    def test_task_ready_checks_dependencies_version_and_status(self) -> None:
        # L10
        self._init_project()
        up = self._run_json(
            "task-create", "--cwd", str(self.root),
            "--title", "Upstream",
            "--idempotency-key", "tr-up",
        )["task"]
        down = self._run_json(
            "task-create", "--cwd", str(self.root),
            "--title", "Downstream",
            "--depends-on", up["task_id"],
            "--idempotency-key", "tr-down",
        )["task"]

        # Downstream cannot become ready while upstream is not done
        code, _out, err = self._run(
            "task-ready", "--cwd", str(self.root),
            "--task-id", down["task_id"],
            "--expected-version", str(down["version"]),
            "--idempotency-key", "tr-down-fail",
        )
        self.assertNotEqual(code, 0)
        self.assertIn(up["task_id"], err)

        # Upstream has no deps -> transitions pending -> ready
        r1 = self._run_json(
            "task-ready", "--cwd", str(self.root),
            "--task-id", up["task_id"],
            "--expected-version", str(up["version"]),
            "--idempotency-key", "tr-up-ok",
        )
        self.assertTrue(r1["changed"])
        self.assertEqual(r1["status"], "ready")

        # Already ready -> no-op with updated version
        r2 = self._run_json(
            "task-ready", "--cwd", str(self.root),
            "--task-id", up["task_id"],
            "--expected-version", str(r1["version"]),
            "--idempotency-key", "tr-up-noop",
        )
        self.assertFalse(r2["changed"])
        self.assertEqual(r2["status"], "ready")

        # Stale version -> rejected
        code, _out, _err = self._run(
            "task-ready", "--cwd", str(self.root),
            "--task-id", up["task_id"],
            "--expected-version", "0",
            "--idempotency-key", "tr-up-stale",
        )
        self.assertNotEqual(code, 0)

    def test_launch_milestone_conflicts_and_preflight_zero_splits(self) -> None:
        # L12, L15
        self._init_project()

        socket_path = str(Path(self.tempdir.name) / "herdr-test.sock")
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1", "HERDR_SOCKET_PATH": socket_path}):
            # Combining --milestone and --scheduled-task-id is rejected immediately
            code, _out, err = self._run(
                "launch", "--cwd", str(self.root),
                "--role", "developer",
                "--name", "dev_a",
                "--route",
                "--scheduled-task-id", "task-123",
                "--milestone", "ms-123",
            )
            self.assertNotEqual(code, 0)
            self.assertIn("--scheduled-task-id", err)

            # Invalid milestone on ordinary launch fails BEFORE split_for_member is ever called
            with mock.patch.object(self.teamctl, "split_for_member") as split_mock:
                code, _out, err = self._run(
                    "launch", "--cwd", str(self.root),
                    "--role", "developer",
                    "--kind", "codex",
                    "--name", "dev_b",
                    "--ownership", "teamcraft/query.py",
                    "--milestone", "ms-does-not-exist",
                    "--task", "Work on query",
                )
                self.assertNotEqual(code, 0)
                self.assertIn("milestone", err.lower())
                split_mock.assert_not_called()

    def test_reserve_member_assigns_milestone_atomically(self) -> None:
        # L13, L14: reserve_member binds milestone in same tx; invalid milestone rolls back member+task
        project_id = self._init_project()
        conn = storage.connect(self.db_path)
        try:
            ms = milestones.create_milestone(conn, project_id, "Exec Stage", position=10)
        finally:
            conn.close()

        store = self.teamctl.StateStore(self.root)
        session = {"session_id": "sess-1", "tab_id": "tab-1", "pane_id": "pane-0"}
        member_bad = {
            "name": "dev_fail", "role": "developer", "responsibility": "impl",
            "kind": "codex", "task": "Do work", "ownership": ["a.py"],
            "read_only": False, "cwd": str(self.root),
            "from_pane_id": "pane-0", "pane_id": None, "terminal_id": None,
            "agent_session": None, "agent_args": [], "opencode_config_content": None,
            "direction": "right", "start_timeout_ms": 1000,
            "phase": "reserved", "prompt_may_have_been_delivered": False,
            "live_state": "missing", "created_at": 1.0, "updated_at": 1.0, "error": None,
        }
        lease = store.acquire_lease("dev_fail", 60)
        try:
            with self.assertRaises(self.teamctl.TeamctlError):
                self.teamctl.reserve_member(
                    store, session, member_bad, lease=lease, milestone_id="ms-bad",
                )
        finally:
            store.release_lease(lease)

        # Verify rollback: zero tasks, zero members
        conn = storage.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM members").fetchone()[0], 0)
        finally:
            conn.close()

        # Valid milestone binds atomically
        member_ok = dict(member_bad, name="dev_ok")
        lease2 = store.acquire_lease("dev_ok", 60)
        try:
            self.teamctl.reserve_member(
                store, session, member_ok, lease=lease2, milestone_id=ms.id,
            )
        finally:
            store.release_lease(lease2)

        conn = storage.connect(self.db_path)
        try:
            row = conn.execute("SELECT task_id FROM members WHERE name = 'dev_ok'").fetchone()
            self.assertIsNotNone(row)
            task_id = str(row[0])
            self.assertEqual(milestones.current_task_milestone(conn, project_id, task_id), ms.id)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
