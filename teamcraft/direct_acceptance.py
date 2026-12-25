"""Audited direct-workspace closure (verifying -> done) for eligible ship/scout Tasks.

Pure-stdlib Core service (no FastAPI/Pydantic).  Provides:
- ``inspect_direct_acceptance``: strictly read-only preflight inspection.
- ``record_direct_review``: idempotent, lease-fenced independent review with
  Git commit verification (for ship), recorded/historical/reverified report
  handling, and canonical ``evidence_digest``.
- ``accept_direct_workspace``: idempotent, lease-fenced final approval that
  records ``direct.approval_recorded``, CAS-transitions ``verifying -> done``
  via ``domain.apply_task_event(..., DIRECT_WORKSPACE_ACCEPT_EVENT)``, appends
  ``direct.accepted``, and confirms the ``direct.accept`` Command atomically.
- ``direct_acceptance_is_current``: live validity check for an accepted record.

Zero schema migrations: all durable state uses the existing ``commands`` and
``events`` tables.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import timezone
from typing import Any, Callable, Iterator, Sequence

from . import (
    briefs,
    ceo_initialization,
    commands,
    domain,
    events,
    leader,
    storage,
    worker_reports,
)
from .clock import Clock, SystemClock
from .errors import (
    ConflictError,
    IdempotencyConflictError,
    IllegalTransitionError,
    NotFoundError,
    ValidationError,
)
from .ids import DEFAULT_ID_FACTORY, require_entity_id

SCHEMA_VERSION = getattr(domain, "DIRECT_ACCEPTANCE_SCHEMA_VERSION", 1)
DIRECT_ACCEPTANCE_SCHEMA_VERSION = SCHEMA_VERSION
REVIEW_COMMAND_KIND = getattr(domain, "DIRECT_REVIEW_COMMAND_KIND", "direct.review")
ACCEPT_COMMAND_KIND = getattr(domain, "DIRECT_ACCEPT_COMMAND_KIND", "direct.accept")
REVIEW_EVENT_KIND = getattr(domain, "DIRECT_REVIEW_EVENT_KIND", "direct.review_recorded")
APPROVAL_EVENT_KIND = getattr(domain, "DIRECT_APPROVAL_EVENT_KIND", "direct.approval_recorded")
ACCEPTED_EVENT_KIND = getattr(domain, "DIRECT_ACCEPTED_EVENT_KIND", "direct.accepted")
INVALIDATED_EVENT_KIND = getattr(
    domain, "DIRECT_APPROVAL_INVALIDATED_EVENT_KIND", "direct.approval_invalidated"
)
HISTORICAL_REPORT_EVENT_KIND = getattr(
    domain, "DIRECT_HISTORICAL_REPORT_EVENT_KIND", "direct.historical_report_attested"
)
HISTORICAL_REVERIFICATION_EVENT_KIND = getattr(
    domain, "DIRECT_HISTORICAL_REVERIFICATION_EVENT_KIND", "direct.historical_reverification"
)

REPORT_SOURCES = frozenset({"recorded", "historical", "reverified"})
DELIVERY_MODE = "direct_workspace"

MAX_ACTOR_BYTES = 256
MAX_REASON_BYTES = 1024
MAX_EVIDENCE_BYTES = 8192
MAX_IDEMPOTENCY_KEY_LENGTH = 256

_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_DIGEST64_RE = re.compile(r"^[0-9a-f]{64}$")

GitRunner = Callable[[str, Sequence[str]], tuple[int, str, str]]


@dataclass(frozen=True)
class DirectAcceptanceInspection:
    task_id: str
    project_id: str
    kind: str
    status: str
    task_version: int
    attempt_id: str | None
    attempt_no: int | None
    attempt_status: str | None
    workspace_mode: str
    worker_report_present: bool
    m4_evidence_present: bool
    eligible_for_review: bool
    eligible_for_acceptance: bool
    blocking_reasons: tuple[str, ...]
    required_evidence: tuple[str, ...]
    latest_review: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "project_id": self.project_id,
            "kind": self.kind,
            "status": self.status,
            "task_version": self.task_version,
            "attempt_id": self.attempt_id,
            "attempt_no": self.attempt_no,
            "attempt_status": self.attempt_status,
            "workspace_mode": self.workspace_mode,
            "worker_report_present": self.worker_report_present,
            "m4_evidence_present": self.m4_evidence_present,
            "eligible_for_review": self.eligible_for_review,
            "eligible_for_acceptance": self.eligible_for_acceptance,
            "blocking_reasons": list(self.blocking_reasons),
            "required_evidence": list(self.required_evidence),
            "latest_review": self.latest_review,
        }


@dataclass(frozen=True)
class DirectReview:
    review_id: str
    project_id: str
    task_id: str
    task_kind: str
    task_version: int
    attempt_id: str
    attempt_no: int
    dispatch_task_version: int
    brief_digest: str
    policy_digest: str
    report_source: str
    worker_report_digest: str | None
    commit_sha: str | None
    tree_sha: str | None
    diff_digest: str | None
    changed_files: tuple[str, ...]
    verifier_task_id: str | None
    verifier_attempt_id: str | None
    verifier_report_digest: str | None
    verification_summary: str
    reviewer_identity: str
    recorded_by: str
    reason: str
    decision: str
    evidence_digest: str
    command_id: str
    replayed: bool
    occurred_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "review_id": self.review_id,
            "project_id": self.project_id,
            "task_id": self.task_id,
            "task_kind": self.task_kind,
            "task_version": self.task_version,
            "attempt_id": self.attempt_id,
            "attempt_no": self.attempt_no,
            "dispatch_task_version": self.dispatch_task_version,
            "brief_digest": self.brief_digest,
            "policy_digest": self.policy_digest,
            "report_source": self.report_source,
            "worker_report_digest": self.worker_report_digest,
            "commit_sha": self.commit_sha,
            "tree_sha": self.tree_sha,
            "diff_digest": self.diff_digest,
            "changed_files": list(self.changed_files),
            "verifier_task_id": self.verifier_task_id,
            "verifier_attempt_id": self.verifier_attempt_id,
            "verifier_report_digest": self.verifier_report_digest,
            "verification_summary": self.verification_summary,
            "reviewer_identity": self.reviewer_identity,
            "recorded_by": self.recorded_by,
            "reason": self.reason,
            "decision": self.decision,
            "evidence_digest": self.evidence_digest,
            "command_id": self.command_id,
            "replayed": self.replayed,
            "occurred_at": self.occurred_at,
        }


@dataclass(frozen=True)
class DirectAcceptance:
    acceptance_id: str
    review_id: str
    project_id: str
    task_id: str
    previous_status: str
    task_status: str
    previous_version: int
    task_version: int
    attempt_id: str
    attempt_no: int
    evidence_digest: str
    actor: str
    approver_identity: str
    reason: str
    delivery_mode: str
    command_id: str
    replayed: bool
    current: bool
    occurred_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "acceptance_id": self.acceptance_id,
            "review_id": self.review_id,
            "project_id": self.project_id,
            "task_id": self.task_id,
            "previous_status": self.previous_status,
            "task_status": self.task_status,
            "previous_version": self.previous_version,
            "task_version": self.task_version,
            "attempt_id": self.attempt_id,
            "attempt_no": self.attempt_no,
            "evidence_digest": self.evidence_digest,
            "actor": self.actor,
            "approver_identity": self.approver_identity,
            "reason": self.reason,
            "delivery_mode": self.delivery_mode,
            "command_id": self.command_id,
            "replayed": self.replayed,
            "current": self.current,
            "occurred_at": self.occurred_at,
        }


@dataclass(frozen=True)
class _GitCommitEvidence:
    commit_sha: str
    tree_sha: str
    changed_files: tuple[str, ...]
    diff_digest: str


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _utc_iso(clock: Clock | None) -> str:
    return (clock or SystemClock()).now().astimezone(timezone.utc).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _evidence_digest(payload: dict[str, Any]) -> str:
    stripped = {k: v for k, v in payload.items() if k != "evidence_digest"}
    return _sha256_hex(_canonical_json(stripped))


@contextlib.contextmanager
def _tx(conn: storage.TeamCraftConnection) -> Iterator[storage.TeamCraftConnection]:
    if conn.in_transaction:
        yield conn
    else:
        with storage.transaction(conn) as gated:
            yield gated


def _default_run_git(repo_path: str, args: Sequence[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", repo_path, *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return 1, "", str(exc)
    return proc.returncode, proc.stdout, proc.stderr


def _verify_git_commit(
    repo_path: str, commit_sha: str, run_git: GitRunner
) -> _GitCommitEvidence:
    sha = commit_sha.strip()
    if not _SHA_RE.match(sha):
        raise ValidationError(
            "commit_sha must be a full lowercase hex SHA (40 or 64 chars); short SHAs are rejected"
        )
    rc, out, err = run_git(repo_path, ["rev-parse", "--verify", f"{sha}^{{commit}}"])
    if rc != 0 or out.strip() != sha:
        raise ValidationError(
            f"commit_sha {sha!r} could not be verified as a commit in {repo_path}: {err.strip() or out.strip()}"
        )
    rc_t, out_t, err_t = run_git(repo_path, ["cat-file", "-t", sha])
    if rc_t != 0 or out_t.strip() != "commit":
        raise ValidationError(
            f"git object {sha!r} is not a commit: {err_t.strip() or out_t.strip()}"
        )
    rc_anc, _, err_anc = run_git(repo_path, ["merge-base", "--is-ancestor", sha, "HEAD"])
    if rc_anc != 0:
        raise ValidationError(
            f"commit_sha {sha!r} is not reachable from HEAD in {repo_path}: {err_anc.strip()}"
        )
    rc_tree, out_tree, err_tree = run_git(repo_path, ["rev-parse", f"{sha}^{{tree}}"])
    if rc_tree != 0 or not _SHA_RE.match(out_tree.strip()):
        raise ValidationError(
            f"failed to resolve tree SHA for commit {sha!r}: {err_tree.strip()}"
        )
    tree_sha = out_tree.strip()
    rc_diff, out_diff, err_diff = run_git(
        repo_path, ["diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha]
    )
    if rc_diff != 0:
        raise ValidationError(
            f"failed to inspect changed files for commit {sha!r}: {err_diff.strip()}"
        )
    changed_files = tuple(sorted(line.strip() for line in out_diff.splitlines() if line.strip()))
    diff_digest = _sha256_hex(
        _canonical_json(
            {
                "commit_sha": sha,
                "tree_sha": tree_sha,
                "changed_files": list(changed_files),
            }
        )
    )
    return _GitCommitEvidence(
        commit_sha=sha,
        tree_sha=tree_sha,
        changed_files=changed_files,
        diff_digest=diff_digest,
    )


def _require_non_blank(value: Any, name: str, *, max_bytes: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{name} must be a non-blank string")
    cleaned = value.strip()
    if len(cleaned.encode("utf-8")) > max_bytes:
        raise ValidationError(f"{name} exceeds {max_bytes} UTF-8 bytes")
    return cleaned


def _parse_policy(task: domain.Task) -> tuple[dict[str, Any], str]:
    try:
        policy = json.loads(task.execution_policy_json or "{}")
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"task execution_policy_json is malformed: {exc}") from exc
    if not isinstance(policy, dict):
        raise ValidationError("task execution_policy_json must be a JSON object")
    return policy, _sha256_hex(_canonical_json(policy))


def _check_policy_compatible(
    task: domain.Task, policy: dict[str, Any], member_row: Any | None
) -> str | None:
    delivery_mode = policy.get("delivery")
    if delivery_mode in {"local_only", "direct_pr"} or "direct_pr" in policy:
        return f"incompatible delivery policy: {delivery_mode or 'direct_pr'}"
    for forbidden in ("verifier_profile", "verifier_profiles", "required_verifiers"):
        if forbidden in policy and policy[forbidden]:
            return f"explicit verifier policy {forbidden!r} cannot be bypassed by direct acceptance"
    if task.kind == "scout":
        if delivery_mode != "report_only":
            return f"scout direct acceptance requires delivery='report_only', found {delivery_mode!r}"
        if member_row is not None and not bool(member_row["read_only"]):
            return "scout direct acceptance requires a read-only member"
    elif task.kind == "ship":
        if delivery_mode is not None:
            return f"ship direct acceptance rejects explicit delivery policy {delivery_mode!r}"
        if member_row is not None and bool(member_row["read_only"]):
            return "ship direct acceptance requires a writable (non-read-only) member"
    else:
        return f"unsupported task kind: {task.kind!r}"
    return None


def _latest_attempt(conn: Any, task_id: str) -> domain.Attempt | None:
    row = conn.execute(
        "SELECT "
        + ", ".join(domain._ATTEMPT_COLUMNS)
        + " FROM attempts WHERE task_id = ? ORDER BY attempt_no DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        return None
    return domain.Attempt(**domain._row_to(row, domain._ATTEMPT_COLUMNS))


def _occupying_or_unknown_attempts(conn: Any, task_id: str) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT id, status FROM attempts WHERE task_id = ? ORDER BY attempt_no DESC",
        (task_id,),
    ).fetchall()
    bad: list[tuple[str, str]] = []
    for row in rows:
        st = str(row[1])
        if st.lower() in {"created", "starting", "active", "unknown"} or st not in domain.ATTEMPT_STATUSES:
            bad.append((str(row[0]), st))
    return bad


def _member_for_attempt(conn: Any, task_id: str, attempt_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT name, role, read_only, phase, task_id, attempt_id, session_id, agent_session_json"
        " FROM members WHERE attempt_id = ? LIMIT 1",
        (attempt_id,),
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT name, role, read_only, phase, task_id, attempt_id, session_id, agent_session_json"
            " FROM members WHERE task_id = ? ORDER BY updated_at DESC LIMIT 1",
            (task_id,),
        ).fetchone()
    if row is None:
        return None
    native_sid: str | None = None
    if row[7]:
        try:
            parsed = json.loads(str(row[7]))
            if isinstance(parsed, dict) and isinstance(parsed.get("value"), str):
                native_sid = parsed["value"]
            elif isinstance(parsed, str) and parsed.strip():
                native_sid = parsed.strip()
        except (TypeError, ValueError):
            pass
    return {
        "name": str(row[0]),
        "role": str(row[1]),
        "read_only": bool(row[2]),
        "phase": str(row[3]),
        "task_id": None if row[4] is None else str(row[4]),
        "attempt_id": None if row[5] is None else str(row[5]),
        "session_id": None if row[6] is None else str(row[6]),
        "native_session_id": native_sid,
    }


def _worker_identities(conn: Any, task_id: str, attempt: domain.Attempt) -> set[str]:
    identities: set[str] = set()

    def add_id(val: str | None, prefix: str | None = None) -> None:
        if val and val.strip():
            norm = val.strip().lower()
            identities.add(norm)
            if prefix:
                identities.add(f"{prefix}:{norm}")

    add_id(attempt.agent_id, "agent")
    member = _member_for_attempt(conn, task_id, attempt.id)
    if member is not None:
        add_id(member["name"], "member")
        add_id(member["session_id"], "session")
        add_id(member["native_session_id"], "native")
    for srow in conn.execute(
        "SELECT id, native_session_id FROM sessions WHERE attempt_id = ?",
        (attempt.id,),
    ).fetchall():
        add_id(str(srow[0]), "session")
        if srow[1] is not None:
            add_id(str(srow[1]), "native")
    return identities


def _identity_matches_set(identity: str, worker_ids: set[str]) -> bool:
    norm = identity.strip().lower()
    if not norm:
        return False
    if norm in worker_ids:
        return True
    if ":" in norm:
        _, bare = norm.split(":", 1)
        if bare.strip() and bare.strip() in worker_ids:
            return True
    return False


def _verify_actor_identity(
    conn: Any, project_id: str, actor: str, explicit_identity: str | None
) -> str:
    actor_clean = _require_non_blank(actor, "actor", max_bytes=MAX_ACTOR_BYTES)
    resolved = (
        _require_non_blank(explicit_identity, "identity", max_bytes=MAX_ACTOR_BYTES)
        if explicit_identity is not None
        else actor_clean
    )
    claims_ceo = (
        actor_clean.lower() == "ceo"
        or actor_clean.lower().startswith("ceo:")
        or resolved.lower() == "ceo"
        or resolved.lower().startswith("ceo:")
    )
    if claims_ceo:
        init = ceo_initialization.get_initialization(conn, project_id)
        if init is None or init.state != "initialized" or not init.teamcraft_session_id:
            raise ValidationError(
                "CEO actor requires a verified, initialized CEO session for this project"
            )
        canonical = f"ceo:{init.teamcraft_session_id}"
        if resolved != canonical:
            raise ValidationError(
                f"CEO identity {resolved!r} does not match initialized CEO session {canonical!r}"
            )
        return canonical
    return resolved


def _m4_evidence_reasons(
    conn: Any, task_id: str, attempt: domain.Attempt | None
) -> list[str]:
    reasons: list[str] = []
    aid = attempt.id if attempt is not None else ""
    if conn.execute(
        "SELECT 1 FROM worktree_verifications WHERE task_id = ? OR attempt_id = ? LIMIT 1",
        (task_id, aid),
    ).fetchone() is not None:
        reasons.append("M4 worktree verification evidence exists")
    if conn.execute(
        "SELECT 1 FROM events WHERE (task_id = ? OR attempt_id = ?)"
        " AND (kind LIKE 'worktree_%' OR kind LIKE 'delivery_%') LIMIT 1",
        (task_id, aid),
    ).fetchone() is not None:
        reasons.append("M4 worktree or delivery event exists")
    if conn.execute(
        "SELECT 1 FROM attempts WHERE task_id = ? AND branch IS NOT NULL LIMIT 1",
        (task_id,),
    ).fetchone() is not None:
        reasons.append("M4 worktree branch was allocated for this Task")
    if conn.execute(
        "SELECT 1 FROM commands WHERE state IN ('pending','running','unknown')"
        " AND (kind LIKE 'worktree.%' OR kind LIKE 'delivery.%' OR kind LIKE 'verification.%')"
        " AND (json_extract(payload_json, '$.task_id') = ?"
        " OR json_extract(payload_json, '$.attempt_id') = ?) LIMIT 1",
        (task_id, aid),
    ).fetchone() is not None:
        reasons.append("unresolved worktree/delivery/verification Command exists")
    if attempt is not None:
        if conn.execute(
            "SELECT 1 FROM verifications WHERE task_id = ? AND attempt_id = ?"
            " AND status IN ('fail', 'error') LIMIT 1",
            (task_id, attempt.id),
        ).fetchone() is not None:
            reasons.append("failed or errored Verification exists for this Attempt")
        if conn.execute(
            "SELECT 1 FROM approvals WHERE task_id = ? AND attempt_id = ?"
            " AND decision = 'reject' LIMIT 1",
            (task_id, attempt.id),
        ).fetchone() is not None:
            reasons.append("rejected Approval exists for this Attempt")
    return reasons


def _unfinished_dependencies(conn: Any, task_id: str) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT d.depends_on_id, t.status FROM task_dependencies d"
        " JOIN tasks t ON t.id = d.depends_on_id"
        " WHERE d.task_id = ? AND t.status != 'done'"
        " ORDER BY d.depends_on_id ASC",
        (task_id,),
    ).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _final_worker_report_row(conn: Any, attempt_id: str) -> Any | None:
    return conn.execute(
        "SELECT id, task_id, task_version, brief_digest, outcome, report_digest, report_json"
        " FROM worker_reports WHERE attempt_id = ? AND report_kind = 'final'"
        " ORDER BY id DESC LIMIT 1",
        (attempt_id,),
    ).fetchone()


def _latest_review_payload(
    conn: Any, task_id: str, *, attempt_id: str | None = None, task_version: int | None = None
) -> tuple[dict[str, Any], str] | None:
    sql = "SELECT payload_json, occurred_at FROM events WHERE kind = ? AND task_id = ?"
    params: list[Any] = [REVIEW_EVENT_KIND, task_id]
    if attempt_id is not None:
        sql += " AND attempt_id = ?"
        params.append(attempt_id)
    if task_version is not None:
        sql += " AND json_extract(payload_json, '$.task_version') = ?"
        params.append(task_version)
    sql += " ORDER BY seq DESC LIMIT 1"
    row = conn.execute(sql, tuple(params)).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(str(row[0]))
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload, str(row[1])


def _review_from_payload(
    payload: dict[str, Any], occurred_at: str, *, replayed: bool
) -> DirectReview:
    return DirectReview(
        review_id=str(payload["review_id"]),
        project_id=str(payload["project_id"]),
        task_id=str(payload["task_id"]),
        task_kind=str(payload["task_kind"]),
        task_version=int(payload["task_version"]),
        attempt_id=str(payload["attempt_id"]),
        attempt_no=int(payload["attempt_no"]),
        dispatch_task_version=int(payload["dispatch_task_version"]),
        brief_digest=str(payload["brief_digest"]),
        policy_digest=str(payload["policy_digest"]),
        report_source=str(payload["report_source"]),
        worker_report_digest=payload.get("worker_report_digest"),
        commit_sha=payload.get("commit_sha"),
        tree_sha=payload.get("tree_sha"),
        diff_digest=payload.get("diff_digest"),
        changed_files=tuple(payload.get("changed_files") or ()),
        verifier_task_id=payload.get("verifier_task_id"),
        verifier_attempt_id=payload.get("verifier_attempt_id"),
        verifier_report_digest=payload.get("verifier_report_digest"),
        verification_summary=str(payload["verification_summary"]),
        reviewer_identity=str(payload["reviewer_identity"]),
        recorded_by=str(payload["recorded_by"]),
        reason=str(payload["reason"]),
        decision=str(payload["decision"]),
        evidence_digest=str(payload["evidence_digest"]),
        command_id=str(payload["command_id"]),
        replayed=replayed,
        occurred_at=occurred_at,
    )


def _validate_verifier_task(
    conn: Any,
    project_id: str,
    target_task: domain.Task,
    target_worker_ids: set[str],
    verifier_task_id: str,
) -> tuple[domain.Task, domain.Attempt, str | None, str]:
    vid = require_entity_id(verifier_task_id)
    if vid == target_task.id:
        raise ValidationError("verifier_task_id cannot reference the target Task itself")
    vtask = domain.get_task(conn, vid)
    if vtask.project_id != project_id:
        raise ValidationError("verifier_task_id belongs to a different project")
    if _occupying_or_unknown_attempts(conn, vtask.id):
        raise ConflictError("verifier Task still has an occupying or unknown Attempt")
    vattempt = _latest_attempt(conn, vtask.id)
    if vattempt is None or vattempt.status != "finished":
        raise ValidationError("verifier Task must have a finished latest Attempt")
    # Check distinct worker/session identity.
    vworker_ids = _worker_identities(conn, vtask.id, vattempt)
    if target_worker_ids and vworker_ids and (target_worker_ids & vworker_ids):
        raise ValidationError(
            "verifier Task shares worker/session identity with the target Task (self-verification prohibited)"
        )
    # Check no circular verification reference.
    circ = conn.execute(
        "SELECT 1 FROM events WHERE kind = ? AND task_id = ?"
        " AND json_extract(payload_json, '$.verifier_task_id') = ? LIMIT 1",
        (REVIEW_EVENT_KIND, vtask.id, target_task.id),
    ).fetchone()
    if circ is not None:
        raise ValidationError(
            "circular verification reference detected between target Task and verifier Task"
        )
    # Check verifier report if recorded: reject failed/blocked outcome.
    vreport_digest: str | None = None
    vrep = _final_worker_report_row(conn, vattempt.id)
    if vrep is not None:
        if str(vrep[4]) != "completed":
            raise ValidationError(
                f"verifier Task final WorkerReport has non-completed outcome {vrep[4]!r}"
            )
        vreport_digest = str(vrep[5])
    else:
        # Check historical report attestation for verifier task.
        hatt = conn.execute(
            "SELECT json_extract(payload_json, '$.report_digest') FROM events"
            " WHERE kind = ? AND task_id = ? AND attempt_id = ? ORDER BY seq DESC LIMIT 1",
            (HISTORICAL_REPORT_EVENT_KIND, vtask.id, vattempt.id),
        ).fetchone()
        if hatt is not None and hatt[0]:
            vreport_digest = str(hatt[0])
    vmember = _member_for_attempt(conn, vtask.id, vattempt.id)
    default_reviewer = (
        f"member:{vmember['name']}"
        if vmember is not None
        else f"verifier_task:{vtask.id}"
    )
    return vtask, vattempt, vreport_digest, default_reviewer


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def inspect_direct_acceptance(
    conn: Any,
    project_id: str,
    task_id: str,
) -> DirectAcceptanceInspection:
    """Pure read-only preflight inspection for direct-workspace acceptance."""
    domain.require_head(conn)
    pid = require_entity_id(project_id)
    tid = require_entity_id(task_id)
    project = domain.get_project(conn, pid)
    task = domain.get_task(conn, tid)

    blocking: list[str] = []
    required: list[str] = []

    if task.project_id != pid:
        blocking.append("project_mismatch")
    if task.kind not in {"ship", "scout"}:
        blocking.append(f"unsupported_kind:{task.kind}")
    if task.status != "verifying":
        blocking.append(f"status_not_verifying:{task.status}")

    occupying = _occupying_or_unknown_attempts(conn, task.id)
    if occupying:
        blocking.append(
            "occupying_attempt:" + ",".join(f"{aid}:{st}" for aid, st in occupying)
        )

    attempt = _latest_attempt(conn, task.id)
    workspace_mode = "missing"
    member_row: dict[str, Any] | None = None
    worker_report_present = False
    brief_ok = False
    policy_digest: str | None = None

    if attempt is None:
        blocking.append("no_attempt")
    else:
        if attempt.status != "finished":
            blocking.append(f"attempt_not_finished:{attempt.status}")
        if (
            attempt.worktree_path == project.repo_path
            and attempt.branch is None
            and attempt.commit_sha is None
        ):
            workspace_mode = "project_root"
        elif attempt.branch is not None or attempt.commit_sha is not None:
            workspace_mode = "worktree"
            blocking.append("workspace_has_branch_or_commit")
        else:
            workspace_mode = "mismatched"
            blocking.append("workspace_not_project_root")

        member_row = _member_for_attempt(conn, task.id, attempt.id)
        if member_row is not None and member_row["phase"] != "completed":
            blocking.append(f"member_not_completed:{member_row['phase']}")

        try:
            brief = briefs.get_attempt_brief(conn, attempt.id)
            if brief.task_id != task.id or not _DIGEST64_RE.match(brief.brief_digest):
                blocking.append("brief_invalid")
            elif task.version != brief.task_version + 1:
                blocking.append(
                    f"version_drift:task_v{task.version}!=brief_v{brief.task_version}+1"
                )
            else:
                brief_ok = True
        except NotFoundError:
            blocking.append("brief_missing")

        rep = _final_worker_report_row(conn, attempt.id)
        if rep is not None:
            if str(rep[4]) == "completed":
                worker_report_present = True
            else:
                blocking.append(f"worker_report_outcome:{rep[4]}")
        else:
            required.append("historical_report")

    try:
        policy, policy_digest = _parse_policy(task)
        policy_err = _check_policy_compatible(task, policy, member_row)
        if policy_err is not None:
            blocking.append(f"policy_incompatible:{policy_err}")
    except ValidationError as exc:
        blocking.append(f"policy_invalid:{exc}")

    m4_reasons = _m4_evidence_reasons(conn, task.id, attempt)
    m4_present = bool(m4_reasons)
    if m4_present:
        for reason in m4_reasons:
            blocking.append(f"m4_exclusive:{reason}")

    unfinished = _unfinished_dependencies(conn, task.id)
    if unfinished:
        blocking.append(
            "unfinished_dependencies:" + ",".join(f"{dep}:{st}" for dep, st in unfinished)
        )

    required.append("independent_review")
    if task.kind == "ship":
        required.append("commit_binding")

    latest_review_obj: dict[str, Any] | None = None
    review_current = False
    if attempt is not None:
        rev = _latest_review_payload(
            conn, task.id, attempt_id=attempt.id, task_version=task.version
        )
        if rev is not None:
            rpayload, roccurred = rev
            latest_review_obj = dict(rpayload)
            latest_review_obj["occurred_at"] = roccurred
            if (
                rpayload.get("decision") == "pass"
                and policy_digest is not None
                and rpayload.get("policy_digest") == policy_digest
                and _evidence_digest(rpayload) == rpayload.get("evidence_digest")
                and brief_ok
            ):
                review_current = True

    eligible_for_review = len(blocking) == 0
    eligible_for_acceptance = eligible_for_review and review_current

    return DirectAcceptanceInspection(
        task_id=task.id,
        project_id=task.project_id,
        kind=task.kind,
        status=task.status,
        task_version=task.version,
        attempt_id=None if attempt is None else attempt.id,
        attempt_no=None if attempt is None else attempt.attempt_no,
        attempt_status=None if attempt is None else attempt.status,
        workspace_mode=workspace_mode,
        worker_report_present=worker_report_present,
        m4_evidence_present=m4_present,
        eligible_for_review=eligible_for_review,
        eligible_for_acceptance=eligible_for_acceptance,
        blocking_reasons=tuple(blocking),
        required_evidence=tuple(required),
        latest_review=latest_review_obj,
    )


def record_direct_review(
    conn: storage.TeamCraftConnection,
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
    run_git: GitRunner | None = None,
    clock: Clock | None = None,
) -> DirectReview:
    """Record an audited, idempotent independent review for a direct-workspace Task."""
    domain.require_head(conn)
    pid = require_entity_id(project_id)
    tid = require_entity_id(task_id)
    if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 0:
        raise ValidationError("expected_version must be a non-negative integer")
    actor_clean = _require_non_blank(actor, "actor", max_bytes=MAX_ACTOR_BYTES)
    reason_clean = _require_non_blank(reason, "reason", max_bytes=MAX_REASON_BYTES)
    evidence_clean = _require_non_blank(evidence, "evidence", max_bytes=MAX_EVIDENCE_BYTES)
    key = _require_non_blank(idempotency_key, "idempotency_key", max_bytes=MAX_IDEMPOTENCY_KEY_LENGTH)
    if report_source not in REPORT_SOURCES:
        raise ValidationError(
            f"report_source must be one of {sorted(REPORT_SOURCES)}, got {report_source!r}"
        )

    parsed_historical: dict[str, Any] | None = None
    if report_source == "historical":
        if report_json is None:
            raise ValidationError("report_source='historical' requires report_json")
        parsed_historical = worker_reports.parse_worker_report(report_json)
        if parsed_historical["report_kind"] != "final" or parsed_historical.get("outcome") != "completed":
            raise ValidationError("historical WorkerReport must be report_kind='final' with outcome='completed'")
    elif report_json is not None:
        raise ValidationError(f"report_json is only accepted when report_source='historical'")

    # Read project & task before write transaction so Git verification runs
    # strictly OUTSIDE the SQLite write lock.
    project = domain.get_project(conn, pid)
    pre_task = domain.get_task(conn, tid)
    if pre_task.project_id != pid:
        raise ValidationError(f"task {tid} does not belong to project {pid}")

    git_evidence: _GitCommitEvidence | None = None
    if commit_sha is not None and commit_sha.strip():
        git_evidence = _verify_git_commit(
            project.repo_path, commit_sha.strip(), run_git or _default_run_git
        )
    elif pre_task.kind == "ship":
        raise ValidationError("ship direct review requires a full --commit-sha")

    # Normalize requested identity fields for idempotency comparison.
    request_fingerprint = {
        "project_id": pid,
        "task_id": tid,
        "expected_version": expected_version,
        "actor": actor_clean,
        "recorded_by": (recorded_by or actor_clean).strip(),
        "reviewer_identity": None if reviewer_identity is None else reviewer_identity.strip(),
        "reason": reason_clean,
        "evidence": evidence_clean,
        "verifier_task_id": None if verifier_task_id is None else require_entity_id(verifier_task_id),
        "commit_sha": None if git_evidence is None else git_evidence.commit_sha,
        "report_source": report_source,
        "historical_report_digest": None if parsed_historical is None else parsed_historical["report_digest"],
    }

    with _tx(conn):
        leader.require_project_lease(conn, lease, pid, clock=clock)

        # Idempotency check BEFORE status/version checks so confirmed retries replay cleanly.
        existing = conn.execute(
            "SELECT id, kind, state, payload_json, result_json FROM commands WHERE idempotency_key = ?",
            (key,),
        ).fetchone()
        if existing is not None:
            cmd_id, cmd_kind, cmd_state, cmd_payload_raw, cmd_result_raw = (
                str(existing[0]), str(existing[1]), str(existing[2]),
                str(existing[3]), None if existing[4] is None else str(existing[4]),
            )
            if cmd_kind != REVIEW_COMMAND_KIND:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} already belongs to command kind {cmd_kind!r}",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            try:
                stored_payload = json.loads(cmd_payload_raw)
            except (TypeError, ValueError) as exc:
                raise ConflictError(f"stored command payload malformed: {exc}") from exc
            if stored_payload.get("request") != request_fingerprint:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} was already used with a different review request",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            if cmd_state == "confirmed":
                res = json.loads(cmd_result_raw or "{}")
                rev_id = str(res["review_id"])
                row = conn.execute(
                    "SELECT payload_json, occurred_at FROM events"
                    " WHERE kind = ? AND task_id = ?"
                    " AND json_extract(payload_json, '$.review_id') = ?"
                    " ORDER BY seq DESC LIMIT 1",
                    (REVIEW_EVENT_KIND, tid, rev_id),
                ).fetchone()
                if row is None:
                    raise ConflictError(f"confirmed review event {rev_id!r} missing")
                return _review_from_payload(json.loads(str(row[0])), str(row[1]), replayed=True)
            raise IllegalTransitionError(
                f"direct.review command {cmd_id} is in state {cmd_state!r}; reconcile before retry",
                entity="command", current=cmd_state, event="direct.review",
            )

        # D01..D16 re-verified inside the write transaction.
        task = domain.get_task(conn, tid)
        if task.project_id != pid:
            raise ValidationError(f"task {tid} does not belong to project {pid}")
        if task.kind not in {"ship", "scout"}:
            raise ValidationError(f"unsupported task kind for direct acceptance: {task.kind!r}")
        if task.status != "verifying":
            raise IllegalTransitionError(
                f"direct review requires Task in 'verifying', found {task.status!r}",
                entity="task", current=task.status, event="direct.review",
            )
        if task.version != expected_version:
            raise domain.VersionConflictError(
                f"task {task.id} version conflict: expected {expected_version}, found {task.version}",
                entity_id=task.id, expected=expected_version, found=task.version,
            )

        # D04 & D05
        occupying = _occupying_or_unknown_attempts(conn, task.id)
        if occupying:
            raise ConflictError(
                "direct review refused: occupying or unknown Attempt exists: "
                + ", ".join(f"{aid}={st}" for aid, st in occupying)
            )
        attempt = _latest_attempt(conn, task.id)
        if attempt is None or attempt.status != "finished":
            raise IllegalTransitionError(
                "direct review requires a finished latest Attempt",
                entity="attempt",
                current="none" if attempt is None else attempt.status,
                event="direct.review",
            )

        # D06
        member_row = _member_for_attempt(conn, task.id, attempt.id)
        if member_row is not None and member_row["phase"] != "completed":
            raise ConflictError(
                f"bound member {member_row['name']!r} is in phase {member_row['phase']!r}, expected 'completed'"
            )

        # D07
        if (
            attempt.worktree_path != project.repo_path
            or attempt.branch is not None
            or attempt.commit_sha is not None
        ):
            raise ConflictError(
                "direct review requires Attempt workspace at project root with no allocated branch or commit"
            )

        # D08
        policy, policy_digest = _parse_policy(task)
        policy_err = _check_policy_compatible(task, policy, member_row)
        if policy_err is not None:
            raise ConflictError(policy_err)

        # D09
        m4_reasons = _m4_evidence_reasons(conn, task.id, attempt)
        if m4_reasons:
            raise ConflictError("direct review refused (M4 exclusivity): " + "; ".join(m4_reasons))

        # D10
        brief = briefs.get_attempt_brief(conn, attempt.id)
        if brief.task_id != task.id or not _DIGEST64_RE.match(brief.brief_digest):
            raise ValidationError("Attempt Brief binding is invalid")
        if task.version != brief.task_version + 1:
            raise ConflictError(
                f"Task version drift: current version {task.version} != brief dispatch version {brief.task_version} + 1"
            )

        # D15
        unfinished = _unfinished_dependencies(conn, task.id)
        if unfinished:
            raise IllegalTransitionError(
                "direct review refused: unfinished hard dependencies: "
                + ", ".join(f"{dep}={st}" for dep, st in unfinished),
                entity="task", current=task.status, event="direct.review",
                reason_code="DEPENDENCIES_NOT_SATISFIED",
            )

        # D11 Report handling
        existing_final = _final_worker_report_row(conn, attempt.id)
        worker_report_digest: str | None = None
        if report_source == "recorded":
            if existing_final is None:
                raise ValidationError(
                    "no persisted final WorkerReport exists; use --report-source historical or reverified"
                )
            if (
                str(existing_final[1]) != task.id
                or int(existing_final[2]) != brief.task_version
                or str(existing_final[3]) != brief.brief_digest
                or str(existing_final[4]) != "completed"
            ):
                raise ValidationError(
                    f"persisted final WorkerReport does not match Brief or has non-completed outcome ({existing_final[4]!r})"
                )
            worker_report_digest = str(existing_final[5])
        elif report_source == "historical":
            if existing_final is not None:
                raise ConflictError(
                    "a persisted final WorkerReport already exists; use report_source='recorded'"
                )
            assert parsed_historical is not None
            if (
                parsed_historical["task_id"] != task.id
                or parsed_historical["attempt_id"] != attempt.id
                or parsed_historical["task_version"] != brief.task_version
                or parsed_historical["brief_digest"] != brief.brief_digest
            ):
                raise ValidationError(
                    "historical WorkerReport does not match Task, Attempt, dispatch version, or Brief digest"
                )
            worker_report_digest = str(parsed_historical["report_digest"])
        else:  # reverified
            if existing_final is not None:
                if str(existing_final[4]) != "completed":
                    raise ValidationError(
                        f"cannot reverify over a persisted {existing_final[4]!r} WorkerReport"
                    )
                raise ConflictError(
                    "a persisted final WorkerReport already exists; use report_source='recorded'"
                )
            if reviewer_identity is None and verifier_task_id is None:
                raise ValidationError(
                    "report_source='reverified' requires an explicit independent reviewer_identity or verifier_task_id"
                )

        # D12 & D13: Independent verification & actor identity
        resolved_recorded_by = _verify_actor_identity(conn, pid, actor_clean, recorded_by)
        target_worker_ids = _worker_identities(conn, task.id, attempt)

        verifier_attempt_id: str | None = None
        verifier_report_digest: str | None = None
        resolved_verifier_tid: str | None = None
        default_reviewer: str | None = None

        if verifier_task_id is not None:
            vtask, vattempt, vrep_digest, default_reviewer = _validate_verifier_task(
                conn, pid, task, target_worker_ids, verifier_task_id
            )
            resolved_verifier_tid = vtask.id
            verifier_attempt_id = vattempt.id
            verifier_report_digest = vrep_digest

        if reviewer_identity is not None:
            resolved_reviewer = _verify_actor_identity(
                conn, pid, reviewer_identity, reviewer_identity
            )
        elif default_reviewer is not None:
            resolved_reviewer = default_reviewer
        elif task.kind == "scout":
            resolved_reviewer = resolved_recorded_by
        else:
            raise ValidationError(
                "ship direct review requires --verifier-task-id or explicit independent --reviewer-identity"
            )

        if _identity_matches_set(resolved_reviewer, target_worker_ids):
            raise ValidationError(
                f"reviewer_identity {resolved_reviewer!r} matches the target worker (self-verification prohibited)"
            )

        review_id = DEFAULT_ID_FACTORY.new("direct_review")
        cmd_payload = {
            "project_id": pid,
            "task_id": task.id,
            "task_version": task.version,
            "attempt_id": attempt.id,
            "attempt_no": attempt.attempt_no,
            "review_id": review_id,
            "request": request_fingerprint,
        }
        evidence_env = _canonical_json(
            {
                "project_id": pid,
                "task_id": task.id,
                "task_version": task.version,
                "attempt_id": attempt.id,
                "attempt_no": attempt.attempt_no,
                "digest": brief.brief_digest,
            }
        )
        submission = commands.submit_command(
            conn,
            idempotency_key=key,
            kind=REVIEW_COMMAND_KIND,
            payload_json=_canonical_json(cmd_payload),
            evidence_json=evidence_env,
            clock=clock,
        )
        cmd = submission.command
        if cmd.state != "pending":
            raise IllegalTransitionError(
                f"direct.review command {cmd.id} is in state {cmd.state!r}",
                entity="command", current=cmd.state, event="direct.review",
            )
        commands.claim_command(conn, cmd.id, clock=clock)

        # Append historical provenance event if applicable (never touch worker_reports or usage!).
        if report_source == "historical":
            assert parsed_historical is not None
            events.append_event(
                conn,
                HISTORICAL_REPORT_EVENT_KIND,
                project_id=pid,
                task_id=task.id,
                attempt_id=attempt.id,
                payload_json=_canonical_json(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "review_id": review_id,
                        "task_id": task.id,
                        "attempt_id": attempt.id,
                        "dispatch_task_version": brief.task_version,
                        "brief_digest": brief.brief_digest,
                        "report_digest": worker_report_digest,
                        "milestone_id": parsed_historical["milestone_id"],
                        "artifact_digest": parsed_historical.get("artifact_digest"),
                        "summary": parsed_historical["summary"],
                        "recorded_by": resolved_recorded_by,
                        "reason": reason_clean,
                        "command_id": cmd.id,
                    }
                ),
                clock=clock,
            )
        elif report_source == "reverified":
            events.append_event(
                conn,
                HISTORICAL_REVERIFICATION_EVENT_KIND,
                project_id=pid,
                task_id=task.id,
                attempt_id=attempt.id,
                payload_json=_canonical_json(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "review_id": review_id,
                        "task_id": task.id,
                        "attempt_id": attempt.id,
                        "dispatch_task_version": brief.task_version,
                        "brief_digest": brief.brief_digest,
                        "original_report_missing": True,
                        "commit_sha": None if git_evidence is None else git_evidence.commit_sha,
                        "verifier_task_id": resolved_verifier_tid,
                        "verification_summary": evidence_clean,
                        "reviewer_identity": resolved_reviewer,
                        "recorded_by": resolved_recorded_by,
                        "reason": reason_clean,
                        "command_id": cmd.id,
                    }
                ),
                clock=clock,
            )

        review_payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "review_id": review_id,
            "project_id": pid,
            "task_id": task.id,
            "task_kind": task.kind,
            "task_version": task.version,
            "attempt_id": attempt.id,
            "attempt_no": attempt.attempt_no,
            "dispatch_task_version": brief.task_version,
            "brief_digest": brief.brief_digest,
            "policy_digest": policy_digest,
            "report_source": report_source,
            "worker_report_digest": worker_report_digest,
            "commit_sha": None if git_evidence is None else git_evidence.commit_sha,
            "tree_sha": None if git_evidence is None else git_evidence.tree_sha,
            "diff_digest": None if git_evidence is None else git_evidence.diff_digest,
            "changed_files": [] if git_evidence is None else list(git_evidence.changed_files),
            "verifier_task_id": resolved_verifier_tid,
            "verifier_attempt_id": verifier_attempt_id,
            "verifier_report_digest": verifier_report_digest,
            "verification_summary": evidence_clean,
            "reviewer_identity": resolved_reviewer,
            "recorded_by": resolved_recorded_by,
            "reason": reason_clean,
            "decision": "pass",
            "command_id": cmd.id,
        }
        digest = _evidence_digest(review_payload)
        review_payload["evidence_digest"] = digest

        ev = events.append_event(
            conn,
            REVIEW_EVENT_KIND,
            project_id=pid,
            task_id=task.id,
            attempt_id=attempt.id,
            payload_json=_canonical_json(review_payload),
            clock=clock,
        )
        commands.confirm_command(
            conn,
            cmd.id,
            result_json=_canonical_json(
                {
                    "review_id": review_id,
                    "evidence_digest": digest,
                    "event_id": ev.event_id,
                }
            ),
            clock=clock,
        )
        leader.require_project_lease(conn, lease, pid, clock=clock)
        return _review_from_payload(review_payload, ev.occurred_at, replayed=False)


def accept_direct_workspace(
    conn: storage.TeamCraftConnection,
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
) -> DirectAcceptance:
    """Idempotently approve a reviewed direct-workspace Task and CAS verifying -> done."""
    domain.require_head(conn)
    pid = require_entity_id(project_id)
    tid = require_entity_id(task_id)
    rid = require_entity_id(review_id)
    if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 0:
        raise ValidationError("expected_version must be a non-negative integer")
    digest_clean = _require_non_blank(evidence_digest, "evidence_digest", max_bytes=128)
    if not _DIGEST64_RE.match(digest_clean):
        raise ValidationError("evidence_digest must be a 64-char lowercase SHA-256 hex digest")
    actor_clean = _require_non_blank(actor, "actor", max_bytes=MAX_ACTOR_BYTES)
    reason_clean = _require_non_blank(reason, "reason", max_bytes=MAX_REASON_BYTES)
    key = _require_non_blank(idempotency_key, "idempotency_key", max_bytes=MAX_IDEMPOTENCY_KEY_LENGTH)

    with _tx(conn):
        leader.require_project_lease(conn, lease, pid, clock=clock)
        resolved_approver = _verify_actor_identity(conn, pid, actor_clean, approver_identity)

        request_fingerprint = {
            "project_id": pid,
            "task_id": tid,
            "expected_version": expected_version,
            "review_id": rid,
            "evidence_digest": digest_clean,
            "actor": actor_clean,
            "approver_identity": resolved_approver,
            "reason": reason_clean,
        }

        # Idempotency check FIRST (before verifying-status check so confirmed retries replay cleanly).
        existing = conn.execute(
            "SELECT id, kind, state, payload_json, result_json FROM commands WHERE idempotency_key = ?",
            (key,),
        ).fetchone()
        if existing is not None:
            cmd_id, cmd_kind, cmd_state, cmd_payload_raw, cmd_result_raw = (
                str(existing[0]), str(existing[1]), str(existing[2]),
                str(existing[3]), None if existing[4] is None else str(existing[4]),
            )
            if cmd_kind != ACCEPT_COMMAND_KIND:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} already belongs to command kind {cmd_kind!r}",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            try:
                stored_payload = json.loads(cmd_payload_raw)
            except (TypeError, ValueError) as exc:
                raise ConflictError(f"stored command payload malformed: {exc}") from exc
            if stored_payload.get("request") != request_fingerprint:
                raise IdempotencyConflictError(
                    f"idempotency_key {key!r} was already used with a different acceptance request",
                    idempotency_key=key, existing_command_id=cmd_id,
                )
            if cmd_state == "confirmed":
                res = json.loads(cmd_result_raw or "{}")
                acceptance_id = str(res["acceptance_id"])
                return DirectAcceptance(
                    acceptance_id=acceptance_id,
                    review_id=str(res["review_id"]),
                    project_id=str(res["project_id"]),
                    task_id=str(res["task_id"]),
                    previous_status=str(res["previous_status"]),
                    task_status=str(res["task_status"]),
                    previous_version=int(res["previous_version"]),
                    task_version=int(res["task_version"]),
                    attempt_id=str(res["attempt_id"]),
                    attempt_no=int(res["attempt_no"]),
                    evidence_digest=str(res["evidence_digest"]),
                    actor=str(res["actor"]),
                    approver_identity=str(res["approver_identity"]),
                    reason=str(res["reason"]),
                    delivery_mode=DELIVERY_MODE,
                    command_id=cmd_id,
                    replayed=True,
                    current=direct_acceptance_is_current(conn, acceptance_id),
                    occurred_at=str(res["occurred_at"]),
                )
            raise IllegalTransitionError(
                f"direct.accept command {cmd_id} is in state {cmd_state!r}; reconcile before retry",
                entity="command", current=cmd_state, event="direct.accept",
            )

        # Refuse if another unresolved direct.accept command exists for this Task.
        other_cmd = conn.execute(
            "SELECT id, state FROM commands WHERE kind = ?"
            " AND state IN ('pending','running','unknown')"
            " AND json_extract(payload_json, '$.task_id') = ?"
            " AND idempotency_key != ? LIMIT 1",
            (ACCEPT_COMMAND_KIND, tid, key),
        ).fetchone()
        if other_cmd is not None:
            raise ConflictError(
                f"another unresolved direct.accept command {other_cmd[0]} ({other_cmd[1]}) exists for this Task"
            )

        # Re-verify all gates (D01..D16).
        project = domain.get_project(conn, pid)
        task = domain.get_task(conn, tid)
        if task.project_id != pid:
            raise ValidationError(f"task {tid} does not belong to project {pid}")
        if task.kind not in {"ship", "scout"}:
            raise ValidationError(f"unsupported task kind: {task.kind!r}")
        if task.status != "verifying":
            raise IllegalTransitionError(
                f"direct acceptance requires Task in 'verifying', found {task.status!r}",
                entity="task", current=task.status, event=domain.DIRECT_WORKSPACE_ACCEPT_EVENT,
            )
        if task.version != expected_version:
            raise domain.VersionConflictError(
                f"task {task.id} version conflict: expected {expected_version}, found {task.version}",
                entity_id=task.id, expected=expected_version, found=task.version,
            )

        occupying = _occupying_or_unknown_attempts(conn, task.id)
        if occupying:
            raise ConflictError("direct acceptance refused: occupying or unknown Attempt exists")
        attempt = _latest_attempt(conn, task.id)
        if attempt is None or attempt.status != "finished":
            raise IllegalTransitionError(
                "direct acceptance requires a finished latest Attempt",
                entity="attempt",
                current="none" if attempt is None else attempt.status,
                event=domain.DIRECT_WORKSPACE_ACCEPT_EVENT,
            )
        if (
            attempt.worktree_path != project.repo_path
            or attempt.branch is not None
            or attempt.commit_sha is not None
        ):
            raise ConflictError(
                "direct acceptance requires Attempt workspace at project root with no allocated branch or commit"
            )

        member_row = _member_for_attempt(conn, task.id, attempt.id)
        if member_row is not None and member_row["phase"] != "completed":
            raise ConflictError(
                f"bound member {member_row['name']!r} is in phase {member_row['phase']!r}, expected 'completed'"
            )

        # D13: Approver identity must be distinct from target worker.
        target_worker_ids = _worker_identities(conn, task.id, attempt)
        if _identity_matches_set(resolved_approver, target_worker_ids) or _identity_matches_set(
            actor_clean, target_worker_ids
        ):
            raise ValidationError(
                f"approver identity {resolved_approver!r} matches the target worker (self-approval prohibited)"
            )

        # D08
        policy, policy_digest = _parse_policy(task)
        policy_err = _check_policy_compatible(task, policy, member_row)
        if policy_err is not None:
            raise ConflictError(policy_err)

        # D09
        m4_reasons = _m4_evidence_reasons(conn, task.id, attempt)
        if m4_reasons:
            raise ConflictError("direct acceptance refused (M4 exclusivity): " + "; ".join(m4_reasons))

        # D10
        brief = briefs.get_attempt_brief(conn, attempt.id)
        if brief.task_id != task.id or task.version != brief.task_version + 1:
            raise ConflictError("Attempt Brief binding is missing or drifted")

        # D15
        unfinished = _unfinished_dependencies(conn, task.id)
        if unfinished:
            raise IllegalTransitionError(
                "direct acceptance refused: unfinished hard dependencies",
                entity="task", current=task.status, event=domain.DIRECT_WORKSPACE_ACCEPT_EVENT,
                reason_code="DEPENDENCIES_NOT_SATISFIED",
            )

        # Load and verify the exact review_id and evidence_digest.
        rev_row = conn.execute(
            "SELECT payload_json FROM events WHERE kind = ? AND task_id = ? AND attempt_id = ?"
            " AND json_extract(payload_json, '$.review_id') = ?"
            " ORDER BY seq DESC LIMIT 1",
            (REVIEW_EVENT_KIND, task.id, attempt.id, rid),
        ).fetchone()
        if rev_row is None:
            raise NotFoundError(f"direct review {rid!r} not found for Task {task.id}")
        review_payload = json.loads(str(rev_row[0]))
        if (
            review_payload.get("project_id") != pid
            or review_payload.get("task_id") != task.id
            or review_payload.get("task_kind") != task.kind
            or review_payload.get("task_version") != task.version
            or review_payload.get("attempt_id") != attempt.id
            or review_payload.get("attempt_no") != attempt.attempt_no
            or review_payload.get("brief_digest") != brief.brief_digest
            or review_payload.get("policy_digest") != policy_digest
            or review_payload.get("decision") != "pass"
        ):
            raise ConflictError("direct review is stale or does not match current Task/Attempt/Policy")
        recomputed = _evidence_digest(review_payload)
        if recomputed != review_payload.get("evidence_digest") or recomputed != digest_clean:
            raise ConflictError(
                f"evidence_digest mismatch: echoed {digest_clean!r} != bound {recomputed!r}"
            )

        # Submit & claim direct.accept Command.
        acceptance_id = DEFAULT_ID_FACTORY.new("direct_acceptance")
        cmd_payload = {
            "project_id": pid,
            "task_id": task.id,
            "task_version": task.version,
            "attempt_id": attempt.id,
            "attempt_no": attempt.attempt_no,
            "brief_digest": brief.brief_digest,
            "review_id": rid,
            "acceptance_id": acceptance_id,
            "evidence_digest": digest_clean,
            "actor": actor_clean,
            "approver_identity": resolved_approver,
            "reason": reason_clean,
            "request": request_fingerprint,
        }
        evidence_env = _canonical_json(
            {
                "project_id": pid,
                "task_id": task.id,
                "task_version": task.version,
                "attempt_id": attempt.id,
                "attempt_no": attempt.attempt_no,
                "digest": digest_clean,
            }
        )
        submission = commands.submit_command(
            conn,
            idempotency_key=key,
            kind=ACCEPT_COMMAND_KIND,
            payload_json=_canonical_json(cmd_payload),
            evidence_json=evidence_env,
            clock=clock,
        )
        cmd = submission.command
        if cmd.state != "pending":
            raise IllegalTransitionError(
                f"direct.accept command {cmd.id} is in state {cmd.state!r}",
                entity="command", current=cmd.state, event="direct.accept",
            )
        commands.claim_command(conn, cmd.id, clock=clock)

        # Append direct.approval_recorded BEFORE Task CAS so Domain gate verifies it.
        events.append_event(
            conn,
            APPROVAL_EVENT_KIND,
            project_id=pid,
            task_id=task.id,
            attempt_id=attempt.id,
            payload_json=_canonical_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "acceptance_id": acceptance_id,
                    "review_id": rid,
                    "project_id": pid,
                    "task_id": task.id,
                    "task_version": task.version,
                    "attempt_id": attempt.id,
                    "attempt_no": attempt.attempt_no,
                    "brief_digest": brief.brief_digest,
                    "evidence_digest": digest_clean,
                    "decision": "accept",
                    "actor": actor_clean,
                    "approver_identity": resolved_approver,
                    "reason": reason_clean,
                    "command_id": cmd.id,
                }
            ),
            clock=clock,
        )

        # CAS verifying -> done via Domain (Domain re-verifies all durable facts).
        updated = domain.apply_task_event(
            conn,
            task.id,
            domain.DIRECT_WORKSPACE_ACCEPT_EVENT,
            expected_version=expected_version,
            clock=clock,
        )

        accepted_ev = events.append_event(
            conn,
            ACCEPTED_EVENT_KIND,
            project_id=pid,
            task_id=task.id,
            attempt_id=attempt.id,
            payload_json=_canonical_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "acceptance_id": acceptance_id,
                    "review_id": rid,
                    "project_id": pid,
                    "task_id": task.id,
                    "previous_status": task.status,
                    "task_status": updated.status,
                    "previous_version": task.version,
                    "task_version": updated.version,
                    "attempt_id": attempt.id,
                    "attempt_no": attempt.attempt_no,
                    "brief_digest": brief.brief_digest,
                    "evidence_digest": digest_clean,
                    "delivery_mode": DELIVERY_MODE,
                    "actor": actor_clean,
                    "approver_identity": resolved_approver,
                    "reason": reason_clean,
                    "command_id": cmd.id,
                }
            ),
            clock=clock,
        )

        result_obj = {
            "acceptance_id": acceptance_id,
            "review_id": rid,
            "project_id": pid,
            "task_id": task.id,
            "previous_status": task.status,
            "task_status": updated.status,
            "previous_version": task.version,
            "task_version": updated.version,
            "attempt_id": attempt.id,
            "attempt_no": attempt.attempt_no,
            "evidence_digest": digest_clean,
            "actor": actor_clean,
            "approver_identity": resolved_approver,
            "reason": reason_clean,
            "delivery_mode": DELIVERY_MODE,
            "command_id": cmd.id,
            "occurred_at": accepted_ev.occurred_at,
        }
        commands.confirm_command(
            conn,
            cmd.id,
            result_json=_canonical_json(result_obj),
            clock=clock,
        )
        leader.require_project_lease(conn, lease, pid, clock=clock)

        return DirectAcceptance(
            acceptance_id=acceptance_id,
            review_id=rid,
            project_id=pid,
            task_id=task.id,
            previous_status=task.status,
            task_status=updated.status,
            previous_version=task.version,
            task_version=updated.version,
            attempt_id=attempt.id,
            attempt_no=attempt.attempt_no,
            evidence_digest=digest_clean,
            actor=actor_clean,
            approver_identity=resolved_approver,
            reason=reason_clean,
            delivery_mode=DELIVERY_MODE,
            command_id=cmd.id,
            replayed=False,
            current=True,
            occurred_at=accepted_ev.occurred_at,
        )


def direct_acceptance_is_current(conn: Any, acceptance_id: str) -> bool:
    """Return True iff the recorded direct acceptance still governs live Task state."""
    domain.require_head(conn)
    aid = require_entity_id(acceptance_id)
    row = conn.execute(
        "SELECT seq, payload_json FROM events WHERE kind = ?"
        " AND json_extract(payload_json, '$.acceptance_id') = ?"
        " ORDER BY seq DESC LIMIT 1",
        (ACCEPTED_EVENT_KIND, aid),
    ).fetchone()
    if row is None:
        return False
    accepted_seq = int(row[0])
    try:
        payload = json.loads(str(row[1]))
    except (TypeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    try:
        task = domain.get_task(conn, str(payload["task_id"]))
    except (NotFoundError, ValidationError, KeyError):
        return False
    if (
        task.project_id != payload.get("project_id")
        or task.status != "done"
        or task.version != payload.get("task_version")
    ):
        return False
    if conn.execute(
        "SELECT 1 FROM events WHERE kind = ? AND task_id = ? AND seq > ? LIMIT 1",
        (INVALIDATED_EVENT_KIND, task.id, accepted_seq),
    ).fetchone() is not None:
        return False
    if _occupying_or_unknown_attempts(conn, task.id):
        return False
    attempt = _latest_attempt(conn, task.id)
    if attempt is None or attempt.id != payload.get("attempt_id") or attempt.status != "finished":
        return False
    rev_row = conn.execute(
        "SELECT payload_json FROM events WHERE kind = ? AND task_id = ? AND attempt_id = ?"
        " AND json_extract(payload_json, '$.review_id') = ?"
        " ORDER BY seq DESC LIMIT 1",
        (REVIEW_EVENT_KIND, task.id, attempt.id, payload.get("review_id")),
    ).fetchone()
    if rev_row is None:
        return False
    try:
        rev_payload = json.loads(str(rev_row[0]))
        _, policy_digest = _parse_policy(task)
    except (TypeError, ValueError, ValidationError):
        return False
    if (
        rev_payload.get("policy_digest") != policy_digest
        or _evidence_digest(rev_payload) != payload.get("evidence_digest")
    ):
        return False
    return True


__all__ = [
    "ACCEPT_COMMAND_KIND",
    "ACCEPTED_EVENT_KIND",
    "APPROVAL_EVENT_KIND",
    "DELIVERY_MODE",
    "DIRECT_ACCEPTANCE_SCHEMA_VERSION",
    "HISTORICAL_REPORT_EVENT_KIND",
    "HISTORICAL_REVERIFICATION_EVENT_KIND",
    "INVALIDATED_EVENT_KIND",
    "REPORT_SOURCES",
    "REVIEW_COMMAND_KIND",
    "REVIEW_EVENT_KIND",
    "SCHEMA_VERSION",
    "DirectAcceptance",
    "DirectAcceptanceInspection",
    "DirectReview",
    "accept_direct_workspace",
    "direct_acceptance_is_current",
    "inspect_direct_acceptance",
    "record_direct_review",
]
