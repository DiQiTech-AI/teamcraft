"""Bounded OpenCode ledger projection. The sandbox entry uses only stdlib."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .harness_usage import RolloutUsage

_ATTESTED_PAIR = ("deepseek", "deepseek-flash")
_MIB = 1 << 20
# OpenCode 1.18 stores compacted-session summaries (with diffs[].patch) inside
# message data, and its stores grow past the original 512 MiB guard. Every
# bound below stays explicit and finite, but is wide enough for normal large
# sessions: a single message up to 16 MiB, a session up to 32 MiB, and a main
# database file up to 4 GiB. WAL/SHM bounds remain tight.
MAX_MESSAGE_DATA_BYTES = 16 * _MIB
MAX_SESSION_DATA_BYTES = 32 * _MIB
MAX_DB_FILE_BYTES = 4 * 1024 * _MIB
MAX_WAL_FILE_BYTES = 64 * _MIB
MAX_SHM_FILE_BYTES = 4 * _MIB
_MAX = (1 << 63) - 1
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_PROFILE = """(version 1)
(deny default)
(allow process-exec (literal (param "PY")) (literal (param "APP")))
(allow sysctl-read)
(allow file-read-metadata (subpath "/opt") (literal (param "JOURNAL"))
    {prefix_parents}
    (literal (param "DIR0"))
    (literal (param "DIR1"))
    (literal (param "DIR2"))
    (literal (param "DIR3"))
    (literal (param "DIR4"))
    (literal (param "DIR5"))
    (literal (param "DIR6"))
    (literal (param "DIR7"))
    (literal (param "DIR8"))
    (literal (param "DIR9"))
    (literal (param "DIR10"))
    (literal (param "DIR11"))
    (literal (param "DIR12"))
    (literal (param "DIR13"))
    (literal (param "DIR14"))
    (literal (param "DIR15")))
(allow file-read* file-map-executable
 (subpath "/usr/lib") (subpath "/System/Library")
 (subpath (param "PREFIX")) (subpath "/opt/homebrew/Cellar/sqlite"))
(allow file-read* (literal "/") (literal (param "SCRIPT")))
(allow file-read* file-lock (literal (param "DB")) (literal (param "WAL"))
 (literal (param "SHM")))
"""


def _command(db):
    prefix = Path(sys.base_prefix).resolve()
    script = Path(__file__).resolve()
    params = dict(PY=str(Path(sys.executable).resolve()), PREFIX=str(prefix),
                  APP=str(prefix / "Resources/Python.app/Contents/MacOS/Python"),
                  SCRIPT=str(script), DB=str(db), WAL=str(db)+"-wal", SHM=str(db)+"-shm")
    params["JOURNAL"] = str(db)+"-journal"
    _require(len(db.parents) <= 16, "ledger_refused")
    for n in range(16):
        params[f"DIR{n}"] = str(db.parents[n]) if n < len(db.parents) else "/"
    # The macOS framework launcher calls realpath on bin/ before exec.
    # Only grant metadata on exact ancestors. Keep paths out of profile text.
    parents = []
    for n, parent in enumerate(prefix.parents):
        key = f"PREFIX_PARENT{n}"
        params[key] = str(parent)
        parents.append(f'(literal (param "{key}"))')
    profile = _PROFILE.format(prefix_parents=" ".join(parents))
    args = ["/usr/bin/sandbox-exec"]
    for key, value in params.items():
        args.extend(["-D", key+"="+value])
    return [*args, "-p", profile, params["PY"], "-I", "-B", "-S", str(script)]


class _Failure(Exception):
    pass


def _require(ok, reason="ledger_invalid"):
    if not ok:
        raise _Failure(reason)


def _snapshot(db, *, helper=False):
    """Pin parent traversal. SQLite reopens by name under the OS sandbox."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    uid = os.getuid()
    refused = "ledger_refused"
    fd = None
    try:
        # The sandbox cannot enumerate directories. Recheck metadata by
        # lstat there, and use pinned descriptors in the parent.
        for directory in reversed(db.parents):
            if helper:
                info = directory.lstat()
            else:
                child = os.open(directory.name or "/", flags, dir_fd=fd)
                if fd is not None:
                    os.close(fd)
                fd = child
                info = os.fstat(fd)
            _require(stat.S_ISDIR(info.st_mode) and info.st_uid in (uid, 0)
                     and not info.st_mode & 0o022, refused)
        _require(info.st_uid == uid, refused)

        def inspect(suffix):
            return os.stat((str(db) if helper else db.name) + suffix,
                           dir_fd=fd, follow_symlinks=False)

        try:
            inspect("-journal")
        except FileNotFoundError:
            pass
        else:
            raise _Failure(refused)
        result = []
        for suffix, limit in (("", MAX_DB_FILE_BYTES), ("-wal", MAX_WAL_FILE_BYTES),
                              ("-shm", MAX_SHM_FILE_BYTES)):
            try:
                info = inspect(suffix)
            except FileNotFoundError:
                raise _Failure("reader_unavailable" if suffix else "ledger_missing") from None
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                     and info.st_uid == uid and not info.st_mode & 0o022, refused)
            _require(info.st_size <= limit)
            if suffix:
                _require(info.st_size >= (32 if suffix == "-wal" else 32768),
                         "reader_unavailable")
            identity = [info.st_dev, info.st_ino]
            if suffix != "-shm":
                identity.extend((info.st_size, info.st_mtime_ns))
            result.append(identity)
        return result
    except FileNotFoundError:
        raise _Failure("ledger_missing") from None
    except OSError:
        raise _Failure(refused) from None
    finally:
        if fd is not None:
            os.close(fd)


