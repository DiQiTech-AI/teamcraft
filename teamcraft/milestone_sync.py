"""Pure-stdlib milestone plan export/import engine (schema_version: 1).

Matches the CLI contract in ``teamctl.py`` (canonical JSON, SHA-256 digest,
strict field allowlist, NFC title normalization, sensitive-content rejection,
read-only preview, and single-transaction lease-fenced idempotent import).
"""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import json
import re
from typing import Any
import unicodedata

from . import commands, domain, leader, milestones, storage
from .errors import TeamCraftError

MILESTONE_SYNC_SCHEMA = 1
MILESTONE_SYNC_MAX_BYTES = 1_048_576
MILESTONE_SYNC_STATUSES = frozenset({"planned", "active", "blocked", "completed"})
MILESTONE_SYNC_TOP_KEYS = frozenset({"schema_version", "milestones"})
MILESTONE_SYNC_ITEM_KEYS = frozenset({"title", "description", "status", "position"})
MILESTONE_SYNC_FIELD_ORDER = ("title", "description", "status", "position")

MILESTONE_SYNC_MESSAGES: dict[str, str] = {
    "UNSAFE_PATH": "The plan file path is unsafe.",
    "FILE_EXISTS": "The output file already exists.",
    "FILE_IO": "The plan file could not be accessed safely.",
    "FILE_TOO_LARGE": "The plan file exceeds the size limit.",
    "INVALID_UTF8": "The plan file is not valid UTF-8.",
    "INVALID_JSON": "The plan file is not valid JSON.",
    "UNSUPPORTED_SCHEMA": "The plan schema version is unsupported.",
    "INVALID_PLAN": "The milestone plan is invalid.",
    "SENSITIVE_CONTENT": "The milestone plan contains sensitive content.",
    "DUPLICATE_TITLE": "The milestone plan contains duplicate titles.",
    "AMBIGUOUS_TITLE": "A milestone title is ambiguous after normalization.",
    "PROJECT_NOT_FOUND": "The project was not found.",
    "PROJECT_SCOPE_MISMATCH": "The requested project does not match this workspace.",
    "RUNTIME_REFUSED": "The TeamCraft runtime refused the operation.",
    "INCOMPATIBLE_DATABASE": "The TeamCraft database is incompatible.",
    "LEASE_BUSY": "The project leader lease is busy.",
    "LEASE_LOST": "The project leader lease was lost.",
    "IDEMPOTENCY_CONFLICT": "The idempotency key conflicts with another command.",
    "COMMAND_NOT_CONFIRMED": "The existing command is not confirmed.",
    "IMPORT_FAILED": "The milestone import failed.",
}

_MILESTONE_SENSITIVE_PATTERNS = (
    re.compile(
        r"(?i)(?:password|passwd|secret|api[_-]?key|access[_-]?token|"
        r"refresh[_-]?token|token)\s*="
    ),
    re.compile(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9+/_.=-]+"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:sk-|ghp_|gho_|AKIA)"),
    re.compile(r"://[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"(?:^|[\s\"'(=])/(?!/)[^\s<>\"']+"),
    re.compile(r"(?i)\b[A-Z]:[\\/][^\r\n\s<>\"']*"),
    re.compile(r"\\\\[^\\\s]+\\[^\\\s]+"),
    re.compile(r"(?i)(?:attempt_id|session_id|task_id|terminal_id)\s*="),
)


class MilestoneSyncError(TeamCraftError):
    """Sanitized failure for milestone plan import/export.

    Messages come strictly from :data:`MILESTONE_SYNC_MESSAGES`; raw user
    text or sensitive substrings are never echoed in ``message`` or ``details``.
    """

    def __init__(
        self,
        code: str,
        *,
        index: int | None = None,
        field: str | None = None,
    ) -> None:
        if code not in MILESTONE_SYNC_MESSAGES:
            code = "IMPORT_FAILED"
        self.code = code
        self.index = index
        self.field = field
        self.message = MILESTONE_SYNC_MESSAGES[code]
        super().__init__(self.message)

    def payload(self) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "index": self.index,
                "field": self.field,
            }
        }


class _MilestoneDuplicateKey(ValueError):
    pass


