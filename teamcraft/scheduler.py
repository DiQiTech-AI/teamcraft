"""Pure SQLite Scheduler Core primitives."""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import timezone
from pathlib import PurePosixPath
import unicodedata

from . import (ceo_initialization, commands, dispatch_routing, domain, escalation, events, harness_usage, leader,
               providers, recovery, router, usage, wake)
from .clock import Clock, SystemClock
from .errors import ConflictError, NotFoundError, ValidationError
from .ids import require_entity_id
from .storage import TeamCraftConnection, transaction

ACTIVE_MEMBER_PHASES = frozenset({
    "reserved", "split_requested", "split_ambiguous", "pane_created",
    "start_requested", "start_ambiguous", "agent_started",
    "prompt_submitting", "prompt_ambiguous", "prompt_submitted",
    "prompt_skipped",
})


@dataclass(frozen=True)
class DeferredTask:
    task_id: str
    reason: str
    conflicts_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    project_id: str
    selected_task_ids: tuple[str, ...]
    deferred: tuple[DeferredTask, ...]


@dataclass(frozen=True)
class DispatchResult:
    lease: leader.Lease
    attempts: tuple[domain.Attempt, ...]
    deferred: tuple[DeferredTask, ...]


def project_scope(project_id: str) -> str:
    """Canonical long-lived lease scope for a project."""
    return leader.project_scope(project_id)


def acquire_or_renew(
    conn: TeamCraftConnection,
    project_id: str,
    holder_id: str,
    *,
    ttl_seconds: int = 30,
    clock: Clock | None = None,
) -> leader.Lease:
    """Acquire or renew the one Scheduler Leader lease for this project."""
    return leader.acquire_or_renew(
        conn, project_scope(project_id), holder_id,
        ttl_seconds=ttl_seconds, clock=clock,
    )


def release(
    conn: TeamCraftConnection,
    lease: leader.Lease,
    *,
    clock: Clock | None = None,
) -> bool:
    """Release a Scheduler lease while retaining its epoch history."""
    return leader.release(conn, lease.scope, lease.holder_id,
                          epoch=lease.epoch, clock=clock)


# Dispatch control plane: durable pause/resume, Leader-fence-neutral


def _now_iso(clock: Clock | None) -> str:
    clock = clock if clock is not None else SystemClock()
    return clock.now().astimezone(timezone.utc).isoformat()


def _canonical_json(value: dict | str) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"))


def scheduler_state(
    conn: TeamCraftConnection, project_id: str
) -> dict | None:
    """Current durable scheduler control state (``None`` = never touched)."""

    row = conn.execute(
        "SELECT paused, actor, reason, version, updated_at FROM scheduler_controls"
        " WHERE project_id = ?",
        (require_entity_id(project_id),),
    ).fetchone()
    if row is None:
        return None
    return {
        "project_id": project_id,
        "paused": bool(int(row[0])),
        "actor": str(row[1]),
        "reason": str(row[2]),
        "version": int(row[3]),
        "updated_at": str(row[4]),
    }


def scheduler_paused(conn: TeamCraftConnection, project_id: str) -> bool:
    state = scheduler_state(conn, project_id)
    return bool(state and state["paused"])


def _set_paused(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    paused: bool,
    actor: str,
    reason: str,
    idempotency_key: str,
    clock: Clock | None,
) -> tuple[dict, commands.Command, bool]:
    """One fenced-agnostic write unit: Command + control row + Event."""

    action = "pause" if paused else "resume"
    project_id = require_entity_id(project_id)
    now = _now_iso(clock)
    submission = commands.submit_command(
        conn,
        idempotency_key=idempotency_key,
        kind=f"scheduler.{action}",
        payload_json=_canonical_json({
            "action": action, "project_id": project_id,
            "actor": actor, "reason": reason,
        }),
        # Project-stamped evidence so the Command's own audit events (submitted/claimed/confirmed) are project-traceable even though no Task is bound.
        evidence_json=_canonical_json({"project_id": project_id}),
        clock=clock,
    )
    command = submission.command
    if submission.reused:
        return (scheduler_state(conn, project_id)
                or {"project_id": project_id, "paused": paused,
                    "actor": actor, "reason": reason, "version": 0,
                    "updated_at": now}), command, True
    commands.claim_command(conn, command.id, clock=clock)
    conn.execute(
        "INSERT INTO scheduler_controls (project_id, paused, actor, reason,"
        " version, updated_at) VALUES (?, ?, ?, ?, 1, ?)"
        " ON CONFLICT(project_id) DO UPDATE SET paused = excluded.paused,"
        " actor = excluded.actor, reason = excluded.reason,"
        " version = scheduler_controls.version + 1,"
        " updated_at = excluded.updated_at",
        (project_id, 1 if paused else 0, actor, reason, now),
    )
    events.append_event(
        conn, f"scheduler.{action}d", project_id=project_id,
        payload_json=_canonical_json({
            "project_id": project_id, "paused": paused,
            "actor": actor, "reason": reason, "command_id": command.id,
        }),
        clock=clock,
    )
    state = scheduler_state(conn, project_id)
    commands.confirm_command(
        conn, command.id,
        result_json=_canonical_json({"project_id": project_id,
                                    "paused": paused}),
        clock=clock,
    )
    # Reload so the returned DTO reflects the CONFIRMED row, not the pre-claim submit snapshot.
    command = commands.get_command(conn, command.id)
    return state, command, False


def pause_schedule(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    actor: str,
    reason: str,
    idempotency_key: str,
    clock: Clock | None = None,
) -> tuple[dict, commands.Command, bool]:
    """Durable project-level dispatch pause (returns state, command, replayed)."""

    if conn.in_transaction:
        return _set_paused(conn, project_id, paused=True, actor=actor,
                          reason=reason, idempotency_key=idempotency_key,
                          clock=clock)
    with transaction(conn):
        return _set_paused(conn, project_id, paused=True, actor=actor,
                          reason=reason, idempotency_key=idempotency_key,
                          clock=clock)


def resume_schedule(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    actor: str,
    reason: str,
    idempotency_key: str,
    clock: Clock | None = None,
) -> tuple[dict, commands.Command, bool]:
    """Durable project-level dispatch resume (returns state, command, replayed)."""

    if conn.in_transaction:
        return _set_paused(conn, project_id, paused=False, actor=actor,
                          reason=reason, idempotency_key=idempotency_key,
                          clock=clock)
    with transaction(conn):
        return _set_paused(conn, project_id, paused=False, actor=actor,
                          reason=reason, idempotency_key=idempotency_key,
                          clock=clock)


def _normalize_claim(claim: str) -> str:
    """Validate and canonicalize one project-relative Ownership claim."""
    if any(unicodedata.category(char) == "Cc" for char in claim):
        raise ValueError(f"invalid ownership claim {claim!r}: control characters are forbidden")
    raw = claim.strip()
    recursive = raw.endswith("/**")
    value = raw[:-3] if recursive else raw
    if not value or value in (".", "./"):
        raise ValueError(f"invalid ownership claim {claim!r}: path must not be empty or dot")
    if value.startswith("/") or "\\" in value:
        raise ValueError(f"invalid ownership claim {claim!r}: use a project-relative POSIX path")
    if any(char in value for char in "*?[]{}"):
        raise ValueError(f"invalid ownership claim {claim!r}: only a trailing /** wildcard is supported")
    raw_parts = value.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ValueError(f"invalid ownership claim {claim!r}: empty, dot, and traversal segments are forbidden")
    if any(not part.strip() or any(unicodedata.category(char) == "Cc" for char in part)
           for part in raw_parts):
        raise ValueError(f"invalid ownership claim {claim!r}: blank or control path segments are forbidden")
    parts = PurePosixPath(value).parts
    if not parts:
        raise ValueError(f"invalid ownership claim {claim!r}: path has no segments")
    return "/".join(parts) + ("/**" if recursive else "")


def _parts(claim: str) -> tuple[str, ...]:
    normalized = _normalize_claim(claim)
    value = normalized[:-3] if normalized.endswith("/**") else normalized
    return PurePosixPath(value).parts


def claims_overlap(left: str, right: str) -> bool:
    """Match the legacy Ownership rule: any ancestor/descendant path overlaps."""
    a, b = _parts(left), _parts(right)
    return a[:min(len(a), len(b))] == b[:min(len(a), len(b))]


def _claims(raw: str) -> tuple[str, ...]:
    try:
        values = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid ownership_json: {exc}") from exc
    if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
        raise ValueError("invalid ownership_json")
    return tuple(_normalize_claim(value) for value in values)


def _active_owners(conn: TeamCraftConnection, project_id: str) -> list[tuple[str, tuple[str, ...]]]:
    owners: list[tuple[str, tuple[str, ...]]] = []
    # Runtime members are the existing durable record of read-only status and in-flight lifecycle.
    rows = conn.execute(
        "SELECT m.name, m.ownership_json, m.read_only, m.phase FROM members m "
        "LEFT JOIN tasks t ON t.id=m.task_id "
        "WHERE t.project_id=? OR m.task_id IS NULL",
        (project_id,),
    ).fetchall()
    for row in rows:
        name, ownership_json, read_only, phase = str(row[0]), str(row[1]), bool(row[2]), str(row[3])
        if read_only or phase not in ACTIVE_MEMBER_PHASES:
            continue
        claims = _claims(ownership_json)
        if claims:
            owners.append((f"member:{name}", claims))

    # Attempts created by the domain API can exist without a runtime member.
    rows = conn.execute(
        "SELECT DISTINCT t.id, t.ownership_json FROM tasks t JOIN attempts a ON a.task_id=t.id "
        "WHERE t.project_id=? AND upper(a.status) IN ('CREATED','STARTING','ACTIVE','UNKNOWN')",
        (project_id,),
    ).fetchall()
    for row in rows:
        associated = conn.execute(
            "SELECT read_only, phase FROM members WHERE task_id=?",
            (str(row[0]),),
        ).fetchall()
        active_associated = [m for m in associated if str(m[1]) in ACTIVE_MEMBER_PHASES]
        if active_associated and all(bool(m[0]) for m in active_associated):
            continue
        claims = _claims(str(row[1]))
        if claims:
            owners.append((f"task:{row[0]}", claims))
    return owners


