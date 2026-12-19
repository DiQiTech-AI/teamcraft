"""P0.4 operational hardening regressions (serve shutdown + supervisor guards).

Four narrow guarantees are pinned here, each a production incident class:

1. ``teamcraft-api --observe-teamctl`` without ``--project-root`` must not
   crash on ``Path(None)``; the observer watches the same project root the
   API config resolves (explicit argument > ``TEAMCRAFT_PROJECT_ROOT`` > cwd).
2. ``serve.main()`` must *join* the observer thread (bounded) before it
   returns, so no teamctl child outlives shutdown with only a stop signal.
3. ``supervisor._process_identity`` must run ``ps`` under ``LC_ALL=C`` so the
   ``lstart`` layout behind the stored identity is locale-independent, while
   the identity spelling itself stays compatible with previously persisted
   state (24-character start time + ``-m`` module arguments).
4. ``supervisor.start()`` must fail fast with ``ConfigurationError`` when the
   existing database's ``user_version`` is newer than ``SCHEMA_VERSION`` —
   before any uvicorn launch — and keep migrating older schemas as before.
"""

from __future__ import annotations

import math
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

try:  # the API shell needs the web stack; core tests must stay runnable without it
    import uvicorn  # noqa: F401

    _WEB_STACK_OK = True
    _WEB_STACK_REASON = ""
except ImportError as exc:  # pragma: no cover - depends on CI install order
    _WEB_STACK_OK = False
    _WEB_STACK_REASON = f"web dependencies unavailable: {exc}"

from teamcraft.errors import ConfigurationError
from teamcraft.fresh_start import DATABASE_FILENAME
from teamcraft.storage import SCHEMA_VERSION

requires_web = unittest.skipUnless(_WEB_STACK_OK, _WEB_STACK_REASON)

#: macOS ``TemporaryDirectory`` lives under a symlinked ``/var`` path; the
#: production code resolves roots, so tests must compare resolved paths.
_REALPATH = os.path.realpath


class _LaunchAttempted(Exception):
    """Sentinel raised by a mocked ``Popen`` to prove launch was attempted."""


def _write_database(root: Path, user_version: int) -> Path:
    """Create ``<root>/.teamcraft/teamcraft.db`` stamped with a version.

    Returns the *resolved* database path: ``supervisor.start`` derives it
    from ``load_config(...).project_root``, which resolves symlinks (macOS
    ``TemporaryDirectory`` lives under the ``/var`` -> ``/private/var``
    symlink), so assertions must compare resolved spellings.
    """

    runtime = root / ".teamcraft"
    runtime.mkdir(parents=True, exist_ok=True)
    database = runtime / DATABASE_FILENAME
    connection = sqlite3.connect(database)
    try:
        connection.execute(f"PRAGMA user_version = {user_version}")
        connection.commit()
    finally:
        connection.close()
    return Path(_REALPATH(database))


