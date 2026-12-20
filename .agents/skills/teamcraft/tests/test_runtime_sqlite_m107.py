"""M1-07 CLI-level SQLite runtime contract (durable commands, leases, resume).

Drives the real ``teamctl.main`` against synthetic temp roots with Herdr fully
stubbed.  Where the compat suite freezes the frozen output/dict shapes, this
file pins the NEW runtime guarantees: every Herdr side effect is claimed in
``teamcraft.db`` BEFORE it executes, ambiguous outcomes become UNKNOWN and are
settled only by resume inspection (never a blind resend), a stale leader can
never commit success, and no JSON runtime state is ever created.
"""

from __future__ import annotations

import io
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import scheduler

from test_compat_contract import (
    AGENT_SESSION,
    CHILD_PANE_ID,
    PARENT_PANE_ID,
    HerdrDouble,
    make_member,
    teamctl,
)


class _FarClock:
    """Fixed clock far enough ahead to expire any operation lease."""

    def now(self) -> datetime:
        return datetime(2027, 1, 1, tzinfo=timezone.utc)


class SqliteRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.root_resolved = self.root.resolve()
        self.socket = self.root / "herdr.sock"
        self.socket.touch()
        self.env = mock.patch.dict(os.environ, {
            "HERDR_ENV": "1",
            "HERDR_SOCKET_PATH": str(self.socket),
            "HERDR_PANE_ID": PARENT_PANE_ID,
        })
        self.env.start()
        # CI runners have no herdr executable.  Stub ONLY the
        # executable-presence gate (preflight_kind -> supported_kinds' real
        # `herdr agent` subprocess + shutil.which PATH probe), which carries
        # no runtime state effect.  Every actual Herdr effect still flows
        # through the per-test run_herdr double and is asserted there.
        self.gate = mock.patch.object(teamctl, "preflight_kind")
        self.gate.start()
        # These tests target command durability and lifecycle ordering. The
        # production CEO admission path is exercised separately by M2-08.
        self.ceo_gate = mock.patch.object(teamctl.StateStore,
            "require_ceo_initialized", return_value=None)
        self.ceo_gate.start()
        self.session = teamctl.current_session_identity()
        self.store = teamctl.StateStore(self.root_resolved)

    def tearDown(self) -> None:
        self.ceo_gate.stop()
        self.gate.stop()
        self.env.stop()
        self.temp.cleanup()

    # ---------------------------------------------------------- helpers

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = teamctl.main(argv)
        return code, out.getvalue(), err.getvalue()

    def launch(self, double):
        argv = ["launch", "--role", "developer", "--kind", "codex",
                "--name", "dev", "--task", "Implement the assigned scope.",
                "--ownership", "src/api/**", "--cwd", str(self.root_resolved)]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            return self.run_main(argv)

    def db(self, sql, params=()):
        conn = sqlite3.connect(self.store.db_path)
        try:
            return [tuple(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    def stage_states(self, stage, member="dev"):
        return [str(row[0]) for row in self.db(
            "SELECT state FROM commands WHERE kind = ?"
            " AND json_extract(payload_json, '$.member') = ?"
            " ORDER BY requested_at, id",
            (stage, member),
        )]

    # ------------------------------------------- durability BEFORE the effect

    def test_launch_persists_confirmed_commands_and_never_writes_json(self):
        double = HerdrDouble()
        code, out, err = self.launch(double)
        self.assertEqual(code, 0, err)
        self.assertFalse((self.root_resolved / ".teamcraft"
                         / "state.json").exists())
        self.assertTrue(self.store.db_path.is_file())
        self.assertEqual(self.stage_states("pane.split"), ["confirmed"])
        self.assertEqual(self.stage_states("agent.start"), ["confirmed"])
        self.assertEqual(self.stage_states("agent.prompt"), ["confirmed"])
        payload = json.loads(self.db("SELECT payload_json FROM commands WHERE kind='agent.prompt'")[0][0])
        self.assertEqual(hashlib.sha256(payload["brief_content"].encode("utf-8")).hexdigest(), payload["prompt_sha256"])
        self.assertEqual(payload["prompt_sha256"], payload["rendered_prompt_sha256"])
        prompt_call = next(call for call in double.calls if call[:2] == ["agent", "prompt"])
        self.assertEqual(prompt_call[3], payload["brief_content"])
        self.assertEqual(hashlib.sha256(prompt_call[3].encode("utf-8")).hexdigest(), payload["rendered_prompt_sha256"])
        events = self.db("SELECT COUNT(*) FROM events")[0][0]
        self.assertGreaterEqual(int(events), 6)
        view = self.store.read_unlocked()
        member = view["members"]["dev"]
        self.assertEqual(member["phase"], "prompt_submitted")
        self.assertIsNotNone(member["task_id"])
        self.assertIsNotNone(member["attempt_id"])
        self.assertIsNotNone(member["session_id"])
        project_id = self.db("SELECT id FROM projects WHERE repo_path=?",
                             (str(self.root_resolved),))[0][0]
        self.assertIsNotNone(project_id)
        rows = self.db("SELECT scope, state FROM leader_lease")
        self.assertEqual(rows, [(teamctl._leader.project_scope(project_id), "released")])

    def test_agy_launch_waits_for_interactive_readiness_and_reconciles_native(self):
        class DelayedReadyAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")
                self.get_count = 0
                self.prompted = False
                self.observations = []

            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "prompt"]:
                    self.prompted = True
                result = super().__call__(arguments, **kwargs)
                if args[:2] == ["agent", "get"]:
                    self.get_count += 1
                    agent = result["result"]["agent"]
                    agent["interactive_ready"] = self.get_count >= 3
                    agent["agent_status"] = "done" if self.prompted else "working"
                    self.observations.append({
                        "ready": agent["interactive_ready"],
                        "prompted": self.prompted,
                        "status": agent["agent_status"],
                    })
                return result

        double = DelayedReadyAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, out, err = self.run_main(argv)

        self.assertEqual(code, 0, err)
        prompt_index = next(
            index for index, call in enumerate(double.calls)
            if call[:2] == ["agent", "prompt"]
        )
        get_before_prompt = sum(
            call[:2] == ["agent", "get"] for call in double.calls[:prompt_index]
        )
        self.assertGreaterEqual(get_before_prompt, 3)
        self.assertTrue(any(
            item["ready"] and not item["prompted"]
            for item in double.observations
        ))
        payload = json.loads(out)
        self.assertEqual(payload["phase"], "prompt_submitted")
        self.assertEqual(payload["agent_state"], "done")
        member = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(member["live_state"], "done")
        self.assertEqual(member["agent_session"], double.agent_session())
        event_kinds = self.db(
            "SELECT kind FROM events WHERE attempt_id=? ORDER BY seq",
            (member["attempt_id"],),
        )
        self.assertIn(("member.native_verified",), event_kinds)

    def test_agy_readiness_timeout_never_sends_prompt(self):
        class NeverReadyAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "get"]:
                    result["result"]["agent"]["interactive_ready"] = False
                return result

        double = NeverReadyAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl, "AGY_PROMPT_READINESS_WAIT_SECONDS", 0):
            code, _out, err = self.run_main(argv)

        self.assertEqual(code, 1)
        self.assertIn("prompt not sent", err)
        self.assertFalse(any(
            call[:2] == ["agent", "prompt"] for call in double.calls
        ))
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])

    def test_agy_opaque_session_working_to_done_watch_and_unavailable_usage(self):
        class OpaqueAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")

            def agent_session(self):
                return {
                    "agent": "agy", "kind": "id",
                    "value": "conv_opaque.phase3-01",
                    "source": "herdr:antigravity_cli",
                }

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "get"]:
                    result["result"]["agent"]["interactive_ready"] = True
                return result

        double = OpaqueAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        member = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(member["agent_session"]["value"], "conv_opaque.phase3-01")
        self.assertEqual(member["agent_session"]["source"], "herdr:antigravity_cli")

        # Observe working -> done through opt-in worker watch.
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code1, _out1, err1 = self.run_main([
                "status", "--record-worker-activity", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code1, 0, err1)
        double.status = "done"
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code2, _out2, err2 = self.run_main([
                "status", "--record-worker-activity", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code2, 0, err2)
        kinds = [row[0] for row in self.db(
            "SELECT kind FROM events WHERE attempt_id=? ORDER BY seq",
            (member["attempt_id"],),
        )]
        self.assertIn("member.native_verified", kinds)
        self.assertIn("wake.worker_active", kinds)
        self.assertIn("watch.worker_settled", kinds)
        self.assertLess(
            kinds.index("wake.worker_active"),
            kinds.index("watch.worker_settled"),
        )

        # Complete attempt and verify strict usage collection stays unavailable
        # (never fabricates tokens while agy_usage._PRODUCTION_VERIFIED is False).
        from teamcraft import agy_usage

        with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
            with mock.patch.object(teamctl, "run_herdr", side_effect=double):
                code3, _out3, err3 = self.run_main([
                    "complete", "dev", "--cwd", str(self.root_resolved),
                ])
            self.assertEqual(code3, 0, err3)
            conn = self.store._connect()
            try:
                project_id = self.store.ensure_project()
                final = teamctl._adapter.harness_usage.collect_terminal_usage(
                    conn, project_id, member["attempt_id"],
                    sessions_root=self.root_resolved,
                )
                payload = json.loads(final.payload_json)
                usage_rows = conn.execute(
                    "SELECT COUNT(*) FROM events WHERE kind='usage.recorded' AND attempt_id=?",
                    (member["attempt_id"],),
                ).fetchone()[0]
            finally:
                conn.close()
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["reason_code"], "reader_unavailable")
        self.assertIsNone(payload["usage_id"])
        self.assertIsNone(payload["ledger_digest"])
        self.assertEqual(usage_rows, 0)

    def test_agy_wrong_native_source_is_refused_as_conflict(self):
        class SpoofedSourceAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")
                self.agent_gets = 0

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["pane", "current"] and "--pane" in args:
                    result["result"]["pane"]["agent_session"] = None
                if args[:2] == ["agent", "get"]:
                    self.agent_gets += 1
                    result["result"]["agent"]["interactive_ready"] = True
                    if self.agent_gets == 1:
                        result["result"]["agent"]["agent_session"] = None
                    else:
                        result["result"]["agent"]["agent_session"] = {
                            "agent": "agy", "kind": "id",
                            "value": "conv_opaque.phase3-02",
                            "source": "herdr:codex",
                        }
                return result

        double = SpoofedSourceAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main(argv)
        self.assertEqual(code, 1)
        self.assertIn("worker target conflict; prompt not sent", err)
        self.assertFalse(any(
            call[:2] == ["agent", "prompt"] for call in double.calls
        ))
        self.assertEqual(self.db(
            "SELECT COUNT(*) FROM events WHERE kind='member.native_verified'",
        )[0][0], 0)

    def test_agy_near_boundary_readiness_wait_preserves_observation_window(self):
        class SlowReadyAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")
                self.polls = 0

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "get"]:
                    self.polls += 1
                    result["result"]["agent"]["interactive_ready"] = self.polls >= 2
                return result

        double = SlowReadyAgy()
        # Simulate 9.5 seconds elapsing during readiness polling before ready=True.
        orig_window = teamctl._worker_window
        window_calls = 0

        def simulated_window(store, attempt_id, command_id):
            nonlocal window_calls
            window_calls += 1
            remaining = orig_window(store, attempt_id, command_id)
            if remaining is None:
                return None
            return remaining - (9.5 if window_calls >= 2 else 0.0)

        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl, "_worker_window", side_effect=simulated_window), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        self.assertTrue(any(
            call[:2] == ["agent", "prompt"] for call in double.calls
        ))

    def test_agy_launch_with_wait_avoids_stalled_herdr_wait_and_reconciles_native(self):
        class StallOnWaitAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")
                self.get_count = 0
                self.prompted = False

            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "prompt"]:
                    if "--wait" in args:
                        raise teamctl.TeamctlError(
                            '{"error":{"code":"agent_prompt_stalled",'
                            '"message":"no working/blocked within 5s"}}'
                        )
                    self.prompted = True
                result = super().__call__(arguments, **kwargs)
                if args[:2] == ["agent", "get"]:
                    self.get_count += 1
                    agent = result["result"]["agent"]
                    agent["interactive_ready"] = self.get_count >= 2
                    agent["agent_status"] = "done" if self.prompted else "working"
                return result

        double = StallOnWaitAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev", "--wait", "--timeout-ms", "30000",
            "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, out, err = self.run_main(argv)

        self.assertEqual(code, 0, err)
        prompt_calls = [call for call in double.calls if call[:2] == ["agent", "prompt"]]
        self.assertEqual(len(prompt_calls), 1)
        self.assertNotIn("--wait", prompt_calls[0])
        self.assertNotIn("--timeout", prompt_calls[0])
        payload = json.loads(out)
        self.assertEqual(payload["phase"], "prompt_submitted")
        self.assertEqual(payload["agent_state"], "done")
        member = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(member["phase"], "prompt_submitted")
        self.assertEqual(member["agent_session"], double.agent_session())
        prompt_cmd_payload = json.loads(
            self.db("SELECT payload_json FROM commands WHERE kind='agent.prompt'")[0][0]
        )
        self.assertFalse(prompt_cmd_payload["wait"])
        event_kinds = self.db(
            "SELECT kind FROM events WHERE attempt_id=? ORDER BY seq",
            (member["attempt_id"],),
        )
        self.assertIn(("member.native_verified",), event_kinds)

    def test_codex_and_opencode_launch_with_wait_preserve_herdr_wait(self):
        profile = self.root_resolved / ".opencode" / "agents" / "herdr-developer.md"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("# developer profile\n", encoding="utf-8")
        for idx, kind in enumerate(("codex", "opencode")):
            with self.subTest(kind=kind):
                name = f"dev_{kind}_{idx}"
                double = HerdrDouble(occupant_name=name, kind=kind, status="working")
                argv = [
                    "launch", "--role", "developer", "--kind", kind,
                    "--name", name, "--wait", "--timeout-ms", "30000",
                    "--task", "Implement the assigned scope.",
                    "--ownership", f"src/wait_{kind}/**",
                    "--cwd", str(self.root_resolved),
                ]
                with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                        mock.patch.object(teamctl.time, "sleep"):
                    code, out, err = self.run_main(argv)
                self.assertEqual(code, 0, err)
                prompt_calls = [
                    call for call in double.calls if call[:2] == ["agent", "prompt"]
                ]
                self.assertEqual(len(prompt_calls), 1)
                self.assertIn("--wait", prompt_calls[0])
                self.assertIn("--timeout", prompt_calls[0])
                self.assertIn("30000", prompt_calls[0])
                self.assertEqual(json.loads(out)["phase"], "prompt_submitted")
                prompt_cmd_payload = json.loads(self.db(
                    "SELECT payload_json FROM commands WHERE kind='agent.prompt'"
                    " AND json_extract(payload_json, '$.member') = ?",
                    (name,),
                )[0][0])
                self.assertTrue(prompt_cmd_payload["wait"])

    def test_agy_launch_with_model_and_no_server_derives_selection_and_passes_native_binding(self):
        class ReadyAgy(HerdrDouble):
            def __init__(self):
                super().__init__(kind="agy", status="working")

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "get"]:
                    result["result"]["agent"]["interactive_ready"] = True
                return result

        double = ReadyAgy()
        argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev",
            "--agent-arg=--model", "--agent-arg=gemini-4-neon-high",
            "--agent-arg=--no-server",
            "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, out, err = self.run_main(argv)

        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["phase"], "prompt_submitted")
        start_call = next(call for call in double.calls if call[:2] == ["agent", "start"])
        self.assertEqual(
            start_call[start_call.index("--") + 1:],
            ["--model", "gemini-4-neon-high", "--no-server"],
        )
        member = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(
            member["agent_args"], ["--model", "gemini-4-neon-high", "--no-server"],
        )
        event_kinds = self.db(
            "SELECT kind FROM events WHERE attempt_id=? ORDER BY seq",
            (member["attempt_id"],),
        )
        self.assertIn(("member.native_verified",), event_kinds)

        double.status = "done"
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            complete_code, _complete_out, complete_err = self.run_main([
                "complete", "dev", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(complete_code, 0, complete_err)
        conn = self.store._connect()
        try:
            project_id = self.store.ensure_project()
            attempt = teamctl._domain.get_attempt(conn, member["attempt_id"])
            expected_selection = {
                "harness": "agy",
                "provider": "google",
                "model": "gemini-4-neon-high",
            }
            binding = teamctl._adapter.harness_usage._worker_binding(
                conn, project_id, attempt,
            )
            self.assertEqual(binding.selection, expected_selection)
            identity = teamctl._adapter.harness_usage._identity(
                conn, project_id, attempt,
            )
            self.assertIsNone(identity.reason)
            self.assertEqual(identity.selection, expected_selection)
        finally:
            conn.close()

    def test_agy_launch_rejects_duplicate_or_unknown_no_server_args(self):
        class ReadyAgy(HerdrDouble):
            def __init__(self, name, session_value):
                super().__init__(occupant_name=name, kind="agy", status="working")
                self._session_value = session_value

            def agent_session(self):
                return {
                    "agent": "agy", "kind": "id",
                    "value": self._session_value,
                    "source": "herdr:antigravity_cli",
                }

            def __call__(self, arguments, **kwargs):
                result = super().__call__(arguments, **kwargs)
                args = [str(item) for item in arguments]
                if args[:2] == ["agent", "get"]:
                    result["result"]["agent"]["interactive_ready"] = True
                return result

        bad_arg_sets = [
            ["--agent-arg=--model", "--agent-arg=gemini-4-neon-high",
             "--agent-arg=--no-server", "--agent-arg=--no-server"],
            ["--agent-arg=--model", "--agent-arg=gemini-4-neon-high",
             "--agent-arg=--no-server", "--agent-arg=--unknown"],
        ]
        for idx, extra in enumerate(bad_arg_sets):
            with self.subTest(extra=extra):
                name = f"dev_bad_{idx}"
                double = ReadyAgy(name, f"conv_agy_bad_{idx}")
                argv = [
                    "launch", "--role", "developer", "--kind", "agy",
                    "--name", name, *extra,
                    "--task", "Implement the assigned scope.",
                    "--ownership", f"src/bad_{idx}/**",
                    "--cwd", str(self.root_resolved),
                ]
                with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                        mock.patch.object(teamctl.time, "sleep"):
                    code, _out, err = self.run_main(argv)
                self.assertEqual(code, 1)
                self.assertIn("worker prompt binding mismatch", err)
                self.assertFalse(any(
                    call[:2] == ["agent", "prompt"] for call in double.calls
                ))

    def test_effect_confirmation_rolls_back_with_member_state_write(self):
        double = HerdrDouble()
        sync_state = teamctl._adapter.sync_state

        def fail_on_pane_created(conn, state, **kwargs):
            if state["members"]["dev"]["phase"] == "pane_created":
                raise teamctl._adapter.RuntimeAdapterError(
                    "injected member-state write failure"
                )
            return sync_state(conn, state, **kwargs)

        # The external split succeeds, then the following DB member-state
        # write fails. Command confirmation and member state must share the
        # transaction, leaving the command unresolved for resume inspection.
        with mock.patch.object(teamctl._adapter, "sync_state",
                               side_effect=fail_on_pane_created):
            code, _out, err = self.launch(double)
        self.assertEqual(code, 1)
        self.assertIn("injected member-state write failure", err)
        self.assertIn(["pane", "split"], [call[:2] for call in double.calls])
        self.assertEqual(self.stage_states("pane.split"), ["running"])
        self.assertEqual(self.store.read_unlocked()["members"]["dev"]["phase"],
                         "split_requested")

    def test_split_claim_is_committed_before_effect_executes(self):
        probe = {}

        class ClaimProbe(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if tuple(args[:2]) == ("pane", "split"):
                    conn = sqlite3.connect(self.store_ref.db_path)
                    try:
                        rows = conn.execute(
                            "SELECT state FROM commands WHERE kind ="
                            " 'pane.split'").fetchall()
                    finally:
                        conn.close()
                    probe["states_at_effect"] = [str(r[0]) for r in rows]
                return super().__call__(arguments, **kwargs)

        double = ClaimProbe()
        double.store_ref = self.store
        code, _out, err = self.launch(double)
        self.assertEqual(code, 0, err)
        # The claim was durable (committed) while the effect was still ahead.
        self.assertEqual(probe["states_at_effect"], ["running"])
        self.assertEqual(self.stage_states("pane.split"), ["confirmed"])

    # --------------------------------------- ambiguous outcomes and reconcile

    def test_lost_prompt_is_unknown_and_resume_never_resends(self):
        class PromptLoss(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if tuple(args[:2]) == ("agent", "prompt"):
                    raise teamctl.HerdrCommandError(args, 1, "connection reset")
                return super().__call__(arguments, **kwargs)

        code, _out, err = self.launch(PromptLoss())
        self.assertEqual(code, 1)
        self.assertIn("prompt outcome for dev is ambiguous", err)
        self.assertIn("do not resend automatically", err)
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "prompt_ambiguous")
        self.assertTrue(
            view["members"]["dev"]["prompt_may_have_been_delivered"])

        # An unresolved native-worker delivery blocks every resume action,
        # including the default inspect action.  It must neither reconcile
        # the ambiguous command from a synthetic observation nor resend it.
        double = HerdrDouble()
        argv = ["resume", "dev", "--cwd", str(self.root_resolved)]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("worker delivery unresolved; inspect without resending", err)
        called = [call[:2] for call in double.calls]
        self.assertNotIn(["agent", "prompt"], called)
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])

    def test_resume_send_refuses_unresolved_native_prompt_command(self):
        class PromptLoss(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if tuple(args[:2]) == ("agent", "prompt"):
                    raise teamctl.HerdrCommandError(args, 1, "connection reset")
                return super().__call__(arguments, **kwargs)

        code, _out, err = self.launch(PromptLoss())
        self.assertEqual(code, 1)
        self.assertIn("prompt outcome for dev is ambiguous", err)
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])
        double = HerdrDouble()
        argv = ["resume", "dev", "--cwd", str(self.root_resolved),
                "--prompt-action=send"]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("worker delivery unresolved; inspect without resending", err)
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])
        self.assertNotIn(["agent", "prompt"],
                         [call[:2] for call in double.calls])

    def test_split_ambiguous_requires_explicit_retry_never_blind_resplit(self):
        class SplitLoss(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if tuple(args[:2]) == ("pane", "split"):
                    raise teamctl.HerdrCommandError(args, 1, "timeout")
                return super().__call__(arguments, **kwargs)

        code, _out, err = self.launch(SplitLoss())
        self.assertEqual(code, 1)
        self.assertIn("pane split outcome is ambiguous", err)
        self.assertEqual(self.stage_states("pane.split"), ["unknown"])

        # No pane_id was ever recorded, so live facts cannot confirm WHICH
        # pane the split produced: resume must give explicit guidance and
        # never re-split blindly; only an explicit retry re-dispatches.
        double = HerdrDouble()
        argv = ["resume", "dev", "--cwd", str(self.root_resolved)]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["phase"], "split_ambiguous")
        self.assertIn("split-action", payload["next_action_required"])
        self.assertFalse(any(call[:2] == ["pane", "split"]
                            for call in double.calls))
        self.assertEqual(self.stage_states("pane.split"), ["unknown"])

        double = HerdrDouble()
        argv = ["resume", "dev", "--cwd", str(self.root_resolved),
                "--split-action=retry"]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        # inspect-mode resume never sends a prompt on its own: it stops at
        # agent_started for the CEO's explicit send/skip decision.
        self.assertEqual(json.loads(out)["phase"], "agent_started")
        self.assertEqual(self.stage_states("agent.prompt"), [])
        # The retry is a NEW command (seq 2); the lost one stays unknown.
        self.assertEqual(self.stage_states("pane.split"),
                        ["unknown", "confirmed"])
        self.assertIn(["pane", "split"], [call[:2] for call in double.calls])

        double = HerdrDouble()
        argv = ["resume", "dev", "--cwd", str(self.root_resolved),
                "--prompt-action=send"]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["phase"], "prompt_submitted")
        self.assertEqual(self.stage_states("agent.prompt"), ["confirmed"])
        self.assertEqual([call[:2] for call in double.calls].count(["agent", "prompt"]), 1)

    # ------------------------------------------------------ lease / fencing

    def test_foreign_lease_holder_blocks_launch_without_herdr_effect(self):
        # Provision the runtime first (a brand-new root has no database yet).
        self.store.read_unlocked()
        project_id = self.store.ensure_project()
        conn = teamctl._adapter.connect_runtime(self.root_resolved)
        try:
            teamctl._adapter.leader.acquire_or_renew(
                conn, teamctl._leader.project_scope(project_id), "pid:rival", ttl_seconds=3600)
        finally:
            conn.close()
        double = HerdrDouble()
        code, _out, err = self.launch(double)
        self.assertEqual(code, 1)
        self.assertIn("leader lease", err)
        self.assertFalse(any(call[:2] == ["pane", "split"]
                            for call in double.calls))

    def test_scheduler_and_one_shot_share_project_lease_both_orders(self):
        # Acquire on a fresh root: this must create/reuse the Project before
        # either executor derives its shared lease scope.
        project_id = self.store.ensure_project()
        self.assertEqual(self.db("SELECT COUNT(*) FROM projects WHERE repo_path=?",
                                 (str(self.root_resolved),))[0][0], 1)
        conn = self.store._connect()
        try:
            sched_first = scheduler.Scheduler(
                conn, project_id, "scheduler:first", concurrency_limit=2,
                ttl_seconds=60,
            )
            scheduler_lease = sched_first.acquire_or_renew()
            with self.assertRaises(teamctl.TeamctlError):
                self.store.acquire_lease("dev", 60)
            sched_first.release()

            cli_lease = self.store.acquire_lease("dev", 60)
            sched_second = scheduler.Scheduler(
                conn, project_id, "scheduler:second", concurrency_limit=2,
                ttl_seconds=60,
            )
            with self.assertRaises(teamctl._leader.LeaderBusyError):
                sched_second.acquire_or_renew()
            self.store.release_lease(cli_lease)

            other = teamctl._adapter.domain.create_project(
                conn, "independent", str(self.root_resolved / "independent-project"),
            )
            other_lease = scheduler.Scheduler(
                conn, other.id, "scheduler:other-project", concurrency_limit=1,
                ttl_seconds=60,
            ).acquire_or_renew()
            self.assertNotEqual(other_lease.scope, scheduler_lease.scope)
            teamctl._leader.release(conn, other_lease.scope, other_lease.holder_id,
                                    epoch=other_lease.epoch)
        finally:
            conn.close()

    def test_scheduler_lease_flows_through_member_helper_without_release(self):
        member = make_member(
            "dev", ["src/api/**"], pane_id=CHILD_PANE_ID,
            terminal_id="term-2",
            phase="pane_created",
        )
        teamctl.reserve_member(self.store, self.session, member)
        project_id = self.store.ensure_project()
        conn = self.store._connect()
        try:
            service = scheduler.Scheduler(
                conn, project_id, "scheduler:lifecycle", concurrency_limit=1,
                ttl_seconds=120,
            )
            lease = service.acquire_or_renew()
            with mock.patch.object(teamctl, "run_herdr", side_effect=HerdrDouble()):
                result = teamctl.start_member(
                    member, self.store, self.session, lease=lease,
                )
            self.assertEqual(result["phase"], "agent_started")
            current = teamctl._leader.current_lease(conn, lease.scope)
            self.assertIsNotNone(current)
            self.assertEqual(current.epoch, lease.epoch)
            scopes = self.db("SELECT scope FROM leader_lease")
            self.assertEqual(scopes, [(lease.scope,)])
            service.release()
        finally:
            conn.close()

    def test_scheduler_reserved_attempt_runs_through_confirmed_member_lifecycle(self):
        project_id = self.store.ensure_project()
        conn = self.store._connect()
        try:
            task = teamctl._adapter.domain.create_task(
                conn, project_id, "scheduler-owned task",
                ownership_json='["src/scheduled/**"]',
            )
            task = teamctl._adapter.domain.apply_task_event(
                conn, task.id, "dependencies_satisfied", expected_version=task.version,
            )
            service = scheduler.Scheduler(
                conn, project_id, "scheduler:dispatch", concurrency_limit=1,
                ttl_seconds=180,
            )
            with mock.patch.object(scheduler.ceo_initialization,
                                   "require_initialized"):
                reserved = service.tick()
            self.assertEqual(len(reserved.attempts), 1)
            attempt = reserved.attempts[0]
            member = make_member("scheduled", ["src/scheduled/**"])
            with mock.patch.object(teamctl, "run_herdr", side_effect=HerdrDouble()):
                launched = teamctl.launch_reserved(
                    self.store, self.session, member, task_id=task.id,
                    attempt_id=attempt.id, lease=service.lease,
                    wait=False, timeout_ms=1000,
                )
            self.assertEqual((launched["task_id"], launched["attempt_id"]),
                             (task.id, attempt.id))
            self.assertEqual(
                self.db("SELECT COUNT(*) FROM tasks WHERE project_id=?", (project_id,))[0][0],
                1,
            )
            self.assertEqual(
                self.db("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,))[0][0],
                1,
            )
            self.assertEqual(self.stage_states("pane.split", "scheduled"), ["confirmed"])
            self.assertEqual(self.stage_states("agent.start", "scheduled"), ["confirmed"])
            self.assertEqual(self.stage_states("agent.prompt", "scheduled"), ["confirmed"])
            self.assertEqual(
                teamctl._adapter.domain.get_attempt(conn, attempt.id).status, "active",
            )
            self.assertIsNotNone(teamctl._leader.current_lease(conn, service.lease.scope))
            service.release()
        finally:
            conn.close()

    def test_lease_takeover_after_stage_claim_blocks_herdr_effect(self):
        self.store.ensure_project()
        original_claim = teamctl.StateStore.stage_claim

        def claim_then_takeover(store, name, stage, *, lease, payload):
            command = original_claim(store, name, stage, lease=lease, payload=payload)
            if stage == "pane.split":
                conn = store._connect()
                try:
                    teamctl._leader.acquire_or_renew(
                        conn, lease.scope, "pid:takeover", ttl_seconds=3600,
                        clock=_FarClock(),
                    )
                finally:
                    conn.close()
            return command

        double = HerdrDouble()
        with mock.patch.object(teamctl.StateStore, "stage_claim", autospec=True,
                               side_effect=claim_then_takeover), \
                mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.launch(double)
        self.assertEqual(code, 1)
        self.assertIn("Herdr call was not invoked", err)
        self.assertFalse(any(call[:2] == ["pane", "split"] for call in double.calls))
        self.assertEqual(self.stage_states("pane.split"), ["unknown"])

    def test_task_edit_between_prompt_claim_and_admission_refuses_herdr_prompt(self):
        original_admit = teamctl.StateStore.admit_effect

        def edit_then_admit(store, command_id, *, lease):
            conn = store._connect()
            try:
                row = conn.execute("SELECT kind FROM commands WHERE id=?", (command_id,)).fetchone()
                if row and row[0] == "agent.prompt":
                    task_id = conn.execute("SELECT task_id FROM members WHERE name='dev'").fetchone()[0]
                    task = teamctl._adapter.domain.get_task(conn, task_id)
                    teamctl._adapter.domain.update_task(
                        conn, task_id, description="edited after prompt claim",
                        expected_version=task.version,
                    )
            finally:
                conn.close()
            return original_admit(store, command_id, lease=lease)

        double = HerdrDouble()
        with mock.patch.object(teamctl.StateStore, "admit_effect", autospec=True,
                               side_effect=edit_then_admit), \
                mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.launch(double)
        self.assertEqual(code, 1)
        self.assertIn("binding is stale", err)
        self.assertFalse(any(call[:2] == ["agent", "prompt"] for call in double.calls))
        self.assertEqual(self.stage_states("agent.prompt"), ["unknown"])
        self.assertEqual(self.db("SELECT state FROM prompt_deliveries"), [("unknown",)])

    def test_stale_leader_success_never_commits_and_records_unknown(self):
        class SplitThenTakeover(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                result = super().__call__(arguments, **kwargs)
                if tuple(args[:2]) == ("pane", "split"):
                    conn = teamctl._adapter.connect_runtime(
                        self.store_ref.root_resolved)
                    try:
                        teamctl._adapter.leader.acquire_or_renew(
                            conn, teamctl._leader.project_scope(teamctl._adapter.project_id_for_root(conn, str(self.store_ref.root_resolved))), "pid:thief", ttl_seconds=60,
                            clock=_FarClock())
                    finally:
                        conn.close()
                return result

        double = SplitThenTakeover()
        double.store_ref = self
        code, _out, err = self.launch(double)
        self.assertEqual(code, 1)
        self.assertIn("UNKNOWN", err)
        self.assertIn("resume", err)
        # Success never committed; the outcome waits for reconciliation.
        self.assertEqual(self.stage_states("pane.split"), ["unknown"])
        view = self.store.read_unlocked()
        # No success-flavoured phase either: the member stays at the last
        # pre-effect phase and resume reconciles the command from live facts.
        self.assertEqual(view["members"]["dev"]["phase"], "split_requested")

    # ------------------------------------------- legacy JSON fails closed (A)

    def test_stale_lease_never_commits_member_state(self):
        # CEO gate D follow-up: member-state changes are authoritative writes.
        teamctl.reserve_member(self.store, self.session,
                             make_member("dev", ["src/**"]))
        lease = self.store.acquire_lease("dev", 30)
        conn = teamctl._adapter.connect_runtime(self.root_resolved)
        try:
            teamctl._adapter.leader.acquire_or_renew(
                conn, teamctl._leader.project_scope(teamctl._adapter.project_id_for_root(conn, str(self.root_resolved))), "pid:thief", ttl_seconds=3600,
                clock=_FarClock())
        finally:
            conn.close()
        # An explicitly stale lease can never commit a member-state change.
        with self.assertRaisesRegex(teamctl.TeamctlError,
                                   "leader lease was lost"):
            teamctl.update_member(self.store, self.session, "dev",
                                  lease=lease, phase="pane_created",
                                  pane_id="w-9")
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "reserved")
        self.assertIsNone(view["members"]["dev"]["pane_id"])
        # The lease-free auto-admission path is refused too while a foreign
        # holder is live: no back door around the fence.
        with self.assertRaisesRegex(teamctl.TeamctlError, "leader lease"):
            teamctl.update_member(self.store, self.session, "dev",
                                 phase="pane_created")
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "reserved")

    def test_write_unlocked_without_member_identity_cannot_mutate(self):
        # CEO follow-up: the identity-free write bypass must not exist.
        teamctl.reserve_member(self.store, self.session,
                             make_member("dev", ["src/**"]))
        state = self.store.read_unlocked()
        state["members"]["dev"]["phase"] = "released"  # tampered working copy
        # Identity has no default anymore: omitting it is a hard TypeError.
        with self.assertRaises(TypeError):
            self.store.write_unlocked(state)
        for bad in ("", "   ", None, "ghost"):
            with self.subTest(member=repr(bad)), \
                    self.assertRaises(teamctl.TeamctlError):
                self.store.write_unlocked(state, member=bad)
        # None of the refused attempts touched the authoritative store.
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "reserved")
        # Honest identity still works (initialization/reservation preserved).
        teamctl.update_member(self.store, self.session, "dev",
                             phase="pane_created", pane_id="w-3")
        self.assertEqual(self.store.read_unlocked()["members"]["dev"]["phase"],
                        "pane_created")

    def test_write_unlocked_binds_member_record_and_lease_scope(self):
        teamctl.reserve_member(self.store, self.session,
                              make_member("dev", ["src/**"]))
        state = self.store.read_unlocked()
        with self.subTest("record identity mismatch"):
            state["members"]["dev"]["name"] = "other"
            with self.assertRaisesRegex(teamctl.TeamctlError,
                                        "does not match"):
                self.store.write_unlocked(state, member="dev")
            state["members"]["dev"]["name"] = "dev"
        with self.subTest("lease scope mismatch"):
            conn = self.store._connect()
            try:
                foreign = teamctl._leader.acquire_or_renew(
                    conn, teamctl._leader.project_scope("other-project"),
                    "foreign", ttl_seconds=30,
                )
            finally:
                conn.close()
            try:
                with self.assertRaisesRegex(teamctl.TeamctlError,
                                            "requires project lease scope"):
                    self.store.write_unlocked(state, member="dev", lease=foreign)
            finally:
                self.store.release_lease(foreign)
        self.assertEqual(self.store.read_unlocked()["members"]["dev"]["phase"],
                         "reserved")

    def test_empty_members_rejects_invented_identity_before_provisioning(self):
        # CEO follow-up on b6f9660: the membership check is unconditional, so
        # an invented identity can never ride an empty members dict — and the
        # refusal happens before any mutation or DB provisioning.
        blank = teamctl.new_state(self.root_resolved, self.session)
        self.assertEqual(blank["members"], {})
        with self.assertRaisesRegex(teamctl.TeamctlError,
                                   "not part of the written state"):
            self.store.write_unlocked(blank, member="ghost")
        # Nothing was provisioned by the refused attempt.
        self.assertFalse((self.root_resolved / ".teamcraft"
                         / "teamcraft.db").exists())
        # Honest initialization is preserved: reserve puts the member in the
        # dict it writes, so the unconditional check admits it.
        teamctl.reserve_member(self.store, self.session,
                             make_member("dev", ["src/**"]))
        self.assertEqual(self.store.read_unlocked()["members"]["dev"]["phase"],
                         "reserved")

    def test_foreign_live_lease_blocks_resume_reconciliation(self):
        class SplitLoss(HerdrDouble):
            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                if tuple(args[:2]) == ("pane", "split"):
                    raise teamctl.HerdrCommandError(args, 1, "timeout")
                return super().__call__(arguments, **kwargs)

        self.launch(SplitLoss())  # durable split command ends UNKNOWN
        conn = teamctl._adapter.connect_runtime(self.root_resolved)
        try:
            teamctl._adapter.leader.acquire_or_renew(
                conn, teamctl._leader.project_scope(teamctl._adapter.project_id_for_root(conn, str(self.root_resolved))), "pid:rival", ttl_seconds=3600)
        finally:
            conn.close()
        double = HerdrDouble()
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(
                ["resume", "dev", "--cwd", str(self.root_resolved)])
        self.assertEqual(code, 1)
        self.assertIn("leader lease", err)
        # Admission failed before any Herdr probe, so nothing was reconciled.
        self.assertEqual(double.calls, [])
        self.assertEqual(self.stage_states("pane.split"), ["unknown"])
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "split_ambiguous")

    def test_legacy_herdr_team_refused_bytes_preserved_no_db(self):
        legacy = self.root_resolved / ".herdr-team"
        legacy.mkdir()
        state = legacy / "state.json"
        payload = b'{"legacy": true}\n'
        state.write_bytes(payload)
        double = HerdrDouble()
        argv = ["status", "--cwd", str(self.root_resolved)]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("legacy team state detected", err)
        self.assertIn("no files were changed", err)
        self.assertEqual(double.calls, [])
        self.assertEqual(state.read_bytes(), payload)
        self.assertFalse((self.root_resolved / ".teamcraft").exists())

    def test_nonempty_teamcraft_json_freezes_writes_bytes_preserved(self):
        teamctl.reserve_member(self.store, self.session,
                              make_member("dev", ["src/**"]))
        before = self.store.read_unlocked()
        json_state = self.root_resolved / ".teamcraft" / "state.json"
        json_state.write_bytes(b'{"version": 9}\n')
        double = HerdrDouble()
        argv = ["launch", "--role", "developer", "--kind", "codex",
                "--name", "late", "--task", "t", "--ownership", "docs/**",
                "--cwd", str(self.root_resolved)]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 1)
        self.assertIn("legacy JSON runtime state detected", err)
        self.assertEqual(json_state.read_bytes(), b'{"version": 9}\n')
        self.assertEqual(double.calls, [])
        # Reads stay frozen too: the guard refuses every operation, and the
        # authoritative rows are untouched (verified after manual cleanup).
        with self.assertRaises(teamctl.TeamctlError):
            self.store.read_unlocked()
        json_state.unlink()
        self.assertEqual(self.store.read_unlocked(), before)

    # ---------------------------------------------- session identity (B)

    def test_foreign_session_launch_refused_before_split(self):
        teamctl.reserve_member(self.store, self.session,
                              make_member("dev", ["src/**"]))
        before = self.store.read_unlocked()
        other = self.root / "other.sock"
        other.touch()
        double = HerdrDouble()
        with mock.patch.dict(os.environ, {"HERDR_SOCKET_PATH": str(other)}), \
                mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.run_main(
                ["launch", "--role", "developer", "--kind", "codex",
                 "--name", "ghost", "--task", "t", "--ownership", "src/**",
                 "--cwd", str(self.root_resolved)])
        self.assertEqual(code, 1)
        self.assertIn("different Herdr server session", err)
        self.assertFalse(any(call[:2] == ["pane", "split"]
                            for call in double.calls))
        self.assertEqual(self.store.read_unlocked(), before)

    # -------------------------------------------- terminal lifecycle (B)

    def test_complete_closes_commands_and_resume_refused_after(self):
        teamctl.reserve_member(
            self.store, self.session,
            make_member("dev", ["src/**"], pane_id=CHILD_PANE_ID,
                      terminal_id="term-2", agent_session=AGENT_SESSION,
                      phase="agent_started", live_state="idle"),
        )
        double = HerdrDouble()
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(
                ["complete", "dev", "--cwd", str(self.root_resolved)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIs(payload["pane_closed"], False)
        view = self.store.read_unlocked()
        self.assertEqual(view["members"]["dev"]["phase"], "completed")
        self.assertEqual(view["members"]["dev"]["ownership"], [])
        non_terminal = self.db(
            "SELECT COUNT(*) FROM commands WHERE state IN"
            " ('pending', 'running', 'unknown')")[0][0]
        self.assertEqual(int(non_terminal), 0)
        code, _out, err = self.run_main(
            ["resume", "dev", "--cwd", str(self.root_resolved)])
        self.assertEqual(code, 1)
        self.assertIn("terminal worker has no submitted prompt to inspect", err)

    # ---------------------------------------- launch --delivery policy (E6)

    def test_launch_delivery_local_only_sets_policy_before_attempt_and_brief(self):
        from teamcraft import briefs, domain, runtime_adapter, storage, worker_reports

        double = HerdrDouble()
        argv = [
            "launch", "--role", "developer", "--kind", "codex",
            "--name", "dev", "--task", "Implement local delivery scope.",
            "--ownership", "src/api/**", "--delivery", "local_only",
            "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, out, err = self.run_main(argv)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.stage_states("pane.split"), ["confirmed"])
        self.assertEqual(self.stage_states("agent.start"), ["confirmed"])
        self.assertEqual(self.stage_states("agent.prompt"), ["confirmed"])

        view = self.store.read_unlocked()
        member = view["members"]["dev"]
        task_id = member["task_id"]
        attempt_id = member["attempt_id"]
        self.assertIsNotNone(task_id)
        self.assertIsNotNone(attempt_id)

        conn = storage.connect(self.store.db_path)
        try:
            task = domain.get_task(conn, task_id)
            brief = briefs.get_attempt_brief(conn, attempt_id)
            self.assertEqual(
                json.loads(task.execution_policy_json or "{}"),
                {"delivery": "local_only"},
            )
            # 0 created -> 1 ready -> 2 policy_updated -> 3 attempt/running
            self.assertEqual(task.version, 3)
            self.assertEqual(brief.task_version, task.version)
            brief_content = json.loads(brief.content)
            self.assertEqual(brief_content["task"]["version"], task.version)
            # Re-reading the brief must not fail as stale.
            refetched = runtime_adapter.prepare_attempt_brief(conn, "dev")
            self.assertEqual(refetched.brief_digest, brief.brief_digest)
            self.assertEqual(refetched.task_version, task.version)

            # Policy update event was recorded with actor="ceo" before Attempt/Brief.
            events = conn.execute(
                "SELECT seq, kind, payload_json, attempt_id FROM events"
                " WHERE task_id = ? ORDER BY seq",
                (task_id,),
            ).fetchall()
            event_kinds = [str(row[1]) for row in events]
            self.assertIn("task.policy_updated", event_kinds)
            policy_row = next(
                row for row in events if str(row[1]) == "task.policy_updated"
            )
            policy_payload = json.loads(str(policy_row[2]))
            self.assertEqual(policy_payload["actor"], "ceo")
            self.assertEqual(policy_payload["policy"], {"delivery": "local_only"})
            self.assertEqual(policy_payload["version"], 2)
            self.assertIsNone(policy_row[3])
            attempt_events = [
                row for row in events if row[3] == attempt_id
            ]
            self.assertTrue(attempt_events)
            self.assertLess(int(policy_row[0]), int(attempt_events[0][0]))

            # Prompt sent to Herdr carries the bound task_version and brief_digest.
            prompt_call = next(
                call for call in double.calls if call[:2] == ["agent", "prompt"]
            )
            self.assertIn(f"- Task version: {task.version}", prompt_call[3])
            self.assertIn(f"- Brief digest: {brief.brief_digest}", prompt_call[3])

            # Real WorkerReport bound to the brief is accepted without stale error.
            progress = worker_reports.record_worker_report(conn, {
                "schema_version": 1,
                "task_id": task_id,
                "attempt_id": attempt_id,
                "task_version": brief.task_version,
                "brief_digest": brief.brief_digest,
                "report_kind": "final",
                "outcome": "completed",
                "milestone_id": "final",
                "summary": "Implemented scope under local_only delivery policy.",
                "artifact_digest": None,
                "usage": {"total_tokens": None},
            })
            self.assertEqual(progress.task_version, task.version)
            self.assertEqual(progress.brief_digest, brief.brief_digest)
        finally:
            conn.close()

    def test_launch_without_delivery_preserves_default_policy_and_version(self):
        from teamcraft import briefs, domain, storage

        double = HerdrDouble()
        code, _out, err = self.launch(double)
        self.assertEqual(code, 0, err)
        view = self.store.read_unlocked()
        member = view["members"]["dev"]
        conn = storage.connect(self.store.db_path)
        try:
            task = domain.get_task(conn, member["task_id"])
            brief = briefs.get_attempt_brief(conn, member["attempt_id"])
            self.assertEqual(json.loads(task.execution_policy_json or "{}"), {})
            self.assertEqual(task.version, 2)
            self.assertEqual(brief.task_version, 2)
            policy_events = conn.execute(
                "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind = 'task.policy_updated'",
                (task.id,),
            ).fetchone()[0]
            self.assertEqual(int(policy_events), 0)
        finally:
            conn.close()

    def test_launch_delivery_policy_lease_loss_fails_before_herdr_effect(self):
        from teamcraft import domain, leader, storage

        double = HerdrDouble()
        real_reserve = teamctl.reserve_member

        def steal_lease_after_reserve(store, session, member, *, lease=None):
            result = real_reserve(store, session, member, lease=lease)
            conn = store._connect()
            try:
                project_id = teamctl._adapter.project_id_for_root(
                    conn, str(self.root_resolved)
                )
                leader.acquire_or_renew(
                    conn,
                    leader.project_scope(project_id),
                    "rival-leader",
                    ttl_seconds=60,
                    clock=_FarClock(),
                )
            finally:
                conn.close()
            return result

        argv = [
            "launch", "--role", "developer", "--kind", "codex",
            "--name", "dev", "--task", "Implement local delivery scope.",
            "--ownership", "src/api/**", "--delivery", "local_only",
            "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl, "reserve_member",
                                  side_effect=steal_lease_after_reserve):
            code, _out, err = self.run_main(argv)

        self.assertEqual(code, 1)
        self.assertIn("leader lease was lost", err)
        # No Herdr side effects (split / start / prompt) were executed.
        self.assertFalse(any(
            call[:2] in (["pane", "split"], ["agent", "start"], ["agent", "prompt"])
            for call in double.calls
        ))
        self.assertEqual(self.db("SELECT COUNT(*) FROM commands")[0][0], 0)
        self.assertEqual(self.db("SELECT COUNT(*) FROM attempts")[0][0], 0)
        self.assertEqual(self.db("SELECT COUNT(*) FROM attempt_briefs")[0][0], 0)
        view = self.store.read_unlocked()
        task_id = view["members"]["dev"]["task_id"]
        conn = storage.connect(self.store.db_path)
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual(json.loads(task.execution_policy_json or "{}"), {})
            self.assertEqual(task.version, 1)
            policy_events = conn.execute(
                "SELECT COUNT(*) FROM events WHERE task_id = ? AND kind = 'task.policy_updated'",
                (task_id,),
            ).fetchone()[0]
            self.assertEqual(int(policy_events), 0)
        finally:
            conn.close()

    def test_launch_delivery_policy_core_error_fails_before_herdr_effect(self):
        from teamcraft import domain, errors, storage

        double = HerdrDouble()
        argv = [
            "launch", "--role", "developer", "--kind", "codex",
            "--name", "dev", "--task", "Implement local delivery scope.",
            "--ownership", "src/api/**", "--delivery", "local_only",
            "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "preflight_kind"), \
                mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl._domain, "set_execution_policy",
                                  side_effect=errors.ValidationError("policy rejected")):
            code, _out, err = self.run_main(argv)

        self.assertEqual(code, 1)
        self.assertIn("policy rejected", err)
        self.assertFalse(any(
            call[:2] in (["pane", "split"], ["agent", "start"], ["agent", "prompt"])
            for call in double.calls
        ))
        self.assertEqual(self.db("SELECT COUNT(*) FROM commands")[0][0], 0)
        self.assertEqual(self.db("SELECT COUNT(*) FROM attempts")[0][0], 0)
        self.assertEqual(self.db("SELECT COUNT(*) FROM attempt_briefs")[0][0], 0)
        view = self.store.read_unlocked()
        task_id = view["members"]["dev"]["task_id"]
        conn = storage.connect(self.store.db_path)
        try:
            task = domain.get_task(conn, task_id)
            self.assertEqual(json.loads(task.execution_policy_json or "{}"), {})
            self.assertEqual(task.version, 1)
        finally:
            conn.close()

    def _make_restartable_agy_herdr(
        self,
        *,
        name: str = "dev",
        conv_id: str = "conv_agy_recover.01",
    ):
        class RestartableAgy(HerdrDouble):
            def __init__(self):
                super().__init__(occupant_name=name, kind="agy", status="working")
                self.conv_id = conv_id
                self.split_count = 0
                self.active_pane_id = CHILD_PANE_ID
                self.active_terminal_id = "term-1"
                self.pane_absent = False
                self.agent_absent = False
                self.old_pane_terminal_override = None
                self.agent_override = None
                self.pane_error = None
                self.restart_session_override = None
                self.restart_session_missing = False
                self.process_info_override = None

            def agent_session(self):
                if self.split_count > 1 and self.restart_session_missing:
                    return None
                if self.split_count > 1 and self.restart_session_override is not None:
                    return self.restart_session_override
                return {
                    "agent": "agy",
                    "kind": "id",
                    "value": self.conv_id,
                    "source": "herdr:antigravity_cli",
                }

            def close_pane(self):
                self.pane_absent = True
                self.agent_absent = True

            def __call__(self, arguments, **kwargs):
                args = [str(item) for item in arguments]
                self.calls.append(args)
                head = tuple(args[:2])
                if head == ("pane", "current"):
                    target = args[args.index("--pane") + 1] if "--pane" in args else PARENT_PANE_ID
                    if target == PARENT_PANE_ID:
                        return {"ok": True, "result": {"pane": {
                            "pane_id": PARENT_PANE_ID, "terminal_id": "term-parent",
                        }}}
                    if self.pane_error is not None:
                        raise teamctl.TeamctlError(self.pane_error)
                    if self.pane_absent and target == self.active_pane_id:
                        raise teamctl.HerdrCommandError(
                            ["herdr", *args], 1,
                            json.dumps({"error": {"code": "pane_not_found"}}),
                        )
                    term_id = self.old_pane_terminal_override or self.active_terminal_id
                    return {"ok": True, "result": {"pane": {
                        "pane_id": target, "terminal_id": term_id,
                        "agent": "agy", "name": name,
                        "agent_session": self.agent_session(),
                        "agent_status": self.status,
                    }}}
                if head == ("pane", "layout"):
                    return {"ok": True, "result": {"layout": {"panes": [
                        {"pane_id": PARENT_PANE_ID, "rect": {"width": 160, "height": 40}},
                    ]}}}
                if head == ("pane", "split"):
                    self.split_count += 1
                    if self.split_count == 1:
                        self.active_pane_id = CHILD_PANE_ID
                        self.active_terminal_id = "term-1"
                    else:
                        self.active_pane_id = f"w1:p{90 + self.split_count}"
                        self.active_terminal_id = f"term-{self.split_count}"
                    self.pane_absent = False
                    return {"ok": True, "result": {"pane": {
                        "pane_id": self.active_pane_id,
                        "terminal_id": self.active_terminal_id,
                    }}}
                if head == ("pane", "get"):
                    target = args[2]
                    return {"ok": True, "result": {"pane": {
                        "pane_id": target,
                        "terminal_id": self.active_terminal_id,
                        "agent": "agy",
                        "name": name,
                        "agent_session": self.agent_session(),
                        "agent_status": self.status,
                    }}}
                if head == ("pane", "rename"):
                    return {"ok": True, "result": {"pane": {
                        "pane_id": args[2], "label": args[3],
                    }}}
                if head == ("pane", "process-info"):
                    if self.process_info_override is not None:
                        return self.process_info_override
                    raise teamctl.HerdrCommandError(
                        ["herdr", *args], 1,
                        json.dumps({"error": {"code": "process_info_unavailable"}}),
                    )
                if head == ("agent", "start"):
                    self.agent_absent = False
                    return {"ok": True, "result": {"started": True}}
                if head == ("agent", "get"):
                    if self.agent_override is not None:
                        return {"ok": True, "result": {"agent": dict(self.agent_override)}}
                    if self.agent_absent:
                        raise teamctl.HerdrCommandError(
                            ["herdr", *args], 1,
                            json.dumps({"error": {"code": "agent_not_found"}}),
                        )
                    return {"ok": True, "result": {"agent": {
                        "name": name,
                        "agent": "agy",
                        "pane_id": self.active_pane_id,
                        "terminal_id": self.active_terminal_id,
                        "agent_session": self.agent_session(),
                        "agent_status": self.status,
                        "interactive_ready": True,
                    }}}
                if head == ("agent", "list"):
                    agents = [] if self.agent_absent or self.split_count == 0 else [{
                        "name": name,
                        "agent": "agy",
                        "pane_id": self.active_pane_id,
                        "terminal_id": self.active_terminal_id,
                        "agent_session": self.agent_session(),
                        "agent_status": self.status,
                    }]
                    return {"ok": True, "result": {"agents": agents}}
                if head == ("agent", "prompt"):
                    return {"ok": True, "result": {"submitted": True}}
                raise AssertionError(f"unexpected Herdr call: {args}")

        return RestartableAgy()

    def test_agy_resume_restart_recreates_pane_and_persists_without_prompt_replay(self):
        double = self._make_restartable_agy_herdr(conv_id="conv_agy_recover.01")
        launch_argv = [
            "launch", "--role", "developer", "--kind", "agy",
            "--name", "dev",
            "--agent-arg=--model=gemini-4-neon-high",
            "--agent-arg=--no-server",
            "--task", "Implement the assigned scope.",
            "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
        ]
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main(launch_argv)
        self.assertEqual(code, 0, err)
        before = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(before["pane_id"], CHILD_PANE_ID)
        self.assertEqual(before["terminal_id"], "term-1")
        self.assertEqual(before["phase"], "prompt_submitted")
        initial_prompts = sum(1 for c in double.calls if c[:2] == ["agent", "prompt"])
        self.assertEqual(initial_prompts, 1)

        # Simulate closed/missing pane and agent.
        double.close_pane()
        double.calls.clear()

        # Default resume (no --restart) must stay unchanged and never split/start.
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            d_code, d_out, d_err = self.run_main([
                "resume", "dev", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(d_code, 0, d_err)
        self.assertFalse(any(
            c[:2] in (["pane", "split"], ["agent", "start"], ["agent", "prompt"])
            for c in double.calls
        ))
        self.assertEqual(json.loads(d_out)["prompt_action"], "inspect")
        double.calls.clear()

        # Explicit opt-in --restart recreates pane + starts agy --conversation <id>.
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            r_code, r_out, r_err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(r_code, 0, r_err)
        payload = json.loads(r_out)
        self.assertTrue(payload["restarted"])
        self.assertFalse(payload["prompt_replayed"])
        self.assertEqual(payload["previous_pane_id"], CHILD_PANE_ID)
        self.assertEqual(payload["previous_terminal_id"], "term-1")
        self.assertEqual(payload["pane_id"], "w1:p92")
        self.assertEqual(payload["terminal_id"], "term-2")
        self.assertEqual(payload["native_session_id"], "conv_agy_recover.01")
        self.assertEqual(
            payload["restart_args"],
            ["--conversation", "conv_agy_recover.01", "--model", "gemini-4-neon-high", "--no-server"],
        )

        # Verify exact Herdr start argv and zero prompt replay.
        start_calls = [c for c in double.calls if c[:2] == ["agent", "start"]]
        self.assertEqual(len(start_calls), 1)
        self.assertEqual(
            start_calls[0][start_calls[0].index("--") + 1:],
            ["--conversation", "conv_agy_recover.01", "--model", "gemini-4-neon-high", "--no-server"],
        )
        self.assertFalse(any(c[:2] == ["agent", "prompt"] for c in double.calls))

        # Verify durable persistence in members, sessions, commands, and events.
        after = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(after["pane_id"], "w1:p92")
        self.assertEqual(after["terminal_id"], "term-2")
        self.assertEqual(after["phase"], "prompt_submitted")
        self.assertEqual(after["agent_session"]["value"], "conv_agy_recover.01")
        self.assertEqual(
            after["agent_args"], ["--model=gemini-4-neon-high", "--no-server"],
        )
        sess_row = self.db(
            "SELECT pane_id, native_session_id FROM sessions WHERE id=?",
            (after["session_id"],),
        )[0]
        self.assertEqual(sess_row, ("w1:p92", "conv_agy_recover.01"))
        restarted_events = self.db(
            "SELECT payload_json FROM events WHERE attempt_id=? AND kind='member.agy_restarted'",
            (after["attempt_id"],),
        )
        self.assertEqual(len(restarted_events), 1)
        ev_payload = json.loads(restarted_events[0][0])
        self.assertEqual(ev_payload["previous_pane_id"], CHILD_PANE_ID)
        self.assertEqual(ev_payload["pane_id"], "w1:p92")
        self.assertEqual(ev_payload["terminal_id"], "term-2")
        self.assertEqual(ev_payload["native_session_id"], "conv_agy_recover.01")
        self.assertFalse(ev_payload["prompt_replayed"])

    def test_agy_resume_restart_refuses_prompt_replay_live_and_conflicts(self):
        double = self._make_restartable_agy_herdr(conv_id="conv_agy_conflict.01")
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main([
                "launch", "--role", "developer", "--kind", "agy",
                "--name", "dev", "--task", "Implement the assigned scope.",
                "--ownership", "src/api/**", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        double.calls.clear()

        # 1. Refuses --restart when original pane/agent is still live.
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("still present", err)
        self.assertFalse(any(c[:2] == ["pane", "split"] for c in double.calls))

        # 2. Refuses --restart on pane terminal identity conflict.
        double.old_pane_terminal_override = "term-other"
        double.calls.clear()
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("identity conflict", err)
        self.assertFalse(any(c[:2] == ["pane", "split"] for c in double.calls))
        double.old_pane_terminal_override = None

        # 3. Refuses --restart on pane transport error (not pane_not_found).
        double.pane_error = "socket timeout"
        double.calls.clear()
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("cannot verify original pane", err)
        self.assertFalse(any(c[:2] == ["pane", "split"] for c in double.calls))
        double.pane_error = None

        # 4. Refuses --restart when pane is absent but agent name is occupied by conflict.
        double.pane_absent = True
        double.agent_override = {
            "name": "dev", "agent": "codex",
            "pane_id": "w1:p77", "terminal_id": "term-foreign",
        }
        double.calls.clear()
        with mock.patch.object(teamctl, "run_herdr", side_effect=double):
            code, _out, err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("identity conflict", err)
        self.assertFalse(any(c[:2] == ["pane", "split"] for c in double.calls))
        double.agent_override = None

        # 5. Refuses --prompt-action send and skip when prompt was already submitted.
        double.close_pane()
        for bad_action in ("send", "skip"):
            double.calls.clear()
            with mock.patch.object(teamctl, "run_herdr", side_effect=double):
                code, _out, err = self.run_main([
                    "resume", "dev", "--restart",
                    "--prompt-action", bad_action,
                    "--cwd", str(self.root_resolved),
                ])
            self.assertEqual(code, 1)
            self.assertIn("already submitted", err)
            self.assertFalse(any(
                c[:2] in (["pane", "split"], ["agent", "start"], ["agent", "prompt"])
                for c in double.calls
            ))

        # 6. Fails closed if restarted agy reports a DIFFERENT native conversation id.
        double.restart_session_override = {
            "agent": "agy", "kind": "id",
            "value": "conv_wrong_id", "source": "herdr:antigravity_cli",
        }
        double.calls.clear()
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main([
                "resume", "dev", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("different native conversation id", err)
        member = self.store.read_unlocked()["members"]["dev"]
        self.assertEqual(member["phase"], "start_ambiguous")
        self.assertEqual(member["pane_id"], CHILD_PANE_ID)
        self.assertEqual(member["terminal_id"], "term-1")
        self.assertEqual(member["agent_session"]["value"], "conv_agy_conflict.01")
        sess_pane = self.db(
            "SELECT pane_id FROM sessions WHERE id=?", (member["session_id"],),
        )[0][0]
        self.assertEqual(sess_pane, CHILD_PANE_ID)

    def test_agy_resume_restart_refuses_non_agy_unsafe_args_and_shared_native(self):
        # Non-agy (codex) member must be refused immediately before Herdr calls.
        codex_double = HerdrDouble(occupant_name="dev_codex", kind="codex")
        with mock.patch.object(teamctl, "run_herdr", side_effect=codex_double):
            code, _out, err = self.run_main([
                "launch", "--role", "developer", "--kind", "codex",
                "--name", "dev_codex", "--task", "Codex task.",
                "--ownership", "src/codex/**", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        codex_double.calls.clear()
        with mock.patch.object(teamctl, "run_herdr", side_effect=codex_double):
            code, _out, err = self.run_main([
                "resume", "dev_codex", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("only supported for agy", err)
        self.assertEqual(codex_double.calls, [])

        # Launch agy member, close pane, then test unsafe agent_args and shared native id.
        agy_double = self._make_restartable_agy_herdr(
            name="dev_agy", conv_id="conv_shared_check.01",
        )
        with mock.patch.object(teamctl, "run_herdr", side_effect=agy_double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main([
                "launch", "--role", "developer", "--kind", "agy",
                "--name", "dev_agy", "--task", "Agy task.",
                "--ownership", "src/agy/**", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        agy_double.close_pane()
        agy_double.calls.clear()

        # Inject unsafe agent_args (--conversation override / unknown flag) -> refused.
        conn = self.store._connect()
        try:
            with teamctl._storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET agent_args_json=? WHERE name='dev_agy'",
                    (json.dumps(["--conversation", "hijack"]),),
                )
        finally:
            conn.close()
        with mock.patch.object(teamctl, "run_herdr", side_effect=agy_double):
            code, _out, err = self.run_main([
                "resume", "dev_agy", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("unsafe or ambiguous", err)
        self.assertEqual(agy_double.calls, [])

        # Restore safe args, then inject a second session sharing the same native id -> refused.
        conn = self.store._connect()
        try:
            with teamctl._storage.transaction(conn):
                conn.execute(
                    "UPDATE members SET agent_args_json='[]' WHERE name='dev_agy'",
                )
                conn.execute(
                    "INSERT INTO sessions (id, attempt_id, backend, native_session_id, pane_id, state, created_at)"
                    " VALUES ('sess-dup', NULL, 'agy', 'conv_shared_check.01', 'w1:p55', 'idle', '2026-12-20T00:00:00+00:00')",
                )
        finally:
            conn.close()
        with mock.patch.object(teamctl, "run_herdr", side_effect=agy_double):
            code, _out, err = self.run_main([
                "resume", "dev_agy", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("shared with another Session or Attempt", err)
        self.assertEqual(agy_double.calls, [])

    def test_agy_resume_restart_verifies_via_process_argv_before_pre_invocation(self):
        """Real agy 1.6.0 hook fires on PreInvocation; idle restart verifies live argv/cwd."""
        double = self._make_restartable_agy_herdr(
            name="dev_preinv", conv_id="conv_preinv_e2e.01",
        )
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main([
                "launch", "--role", "tester", "--kind", "agy",
                "--name", "dev_preinv", "--read-only",
                "--agent-arg=--model", "--agent-arg=gemini-4-neon-medium",
                "--task", "Read-only restart check.",
                "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        double.close_pane()
        double.calls.clear()
        double.restart_session_missing = True
        double.process_info_override = {
            "ok": True,
            "result": {
                "process_info": {
                    "pane_id": "w1:p92",
                    "foreground_processes": [{
                        "pid": 42424,
                        "name": "agy",
                        "argv0": "agy",
                        "argv": [
                            "agy", "--conversation", "conv_preinv_e2e.01",
                            "--model", "gemini-4-neon-medium",
                        ],
                        "cwd": str(self.root_resolved),
                    }],
                },
            },
        }
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl, "AGY_RESTART_PRE_INVOCATION_GRACE_SECONDS", 0.0), \
                mock.patch.object(teamctl.time, "sleep"):
            code, out, err = self.run_main([
                "resume", "dev_preinv", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["restarted"])
        self.assertFalse(payload["prompt_replayed"])
        self.assertEqual(payload["identity_verification"], "process_argv_pre_invocation")
        self.assertEqual(payload["native_session_id"], "conv_preinv_e2e.01")
        self.assertEqual(payload["pane_id"], "w1:p92")
        self.assertFalse(any(c[:2] == ["agent", "prompt"] for c in double.calls))
        after = self.store.read_unlocked()["members"]["dev_preinv"]
        self.assertEqual(after["pane_id"], "w1:p92")
        self.assertEqual(after["agent_session"]["value"], "conv_preinv_e2e.01")

    def test_agy_resume_restart_process_argv_fallback_fails_closed_on_mismatch(self):
        double = self._make_restartable_agy_herdr(
            name="dev_preinv_bad", conv_id="conv_preinv_bad.01",
        )
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl.time, "sleep"):
            code, _out, err = self.run_main([
                "launch", "--role", "tester", "--kind", "agy",
                "--name", "dev_preinv_bad", "--read-only",
                "--task", "Read-only restart mismatch check.",
                "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 0, err)
        double.close_pane()
        double.calls.clear()
        double.restart_session_missing = True
        double.process_info_override = {
            "ok": True,
            "result": {
                "process_info": {
                    "pane_id": "w1:p92",
                    "foreground_processes": [{
                        "pid": 42425,
                        "name": "agy",
                        "argv0": "agy",
                        "argv": ["agy", "--conversation", "conv_other_hijack.99"],
                        "cwd": str(self.root_resolved),
                    }],
                },
            },
        }
        with mock.patch.object(teamctl, "run_herdr", side_effect=double), \
                mock.patch.object(teamctl, "BOOTSTRAP_NATIVE_SESSION_WAIT_SECONDS", 0.05), \
                mock.patch.object(teamctl, "BOOTSTRAP_NATIVE_SESSION_POLL_SECONDS", 0.01), \
                mock.patch.object(teamctl, "AGY_RESTART_PRE_INVOCATION_GRACE_SECONDS", 0.0):
            code, _out, err = self.run_main([
                "resume", "dev_preinv_bad", "--restart", "--cwd", str(self.root_resolved),
            ])
        self.assertEqual(code, 1)
        self.assertIn("did not report expected native conversation id", err)
        self.assertEqual(
            self.store.read_unlocked()["members"]["dev_preinv_bad"]["phase"],
            "start_ambiguous",
        )


if __name__ == "__main__":
    unittest.main()
