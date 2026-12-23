"""Regression coverage for the atomic console supervisor restart lifecycle."""

from __future__ import annotations

from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
import io
import json
import math
from pathlib import Path
import socket
import sqlite3
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

from teamcraft import supervisor
from teamcraft.errors import ConfigurationError
from teamcraft.fresh_start import DATABASE_FILENAME
from teamcraft.storage import SCHEMA_VERSION


def _state(root: Path, **overrides: object) -> dict[str, object]:
    runtime = root / ".teamcraft"
    runtime.mkdir(parents=True, exist_ok=True)
    value: dict[str, object] = {
        "pid": 43210,
        "process_identity": "owned process",
        "observer_enabled": False,
        "dispatch_wakes": False,
        "started_at": "2026-01-01T00:00:00+00:00",
        "project_root": str(root.resolve()),
        "host": "127.0.0.1",
        "port": 49152,
        "log_file": str(runtime / "console-supervisor.log"),
    }
    value.update(overrides)
    (runtime / "console-supervisor.json").write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return value


def _database(root: Path, version: int) -> Path:
    runtime = root / ".teamcraft"
    runtime.mkdir(parents=True, exist_ok=True)
    path = runtime / DATABASE_FILENAME
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
    return path


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _health(port: int) -> dict[str, object]:
    with urllib.request.urlopen(
        f"http://127.0.0.1:{port}/api/v1/health/live", timeout=2
    ) as response:
        if response.status != 200:
            raise AssertionError(f"health endpoint returned {response.status}")
        return json.loads(response.read().decode("utf-8"))


class RestartFailClosedTests(unittest.TestCase):
    def _assert_preflight_preserves_running_state(
        self,
        root: Path,
        **restart_kwargs: object,
    ) -> None:
        state_path = root / ".teamcraft/console-supervisor.json"
        before = state_path.read_bytes()
        with (
            mock.patch.object(supervisor, "_is_owned_running", return_value=True),
            mock.patch.object(supervisor.os, "killpg") as killpg,
            self.assertRaises(ConfigurationError),
        ):
            supervisor.restart(str(root), **restart_kwargs)
        killpg.assert_not_called()
        self.assertEqual(state_path.read_bytes(), before)

    def test_invalid_observe_intervals_do_not_stop_running_service(self) -> None:
        for interval in (0.0, -0.1, math.nan):
            with (
                self.subTest(interval=interval),
                tempfile.TemporaryDirectory() as temporary,
            ):
                root = Path(temporary)
                _state(root)
                self._assert_preflight_preserves_running_state(
                    root, observe_interval=interval
                )

    def test_missing_teamctl_does_not_stop_running_service(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root)
            self._assert_preflight_preserves_running_state(
                root,
                dispatch_wakes=True,
                teamctl=str(root / "missing-teamctl.py"),
            )

    def test_newer_database_does_not_stop_running_service(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root)
            _database(root, SCHEMA_VERSION + 1)
            self._assert_preflight_preserves_running_state(root)

    def test_invalid_timeout_and_bind_do_not_stop_running_service(self) -> None:
        for kwargs in (
            {"timeout_seconds": 0.0},
            {"timeout_seconds": math.inf},
            {"port": 0},
            {"host": "0.0.0.0"},
        ):
            with (
                self.subTest(kwargs=kwargs),
                tempfile.TemporaryDirectory() as temporary,
            ):
                root = Path(temporary)
                _state(root)
                self._assert_preflight_preserves_running_state(root, **kwargs)