@requires_web
class ObserverProjectRootTests(unittest.TestCase):
    """``--observe-teamctl`` must never see ``Path(None)`` (P0.4 fix 1)."""

    def _run_main(self, argv: list[str], environ_patch: dict[str, str]) -> list[tuple]:
        """Run ``serve.main`` with uvicorn and the observer loop mocked out.

        Returns the ``(teamctl, project_root, stop)`` triples the observer
        thread was started with.
        """

        from teamcraft.api.serve import main

        calls: list[tuple] = []
        started = threading.Event()

        def fake_loop(teamctl, project_root, interval, dispatch_wakes, stop, ready):
            calls.append((teamctl, project_root, stop))
            started.set()

        with mock.patch.dict(os.environ, environ_patch), \
                mock.patch("uvicorn.Server.run"), \
                mock.patch("teamcraft.console_worker.loop", side_effect=fake_loop):
            code = main(argv)
        self.assertEqual(code, 0)
        # main() joins the observer in its finally clause, so the call is
        # already recorded by the time main returns; wait() only absorbs a
        # hypothetical scheduling delay.
        self.assertTrue(started.wait(5), "observer thread never started")
        self.assertEqual(len(calls), 1)
        return calls

    def test_without_project_root_uses_resolved_environment_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            teamctl = Path(temporary) / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            calls = self._run_main(
                ["--observe-teamctl", str(teamctl)],
                {"TEAMCRAFT_PROJECT_ROOT": temporary},
            )
            teamctl_arg, project_root, stop = calls[0]
            self.assertEqual(teamctl_arg, teamctl)
            self.assertEqual(project_root, Path(_REALPATH(temporary)))
            self.assertTrue(stop.is_set())

    def test_explicit_project_root_wins_over_environment(self) -> None:
        with tempfile.TemporaryDirectory() as env_root, \
                tempfile.TemporaryDirectory() as explicit_root:
            teamctl = Path(explicit_root) / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            calls = self._run_main(
                ["--observe-teamctl", str(teamctl),
                 "--project-root", explicit_root],
                {"TEAMCRAFT_PROJECT_ROOT": env_root},
            )
            _, project_root, _ = calls[0]
            self.assertEqual(project_root, Path(_REALPATH(explicit_root)))

    def test_missing_flag_and_environment_falls_back_to_cwd(self) -> None:
        # The original crash: no --project-root, no environment root.  The
        # observer must fall back to the same cwd resolution the API uses.
        from teamcraft.api.serve import main

        with tempfile.TemporaryDirectory() as temporary:
            teamctl = Path(temporary) / "teamctl.py"
            teamctl.write_text("", encoding="utf-8")
            calls: list[tuple] = []
            started = threading.Event()

            def fake_loop(teamctl_arg, project_root, interval, dispatch_wakes, stop, ready):
                calls.append((teamctl_arg, project_root, stop))
                started.set()

            environment = dict(os.environ)
            environment.pop("TEAMCRAFT_PROJECT_ROOT", None)
            previous = Path.cwd()
            os.chdir(temporary)
            try:
                with mock.patch.dict(os.environ, environment, clear=True), \
                        mock.patch("uvicorn.Server.run"), \
                        mock.patch("teamcraft.console_worker.loop", side_effect=fake_loop):
                    code = main(["--observe-teamctl", str(teamctl)])
            finally:
                os.chdir(previous)
            self.assertEqual(code, 0)
            self.assertTrue(started.wait(5))
            _, project_root, _ = calls[0]
            self.assertEqual(project_root, Path(_REALPATH(temporary)))


@requires_web
class ObserverJoinTests(unittest.TestCase):
    """Shutdown must bound-join the observer, not merely signal it (fix 2)."""

    def test_join_timeout_is_bounded_and_positive(self) -> None:
        from teamcraft.api import serve

        timeout = serve.OBSERVER_JOIN_TIMEOUT_SECONDS
        self.assertTrue(math.isfinite(timeout))
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 60, "observer join must stay bounded")

    def test_main_joins_observer_before_returning(self) -> None:
        from teamcraft.api.serve import main

        finished = threading.Event()

        def fake_loop(teamctl, project_root, interval, dispatch_wakes, stop, ready):
            self.assertTrue(stop.wait(5), "stop event was never set")
            # Simulate the tail of an in-flight observation: only a main()
            # that *joins* can still be waiting for this when it returns.
            time.sleep(0.3)
            finished.set()

        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch("uvicorn.Server.run"), \
                mock.patch("teamcraft.console_worker.loop", side_effect=fake_loop):
            code = main(["--observe-teamctl", str(Path(temporary) / "teamctl.py"),
                         "--project-root", temporary])
        self.assertEqual(code, 0)
        # Without the bounded join in the finally clause, main() returns the
        # instant the stop event is set and the thread is still in its tail.
        self.assertTrue(finished.is_set(),
                        "main() returned without joining the observer thread")


