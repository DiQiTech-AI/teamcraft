"""M1-07 Core Runtime Command Service boundary for teamctl.

This is the single authoritative path for runtime state in TeamCraft 2.0
(CEO gate A/B): the CLI's team/member state lives ONLY in
``.teamcraft/teamcraft.db`` (schema v8).  There is deliberately NO JSON
authority, no dual write, no import, no cutover marker, and no rollback:
``fresh_start`` keeps failing closed (bytes preserved) on any non-empty
legacy ``state.json`` it finds.

Responsibilities:

* ``open_runtime`` — the only entry point: runs ``fresh_start`` readiness
  (migrate + verify + reopen) and returns a live connection;
* ``team_view``/``sync_state`` — the frozen compatibility dict view
  (``version/team_id/project_root/herdr_session/created_at/members``) and a
  transactional synchroniser that persists member facts AND maintains the
  domain Task/Attempt/Session lineage AND appends events in ONE
  ``BEGIN IMMEDIATE`` transaction per operation;
* stage commands — every persistent Herdr side effect (pane split / agent
  start / agent prompt) is modelled as a durable ``commands`` row claimed
  BEFORE the effect runs (CEO gate C).  Confirmation requires a still-valid
  leader lease (CEO gate D): a stale leader can never commit success; its
  command is recorded UNKNOWN and must be reconciled from external facts.

This module never invokes Herdr: effect I/O stays in the CLI layer, which
calls back into these primitives.  Tests drive it with temp directories and
synthetic data only.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from . import commands as command_core
from . import briefs
from . import templates
from . import worker_reports
from . import recovery
from . import ceo_protocol
from . import ceo_initialization
from . import domain
from . import fresh_start
from . import leader
from . import providers
from . import harness_usage, storage as _storage
from . import verification
from . import worktrees
from . import delivery
from . import direct_acceptance
from . import events
from .clock import Clock
from .errors import ConflictError, IllegalTransitionError, NotFoundError, TeamCraftError, ValidationError
from .events import append_event
from .fresh_start import FreshStartReport
from .storage import TeamCraftConnection


class _RuntimeStorage:
    """Keep teamctl's adapter.storage.transaction boundary local to runtime."""

    def __getattr__(self, name: str) -> Any:
        return getattr(_storage, name)

    @contextlib.contextmanager
    def transaction(self, conn: TeamCraftConnection, *, immediate: bool = True,
                    clock: Any = None) -> Iterator[TeamCraftConnection]:
        # teamctl bundles sync_state with lease checks and command confirmation.
        # Capture only projects enqueued by this write, then release the lock
        # before opening any ledger. Rollback skips the drain entirely.
        with _storage.transaction(conn, immediate=immediate) as gated:
            start = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
            yield gated
            projects = conn.execute(
                "SELECT DISTINCT project_id FROM events WHERE seq > ? "
                "AND kind='usage.collection_requested' AND project_id IS NOT NULL",
                (start,),
            ).fetchall()
        for (project_id,) in projects:
            harness_usage.drain_terminal_usage(
                conn, project_id, sessions_root=harness_usage.default_sessions_root(),
                clock=clock,
            )


storage = _RuntimeStorage()
RUNTIME_DIRNAME = fresh_start.RUNTIME_DIRNAME
DATABASE_FILENAME = storage.DEFAULT_DATABASE_FILENAME
STATE_VERSION = 1
TERMINAL_PHASES = frozenset({"completed", "released"})
#: The frozen member-phase vocabulary of the CLI contract.  The authoritative
#: store refuses vocabulary drift instead of silently persisting a phase no
#: reader understands.
MEMBER_PHASES = frozenset({
    "reserved", "split_requested", "split_ambiguous", "pane_created",
    "start_requested", "start_ambiguous", "agent_started",
    "prompt_submitting", "prompt_ambiguous", "prompt_submitted",
    "prompt_skipped", "completed", "released",
})
#: Phases that mean "an external effect may already have happened and was
#: not confirmed" — the CLI maps these to their *_ambiguous spellings.
AMBIGUOUS_SUFFIX = "_ambiguous"

#: Member lifecycle phases whose arrival means a dispatch attempt exists.
_ATTEMPT_PHASES = frozenset({
    "split_requested", "split_ambiguous", "pane_created", "start_requested",
    "start_ambiguous", "agent_started", "prompt_submitting",
    "prompt_ambiguous", "prompt_submitted", "prompt_skipped",
})

#: Member live_state vocabulary -> sessions.state vocabulary (M1-04 8.2-4).
_LIVE_TO_SESSION = {
    "working": "working",
    "blocked": "working",   # alive and engaged, not idle
    "idle": "idle",
    "done": "idle",
    "unknown": "unknown",
    "missing": "missing",
}


class RuntimeAdapterError(TeamCraftError):
    """Runtime state violation the CLI surfaces as an actionable error."""


