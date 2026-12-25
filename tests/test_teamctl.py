"""M3-04 CLI/API parity tests for teamctl.py.

The point of the M3-04 command API is that every applied effect is a Core
fact — the CLI and the HTTP surface must therefore drive the SAME transitions
against the SAME durable state.  These tests execute the real teamctl script
(no fakes around Core) inside a temporary project root and assert that what it
writes is exactly what :mod:`teamcraft.domain`/:mod:`teamcraft.scheduler`
define, with the same idempotency, versioning, refusal, and lease-free gate
semantics the /api/v1 routes guarantee (those routes are pinned in
``tests/test_api_m304.py``; here the CLI side faces the same core facts).
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from teamcraft import (
    domain,
    fresh_start,
    runtime_adapter,
    scheduler,
    storage,
)

SCRIPT = (Path(__file__).resolve().parents[1]
          / ".agents/skills/teamcraft/scripts/teamctl.py")


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_m304_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEAMCTL = _load_teamctl()


class TeamctlParityTests(unittest.TestCase):
    """task-pause / task-resume / task-policy / scheduler gate, CLI side."""

    def setUp(self) -> None:
        # canonicalized like the CLI resolves it (macOS /var -> /private/var)
        self.root = str(Path(tempfile.mkdtemp(prefix="tc-teamctl-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = Path(self.root) / ".teamcraft" / "teamcraft.db"

    # -- helpers -----------------------------------------------------------

    def core(self):
        return storage.connect(str(self.db_path))

    def run_cli(self, argv: list[str]) -> tuple[int, dict | str, str]:
        """Run teamctl.main; returns (exit_code, stdout_json_or_raw, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = TEAMCTL.main(argv + ["--cwd", self.root])
            except SystemExit as exc:  # argparse refusal (bad choices etc.)
                code = int(exc.code or 0)
        raw = out.getvalue().strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
        return code, parsed, err.getvalue()

    def make_task(self, title: str) -> tuple[str, int, str]:
        """Seed (task_id, current_version, project_id) the core way.

        A fresh Task starts ``pending``; :func:`domain.recompute_ready` moves
        it to ``ready`` exactly like the dispatcher does, so parity assertions
        run against the same derived facts the runtime would see.
        """
        conn = self.core()
        try:
            project_id = runtime_adapter.ensure_project(conn, self.root)
            task = domain.create_task(conn, project_id, title)
            domain.recompute_ready(conn, project_id)
            current = domain.get_task(conn, task.id)
            self.assertEqual(current.status, "ready")
            return task.id, current.version, project_id
        finally:
            conn.close()

    def command_rows(self) -> list[tuple]:
        conn = self.core()
        try:
            return [
                (str(r[0]), str(r[1]), str(r[2]))
                for r in conn.execute(
                    "SELECT id, kind, state FROM commands ORDER BY requested_at, id"
                ).fetchall()
            ]
        finally:
            conn.close()

    def lease_rows(self) -> int:
        conn = self.core()
        try:
            return int(conn.execute(
                "SELECT COUNT(*) FROM leader_lease").fetchone()[0])
        finally:
            conn.close()

    # -- task pause / resume ----------------------------------------------

    def test_pause_resume_apply_replay_and_rederive_ready(self) -> None:
        task_id, version, _ = self.make_task("gate-me")
        self.assertEqual(version, 1)  # pending -> ready bumped once

        code, out, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "1",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-p"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution"], "applied")
        self.assertEqual(out["kind"], "task.pause")
        self.assertEqual(out["state"], "confirmed")
        self.assertEqual(out["paused"], True)
        self.assertEqual(out["version"], 2)
        self.assertFalse(out["replayed"])

        conn = self.core()
        try:
            task = domain.get_task(conn, task_id)
            self.assertTrue(bool(task.paused))
            self.assertEqual(task.version, 2)
            kinds = [str(r[0]) for r in conn.execute(
                "SELECT DISTINCT kind FROM events WHERE task_id = ?",
                (task_id,)).fetchall()]
            self.assertIn("task.paused", kinds)
            result = conn.execute(
                "SELECT result_json FROM commands WHERE id = ?",
                (out["command_id"],)).fetchone()
            payload = json.loads(str(result[0]))
            self.assertEqual(payload["task_id"], task_id)
            self.assertTrue(payload["paused"])
        finally:
            conn.close()

        # replay: same key + identical args -> labelled no-op, one row only.
        rows_before = self.command_rows()
        code, replay, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "1",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-p"])
        self.assertEqual(code, 0, err)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["command_id"], out["command_id"])
        self.assertEqual(self.command_rows(), rows_before)

        # resume re-derives READY from dependency facts (no deps -> ready).
        code, out2, err = self.run_cli([
            "task-resume", "--task-id", task_id, "--expected-version", "2",
            "--actor", "cli", "--reason", "go", "--idempotency-key", "cli-r"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out2["kind"], "task.resume")
        self.assertEqual(out2["state"], "confirmed")
        self.assertEqual(out2["paused"], False)
        conn = self.core()
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual((task.status, task.paused, task.version),
                             ("ready", False, 3))
        finally:
            conn.close()

    def test_cli_pause_gates_the_same_core_surfaces_as_the_api(self) -> None:
        task_id, version, project_id = self.make_task("dispatch-gate")
        conn = self.core()
        try:
            # unpaused: the planner sees it (task with no deps is ready).
            self.assertIn(task_id, [t.id for t in domain.ready_queue(conn, project_id)])
        finally:
            conn.close()

        code, _, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", str(version),
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-g"])
        self.assertEqual(code, 0, err)

        conn = self.core()
        try:
            # the SAME gates the API route relies on now refuse the task:
            self.assertNotIn(task_id,
                            [t.id for t in domain.ready_queue(conn, project_id)])
            with self.assertRaises(Exception) as ctx:
                domain.create_attempt(conn, task_id, expected_version=version + 1)
            self.assertEqual(getattr(ctx.exception, "reason_code", None),
                             "TASK_PAUSED")
        finally:
            conn.close()

    def test_refusals_exit_nonzero_without_residue(self) -> None:
        task_id, version, _ = self.make_task("refusals")
        code, _, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "1",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-rf"])
        self.assertEqual(code, 0, err)
        rows_before = self.command_rows()

        # stale version -> Core CAS gate refuses, exit 1, nothing added.
        code, raw, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "0",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-rf2"])
        self.assertEqual(code, 1)
        # the durable command bound task_version 0; the claim re-checks the
        # evidence under the write lock and refuses (nothing is executed).
        self.assertIn("evidence_stale", err.lower())
        # already paused under a fresh key -> TASK_ALREADY_PAUSED refusal.
        code, raw, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "2",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-rf3"])
        self.assertEqual(code, 1)
        self.assertIn("TASK_ALREADY_PAUSED", err)
        # same key, different content -> idempotency conflict.
        code, raw, err = self.run_cli([
            "task-resume", "--task-id", task_id, "--expected-version", "1",
            "--actor", "cli", "--reason", "changed", "--idempotency-key", "cli-rf"])
        self.assertEqual(code, 1)
        self.assertEqual(self.command_rows(), rows_before)
        conn = self.core()
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual((bool(task.paused), task.version), (True, 2))
        finally:
            conn.close()

    # -- execution policy --------------------------------------------------

    def test_policy_applies_mirrors_and_replays(self) -> None:
        task_id, version, _ = self.make_task("policy")
        code, out, err = self.run_cli([
            "task-policy", "--task-id", task_id, "--expected-version", "1",
            "--delivery", "local_only", "--timeout-seconds", "900",
            "--max-attempts", "5", "--idempotency-key", "cli-pol"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["kind"], "task.policy_update")
        self.assertEqual(out["state"], "confirmed")
        self.assertEqual(out["policy"],
                         {"delivery": "local_only",
                          "timeout_seconds": 900, "max_attempts": 5})
        conn = self.core()
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual(task.max_attempts, 5)  # enforced-column mirror
            self.assertEqual(json.loads(task.execution_policy_json),
                             {"delivery": "local_only",
                              "timeout_seconds": 900, "max_attempts": 5})
            kinds = [str(r[0]) for r in conn.execute(
                "SELECT DISTINCT kind FROM events WHERE task_id = ?",
                (task_id,)).fetchall()]
            self.assertIn("task.policy_updated", kinds)
        finally:
            conn.close()

        code, replay, err = self.run_cli([
            "task-policy", "--task-id", task_id, "--expected-version", "1",
            "--delivery", "local_only", "--timeout-seconds", "900",
            "--max-attempts", "5", "--idempotency-key", "cli-pol"])
        self.assertEqual(code, 0, err)
        self.assertTrue(replay["replayed"])

        # the closed delivery set: argparse refuses "worktree" up front and
        # core would refuse it too; either way nothing persists.
        code, _, _ = self.run_cli([
            "task-policy", "--task-id", task_id, "--expected-version", "1",
            "--delivery", "worktree", "--idempotency-key", "cli-pol-bad"])
        self.assertEqual(code, 2)
        conn = self.core()
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual(json.loads(task.execution_policy_json),
                             {"delivery": "local_only",
                              "timeout_seconds": 900, "max_attempts": 5})
        finally:
            conn.close()

    def test_policy_out_of_range_refused_without_residue(self) -> None:
        task_id, version, _ = self.make_task("policy-range")
        rows_before = self.command_rows()
        code, _, err = self.run_cli([
            "task-policy", "--task-id", task_id, "--expected-version", "1",
            "--timeout-seconds", "0", "--idempotency-key", "cli-pol-oor"])
        self.assertEqual(code, 1)
        self.assertEqual(self.command_rows(), rows_before)
        conn = self.core()
        try:
            self.assertEqual(
                json.loads(domain.get_task(conn, task_id).execution_policy_json),
                {})
        finally:
            conn.close()

    # -- scheduler dispatch gate -------------------------------------------

    def test_scheduler_gate_persists_plan_and_stays_lease_free(self) -> None:
        task_id, version, project_id = self.make_task("sched-gate")

        code, out, err = self.run_cli([
            "scheduler-pause", "--actor", "ops", "--reason", "freeze",
            "--idempotency-key", "cli-sp"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["kind"], "scheduler.pause")
        self.assertEqual(out["state"], "confirmed")
        self.assertEqual(out["paused"], True)
        self.assertEqual(out["version"], 1)
        self.assertEqual(out["project_id"], project_id)

        conn = self.core()
        try:
            plan = scheduler.plan(conn, project_id, concurrency_limit=1)
            self.assertEqual(plan.selected_task_ids, ())
            self.assertIn(
                scheduler.DeferredTask(task_id, "scheduler_paused"),
                plan.deferred,
            )
        finally:
            conn.close()
        # lease-free by construction: the gate never touches leader_lease.
        self.assertEqual(self.lease_rows(), 0)

        code, out2, err = self.run_cli([
            "scheduler-resume", "--actor", "ops", "--reason", "thaw",
            "--idempotency-key", "cli-sr"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out2["paused"], False)
        self.assertEqual(out2["version"], 2)
        conn = self.core()
        try:
            plan = scheduler.plan(conn, project_id, concurrency_limit=1)
            self.assertIn(task_id, plan.selected_task_ids)
        finally:
            conn.close()
        self.assertEqual(self.lease_rows(), 0)

    def test_cross_surface_single_source_of_truth(self) -> None:
        """CLI writes are plain Core facts: core sees them and can invert."""
        task_id, version, project_id = self.make_task("cross")
        code, _, err = self.run_cli([
            "task-pause", "--task-id", task_id, "--expected-version", "1",
            "--actor", "cli", "--reason", "hold", "--idempotency-key", "cli-x"])
        self.assertEqual(code, 0, err)
        conn = self.core()
        try:
            # Core-side read AND core-side resume see the CLI's write.
            self.assertTrue(bool(domain.get_task(conn, task_id).paused))
            resumed = domain.resume_task(conn, task_id, expected_version=2,
                                        actor="core", reason="same plane")
            self.assertEqual((resumed.status, bool(resumed.paused)),
                             ("ready", False))
        finally:
            conn.close()


    # -- M3-04 CLI/API parity: create/edit/priority/dependencies/wake -------

    def test_create_task_applies_replays_and_is_traceable(self) -> None:
        code, out, err = self.run_cli([
            "create-task", "--title", "cli parity", "--description", "d",
            "--kind", "scout", "--priority", "61", "--risk", "high",
            "--max-attempts", "2", "--acceptance", "ac1",
            "--ownership", "src/**", "--idempotency-key", "cli-ct"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution"], "applied")
        self.assertEqual(out["kind"], "task.create")
        self.assertEqual(out["state"], "confirmed")
        task = out["task"]
        self.assertEqual(task["title"], "cli parity")
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["version"], 0)
        self.assertEqual(task["priority"], 61)
        conn = self.core()
        try:
            live = domain.get_task(conn, task["task_id"])
            self.assertEqual((live.kind, live.risk, live.max_attempts),
                             ("scout", "high", 2))
            self.assertEqual(json.loads(live.acceptance_json), ["ac1"])
            self.assertEqual(json.loads(live.ownership_json), ["src/**"])
        finally:
            conn.close()
        code, replay, err = self.run_cli([
            "create-task", "--title", "cli parity", "--description", "d",
            "--kind", "scout", "--priority", "61", "--risk", "high",
            "--max-attempts", "2", "--acceptance", "ac1",
            "--ownership", "src/**", "--idempotency-key", "cli-ct"])
        self.assertEqual(code, 0, err)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["command_id"], out["command_id"])

    def test_dependencies_atomic_at_create_and_editable_after(self) -> None:
        code, up, err = self.run_cli([
            "create-task", "--title", "upstream", "--idempotency-key", "cli-up"])
        self.assertEqual(code, 0, err)
        up_id = up["task"]["task_id"]
        code, out, err = self.run_cli([
            "create-task", "--title", "downstream", "--depends-on", up_id,
            "--idempotency-key", "cli-dn"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["dependencies"], [up_id])
        task_id = out["task"]["task_id"]
        self.assertEqual(out["task"]["version"], 1)  # edge bump at creation

        code, rem, err = self.run_cli([
            "remove-dependency", "--task-id", task_id, "--depends-on-id", up_id,
            "--expected-version", "1", "--idempotency-key", "cli-rm"])
        self.assertEqual(code, 0, err)
        self.assertTrue(rem["removed"])
        self.assertEqual(rem["task"]["version"], 2)
        replay = self.run_cli([
            "remove-dependency", "--task-id", task_id, "--depends-on-id", up_id,
            "--expected-version", "1", "--idempotency-key", "cli-rm"])[1]
        self.assertTrue(replay["replayed"])

        code, add, err = self.run_cli([
            "add-dependency", "--task-id", task_id, "--depends-on-id", up_id,
            "--expected-version", "2", "--idempotency-key", "cli-add"])
        self.assertEqual(code, 0, err)
        self.assertTrue(add["added"])
        # a self-edge is refused by Core's cycle rule, nothing persisted
        rows_before = self.command_rows()
        code, _, err = self.run_cli([
            "add-dependency", "--task-id", task_id, "--depends-on-id", task_id,
            "--expected-version", "3", "--idempotency-key", "cli-self"])
        self.assertEqual(code, 1)
        self.assertEqual(self.command_rows(), rows_before)

    def test_edit_and_set_priority_are_the_same_conversion(self) -> None:
        task_id, version, _ = self.make_task("priority-parity")
        code, out, err = self.run_cli([
            "edit-task", "--task-id", task_id,
            "--expected-version", str(version), "--priority", "77",
            "--idempotency-key", "cli-pri1"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["kind"], "task.update")
        self.assertEqual(out["evidence"],
                         {"previous_version": version, "version": version + 1})
        code, out2, err = self.run_cli([
            "set-priority", "--task-id", task_id,
            "--expected-version", str(version + 1), "--priority", "42",
            "--idempotency-key", "cli-pri2"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out2["kind"], "task.update")
        conn = self.core()
        try:
            self.assertEqual(domain.get_task(conn, task_id).priority, 42)
        finally:
            conn.close()
        # stale version refuses with exit 1 and zero residue
        rows_before = self.command_rows()
        code, _, err = self.run_cli([
            "set-priority", "--task-id", task_id,
            "--expected-version", str(version + 1), "--priority", "9",
            "--idempotency-key", "cli-pri-stale"])
        self.assertEqual(code, 1)
        self.assertEqual(self.command_rows(), rows_before)
        # aliases resolve to the same handler
        parser = TEAMCTL.build_parser()
        args = parser.parse_args(["task-create", "--title", "x",
                                  "--idempotency-key", "k"])
        self.assertIs(args.handler, TEAMCTL.create_task)
        args = parser.parse_args(["dependency-add", "--task-id", "t",
                                  "--depends-on-id", "d",
                                  "--expected-version", "0",
                                  "--idempotency-key", "k"])
        self.assertIs(args.handler, TEAMCTL.add_dependency)

    def test_wake_request_queued_replayed_and_project_traceable(self) -> None:
        task_id, version, project_id = self.make_task("wake-target")
        code, out, err = self.run_cli([
            "wake-request", "--actor", "operator", "--reason", "please look",
            "--task-id", task_id, "--expected-task-version", str(version),
            "--idempotency-key", "cli-wake"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution"], "queued")
        self.assertEqual(out["kind"], "ceo.wake_request")
        self.assertEqual(out["state"], "pending")
        self.assertIsNotNone(out["expires_at"])
        self.assertEqual(out["project_id"], project_id)
        code, replay, err = self.run_cli([
            "wake-request", "--actor", "operator", "--reason", "please look",
            "--task-id", task_id, "--expected-task-version", str(version),
            "--idempotency-key", "cli-wake"])
        self.assertEqual(code, 0, err)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["command_id"], out["command_id"])
        # task binding must be given as a pair
        code, _, err = self.run_cli([
            "wake-request", "--actor", "a", "--reason", "r",
            "--task-id", task_id, "--idempotency-key", "cli-wake-bad"])
        self.assertEqual(code, 1)
        conn = self.core()
        try:
            orphan = int(conn.execute(
                "SELECT COUNT(*) FROM events WHERE project_id IS NULL"
                " AND (kind LIKE 'command.%' OR kind = 'ceo.wake_requested')"
            ).fetchone()[0])
            self.assertEqual(orphan, 0)
        finally:
            conn.close()

    def test_cli_command_events_are_all_project_traceable(self) -> None:
        """EV-LINK-PROJ, CLI side: no command event orphaned from its project."""
        code, out, err = self.run_cli([
            "create-task", "--title", "trace sweep", "--acceptance", "ac",
            "--ownership", "src/api/**", "--idempotency-key", "cli-ts-a"])
        self.assertEqual(code, 0, err)
        task_id = out["task"]["task_id"]
        self.assertEqual(self.run_cli([
            "edit-task", "--task-id", task_id, "--expected-version", "0",
            "--title", "renamed", "--idempotency-key", "cli-ts-b"])[0], 0)
        self.assertEqual(self.run_cli([
            "scheduler-pause", "--actor", "ops", "--reason", "freeze",
            "--idempotency-key", "cli-ts-c"])[0], 0)
        self.assertEqual(self.run_cli([
            "scheduler-resume", "--actor", "ops", "--reason", "thaw",
            "--idempotency-key", "cli-ts-d"])[0], 0)
        self.assertEqual(self.run_cli([
            "wake-request", "--actor", "op", "--reason", "look",
            "--idempotency-key", "cli-ts-e"])[0], 0)
        conn = self.core()
        try:
            total, nulls = conn.execute(
                "SELECT COUNT(*),"
                " SUM(CASE WHEN project_id IS NULL THEN 1 ELSE 0 END)"
                " FROM events WHERE kind LIKE 'command.%'").fetchone()
        finally:
            conn.close()
        # create(3) + edit(3) + scheduler pause/resume(6) + wake(1)
        self.assertGreaterEqual(int(total), 13)  # sweep really produced traffic
        self.assertEqual(int(nulls), 0)


class TeamctlOpenCodeLaunchTests(unittest.TestCase):
    """Regression coverage for OpenCode's interactive launch boundary."""

    def test_opencode_model_is_configured_for_the_selected_role(self) -> None:
        root = Path(__file__).resolve().parents[1]
        with mock.patch.dict("os.environ", {"OPENCODE_CONFIG_CONTENT": "{}"},
                             clear=False):
            raw = TEAMCTL.opencode_config_content(
                root, "developer", model="deepseek/deepseek-flash"
            )
        config = json.loads(raw)
        self.assertEqual(config["default_agent"], "herdr-developer")
        self.assertEqual(config["model"], "deepseek/deepseek-flash")
        self.assertEqual(
            config["agents"]["herdr-developer"]["model"],
            "deepseek/deepseek-flash",
        )

    def test_start_retries_only_an_explicit_busy_response(self) -> None:
        member = {
            "name": "dev", "kind": "opencode", "pane_id": "w1:p2",
            "terminal_id": "term-2", "start_timeout_ms": 30_000,
        }
        busy = TEAMCTL.HerdrCommandError(
            ["herdr"], 1, '{"error":{"code":"agent_pane_busy"}}',
        )
        for error, expected_calls in [(busy, 2), (TEAMCTL.CommandTimeout(["herdr"], 1), 1)]:
            with self.subTest(error=error):
                store = mock.Mock()
                adapter = mock.Mock()
                adapter.start_agent.side_effect = [error, None]
                adapter.get_pane.return_value = {"terminal_id": "term-2"}
                adapter.get_agent.return_value = {
                    "pane_id": "w1:p2", "terminal_id": "term-2", "agent_status": "idle",
                }
                with (
                    mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter),
                    mock.patch.object(TEAMCTL, "update_member"),
                    mock.patch.object(TEAMCTL, "wait_for_shell_pane") as wait_for_shell,
                    mock.patch.object(TEAMCTL.time, "sleep"),
                ):
                    if error is busy:
                        TEAMCTL.start_member(member, store, {}, lease=mock.Mock())
                        wait_for_shell.assert_called_once()
                        store.stage_unknown.assert_not_called()
                    else:
                        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "ambiguous"):
                            TEAMCTL.start_member(member, store, {}, lease=mock.Mock())
                        wait_for_shell.assert_not_called()
                        store.stage_unknown.assert_called_once()
                self.assertEqual(adapter.start_agent.call_count, expected_calls)
                self.assertEqual(store.admit_effect.call_count, expected_calls)
                store.stage_claim.assert_called_once()

    def test_shell_readiness_waits_without_starting_an_agent(self) -> None:
        unavailable = {"result": {"process_info": {
            "shell_pid": 10,
            "foreground_processes": [{"pid": 22, "name": "zsh"}],
        }}}
        ready = {"result": {"process_info": {
            "shell_pid": 10,
            "foreground_processes": [{"pid": 10, "name": "zsh"}],
        }}}
        adapter = mock.Mock()
        adapter.process_info.side_effect = [unavailable, ready]
        with mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter), \
                mock.patch.object(TEAMCTL.time, "sleep") as sleep:
            TEAMCTL.wait_for_shell_pane("w1:p2", 30_000)
        self.assertEqual(adapter.process_info.call_count, 2)
        sleep.assert_called_once()

    def test_shell_readiness_deadline_does_not_start_an_agent(self) -> None:
        unavailable = {"result": {"process_info": {
            "shell_pid": 10,
            "foreground_processes": [{"pid": 22, "name": "zsh"}],
        }}}
        adapter = mock.Mock()
        adapter.process_info.return_value = unavailable
        with mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter), \
                mock.patch.object(TEAMCTL.time, "monotonic", side_effect=[0.0, 11.0]), \
                mock.patch.object(TEAMCTL.time, "sleep") as sleep:
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "available shell"):
                TEAMCTL.wait_for_shell_pane("w1:p2", 30_000)
        self.assertEqual(adapter.process_info.call_count, 1)
        sleep.assert_not_called()

    def test_opencode_core_preflight_precedes_worker_effects(self) -> None:
        member = {"role": "developer", "kind": "opencode"}
        with mock.patch.object(runtime_adapter, "record_worker_native", None):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft Core"):
                TEAMCTL.split_for_member(member, mock.Mock(), {})
        with mock.patch.object(runtime_adapter.harness_usage, "valid_native", None):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft Core"):
                TEAMCTL.split_for_member(member, mock.Mock(), {})

    def test_opencode_target_rejects_agent_or_pane_coordinate_conflicts(self) -> None:
        member = {"name": "dev", "kind": "opencode", "pane_id": "p1",
                  "terminal_id": "t1"}
        valid = {"name": "dev", "agent": "opencode", "pane_id": "p1",
                 "terminal_id": "t1"}
        self.assertTrue(TEAMCTL._worker_target(member, valid, dict(valid)))
        for changed in ({"agent": "codex"}, {"terminal_id": "t2"},
                        {"pane_id": "p2"}):
            with self.subTest(changed=changed):
                conflicting = dict(valid, **changed)
                with self.assertRaises(ValueError):
                    TEAMCTL._worker_target(member, conflicting, dict(valid))


class WorkerLaunchMixin:
    def _launch(self, *, kind="codex", extra=(), wait=False, after=None,
                start=None, before=None, expected=0, opencode_version="1.0"):
        from test_b3_cloud_transport import FakeHerdr, PollClock
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = str(Path(folder.name).resolve())
        fresh_start.initialize_project_root(self.root)
        if kind == "opencode":
            profile = Path(self.root) / ".opencode" / "agents" / "herdr-developer.md"
            profile.parent.mkdir(parents=True)
            profile.write_text("# isolated test profile\n", encoding="utf-8")
        if "--route" in extra:
            from teamcraft import dispatch_routing, providers
            store = TEAMCTL.StateStore(Path(self.root))
            project_id = store.ensure_project()
            catalog = Path(self.root) / ".teamcraft" / dispatch_routing.CATALOG_FILENAME
            catalog.write_text(json.dumps([dict(harness="opencode", provider="qwen4",
                model="Qwen4-35B-A3B", locality="local", assurance=2, cost_rank=0)]))
            now = datetime.now(timezone.utc)
            with contextlib.closing(store._connect()) as conn:
                for entity, name, version, models, discovery, capabilities in (
                        ("harness", "opencode", opencode_version, (), {"skill_rules": "supported"}, {}),
                        ("provider", "qwen4", "1.0", ("Qwen4-35B-A3B",), {},
                         {"inference_request": "supported"})):
                    providers.record_capability_probe(conn, project_id, providers.CapabilitySnapshot(
                        entity, name, version, None, models, discovery, capabilities,
                        "healthy", "ok", "test", now.isoformat(),
                        (now + timedelta(minutes=5)).isoformat()))
        self.fake = fake = FakeHerdr()
        self.timer = PollClock()
        def started():
            fake.agents["dev"].update(agent_session=start)
            if before:
                before(fake)
        fake.after["start"] = started
        if after:
            fake.after["prompt"] = lambda: after(fake, fake.agents["dev"])
        for patch in (
                mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=fake),
                mock.patch.object(TEAMCTL, "time", self.timer),
                mock.patch.object(TEAMCTL, "require_herdr"),
                mock.patch.object(TEAMCTL, "set_member_pane_label"),
                mock.patch.object(TEAMCTL, "preflight_kind"),
                mock.patch.object(TEAMCTL.StateStore, "require_ceo_initialized"),
                mock.patch.object(TEAMCTL, "current_session_identity", return_value={"socket_path": "/fake"})):
            patch.start()
            self.addCleanup(patch.stop)
        args = ["launch", "--role", "developer", "--kind", kind, "--name", "dev",
                "--read-only", "--task", "look", "--cwd", self.root, *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(TEAMCTL.main(args + (["--wait"] if wait else [])), expected, err.getvalue())
        self.assertNotIn("DO_NOT_LOG", err.getvalue())
        self.conn = storage.connect(Path(self.root) / ".teamcraft/teamcraft.db")
        self.addCleanup(self.conn.close)
        return runtime_adapter.team_view(self.conn)["members"]["dev"]


class WorkerNativeCliTests(WorkerLaunchMixin, unittest.TestCase):
    """Worker-native polling reads the exact requested Herdr targets."""

    def test_worker_native_poll_uses_agent_and_pane_get_with_remaining_timeout(self):
        member = {"name": "dev", "kind": "codex", "pane_id": "p1",
                  "terminal_id": "t1", "session_id": "team-session"}
        store = mock.Mock()
        store.read_unlocked.return_value = {"herdr_session": {"socket": "s1"}}
        adapter = mock.Mock()
        agent = {"name": "dev", "agent": "codex", "pane_id": "p1",
                 "terminal_id": "t1", "agent_session": {
                     "kind": "native", "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                     "source": "herdr:codex"}}
        pane = {"pane_id": "p1", "terminal_id": "t1"}
        adapter.request.side_effect = [
            {"result": {"agent": agent}}, {"result": {"pane": pane}}]
        adapter.agent.side_effect = lambda payload: payload["result"]["agent"]
        adapter.pane.side_effect = lambda payload: payload["result"]["pane"]
        with mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter), \
                mock.patch.object(TEAMCTL, "current_session_identity", return_value={"socket": "s1"}), \
                mock.patch.object(TEAMCTL, "_worker_session", side_effect=[agent["agent_session"], None]), \
                mock.patch.object(TEAMCTL.time, "monotonic", side_effect=[0.0, 0.0, 0.0, 0.0]):
            outcome, clean = TEAMCTL._poll_worker(store, member, 1.0)
        self.assertEqual(outcome, "verified")
        self.assertEqual(clean["agent_session"]["value"], agent["agent_session"]["value"])
        self.assertEqual(adapter.request.call_args_list[0].args[0], ["agent", "get", "dev"])
        self.assertEqual(adapter.request.call_args_list[1].args[0], ["pane", "get", "p1"])

    def _delayed(self, wait):
        value = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        def delayed(fake, agent):
            missing = dict(agent)
            missing.pop("agent_session")
            fake.agent_responses["dev"] = [missing, dict(agent)]
            agent.update(agent_session={"agent": "codex", "kind": "id", "value": value, "source": "herdr:codex"})

        member = self._launch(wait=wait, after=delayed)
        self.assertEqual(member["agent_session"]["value"], value)
        self.assertEqual(member["agent_session"], self.fake.agents["dev"]["agent_session"])
        self.assertEqual(self.fake.wait, wait)
        self.assertEqual(self.timer.elapsed, 0.5)
        self.assertTrue(all(0 < timeout <= 15 for _, timeout in self.fake.requests))
        for action in ("send", "inspect"):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(TEAMCTL.main(["resume", "dev", "--prompt-action", action,
                                               "--cwd", self.root]), 0)
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute(
            "SELECT json_extract(result_json,'$.evidence.agent_session') FROM commands "
            "WHERE kind IN ('agent.start','agent.prompt') AND state='confirmed'").fetchall(),
            [(None,), (None,)])
        self.assertEqual(self.conn.execute(
            "SELECT json_extract(payload_json,'$.native_session_id') FROM events "
            "WHERE kind='member.native_verified'").fetchall(), [(value,)])

    def test_wait_delayed_native_and_repeated_resume(self):
        self._delayed(True)

    def test_nonwait_delayed_native_and_repeated_resume(self):
        self._delayed(False)

    def test_null_timeout_keeps_prior_native_and_submitted(self):
        prior = {"value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}
        member = self._launch(start=prior, after=lambda fake, agent: agent.update(agent_session=None))
        self.assertEqual(self.timer.elapsed, 15)
        self.assertEqual(member["agent_session"], prior)
        self.assertEqual(member["phase"], "prompt_submitted")
        self.assertEqual(self.conn.execute("SELECT state FROM prompt_deliveries").fetchone(), ("submitted",))
        self.assertFalse(self.conn.execute("SELECT 1 FROM events WHERE kind='member.native_verified'").fetchone())

    def test_start_name_replacement_cannot_change_coordinates(self):
        member = self._launch(before=lambda fake: fake.agents["dev"].update(
            name="DO_NOT_LOG", terminal_id="replacement"), expected=1)
        self.assertEqual(self.fake.effects, ["split", "start"])
        self.assertEqual(member["terminal_id"], "t1")
        self.assertEqual(member["phase"], "start_ambiguous")

    def test_pre_submit_pane_drift_blocks_transport(self):
        def before(fake):
            fake.pane_responses["p1"] = [{"pane_id": "p1", "terminal_id": "t2"}]

        self._launch(before=before, expected=1)
        self.assertEqual(self.fake.effects, ["split", "start"])
        self.assertNotIn(("submitted",), self.conn.execute("SELECT state FROM prompt_deliveries"))

    def test_stale_core_blocks_before_any_worker_effect(self):
        with mock.patch.object(runtime_adapter, "record_worker_native", None):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft Core"):
                TEAMCTL.split_for_member({"role": "developer", "kind": "codex"}, mock.Mock(), {})

    def test_post_submit_lease_failure_never_converts_to_unknown(self):
        with mock.patch.object(runtime_adapter, "record_worker_native",
                               side_effect=runtime_adapter.RuntimeAdapterError("DO_NOT_LOG")):
            self._launch(expected=1)
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute(
            "SELECT c.state,d.state FROM commands c JOIN prompt_deliveries d ON d.command_id=c.id"
        ).fetchone(), ("confirmed", "submitted"))

    def test_post_submit_drift_is_a_veto(self):
        prior = {"value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}
        for change in (dict(terminal_id="t2"), dict(pane_id="p2"),
                       dict(agent_session=dict(prior, source="DO_NOT_LOG")),
                       dict(agent_session={"value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeef"})):
            with self.subTest(change=change):
                member = self._launch(start=prior, after=lambda fake, agent: agent.update(change))
                self.assertEqual(member["agent_session"], prior)
                self.assertEqual(member["terminal_id"], "t1")
                self.assertEqual(self.conn.execute(
                    "SELECT count(*) FROM events WHERE kind='member.native_conflict'").fetchone(), (1,))

    def test_opencode_launch_modes_submit_once_and_inspect_without_replay(self):
        """All supported OpenCode CLI forms use the managed native lifecycle."""
        native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        modes = (
            (),
            ("--agent-arg=--pure",),
            ("--opencode-model", "qwen4/Qwen4-35B-A3B"),
            ("--route",),
        )
        for extra in modes:
            with self.subTest(extra=extra):
                def after(fake, agent):
                    agent.update(agent_session={
                        "agent": "opencode", "kind": "id", "value": native,
                        "source": "herdr:opencode",
                    })
                member = self._launch(kind="opencode", extra=extra, after=after)
                self.assertEqual(member["kind"], "opencode")
                self.assertEqual(member["agent_session"]["value"], native)
                self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
                self.assertEqual(self.fake.agents["dev"]["agent"], "opencode")
                persisted_args = json.loads(self.conn.execute(
                    "SELECT agent_args_json FROM members WHERE name='dev'"
                ).fetchone()[0])
                self.assertEqual(persisted_args, self.fake.argv)
                self.assertEqual(self.fake.argv.count("--auto"), 1)
                # No mode injects --standalone automatically (current OpenCode
                # 1.18.29 does not support it); only an explicit --agent-arg
                # passthrough could carry it, and none of these modes do.
                self.assertNotIn("--standalone", self.fake.argv)
                if "--agent-arg=--pure" in extra:
                    self.assertEqual(self.fake.argv.count("--pure"), 1)
                if "--route" in extra:
                    self.assertEqual(self.conn.execute(
                        "SELECT count(*) FROM events WHERE kind='route.decided'").fetchone(), (1,))
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(TEAMCTL.main([
                        "resume", "dev", "--prompt-action", "inspect", "--cwd", self.root,
                    ]), 0)
                self.assertEqual(self.fake.effects, ["split", "start", "prompt"])

    def test_opencode_requires_standalone_version_parsing(self):
        for version in ("opencode v2.6.6", "2.4.1", "v2.0.0", "2.0", "opencode 3.1.0"):
            with self.subTest(version=version, expected=True):
                self.assertTrue(TEAMCTL._opencode_requires_standalone(version))
        for version in ("1.18.29", "1.0", "v1.9.9", None, "", "unknown"):
            with self.subTest(version=version, expected=False):
                self.assertFalse(TEAMCTL._opencode_requires_standalone(version))

    def test_probed_opencode_standalone_handles_missing_providers(self):
        with mock.patch.object(TEAMCTL, "_providers", None):
            self.assertFalse(TEAMCTL._probed_opencode_standalone(object(), "proj-1"))

    def test_build_routed_launch_args_opencode_standalone_toggle(self):
        from teamcraft import router
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile = root / ".opencode" / "agents" / "herdr-developer.md"
            profile.parent.mkdir(parents=True)
            profile.write_text("# profile\n", encoding="utf-8")
            cloud_sel = router.RouteSelection("opencode", "deepseek", "deepseek-flash")
            local_sel = router.RouteSelection("opencode", "razer", "qwen4-35b-a3b")

            self.assertEqual(
                TEAMCTL.build_routed_launch_args(
                    root, role="developer", kind="opencode",
                    user_args=(), selection=cloud_sel, cloud=True,
                ).agent_args,
                ("--auto",),
            )
            self.assertEqual(
                TEAMCTL.build_routed_launch_args(
                    root, role="developer", kind="opencode",
                    user_args=(), selection=cloud_sel, cloud=True, standalone=True,
                ).agent_args,
                ("--auto", "--standalone"),
            )
            self.assertEqual(
                TEAMCTL.build_routed_launch_args(
                    root, role="developer", kind="opencode",
                    user_args=(), selection=local_sel, cloud=False,
                ).agent_args,
                ("--auto",),
            )
            self.assertEqual(
                TEAMCTL.build_routed_launch_args(
                    root, role="developer", kind="opencode",
                    user_args=(), selection=local_sel, cloud=False, standalone=True,
                ).agent_args,
                ("--auto", "--standalone"),
            )
            # Deduplicates --standalone when already supplied by caller.
            dedup = TEAMCTL.build_routed_launch_args(
                root, role="developer", kind="opencode",
                user_args=("--standalone",), selection=local_sel, cloud=False, standalone=True,
            ).agent_args
            self.assertEqual(dedup.count("--standalone"), 1)
            self.assertEqual(dedup.count("--auto"), 1)

    def test_routed_opencode_cli_launch_respects_probed_version(self):
        native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"

        def after(fake, agent):
            agent.update(agent_session={
                "agent": "opencode", "kind": "id", "value": native,
                "source": "herdr:opencode",
            })

        self._launch(
            kind="opencode", extra=("--route",), after=after,
            opencode_version="opencode v2.6.6",
        )
        self.assertEqual(self.fake.argv, ["--auto", "--standalone"])
        persisted_v2 = json.loads(self.conn.execute(
            "SELECT agent_args_json FROM members WHERE name='dev'"
        ).fetchone()[0])
        self.assertEqual(persisted_v2, ["--auto", "--standalone"])

        for v1 in ("1.18.29", "1.0"):
            with self.subTest(version=v1):
                self._launch(
                    kind="opencode", extra=("--route",), after=after,
                    opencode_version=v1,
                )
                self.assertEqual(self.fake.argv, ["--auto"])

    def test_claude_launch_verifies_native_window_and_inspects_without_replay(self):
        """Claude non-CEO worker follows member.native_window -> member.native_verified."""
        self.assertIn("claude", TEAMCTL.NATIVE_SESSION_REPORTING_KINDS)
        native = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        def after(fake, agent):
            agent.update(agent_session={
                "agent": "claude",
                "kind": "id",
                "value": native,
                "source": "herdr:claude",
            })

        member = self._launch(kind="claude", after=after)
        self.assertEqual(member["kind"], "claude")
        self.assertEqual(member["agent_session"]["value"], native)
        self.assertEqual(member["agent_session"]["source"], "herdr:claude")
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        self.assertEqual(self.fake.agents["dev"]["agent"], "claude")
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM events WHERE kind='member.native_window'"
        ).fetchone(), (1,))
        self.assertEqual(self.conn.execute(
            "SELECT json_extract(payload_json,'$.native_session_id'),"
            " json_extract(payload_json,'$.harness')"
            " FROM events WHERE kind='member.native_verified'"
        ).fetchall(), [(native, "claude")])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(TEAMCTL.main([
                "resume", "dev", "--prompt-action", "inspect", "--cwd", self.root,
            ]), 0)
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])

    def test_claude_rejects_invalid_native_source_or_uuid(self):
        """Claude worker never bypasses native UUID / herdr:claude validation."""
        bad_sessions = (
            {
                "agent": "claude",
                "kind": "id",
                "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "source": "herdr:other",
            },
            {
                "agent": "claude",
                "kind": "id",
                "value": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",
                "source": "herdr:claude",
            },
        )
        for bad in bad_sessions:
            with self.subTest(bad=bad):
                self._launch(
                    kind="claude",
                    after=lambda fake, agent, payload=bad: agent.update(agent_session=payload),
                )
                self.assertEqual(self.conn.execute(
                    "SELECT count(*) FROM events WHERE kind='member.native_verified'"
                ).fetchone(), (0,))
                self.assertEqual(self.conn.execute(
                    "SELECT count(*) FROM events WHERE kind='member.native_conflict'"
                ).fetchone(), (1,))

    def test_claude_core_preflight_precedes_worker_effects(self):
        """Stale Core lacking Claude native/source support fails before any side effect."""
        member = {"role": "developer", "kind": "claude"}
        patches = (
            mock.patch.object(runtime_adapter, "record_worker_native", None),
            mock.patch.object(runtime_adapter.harness_usage, "valid_native", None),
            mock.patch.object(runtime_adapter.harness_usage, "worker_source_valid", None),
            mock.patch.object(runtime_adapter.harness_usage, "worker_source_valid", return_value=False),
            mock.patch.object(runtime_adapter.harness_usage, "valid_native", return_value=False),
        )
        for patcher in patches:
            store = mock.Mock()
            with patcher:
                with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft Core"):
                    TEAMCTL.split_for_member(member, store, {})
            self.assertEqual(store.mock_calls, [])
        # Claude CEO retains its historical initialization path.
        with mock.patch.object(runtime_adapter, "record_worker_native", None):
            TEAMCTL._worker_core("ceo", "claude")


