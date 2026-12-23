"""Project-local lifecycle control for the TeamCraft console service.

The supervisor owns a small, human-readable runtime record.  It starts the
existing local API in a detached process, while the API remains the sole
owner of HTTP, SQLite access, and the browser event stream.  This deliberately
does not turn the supervisor into another state store or a second scheduler.
"""

from __future__ import annotations

import argparse
from collections import deque
from collections.abc import Sequence
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import ipaddress
import json
import math
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid

from .config import load_config
from .errors import ConfigurationError
from .fresh_start import DATABASE_FILENAME
from .storage import SCHEMA_VERSION, migrate_to_head


_STATE_FILENAME = "console-supervisor.json"
_LOG_FILENAME = "console-supervisor.log"
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8765
_DEFAULT_OBSERVE_INTERVAL = 5.0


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
        raise ConfigurationError(
            f"invalid console supervisor state: {state_path}"
        ) from exc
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
    result = subprocess.run(
        ["ps", "-o", "lstart=,command=", "-p", str(pid)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "LC_ALL": "C"},
    )
    identity = result.stdout.strip()
    if not identity:
        return None
    # macOS resolves a virtualenv's Python symlink after exec.  Retain the
    # process start time and module arguments, dropping only that executable
    # spelling so the identity remains stable across the exec boundary.
    marker = identity.find(" -m ")
    return (identity[:24] + identity[marker:]) if marker >= 0 else identity


def _is_owned_running(state: dict[str, object]) -> bool:
    return (
        isinstance(state.get("process_identity"), str)
        and _process_identity(int(state["pid"])) == state["process_identity"]
    )


def _write_state(state_path: Path, value: dict[str, object]) -> None:
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temporary, state_path)


def _wait_ready(
    host: str, port: int, process: subprocess.Popen[object], instance_id: str
) -> None:
    deadline = time.monotonic() + 8
    url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    url = f"http://{url_host}:{port}/api/v1/health/live"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ConfigurationError(
                f"console API exited during startup (exit {process.returncode})"
            )
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if response.status == 200 and payload.get("instance_id") == instance_id:
                    return
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(0.1)
    raise ConfigurationError(f"console API did not become ready at {url}")


def _database_version(database: Path) -> int | None:
    if not database.exists():
        return None
    with closing(
        sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    ) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _validate_database_version(database: Path) -> int | None:
    version = _database_version(database)
    if version is not None and version > SCHEMA_VERSION:
        raise ConfigurationError(
            f"database {database} was created by a newer TeamCraft "
            f"(user_version {version} > {SCHEMA_VERSION}); refusing to start"
        )
    return version


def _resolve_teamctl(root: str, teamctl: str | None) -> Path:
    return (
        Path(teamctl).resolve()
        if teamctl
        else Path(root) / ".agents/skills/teamcraft/scripts/teamctl.py"
    )


def _validate_observe_interval(observe_interval: float) -> None:
    if (
        isinstance(observe_interval, bool)
        or not isinstance(observe_interval, (int, float))
        or not math.isfinite(observe_interval)
        or observe_interval <= 0
    ):
        raise ConfigurationError("observe interval must be finite and positive")


def _validate_start_inputs(
    root: str,
    runtime: Path,
    *,
    dispatch_wakes: bool,
    observe_interval: float,
    teamctl: str | None,
) -> tuple[Path, int | None]:
    _validate_observe_interval(observe_interval)
    teamctl_path = _resolve_teamctl(root, teamctl)
    if dispatch_wakes and not teamctl_path.is_file():
        raise ConfigurationError("Wake delivery requires the project's teamctl script")
    version = _validate_database_version(runtime / DATABASE_FILENAME)
    return teamctl_path, version


def _validate_restart_bind(host: str, port: int) -> None:
    if not _is_valid_restart_host(host):
        candidate = host.strip() if isinstance(host, str) else ""
        if not candidate:
            raise ConfigurationError("API host must not be empty")
        raise ConfigurationError(
            f"refusing non-loopback bind {host!r}: external exposure requires "
            "an explicit allow_non_loopback opt-in (PLAN §9.2-1)"
        )
    if isinstance(port, bool) or not isinstance(port, int):
        raise ConfigurationError("API port must be an integer")
    if not 1 <= port <= 65535:
        raise ConfigurationError(f"API port out of range: {port}")