@dataclass(frozen=True)
class CloudTransport:
    harness: str
    adapter: str = "teamctl.launch_reserved"

    def __post_init__(self):
        if self.harness not in ("codex", "claude", "opencode", "agy") or self.adapter != "teamctl.launch_reserved":
            raise ValidationError("unknown cloud transport")


def _validate_transports(transports):
    if (not isinstance(transports, tuple)
            or not all(isinstance(t, CloudTransport) for t in transports)
            or len(set(transports)) != len(transports)):
        raise ValidationError("invalid or duplicate cloud transport")


@dataclass(frozen=True)
class CloudGate:
    allowed: bool
    decision: escalation.CloudDecision | None
    reason_code: str | None
    outcome: dispatch_routing.RouteOutcome | None
    approval_command_id: str | None


@dataclass(frozen=True)
class _ReservationFacts:
    gate: CloudGate
    selection: router.RouteSelection | None = None
    used: escalation.TokenUsage = escalation.TokenUsage()
    projected: escalation.TokenUsage | None = None
    route_reason: dict | None = None


def _plan_snapshot(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    concurrency_limit: int,
    catalog=(), transports=(), clock=None, only_task_id: str | None = None,
    denials: dict[str, _ReservationFacts] | None = None,
    route_local: bool = False, local_tags: tuple[str, ...] = (),
) -> Plan:
    """Build a plan from the caller's already-open consistent snapshot."""
    if not isinstance(concurrency_limit, int) or isinstance(concurrency_limit, bool) or concurrency_limit <= 0:
        raise ValueError("concurrency_limit must be a positive integer")
    _validate_transports(transports)
    queue = [t for t in domain.ready_queue(conn, project_id)
             if only_task_id is None or t.id == only_task_id]
    # Dispatch gate: while the project's durable control row says paused, NO task is selected.
    if scheduler_paused(conn, project_id):
        return Plan(project_id, (),
                    tuple(DeferredTask(task.id, "scheduler_paused")
                          for task in queue))
    owners = _active_owners(conn, project_id)
    occupying = int(conn.execute(
        "SELECT COUNT(*) FROM attempts a JOIN tasks t ON t.id=a.task_id "
        "WHERE t.project_id=? AND upper(a.status) IN ('CREATED','STARTING','ACTIVE','UNKNOWN')",
        (project_id,),
    ).fetchone()[0])
    slots = max(0, concurrency_limit - occupying)
    selected: list[domain.Task] = []
    deferred: list[DeferredTask] = []
    for task in queue:
        attempts_used = int(conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,)).fetchone()[0])
        if attempts_used >= task.max_attempts:
            deferred.append(DeferredTask(task.id, "max_attempts_reached"))
            continue
        # Bounded retry gate: a re-dispatch after a prior Attempt is a retry, and retries are only plannable from settled, durably approved facts.
        allowed, gate = _retry_reservation_allowed(conn, task, attempts_used)
        if not allowed:
            deferred.append(DeferredTask(task.id, gate.reason_code))
            continue
        # Cloud gate at the actual reservation boundary.
        facts = _reservation_facts(
            conn, project_id, task.id, catalog=catalog, transports=transports, clock=clock,
            route_local=route_local, local_tags=local_tags)
        if not facts.gate.allowed:
            if denials is not None and facts.gate.decision is not None:
                denials[task.id] = facts
            deferred.append(DeferredTask(task.id, facts.gate.reason_code))
            continue
        claims = _claims(task.ownership_json)
        conflicts = sorted({
            owner for owner, existing in owners
            if any(claims_overlap(left, right) for left in claims for right in existing)
        })
        # Also prevent two tasks chosen in this same plan from claiming overlap.
        conflicts.extend(
            f"task:{prior.id}" for prior in selected
            if any(claims_overlap(left, right)
                   for left in claims for right in _claims(prior.ownership_json))
        )
        if conflicts:
            deferred.append(DeferredTask(task.id, "ownership_conflict", tuple(sorted(set(conflicts)))))
        elif len(selected) >= slots:
            deferred.append(DeferredTask(task.id, "concurrency_quota"))
        else:
            selected.append(task)
    return Plan(project_id, tuple(t.id for t in selected), tuple(deferred))


def plan(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    concurrency_limit: int,
    catalog=(), transports=(), clock=None, only_task_id: str | None = None,
    route_local: bool = False, local_tags: tuple[str, ...] = (),
) -> Plan:
    """Read-only deterministic plan from one stable SQLite snapshot."""
    with transaction(conn, immediate=False):
        return _plan_snapshot(conn, project_id, concurrency_limit=concurrency_limit,
                              catalog=catalog, transports=transports, clock=clock,
                              only_task_id=only_task_id, route_local=route_local,
                              local_tags=local_tags)