def record_capability_snapshot(
    conn: TeamCraftConnection,
    project_id: str,
    snapshot: providers.CapabilitySnapshot,
):
    """Runtime entry point for one credential-free M5-01 probe result."""

    try:
        return providers.record_capability_probe(conn, project_id, snapshot)
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def bind_attempt_capability_snapshot(
    conn: TeamCraftConnection,
    attempt_id: str,
    *,
    harness: providers.CapabilitySnapshot,
    provider: providers.CapabilitySnapshot,
    model: str,
    clock: Any = None,
):
    """Persist the exact Harness/Provider/Model choice for an Attempt."""

    try:
        return providers.bind_attempt_capabilities(
            conn, attempt_id, harness=harness, provider=provider, model=model,
            clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


class TeamSessionMismatchError(RuntimeAdapterError):
    """Stored team state belongs to a different Herdr session."""


def open_runtime(
    project_root: str | Path, *, busy_timeout_ms: int = 10000
) -> tuple[TeamCraftConnection, FreshStartReport]:
    """Bring the root to verified head and open it (single readiness gate)."""

    report = fresh_start.initialize_project_root(
        project_root, busy_timeout_ms=busy_timeout_ms
    )
    return connect_runtime(project_root, busy_timeout_ms=busy_timeout_ms), report


def connect_runtime(
    project_root: str | Path, *, busy_timeout_ms: int = 5000
) -> TeamCraftConnection:
    """Open an already-ready runtime database (no migration/verify pass)."""

    return storage.connect(
        Path(project_root) / RUNTIME_DIRNAME / DATABASE_FILENAME,
        busy_timeout_ms=busy_timeout_ms,
    )


@contextlib.contextmanager
def _tx(conn: TeamCraftConnection) -> Iterator[TeamCraftConnection]:
    """Durability gate composed with any outer open transaction (CEO fix).

    Mirrors :func:`teamcraft.domain._tx`: callers (including teamctl's own
    bundling and tests) may hold an outer ``storage.transaction``; the body
    then joins it instead of nesting a BEGIN SQLite forbids.
    """

    if conn.in_transaction:
        yield conn
    else:
        with _storage.transaction(conn) as gated:
            yield gated


def _utc_iso(clock: Any = None) -> str:
    if clock is not None:
        return clock.now().astimezone(timezone.utc).isoformat()
    return __import__("datetime").datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# compatibility dict view (frozen shape of the former JSON state)
# ---------------------------------------------------------------------------


def _compat_epoch(value: Any, field: str) -> int:
    """Read legacy epoch or Core ISO timestamps into the frozen CLI shape.

    ``members`` originated as a compatibility table whose timestamps were
    integer epochs.  Newer Core operations share the row and use the normal
    UTC ISO representation used by the domain schema.  SQLite accepts both
    despite the column's INTEGER affinity, so the compatibility reader must
    normalize either representation rather than failing after a Core update.
    """

    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise RuntimeAdapterError(
            f"member {field} is neither an epoch nor an ISO timestamp"
        ) from exc
    if parsed.tzinfo is None:
        raise RuntimeAdapterError(f"member {field} ISO timestamp lacks a timezone")
    return int(parsed.timestamp())


def _member_view(row: Any) -> dict[str, Any]:
    return {
        "name": str(row[0]), "role": str(row[1]),
        "responsibility": str(row[2]), "kind": str(row[3]),
        "task": str(row[4]), "ownership": json.loads(str(row[5])),
        "read_only": bool(row[6]), "cwd": str(row[7]),
        "from_pane_id": _none_or(str, row[8]), "pane_id": _none_or(str, row[9]),
        "terminal_id": _none_or(str, row[10]),
        "agent_session": (
            json.loads(str(row[11])) if row[11] is not None else None
        ),
        "agent_args": json.loads(str(row[12])),
        "opencode_config_content": _none_or(str, row[13]),
        "direction": _none_or(str, row[14]),
        "start_timeout_ms": int(row[15]), "phase": str(row[16]),
        "prompt_may_have_been_delivered": bool(row[17]),
        "live_state": _none_or(str, row[18]), "error": _none_or(str, row[19]),
        "task_id": _none_or(str, row[20]), "attempt_id": _none_or(str, row[21]),
        "session_id": _none_or(str, row[22]),
        "created_at": _compat_epoch(row[23], "created_at"),
        "updated_at": _compat_epoch(row[24], "updated_at"),
    }


def _none_or(cast: Any, value: Any) -> Any:
    return None if value is None else cast(value)


_MEMBER_COLUMNS = (
    "name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
    " opencode_config_content, direction, start_timeout_ms, phase,"
    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
    " session_id, created_at, updated_at"
)


def team_view(conn: TeamCraftConnection) -> dict[str, Any] | None:
    """The frozen state dict, or ``None`` when no team exists yet."""

    meta = conn.execute(
        "SELECT team_id, project_root, herdr_session_json, created_at"
        " FROM runtime_meta WHERE id = 1"
    ).fetchone()
    if meta is None:
        return None
    members = {}
    for row in conn.execute(
        f"SELECT {_MEMBER_COLUMNS} FROM members ORDER BY created_at, name"
    ):
        view = _member_view(row)
        members[view["name"]] = view
    return {
        "version": STATE_VERSION,
        "team_id": str(meta[0]),
        "project_root": str(meta[1]),
        "herdr_session": json.loads(str(meta[2])),
        "created_at": int(meta[3]),
        "members": members,
    }


def project_id_for_root(conn: TeamCraftConnection, root: str) -> str | None:
    row = conn.execute(
        "SELECT id FROM projects WHERE repo_path = ?", (root,)
    ).fetchone()
    return None if row is None else str(row[0])


def ensure_project(conn: TeamCraftConnection, root: str, *, clock: Any = None) -> str:
    """Idempotently ensure the canonical project row for a runtime root."""
    if not isinstance(root, str) or not root.startswith("/"):
        raise ValidationError("project root must be an absolute canonical path")
    with _tx(conn):
        existing = project_id_for_root(conn, root)
        if existing is not None:
            return existing
        project = domain.create_project(
            conn, name=Path(root).name or "team", repo_path=root, clock=clock,
        )
        return project.id


def _project_id_for_member(conn: TeamCraftConnection, member: str,
                           task_id: str | None = None) -> str:
    row = conn.execute(
        "SELECT task_id FROM members WHERE name=?", (member,)
    ).fetchone()
    if row is None:
        raise RuntimeAdapterError(
            f"member {member!r} is not recorded; refusing project lease scope"
        )
    linked_task = str(row[0]) if row[0] is not None else None
    root = conn.execute("SELECT project_root FROM runtime_meta WHERE id=1").fetchone()
    runtime_project = project_id_for_root(conn, str(root[0])) if root is not None else None
    if runtime_project is None:
        raise RuntimeAdapterError(
            f"cannot determine runtime project for member {member!r}; refusing unfenced command"
        )
    if task_id is not None:
        task = domain.get_task(conn, task_id)
        if linked_task is not None and linked_task != task_id:
            raise RuntimeAdapterError(
                f"member {member!r} is linked to a different Task; refusing lease scope mismatch"
            )
        if task.project_id != runtime_project:
            raise RuntimeAdapterError(
                f"Task {task_id!r} belongs to another project; refusing lease scope mismatch"
            )
        return runtime_project
    if linked_task is not None:
        task_project = domain.get_task(conn, linked_task).project_id
        if task_project != runtime_project:
            raise RuntimeAdapterError(
                f"member {member!r} is linked to a Task in another project"
            )
    return runtime_project


def _project_id_for_command(conn: TeamCraftConnection, command_id: str) -> str:
    row = conn.execute(
        "SELECT kind, evidence_json, payload_json FROM commands WHERE id=?",
        (command_id,),
    ).fetchone()
    if row is None:
        raise RuntimeAdapterError(f"command not found: {command_id}")
    try:
        evidence, payload = json.loads(str(row[1])), json.loads(str(row[2]))
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeAdapterError(
            f"command {command_id} has invalid project evidence; refusing lease scope"
        ) from exc
    if not isinstance(evidence, dict) or not isinstance(payload, dict):
        raise RuntimeAdapterError(
            f"command {command_id} has invalid project evidence; refusing lease scope"
        )
    task_id = evidence.get("task_id")
    if "member" in payload:
        member = payload.get("member")
        if not isinstance(member, str) or not member:
            raise RuntimeAdapterError(
                f"command {command_id} has an invalid member project binding"
            )
        return _project_id_for_member(
            conn, member, str(task_id) if task_id is not None else None,
        )

    # Recovery Commands are Task scoped and deliberately carry no member in
    # their payload.  Bind them through the evidence Task, while still
    # requiring that Task to belong to this runtime's project.  This is a
    # scope derivation only; the caller's lease is independently rechecked by
    # the guarded command operation.
    if (
        not str(row[0]).startswith("recovery.")
        or not isinstance(task_id, str)
        or not task_id
    ):
        raise RuntimeAdapterError(
            f"command {command_id} has no member or Task project binding"
        )
    task = domain.get_task(conn, task_id)
    root = conn.execute(
        "SELECT project_root FROM runtime_meta WHERE id=1"
    ).fetchone()
    runtime_project = (
        project_id_for_root(conn, str(root[0])) if root is not None else None
    )
    if runtime_project is None or task.project_id != runtime_project:
        raise RuntimeAdapterError(
            f"Task {task_id!r} belongs to another project; refusing lease scope mismatch"
        )
    return runtime_project


# ---------------------------------------------------------------------------
# transactional sync: members + lineage + events in ONE write transaction
# ---------------------------------------------------------------------------


def sync_state(conn: TeamCraftConnection, state: dict[str, Any],
               *, clock: Any = None) -> None:
    """Persist the compatibility dict authoritatively in one transaction.

    The dict is the CLI's working copy; this function is the ONLY writer.
    It upserts team meta (team identity is immutable once set), upserts
    every member row, and maintains Task/Attempt/Session lineage plus
    ``member.*`` events atomically — a crash anywhere leaves either the old
    or the new full picture, never a partial one.
    """

    session = state.get("herdr_session")
    if not isinstance(session, dict):
        raise ValidationError("state herdr_session must be an object")
    members = state.get("members", {})
    if not isinstance(members, dict):
        raise ValidationError("state members must be an object keyed by member name")
    for name, member in members.items():
        if not isinstance(name, str) or not isinstance(member, dict):
            raise ValidationError(
                "state members must map string names to member objects"
            )
        if member.get("name") != name:
            raise RuntimeAdapterError(
                f"member map key {name!r} does not match the member record"
                f" identity {member.get('name')!r}; refusing mismatched state"
            )
        phase = str(member.get("phase", ""))
        if phase not in MEMBER_PHASES:
            raise ValidationError(
                f"member {name!r} has unknown phase {phase!r}; allowed:"
                f" {', '.join(sorted(MEMBER_PHASES))}"
            )
    ceo_names = sorted(name for name, member in members.items()
                       if str(member.get("role", "")) == "ceo")
    if len(ceo_names) > 1:
        raise RuntimeAdapterError(
            f"a project may have only one canonical CEO; found {ceo_names!r}"
        )
    with _tx(conn) if conn.in_transaction else storage.transaction(conn, clock=clock):
        meta = conn.execute(
            "SELECT team_id, herdr_session_json FROM runtime_meta WHERE id = 1"
        ).fetchone()
        if meta is None:
            conn.execute(
                "INSERT INTO runtime_meta (id, team_id, project_root,"
                " herdr_session_json, created_at) VALUES (1, ?, ?, ?, ?)",
                (str(state["team_id"]), str(state["project_root"]),
                 json.dumps(session, sort_keys=True),
                 int(state.get("created_at") or time.time())),
            )
            ensure_project(conn, str(state["project_root"]), clock=clock)
        else:
            if str(meta[0]) != str(state["team_id"]):
                raise RuntimeAdapterError(
                    "team identity is immutable once created (stored"
                    f" {meta[0]!r}, attempted {state['team_id']!r})"
                )
            if json.loads(str(meta[1])) != session:
                raise TeamSessionMismatchError(
                    "team state belongs to a different Herdr server session;"
                    " do not adopt its pane or agent names automatically"
                )
        existing = {
            str(row[0]): row
            for row in conn.execute(
                f"SELECT {_MEMBER_COLUMNS} FROM members"
            )
        }
        for name, member in state.get("members", {}).items():
            before = _member_view(existing[name]) if name in existing else None
            _sync_member(conn, state, member, before, clock=clock)
        for vanished in sorted(set(existing) - set(state.get("members", {}))):
            # Deletion is not part of the frozen lifecycle; refuse silently
            # dropping durable history from the authoritative store.
            raise RuntimeAdapterError(
                f"member {vanished!r} cannot disappear from authoritative state"
            )


def _sync_member(conn: TeamCraftConnection, state: dict[str, Any],
                 member: dict[str, Any], before: dict[str, Any] | None,
                 *, clock: Any) -> None:
    name = str(member["name"])
    now = int(time.time())
    row_values = {
        "name": name,
        "role": str(member["role"]),
        "responsibility": str(member["responsibility"]),
        "kind": str(member["kind"]),
        "task": str(member["task"]),
        "ownership_json": json.dumps(list(member["ownership"]),
                                    ensure_ascii=False),
        "read_only": 1 if member["read_only"] else 0,
        "cwd": str(member["cwd"]),
        "from_pane_id": member.get("from_pane_id"),
        "pane_id": member.get("pane_id"),
        "terminal_id": member.get("terminal_id"),
        "agent_session_json": (
            json.dumps(member["agent_session"], sort_keys=True)
            if member.get("agent_session") is not None else None
        ),
        "agent_args_json": json.dumps(list(member.get("agent_args", []))),
        "opencode_config_content": member.get("opencode_config_content"),
        "direction": member.get("direction"),
        "start_timeout_ms": int(member.get("start_timeout_ms", 30_000)),
        "phase": str(member["phase"]),
        "prompt_may_have_been_delivered": (
            1 if member.get("prompt_may_have_been_delivered") else 0
        ),
        "live_state": member.get("live_state"),
        "error": member.get("error"),
        "task_id": member.get("task_id"),
        "attempt_id": member.get("attempt_id"),
        "session_id": member.get("session_id"),
        "created_at": int(member.get("created_at") or now),
        "updated_at": now,
    }
    if before is None:
        conn.execute(
            "INSERT INTO members (name, role, responsibility, kind, task,"
            " ownership_json, read_only, cwd, from_pane_id, pane_id,"
            " terminal_id, agent_session_json, agent_args_json,"
            " opencode_config_content, direction, start_timeout_ms, phase,"
            " prompt_may_have_been_delivered, live_state, error, task_id,"
            " attempt_id, session_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?, ?, ?)",
            tuple(row_values[k] for k in (
                "name", "role", "responsibility", "kind", "task",
                "ownership_json", "read_only", "cwd", "from_pane_id",
                "pane_id", "terminal_id", "agent_session_json",
                "agent_args_json", "opencode_config_content", "direction",
                "start_timeout_ms", "phase", "prompt_may_have_been_delivered",
                "live_state", "error", "task_id", "attempt_id", "session_id",
                "created_at", "updated_at",
            )),
        )
    else:
        conn.execute(
            "UPDATE members SET role = ?, responsibility = ?, kind = ?,"
            " task = ?, ownership_json = ?, read_only = ?, cwd = ?,"
            " from_pane_id = ?, pane_id = ?, terminal_id = ?,"
            " agent_session_json = ?, agent_args_json = ?,"
            " opencode_config_content = ?, direction = ?,"
            " start_timeout_ms = ?, phase = ?,"
            " prompt_may_have_been_delivered = ?, live_state = ?, error = ?,"
            " task_id = ?, attempt_id = ?, session_id = ?, updated_at = ?"
            " WHERE name = ?",
            tuple(row_values[k] for k in (
                "role", "responsibility", "kind", "task", "ownership_json",
                "read_only", "cwd", "from_pane_id", "pane_id", "terminal_id",
                "agent_session_json", "agent_args_json",
                "opencode_config_content", "direction", "start_timeout_ms",
                "phase", "prompt_may_have_been_delivered", "live_state",
                "error", "task_id", "attempt_id", "session_id", "updated_at",
            )) + (name,),
        )
    _maintain_lineage(conn, state, member, before, clock=clock)
    changed: dict[str, Any] = {"phase": row_values["phase"]}
    if before is not None:
        for key in ("pane_id", "terminal_id", "live_state", "error",
                    "prompt_may_have_been_delivered"):
            if before.get(key) != member.get(key):
                changed[key] = member.get(key)
    else:
        changed["reserved"] = True
    append_event(
        conn, f"member.{row_values['phase']}",
        project_id=project_id_for_root(conn, str(state["project_root"])),
        task_id=member.get("task_id"),
        attempt_id=member.get("attempt_id"),
        payload_json=json.dumps({"member": name, **changed},
                               ensure_ascii=False, sort_keys=True, default=str),
        clock=clock,
    )


def _member_native_session_id(agent_session: Any) -> str | None:
    """Return a validated non-empty native Session ID from ``agent_session``."""
    raw = (
        agent_session.get("value")
        if isinstance(agent_session, dict) else agent_session
    )
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    return cleaned or None


def _maintain_lineage(conn: TeamCraftConnection, state: dict[str, Any],
                     member: dict[str, Any], before: dict[str, Any] | None,
                     *, clock: Any) -> None:
    """Task/Attempt/Session relations, best-effort-conservative.

    Every step is conditional on the CURRENT domain status: nothing here
    forces an illegal transition; an unavailable lineage step is skipped
    rather than fabricating history (the member rows and events remain the
    compatibility source, the lineage is the M1-04 audit overlay).
    """

    name = str(member["name"])
    project_id = project_id_for_root(conn, str(state["project_root"]))
    if project_id is None:
        return
    if member.get("role") == "ceo":
        other_ceos = conn.execute(
            "SELECT m.name FROM members m LEFT JOIN tasks t ON t.id=m.task_id "
            "WHERE m.role='ceo' AND m.name<>? AND (t.project_id=? OR m.task_id IS NULL) ORDER BY m.name",
            (str(member["name"]), project_id),
        ).fetchall()
        if other_ceos:
            raise RuntimeAdapterError(
                "project already has a canonical CEO: "
                + ", ".join(str(row[0]) for row in other_ceos)
            )
    task_id = member.get("task_id")
    if task_id is None:
        raw_task_kind = member.get("task_kind")
        task_kind = "ship" if raw_task_kind is None else str(raw_task_kind)
        if task_kind not in {"ship", "scout"}:
            raise ValidationError(
                f"member {name!r} has invalid task_kind {raw_task_kind!r}; allowed: ship, scout"
            )
        task = domain.create_task(
            conn, project_id,
            title=f"{name}: {str(member['task'])[:120]}",
            description=str(member["task"]),
            kind=task_kind,
            ownership_json=json.dumps(list(member["ownership"]),
                                     ensure_ascii=False),
            clock=clock,
        )
        task_id = task.id
        member["task_id"] = task_id
        conn.execute("UPDATE members SET task_id = ? WHERE name = ?",
                     (task_id, name))
        if task.status == "pending":
            domain.apply_task_event(conn, task_id, "dependencies_satisfied",
                                   expected_version=task.version, clock=clock)
    else:
        task = domain.get_task(conn, task_id)
        if task.project_id != project_id:
            raise RuntimeAdapterError(
                f"member {member.get('name')!r} Task belongs to another project"
            )
        requested_kind = member.get("task_kind")
        if requested_kind is not None and str(requested_kind) != task.kind:
            raise RuntimeAdapterError(
                f"member {member.get('name')!r} task_kind {requested_kind!r} differs from "
                f"existing Task {task.id} kind {task.kind!r}; refusing unauthorized mutation"
            )
        try:
            recorded_ownership = json.loads(task.ownership_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeAdapterError(
                f"Task {task.id} has invalid ownership_json"
            ) from exc
        desired_ownership = member.get("ownership")
        for label, claims in (
            ("Task", recorded_ownership), ("member", desired_ownership),
        ):
            if (
                not isinstance(claims, list)
                or any(not isinstance(claim, str) or not claim for claim in claims)
                or len(set(claims)) != len(claims)
            ):
                raise RuntimeAdapterError(
                    f"{label} {task.id} has invalid ownership claims"
                )
        if (
            member["phase"] == "reserved"
            and set(recorded_ownership) != set(desired_ownership)
        ):
            # Existing Task ownership is immutable through the domain API.
            # A reserved member may reorder the exact same claims, but it may
            # never silently widen or narrow the Task's authority.
            raise RuntimeAdapterError(
                f"member {member.get('name')!r} ownership differs from "
                f"existing Task {task.id}; refusing unauthorized mutation"
            )

    attempt_id = member.get("attempt_id")
    phase = str(member["phase"])
    if attempt_id is None and phase in _ATTEMPT_PHASES:
        task = domain.get_task(conn, task_id)
        if task.status == "ready":
            protocol = _discover_member_protocol(state, member)
            attempt = domain.create_attempt(conn, task_id,
                                           expected_version=task.version,
                                           worktree_path=str(member["cwd"]),
                                           protocol_version=(protocol.version if protocol else None),
                                           protocol_hash=(protocol.sha256 if protocol else None),
                                           clock=clock)
            attempt = domain.transition_attempt(conn, attempt.id, "start",
                                               clock=clock)
            member["attempt_id"] = attempt.id
            conn.execute("UPDATE members SET attempt_id = ? WHERE name = ?",
                         (attempt.id, name))
            attempt_id = attempt.id
    if attempt_id is not None:
        attempt = domain.get_attempt(conn, attempt_id)
        if attempt.task_id != task_id:
            raise RuntimeAdapterError(
                f"member {name!r} Attempt {attempt_id!r} is not bound to Task {task_id!r}"
            )
        if before is None and phase == "reserved" and (
            task.status != "running" or attempt.status != "created"
        ):
            raise RuntimeAdapterError(
                "a pre-reserved member binding requires the Task to be running"
                " with its reserved Attempt still created"
            )
        _verify_member_protocol(state, member, attempt)
        native_id = _member_native_session_id(member.get("agent_session"))
        if member.get("pane_id") and member.get("session_id") is None:
            session = domain.register_session(
                conn, attempt_id, str(member["kind"]),
                native_session_id=native_id, pane_id=str(member["pane_id"]),
                state=_LIVE_TO_SESSION.get(str(member.get("live_state")),
                                          "unknown"),
                clock=clock,
            )
            member["session_id"] = session.id
            conn.execute("UPDATE members SET session_id = ? WHERE name = ?",
                         (session.id, name))
        if member.get("session_id") is not None:
            session = domain.get_session(conn, str(member["session_id"]))
            if native_id is not None:
                if session.native_session_id is None:
                    updated = conn.execute(
                        "UPDATE sessions SET native_session_id = ? "
                        "WHERE id = ? AND attempt_id = ? "
                        "AND native_session_id IS NULL",
                        (native_id, session.id, attempt_id),
                    )
                    if updated.rowcount != 1:
                        raise RuntimeAdapterError(
                            f"member {name!r} Session {session.id!r} cannot"
                            f" bind native Session {native_id!r} for Attempt"
                            f" {attempt_id!r}"
                        )
                elif session.native_session_id != native_id:
                    raise RuntimeAdapterError(
                        f"member {name!r} native Session {native_id!r}"
                        f" conflicts with Session {session.id!r} native"
                        f" Session {session.native_session_id!r}"
                    )
            live = _LIVE_TO_SESSION.get(str(member.get("live_state")))
            if live is not None:
                if session.state != live:
                    try:
                        domain.observe_session(conn, str(member["session_id"]),
                                             live, clock=clock)
                    except IllegalTransitionError:
                        pass  # liveness never resumes by assumption
        attempt = domain.get_attempt(conn, attempt_id)
        if attempt.status == "created" and phase == "start_requested":
            domain.transition_attempt(conn, attempt_id, "start", clock=clock)
            attempt = domain.get_attempt(conn, attempt_id)
        if attempt.status == "starting" and phase == "agent_started":
            # Spawned is enough for the historical slot transition, but not
            # evidence of work. M2-04 alone emits attempt.executing after a
            # verified working observation.
            domain.transition_attempt(conn, attempt_id, "activated", clock=clock)
        if attempt.status == "active" and phase.endswith(AMBIGUOUS_SUFFIX):
            domain.transition_attempt(conn, attempt_id, "runtime_lost",
                                     clock=clock)
        if phase == "completed" or phase == "released":
            attempt = domain.get_attempt(conn, attempt_id)
            if attempt.status == "active":
                domain.transition_attempt(conn, attempt_id, "finish",
                                        clock=clock)
            elif attempt.status == "starting":
                domain.transition_attempt(conn, attempt_id, "abandon",
                                        clock=clock)
            elif attempt.status == "unknown":
                # A member phase is not external proof. UNKNOWN may only be
                # settled by the fenced recovery API after reconciliation.
                pass
            # ``sync_state`` writes the complete member snapshot on every
            # operation.  A historical completed member therefore appears
            # again when a later Attempt for the same Task is reserved.  Only
            # the transition into ``completed`` may advance the Task, and it
            # must still refer to the Task's latest Attempt.  Otherwise an old
            # member could report the newly-created retry done before it has
            # even started.
            entered_completed = (
                phase == "completed"
                and (before is None or before.get("phase") != "completed")
            )
            latest_attempt = conn.execute(
                "SELECT id FROM attempts WHERE task_id = ? "
                "ORDER BY attempt_no DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            if (
                entered_completed
                and latest_attempt is not None
                and str(latest_attempt[0]) == attempt_id
            ):
                task = domain.get_task(conn, task_id)
                if task.status == "running":
                    domain.apply_task_event(conn, task_id,
                                           "worker_reported_done",
                                           expected_version=task.version,
                                           clock=clock)


def _discover_member_protocol(state: dict[str, Any], member: dict[str, Any]):
    """Return the current immutable CEO protocol snapshot for new Attempts.

    The member ``kind`` selects the installed Skill tree
    (``codex``/``opencode`` -> ``.agents``, ``claude`` -> ``.claude``); the
    protocol version/hash contract is identical for every harness, and an
    unknown kind remains a fail-closed ``NEEDS_HUMAN`` condition.
    """
    if member.get("role") != "ceo":
        return None
    try:
        return ceo_protocol.discover_protocol(
            str(state["project_root"]), str(member["kind"]),
        )
    except ceo_protocol.ProtocolError as exc:
        raise RuntimeAdapterError(f"NEEDS_HUMAN: CEO protocol cannot be pinned: {exc}") from exc


def _verify_member_protocol(state: dict[str, Any], member: dict[str, Any], attempt: Any) -> None:
    """Fail closed before further lifecycle progress if a CEO pin is absent or changed.

    Verification re-discovers through the member's harness root, so a Claude
    CEO Attempt is checked against the managed ``.claude`` copy with the same
    no-relaxation pin semantics as Codex/OpenCode.
    """
    if member.get("role") != "ceo":
        return
    if not attempt.protocol_version or not attempt.protocol_hash:
        raise RuntimeAdapterError(
            "NEEDS_HUMAN: active CEO Attempt has no protocol pin; inspect and reinitialize explicitly"
        )
    try:
        ceo_protocol.discover_protocol(
            str(state["project_root"]), str(member["kind"]),
            expected_version=attempt.protocol_version,
            expected_sha256=attempt.protocol_hash,
        )
    except ceo_protocol.ProtocolError as exc:
        raise RuntimeAdapterError(f"NEEDS_HUMAN: pinned CEO protocol unavailable: {exc}") from exc


def prepare_ceo_bootstrap(conn: TeamCraftConnection, state: dict[str, Any],
                          member: dict[str, Any], *, clock: Any = None) -> dict[str, Any] | None:
    """Create the one-time project challenge for the canonical CEO prompt.

    A repeated/unknown bootstrap is refused. ``None`` is returned only after a
    initialized record accepted by the current receipt policy exists. With
    the temporary ``assumed_default`` mode, the bootstrap challenge is still
    required and acceptance is recorded only after successful prompt
    submission plus a live-session identity recheck.
    """
    if member.get("role") != "ceo":
        return None
    project_id = _project_id_for_member(conn, str(member["name"]), member.get("task_id"))
    try:
        record, nonce = ceo_initialization.discover_and_issue(
            conn, project_id, str(member["name"]), clock=clock,
        )
    except TeamCraftError as exc:
        detail = str(exc)
        lowered = detail.lower()
        failure_state = "incompatible" if any(
            marker in lowered for marker in ("protocol version", "protocol hash", "protocol pin", "incompatible", "pinned", "differs", "sha-256")
        ) else "failed"
        ceo_initialization.record_discovery_failure(
            conn, project_id, str(member["name"]), detail, state=failure_state, clock=clock,
        )
        raise RuntimeAdapterError(str(exc)) from exc
    if record.state == "initialized":
        return None
    if nonce is None:
        raise RuntimeAdapterError(
            f"CEO initialization is {record.state}; bootstrap will not be resent"
        )
    try:
        return ceo_initialization.bootstrap_prompt_fields(record, nonce)
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def admit_ceo_bootstrap_effect(conn: TeamCraftConnection, project_id: str,
                               nonce: str, *, lease: leader.Lease,
                               clock: Any = None) -> None:
    """Fence and consume the one-use challenge immediately before Herdr prompt."""
    try:
        record = ceo_initialization.mark_bootstrap_unknown(
            conn, project_id, nonce, lease=lease, clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc
    if record.state != "unknown":
        raise RuntimeAdapterError(
            f"bootstrap challenge is {record.state}; refusing Herdr prompt"
        )


def record_ceo_bootstrap_submission_assumed(
    conn: TeamCraftConnection, project_id: str, nonce: str, *,
    native_session_id: str, agent_session: Any = None, session_state: str,
    lease: leader.Lease, clock: Any = None,
) -> ceo_initialization.CEOInitialization:
    """Pin post-prompt Session identity and persist the temporary assumption."""
    try:
        return ceo_initialization.record_bootstrap_submitted_assumed(
            conn, project_id, nonce, native_session_id=native_session_id,
            agent_session=agent_session, session_state=session_state,
            lease=lease, clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def record_ceo_bootstrap_live_process_assumed(
    conn: TeamCraftConnection, project_id: str, *,
    live_process_identity: dict[str, Any], session_state: str,
    actor: str, reason: str, lease: leader.Lease, clock: Any = None,
) -> ceo_initialization.CEOInitialization:
    """Explicitly bind a submitted CEO bootstrap to this process lifetime."""
    try:
        return ceo_initialization.record_bootstrap_submitted_live_process(
            conn, project_id, live_process_identity=live_process_identity,
            session_state=session_state, actor=actor, reason=reason,
            lease=lease, clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def reconcile_ceo_bootstrap_native_session(
    conn: TeamCraftConnection, project_id: str, *,
    native_session_id: str, agent_session: Any, session_state: str,
    pane_id: str, terminal_id: str, harness: str,
    herdr_session_identity_hash: str, actor: str, reason: str,
    lease: leader.Lease, clock: Any = None,
) -> ceo_initialization.CEOInitialization:
    """Bind a delayed native Session to a confirmed submitted bootstrap."""
    try:
        return ceo_initialization.reconcile_bootstrap_submitted_native_session(
            conn, project_id, native_session_id=native_session_id,
            agent_session=agent_session, session_state=session_state,
            pane_id=pane_id, terminal_id=terminal_id, harness=harness,
            herdr_session_identity_hash=herdr_session_identity_hash,
            actor=actor, reason=reason, lease=lease, clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def record_ceo_agent_claim(conn: TeamCraftConnection, project_id: str,
                           claim_json: str, *, lease: leader.Lease,
                           clock: Any = None) -> ceo_initialization.CEOInitialization:
    """Persist Agent JSON as unverified audit material; never as proof."""
    try:
        return ceo_initialization.record_agent_claim(
            conn, project_id, claim_json, lease=lease, clock=clock,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


def require_ceo_initialized(
    conn: TeamCraftConnection, project_id: str, *,
    allow_live_process: bool = False,
):
    try:
        return ceo_initialization.require_initialized(
            conn, project_id, allow_live_process=allow_live_process,
        )
    except TeamCraftError as exc:
        raise RuntimeAdapterError(str(exc)) from exc


# ---------------------------------------------------------------------------
# M4-02 workspace routing: writable developers into their own worktrees
# ---------------------------------------------------------------------------


def _workspace_member_row(conn: TeamCraftConnection, member: str) -> tuple[str, bool, str | None, str | None]:
    row = conn.execute(
        "SELECT role, read_only, task_id, attempt_id FROM members WHERE name = ?",
        (member,),
    ).fetchone()
    if row is None:
        raise RuntimeAdapterError(f"member {member!r} is not recorded")
    return (str(row[0]), bool(row[1]),
            None if row[2] is None else str(row[2]),
            None if row[3] is None else str(row[3]))


def _runtime_root(conn: TeamCraftConnection) -> str:
    meta = conn.execute(
        "SELECT project_root FROM runtime_meta WHERE id = 1").fetchone()
    if meta is None:
        raise RuntimeAdapterError("no team runtime recorded; cannot route a workspace")
    return str(meta[0])


def _worktree_dict(allocation: "worktrees.WorktreeAllocation", state: str | None,
                  created: bool) -> dict[str, Any]:
    return {
        "allocation_id": allocation.allocation_id,
        "attempt_id": allocation.attempt_id,
        "task_id": allocation.task_id,
        "worktree_path": allocation.worktree_path,
        "branch": allocation.branch,
        "base_sha": allocation.base_sha,
        "state": state,
        "created": created,
    }


def route_member_workspace(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Deliver/adopt the execution workspace for one member (M4-02 routing).

    * **read-only members stay on the project root** and receive NO writable
      worktree — no allocation is recorded for them at all;
    * a writable member is routed into ITS OWN isolated worktree and branch
      (``<root>/.teamcraft/worktrees/<attempt-id>`` and
      ``tc/<task-id>/<attempt-id>``) delivered through
      :func:`teamcraft.worktrees.allocate_attempt_worktree`; two writable
      members therefore never share an uncommitted workspace.

    The routed ``cwd`` is RETURNED, not silently written into the member row:
    :func:`sync_state` remains the single authoritative writer of members, so
    the CLI carries ``cwd`` through the compatibility state dict on the next
    sync.  Restart/retry re-routes adopt only the exact recorded identity.
    """

    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    root = _runtime_root(conn)
    if read_only:
        return {"member": member, "role": role, "routed": "project_root",
                "cwd": root, "worktree": None,
                "note": "read-only members receive no writable worktree"}
    if task_id is None or attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Task/Attempt lineage; refusing to "
            "allocate a workspace for an unbound member")
    allocation, created = worktrees.allocate_attempt_worktree(
        conn, task_id=task_id, attempt_id=attempt_id, repo_root=root,
        run_git=run_git, clock=clock)
    return {"member": member, "role": role, "routed": "worktree",
            "cwd": allocation.worktree_path, "created": created,
            "worktree": _worktree_dict(allocation,
                                      worktrees.lifecycle_state(conn, attempt_id),
                                      created)}


def mark_member_workspace_cleanable(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Safely transition the member's allocated worktree toward CLEANABLE.

    All safety lives in :func:`teamcraft.worktrees.mark_worktree_cleanable`
    (terminal Attempt, exact identity, completely clean workspace); read-only
    members have no writable worktree and are refused here.  NOTHING is
    deleted — CLEANABLE is a durable marker consumed by later milestones.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no writable worktree "
            "to mark cleanable")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing is allocated to mark")
    allocation = worktrees.mark_worktree_cleanable(
        conn, attempt_id, run_git=run_git, clock=clock)
    return {"member": member, "role": role,
            "worktree": _worktree_dict(allocation,
                                      worktrees.lifecycle_state(conn, attempt_id),
                                      False)}


def member_workspace_status(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
) -> dict[str, Any]:
    """Durable + live workspace view for one member (restart discovery)."""

    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    root = _runtime_root(conn)
    if read_only:
        return {"member": member, "role": role, "routed": "project_root",
                "worktree": None}
    if attempt_id is None:
        return {"member": member, "role": role, "routed": "unallocated",
                "worktree": None}
    state = worktrees.lifecycle_state(conn, attempt_id)
    if state is None:
        return {"member": member, "role": role, "routed": "unallocated",
                "worktree": None}
    status = worktrees.inspect_worktree(conn, attempt_id, run_git=run_git)
    allocation = worktrees.require_allocation(conn, attempt_id)
    view = _worktree_dict(allocation, status.state, False)
    view.update({"exists": status.exists, "problems": list(status.problems),
                 "dirty": status.dirty, "change_count": status.change_count})
    return {"member": member, "role": role, "routed": "worktree",
            "worktree": view}


# ---------------------------------------------------------------------------
# M4-06 integration conflict detection + evidence-gated safe cleanup
# ---------------------------------------------------------------------------


_INTEGRATION_DTO_KEYS = frozenset({
    "attempt_id", "task_id", "project_id", "branch", "recorded_base_sha",
    "live_base_sha", "base_drift", "merge_status", "conflict_files",
    "integration_required", "integration_task_id", "problems",
})


def _integration_status_dto(status: delivery.IntegrationStatus) -> dict[str, Any]:
    return {
        "attempt_id": status.attempt_id,
        "task_id": status.task_id,
        "project_id": status.project_id,
        "branch": status.branch,
        "recorded_base_sha": status.recorded_base_sha,
        "live_base_sha": status.live_base_sha,
        "base_drift": status.base_drift,
        "merge_status": status.merge_status,
        "conflict_files": list(status.conflict_files),
        "integration_required": status.integration_required,
        "integration_task_id": status.integration_task_id,
        "problems": list(status.problems),
    }


def _integration_status_dto_from_record(payload: Any) -> dict[str, Any]:
    """Map a persisted ``integration_check`` payload onto the SAME DTO shape.

    The first read (no recorded row yet) and later reads (latest recorded row)
    must hand callers one identical schema; storage-only markers such as
    ``schema_version`` and ``source_task_id`` stay internal.
    """

    required = {
        "attempt_id", "branch", "conflict_files", "integration_required",
        "integration_task_id", "live_base_sha", "merge_status", "problems",
        "project_id", "recorded_base_sha", "source_task_id",
    }
    if not isinstance(payload, dict) or not required.issubset(payload):
        raise RuntimeAdapterError("recorded integration_check payload is malformed")
    recorded = payload["recorded_base_sha"]
    live = payload["live_base_sha"]
    conflicts = payload["conflict_files"]
    problems = payload["problems"]
    task_id = payload["source_task_id"]
    integration_task_id = payload["integration_task_id"]
    if (
        not isinstance(recorded, str) or not recorded
        or not isinstance(task_id, str) or not task_id
        or not isinstance(payload["attempt_id"], str) or not payload["attempt_id"]
        or not isinstance(payload["project_id"], str) or not payload["project_id"]
        or not isinstance(payload["branch"], str) or not payload["branch"]
        or (live is not None and not isinstance(live, str))
        or not isinstance(payload["merge_status"], str)
        or not isinstance(payload["integration_required"], bool)
        or (integration_task_id is not None
            and not isinstance(integration_task_id, str))
        or not isinstance(conflicts, list)
        or any(not isinstance(item, str) for item in conflicts)
        or not isinstance(problems, list)
        or any(not isinstance(item, str) for item in problems)
    ):
        raise RuntimeAdapterError("recorded integration_check payload is malformed")
    dto = {
        "attempt_id": payload["attempt_id"],
        "task_id": task_id,
        "project_id": payload["project_id"],
        "branch": payload["branch"],
        "recorded_base_sha": recorded,
        "live_base_sha": live,
        "base_drift": live is not None and live != recorded,
        "merge_status": payload["merge_status"],
        "conflict_files": list(conflicts),
        "integration_required": payload["integration_required"],
        "integration_task_id": integration_task_id,
        "problems": list(problems),
    }
    if set(dto) != _INTEGRATION_DTO_KEYS:  # pragma: no cover - invariant guard
        raise RuntimeAdapterError("integration DTO schema drifted")
    return dto


def _cleanup_eligibility_dto(
        verdict: delivery.CleanupEligibility) -> dict[str, Any]:
    return {
        "attempt_id": verdict.attempt_id,
        "eligible": verdict.eligible,
        "state": verdict.state,
        "reasons": list(verdict.reasons),
        "cleaned": (delivery._cleaned_dict(verdict.cleaned)
                    if verdict.cleaned is not None else None),
    }


def member_integration_check(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Detect base drift / merge conflicts for the member's workspace.

    Read-only Git plumbing plus one digest-keyed ``integration_check`` audit
    fact.  Conflicts are only ever REPORTED — this never merges, rebases, or
    overwrites anything.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        return {"member": member, "role": role, "integration": None,
                "note": "read-only members have no writable workspace to check"}
    if attempt_id is None:
        return {"member": member, "role": role, "integration": None,
                "note": "member has no Attempt; nothing was branched"}
    status = delivery.check_integration_state(conn, attempt_id,
                                              run_git=run_git, clock=clock)
    return {"member": member, "role": role,
            "integration": _integration_status_dto(status)}


def member_integration_ensure(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Detection + the explicit idempotent integration Task when required.

    Same facts, never the effect: repeated calls return the SAME integration
    Task (``created=False``); when nothing is required no Task appears.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no workspace to integrate")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing was branched")
    status, task, created = delivery.ensure_integration_task(
        conn, attempt_id, run_git=run_git, clock=clock)
    return {"member": member, "role": role,
            "integration": _integration_status_dto(status),
            "integration_task": (None if task is None else {
                "id": task.id, "title": task.title, "status": task.status,
                "version": task.version, "kind": task.kind,
                "risk": task.risk}),
            "created": created}


def member_integration_status(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
) -> dict[str, Any]:
    """Read-only integration facts for one member (never appends an Event).

    Returns the latest recorded ``integration_check`` row when one exists;
    otherwise it computes a live DETECTION snapshot with ``audit=False``.
    Both paths return the identical DTO schema, and neither mutates storage:
    durable observations belong to explicit ``integration-check``/``ensure``.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or attempt_id is None:
        return {"member": member, "role": role, "integration": None,
                "requirement": None}
    row = conn.execute(
        "SELECT seq, event_id, payload_json, occurred_at FROM events"
        " WHERE kind = ? AND attempt_id = ? ORDER BY seq DESC LIMIT 1",
        (delivery.INTEGRATION_CHECK_EVENT_KIND, attempt_id)).fetchone()
    if row is None:
        # Nothing recorded yet: report a live snapshot WITHOUT an audit fact.
        status = delivery.check_integration_state(conn, attempt_id,
                                                  run_git=run_git,
                                                  audit=False)
        integration = _integration_status_dto(status)
    else:
        try:
            payload = json.loads(str(row[2]))
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeAdapterError(
                "recorded integration_check payload is not valid JSON") from exc
        integration = _integration_status_dto_from_record(payload)
    requirement = delivery.load_integration_requirement(conn, attempt_id)
    return {"member": member, "role": role, "integration": integration,
            "requirement": None if requirement is None else {
                "integration_task_id": requirement[0],
                "event_id": requirement[1]}}


def member_workspace_cleanup_status(
    conn: TeamCraftConnection,
    member: str,
    *,
    run_git: Any = None,
) -> dict[str, Any]:
    """Why (not) the member's workspace may be released — read-only audit."""

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        return {"member": member, "role": role, "cleanup": None,
                "note": "read-only members have no writable worktree to clean"}
    if attempt_id is None:
        return {"member": member, "role": role, "cleanup": None,
                "note": "member has no Attempt; nothing was allocated"}
    verdict = delivery.evaluate_cleanup_eligibility(conn, attempt_id,
                                                   run_git=run_git)
    return {"member": member, "role": role,
            "cleanup": _cleanup_eligibility_dto(verdict)}


def member_workspace_cleanup(
    conn: TeamCraftConnection,
    member: str,
    *,
    lease: leader.Lease,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Evidence-gated release of the member's CLEANABLE worktree (M4-06).

    Only a CLEANABLE workspace whose delivery Task is DONE on a current,
    complete evidence chain and exact Git identity is ever removed; dirty,
    unmerged, unknown, or mismatched scenes are refused (with durable audit)
    and PRESERVED.  Branches and commits outlive the workspace; replays
    converge onto the single CLEANED fact.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no writable worktree to"
            " clean up")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing was allocated to clean")
    result = delivery.cleanup_attempt_worktree(conn, attempt_id, lease=lease,
                                              run_git=run_git, clock=clock)
    return {"member": member, "role": role, **result}


def member_workspace_cleanup_reconcile(
    conn: TeamCraftConnection,
    member: str,
    *,
    lease: leader.Lease,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Adopt a cleanup effect whose fact never landed (crash recovery)."""

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has nothing to reconcile")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing was allocated")
    result = delivery.reconcile_cleanup_worktree(conn, attempt_id, lease=lease,
                                                run_git=run_git, clock=clock)
    return {"member": member, "role": role, **result}


# ---------------------------------------------------------------------------
# M4-03 worktree verifier: pinned profile execution inside the Attempt worktree
# ---------------------------------------------------------------------------


def member_attempt(conn: TeamCraftConnection, member: str) -> tuple[str, str]:
    """(task_id, attempt_id) for a member, refusing unbound members."""

    _role, _read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if task_id is None or attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Task/Attempt lineage; nothing to verify")
    return str(task_id), str(attempt_id)


def _worktree_verification_dto(
    v: "verification.WorktreeVerification", *, current: bool | None = None,
) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "verification_id": v.id, "command_id": v.command_id,
        "task_id": v.task_id, "attempt_id": v.attempt_id,
        "attempt_no": v.attempt_no, "task_version": v.task_version,
        "dispatch_task_version": v.dispatch_task_version,
        "brief_digest": v.brief_digest,
        "worker_report_digest": v.worker_report_digest,
        "allocation_id": v.allocation_id, "worktree_path": v.worktree_path,
        "branch": v.branch, "base_sha": v.base_sha,
        "profile": v.profile, "profile_version": v.profile_version,
        "config_digest": v.config_digest, "argv": list(v.argv) if v.argv else None,
        "status": v.status, "exit_code": v.exit_code,
        "report_digest": v.report_digest, "log_relpath": v.log_relpath,
        "log_digest": v.log_digest, "created_at": v.created_at,
    }
    if current is not None:
        dto["current"] = current
    return dto


def verify_member_workspace(
    conn: TeamCraftConnection,
    member: str,
    *,
    profile: str,
    idempotency_key: str,
    lease: leader.Lease,
    artifact_root: str | None = None,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Run ONE approved verifier profile in the member's OWN worktree (M4-03).

    Read-only members have no writable worktree and are refused; every safety
    rule (finished Attempt + completed WorkerReport + VERIFYING task, exact
    registered identity, Diff Gate before/after, pinned cwd/env/timeout/argv,
    bounded artifact under the configured artifact root, one settled verdict
    per Attempt+profile) lives in
    :func:`teamcraft.verification.run_worktree_verifier`.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no writable worktree to"
            " verify inside")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing allocated to verify")
    result = verification.run_worktree_verifier(
        conn, attempt_id, profile=profile, idempotency_key=idempotency_key,
        lease=lease, artifact_root=artifact_root, run_git=run_git, clock=clock)
    return {"member": member, "role": role,
            "verification": _worktree_verification_dto(result)}


def run_member_workspace_verifier_suite(
    conn: TeamCraftConnection,
    member: str,
    *,
    idempotency_key: str,
    lease: leader.Lease,
    profiles: Sequence[str] | None = None,
    artifact_root: str | None = None,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Run the approved P0 profile suite in the member's worktree (M4-03)."""

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no writable worktree to"
            " verify inside")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing allocated to verify")
    suite = verification.run_worktree_suite(
        conn, attempt_id, idempotency_key=idempotency_key, lease=lease,
        profiles=profiles, artifact_root=artifact_root, run_git=run_git,
        clock=clock)
    return {"member": member, "role": role, "suite": suite}


def member_workspace_verifications(
    conn: TeamCraftConnection,
    member: str,
    *,
    artifact_root: str | None = None,
) -> dict[str, Any]:
    """Durable worktree-verification evidence view for one member (audit)."""

    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or attempt_id is None or task_id is None:
        return {"member": member, "role": role, "verifications": [],
                "commands": [], "artifact_root": None}
    rows = verification.list_worktree_verifications(conn, attempt_id)
    project = domain.get_task(conn, task_id).project_id
    root = artifact_root or verification.default_artifact_root(
        domain.get_project(conn, project).repo_path)
    return {"member": member, "role": role,
            "artifact_root": root,
            "verifications": [
                _worktree_verification_dto(
                    row, current=verification.worktree_verification_is_current(conn, row))
                for row in rows],
            "commands": verification.list_worktree_verification_commands(conn, task_id)}


def configure_project_verifier_profile(
    conn: TeamCraftConnection,
    member: str,
    *,
    profile: str,
    argv: Sequence[str],
    timeout_seconds: int,
    actor: str,
    idempotency_key: str,
    lease: leader.Lease,
    enabled: bool = True,
    clock: Any = None,
) -> dict[str, Any]:
    """Approve one verifier profile argv for the member's project (M4-03)."""

    _role, _read_only, task_id, _attempt_id = _workspace_member_row(conn, member)
    project_id = _project_id_for_member(conn, member, task_id)
    return verification.configure_verifier_profile(
        conn, project_id, profile=profile, argv=argv,
        timeout_seconds=timeout_seconds, actor=actor,
        idempotency_key=idempotency_key, lease=lease, enabled=enabled,
        clock=clock)


# ---------------------------------------------------------------------------
# M4-04 local delivery: Commit/Diff evidence, ship evidence, local-only approval
# ---------------------------------------------------------------------------
#
# Thin, member-scoped surface over the :mod:`teamcraft.delivery` Core API.  All
# safety (idempotency keys, fenced project leader leases, exact member/attempt
# identity, base/verifier/policy drift, protected-branch refusal, report-only
# refusal, fail-closed staleness) lives in Core; this layer only resolves the
# member's own Task/Attempt, refuses read-only members where a WRITABLE
# worktree is required, forwards the fence + key verbatim, and shapes durable
# evidence into JSON-safe DTOs the CLI prints.  It NEVER pushes, merges, commits
# on a protected branch, or builds arbitrary git argv.


def _commit_evidence_dto(e: "delivery.CommitEvidence") -> dict[str, Any]:
    return {
        "commit_evidence_id": e.event_id, "project_id": e.project_id,
        "task_id": e.task_id, "attempt_id": e.attempt_id,
        "attempt_no": e.attempt_no, "task_version": e.task_version,
        "dispatch_task_version": e.dispatch_task_version,
        "brief_digest": e.brief_digest, "brief_version": e.brief_version,
        "worker_report_id": e.worker_report_id,
        "worker_report_digest": e.worker_report_digest,
        "allocation_id": e.allocation_id, "worktree_path": e.worktree_path,
        "branch": e.branch, "base_sha": e.base_sha, "parent_sha": e.parent_sha,
        "commit_sha": e.commit_sha, "diff_digest": e.diff_digest,
        "file_count": e.file_count, "claims": list(e.claims),
        "claims_digest": e.claims_digest, "source": e.source,
        "command_id": e.command_id, "evidence_digest": e.evidence_digest,
        "occurred_at": e.occurred_at,
    }


def _ship_evidence_dto(e: "delivery.ShipEvidence") -> dict[str, Any]:
    return {
        "ship_evidence_id": e.id, "project_id": e.project_id,
        "task_id": e.task_id, "attempt_id": e.attempt_id,
        "attempt_no": e.attempt_no, "task_version": e.task_version,
        "dispatch_task_version": e.dispatch_task_version,
        "brief_digest": e.brief_digest, "brief_version": e.brief_version,
        "worker_report_id": e.worker_report_id,
        "worker_report_digest": e.worker_report_digest,
        "delivery_mode": e.delivery_mode, "proposed_action": e.proposed_action,
        "allocation_id": e.allocation_id, "worktree_path": e.worktree_path,
        "branch": e.branch, "base_sha": e.base_sha, "commit_sha": e.commit_sha,
        "commit_evidence_id": e.commit_evidence_id,
        "diff_digest": e.diff_digest, "diff_bytes": e.diff_bytes,
        "diff_relpath": e.diff_relpath, "file_count": e.file_count,
        "verifiers": [dict(item) for item in e.verifiers],
        "verifier_digest": e.verifier_digest, "policy_digest": e.policy_digest,
        "evidence_digest": e.evidence_digest, "command_id": e.command_id,
        "occurred_at": e.occurred_at,
    }


def _delivery_approval_dto(a: "delivery.DeliveryApproval") -> dict[str, Any]:
    return {
        "approval_id": a.id, "command_id": a.command_id,
        "ship_evidence_id": a.ship_evidence_id, "project_id": a.project_id,
        "task_id": a.task_id, "attempt_id": a.attempt_id,
        "attempt_no": a.attempt_no, "task_version": a.task_version,
        "commit_sha": a.commit_sha, "branch": a.branch,
        "diff_digest": a.diff_digest, "evidence_digest": a.evidence_digest,
        "verifier_digest": a.verifier_digest,
        "proposed_action": a.proposed_action, "decision": a.decision,
        "actor": a.actor, "reason": a.reason,
        "task_status_after": a.task_status_after, "occurred_at": a.occurred_at,
    }


def _freshness_dto(fresh: "delivery.DeliveryFreshness") -> dict[str, Any]:
    return {"current": bool(fresh.ok), "problems": list(fresh.problems)}


def _pr_evidence_dto(e: "delivery.PullRequestEvidence") -> dict[str, Any]:
    return {
        "id": e.id, "task_id": e.task_id, "attempt_id": e.attempt_id,
        "attempt_no": e.attempt_no, "task_version": e.task_version,
        "commit_sha": e.commit_sha, "branch": e.branch, "repo": e.repo,
        "pr_number": e.pr_number, "pr_url": e.pr_url,
        "head_sha": e.head_sha, "base_ref": e.base_ref,
        "mergeable": e.mergeable, "checks": [dict(c) for c in e.checks],
        "checks_digest": e.checks_digest, "ready": e.ready,
        "source": e.source, "command_id": e.command_id,
        "evidence_digest": e.evidence_digest, "occurred_at": e.occurred_at,
    }


def _pr_approval_dto(a: "delivery.PrMergeApproval") -> dict[str, Any]:
    return {
        "id": a.id, "command_id": a.command_id,
        "pr_evidence_id": a.pr_evidence_id, "task_id": a.task_id,
        "attempt_id": a.attempt_id, "task_version": a.task_version,
        "repo": a.repo, "pr_number": a.pr_number, "head_sha": a.head_sha,
        "base_ref": a.base_ref, "intended_base": a.intended_base,
        "checks_digest": a.checks_digest, "decision": a.decision,
        "actor": a.actor, "reason": a.reason,
        "task_status_after": a.task_status_after, "occurred_at": a.occurred_at,
    }


def _pr_merge_dto(e: "delivery.PrMergeEvidence") -> dict[str, Any]:
    return {
        "id": e.id, "command_id": e.command_id,
        "pr_evidence_id": e.pr_evidence_id,
        "approval_event_id": e.approval_event_id, "task_id": e.task_id,
        "attempt_id": e.attempt_id, "repo": e.repo,
        "pr_number": e.pr_number, "pr_url": e.pr_url,
        "head_sha": e.head_sha, "base_ref": e.base_ref,
        "intended_base": e.intended_base,
        "merge_commit_sha": e.merge_commit_sha, "merged_at": e.merged_at,
        "method": e.method, "source": e.source,
        "evidence_digest": e.evidence_digest, "occurred_at": e.occurred_at,
    }


def _command_summary(command: Any) -> dict[str, Any]:
    return {
        "command_id": command.id, "kind": command.kind, "state": command.state,
        "idempotency_key": command.idempotency_key,
    }


def create_member_local_commit(
    conn: TeamCraftConnection,
    member: str,
    *,
    idempotency_key: str,
    lease: leader.Lease,
    message: str | None = None,
    artifact_root: str | None = None,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Create/adopt the local Commit on the member's OWN Attempt worktree (M4-04).

    Read-only members have no writable worktree and are refused before Core is
    touched.  Everything else — finished Attempt + WorkerReport, allocation and
    base identity, protected ``tc/<task>/<attempt>`` branch, unowned/empty/drift
    change sets, report-only policy, idempotency and the fenced project lease —
    is enforced by :func:`teamcraft.delivery.create_local_commit`.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no writable worktree to"
            " commit on")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing allocated to commit")
    evidence = delivery.create_local_commit(
        conn, attempt_id, idempotency_key=idempotency_key, lease=lease,
        message=message, artifact_root=artifact_root, run_git=run_git,
        clock=clock)
    return {"member": member, "role": role, "source": evidence.source,
            "commit": _commit_evidence_dto(evidence)}


def reconcile_member_commit_receipt(
    conn: TeamCraftConnection,
    member: str,
    command_id: str,
    *,
    lease: leader.Lease,
    actor: str,
    reason: str,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Reconcile a lost/interrupted Commit receipt for one member (M4-04).

    This layer binds the durable Command's kind and exact
    project/Task/Attempt identity to the requesting member *before* entering
    Core, so a stray ``command_id`` can never be reconciled under the wrong
    member fence.  See :func:`teamcraft.delivery.reconcile_commit_receipt`.
    """

    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has no commit receipt to"
            " reconcile")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing to reconcile")

    # Scope the durable Command to the member BEFORE Core is allowed to
    # inspect Git or settle the Command.  Reconciliation can adopt a commit
    # and confirm an UNKNOWN Command, so a post-effect identity check would
    # report an error only after mutating another member's delivery record.
    command = command_core.get_command(conn, command_id)
    if command.kind != delivery.COMMIT_COMMAND_KIND:
        raise RuntimeAdapterError(
            f"command {command_id!r} is not a local commit Command")
    try:
        payload = json.loads(command.payload_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeAdapterError(
            f"commit command {command_id!r} has malformed payload") from exc
    if not isinstance(payload, dict):
        raise RuntimeAdapterError(
            f"commit command {command_id!r} has malformed payload")
    project_id = _project_id_for_member(conn, member, task_id)
    if (payload.get("attempt_id") != attempt_id
            or payload.get("task_id") != task_id
            or payload.get("project_id") != project_id):
        raise RuntimeAdapterError(
            f"commit command {command_id!r} belongs to another member scope;"
            f" member {member!r} may not reconcile it")

    result = delivery.reconcile_commit_receipt(
        conn, command_id, lease=lease, actor=actor, reason=reason,
        run_git=run_git, clock=clock)
    evidence = result.get("commit_evidence")
    # Core also binds its returned evidence.  Keep this defensive assertion,
    # but it is no longer the first scope check and therefore cannot be the
    # source of a post-effect refusal.
    if (evidence is not None
            and (evidence.attempt_id != attempt_id
                 or evidence.task_id != task_id
                 or evidence.project_id != project_id)):
        raise RuntimeAdapterError(
            f"commit command {command_id!r} returned foreign evidence;"
            f" member {member!r} may not reconcile it")
    return {"member": member, "role": role,
            "resolution": result["resolution"],
            "command": _command_summary(result["command"]),
            "commit": (_commit_evidence_dto(evidence)
                      if evidence is not None else None)}


def record_member_ship_evidence(
    conn: TeamCraftConnection,
    member: str,
    *,
    idempotency_key: str,
    lease: leader.Lease,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Bind immutable ship evidence + PROPOSE local-only acceptance (M4-04).

    Refusals — report-only mode, missing/failed/stale verifier, drifted commit
    or policy, no durable commit evidence — all fail closed inside
    :func:`teamcraft.delivery.record_ship_evidence`; nothing is written.
    """

    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and has nothing to ship")
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing to ship")
    evidence = delivery.record_ship_evidence(
        conn, attempt_id, idempotency_key=idempotency_key, lease=lease,
        run_git=run_git, clock=clock)
    return {"member": member, "role": role,
            "proposed_action": evidence.proposed_action,
            "ship": _ship_evidence_dto(evidence)}


def member_delivery_status(
    conn: TeamCraftConnection,
    member: str,
    *,
    live_git: bool = True,
    run_git: Any = None,
) -> dict[str, Any]:
    """Currentness view of a member's commit/ship/approval chain (M4-04 audit).

    Read-only/unbound members yield an empty view.  Every durable record is
    re-checked against LIVE facts (``live_git`` honoured); ``current=false``
    plus ``problems`` makes staleness explicit so callers fail closed rather
    than trusting a settled-but-stale PASS.
    """

    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    empty = {"member": member, "role": role, "bound": False, "task_id": None,
             "attempt_id": None, "commit": None, "ship": None, "approval": None,
             "proposed_action": None}
    if read_only or task_id is None or attempt_id is None:
        return empty
    view = {"member": member, "role": role, "bound": True, "task_id": task_id,
            "attempt_id": attempt_id, "commit": None, "ship": None,
            "approval": None, "proposed_action": None}
    commit = delivery.load_commit_evidence(conn, attempt_id)
    if commit is not None:
        view["commit"] = dict(
            _commit_evidence_dto(commit),
            **_freshness_dto(delivery.commit_evidence_is_current(
                conn, commit, live_git=live_git, run_git=run_git)))
    ship = delivery.load_ship_evidence(conn, attempt_id)
    if ship is not None:
        view["ship"] = dict(
            _ship_evidence_dto(ship),
            **_freshness_dto(delivery.ship_evidence_is_current(
                conn, ship, live_git=live_git, run_git=run_git)))
        view["proposed_action"] = ship.proposed_action
        approval = delivery.load_delivery_approval(conn, ship.id)
        if approval is not None:
            view["approval"] = dict(
                _delivery_approval_dto(approval),
                **_freshness_dto(delivery.delivery_approval_is_current(
                    conn, approval, live_git=live_git, run_git=run_git)))
    return view


def member_ship_diff(
    conn: TeamCraftConnection,
    member: str,
    *,
    ship_evidence_id: str | None = None,
    artifact_root: str | None = None,
) -> dict[str, Any]:
    """Read + integrity-verify the COMPLETE diff artifact for a member (M4-04).

    Without ``ship_evidence_id`` the member's own bound ship evidence is used;
    with one, it MUST belong to the member's Attempt.  Integrity (size + digest
    recheck) is enforced by :func:`teamcraft.delivery.read_ship_diff`.
    """

    _role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or attempt_id is None or task_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no local-only delivery to diff")
    if ship_evidence_id is None:
        bound = delivery.load_ship_evidence(conn, attempt_id)
        if bound is None:
            raise RuntimeAdapterError(
                f"member {member!r} has no ship evidence to diff")
        ship_evidence_id = bound.id
    evidence = delivery.get_ship_evidence(conn, ship_evidence_id)
    if evidence.attempt_id != attempt_id:
        raise RuntimeAdapterError(
            f"ship evidence {ship_evidence_id!r} belongs to another Attempt;"
            f" member {member!r} may not read its diff")
    return delivery.read_ship_diff(conn, ship_evidence_id,
                                  artifact_root=artifact_root)


def decide_member_local_delivery(
    conn: TeamCraftConnection,
    member: str,
    *,
    decision: str,
    ship_evidence_id: str,
    commit_sha: str | None = None,
    branch: str | None = None,
    actor: str,
    reason: str,
    idempotency_key: str,
    lease: leader.Lease,
    run_git: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    """Explicitly accept or reject local-only delivery for one member (M4-04).

    The decision is bound to exactly one ship evidence that must belong to the
    member's Attempt and project; an ``accept`` must echo the exact commit and
    branch (enforced by Core) and is the ONLY path to DONE for a local-only
    Task.  A ``reject`` records the decision and leaves the Task VERIFYING so a
    fix arrives as a fresh bounded Attempt.  Stale/drifted evidence fails closed
    inside :func:`teamcraft.delivery.approve_local_delivery`.
    """

    _role, _read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no Attempt; nothing to accept or reject")
    evidence = delivery.get_ship_evidence(conn, ship_evidence_id)
    if evidence.attempt_id != attempt_id:
        raise RuntimeAdapterError(
            f"ship evidence {ship_evidence_id!r} belongs to another Attempt;"
            f" member {member!r} may not decide on it")
    approval = delivery.approve_local_delivery(
        conn, ship_evidence_id, decision=decision, commit_sha=commit_sha,
        branch=branch, actor=actor, reason=reason,
        idempotency_key=idempotency_key, lease=lease, run_git=run_git,
        clock=clock)
    return {"member": member, "decision": approval.decision,
            "task_status_after": approval.task_status_after,
            "approval": _delivery_approval_dto(approval)}


# ---------------------------------------------------------------------------
# M4-05 direct-PR member surface
# ---------------------------------------------------------------------------


def prepare_member_direct_pr(
    conn: TeamCraftConnection, member: str, *, idempotency_key: str,
    lease: leader.Lease, run_git: Any = None, run_gh: Any = None,
    which: Any = None, clock: Any = None,
) -> dict[str, Any]:
    role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or attempt_id is None:
        raise RuntimeAdapterError(f"member {member!r} has no writable Attempt")
    result = delivery.prepare_direct_pr(
        conn, attempt_id, idempotency_key=idempotency_key, lease=lease,
        run_git=run_git, run_gh=run_gh, which=which, clock=clock)
    return {"member": member, "role": role, "outcome": result.outcome,
            "blocked": result.blocked, "detail": result.detail,
            "ready": result.ready, "task_status": result.task_status,
            "pull_request": (_pr_evidence_dto(result.pr_evidence)
                             if result.pr_evidence is not None else None)}


def sync_member_direct_pr(
    conn: TeamCraftConnection, member: str, *, idempotency_key: str,
    lease: leader.Lease, run_gh: Any = None, which: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or task_id is None or attempt_id is None:
        raise RuntimeAdapterError(f"member {member!r} has no writable Attempt")
    result = delivery.sync_direct_pr(
        conn, task_id, idempotency_key=idempotency_key, lease=lease,
        run_gh=run_gh, which=which, clock=clock)
    if result.attempt_id != attempt_id:
        raise RuntimeAdapterError("direct-PR sync returned another member's Attempt")
    return {"member": member, "role": role, "outcome": result.outcome,
            "blocked": result.blocked, "detail": result.detail,
            "ready": result.ready, "task_status": result.task_status,
            "pull_request": (_pr_evidence_dto(result.pr_evidence)
                             if result.pr_evidence is not None else None)}


def decide_member_pr_merge(
    conn: TeamCraftConnection, member: str, *, pr_evidence_id: str,
    decision: str, pr_number: int | None, head_sha: str | None,
    base: str | None, actor: str, reason: str, idempotency_key: str,
    lease: leader.Lease, run_gh: Any = None, which: Any = None,
    clock: Any = None,
) -> dict[str, Any]:
    _role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and may not decide PR delivery")
    evidence = delivery.get_pr_evidence(conn, pr_evidence_id)
    if attempt_id is None or evidence.attempt_id != attempt_id:
        raise RuntimeAdapterError("PR evidence belongs to another member scope")
    approval = delivery.approve_direct_pr_merge(
        conn, evidence.id, decision=decision, pr_number=pr_number,
        head_sha=head_sha, base=base, actor=actor, reason=reason,
        idempotency_key=idempotency_key, lease=lease, run_gh=run_gh,
        which=which, clock=clock)
    return {"member": member, "approval": _pr_approval_dto(approval)}


def merge_member_direct_pr(
    conn: TeamCraftConnection, member: str, *, pr_evidence_id: str,
    idempotency_key: str, lease: leader.Lease, run_gh: Any = None,
    which: Any = None, clock: Any = None,
) -> dict[str, Any]:
    _role, read_only, _task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only:
        raise RuntimeAdapterError(
            f"member {member!r} is read-only and may not merge PR delivery")
    evidence = delivery.get_pr_evidence(conn, pr_evidence_id)
    if attempt_id is None or evidence.attempt_id != attempt_id:
        raise RuntimeAdapterError("PR evidence belongs to another member scope")
    merged = delivery.merge_direct_pr(
        conn, evidence.id, idempotency_key=idempotency_key, lease=lease,
        run_gh=run_gh, which=which, clock=clock)
    return {"member": member, "merge": _pr_merge_dto(merged)}


def reconcile_member_pr_effect(
    conn: TeamCraftConnection, member: str, command_id: str, *,
    lease: leader.Lease, actor: str, reason: str, run_git: Any = None,
    run_gh: Any = None, which: Any = None, clock: Any = None,
) -> dict[str, Any]:
    """Reconcile an uncertain prepare/merge Command within member scope."""

    _role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    if read_only or task_id is None or attempt_id is None:
        raise RuntimeAdapterError(
            f"member {member!r} has no writable direct-PR Attempt")
    command = command_core.get_command(conn, command_id)
    if command.kind not in (delivery.PR_PREPARE_COMMAND_KIND,
                            delivery.PR_MERGE_COMMAND_KIND):
        raise RuntimeAdapterError(
            f"command {command_id!r} is not a direct-PR effect Command")
    try:
        payload = json.loads(command.payload_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeAdapterError("direct-PR Command payload is malformed") from exc
    if (not isinstance(payload, dict) or payload.get("task_id") != task_id
            or payload.get("attempt_id") != attempt_id):
        raise RuntimeAdapterError(
            f"command {command_id!r} belongs to another member scope")
    if command.kind == delivery.PR_MERGE_COMMAND_KIND:
        result = delivery.reconcile_pr_merge(
            conn, command.id, lease=lease, actor=actor, reason=reason,
            run_gh=run_gh, clock=clock)
        evidence = result.get("merge_evidence")
        item = {"merge": _pr_merge_dto(evidence) if evidence is not None else None}
    else:
        result = delivery.reconcile_pr_receipt(
            conn, command.id, lease=lease, actor=actor, reason=reason,
            run_git=run_git, run_gh=run_gh, which=which, clock=clock)
        evidence = result.get("pr_evidence")
        item = {"pull_request": (_pr_evidence_dto(evidence)
                                 if evidence is not None else None)}
    item.update({"member": member, "resolution": result["resolution"],
                 "command": _command_summary(result["command"])})
    return item


def member_direct_pr_status(
    conn: TeamCraftConnection, member: str, *, live_gh: bool = True,
    run_gh: Any = None, which: Any = None,
) -> dict[str, Any]:
    role, read_only, task_id, attempt_id = _workspace_member_row(conn, member)
    empty = {"member": member, "role": role, "bound": False,
             "pull_request": None, "approval": None, "merge": None}
    if read_only or task_id is None or attempt_id is None:
        return empty
    pr = delivery.load_latest_pr_evidence(conn, task_id)
    if pr is None or pr.attempt_id != attempt_id:
        return dict(empty, bound=True)
    approval = delivery.load_pr_merge_approval(conn, pr.id)
    merged = delivery.load_pr_merge_evidence(conn, task_id)
    return {"member": member, "role": role, "bound": True,
            "pull_request": dict(_pr_evidence_dto(pr), **_freshness_dto(
                delivery.pr_evidence_is_current(
                    conn, pr, live_gh=live_gh, run_gh=run_gh, which=which))),
            "approval": (dict(_pr_approval_dto(approval), **_freshness_dto(
                delivery.pr_merge_approval_is_current(
                    conn, approval, live_gh=live_gh, run_gh=run_gh, which=which)))
                         if approval is not None else None),
            "merge": _pr_merge_dto(merged) if merged is not None else None}


# ---------------------------------------------------------------------------
# persistent stage commands (CEO gate C: claim BEFORE the external effect)
# ---------------------------------------------------------------------------

STAGE_SPLIT = "pane.split"
STAGE_START = "agent.start"
STAGE_PROMPT = "agent.prompt"


def latest_stage_command(conn: TeamCraftConnection, member: str,
                        stage: str) -> command_core.Command | None:
    row = conn.execute(
        "SELECT id FROM commands WHERE kind = ? AND"
        " json_extract(payload_json, '$.member') = ?"
        " ORDER BY requested_at DESC, id DESC LIMIT 1",
        (stage, member),
    ).fetchone()
    if row is None:
        return None
    return command_core.get_command(conn, str(row[0]))


def _active_brief_template(
    template_id: str, store_dir: str | Path | None = None
) -> templates.TaskBriefTemplate:
    """Resolve one template id from the project-local ACTIVE config store.

    ``store_dir`` makes the caller's project explicit (``launch --cwd`` MUST
    not silently read another directory's store); when omitted the historical
    ``resolve_store_dir()`` lookup is unchanged.

    This is deliberately a read-only lookup: the store is never imported,
    selected, or rolled back here.  Missing/invalid configuration fails closed
    with :class:`RuntimeAdapterError`; brief *value* problems stay
    :class:`ValidationError` so callers can tell "bad config" from "bad input"
    while both are refused before any brief row is written.
    """

    if store_dir is not None:
        directory = Path(store_dir).expanduser()
    else:
        directory = templates.resolve_store_dir()
    # Read-only guarantee: probe BEFORE constructing ConfigStore, whose
    # __init__ would otherwise create ``<store>/versions/`` under a missing
    # store.  A failed lookup must not leave a directory behind.
    if not directory.exists():
        raise RuntimeAdapterError(
            "no active template config: no template config store at"
            f" {str(directory)!r}; import one explicitly with"
            " `python -m teamcraft.templates import FILE`"
        )
    try:
        store = templates.ConfigStore(directory)
        document = store.active_document()
    except TeamCraftError as exc:
        raise RuntimeAdapterError(
            f"cannot load Task Brief template config: {exc}"
        ) from exc
    if document is None:
        raise RuntimeAdapterError(
            "no active template config; import one explicitly with"
            " `python -m teamcraft.templates import FILE`"
        )
    try:
        parsed = templates.parse_document(document)
    except TeamCraftError as exc:
        raise RuntimeAdapterError(
            f"active Task Brief template config is invalid: {exc}"
        ) from exc
    available = {template.id: template for template in parsed.templates}
    if template_id not in available:
        raise RuntimeAdapterError(
            f"template {template_id!r} is not in the active config;"
            f" available: {sorted(available)}"
        )
    return available[template_id]


def render_brief_template_text(
    template_id: str,
    values: Mapping[str, Any] | None = None,
    *,
    store_dir: str | Path | None = None,
) -> str:
    """Render one active template to inert text (no commands, no writes).

    Exposed for the CLI's pre-flight validation: launch can prove the template
    id and values are usable BEFORE reserving a member or touching Herdr.
    ``store_dir`` binds that check to the resolved project (``--cwd``) instead
    of whatever directory happens to be current.
    """

    template = _active_brief_template(template_id, store_dir)
    if values is not None:
        if not isinstance(values, Mapping):
            raise ValidationError(
                "brief values must be a mapping of placeholder to text")
        # Defense in depth beyond the data layer's ``{{``/``}}`` check: rendered
        # text is inert, so no value may carry ANY brace character and look
        # like placeholder or later-directive syntax to a reader.
        for key, value in values.items():
            if isinstance(value, str) and ("{" in value or "}" in value):
                raise ValidationError(
                    f"brief value {key!r} contains brace characters; values"
                    " are inert text and may not carry placeholder syntax")
    return templates.render_brief(template, values or {})


def prepare_attempt_brief(
    conn: TeamCraftConnection,
    member: str,
    *,
    brief_template: str | None = None,
    brief_values: Mapping[str, Any] | None = None,
    brief_store_dir: str | Path | None = None,
    clock: Any = None,
) -> briefs.AttemptBrief:
    """Create/read the full dispatch brief before a prompt Command is claimed.

    ``brief_template is None`` keeps the historical content byte-for-byte: the
    same object, the same ``json.dumps`` call, no extra keys.  An explicit
    template id appends one inert ``brief_text`` string to that same object and
    changes nothing else (ownership, read-only, allowed commands, task version
    and milestone bindings remain exactly as before).  ``brief_store_dir``
    binds rendering to the resolved project (``launch --cwd``) instead of the
    process's current directory.  Every template error is raised here, before
    :func:`briefs.create_attempt_brief`, so a refused template can never leave
    a half-written brief.
    """

    row = conn.execute("SELECT task_id, attempt_id, session_id, role, responsibility, ownership_json, read_only, task FROM members WHERE name=?", (member,)).fetchone()
    if row is None or row[0] is None or row[1] is None:
        raise RuntimeAdapterError("versioned prompt requires member Task and Attempt")
    task = domain.get_task(conn, str(row[0]))
    acceptance = json.loads(task.acceptance_json)
    milestones = ([{"id": f"acceptance-{i + 1}"} for i, _ in enumerate(acceptance)]
                  if isinstance(acceptance, list) and acceptance else [{"id": "final"}])
    content_object: dict[str, Any] = {"task": {"id": task.id, "title": task.title, "description": task.description,
        "acceptance": acceptance, "version": task.version}, "milestones": milestones,
        "attempt_id": str(row[1]), "session_id": row[2], "role": row[3],
        "responsibility": row[4], "ownership": json.loads(str(row[5])),
        "read_only": bool(row[6]), "assignment": row[7],
        "allowed_commands": "only project-approved commands; do not broaden ownership",
        "budget": "usage may be unknown (NULL), never report it as zero"}
    try:
        brief = briefs.get_attempt_brief(conn, str(row[1]))
        if domain.get_task(conn, brief.task_id).version != brief.task_version:
            raise RuntimeAdapterError("Task evidence version changed; version-bound prompt requires a new Attempt")
        return brief
    except Exception as exc:
        from .errors import NotFoundError
        if not isinstance(exc, NotFoundError): raise
    if brief_template is not None:
        # Explicit opt-in only; the historical no-template path above never
        # reaches this branch and therefore gains no keys and no I/O.
        content_object["brief_text"] = render_brief_template_text(
            brief_template, brief_values, store_dir=brief_store_dir,
        )
    content = json.dumps(content_object, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"))
    return briefs.create_attempt_brief(conn, str(row[1]), content=content, clock=clock)


def stage_claim(
    conn: TeamCraftConnection,
    *,
    team_id: str,
    member: str,
    stage: str,
    lease: leader.Lease,
    task_id: str | None = None,
    attempt_id: str | None = None,
    payload: dict[str, Any] | None = None,
    clock: Any = None,
) -> command_core.Command:
    """Submit + claim a stage command durably, BEFORE the Herdr effect.

    The idempotency key is deterministic per member/stage/sequence, so a
    crashed caller that replays the identical request converges onto the
    existing row (reused), while any differing replay is a loud conflict.
    A command already in ``running`` (claim survived the crash) is adopted
    as-is; the caller must then reconcile rather than re-execute blindly.
    Evidence binds the review 8.2-6 pairs (task_id+task_version,
    attempt_id+attempt_no) as required by :mod:`teamcraft.commands`.
    """

    payload = dict(payload or {})
    payload.setdefault("member", member)
    evidence: dict[str, Any] = {}
    member_row = conn.execute(
        "SELECT role, kind FROM members WHERE name = ?", (member,)
    ).fetchone()
    if member_row is not None and str(member_row[0]) == "ceo":
        row = conn.execute(
            "SELECT project_root FROM runtime_meta WHERE id = 1"
        ).fetchone()
        if row is None or attempt_id is None:
            raise RuntimeAdapterError(
                "NEEDS_HUMAN: CEO dispatch has no protocol-pinned Attempt"
            )
        attempt = domain.get_attempt(conn, attempt_id)
        _verify_member_protocol(
            {"project_root": str(row[0])},
            {"role": str(member_row[0]), "kind": str(member_row[1])}, attempt,
        )
    prompt_brief = None
    bound_worker = False
    if stage == STAGE_PROMPT:
        # Legacy callers may use a generic prompt command before they have
        # domain lineage.  Preserve that compatibility, but never pretend it
        # is a version-bound M2-03 delivery.
        if task_id is not None and attempt_id is not None:
        # The caller may pass the fully rendered legacy text; it is captured
        # once and thereafter cannot be silently replaced by a later task edit.
            try:
                prompt_brief = briefs.get_attempt_brief(conn, attempt_id)
                if (member_row and member_row[0] != "ceo"
                        and member_row[1] in harness_usage._WORKER_POLICIES):
                    try:
                        content = json.loads(prompt_brief.content)
                    except ValueError:
                        content = None
                    bound_worker = isinstance(content, dict) and bool(content.get("session_id"))
            except Exception as exc:
                from .errors import NotFoundError
                if not isinstance(exc, NotFoundError): raise
                content = payload.pop("brief_content", None) or str(payload.get("prompt_text", ""))
                if not content: content = f"Task {task_id}; member {member}; assignment is recorded in runtime state."
                prompt_brief = briefs.create_attempt_brief(conn, attempt_id, content=content, clock=clock)
            payload["attempt_id"] = attempt_id
            payload["task_version"] = prompt_brief.task_version
            payload["brief_version"] = prompt_brief.brief_version
            payload["brief_digest"] = prompt_brief.brief_digest
            payload["evidence_version"] = prompt_brief.task_version
    if task_id is not None:
        evidence["task_id"] = task_id
        evidence["task_version"] = domain.get_task(conn, task_id).version
    if attempt_id is not None:
        attempt = domain.get_attempt(conn, attempt_id)
        evidence["attempt_id"] = attempt_id
        evidence["attempt_no"] = attempt.attempt_no
    if prompt_brief is not None:
        evidence["digest"] = prompt_brief.brief_digest
        if evidence["task_version"] != prompt_brief.task_version:
            raise RuntimeAdapterError("Task evidence version changed; refusing stale Brief prompt")
    with _tx(conn):
        project_id = _project_id_for_member(conn, member, task_id)
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        if bound_worker and conn.execute(
                "SELECT 1 FROM prompt_deliveries WHERE attempt_id=? "
                "AND state IN ('submitted','acknowledged','sending','unknown')",
                (attempt_id,)).fetchone():
            raise RuntimeAdapterError("existing worker prompt requires inspection")
        prior = conn.execute(
            "SELECT COUNT(*) FROM commands WHERE kind = ? AND"
            " json_extract(payload_json, '$.member') = ?",
            (stage, member),
        ).fetchone()
        seq = int(prior[0]) + 1
        key = f"{team_id}:{member}:{stage}:{seq}"
        submission = command_core.submit_command(
            conn,
            idempotency_key=key, kind=stage,
            payload_json=json.dumps(payload, ensure_ascii=False,
                                   sort_keys=True),
            evidence_json=json.dumps(evidence, sort_keys=True),
            clock=clock,
        )
        command = submission.command
        if command.state == "pending":
            command = command_core.claim_command(conn, command.id, clock=clock)
        if prompt_brief is not None:
            session = conn.execute("SELECT session_id FROM members WHERE name=?", (member,)).fetchone()
            conn.execute("INSERT INTO prompt_deliveries (command_id, attempt_id, session_id, task_version, brief_version, brief_digest, evidence_version, state, updated_at, note) VALUES (?, ?, ?, ?, ?, ?, ?, 'sending', ?, NULL)",
                (command.id, attempt_id, None if session is None else session[0], prompt_brief.task_version,
                 prompt_brief.brief_version, prompt_brief.brief_digest, prompt_brief.task_version,
                 _utc_iso(clock)))
            if bound_worker:
                try:
                    binding = harness_usage._worker_binding(conn, project_id, attempt)
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
                    raise RuntimeAdapterError("worker prompt binding mismatch") from exc
                if binding.payload["command_id"] != command.id:
                    raise RuntimeAdapterError("worker prompt is no longer current")
                live = leader.current_lease(conn, lease.scope, clock=clock)
                if live is None or datetime.fromisoformat(live.expires_at) < binding.expires:
                    raise RuntimeAdapterError("project lease too short for worker observation")
                _append_worker_native(conn, project_id, attempt, binding, "member.native_window",
                                      clock, expires_at=harness_usage._iso(binding.expires))
        return command


def _append_worker_native(conn, project_id, attempt, binding, kind, clock, **extra):
    payload = {**binding.payload, **extra}
    events.append_event_idempotent(
        conn, kind, project_id=project_id, task_id=attempt.task_id, attempt_id=attempt.id,
        event_id=harness_usage._native_key(kind, payload),
        payload_json=harness_usage._canonical(payload), clock=clock)


def record_worker_native(
    conn: TeamCraftConnection, project_id: str, *, attempt_id: str, command_id: str,
    agent: dict[str, Any] | None, outcome: str, lease: leader.Lease,
    clock: Clock | None = None,
) -> str:
    """Fence the live observation independently of the committed transport."""
    if outcome not in ("verified", "missing", "conflict"):
        raise ValidationError("invalid worker observation")
    with _storage.transaction(conn, immediate=True):
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        attempt = domain.get_attempt(conn, attempt_id)
        if domain.get_task(conn, attempt.task_id).project_id != project_id:
            raise RuntimeAdapterError("worker project mismatch")
        if harness_usage._final(conn, project_id, attempt,
                                "evt-ucf-" + harness_usage._digest(attempt_id)[:40]):
            return "sealed"
        try:
            binding = harness_usage._worker_binding(conn, project_id, attempt)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, NotFoundError):
            return "missing"
        base = binding.payload
        if base["command_id"] != command_id or not binding.submitted:
            return "missing"
        prior, previous = harness_usage._worker_evidence_at(
            conn, project_id, attempt, clock=clock, binding=binding)
        if (base["harness"] in harness_usage._POST_SUBMIT_NATIVE_HARNESSES
                and prior in ("absent", "missing")):
            return "missing"
        if prior == "absent" and binding.reconciled:
            return "missing"
        if prior == "conflict":
            return "conflict"
        if outcome == "missing":
            return "missing"
        if outcome == "verified":
            live = agent if isinstance(agent, dict) else {}
            obj = live.get("agent_session")
            try:
                worker_kind = base["harness"]
                clean = harness_usage._worker_session_fields(obj, worker_kind)
            except ValueError:
                clean = {}
            native = harness_usage._native(clean)
            if (any(live.get(k) != base[k] for k in ("pane_id", "terminal_id"))
                    or live.get("name") != base["member"] or live.get("agent") != worker_kind
                    or not harness_usage._worker_value_matches(conn, binding, native)
                    or (previous and previous != native)):
                outcome = "conflict"
            elif prior != "verified":
                changed = conn.execute(
                    """UPDATE members SET agent_session_json=?
                       WHERE name=? AND attempt_id=? AND session_id=? AND pane_id=?
                         AND terminal_id=? AND agent_session_json IS ?""",
                    (harness_usage._canonical(clean), base["member"], attempt_id, base["session_id"],
                     base["pane_id"], base["terminal_id"], binding.member_json))
                if changed.rowcount != 1:
                    raise RuntimeAdapterError("worker binding changed")
                _append_worker_native(conn, project_id, attempt, binding, "member.native_verified",
                                      clock, native_session_id=native, source=obj.get("source"))
        if outcome == "conflict":
            _append_worker_native(conn, project_id, attempt, binding, "member.native_conflict",
                                  clock, reason_code="ambiguous_session")
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        requested = conn.execute(
            "SELECT 1 FROM events WHERE kind='usage.collection_requested' AND attempt_id=?",
            (attempt_id,)).fetchone()
    if requested:
        # A raced terminal report may already have skipped this pending request.
        # Collection has its own transaction and scheduler retry path.
        try:
            harness_usage.collect_terminal_usage(
                conn, project_id, attempt_id, sessions_root=harness_usage.default_sessions_root(),
                clock=clock)
        except (TeamCraftError, OSError, sqlite3.Error):
            pass
    return outcome


def record_prompt_delivery(conn: TeamCraftConnection, command_id: str, state: str, *,
                           note: str | None = None, clock: Any = None) -> bool:
    """Record delivery facts separately from generic Command execution state.

    Herdr currently exposes no authenticated target-session receipt.  Callers
    may therefore record ``submitted`` or ``unknown`` but cannot manufacture
    ``acknowledged`` from an idle/done observation or a prompt return.
    """
    if state not in {"pending", "sending", "submitted", "acknowledged", "unknown"}:
        raise ValidationError("unknown prompt delivery state")
    if state == "acknowledged":
        raise ValidationError("Herdr has no verified prompt acknowledgement capability")
    with _tx(conn):
        row = conn.execute("SELECT state FROM prompt_deliveries WHERE command_id=?", (command_id,)).fetchone()
        if row is None:
            return False  # legacy/generic prompt has no versioned delivery row
        old = str(row[0])
        if old in {"submitted", "unknown", "acknowledged"} and old != state:
            raise RuntimeAdapterError("terminal/ambiguous prompt delivery requires reconciliation")
        conn.execute("UPDATE prompt_deliveries SET state=?, updated_at=?, note=? WHERE command_id=?", (state, _utc_iso(clock), note, command_id))
    return True


def recheck_prompt_binding(conn: TeamCraftConnection, command_id: str) -> None:
    """Fail closed immediately before Herdr prompt I/O on stale evidence."""
    row = conn.execute("SELECT c.payload_json, c.evidence_json, p.attempt_id, p.task_version, p.brief_digest, p.state FROM commands c JOIN prompt_deliveries p ON p.command_id=c.id WHERE c.id=?", (command_id,)).fetchone()
    if row is None:
        return  # legacy prompt command has no M2-03 binding
    try:
        payload, evidence = json.loads(str(row[0])), json.loads(str(row[1]))
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeAdapterError("prompt command binding is corrupt") from exc
    brief = briefs.get_attempt_brief(conn, str(row[2]))
    task = domain.get_task(conn, brief.task_id)
    rendered = payload.get("rendered_prompt_sha256")
    prompt_hash = payload.get("prompt_sha256")
    content = payload.get("brief_content")
    content_hash = (hashlib.sha256(content.encode("utf-8")).hexdigest()
                    if isinstance(content, str) else None)
    valid = (str(row[5]) == "sending" and task.version == brief.task_version == int(row[3])
             and brief.brief_digest == str(row[4]) == evidence.get("digest")
             and payload.get("task_version") == brief.task_version
             and payload.get("brief_digest") == brief.brief_digest
             and content_hash == prompt_hash == rendered)
    if not valid:
        raise RuntimeAdapterError("prompt Brief/Task binding is stale; reconcile instead of sending")


def stage_confirm(
    conn: TeamCraftConnection,
    command_id: str,
    *,
    lease: leader.Lease,
    evidence: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    clock: Any = None,
) -> command_core.Command:
    """Commit success for a claimed stage command — requires a live lease.

    A stale leader raises :class:`leader.StaleLeaderError` and NOTHING is
    committed as success; the caller must record UNKNOWN instead (the
    external effect's real outcome is then decided by reconciliation).
    ``evidence`` (what was observed to prove success) rides inside the
    durable ``result_json`` because command evidence is bound at submit time.
    """

    payload = {"result": result or {}, "evidence": evidence or {}}
    with _tx(conn):
        project_id = _project_id_for_command(conn, command_id)
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        return command_core.confirm_command(
            conn, command_id,
            result_json=json.dumps(payload, ensure_ascii=False,
                                  sort_keys=True, default=str),
            clock=clock,
        )


def stage_unknown(
    conn: TeamCraftConnection, command_id: str, *, note: str,
    evidence: dict[str, Any] | None = None, clock: Any = None,
) -> command_core.Command:
    """Record a fail-safe UNKNOWN outcome (always permitted, lease or not)."""

    audit = note if not evidence else f"{note} | evidence={json.dumps(evidence, sort_keys=True, default=str)}"
    with _tx(conn):
        return command_core.mark_command_unknown(
            conn, command_id, note=audit, clock=clock,
        )


def stage_reconcile(
    conn: TeamCraftConnection, command_id: str, *, lease: leader.Lease,
    evidence: dict[str, Any], resolved_ok: bool, note: str,
    clock: Any = None,
) -> command_core.Command:
    """Close a ``running``/``unknown`` command from inspected external facts.

    Reconciliation commits an AUTHORITATIVE outcome (``confirmed`` = the facts
    prove the effect happened; ``expired`` = they prove it did not), so it
    requires the live leader lease exactly like ``stage_confirm`` (CEO gate D,
    M1-07 review follow-up): a stale or expired leader can never commit
    reconciliation either.  Recording ambiguity via :func:`stage_unknown`
    remains always permitted.  UNKNOWN never auto-retries: reconciliation
    records, it does not re-dispatch.
    """

    audit = f"{note} | evidence={json.dumps(evidence, sort_keys=True, default=str)}"
    with _tx(conn):
        project_id = _project_id_for_command(conn, command_id)
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        if resolved_ok:
            return command_core.reconcile_command(
                conn, command_id, outcome="confirmed", note=audit,
                result_json=json.dumps(
                    {"reconciled": True, "evidence": evidence},
                    sort_keys=True, default=str,
                ),
                clock=clock,
            )
        return command_core.reconcile_command(
            conn, command_id, outcome="expired", note=audit, clock=clock,
        )


def reconcile_submitted_prompt(
    conn: TeamCraftConnection,
    command_id: str,
    *,
    member: str,
    lease: leader.Lease,
    actor: str,
    reason: str,
    clock: Any = None,
) -> command_core.Command:
    """Confirm an unresolved Prompt Command from its durable delivery fact.

    This reconciliation is deliberately narrower than generic stage
    reconciliation: the exact Command must be the member's latest
    ``agent.prompt`` Command and its version-bound delivery row must already
    be terminal ``submitted``.  It settles transport only.  CEO initialization
    and native Session binding are not modified, so the Scheduler gate remains
    closed while M2-08 identity is UNKNOWN.
    """
    if not isinstance(member, str) or not member:
        raise ValidationError("prompt reconciliation requires a member")
    if not isinstance(actor, str) or not actor.strip():
        raise ValidationError("prompt reconciliation requires an actor")
    if not isinstance(reason, str) or not reason.strip():
        raise ValidationError("prompt reconciliation requires a reason")
    evidence = {
        "actor": actor.strip(),
        "reason": reason.strip(),
        "durable_delivery_state": "submitted",
        "initialization_changed": False,
    }
    with _tx(conn):
        project_id = _project_id_for_command(conn, command_id)
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        command = command_core.get_command(conn, command_id)
        latest = latest_stage_command(conn, member, STAGE_PROMPT)
        try:
            payload = json.loads(command.payload_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeAdapterError("prompt Command payload is corrupt") from exc
        delivery = conn.execute(
            "SELECT state, note FROM prompt_deliveries WHERE command_id=?",
            (command_id,),
        ).fetchone()
        if (command.kind != STAGE_PROMPT or payload.get("member") != member
                or latest is None or latest.id != command_id):
            raise RuntimeAdapterError(
                "prompt reconciliation requires the member's latest agent.prompt Command"
            )
        if delivery is None or str(delivery[0]) != "submitted":
            raise RuntimeAdapterError(
                "prompt reconciliation requires durable submitted delivery evidence"
            )
        if command.state == "confirmed":
            return command
        if command.state not in {"running", "unknown"}:
            raise RuntimeAdapterError(
                f"prompt Command in state {command.state!r} cannot be reconciled as submitted"
            )
        audit = (
            "durable prompt delivery proves transport submission; CEO native "
            f"Session initialization remains independent | evidence={json.dumps(evidence, sort_keys=True)}"
        )
        return command_core.reconcile_command(
            conn, command_id, outcome="confirmed", note=audit,
            result_json=json.dumps(
                {"reconciled": True, "transport": "submitted", "evidence": evidence},
                sort_keys=True,
            ),
            clock=clock,
        )


def claim_recovery_action(conn: TeamCraftConnection, command_id: str, *, lease: leader.Lease, clock: Any = None) -> command_core.Command:
    """Fenced claim for a recovery Command; CLI must not claim it directly."""
    with _tx(conn):
        leader.require_project_lease(conn, lease, _project_id_for_command(conn, command_id), clock=clock)
        return command_core.claim_command(conn, command_id, clock=clock)


def confirm_recovery_action(conn: TeamCraftConnection, command_id: str, *, lease: leader.Lease, result: dict[str, Any], clock: Any = None) -> command_core.Command:
    with _tx(conn):
        leader.require_project_lease(conn, lease, _project_id_for_command(conn, command_id), clock=clock)
        return command_core.confirm_command(conn, command_id, result_json=json.dumps(result, sort_keys=True), clock=clock)


def unknown_recovery_action(conn: TeamCraftConnection, command_id: str, *, note: str, clock: Any = None) -> command_core.Command:
    return stage_unknown(conn, command_id, note=note, clock=clock)


# ---------------------------------------------------------------------------
# agy operational recovery hardening: explicit, fail-closed conversation restart
# ---------------------------------------------------------------------------


def prepare_agy_restart(
    conn: TeamCraftConnection,
    member: str,
) -> dict[str, Any]:
    """Validate all durable preconditions for an opt-in ``agy`` restart.

    Pure read-only inspection (no writes, no Herdr I/O).  Refuses non-``agy``
    members, CEOs, terminal members/Attempts, missing/invalid/conflicting or
    shared native conversation IDs, unresolved stage commands or prompt
    deliveries, cloud-reserved Attempts, unclear workspace/ownership bindings,
    and unsafe/ambiguous ``agent_args``.
    """
    view = team_view(conn)
    if view is None:
        raise RuntimeAdapterError("no team runtime recorded; refusing --restart")
    record = view["members"].get(member)
    if record is None:
        raise RuntimeAdapterError(f"member {member!r} is not recorded")
    kind = str(record.get("kind") or "")
    if kind != harness_usage.HARNESS_AGY:
        raise RuntimeAdapterError(
            f"--restart is only supported for agy members (got {kind!r})"
        )
    if record.get("role") == "ceo":
        raise RuntimeAdapterError(
            "--restart is not supported for CEO members; CEO terminal identity"
            " is pinned by initialization"
        )
    phase = str(record.get("phase") or "")
    if phase in TERMINAL_PHASES:
        raise RuntimeAdapterError(
            f"member {member!r} is already {phase}; refusing --restart"
        )

    task_id = record.get("task_id")
    attempt_id = record.get("attempt_id")
    session_id = record.get("session_id")
    pane_id = record.get("pane_id")
    terminal_id = record.get("terminal_id")
    if not all(isinstance(v, str) and v for v in (
        task_id, attempt_id, session_id, pane_id, terminal_id,
    )):
        raise RuntimeAdapterError(
            f"member {member!r} has incomplete recorded identity; refusing --restart"
        )

    project_root = str(view["project_root"])
    project_id = project_id_for_root(conn, project_root)
    if project_id is None:
        raise RuntimeAdapterError(
            f"runtime project is missing for {project_root!r}; refusing --restart"
        )
    task = domain.get_task(conn, task_id)
    if task.project_id != project_id:
        raise RuntimeAdapterError(
            f"member {member!r} Task belongs to another project; refusing --restart"
        )
    attempt = domain.get_attempt(conn, attempt_id)
    if attempt.task_id != task_id:
        raise RuntimeAdapterError(
            f"member {member!r} Attempt does not belong to its Task; refusing --restart"
        )
    if attempt.status in domain.TERMINAL_ATTEMPT_STATUSES:
        raise RuntimeAdapterError(
            f"member {member!r} Attempt is already terminal ({attempt.status});"
            " refusing --restart"
        )
    session = domain.get_session(conn, session_id)
    if session.attempt_id != attempt_id or session.backend != harness_usage.HARNESS_AGY:
        raise RuntimeAdapterError(
            f"member {member!r} Session binding does not match Attempt/agy;"
            " refusing --restart"
        )
    if session.pane_id != pane_id:
        raise RuntimeAdapterError(
            f"member {member!r} recorded Session pane_id differs from member pane_id;"
            " refusing --restart"
        )

    try:
        clean_session = harness_usage._worker_session_fields(
            record.get("agent_session"), kind=harness_usage.HARNESS_AGY,
        )
    except ValueError as exc:
        raise RuntimeAdapterError(
            f"member {member!r} has no valid recorded agy native conversation id;"
            " refusing --restart"
        ) from exc
    native_id = clean_session.get("value")
    if (
        not isinstance(native_id, str)
        or not harness_usage.valid_native(harness_usage.HARNESS_AGY, native_id)
        or native_id.startswith("-")
        or "\x00" in native_id
        or native_id in (session_id, pane_id, terminal_id)
    ):
        raise RuntimeAdapterError(
            f"member {member!r} native conversation id is invalid; refusing --restart"
        )
    if session.native_session_id is not None and session.native_session_id != native_id:
        raise RuntimeAdapterError(
            f"member {member!r} native conversation id conflicts with Session"
            " binding; refusing --restart"
        )

    if conn.execute(
        "SELECT 1 FROM events WHERE attempt_id = ? AND kind = 'member.native_conflict' LIMIT 1",
        (attempt_id,),
    ).fetchone() is not None:
        raise RuntimeAdapterError(
            f"member {member!r} has a recorded native session conflict;"
            " refusing --restart"
        )
    for (raw_payload,) in conn.execute(
        "SELECT payload_json FROM events WHERE attempt_id = ?"
        " AND kind = 'member.native_verified'",
        (attempt_id,),
    ):
        try:
            verified_payload = json.loads(str(raw_payload))
        except (TypeError, json.JSONDecodeError) as exc:
            raise RuntimeAdapterError(
                f"member {member!r} has malformed native_verified evidence;"
                " refusing --restart"
            ) from exc
        if (
            not isinstance(verified_payload, dict)
            or verified_payload.get("native_session_id") != native_id
        ):
            raise RuntimeAdapterError(
                f"member {member!r} native conversation id conflicts with"
                " verified native evidence; refusing --restart"
            )

    if harness_usage._shared_native(
        conn, harness_usage.HARNESS_AGY, native_id, session_id, attempt_id,
    ):
        raise RuntimeAdapterError(
            f"recorded agy native conversation id {native_id!r} is shared with"
            " another Session or Attempt; refusing --restart"
        )

    if conn.execute(
        "SELECT 1 FROM events WHERE attempt_id = ? AND kind = 'scheduler.cloud_reserved' LIMIT 1",
        (attempt_id,),
    ).fetchone() is not None:
        raise RuntimeAdapterError(
            f"member {member!r} belongs to a reserved cloud Attempt;"
            " refusing --restart"
        )

    for stage in (STAGE_SPLIT, STAGE_START, STAGE_PROMPT):
        latest_cmd = latest_stage_command(conn, member, stage)
        if latest_cmd is not None and latest_cmd.state in ("running", "unknown"):
            raise RuntimeAdapterError(
                f"member {member!r} has an unresolved {stage} command"
                f" ({latest_cmd.state}); inspect and reconcile before --restart"
            )

    delivery_states = [
        str(row[0]) for row in conn.execute(
            "SELECT state FROM prompt_deliveries WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchall()
    ]
    if any(state in ("sending", "unknown") for state in delivery_states):
        raise RuntimeAdapterError(
            f"member {member!r} has an unresolved prompt delivery;"
            " inspect and reconcile before --restart"
        )
    prompt_submitted = (
        phase == "prompt_submitted"
        or any(state in ("submitted", "acknowledged") for state in delivery_states)
    )

    # Clear workspace and ownership verification.
    cwd = record.get("cwd")
    if not isinstance(cwd, str) or not cwd or "\x00" in cwd:
        raise RuntimeAdapterError(
            f"member {member!r} has an invalid recorded cwd; refusing --restart"
        )
    cwd_path = Path(cwd)
    if not cwd_path.is_absolute() or ".." in cwd_path.parts or not cwd_path.is_dir():
        raise RuntimeAdapterError(
            f"member {member!r} recorded workspace {cwd!r} is unavailable or"
            " unsafe; refusing --restart"
        )
    try:
        recorded_ownership = json.loads(task.ownership_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeAdapterError(
            f"Task {task_id!r} has invalid ownership_json; refusing --restart"
        ) from exc
    desired_ownership = record.get("ownership")
    for label, claims in (("Task", recorded_ownership), ("member", desired_ownership)):
        if (
            not isinstance(claims, list)
            or any(not isinstance(c, str) or not c for c in claims)
            or len(set(claims)) != len(claims)
        ):
            raise RuntimeAdapterError(
                f"{label} ownership claims are invalid; refusing --restart"
            )
    if set(recorded_ownership) != set(desired_ownership):
        raise RuntimeAdapterError(
            f"member {member!r} ownership differs from Task {task_id!r};"
            " refusing --restart"
        )
    if record.get("read_only"):
        if cwd != project_root:
            raise RuntimeAdapterError(
                f"read-only member {member!r} cwd differs from project root;"
                " refusing --restart"
            )
    else:
        wt_state = worktrees.lifecycle_state(conn, attempt_id)
        if wt_state is not None:
            if wt_state == "cleaned":
                raise RuntimeAdapterError(
                    f"member {member!r} worktree is already cleaned; refusing --restart"
                )
            alloc = worktrees.require_allocation(conn, attempt_id)
            if alloc.task_id != task_id or alloc.worktree_path != cwd:
                raise RuntimeAdapterError(
                    f"member {member!r} cwd does not match its allocated"
                    " worktree; refusing --restart"
                )
        elif cwd != project_root:
            raise RuntimeAdapterError(
                f"member {member!r} cwd has no matching worktree allocation"
                " and differs from project root; refusing --restart"
            )
        if attempt.worktree_path is not None and attempt.worktree_path != cwd:
            raise RuntimeAdapterError(
                f"member {member!r} cwd does not match recorded Attempt"
                " worktree_path; refusing --restart"
            )
        if cwd != project_root:
            shared_ws = conn.execute(
                "SELECT name FROM members WHERE name <> ? AND cwd = ?"
                " AND phase NOT IN ('completed', 'released') LIMIT 1",
                (member, cwd),
            ).fetchone()
            if shared_ws is not None:
                raise RuntimeAdapterError(
                    f"workspace {cwd!r} is shared with active member"
                    f" {shared_ws[0]!r}; refusing --restart"
                )

    # Strict argv / model validation derived from recorded launch args.
    recorded_args = record.get("agent_args", [])
    if (
        not isinstance(recorded_args, list)
        or any(not isinstance(arg, str) or "\x00" in arg for arg in recorded_args)
    ):
        raise RuntimeAdapterError(
            f"member {member!r} has malformed agent_args; refusing --restart"
        )
    try:
        derived_model = harness_usage._agy_model_from_args(recorded_args)
    except ValueError as exc:
        raise RuntimeAdapterError(
            f"member {member!r} recorded agy agent_args are unsafe or"
            f" ambiguous for --restart: {exc}"
        ) from exc

    for (raw_route,) in conn.execute(
        "SELECT payload_json FROM events WHERE attempt_id = ?"
        " AND kind IN ('route.decided', 'attempt.capability_snapshot',"
        " 'escalation.cloud_decision')",
        (attempt_id,),
    ):
        try:
            route_payload = json.loads(str(raw_route))
            selection = route_payload["selection"]
        except (TypeError, KeyError, json.JSONDecodeError) as exc:
            raise RuntimeAdapterError(
                f"member {member!r} has malformed route evidence; refusing --restart"
            ) from exc
        if (
            not isinstance(selection, dict)
            or selection.get("harness") != harness_usage.HARNESS_AGY
            or derived_model != selection.get("model")
        ):
            raise RuntimeAdapterError(
                f"member {member!r} recorded agy model conflicts with frozen"
                " route selection; refusing --restart"
            )

    restart_args = ["--conversation", native_id]
    if derived_model is not None:
        restart_args.extend(["--model", derived_model])
    if "--no-server" in recorded_args:
        restart_args.append("--no-server")

    return {
        "member": member,
        "project_id": project_id,
        "team_id": str(view["team_id"]),
        "task_id": task_id,
        "attempt_id": attempt_id,
        "session_id": session_id,
        "previous_pane_id": pane_id,
        "previous_terminal_id": terminal_id,
        "native_session_id": native_id,
        "agent_session": clean_session,
        "model": derived_model,
        "restart_args": restart_args,
        "cwd": cwd,
        "prior_phase": phase,
        "prompt_submitted": prompt_submitted,
    }


def commit_agy_restart(
    conn: TeamCraftConnection,
    *,
    name: str,
    previous_pane_id: str,
    previous_terminal_id: str,
    new_pane_id: str,
    new_terminal_id: str,
    from_pane_id: str | None,
    direction: str | None,
    native_session_id: str,
    agent_session: dict[str, Any],
    live_state: str,
    split_command_id: str,
    start_command_id: str,
    restart_args: Sequence[str],
    prior_phase: str,
    prompt_submitted: bool,
    extra_evidence: dict[str, Any] | None = None,
    lease: leader.Lease,
    clock: Any = None,
) -> dict[str, Any]:
    """Atomically commit a verified ``agy`` replacement pane/agent restart.

    Requires a live project leader lease.  Confirms the restart ``agent.start``
    command, updates ``sessions.pane_id`` / ``native_session_id`` / ``state``
    and ``members`` pane/terminal/session facts (preserving original
    ``agent_args_json``), and appends a durable ``member.agy_restarted`` event
    in ONE ``BEGIN IMMEDIATE`` transaction.
    """
    if not isinstance(new_pane_id, str) or not new_pane_id:
        raise ValidationError("new_pane_id must be a non-empty string")
    if not isinstance(new_terminal_id, str) or not new_terminal_id:
        raise ValidationError("new_terminal_id must be a non-empty string")
    try:
        clean_session = harness_usage._worker_session_fields(
            agent_session, kind=harness_usage.HARNESS_AGY,
        )
    except ValueError as exc:
        raise RuntimeAdapterError(
            "restarted agy agent_session is invalid; refusing to commit"
        ) from exc
    if (
        clean_session.get("value") != native_session_id
        or not harness_usage.valid_native(harness_usage.HARNESS_AGY, native_session_id)
    ):
        raise RuntimeAdapterError(
            "restarted agy native conversation id does not match recorded identity"
        )

    with _tx(conn) if conn.in_transaction else storage.transaction(conn, clock=clock):
        view = team_view(conn)
        if view is None or name not in view["members"]:
            raise RuntimeAdapterError(f"member {name!r} disappeared during agy restart")
        member = view["members"][name]
        project_id = _project_id_for_member(conn, name, member.get("task_id"))
        leader.require_project_lease(conn, lease, project_id, clock=clock)

        if member.get("kind") != harness_usage.HARNESS_AGY or member.get("role") == "ceo":
            raise RuntimeAdapterError(
                f"member {name!r} is not eligible for agy restart commit"
            )
        if str(member.get("phase") or "") in TERMINAL_PHASES:
            raise RuntimeAdapterError(
                f"member {name!r} became terminal during agy restart"
            )
        task_id = member.get("task_id")
        attempt_id = member.get("attempt_id")
        session_id = member.get("session_id")
        if (
            not all(isinstance(v, str) and v for v in (task_id, attempt_id, session_id))
            or member.get("pane_id") != previous_pane_id
            or member.get("terminal_id") != previous_terminal_id
        ):
            raise RuntimeAdapterError(
                f"member {name!r} identity drifted during agy restart; refusing to commit"
            )
        if native_session_id in (session_id, new_pane_id, new_terminal_id):
            raise RuntimeAdapterError(
                "restarted agy native conversation id collides with runtime coordinates"
            )
        if harness_usage._shared_native(
            conn, harness_usage.HARNESS_AGY, native_session_id, session_id, attempt_id,
        ):
            raise RuntimeAdapterError(
                "restarted agy native conversation id became shared; refusing to commit"
            )

        evidence = {
            "pane_id": new_pane_id,
            "terminal_id": new_terminal_id,
            "agent_session": clean_session,
            "restart": True,
            "previous_pane_id": previous_pane_id,
            "previous_terminal_id": previous_terminal_id,
            **(extra_evidence or {}),
        }
        stage_confirm(
            conn, start_command_id, lease=lease, evidence=evidence, clock=clock,
        )

        session_state = _LIVE_TO_SESSION.get(str(live_state), "unknown")
        updated_session = conn.execute(
            "UPDATE sessions SET pane_id = ?, native_session_id = ?, state = ?,"
            " last_observed_at = ?"
            " WHERE id = ? AND attempt_id = ? AND backend = ?"
            " AND pane_id = ? AND (native_session_id IS NULL OR native_session_id = ?)",
            (
                new_pane_id, native_session_id, session_state, _utc_iso(clock),
                session_id, attempt_id, harness_usage.HARNESS_AGY,
                previous_pane_id, native_session_id,
            ),
        )
        if updated_session.rowcount != 1:
            raise RuntimeAdapterError(
                f"Session {session_id!r} binding changed during agy restart;"
                " refusing to commit"
            )

        next_phase = "prompt_submitted" if prompt_submitted else "agent_started"
        prompt_delivered = 1 if (
            prompt_submitted or member.get("prompt_may_have_been_delivered")
        ) else 0
        now_int = int(time.time())
        updated_member = conn.execute(
            "UPDATE members SET pane_id = ?, terminal_id = ?, from_pane_id = ?,"
            " direction = ?, agent_session_json = ?, phase = ?,"
            " prompt_may_have_been_delivered = ?, live_state = ?, error = NULL,"
            " updated_at = ?"
            " WHERE name = ? AND pane_id = ? AND terminal_id = ?",
            (
                new_pane_id, new_terminal_id,
                from_pane_id if from_pane_id is not None else member.get("from_pane_id"),
                direction if direction is not None else member.get("direction"),
                json.dumps(clean_session, sort_keys=True),
                next_phase, prompt_delivered, live_state, now_int,
                name, previous_pane_id, previous_terminal_id,
            ),
        )
        if updated_member.rowcount != 1:
            raise RuntimeAdapterError(
                f"member {name!r} changed concurrently during agy restart;"
                " refusing to commit"
            )

        restart_payload = {
            "member": name,
            "harness": harness_usage.HARNESS_AGY,
            "session_id": session_id,
            "native_session_id": native_session_id,
            "previous_pane_id": previous_pane_id,
            "previous_terminal_id": previous_terminal_id,
            "pane_id": new_pane_id,
            "terminal_id": new_terminal_id,
            "split_command_id": split_command_id,
            "start_command_id": start_command_id,
            "restart_args": list(restart_args),
            "prior_phase": prior_phase,
            "phase": next_phase,
            "prompt_replayed": False,
        }
        append_event(
            conn, "member.agy_restarted",
            project_id=project_id,
            task_id=task_id,
            attempt_id=attempt_id,
            payload_json=json.dumps(
                restart_payload, ensure_ascii=False, sort_keys=True,
            ),
            clock=clock,
        )
        append_event(
            conn, f"member.{next_phase}",
            project_id=project_id,
            task_id=task_id,
            attempt_id=attempt_id,
            payload_json=json.dumps(
                {
                    "member": name,
                    "phase": next_phase,
                    "pane_id": new_pane_id,
                    "terminal_id": new_terminal_id,
                    "live_state": live_state,
                    "error": None,
                    "restarted": True,
                },
                ensure_ascii=False, sort_keys=True,
            ),
            clock=clock,
        )
        refreshed = team_view(conn)
        assert refreshed is not None
        return refreshed["members"][name]


# ---------------------------------------------------------------------------
# Member lifecycle closing loop (Scout report accept & unoccupied task cancel)
# ---------------------------------------------------------------------------

KIND_TASK_CANCEL_APPLIED = "task.cancel.applied"
_OCCUPYING_ATTEMPT_STATUSES = ("created", "starting", "active", "unknown")


def _require_non_blank(value: Any, field: str, *, max_bytes: int = 1024) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} is required and must not be blank")
    cleaned = value.strip()
    if len(cleaned.encode("utf-8")) > max_bytes:
        raise ValidationError(f"{field} must be at most {max_bytes} bytes")
    return cleaned


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def accept_member_scout_report(
    conn: TeamCraftConnection,
    project_id: str,
    member_name: str,
    *,
    verification_id: str,
    actor: str,
    reason: str,
    idempotency_key: str,
    lease: leader.Lease,
    clock: Any = None,
) -> dict[str, Any]:
    """Explicit two-phase Scout report acceptance for an already-completed member.

    Validates project/member/Task/latest-Attempt/Verification bindings and
    delegates the transactional approval + ``report_accepted`` CAS directly to
    :func:`teamcraft.verification.decide_approval` (never issuing a second
    ``apply_task_event``).
    """

    clean_project = _require_non_blank(project_id, "project_id")
    clean_member = _require_non_blank(member_name, "member_name")
    clean_ver_id = _require_non_blank(verification_id, "verification_id")
    clean_actor = _require_non_blank(actor, "actor")
    clean_reason = _require_non_blank(reason, "reason")
    clean_key = _require_non_blank(idempotency_key, "idempotency_key")

    with _tx(conn) if conn.in_transaction else storage.transaction(conn, clock=clock):
        leader.require_project_lease(conn, lease, clean_project, clock=clock)
        row = conn.execute(
            "SELECT phase, task_id, attempt_id FROM members WHERE name = ?",
            (clean_member,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"member {clean_member!r} is not recorded")
        phase, task_id, attempt_id = str(row[0]), row[1], row[2]
        if phase != "completed":
            raise RuntimeAdapterError(
                f"member {clean_member!r} is in phase {phase!r}, not 'completed';"
                f" run `teamctl complete {clean_member}` and `teamctl verify` before --accept-report"
            )
        if not task_id or not attempt_id:
            raise RuntimeAdapterError(
                f"member {clean_member!r} has no bound Task or Attempt"
            )
        task_id_str = str(task_id)
        attempt_id_str = str(attempt_id)
        task = domain.get_task(conn, task_id_str)
        if task.project_id != clean_project:
            raise ConflictError(
                f"member {clean_member!r} Task {task.id!r} belongs to another project"
            )
        if task.kind != "scout":
            raise IllegalTransitionError(
                "ship Tasks require M4 Worktree/Commit/Diff evidence; --accept-report is only for scout Tasks",
                entity="task",
                current=task.status,
                event="report_accepted",
                reason_code="M4_EVIDENCE_REQUIRED",
            )
        attempt = domain.get_attempt(conn, attempt_id_str)
        if attempt.task_id != task.id:
            raise ConflictError(
                f"member {clean_member!r} Attempt {attempt.id!r} does not belong to Task {task.id!r}"
            )
        latest_row = conn.execute(
            "SELECT id FROM attempts WHERE task_id = ? ORDER BY attempt_no DESC LIMIT 1",
            (task.id,),
        ).fetchone()
        if latest_row is None or str(latest_row[0]) != attempt.id:
            raise ConflictError(
                f"member {clean_member!r} Attempt {attempt.id!r} is not the latest Attempt for Task {task.id!r}"
            )
        if attempt.status != "finished":
            raise IllegalTransitionError(
                f"member {clean_member!r} latest Attempt {attempt.id!r} is {attempt.status!r}, not 'finished'",
                entity="attempt",
                current=attempt.status,
                event="report_accepted",
            )
        ver = verification.get_verification(conn, clean_ver_id)
        if (
            ver.project_id != clean_project
            or ver.task_id != task.id
            or ver.attempt_id != attempt.id
        ):
            raise ConflictError(
                f"Verification {ver.id!r} does not match member {clean_member!r} "
                f"project/Task/Attempt ({clean_project}/{task.id}/{attempt.id})"
            )
        prior = conn.execute(
            "SELECT id FROM approvals WHERE verification_id = ?",
            (ver.id,),
        ).fetchone()
        if prior is None and task.status != "verifying":
            raise IllegalTransitionError(
                f"Task {task.id!r} is in status {task.status!r}, not 'verifying';"
                f" run `teamctl complete {clean_member}` and `teamctl verify` before --accept-report",
                entity="task",
                current=task.status,
                event="report_accepted",
            )
        approval = verification.decide_approval(
            conn,
            ver.id,
            decision="accept",
            actor=clean_actor,
            reason=clean_reason,
            idempotency_key=clean_key,
            lease=lease,
            clock=clock,
        )
        updated_task = domain.get_task(conn, task.id)
        return {
            "member": clean_member,
            "phase": phase,
            "project_id": clean_project,
            "task_id": updated_task.id,
            "task_kind": updated_task.kind,
            "task_status": updated_task.status,
            "task_version": updated_task.version,
            "attempt_id": attempt.id,
            "verification_id": approval.verification_id,
            "approval_id": approval.id,
            "command_id": approval.command_id,
            "decision": approval.decision,
            "current": approval.current,
            "replayed": prior is not None,
        }


def cancel_unoccupied_task(
    conn: TeamCraftConnection,
    project_id: str,
    task_id: str,
    *,
    expected_version: int,
    actor: str,
    reason: str,
    idempotency_key: str,
    lease: leader.Lease,
    clock: Any = None,
) -> dict[str, Any]:
    """Cancel a Task that has zero occupying Attempts, under a project Leader lease.

    Transaction order (CTO frozen spec §2.3):
    1. Validate project identity, actor, reason, idempotency_key, task_id, expected_version.
    2. Acquire write transaction and require valid project Leader lease.
    3. Check idempotency key for exact replay (return original result) or payload conflict.
    4. Check ALL Attempts of the Task (not only member bindings) and refuse any occupying
       Attempt (``created``, ``starting``, ``active``, ``unknown``) with recovery guidance.
    5. Submit and claim durable ``task.cancel.applied`` Command.
    6. Apply ``domain.apply_task_event(conn, task_id, "user_cancel", expected_version=...)``.
    7. Append ``task.cancelled`` audit event in the same transaction.
    8. Confirm Command and commit.
    """

    clean_project = _require_non_blank(project_id, "project_id")
    clean_task_id = _require_non_blank(task_id, "task_id")
    clean_actor = _require_non_blank(actor, "actor")
    clean_reason = _require_non_blank(reason, "reason")
    clean_key = _require_non_blank(idempotency_key, "idempotency_key")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 0:
        raise ValidationError("expected_version must be a non-negative integer")

    payload = {
        "action": "cancel",
        "project_id": clean_project,
        "task_id": clean_task_id,
        "task_version": expected_version,
        "actor": clean_actor,
        "reason": clean_reason,
    }
    payload_json = _canonical_json(payload)
    evidence_json = _canonical_json({
        "project_id": clean_project,
        "task_id": clean_task_id,
        "task_version": expected_version,
    })

    with _tx(conn) if conn.in_transaction else storage.transaction(conn, clock=clock):
        # 2. Fence with project Leader lease inside the write transaction.
        leader.require_project_lease(conn, lease, clean_project, clock=clock)

        # 3. Check idempotency key for replay or conflict before any mutation.
        existing_cmd = conn.execute(
            "SELECT id, kind, state, payload_json, result_json FROM commands WHERE idempotency_key = ?",
            (clean_key,),
        ).fetchone()
        if existing_cmd is not None:
            cmd_id, cmd_kind, cmd_state, cmd_payload, cmd_result = (
                str(existing_cmd[0]),
                str(existing_cmd[1]),
                str(existing_cmd[2]),
                str(existing_cmd[3]),
                existing_cmd[4],
            )
            if cmd_kind != KIND_TASK_CANCEL_APPLIED or cmd_payload != payload_json:
                raise ConflictError(
                    f"idempotency_key {clean_key!r} is already bound to a different request"
                )
            if cmd_state != "confirmed":
                raise ConflictError(
                    f"cancel command {cmd_id!r} is in state {cmd_state!r}, not confirmed"
                )
            stored = json.loads(str(cmd_result or "{}"))
            live_task = domain.get_task(conn, clean_task_id)
            if live_task.project_id != clean_project:
                raise ConflictError(
                    f"Task {clean_task_id!r} belongs to another project"
                )
            return {
                "project_id": clean_project,
                "task_id": live_task.id,
                "status": live_task.status,
                "previous_status": stored.get("previous_status"),
                "previous_version": stored.get("previous_version", expected_version),
                "version": live_task.version,
                "attempt_ids": stored.get("attempt_ids", []),
                "command_id": cmd_id,
                "kind": cmd_kind,
                "state": cmd_state,
                "actor": clean_actor,
                "reason": clean_reason,
                "execution": "applied",
                "replayed": True,
            }

        # 4. Verify project ownership, version, and check ALL Attempts for occupation.
        task = domain.get_task(conn, clean_task_id)
        if task.project_id != clean_project:
            raise ConflictError(
                f"Task {clean_task_id!r} belongs to another project"
            )
        if task.version != expected_version:
            raise ConflictError(
                f"Task {clean_task_id!r} version mismatch: expected {expected_version}, actual {task.version}"
            )
        attempt_rows = conn.execute(
            "SELECT id, attempt_no, status FROM attempts WHERE task_id = ? ORDER BY attempt_no ASC",
            (clean_task_id,),
        ).fetchall()
        occupying = [
            (str(r[0]), int(r[1]), str(r[2]))
            for r in attempt_rows
            if str(r[2]) in _OCCUPYING_ATTEMPT_STATUSES
        ]
        if occupying:
            details = ", ".join(
                f"{aid} (#{ano}:{astatus})" for aid, ano, astatus in occupying
            )
            statuses = {astatus for _, _, astatus in occupying}
            hints: list[str] = []
            if "unknown" in statuses:
                hints.append("reconcile UNKNOWN via `teamctl recovery-request --action reconcile` and `teamctl recovery-reconcile`")
            if "active" in statuses:
                hints.append("stop and confirm ACTIVE via `teamctl recovery-cancel`")
            if "created" in statuses or "starting" in statuses:
                hints.append("settle CREATED/STARTING via abandon or start_failed before cancelling")
            raise ConflictError(
                f"Task {clean_task_id!r} has occupying Attempt(s): {details}; "
                + "; ".join(hints)
            )
        if task.status in {"done", "cancelled", "failed"}:
            raise IllegalTransitionError(
                f"Task {clean_task_id!r} is already in terminal status {task.status!r}",
                entity="task",
                current=task.status,
                event="user_cancel",
            )

        # 5. Submit and claim durable Command.
        submission = command_core.submit_command(
            conn,
            idempotency_key=clean_key,
            kind=KIND_TASK_CANCEL_APPLIED,
            payload_json=payload_json,
            evidence_json=evidence_json,
            clock=clock,
        )
        command = command_core.claim_command(conn, submission.command.id, clock=clock)

        # 6. Apply domain user_cancel with CAS expected_version.
        updated = domain.apply_task_event(
            conn,
            clean_task_id,
            "user_cancel",
            expected_version=expected_version,
            clock=clock,
        )

        # 7. Append task.cancelled audit event in the same transaction.
        attempt_ids = [str(r[0]) for r in attempt_rows]
        latest_attempt_id = attempt_ids[-1] if attempt_ids else None
        audit_payload = {
            "command_id": command.id,
            "task_id": updated.id,
            "actor": clean_actor,
            "reason": clean_reason,
            "previous_status": task.status,
            "status": updated.status,
            "previous_version": task.version,
            "version": updated.version,
            "attempt_ids": attempt_ids,
            "latest_attempt_id": latest_attempt_id,
        }
        append_event(
            conn,
            "task.cancelled",
            project_id=clean_project,
            task_id=updated.id,
            attempt_id=latest_attempt_id,
            payload_json=_canonical_json(audit_payload),
            clock=clock,
        )

        # 8. Confirm Command and commit.
        confirmed = command_core.confirm_command(
            conn,
            command.id,
            result_json=_canonical_json({
                "task_id": updated.id,
                "previous_status": task.status,
                "status": updated.status,
                "previous_version": task.version,
                "version": updated.version,
                "attempt_ids": attempt_ids,
            }),
            clock=clock,
        )
        return {
            "project_id": clean_project,
            "task_id": updated.id,
            "status": updated.status,
            "previous_status": task.status,
            "previous_version": task.version,
            "version": updated.version,
            "attempt_ids": attempt_ids,
            "command_id": confirmed.id,
            "kind": confirmed.kind,
            "state": confirmed.state,
            "actor": clean_actor,
            "reason": clean_reason,
            "execution": "applied",
            "replayed": False,
        }


# ---------------------------------------------------------------------------
# Audited direct-workspace closure & worker-report submission
# ---------------------------------------------------------------------------

KIND_WORKER_REPORT_SUBMIT = "worker.report_submit"


def inspect_direct_acceptance(
    conn: Any, project_id: str, task_id: str
) -> dict[str, Any]:
    """Strictly read-only preflight inspection for direct-workspace acceptance."""
    return direct_acceptance.inspect_direct_acceptance(
        conn, project_id, task_id
    ).to_dict()


def record_direct_review(
    conn: TeamCraftConnection,
    project_id: str,
    task_id: str,
    *,
    expected_version: int,
    actor: str,
    reason: str,
    evidence: str,
    verifier_task_id: str | None = None,
    commit_sha: str | None = None,
    report_source: str = "recorded",
    report_json: str | dict[str, Any] | None = None,
    reviewer_identity: str | None = None,
    recorded_by: str | None = None,
    idempotency_key: str,
    lease: leader.Lease,
    run_git: Any = None,
    clock: Clock | None = None,
) -> dict[str, Any]:
    """Record an independent direct-workspace review under Project Leader Lease."""
    return direct_acceptance.record_direct_review(
        conn,
        project_id,
        task_id,
        expected_version=expected_version,
        actor=actor,
        reason=reason,
        evidence=evidence,
        verifier_task_id=verifier_task_id,
        commit_sha=commit_sha,
        report_source=report_source,
        report_json=report_json,
        reviewer_identity=reviewer_identity,
        recorded_by=recorded_by,
        idempotency_key=idempotency_key,
        lease=lease,
        run_git=run_git,
        clock=clock,
    ).to_dict()


def accept_direct_workspace(
    conn: TeamCraftConnection,
    project_id: str,
    task_id: str,
    *,
    expected_version: int,
    review_id: str,
    evidence_digest: str,
    actor: str,
    reason: str,
    approver_identity: str | None = None,
    idempotency_key: str,
    lease: leader.Lease,
    clock: Clock | None = None,
) -> dict[str, Any]:
    """Approve a reviewed direct-workspace Task and CAS verifying -> done."""
    return direct_acceptance.accept_direct_workspace(
        conn,
        project_id,
        task_id,
        expected_version=expected_version,
        review_id=review_id,
        evidence_digest=evidence_digest,
        actor=actor,
        reason=reason,
        approver_identity=approver_identity,
        idempotency_key=idempotency_key,
        lease=lease,
        clock=clock,
    ).to_dict()


def submit_worker_report(
    conn: TeamCraftConnection,
    project_id: str,
    attempt_id: str,
    report_json: str | dict[str, Any],
    *,
    idempotency_key: str,
    lease: leader.Lease,
    clock: Clock | None = None,
) -> dict[str, Any]:
    """Persist a validated WorkerReport for an active Attempt under Project Leader Lease."""
    from .errors import IdempotencyConflictError

    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ValidationError("idempotency_key must not be blank")
    key = idempotency_key.strip()
    if len(key) > 256:
        raise ValidationError("idempotency_key exceeds 256 characters")

    parsed = worker_reports.parse_worker_report(report_json)
    if parsed["attempt_id"] != attempt_id:
        raise ValidationError(
            f"report attempt_id {parsed['attempt_id']!r} does not match --attempt-id {attempt_id!r}"
        )

    fingerprint = {
        "project_id": project_id,
        "attempt_id": attempt_id,
        "task_id": parsed["task_id"],
        "report_digest": parsed["report_digest"],
    }
    is_final = parsed["report_kind"] == "final"

    with _tx(conn):
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        existing = conn.execute(
            "SELECT id, kind, state, payload_json, result_json FROM commands WHERE idempotency_key = ?",
            (key,),
        ).fetchone()
        if existing is not None:
            cmd_id, cmd_kind, cmd_state, cmd_payload_raw, cmd_result_raw = (
                str(existing[0]), str(existing[1]), str(existing[2]),
                str(existing[3]), None if existing[4] is None else str(existing[4]),
            )
            if cmd_kind != KIND_WORKER_REPORT_SUBMIT:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} already belongs to command kind {cmd_kind!r}",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            try:
                stored_payload = json.loads(cmd_payload_raw)
            except (TypeError, ValueError) as exc:
                raise ConflictError(f"stored command payload malformed: {exc}") from exc
            if stored_payload != fingerprint:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} was already used for a different worker report",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            if cmd_state == "confirmed":
                res = json.loads(cmd_result_raw or "{}")
                res["replayed"] = True
                res["command_id"] = cmd_id
                return res
            raise IllegalTransitionError(
                f"worker.report_submit command {cmd_id} is in state {cmd_state!r}",
                entity="command", current=cmd_state, event=KIND_WORKER_REPORT_SUBMIT,
            )

        attempt = domain.get_attempt(conn, attempt_id)
        task = domain.get_task(conn, attempt.task_id)
        if task.project_id != project_id:
            raise ValidationError(f"attempt {attempt_id} does not belong to project {project_id}")

        evidence_env = _canonical_json(
            {
                "project_id": project_id,
                "task_id": task.id,
                "task_version": task.version,
                "attempt_id": attempt.id,
                "attempt_no": attempt.attempt_no,
                "digest": parsed["report_digest"],
            }
        )
        submission = command_core.submit_command(
            conn,
            idempotency_key=key,
            kind=KIND_WORKER_REPORT_SUBMIT,
            payload_json=_canonical_json(fingerprint),
            evidence_json=evidence_env,
            clock=clock,
        )
        cmd = submission.command
        if cmd.state != "pending":
            raise IllegalTransitionError(
                f"worker.report_submit command {cmd.id} is in state {cmd.state!r}",
                entity="command", current=cmd.state, event=KIND_WORKER_REPORT_SUBMIT,
            )
        command_core.claim_command(conn, cmd.id, clock=clock)
        progress = worker_reports.record_worker_report(conn, parsed, clock=clock)
        result_obj = {
            "project_id": project_id,
            "task_id": progress.task_id,
            "attempt_id": progress.attempt_id,
            "task_version": progress.task_version,
            "brief_digest": progress.brief_digest,
            "report_kind": parsed["report_kind"],
            "outcome": parsed.get("outcome"),
            "milestone_id": progress.milestone_id,
            "report_digest": progress.report_digest,
            "artifact_digest": progress.artifact_digest,
            "recorded_at": progress.recorded_at,
            "command_id": cmd.id,
            "replayed": False,
        }
        command_core.confirm_command(
            conn,
            cmd.id,
            result_json=_canonical_json(result_obj),
            clock=clock,
        )
        leader.require_project_lease(conn, lease, project_id, clock=clock)

    if is_final and not conn.in_transaction:
        harness_usage.drain_terminal_usage(
            conn, project_id, sessions_root=harness_usage.default_sessions_root(),
            clock=clock,
        )
    return result_obj


def complete_task_guidance(
    conn: Any, project_id: str, task_id: str
) -> dict[str, Any] | None:
    """Return non-breaking post-complete task status & next_actions guidance."""
    try:
        task = domain.get_task(conn, task_id)
    except (NotFoundError, ValidationError):
        return None
    if task.project_id != project_id:
        return None
    try:
        policy = json.loads(task.execution_policy_json or "{}")
    except (TypeError, ValueError):
        policy = {}
    delivery_mode = policy.get("delivery") if isinstance(policy, dict) else None
    next_actions: list[str] = []
    if task.status == "verifying":
        if delivery_mode == "local_only":
            next_actions = ["delivery-status", "ship-evidence", "delivery-accept"]
        elif delivery_mode == "direct_pr":
            next_actions = ["pr-prepare", "pr-status", "pr-approval", "pr-merge"]
        else:
            inspection = direct_acceptance.inspect_direct_acceptance(
                conn, project_id, task_id
            )
            if inspection.m4_evidence_present:
                next_actions = ["delivery-status", "ship-evidence", "delivery-accept"]
            else:
                if not inspection.worker_report_present:
                    next_actions.append("MISSING_FINAL_REPORT")
                next_actions.extend(["direct-status", "direct-review", "direct-accept"])
                if task.kind == "scout" and inspection.worker_report_present:
                    next_actions.append("complete --accept-report")
    return {
        "task_id": task.id,
        "task_status": task.status,
        "task_version": task.version,
        "next_actions": next_actions,
    }