_SESSION = ("id project_id directory workspace_id parent_id revert time_compacting "
            "time_created time_updated tokens_input tokens_output tokens_reasoning "
            "tokens_cache_read tokens_cache_write").split()
_SESSION_V2 = ("id project_id directory workspace_id parent_id fork_session_id "
               "fork_boundary revert time_compacting time_archived time_suspended "
               "time_created time_updated tokens_input tokens_output tokens_reasoning "
               "tokens_cache_read tokens_cache_write model").split()
_COLUMNS = {
    "session": _SESSION,
    "session_v2": _SESSION_V2,
    "project": ("id", "worktree"),
    "message": ("id", "session_id", "time_created", "time_updated", "data"),
    "session_message": ("id", "session_id", "type", "seq", "time_created",
                        "time_updated", "data"),
    "json_each": ("key",),
}
_INDEX = "message_session_time_created_id_idx"
_INDEX_V2 = "session_message_session_time_created_id_idx"
_SEQ_INDEX_V2 = "session_message_session_seq_idx"
_PARENT_INDEX_V2 = "session_v2_parent_idx"
# OpenCode 1.18 renamed the v2 parent index. Both names are eligible, but each
# must pass the index_xinfo leading-key check before it may be used in SQL.
_PARENT_INDEX_V2_NAMES = (_PARENT_INDEX_V2, "session_v2_parent_time_updated_idx")
_TYPES_V2 = frozenset(("assistant", "user", "idle", "synthetic", "system",
                       "compaction", "model-switched", "agent-switched"))
# OpenCode 1.18 stores an opaque summary object (diffs[].patch) on the
# compacted user message. Only the JSON type is validated here; the opaque
# content is never projected, logged or echoed.
_SUMMARY_TYPES_V1 = frozenset((None, "false", "true", "object"))


def _authorize(action, first, second, schema, source):
    allowed = (
        action == sqlite3.SQLITE_SELECT
        or (action == sqlite3.SQLITE_TRANSACTION and first in ("BEGIN", "ROLLBACK"))
        or (action == sqlite3.SQLITE_READ and schema == "main"
            and second in _COLUMNS.get(first, ()))
        or (action == sqlite3.SQLITE_FUNCTION and second in
            ("length", "typeof", "count", "json_valid", "json_type", "json_extract"))
    )
    return sqlite3.SQLITE_OK if allowed and source is None else sqlite3.SQLITE_DENY