def dispatch_ready(
    conn: TeamCraftConnection,
    project_id: str,
    lease: leader.Lease,
    *,
    concurrency_limit: int,
    clock: Clock | None = None,
    catalog=(), transports=(), only_task_id: str | None = None,
    route_local: bool = False, local_tags: tuple[str, ...] = (),
) -> DispatchResult:
    """Reserve eligible READY tasks atomically, rechecking fencing at write time."""
    if lease.scope != project_scope(project_id):
        raise leader.StaleLeaderError("lease scope does not match project", scope=lease.scope, epoch=lease.epoch)
    if not isinstance(concurrency_limit, int) or isinstance(concurrency_limit, bool) or concurrency_limit <= 0:
        raise ValueError("concurrency_limit must be a positive integer")
    attempts: list[domain.Attempt] = []
    deferred: list[DeferredTask] = []
    with nullcontext() if conn.in_transaction else transaction(conn):
        # Recompute under the IMMEDIATE lock.
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        ceo_initialization.require_initialized(conn, project_id)
        for task in domain.list_tasks(conn, project_id, status="running"):
            if only_task_id is not None and task.id != only_task_id:
                continue
            used = int(conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id = ?", (task.id,)).fetchone()[0])
            if used >= task.max_attempts and domain.occupying_attempt(conn, task.id) is None:
                recovery.escalate_attempt_limit(conn, task.id, lease=lease, clock=clock)
        inputs = dict(catalog=catalog, transports=transports, clock=clock,
                      route_local=route_local, local_tags=local_tags)
        denials = {}
        current = _plan_snapshot(conn, project_id, concurrency_limit=concurrency_limit,
                                 only_task_id=only_task_id, denials=denials, **inputs)
        deferred.extend(current.deferred)
        for item in current.deferred:
            if item.reason == "max_attempts_reached":
                task = domain.get_task(conn, item.task_id)
                leader.require_project_lease(conn, lease, project_id, clock=clock)
                if task.status == "ready":
                    recovery.escalate_attempt_limit(conn, task.id, lease=lease, clock=clock)
            elif item.task_id in denials:
                task = domain.get_task(conn, item.task_id)
                _audit_reservation(conn, task, denials[item.task_id], None, clock)
        for task_id in current.selected_task_ids:
            # The domain API joins this transaction.
            leader.require_project_lease(conn, lease, project_id, clock=clock)
            task = domain.get_task(conn, task_id)
            # Re-audit the bounded-retry facts at the write boundary, same as the fence.
            used_now = int(conn.execute(
                "SELECT COUNT(*) FROM attempts WHERE task_id = ?", (task_id,),
            ).fetchone()[0])
            allowed, gate = _retry_reservation_allowed(conn, task, used_now)
            if not allowed:
                deferred.append(DeferredTask(task_id, gate.reason_code))
                continue
            facts = _reservation_facts(conn, project_id, task_id, **inputs)
            if not facts.gate.allowed:
                deferred.append(DeferredTask(task_id, facts.gate.reason_code))
                if facts.gate.decision is not None:
                    _audit_reservation(conn, task, facts, None, clock)
                continue
            attempt = domain.create_attempt(
                conn, task_id, expected_version=task.version, clock=clock)
            if facts.gate.outcome is not None:
                dispatch_routing.commit(conn, attempt.id, facts.gate.outcome, clock=clock)
                if facts.gate.outcome.locality == "cloud":
                    _audit_reservation(conn, task, facts, attempt.id, clock)
                    _write_cloud_reserved(conn, task, attempt, facts.gate, clock)
            attempts.append(attempt)
        leader.require_project_lease(conn, lease, project_id, clock=clock)
    return DispatchResult(lease, tuple(attempts), tuple(deferred))


class Scheduler:
    """Explicit long-lived lease/tick interface for an embedding service."""

    def __init__(self, conn: TeamCraftConnection, project_id: str,
                 holder_id: str, *, concurrency_limit: int,
                 ttl_seconds: int = 30, clock: Clock | None = None,
                 catalog=(), transports=()) -> None:
        if not isinstance(concurrency_limit, int) or isinstance(concurrency_limit, bool) or concurrency_limit <= 0:
            raise ValueError("concurrency_limit must be a positive integer")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        _validate_transports(transports)
        self.catalog = tuple(catalog)
        self.transports = transports
        self.conn = conn
        self.project_id = project_id
        self.holder_id = holder_id
        self.concurrency_limit = concurrency_limit
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.lease: leader.Lease | None = None

    def acquire_or_renew(self) -> leader.Lease:
        self.lease = acquire_or_renew(
            self.conn, self.project_id, self.holder_id,
            ttl_seconds=self.ttl_seconds, clock=self.clock,
        )
        return self.lease

    def renew(self) -> leader.Lease:
        return self.acquire_or_renew()

    def release(self) -> bool:
        if self.lease is None:
            return False
        released = release(self.conn, self.lease, clock=self.clock)
        if released:
            self.lease = None
        return released

    def tick(self) -> DispatchResult:
        """Renew, persist new event Wakes, then make one reservation pass."""
        lease = self.acquire_or_renew()
        # Event intake is a local SQLite operation and remains useful while CEO execution is gated or busy.
        commands.sweep_stale_commands(self.conn, clock=self.clock)
        wake.ingest_events(self.conn, self.project_id, lease, clock=self.clock)
        harness_usage.drain_terminal_usage(
            self.conn, self.project_id, sessions_root=harness_usage.default_sessions_root(),
            clock=self.clock,
        )
        return dispatch_ready(
            self.conn, self.project_id, lease,
            concurrency_limit=self.concurrency_limit, clock=self.clock,
            catalog=self.catalog, transports=self.transports,
        )


# Bounded retry gate (durable facts -> escalation decisions)


def _latest_failure_fact(
    conn: TeamCraftConnection, task_id: str,
) -> escalation.FailureFact | None:
    """Settled facts of the most recent Attempt for one Task (read-only)."""
    row = conn.execute(
        "SELECT id, status FROM attempts WHERE task_id = ?"
        " ORDER BY attempt_no DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        return None
    outcome_row = conn.execute(
        "SELECT outcome FROM worker_reports WHERE attempt_id = ?"
        " AND report_kind = 'final' ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (str(row[0]),),
    ).fetchone()
    outcome = (None if outcome_row is None or outcome_row[0] is None
              else str(outcome_row[0]))
    return escalation.FailureFact(attempt_status=str(row[1]), outcome=outcome)


def _durable_retry_approval_present(conn: TeamCraftConnection,
                                   task_id: str) -> bool:
    """Whether a CONFIRMED ``recovery.retry_approved`` Command binds this Task."""
    rows = conn.execute(
        "SELECT payload_json, result_json FROM commands"
        " WHERE kind = 'recovery.retry_approved' AND state = 'confirmed'"
        " ORDER BY requested_at, id",
    ).fetchall()
    for payload_json, result_json in rows:
        try:
            payload = json.loads(str(payload_json))
            result = json.loads(str(result_json or "{}"))
        except (TypeError, json.JSONDecodeError):
            continue
        if (isinstance(payload, dict) and payload.get("task_id") == task_id
                and isinstance(result, dict)
                and result.get("approved") is True):
            return True
    return False


def _retry_decision(conn: TeamCraftConnection, task: domain.Task,
                    attempts_used: int) -> escalation.AttemptDecision:
    budget = escalation.AttemptBudget(
        max_attempts=task.max_attempts,
        # A corrupted used>max row must not crash planning; clamp so the decision is the conservative "exhausted" shape instead.
        attempts_used=min(attempts_used, task.max_attempts),
    )
    latest = _latest_failure_fact(conn, task.id)
    approved = _durable_retry_approval_present(conn, task.id)
    return escalation.decide_attempt(budget, latest, retry_approved=approved)


def retry_gate(conn: TeamCraftConnection,
               task_id: str) -> escalation.AttemptDecision:
    """Auditable bounded-retry decision for one Task from durable facts."""
    task = domain.get_task(conn, task_id)
    used = int(conn.execute(
        "SELECT COUNT(*) FROM attempts WHERE task_id = ?", (task.id,),
    ).fetchone()[0])
    return _retry_decision(conn, task, used)


def _retry_reservation_allowed(
    conn: TeamCraftConnection, task: domain.Task, attempts_used: int,
) -> tuple[bool, escalation.AttemptDecision]:
    """Gate one READY->RUNNING reservation on the M5-03 bounded-retry rules."""
    decision = _retry_decision(conn, task, attempts_used)
    if decision.new_attempt_permitted:
        return True, decision
    if decision.action == "none" and decision.classification is None:
        # Initial dispatch: no Attempt on record; quotas/ownership decide.
        return True, decision
    # Ambiguity and exhaustion are never dispatchable here, approval or not.
    if decision.reason_code in {"attempt_in_flight", "unknown_never_auto_retry",
                                "attempt_budget_exhausted"}:
        return False, decision
    # A durable confirmed ``recovery.retry_approved`` Command is itself the M2-05 disposition.
    approved = _durable_retry_approval_present(conn, task.id)
    if (approved and decision.classification
            in {"retryable_failure", "unreported", "completed"}):
        return True, decision
    return False, decision


# Cloud escalation authorization (approval + conservative budget)

# Scheduler-owned durable approval Command kind for one cloud route.
CLOUD_APPROVAL_COMMAND_KIND = "cloud.escalation_approved"
CLOUD_APPROVAL_EVENT = "escalation.cloud_approved"
CLOUD_DECISION_EVENT = "escalation.cloud_decision"


def _sha256(value: dict | str) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


CLOUD_REVIEW_COMMAND_KIND = "cloud.review_requested"
CLOUD_REVIEW_EVENT = "escalation.cloud_needs_human"


def _cloud_actor(conn, project_id, session_id, version):
    if type(version) is not int or version < 0:
        raise ValidationError("invalid task version")
    record = ceo_initialization.require_initialized(conn, project_id)
    if not session_id or record.teamcraft_session_id != session_id:
        raise ValidationError("cloud decision requires current initialized CEO")
    return f"ceo:{session_id}"


@dataclass(frozen=True)
class ReservedCloudLaunch:
    selection: router.RouteSelection
    reasoning_effort: str | None
    approval_command_id: str
    binding_digest: str
    approval_schema_version: int


CLOUD_REASONING_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")
_CLOUD_REASONING_EFFORT_SET: frozenset[str] = frozenset(CLOUD_REASONING_EFFORTS)
_CLAUDE_CLOUD_EFFORT_SET: frozenset[str] = frozenset({"low", "medium", "high"})

_CODEX_CLOUD_EFFORT_MODELS: frozenset[str] = frozenset({
    "gpt-6.3-astra",
    "gpt-6-astra",
    "gpt-6.2-astra",
    "gpt-6.2-sol",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6.1-terra",
    "gpt-6.1-sol",
    "gpt-5.4",
    "gpt-5.4-codex",
    "gpt-5.3-codex",
    "gpt-5.2-codex",
    "gpt-5.2",
    "gpt-5.1-codex",
    "gpt-5.1",
    "gpt-5",
    "o3",
    "o4-mini",
})

_AGY_CLOUD_EFFORT_MODELS: frozenset[str] = frozenset({
    "gemini-4-neon-low",
    "gemini-4-neon-medium",
    "gemini-4-neon-high",
    "gemini-4-neon-xhigh",
    "gemini-helium-low",
    "gemini-helium-medium",
    "gemini-helium-high",
    "gemini-helium-xhigh",
    "gemini-4-carbon-low",
    "gemini-4-carbon-medium",
    "gemini-4-carbon-high",
    "gemini-4-hydrogen-low",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-xhigh",
    "gemini-3-pro-low",
    "gemini-3-pro-medium",
    "gemini-3-pro-high",
})

_CLAUDE_CLOUD_EFFORT_MODELS: frozenset[str] = frozenset({
    "claude-fable-5.2",
    "claude-mythos-5.2",
    "claude-mythos-5.1",
    "claude-mythos-5",
    "claude-haiku-5.5",
    "claude-haiku-5-5",
    "claude-sonnet-5.5",
    "claude-sonnet-5-5",
    "claude-sonnet-5",
    "claude-opus-5.5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-haiku-4.5",
    "claude-haiku-4-5",
    "claude-opus-4-6",
    "claude-opus-4-5",
    "claude-sonnet-4-6",
    "claude-sonnet-4-5",
})


def validate_cloud_reasoning_effort(
    selection: router.RouteSelection,
    reasoning_effort: str | None,
) -> str | None:
    """Validate an explicit cloud reasoning_effort against the supported matrix."""
    if not isinstance(selection, router.RouteSelection):
        raise ValidationError("selection must be a RouteSelection")
    if reasoning_effort is None:
        return None
    if (type(reasoning_effort) is not str
            or reasoning_effort not in _CLOUD_REASONING_EFFORT_SET):
        raise ValidationError(
            f"cloud_effort_invalid: reasoning_effort must be one of "
            f"{', '.join(CLOUD_REASONING_EFFORTS)}"
        )
    pair = (selection.harness, selection.provider)
    model = selection.model
    if pair == ("codex", "openai"):
        if model not in _CODEX_CLOUD_EFFORT_MODELS:
            raise ValidationError(
                f"cloud_effort_unsupported: codex model {model!r} does not "
                "support explicit reasoning_effort"
            )
        return reasoning_effort
    if pair == ("agy", "google"):
        from .agy_usage import is_agy_model
        if (not is_agy_model(model)
                or model not in _AGY_CLOUD_EFFORT_MODELS
                or not model.endswith("-" + reasoning_effort)):
            raise ValidationError(
                f"cloud_effort_unsupported: agy model {model!r} does not "
                f"match reasoning_effort {reasoning_effort!r}"
            )
        return reasoning_effort
    if pair == ("claude", "anthropic"):
        if reasoning_effort not in _CLAUDE_CLOUD_EFFORT_SET:
            raise ValidationError(
                f"cloud_effort_unsupported: claude does not support "
                f"reasoning_effort {reasoning_effort!r}"
            )
        if model not in _CLAUDE_CLOUD_EFFORT_MODELS:
            raise ValidationError(
                f"cloud_effort_unsupported: claude model {model!r} does not "
                "support explicit reasoning_effort"
            )
        return reasoning_effort
    raise ValidationError(
        f"cloud_effort_unsupported: {selection.harness}/{selection.provider} "
        "does not support explicit reasoning_effort"
    )


def _cloud_replay(conn, key, kind, request):
    """Compare caller inputs before inspecting mutable task/attempt facts."""
    if not isinstance(key, str) or not key.strip():
        raise ValidationError("invalid idempotency key")
    row = conn.execute("SELECT id FROM commands WHERE idempotency_key=?",
                       (key.strip(),)).fetchone()
    if not row:
        return None
    command = commands.get_command(conn, row[0])
    if command.state != "confirmed" or command.kind not in (
            CLOUD_APPROVAL_COMMAND_KIND, CLOUD_REVIEW_COMMAND_KIND):
        raise ConflictError("cloud decision key already bound")
    payload = json.loads(command.payload_json)
    if (kind == CLOUD_APPROVAL_COMMAND_KIND and command.kind == CLOUD_REVIEW_COMMAND_KIND
            and payload.get("reason_code") == "human_review_required"
            and payload.get("from_version") == request["task_version"]
            and all(payload.get(k) == request[k] for k in (
                "project_id", "task_id", "actor", "reason", "ceo_session_id"))):
        # CLI retries the same automatic review through the review replay gate.
        raise ValidationError("human_review_required")
    if (command.kind != kind
            or type(payload.get("schema_version")) is not int
            or payload.get("schema_version") != request.get("schema_version")
            or ("reasoning_effort" in payload) != ("reasoning_effort" in request)
            or any(payload.get(k) != v for k, v in request.items())):
        raise ConflictError("cloud decision key already bound")
    return command


def escalate_cloud_to_human(
    conn: TeamCraftConnection, project_id: str, task_id: str, *,
    expected_version: int, ceo_session_id: str, reason: str,
    idempotency_key: str, lease: leader.Lease, reason_code: str = "ceo_uncertain",
    clock: Clock | None = None,
) -> tuple[commands.Command, bool]:
    """Record one review request without disposing any unresolved Attempt."""
    def _review():
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        actor = _cloud_actor(conn, project_id, ceo_session_id, expected_version)
        if reason_code not in ("ceo_uncertain", "human_review_required"):
            raise ValidationError("invalid cloud review reason code")
        _config_audit_text(reason, "reason", limit=512)
        task = domain.get_task(conn, task_id)
        if task.project_id != project_id:
            raise ValidationError("review task does not belong to this project")
        request = dict(schema_version=1, project_id=project_id, task_id=task.id,
                       from_version=expected_version, ceo_session_id=ceo_session_id,
                       actor=actor, reason=reason, reason_code=reason_code)
        previous = _cloud_replay(conn, idempotency_key, CLOUD_REVIEW_COMMAND_KIND, request)
        if previous:
            return previous, True
        if task.version != expected_version or task.status not in (
                "ready", "running", "verifying", "needs_human"):
            raise ConflictError("task unavailable for cloud review")
        occupying = domain.occupying_attempt(conn, task.id)
        if occupying and occupying.status != "unknown":
            raise ConflictError("cloud review requires runtime disposition first")
        command = commands.submit_command(
            conn, kind=CLOUD_REVIEW_COMMAND_KIND, idempotency_key=idempotency_key,
            payload_json=_canonical_json(request),
            evidence_json=_canonical_json(dict(project_id=project_id, task_id=task.id,
                                               task_version=expected_version)),
            clock=clock).command
        commands.claim_command(conn, command.id, clock=clock)
        if task.status != "needs_human":
            task = domain.apply_task_event(conn, task.id, "cloud_review_requested",
                                           expected_version=expected_version, clock=clock)
        result = dict(task_version=task.version, status=task.status)
        events.append_event(
            conn, CLOUD_REVIEW_EVENT, project_id=project_id, task_id=task.id,
            payload_json=_canonical_json({**request, **result, "command_id": command.id,
                                          "dedupe_key": "cloud-review:" + task.id}),
            clock=clock)
        commands.confirm_command(conn, command.id, result_json=_canonical_json(result), clock=clock)
        return commands.get_command(conn, command.id), False

    if conn.in_transaction:
        return _review()
    with transaction(conn):
        return _review()


def _cloud_identifiers(values, field):
    if not isinstance(values, tuple):
        raise ValidationError(f"{field} must be a tuple")
    return sorted({dispatch_routing._safe_identifier(v, field) for v in values})


def _validate_cloud_target(conn, task, approval, limits, projected, catalog, binding, clock):
    if task.version != binding["task_version"]:
        raise ConflictError("cloud approval task version changed")
    if task.risk not in ("normal", "high"):
        raise ValidationError("human_review_required")
    if not any(t.id == task.id for t in domain.ready_queue(conn, task.project_id)):
        raise ConflictError("cloud approval requires a dispatchable READY task")
    count = conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,)).fetchone()[0]
    allowed, decision = _retry_reservation_allowed(conn, task, count)
    if not allowed:
        raise ConflictError(decision.reason_code)
    config = get_cloud_budget(conn, task.project_id)
    if not config or not config.enabled or limits != config.limits:
        raise ValidationError("approval_limits_mismatch")
    capped = [d for d in escalation.BUDGET_DIMENSIONS if limits.cap(d) is not None]
    if not capped or any(projected.amount(d) is None for d in capped):
        raise ValidationError("configured cap and capped projections required")
    target = approval.selection
    matches = [entry for entry in catalog if (entry.harness, entry.provider, entry.model)
               == (target.harness, target.provider, target.model)]
    if len(matches) != 1 or matches[0].locality != "cloud":
        raise ValidationError("cloud_catalog_mismatch")
    try:
        outcome = dispatch_routing.decide(
            conn, task.project_id, catalog=catalog, risk=task.risk,
            tags=binding["tags"], required_capabilities=binding["required_capabilities"],
            override=router.ManualOverride(target, approval.actor, approval.reason),
            now=(clock or SystemClock()).now())
    except dispatch_routing.RouteUnavailable as exc:
        raise ValidationError("cloud_route_unavailable") from exc
    if (outcome.decision.selection != target or outcome.locality != "cloud"
            or not outcome.decision.override_audit or not outcome.decision.override_audit.applied):
        raise ValidationError("approval_target_mismatch")
    return count + 1