def _is_valid_restart_host(host: object) -> bool:
    if not isinstance(host, str) or not host.strip():
        return False
    candidate = host.strip()
    address = (
        candidate[1:-1]
        if candidate.startswith("[") and candidate.endswith("]")
        else candidate
    )
    if address.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _start_locked(
    root: str,
    runtime: Path,
    state_path: Path,
    log_path: Path,
    *,
    host: str,
    port: int,
    dispatch_wakes: bool,
    observe_interval: float,
    teamctl_path: Path,
    database_version: int | None,
) -> dict[str, object]:
    database = runtime / DATABASE_FILENAME
    if database_version is not None and database_version < SCHEMA_VERSION:
        migrate_to_head(database)
    instance_id = uuid.uuid4().hex
    command = [
        sys.executable,
        "-m",
        "teamcraft.api",
        "--project-root",
        root,
        "--host",
        host,
        "--port",
        str(port),
        "--instance-id",
        instance_id,
    ]
    observer_enabled = teamctl_path.is_file()
    if observer_enabled:
        command.extend(
            [
                "--observe-teamctl",
                str(teamctl_path),
                "--observe-interval",
                str(observe_interval),
            ]
        )
    if dispatch_wakes:
        command.append("--dispatch-wakes")
    with log_path.open("a", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    try:
        _wait_ready(host, port, process, instance_id)
        identity = _process_identity(process.pid)
        if identity is None:
            raise ConfigurationError("console API disappeared after readiness check")
        state: dict[str, object] = {
            "pid": process.pid,
            "process_identity": identity,
            "observer_enabled": observer_enabled,
            "dispatch_wakes": dispatch_wakes,
            "observe_interval": float(observe_interval),
            "teamctl": str(teamctl_path) if observer_enabled else None,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "project_root": root,
            "host": host,
            "port": port,
            "log_file": str(log_path),
        }
        _write_state(state_path, state)
    except Exception:
        if process.poll() is None:
            process.terminate()
        raise
    return state


def start(
    project_root: str | None,
    *,
    host: str | None = None,
    port: int | None = None,
    dispatch_wakes: bool = False,
    observe_interval: float = 5.0,
    teamctl: str | None = None,
) -> dict[str, object]:
    """Start the local console API once and return its persisted identity."""

    runtime, state_path, log_path = _paths(project_root)
    root = str(load_config(project_root).project_root)
    _validate_observe_interval(observe_interval)
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _lifecycle_lock(runtime):
        previous = _read_state(state_path)
        if previous is not None and _is_owned_running(previous):
            raise ConfigurationError(
                f"console supervisor already running (pid {previous['pid']})"
            )
        if previous is not None:
            state_path.unlink(missing_ok=True)
        teamctl_path, database_version = _validate_start_inputs(
            root,
            runtime,
            dispatch_wakes=dispatch_wakes,
            observe_interval=observe_interval,
            teamctl=teamctl,
        )
        return _start_locked(
            root,
            runtime,
            state_path,
            log_path,
            host=host or _DEFAULT_HOST,
            port=_DEFAULT_PORT if port is None else port,
            dispatch_wakes=dispatch_wakes,
            observe_interval=observe_interval,
            teamctl_path=teamctl_path,
            database_version=database_version,
        )


def status(project_root: str | None) -> dict[str, object]:
    """Return the persisted service identity and a fresh process liveness check."""

    _, state_path, log_path = _paths(project_root)
    state = _read_state(state_path)
    if state is None:
        return {"running": False, "log_file": str(log_path)}
    return {**state, "running": _is_owned_running(state)}


def _stop_locked(
    state_path: Path,
    state: dict[str, object],
    timeout_seconds: float,
) -> None:
    pid = int(state["pid"])
    if _is_owned_running(state):
        os.killpg(pid, signal.SIGTERM)
        deadline = time.monotonic() + timeout_seconds
        while _is_owned_running(state) and time.monotonic() < deadline:
            time.sleep(0.05)
        if _is_owned_running(state):
            raise ConfigurationError(
                f"console supervisor pid {pid} did not stop within {timeout_seconds:g}s"
            )
    state_path.unlink(missing_ok=True)


def stop(project_root: str | None, *, timeout_seconds: float = 10.0) -> bool:
    """Request graceful stop, waiting briefly before recording completion."""

    runtime, state_path, _ = _paths(project_root)
    with _lifecycle_lock(runtime):
        state = _read_state(state_path)
        if state is None:
            return False
        _stop_locked(state_path, state, timeout_seconds)
        return True


def restart(
    project_root: str | None,
    *,
    host: str | None = None,
    port: int | None = None,
    dispatch_wakes: bool | None = None,
    observe_interval: float | None = None,
    teamctl: str | None = None,
    if_running: bool = False,
    timeout_seconds: float = 10.0,
) -> dict[str, object] | None:
    """Atomically stop and start the console, inheriting persisted settings."""

    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ConfigurationError("timeout must be finite and positive")
    runtime, state_path, log_path = _paths(project_root)
    root = str(load_config(project_root).project_root)
    if if_running and not runtime.is_dir():
        return None
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _lifecycle_lock(runtime):
        previous = _read_state(state_path)
        was_running = previous is not None and _is_owned_running(previous)
        if if_running and not was_running:
            return None

        saved = previous or {}
        if host is None:
            saved_host = saved.get("host")
            host = saved_host if _is_valid_restart_host(saved_host) else _DEFAULT_HOST
        if port is None:
            saved_port = saved.get("port")
            port = (
                saved_port
                if (
                    isinstance(saved_port, int)
                    and not isinstance(saved_port, bool)
                    and 1 <= saved_port <= 65535
                )
                else _DEFAULT_PORT
            )
        if dispatch_wakes is None:
            saved_dispatch = saved.get("dispatch_wakes")
            dispatch_wakes = (
                saved_dispatch if isinstance(saved_dispatch, bool) else False
            )
        if observe_interval is None:
            saved_interval = saved.get("observe_interval")
            observe_interval = (
                float(saved_interval)
                if (
                    isinstance(saved_interval, (int, float))
                    and not isinstance(saved_interval, bool)
                    and math.isfinite(saved_interval)
                    and saved_interval > 0
                )
                else _DEFAULT_OBSERVE_INTERVAL
            )
        if teamctl is None:
            saved_teamctl = saved.get("teamctl")
            teamctl = (
                saved_teamctl
                if isinstance(saved_teamctl, str) and bool(saved_teamctl)
                else None
            )

        _validate_restart_bind(host, port)
        host = host.strip()
        teamctl_path, database_version = _validate_start_inputs(
            root,
            runtime,
            dispatch_wakes=dispatch_wakes,
            observe_interval=observe_interval,
            teamctl=teamctl,
        )
        if was_running:
            assert previous is not None
            _stop_locked(state_path, previous, timeout_seconds)
        elif previous is not None:
            state_path.unlink(missing_ok=True)
        return _start_locked(
            root,
            runtime,
            state_path,
            log_path,
            host=host,
            port=port,
            dispatch_wakes=dispatch_wakes,
            observe_interval=observe_interval,
            teamctl_path=teamctl_path,
            database_version=database_version,
        )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="teamcraft-console",
        description="Manage the project-local TeamCraft console service.",
    )
    parser.add_argument(
        "--project-root", default=None, help="project root owning .teamcraft"
    )
    subcommands = parser.add_subparsers(dest="action", required=True)
    start_parser = subcommands.add_parser(
        "start", help="start the console in the background"
    )
    start_parser.add_argument("--host", default=None)
    start_parser.add_argument("--port", type=int, default=None)
    start_parser.add_argument(
        "--dispatch-wakes",
        action="store_true",
        help="explicitly enable periodic teamctl wake-dispatch",
    )
    start_parser.add_argument("--observe-interval", type=float, default=5.0)
    start_parser.add_argument("--teamctl", default=None)
    restart_parser = subcommands.add_parser(
        "restart", help="restart the console in the background"
    )
    restart_parser.add_argument("--host", default=None)
    restart_parser.add_argument("--port", type=int, default=None)
    restart_parser.add_argument(
        "--dispatch-wakes",
        action=argparse.BooleanOptionalAction,
        default=None,
    )
    restart_parser.add_argument("--observe-interval", type=float, default=None)
    restart_parser.add_argument("--teamctl", default=None)
    restart_parser.add_argument("--if-running", action="store_true")
    restart_parser.add_argument("--timeout", type=float, default=10.0)
    subcommands.add_parser("status", help="show console service status")
    subcommands.add_parser("stop", help="stop the console service")
    logs_parser = subcommands.add_parser("logs", help="print recent console logs")
    logs_parser.add_argument("--lines", type=int, default=100)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "start":
            state = start(
                args.project_root,
                host=args.host,
                port=args.port,
                dispatch_wakes=args.dispatch_wakes,
                observe_interval=args.observe_interval,
                teamctl=args.teamctl,
            )
            print(json.dumps({"running": True, **state}, sort_keys=True))
        elif args.action == "restart":
            state = restart(
                args.project_root,
                host=args.host,
                port=args.port,
                dispatch_wakes=args.dispatch_wakes,
                observe_interval=args.observe_interval,
                teamctl=args.teamctl,
                if_running=args.if_running,
                timeout_seconds=args.timeout,
            )
            if state is None:
                print(
                    json.dumps({"restarted": False, "running": False}, sort_keys=True)
                )
            else:
                print(
                    json.dumps(
                        {"restarted": True, "running": True, **state}, sort_keys=True
                    )
                )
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