def _schema(conn):
    tables = {name: kind for schema, name, kind, *_ in conn.execute("PRAGMA table_list")
              if schema == "main"}
    _require("json_each" not in tables)
    _require(tables.get("project") == "table")
    for name in ("project",):
        columns = {row[1] for row in conn.execute(f"PRAGMA main.table_info({name})")}
        _require(columns.issuperset(_COLUMNS[name]))
    has_v1 = tables.get("session") == "table" and tables.get("message") == "table"
    has_v2 = tables.get("session_v2") == "table" and tables.get("session_message") == "table"
    _require(has_v1 or has_v2)
    checks = []
    parent_index_v2 = None
    if has_v1:
        for name in ("session", "message"):
            _require(tables.get(name) == "table")
            columns = {row[1] for row in conn.execute(f"PRAGMA main.table_info({name})")}
            _require(columns.issuperset(_COLUMNS[name]))
        checks.extend((
            ("message", _INDEX, ["session_id", "time_created", "id"]),
            ("session", "session_parent_idx", ["parent_id"]),
        ))
    if has_v2:
        for name in ("session_v2", "session_message"):
            _require(tables.get(name) == "table")
            columns = {row[1] for row in conn.execute(f"PRAGMA main.table_info({name})")}
            _require(columns.issuperset(_COLUMNS[name]))
        # Only the allowlisted names are candidates, and a candidate is accepted
        # only when its verified index_xinfo leading key column is parent_id in
        # BINARY collation. The resolved name is the sole INDEXED BY argument.
        present = {row[1] for row in conn.execute("PRAGMA main.index_list(session_v2)")
                   if not row[4]}
        for name in _PARENT_INDEX_V2_NAMES:
            if name in present and [(r[2], r[4])
                                    for r in conn.execute(f"PRAGMA main.index_xinfo({name})")
                                    if r[5]][:1] == [("parent_id", "BINARY")]:
                parent_index_v2 = name
                break
        _require(parent_index_v2 is not None)
        checks.extend((
            ("session_message", _INDEX_V2, ["session_id", "time_created", "id"]),
            ("session_message", _SEQ_INDEX_V2, ["session_id", "seq"]),
        ))
    for table, index, keys in checks:
        _require(any(r[1] == index and not r[4]
                     for r in conn.execute(f"PRAGMA main.index_list({table})")))
        _require([(r[2], r[4]) for r in conn.execute(f"PRAGMA main.index_xinfo({index})")
                  if r[5]][:len(keys)] == [(k, "BINARY") for k in keys])
    _require(conn.execute("PRAGMA journal_mode").fetchone() == ("wal",), "reader_unavailable")
    _require(conn.execute("PRAGMA query_only").fetchone() == (1,), "reader_unavailable")
    _require(conn.execute("PRAGMA trusted_schema").fetchone() == (0,), "reader_unavailable")
    return {"v1": has_v1, "v2": has_v2, "parent_index_v2": parent_index_v2}


def _number(x):
    return type(x) is int and 0 <= x <= _MAX


def _label(x):
    return isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}", x)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def _interval(first, last, start, end):
    _require(_number(first) and _number(last))
    _require(start <= first <= last <= end, "ambiguous_session")


# Only constants enter SQL. No raw data, error details or parts cross the cursor.
_FIELDS = ("role", "time.created", "time.completed", "finish", "providerID", "modelID",
           "tokens.input", "tokens.output", "tokens.reasoning", "tokens.cache.read",
           "tokens.cache.write", "tokens.total")
_PROJECTION = ", ".join(
    f"json_type(data,'$.{key}'), json_extract(data,'$.{key}')" for key in _FIELDS)
_UNIQUE = " AND ".join(
    f"(SELECT count(key)=count(DISTINCT key) FROM json_each(data,'{path}'))"
    for path in ("$", "$.time", "$.tokens", "$.tokens.cache"))
_FROM = (f" FROM message INDEXED BY {_INDEX} WHERE session_id COLLATE BINARY=?"
         " ORDER BY time_created,id LIMIT 4097")
_FIELDS_V2 = ("time.created", "time.completed", "finish", "error",
              "model.id", "model.providerID",
              "tokens.input", "tokens.output", "tokens.reasoning",
              "tokens.cache.read", "tokens.cache.write")
_PROJECTION_V2 = ", ".join(
    f"json_type(data,'$.{key}'), json_extract(data,'$.{key}')" for key in _FIELDS_V2)