def approve_cloud_escalation(
    conn: TeamCraftConnection,
    project_id: str,
    task_id: str,
    *,
    selection: router.RouteSelection,
    limits: escalation.BudgetLimits,
    actor: str,
    reason: str,
    idempotency_key: str,
    lease: leader.Lease,
    clock: Clock | None = None,
    ceo_session_id: str | None = None,
    expected_version: int | None = None,
    projected: escalation.TokenUsage | None = None,
    catalog: tuple[dispatch_routing.CatalogEntry, ...] = (),
    tags: tuple[str, ...] = (),
    required_capabilities: tuple[str, ...] = (),
    reasoning_effort: str | None = None,
) -> tuple[commands.Command, bool]:
    """Durable, human, route-bound cloud-escalation approval."""
    if not isinstance(selection, router.RouteSelection):
        raise ValidationError("selection must be a RouteSelection")
    approval = escalation.CloudApproval(selection=selection, actor=actor,
                                       reason=reason)
    project_id = require_entity_id(project_id)

    def _grant() -> tuple[commands.Command, bool]:
        domain.get_project(conn, project_id)  # Uniform NotFound first
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        task = domain.get_task(conn, task_id)
        if task.project_id != project_id:
            raise ValidationError("approved task does not belong to this project")
        if not isinstance(limits, escalation.BudgetLimits):
            raise ValidationError("limits must be a BudgetLimits")
        binding = {
            "project_id": project_id, "task_id": task.id,
            "selection": asdict(selection), "limits": limits.payload(),
        }
        if ceo_session_id is None:
            if (expected_version is not None or projected is not None
                    or catalog or tags or required_capabilities
                    or reasoning_effort is not None):
                raise ValidationError("missing CEO session")
            digest = _sha256({"contract": "cloud-escalation-approval-v1", **binding})
        else:
            if actor != _cloud_actor(conn, project_id, ceo_session_id, expected_version):
                raise ValidationError("cloud actor mismatch")
            if not isinstance(projected, escalation.TokenUsage):
                raise ValidationError("missing cloud projection")
            if not isinstance(catalog, tuple) or not all(
                    isinstance(e, dispatch_routing.CatalogEntry) for e in catalog):
                raise ValidationError("invalid cloud catalog")
            validated_effort = validate_cloud_reasoning_effort(selection, reasoning_effort)
            schema_version = 3 if validated_effort is not None else 2
            binding.update(schema_version=schema_version, task_version=expected_version,
                           ceo_session_id=ceo_session_id, actor=actor, reason=reason,
                           catalog_digest=dispatch_routing.catalog_digest(catalog),
                           tags=_cloud_identifiers(tags, "tag"),
                           required_capabilities=_cloud_identifiers(required_capabilities, "capability"),
                           projected=projected.payload())
            if validated_effort is not None:
                binding["reasoning_effort"] = validated_effort
            previous = _cloud_replay(conn, idempotency_key, CLOUD_APPROVAL_COMMAND_KIND, binding)
            if previous:
                return previous, True
            binding["next_attempt_no"] = _validate_cloud_target(
                conn, task, approval, limits, projected, catalog, binding, clock)
            contract = (
                "cloud-escalation-approval-v3" if schema_version == 3
                else "cloud-escalation-approval-v2"
            )
            digest = _sha256({"contract": contract, **binding})
        submission = commands.submit_command(
            conn, idempotency_key=idempotency_key,
            kind=CLOUD_APPROVAL_COMMAND_KIND,
            payload_json=_canonical_json({
                **binding, "actor": approval.actor, "reason": approval.reason,
                "binding_digest": digest,
            }),
            evidence_json=_canonical_json({
                "project_id": project_id, "task_id": task.id,
                "task_version": task.version, "digest": digest,
            }),
            clock=clock,
        )
        command = submission.command
        if submission.reused and command.state == "confirmed":
            return commands.get_command(conn, command.id), True
        if command.state == "pending":
            commands.claim_command(conn, command.id, clock=clock)
        elif command.state != "running":
            raise ValidationError(
                "cloud approval Command is"
                f" {command.state}; reconcile before re-approving")
        events.append_event(
            conn, CLOUD_APPROVAL_EVENT, project_id=project_id, task_id=task.id,
            payload_json=_canonical_json({
                "command_id": command.id, **binding,
                "actor": approval.actor, "reason": approval.reason,
                "binding_digest": digest,
            }),
            clock=clock,
        )
        commands.confirm_command(
            conn, command.id,
            result_json=_canonical_json({"approved": True, "task_id": task.id,
                                        "binding_digest": digest}),
            clock=clock,
        )
        return commands.get_command(conn, command.id), False

    if conn.in_transaction:
        return _grant()
    with transaction(conn):
        return _grant()


