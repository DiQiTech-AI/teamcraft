"""Bounded project observation and optional Wake dispatch loop."""
from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from threading import Event
from collections.abc import Callable

from . import domain, harness_usage, runtime_adapter, session_probe, storage
from .errors import TeamCraftError
from .fresh_start import DATABASE_FILENAME


OBSERVATION_FILE = "console-observation.json"
# Worker-side hard cap (seconds) for one ``teamctl wake-dispatch`` run.
WAKE_DISPATCH_TIMEOUT_SECONDS = 45
# Delivery cap handed to ``teamctl wake-dispatch`` (review #5).
WAKE_DELIVERY_TIMEOUT_MS = 40_000
# Teamctl's default leader-lease TTL (seconds) for ``wake-dispatch``; the delivery cap must stay under it.
WAKE_LEASE_TTL_SECONDS = 60
# Cooldown (seconds) before retrying a ledger_refused attempt that still fails on host.
RECONCILE_REFUSED_COOLDOWN_SECONDS = 60.0
_RECONCILE_RETRY_AFTER: dict[tuple[str, str], float] = {}
_RECONCILE_MAX_COOLDOWN_ENTRIES = 512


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


def clear_reconcile_cooldown() -> None:
    """Clear the host-side ledger_refused reconcile cooldown table (for tests)."""
    _RECONCILE_RETRY_AFTER.clear()


def _refused_unavailable_attempts(db_path: Path, project_root: Path, limit: int) -> tuple[str | None, list[str]]:
    """Read-only fast-path check for terminal attempts sealed unavailable with ledger_refused."""
    if not db_path.is_file():
        return None, []
    try:
        uri = db_path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            real_root = os.path.realpath(str(project_root))
            proj_row = conn.execute(
                "SELECT id FROM projects WHERE repo_path=? OR repo_path=? LIMIT 1",
                (str(project_root), real_root),
            ).fetchone()
            if proj_row is None:
                return None, []
            project_id = str(proj_row[0])
            placeholders = ",".join("?" for _ in domain.TERMINAL_ATTEMPT_STATUSES)
            rows = conn.execute(
                "SELECT a.id FROM attempts a JOIN tasks t ON t.id=a.task_id "
                "WHERE t.project_id=? AND a.status IN (" + placeholders + ") "
                "AND EXISTS (SELECT 1 FROM events f WHERE f.attempt_id=a.id "
                "  AND f.kind='usage.collection_finalized' "
                "  AND json_extract(f.payload_json,'$.status')='unavailable' "
                "  AND json_extract(f.payload_json,'$.reason_code')='ledger_refused') "
                "AND NOT EXISTS (SELECT 1 FROM events r WHERE r.attempt_id=a.id "
                "  AND r.kind='usage.collection_reconciled') "
                "ORDER BY a.id LIMIT ?",
                (project_id, *sorted(domain.TERMINAL_ATTEMPT_STATUSES), limit),
            ).fetchall()
            return project_id, [str(row[0]) for row in rows]
        finally:
            conn.close()
    except (OSError, sqlite3.Error, ValueError):
        return None, []


def reconcile_refused_usage(
    project_root: Path,
    *,
    sessions_root: Path | None = None,
    limit: int = 8,
    now_monotonic: float | None = None,
) -> list[dict[str, object]]:
    """Host-side automatic recollection for sandbox-refused (ledger_refused) attempts.

    Uses a read-only fast-path check first so idle ticks hold no write lock and
    perform zero ledger filesystem I/O. Only attempts finalized as
    ``unavailable`` with ``reason_code == 'ledger_refused'`` are eligible.
    """
    db_path = Path(project_root).resolve() / ".teamcraft" / DATABASE_FILENAME
    project_id, candidates = _refused_unavailable_attempts(db_path, project_root, limit)
    if not project_id or not candidates:
        return []
    now = time.monotonic() if now_monotonic is None else now_monotonic
    db_key = str(db_path)
    eligible = [
        attempt_id
        for attempt_id in candidates
        if _RECONCILE_RETRY_AFTER.get((db_key, attempt_id), 0.0) <= now
    ]
    if not eligible:
        return []

    resolved_sessions_root = (
        harness_usage.default_sessions_root()
        if sessions_root is None
        else Path(sessions_root)
    )
    results: list[dict[str, object]] = []
    conn = storage.connect(db_path)
    try:
        resolved_project_id = runtime_adapter.project_id_for_root(conn, str(project_root))
        if resolved_project_id is None:
            resolved_project_id = project_id
        for attempt_id in eligible:
            try:
                outcome = harness_usage.reconcile_terminal_usage(
                    conn,
                    resolved_project_id,
                    attempt_id,
                    sessions_root=resolved_sessions_root,
                    actor="console-worker",
                    reason="host-side automatic recollect after sandbox ledger_refused",
                )
            except harness_usage.CollectionPending:
                _RECONCILE_RETRY_AFTER[(db_key, attempt_id)] = now + RECONCILE_REFUSED_COOLDOWN_SECONDS
                continue
            except (TeamCraftError, sqlite3.Error, OSError, ValueError):
                _RECONCILE_RETRY_AFTER[(db_key, attempt_id)] = now + RECONCILE_REFUSED_COOLDOWN_SECONDS
                continue
            results.append(outcome)
            if outcome.get("status") in {"reconciled", "exact"}:
                _RECONCILE_RETRY_AFTER.pop((db_key, attempt_id), None)
            else:
                _RECONCILE_RETRY_AFTER[(db_key, attempt_id)] = now + RECONCILE_REFUSED_COOLDOWN_SECONDS
            if len(_RECONCILE_RETRY_AFTER) > _RECONCILE_MAX_COOLDOWN_ENTRIES:
                oldest_key = next(iter(_RECONCILE_RETRY_AFTER))
                _RECONCILE_RETRY_AFTER.pop(oldest_key, None)
    finally:
        conn.close()
    return results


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
            try:
                reconcile_refused_usage(project_root)
            except Exception:
                logging.warning("Host-side ledger_refused usage recollect deferred")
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