_UNIQUE_V2 = " AND ".join(
    f"(SELECT count(key)=count(DISTINCT key) FROM json_each(data,'{path}'))"
    for path in ("$", "$.time", "$.tokens", "$.tokens.cache", "$.model"))
_FROM_V2 = (f" FROM session_message INDEXED BY {_INDEX_V2} WHERE session_id COLLATE BINARY=?"
            " ORDER BY time_created,id LIMIT 4097")


def _project_v1(conn, native, root, start, end):
    rows = conn.execute(
        "SELECT " + ",".join("s."+key for key in _SESSION) +
        ",p.worktree FROM session s JOIN project p ON p.id COLLATE BINARY=s.project_id "
        "WHERE s.id COLLATE BINARY=? LIMIT 2", (native,)).fetchall()
    _require(rows, "ledger_missing")
    _require(len(rows) == 1, "ambiguous_session")
    sid, project, directory, workspace, parent, revert, compact, created, updated, *rest = rows[0]
    worktree = rest.pop()
    _require(sid == native and isinstance(project, str) and project and directory == root
             and worktree == ("/" if project == "global" else root)
             and all(x is None for x in (workspace, parent, revert, compact)),
             "ambiguous_session")
    _interval(created, updated, start, end)
    _require(all(map(_number, rest)))
    _require(conn.execute("SELECT parent_id FROM session INDEXED BY session_parent_idx "
                          "WHERE parent_id COLLATE BINARY=? LIMIT 1", (native,)).fetchone()
             is None, "ambiguous_session")
    digest = hashlib.sha256(b"[" + _canonical(["opencode", 1, native, rows[0]]))
    ids = set()
    size = 0
    for mid, first, last, length in conn.execute(
            "SELECT id,time_created,time_updated,length(CAST(data AS BLOB))"+_FROM, (native,)):
        _require(isinstance(mid, str) and 0 < len(mid) <= 256 and mid not in ids)
        ids.add(mid)
        _interval(first, last, created, end)
        _require(_number(length) and length <= MAX_MESSAGE_DATA_BYTES)
        size += length
        _require(size <= MAX_SESSION_DATA_BYTES and len(ids) <= 4096)
    sums = [0]*5
    labels = [set(), set()]
    count = completed = 0
    sql = ("SELECT id,time_created,time_updated,typeof(data),json_valid(data),"
           f"{_UNIQUE},json_type(data,'$.error'),json_type(data,'$.summary'),"
           f"{_PROJECTION}" + _FROM)
    for mid, first, last, storage, valid, unique, error, summary, *cells in conn.execute(sql, (native,)):
        _require(storage == "text" and valid and unique and mid in ids)
        ids.remove(mid)
        types, values = cells[::2], cells[1::2]
        role, began, done, finish, provider, model, *tokens = values
        _require(role in ("assistant", "user") and types[0] == "text")
        _require(summary in _SUMMARY_TYPES_V1)
        if began is not None:
            _require(types[1] == "integer")
            _interval(began, began, created, end)
        fact = [mid, first, last, role, began]
        if role == "assistant":
            _require(types[1:4] == ["integer", "integer", "text"] and finish.strip()
                     and error in (None, "null"))
            _interval(began, done, created, end)
            for seen, label in zip(labels, (provider, model)):
                _require(label is None or _label(label))
                seen.add(label)
                _require(len(seen - {None}) <= 1, "ambiguous_session")
            _require(types[6:] == ["integer"]*6 and all(map(_number, tokens)))
            _require(tokens[4] == 0 and 0 < tokens[5] == sum(tokens[:5]))
            sums = [x+y for x, y in zip(sums, tokens)]
            _require(sum(sums) <= _MAX)
            count += 1
            completed = max(completed, done)
            fact.extend([done, finish, error, summary, provider, model, tokens])
        digest.update(b"," + _canonical(fact))
    _require(not ids and count and sums == rest)
    digest.update(b"]")
    provider, model = [None if None in seen else next(iter(seen)) for seen in labels]
    return dict(native=native, sums=sums, total=sum(sums), provider=provider, model=model,
                count=count, completed=completed, size=size, digest=digest.hexdigest(),
                attestable=False)


