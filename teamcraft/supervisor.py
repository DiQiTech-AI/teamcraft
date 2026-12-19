"""Project-local lifecycle control for the TeamCraft console service.

The supervisor owns a small, human-readable runtime record.  It starts the
existing local API in a detached process, while the API remains the sole
owner of HTTP, SQLite access, and the browser event stream.  This deliberately
does not turn the supervisor into another state store or a second scheduler.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import math
from collections import deque
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid
from collections.abc import Sequence

from .config import load_config
from .errors import ConfigurationError
from .fresh_start import DATABASE_FILENAME
from .storage import SCHEMA_VERSION, migrate_to_head


_STATE_FILENAME = "console-supervisor.json"
_LOG_FILENAME = "console-supervisor.log"

@contextmanager
def _lifecycle_lock(runtime: Path):
    """Serialize lifecycle actions for this project."""
    import fcntl
    with (runtime / "console-supervisor.lock").open("a+") as file:
        fcntl.flock(file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def _paths(project_root: str | None) -> tuple[Path, Path, Path]:
    runtime = load_config(project_root).runtime_directory
    return runtime, runtime / _STATE_FILENAME, runtime / _LOG_FILENAME


def _read_state(state_path: Path) -> dict[str, object] | None:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"invalid console supervisor state: {state_path}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("pid"), int):
        raise ConfigurationError(f"invalid console supervisor state: {state_path}")
    return value


def _process_identity(pid: int) -> str | None:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        return None
    # P0.4: pin LC_ALL=C so the ``lstart`` layout (English weekday/month
    # abbreviations, fixed 24-character field) is locale-independent; the
    # identity slice below assumes exactly that spelling, and a daemon
    # inherited with a non-English locale must not change it.
    result = subprocess.run(["ps", "-o", "lstart=,command=", "-p", str(pid)], check=False, capture_output=True, text=True,
                            env={**os.environ, "LC_ALL": "C"})
    identity = result.stdout.strip()
    if not identity:
        return None
    # macOS resolves a virtualenv's Python symlink after exec.  Retain the
    # process start time and module arguments, dropping only that executable
    # spelling so the identity remains stable across the exec boundary.
    marker = identity.find(" -m ")
    return (identity[:24] + identity[marker:]) if marker >= 0 else identity


def _is_owned_running(state: dict[str, object]) -> bool:
    return (isinstance(state.get("process_identity"), str)
            and _process_identity(int(state["pid"])) == state["process_identity"])


def _write_state(state_path: Path, value: dict[str, object]) -> None:
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, state_path)


def _wait_ready(host: str, port: int, process: subprocess.Popen[object], instance_id: str) -> None:
    deadline = time.monotonic() + 8
    url = f"http://{host}:{port}/api/v1/health/live"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ConfigurationError(f"console API exited during startup (exit {process.returncode})")
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if response.status == 200 and payload.get("instance_id") == instance_id:
                    return
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(0.1)
    raise ConfigurationError(f"console API did not become ready at {url}")


def start(project_root: str | None, *, host: str | None = None, port: int | None = None,
          dispatch_wakes: bool = False, observe_interval: float = 5.0,
          teamctl: str | None = None) -> dict[str, object]:
    """Start the local console API once and return its persisted identity."""

    runtime, state_path, log_path = _paths(project_root)
    if not math.isfinite(observe_interval) or observe_interval <= 0:
        raise ConfigurationError("observe interval must be finite and positive")
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _lifecycle_lock(runtime):
        previous = _read_state(state_path)
        if previous is not None and _is_owned_running(previous):
            raise ConfigurationError(f"console supervisor already running (pid {previous['pid']})")
        if previous is not None:
            state_path.unlink(missing_ok=True)
        root = str(load_config(project_root).project_root)
        database = runtime / DATABASE_FILENAME
        if database.exists():
            # A head database needs no write transaction.  Older schemas use
            # the repository's normal forward-only migration path.  P0.4: a
            # database written by a *newer* TeamCraft is refused up front —
            # read-only PRAGMA, no migration attempt — so this build never
            # launches a server that would operate on a schema it cannot
            # understand (and corrupt it by writing backwards).
            with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise ConfigurationError(
                    f"database {database} was created by a newer TeamCraft "
                    f"(user_version {version} > {SCHEMA_VERSION}); refusing to start"
                )
            if version < SCHEMA_VERSION:
                migrate_to_head(database)
        resolved_host, resolved_port = host or "127.0.0.1", 8765 if port is None else port
        instance_id = uuid.uuid4().hex
        command = [sys.executable, "-m", "teamcraft.api", "--project-root", root, "--host", resolved_host, "--port", str(resolved_port), "--instance-id", instance_id]
        teamctl_path = (Path(teamctl).resolve() if teamctl else
                        Path(root) / ".agents/skills/teamcraft/scripts/teamctl.py")
        observe_enabled = teamctl_path.is_file()
        if dispatch_wakes and not observe_enabled:
            raise ConfigurationError("Wake delivery requires the project's teamctl script")
        if observe_enabled:
            command.extend(["--observe-teamctl", str(teamctl_path),
                            "--observe-interval", str(observe_interval)])
        if dispatch_wakes:
            command.append("--dispatch-wakes")
        with log_path.open("a", encoding="utf-8") as log_file:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        try:
            _wait_ready(resolved_host, resolved_port, process, instance_id)
        except Exception:
            if process.poll() is None:
                process.terminate()
            raise
        identity = _process_identity(process.pid)
        if identity is None:
            raise ConfigurationError("console API disappeared after readiness check")
        state: dict[str, object] = {
            "pid": process.pid, "process_identity": identity, "observer_enabled": observe_enabled,
            "dispatch_wakes": dispatch_wakes, "started_at": datetime.now(timezone.utc).isoformat(),
            "project_root": root, "host": resolved_host, "port": resolved_port, "log_file": str(log_path),
        }
        _write_state(state_path, state)
        return state


def status(project_root: str | None) -> dict[str, object]:
    """Return the persisted service identity and a fresh process liveness check."""

    _, state_path, log_path = _paths(project_root)
    state = _read_state(state_path)
    if state is None:
        return {"running": False, "log_file": str(log_path)}
    return {**state, "running": _is_owned_running(state)}


def stop(project_root: str | None, *, timeout_seconds: float = 10.0) -> bool:
    """Request graceful stop, waiting briefly before recording completion."""

    runtime, state_path, _ = _paths(project_root)
    with _lifecycle_lock(runtime):
        state = _read_state(state_path)
        if state is None:
            return False
        pid = int(state["pid"])
        if _is_owned_running(state):
            os.killpg(pid, signal.SIGTERM)
            deadline = time.monotonic() + timeout_seconds
            while _is_owned_running(state) and time.monotonic() < deadline:
                time.sleep(0.05)
            if _is_owned_running(state):
                raise ConfigurationError(f"console supervisor pid {pid} did not stop within {timeout_seconds:g}s")
        state_path.unlink(missing_ok=True)
        return True


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="teamcraft-console", description="Manage the project-local TeamCraft console service.")
    parser.add_argument("--project-root", default=None, help="project root owning .teamcraft")
    subcommands = parser.add_subparsers(dest="action", required=True)
    start_parser = subcommands.add_parser("start", help="start the console in the background")
    start_parser.add_argument("--host", default=None)
    start_parser.add_argument("--port", type=int, default=None)
    start_parser.add_argument("--dispatch-wakes", action="store_true", help="explicitly enable periodic teamctl wake-dispatch")
    start_parser.add_argument("--observe-interval", type=float, default=5.0)
    start_parser.add_argument("--teamctl", default=None)
    subcommands.add_parser("status", help="show console service status")
    subcommands.add_parser("stop", help="stop the console service")
    logs_parser = subcommands.add_parser("logs", help="print recent console logs")
    logs_parser.add_argument("--lines", type=int, default=100)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "start":
            state = start(args.project_root, host=args.host, port=args.port, dispatch_wakes=args.dispatch_wakes, observe_interval=args.observe_interval, teamctl=args.teamctl)
            print(json.dumps({"running": True, **state}, sort_keys=True))
        elif args.action == "status":
            print(json.dumps(status(args.project_root), sort_keys=True))
        elif args.action == "stop":
            print(json.dumps({"stopped": stop(args.project_root)}))
        else:
            _, _, log_path = _paths(args.project_root)
            if log_path.exists() and args.lines > 0:
                with log_path.open(encoding="utf-8", errors="replace") as log:
                    print("".join(deque(log, maxlen=args.lines)), end="")
    except ConfigurationError as exc:
        print(f"teamcraft-console: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