class ProcessIdentityLocaleTests(unittest.TestCase):
    """``ps`` identity must be locale-independent yet layout-compatible."""

    def test_ps_runs_with_c_locale_and_keeps_identity_layout(self) -> None:
        from teamcraft import supervisor

        pid = os.getpid()
        start_time = "Tue Dec  9 08:15:31 2026"  # canonical 24-char lstart
        self.assertEqual(len(start_time), 24)
        stdout = (f"{start_time} /usr/local/bin/python -m teamcraft.api"
                  " --project-root /srv/app --port 8765\n")
        with mock.patch("teamcraft.supervisor.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                args=[], returncode=0, stdout=stdout, stderr="")
            identity = supervisor._process_identity(pid)

        run.assert_called_once()
        command, kwargs = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(command, ["ps", "-o", "lstart=,command=", "-p", str(pid)])
        environment = kwargs.get("env") or {}
        self.assertEqual(environment.get("LC_ALL"), "C",
                         "ps must run under the C locale for a stable lstart")
        if "PATH" in os.environ:
            self.assertEqual(environment.get("PATH"), os.environ["PATH"],
                             "LC_ALL=C must not drop the inherited environment")
        # Compatibility: the persisted spelling is unchanged — the 24-character
        # start time plus the ``-m`` module arguments, executable spelling
        # dropped exactly as before the locale fix.
        self.assertEqual(identity, start_time + " -m teamcraft.api"
                         " --project-root /srv/app --port 8765")

    def test_live_process_identity_uses_english_lstart_layout(self) -> None:
        from teamcraft import supervisor

        identity = supervisor._process_identity(os.getpid())
        self.assertIsNotNone(identity)
        self.assertRegex(
            identity,
            r"^[A-Z][a-z]{2} [A-Z][a-z]{2} +\d{1,2} \d{2}:\d{2}:\d{2} \d{4}",
            "lstart must use the C-locale English layout regardless of locale",
        )

    def test_missing_process_still_returns_none(self) -> None:
        from teamcraft import supervisor

        # A pid that cannot exist (far beyond any plausible range) keeps the
        # original liveness contract: None without ever running ps.
        with mock.patch("teamcraft.supervisor.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="")
            self.assertIsNone(supervisor._process_identity(2 ** 30))
        run.assert_not_called()


class SchemaVersionGuardTests(unittest.TestCase):
    """start() refuses a too-new database before launching anything (fix 4)."""

    def test_newer_database_is_refused_before_launch(self) -> None:
        from teamcraft import supervisor

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = _write_database(root, SCHEMA_VERSION + 1)
            with mock.patch("teamcraft.supervisor.subprocess.Popen") as popen, \
                    self.assertRaises(ConfigurationError) as raised:
                supervisor.start(str(root))
            popen.assert_not_called()
            message = str(raised.exception)
            self.assertIn(str(SCHEMA_VERSION + 1), message)
            self.assertIn(str(SCHEMA_VERSION), message)
            self.assertIn(str(database), message)
            # Fail fast: nothing was started, recorded, or logged.
            runtime = root / ".teamcraft"
            self.assertFalse((runtime / "console-supervisor.json").exists())
            self.assertFalse((runtime / "console-supervisor.log").exists())

    def test_older_database_still_migrates_before_launch(self) -> None:
        from teamcraft import supervisor

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = _write_database(root, SCHEMA_VERSION - 1)
            with mock.patch("teamcraft.supervisor.migrate_to_head") as migrate, \
                    mock.patch("teamcraft.supervisor.subprocess.Popen",
                               side_effect=_LaunchAttempted()), \
                    self.assertRaises(_LaunchAttempted):
                supervisor.start(str(root))
            migrate.assert_called_once_with(database)

    def test_head_database_is_not_migrated(self) -> None:
        from teamcraft import supervisor

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write_database(root, SCHEMA_VERSION)
            with mock.patch("teamcraft.supervisor.migrate_to_head") as migrate, \
                    mock.patch("teamcraft.supervisor.subprocess.Popen",
                               side_effect=_LaunchAttempted()), \
                    self.assertRaises(_LaunchAttempted):
                supervisor.start(str(root))
            migrate.assert_not_called()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