def _project_v2(conn, native, root, start, end, rows, parent_index):
    _require(len(rows) == 1, "ambiguous_session")
    # The identifier is interpolated into SQL, so re-check the allowlist that
    # _schema resolved against verified PRAGMA metadata.
    _require(parent_index in _PARENT_INDEX_V2_NAMES)
    (sid, project, directory, workspace, parent, fork, boundary, revert, compact,
     archived, suspended, created, updated, t_in, t_out, t_r, t_cr, t_cw,
     session_model, worktree) = rows[0]
    _require(sid == native and isinstance(project, str) and project and directory == root
             and worktree == ("/" if project == "global" else root)
             and all(x is None for x in (workspace, parent, fork, boundary, revert,
                                         compact, archived, suspended)),
             "ambiguous_session")
    _interval(created, updated, start, end)
    session_tokens = [t_in, t_out, t_r, t_cr, t_cw]
    _require(all(map(_number, session_tokens)))
    _require(conn.execute(f"SELECT parent_id FROM session_v2 INDEXED BY {parent_index} "
                          "WHERE parent_id COLLATE BINARY=? LIMIT 1", (native,)).fetchone()
             is None, "ambiguous_session")
    session_row = (sid, project, directory, workspace, parent, fork, boundary, revert,
                   compact, archived, suspended, created, updated, t_in, t_out, t_r,
                   t_cr, t_cw, session_model)
    digest = hashlib.sha256(b"[" + _canonical(["opencode", 2, native, session_row]))
    ids = set()
    size = 0
    for mid, kind, seq, first, last, length in conn.execute(
            "SELECT id,type,seq,time_created,time_updated,length(CAST(data AS BLOB))"
            + _FROM_V2, (native,)):
        _require(isinstance(mid, str) and 0 < len(mid) <= 256 and mid not in ids)
        ids.add(mid)
        _require(_number(seq))
        _require(isinstance(kind, str) and kind in _TYPES_V2, "ambiguous_session")
        _interval(first, last, created, end)
        _require(_number(length) and length <= MAX_MESSAGE_DATA_BYTES)
        size += length
        _require(size <= MAX_SESSION_DATA_BYTES and len(ids) <= 4096)
    sums = [0]*5
    labels = [set(), set()]
    count = completed = 0
    attestable = True
    sql = ("SELECT id,type,seq,time_created,time_updated,typeof(data),json_valid(data),"
           f"{_UNIQUE_V2},json_type(data,'$.retry'),{_PROJECTION_V2}" + _FROM_V2)
    for mid, kind, seq, first, last, storage, valid, unique, retry_type, *cells in conn.execute(
            sql, (native,)):
        _require(storage == "text" and valid and unique and mid in ids)
        ids.remove(mid)
        _require(_number(seq))
        _require(isinstance(kind, str) and kind in _TYPES_V2, "ambiguous_session")
        _interval(first, last, created, end)
        types, values = cells[::2], cells[1::2]
        if kind != "assistant":
            digest.update(b"," + _canonical([mid, seq, kind, first, last]))
            continue
        began, done = values[0], values[1]
        finish = values[2]
        error_type = types[3]
        model_id, provider = values[4], values[5]
        tokens = values[6:11]
        _require(types[0] == "integer" and types[1] == "integer"
                 and types[2] == "text" and isinstance(finish, str) and finish.strip()
                 and finish.strip().lower() != "error"
                 and error_type in (None, "null")
                 and retry_type in (None, "null"), "ledger_invalid")
        _interval(began, done, created, end)
        _require(types[4] == "text" and types[5] == "text"
                 and isinstance(model_id, str) and _label(model_id)
                 and isinstance(provider, str) and _label(provider), "ledger_invalid")
        for seen, label in zip(labels, (provider, model_id)):
            seen.add(label)
            _require(len(seen) <= 1, "ambiguous_session")
        _require(types[6:11] == ["integer"]*5 and all(map(_number, tokens)),
                 "ledger_invalid")
        _require(tokens[4] == 0 and sum(tokens) > 0, "ledger_invalid")
        sums = [x+y for x, y in zip(sums, tokens)]
        _require(sum(sums) <= _MAX)
        count += 1
        if (provider, model_id) != _ATTESTED_PAIR or finish != "stop" or done < completed:
            attestable = False
        completed = max(completed, done)
        digest.update(b"," + _canonical([
            mid, seq, "assistant", first, last, done, finish,
            error_type not in (None, "null"), model_id, provider, tokens]))
    _require(not ids and count)
    _require(all(t >= s for t, s in zip(session_tokens, sums)), "ambiguous_session")
    provider = next(iter(labels[0]))
    model = next(iter(labels[1]))
    # Preserve json.loads' last-key-wins semantics for usage attribution.
    # Duplicate keys or non-JSON constants disqualify only the proof.
    def model_object(pairs):
        nonlocal attestable
        obj = dict(pairs)
        if len(obj) != len(pairs):
            attestable = False
        return obj

    def invalid_constant(value):
        nonlocal attestable
        attestable = False
        return float(value)

    if session_model is not None:
        try:
            declared = (json.loads(session_model, object_pairs_hook=model_object,
                                   parse_constant=invalid_constant)
                        if isinstance(session_model, str) else None)
        except (ValueError, TypeError):
            declared = None
        if (isinstance(declared, dict) and isinstance(declared.get("id"), str)
                and isinstance(declared.get("providerID"), str)):
            _require(declared["id"] == model and declared["providerID"] == provider,
                     "ambiguous_session")
        else:
            attestable = False
    digest.update(b"]")
    return dict(native=native, sums=sums, total=sum(sums), provider=provider, model=model,
                count=count, completed=completed, size=size, digest=digest.hexdigest(),
                attestable=attestable)