class StartAmbiguousResumeTests(WorkerLaunchMixin, unittest.TestCase):
    """Regression coverage for start_ambiguous -> resume -> agent_started -> complete."""

    def _run_cli(self, argv, *, expected=0):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = TEAMCTL.main(argv)
            self.assertEqual(code, expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def _launch_start_ambiguous(self, *, kind="codex", start_session=None):
        def fail_not_ready(fake):
            raise TEAMCTL.HerdrCommandError(
                ["herdr", "agent", "start"], 1,
                json.dumps({"error": {"code": "agent_not_ready", "message": "Trust this folder?"}}),
            )

        member = self._launch(
            kind=kind,
            start=start_session,
            before=fail_not_ready,
            expected=1,
        )
        self.fake.after.pop("start", None)
        self.assertEqual(member["phase"], "start_ambiguous")
        attempt = domain.get_attempt(self.conn, member["attempt_id"])
        self.assertEqual(attempt.status, "starting")
        self.assertIsNone(attempt.started_at)
        return member

    def test_non_scheduled_managed_and_unmanaged_start_ambiguous_resume_send_complete(self):
        cases = (
            ("codex", {"agent": "codex", "kind": "id",
                       "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                       "source": "herdr:codex"}),
            ("gemini", {"kind": "native", "value": "gemini-session-1"}),
        )
        for kind, start_session in cases:
            with self.subTest(kind=kind):
                member = self._launch_start_ambiguous(kind=kind, start_session=start_session)
                self._run_cli(["resume", "dev", "--prompt-action", "send", "--cwd", self.root])
                updated = runtime_adapter.team_view(self.conn)["members"]["dev"]
                self.assertEqual(updated["phase"], "prompt_submitted")
                self.assertIsNone(updated["error"])
                self.assertEqual(
                    self.conn.execute(
                        "SELECT state FROM commands WHERE kind=?",
                        (runtime_adapter.STAGE_START,),
                    ).fetchone()[0],
                    "confirmed",
                )
                attempt = domain.get_attempt(self.conn, member["attempt_id"])
                self.assertEqual(attempt.status, "active")
                self.assertIsNotNone(attempt.started_at)

                self._run_cli(["complete", "dev", "--cwd", self.root])
                self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "finished")
                self.assertEqual(domain.get_task(self.conn, member["task_id"]).status, "verifying")

    def test_crash_idempotent_resume_when_start_stage_already_confirmed(self):
        native = {
            "agent": "codex", "kind": "id",
            "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "source": "herdr:codex",
        }
        member = self._launch_start_ambiguous(kind="codex", start_session=native)
        # Simulate a crash after STAGE_START was reconciled to confirmed,
        # while member.phase remained start_ambiguous and Attempt stayed starting.
        store = TEAMCTL.StateStore(Path(self.root))
        lease = store.acquire_lease("dev", 60)
        try:
            cmd = store.latest_stage_command("dev", runtime_adapter.STAGE_START)
            self.assertIsNotNone(cmd)
            store.reconcile_stage(
                cmd.id, lease=lease,
                evidence={"pane_id": "p1", "terminal_id": "t1", "agent_session": native},
                resolved_ok=True, note="simulated pre-crash confirmation",
            )
        finally:
            store.release_lease(lease)

        self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "starting")
        self.assertEqual(runtime_adapter.team_view(self.conn)["members"]["dev"]["phase"], "start_ambiguous")

        # Retrying resume must still advance phase -> agent_started and activate Attempt.
        self._run_cli(["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root])
        updated = runtime_adapter.team_view(self.conn)["members"]["dev"]
        self.assertEqual(updated["phase"], "agent_started")
        self.assertIsNone(updated["error"])
        attempt = domain.get_attempt(self.conn, member["attempt_id"])
        self.assertEqual(attempt.status, "active")
        self.assertIsNotNone(attempt.started_at)
        first_started_at = attempt.started_at
        self.assertEqual(self.fake.effects, ["split", "start"])

        # Second inspect is idempotent.
        self._run_cli(["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root])
        attempt_again = domain.get_attempt(self.conn, member["attempt_id"])
        self.assertEqual(attempt_again.status, "active")
        self.assertEqual(attempt_again.started_at, first_started_at)
        self.assertEqual(self.fake.effects, ["split", "start"])

    def test_start_ambiguous_resume_fail_closed_on_drift_and_shared_session(self):
        native = {
            "agent": "codex", "kind": "id",
            "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "source": "herdr:codex",
        }
        def mutate_pane_drift(fake, conn, member):
            fake.agents["dev"].update(pane_id="p-drifted")
            fake.current_pane = lambda target=None: (
                (_ for _ in ()).throw(TEAMCTL.HerdrCommandError(
                    ["herdr", "pane", "current"], 1,
                    json.dumps({"error": {"code": "pane_not_found"}}),
                ))
                if target == "p1" else {"pane_id": "p0", "terminal_id": "t0"}
            )

        def mutate_layout_drift(fake, conn, member):
            with storage.transaction(conn):
                conn.execute(
                    "UPDATE commands SET result_json=? WHERE kind=?",
                    (json.dumps({"evidence": {"pane_id": "p1", "terminal_id": "t1", "tab_id": "tab-1"}}),
                     runtime_adapter.STAGE_SPLIT),
                )
            fake.agents["dev"].update(tab_id="tab-2")

        drift_cases = (
            ("terminal_drift", lambda fake, conn, member: fake.agents["dev"].update(terminal_id="t-drifted")),
            ("pane_drift", mutate_pane_drift),
            ("layout_drift", mutate_layout_drift),
        )
        for label, mutate in drift_cases:
            with self.subTest(case=label):
                member = self._launch_start_ambiguous(kind="codex", start_session=native)
                mutate(self.fake, self.conn, member)
                self._run_cli(["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root], expected=1)
                self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "starting")
                self.assertIsNone(domain.get_attempt(self.conn, member["attempt_id"]).started_at)
                self.assertEqual(
                    self.conn.execute(
                        "SELECT state FROM commands WHERE kind=?",
                        (runtime_adapter.STAGE_START,),
                    ).fetchone()[0],
                    "unknown",
                )
                self.assertEqual(
                    runtime_adapter.team_view(self.conn)["members"]["dev"]["phase"],
                    "start_ambiguous",
                )

        # Shared agent_session conflicting with another Attempt must also fail closed.
        with self.subTest(case="shared_native_session"):
            member = self._launch_start_ambiguous(kind="codex", start_session=native)
            pid = runtime_adapter.project_id_for_root(self.conn, self.root)
            other_task = domain.create_task(self.conn, pid, "other", ownership_json="[]")
            domain.recompute_ready(self.conn, pid)
            other_task = domain.get_task(self.conn, other_task.id)
            other_attempt = domain.create_attempt(
                self.conn, other_task.id, expected_version=other_task.version,
            )
            domain.register_session(
                self.conn, other_attempt.id, "codex",
                native_session_id=native["value"],
            )
            self._run_cli(["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root], expected=1)
            self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "starting")
            self.assertIsNone(domain.get_attempt(self.conn, member["attempt_id"]).started_at)
            self.assertEqual(
                self.conn.execute(
                    "SELECT state FROM commands WHERE kind=?",
                    (runtime_adapter.STAGE_START,),
                ).fetchone()[0],
                "unknown",
            )
            self.assertEqual(
                runtime_adapter.team_view(self.conn)["members"]["dev"]["phase"],
                "start_ambiguous",
            )

    def test_prompt_ambiguous_unknown_attempt_never_reverts_or_activates_on_inspect(self):
        # 1. Non-managed worker in prompt_ambiguous (Attempt=unknown):
        #    resume --prompt-action inspect must NOT revert phase to agent_started
        #    and must NOT activate the unknown Attempt.
        def fail_prompt(fake, agent):
            raise TEAMCTL.HerdrCommandError(
                ["herdr", "agent", "prompt"], 1,
                json.dumps({"error": {"code": "transport_timeout", "message": "ambiguous prompt"}}),
            )

        member = self._launch(
            kind="gemini",
            start={"kind": "native", "value": "gemini-session-2"},
            after=fail_prompt,
            expected=1,
        )
        self.assertEqual(member["phase"], "prompt_ambiguous")
        self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "unknown")

        self._run_cli(["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root])
        after_member = runtime_adapter.team_view(self.conn)["members"]["dev"]
        self.assertEqual(after_member["phase"], "prompt_ambiguous")
        self.assertEqual(domain.get_attempt(self.conn, member["attempt_id"]).status, "unknown")

        # 2. Managed native worker in prompt_ambiguous (Attempt=unknown):
        #    resume --prompt-action inspect fails closed without reverting phase or
        #    silently activating Attempt.
        member2 = self._launch(
            kind="codex",
            start={"agent": "codex", "kind": "id",
                   "value": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
                   "source": "herdr:codex"},
            after=fail_prompt,
            expected=1,
        )
        self.assertEqual(member2["phase"], "prompt_ambiguous")
        self.assertEqual(domain.get_attempt(self.conn, member2["attempt_id"]).status, "unknown")

        _, err = self._run_cli(
            ["resume", "dev", "--prompt-action", "inspect", "--cwd", self.root],
            expected=1,
        )
        self.assertIn("worker delivery unresolved", err)
        after_member2 = runtime_adapter.team_view(self.conn)["members"]["dev"]
        self.assertEqual(after_member2["phase"], "prompt_ambiguous")
        self.assertEqual(domain.get_attempt(self.conn, member2["attempt_id"]).status, "unknown")


class TeamctlParserTests(unittest.TestCase):
    """--help must never crash: parser construction is core-version-tolerant.

    Tester defect: direct script invocation resolves Core via
    ``_bootstrap_core`` (installed package or the offline ``scripts/core``
    bundle).  A bundle predating M3-04 has no ``domain.DELIVERY_MODES``, and
    the parser eagerly referenced it — every CLI call died at startup with an
    AttributeError, even ``--help``.  The parser now reads the constant through
    ``_delivery_choices()`` (canonical Core value when present, closed
    fallback otherwise), and runtime capability lives behind
    ``_require_m304_core()`` in the handlers.
    """

    NEW_COMMANDS = (
        "create-task", "task-create", "edit-task", "task-edit",
        "set-priority", "task-priority", "add-dependency", "dependency-add",
        "remove-dependency", "dependency-remove", "task-pause", "task-resume",
        "task-policy", "scheduler-pause", "scheduler-resume", "wake-request",
        "ceo-wake-request",
    )

    EXPECTED_HANDLERS = {
        "create-task": "create_task", "task-create": "create_task",
        "edit-task": "edit_task", "task-edit": "edit_task",
        "set-priority": "set_priority", "task-priority": "set_priority",
        "add-dependency": "add_dependency",
        "dependency-add": "add_dependency",
        "remove-dependency": "remove_dependency",
        "dependency-remove": "remove_dependency",
        "task-pause": "task_pause", "task-resume": "task_resume",
        "task-policy": "task_policy",
        "scheduler-pause": "scheduler_pause",
        "scheduler-resume": "scheduler_resume",
        "wake-request": "wake_request",
        "ceo-wake-request": "wake_request",
    }

    MINIMAL_ARGS = {
        "create-task": ["--title", "t", "--idempotency-key", "k"],
        "edit-task": ["--task-id", "t", "--expected-version", "0",
                     "--title", "x", "--idempotency-key", "k"],
        "set-priority": ["--task-id", "t", "--expected-version", "0",
                        "--priority", "5", "--idempotency-key", "k"],
        "add-dependency": ["--task-id", "t", "--depends-on-id", "d",
                          "--expected-version", "0", "--idempotency-key", "k"],
        "remove-dependency": ["--task-id", "t", "--depends-on-id", "d",
                             "--expected-version", "0", "--idempotency-key", "k"],
        "task-pause": ["--task-id", "t", "--expected-version", "0",
                      "--actor", "a", "--reason", "r", "--idempotency-key", "k"],
        "task-resume": ["--task-id", "t", "--expected-version", "0",
                       "--actor", "a", "--reason", "r", "--idempotency-key", "k"],
        "task-policy": ["--task-id", "t", "--expected-version", "0",
                       "--delivery", "ship", "--idempotency-key", "k"],
        "scheduler-pause": ["--actor", "a", "--reason", "r",
                           "--idempotency-key", "k"],
        "scheduler-resume": ["--actor", "a", "--reason", "r",
                            "--idempotency-key", "k"],
        "wake-request": ["--actor", "a", "--reason", "r",
                        "--idempotency-key", "k"],
    }

    def test_build_parser_constructs_and_lists_full_surface(self) -> None:
        parser = TEAMCTL.build_parser()  # must not raise (the tester defect)
        text = parser.format_help()
        for name in self.NEW_COMMANDS:
            self.assertIn(name, text)

    def test_main_help_exits_zero_in_process(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            TEAMCTL.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("create-task", out.getvalue())
        self.assertIn("wake-request", out.getvalue())

    def test_script_direct_invocation_help_exits_zero(self) -> None:
        """The exact tester command: `python3 <script> --help` from repo root.

        Runs the real subprocess with its own Core resolution — exactly the
        path that used to die with AttributeError against a stale bundle.
        """
        import subprocess
        import sys

        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True, text=True, cwd=str(Path(__file__).resolve().parents[1]),
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        for name in ("create-task", "edit-task", "set-priority",
                    "add-dependency", "remove-dependency", "wake-request",
                    "task-policy", "scheduler-pause"):
            self.assertIn(name, proc.stdout)

    ALIAS_OF = {
        "task-create": "create-task", "task-edit": "edit-task",
        "task-priority": "set-priority",
        "dependency-add": "add-dependency",
        "dependency-remove": "remove-dependency",
        "ceo-wake-request": "wake-request",
    }

    def test_every_new_subcommand_parses_and_routes_to_handler(self) -> None:
        parser = TEAMCTL.build_parser()
        for name, handler_name in self.EXPECTED_HANDLERS.items():
            canonical = self.ALIAS_OF.get(name, name)
            args = parser.parse_args([name, *self.MINIMAL_ARGS[canonical]])
            self.assertIs(args.handler, getattr(TEAMCTL, handler_name), name)

    def test_delivery_choices_follow_canonical_core_constant(self) -> None:
        # with the canonical repo core, choices are exactly DELIVERY_MODES
        self.assertEqual(TEAMCTL._delivery_choices(),
                         tuple(sorted(domain.DELIVERY_MODES)))
        # with a pre-M3-04 core (constant absent), construction still succeeds
        # on the closed fallback set — parser never hard-crashes.
        with mock.patch.object(TEAMCTL, "_domain", types.SimpleNamespace()):
            self.assertEqual(TEAMCTL._delivery_choices(),
                             TEAMCTL._DELIVERY_MODES_FALLBACK)
            self.assertEqual(set(TEAMCTL._DELIVERY_MODES_FALLBACK),
                             set(domain.DELIVERY_MODES))

    def test_stale_core_guard_is_actionable_not_attribute_error(self) -> None:
        """Handlers fail with a reinstall hint, not AttributeError, on old core."""
        stub = types.SimpleNamespace()  # predates every M3-04 API
        root = str(Path(tempfile.mkdtemp(prefix="tc-stalecore-")).resolve())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        fresh_start.initialize_project_root(root)
        argv_by_handler = {
            "task_pause": ["--task-id", "t", "--expected-version", "0",
                          "--actor", "a", "--reason", "r",
                          "--idempotency-key", "k"],
            "scheduler_pause": ["--actor", "a", "--reason", "r",
                               "--idempotency-key", "k"],
            "task_policy": ["--task-id", "t", "--expected-version", "0",
                           "--delivery", "ship", "--idempotency-key", "k"],
            "create_task": ["--title", "t", "--idempotency-key", "k"],
            "edit_task": ["--task-id", "t", "--expected-version", "0",
                         "--title", "x", "--idempotency-key", "k"],
            "add_dependency": ["--task-id", "t", "--depends-on-id", "d",
                              "--expected-version", "0", "--idempotency-key", "k"],
            "wake_request": ["--actor", "a", "--reason", "r",
                            "--idempotency-key", "k"],
        }
        parser = TEAMCTL.build_parser()
        with mock.patch.object(TEAMCTL, "_domain", stub), \
                mock.patch.object(TEAMCTL, "_scheduler", stub), \
                mock.patch.object(TEAMCTL, "_wake", stub):
            for handler_name, argv in argv_by_handler.items():
                args = parser.parse_args(
                    [handler_name.replace("_", "-"), *argv, "--cwd", root])
                with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                    args.handler(args)
                message = str(ctx.exception)
                self.assertIn("too old", message)
                self.assertIn("install.sh", message)


class UsageRecollectParserTests(unittest.TestCase):
    """usage-recollect: target/exactly-one, attestation, handler routing."""

    def test_usage_recollect_parses_single_attempt_and_project_mode(self) -> None:
        parser = TEAMCTL.build_parser()
        one = parser.parse_args([
            "usage-recollect", "att-1", "--actor", "a", "--reason", "r"])
        self.assertIs(one.handler, TEAMCTL.usage_recollect)
        self.assertEqual(one.attempt_id, "att-1")
        self.assertFalse(one.all_unavailable)
        every = parser.parse_args([
            "usage-recollect", "--all-unavailable", "--actor", "a",
            "--reason", "r"])
        self.assertIs(every.handler, TEAMCTL.usage_recollect)
        self.assertIsNone(every.attempt_id)
        self.assertTrue(every.all_unavailable)

    def test_usage_recollect_requires_actor_and_reason(self) -> None:
        parser = TEAMCTL.build_parser()
        for argv in (["usage-recollect", "att-1", "--actor", "a"],
                     ["usage-recollect", "att-1", "--reason", "r"],
                     ["usage-recollect", "--all-unavailable"],
                     ["usage-recollect"]):
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as ctx:
                    parser.parse_args(argv)
                self.assertEqual(ctx.exception.code, 2)

    def test_usage_recollect_repeated_attestation_is_refused(self) -> None:
        parser = TEAMCTL.build_parser()
        with self.assertRaises(SystemExit) as ctx:
            parser.parse_args(["usage-recollect", "att-1", "--actor", "a",
                               "--actor", "b", "--reason", "r"])
        self.assertEqual(ctx.exception.code, 2)


class LaunchDirectionTests(unittest.TestCase):
    """New members default to the down split; explicit right stays valid."""

    def _launch_args(self, *extra):
        return TEAMCTL.build_parser().parse_args([
            "launch", "--role", "developer", "--kind", "opencode",
            "--name", "dev1", "--task", "layout", *extra,
        ])

    def test_launch_direction_defaults_to_down(self) -> None:
        self.assertEqual(self._launch_args().direction, "down")

    def test_launch_direction_explicit_right_still_parses(self) -> None:
        self.assertEqual(self._launch_args("--direction", "right").direction,
                         "right")

    def test_choose_direction_honors_explicit_requests(self) -> None:
        # wide pane (122x96): both an explicit down and right are accepted
        self.assertEqual(TEAMCTL.choose_direction("down", 122, 96), "down")
        self.assertEqual(TEAMCTL.choose_direction("right", 122, 96), "right")

    def test_choose_direction_without_request_keeps_legacy_heuristic(self) -> None:
        # no request: the pre-existing wide-screen heuristic still prefers
        # right; only launch's default changed.
        self.assertEqual(TEAMCTL.choose_direction(None, 122, 96), "right")

    def test_choose_direction_fail_closed_when_pane_too_small(self) -> None:
        with self.assertRaises(TEAMCTL.TeamctlError):
            TEAMCTL.choose_direction("down", 122, 20)  # height < 2*MIN_SPLIT_HEIGHT
        with self.assertRaises(TEAMCTL.TeamctlError):
            TEAMCTL.choose_direction("right", 90, 96)  # width < 2*MIN_SPLIT_WIDTH


class PaneLabelTransportTests(unittest.TestCase):
    """The CLI adapter exposes rename_pane and routes it through Herdr."""

    def test_rename_pane_issues_pane_rename_with_one_label_argument(self):
        calls: list[list[str]] = []

        def runner(argv, timeout, accepted):
            calls.append(list(argv))
            return (
                '{"result":{"pane":{"pane_id":"p9","label":"developer · Fix"}}}',
                "",
                0,
            )

        adapter = TEAMCTL._TeamctlHerdrAdapter(runner)
        payload = adapter.rename_pane("p9", "developer · Fix")
        self.assertEqual(
            calls, [["herdr", "pane", "rename", "p9", "developer · Fix"]]
        )
        self.assertEqual(payload["result"]["pane"]["pane_id"], "p9")

    def test_rename_pane_translates_herdr_error_to_teamctl_error(self):
        def runner(argv, timeout, accepted):
            raise TEAMCTL.HerdrError("command_failed", "pane not found")

        adapter = TEAMCTL._TeamctlHerdrAdapter(runner)
        with self.assertRaises(TEAMCTL.TeamctlError):
            adapter.rename_pane("p9", "label")

    def test_set_member_pane_label_writes_derived_label(self):
        adapter = mock.Mock()
        member = {
            "name": "api_dev", "role": "developer",
            "task": "Fix the login bug", "pane_id": "pane-1",
        }
        with mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter):
            label = TEAMCTL.set_member_pane_label(member)
        self.assertEqual(label, "developer · Fix the login bug")
        adapter.rename_pane.assert_called_once_with(
            "pane-1", "developer · Fix the login bug"
        )


class _AbsentLegacyOccupantAdapter:
    """Pane and Agent are both gone; the whole Herdr inventory is empty."""

    def current_pane(self, pane_id):
        raise TEAMCTL.TeamctlError(
            json.dumps({"error": {"code": "pane_not_found", "message": "gone"}})
        )

    def get_agent(self, name):
        raise TEAMCTL.TeamctlError(
            json.dumps({"error": {"code": "agent_not_found", "message": "gone"}})
        )

    def list_agents(self):
        return []

    def request(self, argv):
        if argv == ["workspace", "list"]:
            return {"result": {"workspaces": [{"workspace_id": "w3"}]}}
        if argv == ["pane", "list", "--workspace", "w3"]:
            return {"result": {"panes": []}}
        raise AssertionError(f"unexpected Herdr request: {argv}")


class StopEvidenceNoPaneTests(unittest.TestCase):
    """D8: absent recorded identity must not masquerade as a live check."""

    def _member(self):
        return {
            "name": "legacy_dev",
            "pane_id": "w3:p9",
            "terminal_id": "term-9",
            "agent_session": {"kind": "id", "value": "native-9"},
        }

    def test_absent_identity_is_labelled_as_recorded_absence(self):
        with mock.patch.object(
            TEAMCTL, "_herdr_adapter", return_value=_AbsentLegacyOccupantAdapter()
        ):
            evidence = TEAMCTL._stop_evidence(
                self._member(), require_live_agent=False
            )
        # The recovery gate contract is unchanged ...
        self.assertIs(evidence["identity_verified"], True)
        self.assertIs(evidence["process_alive"], False)
        self.assertEqual(evidence["terminal_id"], "term-9")
        self.assertEqual(evidence["native_session_id"], "native-9")
        # ... but the semantics are now explicit and non-misleading.
        self.assertEqual(evidence["identity_mode"], "recorded_identity_absent")
        self.assertIs(evidence["recorded_identity_absent"], True)

    def test_live_identity_collision_still_fails_closed(self):
        adapter = _AbsentLegacyOccupantAdapter()
        adapter.list_agents = lambda: [{"name": "legacy_dev"}]
        with mock.patch.object(
            TEAMCTL, "_herdr_adapter", return_value=adapter
        ), self.assertRaisesRegex(TEAMCTL.TeamctlError, "still appears"):
            TEAMCTL._stop_evidence(self._member(), require_live_agent=False)


class _RoutingFakeStore:
    """Only the StateStore surface _launch_operation touches in these tests."""

    def __init__(self) -> None:
        self.released = []

    def acquire_lease(self, name, ttl_seconds):
        return object()

    def release_lease(self, lease) -> None:
        self.released.append(lease)

    def require_ceo_initialized(self) -> None:
        return None

    @contextlib.contextmanager
    def locked(self):
        yield {"team_id": "team-m502-routing"}


class TeamctlRoutingM502Tests(unittest.TestCase):
    """Opt-in routing must be fail-closed and inert on the default path."""

    def setUp(self) -> None:
        self.root = str(Path(tempfile.mkdtemp(prefix="tc-route-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = Path(self.root) / ".teamcraft" / "teamcraft.db"

    def _args(self, *, kind="opencode", extra=()):
        return TEAMCTL.build_parser().parse_args([
            "launch", "--role", "developer", "--kind", kind,
            "--name", "dev1", "--task", "route wiring",
            "--ownership", "src/**", "--cwd", self.root, *extra,
        ])

    def _route_event_count(self) -> int:
        conn = storage.connect(str(self.db_path))
        try:
            return int(conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind = 'route.decided'"
            ).fetchone()[0])
        finally:
            conn.close()

    def _snapshot(self, entity_type, name, *, models=(), health="healthy",
                  reason="ok", version="1.0", source="local_process"):
        now = datetime.now(timezone.utc)
        from teamcraft import providers
        return providers.CapabilitySnapshot(
            entity_type, name, version,
            "openai_compatible" if entity_type == "provider" else None,
            tuple(models), {"skill_rules": "supported"},
            {"inference_request": "supported"}, health, reason, source,
            (now - timedelta(seconds=1)).isoformat(),
            (now + timedelta(seconds=300)).isoformat(),
        )

    def test_providers_probe_reports_claude_probed_status_from_snapshot_source(self) -> None:
        harness_snapshots = {
            "opencode": self._snapshot("harness", "opencode"),
            "claude": self._snapshot(
                "harness", "claude", health="unsupported",
                reason="adapter_pending_version_seen",
                version="2.1.348 (Claude Code)", source="local_process",
            ),
        }
        omlx = self._snapshot("provider", "omlx", models=("qwen3:8b",))
        out = io.StringIO()
        with mock.patch.object(
            TEAMCTL._providers, "probe_harness",
            side_effect=lambda name, root: harness_snapshots[name],
        ) as probe_harness, mock.patch.object(
            TEAMCTL._providers, "probe_omlx", return_value=omlx,
        ):
            with contextlib.redirect_stdout(out):
                code = TEAMCTL.main([
                    "providers-probe", "--harness", "opencode",
                    "--harness", "claude", "--cwd", self.root,
                ])
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertEqual(
            [item["name"] for item in result["snapshots"]],
            ["opencode", "claude", "omlx"],
        )
        claude = result["snapshots"][1]
        self.assertTrue(claude["probed"])
        self.assertEqual(claude["reason"], "adapter_pending_version_seen")
        self.assertEqual(claude["version"], "2.1.348 (Claude Code)")
        self.assertNotIn("probe", claude)
        self.assertNotIn("probe_note", claude)
        self.assertNotIn("notes", result)
        for item in result["snapshots"]:
            for key in ("kind", "name", "health", "reason", "version",
                        "models", "snapshot_digest", "probed"):
                self.assertIn(key, item)
        self.assertEqual(probe_harness.call_args_list[0].args[0], "opencode")
        self.assertEqual(probe_harness.call_args_list[1].args[0], "claude")

        # When a snapshot genuinely reports source="static_policy", CLI
        # faithfully reflects probed=False and attaches the static policy note.
        static_claude = self._snapshot(
            "harness", "claude", health="unsupported",
            reason="adapter_pending", version=None, source="static_policy",
        )
        static_out = io.StringIO()
        with mock.patch.object(
            TEAMCTL._providers, "probe_harness", return_value=static_claude,
        ), mock.patch.object(
            TEAMCTL._providers, "probe_omlx", return_value=omlx,
        ):
            with contextlib.redirect_stdout(static_out):
                code = TEAMCTL.main([
                    "providers-probe", "--harness", "claude", "--cwd", self.root,
                ])
        self.assertEqual(code, 0)
        static_result = json.loads(static_out.getvalue())
        static_item = static_result["snapshots"][0]
        self.assertFalse(static_item["probed"])
        self.assertEqual(static_item["probe"], "static_policy")
        self.assertIn("not probed", static_item["probe_note"])
        self.assertIn("claude was not probed", static_result["notes"][0])

    def test_providers_probe_custom_provider_name_and_fail_closed(self) -> None:
        harness = self._snapshot("harness", "opencode")
        razer = self._snapshot("provider", "razer", models=("qwen4-35b-a3b",))
        out = io.StringIO()
        with mock.patch.object(
            TEAMCTL._providers, "probe_harness", return_value=harness,
        ), mock.patch.object(
            TEAMCTL._providers, "probe_omlx", return_value=razer,
        ) as probe_omlx:
            with contextlib.redirect_stdout(out):
                code = TEAMCTL.main([
                    "providers-probe", "--harness", "opencode",
                    "--omlx-url", "http://127.0.0.1:8080/v1",
                    "--provider-name", "razer",
                    "--cwd", self.root,
                ])
        self.assertEqual(code, 0)
        probe_omlx.assert_called_once_with(
            "http://127.0.0.1:8080/v1", provider_name="razer"
        )
        result = json.loads(out.getvalue())
        self.assertEqual([item["name"] for item in result["snapshots"]], ["opencode", "razer"])

        for bad in ("openai", "deepseek", "anthropic", "../bad"):
            with self.subTest(provider_name=bad):
                err = io.StringIO()
                with mock.patch.object(
                    TEAMCTL._providers, "probe_harness", side_effect=AssertionError("must not probe"),
                ), mock.patch.object(
                    TEAMCTL._providers, "probe_omlx", side_effect=AssertionError("must not probe"),
                ), contextlib.redirect_stderr(err):
                    code = TEAMCTL.main([
                        "providers-probe", "--provider-name", bad, "--cwd", self.root,
                    ])
                self.assertEqual(code, 1)
                self.assertIn("invalid --provider-name", err.getvalue())

        # Combining --provider-name with attestation fails closed.
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = TEAMCTL.main([
                "providers-probe", "--attest-codex-rollout", "/tmp/rollout.jsonl",
                "--provider-name", "razer", "--cwd", self.root,
            ])
        self.assertEqual(code, 1)
        self.assertIn("cannot be combined", err.getvalue())

    def _member(self):
        return {
            "name": "dev1", "role": "developer", "kind": "opencode",
            "phase": "agent_started", "live_state": "idle", "read_only": False,
            "ownership": ["src/**"], "pane_id": "w1:p2",
            "terminal_id": "term-2", "attempt_id": "att-route",
        }

    def _patch_lifecycle(self, member):
        patches = {
            "StateStore": mock.patch.object(
                TEAMCTL, "StateStore", return_value=_RoutingFakeStore()
            ),
            "current_session_identity": mock.patch.object(
                TEAMCTL, "current_session_identity", return_value={}
            ),
            "require_herdr": mock.patch.object(TEAMCTL, "require_herdr"),
            "preflight_kind": mock.patch.object(TEAMCTL, "preflight_kind"),
            "ensure_live_name_available": mock.patch.object(
                TEAMCTL, "ensure_live_name_available"
            ),
            "resolve_pane": mock.patch.object(
                TEAMCTL, "resolve_pane", return_value={"pane_id": "w1:p1"}
            ),
            "reserve_member": mock.patch.object(
                TEAMCTL, "reserve_member", return_value=member
            ),
            "split_for_member": mock.patch.object(
                TEAMCTL, "split_for_member", return_value=member
            ),
            "start_member": mock.patch.object(
                TEAMCTL, "start_member", return_value=member
            ),
            "set_member_pane_label": mock.patch.object(
                TEAMCTL, "set_member_pane_label"
            ),
            "prompt_member": mock.patch.object(
                TEAMCTL, "prompt_member", return_value=member
            ),
            "opencode_config_content": mock.patch.object(
                TEAMCTL, "opencode_config_content", return_value="{}"
            ),
        }
        return patches

    def test_route_requires_opencode_kind_before_any_effect(self) -> None:
        args = self._args(kind="codex", extra=["--route"])
        with mock.patch.object(TEAMCTL, "reserve_member") as reserve, \
                mock.patch.object(TEAMCTL, "split_for_member") as split:
            with self.assertRaisesRegex(
                TEAMCTL.TeamctlError, "--route requires --kind opencode"
            ):
                TEAMCTL._launch_operation(args)
        reserve.assert_not_called()
        split.assert_not_called()

    def test_missing_catalog_fails_before_reserve_or_split(self) -> None:
        args = self._args(extra=["--route"])
        with mock.patch.object(TEAMCTL, "reserve_member") as reserve, \
                mock.patch.object(TEAMCTL, "split_for_member") as split:
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "route catalog"):
                TEAMCTL._launch_operation(args)
        reserve.assert_not_called()
        split.assert_not_called()

    def test_missing_probes_fails_before_reserve_or_split(self) -> None:
        catalog = Path(self.root) / ".teamcraft" / "routes.json"
        catalog.write_text(json.dumps([{
            "harness": "opencode", "provider": "omlx", "model": "qwen3:8b",
            "locality": "local", "assurance": 2, "cost_rank": 0,
        }]), encoding="utf-8")
        conn = storage.connect(str(self.db_path))
        try:
            runtime_adapter.ensure_project(conn, self.root)
        finally:
            conn.close()
        args = self._args(extra=["--route"])
        with mock.patch.object(TEAMCTL, "reserve_member") as reserve, \
                mock.patch.object(TEAMCTL, "split_for_member") as split:
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "no route selected"):
                TEAMCTL._launch_operation(args)
        reserve.assert_not_called()
        split.assert_not_called()

    def test_override_without_reason_is_refused_before_effects(self) -> None:
        args = self._args(extra=[
            "--route", "--opencode-model", "omlx/qwen3:8b",
        ])
        with mock.patch.object(TEAMCTL, "reserve_member") as reserve:
            with self.assertRaisesRegex(
                TEAMCTL.TeamctlError, "requires --route-override-reason"
            ):
                TEAMCTL._launch_operation(args)
        reserve.assert_not_called()

    def test_default_launch_never_decides_or_commits(self) -> None:
        member = self._member()
        patches = self._patch_lifecycle(member)
        route_core = mock.Mock()
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            mocks = {name: stack.enter_context(patch)
                     for name, patch in patches.items()}
            stack.enter_context(mock.patch.object(
                TEAMCTL, "_dispatch_routing", route_core
            ))
            with contextlib.redirect_stdout(out):
                code = TEAMCTL._launch_operation(self._args())
        self.assertEqual(code, 0)
        route_core.decide.assert_not_called()
        route_core.commit.assert_not_called()
        mocks["prompt_member"].assert_called_once()
        self.assertEqual(self._route_event_count(), 0)
        # The CLI's machine-readable result must be captured here instead of
        # leaking into unittest's stdout; exactly one JSON record, no extras.
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertEqual(json.loads(lines[0])["name"], "dev1")

    def test_commit_failure_suppresses_prompt(self) -> None:
        member = self._member()
        outcome = types.SimpleNamespace(
            opencode_model="omlx/qwen3:8b",
            decision=types.SimpleNamespace(reason_code="selected_local_first"),
            decision_digest="d" * 64,
        )
        patches = self._patch_lifecycle(member)
        with contextlib.ExitStack() as stack:
            mocks = {name: stack.enter_context(patch)
                     for name, patch in patches.items()}
            stack.enter_context(mock.patch.object(
                TEAMCTL, "_decide_launch_route", return_value=outcome
            ))
            stack.enter_context(mock.patch.object(
                TEAMCTL, "_commit_launch_route",
                side_effect=TEAMCTL.TeamctlError("route commit refused"),
            ))
            with self.assertRaisesRegex(
                TEAMCTL.TeamctlError, "route commit refused"
            ):
                TEAMCTL._launch_operation(self._args(extra=["--route"]))
        mocks["reserve_member"].assert_called_once()
        mocks["split_for_member"].assert_called_once()
        mocks["start_member"].assert_called_once()
        mocks["prompt_member"].assert_not_called()


class _WalStuckStageConnection:
    """Fake staged-DB handle for the journal-conversion step (teamctl.py:3000).

    ``execute("PRAGMA journal_mode=DELETE")`` reports ``("wal",)`` — the mode
    conversion "fails" — and ``close()`` is a no-op, mirroring a filesystem
    that refuses to leave WAL mode.  Only the connection reset opens on a
    ``reset-stage-`` path is this fake; every other SQLite user keeps its real
    handle, so stage provisioning/checkpointing still runs for real up to the
    injected refusal.
    """

    def __init__(self) -> None:
        self.executed: list[str] = []

    def execute(self, sql, *params):
        self.executed.append(str(sql))
        row = mock.Mock()
        row.fetchone.return_value = ("wal",)
        return row

    def close(self) -> None:  # mirror the assignment's no-op close
        return None


class _DelegatingSqliteModule:
    """Stand-in for the ``sqlite3`` module name inside teamctl only.

    Replaces ``TEAMCTL.sqlite3`` (an attribute of the CLI module, not the real
    shared module) so only teamctl's own ``sqlite3.connect`` call site — the
    journal-mode conversion in ``reset_runtime`` — sees the injected failure,
    while ``teamcraft.storage``/``fresh_start`` keep the genuine module.
    """

    def __init__(self, real, *, connect):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_connect", connect)

    def connect(self, *params, **kwargs):
        return self._connect(*params, **kwargs)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


class TeamctlResetRuntimeTests(unittest.TestCase):
    """Integration coverage for ``teamctl reset`` / ``reset_runtime``.

    Commit 85656b1 added the DELETE journal-mode conversion
    (teamctl.py:2996-3013) so the published fresh runtime database is
    standalone (no stranded ``-wal``/``-shm``); the fail-closed branches it
    introduced had only indirect coverage.  These tests drive the real
    ``reset_runtime`` in-process against a temporary project root — Herdr is
    stubbed (the live-agent scan returns an empty inventory), and no network,
    Herdr, or repository state is touched.  Every case runs offline and
    deterministically.

    Note on byte-for-byte immutability: on the fail-closed paths the
    leader-lease acquire/release bookkeeping (reset takes a ``reset`` lease
    BEFORE staging) still dirties the ORIGINAL database file, so an exact
    byte-hash comparison before/after is deliberately not asserted there; the
    guaranteed contract — same inode (nothing republished), intact verified
    content — is asserted instead.  The confirm-mismatch refusal happens
    before any store construction, so there even the bytes are stable.
    """

    def setUp(self) -> None:
        # canonicalized like the CLI resolves it (macOS /var -> /private/var)
        self.root = str(Path(tempfile.mkdtemp(prefix="tc-reset-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.runtime_dir = Path(self.root) / ".teamcraft"
        self.db_path = self.runtime_dir / "teamcraft.db"
        self.adapter = mock.Mock()
        self.adapter.list_agents.return_value = []

    # -- helpers -----------------------------------------------------------

    def seed(self) -> str:
        """Seed one project + one task through the project's own storage."""
        conn = storage.connect(str(self.db_path))
        try:
            project_id = domain.create_project(conn, "p", self.root).id
            domain.create_task(conn, project_id, "t")
        finally:
            conn.close()
        return project_id

    def reset_args(self, confirm: str | None = None) -> argparse.Namespace:
        return TEAMCTL.build_parser().parse_args([
            "reset", "--cwd", self.root,
            "--confirm-project", self.root if confirm is None else confirm,
        ])

    def run_reset(self, args, *extra_patches):
        """Invoke the parsed handler with Herdr seams stubbed; capture stdout.

        Exceptions raised by ``reset_runtime`` (fail-closed refusals) propagate
        through the patch context unchanged.
        """
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(TEAMCTL, "require_herdr"))
            stack.enter_context(mock.patch.object(
                TEAMCTL, "_herdr_adapter", return_value=self.adapter))
            for patcher in extra_patches:
                stack.enter_context(patcher)
            with contextlib.redirect_stdout(out):
                code = args.handler(args)  # reset_parser routes to reset_runtime
        return code, out.getvalue()

    def assert_original_db_intact(self, inode: int) -> None:
        """Fail-closed contract: the ORIGINAL database survives untouched.

        Same inode (the staged replacement was never published), integrity +
        schema still verify, and the seeded project/task are still readable.
        """
        self.assertEqual(self.db_path.stat().st_ino, inode,
                        "original database file was replaced")
        report = storage.verify_database(str(self.db_path))
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["schema_usable"], report)
        conn = sqlite3.connect(str(self.db_path))
        try:
            self.assertEqual(
                [str(r[0]) for r in
                 conn.execute("SELECT name FROM projects").fetchall()], ["p"])
            self.assertEqual(
                int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]), 1)
        finally:
            conn.close()

    # -- happy path ---------------------------------------------------------

    def test_reset_publishes_standalone_fresh_database(self) -> None:
        project_id = self.seed()
        code, raw = self.run_reset(self.reset_args())
        self.assertEqual(code, 0)
        payload = json.loads(raw)
        self.assertEqual(payload["status"], "reset")
        self.assertEqual(payload["project_root"], self.root)
        self.assertEqual(payload["database"], str(self.db_path))
        self.assertEqual(payload["fresh_schema_version"], storage.SCHEMA_VERSION)
        self.assertFalse(payload["herdr_panes_closed"])

        # The published database is standalone: DELETE journal mode, empty
        # runtime content, and no WAL/-shm sidecars beside it.
        conn = sqlite3.connect(str(self.db_path))
        try:
            journal = conn.execute("PRAGMA journal_mode").fetchone()
            self.assertEqual(str(journal[0]).lower(), "delete")
            self.assertEqual(
                int(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]), 0)
            self.assertEqual(
                int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]), 0)
        finally:
            conn.close()
        self.assertFalse(Path(str(self.db_path) + "-wal").exists())
        self.assertFalse(Path(str(self.db_path) + "-shm").exists())
        report = storage.verify_database(str(self.db_path))
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["schema_usable"], report)

        # The archive holds the pre-reset database, which still carries the
        # seeded project, plus the backup artifacts reset wrote into it.
        archives = sorted(p for p in self.runtime_dir.iterdir()
                          if p.name.startswith("archive-"))
        self.assertEqual(len(archives), 1, archives)
        archived_main = archives[0] / "teamcraft.pre-reset.db"
        self.assertTrue(archived_main.is_file())
        self.assertEqual(payload["archived_database"], str(archived_main))
        ro = sqlite3.connect(f"file:{archived_main}?mode=ro", uri=True)
        try:
            self.assertEqual(
                [str(r[0]) for r in ro.execute(
                    "SELECT name FROM projects WHERE id = ?",
                    (project_id,)).fetchall()], ["p"])
        finally:
            ro.close()

    # -- refusals -----------------------------------------------------------

    def test_confirm_project_mismatch_refuses_before_any_mutation(self) -> None:
        self.seed()
        db_before = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        other = str(Path(self.root).parent)
        self.assertNotEqual(other, self.root)
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            self.run_reset(self.reset_args(confirm=other))
        self.assertIn("--confirm-project", str(ctx.exception))
        # Refusal precedes store/lease/archive/stage: original bytes preserved
        # and no runtime artifacts created beyond the seeded database.
        self.assertEqual(
            hashlib.sha256(self.db_path.read_bytes()).hexdigest(), db_before)
        self.assertFalse((self.runtime_dir / "state.lock").exists())
        self.assertEqual(
            [p.name for p in self.runtime_dir.iterdir()
             if p.name.startswith(("archive-", "reset-stage-"))], [])

    def test_journal_conversion_failure_is_fail_closed(self) -> None:
        self.seed()
        inode = self.db_path.stat().st_ino
        stuck = _WalStuckStageConnection()
        real_connect = sqlite3.connect

        def fake_connect(path, *params, **kwargs):
            if "reset-stage-" in str(path):
                return stuck
            return real_connect(path, *params, **kwargs)

        fake_module = _DelegatingSqliteModule(sqlite3, connect=fake_connect)
        with self.assertRaisesRegex(
                TEAMCTL.TeamctlError, "could not be made standalone"):
            self.run_reset(self.reset_args(),
                         mock.patch.object(TEAMCTL, "sqlite3", fake_module))
        # the injection actually engaged the teamctl.py:3000 conversion site
        self.assertTrue(any("journal_mode=delete" in sql.lower()
                            for sql in stuck.executed), stuck.executed)
        self.assert_original_db_intact(inode)

    def test_second_verify_failure_is_fail_closed(self) -> None:
        self.seed()
        inode = self.db_path.stat().st_ino
        real_checkpoint = storage.checkpoint_database
        real_verify = storage.verify_database
        state = {"staged_converted": False}

        def checkpoint(path, *params, **kwargs):
            result = real_checkpoint(path, *params, **kwargs)
            if "reset-stage-" in str(path):
                # teamctl.py:2993 — the journal conversion (and thus the
                # second, post-conversion verify at teamctl.py:3010) is next.
                state["staged_converted"] = True
            return result

        def verify(path, *params, **kwargs):
            # Arm only after the fresh stage database has been checkpointed:
            # the FIRST post-conversion verify on a reset-stage- path is the
            # one reset_runtime runs on the published candidate (its
            # initialize_project_root already verified the stage earlier, so
            # a raw call count would mis-hit the pre-conversion gate).
            if state["staged_converted"] and "reset-stage-" in str(path):
                return {"ok": False, "schema_usable": False}
            return real_verify(path, *params, **kwargs)

        with self.assertRaisesRegex(
                TEAMCTL.TeamctlError,
                "standalone fresh runtime database did not verify"):
            self.run_reset(self.reset_args(),
                         mock.patch.object(storage, "checkpoint_database",
                                         checkpoint),
                         mock.patch.object(storage, "verify_database", verify))
        self.assert_original_db_intact(inode)

    # -- repository hygiene ---------------------------------------------------

    def test_reset_only_touches_scratch_roots_not_the_repository(self) -> None:
        import subprocess

        repo = Path(__file__).resolve().parents[1]

        def porcelain() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(repo),
                capture_output=True, text=True, timeout=60,
            ).stdout

        baseline = porcelain()
        self.seed()
        code, raw = self.run_reset(self.reset_args())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["status"], "reset")
        # everything reset wrote lives under the mktemp scratch root, which
        # addCleanup removes; the repository working tree is byte-identical.
        self.assertEqual(porcelain(), baseline)


class TeamctlRoutedLaunchArgsTests(unittest.TestCase):
    """laneB_spec.md §B2 phase 1: the pure per-harness argv builder.

    ``build_routed_launch_args`` is a pure function: these tests pin the
    kind→argv mapping, the frozen-selection gates, and the phase-1 cloud rule
    that refuses every non-empty user ``--agent-arg``.  A fake Herdr adapter
    captures the exact argv ``start_agent`` would receive, and every refusal
    is asserted to produce zero split/start/prompt effects.
    """

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="tc-routed-args-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        profile_dir = self.root / ".opencode" / "agents"
        profile_dir.mkdir(parents=True)
        (profile_dir / "herdr-developer.md").write_text(
            "# developer profile\n", encoding="utf-8"
        )

    # -- helpers -----------------------------------------------------------

    def _selection(self, harness: str, provider: str, model: str):
        from teamcraft import dispatch_routing
        return dispatch_routing.router.RouteSelection(harness, provider, model)

    def _unvalidated_selection(self, harness: str, provider: str, model: str):
        """Bypass RouteSelection.__post_init__ so the builder's own model
        identifier gate is what gets exercised (not the router constructor).
        """

        return types.SimpleNamespace(
            harness=harness, provider=provider, model=model
        )

    def _build(self, kind: str, *, selection, user_args=(), role="developer"):
        return TEAMCTL.build_routed_launch_args(
            self.root, role=role, kind=kind, user_args=user_args,
            selection=selection,
        )

    def _capture_start_agent_argv(self, launch) -> list[str]:
        """Drive start_member with the built args and capture Herdr argv."""

        member = {
            "name": "dev1", "kind": launch.kind, "pane_id": "w1:p2",
            "terminal_id": "term-2", "start_timeout_ms": 30_000,
            "agent_args": list(launch.agent_args),
        }
        adapter = mock.Mock()
        adapter.get_agent.return_value = {
            "pane_id": "w1:p2", "terminal_id": "term-2", "agent_status": "idle",
        }
        with (
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter),
            mock.patch.object(TEAMCTL, "update_member"),
        ):
            TEAMCTL.start_member(member, mock.Mock(), {}, lease=mock.Mock())
        self.assertEqual(adapter.start_agent.call_count, 1)
        call = adapter.start_agent.call_args
        # start_agent(name, kind, pane, timeout, argv)
        self.assertEqual(call.args[1], launch.kind)
        self.assertEqual(call.args[2], "w1:p2")
        return list(call.args[4])

    def _assert_refused_with_zero_effects(self, call, pattern: str) -> None:
        """Refusal must raise and touch no split/start/prompt effect."""

        adapter = mock.Mock()
        with (
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=adapter),
            mock.patch.object(TEAMCTL, "split_for_member") as split,
            mock.patch.object(TEAMCTL, "start_member") as start,
            mock.patch.object(TEAMCTL, "prompt_member") as prompt,
        ):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, pattern):
                call()
        adapter.split_pane.assert_not_called()
        adapter.start_agent.assert_not_called()
        split.assert_not_called()
        start.assert_not_called()
        prompt.assert_not_called()

    # -- happy paths -------------------------------------------------------

    def test_codex_routed_argv_ends_strictly_with_model_flag(self) -> None:
        launch = self._build(
            "codex",
            selection=self._selection("codex", "openai", "gpt-test"),
        )
        self.assertEqual(launch.kind, "codex")
        # Cloud kinds never carry OpenCode pane-local config.
        self.assertIsNone(launch.opencode_config_content)
        self.assertNotIn("--auto", launch.agent_args)
        self.assertNotIn("--standalone", launch.agent_args)
        captured = self._capture_start_agent_argv(launch)
        self.assertEqual(captured[-2:], ["-m", "gpt-test"])
        self.assertEqual(captured, ["--no-daemon", "-m", "gpt-test"])
        self.assertEqual(captured.count("--no-daemon"), 1)
        self.assertNotIn("--auto", captured)
        self.assertNotIn("--standalone", captured)

    def test_claude_routed_argv_ends_strictly_with_model_flag(self) -> None:
        launch = self._build(
            "claude",
            selection=self._selection("claude", "anthropic", "claude-test"),
        )
        self.assertEqual(launch.kind, "claude")
        self.assertIsNone(launch.opencode_config_content)
        self.assertNotIn("--auto", launch.agent_args)
        self.assertNotIn("--standalone", launch.agent_args)
        captured = self._capture_start_agent_argv(launch)
        self.assertEqual(captured[-2:], ["--model", "claude-test"])
        self.assertEqual(captured, ["--model", "claude-test"])
        self.assertNotIn("--auto", captured)
        self.assertNotIn("--standalone", captured)

    def test_opencode_routed_config_carries_provider_model_and_single_flags(
        self,
    ) -> None:
        selection = self._selection("opencode", "deepseek", "deepseek-flash")
        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": ""}, clear=False
        ):
            launch = self._build("opencode", selection=selection)
        profile = TEAMCTL.opencode_profile("developer")
        self.assertEqual(launch.kind, "opencode")
        config = json.loads(launch.opencode_config_content)
        self.assertEqual(config["default_agent"], profile)
        self.assertEqual(config["model"], "deepseek/deepseek-flash")
        self.assertEqual(
            config["agents"][profile]["model"], "deepseek/deepseek-flash"
        )
        # The routed model rides only in the pane-local config, never as a
        # CLI model flag; --auto appears exactly once and --standalone is
        # never injected automatically (current OpenCode 1.18.29 dropped it).
        self.assertNotIn("--model", launch.agent_args)
        self.assertNotIn("-m", launch.agent_args)
        self.assertEqual(launch.agent_args, ("--auto",))
        self.assertNotIn("--standalone", launch.agent_args)
        captured = self._capture_start_agent_argv(launch)
        self.assertEqual(captured, ["--auto"])
        self.assertEqual(captured.count("--auto"), 1)
        self.assertNotIn("--standalone", captured)
        self.assertNotIn("--model", captured)
        self.assertNotIn("-m", captured)

    def test_router_legal_model_identifiers_pass_the_builder(self) -> None:
        # The gate mirrors teamcraft.router._SAFE_ID: '/' and the other
        # router-legal punctuation stay usable; nothing stricter applies.
        for model in ["gpt-5.1", "deepseek/deepseek-flash", "a:b+c/d.e_f"]:
            with self.subTest(model=model):
                launch = self._build(
                    "codex",
                    selection=self._unvalidated_selection(
                        "codex", "openai", model
                    ),
                )
                self.assertEqual(launch.agent_args[-2:], ("-m", model))
                self.assertEqual(launch.agent_args.count("--no-daemon"), 1)

    # -- refusals ----------------------------------------------------------

    def test_kind_mismatch_is_refused_with_zero_effects(self) -> None:
        cases = [
            ("claude", self._selection("codex", "openai", "gpt-test")),
            ("codex", self._selection("claude", "anthropic", "claude-test")),
            ("opencode", self._selection("codex", "openai", "gpt-test")),
            ("codex", self._selection("opencode", "omlx", "qwen3:8b")),
        ]
        for kind, selection in cases:
            with self.subTest(kind=kind, harness=selection.harness):
                self._assert_refused_with_zero_effects(
                    lambda kind=kind, selection=selection: self._build(
                        kind, selection=selection,
                    ),
                    "does not match the launch kind",
                )

    def test_cloud_routed_launch_refuses_every_user_agent_arg(self) -> None:
        # Phase-1 cloud rule: model, provider, and session are fixed by the
        # route decision, so ANY non-empty user --agent-arg is refused —
        # including -mX, --model=X, resume/fork, config overrides, '--'.
        cases = [
            ("codex", ("openai", "gpt-test"), ("-mfoo",)),
            ("codex", ("openai", "gpt-test"), ("--model=x",)),
            ("codex", ("openai", "gpt-test"), ("--",)),
            ("codex", ("openai", "gpt-test"), ("--continue",)),
            ("codex", ("openai", "gpt-test"), ("--session", "s-1")),
            ("claude", ("anthropic", "claude-test"), ("-mfoo",)),
            ("claude", ("anthropic", "claude-test"), ("--model=x",)),
            ("claude", ("anthropic", "claude-test"), ("--",)),
            ("claude", ("anthropic", "claude-test"), ("--fork", "s-1")),
        ]
        for kind, (provider, model), user_args in cases:
            with self.subTest(kind=kind, user_args=user_args):
                self._assert_refused_with_zero_effects(
                    lambda kind=kind, provider=provider, model=model,
                           user_args=user_args: self._build(
                        kind,
                        selection=self._selection(kind, provider, model),
                        user_args=user_args,
                    ),
                    "--agent-arg",
                )

    def test_m5_cloud_routed_refusal_never_echoes_secret_user_args(self) -> None:
        secret = "sk-ant-SECRET-MARKER-DO-NOT-ECHO-987654321"
        for kind, (provider, model) in (
            ("claude", ("anthropic", "claude-test")),
            ("codex", ("openai", "gpt-test")),
        ):
            with self.subTest(kind=kind):
                with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                    self._build(
                        kind,
                        selection=self._selection(kind, provider, model),
                        user_args=("--api-key", secret),
                    )
                message = str(ctx.exception)
                self.assertIn("--agent-arg", message)
                self.assertNotIn(secret, message)
                self.assertNotIn("--api-key", message)

    def test_h1_claude_cloud_builder_enforces_anthropic_model_permissions_and_clean_env(self) -> None:
        clean_env = {k: "" for k in TEAMCTL._CLAUDE_CLOUD_FORBIDDEN_ENV_VARS}
        with mock.patch.dict(os.environ, clean_env, clear=False):
            launch = TEAMCTL.build_routed_launch_args(
                self.root,
                role="developer",
                kind="claude",
                user_args=(),
                selection=self._selection("claude", "anthropic", "claude-opus-5-5"),
                cloud=True,
            )
        self.assertEqual(launch.kind, "claude")
        self.assertEqual(launch.agent_args, ("--model", "claude-opus-5-5"))
        self.assertNotIn("--auto", launch.agent_args)
        self.assertNotIn("--dangerously-skip-permissions", launch.agent_args)
        self.assertIsNone(launch.opencode_config_content)

        # Non-anthropic provider and non-claude-* / synthetic models are refused.
        with mock.patch.dict(os.environ, clean_env, clear=False):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "anthropic"):
                TEAMCTL.build_routed_launch_args(
                    self.root, role="developer", kind="claude", user_args=(),
                    selection=self._selection("claude", "bedrock", "claude-opus-5-5"),
                    cloud=True,
                )
            for bad_model in ("<synthetic>", "gpt-5", "anthropic/claude-opus-5-5"):
                with self.subTest(bad_model=bad_model):
                    with self.assertRaises(TEAMCTL.TeamctlError):
                        TEAMCTL.build_routed_launch_args(
                            self.root, role="developer", kind="claude", user_args=(),
                            selection=self._unvalidated_selection("claude", "anthropic", bad_model),
                            cloud=True,
                        )

        # Every forbidden endpoint/provider/proxy/credential env var fails closed
        # and NEVER echoes the secret value.
        secret_value = "SECRET-TOKEN-VALUE-DO-NOT-LEAK-777"
        for var_name in TEAMCTL._CLAUDE_CLOUD_FORBIDDEN_ENV_VARS:
            with self.subTest(env_var=var_name):
                polluted = dict(clean_env)
                polluted[var_name] = secret_value
                with mock.patch.dict(os.environ, polluted, clear=False):
                    with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                        TEAMCTL.build_routed_launch_args(
                            self.root, role="developer", kind="claude", user_args=(),
                            selection=self._selection("claude", "anthropic", "claude-opus-5-5"),
                            cloud=True,
                        )
                message = str(ctx.exception)
                self.assertIn("claude_cloud_env_forbidden", message)
                self.assertIn(var_name, message)
                self.assertNotIn(secret_value, message)

    def test_invalid_model_identifier_is_refused_with_zero_effects(self) -> None:
        for model in [
            "-danger", "--model=x", "bad model", "", "bad\nmodel",
            "semi;colon", "x" * 201,
        ]:
            with self.subTest(model=model):
                self._assert_refused_with_zero_effects(
                    lambda model=model: self._build(
                        "codex",
                        selection=self._unvalidated_selection(
                            "codex", "openai", model
                        ),
                    ),
                    "router-legal identifier",
                )

    def test_unknown_kind_is_refused_with_zero_effects(self) -> None:
        self._assert_refused_with_zero_effects(
            lambda: self._build(
                "gemini",
                selection=self._unvalidated_selection("gemini", "p", "m"),
            ),
            "unknown routed launch kind",
        )
        # A kind absent from the selection fails the harness gate first.
        self._assert_refused_with_zero_effects(
            lambda: self._build(
                "gemini",
                selection=self._selection("codex", "openai", "gpt-test"),
            ),
            "does not match the launch kind",
        )

    def test_opencode_user_args_keep_historical_compatibility(self) -> None:
        selection = self._selection("opencode", "omlx", "qwen3:8b")
        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": ""}, clear=False
        ):
            launch = self._build(
                "opencode", selection=selection, user_args=("--foo",)
            )
        self.assertEqual(
            launch.agent_args, ("--foo", "--auto")
        )
        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": ""}, clear=False
        ):
            launch = self._build(
                "opencode", selection=selection,
                user_args=("--auto", "--standalone"),
            )
        # Never duplicated or stripped: an explicit --auto is deduped and a
        # user-supplied legacy --standalone passes through verbatim.
        self.assertEqual(launch.agent_args, ("--auto", "--standalone"))
        for conflicting in [
            ("--server", "x"), ("-c", "x"), ("--continue",),
            ("--session", "s"), ("-s", "x"), ("--model=y",),
        ]:
            with self.subTest(conflicting=conflicting):
                self._assert_refused_with_zero_effects(
                    lambda conflicting=conflicting: self._build(
                        "opencode", selection=selection,
                        user_args=conflicting,
                    ),
                    "private session",
                )

    def test_cloud_opencode_uses_only_frozen_config_and_refuses_user_args(self) -> None:
        """The scheduled cloud path has no user-controlled OpenCode argv."""
        selection = self._selection("opencode", "deepseek", "deepseek-flash")
        with mock.patch.dict(os.environ, {
            "OPENCODE_CONFIG_CONTENT": "", "OPENCODE_CONFIG": "",
        }, clear=False):
            launch = TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="opencode", user_args=(),
                selection=selection, cloud=True,
            )
        profile = TEAMCTL.opencode_profile("developer")
        expected = json.dumps({
            "default_agent": profile,
            "model": "deepseek/deepseek-flash",
            "agents": {profile: {"model": "deepseek/deepseek-flash"}},
        }, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(launch.agent_args, ("--auto",))
        self.assertEqual(launch.opencode_config_content, expected)

        # Empty strings still count as supplied agent arguments.  The error
        # deliberately does not echo the caller input.
        for supplied in [("",), ("--auto",), ("-mX",), ("--model=x",),
                         ("--agent", "x"), ("--config=x",), ("--fork",), ("--standalone",),
                         ("--session",), ("--continue",), ("--server",), ("--",)]:
            with self.subTest(supplied=supplied):
                with self.assertRaisesRegex(
                    TEAMCTL.TeamctlError,
                    r"^routed cloud launches do not accept user --agent-arg$",
                ) as error:
                    TEAMCTL.build_routed_launch_args(
                        self.root, role="developer", kind="opencode",
                        user_args=supplied, selection=selection, cloud=True,
                    )

    def test_cloud_opencode_rejects_environment_config_without_reading_it(self) -> None:
        selection = self._selection("opencode", "deepseek", "deepseek-flash")
        for name in ("OPENCODE_CONFIG_CONTENT", "OPENCODE_CONFIG"):
            with self.subTest(name=name), mock.patch.dict(
                os.environ, {name: "sensitive-config-content"}, clear=False
            ):
                with self.assertRaisesRegex(
                    TEAMCTL.TeamctlError,
                    r"^cloud OpenCode config override refused$",
                ) as error:
                    TEAMCTL.build_routed_launch_args(
                        self.root, role="developer", kind="opencode",
                        user_args=(), selection=selection, cloud=True,
                    )
                self.assertNotIn("sensitive-config-content", str(error.exception))

    def test_cloud_opencode_requires_exact_frozen_target_and_profile(self) -> None:
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_route_unavailable"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="opencode", user_args=(),
                selection=self._selection("opencode", "deepseek", "other"),
                cloud=True,
            )
        (self.root / ".opencode" / "agents" / "herdr-developer.md").unlink()
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "profile"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="opencode", user_args=(),
                selection=self._selection("opencode", "deepseek", "deepseek-flash"),
                cloud=True,
            )

    def test_providers_probe_opencode_session_cli_shape_and_decontamination(self) -> None:
        """The OpenCode attestation path supplies only canonical root/native ID."""
        native = "ses_0123456789ABCDEFGHIJKLMNOP"
        parser = TEAMCTL.build_parser()
        args = parser.parse_args([
            "providers-probe", "--attest-opencode-session", native,
            "--cwd", str(self.root),
        ])
        snapshot = types.SimpleNamespace(
            entity_type="provider", name="deepseek", health="healthy",
            reason_code="ledger_attested", models=("deepseek-flash",),
            snapshot_digest="d" * 64,
        )
        fake_conn = mock.Mock()
        fake_store = mock.Mock()
        fake_store.ensure_project.return_value = "project-1"
        fake_store._connect.return_value = fake_conn
        with (
            mock.patch.object(TEAMCTL, "StateStore", return_value=fake_store),
            mock.patch.object(TEAMCTL._providers, "probe_attested_provider",
                              return_value=snapshot) as probe,
            mock.patch.object(TEAMCTL._providers, "record_capability_probe") as record,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(TEAMCTL.providers_probe(args), 0)
        self.assertEqual(probe.call_args.args, ("opencode", "deepseek"))
        self.assertIsNone(probe.call_args.kwargs["ledger_path"])
        self.assertIsNone(probe.call_args.kwargs["sessions_root"])
        self.assertEqual(probe.call_args.kwargs["native_session_id"], native)
        self.assertEqual(probe.call_args.kwargs["project_root"], Path(self.root))
        record.assert_called_once_with(fake_conn, "project-1", snapshot)
        fake_conn.close.assert_called_once()

        # Mixed probe modes fail before StateStore, helper, or database use.
        combined = parser.parse_args([
            "providers-probe", "--attest-opencode-session", native,
            "--harness", "codex", "--cwd", str(self.root),
        ])
        with mock.patch.object(TEAMCTL, "StateStore") as store, \
             mock.patch.object(TEAMCTL._providers, "probe_attested_provider") as helper:
            with self.assertRaisesRegex(TEAMCTL.TeamctlError,
                                        "cannot be combined with other probes"):
                TEAMCTL.providers_probe(combined)
        store.assert_not_called()
        helper.assert_not_called()

    def test_attestation_persistence_failure_is_redacted(self) -> None:
        with mock.patch.object(TEAMCTL, "StateStore"), \
                mock.patch.object(TEAMCTL._providers, "probe_attested_provider"), \
                mock.patch.object(TEAMCTL._providers, "record_capability_probe",
                                  side_effect=OSError("private-error")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(TEAMCTL.main(["providers-probe", "--attest-opencode-session",
                                           "private-session", "--cwd", str(self.root)]), 1)
        self.assertNotIn("private", err.getvalue())

    def test_reserved_provider_cannot_be_manually_selected(self) -> None:
        for mode in ([], ["--route", "--route-override-reason", "manual"]):
            args = TEAMCTL.build_parser().parse_args([
                "launch", "--role", "developer", "--name", "dev", "--kind", "opencode",
                "--task", "task", "--opencode-model", "deepseek/deepseek-flash", *mode])
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_task_required"):
                TEAMCTL._launch_operation(args)

    def test_attestation_modes_are_exclusive_and_redacted(self) -> None:
        options = ("--attest-codex-rollout", "--attest-claude-rollout", "--attest-opencode-session")
        for option in options[1:]:
            base = ["providers-probe", option]
            for extra in ([], *[["private", other, "private"] for other in options]):
                with self.subTest(option=option, extra=extra), contextlib.redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as error:
                        TEAMCTL.main(base + extra)
                    self.assertEqual(error.exception.code, 2)
                    self.assertNotIn("private", err.getvalue())
            for extra in (["--harness", "codex"], ["--omlx-url", "private"], ["--inference"],
                          ["--inference-model", "private"]):
                with self.subTest(option=option, extra=extra), mock.patch.object(TEAMCTL, "StateStore") as store, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(TEAMCTL.main(base + ["private"] + extra), 1)
                    store.assert_not_called()
                    self.assertNotIn("private", err.getvalue())

    def test_claude_with_opencode_model_is_refused_before_effects(self) -> None:
        # --opencode-model is opencode-only; the CLI surface must refuse the
        # claude combination before reserve/split/start/prompt.
        base = [
            "launch", "--role", "developer", "--kind", "claude",
            "--name", "dev1", "--task", "routed claude",
            "--ownership", "src/**", "--cwd", str(self.root),
            "--opencode-model", "anthropic/claude-test",
        ]
        store = _RoutingFakeStore()
        for extra, pattern in [
            ([], "--opencode-model requires --kind opencode"),
            (["--route"], "--route requires --kind opencode"),
        ]:
            with self.subTest(extra=extra):
                args = TEAMCTL.build_parser().parse_args([*base, *extra])
                with (
                    mock.patch.object(TEAMCTL, "require_herdr"),
                    mock.patch.object(TEAMCTL, "preflight_kind"),
                    mock.patch.object(TEAMCTL, "ensure_live_name_available"),
                    mock.patch.object(TEAMCTL, "resolve_pane",
                                      return_value={"pane_id": "w1:p1"}),
                    mock.patch.object(TEAMCTL, "StateStore",
                                      return_value=store),
                    mock.patch.object(TEAMCTL, "current_session_identity",
                                      return_value={}),
                    mock.patch.object(TEAMCTL, "reserve_member") as reserve,
                    mock.patch.object(TEAMCTL, "split_for_member") as split,
                    mock.patch.object(TEAMCTL, "start_member") as start,
                    mock.patch.object(TEAMCTL, "prompt_member") as prompt,
                ):
                    with self.assertRaisesRegex(
                        TEAMCTL.TeamctlError, pattern
                    ):
                        TEAMCTL._launch_operation(args)
                reserve.assert_not_called()
                split.assert_not_called()
                start.assert_not_called()
                prompt.assert_not_called()


class LaunchDeliveryPolicyTests(WorkerLaunchMixin, unittest.TestCase):
    """launch --delivery sets Task delivery policy before Attempt/Brief creation."""

    def _parse(self, *extra: str) -> argparse.Namespace:
        return TEAMCTL.build_parser().parse_args([
            "launch", "--role", "developer", "--kind", "codex",
            "--name", "dev1", "--task", "deliver", "--ownership", "src/**",
            *extra,
        ])

    def test_launch_delivery_parser_defaults_choices_and_refusal(self) -> None:
        self.assertIsNone(self._parse().delivery)
        for mode in TEAMCTL._delivery_choices():
            with self.subTest(mode=mode):
                self.assertEqual(self._parse("--delivery", mode).delivery, mode)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                self._parse("--delivery", "invalid_mode")
        self.assertEqual(ctx.exception.code, 2)

    def test_launch_with_delivery_local_only_binds_brief_and_accepts_worker_report(self) -> None:
        from teamcraft import briefs, worker_reports

        member = self._launch(kind="codex", extra=("--delivery", "local_only"))
        task = domain.get_task(self.conn, member["task_id"])
        brief = briefs.get_attempt_brief(self.conn, member["attempt_id"])
        self.assertEqual(
            json.loads(task.execution_policy_json or "{}"),
            {"delivery": "local_only"},
        )
        self.assertEqual(task.version, 3)
        self.assertEqual(brief.task_version, task.version)
        self.assertEqual(json.loads(brief.content)["task"]["version"], task.version)
        progress = worker_reports.record_worker_report(self.conn, {
            "schema_version": 1,
            "task_id": task.id,
            "attempt_id": member["attempt_id"],
            "task_version": brief.task_version,
            "brief_digest": brief.brief_digest,
            "report_kind": "final",
            "outcome": "completed",
            "milestone_id": "final",
            "summary": "Completed under launch --delivery local_only.",
            "artifact_digest": None,
            "usage": {"total_tokens": None},
        })
        self.assertEqual(progress.task_version, task.version)
        self.assertEqual(progress.brief_digest, brief.brief_digest)

    def test_launch_without_delivery_preserves_existing_policy_and_version(self) -> None:
        from teamcraft import briefs

        member = self._launch(kind="codex")
        task = domain.get_task(self.conn, member["task_id"])
        brief = briefs.get_attempt_brief(self.conn, member["attempt_id"])
        self.assertEqual(json.loads(task.execution_policy_json or "{}"), {})
        self.assertEqual(task.version, 2)
        self.assertEqual(brief.task_version, 2)

    def test_scheduled_launch_refuses_delivery_override(self) -> None:
        args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "developer", "--name", "dev1",
            "--scheduled-task-id", "task-1", "--route",
            "--delivery", "local_only",
        ])
        with self.assertRaisesRegex(
            TEAMCTL.TeamctlError, "scheduled cloud launch refuses Task or route overrides"
        ):
            TEAMCTL._launch_operation(args)

    def test_launch_delivery_refuses_stale_core_before_reserve_or_herdr(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "developer", "--kind", "codex",
            "--name", "dev1", "--task", "deliver", "--ownership", "src/**",
            "--delivery", "local_only", "--cwd", str(root),
        ])
        stale_domain = types.SimpleNamespace()
        with (
            mock.patch.object(TEAMCTL, "_domain", stale_domain),
            mock.patch.object(TEAMCTL, "require_herdr") as req_herdr,
            mock.patch.object(TEAMCTL, "reserve_member") as reserve,
            mock.patch.object(TEAMCTL, "split_for_member") as split,
            mock.patch.object(TEAMCTL, "start_member") as start,
            mock.patch.object(TEAMCTL, "prompt_member") as prompt,
        ):
            with self.assertRaisesRegex(
                TEAMCTL.TeamctlError, "missing set_execution_policy"
            ):
                TEAMCTL._launch_operation(args)
        req_herdr.assert_not_called()
        reserve.assert_not_called()
        split.assert_not_called()
        start.assert_not_called()
        prompt.assert_not_called()