def _dump(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _milestone_json_depth(raw: str) -> int:
    depth = 0
    maximum = 0
    quoted = False
    escaped = False
    for character in raw:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
            continue
        if character == '"':
            quoted = True
        elif character in "[{":
            depth += 1
            maximum = max(maximum, depth)
            if maximum > 8:
                return maximum
        elif character in "]}":
            depth -= 1
            if depth < 0:
                return 9
    return maximum


def _milestone_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _MilestoneDuplicateKey
        result[key] = value
    return result


def _reject_milestone_constant(_value: str) -> None:
    raise ValueError


def _contains_surrogate(value: Any) -> bool:
    if isinstance(value, str):
        return any(0xD800 <= ord(character) <= 0xDFFF for character in value)
    if isinstance(value, list):
        return any(_contains_surrogate(item) for item in value)
    if isinstance(value, dict):
        return any(
            _contains_surrogate(key) or _contains_surrogate(item)
            for key, item in value.items()
        )
    return False


def _milestone_sensitive(value: str) -> bool:
    return any(
        pattern.search(value) is not None for pattern in _MILESTONE_SENSITIVE_PATTERNS
    )


def validate_milestone_plan(value: Any) -> dict[str, Any]:
    """Validate and normalize a milestone plan dict against schema_version 1."""
    if not isinstance(value, dict) or frozenset(value) != MILESTONE_SYNC_TOP_KEYS:
        raise MilestoneSyncError("INVALID_PLAN")
    version = value.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise MilestoneSyncError("UNSUPPORTED_SCHEMA", field="schema_version")
    if version != MILESTONE_SYNC_SCHEMA:
        raise MilestoneSyncError("UNSUPPORTED_SCHEMA", field="schema_version")
    raw_milestones = value.get("milestones")
    if not isinstance(raw_milestones, list) or len(raw_milestones) > 500:
        raise MilestoneSyncError("INVALID_PLAN", field="milestones")
    normalized: list[dict[str, Any]] = []
    titles: set[str] = set()
    for index, item in enumerate(raw_milestones):
        if not isinstance(item, dict) or frozenset(item) != MILESTONE_SYNC_ITEM_KEYS:
            raise MilestoneSyncError("INVALID_PLAN", index=index)
        title = item.get("title")
        description = item.get("description")
        status = item.get("status")
        position = item.get("position")
        if (
            not isinstance(title, str)
            or not 1 <= len(title) <= 200
            or not title.strip()
            or title != title.strip()
            or title != unicodedata.normalize("NFC", title)
            or any(
                unicodedata.category(character) in {"Cc", "Cs", "Zl", "Zp"}
                for character in title
            )
        ):
            raise MilestoneSyncError("INVALID_PLAN", index=index, field="title")
        if (
            not isinstance(description, str)
            or len(description) > 8192
            or any(
                ord(character) == 0x7F
                or 0x80 <= ord(character) <= 0x9F
                or (ord(character) < 0x20 and character not in {"\n", "\t"})
                for character in description
            )
            or any(0xD800 <= ord(character) <= 0xDFFF for character in description)
        ):
            raise MilestoneSyncError("INVALID_PLAN", index=index, field="description")
        if not isinstance(status, str) or status not in MILESTONE_SYNC_STATUSES:
            raise MilestoneSyncError("INVALID_PLAN", index=index, field="status")
        if (
            isinstance(position, bool)
            or not isinstance(position, int)
            or not 0 <= position <= 2_147_483_647
        ):
            raise MilestoneSyncError("INVALID_PLAN", index=index, field="position")
        if title in titles:
            raise MilestoneSyncError("DUPLICATE_TITLE", index=index, field="title")
        titles.add(title)
        for field, text in (("title", title), ("description", description)):
            if _milestone_sensitive(text):
                raise MilestoneSyncError("SENSITIVE_CONTENT", index=index, field=field)
        normalized.append(
            {
                "title": title,
                "description": description,
                "status": status,
                "position": position,
            }
        )
    normalized.sort(key=lambda item: (item["position"], item["title"]))
    return {
        "schema_version": MILESTONE_SYNC_SCHEMA,
        "milestones": normalized,
    }


def canonical_milestone_plan(value: Any) -> tuple[dict[str, Any], bytes, str]:
    """Validate and serialize a milestone plan to canonical UTF-8 bytes and SHA-256."""
    plan = validate_milestone_plan(value)
    content = (
        json.dumps(
            plan,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")
    if len(content) > MILESTONE_SYNC_MAX_BYTES:
        raise MilestoneSyncError("FILE_TOO_LARGE")
    return plan, content, hashlib.sha256(content).hexdigest()


def parse_milestone_plan_bytes(raw: bytes) -> tuple[dict[str, Any], bytes, str]:
    """Parse raw UTF-8 JSON bytes into a validated canonical milestone plan."""
    if not isinstance(raw, (bytes, bytearray)):
        raise MilestoneSyncError("INVALID_JSON")
    data = bytes(raw)
    if len(data) > MILESTONE_SYNC_MAX_BYTES:
        raise MilestoneSyncError("FILE_TOO_LARGE")
    if data.startswith(b"\xef\xbb\xbf"):
        raise MilestoneSyncError("INVALID_UTF8")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise MilestoneSyncError("INVALID_UTF8") from None
    if _milestone_json_depth(text) > 8:
        raise MilestoneSyncError("INVALID_JSON")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_milestone_pairs,
            parse_constant=_reject_milestone_constant,
        )
    except (_MilestoneDuplicateKey, ValueError, RecursionError, json.JSONDecodeError):
        raise MilestoneSyncError("INVALID_JSON") from None
    if _contains_surrogate(value):
        raise MilestoneSyncError("INVALID_JSON")
    return canonical_milestone_plan(value)


def parse_milestone_plan_text(raw_text: str) -> tuple[dict[str, Any], bytes, str]:
    """Encode raw JSON text as UTF-8 and parse via :func:`parse_milestone_plan_bytes`."""
    if not isinstance(raw_text, str):
        raise MilestoneSyncError("INVALID_JSON")
    try:
        raw_bytes = raw_text.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise MilestoneSyncError("INVALID_UTF8") from None
    return parse_milestone_plan_bytes(raw_bytes)


def build_milestone_local_index(
    local_milestones: Sequence[Any],
    file_titles: set[str],
    *,
    exporting: bool = False,
) -> tuple[dict[str, Any], list[Any]]:
    """Index local project milestones by NFC-trimmed title and detect conflicts."""
    by_title: dict[str, Any] = {}
    ordered = list(local_milestones)
    for index, milestone in enumerate(ordered):
        title = milestone.title
        normalized = (
            unicodedata.normalize("NFC", title.strip())
            if isinstance(title, str)
            else ""
        )
        if normalized in by_title:
            raise MilestoneSyncError("DUPLICATE_TITLE", index=index, field="title")
        if title != normalized and (exporting or normalized in file_titles):
            raise MilestoneSyncError("AMBIGUOUS_TITLE", index=index, field="title")
        by_title[normalized] = milestone
    return by_title, ordered


def build_milestone_import_diff(
    plan: dict[str, Any],
    local_milestones: Sequence[Any],
    *,
    sync_status: bool,
) -> tuple[
    dict[str, int],
    list[dict[str, Any]],
    list[tuple[Any, dict[str, Any], list[str]]],
]:
    """Compute incremental merge diff between an incoming plan and local milestones."""
    file_items = plan["milestones"]
    file_titles = {item["title"] for item in file_items}
    local, ordered_local = build_milestone_local_index(local_milestones, file_titles)
    counts = {"create": 0, "update": 0, "unchanged": 0, "local_only": 0}
    changes: list[dict[str, Any]] = []
    actions: list[tuple[Any, dict[str, Any], list[str]]] = []
    for item in file_items:
        current = local.get(item["title"])
        if current is None:
            fields = list(MILESTONE_SYNC_FIELD_ORDER)
            counts["create"] += 1
            changes.append(
                {"title": item["title"], "action": "create", "fields": fields}
            )
            actions.append((None, item, fields))
            continue
        fields = []
        if current.description != item["description"]:
            fields.append("description")
        if sync_status and current.status != item["status"]:
            fields.append("status")
        if current.position != item["position"]:
            fields.append("position")
        if fields:
            counts["update"] += 1
            changes.append(
                {"title": item["title"], "action": "update", "fields": fields}
            )
            actions.append((current, item, fields))
        else:
            counts["unchanged"] += 1
    counts["local_only"] = sum(
        milestone.title not in file_titles for milestone in ordered_local
    )
    return counts, changes, actions


def export_project_milestones_plan(conn: Any, project_id: str) -> dict[str, Any]:
    """Read-only export of a project's milestones as canonical schema v1 plan."""
    local = milestones.project_milestones(conn, project_id)
    build_milestone_local_index(local, set(), exporting=True)
    value = {
        "schema_version": MILESTONE_SYNC_SCHEMA,
        "milestones": [
            {
                "title": milestone.title,
                "description": milestone.description,
                "status": milestone.status,
                "position": milestone.position,
            }
            for milestone in local
        ],
    }
    plan, content, digest = canonical_milestone_plan(value)
    return {
        "schema_version": MILESTONE_SYNC_SCHEMA,
        "plan_sha256": digest,
        "count": len(plan["milestones"]),
        "plan": plan,
        "canonical_json": content.decode("utf-8"),
    }


def preview_milestone_import(
    conn: Any,
    project_id: str,
    plan: dict[str, Any],
    digest: str,
    *,
    sync_status: bool,
) -> dict[str, Any]:
    """Strictly read-only preview of an incremental milestone plan import."""
    domain.get_project(conn, project_id)
    local = milestones.project_milestones(conn, project_id)
    counts, changes, _actions = build_milestone_import_diff(
        plan, local, sync_status=bool(sync_status)
    )
    return {
        "schema_version": MILESTONE_SYNC_SCHEMA,
        "dry_run": True,
        "sync_status": bool(sync_status),
        "plan_sha256": digest,
        "counts": counts,
        "changes": changes,
    }


def execute_milestone_import(
    conn: Any,
    lease: Any,
    project_id: str,
    plan: dict[str, Any],
    digest: str,
    *,
    sync_status: bool,
    idempotency_key: str,
) -> dict[str, Any]:
    """Apply an idempotent, lease-fenced milestone plan import in one transaction."""
    sync_flag = bool(sync_status)
    with storage.transaction(conn):
        leader.require_project_lease(conn, lease, project_id)
        domain.get_project(conn, project_id)
        submission = commands.submit_command(
            conn,
            idempotency_key=idempotency_key,
            kind="project.milestone.import",
            payload_json=_dump(
                {
                    "project_id": project_id,
                    "schema_version": MILESTONE_SYNC_SCHEMA,
                    "plan_sha256": digest,
                    "sync_status": sync_flag,
                }
            ),
            evidence_json=_dump({"project_id": project_id}),
        )
        command = submission.command
        if submission.reused:
            if command.state != "confirmed":
                raise MilestoneSyncError("COMMAND_NOT_CONFIRMED")
            try:
                stored = json.loads(command.result_json or "")
                counts = stored["counts"]
                changes = stored["changes"]
            except (ValueError, KeyError, TypeError):
                raise MilestoneSyncError("IMPORT_FAILED") from None
            return {
                "schema_version": MILESTONE_SYNC_SCHEMA,
                "dry_run": False,
                "sync_status": sync_flag,
                "plan_sha256": digest,
                "command": command,
                "replayed": True,
                "counts": counts,
                "changes": changes,
            }
        commands.claim_command(conn, command.id)
        local = milestones.project_milestones(conn, project_id)
        counts, changes, actions = build_milestone_import_diff(
            plan, local, sync_status=sync_flag
        )
        for current, item, fields in actions:
            if current is None:
                milestones.create_milestone(
                    conn,
                    project_id,
                    item["title"],
                    description=item["description"],
                    status=item["status"],
                    position=item["position"],
                )
                continue
            updates = {field: item[field] for field in fields if field != "title"}
            milestones.update_milestone(conn, project_id, current.id, **updates)
        confirmed = commands.confirm_command(
            conn,
            command.id,
            result_json=_dump({"counts": counts, "changes": changes}),
        )
        leader.require_project_lease(conn, lease, project_id)
        return {
            "schema_version": MILESTONE_SYNC_SCHEMA,
            "dry_run": False,
            "sync_status": sync_flag,
            "plan_sha256": digest,
            "command": confirmed,
            "replayed": False,
            "counts": counts,
            "changes": changes,
        }