def _project(conn, native, root, start, end, schema):
    if schema["v2"]:
        rows = conn.execute(
            "SELECT " + ",".join("s."+key for key in _SESSION_V2) +
            ",p.worktree FROM session_v2 s LEFT JOIN project p "
            "ON p.id COLLATE BINARY=s.project_id "
            "WHERE s.id COLLATE BINARY=? LIMIT 2", (native,)).fetchall()
        if rows:
            return _project_v2(conn, native, root, start, end, rows,
                               schema["parent_index_v2"])
    if schema["v1"]:
        return _project_v1(conn, native, root, start, end)
    raise _Failure("ledger_missing")


def _connect(uri):
    options = dict(uri=True, timeout=0.05, isolation_level=None)
    if hasattr(sqlite3.Connection, "setlimit"):
        conn = sqlite3.connect(uri, **options)
        # The length limit must stay above the largest projected message data
        # so real OpenCode 1.18 messages remain readable, while still bounded.
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_SESSION_DATA_BYTES)
        conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        return conn

    # Python 3.10 lacks setlimit. In this single-connection helper, use
    # SQLite's open hook to get the handle without relying on CPython layout.
    import _sqlite3
    import ctypes

    lib = ctypes.CDLL(_sqlite3.__file__)
    limit = lib.sqlite3_limit
    limit.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    applied = False

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    def configure(handle, error, api):
        nonlocal applied
        for category, value in ((0, MAX_SESSION_DATA_BYTES), (7, 0)):  # LENGTH, ATTACHED
            limit(handle, category, value)
            if limit(handle, category, -1) != value:
                return sqlite3.SQLITE_DENY
        applied = True
        return sqlite3.SQLITE_OK

    _require(lib.sqlite3_auto_extension(configure) == 0, "reader_unavailable")
    try:
        conn = sqlite3.connect(uri, **options)
    finally:
        lib.sqlite3_cancel_auto_extension(configure)
    if not applied:
        conn.close()
        raise _Failure("reader_unavailable")
    return conn


def _query(db, native, root, start, end):
    deadline = time.monotonic() + 0.75
    conn = _connect(db.as_uri()+"?mode=ro&cache=private")
    try:
        conn.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
        for pragma in ("query_only=ON", "trusted_schema=OFF", "temp_store=MEMORY",
                       "mmap_size=0", "cache_size=-2048"):
            conn.execute("PRAGMA "+pragma)
        conn.execute("BEGIN")
        schema = _schema(conn)
        conn.set_authorizer(_authorize)
        result = _project(conn, native, root, start, end, schema)
        _require(time.monotonic() < deadline, "ledger_changed")
        return result
    finally:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        finally:
            conn.close()


