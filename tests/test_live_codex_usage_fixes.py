"""Regressions for Codex session capture and usage accounting."""
import contextlib
import io
import json
import unittest
from types import SimpleNamespace

import pytest

from teamcraft import wake
from test_teamctl import TEAMCTL, WorkerLaunchMixin


@pytest.mark.parametrize("kind, args, expected", [
    ("codex", [], ["--no-daemon"]),
    ("codex", ["-m", "model"], ["-m", "model", "--no-daemon"]),
    ("codex", ["--no-daemon", "-m", "model"], ["--no-daemon", "-m", "model"]),
    ("opencode", [], ["--auto"]),
    ("claude", ["--verbose"], ["--verbose"]),
])
def test_launch_defaults(kind, args, expected):
    assert TEAMCTL.launch_agent_args("developer", kind, args) == expected


@pytest.mark.parametrize("kind", [
    "usage.session_binding", "usage.recorded", "usage.price_snapshot", "usage.future",
])
def test_usage_filtered_before_payload_processing(kind):
    event = SimpleNamespace(project_id="project", kind=kind)
    assert wake._candidate(event, 60) is None


class ReconciledStartTests(WorkerLaunchMixin, unittest.TestCase):
    def test_resume_preserves_start_evidence_for_first_prompt(self):
        native = {"value": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}

        def timeout_after_start(fake):
            fake.current_pane = lambda target: fake.agents["dev"]
            raise TEAMCTL.TeamctlError("start timed out")

        member = self._launch(start=native, before=timeout_after_start, expected=1)
        self.assertEqual(member["phase"], "start_ambiguous")
        start = "SELECT state, result_json FROM commands WHERE kind='agent.start'"
        self.assertEqual(self.conn.execute(start).fetchone()[0], "unknown")

        def resume(action):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(TEAMCTL.main([
                    "resume", "dev", "--prompt-action", action, "--cwd", self.root,
                ]), 0)

        resume("inspect")
        state, raw = self.conn.execute(start).fetchone()
        self.assertEqual(state, "confirmed")
        result = json.loads(raw)
        self.assertIs(result["reconciled"], True)
        self.assertEqual(result["evidence"], {
            "pane_id": "p1", "terminal_id": "t1", "agent_session": native,
        })
        resume("send")
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind='member.native_window'"
        ).fetchone(), (1,))
        self.assertEqual(self.conn.execute(
            "SELECT state FROM prompt_deliveries"
        ).fetchall(), [("submitted",)])
