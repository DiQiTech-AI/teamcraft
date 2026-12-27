"""Bounded, read-only live native session model probing (pure stdlib Core).

Probes active member native sessions (Antigravity, Codex, Claude, OpenCode) to
observe the latest reported model/provider/reasoning effort without mutating
any harness state, holding database locks, or crossing symlink boundaries.
All failures are fail-closed and return ``None``.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from typing import Any

from . import agy_usage, harness_usage, opencode_usage
from .errors import ValidationError
from .fresh_start import DATABASE_FILENAME

_TAIL_CHUNK_BYTES = 256 * 1024
_MAX_TAIL_SCAN_BYTES = 4 * 1024 * 1024
_MAX_HEAD_SCAN_BYTES = 64 * 1024
_MAX_LINE_BYTES = 2 * 1024 * 1024
_CACHE_MAX_ENTRIES = 256
_MAX_SCAN_ENTRIES = 50_000

_SAFE_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:+-]{0,199}\Z")
_VALID_EFFORTS = frozenset({"low", "medium", "high", "xhigh"})
_TERMINAL_MEMBER_PHASES = frozenset({"completed", "released"})

_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@dataclass(frozen=True)
class LiveSessionModel:
    model: str | None
    provider: str | None = None
    effort: str | None = None

    def to_observation_fields(self) -> dict[str, str]:
        fields: dict[str, str] = {}
        if self.model:
            fields["observed_model"] = self.model
        if self.provider:
            fields["observed_provider"] = self.provider
        if self.effort:
            fields["observed_effort"] = self.effort
        return fields


_CACHE: "OrderedDict[tuple[str, str], tuple[tuple[int, ...], LiveSessionModel | None]]" = OrderedDict()


def clear_probe_cache() -> None:
    """Clear the bounded in-memory live probe cache (primarily for tests)."""
    _CACHE.clear()


def _cache_get(key: tuple[str, str], stat_key: tuple[int, ...]) -> tuple[bool, LiveSessionModel | None]:
    entry = _CACHE.get(key)
    if entry is not None and entry[0] == stat_key:
        _CACHE.move_to_end(key)
        return True, entry[1]
    return False, None


def _cache_put(key: tuple[str, str], stat_key: tuple[int, ...], value: LiveSessionModel | None) -> None:
    _CACHE[key] = (stat_key, value)
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX_ENTRIES:
        _CACHE.popitem(last=False)


def _safe_identifier(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or not _SAFE_MODEL_RE.fullmatch(stripped):
        return None
    try:
        harness_usage._reject_secrets(stripped, "observed_model")
    except ValidationError:
        return None
    return stripped


def _safe_effort(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    lowered = value.strip().lower()
    return lowered if lowered in _VALID_EFFORTS else None


def _check_safe_path(path: Path) -> None:
    harness_usage._check_path(path)
    agy_usage._check_path(path)


@contextmanager
def _open_directory(root: Path, *rel_parts: str) -> Iterator[int]:
    """Open ``root`` with ``O_NOFOLLOW`` and step through ``rel_parts`` safely."""
    _check_safe_path(root)
    if not root.is_absolute():
        raise ValidationError("ledger_refused")
    for part in rel_parts:
        if not part or "/" in part or "\\" in part or part in {".", ".."} or "\x00" in part:
            raise ValidationError("ledger_refused")
    fd = os.open(str(root), _DIR_FLAGS)
    try:
        for part in rel_parts:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _iter_reverse_jsonl_objects(fd: int, file_size: int) -> list[dict[str, Any]]:
    """Return parsed JSON objects scanning backwards from EOF up to the scan cap."""
    objects: list[dict[str, Any]] = []
    if file_size <= 0:
        return objects
    pos = file_size
    scanned = 0
    carry = b""
    while pos > 0 and scanned < _MAX_TAIL_SCAN_BYTES:
        read_size = min(_TAIL_CHUNK_BYTES, pos, _MAX_TAIL_SCAN_BYTES - scanned)
        pos -= read_size
        chunk = os.pread(fd, read_size, pos)
        if not chunk:
            break
        scanned += len(chunk)
        data = chunk + carry
        lines = data.split(b"\n")
        if pos > 0:
            carry = lines[0]
            candidates = lines[1:]
        else:
            carry = b""
            candidates = lines
        for raw in reversed(candidates):
            line = raw.rstrip(b"\r").strip()
            if not line or len(line) > _MAX_LINE_BYTES:
                continue
            try:
                parsed = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError, OverflowError):
                continue
            if isinstance(parsed, dict):
                objects.append(parsed)
    return objects


def _stat_key(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _discover_codex_relative(root: Path, native: str) -> tuple[tuple[str, ...], str] | None:
    matches: list[tuple[tuple[str, ...], str]] = []
    remaining = _MAX_SCAN_ENTRIES

    def visit(fd: int, parts: tuple[str, ...], depth: int) -> None:
        nonlocal remaining
        with os.scandir(fd) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValidationError("ledger_refused")
                name = entry.name
                if depth == 3:
                    match = harness_usage._ROLLOUT.fullmatch(name)
                    if match and match[1] == native:
                        matches.append((parts, name))
                        if len(matches) > 1:
                            raise ValidationError("ambiguous_session")
                elif re.fullmatch(r"[0-9]{4}" if depth == 0 else r"[0-9]{2}", name):
                    try:
                        child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                    except OSError:
                        continue
                    try:
                        visit(child, parts + (name,), depth + 1)
                    finally:
                        os.close(child)

    with _open_directory(root) as fd:
        visit(fd, (), 0)
    return matches[0] if len(matches) == 1 else None


def _discover_claude_relative(root: Path, native: str) -> tuple[tuple[str, ...], str] | None:
    target = f"{native}.jsonl"
    matches: list[tuple[tuple[str, ...], str]] = []
    remaining = _MAX_SCAN_ENTRIES
    with _open_directory(root) as root_fd:
        with os.scandir(root_fd) as projects:
            for entry in projects:
                remaining -= 1
                if remaining < 0:
                    raise ValidationError("ledger_refused")
                name = entry.name
                if not name or name in {".", ".."}:
                    continue
                try:
                    proj_fd = os.open(name, _DIR_FLAGS, dir_fd=root_fd)
                except OSError:
                    continue
                try:
                    try:
                        info = os.stat(target, dir_fd=proj_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        matches.append(((name,), target))
                        if len(matches) > 1:
                            raise ValidationError("ambiguous_session")
                finally:
                    os.close(proj_fd)
    return matches[0] if len(matches) == 1 else None


def _probe_agy(native_id: str, *, brain_root: Path | None = None) -> LiveSessionModel | None:
    if not agy_usage._valid_conversation_id(native_id):
        return None
    try:
        root = agy_usage.default_agy_brain_root() if brain_root is None else Path(brain_root)
        cache_key = ("agy", native_id)
        with _open_directory(root, native_id, ".system_generated", "logs") as dir_fd:
            before = os.stat("transcript.jsonl", dir_fd=dir_fd, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or before.st_uid != os.getuid()):
                return None
            skey = _stat_key(before)
            hit, cached = _cache_get(cache_key, skey)
            if hit:
                return cached
            fd = os.open("transcript.jsonl", _FILE_FLAGS, dir_fd=dir_fd)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_uid != os.getuid()):
                    return None
                skey = _stat_key(info)
                result: LiveSessionModel | None = None
                for row in _iter_reverse_jsonl_objects(fd, info.st_size):
                    if row.get("type") != "PLANNER_RESPONSE" or row.get("source") != "MODEL":
                        continue
                    label = row.get("model")
                    if agy_usage.is_agy_model(label):
                        result = LiveSessionModel(model=str(label), provider="google")
                        break
                _cache_put(cache_key, skey, result)
                return result
            finally:
                os.close(fd)
    except (OSError, ValidationError, ValueError, TypeError, OverflowError):
        return None


def _probe_codex(native_id: str, *, sessions_root: Path | None = None) -> LiveSessionModel | None:
    if not harness_usage.valid_native("codex", native_id):
        return None
    try:
        root = harness_usage.default_sessions_root() if sessions_root is None else Path(sessions_root)
        discovered = _discover_codex_relative(root, native_id)
        if discovered is None:
            return None
        rel_dirs, filename = discovered
        cache_key = ("codex", native_id)
        with _open_directory(root, *rel_dirs) as dir_fd:
            before = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                return None
            skey = _stat_key(before)
            hit, cached = _cache_get(cache_key, skey)
            if hit:
                return cached
            fd = os.open(filename, _FILE_FLAGS, dir_fd=dir_fd)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return None
                skey = _stat_key(info)
                model: str | None = None
                effort: str | None = None
                provider: str | None = None

                # Read head for first session_meta (provider).
                head = os.pread(fd, min(_MAX_HEAD_SCAN_BYTES, info.st_size), 0)
                for raw in head.split(b"\n"):
                    line = raw.rstrip(b"\r").strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        continue
                    if isinstance(entry, dict) and entry.get("type") == "session_meta":
                        payload = entry.get("payload")
                        if isinstance(payload, dict):
                            provider = _safe_identifier(payload.get("model_provider"))
                        break

                # Scan tail for latest turn_context (model + effort).
                for entry in _iter_reverse_jsonl_objects(fd, info.st_size):
                    if entry.get("type") != "turn_context":
                        continue
                    payload = entry.get("payload")
                    if not isinstance(payload, dict):
                        continue
                    cand_model = _safe_identifier(payload.get("model"))
                    cand_effort = (
                        _safe_effort(payload.get("effort"))
                        or _safe_effort(payload.get("reasoning_effort"))
                    )
                    if cand_model is not None or cand_effort is not None:
                        model = cand_model
                        effort = cand_effort
                        break

                result = (
                    LiveSessionModel(model=model, provider=provider, effort=effort)
                    if (model is not None or effort is not None)
                    else None
                )
                _cache_put(cache_key, skey, result)
                return result
            finally:
                os.close(fd)
    except (OSError, ValidationError, ValueError, TypeError, OverflowError):
        return None


def _probe_claude(native_id: str, *, sessions_root: Path | None = None) -> LiveSessionModel | None:
    if not harness_usage.valid_native("claude", native_id):
        return None
    try:
        root = (
            harness_usage.default_claude_sessions_root()
            if sessions_root is None
            else Path(sessions_root)
        )
        discovered = _discover_claude_relative(root, native_id)
        if discovered is None:
            return None
        rel_dirs, filename = discovered
        cache_key = ("claude", native_id)
        with _open_directory(root, *rel_dirs) as dir_fd:
            before = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or before.st_uid != os.getuid()):
                return None
            skey = _stat_key(before)
            hit, cached = _cache_get(cache_key, skey)
            if hit:
                return cached
            fd = os.open(filename, _FILE_FLAGS, dir_fd=dir_fd)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_uid != os.getuid()):
                    return None
                skey = _stat_key(info)
                result: LiveSessionModel | None = None
                for row in _iter_reverse_jsonl_objects(fd, info.st_size):
                    if row.get("type") != "assistant":
                        continue
                    if row.get("sessionId") != native_id:
                        continue
                    message = row.get("message")
                    if not isinstance(message, dict):
                        continue
                    label = message.get("model")
                    if harness_usage._claude_model(label):
                        result = LiveSessionModel(model=str(label), provider="anthropic")
                        break
                _cache_put(cache_key, skey, result)
                return result
            finally:
                os.close(fd)
    except (OSError, ValidationError, ValueError, TypeError, OverflowError):
        return None


def _probe_opencode(native_id: str, *, db_path: Path | None = None) -> LiveSessionModel | None:
    if not harness_usage.valid_native("opencode", native_id):
        return None
    try:
        db = (
            opencode_usage._default_root() / "opencode.db"
            if db_path is None
            else Path(db_path)
        )
        _check_safe_path(db)
        if not db.is_absolute():
            return None
        cache_key = ("opencode", native_id)
        with _open_directory(db.parent) as dir_fd:
            db_info = os.stat(db.name, dir_fd=dir_fd, follow_symlinks=False)
            if (not stat.S_ISREG(db_info.st_mode) or db_info.st_nlink != 1
                    or db_info.st_uid != os.getuid()
                    or db_info.st_size > opencode_usage.MAX_DB_FILE_BYTES):
                return None
            wal_stat: tuple[int, ...] = ()
            try:
                wal_info = os.stat(db.name + "-wal", dir_fd=dir_fd, follow_symlinks=False)
                if stat.S_ISREG(wal_info.st_mode):
                    wal_stat = _stat_key(wal_info)
            except FileNotFoundError:
                pass
            skey = _stat_key(db_info) + wal_stat
            hit, cached = _cache_get(cache_key, skey)
            if hit:
                return cached

        uri = db.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            model: str | None = None
            provider: str | None = None
            if "session_message" in tables:
                row = conn.execute(
                    "SELECT json_extract(data,'$.model.id'), json_extract(data,'$.model.providerID')"
                    " FROM session_message"
                    " WHERE session_id COLLATE BINARY=? AND type='assistant'"
                    " ORDER BY time_created DESC, id DESC LIMIT 1",
                    (native_id,),
                ).fetchone()
                if row is not None:
                    model = _safe_identifier(row[0])
                    provider = _safe_identifier(row[1])
            if model is None and "message" in tables:
                row = conn.execute(
                    "SELECT json_extract(data,'$.modelID'), json_extract(data,'$.providerID')"
                    " FROM message"
                    " WHERE session_id COLLATE BINARY=? AND json_extract(data,'$.role')='assistant'"
                    " ORDER BY time_created DESC, id DESC LIMIT 1",
                    (native_id,),
                ).fetchone()
                if row is not None:
                    model = _safe_identifier(row[0])
                    provider = _safe_identifier(row[1])
            result = (
                LiveSessionModel(model=model, provider=provider)
                if model is not None
                else None
            )
            _cache_put(cache_key, skey, result)
            return result
        finally:
            conn.close()
    except (OSError, sqlite3.Error, ValidationError, ValueError, TypeError, OverflowError):
        return None


def probe_live_session_model(
    harness: str,
    native_id: str,
    *,
    agy_brain_root: Path | None = None,
    codex_sessions_root: Path | None = None,
    claude_sessions_root: Path | None = None,
    opencode_db_path: Path | None = None,
) -> LiveSessionModel | None:
    """Read-only probe for the latest model/provider/effort in a live native session."""
    if not isinstance(harness, str) or not isinstance(native_id, str) or not native_id:
        return None
    if harness == "agy":
        return _probe_agy(native_id, brain_root=agy_brain_root)
    if harness == "codex":
        return _probe_codex(native_id, sessions_root=codex_sessions_root)
    if harness == "claude":
        return _probe_claude(native_id, sessions_root=claude_sessions_root)
    if harness == "opencode":
        return _probe_opencode(native_id, db_path=opencode_db_path)
    return None


def _extract_native_id(agent_session_json: object, kind: str) -> str | None:
    if not isinstance(agent_session_json, str) or not agent_session_json.strip():
        return None
    try:
        parsed = json.loads(agent_session_json)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    agent = parsed.get("agent")
    if isinstance(agent, str) and agent and agent != kind:
        return None
    value = parsed.get("value")
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def probe_project_members(
    project_root: Path,
    observed_members: Sequence[Mapping[str, Any]],
    *,
    database_path: Path | None = None,
    agy_brain_root: Path | None = None,
    codex_sessions_root: Path | None = None,
    claude_sessions_root: Path | None = None,
    opencode_db_path: Path | None = None,
) -> dict[str, dict[str, str]]:
    """Enrich observed non-terminal members with live native session model metadata."""
    by_name: dict[str, Mapping[str, Any]] = {}
    for entry in observed_members:
        if isinstance(entry, Mapping) and isinstance(entry.get("name"), str):
            by_name[entry["name"]] = entry
    if not by_name:
        return {}

    db = (
        Path(project_root).resolve() / ".teamcraft" / DATABASE_FILENAME
        if database_path is None
        else Path(database_path).resolve()
    )
    if not db.is_file():
        return {}

    rows: list[tuple[Any, ...]] = []
    try:
        uri = db.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            placeholders = ",".join("?" for _ in by_name)
            rows = conn.execute(
                "SELECT name, kind, phase, pane_id, terminal_id, agent_session_json"
                f" FROM members WHERE name IN ({placeholders})",
                tuple(by_name.keys()),
            ).fetchall()
        finally:
            conn.close()
    except (OSError, sqlite3.Error, ValueError):
        return {}

    enriched: dict[str, dict[str, str]] = {}
    for name, kind, phase, pane_id, terminal_id, agent_session_json in rows:
        if phase in _TERMINAL_MEMBER_PHASES:
            continue
        obs = by_name.get(name)
        if not obs:
            continue
        if pane_id and obs.get("pane_id") != pane_id:
            continue
        if terminal_id and obs.get("terminal_id") != terminal_id:
            continue
        native_id = _extract_native_id(agent_session_json, str(kind or ""))
        if not native_id:
            continue
        probed = probe_live_session_model(
            str(kind or ""),
            native_id,
            agy_brain_root=agy_brain_root,
            codex_sessions_root=codex_sessions_root,
            claude_sessions_root=claude_sessions_root,
            opencode_db_path=opencode_db_path,
        )
        if probed is not None:
            fields = probed.to_observation_fields()
            if fields:
                enriched[str(name)] = fields
    return enriched


__all__ = [
    "LiveSessionModel",
    "clear_probe_cache",
    "probe_live_session_model",
    "probe_project_members",
]