def _verify_sandbox(db):
    # A direct invocation of this file must not become an unsandboxed reader.
    import ctypes

    _require(sys.platform == "darwin" and sys.flags.isolated and sys.flags.no_site,
             "reader_unavailable")
    check = ctypes.CDLL(None).sandbox_check
    check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    for suffix in ("", "-wal", "-shm", "-journal"):
        path = ctypes.c_char_p(os.fsencode(str(db)+suffix))
        for op in (b"file-write-data", b"file-write-create", b"file-write-unlink"):
            # SANDBOX_FILTER_PATH. Error (-1) cannot establish denial.
            _require(check(os.getpid(), op, 1, path) == 1, "reader_unavailable")


def _helper():
    db, snapshot, *params = json.loads(sys.stdin.buffer.read(16385))
    db = Path(db)
    _verify_sandbox(db)
    _require(_snapshot(db, helper=True) == snapshot, "ledger_changed")
    try:
        return _query(db, *params)
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 255
        # Python 3.10 exposes neither sqlite_errorcode nor result constants.
        if code in (5, 6, 9) or (not code and str(exc) in (  # BUSY, LOCKED, INTERRUPT
                "database is locked", "database table is locked", "interrupted")):
            raise _Failure("ledger_changed") from None
        if code in (11, 26, 18) or str(exc) == "malformed JSON" or (
                not code and str(exc) in (  # CORRUPT, NOTADB, TOOBIG
                "database disk image is malformed", "file is not a database",
                "string or blob too big")):
            raise _Failure("ledger_invalid") from None
        raise _Failure("reader_unavailable") from None
    finally:
        _require(_snapshot(db, helper=True) == snapshot, "ledger_changed")


if __name__ == "__main__":
    try:
        output = _helper()
    except _Failure as exc:
        output = str(exc)
    except Exception:
        output = "reader_unavailable"
    sys.stdout.buffer.write(_canonical(output))


def _run(db, snapshot, params, deadline):
    import selectors
    import subprocess

    request = _canonical([str(db), snapshot, *params])
    _require(len(request) <= 8192)
    with subprocess.Popen(_command(db), shell=False, close_fds=True, env={},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, cwd="/") as process:
        try:
            process.stdin.write(request)
            process.stdin.close()
            data = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    _require(selector.select(max(0, deadline-time.monotonic())), "ledger_changed")
                    chunk = os.read(process.stdout.fileno(), 16385-len(data))
                    if not chunk:
                        break
                    data.extend(chunk)
                    _require(len(data) <= 16384)
            _require(process.wait(timeout=max(0, deadline-time.monotonic())) == 0 and data,
                     "reader_unavailable")
            return json.loads(data)
        except subprocess.TimeoutExpired:
            raise _Failure("ledger_changed") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _millis(value, *, upper=False):
    extra = 0
    if isinstance(value, str):
        if upper:
            match = re.fullmatch(r".+T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.](\d+))?(?:Z|[+-]\d\d:\d\d)", value)
            _require(match, "ambiguous_session")
            extra = 10**max(0, 3-len(match[1] or ""))-1
        value = datetime.fromisoformat(value)
    _require(isinstance(value, datetime) and value.utcoffset() is not None, "ambiguous_session")
    delta = value - _EPOCH
    return delta // timedelta(milliseconds=1) + extra