@dataclass(frozen=True)
class _CloudGrant:
    approval: escalation.CloudApproval
    limits: dict
    requested_at: str
    binding: dict
    projected: escalation.TokenUsage | None
    command_id: str
    binding_digest: str


def _latest_cloud_grant(conn, project_id, task_id) -> _CloudGrant | None:
    """Event sequence orders replacements. An orphan grant cannot enable fallback."""
    row = conn.execute(
        "SELECT payload_json,attempt_id FROM events WHERE project_id=? AND task_id=? AND kind=?"
        " ORDER BY seq DESC LIMIT 1", (project_id, task_id, CLOUD_APPROVAL_EVENT),
    ).fetchone()
    orphan = conn.execute("""
        SELECT 1 FROM commands c WHERE kind=? AND state='confirmed'
        AND (CASE WHEN json_valid(c.payload_json) THEN json_extract(c.payload_json,'$.task_id') END=?
          OR CASE WHEN json_valid(c.evidence_json) THEN json_extract(c.evidence_json,'$.task_id') END=?)
        AND NOT EXISTS (SELECT 1 FROM events e WHERE e.project_id=? AND e.task_id=? AND e.kind=?
          AND CASE WHEN json_valid(e.payload_json) THEN json_extract(e.payload_json,'$.command_id') END=c.id)
        LIMIT 1""", (CLOUD_APPROVAL_COMMAND_KIND, task_id, task_id, project_id, task_id,
                     CLOUD_APPROVAL_EVENT)).fetchone()
    if orphan:
        raise ConflictError("missing cloud approval event")
    if not row:
        return None
    grant = _parse_cloud_grant(conn, project_id, task_id, row)
    if conn.execute(
            "SELECT COUNT(*) FROM events WHERE project_id=? AND task_id=? AND kind=? "
            "AND CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.command_id') END=?",
            (project_id, task_id, CLOUD_APPROVAL_EVENT, grant.command_id)).fetchone()[0] != 1:
        raise ConflictError("duplicate cloud approval")
    return grant


def _cloud_grant_by_id(conn, project_id, task_id, command_id):
    rows = conn.execute("""
        SELECT payload_json,attempt_id FROM events WHERE project_id=? AND task_id=? AND kind=?
        AND CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.command_id') END=?
        """, (project_id, task_id, CLOUD_APPROVAL_EVENT, command_id)).fetchall()
    if len(rows) != 1:
        raise ConflictError("missing or duplicate approval event")
    return _parse_cloud_grant(conn, project_id, task_id, rows[0])


def _parse_cloud_grant(conn, project_id, task_id, row):
    try:
        if row[1] is not None:
            raise ConflictError("invalid cloud approval scope")
        payload = json.loads(row[0])
        command_id = payload.pop("command_id")
        if not isinstance(command_id, str):
            raise ConflictError("invalid cloud command id")
        command = commands.get_command(conn, command_id)
        result = json.loads(command.result_json or "{}")
        if (command.kind != CLOUD_APPROVAL_COMMAND_KIND or command.state != "confirmed"
                or payload["project_id"] != project_id or payload["task_id"] != task_id
                or command.payload_json != _canonical_json(payload)
                or result["approved"] is not True or result["task_id"] != task_id
                or result["binding_digest"] != payload["binding_digest"]):
            raise ConflictError("inconsistent cloud approval evidence")
        digest = payload.pop("binding_digest")
        approval = escalation.CloudApproval(
            selection=router.RouteSelection(**payload["selection"]),
            actor=payload["actor"], reason=payload["reason"])
        projected = None
        if "schema_version" not in payload:
            if "reasoning_effort" in payload:
                raise ConflictError("invalid cloud grant facts")
            expected = _sha256({"contract": "cloud-escalation-approval-v1",
                                **{k: payload[k] for k in (
                                    "project_id", "task_id", "selection", "limits")}})
        else:
            schema_version = payload["schema_version"]
            if type(schema_version) is not int or schema_version not in (2, 3):
                raise ConflictError("unsupported grant schema")
            if schema_version == 2 and "reasoning_effort" in payload:
                raise ConflictError("invalid cloud grant facts")
            if schema_version == 3:
                if "reasoning_effort" not in payload or payload["reasoning_effort"] is None:
                    raise ConflictError("invalid cloud grant facts")
                validate_cloud_reasoning_effort(approval.selection, payload["reasoning_effort"])
            evidence = json.loads(command.evidence_json)
            if (type(payload["task_version"]) is not int or payload["task_version"] < 0
                    or type(payload["next_attempt_no"]) is not int or payload["next_attempt_no"] < 1
                    or evidence != dict(project_id=project_id, task_id=task_id,
                                        task_version=payload["task_version"], digest=digest)
                    or not re.fullmatch("[a-f0-9]{64}", payload["catalog_digest"])
                    or escalation.BudgetLimits(**payload["limits"]).payload() != payload["limits"]
                    or any(_cloud_identifiers(tuple(payload[k]), k) != payload[k]
                           for k in ("tags", "required_capabilities"))):
                raise ConflictError("invalid cloud grant facts")
            raw = payload["projected"]
            projected = escalation.TokenUsage(**{k: raw[k] for k in (
                "input_tokens", "output_tokens", "total_tokens", "cost_microunits")})
            if (raw != projected.payload() or raw["known"] is not projected.is_known
                    or payload["actor"] != "ceo:" + payload["ceo_session_id"]):
                raise ConflictError("invalid CEO approval binding")
            contract = (
                "cloud-escalation-approval-v3" if schema_version == 3
                else "cloud-escalation-approval-v2"
            )
            expected = _sha256({"contract": contract, **payload})
        if digest != expected:
            raise ConflictError("cloud approval digest mismatch")
        return _CloudGrant(approval, payload["limits"], command.requested_at, payload, projected,
                           command.id, digest)
    except (KeyError, AttributeError, TypeError, ValueError, NotFoundError, ValidationError) as exc:
        raise ConflictError("invalid cloud approval evidence") from exc


def _durable_cloud_approval(conn, project_id, task_id):
    grant = _latest_cloud_grant(conn, project_id, task_id)
    if grant is None:
        return None, None, None
    return grant.approval, grant.limits, grant.requested_at


def _audit_cloud(conn, project_id, task_id, decision, selection, used, projected,
                 effect, command_id, attempt_id, route_reason, clock):
    payload = dict(decision.payload(), task_id=task_id,
                   selection=asdict(selection) if selection else None,
                   decision_digest=decision.decision_digest, effect=effect,
                   approval_command_id=command_id, attempt_id=attempt_id,
                   route_reason=route_reason, used=used.payload(),
                   projected=projected.payload() if projected else None)
    payload["audit_digest"] = _sha256(payload)
    row = conn.execute("""
        SELECT json_extract(payload_json,'$.audit_digest') FROM events
        WHERE project_id=? AND task_id=? AND kind=?
          AND CASE WHEN json_valid(payload_json) THEN
            (json_extract(payload_json,'$.effect')='evidence_only_no_dispatch') END=?
        ORDER BY seq DESC LIMIT 1""",
        (project_id, task_id, CLOUD_DECISION_EVENT, effect == "evidence_only_no_dispatch")
    ).fetchone()
    if row and row[0] == payload["audit_digest"]:
        return
    events.append_event(conn, CLOUD_DECISION_EVENT, project_id=project_id, task_id=task_id,
                        attempt_id=attempt_id, payload_json=_canonical_json(payload), clock=clock)


def _audit_reservation(conn, task, facts, attempt_id, clock):
    _audit_cloud(conn, task.project_id, task.id, facts.gate.decision, facts.selection,
                 facts.used, facts.projected, "reserved" if attempt_id else "reservation_denied",
                 facts.gate.approval_command_id, attempt_id, facts.route_reason, clock)


