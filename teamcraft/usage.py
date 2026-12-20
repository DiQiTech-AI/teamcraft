"""M5-04 usage data and price provenance (M0 review 9.5 M5-04; PLAN §7.2/FR-018).

Durable usage accounting for the three actor roles — CEO, Worker, Verifier —
as an append-only projection over the existing event store (the same
no-new-table pattern M5-01 used for capability snapshots).  Every recorded
fact is bound to its source and precision so later views (M5-05) and
experiments (M5-06) can distinguish three states the roadmap refuses to
conflate:

* **exact** — a quantity the harness/report actually reported;
* **estimated** — a derived figure, always labelled as such, never silently
  promoted to exact;
* **unavailable** — a quantity nobody reported; it stays NULL in storage and
  in every total.  Unknown is never zero, never free, never "good enough"
  (FR-018, the same discipline :mod:`teamcraft.escalation` applies to
  budgets).

Price provenance: a usage record carries ``currency`` and ``price_version``
only when the source supplied them, and a versioned :class:`PriceSnapshot`
can be recorded and referenced.  This module never invents a price: cost
totals aggregate only costs that were reported, grouped by currency and
price version so every number stays traceable; the single optional
derivation (:func:`estimate_cost_microunits`) requires a registered price
version, refuses whenever any input is missing, and its result is forever
labelled ``estimated``.

Public contract pinned by ``tests/test_usage_m504.py``:

* roles are exactly ``ceo`` / ``worker`` / ``verifier`` (filterable);
* locality is ``local`` / ``cloud`` / NULL (filterable, unknown stays NULL);
* token quantities (input/output/cache), response/Wake counts, elapsed time,
  cost, currency and price version are nullable and NULL-preserving;
* a record with no known token quantity must declare precision
  ``unavailable``; a known quantity must declare ``exact`` or ``estimated``;
* a reported cost keeps its currency when the source supplied one; without
  it the cost is still stored but buckets under
  :data:`UNATTRIBUTED_CURRENCY` and counts as a traceability gap — never
  attributed to an assumed currency and never dropped;
* writes are idempotent on the record digest and collide loudly when the
  same identity names different facts;
* totals report ``known_sum`` plus the count of NULL contributors, and a
  strict total is NULL unless every contributor was known — a sum over
  partial data is never presented as complete;
* mixing currencies in one strict cost total yields NULL, never a silent
  conversion; costs lacking a price version are counted as a traceability
  gap rather than dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import escalation, events, storage
from .clock import Clock, SystemClock
from .errors import ConflictError, NotFoundError, StorageError, ValidationError
from .ids import require_entity_id

#: One durable usage record per append.
USAGE_EVENT = "usage.recorded"
#: One registered versioned price snapshot per append.
PRICE_SNAPSHOT_EVENT = "usage.price_snapshot"

#: The three audited roles (roadmap: record CEO, Worker, Verifier separately).
USAGE_ROLES = frozenset({"ceo", "worker", "verifier"})
#: exact = reported by the source; estimated = derived (labelled forever);
#: unavailable = nothing was reported (all token quantities NULL).
PRECISION_STATES = frozenset({"exact", "estimated", "unavailable"})
#: Locality mirrors escalation.LOCALITIES but is nullable (unknown).
USAGE_LOCALITIES = frozenset({"local", "cloud"})
#: Rate keys of a price snapshot: microunits per million tokens, nullable.
PRICE_RATE_KEYS = frozenset({"input", "output", "cache"})

#: Token quantities covered by the precision label.  ``total_tokens`` exists
#: because the WorkerReport wire schema carries it (input/output are absent
#: there); it is always cross-checked against the known parts.
_TOKEN_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cache_tokens")
#: Every nullable quantitative dimension carried by a usage record.
USAGE_DIMENSIONS = (
    "input_tokens", "output_tokens", "total_tokens", "cache_tokens",
    "response_count", "wake_count", "elapsed_ms", "cost_microunits",
)
#: Bucket key for reported costs that arrived WITHOUT a currency.  They are
#: kept (dropping money would be its own falsification) but can never merge
#: into a real-currency total.
UNATTRIBUTED_CURRENCY = "UNATTRIBUTED"

#: Wake states that represent a delivered-or-possibly-delivered CEO
#: attention event (mirrors wake.py's budget-consuming states; duplicated
#: small and local so this module never imports the wake machinery).
_CONSUMING_WAKE_STATES = ("sending", "submitted", "acknowledged", "processed",
                         "unknown")

_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}\Z")
_SAFE_PRICE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:-]{0,127}\Z")
_CURRENCY = re.compile(r"[A-Z]{3}\Z")
_SECRET_TEXT = re.compile(
    r"\bBearer\s+\S+|\bbearer[-_][A-Za-z0-9_-]+|\bsk-[A-Za-z0-9_-]{8,}",
    re.I)
# Whole-word credential markers only: usage payloads legitimately carry
# ``input_tokens``-style keys, which are quantities, not credentials.
_SECRET_KEY = re.compile(
    r"\b(?:api[_-]?key|apikey|authorization|bearer|password|secret|token)\b",
    re.I)

#: Sources that bill directly and therefore attest their own cost figures.
_DIRECT_BILLING_SOURCES = frozenset({"provider_billing", "usage_api"})

#: Source for usage collected from a harness CLI's own durable session
#: ledger (codex rollout JSONL etc.; see :mod:`teamcraft.harness_usage`).
#: For a cloud Attempt this collector is the authoritative token source.
HARNESS_SESSION_LEDGER_SOURCE = "harness_session_ledger"

#: Dedup policy (cloud Attempts): the collector is authoritative, so a
#: worker's SELF-REPORTED usage for the same Attempt is demoted to advisory
#: and must never enter a strict total.  Sources listed here produce
#: advisory-only records (split via
#: :func:`teamcraft.harness_usage.split_strict_advisory`); every other
#: source (collector, billing, durable ledgers) stays strict.
ADVISORY_USAGE_SOURCES = frozenset({"worker_report"})


def _now(clock: Clock | None) -> datetime:
    source = clock if clock is not None else SystemClock()
    return source.now().astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_time(value: str, field_name: str) -> datetime:
    try:
        normalized = (
            value[:-1] + "+00:00"
            if isinstance(value, str) and value.endswith("Z")
            else value
        )
        parsed = datetime.fromisoformat(normalized)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValidationError(f"{field_name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _nullable_int(value: Any, name: str) -> int | None:
    """Null-aware non-negative integer: NULL stays NULL, never becomes 0."""

    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValidationError(f"{name} must be a non-negative integer or null")
    return value


def _safe_name(value: Any, name: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not _SAFE_NAME.fullmatch(value):
        raise ValidationError(f"{name} must be a bounded safe identifier")
    return value


def _reject_secrets(value: Any, path: str = "payload") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValidationError(f"{path} contains a forbidden credential-shaped field")
            _reject_secrets(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]")
    elif isinstance(value, str) and _SECRET_TEXT.search(value):
        raise ValidationError(f"{path} contains credential-shaped text")


# ---------------------------------------------------------------------------
# Usage records
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageRecord:
    """One actor-role's usage facts for one unit of work, NULL-preserving.

    ``role`` separates CEO from Worker and Verifier (roadmap 9.5 M5-04).
    Every quantity is nullable; NULL means *nobody reported it* and is
    distinct from an explicitly reported zero.  ``precision`` labels the
    token quantities as reported (``exact``), derived (``estimated``), or
    missing (``unavailable``); it is validated against the quantities so a
    record cannot claim exactness for numbers it does not have.
    """

    role: str
    source: str
    precision: str
    harness: str | None = None
    provider: str | None = None
    model: str | None = None
    locality: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cache_tokens: int | None = None
    response_count: int | None = None
    wake_count: int | None = None
    elapsed_ms: int | None = None
    cost_microunits: int | None = None
    currency: str | None = None
    price_version: str | None = None
    task_id: str | None = None
    attempt_id: str | None = None
    recorded_at: str = ""

    def __post_init__(self) -> None:
        if self.role not in USAGE_ROLES:
            raise ValidationError("usage role must be ceo, worker, or verifier")
        _safe_name(self.source, "source")
        if self.precision not in PRECISION_STATES:
            raise ValidationError(
                "usage precision must be exact, estimated, or unavailable")
        _safe_name(self.harness, "harness", optional=True)
        _safe_name(self.provider, "provider", optional=True)
        _safe_name(self.model, "model", optional=True)
        if self.locality is not None and self.locality not in USAGE_LOCALITIES:
            raise ValidationError("usage locality must be local, cloud, or null")
        for name in USAGE_DIMENSIONS:
            _nullable_int(getattr(self, name), f"usage.{name}")
        # A reported cost without a currency is stored, never silently
        # attributed to (or dropped for) some assumed currency; totals expose
        # it under UNATTRIBUTED_CURRENCY as a traceability gap.
        if self.currency is not None and not _CURRENCY.fullmatch(self.currency):
            raise ValidationError("currency must be an ISO-4217 uppercase code or null")
        if self.price_version is not None \
                and not _SAFE_PRICE_VERSION.fullmatch(self.price_version):
            raise ValidationError("price_version must be a bounded safe identifier or null")
        # total_tokens is audit evidence, never a substitute for missing
        # directional parts — and a total below its known parts is a loud
        # contradiction, mirroring escalation.TokenUsage.
        if self.total_tokens is not None \
                and (self.input_tokens or 0) + (self.output_tokens or 0) \
                > self.total_tokens:
            raise ValidationError("usage.total_tokens contradicts known parts")
        known = any(getattr(self, name) is not None for name in _TOKEN_FIELDS)
        if self.precision == "unavailable" and known:
            raise ValidationError(
                "precision unavailable contradicts known token quantities")
        if self.precision != "unavailable" and not known:
            raise ValidationError(
                f"precision {self.precision} requires at least one known"
                " token quantity; report unavailable instead")
        # Exact cost from a non-billing source without a price version is
        # still storable (the source attests it), and totals surface it as an
        # unpriced-provenance gap rather than rejecting the count facts.
        if not self.recorded_at:
            raise ValidationError("recorded_at is required")
        _parse_time(self.recorded_at, "recorded_at")
        if self.task_id is not None:
            require_entity_id(self.task_id)
        if self.attempt_id is not None:
            require_entity_id(self.attempt_id)
        _reject_secrets(self.payload())

    @property
    def source_attests_cost(self) -> bool:
        """Whether the source bills directly and so attests its own figures."""

        return self.source in _DIRECT_BILLING_SOURCES

    @property
    def cost_unattributed(self) -> bool:
        """True when a cost was reported but no currency came with it."""

        return self.cost_microunits is not None and self.currency is None

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "role": self.role,
            "source": self.source,
            "precision": self.precision,
            "harness": self.harness,
            "provider": self.provider,
            "model": self.model,
            "locality": self.locality,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cache_tokens": self.cache_tokens,
            "response_count": self.response_count,
            "wake_count": self.wake_count,
            "elapsed_ms": self.elapsed_ms,
            "cost_microunits": self.cost_microunits,
            "currency": self.currency,
            "price_version": self.price_version,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "recorded_at": self.recorded_at,
        }

    @property
    def record_digest(self) -> str:
        return _digest(self.payload())

    @property
    def usage_id(self) -> str:
        """Stable identity: the same facts replay to the same id."""

        return "usage-" + self.record_digest[:40]

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "UsageRecord":
        try:
            record = cls(
                role=str(value["role"]),
                source=str(value["source"]),
                precision=str(value["precision"]),
                harness=None if value.get("harness") is None else str(value["harness"]),
                provider=None if value.get("provider") is None else str(value["provider"]),
                model=None if value.get("model") is None else str(value["model"]),
                locality=None if value.get("locality") is None else str(value["locality"]),
                input_tokens=value.get("input_tokens"),
                output_tokens=value.get("output_tokens"),
                total_tokens=value.get("total_tokens"),
                cache_tokens=value.get("cache_tokens"),
                response_count=value.get("response_count"),
                wake_count=value.get("wake_count"),
                elapsed_ms=value.get("elapsed_ms"),
                cost_microunits=value.get("cost_microunits"),
                currency=None if value.get("currency") is None else str(value["currency"]),
                price_version=None if value.get("price_version") is None else str(value["price_version"]),
                task_id=None if value.get("task_id") is None else str(value["task_id"]),
                attempt_id=None if value.get("attempt_id") is None else str(value["attempt_id"]),
                recorded_at=str(value["recorded_at"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError("malformed usage record payload") from exc
        return record


# ---------------------------------------------------------------------------
# Price snapshots (provenance for any price later attached to usage)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PriceSnapshot:
    """A versioned, source-attributed price list for one model.

    Rates are microunits per million tokens and individually nullable: a
    rate nobody published stays NULL and blocks the derivations that need
    it, rather than defaulting to zero.
    """

    model: str
    currency: str
    price_version: str
    rates: Mapping[str, int | None] = field(default_factory=dict)
    source: str = ""
    observed_at: str = ""

    def __post_init__(self) -> None:
        _safe_name(self.model, "model")
        if not _CURRENCY.fullmatch(self.currency or ""):
            raise ValidationError("currency must be an ISO-4217 uppercase code")
        if not _SAFE_PRICE_VERSION.fullmatch(self.price_version or ""):
            raise ValidationError("price_version must be a bounded safe identifier")
        _safe_name(self.source, "source")
        if set(self.rates) != set(PRICE_RATE_KEYS):
            raise ValidationError("rates must cover exactly input, output, cache")
        for key in sorted(PRICE_RATE_KEYS):
            _nullable_int(self.rates[key], f"rates.{key}")
        if not self.observed_at:
            raise ValidationError("observed_at is required")
        _parse_time(self.observed_at, "observed_at")
        _reject_secrets(self.payload())

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "model": self.model,
            "currency": self.currency,
            "price_version": self.price_version,
            "rates": {key: self.rates[key] for key in sorted(PRICE_RATE_KEYS)},
            "source": self.source,
            "observed_at": self.observed_at,
        }

    @property
    def snapshot_digest(self) -> str:
        return _digest(self.payload())

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "PriceSnapshot":
        try:
            return cls(
                model=str(value["model"]),
                currency=str(value["currency"]),
                price_version=str(value["price_version"]),
                rates={key: value["rates"].get(key) for key in PRICE_RATE_KEYS},
                source=str(value["source"]),
                observed_at=str(value["observed_at"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError("malformed price snapshot payload") from exc


# ---------------------------------------------------------------------------
# Totals — auditable, null-aware, no invented money
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DimensionTotal:
    """One quantity summed over a record set WITHOUT substituting NULLs.

    ``known_sum`` adds only reported values (None when nothing was known —
    NOT zero); ``unknown_count`` exposes how many contributors were NULL.
    ``strict_total`` is the auditable answer: None whenever any contributor
    was unknown, so a partial sum is never presented as a complete one.
    """

    known_sum: int | None
    known_count: int
    unknown_count: int

    @property
    def complete(self) -> bool:
        """True only when at least one record contributed and none was NULL."""

        return self.unknown_count == 0 and self.known_count > 0

    @property
    def available(self) -> bool:
        """False when the dimension was NULL in every record (unavailable)."""

        return self.known_count > 0

    @property
    def strict_total(self) -> int | None:
        return self.known_sum if self.complete else None

    def payload(self) -> dict[str, Any]:
        return {
            "known_sum": self.known_sum,
            "known_count": self.known_count,
            "unknown_count": self.unknown_count,
            "available": self.available,
            "complete": self.complete,
            "strict_total": self.strict_total,
        }


@dataclass(frozen=True)
class UsageTotals:
    """Aggregate over a filtered record set, keeping every gap visible."""

    record_count: int
    exact_count: int
    estimated_count: int
    unavailable_count: int
    dimensions: Mapping[str, DimensionTotal]
    #: Reported costs grouped by currency; costs without a currency collect
    #: under :data:`UNATTRIBUTED_CURRENCY` and never merge into a real-
    #: currency total.  ``price_versions`` lists exactly which registered
    #: versions contributed to attributed costs.
    cost_by_currency: Mapping[str, DimensionTotal]
    price_versions: tuple[str, ...]
    #: Reported costs that arrived without a currency (attribution gap).
    unattributed_cost_count: int
    #: Reported costs that arrived without a price version (traceability gap).
    missing_price_version_cost_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "dimensions", dict(self.dimensions))
        object.__setattr__(self, "cost_by_currency", dict(self.cost_by_currency))

    @property
    def mixed_currencies(self) -> bool:
        """More than one real currency contributed (unattributed excluded —
        it is a gap, never a currency)."""

        return len([key for key in self.cost_by_currency
                    if key != UNATTRIBUTED_CURRENCY]) > 1

    @property
    def has_traceability_gap(self) -> bool:
        return (self.unattributed_cost_count > 0
                or self.missing_price_version_cost_count > 0)

    def dimension(self, name: str) -> DimensionTotal:
        if name not in USAGE_DIMENSIONS:
            raise ValidationError(f"unknown usage dimension: {name}")
        return self.dimensions[name]

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "record_count": self.record_count,
            "exact_count": self.exact_count,
            "estimated_count": self.estimated_count,
            "unavailable_count": self.unavailable_count,
            "dimensions": {name: total.payload()
                          for name, total in self.dimensions.items()},
            "cost_by_currency": {currency: total.payload()
                                for currency, total in self.cost_by_currency.items()},
            "price_versions": list(self.price_versions),
            "unattributed_cost_count": self.unattributed_cost_count,
            "missing_price_version_cost_count": self.missing_price_version_cost_count,
            "mixed_currencies": self.mixed_currencies,
            "has_traceability_gap": self.has_traceability_gap,
        }

    @classmethod
    def compute(cls, records: tuple[UsageRecord, ...] | list[UsageRecord]) -> "UsageTotals":
        rows = list(records)
        dimensions: dict[str, DimensionTotal] = {}
        for name in USAGE_DIMENSIONS:
            known = [getattr(record, name) for record in rows
                     if getattr(record, name) is not None]
            dimensions[name] = DimensionTotal(
                known_sum=sum(known) if known else None,
                known_count=len(known),
                unknown_count=len(rows) - len(known),
            )
        cost_by_currency: dict[str, list[int]] = {}
        versions: set[str] = set()
        unattributed = 0
        missing_version = 0
        for record in rows:
            if record.cost_microunits is None:
                continue
            key = record.currency or UNATTRIBUTED_CURRENCY
            cost_by_currency.setdefault(key, []).append(record.cost_microunits)
            if record.currency is None:
                unattributed += 1
            if record.price_version is None:
                missing_version += 1
            else:
                versions.add(record.price_version)
        costs: dict[str, DimensionTotal] = {}
        for currency, amounts in cost_by_currency.items():
            costs[currency] = DimensionTotal(
                known_sum=sum(amounts), known_count=len(amounts),
                unknown_count=0)
        return cls(
            record_count=len(rows),
            exact_count=sum(1 for r in rows if r.precision == "exact"),
            estimated_count=sum(1 for r in rows if r.precision == "estimated"),
            unavailable_count=sum(1 for r in rows if r.precision == "unavailable"),
            dimensions=dimensions,
            cost_by_currency=costs,
            price_versions=tuple(sorted(versions)),
            unattributed_cost_count=unattributed,
            missing_price_version_cost_count=missing_version,
        )


# ---------------------------------------------------------------------------
# Persistence (append-only projection over the event store)
# ---------------------------------------------------------------------------

def _require_project(conn: storage.TeamCraftConnection, project_id: str) -> None:
    if conn.execute("SELECT 1 FROM projects WHERE id = ?",
                   (require_entity_id(project_id),)).fetchone() is None:
        raise NotFoundError(f"project not found: {project_id}")


def _require_bindings(conn: storage.TeamCraftConnection, project_id: str,
                      record: UsageRecord) -> None:
    """Task/Attempt references on a record must exist and be nested correctly."""

    if record.task_id is not None:
        row = conn.execute("SELECT project_id FROM tasks WHERE id = ?",
                          (record.task_id,)).fetchone()
        if row is None or str(row[0]) != project_id:
            raise NotFoundError(f"task not found in project: {record.task_id}")
    if record.attempt_id is not None:
        row = conn.execute(
            "SELECT t.project_id FROM attempts a JOIN tasks t ON t.id = a.task_id"
            " WHERE a.id = ?", (record.attempt_id,)).fetchone()
        if row is None or str(row[0]) != project_id:
            raise NotFoundError(f"attempt not found in project: {record.attempt_id}")
        if record.task_id is not None and record.attempt_id is not None:
            owner = conn.execute("SELECT task_id FROM attempts WHERE id = ?",
                                (record.attempt_id,)).fetchone()
            if str(owner[0]) != record.task_id:
                raise ValidationError("attempt_id does not belong to task_id")


def record_usage(conn: storage.TeamCraftConnection, project_id: str,
                 record: UsageRecord) -> events.Event:
    """Durably append one usage record; identical facts replay idempotently.

    The event id is derived from the record digest, so the same facts can be
    submitted repeatedly with no duplicates, while a *different* record under
    the same identity (same task/attempt/role locality reinterpretation) is a
    new digest and a new event — and any manual id collision fails closed.
    """

    return _append_usage(conn, project_id, record)


def _append_usage(conn: storage.TeamCraftConnection, project_id: str,
                  record: UsageRecord, *, audit: dict[str, str] | None = None
                  ) -> events.Event:
    _require_project(conn, project_id)
    _require_bindings(conn, project_id, record)
    payload = {"schema_version": 1, "usage_id": record.usage_id,
               "record": record.payload(), "record_digest": record.record_digest}
    if audit is not None:
        payload["audit"] = audit
    _reject_secrets(payload)
    try:
        event, _inserted = events.append_event_idempotent(
            conn, USAGE_EVENT, project_id=project_id,
            task_id=record.task_id, attempt_id=record.attempt_id,
            payload_json=_canonical(payload),
            event_id="evt-usage-" + record.record_digest[:40])
    except StorageError as exc:
        raise ConflictError(
            f"usage identity {record.usage_id} already names different facts"
        ) from exc
    return event


def _baseline_audit(actor: str, reason: str) -> dict[str, str]:
    from . import providers

    for name, value, limit in (("actor", actor, 128), ("reason", reason, 1024)):
        if (not isinstance(value, str) or not value.strip()
                or len(value) > limit or not value.isprintable()):
            raise ValidationError(f"invalid baseline {name}")
        providers._reject_secrets(value)
        _reject_secrets(value)
    return {"actor": actor.strip(), "reason": reason.strip()}


def record_zero_baseline(conn: storage.TeamCraftConnection, project_id: str,
                         task_id: str, *, actor: str = "system",
                         reason: str = "initial task baseline",
                         clock: Clock | None = None) -> dict[str, Any]:
    """Declare known zero spend before any Attempt. Replay preserves the first audit."""
    require_entity_id(task_id)
    audit = _baseline_audit(actor, reason)
    # Version the zero-spend rule itself. No model rate or provider bill applies.
    record = UsageRecord(
        role="worker", source="budget_baseline", precision="exact",
        input_tokens=0, output_tokens=0, total_tokens=0, cache_tokens=0,
        cost_microunits=0, currency="USD", price_version="zero-baseline-v1",
        task_id=task_id, recorded_at=_iso(_now(clock)))
    with nullcontext() if conn.in_transaction else storage.transaction(conn):
        _require_project(conn, project_id)
        _require_bindings(conn, project_id, record)
        if conn.execute("SELECT 1 FROM attempts WHERE task_id=? LIMIT 1",
                        (task_id,)).fetchone():
            raise ConflictError("task already has an Attempt")
        # Strict projections use the payload binding. Check the event envelope
        # too, so inconsistent history cannot make a task look unused.
        baseline_id = None
        rows = conn.execute(
            "SELECT event_id, payload_json, task_id, attempt_id FROM events "
            "WHERE project_id=? AND kind=?", (project_id, USAGE_EVENT))
        for event_id, raw, owner, attempt in rows:
            existing = decode_usage_event(raw)
            if task_id not in (owner, existing.task_id):
                continue
            payload = json.loads(raw)
            stored_audit = payload.get("audit")
            if (baseline_id is not None or owner != task_id or attempt is not None
                    or existing != replace(record, recorded_at=existing.recorded_at)
                    or event_id != "evt-usage-" + existing.record_digest[:40]
                    or payload.get("usage_id") != existing.usage_id
                    or not isinstance(stored_audit, dict)
                    or set(stored_audit) != {"actor", "reason"}):
                raise ConflictError("task already has usage")
            _baseline_audit(**stored_audit)
            record = existing
            baseline_id = event_id
        replayed = baseline_id is not None
        if not replayed:
            baseline_id = _append_usage(conn, project_id, record, audit=audit).event_id
        return {"task_id": task_id, "usage_id": record.usage_id,
                "event_id": baseline_id, "recorded_at": record.recorded_at,
                "status": "budget_baseline", "replayed": replayed}


def record_price_snapshot(conn: storage.TeamCraftConnection, project_id: str,
                          snapshot: PriceSnapshot) -> events.Event:
    """Register a versioned price list; replays of the same list are no-ops."""

    _require_project(conn, project_id)
    payload = {"schema_version": 1, "snapshot": snapshot.payload(),
               "snapshot_digest": snapshot.snapshot_digest}
    _reject_secrets(payload)
    try:
        event, _inserted = events.append_event_idempotent(
            conn, PRICE_SNAPSHOT_EVENT, project_id=project_id,
            payload_json=_canonical(payload),
            event_id="evt-price-" + snapshot.snapshot_digest[:40])
    except StorageError as exc:
        raise ConflictError("price snapshot identity collision") from exc
    return event


def decode_usage_event(payload_json: str) -> UsageRecord:
    try:
        payload = json.loads(str(payload_json))
        record = UsageRecord.from_payload(payload["record"])
    except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as exc:
        raise ConflictError("stored usage record is malformed") from exc
    if payload.get("record_digest") != record.record_digest:
        raise ConflictError("stored usage record digest mismatch")
    return record


def _decode_usage_event_or_none(payload_json: str) -> UsageRecord | None:
    """Decode one stored record; ``None`` when it cannot be trusted.

    Read projections use this to degrade single corrupt ledger records
    (broken JSON, structurally invalid payload, digest mismatch) instead of
    failing the whole listing.  The strict :func:`decode_usage_event` keeps
    raising :class:`ConflictError` for callers that must fail closed
    (budget aggregation, experiment evidence chains).
    """

    try:
        return decode_usage_event(payload_json)
    except ConflictError:
        return None


def _select_usage_rows(conn: storage.TeamCraftConnection, project_id: str, *,
                       role: str | None, locality: str | None,
                       precision: str | None,
                       task_id: str | None) -> list[Any]:
    """Validate the listing filters and select candidate ledger rows.

    Oldest first (append order = the ledger's own order).  Raises the same
    ``ValidationError``s the strict listing contract has always raised.
    """

    _require_project(conn, project_id)
    if role is not None and role not in USAGE_ROLES:
        raise ValidationError("role filter must be ceo, worker, or verifier")
    if locality is not None and locality not in USAGE_LOCALITIES:
        raise ValidationError("locality filter must be local or cloud")
    if precision is not None and precision not in PRECISION_STATES:
        raise ValidationError("precision filter must be exact, estimated, or unavailable")
    if task_id is not None:
        require_entity_id(task_id)
    return conn.execute(
        "SELECT payload_json FROM events WHERE project_id = ? AND kind = ?"
        " ORDER BY seq ASC", (project_id, USAGE_EVENT)).fetchall()


def _record_matches(record: UsageRecord, *, role: str | None,
                    locality: str | None, precision: str | None,
                    task_id: str | None) -> bool:
    """Whether one decoded record passes the listing filters."""

    if role is not None and record.role != role:
        return False
    if locality is not None and record.locality != locality:
        return False
    if precision is not None and record.precision != precision:
        return False
    if task_id is not None and record.task_id != task_id:
        return False
    return True


def list_usage(conn: storage.TeamCraftConnection, project_id: str, *,
               role: str | None = None, locality: str | None = None,
               precision: str | None = None,
               task_id: str | None = None) -> tuple[UsageRecord, ...]:
    """All durable usage records for a project, oldest first, filterable.

    Filters implement the roadmap's screening requirements (CEO vs Worker vs
    Verifier, local vs cloud, exact vs estimated).  Passing ``role``/
    ``locality``/``precision`` narrows the set; ``locality=None`` means "all
    localities, including records whose locality is unknown" — unknown is a
    value, never an exclusion or an assumption.

    Strict read: ONE corrupt ledger record raises ``ConflictError`` — the
    fail-closed posture budget/aggregation callers rely on.  Read
    projections that must keep serving degrade via
    :func:`list_usage_lenient` instead.
    """

    rows = _select_usage_rows(conn, project_id, role=role, locality=locality,
                              precision=precision, task_id=task_id)
    records: list[UsageRecord] = []
    for row in rows:
        record = decode_usage_event(str(row[0]))
        if _record_matches(record, role=role, locality=locality,
                           precision=precision, task_id=task_id):
            records.append(record)
    return tuple(records)


def list_usage_lenient(conn: storage.TeamCraftConnection, project_id: str, *,
                       role: str | None = None, locality: str | None = None,
                       precision: str | None = None,
                       task_id: str | None = None
                       ) -> tuple[tuple[UsageRecord, ...], int]:
    """Same filters as :func:`list_usage`, but corrupt records degrade.

    Returns ``(records, corrupt_records)``: every stored row that decodes
    AND matches the filters, plus the count of rows that failed decoding
    (broken JSON, structurally invalid payload, or digest mismatch) and
    were SKIPPED.  A corrupt row cannot be trusted with ANY field —
    including the filter fields — so it is counted no matter which filters
    were applied: the count is honest about the whole ledger scan, never
    about a filter-qualified subset.
    """

    rows = _select_usage_rows(conn, project_id, role=role, locality=locality,
                              precision=precision, task_id=task_id)
    records: list[UsageRecord] = []
    corrupt = 0
    for row in rows:
        record = _decode_usage_event_or_none(str(row[0]))
        if record is None:
            corrupt += 1
            continue
        if _record_matches(record, role=role, locality=locality,
                           precision=precision, task_id=task_id):
            records.append(record)
    return tuple(records), corrupt


def get_usage(conn: storage.TeamCraftConnection, project_id: str,
              usage_id: str) -> UsageRecord:
    """Fetch one durable usage record by its digest-derived id.

    Corrupt ledger rows encountered during the scan are SKIPPED, not
    raised: one damaged row must not hide every intact record behind it.
    A requested record that is itself corrupt (or simply missing) surfaces
    as ``NotFoundError`` — never as an untyped failure.
    """

    require_entity_id(usage_id)
    rows = conn.execute(
        "SELECT payload_json FROM events WHERE project_id = ? AND kind = ?"
        " ORDER BY seq ASC", (project_id, USAGE_EVENT)).fetchall()
    for row in rows:
        record = _decode_usage_event_or_none(str(row[0]))
        if record is not None and record.usage_id == usage_id:
            return record
    raise NotFoundError(f"usage record not found: {usage_id}")


def usage_totals(conn: storage.TeamCraftConnection, project_id: str, *,
                 role: str | None = None, locality: str | None = None,
                 task_id: str | None = None) -> UsageTotals:
    """Auditable totals over the durable records matching the filters."""

    return UsageTotals.compute(list_usage(
        conn, project_id, role=role, locality=locality, task_id=task_id))


def latest_price_snapshots(conn: storage.TeamCraftConnection,
                          project_id: str) -> tuple[PriceSnapshot, ...]:
    """Newest registered snapshot per (model, currency, price version)."""

    _require_project(conn, project_id)
    rows = conn.execute(
        "SELECT payload_json FROM events WHERE project_id = ? AND kind = ?"
        " ORDER BY seq DESC", (project_id, PRICE_SNAPSHOT_EVENT)).fetchall()
    latest: dict[tuple[str, str, str], PriceSnapshot] = {}
    for row in rows:
        try:
            snapshot = PriceSnapshot.from_payload(
                json.loads(str(row[0]))["snapshot"])
        except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as exc:
            raise ConflictError("stored price snapshot is malformed") from exc
        latest.setdefault(
            (snapshot.model, snapshot.currency, snapshot.price_version), snapshot)
    return tuple(latest[key] for key in sorted(latest))


def latest_price_snapshot(conn: storage.TeamCraftConnection, project_id: str,
                          model: str, *, currency: str | None = None
                          ) -> PriceSnapshot | None:
    """Newest observed snapshot for ``model`` (optionally pinned to one
    currency), or None when no price was ever registered.  None means
    *unavailable* — callers must not substitute a price of their own."""

    candidates = [snapshot for snapshot in latest_price_snapshots(conn, project_id)
                  if snapshot.model == model
                  and (currency is None or snapshot.currency == currency)]
    if not candidates:
        return None
    return max(candidates, key=lambda s: (_parse_time(s.observed_at, "observed_at"),
                                         s.price_version))


def estimate_cost_microunits(record: UsageRecord, snapshot: PriceSnapshot
                             ) -> int | None:
    """Conservative estimated cost for one record under one price version.

    Returns an *estimate* (never claimed exact), or None whenever anything
    required is missing — a missing rate, a missing usage quantity, a model
    or currency mismatch, or a record that already carries an exact reported
    cost (a bill always beats a derivation).  Partial usage is refused
    outright: estimating from known dimensions only would understate the true
    spend and pass off the gap as a number.  Rounding is CEILING, keeping
    the estimate on the safe side for budget purposes.
    """

    if not isinstance(record, UsageRecord) or not isinstance(snapshot, PriceSnapshot):
        raise ValidationError("estimate requires a UsageRecord and a PriceSnapshot")
    if record.cost_microunits is not None and record.precision == "exact":
        return None
    if record.model is None or record.model != snapshot.model:
        return None
    if record.currency is not None and record.currency != snapshot.currency:
        return None
    total = 0
    for field_name, rate_key in (("input_tokens", "input"),
                                ("output_tokens", "output"),
                                ("cache_tokens", "cache")):
        amount = getattr(record, field_name)
        rate = snapshot.rates[rate_key]
        # Any NULL quantity or NULL rate makes the whole estimate
        # untrustable — missing is missing, never zero.
        if amount is None or rate is None:
            return None
        total += amount * rate
    # microunits-per-million-tokens rates applied to token counts, rounded
    # up to whole microunits.
    return -(-total // 1_000_000)


def _sealed_record(conn, project_id, task_id, attempt_id, marker, bindings, rows):
    """Resolve the sealed triple against original events before applying any filters."""
    if not isinstance(marker.get("binding_event_id"), str):
        raise ConflictError("missing terminal binding reference")
    binding = bindings.get(marker["binding_event_id"])
    record = next((r for r in rows if r.usage_id == marker.get("usage_id")), None)
    ref = binding.get("ledger_ref") if binding else None
    if (not isinstance(ref, dict) or not marker.get("ledger_digest")
            or ref.get("digest") != marker["ledger_digest"]
            or any(not marker.get(k) or binding.get(k) != marker[k]
                   for k in ("attempt_id", "native_session_id", "harness"))
            or marker["attempt_id"] != attempt_id
            or record is None or record.source != HARNESS_SESSION_LEDGER_SOURCE
            or record.precision != "exact" or record.harness != marker["harness"]
            or record.task_id != task_id or record.attempt_id != attempt_id):
        raise ConflictError("invalid terminal usage references")
    event = conn.execute(
        "SELECT payload_json FROM events WHERE project_id=? AND task_id=? "
        "AND attempt_id=? AND kind=? AND event_id=?",
        (project_id, task_id, attempt_id, USAGE_EVENT,
         "evt-usage-" + record.record_digest[:40])).fetchone()
    if (not event or json.loads(event[0]).get("usage_id") != record.usage_id
            or decode_usage_event(event[0]) != record):
        raise ConflictError("invalid sealed usage event")
    return record


def _with_billing(record, bills):
    if not bills:
        return record
    if len(bills) != 1:
        return replace(record, cost_microunits=None, currency=None, price_version=None)
    bill = bills[0]
    # Only the projection carries the billing source. Token fields stay sealed.
    return replace(record, source=bill.source, cost_microunits=bill.cost_microunits,
                   currency=bill.currency, price_version=bill.price_version)


# ---------------------------------------------------------------------------
# Locality fallback for records without frozen evidence (read-only, opt-in)
#
# An Attempt launched WITHOUT a frozen ``route.decided`` /
# ``scheduler.cloud_reserved`` evidence trail leaves its sealed/strict usage
# records with ``locality = NULL`` — unknown, never guessed.  Two durable,
# explicit signals may classify such a record (:func:`_locality_fallback_place`,
# shared by :func:`strict_task_records` and
# :func:`teamcraft.query._strict_usage_rows`):
#
# * the ``codex`` / ``claude`` HARNESSES are cloud harnesses: all their
#   tokens classify as ``cloud`` regardless of provider spelling;
# * otherwise a RESERVED cloud harness/provider pair (:func:`teamcraft.
#   providers.is_reserved_pair` — codex/openai, claude/anthropic,
#   opencode/deepseek): the pair itself is the evidence, so the record
#   classifies as ``cloud``.  Reserved cloud classification wins even over a
#   catalog entry that wrongly claims ``local`` (a reserved pair is never a
#   local route — the dispatch router refuses one outright), and nothing here
#   guesses from model-name strings;
# * otherwise the project's explicit route catalog (``<repo_path>/.teamcraft/
#   routes.json``, the same strictly parsed file the dispatch router uses):
#   a UNIQUE entry whose ``(harness, provider, model)`` exactly equals the
#   record's identity classifies the record as that entry's declared
#   ``locality`` (``local`` or ``cloud`` — the catalog schema is closed).
#
# Frozen evidence always wins, the sealed record's own stored locality always
# wins over the fallback, ambiguity (no match / multiple matches / incomplete
# identity) and any catalog problem degrade silently to the unchanged NULL.
# ---------------------------------------------------------------------------

def _project_route_catalog(conn: storage.TeamCraftConnection, project_id: str):
    """Read-only: the project's explicit route catalog, or ``None``.

    ``<repo_path>/.teamcraft/routes.json`` is parsed by
    :func:`teamcraft.dispatch_routing.load_catalog` (strict closed schema,
    read-only).  ANY failure — missing file, unreadable/non-UTF-8 content,
    malformed JSON or schema, unknown project — degrades to ``None``: the
    fallback is opt-in by explicit catalog, must never break a usage read,
    must never leak catalog content, and writes nothing.
    """

    try:
        row = conn.execute(
            "SELECT repo_path FROM projects WHERE id = ?",
            (project_id,)).fetchone()
        repo_path = "" if row is None or not row[0] else str(row[0])
        if not repo_path:
            return None
        from . import dispatch_routing
        return dispatch_routing.load_catalog(
            Path(repo_path) / ".teamcraft" / dispatch_routing.CATALOG_FILENAME)
    except Exception:  # silent by contract: unknown locality stays NULL
        return None


def _locality_fallback_place(catalog: Any, record: UsageRecord | None) -> str | None:
    """Locality fallback for one record WITHOUT frozen evidence (pure, read-only).

    Callers run this ONLY when neither frozen ``route.decided`` /
    ``scheduler.cloud_reserved`` evidence nor the sealed record's own stored
    locality exists.  Resolution order:

    * the ``codex`` / ``claude`` harnesses are cloud harnesses: all tokens
      from them classify as ``cloud`` (regardless of provider spelling);
    * otherwise a RESERVED cloud harness/provider pair (:func:`teamcraft.
      providers.is_reserved_pair`, e.g. codex/openai, claude/anthropic,
      opencode/deepseek) classifies as ``cloud`` — the pair is the evidence,
      never a model-name guess, and it wins even over a catalog entry that
      wrongly declares ``local`` (reserved pairs are never local routes);
    * otherwise a UNIQUE explicit catalog entry whose ``(harness, provider,
      model)`` exactly equals the record's identity classifies the record as
      that entry's declared ``locality`` (``local`` or ``cloud``; an explicit
      local catalog entry wins over the cloud model list);
    * otherwise a model in the explicit default cloud-model list
      (:func:`teamcraft.model_prices.default_cloud_models`) classifies as
      ``cloud``;
    * no match, multiple ambiguous catalog matches, an incomplete identity,
      or a missing/broken catalog all stay ``None`` — ambiguity never becomes
      a classification.
    """

    if record is None or record.harness is None:
        return None
    from . import model_prices, providers

    if record.harness in model_prices.CLOUD_HARNESSES:
        return "cloud"
    if record.provider is not None and providers.is_reserved_pair(
            record.harness, record.provider):
        return "cloud"
    if record.provider is not None and record.model is not None and catalog is not None:
        triple = (record.harness, record.provider, record.model)
        matches = [entry for entry in catalog
                   if (entry.harness, entry.provider, entry.model) == triple]
        if len(matches) > 1:
            return None
        if len(matches) == 1:
            place = matches[0].locality
            return place if place in USAGE_LOCALITIES else None
    if record.model is not None and model_prices.is_cloud_model(
            record.model, harness=record.harness):
        return "cloud"
    return None


def _attempt_usage_metadata(conn: storage.TeamCraftConnection,
                            attempt_id: str) -> dict[str, str | None]:
    """Safe harness/provider/model metadata for an unavailable Attempt record.

    The collector may be unable to seal an Attempt's usage (for example a
    missing native session or a closed harness reader), but the durable member
    launch already records which harness/model the operator selected.  Keep
    that metadata on the synthetic ``unavailable`` record so grouping and the
    console can still identify a cloud/local model without inventing any
    quantities.  Unknown or malformed metadata stays NULL.
    """
    row = conn.execute(
        "SELECT kind, agent_args_json, opencode_config_content"
        " FROM members WHERE attempt_id=? ORDER BY name LIMIT 1",
        (attempt_id,)).fetchone()
    if row is None:
        return {"harness": None, "provider": None, "model": None}
    try:
        harness = _safe_name(row[0], "harness", optional=True)
    except ValidationError:
        harness = None
    model: str | None = None
    try:
        args = json.loads(row[1] or "[]")
    except (TypeError, ValueError):
        args = []
    if isinstance(args, list):
        for index, arg in enumerate(args):
            if not isinstance(arg, str):
                continue
            if arg in ("--model", "-m"):
                if index + 1 < len(args) and isinstance(args[index + 1], str):
                    model = args[index + 1]
                    break
            elif arg.startswith("--model="):
                model = arg.partition("=")[2]
                break
            elif arg.startswith("-m="):
                model = arg.partition("=")[2]
                break
    if model is None and isinstance(row[2], str) and row[2].strip():
        try:
            config = json.loads(row[2])
        except (TypeError, ValueError):
            config = None
        if isinstance(config, dict) and isinstance(config.get("model"), str):
            model = config["model"]
    try:
        model = _safe_name(model, "model", optional=True)
    except ValidationError:
        model = None
    provider: str | None = {
        "codex": "openai", "claude": "anthropic", "agy": "google",
    }.get(harness or "")
    if harness == "opencode" and model and "/" in model:
        head, _, tail = model.partition("/")
        if head and tail:
            provider = provider or head
            model = tail
    try:
        provider = _safe_name(provider, "provider", optional=True)
    except ValidationError:
        provider = None
    return {"harness": harness, "provider": provider, "model": model}


def strict_task_records(conn: storage.TeamCraftConnection, project_id: str,
                        task_id: str, *, usage_ids: frozenset[str] | None = None,
                        locality: str | None = None) -> tuple[UsageRecord, ...]:
    """Read-only projection. Resolve authority per Attempt, then filter locality.

    Locality authority per Attempt, in order: frozen ``route.decided`` /
    ``scheduler.cloud_reserved`` evidence; the sealed ledger record's own
    stored locality; and ONLY then the shared fallback
    (:func:`_locality_fallback_place`, over the project's explicit route
    catalog :func:`_project_route_catalog` and the reserved cloud pairs): a
    reserved cloud pair classifies as ``cloud``, a UNIQUE catalog entry
    classifies as its declared ``local``/``cloud``.  Any catalog problem
    degrades silently — the record keeps its NULL locality.
    """
    from . import domain, harness_usage

    if locality is not None and locality not in USAGE_LOCALITIES:
        raise ValidationError("locality filter must be local or cloud")
    require_entity_id(task_id)
    attempts = conn.execute(
        "SELECT a.id,a.status,a.finished_at,t.created_at,"
        "(SELECT role FROM members WHERE attempt_id=a.id LIMIT 1) "
        "FROM attempts a JOIN tasks t ON t.id=a.task_id "
        "WHERE t.project_id=? AND t.id=? ORDER BY a.attempt_no",
        (project_id, task_id)).fetchall()
    groups = {a[0]: [] for a in attempts}
    independent = []

    def selected(row):
        return usage_ids is None or row.usage_id in usage_ids

    for row in list_usage(conn, project_id):
        if row.attempt_id in groups:
            groups[row.attempt_id].append(row)
        elif row.attempt_id is None and (row.task_id == task_id or
                (row.task_id is None and usage_ids is not None)) and selected(row):
            independent.append(row)
    result = list(harness_usage.split_strict_advisory(independent)[0])
    # Lazy, read at most once per projection: the explicit route catalog is
    # only needed when some Attempt has no frozen locality evidence at all.
    route_catalog = None
    route_catalog_read = False
    for aid, status, finished, created, member_role in attempts:
        rows = groups[aid]
        strict, reports = harness_usage.split_strict_advisory(rows)
        bindings = {}
        marker = None
        marker_event_id = None
        reconciled = None
        requested = cloud = local = False
        for eid, kind, owner, raw in conn.execute(
                "SELECT event_id,kind,task_id,payload_json FROM events "
                "WHERE project_id=? AND attempt_id=? AND kind IN "
                "('scheduler.cloud_reserved','route.decided','usage.session_binding',"
                "'usage.collection_requested','usage.collection_finalized',"
                "'usage.collection_reconciled')",
                (project_id, aid)):
            try:
                data = json.loads(raw)
            except (TypeError, ValueError) as exc:
                raise ConflictError("malformed usage evidence") from exc
            if (not isinstance(data, dict) or owner not in (None, task_id)
                    or data.get("attempt_id", aid) != aid):
                raise ConflictError("invalid usage evidence scope")
            if kind == "usage.session_binding":
                bindings[eid] = data
            elif kind == "usage.collection_finalized":
                if marker is not None or data.get("attempt_id") != aid or owner != task_id:
                    raise ConflictError("inconsistent terminal marker")
                marker = data
                marker_event_id = eid
            elif kind == "usage.collection_reconciled":
                # A validated supersession of a finalized-UNAVAILABLE marker:
                # accepted only against the one marker it names, declaring an
                # exact seal.  Malformed, duplicate, or conflicting markers
                # fail closed below; the finalized marker itself is untouched.
                if (reconciled is not None or data.get("attempt_id") != aid
                        or owner != task_id):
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
        state = marker.get("status") if marker is not None else None
        sealed = (_sealed_record(conn, project_id, task_id, aid, marker, bindings, rows)
                  if state == "exact" else None)
        if reconciled is not None and sealed is not None and \
                sealed.record_digest != reconciled.get("record_digest"):
            raise ConflictError("conflicting reconciled marker")
        ledgers = [r for r in strict if r.source == HARNESS_SESSION_LEDGER_SOURCE]
        required = (cloud or bindings or ledgers or
                    ((requested or marker is not None) and state != "not_applicable"))
        if not required:
            result.extend(r for r in strict if selected(r))
            result.extend(r if r.locality else replace(r, locality="local")
                          for r in reports if selected(r) and
                          (r.locality == "local" or (local and r.locality is None)))
            continue

        role = sealed.role if sealed else ("ceo" if member_role == "ceo" else "worker")
        bills = []
        for row in strict:
            if not selected(row):
                continue
            if row.role != role or row.source == "wake_ledger":
                result.append(row)
            elif row.source_attests_cost:
                bills.append(row)
        place = "cloud" if cloud else "local" if local else None
        if sealed and not place:
            place = sealed.locality
        if place is None and sealed is not None:
            # Shared fallback ONLY: frozen evidence above always wins; a
            # reserved cloud pair classifies as cloud, a unique catalog entry
            # as its declared locality, and any catalog problem degrades
            # silently to the unchanged NULL locality.
            if not route_catalog_read:
                route_catalog_read = True
                route_catalog = _project_route_catalog(conn, project_id)
            place = _locality_fallback_place(route_catalog, sealed)
        if sealed and selected(sealed):
            result.append(_with_billing(replace(sealed, locality=place), bills))
        elif status in domain.TERMINAL_ATTEMPT_STATUSES or requested or marker is not None:
            metadata = _attempt_usage_metadata(conn, aid)
            missing = UsageRecord(
                role=role, source=HARNESS_SESSION_LEDGER_SOURCE, precision="unavailable",
                harness=metadata["harness"], provider=metadata["provider"],
                model=metadata["model"], locality=place, task_id=task_id,
                attempt_id=aid, recorded_at=finished or created)
            if missing.locality is None and metadata["harness"] is not None:
                if not route_catalog_read:
                    route_catalog_read = True
                    route_catalog = _project_route_catalog(conn, project_id)
                missing = replace(
                    missing, locality=_locality_fallback_place(route_catalog, missing))
            result.append(missing)
    return tuple(r for r in result if locality is None or r.locality == locality)


def strict_token_total(records: Sequence[UsageRecord]) -> DimensionTotal:
    """Use directions when complete across the group, otherwise reported totals."""
    if all(r.input_tokens is not None and r.output_tokens is not None for r in records):
        amounts = [r.input_tokens + r.output_tokens for r in records]
    else:
        amounts = [r.total_tokens for r in records if r.total_tokens is not None]
    return DimensionTotal(known_sum=sum(amounts) if amounts else None,
                          known_count=len(amounts), unknown_count=len(records) - len(amounts))


def strict_usage_totals(records: Sequence[UsageRecord]) -> UsageTotals:
    """Keep per-currency audit detail while refusing unproven aggregate costs."""
    totals = UsageTotals.compute(tuple(records))
    dimensions = dict(totals.dimensions)
    dimensions["total_tokens"] = strict_token_total(records)
    unversioned = sum(r.cost_microunits is not None and not r.source_attests_cost
                      and not r.price_version for r in records)
    if totals.mixed_currencies or totals.unattributed_cost_count or unversioned:
        dimensions["cost_microunits"] = DimensionTotal(None, 0, len(records))
    return replace(totals, dimensions=dimensions, missing_price_version_cost_count=unversioned)


def task_token_usage(conn: storage.TeamCraftConnection, project_id: str,
                     task_id: str, *, locality: str | None = None
                     ) -> escalation.TokenUsage:
    """Null-aware durable usage for one Task — the scheduler M5-03 seam.

    This is the aggregation :func:`teamcraft.scheduler._durable_token_usage`
    documented for "when M5-04 lands usage rows": it sums per-task records
    WITHOUT substituting nulls.  A dimension is known only when every
    contributing record reported it; any NULL keeps the dimension unknown so
    the budget layer keeps its conservative posture.  No records at all is
    all-NULL (unavailable), exactly the pre-M5-04 behavior the seam
    expected.
    """

    records = strict_task_records(conn, project_id, task_id, locality=locality)
    totals = strict_usage_totals(records)
    return escalation.TokenUsage(
        input_tokens=totals.dimension("input_tokens").strict_total,
        output_tokens=totals.dimension("output_tokens").strict_total,
        total_tokens=totals.dimension("total_tokens").strict_total,
        cost_microunits=totals.dimension("cost_microunits").strict_total)


# ---------------------------------------------------------------------------
# CEO / Wake projection (durable wake ledger as the usage source)
# ---------------------------------------------------------------------------

def ceo_wake_usage(conn: storage.TeamCraftConnection, project_id: str, *,
                   target_ceo_name: str = "ceo",
                   since: str | None = None, until: str | None = None,
                   clock: Clock | None = None) -> UsageRecord:
    """Project the durable wake ledger into one CEO usage view.

    The authentic source of CEO attention usage is the M2-09/M5-03 ``wakes``
    table — the same ledger the wake budget spends from.  Every
    delivered-or-possibly-delivered wake (states sending/submitted/
    acknowledged/processed/unknown; ``pending`` and reconciled-``blocked``
    never count) inside the optional ``[since, until]`` window contributes to
    ``wake_count``.  CEO token/cost/elapsed measurements stay NULL: the
    current harnesses expose none, and unavailable is recorded as
    unavailable, never as zero.

    This is a *read model*: it appends nothing, because re-deriving the same
    window twice must not double-count.  When a durable per-delivery CEO
    ledger row is wanted, the right hook is wake.py's submission path (see
    slice notes), not repeated snapshots here.  Pass an explicit ``until``
    timestamp to obtain a reproducible view (otherwise ``recorded_at`` — and
    therefore the digest — carries the call clock).
    """

    _require_project(conn, project_id)
    if not isinstance(target_ceo_name, str) or not target_ceo_name.strip():
        raise ValidationError("target_ceo_name must be a non-empty string")
    for name, value in (("since", since), ("until", until)):
        if value is not None:
            _parse_time(value, name)
    placeholders = ",".join("?" for _ in _CONSUMING_WAKE_STATES)
    sql = ("SELECT COUNT(*) FROM wakes WHERE project_id=?"
           " AND target_ceo_name=? AND state IN (" + placeholders + ")")
    params: list[Any] = [project_id, target_ceo_name, *_CONSUMING_WAKE_STATES]
    if since is not None:
        sql += " AND COALESCE(submitted_at, updated_at) >= ?"
        params.append(since)
    if until is not None:
        sql += " AND COALESCE(submitted_at, updated_at) <= ?"
        params.append(until)
    wake_count = int(conn.execute(sql, params).fetchone()[0])
    return UsageRecord(
        role="ceo", source="wake_ledger", precision="unavailable",
        wake_count=wake_count,
        task_id=None, attempt_id=None,
        recorded_at=_iso(_now(clock)),
    )


__all__ = [
    "PRICE_RATE_KEYS",
    "PRICE_SNAPSHOT_EVENT",
    "PRECISION_STATES",
    "USAGE_DIMENSIONS",
    "USAGE_EVENT",
    "USAGE_LOCALITIES",
    "USAGE_ROLES",
    "UNATTRIBUTED_CURRENCY",
    "DimensionTotal",
    "PriceSnapshot",
    "UsageRecord",
    "UsageTotals",
    "ceo_wake_usage",
    "estimate_cost_microunits",
    "get_usage",
    "latest_price_snapshot",
    "latest_price_snapshots",
    "list_usage",
    "list_usage_lenient",
    "record_price_snapshot",
    "record_usage",
    "strict_task_records",
    "strict_token_total",
    "strict_usage_totals",
    "task_token_usage",
    "usage_totals",
]
