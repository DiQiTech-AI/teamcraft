"""Project model-catalog and role-presets read/write API (Phase 3).

Exposes four guarded routes under ``/api/v1``:

* ``GET  /api/v1/projects/{project_id}/model-catalog`` — read-only view of
  ``.teamcraft/routes.json``, correlated with persisted capability probe
  snapshots (never issues network requests) and sanitized local-service
  discovery candidates.
* ``POST /api/v1/projects/{project_id}/model-catalog`` — atomic,
  revision-checked ``upsert`` / ``delete`` / ``replace_all`` writes to
  ``<projects.repo_path>/.teamcraft/routes.json``.
* ``GET  /api/v1/projects/{project_id}/role-presets`` — built-in 6-role
  recommendations merged with sparse ``.teamcraft/role_presets.json`` overrides.
* ``POST /api/v1/projects/{project_id}/role-presets`` — atomic,
  revision-checked ``set_role`` / ``clear_role`` writes to
  ``<projects.repo_path>/.teamcraft/role_presets.json``.

Write routes are registered ONLY when both Query and Command services are
enabled.  Every response sets ``Cache-Control: no-store``, scrubs known session
secrets, and returns fixed safe error messages.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import threading
from typing import Any

from fastapi import APIRouter, Request, Response

from .. import dispatch_routing, domain as domain_core, providers, role_presets
from ..errors import ConflictError, DomainError, NotFoundError, StorageError, ValidationError
from ..query import QueryService, QueryUnavailableError
from .errors import (
    FORBIDDEN_ORIGIN,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    VALIDATION_FAILED,
    ApiError,
)
from .query import _project_repo_path, _ro_channel
from .redaction import redact_value

CATALOG_REVISION_CONFLICT = "CATALOG_REVISION_CONFLICT"
PRESET_REVISION_CONFLICT = "PRESET_REVISION_CONFLICT"
IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
CATALOG_LAST_ENTRY = "CATALOG_LAST_ENTRY"
CATALOG_ENTRY_NOT_FOUND = "CATALOG_ENTRY_NOT_FOUND"
CATALOG_SOURCE_INVALID = "CATALOG_SOURCE_INVALID"
PRESET_SOURCE_INVALID = "PRESET_SOURCE_INVALID"
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAY_HEADER = "X-Idempotent-Replay"

MAX_CATALOG_BODY_BYTES = 1024 * 1024
MAX_PRESET_BODY_BYTES = 8 * 1024
MAX_COST_RANK = 9007199254740991
MAX_IDEMPOTENCY_KEY_LEN = 200
_IDEMPOTENCY_CACHE_MAX = 512

_CATALOG_RESOURCE = "model-catalog"
_PRESET_RESOURCE = "role-presets"

_REVISION_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SAFE_IDEM_RE = re.compile(r"^[^\s\x00-\x1f\x7f]{1,200}$")

_CATALOG_ACTIONS = frozenset({"upsert", "delete", "replace_all"})
_CATALOG_UPSERT_KEYS = frozenset({"action", "expected_revision", "entry"})
_CATALOG_DELETE_KEYS = frozenset({"action", "expected_revision", "target"})
_CATALOG_REPLACE_KEYS = frozenset({"action", "expected_revision", "entries"})
_CATALOG_TARGET_KEYS = frozenset({"harness", "provider", "model"})
_LOCALITIES = ("local", "cloud")
_LOCALITY_SET = frozenset(_LOCALITIES)
_ASSURANCE_VALUES = (0, 1, 2, 3)

_PRESET_ACTIONS = frozenset({"set_role", "clear_role"})
_PRESET_SET_KEYS = frozenset({"action", "expected_revision", "role", "preset"})
_PRESET_CLEAR_KEYS = frozenset({"action", "expected_revision", "role"})

_NOT_FOUND_MESSAGE = "The requested resource does not exist."
_UNAVAILABLE_MESSAGE = "The configuration store is temporarily unavailable."
_FORBIDDEN_ORIGIN_MESSAGE = "A valid same-origin Origin header is required for this request."
_UNSUPPORTED_MEDIA_MESSAGE = "Content-Type must be application/json."
_BODY_TOO_LARGE_MESSAGE = "The request payload is too large."
_INVALID_BODY_MESSAGE = "The configuration request payload is invalid."
_INVALID_IDEM_MESSAGE = "A valid Idempotency-Key header is required."
_CATALOG_INVALID_MESSAGE = (
    "The project route catalog (.teamcraft/routes.json) is invalid and cannot be edited."
)
_PRESET_INVALID_MESSAGE = (
    "The project role presets file (.teamcraft/role_presets.json) is invalid and cannot be edited."
)
_CATALOG_REVISION_CONFLICT_MESSAGE = (
    "Model catalog changed since this view was loaded; reload and retry."
)
_PRESET_REVISION_CONFLICT_MESSAGE = (
    "Role presets changed since this view was loaded; reload and retry."
)
_IDEMPOTENCY_CONFLICT_MESSAGE = (
    "This Idempotency-Key was already used with a different request."
)
_CATALOG_LAST_ENTRY_MESSAGE = (
    "Cannot delete the last entry from the project route catalog."
)
_CATALOG_ENTRY_NOT_FOUND_MESSAGE = (
    "The requested route catalog entry does not exist."
)
_PERSIST_FAILED_MESSAGE = (
    "Configuration persistence could not be confirmed; reload and verify before retrying."
)


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _sha256_prefixed(value: Any) -> str:
    digest = hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _entry_key(entry: dispatch_routing.CatalogEntry) -> tuple[str, str, str]:
    return (entry.harness, entry.provider, entry.model)


def _has_duplicate_keys(entries: Iterable[dispatch_routing.CatalogEntry]) -> bool:
    seen: set[tuple[str, str, str]] = set()
    for entry in entries:
        key = _entry_key(entry)
        if key in seen:
            return True
        seen.add(key)
    return False


def _compute_catalog_revision(
    project_id: str,
    *,
    state: role_presets.CatalogFileState | None,
    invalid: bool,
) -> str:
    if invalid:
        file_part: dict[str, Any] = {"status": "invalid"}
    elif state is None or not state.exists:
        file_part = {"status": "absent"}
    else:
        file_part = {"status": "present", "raw_sha256": state.raw_sha256}
    return _sha256_prefixed({
        "project_id": project_id,
        "resource": _CATALOG_RESOURCE,
        "schema_version": 1,
        "file": file_part,
    })


def _compute_preset_revision(
    project_id: str,
    *,
    state: role_presets.RolePresetFileState | None,
    invalid: bool,
) -> str:
    if invalid:
        file_part: dict[str, Any] = {"status": "invalid"}
    elif state is None or not state.exists:
        file_part = {"status": "absent"}
    else:
        file_part = {"status": "present", "raw_sha256": state.raw_sha256}
    return _sha256_prefixed({
        "project_id": project_id,
        "resource": _PRESET_RESOURCE,
        "schema_version": role_presets.SCHEMA_VERSION,
        "default_version": role_presets.DEFAULT_PRESET_VERSION,
        "file": file_part,
    })


def _contains_any_secret(value: Any, secrets_set: tuple[str, ...]) -> bool:
    if not secrets_set:
        return False
    if isinstance(value, str):
        return any(secret and secret in value for secret in secrets_set)
    if isinstance(value, Mapping):
        return any(
            _contains_any_secret(k, secrets_set) or _contains_any_secret(v, secrets_set)
            for k, v in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_any_secret(item, secrets_set) for item in value)
    return False


def _require_explicit_origin_and_headers(request: Request) -> None:
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or not origins[0].strip():
        raise ApiError(403, FORBIDDEN_ORIGIN, _FORBIDDEN_ORIGIN_MESSAGE)
    if len(request.headers.getlist("x-csrf-token")) > 1:
        raise ApiError(403, "CSRF_CHECK_FAILED", "Duplicate CSRF token header.")
    if len(request.headers.getlist("authorization")) > 1:
        raise ApiError(401, "UNAUTHENTICATED", "Duplicate Authorization header.")
    if len(request.headers.getlist("idempotency-key")) > 1:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)

    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1:
        raise ApiError(415, UNSUPPORTED_MEDIA_TYPE, _UNSUPPORTED_MEDIA_MESSAGE)
    raw_ct = content_types[0].strip()
    media, *params = [part.strip() for part in raw_ct.split(";")]
    if media.lower() != "application/json":
        raise ApiError(415, UNSUPPORTED_MEDIA_TYPE, _UNSUPPORTED_MEDIA_MESSAGE)
    for param in params:
        if not param:
            continue
        k, sep, v = param.partition("=")
        if sep != "=" or k.strip().lower() != "charset":
            raise ApiError(415, UNSUPPORTED_MEDIA_TYPE, _UNSUPPORTED_MEDIA_MESSAGE)
        if v.strip().strip('"').lower() != "utf-8":
            raise ApiError(415, UNSUPPORTED_MEDIA_TYPE, _UNSUPPORTED_MEDIA_MESSAGE)


async def _read_bounded_body(request: Request, *, max_bytes: int) -> bytes:
    cl_values = request.headers.getlist("content-length")
    if len(cl_values) > 1:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    if len(cl_values) == 1:
        try:
            declared = int(cl_values[0].strip())
        except ValueError as exc:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
        if declared < 0:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        if declared > max_bytes:
            raise ApiError(413, PAYLOAD_TOO_LARGE, _BODY_TOO_LARGE_MESSAGE)

    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        if len(buf) + len(chunk) > max_bytes:
            raise ApiError(413, PAYLOAD_TOO_LARGE, _BODY_TOO_LARGE_MESSAGE)
        buf.extend(chunk)
    return bytes(buf)


def _parse_strict_json_object(raw: bytes) -> dict[str, Any]:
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

    def _check_float(val: str) -> float:
        num = float(val)
        if not math.isfinite(num):
            raise ValueError("non-finite float")
        return num

    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_no_dupes,
            parse_constant=_no_const,
            parse_float=_check_float,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
    if not isinstance(parsed, dict):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    return parsed


def _validate_idempotency_key(
    raw: str | None, *, secrets_tuple: tuple[str, ...]
) -> str:
    if raw is None or not isinstance(raw, str):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)
    if (
        not raw
        or len(raw) > MAX_IDEMPOTENCY_KEY_LEN
        or not _SAFE_IDEM_RE.fullmatch(raw)
    ):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)
    try:
        providers._reject_secrets(raw, "idempotency_key")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE) from exc
    if _contains_any_secret(raw, secrets_tuple):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_IDEM_MESSAGE)
    return raw


def _validate_revision(value: Any) -> str:
    if not isinstance(value, str) or not _REVISION_RE.fullmatch(value):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    return value


def _validate_catalog_entry_input(raw: Any) -> dispatch_routing.CatalogEntry:
    if not isinstance(raw, Mapping) or set(raw.keys()) != dispatch_routing.CATALOG_FIELDS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    harness = raw["harness"]
    if not isinstance(harness, str) or harness not in role_presets.HARNESSES:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    try:
        provider = role_presets.validate_safe_identifier(raw["provider"], "provider")
        model = role_presets.validate_safe_identifier(raw["model"], "model")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc

    locality = raw["locality"]
    if not isinstance(locality, str) or locality not in _LOCALITY_SET:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    assurance = raw["assurance"]
    if isinstance(assurance, bool) or not isinstance(assurance, int) or not (0 <= assurance <= 3):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    cost_rank = raw["cost_rank"]
    if (
        isinstance(cost_rank, bool)
        or not isinstance(cost_rank, int)
        or cost_rank < 0
        or cost_rank > MAX_COST_RANK
    ):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    if locality == "local" and providers.is_reserved_pair(harness, provider):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    try:
        return dispatch_routing.CatalogEntry(
            harness=harness,
            provider=provider,
            model=model,
            locality=locality,
            assurance=assurance,
            cost_rank=cost_rank,
        )
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc


def _validate_catalog_payload(
    payload: Mapping[str, Any], *, secrets_tuple: tuple[str, ...]
) -> tuple[str, str, Any]:
    if not isinstance(payload, Mapping):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    try:
        providers._reject_secrets(payload, "model_catalog_request")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
    if _contains_any_secret(payload, secrets_tuple):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    action = payload.get("action")
    if not isinstance(action, str) or action not in _CATALOG_ACTIONS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    if action == "upsert":
        if set(payload.keys()) != _CATALOG_UPSERT_KEYS:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        rev = _validate_revision(payload["expected_revision"])
        entry = _validate_catalog_entry_input(payload["entry"])
        return action, rev, entry

    if action == "delete":
        if set(payload.keys()) != _CATALOG_DELETE_KEYS:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        rev = _validate_revision(payload["expected_revision"])
        target = payload["target"]
        if not isinstance(target, Mapping) or set(target.keys()) != _CATALOG_TARGET_KEYS:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        try:
            harness = role_presets.validate_safe_identifier(target["harness"], "harness")
            provider = role_presets.validate_safe_identifier(target["provider"], "provider")
            model = role_presets.validate_safe_identifier(target["model"], "model")
        except ValidationError as exc:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
        return action, rev, (harness, provider, model)

    # replace_all
    if set(payload.keys()) != _CATALOG_REPLACE_KEYS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    rev = _validate_revision(payload["expected_revision"])
    raw_entries = payload["entries"]
    if (
        not isinstance(raw_entries, list)
        or not raw_entries
        or len(raw_entries) > role_presets.MAX_CATALOG_ENTRIES
    ):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    validated: list[dispatch_routing.CatalogEntry] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_entries:
        entry = _validate_catalog_entry_input(item)
        key = _entry_key(entry)
        if key in seen:
            raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
        seen.add(key)
        validated.append(entry)
    return action, rev, tuple(validated)


def _validate_preset_payload(
    payload: Mapping[str, Any], *, secrets_tuple: tuple[str, ...]
) -> tuple[str, str, str, dict[str, Any] | None]:
    if not isinstance(payload, Mapping):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
    try:
        providers._reject_secrets(payload, "role_presets_request")
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
    if _contains_any_secret(payload, secrets_tuple):
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    action = payload.get("action")
    if not isinstance(action, str) or action not in _PRESET_ACTIONS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    expected_keys = _PRESET_SET_KEYS if action == "set_role" else _PRESET_CLEAR_KEYS
    if set(payload.keys()) != expected_keys:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    rev = _validate_revision(payload["expected_revision"])
    role = payload["role"]
    if not isinstance(role, str) or role not in role_presets.ROLE_KEYS:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)

    if action == "clear_role":
        return action, rev, role, None

    try:
        preset = role_presets.validate_role_preset_entry(payload["preset"], role=role)
    except ValidationError as exc:
        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE) from exc
    return action, rev, role, preset


def _probe_status_for_entry(
    entry: dispatch_routing.CatalogEntry,
    snapshots: Mapping[tuple[str, str], providers.CapabilitySnapshot],
    *,
    now: datetime,
) -> tuple[str, int | None, str | None]:
    """Compute ``(probe_status, ttl_remaining_s, probe_reason)`` for one entry."""

    harness = snapshots.get(("harness", entry.harness))
    provider = snapshots.get(("provider", entry.provider))
    if harness is None or provider is None:
        return "unprobed", None, "missing"

    if entry.locality == "local":
        if (
            providers.is_reserved_pair(entry.harness, entry.provider)
            or provider.source.startswith("harness_ledger/")
        ):
            return "unprobed", None, "evidence_mismatch"
    elif entry.locality == "cloud":
        if not providers.matches_cloud_attestation(
            provider,
            harness=entry.harness,
            provider=entry.provider,
            model=entry.model,
        ):
            return "unprobed", None, "evidence_mismatch"

    if entry.model not in provider.models:
        return "unprobed", None, "model_missing"

    h_eff = harness.effective_health(now=now)
    p_eff = provider.effective_health(now=now)

    if h_eff["reason_code"] == "probe_future" or p_eff["reason_code"] == "probe_future":
        return "unprobed", None, "future"
    if harness.health == "unsupported" or provider.health == "unsupported":
        return "unprobed", None, "unsupported"
    if harness.health != "healthy" or provider.health != "healthy":
        return "unprobed", None, "unhealthy"

    if h_eff["status"] == "stale" or p_eff["status"] == "stale":
        return "expired", 0, None

    if h_eff["healthy"] and p_eff["healthy"]:
        h_rem = (providers._parse_time(harness.valid_until) - now).total_seconds()
        p_rem = (providers._parse_time(provider.valid_until) - now).total_seconds()
        ttl = max(0, int(math.floor(min(h_rem, p_rem))))
        return "healthy", ttl, None

    return "unprobed", None, "unhealthy"


def _discover_local_candidates(
    snapshots: Mapping[tuple[str, str], providers.CapabilitySnapshot],
    existing_keys: set[tuple[str, str, str]],
    *,
    now: datetime,
) -> list[dict[str, Any]]:
    opencode_harness = snapshots.get(("harness", "opencode"))
    opencode_healthy = (
        opencode_harness is not None
        and opencode_harness.effective_health(now=now)["healthy"]
    )
    h_rem = (
        (providers._parse_time(opencode_harness.valid_until) - now).total_seconds()
        if opencode_healthy and opencode_harness is not None
        else None
    )

    candidates: list[dict[str, Any]] = []
    for snap in snapshots.values():
        if snap.entity_type != "provider":
            continue
        if snap.provider != "openai_compatible":
            continue
        if snap.discovery.get("model_catalog") != "supported":
            continue
        if snap.source.startswith("harness_ledger/"):
            continue
        if snap.name.endswith("-inference"):
            continue
        if not snap.effective_health(now=now)["healthy"]:
            continue
        if providers.is_reserved_pair("opencode", snap.name):
            continue
        try:
            providers._validate_local_provider_name(snap.name)
            providers._loopback_models_url(snap.source)
        except ValidationError:
            continue

        p_rem = (providers._parse_time(snap.valid_until) - now).total_seconds()
        rem = min(p_rem, h_rem) if h_rem is not None else p_rem
        ttl = max(0, int(math.floor(rem)))

        for model_id in snap.models:
            try:
                role_presets.validate_safe_identifier(model_id, "model")
            except ValidationError:
                continue
            if ("opencode", snap.name, model_id) in existing_keys:
                continue
            candidates.append({
                "harness": "opencode",
                "provider": snap.name,
                "model": model_id,
                "locality": "local",
                "ttl_remaining_s": ttl,
                "importable": bool(opencode_healthy),
            })

    candidates.sort(key=lambda item: (item["provider"], item["model"]))
    return candidates


class ModelCatalogService:
    """Read/write coordinator for per-project route catalog and role presets."""

    def __init__(
        self,
        query_service: QueryService,
        *,
        writable: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._query_service = query_service
        self._writable = bool(writable)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._locks_guard = threading.Lock()
        self._project_locks: dict[str, threading.Lock] = {}
        self._idem_guard = threading.Lock()
        self._idempotency: dict[
            tuple[str, str, str], tuple[str, dict[str, Any]]
        ] = {}

    def _lock_for(self, project_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._project_locks.get(project_id)
            if lock is None:
                lock = threading.Lock()
                self._project_locks[project_id] = lock
            return lock

    def _load_project_and_probes(
        self, project_id: str, *, include_probes: bool
    ) -> tuple[
        str | None,
        dict[tuple[str, str], providers.CapabilitySnapshot] | None,
        bool,
    ]:
        try:
            with _ro_channel(self._query_service) as conn:
                domain_core.get_project(conn, project_id)
                repo_path = _project_repo_path(conn, project_id)
                if not include_probes:
                    return repo_path, None, False
                try:
                    probes = providers.latest_capability_probes(conn, project_id)
                    snapshots = {
                        (item.entity_type, item.name): item for item in probes
                    }
                    return repo_path, snapshots, False
                except (ConflictError, DomainError):
                    return repo_path, None, True
        except NotFoundError as exc:
            raise ApiError(404, NOT_FOUND, _NOT_FOUND_MESSAGE) from exc
        except QueryUnavailableError as exc:
            raise ApiError(503, SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE) from exc

    def _idem_get(
        self, cache_key: tuple[str, str, str]
    ) -> tuple[str, dict[str, Any]] | None:
        with self._idem_guard:
            return self._idempotency.get(cache_key)

    def _idem_put(
        self,
        cache_key: tuple[str, str, str],
        request_digest: str,
        response: dict[str, Any],
    ) -> None:
        with self._idem_guard:
            if len(self._idempotency) >= _IDEMPOTENCY_CACHE_MAX:
                oldest = next(iter(self._idempotency))
                self._idempotency.pop(oldest, None)
            self._idempotency[cache_key] = (request_digest, dict(response))

    # -- Model Catalog --------------------------------------------------------

    def get_model_catalog(self, project_id: str) -> dict[str, Any]:
        repo_path, snapshots, probes_invalid = self._load_project_and_probes(
            project_id, include_probes=True
        )
        now = self._clock().astimezone(timezone.utc)

        state: role_presets.CatalogFileState | None = None
        invalid = False
        try:
            state = role_presets.read_catalog_state(repo_path)
            if state.exists and _has_duplicate_keys(state.entries):
                invalid = True
        except ValidationError:
            invalid = True

        revision = _compute_catalog_revision(
            project_id, state=state, invalid=invalid
        )
        probe_source_status = "unavailable" if probes_invalid else "available"

        if invalid:
            return {
                "project_id": project_id,
                "status": "invalid",
                "error_code": CATALOG_SOURCE_INVALID,
                "error_message": _CATALOG_INVALID_MESSAGE,
                "writable": False,
                "revision": revision,
                "catalog_digest": None,
                "items": [],
                "total": 0,
                "harnesses": list(role_presets.HARNESSES),
                "localities": list(_LOCALITIES),
                "assurance_values": list(_ASSURANCE_VALUES),
                "probe_source_status": probe_source_status,
                "discovered_local_candidates": [],
            }

        assert state is not None
        status = "present" if state.exists else "absent"
        items: list[dict[str, Any]] = []
        existing_keys: set[tuple[str, str, str]] = set()
        for entry in state.entries:
            existing_keys.add(_entry_key(entry))
            if probes_invalid or snapshots is None:
                probe_status, ttl_s, probe_reason = "unprobed", None, "missing"
            else:
                probe_status, ttl_s, probe_reason = _probe_status_for_entry(
                    entry, snapshots, now=now
                )
            item: dict[str, Any] = {
                "harness": entry.harness,
                "provider": entry.provider,
                "model": entry.model,
                "locality": entry.locality,
                "assurance": entry.assurance,
                "cost_rank": entry.cost_rank,
                "probe_status": probe_status,
                "ttl_remaining_s": ttl_s,
                "probe_reason": probe_reason,
            }
            items.append(item)

        discovered = (
            []
            if probes_invalid or snapshots is None
            else _discover_local_candidates(snapshots, existing_keys, now=now)
        )
        return {
            "project_id": project_id,
            "status": status,
            "writable": bool(self._writable and repo_path),
            "revision": revision,
            "catalog_digest": state.catalog_digest if state.exists else None,
            "items": items,
            "total": len(items),
            "harnesses": list(role_presets.HARNESSES),
            "localities": list(_LOCALITIES),
            "assurance_values": list(_ASSURANCE_VALUES),
            "probe_source_status": probe_source_status,
            "discovered_local_candidates": discovered,
        }

    def apply_catalog_action(
        self,
        project_id: str,
        payload: Mapping[str, Any],
        *,
        idempotency_key: str,
        secrets_tuple: tuple[str, ...] = (),
    ) -> tuple[dict[str, Any], bool]:
        key = _validate_idempotency_key(idempotency_key, secrets_tuple=secrets_tuple)
        action, expected_revision, target_data = _validate_catalog_payload(
            payload, secrets_tuple=secrets_tuple
        )

        if action == "upsert":
            digest_data: Any = target_data.payload()
        elif action == "delete":
            digest_data = list(target_data)
        else:
            digest_data = [entry.payload() for entry in target_data]

        request_digest = _sha256_prefixed({
            "project_id": project_id,
            "resource": _CATALOG_RESOURCE,
            "action": action,
            "expected_revision": expected_revision,
            "data": digest_data,
        })

        # Confirm project exists before taking project lock.
        self._load_project_and_probes(project_id, include_probes=False)

        lock = self._lock_for(project_id)
        with lock:
            cache_key = (project_id, _CATALOG_RESOURCE, key)
            cached = self._idem_get(cache_key)
            if cached is not None:
                cached_digest, cached_response = cached
                if cached_digest != request_digest:
                    raise ApiError(
                        409, IDEMPOTENCY_CONFLICT, _IDEMPOTENCY_CONFLICT_MESSAGE
                    )
                replayed = dict(cached_response)
                replayed["replayed"] = True
                return replayed, True

            repo_path, _, _ = self._load_project_and_probes(
                project_id, include_probes=False
            )
            if not repo_path:
                raise ApiError(409, CATALOG_SOURCE_INVALID, _CATALOG_INVALID_MESSAGE)

            state: role_presets.CatalogFileState | None = None
            invalid = False
            try:
                state = role_presets.read_catalog_state(repo_path)
                if state.exists and _has_duplicate_keys(state.entries):
                    invalid = True
            except ValidationError:
                invalid = True

            if invalid or state is None:
                raise ApiError(409, CATALOG_SOURCE_INVALID, _CATALOG_INVALID_MESSAGE)

            current_revision = _compute_catalog_revision(
                project_id, state=state, invalid=False
            )
            if expected_revision != current_revision:
                raise ApiError(
                    409, CATALOG_REVISION_CONFLICT, _CATALOG_REVISION_CONFLICT_MESSAGE
                )

            existing = list(state.entries)
            if action == "upsert":
                entry: dispatch_routing.CatalogEntry = target_data
                new_key = _entry_key(entry)
                replaced_existing = False
                for idx, item in enumerate(existing):
                    if _entry_key(item) == new_key:
                        existing[idx] = entry
                        replaced_existing = True
                        break
                if not replaced_existing:
                    if len(existing) + 1 > role_presets.MAX_CATALOG_ENTRIES:
                        raise ApiError(422, VALIDATION_FAILED, _INVALID_BODY_MESSAGE)
                    existing.append(entry)
                new_entries = existing
            elif action == "delete":
                del_key: tuple[str, str, str] = target_data
                match_idx = next(
                    (idx for idx, item in enumerate(existing) if _entry_key(item) == del_key),
                    None,
                )
                if match_idx is None:
                    raise ApiError(
                        404, CATALOG_ENTRY_NOT_FOUND, _CATALOG_ENTRY_NOT_FOUND_MESSAGE
                    )
                if len(existing) <= 1:
                    raise ApiError(
                        409, CATALOG_LAST_ENTRY, _CATALOG_LAST_ENTRY_MESSAGE
                    )
                new_entries = existing[:match_idx] + existing[match_idx + 1 :]
            else:
                new_entries = list(target_data)

            try:
                written = role_presets.write_catalog(repo_path, new_entries)
            except ValidationError as exc:
                raise ApiError(
                    409, CATALOG_SOURCE_INVALID, _CATALOG_INVALID_MESSAGE
                ) from exc
            except StorageError as exc:
                raise ApiError(
                    503, SERVICE_UNAVAILABLE, _PERSIST_FAILED_MESSAGE
                ) from exc

            new_revision = _compute_catalog_revision(
                project_id, state=written, invalid=False
            )
            result = {
                "action": action,
                "revision": new_revision,
                "status": "present",
                "catalog_digest": written.catalog_digest,
                "replayed": False,
            }
            self._idem_put(cache_key, request_digest, result)
            return result, False

    # -- Role Presets ---------------------------------------------------------

    def get_role_presets(self, project_id: str) -> dict[str, Any]:
        repo_path, _, _ = self._load_project_and_probes(
            project_id, include_probes=False
        )
        defaults = role_presets.default_role_presets()

        state: role_presets.RolePresetFileState | None = None
        invalid = False
        try:
            state = role_presets.read_role_preset_state(repo_path)
        except ValidationError:
            invalid = True

        revision = _compute_preset_revision(
            project_id, state=state, invalid=invalid
        )

        if invalid:
            items = [
                {
                    "role": role,
                    "source": "invalid",
                    "default": defaults[role],
                    "override": None,
                    "effective": None,
                }
                for role in role_presets.ROLE_KEYS
            ]
            return {
                "project_id": project_id,
                "schema_version": role_presets.SCHEMA_VERSION,
                "status": "invalid",
                "error_code": PRESET_SOURCE_INVALID,
                "error_message": _PRESET_INVALID_MESSAGE,
                "writable": False,
                "revision": revision,
                "items": items,
                "reasoning_efforts": [None, *role_presets.REASONING_EFFORTS],
            }

        assert state is not None
        status = "present" if state.exists else "absent"
        items = []
        for role in role_presets.ROLE_KEYS:
            override = state.roles.get(role)
            effective = dict(override) if override is not None else dict(defaults[role])
            items.append({
                "role": role,
                "source": "override" if override is not None else "default",
                "default": defaults[role],
                "override": dict(override) if override is not None else None,
                "effective": effective,
            })

        return {
            "project_id": project_id,
            "schema_version": role_presets.SCHEMA_VERSION,
            "status": status,
            "writable": bool(self._writable and repo_path),
            "revision": revision,
            "items": items,
            "reasoning_efforts": [None, *role_presets.REASONING_EFFORTS],
        }

    def apply_preset_action(
        self,
        project_id: str,
        payload: Mapping[str, Any],
        *,
        idempotency_key: str,
        secrets_tuple: tuple[str, ...] = (),
    ) -> tuple[dict[str, Any], bool]:
        key = _validate_idempotency_key(idempotency_key, secrets_tuple=secrets_tuple)
        action, expected_revision, role, preset = _validate_preset_payload(
            payload, secrets_tuple=secrets_tuple
        )

        request_digest = _sha256_prefixed({
            "project_id": project_id,
            "resource": _PRESET_RESOURCE,
            "action": action,
            "expected_revision": expected_revision,
            "role": role,
            "preset": preset,
        })

        self._load_project_and_probes(project_id, include_probes=False)

        lock = self._lock_for(project_id)
        with lock:
            cache_key = (project_id, _PRESET_RESOURCE, key)
            cached = self._idem_get(cache_key)
            if cached is not None:
                cached_digest, cached_response = cached
                if cached_digest != request_digest:
                    raise ApiError(
                        409, IDEMPOTENCY_CONFLICT, _IDEMPOTENCY_CONFLICT_MESSAGE
                    )
                replayed = dict(cached_response)
                replayed["replayed"] = True
                return replayed, True

            repo_path, _, _ = self._load_project_and_probes(
                project_id, include_probes=False
            )
            if not repo_path:
                raise ApiError(409, PRESET_SOURCE_INVALID, _PRESET_INVALID_MESSAGE)

            state: role_presets.RolePresetFileState | None = None
            invalid = False
            try:
                state = role_presets.read_role_preset_state(repo_path)
            except ValidationError:
                invalid = True

            if invalid or state is None:
                raise ApiError(409, PRESET_SOURCE_INVALID, _PRESET_INVALID_MESSAGE)

            current_revision = _compute_preset_revision(
                project_id, state=state, invalid=False
            )
            if expected_revision != current_revision:
                raise ApiError(
                    409, PRESET_REVISION_CONFLICT, _PRESET_REVISION_CONFLICT_MESSAGE
                )

            if action == "clear_role" and role not in state.roles:
                result = {
                    "action": action,
                    "role": role,
                    "revision": current_revision,
                    "status": "present" if state.exists else "absent",
                    "replayed": False,
                }
                self._idem_put(cache_key, request_digest, result)
                return result, False

            new_roles = {k: dict(v) for k, v in state.roles.items()}
            if action == "set_role":
                assert preset is not None
                new_roles[role] = dict(preset)
            else:
                new_roles.pop(role, None)

            try:
                written = role_presets.write_role_presets(repo_path, new_roles)
            except ValidationError as exc:
                raise ApiError(
                    409, PRESET_SOURCE_INVALID, _PRESET_INVALID_MESSAGE
                ) from exc
            except StorageError as exc:
                raise ApiError(
                    503, SERVICE_UNAVAILABLE, _PERSIST_FAILED_MESSAGE
                ) from exc

            new_revision = _compute_preset_revision(
                project_id, state=written, invalid=False
            )
            result = {
                "action": action,
                "role": role,
                "revision": new_revision,
                "status": "present",
                "replayed": False,
            }
            self._idem_put(cache_key, request_digest, result)
            return result, False


def build_model_catalog_query_router(
    service: ModelCatalogService,
    *,
    secret_provider: Callable[[], Iterable[str]] = lambda: (),
) -> APIRouter:
    """FastAPI router for read-only model catalog and role preset inspection."""

    router = APIRouter(prefix="/api/v1")

    def _scrub(payload: Any) -> Any:
        return redact_value(payload, secret_provider())

    @router.get("/projects/{project_id}/model-catalog")
    async def get_model_catalog(
        project_id: str,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return _scrub(service.get_model_catalog(project_id))

    @router.get("/projects/{project_id}/role-presets")
    async def get_role_presets(
        project_id: str,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return _scrub(service.get_role_presets(project_id))

    return router


def build_model_catalog_command_router(
    service: ModelCatalogService,
    *,
    secret_provider: Callable[[], Iterable[str]] = lambda: (),
) -> APIRouter:
    """FastAPI router for controlled model catalog and role preset writes."""

    router = APIRouter(prefix="/api/v1")

    def _secrets() -> tuple[str, ...]:
        return tuple(secret_provider())

    def _scrub(payload: Any) -> Any:
        return redact_value(payload, _secrets())

    @router.post("/projects/{project_id}/model-catalog")
    async def post_model_catalog(
        project_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        _require_explicit_origin_and_headers(request)
        raw = await _read_bounded_body(request, max_bytes=MAX_CATALOG_BODY_BYTES)
        body = _parse_strict_json_object(raw)
        idem_key = request.headers.get(IDEMPOTENCY_HEADER)
        result, replayed = service.apply_catalog_action(
            project_id,
            body,
            idempotency_key=idem_key or "",
            secrets_tuple=_secrets(),
        )
        if replayed:
            response.headers[REPLAY_HEADER] = "true"
        return _scrub(result)

    @router.post("/projects/{project_id}/role-presets")
    async def post_role_presets(
        project_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        _require_explicit_origin_and_headers(request)
        raw = await _read_bounded_body(request, max_bytes=MAX_PRESET_BODY_BYTES)
        body = _parse_strict_json_object(raw)
        idem_key = request.headers.get(IDEMPOTENCY_HEADER)
        result, replayed = service.apply_preset_action(
            project_id,
            body,
            idempotency_key=idem_key or "",
            secrets_tuple=_secrets(),
        )
        if replayed:
            response.headers[REPLAY_HEADER] = "true"
        return _scrub(result)

    return router


__all__ = [
    "CATALOG_ENTRY_NOT_FOUND",
    "CATALOG_LAST_ENTRY",
    "CATALOG_REVISION_CONFLICT",
    "CATALOG_SOURCE_INVALID",
    "IDEMPOTENCY_CONFLICT",
    "IDEMPOTENCY_HEADER",
    "MAX_CATALOG_BODY_BYTES",
    "MAX_PRESET_BODY_BYTES",
    "ModelCatalogService",
    "PAYLOAD_TOO_LARGE",
    "PRESET_REVISION_CONFLICT",
    "PRESET_SOURCE_INVALID",
    "REPLAY_HEADER",
    "UNSUPPORTED_MEDIA_TYPE",
    "build_model_catalog_command_router",
    "build_model_catalog_query_router",
]
