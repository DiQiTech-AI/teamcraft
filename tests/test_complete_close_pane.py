"""Tests for `teamctl complete/release --close-pane` and CEO idle-pane closure rules."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from teamcraft import domain, storage
from teamcraft.herdr_adapter import HerdrAdapter, HerdrError

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / ".agents" / "skills" / "teamcraft" / "scripts" / "teamctl.py"


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_close_pane_test", SCRIPT)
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


class HerdrAdapterClosePaneTests(unittest.TestCase):
    def test_close_pane_handles_json_and_empty_stdout(self) -> None:
        calls: list[list[str]] = []

        def runner_json(argv, timeout, accepted):
            calls.append(list(argv))
            return '{"ok": true}', "", 0

        adapter = HerdrAdapter(runner=runner_json)
        self.assertEqual(adapter.close_pane("w1:p2"), {"ok": True})
        self.assertEqual(calls[-1], ["herdr", "pane", "close", "w1:p2"])

        def runner_empty(argv, timeout, accepted):
            calls.append(list(argv))
            return "", "", 0

        adapter_empty = HerdrAdapter(runner=runner_empty)
        self.assertEqual(adapter_empty.close_pane("w1:p3"), {})
        self.assertEqual(calls[-1], ["herdr", "pane", "close", "w1:p3"])


class CompleteClosePaneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.teamctl = _load_teamctl()
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-close-pane-")
        self.root = Path(self.tmp.name).resolve()
        self.db_path = self.root / ".teamcraft" / "teamcraft.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        storage.migrate_to_head(self.db_path)
        self.conn = storage.connect(self.db_path)
        self.herdr_session = {"session": "default", "socket_path": "/tmp/herdr.sock"}
        self.project = domain.create_project(self.conn, "ClosePaneProj", str(self.root))
        with storage.transaction(self.conn) as tx:
            tx.execute(
                "INSERT INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-cp', ?, ?, 1000)",
                (str(self.root), json.dumps(self.herdr_session)),
            )

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def _seed_member(
        self,
        name: str,
        *,
        role: str = "developer",
        pane_id: str | None = "w6:p9",
        terminal_id: str | None = "term-9",
        ownership: list[str] | None = None,
    ) -> str:
        created = domain.create_task(self.conn, self.project.id, f"Task {name}")
        domain.recompute_ready(self.conn, self.project.id)
        task = domain.get_task(self.conn, created.id)
        attempt = domain.create_attempt(self.conn, task.id, expected_version=task.version)
        attempt = domain.transition_attempt(self.conn, attempt.id, "start")
        attempt = domain.transition_attempt(self.conn, attempt.id, "activated")
        with storage.transaction(self.conn) as tx:
            tx.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES (?, ?, 'resp', 'codex', 'do work', ?, 0, ?, 'w6:p1', ?, ?, NULL, '[]',"
                " NULL, 'right', 15000, 'prompt_submitted', 1, 'idle', NULL, ?, ?, NULL, 1, 1)",
                (
                    name,
                    role,
                    json.dumps(ownership if ownership is not None else ["src/a.py"]),
                    str(self.root),
                    pane_id,
                    terminal_id,
                    task.id,
                    attempt.id,
                ),
            )
        return task.id

    def test_complete_with_close_pane_closes_idle_worker_pane(self) -> None:
        self._seed_member("dev_idle", pane_id="w6:p9", terminal_id="term-9")
        fake_pane = {"pane_id": "w6:p9", "terminal_id": "term-9"}
        fake_agent = {
            "pane_id": "w6:p9",
            "terminal_id": "term-9",
            "name": "dev_idle",
            "agent": "codex",
            "agent_status": "idle",
        }
        adapter = mock.Mock()
        adapter.close_pane.return_value = {"ok": True}
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w6:p1"}, clear=False),
            mock.patch.object(self.teamctl, "require_herdr"),
            mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session),
            mock.patch.object(self.teamctl, "verify_recorded_occupant", return_value=(fake_pane, fake_agent)),
            mock.patch.object(self.teamctl, "_herdr_adapter", return_value=adapter),
        ):
            rc, out, err = _run_cli(
                self.teamctl,
                ["complete", "dev_idle", "--close-pane", "--cwd", str(self.root)],
            )
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["phase"], "completed")
        self.assertEqual(payload["ownership"], [])
        self.assertIs(payload["pane_closed"], True)
        adapter.close_pane.assert_called_once_with("w6:p9")

    def test_complete_close_pane_refuses_ceo_and_caller_own_pane(self) -> None:
        self._seed_member("ceo", role="ceo", pane_id="w6:p1", terminal_id="term-1", ownership=[])
        self._seed_member("dev_self", role="developer", pane_id="w6:p2", terminal_id="term-2")
        adapter = mock.Mock()
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w6:p2"}, clear=False),
            mock.patch.object(self.teamctl, "require_herdr"),
            mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session),
            mock.patch.object(self.teamctl, "_herdr_adapter", return_value=adapter),
        ):
            rc_ceo, _, err_ceo = _run_cli(
                self.teamctl,
                ["complete", "ceo", "--close-pane", "--cwd", str(self.root)],
            )
            self.assertEqual(rc_ceo, 1)
            self.assertIn("CEO", err_ceo)

            rc_self, _, err_self = _run_cli(
                self.teamctl,
                ["complete", "dev_self", "--close-pane", "--cwd", str(self.root)],
            )
            self.assertEqual(rc_self, 1)
            self.assertIn("caller's own pane", err_self)
        adapter.close_pane.assert_not_called()

    def test_complete_close_pane_refuses_working_worker_without_force(self) -> None:
        self._seed_member("dev_busy", pane_id="w6:p8", terminal_id="term-8")
        fake_pane = {"pane_id": "w6:p8", "terminal_id": "term-8"}
        fake_agent = {
            "pane_id": "w6:p8",
            "terminal_id": "term-8",
            "name": "dev_busy",
            "agent": "codex",
            "agent_status": "working",
        }
        adapter = mock.Mock()
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w6:p1"}, clear=False),
            mock.patch.object(self.teamctl, "require_herdr"),
            mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session),
            mock.patch.object(self.teamctl, "verify_recorded_occupant", return_value=(fake_pane, fake_agent)),
            mock.patch.object(self.teamctl, "_herdr_adapter", return_value=adapter),
        ):
            rc, _, err = _run_cli(
                self.teamctl,
                ["complete", "dev_busy", "--close-pane", "--cwd", str(self.root)],
            )
        self.assertEqual(rc, 1)
        self.assertIn("--force", err)
        adapter.close_pane.assert_not_called()

    def test_complete_close_pane_handles_absent_pane_and_close_error_gracefully(self) -> None:
        self._seed_member("dev_gone", pane_id="w6:p10", terminal_id="term-10")
        self._seed_member("dev_err", pane_id="w6:p11", terminal_id="term-11")
        adapter = mock.Mock()
        adapter.close_pane.side_effect = HerdrError("close_failed", "socket busy")
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w6:p1"}, clear=False),
            mock.patch.object(self.teamctl, "require_herdr"),
            mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session),
            mock.patch.object(self.teamctl, "verify_recorded_occupant", return_value=(None, None)),
            mock.patch.object(self.teamctl, "_herdr_adapter", return_value=adapter),
        ):
            rc, out, err = _run_cli(
                self.teamctl,
                ["complete", "dev_gone", "--close-pane", "--force", "--cwd", str(self.root)],
            )
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["phase"], "completed")
        self.assertIs(payload["pane_closed"], False)
        self.assertIs(payload["pane_already_absent"], True)
        adapter.close_pane.assert_not_called()

        fake_pane = {"pane_id": "w6:p11", "terminal_id": "term-11"}
        fake_agent = {
            "pane_id": "w6:p11",
            "terminal_id": "term-11",
            "name": "dev_err",
            "agent": "codex",
            "agent_status": "done",
        }
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w6:p1"}, clear=False),
            mock.patch.object(self.teamctl, "require_herdr"),
            mock.patch.object(self.teamctl, "current_session_identity", return_value=self.herdr_session),
            mock.patch.object(self.teamctl, "verify_recorded_occupant", return_value=(fake_pane, fake_agent)),
            mock.patch.object(self.teamctl, "_herdr_adapter", return_value=adapter),
        ):
            rc2, out2, err2 = _run_cli(
                self.teamctl,
                ["complete", "dev_err", "--close-pane", "--cwd", str(self.root)],
            )
        self.assertEqual(rc2, 0, err2)
        payload2 = json.loads(out2)
        self.assertEqual(payload2["phase"], "completed")
        self.assertIs(payload2["pane_closed"], False)
        self.assertIn("socket busy", payload2["pane_close_error"])

    def test_ceo_build_prompt_and_skill_include_close_pane_guidance(self) -> None:
        prompt = self.teamctl.build_prompt({
            "name": "ceo",
            "role": "ceo",
            "cwd": str(self.root),
            "responsibility": "Own delivery",
            "task": "Lead project",
            "ownership": [],
            "read_only": False,
        })
        self.assertIn("complete <member> --close-pane", prompt)
        ceo_skill = (REPO_ROOT / ".agents" / "skills" / "teamcraft-ceo" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("complete <member> --close-pane", ceo_skill)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