def evaluate_cloud_escalation(
    conn: TeamCraftConnection,
    project_id: str,
    task_id: str,
    *,
    selection: router.RouteSelection,
    locality: str,
    limits: escalation.BudgetLimits,
    used: escalation.TokenUsage,
    projected: escalation.TokenUsage | None = None,
    policy: escalation.EscalationPolicy | None = None,
    clock: Clock | None = None,
) -> escalation.CloudDecision:
    """Audit a scenario only. Caller-provided quantities never authorize dispatch."""
    with nullcontext() if conn.in_transaction else transaction(conn):
        decision = _evaluate_cloud_facts(
            conn, project_id, task_id, selection=selection, locality=locality,
            limits=limits, used=used, projected=projected, policy=policy)
        grant = _latest_cloud_grant(conn, project_id, task_id)
        _audit_cloud(conn, project_id, task_id, decision, selection, used, projected,
                     "evidence_only_no_dispatch", grant.command_id if grant else None,
                     None, None, clock)
        return decision


def _evaluate_cloud_facts(conn, project_id, task_id, *, selection, locality, limits,
                          used, projected, policy) -> escalation.CloudDecision:
    policy = policy if policy is not None else escalation.EscalationPolicy()
    if not isinstance(selection, router.RouteSelection):
        raise ValidationError("selection must be a RouteSelection")
    task_id = require_entity_id(task_id)

    with nullcontext() if conn.in_transaction else transaction(conn, immediate=False):
        task = domain.get_task(conn, task_id)
        if task.project_id != project_id:
            raise ValidationError("task does not belong to this project")
        latest = _latest_failure_fact(conn, task.id)
        approval, stored_limits, _ = _durable_cloud_approval(conn, project_id, task_id)

    request = escalation.CloudEscalationRequest(
        selection=selection, locality=locality, limits=limits, used=used,
        projected=projected, approval=approval, latest=latest,
    )
    decision = escalation.authorize_cloud_escalation(request, policy=policy)
    if (decision.action == "authorized" and approval is not None
            and stored_limits != limits.payload()):
        decision = escalation.CloudDecision(
            action="denied", reason_code="approval_limits_mismatch",
            budget=decision.budget, approval_applied=True,
            usage_known=decision.usage_known,
        )

    return decision


# Durable project cloud budget + reservation-boundary enforcement

# Durable source of truth for the project cloud budget: the newest ``scheduler.cloud_budget_config`` Event is authoritative.
CLOUD_BUDGET_CONFIG_EVENT = "scheduler.cloud_budget_config"
_CLOUD_CONFIG_ACTOR_MAX_BYTES = 64
_CLOUD_CONFIG_REASON_MAX_BYTES = 512

# The exact cloud-route text sanitizer from the router/escalation convention, applied to budget-config audit text before persistence.
_CONFIG_SECRET_TEXT = re.compile(
    r"\bBearer\s+\S+|\bsk-[A-Za-z0-9_-]{8,}|"
    r"\b(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+",
    re.I,
)


def _config_audit_text(value: str, field: str, *, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} must not be blank")
    text = value.strip()
    if len(text.encode("utf-8")) > limit:
        raise ValidationError(f"{field} exceeds {limit} bytes")
    if _CONFIG_SECRET_TEXT.search(text):
        raise ValidationError(f"{field} contains credential-shaped text")
    return text


@dataclass(frozen=True)
class CloudBudgetConfig:
    """Persisted per-project cloud caps and approval posture."""

    limits: escalation.BudgetLimits
    require_approval: bool = True
    enabled: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.limits, escalation.BudgetLimits):
            raise ValidationError("cloud budget limits must be a BudgetLimits")
        if not isinstance(self.require_approval, bool):
            raise ValidationError("require_approval must be boolean")
        if not isinstance(self.enabled, bool):
            raise ValidationError("enabled must be boolean")

    def payload(self) -> dict:
        return {
            "schema_version": 1,
            "limits": self.limits.payload(),
            "require_approval": self.require_approval,
            "enabled": self.enabled,
        }


def configure_cloud_budget(
    conn: TeamCraftConnection,
    project_id: str,
    lease: leader.Lease,
    *,
    limits: escalation.BudgetLimits,
    actor: str,
    reason: str,
    require_approval: bool = True,
    enabled: bool = True,
    clock: Clock | None = None,
) -> CloudBudgetConfig:
    """Durably set the project cloud budget; the newest record is authoritative."""
    domain.require_head(conn)
    project_id = require_entity_id(project_id)
    if lease.scope != leader.project_scope(project_id):
        raise leader.StaleLeaderError("lease scope does not match project",
                                     scope=lease.scope, epoch=lease.epoch)
    audit_actor = _config_audit_text(actor, "actor",
                                    limit=_CLOUD_CONFIG_ACTOR_MAX_BYTES)
    audit_reason = _config_audit_text(reason, "reason",
                                     limit=_CLOUD_CONFIG_REASON_MAX_BYTES)
    proposed = CloudBudgetConfig(limits=limits,
                                require_approval=require_approval,
                                enabled=enabled)
    body = _canonical_json({**proposed.payload(),
                            "actor": audit_actor, "reason": audit_reason})
    if conn.in_transaction:
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        events.append_event(conn, CLOUD_BUDGET_CONFIG_EVENT,
                            project_id=project_id, payload_json=body,
                            clock=clock)
        return proposed
    with transaction(conn):
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        events.append_event(conn, CLOUD_BUDGET_CONFIG_EVENT,
                            project_id=project_id, payload_json=body,
                            clock=clock)
        return proposed


def get_cloud_budget(
    conn: TeamCraftConnection, project_id: str,
) -> CloudBudgetConfig | None:
    """Return the newest durable cloud budget, or ``None`` when unset."""
    domain.require_head(conn)
    row = conn.execute(
        "SELECT payload_json FROM events WHERE kind = ? AND project_id = ?"
        " ORDER BY seq DESC LIMIT 1",
        (CLOUD_BUDGET_CONFIG_EVENT, project_id),
    ).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(str(row[0]))
        if not isinstance(payload, dict):
            raise TypeError("config payload is not an object")
        return CloudBudgetConfig(
            limits=escalation.BudgetLimits(**payload["limits"]),
            require_approval=payload["require_approval"],
            enabled=payload["enabled"],
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise ValidationError(
            "persisted cloud budget config is invalid; repair it before "
            "dispatching") from exc


def _durable_token_usage(
    conn: TeamCraftConnection, project_id: str, task_id: str,
) -> escalation.TokenUsage:
    """Durable token usage for one Task, null-aware."""

    return usage.task_token_usage(conn, project_id, task_id)


def _latest_retry_approval_requested_at(conn: TeamCraftConnection,
                                       task_id: str) -> str | None:
    """``requested_at`` of the newest confirmed local retry approval."""
    rows = conn.execute(
        "SELECT payload_json, requested_at FROM commands"
        " WHERE kind = 'recovery.retry_approved' AND state = 'confirmed'"
        " ORDER BY requested_at, id",
    ).fetchall()
    latest: str | None = None
    for payload_json, requested_at in rows:
        try:
            payload = json.loads(str(payload_json))
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and payload.get("task_id") == task_id:
            latest = str(requested_at)
    return latest


def _cloud_reservation_gate(conn, project_id, task_id, *, catalog=(), transports=(),
                            clock=None) -> CloudGate:
    with nullcontext() if conn.in_transaction else transaction(conn, immediate=False):
        return _reservation_facts(conn, project_id, task_id, catalog=catalog,
                                  transports=transports, clock=clock).gate


def _grant_problem(conn, task, config, grant, *, attempt_id=None):
    """Shared approval checks. A launch must own the exact consumption record."""
    if grant.projected is None:
        return "cloud_reapproval_required"
    binding = grant.binding
    try:
        _cloud_actor(conn, task.project_id, binding["ceo_session_id"], binding["task_version"])
    except (ceo_initialization.CEOInitializationError, ValidationError):
        return "cloud_approval_invalid"
    consumed = conn.execute("SELECT attempt_id FROM events WHERE event_id=?",
                            (_cloud_reservation_id(grant.command_id),)).fetchone()
    if (consumed is not None and not attempt_id) or (attempt_id and (not consumed or consumed[0] != attempt_id)):
        return "cloud_approval_consumed"
    count = conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,)).fetchone()[0]
    expected_version = binding["task_version"] + (1 if attempt_id else 0)
    expected_number = count if attempt_id else count + 1
    if (expected_version != task.version or binding["next_attempt_no"] != expected_number
            or task.paused or task.status != ("running" if attempt_id else "ready")):
        return "cloud_approval_stale"
    if not config or not any(config.limits.cap(d) is not None for d in escalation.BUDGET_DIMENSIONS):
        return "budget_unconfigured"
    if grant.limits != config.limits.payload():
        return "approval_limits_mismatch"
    return None


def _grant_budget(conn, task, grant, config, used):
    return _evaluate_cloud_facts(
        conn, task.project_id, task.id, selection=grant.approval.selection, locality="cloud",
        limits=config.limits, used=used, projected=grant.projected,
        policy=escalation.EscalationPolicy(cloud_escalation_requires_approval=True))


def _local_redirect(conn, grant):
    local_at = _latest_retry_approval_requested_at(conn, grant.binding["task_id"])
    return local_at is not None and local_at > grant.requested_at


def _check_reserved_grant(conn, project_id, task_id, attempt_id, grant, clock):
    config = get_cloud_budget(conn, project_id)
    if (not config or not config.enabled or _local_redirect(conn, grant)
            or _latest_cloud_grant(conn, project_id, task_id) != grant):
        raise ConflictError("cloud_intent_inactive")
    task = domain.get_task(conn, task_id)
    problem = _grant_problem(conn, task, config, grant, attempt_id=attempt_id)
    if problem:
        raise ConflictError(problem)
    # Only inserts missing-ledger placeholders for terminal attempts.
    used = _durable_token_usage(conn, project_id, task_id)
    decision = _grant_budget(conn, task, grant, config, used)
    if decision.action != "authorized":
        raise ConflictError(decision.reason_code)


