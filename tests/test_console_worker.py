from __future__ import annotations

import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from teamcraft.console_worker import OBSERVATION_FILE, observe


class ConsoleWorkerTests(unittest.TestCase):
    def test_observe_writes_only_whitelisted_member_fields(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            result = mock.Mock(returncode=0, stdout=(
                '{"team_id":"p1","session_match":true,"members":['
                '{"name":"dev","pane_id":"p","terminal_id":"t",'
                '"agent_state":"working","inspection_error":"raw detail",'
                '"secret":"never expose"}]}'
            ))
            with mock.patch("teamcraft.console_worker.subprocess.run", return_value=result):
                observation = observe(Path("teamctl.py"), root, 1)
            self.assertEqual(observation["members"], [{"name": "dev", "pane_id": "p", "terminal_id": "t", "agent_state": "working", "inspection_error": True}])
            content = (root / ".teamcraft" / OBSERVATION_FILE).read_text()
            self.assertNotIn("secret", content)
            self.assertNotIn("raw detail", content)

    def test_observe_records_coarse_failure_without_subprocess_output(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            result = mock.Mock(returncode=1, stdout="sensitive diagnostic")
            with mock.patch("teamcraft.console_worker.subprocess.run", return_value=result):
                observation = observe(Path("teamctl.py"), root, 1)
            self.assertEqual(observation["error_kind"], "teamctl_failed")
            self.assertNotIn("sensitive diagnostic", (root / ".teamcraft" / OBSERVATION_FILE).read_text())

    def test_observe_uses_unique_temporary_names(self) -> None:
        # Review #3: the observation cache must not share one fixed ".tmp"
        # name; every write goes through a unique temp file and os.replace.
        seen_sources: list[str] = []
        real_replace = os.replace

        def spy_replace(source, target):
            seen_sources.append(str(source))
            return real_replace(source, target)

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            result = mock.Mock(returncode=0, stdout=(
                '{"team_id":"p1","session_match":true,"members":[]}'))
            with mock.patch("teamcraft.console_worker.subprocess.run", return_value=result):
                with mock.patch("os.replace", side_effect=spy_replace):
                    observe(Path("teamctl.py"), root, 1)
                    observe(Path("teamctl.py"), root, 1)
            self.assertEqual(len(seen_sources), 2)
            self.assertEqual(len(set(seen_sources)), 2, "temp names must be unique per write")
            for source in seen_sources:
                self.assertIn(OBSERVATION_FILE, source)
                self.assertTrue(source.endswith(".tmp"))
            leftovers = [name.name for name in (root / ".teamcraft").iterdir()
                         if name.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])
            self.assertTrue((root / ".teamcraft" / OBSERVATION_FILE).exists())

    def test_observe_normalizes_project_root_via_realpath(self) -> None:
        # Review #4 (writer side): the observation records the realpath of the
        # project root so symlinked spellings match the roster reader.
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            alias = root.parent / (root.name + "-alias")
            os.symlink(root, alias)
            try:
                result = mock.Mock(returncode=0, stdout=(
                    '{"team_id":"p1","session_match":true,"members":[]}'))
                with mock.patch("teamcraft.console_worker.subprocess.run", return_value=result):
                    observe(Path("teamctl.py"), alias, 1)
                content = json.loads((root / ".teamcraft" / OBSERVATION_FILE).read_text())
                self.assertEqual(content["project_root"], os.path.realpath(str(root)))
                self.assertNotEqual(content["project_root"], str(alias))
            finally:
                alias.unlink(missing_ok=True)

    def test_observe_cleans_up_temp_file_on_write_failure(self) -> None:
        # Review #3 companion: a failed write leaves no half-written temp file.
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            result = mock.Mock(returncode=0, stdout=(
                '{"team_id":"p1","session_match":true,"members":[]}'))
            with mock.patch("teamcraft.console_worker.subprocess.run", return_value=result):
                with mock.patch("os.replace", side_effect=OSError("boom")):
                    with self.assertRaises(OSError):
                        observe(Path("teamctl.py"), root, 1)
            leftovers = [name.name for name in (root / ".teamcraft").iterdir()
                         if name.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


class ConsoleWakeDispatchTests(unittest.TestCase):
    def test_wake_dispatch_timeout_is_aligned_with_worker_budget(self) -> None:
        # Review #5: the worker passes --timeout-ms to teamctl aligned with
        # its own cap (<= WAKE_DISPATCH_TIMEOUT_SECONDS, < lease TTL), so a
        # 45-120s delivery window cannot be SIGKILLed mid-flight.
        from teamcraft import console_worker

        calls: list[tuple[list[str], float]] = []

        def fake_run(command, timeout):
            calls.append((list(command), timeout))
            if command[2] == "status":
                return 0, json.dumps({"team_id": "team-x", "session_match": True,
                                      "members": []})
            return 0, ""

        ready_calls = {"count": 0}

        def ready():
            # Readiness gate, one loop iteration, one dispatch check.
            ready_calls["count"] += 1
            return ready_calls["count"] <= 3

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            stop = threading.Event()
            with mock.patch("teamcraft.console_worker._run", side_effect=fake_run):
                console_worker.loop(Path("teamctl.py"), root, 0.01, True, stop, ready)

        dispatches = [entry for entry in calls if entry[0][2] == "wake-dispatch"]
        self.assertEqual(len(dispatches), 1)
        command, timeout = dispatches[0]
        self.assertIn("--timeout-ms", command)
        delivery_ms = int(command[command.index("--timeout-ms") + 1])
        self.assertLessEqual(delivery_ms,
                             console_worker.WAKE_DISPATCH_TIMEOUT_SECONDS * 1000)
        self.assertLess(delivery_ms, console_worker.WAKE_LEASE_TTL_SECONDS * 1000)
        self.assertEqual(timeout, console_worker.WAKE_DISPATCH_TIMEOUT_SECONDS)
        # --cwd stays the last argument (teamctl root resolution contract).
        self.assertEqual(command[command.index("--cwd") + 1], str(root))


class ConsoleServiceTests(unittest.TestCase):
    def test_background_observation_and_opt_in_delivery_share_one_lifecycle(self):
        import socket
        import time
        from teamcraft import supervisor
        from teamcraft.errors import ConfigurationError

        with TemporaryDirectory() as temporary, TemporaryDirectory() as second:
            root = Path(temporary)
            teamctl = root / "teamctl.py"
            teamctl.write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "root = Path(sys.argv[-1])\n"
                "if sys.argv[1] == 'status':\n"
                " print(json.dumps({'team_id':'test','session_match':True,'members':[]}))\n"
                "elif sys.argv[1] == 'wake-dispatch':\n"
                " (root / 'dispatched').touch()\n"
            )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            try:
                supervisor.start(str(root), port=port, teamctl=str(teamctl),
                                 observe_interval=0.15, dispatch_wakes=True)
                deadline = time.monotonic() + 5
                while not (root / "dispatched").exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue((root / "dispatched").exists())
                self.assertTrue(supervisor.status(str(root))["running"])
                with self.assertRaises(ConfigurationError):
                    supervisor.start(str(root), port=port)
                with self.assertRaises(ConfigurationError):
                    supervisor.start(second, port=port)
            finally:
                supervisor.stop(str(root))
            self.assertFalse(supervisor.status(str(root))["running"])