class TeamctlDiagnosticsTests(unittest.TestCase):
    """M6-03 CLI coverage for ``teamctl diagnostics`` preview and export."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "proj"
        self.root.mkdir()
        self.db_path = self.root / ".teamcraft" / "teamcraft.db"

    def _seed_db(self) -> str:
        from teamcraft import domain, events, storage

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        storage.migrate_to_head(self.db_path)
        conn = storage.connect(self.db_path)
        self.addCleanup(conn.close)
        project = domain.create_project(
            conn, name="diag-proj", repo_path=str(self.root)
        )
        events.append_event(
            conn,
            "task.created",
            project_id=project.id,
            payload_json=json.dumps(
                {
                    "secret": "AKIAIOSFODNN7EXAMPLE",
                    "token": "Bearer supersecret-jwt-token-value",
                    "path": "/Users/alice/.ssh/id_rsa",
                }
            ),
        )
        return project.id

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = TEAMCTL.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_preview_default_is_sanitized_deterministic_and_readonly(self) -> None:
        from teamcraft import diagnostics

        self._seed_db()
        before_bytes = self.db_path.read_bytes()
        code1, stdout1, stderr1 = self._run_cli(
            ["diagnostics", "--cwd", str(self.root)]
        )
        code2, stdout2, stderr2 = self._run_cli(
            ["diagnostics", "--cwd", str(self.root)]
        )
        self.assertEqual(code1, 0, stderr1)
        self.assertEqual(code2, 0, stderr2)
        self.assertEqual(stdout1, stdout2)
        data = json.loads(stdout1)
        self.assertEqual(data["mode"], "preview")
        self.assertEqual(
            data["diagnostics_schema"], diagnostics.DIAGNOSTICS_SCHEMA
        )
        self.assertEqual(
            data["selected_sections"], list(diagnostics.DEFAULT_SECTIONS)
        )
        self.assertEqual(
            data["manifest_digest"], data["manifest"]["manifest_digest"]
        )
        self.assertEqual(
            set(data["sections"].keys()), set(diagnostics.DEFAULT_SECTIONS)
        )
        self.assertIs(data["sections"]["events"]["payloads_included"], False)
        for secret in (
            "AKIAIOSFODNN7EXAMPLE",
            "supersecret-jwt-token-value",
            "/Users/alice/.ssh/id_rsa",
            str(self.root),
        ):
            self.assertNotIn(secret, stdout1)
        self.assertEqual(self.db_path.read_bytes(), before_bytes)

    def test_preview_repeatable_section_selection(self) -> None:
        self._seed_db()
        code, stdout, stderr = self._run_cli(
            [
                "diagnostics",
                "--cwd",
                str(self.root),
                "--section",
                "version",
                "--section",
                "health",
            ]
        )
        self.assertEqual(code, 0, stderr)
        data = json.loads(stdout)
        self.assertEqual(data["selected_sections"], ["version", "health"])
        self.assertEqual(set(data["sections"].keys()), {"version", "health"})

    def test_export_writes_verified_bundle_and_refuses_overwrite(self) -> None:
        from teamcraft import diagnostics

        self._seed_db()
        out_dir = Path(self._tmp.name).resolve() / "bundle-out"
        code, stdout, stderr = self._run_cli(
            [
                "diagnostics",
                "--cwd",
                str(self.root),
                "--section",
                "version",
                "--section",
                "events",
                "--output",
                str(out_dir),
            ]
        )
        self.assertEqual(code, 0, stderr)
        data = json.loads(stdout)
        self.assertEqual(data["mode"], "export")
        self.assertEqual(data["export"]["file_count"], 3)
        self.assertTrue((out_dir / diagnostics.MANIFEST_FILENAME).is_file())
        self.assertTrue((out_dir / "sections" / "version.json").is_file())
        self.assertTrue((out_dir / "sections" / "events.json").is_file())
        exported_blob = b"".join(
            p.read_bytes() for p in out_dir.rglob("*") if p.is_file()
        )
        self.assertNotIn(b"AKIAIOSFODNN7EXAMPLE", exported_blob)
        self.assertNotIn(b"supersecret-jwt-token-value", exported_blob)
        self.assertNotIn(str(self.root).encode(), exported_blob)
        self.assertNotIn(str(out_dir), stdout)

        # Replay onto the same non-empty directory fails closed without overwrite.
        before_manifest = (out_dir / diagnostics.MANIFEST_FILENAME).read_bytes()
        code2, stdout2, stderr2 = self._run_cli(
            [
                "diagnostics",
                "--cwd",
                str(self.root),
                "--section",
                "version",
                "--output",
                str(out_dir),
            ]
        )
        self.assertEqual(code2, 1)
        self.assertEqual(stdout2, "")
        self.assertIn("refusing to overwrite", stderr2)
        self.assertEqual(
            (out_dir / diagnostics.MANIFEST_FILENAME).read_bytes(),
            before_manifest,
        )

    def test_bad_sections_and_duplicates_fail_closed_with_no_writes(self) -> None:
        self._seed_db()
        out_dir = Path(self._tmp.name).resolve() / "never-created"
        for extra in (
            ["--section", "not-a-section"],
            ["--section", "version", "--section", "version"],
            ["--section", ""],
        ):
            with self.subTest(extra=extra):
                code, stdout, stderr = self._run_cli(
                    [
                        "diagnostics",
                        "--cwd",
                        str(self.root),
                        "--output",
                        str(out_dir),
                        *extra,
                    ]
                )
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertIn("teamctl:", stderr)
                self.assertFalse(out_dir.exists())

    def test_missing_db_fails_closed_without_creating_files(self) -> None:
        out_dir = Path(self._tmp.name).resolve() / "missing-db-out"
        code, stdout, stderr = self._run_cli(
            [
                "diagnostics",
                "--cwd",
                str(self.root),
                "--output",
                str(out_dir),
            ]
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no TeamCraft runtime database found", stderr)
        self.assertFalse((self.root / ".teamcraft").exists())
        self.assertFalse(out_dir.exists())

    def test_unsafe_output_targets_fail_closed_with_no_partial_writes(self) -> None:
        self._seed_db()
        base = Path(self._tmp.name).resolve()

        existing_file = base / "existing.txt"
        existing_file.write_text("keep-me", encoding="utf-8")
        code, stdout, stderr = self._run_cli(
            ["diagnostics", "--cwd", str(self.root), "--output", str(existing_file)]
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertEqual(existing_file.read_text(encoding="utf-8"), "keep-me")

        link_target = base / "real-empty"
        link_target.mkdir()
        symlink_out = base / "symlink-out"
        symlink_out.symlink_to(link_target)
        code, stdout, stderr = self._run_cli(
            ["diagnostics", "--cwd", str(self.root), "--output", str(symlink_out)]
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertEqual(list(link_target.iterdir()), [])

        code, stdout, stderr = self._run_cli(
            ["diagnostics", "--cwd", str(self.root), "--output", "   "]
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")


class AgyRestartCoreTests(unittest.TestCase):
    """Direct Core contract tests for agy --restart preparation & commit."""

    def setUp(self) -> None:
        self.root = str(Path(tempfile.mkdtemp(prefix="tc-agy-restart-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = Path(self.root) / ".teamcraft" / "teamcraft.db"

    def _seed_member(
        self,
        conn,
        *,
        name: str = "dev",
        role: str = "developer",
        kind: str = "agy",
        phase: str = "agent_started",
        agent_args: list[str] | None = None,
        agent_session: dict | None = None,
        cwd: str | None = None,
    ) -> dict:
        if agent_session is None:
            agent_session = {
                "agent": "agy",
                "kind": "id",
                "value": "conv_core_test.01",
                "source": "herdr:antigravity_cli",
            }
        state = {
            "version": 1,
            "team_id": "team-agy-core",
            "project_root": self.root,
            "herdr_session": {"socket_path": "/tmp/herdr.sock"},
            "created_at": 1700000000,
            "members": {
                name: {
                    "name": name,
                    "role": role,
                    "responsibility": "Implement assigned scope",
                    "kind": kind,
                    "task": "Test agy restart",
                    "ownership": ["src/app.py"],
                    "read_only": False,
                    "cwd": cwd or self.root,
                    "from_pane_id": "w1:p0",
                    "pane_id": "w1:p1",
                    "terminal_id": "term-1",
                    "agent_session": agent_session,
                    "agent_args": list(agent_args or []),
                    "opencode_config_content": None,
                    "direction": "right",
                    "start_timeout_ms": 30000,
                    "phase": phase,
                    "prompt_may_have_been_delivered": False,
                    "live_state": "working",
                    "error": None,
                    "task_id": None,
                    "attempt_id": None,
                    "session_id": None,
                    "created_at": 1700000000,
                    "updated_at": 1700000000,
                }
            },
        }
        runtime_adapter.sync_state(conn, state)
        view = runtime_adapter.team_view(conn)
        assert view is not None
        return view["members"][name]

    def test_prepare_agy_restart_refuses_ceo_terminal_bad_args_and_workspace(self) -> None:
        conn = storage.connect(str(self.db_path))
        try:
            self._seed_member(conn, name="dev", agent_args=["--model", "gemini-4-neon-high"])
            plan = runtime_adapter.prepare_agy_restart(conn, "dev")
            self.assertEqual(
                plan["restart_args"],
                ["--conversation", "conv_core_test.01", "--model", "gemini-4-neon-high"],
            )

            # Unsafe model rejected
            with storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET agent_args_json=? WHERE name='dev'",
                    (json.dumps(["--model", "gpt-4"]),),
                )
            with self.assertRaisesRegex(runtime_adapter.RuntimeAdapterError, "unsafe or ambiguous"):
                runtime_adapter.prepare_agy_restart(conn, "dev")

            # Workspace mismatch without allocation rejected
            other_dir = str(Path(tempfile.mkdtemp(prefix="tc-other-")).resolve())
            self.addCleanup(shutil.rmtree, other_dir, ignore_errors=True)
            with storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET agent_args_json='[]', cwd=? WHERE name='dev'",
                    (other_dir,),
                )
            with self.assertRaisesRegex(runtime_adapter.RuntimeAdapterError, "worktree allocation"):
                runtime_adapter.prepare_agy_restart(conn, "dev")

            # Terminal phase rejected
            with storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET cwd=?, phase='completed' WHERE name='dev'",
                    (self.root,),
                )
            with self.assertRaisesRegex(runtime_adapter.RuntimeAdapterError, "already completed"):
                runtime_adapter.prepare_agy_restart(conn, "dev")

            # CEO role rejected
            with storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET phase='agent_started', role='ceo' WHERE name='dev'",
                )
            with self.assertRaisesRegex(runtime_adapter.RuntimeAdapterError, "CEO"):
                runtime_adapter.prepare_agy_restart(conn, "dev")
        finally:
            conn.close()

    def test_commit_agy_restart_requires_live_lease_and_persists_atomically(self) -> None:
        from teamcraft import leader as tc_leader

        conn = storage.connect(str(self.db_path))
        try:
            member = self._seed_member(conn, name="dev")
            project_id = runtime_adapter.project_id_for_root(conn, self.root)
            assert project_id is not None
            scope = tc_leader.project_scope(project_id)
            lease = tc_leader.acquire_or_renew(conn, scope, "holder-1", ttl_seconds=60)

            split_cmd = runtime_adapter.stage_claim(
                conn, team_id="team-agy-core", member="dev",
                stage=runtime_adapter.STAGE_SPLIT, lease=lease,
                task_id=member["task_id"], attempt_id=member["attempt_id"],
                payload={"argv": ["pane", "split"], "restart": True},
            )
            runtime_adapter.stage_confirm(
                conn, split_cmd.id, lease=lease,
                evidence={"pane_id": "w1:p9", "terminal_id": "term-9", "restart": True},
            )
            start_cmd = runtime_adapter.stage_claim(
                conn, team_id="team-agy-core", member="dev",
                stage=runtime_adapter.STAGE_START, lease=lease,
                task_id=member["task_id"], attempt_id=member["attempt_id"],
                payload={"restart_argv": ["agent", "start", "dev"], "restart": True},
            )

            # Stale lease must fail closed without mutating member or session.
            stale_lease = tc_leader.Lease(
                scope=lease.scope, holder_id=lease.holder_id,
                epoch=lease.epoch + 99, acquired_at=lease.acquired_at,
                expires_at=lease.expires_at,
            )
            with self.assertRaises(tc_leader.StaleLeaderError):
                runtime_adapter.commit_agy_restart(
                    conn,
                    name="dev",
                    previous_pane_id="w1:p1",
                    previous_terminal_id="term-1",
                    new_pane_id="w1:p9",
                    new_terminal_id="term-9",
                    from_pane_id="w1:p0",
                    direction="right",
                    native_session_id="conv_core_test.01",
                    agent_session=member["agent_session"],
                    live_state="working",
                    split_command_id=split_cmd.id,
                    start_command_id=start_cmd.id,
                    restart_args=["--conversation", "conv_core_test.01"],
                    prior_phase="agent_started",
                    prompt_submitted=False,
                    lease=stale_lease,
                )
            still = runtime_adapter.team_view(conn)["members"]["dev"]
            self.assertEqual(still["pane_id"], "w1:p1")

            # Live lease commits atomically.
            updated = runtime_adapter.commit_agy_restart(
                conn,
                name="dev",
                previous_pane_id="w1:p1",
                previous_terminal_id="term-1",
                new_pane_id="w1:p9",
                new_terminal_id="term-9",
                from_pane_id="w1:p0",
                direction="right",
                native_session_id="conv_core_test.01",
                agent_session=member["agent_session"],
                live_state="working",
                split_command_id=split_cmd.id,
                start_command_id=start_cmd.id,
                restart_args=["--conversation", "conv_core_test.01"],
                prior_phase="agent_started",
                prompt_submitted=False,
                lease=lease,
            )
            self.assertEqual(updated["pane_id"], "w1:p9")
            self.assertEqual(updated["terminal_id"], "term-9")
            self.assertEqual(updated["phase"], "agent_started")
            sess = domain.get_session(conn, member["session_id"])
            self.assertEqual(sess.pane_id, "w1:p9")
            self.assertEqual(sess.native_session_id, "conv_core_test.01")
        finally:
            conn.close()


class LaunchBriefTemplateDeliveryTests(unittest.TestCase):
    """M6-04 repeatable Fake-Herdr delivery, immutability, replay, and fail-closed tests."""

    _TEMPLATE_DOC = {
        "schema_version": 1,
        "templates": [
            {
                "id": "m604_e2e_readonly",
                "name": "M6-04 Read-Only Verification",
                "description": "Isolated template for Fake-Herdr delivery verification.",
                "sections": [
                    {
                        "heading": "Objective",
                        "body": "Verify delivery for {{target_scope}} with token {{verify_token}}.",
                    },
                    {
                        "heading": "Deliverable",
                        "body": "Return acknowledgement for {{deliverable}} without editing files.",
                    },
                ],
            }
        ],
        "preferences": {
            "brief": {
                "default_template_id": "m604_e2e_readonly",
                "max_preview_chars": 2000,
            }
        },
    }

    def _setup_project_with_template(self):
        from test_b3_cloud_transport import FakeHerdr, PollClock
        from teamcraft import templates as m604_templates

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        fresh_start.initialize_project_root(str(root))
        doc_path = root / "m604_doc.json"
        doc_path.write_text(json.dumps(self._TEMPLATE_DOC), encoding="utf-8")
        store_dir = root / ".teamcraft" / "templates"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = m604_templates.main([
                "import", str(doc_path),
                "--store", str(store_dir),
                "--imported-at", "2026-12-20T17:30:00Z",
            ])
        self.assertEqual(rc, 0)
        fake = FakeHerdr()
        timer = PollClock()

        def _started() -> None:
            for agent in fake.agents.values():
                if agent.get("agent") == "agy":
                    agent["interactive_ready"] = True
                    agent["agent_session"] = {
                        "agent": "agy",
                        "kind": "id",
                        "source": "herdr:antigravity_cli",
                        "value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    }

        fake.after["start"] = _started
        for patch in (
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=fake),
            mock.patch.object(TEAMCTL, "time", timer),
            mock.patch.object(TEAMCTL, "require_herdr"),
            mock.patch.object(TEAMCTL, "set_member_pane_label"),
            mock.patch.object(TEAMCTL, "preflight_kind"),
            mock.patch.object(TEAMCTL.StateStore, "require_ceo_initialized"),
            mock.patch.object(TEAMCTL, "current_session_identity", return_value={"socket_path": "/fake"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        return root, fake

    def test_launch_agy_with_brief_template_delivers_rendered_text_and_binds_digest(self) -> None:
        from teamcraft import briefs

        root, fake = self._setup_project_with_template()
        args = [
            "launch", "--role", "developer", "--kind", "agy", "--name", "dev_tpl",
            "--read-only", "--task", "Verify brief template delivery",
            "--cwd", str(root),
            "--brief-template", "m604_e2e_readonly",
            "--brief-value", "target_scope=teamcraft/templates.py",
            "--brief-value", "verify_token=TOK-M604-FAKE",
            "--brief-value", "deliverable=ACK-M604",
        ]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(TEAMCTL.main(args), 0, err.getvalue())

        self.assertEqual(fake.effects, ["split", "start", "prompt"])
        self.assertIn("Verify delivery for teamcraft/templates.py with token TOK-M604-FAKE.", fake.prompt)
        self.assertIn("Return acknowledgement for ACK-M604 without editing files.", fake.prompt)
        self.assertNotIn("{{", fake.prompt)
        self.assertNotRegex(fake.prompt, r"\{\{[^}]*\}\}")

        conn = storage.connect(root / ".teamcraft" / "teamcraft.db")
        self.addCleanup(conn.close)
        member = runtime_adapter.team_view(conn)["members"]["dev_tpl"]
        brief = briefs.get_attempt_brief(conn, member["attempt_id"])
        content_obj = json.loads(brief.content)
        self.assertIn("brief_text", content_obj)
        self.assertIn("TOK-M604-FAKE", content_obj["brief_text"])
        self.assertNotIn("{{", content_obj["brief_text"])
        self.assertNotIn("}}", content_obj["brief_text"])
        recomputed = briefs.brief_digest(
            brief.content,
            task_id=brief.task_id,
            attempt_id=brief.attempt_id,
            task_version=brief.task_version,
            brief_version=brief.brief_version,
            deadline_at=brief.deadline_at,
            no_progress_timeout_seconds=brief.no_progress_timeout_seconds,
            poll_interval_seconds=brief.poll_interval_seconds,
        )
        self.assertEqual(recomputed, brief.brief_digest)
        self.assertIn(f"- Brief digest: {brief.brief_digest}", fake.prompt)

        # Immutability: re-preparing with different template values returns the frozen brief.
        replayed_brief = runtime_adapter.prepare_attempt_brief(
            conn, "dev_tpl",
            brief_template="m604_e2e_readonly",
            brief_values={
                "target_scope": "OTHER",
                "verify_token": "OTHER",
                "deliverable": "OTHER",
            },
            brief_store_dir=root / ".teamcraft" / "templates",
        )
        self.assertEqual(replayed_brief.brief_digest, brief.brief_digest)
        self.assertEqual(replayed_brief.content, brief.content)

        # Replay safety: resume inspects without sending a duplicate prompt.
        resume_out, resume_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(resume_out), contextlib.redirect_stderr(resume_err):
            self.assertEqual(TEAMCTL.main(["resume", "dev_tpl", "--cwd", str(root)]), 0, resume_err.getvalue())
        self.assertEqual(fake.effects.count("prompt"), 1)
        self.assertEqual(json.loads(resume_out.getvalue())["prompt_action"], "inspect")

    def test_launch_without_brief_template_keeps_default_brief_unchanged(self) -> None:
        from teamcraft import briefs

        root, fake = self._setup_project_with_template()
        args = [
            "launch", "--role", "developer", "--kind", "agy", "--name", "dev_plain",
            "--read-only", "--task", "Default no-template launch",
            "--cwd", str(root),
        ]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(TEAMCTL.main(args), 0, err.getvalue())

        conn = storage.connect(root / ".teamcraft" / "teamcraft.db")
        self.addCleanup(conn.close)
        member = runtime_adapter.team_view(conn)["members"]["dev_plain"]
        brief = briefs.get_attempt_brief(conn, member["attempt_id"])
        content_obj = json.loads(brief.content)
        self.assertNotIn("brief_text", content_obj)
        self.assertNotIn("brief_text", fake.prompt)

    def test_launch_brief_template_fail_closed_leaves_zero_herdr_or_member_effects(self) -> None:
        cases = (
            ("unknown_template", ["--brief-template", "does_not_exist"], "is not in the active config"),
            ("missing_value", ["--brief-template", "m604_e2e_readonly", "--brief-value", "target_scope=a"], "missing placeholders"),
            ("malformed_value", ["--brief-template", "m604_e2e_readonly", "--brief-value", "no_equals"], "expects KEY=VALUE"),
            (
                "brace_injection",
                [
                    "--brief-template", "m604_e2e_readonly",
                    "--brief-value", "target_scope={{bad}}",
                    "--brief-value", "verify_token=t1",
                    "--brief-value", "deliverable=d1",
                ],
                "contains brace characters",
            ),
            ("orphan_value", ["--brief-value", "target_scope=a"], "requires --brief-template"),
        )
        for label, extra, expected_err in cases:
            with self.subTest(case=label):
                root, fake = self._setup_project_with_template()
                args = [
                    "launch", "--role", "developer", "--kind", "agy", "--name", f"fail_{label}",
                    "--read-only", "--task", "Fail-closed check",
                    "--cwd", str(root), *extra,
                ]
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = TEAMCTL.main(args)
                self.assertNotEqual(rc, 0)
                self.assertIn(expected_err, err.getvalue())
                self.assertEqual(fake.effects, [])
                conn = storage.connect(root / ".teamcraft" / "teamcraft.db")
                try:
                    self.assertIsNone(runtime_adapter.team_view(conn))
                finally:
                    conn.close()


class RolePresetLaunchTests(unittest.TestCase):
    """Phase 3 --use-role-preset contract tests covering CTO matrix P01-P13."""

    def _make_root(self, *, with_profiles: bool = True) -> Path:
        folder = tempfile.TemporaryDirectory(prefix="tc-preset-cli-")
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        if with_profiles:
            prof_dir = root / ".opencode" / "agents"
            prof_dir.mkdir(parents=True, exist_ok=True)
            for name in (
                "herdr-ceo.md", "herdr-cto.md", "herdr-developer.md",
                "herdr-designer.md", "herdr-tester.md", "herdr-custom.md",
            ):
                (prof_dir / name).write_text("# profile\n", encoding="utf-8")
        return root

    def _setup_fake_herdr(self, root: Path):
        from test_b3_cloud_transport import FakeHerdr, PollClock

        fake = FakeHerdr()
        timer = PollClock()

        def _started() -> None:
            for agent in fake.agents.values():
                agent["interactive_ready"] = True
                agent["agent_session"] = {
                    "agent": agent.get("agent", "opencode"),
                    "kind": "id",
                    "source": "herdr:opencode",
                    "value": "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                }

        fake.after["start"] = _started
        for patch in (
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=fake),
            mock.patch.object(TEAMCTL, "time", timer),
            mock.patch.object(TEAMCTL, "require_herdr"),
            mock.patch.object(TEAMCTL, "set_member_pane_label"),
            mock.patch.object(TEAMCTL, "preflight_kind"),
            mock.patch.object(TEAMCTL.StateStore, "require_ceo_initialized"),
            mock.patch.object(TEAMCTL, "current_session_identity", return_value={"socket_path": "/fake"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def test_p01_disabled_never_reads_presets_even_when_corrupt_or_symlink(self) -> None:
        root = self._make_root()
        tc_dir = root / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        (tc_dir / "role_presets.json").write_text("{broken json", encoding="utf-8")
        self._setup_fake_herdr(root)

        with mock.patch.object(
            TEAMCTL._role_presets, "read_role_preset_state",
            side_effect=AssertionError("must not read presets when flag is omitted"),
        ):
            # Missing --kind without --use-role-preset keeps historical error
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = TEAMCTL.main([
                    "launch", "--role", "test", "--name", "qa_plain",
                    "--read-only", "--task", "check", "--cwd", str(root),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("--kind is required", err.getvalue())

            # Normal launch succeeds without touching corrupt role_presets.json
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = TEAMCTL.main([
                    "launch", "--role", "test", "--kind", "opencode", "--name", "qa_ok",
                    "--read-only", "--task", "check", "--cwd", str(root),
                ])
            self.assertEqual(rc, 0, err.getvalue())

        # Exact flag spelling: --use-role is rejected with exit code 2; --read still abbreviates --read-only
        parser = TEAMCTL.build_parser()
        abbrev_ok = parser.parse_args([
            "launch", "--role", "test", "--kind", "opencode",
            "--name", "qa2", "--read", "--task", "t",
        ])
        self.assertTrue(abbrev_ok.read_only)
        with self.assertRaises(SystemExit) as sysexit:
            parser.parse_args([
                "launch", "--role", "test", "--use-role",
                "--name", "qa2", "--read-only", "--task", "t",
            ])
        self.assertEqual(sysexit.exception.code, 2)

    def test_p02_p03_roles_kind_conflict_and_unavailable_core(self) -> None:
        root = self._make_root()
        # Write local opencode presets for all 6 roles so we can verify role_key resolution
        tc_dir = root / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        doc = {
            "schema_version": 1,
            "roles": {
                rk: {
                    "harness": "opencode",
                    "provider": "razer",
                    "model": f"model-{rk}",
                    "reasoning_effort": None,
                }
                for rk in ("ceo", "cto", "dev", "design", "test", "doc")
            },
        }
        (tc_dir / "role_presets.json").write_text(json.dumps(doc), encoding="utf-8")

        cases = (
            ("ceo", "ceo"), ("cto", "cto"),
            ("dev", "dev"), ("developer", "dev"),
            ("design", "design"), ("designer", "design"),
            ("test", "test"), ("tester", "test"),
            ("doc", "doc"),
        )
        for cli_role, expected_key in cases:
            args = TEAMCTL.build_parser().parse_args([
                "launch", "--role", cli_role, "--use-role-preset",
                "--name", "w1", "--read-only", "--task", "t", "--cwd", str(root),
            ])
            resolved = TEAMCTL._resolve_role_preset_launch(args, root)
            self.assertEqual(resolved.role_key, expected_key)
            self.assertEqual(resolved.opencode_model, f"razer/model-{expected_key}")

        # custom rejected
        custom_args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "custom", "--responsibility", "own x",
            "--use-role-preset", "--name", "c1", "--read-only", "--task", "t",
            "--cwd", str(root),
        ])
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._resolve_role_preset_launch(custom_args, root)
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_UNSUPPORTED_ROLE)

        # kind conflict rejected; matching kind accepted
        conflict_args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "test", "--kind", "codex", "--use-role-preset",
            "--name", "t1", "--read-only", "--task", "t", "--cwd", str(root),
        ])
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._resolve_role_preset_launch(conflict_args, root)
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_KIND_CONFLICT)

        matching_args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "test", "--kind", "opencode", "--use-role-preset",
            "--name", "t1", "--read-only", "--task", "t", "--cwd", str(root),
        ])
        self.assertEqual(
            TEAMCTL._resolve_role_preset_launch(matching_args, root).kind, "opencode"
        )

        # Missing core role_presets -> role_preset_unavailable
        with mock.patch.object(TEAMCTL, "_role_presets", None):
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(matching_args, root)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_UNAVAILABLE)

    def test_p04_missing_file_defaults_and_sparse_cwd_override(self) -> None:
        root = self._make_root()
        args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "test", "--use-role-preset",
            "--name", "qa1", "--read-only", "--task", "t", "--cwd", str(root),
        ])
        resolved = TEAMCTL._resolve_role_preset_launch(args, root)
        self.assertEqual(resolved.kind, "opencode")
        self.assertEqual(resolved.opencode_model, "razer/qwen4-35b-a3b")

        # Sparse override for dev in --cwd while test still uses built-in default
        tc_dir = root / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        (tc_dir / "role_presets.json").write_text(
            json.dumps({
                "schema_version": 1,
                "roles": {
                    "dev": {
                        "harness": "opencode",
                        "provider": "omlx",
                        "model": "qwen-local",
                        "reasoning_effort": None,
                    }
                },
            }),
            encoding="utf-8",
        )
        dev_args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "dev", "--use-role-preset",
            "--name", "dev1", "--read-only", "--task", "t", "--cwd", str(root),
        ])
        self.assertEqual(
            TEAMCTL._resolve_role_preset_launch(dev_args, root).opencode_model,
            "omlx/qwen-local",
        )
        self.assertEqual(
            TEAMCTL._resolve_role_preset_launch(args, root).opencode_model,
            "razer/qwen4-35b-a3b",
        )

    def test_p05_invalid_files_fifo_symlink_oversize_fixed_error_no_leak(self) -> None:
        import os

        secret_marker = "sk-ant-api03-SUPERSECRETVALUE1234567890"
        bad_cases = (
            ("non_utf8", b"\xff\xfe\xfd"),
            ("duplicate_key", b'{"schema_version":1,"schema_version":1,"roles":{}}'),
            ("oversized", b'{"schema_version":1,"roles":{}}' + b" " * (65 * 1024)),
            ("secret_json", json.dumps({"schema_version": 1, "roles": {}, "leak": secret_marker}).encode()),
        )
        for label, payload in bad_cases:
            with self.subTest(case=label):
                root = self._make_root()
                tc_dir = root / ".teamcraft"
                tc_dir.mkdir(parents=True, exist_ok=True)
                (tc_dir / "role_presets.json").write_bytes(payload)
                args = TEAMCTL.build_parser().parse_args([
                    "launch", "--role", "test", "--use-role-preset",
                    "--name", "qa1", "--read-only", "--task", "t", "--cwd", str(root),
                ])
                with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                    TEAMCTL._resolve_role_preset_launch(args, root)
                self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_INVALID)
                self.assertIsNone(ctx.exception.__cause__)
                self.assertNotIn(str(root), str(ctx.exception))
                self.assertNotIn(secret_marker, str(ctx.exception))

        # Directory at role_presets.json
        root_dir = self._make_root()
        (root_dir / ".teamcraft" / "role_presets.json").mkdir(parents=True)
        args = TEAMCTL.build_parser().parse_args([
            "launch", "--role", "test", "--use-role-preset",
            "--name", "qa1", "--read-only", "--task", "t", "--cwd", str(root_dir),
        ])
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._resolve_role_preset_launch(args, root_dir)
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_INVALID)

        # Symlink at role_presets.json
        root_lnk = self._make_root()
        (root_lnk / ".teamcraft").mkdir(parents=True)
        target = root_lnk / "outside.json"
        target.write_text('{"schema_version":1,"roles":{}}', encoding="utf-8")
        (root_lnk / ".teamcraft" / "role_presets.json").symlink_to(target)
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._resolve_role_preset_launch(args, root_lnk)
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_INVALID)

        # FIFO at role_presets.json (non-blocking)
        if hasattr(os, "mkfifo"):
            import time as _time

            root_fifo = self._make_root()
            (root_fifo / ".teamcraft").mkdir(parents=True)
            os.mkfifo(root_fifo / ".teamcraft" / "role_presets.json")
            t0 = _time.monotonic()
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(args, root_fifo)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_INVALID)
            self.assertLess(_time.monotonic() - t0, 2.0)

    def test_p06_p07_p11_four_harness_synthesis_overrides_and_query_roundtrip(self) -> None:
        from teamcraft import query as query_core

        # 1. OpenCode (v1 vs v2+, effort suffix check)
        oc_v1 = TEAMCTL._synthesize_role_preset_args(
            role="test", harness="opencode", provider="razer",
            model="qwen4-35b-a3b", reasoning_effort=None, standalone=False,
        )
        self.assertEqual(oc_v1.opencode_model, "razer/qwen4-35b-a3b")
        self.assertEqual(oc_v1.agent_args, ("--auto",))
        oc_v2 = TEAMCTL._synthesize_role_preset_args(
            role="test", harness="opencode", provider="razer",
            model="qwen4-35b-a3b", reasoning_effort=None, standalone=True,
        )
        self.assertEqual(oc_v2.agent_args, ("--auto", "--standalone"))

        # OpenCode effort mismatch rejected; matching suffix accepted
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._synthesize_role_preset_args(
                role="test", harness="opencode", provider="razer",
                model="qwen4-35b-a3b", reasoning_effort="high",
            )
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_EFFORT_UNSUPPORTED)
        oc_suffix = TEAMCTL._synthesize_role_preset_args(
            role="test", harness="opencode", provider="razer",
            model="qwen4-35b-high", reasoning_effort="high",
        )
        self.assertEqual(oc_suffix.opencode_model, "razer/qwen4-35b-high")

        # OpenCode explicit --opencode-model override & conflicting --agent-arg
        oc_over = TEAMCTL._synthesize_role_preset_args(
            role="test", harness="opencode", provider="razer",
            model="qwen4-35b-a3b", reasoning_effort=None,
            explicit_opencode_model="omlx/qwen-local",
        )
        self.assertEqual(oc_over.opencode_model, "omlx/qwen-local")
        for bad_arg in (["--server", "http://x"], ["-m", "foo"], ["--model=foo"], ["-c"], ["-s", "1"], ["--effort", "high"]):
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._synthesize_role_preset_args(
                    role="test", harness="opencode", provider="razer",
                    model="qwen4-35b-a3b", reasoning_effort=None,
                    user_args=bad_arg,
                )
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_ARGUMENT_CONFLICT)

        # OpenCode > 200 chars combined rejected
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._synthesize_role_preset_args(
                role="test", harness="opencode", provider="p" * 100,
                model="m" * 101, reasoning_effort=None,
            )
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_ARGUMENT_CONFLICT)

        # 2. Codex synthesis + override + duplicate rejection
        cdx = TEAMCTL._synthesize_role_preset_args(
            role="cto", harness="codex", provider="openai",
            model="gpt-6.3-astra", reasoning_effort="medium",
        )
        self.assertEqual(
            cdx.agent_args,
            ("--no-daemon", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="medium"'),
        )
        cdx_over = TEAMCTL._synthesize_role_preset_args(
            role="cto", harness="codex", provider="openai",
            model="gpt-6.3-astra", reasoning_effort="medium",
            user_args=["--model=gpt-6.4", "-c", 'model_reasoning_effort="high"'],
        )
        self.assertEqual(
            cdx_over.agent_args,
            ("--no-daemon", "-m", "gpt-6.4", "-c", 'model_reasoning_effort="high"'),
        )
        for bad_cdx in (
            ["-m", "a", "--model", "b"],
            ["-m"],
            ["-mfoo"],
            ["--effort", "high"],
            ["-c", 'model="a"', "-m", "b"],
        ):
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._synthesize_role_preset_args(
                    role="cto", harness="codex", provider="openai",
                    model="gpt-6.3-astra", reasoning_effort="medium",
                    user_args=bad_cdx,
                )
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_ARGUMENT_CONFLICT)

        # 3. AGY synthesis + suffix validation + --effort rejection
        agy = TEAMCTL._synthesize_role_preset_args(
            role="dev", harness="agy", provider="google",
            model="gemini-4-neon-high", reasoning_effort="high",
        )
        self.assertEqual(agy.agent_args, ("--model", "gemini-4-neon-high"))
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._synthesize_role_preset_args(
                role="dev", harness="agy", provider="google",
                model="gemini-4-neon-medium", reasoning_effort="high",
            )
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_EFFORT_UNSUPPORTED)
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._synthesize_role_preset_args(
                role="dev", harness="agy", provider="google",
                model="gemini-4-neon-high", reasoning_effort="high",
                user_args=["--effort", "low"],
            )
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_EFFORT_UNSUPPORTED)

        # 4. Claude synthesis + effort allowlist
        cld = TEAMCTL._synthesize_role_preset_args(
            role="dev", harness="claude", provider="anthropic",
            model="claude-example", reasoning_effort="high",
        )
        self.assertEqual(cld.agent_args, ("--model", "claude-example", "--effort", "high"))
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._synthesize_role_preset_args(
                role="dev", harness="claude", provider="anthropic",
                model="claude-example", reasoning_effort="xhigh",
            )
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_EFFORT_UNSUPPORTED)

        # P11: Query reverse-parsing round-trip for all 4 harnesses
        oc_row = {
            "opencode_config_content": json.dumps({"model": oc_v1.opencode_model}),
            "agent_args_json": json.dumps(list(oc_v1.agent_args)),
        }
        self.assertEqual(
            query_core._launch_models_with_source(oc_row),
            ("razer/qwen4-35b-a3b", None, "unconfigured"),
        )
        cdx_row = {
            "opencode_config_content": None,
            "agent_args_json": json.dumps(list(cdx.agent_args)),
        }
        self.assertEqual(
            query_core._launch_models_with_source(cdx_row),
            ("gpt-6.3-astra", "medium", "explicit_arg"),
        )
        agy_row = {
            "opencode_config_content": None,
            "agent_args_json": json.dumps(list(agy.agent_args)),
        }
        self.assertEqual(
            query_core._launch_models_with_source(agy_row),
            ("gemini-4-neon-high", "high", "model_suffix"),
        )
        cld_row = {
            "opencode_config_content": None,
            "agent_args_json": json.dumps(list(cld.agent_args)),
        }
        self.assertEqual(
            query_core._launch_models_with_source(cld_row),
            ("claude-example", "high", "explicit_arg"),
        )

    def test_p08_routing_and_scheduled_mutual_exclusion(self) -> None:
        root = self._make_root()
        parser = TEAMCTL.build_parser()
        conflict_argvs = (
            ["launch", "--role", "test", "--use-role-preset", "--route", "--name", "a1", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--route-risk", "high", "--name", "a2", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--route-tag", "code", "--name", "a3", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--route-catalog", "/tmp/c.json", "--name", "a4", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--route-actor", "alice", "--name", "a5", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--route-override-reason", "why", "--name", "a6", "--read-only", "--task", "t", "--cwd", str(root)],
            ["launch", "--role", "test", "--use-role-preset", "--scheduled-task-id", "task-1", "--name", "a7", "--cwd", str(root)],
        )
        for argv in conflict_argvs:
            args = parser.parse_args(argv)
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(args, root)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_ROUTING_CONFLICT)

        # Direct _scheduled_launch_operation defensive check
        sched_args = parser.parse_args([
            "launch", "--role", "test", "--use-role-preset", "--route",
            "--scheduled-task-id", "task-1", "--name", "a8", "--cwd", str(root),
        ])
        with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
            TEAMCTL._scheduled_launch_operation(sched_args)
        self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_ROUTING_CONFLICT)

    def test_p09_reserved_pairs_deepseek_and_forged_native_providers(self) -> None:
        root = self._make_root()
        parser = TEAMCTL.build_parser()

        # Built-in defaults for ceo/cto/dev/design/doc are all reserved cloud pairs -> cloud_task_required
        for role in ("ceo", "cto", "dev", "design", "doc"):
            args = parser.parse_args([
                "launch", "--role", role, "--use-role-preset",
                "--name", f"m_{role}", "--read-only", "--task", "t", "--cwd", str(root),
            ])
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(args, root)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_CLOUD_TASK_REQUIRED)

        # OpenCode explicit override to deepseek/ (including mixed case) -> cloud_task_required
        for bad_model in ("deepseek/deepseek-flash", "DeepSeek/deepseek-flash"):
            args = parser.parse_args([
                "launch", "--role", "test", "--use-role-preset",
                "--opencode-model", bad_model,
                "--name", "qa_ds", "--read-only", "--task", "t", "--cwd", str(root),
            ])
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(args, root)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_CLOUD_TASK_REQUIRED)

        # Forged native providers (codex/local, agy/local, claude/local) -> role_preset_provider_unsupported
        tc_dir = root / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        for harness in ("codex", "agy", "claude"):
            (tc_dir / "role_presets.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "roles": {
                        "test": {
                            "harness": harness,
                            "provider": "local",
                            "model": "some-model",
                            "reasoning_effort": None,
                        }
                    },
                }),
                encoding="utf-8",
            )
            args = parser.parse_args([
                "launch", "--role", "test", "--use-role-preset",
                "--name", f"forged_{harness}", "--read-only", "--task", "t", "--cwd", str(root),
            ])
            with self.assertRaises(TEAMCTL.TeamctlError) as ctx:
                TEAMCTL._resolve_role_preset_launch(args, root)
            self.assertEqual(str(ctx.exception), TEAMCTL.ROLE_PRESET_ERR_PROVIDER_UNSUPPORTED)

    def test_p10_preset_failure_before_lock_db_or_herdr(self) -> None:
        root = self._make_root()
        tc_dir = root / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        (tc_dir / "role_presets.json").write_text("{corrupt", encoding="utf-8")
        fake = self._setup_fake_herdr(root)

        with mock.patch.object(
            TEAMCTL, "StateStore", side_effect=AssertionError("StateStore must not be instantiated on preset failure")
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = TEAMCTL.main([
                    "launch", "--role", "test", "--use-role-preset",
                    "--name", "qa_fail", "--read-only", "--task", "t", "--cwd", str(root),
                ])
        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue().strip(), f"teamctl: {TEAMCTL.ROLE_PRESET_ERR_INVALID}")
        self.assertEqual(fake.effects, [])
        self.assertFalse((tc_dir / "teamcraft.db").exists())

    def test_p13_launch_with_preset_and_resume_preserves_original_config(self) -> None:
        root = self._make_root()
        fresh_start.initialize_project_root(str(root))
        fake = self._setup_fake_herdr(root)

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = TEAMCTL.main([
                "launch", "--role", "test", "--use-role-preset",
                "--name", "qa_preset", "--read-only", "--task", "Run acceptance",
                "--cwd", str(root),
            ])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(fake.effects, ["split", "start", "prompt"])

        conn = storage.connect(root / ".teamcraft" / "teamcraft.db")
        try:
            member = runtime_adapter.team_view(conn)["members"]["qa_preset"]
            self.assertEqual(member["role"], "tester")
            self.assertEqual(member["kind"], "opencode")
            cfg = json.loads(member["opencode_config_content"])
            self.assertEqual(cfg["model"], "razer/qwen4-35b-a3b")
            self.assertEqual(cfg["agents"]["herdr-tester"]["model"], "razer/qwen4-35b-a3b")
        finally:
            conn.close()

        # Mutate role_presets.json after launch; resume must NOT re-read or alter existing member
        (root / ".teamcraft" / "role_presets.json").write_text(
            json.dumps({
                "schema_version": 1,
                "roles": {
                    "test": {
                        "harness": "opencode",
                        "provider": "omlx",
                        "model": "qwen-updated",
                        "reasoning_effort": None,
                    }
                },
            }),
            encoding="utf-8",
        )
        with mock.patch.object(
            TEAMCTL._role_presets, "read_role_preset_state",
            side_effect=AssertionError("resume must never read role_presets.json"),
        ):
            r_out, r_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(r_out), contextlib.redirect_stderr(r_err):
                rc_resume = TEAMCTL.main(["resume", "qa_preset", "--cwd", str(root)])
            self.assertEqual(rc_resume, 0, r_err.getvalue())

        conn = storage.connect(root / ".teamcraft" / "teamcraft.db")
        try:
            member_after = runtime_adapter.team_view(conn)["members"]["qa_preset"]
            self.assertEqual(
                json.loads(member_after["opencode_config_content"])["model"],
                "razer/qwen4-35b-a3b",
            )
        finally:
            conn.close()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
