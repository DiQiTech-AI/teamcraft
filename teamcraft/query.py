"""M3-02 read-only Query Service (M0 review 9.3 M3-02, ADR-001 8.2-8).

This module is the *only* data source allowed behind the HTTP Query API:
routes never touch tables directly, and every read here runs on a strict
``mode=ro`` SQLite channel, so a query physically cannot mutate core state
(SQLite refuses DML on that channel), create a file when none exists,
submit a Command, dispatch a Task, or enqueue a Wake.

Contract pinned by this module (and ``tests/test_api_m302.py``):

* **Same source as the CLI.**  Data comes from the same ``.teamcraft``
  SQLite file the CLI/core writes through; ordering and identity mirror the
  core read helpers (``domain.list_tasks``, ``events.events_after``,
  ``wake.list_wakes``, ``verification.list_verifications``,
  ``runtime_adapter.team_view``).  Data visible to the CLI is visible here.
* **Read-only invariant.**  One fresh ``mode=ro`` connection per read
  (latest committed snapshot, no long-lived handle).  Writing on the
  service's own connection raises at SQLite's boundary; no code path here
  opens the writable facade.
* **Schema gate.**  A database whose ``user_version`` is not this build's
  head is refused with :class:`QueryUnavailableError` (mirrors
  ``domain.require_head`` / ``events._require_head``); a missing database is
  ``QueryUnavailableError`` too — never a silently "empty" lie.
* **Bounded everywhere.**  Lists paginate with ``limit``/``offset``
  (default ``DEFAULT_PAGE_SIZE``, hard cap ``MAX_PAGE_SIZE``) and report
  ``total``/``has_more``.  Filters are validated against the core's own
  state enumerations; anything unrecognized raises ``ValidationError`` so the
  API can fail uniformly.  Free text is clipped at byte caps with an
  explicit ``*_truncated`` flag; verification artifacts become bounded,
  digest-anchored previews (the durable artifact stays in the DB, untouched).
* **Layered distinctions preserved.**  Task, Attempt and Session states are
  returned as separate fields and never collapsed.  The three progress
  classes (process liveness / agent activity / task progress) stay distinct
  event kinds with an advisory ``progress_class`` tag.  Wake lifecycle keeps
  ``pending/sending/submitted/acknowledged/processed/unknown/blocked`` with
  its separate timestamps — ``submitted`` is never rendered as acknowledged.
* **Unknown usage stays unknown.**  Token usage fields are integers or
  ``null``; missing usage is all-``null`` with ``available: false`` and is
  never fabricated as zero (FR-018).
* **No path/secret leakage.**  Error messages carry no filesystem paths,
  exception text, or token material; the response layer additionally runs
  redaction over every text value.  Session identity JSON (Herdr socket
  paths, live-process fingerprints) is summarized to booleans only.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import milestone_sync, milestones, providers, storage, usage
from .commands import COMMAND_STATES
from .domain import (
    ATTEMPT_STATUSES,
    TERMINAL_ATTEMPT_STATUSES,
    SESSION_STATES,
    TASK_KINDS,
    TASK_STATUSES,
)
from .errors import (
    ConflictError,
    DomainError,
    NotFoundError,
    TeamCraftError,
    ValidationError,
)
from .ids import require_entity_id

# ---------------------------------------------------------------------------
# Bounds (single source of truth for the Query surface)
# ---------------------------------------------------------------------------

#: Default page size when a caller omits ``limit``.
DEFAULT_PAGE_SIZE = 50
MIN_PAGE_SIZE = 1
#: Hard cap for ``limit`` on every list endpoint.
MAX_PAGE_SIZE = 200
#: Entity-ID filter values longer than this are treated as malformed.
MAX_ID_LENGTH = 512

#: Byte caps for human-readable free text surfaced in DTOs.
MAX_TITLE_BYTES = 512
MAX_TEXT_BYTES = 4096
MAX_REPORT_SUMMARY_BYTES = 2048
#: Byte cap for log/artifact previews (the durable bytes stay in the DB).
MAX_PREVIEW_BYTES = 8192

#: Wake lifecycle states (mirrors the wakes DDL CHECK constraint).
WAKE_STATES = frozenset(
    {
        "pending",
        "sending",
        "submitted",
        "acknowledged",
        "processed",
        "unknown",
        "blocked",
    }
)
#: Approval decisions (mirrors the approvals DDL CHECK constraint).
APPROVAL_DECISIONS = frozenset({"accept", "reject"})
#: Verification statuses (mirrors the verifications DDL CHECK constraint).
VERIFICATION_STATUSES = frozenset({"pass", "fail", "error", "stale"})
#: Recovery actions (mirrors recovery.request_action's accepted set).
RECOVERY_ACTIONS = frozenset({"wait", "cancel", "reconcile"})
RECOVERY_KIND_PREFIX = "recovery."

#: M6-01: bound on the upstream blocker-chain walk per node.  Long chains
#: are truncated honestly (``blocking_path_truncated``) rather than hidden.
MAX_BLOCKING_CHAIN_NODES = 12
#: M6-01: cap on the ``edges_outside_page`` diagnostics list.
MAX_OUTSIDE_PAGE_EDGES = 50

#: Canonical usage quantities.  Null means *unknown*, never zero (FR-018).
USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cost_microunits")

#: Advisory mapping from watch/report event kinds to the three progress
#: classes (review 8.2-10 / ADR-001 8.7-5).  This tag is presentation-only:
#: it never advances or rewrites Task state.
EVENT_PROGRESS_CLASS = {
    "watch.session_observed": "process_liveness",
    "watch.agent_activity": "agent_activity",
    "watch.task_progress": "task_progress",
    "watch.no_progress_threshold": "task_progress",
    "watch.deadline_exceeded": "task_progress",
    "worker.report_recorded": "task_progress",
}

_EVENT_KIND_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]*$")
_TARGET_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_MEMBER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_RECOVERY_COLUMNS = (
    "id, idempotency_key, kind, payload_json, evidence_json, state,"
    " requested_at, updated_at, expires_at, result_json, note"
)
#: Same columns qualified for queries that JOIN tasks (resolves id ambiguity).
_RECOVERY_COLUMNS_Q = ", ".join(
    f"commands.{column.strip()}" for column in _RECOVERY_COLUMNS.split(",")
)


class QueryUnavailableError(TeamCraftError):
    """The core snapshot store cannot be served read-only right now.

    Covers: runtime database not initialized, schema version outside what
    this build can read, and low-level open/read failures.  The message is
    deliberately generic — it never carries paths or driver text.
    """


# ---------------------------------------------------------------------------
# Small internal helpers
# ---------------------------------------------------------------------------


def _entity_id(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_ID_LENGTH:
        raise ValidationError(f"{field} must be a non-empty string of at most {MAX_ID_LENGTH} characters")
    return require_entity_id(value)


def _optional_entity_id(value: Any, field: str) -> str | None:
    if value is None:
        return None
    return _entity_id(value, field)


def _choice(value: Any, allowed: frozenset[str], field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValidationError(f"{field} must be one of {sorted(allowed)}")
    return value


def _page(limit: int | None, offset: int | None) -> tuple[int, int]:
    resolved_limit = DEFAULT_PAGE_SIZE if limit is None else limit
    resolved_offset = 0 if offset is None else offset
    if isinstance(resolved_limit, bool) or not isinstance(resolved_limit, int) or not (
        MIN_PAGE_SIZE <= resolved_limit <= MAX_PAGE_SIZE
    ):
        raise ValidationError(
            f"limit must be an integer in {MIN_PAGE_SIZE}..{MAX_PAGE_SIZE}"
        )
    if isinstance(resolved_offset, bool) or not isinstance(resolved_offset, int) or resolved_offset < 0:
        raise ValidationError("offset must be a non-negative integer")
    return resolved_limit, resolved_offset


def _clip_bytes(value: str, limit: int) -> tuple[str, bool]:
    """Clip to ``limit`` UTF-8 bytes without splitting a codepoint."""

    data = value.encode("utf-8")
    if len(data) <= limit:
        return value, False
    return data[:limit].decode("utf-8", errors="ignore"), True


def _text_field(value: Any, limit: int, field: str) -> dict[str, Any]:
    text = "" if value is None else str(value)
    clipped, truncated = _clip_bytes(text, limit)
    return {f"{field}": clipped, f"{field}_truncated": truncated}


def _parse_json_container(raw: Any) -> Any:
    """Parse a stored JSON column into a container; anything else -> None."""

    if raw is None:
        return None
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, (dict, list)) else None


def _usage_view(raw: Any) -> dict[str, Any]:
    """Usage passthrough where null means unknown and stays null (FR-018)."""

    source = raw if isinstance(raw, dict) else {}
    view: dict[str, Any] = {}
    for field in USAGE_FIELDS:
        amount = source.get(field)
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            amount = None
        view[field] = amount
    view["available"] = any(view[field] is not None for field in USAGE_FIELDS)
    return view


def fmt_amount_label(amount: int | None) -> str:
    """Label a nullable quantity the honest way: null reads unavailable."""

    return "unavailable" if amount is None else str(amount)


def _page_payload(items: list[dict[str, Any]], limit: int, offset: int, total: int) -> dict[str, Any]:
    return {
        "items": items,
        "page": {
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": offset + len(items) < total,
        },
    }


# ---------------------------------------------------------------------------
# Row -> DTO mappers
# ---------------------------------------------------------------------------

_PROJECT_COLUMNS = "id, name, repo_path, config_json, created_at"


def _project_dto(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "name": str(row[1]),
        "repo_path": str(row[2]),
        "config": _parse_json_container(row[3]) or {},
        "created_at": str(row[4]),
    }


_TASK_COLUMNS = (
    "id, project_id, title, description, acceptance_json, kind, priority,"
    " status, risk, ownership_json, max_attempts, version, created_at,"
    " updated_at, paused, execution_policy_json"
)


def _task_dto(row: Any) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "id": str(row[0]),
        "project_id": str(row[1]),
        "created_at": str(row[12]),
        "updated_at": str(row[13]),
    }
    dto.update(_text_field(row[2], MAX_TITLE_BYTES, "title"))
    dto.update(_text_field(row[3], MAX_TEXT_BYTES, "description"))
    acceptance = _parse_json_container(row[4])
    dto["acceptance"] = acceptance if isinstance(acceptance, list) else []
    dto["kind"] = str(row[5])
    dto["priority"] = int(row[6])
    # Task status is its OWN column: live session signals and attempt
    # statuses never collapse into it (review 8.2-4).
    dto["status"] = str(row[7])
    dto["risk"] = str(row[8])
    ownership = _parse_json_container(row[9])
    dto["ownership"] = ownership if isinstance(ownership, list) else []
    dto["max_attempts"] = int(row[10])
    dto["version"] = int(row[11])
    # M3-04: durable pause gate + persisted execution policy.
    dto["paused"] = bool(int(row[14]))
    policy = _parse_json_container(row[15])
    dto["execution_policy"] = policy if isinstance(policy, dict) else {}
    return dto


_ATTEMPT_COLUMNS = (
    "id, task_id, agent_id, attempt_no, status, worktree_path, branch,"
    " started_at, finished_at, commit_sha, report_ref, result_json,"
    " protocol_version, protocol_hash"
)


def _attempt_summary_dto(row: Any) -> dict[str, Any]:
    attempt_no = int(row[3])
    return {
        "id": str(row[0]),
        "task_id": str(row[1]),
        "agent_id": None if row[2] is None else str(row[2]),
        "attempt_no": attempt_no,
        # Attempt status is separate from both Task status and the Session
        # live signal; UNKNOWN is a first-class, never auto-retried state.
        "status": str(row[4]),
        "worktree_path": None if row[5] is None else str(row[5]),
        "branch": None if row[6] is None else str(row[6]),
        "started_at": None if row[7] is None else str(row[7]),
        "finished_at": None if row[8] is None else str(row[8]),
        "commit_sha": None if row[9] is None else str(row[9]),
        "report_ref": None if row[10] is None else str(row[10]),
        "result": _parse_json_container(row[11]),
        "protocol_version": None if row[12] is None else str(row[12]),
        "protocol_hash": None if row[13] is None else str(row[13]),
    }


_SESSION_COLUMNS = (
    "id, attempt_id, backend, native_session_id, pane_id, state,"
    " last_observed_at, created_at"
)


def _session_dto(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "attempt_id": None if row[1] is None else str(row[1]),
        "backend": str(row[2]),
        "native_session_id": None if row[3] is None else str(row[3]),
        "pane_id": None if row[4] is None else str(row[4]),
        # Live signal only: idle/working/exited/missing/unknown never
        # imply Task completion or Attempt finish (review 8.2-4).
        "state": str(row[5]),
        "last_observed_at": None if row[6] is None else str(row[6]),
        "created_at": str(row[7]),
    }


_EVENT_COLUMNS = (
    "seq, event_id, kind, project_id, task_id, attempt_id, payload_json,"
    " occurred_at"
)


def _sanitize_event_payload(kind: str, payload: Any) -> Any:
    """Redact legacy Claude absolute rollout paths on read without mutating SQLite."""
    if kind != "usage.session_binding" or not isinstance(payload, dict):
        return payload
    if payload.get("harness") != "claude":
        return payload
    ledger_ref = payload.get("ledger_ref")
    if not isinstance(ledger_ref, dict):
        return payload
    raw_path = ledger_ref.get("path")
    if not isinstance(raw_path, str) or raw_path.startswith("claude-session://"):
        return payload
    native = payload.get("native_session_id")
    if (isinstance(native, str) and native
            and "/" not in native and "\\" not in native
            and ".." not in native and all(ord(ch) >= 32 for ch in native)):
        safe_ref = f"claude-session://{native}"
    else:
        safe_ref = "claude-session://redacted"
    redacted_ref = dict(ledger_ref)
    redacted_ref["path"] = safe_ref
    redacted = dict(payload)
    redacted["ledger_ref"] = redacted_ref
    return redacted


def _event_dto(row: Any) -> dict[str, Any]:
    kind = str(row[2])
    return {
        "seq": int(row[0]),
        "event_id": str(row[1]),
        "kind": kind,
        "project_id": None if row[3] is None else str(row[3]),
        "task_id": None if row[4] is None else str(row[4]),
        "attempt_id": None if row[5] is None else str(row[5]),
        # Payloads are bounded to 64 KiB by the event store itself.
        "payload": _sanitize_event_payload(kind, _parse_json_container(row[6])),
        "occurred_at": str(row[7]),
        # Advisory only: which progress class this signal belongs to
        # (process liveness / agent activity / task progress); None for
        # control-plane kinds.  It never rewrites Task status.
        "progress_class": EVENT_PROGRESS_CLASS.get(kind),
    }


_WAKE_COLUMNS = (
    "id, project_id, target_ceo_name, target_session_id, dedupe_key,"
    " window_start, priority, state, first_seq, last_seq, event_count,"
    " event_digest, command_id, detail, created_at, updated_at,"
    " submitted_at, acknowledged_at, processed_at"
)


def _wake_dto(row: Any) -> dict[str, Any]:
    # Every lifecycle timestamp stays separate: submitted (Herdr accepted
    # delivery) is NOT acknowledged (explicit CEO receipt) and NOT processed
    # (decision + cursor persisted) — review ADR-001 8.7-6.
    return {
        "id": str(row[0]),
        "project_id": str(row[1]),
        "target_ceo_name": str(row[2]),
        "target_session_id": None if row[3] is None else str(row[3]),
        "dedupe_key": str(row[4]),
        "window_start": str(row[5]),
        "priority": int(row[6]),
        "state": str(row[7]),
        "first_seq": int(row[8]),
        "last_seq": int(row[9]),
        "event_count": int(row[10]),
        "event_digest": str(row[11]),
        "command_id": None if row[12] is None else str(row[12]),
        "detail": _text_field(row[13], MAX_TEXT_BYTES, "detail"),
        "created_at": str(row[14]),
        "updated_at": str(row[15]),
        "submitted_at": None if row[16] is None else str(row[16]),
        "acknowledged_at": None if row[17] is None else str(row[17]),
        "processed_at": None if row[18] is None else str(row[18]),
    }


_WAKE_CURSOR_COLUMNS = (
    "project_id, target_ceo_name, target_session_id, scanned_seq,"
    " acknowledged_seq, processed_seq, created_at, updated_at"
)


def _wake_cursor_dto(row: Any) -> dict[str, Any]:
    return {
        "project_id": str(row[0]),
        "target_ceo_name": str(row[1]),
        "target_session_id": None if row[2] is None else str(row[2]),
        "scanned_seq": int(row[3]),
        "acknowledged_seq": int(row[4]),
        "processed_seq": int(row[5]),
        "created_at": str(row[6]),
        "updated_at": str(row[7]),
    }


_APPROVAL_COLUMNS = (
    "id, command_id, verification_id, project_id, task_id, attempt_id,"
    " attempt_no, task_version, brief_digest, artifact_digest, config_version,"
    " rules_version, config_digest, proposed_action, decision, actor, reason,"
    " created_at"
)


def _approval_dto(row: Any) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "id": str(row[0]),
        "command_id": str(row[1]),
        "verification_id": str(row[2]),
        "project_id": str(row[3]),
        "task_id": str(row[4]),
        "attempt_id": str(row[5]),
        "attempt_no": int(row[6]),
        "task_version": int(row[7]),
        "brief_digest": str(row[8]),
        "artifact_digest": str(row[9]),
        "config_version": int(row[10]),
        "rules_version": str(row[11]),
        "config_digest": str(row[12]),
        "proposed_action": str(row[13]),
        # The durable decision only. Whether it is still *current* is
        # derived from evidence versions by the command layer; the query
        # surface never re-interprets it.
        "decision": str(row[14]),
        "actor": str(row[15]),
        "created_at": str(row[17]),
    }
    dto.update(_text_field(row[16], MAX_TEXT_BYTES, "reason"))
    return dto


_VERIFICATION_COLUMNS = (
    "id, command_id, project_id, task_id, attempt_id, attempt_no, task_version,"
    " dispatch_task_version, brief_digest, worker_report_id, worker_report_digest,"
    " config_version, rules_version, config_digest, argv_json, status, exit_code,"
    " artifact, artifact_digest, created_at"
)


def _artifact_preview(raw: Any, digest: str) -> dict[str, Any]:
    data = bytes(raw) if isinstance(raw, (bytes, bytearray)) else b""
    preview_text: str | None
    binary = False
    try:
        decoded = data.decode("utf-8")
        preview_text, truncated = _clip_bytes(decoded, MAX_PREVIEW_BYTES)
    except UnicodeDecodeError:
        preview_text, truncated, binary = None, len(data) > MAX_PREVIEW_BYTES, True
    return {
        "size_bytes": len(data),
        "digest": digest,
        "preview": preview_text,
        "preview_truncated": truncated,
        "binary": binary,
    }


def _verification_dto(row: Any) -> dict[str, Any]:
    argv = _parse_json_container(row[14])
    return {
        "id": str(row[0]),
        "command_id": str(row[1]),
        "project_id": str(row[2]),
        "task_id": str(row[3]),
        "attempt_id": str(row[4]),
        "attempt_no": int(row[5]),
        "task_version": int(row[6]),
        "dispatch_task_version": int(row[7]),
        "brief_digest": str(row[8]),
        "worker_report_id": int(row[9]),
        "worker_report_digest": str(row[10]),
        "config_version": int(row[11]),
        "rules_version": str(row[12]),
        "config_digest": str(row[13]),
        "argv": argv if isinstance(argv, list) else [],
        "status": str(row[15]),
        "exit_code": None if row[16] is None else int(row[16]),
        "artifact": _artifact_preview(row[17], str(row[18])),
        "created_at": str(row[19]),
    }


_VERIFICATION_CONFIG_COLUMNS = (
    "id, command_id, project_id, config_version, rules_version, argv_json,"
    " timeout_seconds, config_digest, approved_by, created_at"
)


def _verification_config_dto(row: Any) -> dict[str, Any]:
    argv = _parse_json_container(row[5])
    return {
        "id": str(row[0]),
        "command_id": str(row[1]),
        "project_id": str(row[2]),
        "config_version": int(row[3]),
        "rules_version": str(row[4]),
        "argv": argv if isinstance(argv, list) else [],
        "timeout_seconds": int(row[6]),
        "config_digest": str(row[7]),
        "approved_by": str(row[8]),
        "created_at": str(row[9]),
    }


_BRIEF_COLUMNS = (
    "attempt_id, task_id, task_version, brief_version, brief_digest,"
    " deadline_at, no_progress_timeout_seconds, poll_interval_seconds, content"
)


def _brief_dto(row: Any) -> dict[str, Any]:
    content = str(row[8])
    preview, truncated = _clip_bytes(content, MAX_PREVIEW_BYTES)
    return {
        "attempt_id": str(row[0]),
        "task_id": str(row[1]),
        "task_version": int(row[2]),
        "brief_version": int(row[3]),
        "brief_digest": str(row[4]),
        "deadline_at": None if row[5] is None else str(row[5]),
        "no_progress_timeout_seconds": (
            None if row[6] is None else int(row[6])
        ),
        "poll_interval_seconds": None if row[7] is None else int(row[7]),
        "content_preview": preview,
        "content_truncated": truncated,
    }


_WORKER_REPORT_COLUMNS = (
    "id, attempt_id, task_id, task_version, brief_digest, report_kind,"
    " outcome, milestone_id, report_digest, artifact_digest, report_json,"
    " recorded_at"
)


def _worker_report_dto(row: Any) -> dict[str, Any]:
    report = _parse_json_container(row[10])
    usage = report.get("usage") if isinstance(report, dict) else None
    dto: dict[str, Any] = {
        "id": int(row[0]),
        "attempt_id": str(row[1]),
        "task_id": str(row[2]),
        "task_version": int(row[3]),
        "brief_digest": str(row[4]),
        "report_kind": str(row[5]),
        # outcome is null for progress reports — that is honest "not yet
        # concluded", not a fabricated value.
        "outcome": None if row[6] is None else str(row[6]),
        "milestone_id": str(row[7]),
        "report_digest": str(row[8]),
        # Null artifact_digest means "no artifact declared", never empty hash.
        "artifact_digest": None if row[9] is None else str(row[9]),
        "recorded_at": str(row[11]),
        # Task-progress evidence (one of the three progress classes).
        "progress_class": "task_progress",
        "usage": _usage_view(usage),
    }
    summary = report.get("summary") if isinstance(report, dict) else None
    dto.update(_text_field(summary, MAX_REPORT_SUMMARY_BYTES, "summary"))
    return dto


_PROMPT_DELIVERY_COLUMNS = (
    "command_id, attempt_id, session_id, task_version, brief_version,"
    " brief_digest, evidence_version, state, updated_at, note"
)


def _prompt_delivery_dto(row: Any) -> dict[str, Any]:
    return {
        "command_id": str(row[0]),
        "attempt_id": str(row[1]),
        "session_id": None if row[2] is None else str(row[2]),
        "task_version": int(row[3]),
        "brief_version": int(row[4]),
        "brief_digest": str(row[5]),
        "evidence_version": int(row[6]),
        # Delivery stages stay separate: pending/sending/submitted/
        # acknowledged/unknown (submitted != acknowledged, review 8.7-4).
        "state": str(row[7]),
        "updated_at": str(row[8]),
        "note": _text_field(row[9], MAX_TEXT_BYTES, "note"),
    }


_AGENT_COLUMNS = "id, role, harness, model, provider, config_json"


def _agent_dto(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "role": str(row[1]),
        "harness": str(row[2]),
        "model": None if row[3] is None else str(row[3]),
        "provider": None if row[4] is None else str(row[4]),
        "config": _parse_json_container(row[5]) or {},
    }


_MEMBER_COLUMNS = (
    "name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
    " opencode_config_content, direction, start_timeout_ms, phase,"
    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
    " session_id, created_at, updated_at"
)


def _member_dto(row: Any) -> dict[str, Any]:
    """Runtime member view matching ``runtime_adapter``'s CLI-compat shape.

    Text fields are additionally bounded; ids/phase/live_state semantics are
    passed through unchanged so the API and ``teamctl status`` agree.
    """

    ownership = _parse_json_container(row[5])
    dto: dict[str, Any] = {
        "name": str(row[0]),
        "task_id": None if row[20] is None else str(row[20]),
        "attempt_id": None if row[21] is None else str(row[21]),
        "session_id": None if row[22] is None else str(row[22]),
        "role": str(row[1]),
        "kind": str(row[3]),
        "ownership": ownership if isinstance(ownership, list) else [],
        "read_only": bool(row[6]),
        "cwd": str(row[7]),
        "from_pane_id": None if row[8] is None else str(row[8]),
        "pane_id": None if row[9] is None else str(row[9]),
        "terminal_id": None if row[10] is None else str(row[10]),
        "agent_session": _parse_json_container(row[11]),
        "direction": None if row[14] is None else str(row[14]),
        "start_timeout_ms": int(row[15]),
        # Launch phase is an Attempt/Session compatibility field, never a
        # Task status (compat matrix, state layering row).
        "phase": str(row[16]),
        "prompt_may_have_been_delivered": bool(row[17]),
        # Live signal from Herdr, kept apart from phase and task status.
        "live_state": None if row[18] is None else str(row[18]),
        "created_at": int(row[23]),
        "updated_at": int(row[24]),
    }
    dto.update(_text_field(row[2], MAX_TEXT_BYTES, "responsibility"))
    dto.update(_text_field(row[4], MAX_TEXT_BYTES, "task"))
    dto.update(_text_field(row[19], MAX_TEXT_BYTES, "error"))
    return dto


def _console_observations(database: Path, root: str, team_id: str) -> tuple[str | None, dict]:
    """Read the supervisor's atomically replaced, host-verified observations."""
    path = database.parent / "console-observation.json"
    try:
        with path.open("rb") as stream:
            data = json.loads(stream.read(1024 * 1024))
        stored_root = data.get("project_root") if isinstance(data, dict) else None
        if (not isinstance(data, dict)
                # Fail closed on a blank root: realpath("") resolves to the
                # server cwd, which must never satisfy the comparison.
                or not isinstance(stored_root, str) or not stored_root.strip()
                # Review #4: both writer and reader normalize through realpath,
                # so a symlinked root spelling on either side still matches.
                or os.path.realpath(stored_root) != os.path.realpath(root)
                or data.get("schema_version") != 1 or data.get("team_id") != team_id
                or data.get("session_match") is not True or data.get("error_kind")
                or not isinstance(data.get("members"), list)):
            return None, {}
        when = datetime.fromisoformat(data["observed_at"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None, {}
        items = {item["name"]: item for item in data["members"]
                 if isinstance(item, dict) and isinstance(item.get("name"), str)}
        return when.isoformat(), items
    except (OSError, ValueError, AttributeError, KeyError, TypeError, RecursionError):
        return None, {}


_ROLE_KEY_MAP: dict[str, str] = {
    "ceo": "ceo",
    "cto": "cto",
    "developer": "dev",
    "dev": "dev",
    "designer": "design",
    "design": "design",
    "tester": "test",
    "test": "test",
    "doc": "doc",
    "custom": "custom",
}

_MODEL_EFFORT_SUFFIXES = ("xhigh", "high", "medium", "low")


def _normalize_role_key(role: str | None) -> str:
    """Normalize role labels into the canonical 7-value UI/API role key."""
    if not isinstance(role, str):
        return "custom"
    return _ROLE_KEY_MAP.get(role.strip().lower(), "custom")


def _effort_from_model_suffix(model: str | None) -> str | None:
    """Extract effort suffix (-low/-medium/-high/-xhigh) without altering model."""
    if not isinstance(model, str) or not model:
        return None
    lowered = model.lower()
    for suffix in _MODEL_EFFORT_SUFFIXES:
        if lowered.endswith("-" + suffix) and len(lowered) > len(suffix) + 1:
            return suffix
    return None


def _launch_models_with_source(row: sqlite3.Row) -> tuple[str | None, str | None, str]:
    """Project model, reasoning effort, and effort source from private launch config."""
    config = _parse_json_container(row["opencode_config_content"])
    model = config.get("model") if isinstance(config, dict) else None
    effort = None
    args = _parse_json_container(row["agent_args_json"])
    tokens = iter(args if isinstance(args, list) else ())
    for token in tokens:
        if not isinstance(token, str):
            continue
        key, equal, val = token.partition("=")
        if key in {"--model", "-m"}:
            model = val if equal else next(tokens, None)
        elif key in {"--reasoning-effort", "--effort"}:
            raw_effort = val if equal else next(tokens, None)
            if isinstance(raw_effort, str):
                effort = raw_effort.strip('"')
        elif key in {"--config", "-c"}:
            value = val if equal else next(tokens, None)
            if isinstance(value, str):
                setting, _, literal = value.partition("=")
                if setting == "model_reasoning_effort":
                    effort = literal.strip('"')
                elif setting == "model":
                    model = literal.strip('"')
    # Config blobs and other arguments can contain credentials. Only return
    # recognized identifier values, never the command line or config itself.
    def identifier(value: Any) -> str | None:
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:+-]{0,199}", value):
            return value
        return None

    clean_model = identifier(model)
    clean_effort = identifier(effort)
    if clean_effort is not None:
        return clean_model, clean_effort, "explicit_arg"
    suffix_effort = _effort_from_model_suffix(clean_model)
    if suffix_effort is not None:
        return clean_model, suffix_effort, "model_suffix"
    return clean_model, None, "unconfigured"


def _launch_models(row: sqlite3.Row) -> tuple[str | None, str | None]:
    """Project only model and effort from private launch configuration."""
    model, effort, _ = _launch_models_with_source(row)
    return model, effort


_CEO_INIT_COLUMNS = (
    "project_id, canonical_ceo_name, state, team_id, teamcraft_session_id,"
    " native_session_id, terminal_id, protocol_version, protocol_hash,"
    " runtime_skill_hash, snapshot_digest, nonce_expires_at, nonce_consumed_at,"
    " detail, receipt_source, identity_mode, created_at, updated_at"
)


def _ceo_initialization_dto(row: Any) -> dict[str, Any]:
    """CEO initialization record without sensitive identity payloads.

    ``herdr_session_identity_json`` (socket path/device/inode) and
    ``live_process_identity_json`` (process fingerprint) are summarized to
    booleans; the nonce *hash* and raw audit material stay server-side.
    ``receipt_source`` is surfaced verbatim so a client can never mistake
    ``assumed_default`` for a trusted host receipt (review 12.17).
    """

    return {
        "project_id": str(row[0]),
        "canonical_ceo_name": str(row[1]),
        # Skill discovered / protocol read / initialized / failed /
        # incompatible / unknown are distinct — never implied from a prompt.
        "state": str(row[2]),
        "team_id": str(row[3]),
        "teamcraft_session_id": None if row[4] is None else str(row[4]),
        "native_session_id": None if row[5] is None else str(row[5]),
        "terminal_id": None if row[6] is None else str(row[6]),
        "protocol_version": None if row[7] is None else str(row[7]),
        "protocol_hash": None if row[8] is None else str(row[8]),
        "runtime_skill_hash": None if row[9] is None else str(row[9]),
        "snapshot_digest": None if row[10] is None else str(row[10]),
        "nonce_expires_at": None if row[11] is None else str(row[11]),
        "nonce_consumed": row[12] is not None,
        "detail": _text_field(row[13], MAX_TEXT_BYTES, "detail"),
        "receipt_source": str(row[14]),
        "identity_mode": str(row[15]),
        "has_herdr_session_identity": False,  # replaced below via extra column
        "has_live_process_identity": False,
        "created_at": str(row[16]),
        "updated_at": str(row[17]),
    }


_RECOVERY_SELECT = (
    "SELECT " + _RECOVERY_COLUMNS + " FROM commands"
    " WHERE kind LIKE ? AND json_valid(payload_json)"
)


def _recovery_action_dto(row: Any) -> dict[str, Any]:
    payload = _parse_json_container(row[3])
    payload = payload if isinstance(payload, dict) else {}
    evidence = _parse_json_container(row[4])
    evidence = evidence if isinstance(evidence, dict) else {}
    dto: dict[str, Any] = {
        "command_id": str(row[0]),
        "kind": str(row[2]),
        "action": str(row[2])[len(RECOVERY_KIND_PREFIX):],
        "state": str(row[5]),
        "task_id": payload.get("task_id"),
        "attempt_id": payload.get("attempt_id"),
        "attempt_no": payload.get("attempt_no"),
        "task_version": payload.get("task_version"),
        "actor": payload.get("actor"),
        "requested_at": str(row[6]),
        "updated_at": str(row[7]),
        "expires_at": None if row[8] is None else str(row[8]),
        "evidence": evidence,
        # Recovery result only exists once a command reached a settled
        # state; null is honest "not settled yet" (unknown stays unknown).
        "result": _parse_json_container(row[9]),
    }
    dto.update(_text_field(payload.get("reason"), MAX_TEXT_BYTES, "reason"))
    dto.update(_text_field(row[10], MAX_TEXT_BYTES, "note"))
    return dto


# ---------------------------------------------------------------------------
# The Query Service
# ---------------------------------------------------------------------------


def _strict_usage_rows(
    conn: sqlite3.Connection, project_id: str, task_id: str | None,
    rows: tuple[usage.UsageRecord, ...],
) -> list[tuple[usage.UsageRecord, usage.UsageRecord | None]]:
    """Batch equivalent of strict_task_records over a lenient ledger scan.

    The core reader re-decodes the entire project per task and raises on
    corrupt rows. Keep append order and original event identities here,
    including when a projected locality or billing source changes the digest.

    Locality authority mirrors :func:`teamcraft.usage.strict_task_records`
    exactly — frozen route/cloud evidence, then the sealed record's own
    stored locality, then ONLY the shared fallback
    :func:`teamcraft.usage._project_route_catalog` /
    :func:`teamcraft.usage._locality_fallback_place` helpers (``codex`` /
    ``claude`` harnesses and reserved cloud pairs classify as ``cloud``; a
    UNIQUE explicit route-catalog entry classifies as its declared
    ``local``/``cloud``; any catalog problem degrades silently to the
    unchanged NULL locality).  Both projections must stay same-source.
    """
    attempts = conn.execute(
        "SELECT a.id,t.id,a.status,a.finished_at,t.created_at,"
        "(SELECT role FROM members WHERE attempt_id=a.id LIMIT 1) "
        "FROM attempts a JOIN tasks t ON t.id=a.task_id "
        "WHERE t.project_id=? AND (? IS NULL OR t.id=?) ORDER BY t.id,a.attempt_no",
        (project_id, task_id, task_id)).fetchall()
    groups = {a[0]: [] for a in attempts}
    projected = {}
    for row in rows:
        if row.attempt_id in groups:
            groups[row.attempt_id].append(row)
        elif row.attempt_id is None and (task_id is None or row.task_id == task_id):
            # Project-only records have no Task/Attempt authority to resolve.
            if row.source not in usage.ADVISORY_USAGE_SOURCES:
                projected[row] = row

    evidence = {}
    for aid, eid, kind, owner, raw in conn.execute(
            "SELECT attempt_id,event_id,kind,task_id,payload_json FROM events "
            "WHERE project_id=? AND attempt_id IS NOT NULL AND kind IN "
            "('scheduler.cloud_reserved','route.decided','usage.session_binding',"
            "'usage.collection_requested','usage.collection_finalized',"
            "'usage.collection_reconciled')",
            (project_id,)):
        if aid in groups:
            evidence.setdefault(aid, []).append((eid, kind, owner, raw))

    missing = []
    # Lazy, read at most once per projection: the explicit route catalog is
    # only needed when some Attempt has no frozen locality evidence at all
    # (shared with usage.strict_task_records — one implementation, both paths).
    route_catalog = None
    route_catalog_read = False
    for aid, tid, status, finished, created, member_role in attempts:
        group = groups[aid]
        bindings = {}
        marker = None
        marker_event_id = None
        reconciled = None
        requested = cloud = local = False
        for eid, kind, owner, raw in evidence.get(aid, ()):
            try:
                data = json.loads(raw)
            except (TypeError, ValueError) as exc:
                raise ConflictError("malformed usage evidence") from exc
            if (not isinstance(data, dict) or owner not in (None, tid)
                    or data.get("attempt_id", aid) != aid):
                raise ConflictError("invalid usage evidence scope")
            if kind == "usage.session_binding":
                bindings[eid] = data
            elif kind == "usage.collection_finalized":
                if marker is not None or data.get("attempt_id") != aid or owner != tid:
                    raise ConflictError("inconsistent terminal marker")
                marker = data
                marker_event_id = eid
            elif kind == "usage.collection_reconciled":
                # A validated supersession of a finalized-UNAVAILABLE marker
                # (teamcraft.harness_usage.reconcile_terminal_usage): accepted
                # only against the one marker it names, declaring an exact
                # seal.  Malformed, duplicate, or conflicting markers fail
                # closed below; the finalized marker itself is untouched.
                if (reconciled is not None or data.get("attempt_id") != aid
                        or owner != tid):
                    raise ConflictError("inconsistent reconciled marker")
                reconciled = data
            elif kind == "usage.collection_requested":
                requested = True
            elif kind == "scheduler.cloud_reserved" or data.get("locality") == "cloud":
                cloud = True
            elif data.get("catalog_digest") and data.get("locality") == "local":
                local = True
        if reconciled is not None:
            # The reconciled marker becomes the seal authority ONLY when it
            # supersedes the one finalized-unavailable marker of this Attempt
            # and declares exact; anything else is a conflict, never a guess.
            if (marker is None or marker.get("status") != "unavailable"
                    or reconciled.get("supersedes_event_id") != marker_event_id
                    or reconciled.get("status") != "exact"):
                raise ConflictError("conflicting reconciled marker")
            marker = reconciled
        state = marker.get("status") if marker else None
        required = (cloud or bindings or
                    any(r.source == usage.HARNESS_SESSION_LEDGER_SOURCE for r in group)
                    or ((requested or marker is not None) and state != "not_applicable"))
        if not required:
            for row in group:
                if row.source not in usage.ADVISORY_USAGE_SOURCES or row.locality == "local":
                    projected[row] = row
                elif local and row.locality is None:
                    projected[row] = replace(row, locality="local")
            continue

        sealed = None
        # A corrupt ledger row may have been withheld by the lenient scan.
        # Never substitute the report for an unreadable sealed measurement.
        if state == "exact" and any(r.usage_id == marker.get("usage_id") for r in group):
            sealed = usage._sealed_record(conn, project_id, tid, aid, marker, bindings, group)
            if reconciled is not None and \
                    sealed.record_digest != reconciled.get("record_digest"):
                raise ConflictError("conflicting reconciled marker")
        role = sealed.role if sealed else ("ceo" if member_role == "ceo" else "worker")
        bills = []
        for row in group:
            if row.source in usage.ADVISORY_USAGE_SOURCES:
                continue
            if row.role != role or row.source == "wake_ledger":
                projected[row] = row
            elif row.source_attests_cost:
                bills.append(row)
        place = "cloud" if cloud else "local" if local else None
        if sealed and not place:
            place = sealed.locality
        if place is None and sealed is not None:
            # Shared fallback (identical helpers to usage.strict_task_records):
            # frozen evidence wins, a reserved cloud pair classifies as cloud,
            # a unique catalog entry as its declared locality, and any catalog
            # problem degrades silently to the unchanged NULL locality.
            if not route_catalog_read:
                route_catalog_read = True
                route_catalog = usage._project_route_catalog(conn, project_id)
            place = usage._locality_fallback_place(route_catalog, sealed)
        if sealed:
            projected[sealed] = usage._with_billing(
                replace(sealed, locality=place), bills)
        elif status in TERMINAL_ATTEMPT_STATUSES or requested or marker is not None:
            metadata = usage._attempt_usage_metadata(conn, aid)
            unavailable = usage.UsageRecord(
                role=role, source=usage.HARNESS_SESSION_LEDGER_SOURCE, precision="unavailable",
                harness=metadata["harness"], provider=metadata["provider"],
                model=metadata["model"], locality=place, task_id=tid,
                attempt_id=aid, recorded_at=finished or created)
            if unavailable.locality is None and metadata["harness"] is not None:
                if not route_catalog_read:
                    route_catalog_read = True
                    route_catalog = usage._project_route_catalog(conn, project_id)
                unavailable = replace(
                    unavailable,
                    locality=usage._locality_fallback_place(route_catalog, unavailable))
            missing.append(unavailable)
    return ([(projected[r], r) for r in rows if r in projected]
            + [(r, None) for r in missing])


_DONE_TASK_STATUSES = frozenset({"done"})
_IN_PROGRESS_TASK_STATUSES = frozenset({"running", "verifying", "ready_to_merge"})
_PENDING_TASK_STATUSES = frozenset({"pending", "ready", "draft"})
_ATTENTION_TASK_STATUSES = frozenset({"blocked", "failed", "needs_human"})
_CANCELLED_TASK_STATUSES = frozenset({"cancelled"})


def _task_breakdown(tasks: Any) -> dict[str, int]:
    """Classify tasks into mutually-exclusive delivery buckets plus effective progress."""
    done = 0
    in_progress = 0
    pending = 0
    attention = 0
    cancelled = 0
    for task in tasks:
        status = task["status"]
        if status in _DONE_TASK_STATUSES:
            done += 1
        elif status in _IN_PROGRESS_TASK_STATUSES:
            in_progress += 1
        elif status in _PENDING_TASK_STATUSES:
            pending += 1
        elif status in _CANCELLED_TASK_STATUSES:
            cancelled += 1
        elif status in _ATTENTION_TASK_STATUSES:
            attention += 1
        else:
            attention += 1
    total = done + in_progress + pending + attention + cancelled
    effective_total = total - cancelled
    remaining = effective_total - done
    return {
        "total": total,
        "done": done,
        "in_progress": in_progress,
        "pending": pending,
        "attention": attention,
        "cancelled": cancelled,
        "effective_total": effective_total,
        "remaining": remaining,
    }


_HISTORICAL_ARCHIVE_REASON_PREFIXES = (
    "historical_delivery_record_closed:",
    "historical_review_record_closed:",
)
_ABANDONED_REASON_PREFIX = "released_assignment_abandoned:"


def _classify_task_cancel_context(
    task_id: str,
    task_version: int | None,
    payload_raw: Any,
) -> str | None:
    """Derive a closed-enum cancel context from one ``task.cancelled`` payload."""
    try:
        payload = json.loads(str(payload_raw))
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("status") != "cancelled":
        return None
    if "task_id" in payload and payload.get("task_id") != task_id:
        return None
    if "version" in payload:
        ev_version = payload.get("version")
        if (
            task_version is None
            or isinstance(ev_version, bool)
            or not isinstance(ev_version, int)
            or ev_version != task_version
        ):
            return None
    reason = payload.get("reason")
    if not isinstance(reason, str):
        return None
    if (
        payload.get("previous_status") == "verifying"
        and reason.startswith(_HISTORICAL_ARCHIVE_REASON_PREFIXES)
    ):
        return "historical_archive"
    if reason.startswith(_ABANDONED_REASON_PREFIX):
        return "abandoned"
    return None


def _batch_task_cancel_contexts(
    conn: sqlite3.Connection,
    project_id: str,
    cancelled_tasks: dict[str, int | None],
) -> dict[str, str | None]:
    """Batch-derive ``task_cancel_context`` from the latest ``task.cancelled`` event."""
    if not cancelled_tasks:
        return {}
    task_ids = sorted(cancelled_tasks)
    placeholders = ", ".join("?" for _ in task_ids)
    rows = conn.execute(
        "SELECT task_id, payload_json FROM events"
        f" WHERE project_id = ? AND kind = 'task.cancelled' AND task_id IN ({placeholders})"
        " ORDER BY seq DESC",
        (project_id, *task_ids),
    ).fetchall()
    contexts: dict[str, str | None] = {}
    for ev_task_id, payload_raw in rows:
        if ev_task_id in contexts:
            continue
        contexts[ev_task_id] = _classify_task_cancel_context(
            str(ev_task_id),
            cancelled_tasks.get(str(ev_task_id)),
            payload_raw,
        )
    return contexts


class QueryService:
    """Read-only snapshot queries over the TeamCraft core database."""

    def __init__(self, database_path: str | Path) -> None:
        text = str(database_path).strip() if database_path is not None else ""
        if not text:
            raise ValidationError("database_path must be a non-empty path")
        self._db_path = Path(text)

    @classmethod
    def for_project_root(cls, project_root: str | Path) -> QueryService:
        """Service over ``<root>/.teamcraft/teamcraft.db`` (not created)."""

        from .fresh_start import DATABASE_FILENAME, RUNTIME_DIRNAME

        return cls(Path(project_root) / RUNTIME_DIRNAME / DATABASE_FILENAME)

    @property
    def database_path(self) -> Path:
        return self._db_path

    # -- read channel ---------------------------------------------------------

    @contextlib.contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        """One fresh strict read-only connection, schema-gated.

        ``mode=ro`` physically refuses DDL/DML and never creates a missing
        file; the version gate mirrors the core's ``require_head`` so the
        API never serves a schema it does not understand.
        """

        if not self._db_path.is_file():
            raise QueryUnavailableError(
                "the TeamCraft runtime database is not initialized"
            )
        uri = self._db_path.as_uri() + "?mode=ro"
        try:
            conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        except sqlite3.Error as exc:
            raise QueryUnavailableError(
                "the TeamCraft runtime database is not readable"
            ) from exc
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version != storage.SCHEMA_VERSION:
                raise QueryUnavailableError(
                    f"core schema v{version} is not readable by this build "
                    f"(head v{storage.SCHEMA_VERSION})"
                )
            yield conn
        except QueryUnavailableError:
            raise
        except sqlite3.Error as exc:
            raise QueryUnavailableError(
                "the TeamCraft runtime database read failed"
            ) from exc
        finally:
            conn.close()

    # -- shared internal queries ----------------------------------------------

    def _require_project(self, conn: sqlite3.Connection, project_id: str) -> Any:
        row = conn.execute(
            f"SELECT {_PROJECT_COLUMNS} FROM projects WHERE id = ?",
            (_entity_id(project_id, "project_id"),),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        return row

    def _require_task(self, conn: sqlite3.Connection, task_id: str) -> Any:
        row = conn.execute(
            f"SELECT {_TASK_COLUMNS} FROM tasks WHERE id = ?",
            (_entity_id(task_id, "task_id"),),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"task not found: {task_id}")
        return row

    # -- Projects -------------------------------------------------------------

    def list_projects(self, *, limit: int | None = None, offset: int | None = None) -> dict[str, Any]:
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0])
            rows = conn.execute(
                f"SELECT {_PROJECT_COLUMNS} FROM projects"
                " ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?",
                (page_limit, page_offset),
            ).fetchall()
        return _page_payload([_project_dto(row) for row in rows], page_limit, page_offset, total)

    def get_project(self, project_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return _project_dto(self._require_project(conn, project_id))

    def project_snapshot(self, project_id: str) -> dict[str, Any]:
        """One consistent read snapshot of a project's layered state."""

        with self._read() as conn:
            conn.execute("BEGIN")
            project = _project_dto(self._require_project(conn, project_id))

            def group_by_status(sql: str, params: tuple[Any, ...], canonical: tuple[str, ...]) -> dict[str, int]:
                counts = {status: 0 for status in canonical}
                for value, count in conn.execute(sql, params).fetchall():
                    counts[str(value)] = int(count)
                return counts

            tasks_by_status = group_by_status(
                "SELECT status, COUNT(*) FROM tasks WHERE project_id = ?"
                " GROUP BY status",
                (project["id"],),
                TASK_STATUSES,
            )
            attempts_by_status = group_by_status(
                "SELECT a.status, COUNT(*) FROM attempts a"
                " JOIN tasks t ON t.id = a.task_id WHERE t.project_id = ?"
                " GROUP BY a.status",
                (project["id"],),
                ATTEMPT_STATUSES,
            )
            sessions_by_state = group_by_status(
                "SELECT s.state, COUNT(*) FROM sessions s"
                " JOIN attempts a ON a.id = s.attempt_id"
                " JOIN tasks t ON t.id = a.task_id WHERE t.project_id = ?"
                " GROUP BY s.state",
                (project["id"],),
                SESSION_STATES,
            )
            wakes_by_state = group_by_status(
                "SELECT state, COUNT(*) FROM wakes WHERE project_id = ?"
                " GROUP BY state",
                (project["id"],),
                tuple(sorted(WAKE_STATES)),
            )
            # SSE cursors span every project in this database.
            stream_cursor = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
            event_seq = int(
                conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM events WHERE project_id = ?",
                    (project["id"],),
                ).fetchone()[0]
            )
            cursor_row = conn.execute(
                f"SELECT {_WAKE_CURSOR_COLUMNS} FROM wake_cursors"
                " WHERE project_id = ? AND target_ceo_name = 'ceo'",
                (project["id"],),
            ).fetchone()
            init_row = conn.execute(
                "SELECT "
                + _CEO_INIT_COLUMNS
                + ", herdr_session_identity_json, live_process_identity_json"
                " FROM ceo_initializations WHERE project_id = ?",
                (project["id"],),
            ).fetchone()
        ceo_state: str | None = None
        if init_row is not None:
            ceo_state = str(init_row[2])
        return {
            "project": project,
            "counts": {
                "tasks_by_status": tasks_by_status,
                "attempts_by_status": attempts_by_status,
                "sessions_by_state": sessions_by_state,
                "wakes_by_state": wakes_by_state,
            },
            "event_seq": event_seq,
            "stream_cursor": stream_cursor,
            "wake_cursor": (
                _wake_cursor_dto(cursor_row) if cursor_row is not None else None
            ),
            "ceo_initialization_state": ceo_state,
        }

    def list_milestones(self, project_id: str) -> dict[str, Any]:
        """Return project-plan milestones with task progress, breakdown, and DAG edges.

        This projection intentionally derives counts from the task authority,
        never from agent liveness or attempt state.
        """
        project_id = _entity_id(project_id, "project_id")
        with self._read() as conn:
            conn.execute("BEGIN")
            self._require_project(conn, project_id)
            stages = milestones.project_milestones(conn, project_id)
            task_order: list[str] = []
            tasks: dict[str, dict[str, Any]] = {}
            for task_id, title, state in conn.execute(
                "SELECT id, title, status FROM tasks WHERE project_id=?"
                " ORDER BY priority DESC, created_at ASC, id ASC",
                (project_id,),
            ):
                task_id = str(task_id)
                task_order.append(task_id)
                tasks[task_id] = {
                    "id": task_id,
                    "title": _clip_bytes(title, MAX_TITLE_BYTES)[0],
                    "status": str(state),
                    "depends_on": [],
                    "required_by": [],
                    "assignees": [],
                }
            for task_id, dependency in conn.execute(
                "SELECT d.task_id, d.depends_on_id FROM task_dependencies d"
                " JOIN tasks t ON t.id=d.task_id WHERE t.project_id=? ORDER BY d.task_id, d.depends_on_id",
                (project_id,),
            ):
                if task_id in tasks and dependency in tasks:
                    tasks[task_id]["depends_on"].append(str(dependency))
                    tasks[dependency]["required_by"].append(str(task_id))
            for member_name, member_role, task_id in conn.execute(
                "SELECT m.name, m.role, m.task_id FROM members m"
                " JOIN tasks t ON t.id = m.task_id"
                " WHERE t.project_id = ? AND m.task_id IS NOT NULL"
                " ORDER BY m.name ASC",
                (project_id,),
            ):
                tid = str(task_id)
                if tid in tasks:
                    tasks[tid]["assignees"].append({
                        "name": str(member_name),
                        "role": str(member_role),
                    })
        items = []
        assigned_task_ids: set[str] = set()
        for stage in stages:
            stage_task_ids = set(stage.task_ids)
            assigned = [tasks[key] for key in task_order if key in stage_task_ids]
            assigned_task_ids.update(task["id"] for task in assigned)
            accepted = sum(task["status"] == "done" for task in assigned)
            blocked = sum(task["status"] == "blocked" or
                          any(tasks[key]["status"] != "done" for key in task["depends_on"])
                          for task in assigned)
            items.append({
                "id": stage.id, "project_id": project_id,
                "title": _clip_bytes(stage.title, MAX_TITLE_BYTES)[0],
                "description": _clip_bytes(stage.description, MAX_TEXT_BYTES)[0],
                "status": stage.status, "position": stage.position,
                "created_at": stage.created_at, "updated_at": stage.updated_at,
                "task_counts": {"total": len(assigned), "done": accepted,
                                "open": len(assigned) - accepted, "blocked": blocked},
                "task_breakdown": _task_breakdown(assigned),
                "tasks": assigned,
            })
        unassigned_tasks = [tasks[key] for key in task_order if key not in assigned_task_ids]
        unassigned_active_count = sum(
            1 for task in unassigned_tasks if task["status"] not in {"done", "cancelled"}
        )
        milestone_counts = {
            "total": len(stages),
            "planned": sum(1 for stage in stages if stage.status == "planned"),
            "active": sum(1 for stage in stages if stage.status == "active"),
            "blocked": sum(1 for stage in stages if stage.status == "blocked"),
            "completed": sum(1 for stage in stages if stage.status == "completed"),
        }
        summary = {
            "milestone_counts": milestone_counts,
            "task_breakdown": _task_breakdown(tasks[key] for key in task_order),
            "unassigned_count": len(unassigned_tasks),
            "unassigned_active_count": unassigned_active_count,
        }
        return {
            "items": items,
            "total": len(items),
            "summary": summary,
            "unassigned_tasks": unassigned_tasks,
        }

    def export_milestones_plan(self, project_id: str) -> dict[str, Any]:
        """Read-only export of a project's milestones as canonical schema v1 plan."""
        project_id = _entity_id(project_id, "project_id")
        with self._read() as conn:
            conn.execute("BEGIN")
            self._require_project(conn, project_id)
            return milestone_sync.export_project_milestones_plan(conn, project_id)

    # -- Tasks ---------------------------------------------------------------

    def list_tasks(
        self,
        project_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        status = _choice(status, frozenset(TASK_STATUSES), "status")
        kind = _choice(kind, frozenset(TASK_KINDS), "kind")
        page_limit, page_offset = _page(limit, offset)
        clauses = ["project_id = ?"]
        params: list[Any] = [_entity_id(project_id, "project_id")]
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where = " AND ".join(clauses)
        with self._read() as conn:
            self._require_project(conn, project_id)
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM tasks WHERE {where}", tuple(params)).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_TASK_COLUMNS} FROM tasks WHERE {where}"
                # Same ordering authority as domain.list_tasks.
                " ORDER BY priority DESC, created_at ASC, id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload([_task_dto(row) for row in rows], page_limit, page_offset, total)

    def get_task(self, task_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = self._require_task(conn, task_id)
            depends_on, required_by = self._dependency_edges(conn, str(row[0]))
        dto = _task_dto(row)
        dto["depends_on"] = depends_on
        dto["required_by"] = required_by
        return dto

    def list_dependencies(self, task_id: str) -> dict[str, Any]:
        with self._read() as conn:
            self._require_task(conn, task_id)
            depends_on, required_by = self._dependency_edges(conn, str(task_id))
        return {"task_id": str(task_id), "depends_on": depends_on, "required_by": required_by}

    @staticmethod
    def _dependency_edges(conn: sqlite3.Connection, task_id: str) -> tuple[list[str], list[str]]:
        depends_on = [
            str(row[0])
            for row in conn.execute(
                "SELECT depends_on_id FROM task_dependencies WHERE task_id = ?"
                " ORDER BY depends_on_id",
                (task_id,),
            ).fetchall()
        ]
        required_by = [
            str(row[0])
            for row in conn.execute(
                "SELECT task_id FROM task_dependencies WHERE depends_on_id = ?"
                " ORDER BY task_id",
                (task_id,),
            ).fetchall()
        ]
        return depends_on, required_by

    # -- Dependency DAG (M6-01, read-only visualization) -----------------------
    #
    # One server-side graph read for the console's DAG view (roadmap 9.6
    # M6-01).  The graph is DERIVED exclusively from durable facts — the
    # same ``tasks`` and ``task_dependencies`` rows the CLI and
    # ``list_dependencies`` read — so the UI's arrows are byte-for-byte the
    # core's edges (roadmap acceptance: "UI 与后端依赖一致").  Nothing here
    # writes: this surface adds no edge, moves no node, and cannot close a
    # cycle; the Core's ``add_dependency`` cycle check remains the single
    # authority (``acyclic``/``cycle_nodes`` verify the invariant instead of
    # assuming it).  Blocker explanations are structured facts, not guesses:
    # ``unmet_dependencies`` mirrors the domain's own "dependency not DONE"
    # predicate (``_UNFINISHED_DEPS_SQL``) and ``blocking_path`` walks that
    # same predicate upstream, bounded and flagged.

    def project_dependency_graph(
        self,
        project_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        """Read-only dependency DAG for one project.

        ``nodes`` carry the durable Task facts (status, kind/role, risk)
        plus derived topological ``depth``, dependency id lists, unmet
        dependency blockers and the runtime members assigned to each Task.
        ``edges`` are ``{"source": depends_on_id, "target": task_id}`` —
        read the arrow as "source must reach DONE before target is
        dependency-clear".  Filters (status/kind) and pagination apply to
        ``nodes`` only; edges pointing outside the returned page are
        reported in ``edges_outside_page`` instead of silently dropped.
        """

        status = _choice(status, frozenset(TASK_STATUSES), "status")
        kind = _choice(kind, frozenset(TASK_KINDS), "kind")
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            project = self._require_project(conn, project_id)
            task_rows = conn.execute(
                "SELECT id, title, kind, status, risk, priority, paused"
                " FROM tasks WHERE project_id = ?"
                # Same ordering authority as domain.list_tasks / list_tasks.
                " ORDER BY priority DESC, created_at ASC, id ASC",
                (str(project[0]),),
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT d.task_id, d.depends_on_id FROM task_dependencies d"
                " JOIN tasks t ON t.id = d.task_id WHERE t.project_id = ?"
                " ORDER BY d.task_id ASC, d.depends_on_id ASC",
                (str(project[0]),),
            ).fetchall()
            member_rows = conn.execute(
                "SELECT name, role, phase, task_id FROM members"
                " WHERE task_id IS NOT NULL ORDER BY name ASC"
            ).fetchall()

        # -- full-graph facts (independent of filters, so filtering never
        #     relabels or repositions a node's durable semantics) ----------
        tasks: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for row in task_rows:
            task_id = str(row[0])
            tasks[task_id] = {
                "id": task_id,
                "title": str(row[1]),
                "kind": str(row[2]),
                "status": str(row[3]),
                "risk": str(row[4]),
                "priority": int(row[5]),
                "paused": bool(int(row[6])),
            }
            order.append(task_id)

        depends: dict[str, list[str]] = {tid: [] for tid in order}
        required_by: dict[str, list[str]] = {tid: [] for tid in order}
        edges_all: list[tuple[str, str]] = []
        for task_id, depends_on_id in ((str(r[0]), str(r[1])) for r in edge_rows):
            # Defensive: an edge naming a task outside this project's read
            # (should be impossible through core paths) is surfaced in the
            # dangling report, never rendered as a confirmed arrow.
            if task_id not in tasks or depends_on_id not in tasks:
                continue
            depends[task_id].append(depends_on_id)
            required_by[depends_on_id].append(task_id)
            edges_all.append((depends_on_id, task_id))

        # Kahn longest-path depth over the FULL project graph.  Nodes left
        # after the sweep are in (or downstream of) a cycle — the Core
        # forbids cycles at write time, so this is a tamper/self-consistency
        # signal, reported honestly rather than rendered as a fake layout.
        pending_counts = {tid: len(depends[tid]) for tid in order}
        depth: dict[str, int | None] = {
            tid: (0 if pending_counts[tid] == 0 else None) for tid in order
        }
        queue = [tid for tid in order if pending_counts[tid] == 0]
        visited = 0
        while queue:
            current = queue.pop(0)
            visited += 1
            for nxt in required_by[current]:
                current_depth = depth[current]
                if depth[nxt] is None or (
                    current_depth is not None and current_depth + 1 > depth[nxt]
                ):
                    depth[nxt] = (current_depth or 0) + 1
                pending_counts[nxt] -= 1
                if pending_counts[nxt] == 0:
                    queue.append(nxt)
        cycle_nodes: list[str] = []
        if visited != len(order):
            cycle_nodes = sorted(
                tid for tid in order
                if pending_counts[tid] > 0 or depth[tid] is None)

        def _unmet(task_id: str) -> list[dict[str, Any]]:
            return [
                {
                    "id": dep,
                    "status": tasks[dep]["status"],
                    "title": _clip_bytes(tasks[dep]["title"], MAX_TITLE_BYTES)[0],
                }
                for dep in depends[task_id]
                if tasks[dep]["status"] != "done"
            ]

        def _blocking_path(task_id: str) -> tuple[list[dict[str, Any]], bool]:
            """BFS upstream through unmet dependencies (bounded)."""

            path: list[dict[str, Any]] = []
            seen = {task_id}
            frontier = [dep["id"] for dep in _unmet(task_id)]
            truncated = False
            while frontier and len(path) < MAX_BLOCKING_CHAIN_NODES:
                current = frontier.pop(0)
                if current in seen:
                    continue
                seen.add(current)
                path.append({
                    "id": current,
                    "status": tasks[current]["status"],
                    "title": _clip_bytes(tasks[current]["title"], MAX_TITLE_BYTES)[0],
                })
                frontier.extend(dep["id"] for dep in _unmet(current))
            if frontier and len(path) >= MAX_BLOCKING_CHAIN_NODES:
                truncated = True
            return path, truncated

        assignees: dict[str, list[dict[str, str]]] = {}
        for name, role, phase, raw_task_id in member_rows:
            if raw_task_id is None:
                continue
            assignees.setdefault(str(raw_task_id), []).append({
                "name": str(name),
                "role": str(role),
                "phase": str(phase),
            })

        # -- filtered page ------------------------------------------------------
        filtered = [
            tid for tid in order
            if (status is None or tasks[tid]["status"] == status)
            and (kind is None or tasks[tid]["kind"] == kind)
        ]
        page_ids = filtered[page_offset:page_offset + page_limit]
        page_id_set = set(page_ids)

        nodes: list[dict[str, Any]] = []
        for tid in page_ids:
            info = tasks[tid]
            path, path_truncated = _blocking_path(tid)
            unmet = _unmet(tid)
            dto: dict[str, Any] = {
                "id": tid,
                "kind": info["kind"],
                "role": info["kind"],
                "status": info["status"],
                "risk": info["risk"],
                "priority": info["priority"],
                "paused": info["paused"],
                "depth": depth[tid],
                "depends_on": sorted(depends[tid]),
                "required_by": sorted(required_by[tid]),
                "assignees": assignees.get(tid, []),
                "unmet_dependencies": unmet,
                "blocking_path": path,
                "blocking_path_truncated": path_truncated,
                "blocked_by_dependencies": bool(unmet),
                "status_blocked": info["status"] == "blocked",
            }
            dto.update(_text_field(info["title"], MAX_TITLE_BYTES, "title"))
            nodes.append(dto)

        edges: list[dict[str, Any]] = []
        outside: list[dict[str, str]] = []
        for source, target in edges_all:
            if source in page_id_set and target in page_id_set:
                edges.append({
                    "source": source,
                    "target": target,
                    "satisfied": tasks[source]["status"] == "done",
                })
            elif len(outside) < MAX_OUTSIDE_PAGE_EDGES:
                outside.append({"source": source, "target": target})

        depths = [depth[tid] for tid in order if depth[tid] is not None]
        return {
            "project_id": str(project[0]),
            "filters": {"status": status, "kind": kind},
            "edge_semantics": (
                "source -> target means source must reach DONE before the "
                "target is dependency-clear; edges are read verbatim from "
                "task_dependencies and never editable through this surface"
            ),
            "acyclic": visited == len(order),
            "cycle_nodes": cycle_nodes,
            "nodes": nodes,
            "edges": edges,
            "edges_outside_page": outside,
            "stats": {
                "tasks_total": len(order),
                "edges_total": len(edges_all),
                "nodes_in_view": len(nodes),
                "edges_in_view": len(edges),
                "edges_outside_page": len(outside),
                "blocked_tasks": sum(
                    1 for tid in order if tasks[tid]["status"] == "blocked"),
                "dependency_blocked_tasks": sum(
                    1 for tid in order if _unmet(tid)),
                "roots": sum(1 for tid in order if depth[tid] == 0),
                "max_depth": max(depths) if depths else None,
            },
            "page": {
                "limit": page_limit,
                "offset": page_offset,
                "total": len(filtered),
                "has_more": page_offset + len(page_ids) < len(filtered),
            },
            "notes": [
                "every arrow is a durable task_dependencies row — identical "
                "to GET /tasks/{id}/dependencies; this view writes nothing "
                "and cannot create cycles (the Core's add_dependency check is "
                "the only edge authority)",
                "unmet_dependencies lists depends-on tasks whose status is "
                "not DONE (the same predicate the Core uses to refuse "
                "dispatch); an empty list means dependency-clear, not done",
                "status 'blocked' is the Core's own Task state and may come "
                "from Core transitions beyond dependencies — the two facts "
                "are reported separately and never merged",
                "depth is the longest dependency-chain level over the FULL "
                "project graph, so filters reposition nothing they hide",
            ],
        }

    # -- Attempts --------------------------------------------------------------

    def list_attempts(
        self,
        task_id: str,
        *,
        status: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        status = _choice(status, frozenset(ATTEMPT_STATUSES), "status")
        page_limit, page_offset = _page(limit, offset)
        clauses = ["task_id = ?"]
        params: list[Any] = [_entity_id(task_id, "task_id")]
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = " AND ".join(clauses)
        with self._read() as conn:
            self._require_task(conn, task_id)
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM attempts WHERE {where}", tuple(params)).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_ATTEMPT_COLUMNS} FROM attempts WHERE {where}"
                " ORDER BY attempt_no ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload(
            [_attempt_summary_dto(row) for row in rows], page_limit, page_offset, total
        )

    def get_attempt(self, attempt_id: str) -> dict[str, Any]:
        attempt_id = _entity_id(attempt_id, "attempt_id")
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_ATTEMPT_COLUMNS} FROM attempts WHERE id = ?",
                (attempt_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"attempt not found: {attempt_id}")
            brief_row = conn.execute(
                f"SELECT {_BRIEF_COLUMNS} FROM attempt_briefs WHERE attempt_id = ?",
                (attempt_id,),
            ).fetchone()
            delivery_row = conn.execute(
                f"SELECT {_PROMPT_DELIVERY_COLUMNS} FROM prompt_deliveries"
                " WHERE attempt_id = ? ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                (attempt_id,),
            ).fetchone()
            session_rows = conn.execute(
                f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE attempt_id = ?"
                " ORDER BY created_at ASC, id ASC",
                (attempt_id,),
            ).fetchall()
            report_rows = conn.execute(
                f"SELECT {_WORKER_REPORT_COLUMNS} FROM worker_reports"
                " WHERE attempt_id = ? ORDER BY id ASC",
                (attempt_id,),
            ).fetchall()
            # A corrupt capability record must not 500 the attempt detail:
            # degrade ONLY this field (snapshot null + explicit error code),
            # every other attempt fact stays intact (single-entity analogue
            # of the M1 roster per-member degradation).
            capability_snapshot: dict[str, Any] | None = None
            capability_error: str | None = None
            try:
                capability_snapshot = providers.get_attempt_capabilities(
                    conn, attempt_id)
            except ConflictError as exc:
                # The provider's failure vocabulary distinguishes a malformed
                # payload from a digest mismatch; anything unrecognized
                # degrades as "malformed" (safe default, no text echoed).
                capability_error = (
                    "digest_mismatch" if "digest mismatch" in str(exc)
                    else "malformed")
        dto = _attempt_summary_dto(row)
        # Layered view: Task status (via task_id), Attempt status (here),
        # and Session live signals (sessions[]) stay three separate facts.
        dto["brief"] = _brief_dto(brief_row) if brief_row is not None else None
        dto["prompt_delivery"] = (
            _prompt_delivery_dto(delivery_row) if delivery_row is not None else None
        )
        dto["sessions"] = [_session_dto(item) for item in session_rows]
        dto["worker_reports"] = [_worker_report_dto(item) for item in report_rows]
        dto["capability_snapshot"] = capability_snapshot
        dto["capability_error"] = capability_error
        return dto

    def get_project_capabilities(self, project_id: str) -> dict[str, Any]:
        """Latest durable probe per Harness/Provider with fail-closed health."""

        with self._read() as conn:
            self._require_project(conn, project_id)
            snapshots = providers.latest_capability_probes(conn, project_id)
        return {
            "project_id": project_id,
            "items": [
                {
                    **snapshot.payload(),
                    "snapshot_digest": snapshot.snapshot_digest,
                    "effective_health": snapshot.effective_health(),
                }
                for snapshot in snapshots
            ],
        }

    def get_session(self, session_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE id = ?",
                (_entity_id(session_id, "session_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"session not found: {session_id}")
        return _session_dto(row)

    # -- Agents and runtime members -------------------------------------------

    def project_roster(self, project_id: str, *, limit: int | None = None,
                       offset: int | None = None) -> dict[str, Any]:
        """Current runtime members, scoped by their runtime root and Task."""
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            conn.execute("BEGIN")
            project = _project_dto(self._require_project(conn, project_id))
            conn.row_factory = sqlite3.Row
            scope = """
                FROM members m
                JOIN runtime_meta r ON r.id = 1
                LEFT JOIN tasks t ON t.id = m.task_id
                WHERE r.project_root = ?
                  AND (m.task_id IS NULL OR t.project_id = ?)
            """
            params = (project["repo_path"], project_id)
            total = conn.execute("SELECT COUNT(*) " + scope, params).fetchone()[0]
            columns = ", ".join("m." + col.strip() for col in _MEMBER_COLUMNS.split(","))
            rows = conn.execute(
                f"SELECT {columns}, t.title AS task_title, t.status AS task_status,"
                " t.version AS task_version " + scope
                + " ORDER BY m.created_at, m.name LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
            cancelled_tasks = {
                str(row["task_id"]): (None if row["task_version"] is None else int(row["task_version"]))
                for row in rows
                if row["task_status"] == "cancelled" and row["task_id"] is not None
            }
            cancel_contexts = _batch_task_cancel_contexts(conn, project_id, cancelled_tasks)
            team = conn.execute("SELECT team_id FROM runtime_meta WHERE project_root=?",
                                (project["repo_path"],)).fetchone()
            timestamp, observations = (_console_observations(
                self.database_path, project["repo_path"], team[0]
            ) if team else (None, {}))
            members = []
            for row in rows:
                member = _member_dto(row)
                launch_configured, effort, effort_source = _launch_models_with_source(row)
                runtime = conn.execute(
                    """
                    SELECT a.status AS attempt_status, a.started_at, a.finished_at, a.branch,
                           s.state AS session_state, s.last_observed_at,
                           g.model AS agent_model, g.provider AS agent_provider,
                           (SELECT MAX(recorded_at) FROM worker_reports w
                            WHERE w.attempt_id = a.id) AS last_report_at
                    FROM attempts a JOIN tasks t ON t.id = a.task_id
                    LEFT JOIN agents g ON g.id = a.agent_id
                    LEFT JOIN sessions s ON s.id = ? AND s.attempt_id = a.id
                    WHERE a.id = ? AND t.id = ? AND t.project_id = ?
                    """, (row["session_id"], row["attempt_id"], row["task_id"], project_id)
                ).fetchone()
                records = []
                selected = {}
                frozen_locality: str | None = None
                degraded = False
                if runtime:
                    try:
                        selection = providers.get_attempt_capabilities(conn, row["attempt_id"])
                        selected = (selection or {}).get("selection", {})
                        usage_rows = conn.execute(
                            "SELECT payload_json FROM events"
                            " WHERE project_id=? AND attempt_id=? AND kind=? ORDER BY seq",
                            (project_id, row["attempt_id"], usage.USAGE_EVENT),
                        )
                        records = [usage.decode_usage_event(item[0]) for item in usage_rows]
                        loc_rows = conn.execute(
                            "SELECT kind, task_id, payload_json FROM events"
                            " WHERE project_id=? AND attempt_id=? AND kind IN"
                            " ('scheduler.cloud_reserved', 'route.decided') ORDER BY seq",
                            (project_id, row["attempt_id"]),
                        ).fetchall()
                        loc_cloud = False
                        loc_local = False
                        loc_invalid = False
                        for ev_kind, ev_task_id, ev_raw in loc_rows:
                            try:
                                ev_data = json.loads(str(ev_raw))
                            except (TypeError, ValueError):
                                loc_invalid = True
                                break
                            if (
                                not isinstance(ev_data, dict)
                                or ev_task_id not in (None, row["task_id"])
                                or ev_data.get("attempt_id", row["attempt_id"]) != row["attempt_id"]
                            ):
                                loc_invalid = True
                                break
                            if ev_kind == "scheduler.cloud_reserved" or ev_data.get("locality") == "cloud":
                                loc_cloud = True
                            elif ev_data.get("catalog_digest") and ev_data.get("locality") == "local":
                                loc_local = True
                        if not loc_invalid and not (loc_cloud and loc_local):
                            if loc_cloud:
                                frozen_locality = "cloud"
                            elif loc_local:
                                frozen_locality = "local"
                    except (ConflictError, DomainError):
                        # Review M1: one malformed ledger record (usage event or
                        # capability snapshot) must not 500 the roster.  Degrade
                        # THIS member's ledger-derived fields to null; every
                        # other member and the endpoint itself stay intact.
                        degraded = True
                        selected = {}
                        records = []
                        frozen_locality = None
                observed = next((record for record in reversed(records) if record.model), None)
                reported = observed.model if observed else None
                if launch_configured:
                    configured = launch_configured
                    configured_model_source: str | None = "launch_config"
                elif selected.get("model"):
                    configured = selected.get("model")
                    configured_model_source = "route_decided"
                elif runtime and runtime["agent_model"]:
                    configured = runtime["agent_model"]
                    configured_model_source = "agent_record"
                else:
                    configured = None
                    configured_model_source = None
                if effort is None and configured:
                    suffix_effort = _effort_from_model_suffix(configured)
                    if suffix_effort is not None:
                        effort = suffix_effort
                        effort_source = "model_suffix"
                provider = ((observed and observed.provider) or selected.get("provider")
                            or (runtime and runtime["agent_provider"]))
                if not provider and row["kind"] == "opencode" and configured and "/" in configured:
                    provider = configured.split("/", 1)[0]
                elif not provider and row["kind"] == "agy" and (
                        not configured or "/" not in configured
                        or configured.split("/", 1)[0] == "google"):
                    provider = "google"
                elif not provider and row["kind"] == "claude" and (
                        not configured or "/" not in configured
                        or configured.split("/", 1)[0] == "anthropic"):
                    provider = "anthropic"
                member.update(
                    role_key=_normalize_role_key(row["role"]),
                    configured_model=configured,
                    configured_model_source=configured_model_source,
                    reported_model=reported,
                    model=None if degraded else (reported or configured),
                    provider=None if degraded else provider,
                    locality=None if degraded else frozen_locality,
                    reasoning_effort=effort,
                    effort_source=effort_source,
                    task_status=row["task_status"],
                    task_cancel_context=(
                        cancel_contexts.get(str(row["task_id"]))
                        if row["task_status"] == "cancelled" and row["task_id"] is not None
                        else None
                    ),
                    usage=(None if degraded
                           else self._usage_totals_dto(usage.UsageTotals.compute(records))),
                    **_text_field(row["task_title"], MAX_TITLE_BYTES, "task_title"),
                )
                for field in ("attempt_status", "started_at", "finished_at", "branch",
                              "session_state", "last_observed_at", "last_report_at"):
                    member[field] = runtime[field] if runtime else None
                observation = observations.get(member["name"])
                member["observation_state"] = None
                member["observation_time"] = None
                if (observation and observation.get("pane_id") == member["pane_id"]
                        and observation.get("terminal_id") == member["terminal_id"]):
                    live = observation.get("agent_state")
                    member["observation_state"] = (
                        live if isinstance(live, str) and live in {
                            "working", "idle", "done", "blocked", "missing", "starting",
                            "error", "failed", "exited"
                        } and not observation.get("inspection_error") else "unknown"
                    )
                    member["observation_time"] = timestamp
                members.append(member)
        return _page_payload(members, page_limit, page_offset, total)

    def list_agents(self, *, limit: int | None = None, offset: int | None = None) -> dict[str, Any]:
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0])
            rows = conn.execute(
                f"SELECT {_AGENT_COLUMNS} FROM agents ORDER BY rowid ASC LIMIT ? OFFSET ?",
                (page_limit, page_offset),
            ).fetchall()
        return _page_payload([_agent_dto(row) for row in rows], page_limit, page_offset, total)

    def get_agent(self, agent_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_AGENT_COLUMNS} FROM agents WHERE id = ?",
                (_entity_id(agent_id, "agent_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"agent not found: {agent_id}")
        return _agent_dto(row)

    def list_members(self, *, limit: int | None = None, offset: int | None = None) -> dict[str, Any]:
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM members").fetchone()[0])
            rows = conn.execute(
                f"SELECT {_MEMBER_COLUMNS} FROM members"
                # Same ordering as runtime_adapter.team_view (CLI status).
                " ORDER BY created_at ASC, name ASC LIMIT ? OFFSET ?",
                (page_limit, page_offset),
            ).fetchall()
        return _page_payload([_member_dto(row) for row in rows], page_limit, page_offset, total)

    def get_member(self, member_name: str) -> dict[str, Any]:
        if not isinstance(member_name, str) or not _MEMBER_NAME_RE.fullmatch(member_name):
            raise ValidationError("member name must be a safe identifier")
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_MEMBER_COLUMNS} FROM members WHERE name = ?",
                (member_name,),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"member not found: {member_name}")
        return _member_dto(row)

    # -- CEO initialization / protocol -----------------------------------------

    def get_ceo_view(self, project_id: str) -> dict[str, Any]:
        """Initialization record + protocol facts for a project (nullable)."""

        with self._read() as conn:
            project = self._require_project(conn, project_id)
            init_row = conn.execute(
                "SELECT "
                + _CEO_INIT_COLUMNS
                + ", herdr_session_identity_json, live_process_identity_json"
                " FROM ceo_initializations WHERE project_id = ?",
                (str(project[0]),),
            ).fetchone()
            repo_path = str(project[2])
        initialization = None
        if init_row is not None:
            initialization = _ceo_initialization_dto(init_row)
            initialization["has_herdr_session_identity"] = (
                init_row[18] is not None
            )
            initialization["has_live_process_identity"] = init_row[19] is not None
        return {
            "project_id": str(project[0]),
            "initialization": initialization,
            "protocol": self._protocol_summary(repo_path),
        }

    @staticmethod
    def _protocol_summary(repo_path: str) -> dict[str, Any]:
        """Best-effort protocol view via the shared M1-08 discovery path.

        File-level failures (missing/malformed/pinned mismatch) degrade to
        ``available: false`` per harness; error text (which contains paths)
        is never surfaced.
        """

        from .ceo_protocol import ProtocolError, discover_protocol

        harnesses: dict[str, str] = {}
        version: str | None = None
        digest: str | None = None
        for harness in ("codex", "opencode", "agy"):
            try:
                snapshot = discover_protocol(repo_path, harness)
            except ProtocolError:
                harnesses[harness] = "missing"
                continue
            except OSError:  # pragma: no cover - defensive fs failure
                harnesses[harness] = "error"
                continue
            harnesses[harness] = "available"
            version, digest = snapshot.version, snapshot.sha256
        return {
            "available": version is not None,
            "protocol_version": version,
            "sha256": digest,
            "harnesses": harnesses,
        }

    # -- Events ---------------------------------------------------------------

    def list_events(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        attempt_id: str | None = None,
        kind: str | None = None,
        after_seq: int | None = None,
        newest_first: bool = False,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _optional_entity_id(project_id, "project_id")
        task_id = _optional_entity_id(task_id, "task_id")
        attempt_id = _optional_entity_id(attempt_id, "attempt_id")
        if (
            kind is not None
            and (not isinstance(kind, str) or not _EVENT_KIND_RE.match(kind))
        ):
            raise ValidationError("kind must match [a-z0-9][a-z0-9_.-]*")
        if after_seq is None:
            after_seq = 0
        if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
            raise ValidationError("after_seq must be a non-negative integer")
        page_limit, page_offset = _page(limit, offset)
        clauses = ["seq > ?"]
        params: list[Any] = [after_seq]
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        if attempt_id is not None:
            clauses.append("attempt_id = ?")
            params.append(attempt_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where = " AND ".join(clauses)
        with self._read() as conn:
            if project_id is not None:
                self._require_project(conn, project_id)
            if task_id is not None:
                self._require_task(conn, task_id)
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM events WHERE {where}", tuple(params)).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_EVENT_COLUMNS} FROM events WHERE {where}"
                # Durable seq is the ordering authority (review 9.1 M3-03).
                + (" ORDER BY seq DESC" if newest_first else " ORDER BY seq ASC")
                + " LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload([_event_dto(row) for row in rows], page_limit, page_offset, total)

    def get_event(self, event_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_EVENT_COLUMNS} FROM events WHERE event_id = ?",
                (_entity_id(event_id, "event_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"event not found: {event_id}")
        return _event_dto(row)

    # -- Wakes -----------------------------------------------------------------

    def list_wakes(
        self,
        project_id: str,
        *,
        target: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _entity_id(project_id, "project_id")
        target = "ceo" if target is None else target
        if not isinstance(target, str) or not _TARGET_NAME_RE.fullmatch(target):
            raise ValidationError("target must be a normalized TeamCraft member name")
        state = _choice(state, WAKE_STATES, "state")
        page_limit, page_offset = _page(limit, offset)
        clauses = ["project_id = ?", "target_ceo_name = ?"]
        params: list[Any] = [project_id, target]
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        where = " AND ".join(clauses)
        with self._read() as conn:
            self._require_project(conn, project_id)
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM wakes WHERE {where}", tuple(params)).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_WAKE_COLUMNS} FROM wakes WHERE {where}"
                # Same queue order as wake.list_wakes.
                " ORDER BY priority DESC, first_seq ASC, id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload([_wake_dto(row) for row in rows], page_limit, page_offset, total)

    def get_wake(self, wake_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_WAKE_COLUMNS} FROM wakes WHERE id = ?",
                (_entity_id(wake_id, "wake_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"wake not found: {wake_id}")
        return _wake_dto(row)

    def list_wake_events(self, wake_id: str) -> dict[str, Any]:
        wake_id = _entity_id(wake_id, "wake_id")
        with self._read() as conn:
            if conn.execute("SELECT 1 FROM wakes WHERE id = ?", (wake_id,)).fetchone() is None:
                raise NotFoundError(f"wake not found: {wake_id}")
            seqs = [
                int(row[0])
                for row in conn.execute(
                    "SELECT event_seq FROM wake_events WHERE wake_id = ?"
                    " ORDER BY event_seq ASC",
                    (wake_id,),
                ).fetchall()
            ]
        return {"wake_id": wake_id, "event_seqs": seqs}

    def get_wake_cursor(self, project_id: str, *, target: str | None = None) -> dict[str, Any]:
        project_id = _entity_id(project_id, "project_id")
        target = "ceo" if target is None else target
        if not isinstance(target, str) or not _TARGET_NAME_RE.fullmatch(target):
            raise ValidationError("target must be a normalized TeamCraft member name")
        with self._read() as conn:
            self._require_project(conn, project_id)
            row = conn.execute(
                f"SELECT {_WAKE_CURSOR_COLUMNS} FROM wake_cursors"
                " WHERE project_id = ? AND target_ceo_name = ?",
                (project_id, target),
            ).fetchone()
        if row is None:
            raise NotFoundError(
                f"wake cursor not found for project {project_id} target {target}"
            )
        return _wake_cursor_dto(row)

    # -- Approvals ---------------------------------------------------------------

    def list_approvals(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        decision: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _optional_entity_id(project_id, "project_id")
        task_id = _optional_entity_id(task_id, "task_id")
        decision = _choice(decision, APPROVAL_DECISIONS, "decision")
        page_limit, page_offset = _page(limit, offset)
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        if decision is not None:
            clauses.append("decision = ?")
            params.append(decision)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._read() as conn:
            if task_id is not None:
                self._require_task(conn, task_id)
            elif project_id is not None:
                self._require_project(conn, project_id)
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM approvals{where}", tuple(params)).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_APPROVAL_COLUMNS} FROM approvals{where}"
                " ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload(
            [_approval_dto(row) for row in rows], page_limit, page_offset, total
        )

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_APPROVAL_COLUMNS} FROM approvals WHERE id = ?",
                (_entity_id(approval_id, "approval_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"approval not found: {approval_id}")
        return _approval_dto(row)

    # -- Recovery records ---------------------------------------------------------

    def list_recovery_actions(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        action: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _optional_entity_id(project_id, "project_id")
        task_id = _optional_entity_id(task_id, "task_id")
        action = _choice(action, RECOVERY_ACTIONS, "action")
        state = _choice(state, frozenset(COMMAND_STATES), "state")
        page_limit, page_offset = _page(limit, offset)
        # Columns stay commands.-qualified so the optional tasks JOIN
        # (needed for the project filter) cannot introduce ambiguity.
        clauses = ["commands.kind LIKE ?", "json_valid(commands.payload_json)"]
        params: list[Any] = [RECOVERY_KIND_PREFIX + "%"]
        if action is not None:
            clauses.append("commands.kind = ?")
            params.append(RECOVERY_KIND_PREFIX + action)
        if state is not None:
            clauses.append("commands.state = ?")
            params.append(state)
        join = ""
        if task_id is not None:
            clauses.append("json_extract(commands.payload_json, '$.task_id') = ?")
            params.append(task_id)
        if project_id is not None:
            join = " JOIN tasks t ON t.id = json_extract(commands.payload_json, '$.task_id')"
            clauses.append("t.project_id = ?")
            params.append(project_id)
        where = " AND ".join(clauses)
        with self._read() as conn:
            if task_id is not None:
                self._require_task(conn, task_id)
            elif project_id is not None:
                self._require_project(conn, project_id)
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM commands{join} WHERE {where}", tuple(params)
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_RECOVERY_COLUMNS_Q} FROM commands{join} WHERE {where}"
                " ORDER BY commands.requested_at ASC, commands.id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload(
            [_recovery_action_dto(row) for row in rows], page_limit, page_offset, total
        )

    def get_recovery_action(self, command_id: str) -> dict[str, Any]:
        command_id = _entity_id(command_id, "command_id")
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_RECOVERY_COLUMNS} FROM commands WHERE id = ?",
                (command_id,),
            ).fetchone()
        if row is None or not str(row[2]).startswith(RECOVERY_KIND_PREFIX):
            raise NotFoundError(f"recovery action not found: {command_id}")
        return _recovery_action_dto(row)

    # -- Verifications -----------------------------------------------------------

    def list_verifications(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        attempt_id: str | None = None,
        status: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _optional_entity_id(project_id, "project_id")
        task_id = _optional_entity_id(task_id, "task_id")
        attempt_id = _optional_entity_id(attempt_id, "attempt_id")
        status = _choice(status, VERIFICATION_STATUSES, "status")
        page_limit, page_offset = _page(limit, offset)
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("project_id", project_id),
            ("task_id", task_id),
            ("attempt_id", attempt_id),
            ("status", status),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._read() as conn:
            if task_id is not None:
                self._require_task(conn, task_id)
            elif project_id is not None:
                self._require_project(conn, project_id)
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM verifications{where}", tuple(params)
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_VERIFICATION_COLUMNS} FROM verifications{where}"
                " ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload(
            [_verification_dto(row) for row in rows], page_limit, page_offset, total
        )

    def get_verification(self, verification_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_VERIFICATION_COLUMNS} FROM verifications WHERE id = ?",
                (_entity_id(verification_id, "verification_id"),),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"verification not found: {verification_id}")
        return _verification_dto(row)

    def list_verification_configs(
        self,
        *,
        project_id: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        project_id = _optional_entity_id(project_id, "project_id")
        page_limit, page_offset = _page(limit, offset)
        clauses = ""
        params: list[Any] = []
        if project_id is not None:
            clauses = " WHERE project_id = ?"
            params.append(project_id)
        with self._read() as conn:
            if project_id is not None:
                self._require_project(conn, project_id)
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM verification_configs{clauses}", tuple(params)
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"SELECT {_VERIFICATION_CONFIG_COLUMNS} FROM verification_configs{clauses}"
                " ORDER BY config_version DESC, id ASC LIMIT ? OFFSET ?",
                (*params, page_limit, page_offset),
            ).fetchall()
        return _page_payload(
            [_verification_config_dto(row) for row in rows],
            page_limit,
            page_offset,
            total,
        )

    # -- Usage & cost (M5-05) ---------------------------------------------------
    #
    # Every number here derives from the durable M5-04 ledger (usage.recorded
    # events + the CEO/Wake projection over the wakes table) — never from a
    # re-derived guess.  Presentation rules fixed by the roadmap line M5-05:
    # missing quantities are labeled ``unavailable`` (never zero), totals that
    # still contain NULL contributors are labeled ``partial`` and their strict
    # value stays null, every figure carries its currency and price version
    # labels, and failed attempts are included because the ledger already
    # records them.

    @staticmethod
    def _usage_completeness(total: Any) -> str:
        """``complete`` | ``partial`` | ``unavailable`` for one dimension."""

        if total.known_count == 0:
            return "unavailable"
        if total.unknown_count == 0:
            return "complete"
        return "partial"

    @classmethod
    def _usage_totals_dto(cls, totals: Any) -> dict[str, Any]:
        payload = totals.payload()
        payload["dimensions"] = {
            name: dict(total.payload(),
                      completeness=cls._usage_completeness(total))
            for name, total in totals.dimensions.items()}
        payload["cost_by_currency"] = {
            currency: dict(total.payload(), currency=currency,
                          completeness=cls._usage_completeness(total))
            for currency, total in totals.cost_by_currency.items()}
        payload["total_label"] = cls._usage_total_label(
            totals.record_count,
            [total["completeness"] for total in payload["dimensions"].values()])
        return payload

    @staticmethod
    def _usage_total_label(record_count: int,
                          completenesses: list[str]) -> str:
        """Overall label derived from the ACTUAL per-dimension verdicts.

        Earlier this claimed ``partial`` for any non-empty set — a label
        inconsistency the M5-05 QA pass flagged: nothing may be called
        partial unless some dimension really has NULL contributors, and a
        set whose reported dimensions are all known reads complete-with-
        gaps-explicit, never a blanket partial.
        """

        kinds = set(completenesses)
        if record_count == 0 or not kinds or kinds == {"unavailable"}:
            return "unavailable — nothing recorded (not zero)"
        if "partial" in kinds:
            return ("partial — some records unknown in at least one "
                    "dimension (see per-dimension completeness)")
        missing = sum(1 for kind in completenesses if kind == "unavailable")
        if missing:
            return ("complete for reported dimensions — " +
                    str(missing) + " dimension(s) never reported "
                    "(unavailable, not zero)")
        return "complete"

    @staticmethod
    def _usage_timestamp(value: Any, field: str) -> datetime | None:
        if value is None:
            return None
        try:
            parsed = datetime.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
        if parsed.tzinfo is None:
            raise ValidationError(f"{field} must include a timezone")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _in_usage_window(record: Any, since: datetime | None,
                        until: datetime | None) -> bool:
        try:
            when = datetime.fromisoformat(record.recorded_at)
        except (TypeError, ValueError):
            return False  # unparsable rows are never shown as in-window
        if when.tzinfo is None:
            return False
        when = when.astimezone(timezone.utc)
        if since is not None and when < since:
            return False
        if until is not None and when > until:
            return False
        return True

    @staticmethod
    def _usage_row_dto(record: Any, original: Any) -> dict[str, Any]:
        """One ledger row with explicit source/precision/currency labels."""

        quantities = {}
        for name in usage.USAGE_DIMENSIONS:
            amount = getattr(record, name)
            quantities[name] = {
                "value": amount,
                "available": amount is not None,
                "label": fmt_amount_label(amount),
            }
        if record.currency is not None:
            currency_label = record.currency
        elif record.cost_microunits is not None:
            currency_label = "unattributed (currency not reported)"
        else:
            currency_label = "unavailable"
        return {
            "usage_id": original.usage_id if original else record.usage_id,
            #: durable trace: the exact append that carries this record.
            "event_id": "evt-usage-" + original.record_digest[:40] if original else None,
            "role": record.role,
            "source": record.source,
            "precision": record.precision,
            "precision_label": {
                "exact": "exact (reported by source)",
                "estimated": "estimated (derived, labelled)",
                "unavailable": "unavailable (nothing reported — not zero)",
            }[record.precision],
            "locality": record.locality,
            "locality_label": record.locality or "unavailable",
            "harness": record.harness,
            "provider": record.provider,
            "model": record.model,
            "quantities": quantities,
            "currency": record.currency,
            "currency_label": currency_label,
            "price_version": record.price_version,
            "price_label": (record.price_version
                           or "unpriced (no price version attached)"),
            "recorded_at": record.recorded_at,
            "task_id": record.task_id,
            "attempt_id": record.attempt_id,
        }

    def _usage_filtered_records(
        self, conn: sqlite3.Connection, project_id: str, *,
        task_id: str | None, role: str | None, locality: str | None,
        precision: str | None, since: datetime | None, until: datetime | None,
    ) -> tuple[list[usage.UsageRecord], int, dict]:
        rows, corrupt = usage.list_usage_lenient(conn, project_id)
        pairs = _strict_usage_rows(conn, project_id, task_id, rows)
        records = [row for row, _ in pairs
                   if (role is None or row.role == role)
                   and (locality is None or row.locality == locality)
                   and (precision is None or row.precision == precision)
                   and self._in_usage_window(row, since, until)]
        return records, corrupt, dict(pairs)

    @classmethod
    def _usage_trend(cls, records: list[Any]) -> list[dict[str, Any]]:
        """UTC-day trend buckets; NULLs stay visible inside every bucket.

        Every bucket's ``totals`` uses the SAME shape as project/task/CEO
        totals (``dimensions`` + ``cost_by_currency`` carrying
        ``known_sum``/``unknown_count``/``completeness``).  One contract
        means the console renders trend and grand totals with the exact
        same helpers — a second compact shape here once rendered costs as
        ``undefined`` (M5-05 QA blocker).
        """

        buckets: dict[str, list[Any]] = {}
        for record in records:
            when = datetime.fromisoformat(record.recorded_at).astimezone(
                timezone.utc)
            buckets.setdefault(when.date().isoformat(), []).append(record)
        trend: list[dict[str, Any]] = []
        for day in sorted(buckets):
            totals = usage.UsageTotals.compute(buckets[day])
            trend.append({"date": day, "records": totals.record_count,
                         "totals": cls._usage_totals_dto(totals)})
        return trend

    @staticmethod
    def _attempt_outcomes(conn: sqlite3.Connection,
                          attempt_ids: list[str]) -> dict[str, str | None]:
        if not attempt_ids:
            return {}
        marks = ",".join("?" for _ in attempt_ids)
        return {str(row[0]): (None if row[1] is None else str(row[1]))
                for row in conn.execute(
                    "SELECT attempt_id, outcome FROM worker_reports"
                    f" WHERE report_kind = 'final' AND attempt_id IN ({marks})",
                    attempt_ids)}

    def get_project_usage(
        self, project_id: str, *,
        role: str | None = None, locality: str | None = None,
        precision: str | None = None,
        since: str | None = None, until: str | None = None,
        limit: int | None = None, offset: int | None = None,
        _records: list[usage.UsageRecord] | None = None,
    ) -> dict[str, Any]:
        """Usage/cost view over the durable ledger for one project.

        Filters implement the roadmap's screening: CEO/Worker/Verifier role,
        local/cloud locality, precision and an ISO time window.  Totals,
        breakdowns and the trend aggregate the WHOLE filtered set even when
        ``items`` is only a page.
        """

        project_id = _entity_id(project_id, "project_id")
        role = _choice(role, usage.USAGE_ROLES, "role")
        locality = _choice(locality, usage.USAGE_LOCALITIES, "locality")
        precision = _choice(precision, usage.PRECISION_STATES, "precision")
        since_dt = self._usage_timestamp(since, "since")
        until_dt = self._usage_timestamp(until, "until")
        page_limit, page_offset = _page(limit, offset)
        with self._read() as conn:
            self._require_project(conn, project_id)
            records, corrupt_records, originals = self._usage_filtered_records(
                conn, project_id, task_id=None, role=role, locality=locality,
                precision=precision, since=since_dt, until=until_dt)
            if _records is not None:
                _records.extend(records)
            totals = usage.UsageTotals.compute(records)
            page = records[page_offset:page_offset + page_limit]
            outcomes = self._attempt_outcomes(
                conn, sorted({r.attempt_id for r in page if r.attempt_id}))
        breakdown: dict[str, dict[str, Any]] = {
            "by_role": {}, "by_locality": {}, "by_precision": {}}
        for record in records:
            groups = (("by_role", record.role),
                      ("by_locality", record.locality or "unavailable"),
                      ("by_precision", record.precision))
            for bucket, key in groups:
                breakdown[bucket].setdefault(key, []).append(record)
        breakdown_dto = {
            bucket: {key: self._usage_totals_dto(usage.UsageTotals.compute(rows))
                    for key, rows in sorted(group.items())}
            for bucket, group in breakdown.items()}
        items = []
        for record in page:
            dto = self._usage_row_dto(record, originals[record])
            outcome = outcomes.get(record.attempt_id or "", "unknown")
            dto["attempt_outcome"] = outcome
            dto["failure_included"] = outcome in ("failed", "blocked")
            items.append(dto)
        return {
            "project_id": project_id,
            "filters": {"role": role, "locality": locality,
                        "precision": precision,
                        "since": since_dt.isoformat() if since_dt else None,
                        "until": until_dt.isoformat() if until_dt else None},
            "record_count": totals.record_count,
            #: corrupt ledger rows skipped by this projection (never a
            #: silent drop: a non-zero count says records were withheld).
            "corrupt_records": corrupt_records,
            "totals": self._usage_totals_dto(totals),
            "breakdown": breakdown_dto,
            "trend": self._usage_trend(records),
            "items": items,
            "limit": page_limit,
            "offset": page_offset,
            "total": totals.record_count,
            "has_more": page_offset + len(items) < totals.record_count,
            "notes": [
                "unknown quantities are null and labelled unavailable — never"
                " summed as zero",
                "partial totals list how many contributors were unknown",
                "failed and blocked attempts follow the same authority rules",
                "costs aggregate only within one currency; unattributed costs"
                " and missing price versions are counted as traceability gaps",
                *([
                    "corrupt_records counts stored ledger rows that failed"
                    " decoding (malformed payload or digest mismatch); they"
                    " are skipped, never served as facts"
                ] if corrupt_records else []),
            ],
        }

    def get_task_usage(
        self, task_id: str, *,
        role: str | None = None, locality: str | None = None,
        precision: str | None = None,
        since: str | None = None, until: str | None = None,
        _records: list[usage.UsageRecord] | None = None,
    ) -> dict[str, Any]:
        """Task-level usage detail across every Attempt — failures included."""

        task_id = _entity_id(task_id, "task_id")
        role = _choice(role, usage.USAGE_ROLES, "role")
        locality = _choice(locality, usage.USAGE_LOCALITIES, "locality")
        precision = _choice(precision, usage.PRECISION_STATES, "precision")
        since_dt = self._usage_timestamp(since, "since")
        until_dt = self._usage_timestamp(until, "until")
        with self._read() as conn:
            row = self._require_task(conn, task_id)
            project_id = str(row[1])
            records, corrupt_records, originals = self._usage_filtered_records(
                conn, project_id, task_id=task_id, role=role, locality=locality,
                precision=precision, since=since_dt, until=until_dt)
            if _records is not None:
                _records.extend(records)
            totals = usage.UsageTotals.compute(records)
            outcomes = self._attempt_outcomes(
                conn, sorted({r.attempt_id for r in records if r.attempt_id}))
        items = []
        for record in records:
            dto = self._usage_row_dto(record, originals[record])
            outcome = outcomes.get(record.attempt_id or "", "unknown")
            dto["attempt_outcome"] = outcome
            dto["failure_included"] = outcome in ("failed", "blocked")
            items.append(dto)
        per_attempt: dict[str, Any] = {}
        for record in records:
            key = record.attempt_id or "unbound"
            per_attempt.setdefault(key, []).append(record)
        return {
            "task_id": task_id,
            "project_id": project_id,
            "filters": {"role": role, "locality": locality,
                        "precision": precision,
                        "since": since_dt.isoformat() if since_dt else None,
                        "until": until_dt.isoformat() if until_dt else None},
            "record_count": totals.record_count,
            #: corrupt ledger rows skipped while scanning the project ledger
            #: (a corrupt row cannot be trusted with its task_id either, so
            #: the count reflects the whole scan — see list_usage_lenient).
            "corrupt_records": corrupt_records,
            "totals": self._usage_totals_dto(totals),
            "per_attempt": {
                attempt_id: self._usage_totals_dto(
                    usage.UsageTotals.compute(rows))
                for attempt_id, rows in sorted(per_attempt.items())},
            "items": items,
            "notes": [
                "no rows means nothing was durably recorded — this is"
                " unavailable, not zero usage",
                "failed attempts follow the same authority rules",
                "projected gaps have no durable usage event_id",
                *([
                    "corrupt_records counts stored ledger rows that failed"
                    " decoding (malformed payload or digest mismatch); they"
                    " are skipped, never served as facts"
                ] if corrupt_records else []),
            ],
        }

    def get_ceo_usage(
        self, project_id: str, *, target: str | None = None,
        since: str | None = None, until: str | None = None,
    ) -> dict[str, Any]:
        """CEO/Wake usage from the durable wakes ledger + CEO ledger rows.

        ``wake_count`` counts delivered-or-possibly-delivered wakes
        (sending/submitted/acknowledged/processed/unknown); ``pending`` and
        reconciled ``blocked`` never count.  CEO token/cost measurements are
        unavailable in this runtime and stay null — never zero.
        """

        project_id = _entity_id(project_id, "project_id")
        target = "ceo" if target is None else target
        if not isinstance(target, str) or not _TARGET_NAME_RE.fullmatch(target):
            raise ValidationError("target must be a normalized TeamCraft member name")
        since_dt = self._usage_timestamp(since, "since")
        until_dt = self._usage_timestamp(until, "until")
        since_iso = since_dt.isoformat() if since_dt else None
        until_iso = until_dt.isoformat() if until_dt else None
        with self._read() as conn:
            self._require_project(conn, project_id)
            wake_view = usage.ceo_wake_usage(
                conn, project_id, target_ceo_name=target,
                since=since_iso, until=until_iso)
            clauses = ["project_id = ?", "target_ceo_name = ?"]
            params: list[Any] = [project_id, target]
            if since_dt is not None:
                clauses.append("COALESCE(submitted_at, updated_at) >= ?")
                params.append(since_iso)
            if until_dt is not None:
                clauses.append("COALESCE(submitted_at, updated_at) <= ?")
                params.append(until_iso)
            where = " AND ".join(clauses)
            wake_states = {
                str(row[0]): int(row[1])
                for row in conn.execute(
                    f"SELECT state, COUNT(*) FROM wakes WHERE {where}"
                    " GROUP BY state", tuple(params))}
            ceo_rows, corrupt_records = usage.list_usage_lenient(
                conn, project_id, role="ceo")
            records = [r for r in ceo_rows
                       if self._in_usage_window(r, since_dt, until_dt)]
        totals = usage.UsageTotals.compute(records)
        return {
            "project_id": project_id,
            "target": target,
            "window": {"since": since_iso, "until": until_iso},
            #: corrupt ledger rows skipped while scanning the CEO-role slice
            #: (a corrupt row cannot be trusted with its role either, so the
            #: count reflects the whole scan — see list_usage_lenient).
            "corrupt_records": corrupt_records,
            "wake_usage": {
                "wake_count": wake_view.wake_count,
                "source": wake_view.source,
                "precision": wake_view.precision,
                "tokens_label": "unavailable — no harness reports CEO token"
                              " usage; null, never zero",
                "currency_label": "unavailable",
                "recorded_at": wake_view.recorded_at,
            },
            "wake_states": wake_states,
            "ledger_items": [self._usage_row_dto(r, r) for r in records],
            "ledger_totals": self._usage_totals_dto(totals),
            "notes": [
                "wake_count = delivered-or-possibly-delivered wakes"
                " (sending/submitted/acknowledged/processed/unknown);"
                " pending and blocked never count",
                "unknown deliveries (state=unknown) conservatively consume"
                " attention and are shown, never hidden",
                "this is a read projection over the wakes ledger — it"
                " appends nothing and cannot double-count",
            ],
        }