def _local_reservation_facts(conn, project_id, task_id, *, catalog, local_tags, clock):
    tags = tuple(_cloud_identifiers(local_tags, "tag"))
    if (not isinstance(catalog, tuple) or not catalog
            or not all(isinstance(e, dispatch_routing.CatalogEntry) for e in catalog)):
        return _ReservationFacts(CloudGate(False, None, "local_catalog_required", None, None))
    task = domain.get_task(conn, task_id)
    try:
        outcome = dispatch_routing.decide(
            conn, project_id, catalog=catalog, risk=task.risk,
            tags=tags, now=(clock or SystemClock()).now(),
        )
    except dispatch_routing.RouteUnavailable as exc:
        return _ReservationFacts(
            CloudGate(False, None, exc.reason_code, None, None),
            route_reason=exc.payload(),
        )
    except ValidationError:
        return _ReservationFacts(CloudGate(False, None, "local_catalog_invalid", None, None))
    if outcome.locality != "local" or outcome.decision.selection is None:
        return _ReservationFacts(
            CloudGate(False, None, "local_route_requires_cloud_approval", None, None),
            selection=outcome.decision.selection,
        )
    return _ReservationFacts(
        CloudGate(True, None, None, outcome, None),
        selection=outcome.decision.selection,
    )


def _reservation_facts(conn, project_id, task_id, *, catalog, transports, clock,
                       route_local=False, local_tags=()):
    _validate_transports(transports)
    local = _ReservationFacts(CloudGate(True, None, None, None, None))
    config = get_cloud_budget(conn, project_id)
    if config and not config.enabled and not route_local:
        return local
    grant = None
    used = escalation.TokenUsage()
    decision = None

    def denied(reason, route_reason=None):
        if decision is None:
            limits = config.limits if config else escalation.BudgetLimits()
            refusal = escalation.CloudDecision(
                action="denied", reason_code=reason,
                budget=escalation.evaluate_budget(limits, used),
                approval_applied=False, usage_known=False)
        else:
            refusal = replace(decision, action="denied", reason_code=reason)
        return _ReservationFacts(
            CloudGate(False, refusal, reason, None, grant.command_id if grant else None),
            grant.approval.selection if grant else None, used,
            grant.projected if grant else None, route_reason)

    try:
        grant = _latest_cloud_grant(conn, project_id, task_id)
    except ConflictError:
        return denied("cloud_approval_invalid")
    if not grant or _local_redirect(conn, grant):
        if route_local:
            return _local_reservation_facts(
                conn, project_id, task_id, catalog=catalog,
                local_tags=local_tags, clock=clock)
        return local
    if config and not config.enabled:
        return denied("cloud_intent_inactive")
    task = domain.get_task(conn, task_id)
    problem = _grant_problem(conn, task, config, grant)
    if problem:
        return denied(problem)
    used = _durable_token_usage(conn, project_id, task_id)
    decision = _grant_budget(conn, task, grant, config, used)
    if decision.action != "authorized":
        return denied(decision.reason_code)
    approval = grant.approval
    target = approval.selection
    if not any(t.harness == target.harness for t in transports):
        return denied("cloud_transport_unavailable")
    if (not isinstance(catalog, tuple)
            or not all(isinstance(e, dispatch_routing.CatalogEntry) for e in catalog)
            or dispatch_routing.catalog_digest(catalog) != grant.binding["catalog_digest"]):
        return denied("cloud_catalog_mismatch")
    matches = [e for e in catalog if (e.harness, e.provider, e.model)
               == (target.harness, target.provider, target.model)]
    if len(matches) != 1 or matches[0].locality != "cloud":
        return denied("cloud_catalog_mismatch")
    try:
        outcome = dispatch_routing.decide(
            conn, project_id, catalog=catalog, risk=task.risk,
            tags=grant.binding["tags"], required_capabilities=grant.binding["required_capabilities"],
            override=router.ManualOverride(target, approval.actor, approval.reason),
            now=(clock or SystemClock()).now())
    except dispatch_routing.RouteUnavailable as exc:
        return denied("cloud_route_unavailable", exc.payload())
    if (outcome.decision.selection != target or outcome.locality != "cloud"
            or not outcome.decision.override_audit or not outcome.decision.override_audit.applied):
        return denied("approval_target_mismatch")
    return _ReservationFacts(CloudGate(True, decision, None, outcome, grant.command_id),
                             target, used, grant.projected)


def cloud_dispatch_decision(conn, project_id, task_id, *, catalog=(), transports=(),
                            clock=None) -> escalation.CloudDecision | None:
    """Read-only audit view. Only inactive cloud intent yields None."""
    return _cloud_reservation_gate(conn, project_id, task_id, catalog=catalog,
                                   transports=transports, clock=clock).decision


# CEO wake budget advisory


def pending_wake_budget_decisions(
    conn: TeamCraftConnection,
    project_id: str,
    *,
    max_wakes_per_window: int,
    policy: escalation.EscalationPolicy | None = None,
    target_ceo_name: str = "ceo",
) -> tuple[tuple[wake.Wake, escalation.WakeDecision], ...]:
    """Read-only wake-budget decisions for pending CEO wakes (fail-closed)."""
    if (isinstance(max_wakes_per_window, bool)
            or not isinstance(max_wakes_per_window, int)
            or max_wakes_per_window < 0):
        raise ValueError("max_wakes_per_window must be a non-negative integer")
    policy = policy if policy is not None else escalation.EscalationPolicy()

    ceo_state = "missing"
    initialization = ceo_initialization.get_initialization(conn, project_id)
    if initialization is not None and initialization.teamcraft_session_id:
        try:
            ceo_state = domain.get_session(
                conn, initialization.teamcraft_session_id).state
        except NotFoundError:
            ceo_state = "missing"

    pending = wake.list_wakes(conn, project_id,
                              target_ceo_name=target_ceo_name,
                              states=("pending",))
    consumed: dict[str, int] = {}
    results: list[tuple[wake.Wake, escalation.WakeDecision]] = []
    for item in pending:  # Priority DESC, first_seq ASC, id ASC
        window = item.window_start
        if window not in consumed:
            already_sent = int(conn.execute(
                "SELECT COUNT(*) FROM wakes WHERE project_id = ?"
                " AND target_ceo_name = ? AND window_start = ?"
                " AND state IN"
                " ('sending','submitted','acknowledged','processed')",
                (project_id, target_ceo_name, window),
            ).fetchone()[0])
            consumed[window] = min(already_sent, max_wakes_per_window)
        budget = escalation.WakeBudget(
            max_wakes_per_window=max_wakes_per_window,
            wakes_sent_in_window=consumed[window],
            window_id=window,
        )
        decision = escalation.decide_wake(
            escalation.WakeRequest(priority=item.priority, ceo_state=ceo_state,
                                  budget=budget,
                                  coalesced_events=item.event_count),
            policy=policy,
        )
        if decision.consumes_budget:
            consumed[window] += 1
        results.append((item, decision))
    return tuple(results)


CLOUD_RESERVED_EVENT = "scheduler.cloud_reserved"


def _cloud_reservation_id(command_id: str) -> str:
    """Stable event id namespace for the approval consumed by a reservation."""
    if not isinstance(command_id, str) or not command_id:
        raise ValidationError("cloud reservation requires an approval command id")
    return "evt-cloudres-" + _sha256(command_id)[:40]


def _write_cloud_reserved(conn, task, attempt, gate, clock=None):
    grant = _cloud_grant_by_id(conn, task.project_id, task.id, gate.approval_command_id)
    outcome = gate.outcome
    if (grant.binding["task_version"] != task.version
            or grant.binding["next_attempt_no"] != attempt.attempt_no
            or grant.approval.selection != outcome.decision.selection):
        raise ConflictError("cloud approval changed during reservation")
    payload = {
        "schema_version": 1, "project_id": task.project_id, "task_id": task.id,
        "attempt_id": attempt.id, "approved_task_version": task.version,
        "next_attempt_no": attempt.attempt_no, "selection": asdict(grant.approval.selection),
        "locality": "cloud", "transport": "teamctl.launch_reserved",
        "approval_command_id": grant.command_id, "binding_digest": grant.binding_digest,
        "catalog_digest": outcome.catalog_digest, "decision_digest": gate.decision.decision_digest,
        "route_decision_digest": outcome.decision_digest,
        "harness_digest": outcome.harness.snapshot_digest,
        "provider_digest": outcome.provider.snapshot_digest,
    }
    if grant.binding.get("schema_version") == 3:
        payload["schema_version"] = 2
        payload["reasoning_effort"] = grant.binding["reasoning_effort"]
    events.append_event(conn, CLOUD_RESERVED_EVENT, project_id=task.project_id, task_id=task.id,
                        attempt_id=attempt.id, payload_json=_canonical_json(payload),
                        event_id=_cloud_reservation_id(grant.command_id), clock=clock)
    # Verify the complete chain before allowing the transaction to commit.
    frozen = get_reserved_cloud_launch(conn, task.project_id, attempt.id)
    if (frozen is None
            or frozen.selection != grant.approval.selection
            or frozen.reasoning_effort != grant.binding.get("reasoning_effort")
            or frozen.approval_command_id != grant.command_id
            or frozen.binding_digest != grant.binding_digest):
        raise ConflictError("incomplete reservation")