def _project_result(db, native, start, end, selection, result):
    from . import harness_usage as h

    if isinstance(result, str):
        _require(result in ("ledger_invalid", "ledger_refused", "ledger_missing",
                            "ledger_changed", "ambiguous_session", "reader_unavailable"))
        raise _Failure(result)
    _require(isinstance(result, dict) and set(result) == {
        "native", "sums", "total", "provider", "model", "count", "completed", "size", "digest",
        "attestable"} and type(result["attestable"]) is bool)
    sums = result["sums"]
    _require(result["native"] == native and isinstance(sums, list) and len(sums) == 5
             and all(map(_number, sums)) and sums[4] == 0 and _number(result["total"])
             and sum(sums) == result["total"] and _number(result["count"])
             and 1 <= result["count"] <= min(4096, result["total"])
             and _number(result["size"]) and 0 < result["size"] <= MAX_SESSION_DATA_BYTES
             and re.fullmatch("[a-f0-9]{64}", result["digest"]))
    _interval(result["completed"], result["completed"], start, end)
    for field in ("provider", "model"):
        label = result[field]
        _require(label is None or _label(label))
        h._reject_secrets(label)
        if selection and selection.get(field) is not None:
            _require(label == selection[field], "ambiguous_session")
    recorded_at = (_EPOCH + timedelta(milliseconds=result["completed"])).isoformat()
    attested = result["attestable"] and (result["provider"], result["model"]) == _ATTESTED_PAIR
    i, o, r, c, w = sums
    return h.RolloutUsage(
        path=str(db), available=True, reason=None, session_id=native, forked_from_id=None,
        model=result["model"], provider=result["provider"], input_tokens=i+c+w,
        output_tokens=o+r, total_tokens=sum(sums), cached_input_tokens=c,
        cache_write_input_tokens=w, reasoning_output_tokens=r, response_count=result["count"],
        ledger_digest=result["digest"], bytes_consumed=result["size"],
        recorded_at=recorded_at, attested_model=result["model"] if attested else None,
        attested_response_at=recorded_at if attested else None,
        thread_token_usage=None, token_count_totals=None, cross_check_notes=())


# Release gate: enabled after the separately authorized isolated real-store
# verification (OpenCode 2.4.1, provider deepseek, model deepseek-flash).
# Exact model/environment boundaries are documented in the Lane E spec.
_PRODUCTION_VERIFIED = True


def _default_root():
    import pwd
    _require(_PRODUCTION_VERIFIED, "reader_unavailable")
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/opencode"


def read_opencode_session(native, *, project_root, started_at, finished_at,
                          selection=None) -> RolloutUsage:
    """Only the uid's default store is eligible. Never consult harness config."""
    from . import harness_usage as h
    from .errors import ValidationError

    db = None
    deadline = time.monotonic()+2
    try:
        _require(h.valid_native("opencode", native), "ambiguous_session")
        _require(isinstance(project_root, (str, Path)), "ambiguous_session")
        root = Path(project_root)
        _require(root.is_absolute() and root.is_dir()
                 and str(root.resolve(strict=True)) == str(project_root), "ambiguous_session")
        start, end = _millis(started_at), _millis(finished_at, upper=True)
        _interval(start, end, start, end)
        _require(sys.platform == "darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK),
                 "reader_unavailable")
        db = _default_root() / "opencode.db"
        h._check_path(db)
        h._reject_secrets(str(db))
        _require(db.is_absolute(), "ledger_refused")
        for attempt in range(2):
            try:
                snapshot = _snapshot(db)
                result = _run(db, snapshot, (native, str(root), start, end), deadline)
                _require(snapshot == _snapshot(db), "ledger_changed")
                return _project_result(db, native, start, end, selection, result)
            except _Failure as exc:
                if str(exc) != "ledger_changed" or attempt or time.monotonic() >= deadline:
                    raise
    except _Failure as exc:
        reason = str(exc)
    except ValidationError:
        reason = "ledger_refused"
    except (ValueError, TypeError, OverflowError, AttributeError, RecursionError):
        reason = "ledger_invalid"
    except (OSError, KeyError, RuntimeError, ImportError):
        reason = "reader_unavailable"
    return h._unavailable(str(db or ""), reason)


def read_opencode_attestation(native: str, *, project_root: Path, now: datetime) -> RolloutUsage:
    """Probe a single project session. Freshness depends on its last response."""
    from . import harness_usage as h
    from .errors import ValidationError

    try:
        if (not h.valid_native("opencode", native)
                or not isinstance(project_root, Path) or not project_root.is_absolute()
                or not project_root.is_dir() or project_root.resolve(strict=True) != project_root
                or not isinstance(now, datetime) or now.utcoffset() is None):
            raise ValidationError("ledger_refused")
        end = now.astimezone(timezone.utc) + timedelta(hours=24)
    except (OSError, RuntimeError, ValueError, OverflowError, TypeError):
        raise ValidationError("ledger_refused") from None
    provider, model = _ATTESTED_PAIR
    return read_opencode_session(
        native, project_root=project_root, started_at=_EPOCH, finished_at=end,
        selection={"provider": provider, "model": model})
