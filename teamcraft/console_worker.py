"""Bounded project observation and optional Wake dispatch loop."""
from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from threading import Event
from collections.abc import Callable

from . import session_probe


OBSERVATION_FILE = "console-observation.json"
# Worker-side hard cap (seconds) for one ``teamctl wake-dispatch`` run.
WAKE_DISPATCH_TIMEOUT_SECONDS = 45
# Delivery cap handed to ``teamctl wake-dispatch`` (review #5).
WAKE_DELIVERY_TIMEOUT_MS = 40_000
# Teamctl's default leader-lease TTL (seconds) for ``wake-dispatch``; the delivery cap must stay under it.
WAKE_LEASE_TTL_SECONDS = 60


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run(command: list[str], timeout: float) -> tuple[int, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return result.returncode, result.stdout


def _observation(payload: object, project_root: Path) -> dict[str, object]:
    base: dict[str, object] = {"schema_version": 1, "observed_at": _utc_now(),
        "source": "teamctl.status",
        # Review #4: normalize like the roster reader so a symlinked root spelling still matches on both sides of the observation file.
        "project_root": os.path.realpath(str(project_root)),
        "team_id": None, "session_match": False, "members": [], "error_kind": None}
    if not isinstance(payload, dict):
        base["error_kind"] = "invalid_output"
        return base
    base["team_id"] = payload.get("team_id") if isinstance(payload.get("team_id"), str) else None
    base["session_match"] = payload.get("session_match") is True
    members = payload.get("members")
    if not isinstance(members, list):
        base["error_kind"] = "invalid_output"
        return base
    clean = []
    for member in members:
        if not isinstance(member, dict):
            continue
        item: dict[str, object] = {
            key: member.get(key)
            for key in (
                "name", "pane_id", "terminal_id", "agent_state",
                "observed_model", "observed_provider", "observed_effort",
            )
            if isinstance(member.get(key), str) and member.get(key)
        }
        item["inspection_error"] = bool(member.get("inspection_error"))
        clean.append(item)
    base["members"] = clean
    return base


def observe(teamctl: Path, project_root: Path, timeout: float, *,
            record_worker_activity: bool = False) -> dict[str, object]:
    command = [sys.executable, str(teamctl), "status"]
    if record_worker_activity:
        # Only the opt-in dispatch loop records durable worker activity/settled evidence.
        command.append("--record-worker-activity")
    command.extend(["--cwd", str(project_root)])
    code, output = _run(command, timeout)
    try:
        payload = json.loads(output) if code == 0 else None
    except json.JSONDecodeError:
        payload = None
    result = _observation(payload, project_root)
    if code != 0:
        result["error_kind"] = "teamctl_failed"
    elif result["session_match"] is True and not result["error_kind"]:
        observed_members = result.get("members")
        if isinstance(observed_members, list) and observed_members:
            try:
                probed = session_probe.probe_project_members(
                    project_root, observed_members
                )
            except Exception:
                probed = {}
            if probed:
                for item in observed_members:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    if not isinstance(name, str) or name not in probed:
                        continue
                    for key, value in probed[name].items():
                        if key not in item and isinstance(value, str) and value:
                            item[key] = value
    path = project_root / ".teamcraft" / OBSERVATION_FILE
    # Review #3: a unique temp name keeps concurrent observers from sharing (and clobbering) one fixed ".tmp" file; os.replace stays atomic.
    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=OBSERVATION_FILE + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(result, sort_keys=True) + "\n")
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return result


def loop(teamctl: Path, project_root: Path, interval: float, dispatch_wakes: bool,
         stop: Event, ready: Callable[[], bool]) -> None:
    """Observe only while our own HTTP server is accepting connections."""
    while not ready():
        if stop.wait(0.1):
            return
    while not stop.is_set() and ready():
        try:
            # Only the dispatch-enabled loop opts in to recording worker activity evidence; observe() stays read-only otherwise.
            observation = observe(teamctl, project_root, timeout=30,
                                  record_worker_activity=dispatch_wakes)
            if (dispatch_wakes and ready() and not stop.is_set()
                    and observation["session_match"] and not observation["error_kind"]):
                code, _ = _run([sys.executable, str(teamctl), "wake-dispatch",
                                "--timeout-ms", str(WAKE_DELIVERY_TIMEOUT_MS),
                                "--cwd", str(project_root)],
                               timeout=WAKE_DISPATCH_TIMEOUT_SECONDS)
                if code:
                    logging.warning("Wake dispatch deferred or failed; inspect the durable Wake queue")
        except (ValueError, OSError):
            logging.warning("Could not refresh console observations")
        stop.wait(interval)
