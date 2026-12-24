"""Project model-prices read/write API (default catalog + safe override file).

Exposes two guarded routes under ``/api/v1``:

* ``GET  /api/v1/projects/{project_id}/model-prices`` — read-only view of
  default canonical model groups, aliases, project overrides, registered
  ``PriceSnapshot`` overrides, effective USD/1M rates (stored as integer
  microunits per million tokens), ``used`` markers, and a stable ``revision``.
* ``POST /api/v1/projects/{project_id}/model-prices`` — atomic,
  revision-checked ``set`` / ``reset_default`` / ``clear_adjustment`` writes
  to ``<projects.repo_path>/.teamcraft/model_prices.json`` only.

Both routes ride the M3-01 ``SecurityMiddleware`` (Bearer auth, Origin, and
CSRF checks for writes), set ``Cache-Control: no-store``, scrub known session
secrets, and never echo raw file contents, filesystem paths, or user input in
error responses.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from fastapi import APIRouter, Query, Request, Response

from .. import domain as domain_core
from .. import model_prices
from .. import usage as usage_core
from ..errors import ConflictError, NotFoundError, ValidationError
from ..query import QueryService, QueryUnavailableError
from ..usage import _nullable_int, _reject_secrets, _safe_name
from .errors import (
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    VALIDATION_FAILED,
    ApiError,
)
from .query import _project_repo_path, _ro_channel, _snapshot_sort_key
from .redaction import redact_value

PRICE_REVISION_CONFLICT = "PRICE_REVISION_CONFLICT"
PRICE_REGISTERED_OVERRIDE = "PRICE_REGISTERED_OVERRIDE"
PRICE_SOURCE_INVALID = "PRICE_SOURCE_INVALID"
IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAY_HEADER = "X-Idempotent-Replay"

DEFAULT_LIMIT = 200
MAX_LIMIT = 200
MAX_QUERY_LEN = 128
MAX_BODY_BYTES = 8 * 1024
MAX_IDEMPOTENCY_KEY_LEN = 200
_IDEMPOTENCY_CACHE_MAX = 512

_ALLOWED_ACTIONS = frozenset({"set", "reset_default", "clear_adjustment"})
_SET_KEYS = frozenset({"action", "model", "expected_revision", "rates"})
_RESET_KEYS = frozenset({"action", "model", "expected_revision"})
_RATE_KEYS = frozenset({"input", "output", "cache"})
_REVISION_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SAFE_IDEM_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,200}$")

_NOT_FOUND_MESSAGE = "The requested resource does not exist."
_INVALID_QUERY_MESSAGE = "The query parameters are invalid."
_INVALID_BODY_MESSAGE = "The model price request payload is invalid."
_INVALID_IDEM_MESSAGE = "A valid Idempotency-Key header is required."
_UNAVAILABLE_MESSAGE = "The core snapshot store is unavailable."
_OVERRIDE_INVALID_MESSAGE = (
    "The project price override file (.teamcraft/model_prices.json) is invalid."
)
_REGISTERED_INVALID_MESSAGE = (
    "Registered price snapshots failed integrity verification."
)
_REVISION_CONFLICT_MESSAGE = (
    "Model prices changed since this view was loaded; reload and retry."
)
_REGISTERED_OVERRIDE_MESSAGE = (
    "This model is governed by a registered price snapshot and cannot be"
    " modified through the project override file."
)
_IDEMPOTENCY_CONFLICT_MESSAGE = (
    "This Idempotency-Key was already used with a different request."
)
_BODY_TOO_LARGE_MESSAGE = "The request payload is too large."


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _sha256_prefixed(value: Any) -> str:
    digest = hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _rates_dict(snapshot: usage_core.PriceSnapshot) -> dict[str, int | None]:
    return {
        "input": snapshot.rates.get("input"),
        "output": snapshot.rates.get("output"),
        "cache": snapshot.rates.get("cache"),
    }


def _registered_by_model(
    snapshots: Iterable[usage_core.PriceSnapshot],
) -> dict[str, usage_core.PriceSnapshot]:
    latest: dict[str, usage_core.PriceSnapshot] = {}
    for snapshot in snapshots:
        current = latest.get(snapshot.model)
        if current is None or _snapshot_sort_key(snapshot) > _snapshot_sort_key(current):
            latest[snapshot.model] = snapshot
    return latest


def _registered_group_consensus(
    snapshots: list[usage_core.PriceSnapshot],
) -> usage_core.PriceSnapshot | None:
    """Return a representative snapshot iff all registered alias snapshots in a
    group agree on currency, price_version, and rates; otherwise ``None``.
    """

    if not snapshots:
        return None
    first = snapshots[0]
    first_key = (first.currency, first.price_version, _rates_dict(first))
    for snap in snapshots[1:]:
        if (snap.currency, snap.price_version, _rates_dict(snap)) != first_key:
            return None
    return first


def _compute_revision(
    project_id: str,
    *,
    override_state: model_prices.OverrideFileState | None,
    override_invalid: bool,
    registered: dict[str, usage_core.PriceSnapshot] | None,
    registered_invalid: bool,
) -> str:
    """Stable revision digest (excludes usage token churn)."""

    if override_invalid:
        override_part: Any = {"status": "invalid"}
    elif override_state is None or not override_state.exists:
        override_part = {"status": "absent"}
    else:
        override_part = {
            "status": "present",
            "raw_sha256": override_state.raw_sha256,
        }

    if registered_invalid or registered is None:
        registered_part: Any = {"status": "invalid"}
    else:
        registered_part = [
            {
                "model": name,
                "currency": snap.currency,
                "price_version": snap.price_version,
                "source": snap.source,
                "observed_at": snap.observed_at,
                "rates": _rates_dict(snap),
            }
            for name, snap in sorted(registered.items())
        ]

    return _sha256_prefixed({
        "project_id": project_id,
        "default_price_version": model_prices.DEFAULT_PRICE_VERSION,
        "override": override_part,
        "registered": registered_part,
    })


def _validate_idempotency_key(raw: str | None) -> str:
    if raw is None or not isinstance(raw, str):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)
    key = raw.strip()
    if not key or len(key) > MAX_IDEMPOTENCY_KEY_LEN or not _SAFE_IDEM_RE.fullmatch(key):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)
    try:
        _reject_secrets({"idempotency_key": key}, "idempotency_key")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE) from exc
    return key


def _parse_strict_json_body(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError(413, PAYLOAD_TOO_LARGE, _BODY_TOO_LARGE_MESSAGE)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc

    def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out

    def _no_const(_val: str) -> Any:
        raise ValueError("non-finite constant")

    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_no_dupes,
            parse_constant=_no_const,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
    if not isinstance(parsed, dict):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    return parsed


def _validate_action_payload(
    payload: Mapping[str, Any],
) -> tuple[str, str, str, dict[str, int | None] | None]:
    """Validate closed POST body; returns ``(action, model, expected_rev, rates)``."""

    if not isinstance(payload, Mapping):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    try:
        _reject_secrets(payload, "model_prices_request")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc

    action = payload.get("action")
    if not isinstance(action, str) or action not in _ALLOWED_ACTIONS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    expected_keys = _SET_KEYS if action == "set" else _RESET_KEYS
    if set(payload.keys()) != expected_keys:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    model = payload.get("model")
    if (
        not isinstance(model, str)
        or not model
        or len(model) > model_prices.MAX_MODEL_NAME_LENGTH
    ):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    try:
        _safe_name(model, "model")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc

    expected_revision = payload.get("expected_revision")
    if (
        not isinstance(expected_revision, str)
        or not _REVISION_RE.fullmatch(expected_revision)
    ):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    if action != "set":
        return action, model, expected_revision, None

    raw_rates = payload.get("rates")
    if not isinstance(raw_rates, Mapping) or set(raw_rates.keys()) != _RATE_KEYS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    rates: dict[str, int | None] = {}
    for rate_key in ("input", "output", "cache"):
        try:
            val = _nullable_int(raw_rates[rate_key], f"rates.{rate_key}")
        except ValidationError as exc:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
        if val is not None and val > model_prices.MAX_RATE_MICROUNITS:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        rates[rate_key] = val

    if all(rates[k] is None for k in ("input", "output", "cache")):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    return action, model, expected_revision, rates


class ModelPricesService:
    """Read/write coordinator for per-project model price overrides."""

    def __init__(self, query_service: QueryService, *, writable: bool = False) -> None:
        self._query_service = query_service
        self._writable = bool(writable)
        self._locks_guard = threading.Lock()
        self._project_locks: dict[str, threading.Lock] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}

    def _lock_for(self, project_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._project_locks.get(project_id)
            if lock is None:
                lock = threading.Lock()
                self._project_locks[project_id] = lock
            return lock

    def _load_project_authorities(
        self, project_id: str,
    ) -> tuple[
        str | None,
        model_prices.OverrideFileState | None,
        bool,
        dict[str, usage_core.PriceSnapshot] | None,
        bool,
    ]:
        """Load project repo_path, override file state, and registered snapshots."""

        try:
            with _ro_channel(self._query_service) as conn:
                domain_core.get_project(conn, project_id)
                repo_path = _project_repo_path(conn, project_id)
                registered: dict[str, usage_core.PriceSnapshot] | None = None
                registered_invalid = False
                try:
                    snaps = usage_core.latest_price_snapshots(conn, project_id)
                    registered = _registered_by_model(snaps)
                except ConflictError:
                    registered_invalid = True
        except NotFoundError as exc:
            raise ApiError(404, NOT_FOUND, _NOT_FOUND_MESSAGE) from exc
        except QueryUnavailableError as exc:
            raise ApiError(503, SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE) from exc

        override_state: model_prices.OverrideFileState | None = None
        override_invalid = False
        try:
            override_state = model_prices.read_project_price_override_state(
                repo_path
            )
        except ValidationError:
            override_invalid = True

        return (
            repo_path,
            override_state,
            override_invalid,
            registered,
            registered_invalid,
        )

    def _used_models(self, project_id: str) -> set[str]:
        records: list[usage_core.UsageRecord] = []
        try:
            self._query_service.get_project_usage(
                project_id, _records=records, limit=1, offset=0
            )
        except (NotFoundError, QueryUnavailableError):
            return set()
        return {r.model for r in records if isinstance(r.model, str) and r.model}

    def list_model_prices(
        self,
        project_id: str,
        *,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
        q: str | None = None,
    ) -> dict[str, Any]:
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 1
            or limit > MAX_LIMIT
        ):
            raise ApiError(422, VALIDATION_FAILED, _INVALID_QUERY_MESSAGE)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_QUERY_MESSAGE)
        query_text = ""
        if q is not None:
            if not isinstance(q, str) or len(q) > MAX_QUERY_LEN:
                raise ApiError(422, VALIDATION_FAILED, _INVALID_QUERY_MESSAGE)
            try:
                _reject_secrets({"q": q}, "query")
            except ValidationError as exc:
                raise ApiError(422, VALIDATION_FAILED, _INVALID_QUERY_MESSAGE) from exc
            query_text = q.strip().lower()

        (
            _repo_path,
            override_state,
            override_invalid,
            registered,
            registered_invalid,
        ) = self._load_project_authorities(project_id)

        revision = _compute_revision(
            project_id,
            override_state=override_state,
            override_invalid=override_invalid,
            registered=registered,
            registered_invalid=registered_invalid,
        )

        if registered_invalid or override_invalid:
            return {
                "project_id": project_id,
                "currency": model_prices.DEFAULT_CURRENCY,
                "rates_unit": "microunits_per_million_tokens",
                "unit_label": "USD per 1M tokens",
                "estimated": True,
                "pricing_status": "unavailable",
                "writable": False,
                "error_code": PRICE_SOURCE_INVALID,
                "error_message": (
                    _REGISTERED_INVALID_MESSAGE
                    if registered_invalid
                    else _OVERRIDE_INVALID_MESSAGE
                ),
                "revision": revision,
                "items": [],
                "total": 0,
                "limit": limit,
                "offset": offset,
            }

        assert override_state is not None
        assert registered is not None
        overrides = override_state.snapshots
        used_models = self._used_models(project_id)

        items: list[dict[str, Any]] = []
        covered_names: set[str] = set()

        for group in model_prices.default_model_groups():
            canonical = group["model"]
            aliases = list(group["aliases"])
            group_names = (canonical, *aliases)
            covered_names.update(group_names)

            rates_default = dict(group["rates"])
            used = any(name in used_models for name in group_names)

            reg_snaps = [
                registered[name] for name in group_names if name in registered
            ]
            ov_snap = next(
                (overrides[name] for name in group_names if name in overrides),
                None,
            )
            rates_override = _rates_dict(ov_snap) if ov_snap is not None else None

            if reg_snaps:
                source = "registered"
                editable = False
                can_reset_default = False
                consensus = _registered_group_consensus(reg_snaps)
                if consensus is not None:
                    rates_effective = _rates_dict(consensus)
                    price_version = consensus.price_version
                    observed_at = max(s.observed_at for s in reg_snaps)
                    reason: str | None = "registered_price_snapshot"
                else:
                    rates_effective = None
                    price_version = None
                    observed_at = None
                    reason = "registered_alias_rates_differ"
            elif ov_snap is not None:
                source = "project_override"
                rates_effective = _rates_dict(ov_snap)
                price_version = ov_snap.price_version
                observed_at = ov_snap.observed_at
                editable = True
                can_reset_default = True
                reason = None
            else:
                source = "default"
                rates_effective = dict(rates_default)
                price_version = model_prices.DEFAULT_PRICE_VERSION
                observed_at = model_prices.DEFAULT_OBSERVED_AT
                editable = True
                can_reset_default = False
                reason = None

            items.append({
                "model": canonical,
                "display_model": canonical,
                "aliases": aliases,
                "used": used,
                "rates_default": rates_default,
                "rates_override": rates_override,
                "rates_effective": rates_effective,
                "source": source,
                "price_version": price_version,
                "observed_at": observed_at,
                "editable": editable,
                "can_reset_default": can_reset_default,
                "reason": reason,
            })

        # Extra models (from overrides, registered snapshots, or usage records)
        extra_names = sorted(
            (set(overrides) | set(registered) | used_models) - covered_names
        )
        for name in extra_names:
            reg_snap = registered.get(name)
            ov_snap = overrides.get(name)
            rates_override = _rates_dict(ov_snap) if ov_snap is not None else None
            if reg_snap is not None:
                source = "registered"
                rates_effective = _rates_dict(reg_snap)
                price_version = reg_snap.price_version
                observed_at = reg_snap.observed_at
                editable = False
                can_reset_default = False
                reason = "registered_price_snapshot"
            elif ov_snap is not None:
                source = "project_override"
                rates_effective = _rates_dict(ov_snap)
                price_version = ov_snap.price_version
                observed_at = ov_snap.observed_at
                editable = True
                can_reset_default = True
                reason = None
            else:
                source = "unavailable"
                rates_effective = None
                price_version = None
                observed_at = None
                editable = True
                can_reset_default = False
                reason = None

            items.append({
                "model": name,
                "display_model": name,
                "aliases": [],
                "used": name in used_models,
                "rates_default": None,
                "rates_override": rates_override,
                "rates_effective": rates_effective,
                "source": source,
                "price_version": price_version,
                "observed_at": observed_at,
                "editable": editable,
                "can_reset_default": can_reset_default,
                "reason": reason,
            })

        # Used models first, preserving default/alphabetical order within each bucket.
        items.sort(key=lambda item: (0 if item["used"] else 1))

        if query_text:
            items = [
                item
                for item in items
                if query_text in item["model"].lower()
                or query_text in item["display_model"].lower()
                or any(query_text in alias.lower() for alias in item["aliases"])
            ]

        total = len(items)
        page = items[offset:offset + limit]
        return {
            "project_id": project_id,
            "currency": model_prices.DEFAULT_CURRENCY,
            "rates_unit": "microunits_per_million_tokens",
            "unit_label": "USD per 1M tokens",
            "estimated": True,
            "pricing_status": "available",
            "writable": self._writable,
            "revision": revision,
            "items": page,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def apply_action(
        self,
        project_id: str,
        payload: Mapping[str, Any],
        *,
        idempotency_key: str,
    ) -> tuple[dict[str, Any], bool]:
        key = _validate_idempotency_key(idempotency_key)
        action, model, expected_revision, rates = _validate_action_payload(payload)
        try:
            canonical, affected_models = model_prices.expand_model_group(model)
        except ValidationError as exc:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc

        request_digest = _sha256_prefixed({
            "project_id": project_id,
            "action": action,
            "model": canonical,
            "expected_revision": expected_revision,
            "rates": rates,
        })

        lock = self._lock_for(project_id)
        with lock:
            cache_key = (project_id, key)
            cached = self._idempotency.get(cache_key)
            if cached is not None:
                cached_digest, cached_response = cached
                if cached_digest != request_digest:
                    raise ApiError(
                        409,
                        IDEMPOTENCY_CONFLICT,
                        _IDEMPOTENCY_CONFLICT_MESSAGE,
                    )
                replayed = dict(cached_response)
                replayed["replayed"] = True
                return replayed, True

            (
                repo_path,
                override_state,
                override_invalid,
                registered,
                registered_invalid,
            ) = self._load_project_authorities(project_id)

            if registered_invalid:
                raise ApiError(
                    409, PRICE_SOURCE_INVALID, _REGISTERED_INVALID_MESSAGE
                )
            if override_invalid:
                raise ApiError(
                    409, PRICE_SOURCE_INVALID, _OVERRIDE_INVALID_MESSAGE
                )
            if not repo_path:
                raise ApiError(409, PRICE_SOURCE_INVALID, _OVERRIDE_INVALID_MESSAGE)

            assert override_state is not None
            assert registered is not None

            current_revision = _compute_revision(
                project_id,
                override_state=override_state,
                override_invalid=False,
                registered=registered,
                registered_invalid=False,
            )
            if expected_revision != current_revision:
                raise ApiError(
                    409,
                    PRICE_REVISION_CONFLICT,
                    _REVISION_CONFLICT_MESSAGE,
                )

            if any(name in registered for name in affected_models):
                raise ApiError(
                    409,
                    PRICE_REGISTERED_OVERRIDE,
                    _REGISTERED_OVERRIDE_MESSAGE,
                )

            new_models: dict[str, dict[str, int | None]] = {
                k: dict(v) for k, v in override_state.models.items()
            }
            if action == "set":
                assert rates is not None
                for name in affected_models:
                    new_models[name] = dict(rates)
            else:
                for name in affected_models:
                    new_models.pop(name, None)

            try:
                written_state = model_prices.write_project_price_overrides(
                    repo_path,
                    new_models,
                    price_version=model_prices.OVERRIDE_PRICE_VERSION,
                    currency=model_prices.DEFAULT_CURRENCY,
                    source=model_prices.OVERRIDE_SOURCE,
                )
            except ValidationError as exc:
                raise ApiError(
                    409, PRICE_SOURCE_INVALID, _OVERRIDE_INVALID_MESSAGE
                ) from exc

            new_revision = _compute_revision(
                project_id,
                override_state=written_state,
                override_invalid=False,
                registered=registered,
                registered_invalid=False,
            )
            result = {
                "action": action,
                "model": canonical,
                "affected_models": list(affected_models),
                "revision": new_revision,
                "pricing_status": "available",
                "replayed": False,
            }
            if len(self._idempotency) >= _IDEMPOTENCY_CACHE_MAX:
                oldest = next(iter(self._idempotency))
                self._idempotency.pop(oldest, None)
            self._idempotency[cache_key] = (request_digest, dict(result))
            return result, False


def build_model_prices_query_router(
    service: ModelPricesService,
    *,
    secret_provider: Callable[[], Iterable[str]] = lambda: (),
) -> APIRouter:
    """FastAPI router for read-only per-project model price inspection."""

    router = APIRouter(prefix="/api/v1")

    def _scrub(payload: Any) -> Any:
        return redact_value(payload, secret_provider())

    @router.get("/projects/{project_id}/model-prices")
    async def get_model_prices(
        project_id: str,
        response: Response,
        limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
        offset: int = Query(default=0, ge=0),
        q: str | None = Query(default=None, max_length=MAX_QUERY_LEN),
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return _scrub(
            service.list_model_prices(
                project_id, limit=limit, offset=offset, q=q
            )
        )

    return router


def build_model_prices_command_router(
    service: ModelPricesService,
    *,
    secret_provider: Callable[[], Iterable[str]] = lambda: (),
) -> APIRouter:
    """FastAPI router for controlled per-project model price adjustments."""

    router = APIRouter(prefix="/api/v1")

    def _scrub(payload: Any) -> Any:
        return redact_value(payload, secret_provider())

    @router.post("/projects/{project_id}/model-prices")
    async def post_model_prices(
        project_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        raw = await request.body()
        body = _parse_strict_json_body(raw)
        idem_key = request.headers.get(IDEMPOTENCY_HEADER)
        result, replayed = service.apply_action(
            project_id, body, idempotency_key=idem_key or ""
        )
        if replayed:
            response.headers[REPLAY_HEADER] = "true"
        return _scrub(result)

    return router


__all__ = [
    "IDEMPOTENCY_CONFLICT",
    "IDEMPOTENCY_HEADER",
    "ModelPricesService",
    "PAYLOAD_TOO_LARGE",
    "PRICE_REGISTERED_OVERRIDE",
    "PRICE_REVISION_CONFLICT",
    "PRICE_SOURCE_INVALID",
    "REPLAY_HEADER",
    "build_model_prices_command_router",
    "build_model_prices_query_router",
]
