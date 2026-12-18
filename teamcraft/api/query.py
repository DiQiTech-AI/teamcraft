"""M3-02 read-only Query API routes (mounted on the M3-01 guarded app).

Every route here is a ``GET``: authentication is inherited from
``SecurityMiddleware`` (query paths are not public), and all data comes from
the single :class:`teamcraft.query.QueryService` — routes never touch the
database directly.  Failure mapping is uniform:

* unknown entity            -> 404 ``NOT_FOUND`` (generic message, no echo)
* malformed filter/limit    -> 422 ``VALIDATION_FAILED`` (same code as the
  framework-level validation errors handled in ``create_app``)
* integrity conflict        -> 409 ``CONFLICT`` (a stored record that no
  longer re-proves itself — malformed payload or digest mismatch — is a
  typed, clean conflict, never an unhandled 500)
* store unavailable/too-new -> 503 ``SERVICE_UNAVAILABLE``
* anything else             -> the app-level uniform 500 (no detail echo)

Responses run through response-level redaction so token material cannot ride
inside historical free text.  No route submits commands, dispatches work, or
enqueues wakes — the Query surface is physically read-only (the service only
opens ``mode=ro`` SQLite channels).

M4-04 adds the READ side of the local-only Commit/Diff evidence chain
(:mod:`teamcraft.delivery`): the current commit/ship/approval evidence for one
Attempt (and per-Task across Attempts), one ship evidence by id, and the
COMPLETE base-to-Commit diff artifact.  These reads call the Core delivery
readers over one strict ``mode=ro`` connection derived from the QueryService's
database path — the same snapshot discipline every other query route uses — so
this surface physically cannot write Git or DB state, and no client input ever
becomes a Git argv, path, or shell argument.  Behavior stays honest:

* missing evidence -> explicit ``null`` fields (or 404 for unknown ids);
* stale evidence   -> durable ``freshness`` verdicts (Task version bump,
  policy/verifier-config drift, broken chain, settled-decision rules) using a
  controlled signal vocabulary — raw Core problem text never rides the wire;
* the diff artifact is returned COMPLETE (Core already refuses oversized diffs
  fail-closed; this surface never truncates a "complete" digest), and a
  tampered/missing artifact surfaces as 503/404 rather than a lie;
* absolute workspace paths never appear in any response body.

M6-01 adds the read-only project dependency DAG
(:meth:`teamcraft.query.QueryService.project_dependency_graph`): durable
edges plus status/role/blocker facts for the console visualization — no
edge can be written through this surface.

Lane A5 (M5-05 extension) adds two read-only projections on top of the
usage ledger views in this router: harness/model grouping
(``breakdown.by_harness`` / ``by_model`` / ``by_harness_model``) and a
savings block (``savings``).  The avoided-cloud-cost figure is an ESTIMATE
that exists when the effective price table — the built-in default catalog
(:mod:`teamcraft.model_prices`), the project's ``.teamcraft/model_prices.json``
overrides, and registered :class:`teamcraft.usage.PriceSnapshot` events —
covers the local records (via ``usage.estimate_cost_microunits``); it is
forever labelled ``estimated`` with its ``price_version`` and coverage, and
stays ``null`` with explicit reasons otherwise (a corrupt price override
file fails closed: no invented prices, no 500).  The savings block also
carries ``estimated_saved_tokens`` — the exact reported local-model tokens
restated as an explicit token-savings figure (null unless the local side is
fully known — never 0; never a percentage, never a price).  No percentage
saving is ever computed or emitted here — an unconditional "saved 80%"
claim is structurally impossible on this surface.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

from .. import delivery as delivery_core
from .. import domain as domain_core
from .. import model_prices
from .. import storage
from .. import usage as usage_core
from ..errors import ConflictError, NotFoundError, StorageError, ValidationError
from ..query import QueryService, QueryUnavailableError
from .errors import (
    CONFLICT,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    VALIDATION_FAILED,
    ApiError,
)
from .redaction import redact_value

#: Generic, uniform failure texts (never echo identifiers, paths, or raw
#: filter values — the shape and code are identical across all routes).
_NOT_FOUND_MESSAGE = "The requested resource does not exist."
_INVALID_QUERY_MESSAGE = "The query parameters are invalid."
_CONFLICT_MESSAGE = "The request conflicts with a stored record."
_UNAVAILABLE_MESSAGE = "The core snapshot store is unavailable."

#: Pagination bounds for the per-Task delivery listing (evidence rows are
#: unique per Attempt; the cap keeps a response bounded regardless of data).
DELIVERY_LIST_DEFAULT_LIMIT = 50
DELIVERY_LIST_MAX_LIMIT = 200

#: Controlled vocabulary for ``freshness.signals``.  Core currency problems
#: are prefixed with one of these tags; the API exposes ONLY the tags so a
#: stale-evidence verdict is machine-checkable without leaking free text
#: (branch titles aside, problem messages can embed workspace paths).
_FRESHNESS_SIGNALS = frozenset({
    "bindings", "status", "version", "attempt", "brief", "worker report",
    "allocation", "branch", "base", "head", "dirty", "identity", "git",
    "policy", "chain", "commit", "diff", "verifier", "evidence", "binding",
    "other",
})


# ---------------------------------------------------------------------------
# Evidence DTOs (shared with the M4-04 Command write echoes)
#
# Absolute workspace paths (``worktree_path``) are deliberately EXCLUDED:
# responses identify evidence by durable ids/digests only, keeping the same
# no-path-leak discipline the M3-01..M3-04 surfaces pin in tests.
# ---------------------------------------------------------------------------


def commit_evidence_dto(evidence: delivery_core.CommitEvidence) -> dict[str, Any]:
    return {
        "seq": evidence.seq,
        "event_id": evidence.event_id,
        "project_id": evidence.project_id,
        "task_id": evidence.task_id,
        "attempt_id": evidence.attempt_id,
        "attempt_no": evidence.attempt_no,
        "task_version": evidence.task_version,
        "dispatch_task_version": evidence.dispatch_task_version,
        "brief_digest": evidence.brief_digest,
        "brief_version": evidence.brief_version,
        "worker_report_id": evidence.worker_report_id,
        "worker_report_digest": evidence.worker_report_digest,
        "allocation_id": evidence.allocation_id,
        "branch": evidence.branch,
        "base_sha": evidence.base_sha,
        "parent_sha": evidence.parent_sha,
        "commit_sha": evidence.commit_sha,
        "diff_digest": evidence.diff_digest,
        "file_count": evidence.file_count,
        "claims": list(evidence.claims),
        "claims_digest": evidence.claims_digest,
        "source": evidence.source,
        "command_id": evidence.command_id,
        "evidence_digest": evidence.evidence_digest,
        "occurred_at": evidence.occurred_at,
    }


def ship_evidence_dto(evidence: delivery_core.ShipEvidence) -> dict[str, Any]:
    return {
        "id": evidence.id,
        "seq": evidence.seq,
        "event_id": evidence.event_id,
        "project_id": evidence.project_id,
        "task_id": evidence.task_id,
        "attempt_id": evidence.attempt_id,
        "attempt_no": evidence.attempt_no,
        "task_version": evidence.task_version,
        "dispatch_task_version": evidence.dispatch_task_version,
        "brief_digest": evidence.brief_digest,
        "brief_version": evidence.brief_version,
        "worker_report_id": evidence.worker_report_id,
        "worker_report_digest": evidence.worker_report_digest,
        "delivery_mode": evidence.delivery_mode,
        "proposed_action": evidence.proposed_action,
        "allocation_id": evidence.allocation_id,
        "branch": evidence.branch,
        "base_sha": evidence.base_sha,
        "commit_sha": evidence.commit_sha,
        "commit_evidence_id": evidence.commit_evidence_id,
        "diff_digest": evidence.diff_digest,
        "diff_bytes": evidence.diff_bytes,
        "diff_relpath": evidence.diff_relpath,
        "file_count": evidence.file_count,
        "verifiers": [dict(entry) for entry in evidence.verifiers],
        "verifier_digest": evidence.verifier_digest,
        "policy_digest": evidence.policy_digest,
        "evidence_digest": evidence.evidence_digest,
        "command_id": evidence.command_id,
        "occurred_at": evidence.occurred_at,
    }


def delivery_approval_dto(approval: delivery_core.DeliveryApproval) -> dict[str, Any]:
    return {
        "id": approval.id,
        "seq": approval.seq,
        "event_id": approval.event_id,
        "command_id": approval.command_id,
        "ship_evidence_id": approval.ship_evidence_id,
        "project_id": approval.project_id,
        "task_id": approval.task_id,
        "attempt_id": approval.attempt_id,
        "attempt_no": approval.attempt_no,
        "task_version": approval.task_version,
        "commit_sha": approval.commit_sha,
        "branch": approval.branch,
        "diff_digest": approval.diff_digest,
        "evidence_digest": approval.evidence_digest,
        "verifier_digest": approval.verifier_digest,
        "proposed_action": approval.proposed_action,
        "decision": approval.decision,
        "actor": approval.actor,
        "reason": approval.reason,
        "task_status_after": approval.task_status_after,
        "occurred_at": approval.occurred_at,
    }


def pr_evidence_dto(evidence: delivery_core.PullRequestEvidence) -> dict[str, Any]:
    """Public M4-05 PR facts; local worktree paths stay private."""

    return {
        "id": evidence.id, "seq": evidence.seq, "event_id": evidence.event_id,
        "project_id": evidence.project_id, "task_id": evidence.task_id,
        "attempt_id": evidence.attempt_id, "attempt_no": evidence.attempt_no,
        "task_version": evidence.task_version,
        "dispatch_task_version": evidence.dispatch_task_version,
        "brief_digest": evidence.brief_digest,
        "worker_report_digest": evidence.worker_report_digest,
        "commit_evidence_id": evidence.commit_evidence_id,
        "commit_sha": evidence.commit_sha, "branch": evidence.branch,
        "repo": evidence.repo, "pr_number": evidence.pr_number,
        "pr_url": evidence.pr_url, "head_branch": evidence.head_branch,
        "head_sha": evidence.head_sha, "base_ref": evidence.base_ref,
        "base_oid": evidence.base_oid, "mergeable": evidence.mergeable,
        "checks": [dict(item) for item in evidence.checks],
        "checks_digest": evidence.checks_digest, "ready": evidence.ready,
        "source": evidence.source, "command_id": evidence.command_id,
        "evidence_digest": evidence.evidence_digest,
        "occurred_at": evidence.occurred_at,
    }


def pr_merge_approval_dto(approval: delivery_core.PrMergeApproval) -> dict[str, Any]:
    return {
        "id": approval.id, "seq": approval.seq, "event_id": approval.event_id,
        "command_id": approval.command_id,
        "pr_evidence_id": approval.pr_evidence_id,
        "pr_evidence_digest": approval.pr_evidence_digest,
        "project_id": approval.project_id, "task_id": approval.task_id,
        "attempt_id": approval.attempt_id, "attempt_no": approval.attempt_no,
        "task_version": approval.task_version, "repo": approval.repo,
        "pr_number": approval.pr_number, "head_sha": approval.head_sha,
        "base_ref": approval.base_ref, "intended_base": approval.intended_base,
        "checks_digest": approval.checks_digest,
        "proposed_action": approval.proposed_action,
        "decision": approval.decision, "actor": approval.actor,
        "reason": approval.reason, "task_status_after": approval.task_status_after,
        "occurred_at": approval.occurred_at,
    }


def pr_merge_evidence_dto(evidence: delivery_core.PrMergeEvidence) -> dict[str, Any]:
    return {
        "id": evidence.id, "seq": evidence.seq, "event_id": evidence.event_id,
        "command_id": evidence.command_id,
        "pr_evidence_id": evidence.pr_evidence_id,
        "approval_event_id": evidence.approval_event_id,
        "project_id": evidence.project_id, "task_id": evidence.task_id,
        "attempt_id": evidence.attempt_id, "attempt_no": evidence.attempt_no,
        "task_version": evidence.task_version, "repo": evidence.repo,
        "pr_number": evidence.pr_number, "pr_url": evidence.pr_url,
        "head_sha": evidence.head_sha, "base_ref": evidence.base_ref,
        "intended_base": evidence.intended_base,
        "merge_commit_sha": evidence.merge_commit_sha,
        "merged_at": evidence.merged_at, "merged": evidence.merged,
        "method": evidence.method, "source": evidence.source,
        "evidence_digest": evidence.evidence_digest,
        "occurred_at": evidence.occurred_at,
    }


def freshness_dto(verdict: delivery_core.DeliveryFreshness) -> dict[str, Any]:
    """Reduce a Core currency verdict to ``ok`` + controlled signal tags."""

    signals: list[str] = []
    for problem in verdict.problems:
        tag = str(problem).split(":", 1)[0].strip().lower()
        if tag not in _FRESHNESS_SIGNALS:
            tag = "other"
        if tag not in signals:
            signals.append(tag)
    return {"ok": bool(verdict.ok), "signals": signals}


# ---------------------------------------------------------------------------
# Read channel + view builders
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _ro_channel(service: QueryService) -> Iterator[sqlite3.Connection]:
    """One fresh strict ``mode=ro`` connection over the QueryService store.

    Mirrors :meth:`teamcraft.query.QueryService._read` (never creates files,
    schema-version-gated) so the M4-04 delivery readers run under exactly the
    same snapshot discipline as every other query route.
    """

    db_path = service.database_path
    if not db_path.is_file():
        raise QueryUnavailableError(
            "the TeamCraft runtime database is not initialized"
        )
    uri = db_path.as_uri() + "?mode=ro"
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


def _task_brief_dto(task: domain_core.Task) -> dict[str, Any]:
    try:
        policy = json.loads(task.execution_policy_json or "{}")
    except (TypeError, ValueError):
        policy = None
    delivery_mode = policy.get("delivery") if isinstance(policy, dict) else None
    return {
        "id": task.id,
        "project_id": task.project_id,
        "kind": task.kind,
        "status": task.status,
        "version": task.version,
        "delivery_mode": delivery_mode,
    }


def _attempt_delivery_view(
    conn: sqlite3.Connection,
    task: domain_core.Task,
    attempt_id: str,
    attempt_no: int,
    commit: delivery_core.CommitEvidence | None,
    ship: delivery_core.ShipEvidence | None,
    approval: delivery_core.DeliveryApproval | None,
    pr: delivery_core.PullRequestEvidence | None = None,
    pr_approval: delivery_core.PrMergeApproval | None = None,
    pr_merge: delivery_core.PrMergeEvidence | None = None,
    *,
    live_git: bool,
) -> dict[str, Any]:
    """Honest per-Attempt delivery view with durable currency verdicts.

    ``freshness`` keys exist only for records that exist.  Once an ``accept``
    approval has settled the chain, commit/ship currency is no longer reported
    (the Task legitimately sits DONE at ``task_version + 1``); the approval's
    own verdict — which re-derives the whole chain under ``after_accept``
    semantics — is the durable currency statement in that state.
    """

    accepted = approval is not None and approval.decision == "accept"
    freshness: dict[str, Any] = {}
    if approval is not None:
        freshness["approval"] = freshness_dto(
            delivery_core.delivery_approval_is_current(
                conn, approval, live_git=live_git))
    if not accepted:
        if commit is not None:
            freshness["commit"] = freshness_dto(
                delivery_core.commit_evidence_is_current(
                    conn, commit, live_git=live_git))
        if ship is not None:
            freshness["ship"] = freshness_dto(
                delivery_core.ship_evidence_is_current(
                    conn, ship, live_git=live_git))
    if pr is not None:
        freshness["pr"] = freshness_dto(
            delivery_core.pr_evidence_is_current(conn, pr, live_gh=live_git))
    if pr_approval is not None:
        freshness["pr_approval"] = freshness_dto(
            delivery_core.pr_merge_approval_is_current(
                conn, pr_approval, live_gh=live_git))
    return {
        "task": _task_brief_dto(task),
        "attempt": {"id": attempt_id, "attempt_no": attempt_no},
        "commit": commit_evidence_dto(commit) if commit is not None else None,
        "ship": ship_evidence_dto(ship) if ship is not None else None,
        "approval": (delivery_approval_dto(approval)
                    if approval is not None else None),
        "pull_request": pr_evidence_dto(pr) if pr is not None else None,
        "pr_approval": (pr_merge_approval_dto(pr_approval)
                        if pr_approval is not None else None),
        "pr_merge": (pr_merge_evidence_dto(pr_merge)
                     if pr_merge is not None else None),
        "freshness": freshness,
    }


def _attempt_delivery(
    service: QueryService, attempt_id: str, *, live_git: bool
) -> dict[str, Any]:
    with _ro_channel(service) as conn:
        attempt = domain_core.get_attempt(conn, attempt_id)  # 404
        task = domain_core.get_task(conn, attempt.task_id)  # 404
        commit = delivery_core.load_commit_evidence(conn, attempt.id)
        ship = delivery_core.load_ship_evidence(conn, attempt.id)
        approval = (delivery_core.load_delivery_approval(conn, ship.id)
                    if ship is not None else None)
        pr = delivery_core.load_latest_pr_evidence(conn, task.id)
        if pr is not None and pr.attempt_id != attempt.id:
            pr = None
        pr_approval = (delivery_core.load_pr_merge_approval(conn, pr.id)
                       if pr is not None else None)
        pr_merge = delivery_core.load_pr_merge_evidence(conn, task.id)
        return _attempt_delivery_view(
            conn, task, attempt.id, attempt.attempt_no, commit, ship, approval,
            pr, pr_approval, pr_merge,
            live_git=live_git)


def _task_delivery(
    service: QueryService, task_id: str, *, live_git: bool,
    limit: int | None, offset: int | None,
) -> dict[str, Any]:
    """Per-Attempt delivery evidence for one Task, bounded by pagination."""

    page_limit = DELIVERY_LIST_DEFAULT_LIMIT if limit is None else limit
    page_offset = 0 if offset is None else offset
    if page_limit < 1 or page_limit > DELIVERY_LIST_MAX_LIMIT:
        raise ValidationError(
            f"limit must be between 1 and {DELIVERY_LIST_MAX_LIMIT}")
    if page_offset < 0:
        raise ValidationError("offset must be >= 0")
    with _ro_channel(service) as conn:
        task = domain_core.get_task(conn, task_id)  # 404
        commits = {e.attempt_id: e
                   for e in delivery_core.list_commit_evidence(conn, task_id)}
        ships = {e.attempt_id: e
                 for e in delivery_core.list_ship_evidence(conn, task_id)}
        approvals = {e.attempt_id: e
                     for e in delivery_core.list_delivery_approvals(conn, task_id)}
        prs = {e.attempt_id: e for e in delivery_core.list_pr_evidence(conn, task_id)}
        pr_approvals = {e.attempt_id: e
                        for e in delivery_core.list_pr_merge_approvals(conn, task_id)}
        pr_merge = delivery_core.load_pr_merge_evidence(conn, task_id)
        attempt_no: dict[str, int] = {}
        for evidence in list(commits.values()) + list(ships.values()) + list(
                approvals.values()) + list(prs.values()) + list(pr_approvals.values()):
            attempt_no.setdefault(evidence.attempt_id, evidence.attempt_no)
        ordered = sorted(attempt_no, key=lambda aid: (attempt_no[aid], aid))
        total = len(ordered)
        items: list[dict[str, Any]] = []
        for aid in ordered[page_offset:page_offset + page_limit]:
            ship = ships.get(aid)
            approval = approvals.get(aid)
            items.append(_attempt_delivery_view(
                conn, task, aid, attempt_no[aid], commits.get(aid), ship,
                approval, prs.get(aid), pr_approvals.get(aid),
                pr_merge if pr_merge is not None and pr_merge.attempt_id == aid else None,
                live_git=live_git))
    return {
        "task": _task_brief_dto(task),
        "live_git": live_git,
        "items": items,
        "limit": page_limit,
        "offset": page_offset,
        "total": total,
    }


def _ship_evidence(service: QueryService, ship_evidence_id: str) -> dict[str, Any]:
    with _ro_channel(service) as conn:
        evidence = delivery_core.get_ship_evidence(conn, ship_evidence_id)
    return {"ship_evidence": ship_evidence_dto(evidence)}


def _ship_diff(service: QueryService, ship_evidence_id: str) -> dict[str, Any]:
    """COMPLETE, digest-verified diff artifact of one ship evidence record."""

    with _ro_channel(service) as conn:
        evidence = delivery_core.get_ship_evidence(conn, ship_evidence_id)
        task = domain_core.get_task(conn, evidence.task_id)
        repo = delivery_core.task_repo_root(conn, task)
        root = delivery_core.default_delivery_artifact_root(repo)
        if not os.path.isdir(root):
            # Honest read behavior: the configured artifact store is gone.
            raise NotFoundError("ship diff artifact root is missing")
        payload = delivery_core.read_ship_diff(conn, ship_evidence_id)
    payload["delivery_mode"] = evidence.delivery_mode
    return payload


def _delivery_page_params(
    limit: int | None, offset: int | None
) -> tuple[int | None, int | None]:
    return limit, offset


# ---------------------------------------------------------------------------
# Usage harness/model grouping + savings panel (Lane A5, M5-05 extension)
#
# The QueryService usage views stay the single source of truth for the
# ledger facts (they validate filters, page ``items``, and own totals).  This
# layer ADDS two read-only projections over the SAME filtered record set —
# re-derived over one fresh strict ``mode=ro`` channel, the snapshot
# discipline the M4-04 delivery readers above already use — because the
# paged DTO deliberately does not carry every record:
#
# * ``breakdown.by_harness`` / ``by_model`` / ``by_harness_model`` — the
#   whole filtered set grouped by the record's own harness/model identity.
#   NULL harness/model stays a visible ``unavailable`` group (never dropped,
#   never assumed), and every group total carries the shared totals DTO
#   (known sums, unknown counts, completeness labels — NULL never 0);
# * ``savings`` — local tokens (exact, as reported) vs cloud tokens, and the
#   AVOIDED cloud cost.  The avoided figure is an ESTIMATE produced only by
#   ``usage.estimate_cost_microunits`` over the effective price table — the
#   built-in default catalog (:mod:`teamcraft.model_prices`), the project's
#   ``.teamcraft/model_prices.json`` overrides, and REGISTERED
#   PriceSnapshots — is labelled ``estimated`` with its ``price_version`` and
#   a coverage verdict (complete/partial + the count of records missing
#   tokens), and stays ``null`` with explicit reasons when a price is
#   unavailable (bad/invalid price authorities fail closed), tokens are
#   missing, or currencies mix.  The estimated ratio requires complete,
#   same-currency estimates on both sides and a positive combined cost.
# ---------------------------------------------------------------------------

#: Token quantities one record must report for its cloud-cost estimate to be
#: producible at all (a NULL among them makes the record unestimable —
#: missing is missing, never zero; ``usage.estimate_cost_microunits``
#: refuses partial usage outright).
_ESTIMATE_TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_tokens")


def _usage_group_label(value: str | None) -> str:
    """One group key for a nullable identity field (NULL stays visible)."""

    return value if value else "unavailable"


def _record_token_total(record: usage_core.UsageRecord) -> int | None:
    """Best defensible per-record token total — never a guess.

    Mirrors :func:`teamcraft.experiment._record_token_total`: a reported
    ``total_tokens`` wins; otherwise input+output when BOTH are known; cache
    is excluded because it may already sit inside the input count; anything
    else stays unknown (NULL, never zero).
    """

    if record.total_tokens is not None:
        return record.total_tokens
    if record.input_tokens is not None and record.output_tokens is not None:
        return record.input_tokens + record.output_tokens
    return None


def _usage_token_side_dto(
    records: list[usage_core.UsageRecord], *, empty_label: str
) -> dict[str, Any]:
    """One locality side of the savings panel (DimensionTotal discipline).

    Reported quantities only — never estimated here.  ``known_sum`` is NULL
    when nothing was reported (unavailable, not zero); a partial side keeps
    the strict total NULL and labels how many contributors were unknown.
    """

    values = [_record_token_total(record) for record in records]
    known = [value for value in values if value is not None]
    unknown_count = len(values) - len(known)
    if not records:
        completeness = "unavailable"
    elif unknown_count == 0:
        completeness = "complete"
    else:
        completeness = "partial"
    if completeness == "unavailable":
        label = empty_label
    elif completeness == "partial":
        label = ("partial — " + str(unknown_count) + " of " + str(len(values))
                 + " record(s) unknown (never summed as zero)")
    else:
        label = ("exact — reported by source for every record "
                 "(reported facts, not estimates)")
    return {
        "records": len(records),
        "known_sum": sum(known) if known else None,
        "known_count": len(known),
        "unknown_count": unknown_count,
        "strict_total": (sum(known) if known and unknown_count == 0
                         else None),
        "completeness": completeness,
        "label": label,
    }


def _snapshot_sort_key(
    snapshot: usage_core.PriceSnapshot,
) -> tuple[datetime, str]:
    return (datetime.fromisoformat(snapshot.observed_at).astimezone(
        timezone.utc), snapshot.price_version)


def _project_repo_path(conn: sqlite3.Connection, project_id: str) -> str | None:
    """The project's durable ``repo_path`` (where ``.teamcraft`` lives), or
    ``None`` when the project is unknown / carries no repo path.  Read-only."""

    row = conn.execute(
        "SELECT repo_path FROM projects WHERE id = ?", (project_id,)).fetchone()
    return None if row is None or not row[0] else str(row[0])


def _price_snapshots_by_model(
    conn: sqlite3.Connection, project_id: str,
) -> tuple[dict[str, usage_core.PriceSnapshot], str | None]:
    """Effective price table per model, or ``({}, reason)`` on failure.

    Merge order per model (later wins): the built-in DEFAULT catalog
    (:mod:`teamcraft.model_prices`, in code — never written to the DB), the
    project's ``.teamcraft/model_prices.json`` overrides, then the newest
    REGISTERED snapshot per model (mirroring
    ``usage.latest_price_snapshot``'s newest-per-model choice).  Defaults
    nothing overrides are preserved.

    Both price authorities fail CLOSED: a registered snapshot that no longer
    re-proves itself is an integrity conflict, and a corrupt/invalid override
    file is a config conflict — in either case pricing stays UNAVAILABLE
    (never invented, no 500) while the usage view keeps serving its ledger
    facts and the token-savings figures.
    """

    try:
        snapshots = usage_core.latest_price_snapshots(conn, project_id)
    except ConflictError:
        return {}, ("registered price snapshot(s) failed integrity"
                    " verification — cost derivation disabled (prices are"
                    " never invented)")
    latest: dict[str, usage_core.PriceSnapshot] = {}
    for snapshot in snapshots:
        current = latest.get(snapshot.model)
        if current is None or _snapshot_sort_key(snapshot) > _snapshot_sort_key(current):
            latest[snapshot.model] = snapshot
    try:
        effective = model_prices.effective_price_snapshots(
            latest.values(),
            project_root=_project_repo_path(conn, project_id))
    except ValidationError:
        return {}, ("the project price override file"
                    " (.teamcraft/model_prices.json) is invalid — cost"
                    " derivation disabled (prices are never invented; fix or"
                    " remove the file to re-enable estimates)")
    return effective, None


@dataclass
class _CostEstimate:
    total: int | None
    currency: str | None
    versions: list[str]
    missing_tokens: int
    unpriced: int
    reasons: list[str]


def _estimate_usage_side(
    records: list[usage_core.UsageRecord],
    snapshots: dict[str, usage_core.PriceSnapshot],
    locality: str,
) -> _CostEstimate:
    """Price one entire locality or explain why no total is safe."""

    total = 0
    currencies: set[str] = set()
    versions: set[str] = set()
    missing_token_records = 0
    unpriced_records = 0
    for record in records:
        snapshot = snapshots.get(record.model) if record.model else None
        tokens_known = all(
            getattr(record, name) is not None
            for name in _ESTIMATE_TOKEN_FIELDS)
        estimate = None
        if snapshot is not None and tokens_known:
            estimate = usage_core.estimate_cost_microunits(record, snapshot)
        if estimate is not None:
            total += estimate
            currencies.add(snapshot.currency)
            versions.add(snapshot.price_version)
        elif not tokens_known:
            missing_token_records += 1
        else:
            unpriced_records += 1

    reasons: list[str] = []
    if not records:
        reasons.append(f"no {locality} usage records in scope — savings ratio unavailable")
    if missing_token_records:
        reasons.append(
            f"{missing_token_records} {locality} record(s) missing token quantities"
            " — a partial sum is never presented as a total")
    missing_models = sorted({record.model for record in records
                             if record.model and record.model not in snapshots})
    if missing_models:
        reasons.append(f"no PriceSnapshot for {locality} model(s): "
                       + ", ".join(missing_models))
    if unpriced_records:
        reasons.append(
            f"{unpriced_records} {locality} record(s) with complete tokens but"
            " no producible estimate (missing model or rates, currency mismatch,"
            " or an exact bill already reported)")
    if len(currencies) > 1:
        reasons.append(f"{locality} estimates span multiple currencies")
    return _CostEstimate(
        total=total if not reasons else None,
        currency=next(iter(currencies)) if len(currencies) == 1 else None,
        versions=sorted(versions), missing_tokens=missing_token_records,
        unpriced=unpriced_records, reasons=reasons)


def _usage_savings_dto(
    records: list[usage_core.UsageRecord],
    snapshots: dict[str, usage_core.PriceSnapshot],
    snapshot_error: str | None,
) -> dict[str, Any]:
    """The savings panel numbers — reported tokens and conditional cost estimates.

    ``avoided_cloud_cost_microunits`` is non-null ONLY when every local
    record is estimable (complete tokens + a price in the effective table —
    built-in default catalog, project ``.teamcraft/model_prices.json``
    override, or registered PriceSnapshot — plus compatible rates/currency):
    a partially priced total is exactly the "saved X %" mirage the roadmap
    refuses, so any gap keeps the figure NULL and states the reason.  The
    figure, when present, is forever an ``estimated`` derivation labelled
    with the ``price_version``(s) it used.
    """

    local = [record for record in records if record.locality == "local"]
    cloud = [record for record in records if record.locality == "cloud"]
    unknown_locality = sum(1 for record in records if record.locality is None)

    local_tokens = _usage_token_side_dto(
        local, empty_label="unavailable — no local usage records (not zero)")
    cloud_tokens = _usage_token_side_dto(
        cloud, empty_label="unavailable — no cloud usage records (not zero)")
    # An explicit, honest TOKEN-savings figure: the exact reported local
    # token count re-expressed as the tokens saved by running on explicitly
    # local models.  It follows the local side's strict_total discipline —
    # NULL (never 0) unless every local record reported its tokens — and it
    # is never a percentage and never money.
    estimated_saved_tokens = local_tokens["strict_total"]

    effective_prices = snapshots if snapshot_error is None else {}
    local_cost = _estimate_usage_side(local, effective_prices, "local")
    cloud_cost = _estimate_usage_side(cloud, effective_prices, "cloud")
    avoided = local_cost.total
    reasons = [snapshot_error] if snapshot_error is not None else []
    reasons.extend(local_cost.reasons)
    if avoided is None and estimated_saved_tokens is not None:
        reasons.append(
            "token savings are shown from exact local tokens"
            " (estimated_saved_tokens); the monetary estimate needs a"
            " PriceSnapshot covering every local model")
    reasons.extend(cloud_cost.reasons)

    ratio = None
    if avoided is not None and cloud_cost.total is not None:
        if local_cost.currency != cloud_cost.currency:
            reasons.append("local and cloud estimates span multiple currencies")
        elif avoided + cloud_cost.total > 0:
            ratio = round(avoided / (avoided + cloud_cost.total), 6)
        else:
            reasons.append("zero combined estimated cost — savings ratio unavailable")

    price_versions = local_cost.versions
    return {
        "basis": ("local tokens (exact, as reported) vs cloud tokens; the"
                  " avoided cloud cost is an ESTIMATE derived from the"
                  " effective price table (built-in default catalog + project"
                  " .teamcraft/model_prices.json overrides + registered"
                  " PriceSnapshots) via usage.estimate_cost_microunits —"
                  " never a fixed percentage, never invented;"
                  " estimated_saved_tokens restates the exact reported local"
                  " tokens as an explicit token-savings figure (NULL unless"
                  " the local side is fully known) — never a percentage,"
                  " never a price"),
        "local_records": len(local),
        "cloud_records": len(cloud),
        "locality_unknown_records": unknown_locality,
        "local_tokens": local_tokens,
        "cloud_tokens": cloud_tokens,
        # NULL when the local side is unknown or partial — never 0.
        "estimated_saved_tokens": estimated_saved_tokens,
        "avoided_cloud_cost_microunits": avoided,
        "estimated_cloud_cost_microunits": cloud_cost.total,
        "estimated_saved_ratio": ratio,
        # NULL, never false-as-exact: no figure means nothing to label.
        "estimated": True if avoided is not None else None,
        "currency": local_cost.currency,
        "price_version": (price_versions[0] if len(price_versions) == 1
                          else None),
        "price_versions": price_versions,
        "coverage": {
            "status": ("unavailable" if not local
                       else "partial" if local_cost.missing_tokens
                       else "complete"),
            "records": len(local),
            "missing_token_records": local_cost.missing_tokens,
            "unpriced_records": local_cost.unpriced,
        },
        "reasons": reasons,
        "label": ("estimated — derived from the effective price table;"
                  " never exact, never a fixed percentage"
                  if avoided is not None else
                  "unavailable — " + "; ".join(reasons)),
    }


def _usage_grouping_dto(
    records: list[usage_core.UsageRecord],
) -> dict[str, dict[str, Any]]:
    """Harness/model groupings over the WHOLE filtered record set.

    Each group total reuses the QueryService totals DTO verbatim
    (``_usage_totals_dto``) so the console renders groupings, trend buckets
    and grand totals with ONE contract — a second compact shape here once
    rendered costs as ``undefined`` (M5-05 QA blocker).
    """

    buckets: dict[str, dict[str, list[usage_core.UsageRecord]]] = {
        "by_harness": {}, "by_model": {}, "by_harness_model": {}}
    for record in records:
        harness = _usage_group_label(record.harness)
        model = _usage_group_label(record.model)
        buckets["by_harness"].setdefault(harness, []).append(record)
        buckets["by_model"].setdefault(model, []).append(record)
        buckets["by_harness_model"].setdefault(
            harness + " / " + model, []).append(record)
    return {
        bucket: {
            key: QueryService._usage_totals_dto(
                usage_core.UsageTotals.compute(rows))
            for key, rows in sorted(group.items())}
        for bucket, group in buckets.items()}


def _usage_enrichment(
    service: QueryService, project_id: str, records: list[usage_core.UsageRecord],
) -> dict[str, Any]:
    """Use the exact unpaginated projection that produced the response totals."""
    with _ro_channel(service) as conn:
        snapshots, snapshot_error = _price_snapshots_by_model(conn, project_id)
    return {
        "breakdown": _usage_grouping_dto(records),
        "savings": _usage_savings_dto(records, snapshots, snapshot_error),
        "notes": [
            "by_harness/by_model/by_harness_model group the WHOLE filtered"
            " ledger set (pagination narrows items only); NULL harness/model"
            " stays a visible 'unavailable' group, never dropped",
            "savings.avoided_cloud_cost_microunits is an estimate from the"
            " effective price table (built-in default catalog + project"
            " .teamcraft/model_prices.json overrides + registered"
            " PriceSnapshots) — null with reasons when a local model is"
            " unpriced, tokens are missing, or currencies mix",
            "savings.estimated_saved_ratio is an estimate, never exact: avoided"
            " cost divided by combined avoided and cloud cost, only when both"
            " estimates from the effective price table are complete, in the"
            " same currency, and their sum is positive",
            "savings.estimated_saved_tokens restates the EXACT reported"
            " local-model tokens as an explicit token-savings figure;"
            " null unless the local side is fully known (never 0), never a"
            " percentage, never a price",
        ],
    }


def _project_usage_view(
    service: QueryService, project_id: str, *,
    role: str | None, locality: str | None, precision: str | None,
    since: str | None, until: str | None,
    limit: int | None, offset: int | None,
) -> dict[str, Any]:
    records: list[usage_core.UsageRecord] = []
    payload = service.get_project_usage(
        project_id, role=role, locality=locality, precision=precision,
        _records=records, since=since, until=until, limit=limit, offset=offset)
    enrichment = _usage_enrichment(service, project_id, records)
    payload.setdefault("breakdown", {}).update(enrichment["breakdown"])
    payload["savings"] = enrichment["savings"]
    payload["notes"] = [*payload.get("notes", []), *enrichment["notes"]]
    return payload


def _task_usage_view(
    service: QueryService, task_id: str, *,
    role: str | None, locality: str | None, precision: str | None,
    since: str | None, until: str | None,
) -> dict[str, Any]:
    records: list[usage_core.UsageRecord] = []
    payload = service.get_task_usage(
        task_id, role=role, locality=locality, precision=precision,
        _records=records, since=since, until=until)
    enrichment = _usage_enrichment(service, str(payload["project_id"]), records)
    payload.setdefault("breakdown", {}).update(enrichment["breakdown"])
    payload["savings"] = enrichment["savings"]
    payload["notes"] = [*payload.get("notes", []), *enrichment["notes"]]
    return payload


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


def build_query_router(
    service: QueryService,
    *,
    secret_provider: Callable[[], Iterable[str]] = tuple,
) -> APIRouter:
    """Create the authenticated read-only query router.

    Args:
        service: the single Query Service the whole surface reads through.
        secret_provider: current secret values (session token and any
            rotated predecessors) used to redact response text.
    """

    router = APIRouter(prefix="/api/v1")

    def _secrets() -> tuple[str, ...]:
        try:
            return tuple(secret_provider())
        except Exception:  # pragma: no cover - defensive for providers
            return ()

    def _run(action: Callable[[], Any]) -> Any:
        try:
            payload = action()
        except NotFoundError:
            raise ApiError(404, NOT_FOUND, _NOT_FOUND_MESSAGE) from None
        except ValidationError:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_QUERY_MESSAGE) from None
        except ConflictError:
            # A stored record that no longer re-proves itself (malformed
            # payload or digest mismatch: capability snapshot, usage record,
            # probe event, ...) is a typed integrity conflict.  Map it to a
            # clean 409 here so NO query route can leak it as a 500 — the
            # message stays uniform and never echoes Core text.
            raise ApiError(409, CONFLICT, _CONFLICT_MESSAGE) from None
        except QueryUnavailableError:
            raise ApiError(503, SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE) from None
        except StorageError:
            # Durable evidence that no longer re-proves itself (tampered
            # artifact, broken chain) is a store-integrity failure: the
            # uniform 503 keeps the shape honest without echoing Core text.
            raise ApiError(503, SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE) from None
        except sqlite3.Error:
            # Driver text can embed paths; surface only the uniform shape.
            raise ApiError(503, SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE) from None
        return redact_value(payload, _secrets())

    # -- Projects -------------------------------------------------------------

    @router.get("/projects")
    def list_projects(limit: int | None = None, offset: int | None = None) -> Any:
        return _run(lambda: service.list_projects(limit=limit, offset=offset))

    @router.get("/projects/{project_id}")
    def get_project(project_id: str) -> Any:
        return _run(lambda: service.get_project(project_id))

    @router.get("/projects/{project_id}/snapshot")
    def project_snapshot(project_id: str) -> Any:
        return _run(lambda: service.project_snapshot(project_id))

    @router.get("/projects/{project_id}/milestones")
    def list_project_milestones(project_id: str) -> Any:
        return _run(lambda: service.list_milestones(project_id))

    @router.get("/projects/{project_id}/tasks")
    def list_project_tasks(
        project_id: str,
        status: str | None = None,
        kind: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_tasks(
                project_id, status=status, kind=kind, limit=limit, offset=offset
            )
        )

    @router.get("/projects/{project_id}/ceo")
    def project_ceo(project_id: str) -> Any:
        return _run(lambda: service.get_ceo_view(project_id))

    @router.get("/projects/{project_id}/capabilities")
    def get_project_capabilities(project_id: str) -> Any:
        return _run(lambda: service.get_project_capabilities(project_id))

    # -- Dependency DAG (M6-01) -------------------------------------------------
    #
    # Read-only graph over ``tasks`` + ``task_dependencies`` for the console's
    # DAG view.  Route params/filters are ids and closed-set enum values only;
    # the payload is the same durable edges the per-task dependency route
    # serves, plus derived depth/blocker facts.  There is no write twin: no
    # method here (or anywhere on this router) can add, move or delete an
    # edge, so the UI physically cannot manufacture a cycle.

    @router.get("/projects/{project_id}/dependency-graph")
    def get_project_dependency_graph(
        project_id: str,
        status: str | None = None,
        kind: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.project_dependency_graph(
                project_id, status=status, kind=kind, limit=limit, offset=offset
            )
        )

    # -- Tasks ------------------------------------------------------------------

    @router.get("/tasks/{task_id}")
    def get_task(task_id: str) -> Any:
        return _run(lambda: service.get_task(task_id))

    # -- Usage & cost (M5-05; Lane A5 adds harness/model grouping + savings) --
    #
    # Read-only projections over the durable M5-04 usage ledger.  Filters are
    # closed sets (role/locality/precision) plus timezone-aware ISO time
    # windows; anything unrecognized fails 422 through the uniform handler,
    # and every response passes the same redaction as the rest of the API.
    # The project/task usage payloads additionally carry
    # ``breakdown.by_harness`` / ``by_model`` / ``by_harness_model`` and a
    # ``savings`` block (estimated-only avoided cloud cost, see the helper
    # section above) — never a fixed percentage.

    @router.get("/tasks/{task_id}/usage")
    def get_task_usage(
        task_id: str,
        role: str | None = None,
        locality: str | None = None,
        precision: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> Any:
        return _run(
            lambda: _task_usage_view(
                service, task_id, role=role, locality=locality,
                precision=precision, since=since, until=until,
            )
        )

    @router.get("/projects/{project_id}/usage")
    def get_project_usage(
        project_id: str,
        role: str | None = None,
        locality: str | None = None,
        precision: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: _project_usage_view(
                service, project_id, role=role, locality=locality,
                precision=precision, since=since, until=until,
                limit=limit, offset=offset,
            )
        )

    @router.get("/projects/{project_id}/ceo/usage")
    def get_ceo_usage(
        project_id: str,
        target: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> Any:
        return _run(
            lambda: service.get_ceo_usage(
                project_id, target=target, since=since, until=until)
        )

    @router.get("/tasks/{task_id}/attempts")
    def list_task_attempts(
        task_id: str,
        status: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_attempts(
                task_id, status=status, limit=limit, offset=offset
            )
        )

    @router.get("/tasks/{task_id}/dependencies")
    def list_task_dependencies(task_id: str) -> Any:
        return _run(lambda: service.list_dependencies(task_id))

    @router.get("/tasks/{task_id}/verifications")
    def list_task_verifications(
        task_id: str,
        status: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_verifications(
                task_id=task_id, status=status, limit=limit, offset=offset
            )
        )

    @router.get("/tasks/{task_id}/approvals")
    def list_task_approvals(
        task_id: str,
        decision: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_approvals(
                task_id=task_id, decision=decision, limit=limit, offset=offset
            )
        )

    @router.get("/tasks/{task_id}/recovery-actions")
    def list_task_recovery_actions(
        task_id: str,
        action: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_recovery_actions(
                task_id=task_id, action=action, state=state, limit=limit, offset=offset
            )
        )

    # -- Attempts and Sessions ----------------------------------------------------

    @router.get("/attempts/{attempt_id}")
    def get_attempt(attempt_id: str) -> Any:
        return _run(lambda: service.get_attempt(attempt_id))

    @router.get("/sessions/{session_id}")
    def get_session(session_id: str) -> Any:
        return _run(lambda: service.get_session(session_id))

    # -- Agents / runtime members --------------------------------------------------

    @router.get("/projects/{project_id}/roster")
    def project_roster(project_id: str, limit: int | None = None,
                       offset: int | None = None) -> Any:
        return _run(lambda: service.project_roster(project_id, limit=limit, offset=offset))

    @router.get("/agents")
    def list_agents(limit: int | None = None, offset: int | None = None) -> Any:
        return _run(lambda: service.list_agents(limit=limit, offset=offset))

    @router.get("/agents/{agent_id}")
    def get_agent(agent_id: str) -> Any:
        return _run(lambda: service.get_agent(agent_id))

    @router.get("/members")
    def list_members(limit: int | None = None, offset: int | None = None) -> Any:
        return _run(lambda: service.list_members(limit=limit, offset=offset))

    @router.get("/members/{member_name}")
    def get_member(member_name: str) -> Any:
        return _run(lambda: service.get_member(member_name))

    # -- Events ---------------------------------------------------------------------

    @router.get("/events")
    def list_events(
        project_id: str | None = None,
        task_id: str | None = None,
        attempt_id: str | None = None,
        kind: str | None = None,
        after_seq: int | None = None,
        newest_first: bool = False,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_events(
                project_id=project_id,
                task_id=task_id,
                attempt_id=attempt_id,
                kind=kind,
                after_seq=after_seq,
                newest_first=newest_first,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/events/{event_id}")
    def get_event(event_id: str) -> Any:
        return _run(lambda: service.get_event(event_id))

    # -- Wakes ------------------------------------------------------------------------

    @router.get("/wakes")
    def list_wakes(
        project_id: str,
        target: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_wakes(
                project_id, target=target, state=state, limit=limit, offset=offset
            )
        )

    @router.get("/wakes/{wake_id}")
    def get_wake(wake_id: str) -> Any:
        return _run(lambda: service.get_wake(wake_id))

    @router.get("/wakes/{wake_id}/events")
    def list_wake_events(wake_id: str) -> Any:
        return _run(lambda: service.list_wake_events(wake_id))

    @router.get("/wake-cursors/{project_id}")
    def get_wake_cursor(project_id: str, target: str | None = None) -> Any:
        return _run(lambda: service.get_wake_cursor(project_id, target=target))

    # -- Approvals ----------------------------------------------------------------------

    @router.get("/approvals")
    def list_approvals(
        project_id: str | None = None,
        task_id: str | None = None,
        decision: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_approvals(
                project_id=project_id,
                task_id=task_id,
                decision=decision,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/approvals/{approval_id}")
    def get_approval(approval_id: str) -> Any:
        return _run(lambda: service.get_approval(approval_id))

    # -- Recovery records ---------------------------------------------------------------

    @router.get("/recovery-actions")
    def list_recovery_actions(
        project_id: str | None = None,
        task_id: str | None = None,
        action: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_recovery_actions(
                project_id=project_id,
                task_id=task_id,
                action=action,
                state=state,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/recovery-actions/{command_id}")
    def get_recovery_action(command_id: str) -> Any:
        return _run(lambda: service.get_recovery_action(command_id))

    # -- Verifications ---------------------------------------------------------------------

    @router.get("/verifications")
    def list_verifications(
        project_id: str | None = None,
        task_id: str | None = None,
        attempt_id: str | None = None,
        status: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_verifications(
                project_id=project_id,
                task_id=task_id,
                attempt_id=attempt_id,
                status=status,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/verifications/{verification_id}")
    def get_verification(verification_id: str) -> Any:
        return _run(lambda: service.get_verification(verification_id))

    @router.get("/verification-configs")
    def list_verification_configs(
        project_id: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        return _run(
            lambda: service.list_verification_configs(
                project_id=project_id, limit=limit, offset=offset
            )
        )

    # -- M4-04 local-only delivery evidence ------------------------------------------
    #
    # Read-only views over :mod:`teamcraft.delivery` durable records.  Route
    # params are opaque ids only: no path, argv, or shell fragment can be
    # expressed through them, and the underlying readers/verifiers run with the
    # Core audited Git runner (local plumbing verbs only) when ``live_git``
    # is requested; default currency checks are pure durable-row reads.

    @router.get("/tasks/{task_id}/delivery")
    def get_task_delivery(
        task_id: str,
        live_git: bool = False,
        limit: int | None = None,
        offset: int | None = None,
    ) -> Any:
        limit, offset = _delivery_page_params(limit, offset)
        return _run(
            lambda: _task_delivery(
                service, task_id, live_git=live_git, limit=limit, offset=offset)
        )

    @router.get("/attempts/{attempt_id}/delivery")
    def get_attempt_delivery(
        attempt_id: str, live_git: bool = False,
    ) -> Any:
        return _run(
            lambda: _attempt_delivery(service, attempt_id, live_git=live_git)
        )

    @router.get("/ship-evidence/{ship_evidence_id}")
    def get_ship_evidence(ship_evidence_id: str) -> Any:
        return _run(lambda: _ship_evidence(service, ship_evidence_id))

    @router.get("/ship-evidence/{ship_evidence_id}/diff")
    def get_ship_evidence_diff(ship_evidence_id: str) -> Any:
        return _run(lambda: _ship_diff(service, ship_evidence_id))

    return router