def _reservation_evidence(conn, project_id, attempt_id):
    attempt = domain.get_attempt(conn, attempt_id)
    task = domain.get_task(conn, attempt.task_id)
    if task.project_id != project_id:
        raise ConflictError("cloud reservation project mismatch")
    evidence = {}
    kinds = (CLOUD_RESERVED_EVENT, dispatch_routing.ROUTE_DECIDED_EVENT,
             providers.ATTEMPT_CAPABILITY_EVENT, CLOUD_DECISION_EVENT)
    for kind, pid, tid, event_id, raw in conn.execute(
            "SELECT kind,project_id,task_id,event_id,payload_json FROM events "
            "WHERE attempt_id=? AND kind IN (?,?,?,?)", (attempt_id, *kinds)):
        data = json.loads(raw)
        version = data.get("schema_version")
        valid_version = (
            type(version) is int
            and (version in (1, 2) if kind == CLOUD_RESERVED_EVENT else version == 1)
        )
        if (kind in evidence or pid != project_id or tid != task.id
                or data.get("attempt_id") != attempt_id or not valid_version):
            raise ConflictError("contradictory cloud reservation scope")
        evidence[kind] = data
        if kind == CLOUD_RESERVED_EVENT and event_id != _cloud_reservation_id(data["approval_command_id"]):
            raise ConflictError("invalid cloud consumption id")
    route = evidence.get(dispatch_routing.ROUTE_DECIDED_EVENT, {})
    caps = evidence.get(providers.ATTEMPT_CAPABILITY_EVENT, {})
    if CLOUD_RESERVED_EVENT not in evidence:
        target = caps.get("selection") or route.get("selection") or {}
        if (route.get("locality") == "cloud" or CLOUD_DECISION_EVENT in evidence
                or providers.is_reserved_pair(target.get("harness"), target.get("provider"))
                or caps.get("provider_snapshot", {}).get("source", "").startswith("harness_ledger/")):
            raise ConflictError("missing cloud reservation")
        return None
    payload = evidence[CLOUD_RESERVED_EVENT]
    grant = _cloud_grant_by_id(conn, project_id, task.id, payload["approval_command_id"])
    approval_version = grant.binding.get("schema_version")
    reservation_version = payload["schema_version"]
    if type(approval_version) is not int or approval_version not in (2, 3):
        raise ConflictError("cloud approval or route binding mismatch")
    if approval_version == 3:
        if (reservation_version != 2
                or "reasoning_effort" not in payload
                or payload["reasoning_effort"] != grant.binding.get("reasoning_effort")):
            raise ConflictError("cloud_effort_mismatch")
        validate_cloud_reasoning_effort(grant.approval.selection, payload["reasoning_effort"])
    else:
        if reservation_version != 1 or "reasoning_effort" in payload:
            raise ConflictError("cloud_effort_mismatch")
    if "reasoning_effort" in route:
        raise ConflictError("cloud approval or route binding mismatch")
    target = asdict(grant.approval.selection)
    audit = evidence[CLOUD_DECISION_EVENT]
    if (grant.projected is None or payload["project_id"] != project_id or payload["task_id"] != task.id
            or payload["transport"] != "teamctl.launch_reserved"
            or payload["locality"] != "cloud" or route["locality"] != "cloud"
            or payload["binding_digest"] != grant.binding_digest
            or payload["approved_task_version"] != grant.binding["task_version"]
            or payload["next_attempt_no"] != attempt.attempt_no
            or attempt.attempt_no != grant.binding["next_attempt_no"]
            or grant.binding["catalog_digest"] != payload["catalog_digest"]
            or route["catalog_digest"] != payload["catalog_digest"]
            or route["decision"]["reason_code"] != "selected_manual_override"
            or route["decision_digest"] != payload["route_decision_digest"]
            or _sha256(route["decision"]) != route["decision_digest"]
            or route["decision"]["override_audit"] != dict(
                applied=True, actor=grant.approval.actor, reason=grant.approval.reason,
                requested_selection=target)
            or any(item["selection"] != target for item in (payload, audit, route, route["decision"], caps))):
        raise ConflictError("cloud approval or route binding mismatch")
    for label in ("harness", "provider"):
        snapshot = providers.CapabilitySnapshot.from_payload(caps[label + "_snapshot"])
        if (snapshot.name != target[label] or snapshot.entity_type != label
                or snapshot.payload() != caps[label + "_snapshot"]
                or any(item[label + "_digest"] != snapshot.snapshot_digest
                       for item in (caps, route, payload))):
            raise ConflictError("cloud probe binding mismatch")
        if label == "provider" and not providers.matches_cloud_attestation(snapshot, **target):
            raise ConflictError("invalid cloud attestation")
    digest = audit.pop("audit_digest")
    used = escalation.TokenUsage(**{k: v for k, v in audit["used"].items() if k != "known"})
    limits = escalation.BudgetLimits(**grant.limits)
    decision = escalation.authorize_cloud_escalation(escalation.CloudEscalationRequest(
        selection=grant.approval.selection, locality="cloud", limits=limits,
        used=used, projected=grant.projected, approval=grant.approval))
    if (not any(limits.cap(d) is not None for d in escalation.BUDGET_DIMENSIONS)
            or digest != _sha256(audit) or audit["effect"] != "reserved" or audit["route_reason"] is not None
            or audit["task_id"] != task.id or audit["approval_command_id"] != grant.command_id
            or used.payload() != audit["used"] or audit["projected"] != grant.projected.payload()
            or decision.action != "authorized" or decision.decision_digest != payload["decision_digest"]
            or decision.decision_digest != audit["decision_digest"]
            or any(audit[k] != v for k, v in decision.payload().items())):
        raise ConflictError("cloud budget decision mismatch")
    return grant


def _reserved_grant(conn, project_id, attempt_id):
    try:
        return _reservation_evidence(conn, project_id, attempt_id)
    except (AttributeError, KeyError, TypeError, ValueError, ValidationError) as exc:
        raise ConflictError("incomplete cloud reservation evidence") from exc


def get_reserved_cloud_launch(
    conn: TeamCraftConnection, project_id: str, attempt_id: str,
) -> ReservedCloudLaunch | None:
    """Read the frozen cloud launch contract without rerouting or applying current policy."""
    with nullcontext() if conn.in_transaction else transaction(conn, immediate=False):
        grant = _reserved_grant(conn, project_id, attempt_id)
        if grant is None:
            return None
        return ReservedCloudLaunch(
            selection=grant.approval.selection,
            reasoning_effort=grant.binding.get("reasoning_effort"),
            approval_command_id=grant.command_id,
            binding_digest=grant.binding_digest,
            approval_schema_version=grant.binding.get("schema_version", 1),
        )


def get_reserved_cloud_selection(conn, project_id, attempt_id) -> router.RouteSelection | None:
    """Read the historical selection without rerouting or applying current policy."""
    frozen = get_reserved_cloud_launch(conn, project_id, attempt_id)
    return frozen.selection if frozen else None


def get_reserved_local_selection(
    conn: TeamCraftConnection, project_id: str, attempt_id: str,
) -> router.RouteSelection | None:
    """Read the frozen local route selection for an Attempt, or None."""
    with nullcontext() if conn.in_transaction else transaction(conn, immediate=False):
        try:
            attempt = domain.get_attempt(conn, attempt_id)
            task = domain.get_task(conn, attempt.task_id)
        except (NotFoundError, ValidationError):
            return None
        if task.project_id != project_id:
            return None
        if conn.execute(
            "SELECT 1 FROM events WHERE attempt_id=? AND kind=? LIMIT 1",
            (attempt_id, CLOUD_RESERVED_EVENT),
        ).fetchone():
            return None
        row = conn.execute(
            "SELECT payload_json FROM events"
            " WHERE project_id=? AND task_id=? AND attempt_id=? AND kind=?"
            " ORDER BY seq DESC LIMIT 1",
            (project_id, task.id, attempt_id, dispatch_routing.ROUTE_DECIDED_EVENT),
        ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(str(row[0]))
            if (not isinstance(payload, dict)
                    or payload.get("schema_version") != 1
                    or payload.get("attempt_id") != attempt_id
                    or payload.get("locality") != "local"):
                return None
            decision = payload.get("decision")
            if (not isinstance(decision, dict)
                    or _sha256(decision) != payload.get("decision_digest")):
                return None
            sel = payload.get("selection")
            if (not isinstance(sel, dict)
                    or set(sel) != {"harness", "provider", "model"}
                    or decision.get("selection") != sel):
                return None
            selection = router.RouteSelection(
                harness=sel["harness"], provider=sel["provider"], model=sel["model"],
            )
            if providers.is_reserved_pair(selection.harness, selection.provider):
                return None
            return selection
        except (TypeError, ValueError, KeyError, ValidationError):
            return None


def validate_reserved_cloud(conn, project_id, task_id, attempt_id, lease, *, clock=None):
    """Recheck current authority without rerouting or charging projected usage twice."""
    with nullcontext() if conn.in_transaction else transaction(conn, immediate=False):
        leader.require_project_lease(conn, lease, project_id, clock=clock)
        ceo_initialization.require_initialized(conn, project_id)
        if scheduler_paused(conn, project_id):
            raise ConflictError("scheduler_paused")
        grant = _reserved_grant(conn, project_id, attempt_id)
        attempt = domain.get_attempt(conn, attempt_id)
        if (not grant or attempt.task_id != task_id
                or attempt.status not in ("created", "starting", "active")):
            raise ConflictError("inactive cloud reservation")
        _check_reserved_grant(conn, project_id, task_id, attempt_id, grant, clock)
        now = (clock or SystemClock()).now()
        healthy = {s.snapshot_digest for s in providers.latest_capability_probes(conn, project_id)
                   if s.effective_health(now=now)["healthy"]}
        caps = providers.get_attempt_capabilities(conn, attempt_id)
        if not {caps["harness_digest"], caps["provider_digest"]} <= healthy:
            raise ConflictError("cloud_route_unavailable")
        return grant.approval.selection