class RestartInheritanceTests(unittest.TestCase):
    def _restart_call(
        self,
        root: Path,
        **kwargs: object,
    ) -> mock._Call:
        with (
            mock.patch.object(supervisor, "_is_owned_running", return_value=True),
            mock.patch.object(supervisor, "_stop_locked") as stop_locked,
            mock.patch.object(
                supervisor, "_start_locked", return_value={"pid": 54321}
            ) as start_locked,
        ):
            self.assertEqual(supervisor.restart(str(root), **kwargs), {"pid": 54321})
        stop_locked.assert_called_once()
        return start_locked.call_args

    def test_inherits_persisted_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            teamctl = root / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            _state(
                root,
                host="localhost",
                port=50123,
                dispatch_wakes=True,
                observe_interval=0.75,
                teamctl=str(teamctl),
            )
            call = self._restart_call(root)
            self.assertEqual(call.kwargs["host"], "localhost")
            self.assertEqual(call.kwargs["port"], 50123)
            self.assertIs(call.kwargs["dispatch_wakes"], True)
            self.assertEqual(call.kwargs["observe_interval"], 0.75)
            self.assertEqual(call.kwargs["teamctl_path"], teamctl.resolve())

    def test_old_state_uses_new_field_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root)
            call = self._restart_call(root)
            self.assertIs(call.kwargs["dispatch_wakes"], False)
            self.assertEqual(call.kwargs["observe_interval"], 5.0)
            self.assertEqual(
                call.kwargs["teamctl_path"],
                root.resolve() / ".agents/skills/teamcraft/scripts/teamctl.py",
            )

    def test_explicit_values_override_persisted_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            teamctl = root / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            _state(
                root,
                port=50123,
                dispatch_wakes=True,
                observe_interval=0.75,
                teamctl=str(teamctl),
            )
            call = self._restart_call(
                root,
                port=50124,
                dispatch_wakes=False,
                observe_interval=1.25,
            )
            self.assertEqual(call.kwargs["port"], 50124)
            self.assertIs(call.kwargs["dispatch_wakes"], False)
            self.assertEqual(call.kwargs["observe_interval"], 1.25)

    def test_restart_holds_one_lifecycle_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root, pid=43210)
            entries = 0
            held = False
            order: list[str] = []
            identity_checks = 0
            launched_command: list[str] = []

            @contextmanager
            def counted_lock(runtime: Path):
                nonlocal entries, held
                entries += 1
                held = True
                try:
                    yield
                finally:
                    held = False

            def owned_running(state: dict[str, object]) -> bool:
                nonlocal identity_checks
                self.assertTrue(held)
                identity_checks += 1
                return identity_checks <= 2

            def killpg(pid: int, sent_signal: int) -> None:
                self.assertTrue(held)
                self.assertEqual(pid, 43210)
                self.assertEqual(sent_signal, supervisor.signal.SIGTERM)
                order.append("stop")

            class FakeProcess:
                pid = 54321
                returncode = None

                @staticmethod
                def poll() -> None:
                    return None

            def popen(command: list[str], **kwargs: object) -> FakeProcess:
                self.assertTrue(held)
                launched_command.extend(command)
                order.append("start")
                return FakeProcess()

            def wait_ready(
                host: str,
                port: int,
                process: FakeProcess,
                instance_id: str,
            ) -> None:
                self.assertTrue(held)
                self.assertEqual(process.pid, 54321)
                self.assertEqual(
                    launched_command[launched_command.index("--instance-id") + 1],
                    instance_id,
                )
                self.assertNotIn("--rotate-token", launched_command)
                order.append("ready")

            with (
                mock.patch.object(supervisor, "_lifecycle_lock", counted_lock),
                mock.patch.object(
                    supervisor, "_is_owned_running", side_effect=owned_running
                ),
                mock.patch.object(supervisor.os, "killpg", side_effect=killpg),
                mock.patch.object(supervisor.time, "sleep"),
                mock.patch.object(supervisor.subprocess, "Popen", side_effect=popen),
                mock.patch.object(supervisor, "_wait_ready", side_effect=wait_ready),
                mock.patch.object(
                    supervisor, "_process_identity", return_value="new identity"
                ),
                redirect_stdout(io.StringIO()) as output,
            ):
                code = supervisor.main(
                    ["--project-root", str(root), "restart", "--if-running"]
                )
            self.assertEqual(code, 0)
            self.assertEqual(entries, 1)
            self.assertEqual(order, ["stop", "start", "ready"])
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["pid"], 54321)
            self.assertTrue(payload["restarted"])
            persisted = json.loads(
                (root / ".teamcraft/console-supervisor.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(persisted["pid"], 54321)
            self.assertEqual(persisted["process_identity"], "new identity")

    def test_stop_timeout_keeps_previous_state_and_does_not_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root)
            state_path = root / ".teamcraft/console-supervisor.json"
            before = state_path.read_bytes()
            with (
                mock.patch.object(supervisor, "_is_owned_running", return_value=True),
                mock.patch.object(supervisor.os, "killpg") as killpg,
                mock.patch.object(supervisor, "_start_locked") as start_locked,
                self.assertRaises(ConfigurationError),
            ):
                supervisor.restart(str(root), timeout_seconds=0.001)
            killpg.assert_called_once_with(43210, supervisor.signal.SIGTERM)
            start_locked.assert_not_called()
            self.assertEqual(state_path.read_bytes(), before)


class RestartConditionalAndCliTests(unittest.TestCase):
    def test_if_running_without_runtime_has_zero_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.object(supervisor, "_start_locked") as start_locked:
                self.assertIsNone(supervisor.restart(str(root), if_running=True))
            start_locked.assert_not_called()
            self.assertFalse((root / ".teamcraft").exists())

    def test_if_running_preserves_stale_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _state(root)
            state_path = root / ".teamcraft/console-supervisor.json"
            before = state_path.read_bytes()
            with (
                mock.patch.object(supervisor, "_is_owned_running", return_value=False),
                mock.patch.object(supervisor, "_start_locked") as start_locked,
            ):
                self.assertIsNone(supervisor.restart(str(root), if_running=True))
            start_locked.assert_not_called()
            self.assertEqual(state_path.read_bytes(), before)

    def test_without_if_running_starts_when_no_state_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.object(
                supervisor, "_start_locked", return_value={"pid": 54321}
            ) as start_locked:
                state = supervisor.restart(str(root), port=50125)
            self.assertEqual(state, {"pid": 54321})
            self.assertEqual(start_locked.call_args.kwargs["port"], 50125)

    def test_cli_if_running_noop_json(self) -> None:
        output = io.StringIO()
        with (
            mock.patch.object(supervisor, "restart", return_value=None),
            redirect_stdout(output),
        ):
            code = supervisor.main(
                ["--project-root", "/unused", "restart", "--if-running"]
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(output.getvalue()), {"restarted": False, "running": False}
        )

    def test_cli_running_json_and_explicit_overrides(self) -> None:
        output = io.StringIO()
        with (
            mock.patch.object(
                supervisor, "restart", return_value={"pid": 54321, "port": 50127}
            ) as restart_call,
            redirect_stdout(output),
        ):
            code = supervisor.main(
                [
                    "--project-root",
                    "/unused",
                    "restart",
                    "--if-running",
                    "--no-dispatch-wakes",
                    "--port",
                    "50127",
                    "--observe-interval",
                    "1.5",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(output.getvalue()),
            {
                "pid": 54321,
                "port": 50127,
                "restarted": True,
                "running": True,
            },
        )
        self.assertIs(restart_call.call_args.kwargs["dispatch_wakes"], False)
        self.assertEqual(restart_call.call_args.kwargs["port"], 50127)
        self.assertEqual(restart_call.call_args.kwargs["observe_interval"], 1.5)

    def test_cli_configuration_error_uses_existing_contract(self) -> None:
        error = io.StringIO()
        with (
            mock.patch.object(
                supervisor, "restart", side_effect=ConfigurationError("unsafe")
            ),
            redirect_stderr(error),
        ):
            code = supervisor.main(["restart"])
        self.assertEqual(code, 2)
        self.assertEqual(error.getvalue(), "teamcraft-console: unsafe\n")


class StartPersistenceTests(unittest.TestCase):
    def test_start_persists_restart_configuration(self) -> None:
        class FakeProcess:
            pid = 54321
            returncode = None

            @staticmethod
            def poll() -> None:
                return None

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            teamctl = root / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            with (
                mock.patch.object(
                    supervisor.subprocess, "Popen", return_value=FakeProcess()
                ),
                mock.patch.object(supervisor, "_wait_ready"),
                mock.patch.object(
                    supervisor, "_process_identity", return_value="identity"
                ),
            ):
                state = supervisor.start(
                    str(root),
                    port=50128,
                    dispatch_wakes=True,
                    observe_interval=0.25,
                    teamctl=str(teamctl),
                )
            self.assertEqual(state["observe_interval"], 0.25)
            self.assertEqual(state["teamctl"], str(teamctl.resolve()))
            persisted = json.loads(
                (root / ".teamcraft/console-supervisor.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(persisted["observe_interval"], 0.25)
            self.assertEqual(persisted["teamctl"], str(teamctl.resolve()))


try:
    import fastapi  # noqa: F401
    import uvicorn  # noqa: F401

    _WEB_STACK_AVAILABLE = True
except ImportError:
    _WEB_STACK_AVAILABLE = False


@unittest.skipUnless(_WEB_STACK_AVAILABLE, "web dependencies unavailable")
class RestartLoopbackIntegrationTests(unittest.TestCase):
    def test_real_start_restart_and_stop_preserve_session_token(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            try:
                port = _free_port()
            except PermissionError as exc:
                self.skipTest(f"sandbox blocks loopback socket binding: {exc}")
            started = False
            try:
                first = supervisor.start(str(root), port=port)
                started = True
                first_health = _health(port)
                token_path = root / ".teamcraft/api/session-token"
                first_token = token_path.read_text(encoding="utf-8")

                second = supervisor.restart(str(root))
                self.assertIsNotNone(second)
                assert second is not None
                second_health = _health(port)
                self.assertNotEqual(first["pid"], second["pid"])
                self.assertNotEqual(
                    first_health.get("instance_id"), second_health.get("instance_id")
                )
                deadline = time.monotonic() + 3
                while (
                    supervisor._process_identity(int(first["pid"])) is not None
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.05)
                self.assertIsNone(supervisor._process_identity(int(first["pid"])))
                self.assertEqual(token_path.read_text(encoding="utf-8"), first_token)
            finally:
                if started:
                    supervisor.stop(str(root))
            self.assertFalse(supervisor.status(str(root))["running"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
