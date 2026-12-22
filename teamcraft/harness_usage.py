"""Harness session-ledger usage collection (Lane A1; M5-04 collector seam).

The codex CLI keeps its own durable session ledger at
``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl``.  For a cloud Attempt that
ledger is the AUTHORITATIVE token source (see
:data:`teamcraft.usage.HARNESS_SESSION_LEDGER_SOURCE`): the harness — not the
worker's self-report — attests what was actually spent.  This module reads
that ledger and projects it onto the M5-04 :class:`teamcraft.usage.UsageRecord`
dimensions without ever inventing, merging or double-counting a quantity.

Empirical contract this collector is built on (measured over the 71-file /
5935-response corpus; pinned by ``tests/test_harness_usage.py``):

* every response carries a ``token_usage_record`` entry whose ``payload.usage``
  holds ``input_tokens`` / ``cached_input_tokens`` /
  ``cache_write_input_tokens`` / ``output_tokens`` / ``reasoning_output_tokens``
  (plus ``total_tokens``);
* ``cached_input_tokens`` is a SUBSET of ``input_tokens`` and
  ``reasoning_output_tokens`` a subset of ``output_tokens`` — they are
  decompositions of the reported parts, never extra tokens to add;
* ``total = input + output`` (5935/5935 measured) — the aggregate total is
  cross-checked against the parts and never corrected silently;
* per-response usage is additive, and the sum matches the ledger's own
  ``thread_token_usage`` in 37/38 observed cases.  The one exception is a
  FORKED session, whose ``thread_token_usage`` may name different facts: a
  mismatch is therefore reported as a cross-check note and the two sources are
  NEVER merged — the per-response sum stays the recorded figure;
* ``event_msg`` entries with ``payload.type == "token_count"`` are
  cross-check references only; they never enter a token dimension;
* ``compacted`` entries carry ``payload.latest_token_usage_record`` — a REPLAY
  of a usage record already counted.  Summing them would double-count, so they
  are excluded from every token dimension (counted only as a note).

Discipline (mirrors :mod:`teamcraft.usage`):

* unknown is never zero: a ledger that cannot be parsed, is missing required
  usage fields, exceeds the bounded read limits, or carries no usage
  observation degrades to ``precision="unavailable"`` with every quantity
  NULL — never to a fabricated 0;
* bounded and read-only: the collector only ever opens the exact path it is
  given, within hard byte/line/line-length limits, and never writes anything;
* no credentials: paths whose basename is a known credential file (``auth.json``
  etc.) are refused before any open, and credential-shaped content (API keys,
  bearer tokens) is rejected on every fact this module could persist; the
  module never reads ``auth.json`` or any other credential store;
* idempotent binding: :func:`emit_session_binding` keys its event on
  ``(attempt_id, ledger digest)``, so replaying the same collection is a
  no-op while the same key naming different facts (project, task, native
  session, harness, path, digest) fails loudly;
* append-only supersession: :func:`reconcile_terminal_usage` re-collects a
  terminal Attempt whose ``usage.collection_finalized`` marker sealed
  ``unavailable`` WITHOUT mutating or deleting any event — on success it
  durably records the real ledger record and binding, then appends a
  validated ``usage.collection_reconciled`` marker that supersedes the
  finalized marker; a ledger that is still unavailable yields the honest
  reason and nothing else (never a fabricated quantity).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from . import briefs, domain, events, storage, usage
from .clock import Clock, SystemClock
from .errors import ConflictError, NotFoundError, StorageError, ValidationError
from .ids import require_entity_id

#: Harness names this module may bind and read ledgers for (Lane B P2).
HARNESS_CODEX = "codex"
HARNESS_OPENCODE = "opencode"
HARNESS_CLAUDE = "claude"
HARNESS_AGY = "agy"

#: The complete harness set allowed at the binding/reader boundaries.
SUPPORTED_HARNESSES = frozenset(
    {HARNESS_CODEX, HARNESS_OPENCODE, HARNESS_CLAUDE, HARNESS_AGY})

#: Event kind of the session-binding record: ties one Attempt to one native
#: harness session and one consumed ledger digest.
SESSION_BINDING_EVENT = "usage.session_binding"

#: Event kind of the validated SUPERSEDING reconciliation marker: one
#: append-only correction for a terminal Attempt whose original
#: ``usage.collection_finalized`` marker sealed ``unavailable``.  The
#: original marker is never mutated or deleted; a well-formed reconciled
#: marker — whose binding/usage/ledger digests verify against the durable
#: events — is the strict projection's authority for that Attempt.
COLLECTION_RECONCILED_EVENT = "usage.collection_reconciled"

#: Hard read limits for one rollout file.  The observed corpus tops out at
#: ~36.5 MB / ~16.5k lines / ~1.1 MB per line; the defaults leave generous
#: headroom while keeping every read bounded.  Exceeding any limit degrades to
#: ``unavailable`` (fail closed) — a PARTIAL sum is never presented as whole.
DEFAULT_MAX_ROLLOUT_BYTES = 128 * 1024 * 1024
DEFAULT_MAX_ROLLOUT_LINES = 200_000
DEFAULT_MAX_LINE_BYTES = 8 * 1024 * 1024

#: Basenames this collector refuses to open even when asked to parse them:
#: the collector reads rollout ledgers, never credential stores.
REFUSED_CREDENTIAL_BASENAMES = frozenset({
    "auth.json", "credentials.json", ".credentials.json", "tokens.json",
    "token.json", "id_token", ".env", "id_rsa", "id_ed25519",
})

#: The five usage fields every response record must report (the empirical
#: contract).  ``total_tokens`` is optional per record and cross-checked.
_USAGE_REQUIRED_FIELDS = (
    "input_tokens", "cached_input_tokens", "cache_write_input_tokens",
    "output_tokens", "reasoning_output_tokens",
)

_SECRET_TEXT = re.compile(
    r"\bBearer\s+\S+|\bbearer[-_][A-Za-z0-9_-]+|\bsk-[A-Za-z0-9_-]{8,}",
    re.I)
# Whole-word credential markers only: ledger payloads legitimately carry
# ``input_tokens``-style keys, which are quantities, not credentials.
_SECRET_KEY = re.compile(
    r"\b(?:api[_-]?key|apikey|authorization|bearer|password|secret|token)\b",
    re.I)

_SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")
_MAX_TEXT_FIELD = 4096

# Known entry types.  Unknown types are ignored; known types must carry a
# mapping payload (anything else is a malformed ledger and fails closed).
_KNOWN_ENTRY_TYPES = frozenset({
    "session_meta", "turn_context", "token_usage_record", "event_msg",
    "compacted",
})


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _reject_secrets(value: Any, path: str = "payload") -> None:
    """Fail closed on credential-shaped keys or text before anything persists."""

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


def _now(clock: Clock | None) -> datetime:
    source = clock if clock is not None else SystemClock()
    return source.now().astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _normalize_ledger_timestamp(value: Any, *, require_zone: bool = False) -> str | None:
    """Normalize a rollout ``timestamp`` to UTC ISO-8601, or None if unusable.

    Rollout timestamps are UTC with a trailing ``Z``; a naive timestamp is
    read as UTC (the ledger only ever writes UTC).  Unparseable values are
    ignored — a missing timestamp must never fabricate one.
    """

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        if require_zone:
            return None
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{name} must be a non-empty string")
    text = value.strip()
    if len(text) > _MAX_TEXT_FIELD:
        raise ValidationError(f"{name} exceeds the bounded length of {_MAX_TEXT_FIELD}")
    if any(ord(char) < 32 for char in text):
        raise ValidationError(f"{name} must not contain control characters")
    return text


def _refuse_credential_path(path_text: str) -> None:
    """Defense in depth: never open a path that names a credential file."""

    normalized = path_text.replace("\\", "/")
    if os.sep != "/":
        normalized = normalized.replace(os.sep, "/")
    if os.altsep:
        normalized = normalized.replace(os.altsep, "/")
    for part in normalized.split("/"):
        if part and part in REFUSED_CREDENTIAL_BASENAMES:
            raise ValidationError(
                "refusing to read a credential-shaped path: this collector "
                "reads harness session ledgers only")


def _require_digest(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _SHA256_HEX.fullmatch(value):
        raise ValidationError(f"{name} must be a sha256 hex digest (64 lowercase hex characters)")
    return value


def _require_harness(value: Any) -> str:
    """Only the registered harnesses may bind or read ledgers (Lane B P2)."""

    if not isinstance(value, str) or value not in SUPPORTED_HARNESSES:
        raise ValidationError(
            "harness must be one of: " + ", ".join(sorted(SUPPORTED_HARNESSES)))
    return value


def _validate_bound(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError(f"{name} must be a positive integer")
    return value


def _safe_optional_name(value: Any) -> str | None:
    """Descriptive labels (provider/model) degrade to NULL, never to junk.

    A malformed or unsafe label must not poison an otherwise sound record:
    the quantity facts stand, the description stays unknown.
    """

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if len(text) > 200 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/+:-]*", text):
        return None
    return text


def _valid_quantity(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# ---------------------------------------------------------------------------
# Rollout parsing
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RolloutUsage:
    """One parsed codex rollout ledger, projected onto M5-04 dimensions.

    ``available`` is True only when the WHOLE file was consumed within the
    bounded limits and it carried at least one well-formed usage observation.
    Otherwise every quantity is NULL (``precision="unavailable"`` when
    projected): unknown stays unknown, never zero.

    ``thread_token_usage`` / ``token_count_totals`` are CROSS-CHECK references
    only — they are never merged into the recorded figures.
    """

    path: str
    available: bool
    reason: str | None
    session_id: str | None
    forked_from_id: str | None
    model: str | None
    provider: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    cache_write_input_tokens: int | None
    reasoning_output_tokens: int | None
    response_count: int | None
    ledger_digest: str | None
    bytes_consumed: int
    recorded_at: str | None
    thread_token_usage: Mapping[str, Any] | None
    token_count_totals: Mapping[str, Any] | None
    cross_check_notes: tuple[str, ...]
    # These are deliberately trailing, optional facts.  They support the
    # provider-attestation probe and do not change the usage projection.
    attested_model: str | None = None
    attested_response_at: str | None = None

    def to_record(self, *, role: str = "worker", task_id: str | None = None,
                  attempt_id: str | None = None,
                  recorded_at: str | None = None,
                  harness: str = HARNESS_CODEX) -> usage.UsageRecord:
        """Project onto the M5-04 record shape (source = harness ledger).

        An unavailable ledger projects an ``unavailable`` record with every
        quantity NULL.  ``recorded_at`` defaults to the ledger's own last
        timestamp (keeping the projection deterministic); when the ledger
        carries none, the caller must pass one explicitly — the collector
        never invents a clock of its own.  ``harness`` names the harness
        whose ledger was parsed and is carried onto BOTH the exact and the
        unavailable projection (default ``codex``).
        """

        effective = recorded_at if recorded_at is not None else self.recorded_at
        if not effective:
            raise ValidationError(
                "ledger carries no usable timestamp; pass recorded_at explicitly")
        if not self.available:
            return usage.UsageRecord(
                role=role, source=usage.HARNESS_SESSION_LEDGER_SOURCE,
                precision="unavailable", harness=harness,
                provider=None, model=None, locality=None,
                input_tokens=None, output_tokens=None, total_tokens=None,
                cache_tokens=None, response_count=None, wake_count=None,
                elapsed_ms=None, cost_microunits=None, currency=None,
                price_version=None, task_id=task_id, attempt_id=attempt_id,
                recorded_at=effective)
        return usage.UsageRecord(
            role=role, source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness=harness,
            provider=self.provider, model=self.model,
            # Locality is never inferred from a ledger file: unknown stays NULL.
            locality=None,
            input_tokens=self.input_tokens, output_tokens=self.output_tokens,
            total_tokens=self.total_tokens,
            # cached_input_tokens IS the cache dimension: it is a subset of
            # the reported input tokens, never an addition to them.
            cache_tokens=self.cached_input_tokens,
            response_count=self.response_count, wake_count=None,
            elapsed_ms=None, cost_microunits=None, currency=None,
            price_version=None, task_id=task_id, attempt_id=attempt_id,
            recorded_at=effective)


def _unavailable(path_text: str, reason: str, *,
                 bytes_consumed: int = 0) -> RolloutUsage:
    return RolloutUsage(
        path=path_text, available=False, reason=reason,
        session_id=None, forked_from_id=None, model=None, provider=None,
        input_tokens=None, output_tokens=None, total_tokens=None,
        cached_input_tokens=None, cache_write_input_tokens=None,
        reasoning_output_tokens=None, response_count=None,
        ledger_digest=None, bytes_consumed=bytes_consumed,
        recorded_at=None, thread_token_usage=None, token_count_totals=None,
        cross_check_notes=(), attested_model=None, attested_response_at=None)


def parse_codex_rollout(path: str | os.PathLike[str], *,
                        max_bytes: int = DEFAULT_MAX_ROLLOUT_BYTES,
                        max_lines: int = DEFAULT_MAX_ROLLOUT_LINES,
                        max_line_bytes: int = DEFAULT_MAX_LINE_BYTES,
                        ) -> RolloutUsage:
    """Parse ONE codex rollout ledger; pure, read-only, bounded.

    The file is only ever OPENED for reading, within the hard limits above;
    nothing is written anywhere.  Structural failures (missing file, broken
    JSON, a usage record missing any required field, exceeding a limit, no
    usage observation) degrade to an ``unavailable`` result — NULL, never 0.
    Credential-shaped paths are refused before any open, and credential-shaped
    ledger facts (session id, model, provider) fail closed with
    :class:`ValidationError`.
    """

    max_bytes = _validate_bound("max_bytes", max_bytes)
    max_lines = _validate_bound("max_lines", max_lines)
    max_line_bytes = _validate_bound("max_line_bytes", max_line_bytes)
    try:
        path_text = os.fspath(path)  # type: ignore[arg-type]
    except TypeError as exc:
        raise ValidationError("path must be a string or os.PathLike") from exc
    if not isinstance(path_text, str) or not path_text.strip():
        raise ValidationError("path must be a non-empty string")
    path_text = path_text.strip()
    _refuse_credential_path(path_text)

    try:
        handle = open(path_text, "rb")
    except OSError:
        return _unavailable(path_text, "ledger file does not exist or is not readable")

    with handle:
        return _parse_handle(handle, path_text, max_bytes, max_lines, max_line_bytes)


def _parse_handle(handle, path_text, max_bytes, max_lines, max_line_bytes, *, strict=False):
    totals = {name: 0 for name in _USAGE_REQUIRED_FIELDS}
    total_sum: int | None = 0
    total_seen = 0
    responses = 0
    line_no = 0
    consumed = 0
    # Incremental digest of the EXACT bytes consumed (never re-read after the
    # fact: the consumed bytes are the ledger identity, TOCTOU-safe).
    ledger_hash = hashlib.sha256()
    session_id: str | None = None
    forked_from_id: str | None = None
    model: str | None = None
    provider: str | None = None
    recorded_at: str | None = None
    thread_usage: dict[str, Any] | None = None
    token_count_totals: dict[str, Any] | None = None
    token_count_seen = False
    compacted_seen = 0
    session_meta_seen = False
    failure: str | None = None
    buffer = b""
    # Keep attestation stricter than the descriptive usage projection.
    filename_match = _ROLLOUT.fullmatch(Path(path_text).name)
    attestation_valid = filename_match is not None
    attested_model: str | None = None
    last_response: datetime | None = None

    def _overflow(reason: str) -> None:
        nonlocal failure
        if failure is None:
            failure = reason

    def _process(raw: bytes) -> None:
        nonlocal session_id, forked_from_id, model, provider, recorded_at
        nonlocal thread_usage, token_count_totals, token_count_seen
        nonlocal compacted_seen, total_sum, total_seen, responses
        nonlocal session_meta_seen
        nonlocal attestation_valid, attested_model, last_response
        line = raw.rstrip(b"\r")
        if not line.strip():
            return
        try:
            entry = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            _overflow(f"line {line_no} is not valid JSON")
            return
        if not isinstance(entry, dict):
            _overflow(f"line {line_no} is not a JSON object")
            return
        kind = entry.get("type")
        payload = entry.get("payload")
        if not isinstance(kind, str) and (strict or isinstance(kind, (list, dict))):
            _overflow(f"line {line_no} has no valid type")
            return
        if kind in _KNOWN_ENTRY_TYPES and not isinstance(payload, dict):
            _overflow(f"line {line_no} ({kind}) carries a malformed payload")
            return
        stamp = _normalize_ledger_timestamp(entry.get("timestamp"))
        if stamp is not None:
            recorded_at = stamp
        if failure is not None:
            return  # already failed: stop interpreting, keep the first reason
        if kind == "token_usage_record":
            _consume_usage_record(payload, line_no)
            response = _normalize_ledger_timestamp(entry.get("timestamp"), require_zone=True)
            if not response or not attested_model:
                attestation_valid = False
            else:
                instant = datetime.fromisoformat(response)
                if last_response is not None and instant < last_response:
                    attestation_valid = False
                last_response = instant
        elif kind == "session_meta":
            # The FIRST session_meta describes this file's OWN session (its id
            # matches the rollout filename); later session_meta entries are
            # fork/resume lineage (parent threads) and never override it —
            # corpus-verified: in every multi-meta rollout the first id is the
            # file's own session and the last one is not.
            if not session_meta_seen:
                session_meta_seen = True
                candidate = payload.get("id")
                if not strict and (not isinstance(candidate, str) or not candidate.strip()):
                    candidate = payload.get("session_id")
                if isinstance(candidate, str) and candidate.strip():
                    session_id = candidate if strict else candidate.strip()
                forked = payload.get("forked_from_id")
                if isinstance(forked, str) and forked.strip():
                    forked_from_id = forked.strip()
                elif strict and forked not in (None, ""):
                    _overflow("invalid fork identity")
                label = _safe_optional_name(payload.get("model_provider"))
                if label is not None:
                    provider = label
                if (not filename_match or payload.get("id") != filename_match[1]
                        or payload.get("model_provider") != "openai"
                        or forked not in (None, "")):
                    attestation_valid = False
            else:
                # Later metadata can introduce parent or resumed session history.
                attestation_valid = False
        elif kind == "turn_context":
            label = _safe_optional_name(payload.get("model"))
            if label is not None:
                model = label
            if (not session_meta_seen or not label or label != payload.get("model")
                    or attested_model not in (None, label)):
                attestation_valid = False
            attested_model = label
        elif kind == "event_msg":
            # token_count events are CROSS-CHECK references only: they never
            # enter a token dimension (the per-response usage records do).
            if payload.get("type") == "token_count":
                info = payload.get("info")
                if isinstance(info, dict):
                    reference = info.get("total_token_usage")
                    if isinstance(reference, dict):
                        token_count_totals = dict(reference)
                        token_count_seen = True
        elif kind == "compacted":
            # latest_token_usage_record is a REPLAY of an already-counted
            # usage record: summing it would double-count, so it is excluded
            # from every token dimension and merely noted.
            compacted_seen += 1

    def _consume_usage_record(payload: Mapping[str, Any], number: int) -> None:
        nonlocal total_sum, total_seen, responses, thread_usage
        source_usage = payload.get("usage")
        if not isinstance(source_usage, dict):
            _overflow(f"usage record {number} carries no usage object")
            return
        for name in _USAGE_REQUIRED_FIELDS:
            if name not in source_usage:
                _overflow(f"usage record {number} is missing field {name}")
                return
            if not _valid_quantity(source_usage[name]):
                _overflow(f"usage record {number} has an invalid value for {name}")
                return
        declared_total = source_usage.get("total_tokens")
        if "total_tokens" in source_usage and not _valid_quantity(declared_total):
            _overflow(f"usage record {number} has an invalid value for total_tokens")
            return
        for name in _USAGE_REQUIRED_FIELDS:
            totals[name] += source_usage[name]
        responses += 1
        if declared_total is not None:
            total_sum = (total_sum or 0) + declared_total  # type: ignore[operator]
            total_seen += 1
        reference = payload.get("thread_token_usage")
        if isinstance(reference, dict):
            # Cross-check reference only — never merged into the sums.
            thread_usage = dict(reference)

    while failure is None:
        chunk = handle.read(1 << 16)
        if not chunk:
            break
        consumed += len(chunk)
        ledger_hash.update(chunk)
        if consumed > max_bytes:
            _overflow(f"ledger exceeds the bounded read limit of {max_bytes} bytes")
            break
        buffer += chunk
        while b"\n" in buffer:
            raw, buffer = buffer.split(b"\n", 1)
            line_no += 1
            if line_no > max_lines:
                _overflow(f"ledger exceeds the bounded line count of {max_lines}")
                break
            if len(raw) > max_line_bytes:
                _overflow(f"line {line_no} exceeds the bounded line size of {max_line_bytes} bytes")
                break
            _process(raw)
        if len(buffer) > max_line_bytes:
            _overflow(f"line {line_no + 1} exceeds the bounded line size of {max_line_bytes} bytes")
    if failure is None and buffer:
        line_no += 1
        if line_no > max_lines:
            _overflow(f"ledger exceeds the bounded line count of {max_lines}")
        elif len(buffer) > max_line_bytes:
            _overflow(f"line {line_no} exceeds the bounded line size of {max_line_bytes} bytes")
        else:
            _process(buffer)

    if failure is not None:
        return _unavailable(path_text, failure, bytes_consumed=consumed)
    if responses == 0:
        return _unavailable(
            path_text, "ledger carries no usage observations",
            bytes_consumed=consumed)

    # Only facts this module could PERSIST are screened for credential shape;
    # conversation content inside the ledger is never persisted, so it is
    # never screened (screening it would reject legitimate rollouts that
    # merely quote keys).
    _reject_secrets({"session_id": session_id, "forked_from_id": forked_from_id,
                     "model": model, "provider": provider})

    notes: list[str] = []
    if total_seen == responses and total_sum is not None:
        parts = totals["input_tokens"] + totals["output_tokens"]
        if total_sum == parts:
            notes.append("aggregate total_tokens equals input+output (cross-check consistent)")
        else:
            notes.append(
                f"aggregate total_tokens ({total_sum}) does not equal input+output "
                f"({parts}); both are reported facts, kept uncorrected")
    elif total_seen:
        notes.append("only some usage records declared total_tokens; aggregate total stays NULL")
    else:
        notes.append("no usage record declared total_tokens; aggregate total stays NULL")

    if forked_from_id is not None:
        notes.append(
            f"ledger is a fork of {forked_from_id}: thread_token_usage may name "
            "different facts (observed fork anomaly); sources are never merged")
    if thread_usage is not None:
        comparable = ("input_tokens", "output_tokens", "total_tokens",
                      "cached_input_tokens", "cache_write_input_tokens",
                      "reasoning_output_tokens")
        expected = dict(totals)
        if total_seen == responses and total_sum is not None:
            expected["total_tokens"] = total_sum
        differs = [name for name in comparable
                   if name in thread_usage and name in expected
                   and thread_usage[name] != expected[name]]
        if not differs:
            notes.append("thread_token_usage matches the per-response sum (cross-check)")
        else:
            notes.append(
                "thread_token_usage MISMATCHES the per-response sum "
                f"({', '.join(sorted(differs))}); cross-check note only, never merged")
    else:
        notes.append("ledger carries no thread_token_usage reference; cross-check unavailable")
    if token_count_seen:
        notes.append("token_count event(s) seen: cross-check reference only, never in token dimensions")
    if compacted_seen:
        notes.append(
            f"{compacted_seen} compacted entr(ies) carrying a replayed usage record: "
            "excluded from token dimensions to avoid double counting")

    if not attestation_valid or last_response is None:
        attested_model = None
        last_response = None

    return RolloutUsage(
        path=path_text, available=True, reason=None,
        session_id=session_id, forked_from_id=forked_from_id,
        model=model, provider=provider,
        input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"],
        # total stays NULL unless EVERY usage record declared it: the
        # collector never derives a total out of thin air.
        total_tokens=total_sum if total_seen == responses and total_sum is not None else None,
        cached_input_tokens=totals["cached_input_tokens"],
        cache_write_input_tokens=totals["cache_write_input_tokens"],
        reasoning_output_tokens=totals["reasoning_output_tokens"],
        response_count=responses,
        ledger_digest=ledger_hash.hexdigest(),
        bytes_consumed=consumed, recorded_at=recorded_at,
        thread_token_usage=thread_usage, token_count_totals=token_count_totals,
        cross_check_notes=tuple(notes), attested_model=attested_model,
        attested_response_at=_iso(last_response) if last_response else None)


# ---------------------------------------------------------------------------
# Harness-aware ledger reading (Lane B P2 parameterization)
# ---------------------------------------------------------------------------

_UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
_ROLLOUT = re.compile(r"rollout-.+-(" + _UUID + r")\.jsonl")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def default_sessions_root() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def _check_path(path: Path) -> None:
    _refuse_credential_path(str(path).casefold())
    if ".." in path.parts or "\x00" in str(path):
        raise ValidationError("ledger_refused")


@contextmanager
def _directory(path: Path):
    """Pin every component, including those leading to the sessions root."""
    _check_path(path)
    fd = os.open(path.anchor or ".", _DIR_FLAGS)
    try:
        for part in path.parts[int(bool(path.anchor)):]:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _discover(root: Path, native: str) -> Path:
    matches = []
    remaining = 50_000

    def visit(fd, parent, depth):
        nonlocal remaining
        with os.scandir(fd) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValidationError("ledger_refused")
                name = entry.name
                if depth == 3:
                    match = _ROLLOUT.fullmatch(name)
                    if match and match[1] == native:
                        matches.append(parent / name)
                        if len(matches) > 1:
                            raise ValidationError("ambiguous_session")
                elif re.fullmatch(r"[0-9]{4}" if depth == 0 else r"[0-9]{2}", name):
                    child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                    try:
                        visit(child, parent / name, depth + 1)
                    finally:
                        os.close(child)

    with _directory(root) as fd:
        visit(fd, root, 0)
    if not matches:
        raise FileNotFoundError
    return matches[0]


def _regular(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValidationError("ledger_refused")
    return info.st_size, info.st_mtime_ns, info.st_ino


# A4 Phase-1 real-format reader for Claude provider-attestation probes only.
# Grants no worker accounting authority, token billing, or native CLI gate.
_CLAUDE_MAX_BYTES = DEFAULT_MAX_ROLLOUT_BYTES
_CLAUDE_MAX_LINES = DEFAULT_MAX_ROLLOUT_LINES
_CLAUDE_MAX_LINE_BYTES = DEFAULT_MAX_LINE_BYTES
_CLAUDE_MAX_INT = 2**63 - 1
_CLAUDE_GRAPH_TYPES = frozenset({"user", "attachment", "assistant", "system"})
_CLAUDE_ROUTE_TYPE = "api-request-route"
_CLAUDE_METADATA_TYPES = frozenset({
    "mode", "permission-mode", "file-history-snapshot", "file-history-delta",
    "atis-latch",
    "last-prompt", "api-request-shape", "api-request-blob", "api-request",
    "session-owner", "ai-title", "tools-used", "queue-operation",
    "call-started", "cost-state",
})
_CLAUDE_METADATA_OPTIONAL_SESSION_ID = frozenset({
    "file-history-snapshot", "file-history-delta",
})
_CLAUDE_ROUTE_REQUIRED = frozenset({"type", "sessionId", "provider"})
_CLAUDE_ROUTE_FIELDS = _CLAUDE_ROUTE_REQUIRED | frozenset({"credential"})
_CLAUDE_GRAPH_REQUIRED = frozenset({
    "type", "uuid", "parentUuid", "sessionId", "isSidechain", "timestamp",
})
_CLAUDE_ASSISTANT_REQUIRED = _CLAUDE_GRAPH_REQUIRED | frozenset({
    "message", "apiBlockIndex",
})
_CLAUDE_ASSISTANT_FIELDS = _CLAUDE_ASSISTANT_REQUIRED | frozenset({
    "cwd", "effort", "entrypoint", "gitBranch",
    "perTurnEffort", "requestId", "requestRef", "requestedModel", "userType",
    "version", "attributionSkill", "madeBy", "promptCacheRequested",
    "thinkingDisplay", "thinkingDurationMs", "toolInputStreamMs",
    "wireToolInputs", "wireIngestContext", "forkedFromSessionId", "isApiErrorMessage",
    # 2.1.348 legacy top-level metadata keys (allowed structurally, not used for attestation).
    "serverClassifierRequest", "session_id",
})
_CLAUDE_MESSAGE_REQUIRED = frozenset({
    "id", "role", "model", "stop_reason", "usage",
})
_CLAUDE_MESSAGE_FIELDS = _CLAUDE_MESSAGE_REQUIRED | frozenset({
    "type", "content", "container", "context_management", "diagnostics",
    "input_transformations", "stop_details", "stop_sequence", "provider",
})
_CLAUDE_STOP_REASONS = frozenset({"tool_use", "end_turn"})
_CLAUDE_USAGE_REQUIRED = frozenset({"input_tokens", "output_tokens"})
_CLAUDE_USAGE_FIELDS = _CLAUDE_USAGE_REQUIRED | frozenset({
    "cache_creation_input_tokens", "cache_read_input_tokens",
    "cache_creation", "output_tokens_details", "server_tool_use",
    "service_tier", "inference_geo", "iterations", "speed", "fallback_credit",
})
_CLAUDE_MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_CLAUDE_TIME = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")


def _valid_claude_quantity(value: Any) -> bool:
    return _valid_quantity(value) and value <= _CLAUDE_MAX_INT


def default_claude_sessions_root() -> Path:
    try:
        import pwd
        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        if home.is_absolute():
            return home / ".claude" / "projects"
    except (ImportError, AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    raise ValidationError("ledger_refused")


def _claude_model(value: object) -> bool:
    return (isinstance(value, str)
            and re.fullmatch(r"claude-[a-z0-9][a-z0-9._-]{0,119}", value) is not None
            and _safe_optional_name(value) == value and not _SECRET_TEXT.search(value))


def _claude_timestamp(value: object) -> str | None:
    match = isinstance(value, str) and _CLAUDE_TIME.fullmatch(value)
    if not match:
        return None
    seconds, fraction, zone = match.groups()
    # Python 3.10 fromisoformat only accepts three or six fractional digits.
    if fraction:
        seconds += "." + fraction.ljust(6, "0")
    try:
        return _normalize_ledger_timestamp(seconds + zone, require_zone=True)
    except OverflowError:
        return None


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _invalid_constant(value):
    raise ValueError("invalid JSON constant")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON float")
    return value


_CLAUDE_PROJECT_KEY = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,254}")
_CLAUDE_LOGICAL_LEDGER_PREFIX = "claude-session://"
_CLAUDE_CLOCK_SKEW = timedelta(seconds=60)
_CLAUDE_USAGE_MAX_DEPTH = 16
_CLAUDE_USAGE_MAX_NODES = 1024
_CLAUDE_USAGE_MAX_BYTES = 65_536
_CLAUDE_MAX_DISTINCT_CWDS = 256


def _claude_logical_ledger_ref(session_id: str) -> str:
    return f"{_CLAUDE_LOGICAL_LEDGER_PREFIX}{session_id}"


def _is_legacy_claude_ledger_path(path_text: str) -> bool:
    return (isinstance(path_text, str) and bool(path_text)
            and not path_text.startswith(_CLAUDE_LOGICAL_LEDGER_PREFIX)
            and (path_text.startswith("/") or "/" in path_text or "\\" in path_text))


def _claude_usage_digest(counts: dict[str, Any]) -> str:
    """Return a fixed-length SHA-256 digest of a bounded usage mapping.

    Uses iterative traversal to enforce depth/node bounds without risking
    Python recursion, and bounds serialized UTF-8 byte length.
    """
    stack: list[tuple[Any, int]] = [(counts, 0)]
    nodes = 0
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if depth > _CLAUDE_USAGE_MAX_DEPTH or nodes > _CLAUDE_USAGE_MAX_NODES:
            raise ValueError("usage exceeds complexity bounds")
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError("non-string usage key")
                stack.append((child, depth + 1))
        elif isinstance(value, list):
            for item in value:
                stack.append((item, depth + 1))
    serialized = json.dumps(
        counts, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    if len(serialized) > _CLAUDE_USAGE_MAX_BYTES:
        raise ValueError("usage exceeds serialized byte bound")
    return hashlib.sha256(serialized).hexdigest()


def _normalize_trusted_dir(raw: object) -> Path | None:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        return None
    candidate = Path(raw)
    if not candidate.is_absolute() or ".." in candidate.parts:
        return None
    try:
        return candidate.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def _parse_claude_handle(stream, path_text: str, native: str, *,
                         include_usage: bool = False,
                         attribution: dict[str, Any] | None = None) -> RolloutUsage:
    digest = hashlib.sha256()
    size = route_count = 0
    total_inputs = total_outputs = total_cache_create = total_cache_read = 0
    all_cache_create = all_cache_read = True
    model = timestamp = active_mid = None
    first_assistant_dt: datetime | None = None
    last_assistant_dt: datetime | None = None
    cwds: set[str] = set()
    cwd_missing = cwd_invalid = False
    end_turn_seen = False
    seen_graph_uuids: set[str] = set()
    closed_mids: set[str] = set()
    groups: dict[str, list[Any]] = {}
    invalid = _unavailable(path_text, "ledger_invalid")
    unattributed = _unavailable(path_text, "ledger_unattributed")
    for index in range(_CLAUDE_MAX_LINES + 1):
        raw = stream.readline(_CLAUDE_MAX_LINE_BYTES + 1)
        if not raw:
            break
        size += len(raw)
        if (index == _CLAUDE_MAX_LINES or size > _CLAUDE_MAX_BYTES
                or len(raw) > _CLAUDE_MAX_LINE_BYTES or not raw.endswith(b"\n")):
            return invalid
        digest.update(raw)
        try:
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                             parse_constant=_invalid_constant,
                             parse_float=_finite_float)
        except (ValueError, RecursionError, OverflowError):
            return invalid
        if not isinstance(row, dict):
            return invalid
        kind = row.get("type")
        if not isinstance(kind, str):
            return unattributed
        if kind in _CLAUDE_METADATA_TYPES:
            if "sessionId" in row:
                if row["sessionId"] != native:
                    return unattributed
            elif kind not in _CLAUDE_METADATA_OPTIONAL_SESSION_ID:
                return unattributed
            continue
        if kind == _CLAUDE_ROUTE_TYPE:
            if (not (_CLAUDE_ROUTE_REQUIRED <= row.keys() <= _CLAUDE_ROUTE_FIELDS)
                    or row["sessionId"] != native or row["provider"] != "anthropic"):
                return unattributed
            route_count += 1
            continue
        if kind not in _CLAUDE_GRAPH_TYPES:
            return unattributed
        if not (_CLAUDE_GRAPH_REQUIRED <= row.keys()):
            return unattributed
        uid = row["uuid"]
        parent_uid = row["parentUuid"]
        if (not isinstance(uid, str) or not re.fullmatch(_UUID, uid)
                or uid in seen_graph_uuids
                or row["sessionId"] != native
                or row["isSidechain"] is not False
                or row.get("forkedFromSessionId") is not None):
            return unattributed
        if not seen_graph_uuids:
            if parent_uid is not None:
                return unattributed
        elif not isinstance(parent_uid, str) or parent_uid not in seen_graph_uuids:
            return unattributed
        current = _claude_timestamp(row["timestamp"])
        if current is None:
            return unattributed
        seen_graph_uuids.add(uid)
        if kind != "assistant":
            continue
        if (not (_CLAUDE_ASSISTANT_REQUIRED <= row.keys() <= _CLAUDE_ASSISTANT_FIELDS)
                or ("isApiErrorMessage" in row and row["isApiErrorMessage"] is not False)
                or ("session_id" in row and (not isinstance(row["session_id"], str)
                                             or row["session_id"] != native))):
            return unattributed
        message = row.get("message")
        if (not isinstance(message, dict)
                or not (_CLAUDE_MESSAGE_REQUIRED <= message.keys() <= _CLAUDE_MESSAGE_FIELDS)
                or ("provider" in message and message["provider"] != "anthropic")
                or ("type" in message and message["type"] != "message")):
            return unattributed
        mid = message["id"]
        label = message["model"]
        stop_reason = message["stop_reason"]
        counts = message["usage"]
        if (not isinstance(mid, str) or not _CLAUDE_MESSAGE_ID.fullmatch(mid)
                or message["role"] != "assistant"
                or not isinstance(stop_reason, str) or stop_reason not in _CLAUDE_STOP_REASONS
                or not _claude_model(label) or (model is not None and label != model)
                or not isinstance(counts, dict)
                or not (_CLAUDE_USAGE_REQUIRED <= counts.keys() <= _CLAUDE_USAGE_FIELDS)):
            return unattributed
        in_tok, out_tok = counts["input_tokens"], counts["output_tokens"]
        if (not (_valid_claude_quantity(in_tok) and _valid_claude_quantity(out_tok))
                or in_tok + out_tok > _CLAUDE_MAX_INT):
            return unattributed
        cache_create = counts.get("cache_creation_input_tokens")
        cache_read = counts.get("cache_read_input_tokens")
        if "cache_creation_input_tokens" in counts and not _valid_claude_quantity(cache_create):
            return unattributed
        if "cache_read_input_tokens" in counts and not _valid_claude_quantity(cache_read):
            return unattributed
        block_idx = row["apiBlockIndex"]
        if not _valid_claude_quantity(block_idx):
            return unattributed
        current_dt = datetime.fromisoformat(current)
        if last_assistant_dt is not None and current_dt < last_assistant_dt:
            return unattributed
        if active_mid is not None and mid != active_mid:
            closed_mids.add(active_mid)
        if mid in closed_mids:
            return unattributed
        try:
            usage_hash = _claude_usage_digest(counts)
        except (RecursionError, OverflowError, ValueError, TypeError):
            return invalid
        usage_sig = (
            in_tok,
            out_tok,
            cache_create if "cache_creation_input_tokens" in counts else None,
            cache_read if "cache_read_input_tokens" in counts else None,
            usage_hash,
        )
        if mid not in groups:
            if block_idx != 0:
                return unattributed
            total_inputs += in_tok
            total_outputs += out_tok
            if total_inputs + total_outputs > _CLAUDE_MAX_INT:
                return unattributed
            if cache_create is not None:
                total_cache_create += cache_create
                if total_cache_create > _CLAUDE_MAX_INT:
                    return unattributed
            else:
                all_cache_create = False
            if cache_read is not None:
                total_cache_read += cache_read
                if total_cache_read > _CLAUDE_MAX_INT:
                    return unattributed
            else:
                all_cache_read = False
            groups[mid] = [label, stop_reason, usage_sig, 1, uid]
        else:
            group = groups[mid]
            if (group[0] != label or group[1] != stop_reason
                    or group[2] != usage_sig or block_idx != group[3]
                    or parent_uid != group[4]):
                return unattributed
            group[3] += 1
            group[4] = uid
        if include_usage and attribution is not None:
            if "cwd" not in row or row["cwd"] is None:
                cwd_missing = True
            else:
                raw_cwd = row["cwd"]
                if (not isinstance(raw_cwd, str) or not raw_cwd.strip()
                        or "\x00" in raw_cwd or len(cwds) >= _CLAUDE_MAX_DISTINCT_CWDS):
                    cwd_invalid = True
                else:
                    cwds.add(raw_cwd)
        if first_assistant_dt is None:
            first_assistant_dt = current_dt
        active_mid = mid
        last_assistant_dt = current_dt
        timestamp, model = current, label
        if stop_reason == "end_turn":
            end_turn_seen = True
    if not groups or not end_turn_seen or route_count == 0:
        return unattributed
    if include_usage and attribution is not None:
        attribution["cwds"] = frozenset(cwds)
        attribution["cwd_missing"] = cwd_missing
        attribution["cwd_invalid"] = cwd_invalid
        attribution["first_response_at"] = first_assistant_dt
        attribution["last_response_at"] = last_assistant_dt
    if include_usage:
        input_tokens: int | None = total_inputs
        output_tokens: int | None = total_outputs
        total_tokens: int | None = total_inputs + total_outputs
        cached_input_tokens: int | None = total_cache_read if all_cache_read else None
        cache_write_input_tokens: int | None = (
            total_cache_create if all_cache_create else None
        )
    else:
        input_tokens = output_tokens = total_tokens = None
        cached_input_tokens = cache_write_input_tokens = None
    return RolloutUsage(
        path=path_text, available=True, reason=None, session_id=native, forked_from_id=None,
        model=model, provider="anthropic", input_tokens=input_tokens, output_tokens=output_tokens,
        total_tokens=total_tokens, cached_input_tokens=cached_input_tokens,
        cache_write_input_tokens=cache_write_input_tokens,
        reasoning_output_tokens=None, response_count=len(groups), ledger_digest=digest.hexdigest(),
        bytes_consumed=size, recorded_at=timestamp, thread_token_usage=None, token_count_totals=None,
        cross_check_notes=(), attested_model=model, attested_response_at=timestamp)


def _claude_permissions(info):
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValidationError("ledger_refused")


def _claude_identity(info):
    return (info.st_dev, info.st_ino, info.st_nlink, info.st_uid, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def _claude_project_directory(root: Path, key: str):
    with _directory(root) as root_fd:
        _claude_permissions(os.fstat(root_fd))
        parent = os.open(key, _DIR_FLAGS, dir_fd=root_fd)
        try:
            _claude_permissions(os.fstat(parent))
            yield parent
        finally:
            os.close(parent)


def _discover_claude_rollout(root: Path, native: str, *,
                             max_entries: int = 50_000) -> Path:
    """Bounded 1-layer safe discovery of ``root/<project-key>/<native>.jsonl``."""
    _validate_bound("max_entries", max_entries)
    try:
        _check_path(root)
        _reject_secrets(_require_text(str(root), "ledger_path"))
    except ValidationError:
        raise ValidationError("ledger_refused") from None
    if (not root.is_absolute()
            or not isinstance(native, str)
            or not re.fullmatch(_UUID, native)):
        raise ValidationError("ledger_refused")
    target = native + ".jsonl"
    matches: list[Path] = []
    remaining = max_entries
    try:
        with _directory(root) as root_fd:
            _claude_permissions(os.fstat(root_fd))
            with os.scandir(root_fd) as entries:
                for entry in entries:
                    remaining -= 1
                    if remaining < 0:
                        raise ValidationError("ledger_refused")
                    name = entry.name
                    if not _CLAUDE_PROJECT_KEY.fullmatch(name):
                        continue
                    try:
                        entry_info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISLNK(entry_info.st_mode):
                        raise ValidationError("ledger_refused")
                    if not stat.S_ISDIR(entry_info.st_mode):
                        continue
                    try:
                        child = os.open(name, _DIR_FLAGS, dir_fd=root_fd)
                    except FileNotFoundError:
                        continue
                    try:
                        _claude_permissions(os.fstat(child))
                        try:
                            target_info = os.stat(target, dir_fd=child, follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        _regular(target_info)
                        _claude_permissions(target_info)
                        matches.append(root / name / target)
                        if len(matches) > 1:
                            raise ValidationError("ambiguous_session")
                    finally:
                        os.close(child)
    except (FileNotFoundError, ValidationError):
        raise
    except OSError:
        raise ValidationError("ledger_refused") from None
    if not matches:
        raise FileNotFoundError
    return matches[0]


def _read_claude_rollout(path: Path, *, sessions_root: Path,
                         include_usage: bool = False,
                         attribution: dict[str, Any] | None = None) -> RolloutUsage:
    text = str(path)
    try:
        for item in (sessions_root, path):
            _check_path(item)
            _reject_secrets(_require_text(str(item), "ledger_path"))
        if (not sessions_root.is_absolute() or path.parent.parent != sessions_root
                or not _CLAUDE_PROJECT_KEY.fullmatch(path.parent.name)
                or not re.fullmatch(_UUID + r"\.jsonl", path.name)):
            raise ValidationError("ledger_refused")
        with _claude_project_directory(sessions_root, path.parent.name) as parent:
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            _regular(info)
            _claude_permissions(info)
            before = _claude_identity(info)
            fd = os.open(path.name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK,
                         dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                if _claude_identity(os.fstat(fd)) != before:
                    raise ValidationError("ledger_refused")
                if info.st_size > _CLAUDE_MAX_BYTES:
                    return _unavailable(text, "ledger_invalid")
                result = (
                    _parse_claude_handle(
                        stream, text, path.stem, include_usage=True,
                        attribution=attribution)
                    if include_usage
                    else _parse_claude_handle(stream, text, path.stem)
                )
                try:
                    after = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    return _unavailable(text, "ledger_changed")
                if before != _claude_identity(os.fstat(fd)) or before != _claude_identity(after):
                    return _unavailable(text, "ledger_changed")
                return result
    except FileNotFoundError:
        return _unavailable(text, "ledger_missing")
    except (OSError, ValidationError, ValueError):
        raise ValidationError("ledger_refused") from None


def read_session_ledger(harness: str, path: str | os.PathLike[str], *,
                        sessions_root: Path) -> RolloutUsage | None:
    """Read an explicit rollout through one pinned descriptor, or skip unsupported readers."""
    kind = _require_harness(harness)
    if kind in {HARNESS_OPENCODE, HARNESS_AGY}:
        return None
    if kind == HARNESS_CLAUDE:
        return _read_claude_rollout(Path(path), sessions_root=Path(sessions_root))
    path = Path(path)
    root = Path(sessions_root)
    _check_path(path)
    _check_path(root)
    if not path.is_relative_to(root):
        raise ValidationError("ledger_refused")
    parts = path.relative_to(root).parts
    if (len(parts) != 4 or not _ROLLOUT.fullmatch(path.name)
            or not re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", "/".join(parts[:3]))):
        raise ValidationError("ledger_refused")
    _reject_secrets(_require_text(str(path), "ledger_path"))
    try:
        with _directory(path.parent) as parent:
            _regular(os.stat(path.name, dir_fd=parent, follow_symlinks=False))
            fd = os.open(path.name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK,
                         dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            before = _regular(os.fstat(fd))
            if before[0] > DEFAULT_MAX_ROLLOUT_BYTES:
                return _unavailable(str(path), "ledger_invalid")
            try:
                result = _parse_handle(stream, str(path),
                                       DEFAULT_MAX_ROLLOUT_BYTES, DEFAULT_MAX_ROLLOUT_LINES,
                                       DEFAULT_MAX_LINE_BYTES, strict=True)
            except (RecursionError, OverflowError, ValidationError, UnicodeError):
                result = _unavailable(str(path), "ledger_invalid")
            if before != _regular(os.fstat(stream.fileno())):
                return _unavailable(str(path), "ledger_changed")
            return result
    except FileNotFoundError:
        return _unavailable(str(path), "ledger_missing")
    except OSError as exc:
        raise ValidationError("ledger_refused") from exc


# ---------------------------------------------------------------------------
# Session binding (Attempt <-> native session <-> consumed ledger digest)
# ---------------------------------------------------------------------------

def emit_session_binding(conn, project_id: str, *, attempt_id: str,
                         native_session_id: str, ledger_path: str,
                         ledger_digest: str, harness: str = HARNESS_CODEX,
                         task_id: str | None = None,
                         clock: Clock | None = None) -> events.Event:
    """Append the ``usage.session_binding`` event for one collected ledger.

    Payload: ``{attempt_id, harness, native_session_id, ledger_ref{path,
    digest}, collected_at}`` (``schema_version=1``).  ``payload.harness`` is
    the caller's ``harness`` argument (one of codex/opencode/claude/agy; anything
    else is a :class:`ValidationError`); the event-id algorithm and the
    IDEMPOTENCY KEY are unchanged: ``(attempt_id, consumed ledger digest)``.
    Replaying the same collection returns the original event (``collected_at``
    stays the first-write provenance even under a later clock), while the same
    key naming different facts — project, task, native session, harness, path
    or digest — fails loudly with :class:`ConflictError`.  An unavailable
    ledger has no digest and therefore cannot be bound.

    The Attempt -> Task -> Project chain is validated BEFORE anything is
    written (replays included): an unknown Attempt or Task is a
    :class:`NotFoundError`, an Attempt outside ``project_id`` is not found in
    the project, and an explicit ``task_id`` that is not the Attempt's own
    Task is rejected.  When ``task_id`` is omitted the binding takes the
    Attempt's REAL Task; legacy bindings whose envelope ``task_id`` is NULL
    still replay as long as the reverse lookup resolves to that same Task,
    but a stored envelope naming a DIFFERENT task is a different fact.
    """

    project_id = require_entity_id(project_id)
    attempt_id = require_entity_id(attempt_id)
    native_session_id = _require_text(native_session_id, "native_session_id")
    ledger_path = _require_text(ledger_path, "ledger_path")
    ledger_digest = _require_digest(ledger_digest, "ledger_digest")
    harness = _require_harness(harness)
    if task_id is not None:
        task_id = require_entity_id(task_id)
    _refuse_credential_path(ledger_path)

    # Attempt -> Task -> Project, verified before any write or replay: the
    # binding may only attach to an Attempt that really lives in this project.
    attempt = domain.get_attempt(conn, attempt_id)
    task = domain.get_task(conn, attempt.task_id)
    if task.project_id != project_id:
        raise NotFoundError(f"attempt not found in project: {attempt_id}")
    if task_id is not None and task_id != task.id:
        raise ValidationError("attempt_id does not belong to task_id")
    bound_task_id = task.id

    payload = {
        "schema_version": 1,
        "attempt_id": attempt_id,
        "harness": harness,
        "native_session_id": native_session_id,
        "ledger_ref": {"path": ledger_path, "digest": ledger_digest},
        "collected_at": _iso(_now(clock)),
    }
    _reject_secrets(payload)
    key_digest = _digest({"attempt_id": attempt_id, "ledger_digest": ledger_digest})
    event_id = "evt-session-binding-" + key_digest[:40]
    try:
        existing = events.get_event(conn, event_id)
    except NotFoundError:
        existing = None
    if existing is not None:
        if existing.kind != SESSION_BINDING_EVENT:
            raise ConflictError(
                "session binding event id collides with a different event kind")
        if existing.project_id != project_id:
            raise ConflictError(
                "session binding idempotency key (attempt_id, ledger digest) "
                "already names different facts")
        # A legacy envelope may carry a NULL task_id: the reverse lookup above
        # resolves the Attempt's REAL Task, so NULL replays.  A stored
        # envelope naming a DIFFERENT task is a different fact.
        if existing.task_id is not None and existing.task_id != bound_task_id:
            raise ConflictError(
                "session binding idempotency key (attempt_id, ledger digest) "
                "already names different facts")
        try:
            stored = json.loads(existing.payload_json)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ConflictError("stored session binding payload is malformed") from exc
        stored_ref = stored.get("ledger_ref")
        stored_path = stored_ref.get("path") if isinstance(stored_ref, dict) else None
        path_matches = stored_path == ledger_path
        if (not path_matches and harness == HARNESS_CLAUDE
                and ledger_path == _claude_logical_ledger_ref(native_session_id)
                and _is_legacy_claude_ledger_path(stored_path)):
            path_matches = True
        same_identity = (
            isinstance(stored, dict)
            and stored.get("attempt_id") == attempt_id
            and stored.get("harness") == harness
            and stored.get("native_session_id") == native_session_id
            and isinstance(stored_ref, dict)
            and path_matches
            and stored_ref.get("digest") == ledger_digest)
        if not same_identity:
            raise ConflictError(
                "session binding idempotency key (attempt_id, ledger digest) "
                "already names different facts")
        # Replay: the key IS the identity; collected_at is first-write provenance.
        return existing
    event, _inserted = events.append_event_idempotent(
        conn, SESSION_BINDING_EVENT, project_id=project_id,
        task_id=bound_task_id,
        attempt_id=attempt_id, payload_json=_canonical(payload),
        event_id=event_id, clock=clock)
    return event


# ---------------------------------------------------------------------------
# Strict / advisory split (collector-authoritative dedup policy)
# ---------------------------------------------------------------------------

def split_strict_advisory(
        records: tuple[usage.UsageRecord, ...] | list[usage.UsageRecord],
        ) -> tuple[tuple[usage.UsageRecord, ...], tuple[usage.UsageRecord, ...]]:
    """Split records into (strict, advisory) by the M5-04 dedup policy.

    Records whose source is in :data:`teamcraft.usage.ADVISORY_USAGE_SOURCES`
    (worker self-reports) are ADVISORY: for an Attempt whose collector is
    authoritative they must never enter a strict total.  Every other source
    (session ledger, billing, durable ledgers) stays strict.  Pure function:
    nothing is filtered out silently — advisory records are returned, only
    demoted out of the strict accounting.
    """

    if isinstance(records, usage.UsageRecord) or not isinstance(records, (list, tuple)):
        raise ValidationError("split_strict_advisory expects a list or tuple of UsageRecord")
    strict: list[usage.UsageRecord] = []
    advisory: list[usage.UsageRecord] = []
    for record in records:
        if not isinstance(record, usage.UsageRecord):
            raise ValidationError("split_strict_advisory accepts UsageRecord instances only")
        if record.source in usage.ADVISORY_USAGE_SOURCES:
            advisory.append(record)
        else:
            strict.append(record)
    return tuple(strict), tuple(advisory)


@dataclass(frozen=True)
class _Identity:
    harness: str | None
    native: str | None = None
    role: str = "worker"
    locality: str | None = None
    reason: str | None = None
    applicable: bool = True
    session: str | None = None
    terminal: str | None = None
    pane: str | None = None
    project_root: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    selection: Mapping[str, Any] | None = None
    worktree_path: str | None = None


class CollectionPending(ConflictError):
    """The durable worker-native observation window remains open."""


class _RetryCollection(Exception):
    """Discard an observation whose native identity changed under it."""


def _native(agent):
    if isinstance(agent, dict) and isinstance(agent.get("value"), str):
        return agent["value"] or None
    return None


_NATIVE_PREFIX = {
    "member.native_window": "evt-wnw-",
    "member.native_verified": "evt-wnr-",
    "member.native_conflict": "evt-wnc-",
}


def _codex_worker_ledger(identity, root):
    path = _discover(root, identity.native)
    return read_session_ledger(identity.harness, path, sessions_root=root)


def _opencode_worker_ledger(identity, root):
    from .opencode_usage import read_opencode_session

    # The Codex sessions root never redirects a SQLite lookup.
    return read_opencode_session(
        identity.native, project_root=identity.project_root,
        started_at=identity.started_at, finished_at=identity.finished_at,
        selection=identity.selection)


def _agy_model_from_args(args_value: list[str]) -> str | None:
    """Derive a safe non-routed Antigravity model from explicit launch args.

    Accepted forms (no duplicate, conflicting, or unknown flags):
    - ``[]`` or ``["--no-server"]`` (returns ``None``)
    - ``["--model", "<safe-agy-model>"]`` with optional ``--no-server``
    - ``["--model=<safe-agy-model>"]`` with optional ``--no-server``

    Any other argument shape — duplicate/conflicting flags, unknown flags,
    session resume/continue flags, permission flags, or non-``gemini-*``
    model names — raises ``ValueError``.
    """
    if not args_value:
        return None
    from .agy_usage import is_agy_model

    model: str | None = None
    saw_no_server = False
    index = 0
    while index < len(args_value):
        arg = args_value[index]
        if arg == "--no-server":
            if saw_no_server:
                raise ValueError("duplicate agy --no-server argument")
            saw_no_server = True
            index += 1
        elif arg == "--model":
            if model is not None or index + 1 >= len(args_value):
                raise ValueError("ambiguous agy launch arguments")
            model = args_value[index + 1]
            index += 2
        elif arg.startswith("--model="):
            if model is not None:
                raise ValueError("ambiguous agy launch arguments")
            model = arg[len("--model="):]
            index += 1
        else:
            raise ValueError("ambiguous agy launch arguments")
    if model is not None and not is_agy_model(model):
        raise ValueError("unsafe agy model argument")
    return model


def _agy_worker_ledger(identity, _root):
    from .agy_usage import read_agy_session

    return read_agy_session(
        identity.native, started_at=identity.started_at,
        finished_at=identity.finished_at, selection=identity.selection)


def _claude_model_from_args(args_value: list[str]) -> str | None:
    """Derive a safe non-routed Claude model from explicit launch args.

    Accepted forms (no duplicate, conflicting, or unknown flags):
    - ``[]`` (returns ``None``)
    - ``["--model", "<safe-claude-model>"]``
    - ``["--model=<safe-claude-model>"]``

    Any other argument shape — session resume/continue/fork/print flags,
    duplicate/conflicting flags, unknown flags, or non-``claude-*`` model
    names — raises ``ValueError``.
    """
    if not args_value:
        return None
    model: str | None = None
    index = 0
    while index < len(args_value):
        arg = args_value[index]
        if arg == "--model":
            if model is not None or index + 1 >= len(args_value):
                raise ValueError("ambiguous claude launch arguments")
            model = args_value[index + 1]
            index += 2
        elif arg.startswith("--model="):
            if model is not None:
                raise ValueError("ambiguous claude launch arguments")
            model = arg[len("--model="):]
            index += 1
        else:
            raise ValueError("ambiguous claude launch arguments")
    if model is not None and not _claude_model(model):
        raise ValueError("unsafe claude model argument")
    return model


def _claude_worker_ledger(identity, _root):
    # Ignore the Codex sessions_root passed by the collector; resolve the
    # Claude projects root dynamically so tests can monkeypatch it safely.
    logical_path = _claude_logical_ledger_ref(identity.native)
    root = default_claude_sessions_root()
    path = _discover_claude_rollout(root, identity.native)
    attribution: dict[str, Any] = {}
    ledger = _read_claude_rollout(
        path, sessions_root=root, include_usage=True, attribution=attribution)
    if not ledger.available:
        return replace(ledger, path=logical_path)
    if ledger.session_id != identity.native or ledger.provider != "anthropic":
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    if identity.selection is not None:
        expected_provider = identity.selection.get("provider")
        expected_model = identity.selection.get("model")
        if ((expected_provider is not None and expected_provider != "anthropic")
                or (expected_model is not None and ledger.model != expected_model)):
            return _unavailable(
                logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    # M2-1: Working directory attribution (every assistant cwd must fall under
    # the trusted project_root or this Attempt's bound worktree_path).
    trusted_root = _normalize_trusted_dir(identity.project_root)
    if trusted_root is None:
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    allowed_roots = [trusted_root]
    if identity.worktree_path is not None:
        trusted_worktree = _normalize_trusted_dir(identity.worktree_path)
        if trusted_worktree is None:
            return _unavailable(
                logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
        allowed_roots.append(trusted_worktree)
    cwds = attribution.get("cwds") or frozenset()
    if attribution.get("cwd_missing") or attribution.get("cwd_invalid") or not cwds:
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    for raw_cwd in cwds:
        resolved_cwd = _normalize_trusted_dir(raw_cwd)
        if resolved_cwd is None or not any(
                resolved_cwd.is_relative_to(allowed) for allowed in allowed_roots):
            return _unavailable(
                logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    # M2-2: Attempt time-window attribution (first/last assistant responses
    # must fall within [started_at - skew, finished_at + skew]).
    start_iso = _normalize_ledger_timestamp(identity.started_at, require_zone=True)
    finish_iso = _normalize_ledger_timestamp(identity.finished_at, require_zone=True)
    first_dt = attribution.get("first_response_at")
    last_dt = attribution.get("last_response_at")
    if (start_iso is None or finish_iso is None
            or not isinstance(first_dt, datetime)
            or not isinstance(last_dt, datetime)):
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    started_dt = datetime.fromisoformat(start_iso)
    finished_dt = datetime.fromisoformat(finish_iso)
    if finished_dt < started_dt:
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    if (first_dt < started_dt - _CLAUDE_CLOCK_SKEW
            or last_dt > finished_dt + _CLAUDE_CLOCK_SKEW):
        return _unavailable(
            logical_path, "ambiguous_session", bytes_consumed=ledger.bytes_consumed)
    # M1: Never persist or project the raw filesystem path in Phase-2 bindings.
    return replace(ledger, path=logical_path)


@dataclass(frozen=True)
class _WorkerPolicy:
    pattern: re.Pattern
    sources: tuple[str | None, ...]
    reader: Callable[[_Identity, Path], RolloutUsage | None]


_WORKER_POLICIES = {
    HARNESS_CODEX: _WorkerPolicy(re.compile(_UUID), (None, "herdr:codex"), _codex_worker_ledger),
    HARNESS_OPENCODE: _WorkerPolicy(re.compile(r"ses_[A-Za-z0-9]{26}"),
                                    ("herdr:opencode",), _opencode_worker_ledger),
    HARNESS_AGY: _WorkerPolicy(
        re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"),
        ("herdr:antigravity_cli",), _agy_worker_ledger),
    HARNESS_CLAUDE: _WorkerPolicy(
        re.compile(_UUID), ("herdr:claude",), _claude_worker_ledger),
}

_POST_SUBMIT_NATIVE_HARNESSES = frozenset(
    {HARNESS_OPENCODE, HARNESS_AGY, HARNESS_CLAUDE})


def valid_native(kind: str, value: object) -> bool:
    policy = _WORKER_POLICIES.get(kind)
    return bool(policy and isinstance(value, str) and policy.pattern.fullmatch(value))


def worker_source_valid(kind: str, source: object) -> bool:
    policy = _WORKER_POLICIES.get(kind)
    return bool(policy and source in policy.sources)


def _worker_session_fields(obj, kind=HARNESS_CODEX):
    """Keep only Herdr's comparable native reference, never response metadata."""
    if (kind not in _WORKER_POLICIES
            or not isinstance(obj, dict)
            or obj.get("agent", kind) != kind
            or (obj.get("kind") != "id" if kind in _POST_SUBMIT_NATIVE_HARNESSES
                else obj.get("kind", "id") not in ("id", "native"))
            or not worker_source_valid(kind, obj.get("source"))
            or (kind in _POST_SUBMIT_NATIVE_HARNESSES
                and not valid_native(kind, obj.get("value")))):
        raise ValueError("invalid native origin")
    return {key: obj[key] for key in ("agent", "kind", "value", "source") if key in obj}


def _native_key(kind, payload):
    return _NATIVE_PREFIX[kind] + _digest([payload["attempt_id"], payload["command_id"]])[:40]


@dataclass(frozen=True)
class _WorkerBinding:
    payload: dict[str, Any]
    expires: datetime
    submitted: bool
    reconciled: bool
    member_json: str | None
    known: tuple[str | None, ...]
    selection: Mapping[str, Any] | None = None


def _worker_binding(conn, project_id, attempt):
    """Reconstruct the binding from durable facts, including during transport."""
    rows = conn.execute(
        """SELECT m.name,m.session_id,m.pane_id,m.terminal_id,m.agent_session_json,
                  s.native_session_id,r.team_id,m.agent_args_json,m.role,m.kind
           FROM members m JOIN sessions s ON s.id=m.session_id
           JOIN runtime_meta r ON r.id=1 JOIN tasks t ON t.id=m.task_id
           WHERE m.attempt_id=? AND m.task_id=? AND t.project_id=?
             AND m.role!='ceo' AND m.kind IN ('codex','opencode','agy','claude') AND s.backend=m.kind
             AND s.attempt_id=m.attempt_id AND s.pane_id=m.pane_id""",
        (attempt.id, attempt.task_id, project_id)).fetchall()
    if len(rows) != 1:
        raise ValueError("worker binding mismatch")
    name, session, pane, terminal, raw, stored, team, args, role, kind = rows[0]
    if kind not in _WORKER_POLICIES or _route_identity(conn, project_id, attempt, kind) is None:
        raise ValueError("worker binding mismatch")
    if not all((name, session, pane, terminal, team)):
        raise ValueError("incomplete worker binding")
    selection = None
    for event_kind, pid, tid, data in conn.execute(
            """SELECT kind,project_id,task_id,payload_json FROM events WHERE attempt_id=?
               AND kind IN ('scheduler.cloud_reserved','route.decided',
                            'attempt.capability_snapshot','escalation.cloud_decision')""",
            (attempt.id,)):
        route = json.loads(data)
        target = route["selection"]
        if ((pid, tid, route["attempt_id"]) != (project_id, attempt.task_id, attempt.id)
                or target["harness"] != kind or (selection and target != selection)):
            raise ValueError("worker route mismatch")
        if (kind in {HARNESS_OPENCODE, HARNESS_AGY, HARNESS_CLAUDE} and not all(
                isinstance(target.get(k), str) and target[k]
                for k in ("provider", "model"))):
            raise ValueError("incomplete worker route")
        if kind == HARNESS_CLAUDE and (
                target.get("provider") != "anthropic"
                or not _claude_model(target.get("model"))):
            raise ValueError("worker route mismatch")
        if event_kind == "route.decided" and (
                route["decision"]["selection"] != target
                or _digest(route["decision"]) != route["decision_digest"]):
            raise ValueError("worker decision mismatch")
        selection = target

    brief = briefs.get_attempt_brief(conn, attempt.id)
    content = json.loads(brief.content)
    if (brief.task_id != attempt.task_id or content["session_id"] != session
            or content["attempt_id"] != attempt.id or content["role"] != role
            or content["task"]["id"] != attempt.task_id
            or content["task"]["version"] != brief.task_version):
        raise ValueError("worker brief mismatch")
    if brief.brief_digest != briefs.brief_digest(
            brief.content, task_id=brief.task_id, attempt_id=attempt.id,
            task_version=brief.task_version, brief_version=brief.brief_version,
            deadline_at=brief.deadline_at, no_progress_timeout_seconds=brief.no_progress_timeout_seconds,
            poll_interval_seconds=brief.poll_interval_seconds):
        raise ValueError("worker brief digest mismatch")

    def latest(kind):
        row = conn.execute(
            """SELECT id,idempotency_key,payload_json,evidence_json,result_json,state,requested_at
               FROM commands WHERE kind=? AND json_extract(payload_json,'$.member')=?
               ORDER BY requested_at DESC,id DESC LIMIT 1""", (kind, name)).fetchone()
        if not row:
            raise ValueError("worker command missing")
        cid, key, payload, evidence, result, state, requested = row
        evidence = json.loads(evidence)
        if (not key.startswith(f"{team}:{name}:{kind}:")
                or evidence["attempt_id"] != attempt.id or evidence["task_id"] != attempt.task_id
                or evidence["attempt_no"] != attempt.attempt_no):
            raise ValueError("worker command mismatch")
        return cid, json.loads(payload), evidence, json.loads(result or "{}"), state, requested

    start, start_payload, _, started, state, _ = latest("agent.start")
    if state != "confirmed":
        raise ValueError("unconfirmed worker start")
    cid, prompt, evidence, result, state, requested = latest("agent.prompt")
    delivery = conn.execute(
        """SELECT attempt_id,session_id,task_version,brief_version,brief_digest,evidence_version,state
           FROM prompt_deliveries WHERE command_id=?""", (cid,)).fetchone()
    version = brief.task_version
    if (not delivery or tuple(delivery[:6]) != (attempt.id, session, version,
            brief.brief_version, brief.brief_digest, version)
            or prompt["attempt_id"] != attempt.id or prompt["task_version"] != version
            or prompt["brief_version"] != brief.brief_version or prompt["evidence_version"] != version
            or prompt["brief_digest"] != brief.brief_digest or evidence["digest"] != brief.brief_digest
            or evidence["task_version"] != version):
        raise ValueError("worker delivery mismatch")

    submitted = state == "confirmed"
    if "brief_content" in prompt:
        rendered = hashlib.sha256(prompt["brief_content"].encode("utf-8")).hexdigest()
        if rendered != prompt["rendered_prompt_sha256"] or rendered != prompt["prompt_sha256"]:
            raise ValueError("worker prompt digest mismatch")
    reconciled = result.get("reconciled") is True
    facts = [started["evidence"]]
    if submitted:
        proof = result["evidence"]
        if delivery[6] not in ("submitted", "acknowledged"):
            raise ValueError("worker delivery unproven")
        if reconciled:
            if result.get("transport") != "submitted" or proof.get("durable_delivery_state") != "submitted":
                raise ValueError("worker reconciliation unproven")
        else:
            if (proof.get("transport") != "submitted"
                    or proof.get("prompt_sha256") != prompt.get("prompt_sha256")):
                raise ValueError("worker submission unproven")
            facts.append(proof)
    if any(f.get("pane_id") != pane or f.get("terminal_id") != terminal for f in facts):
        raise ValueError("worker coordinates changed")
    known = [stored]
    for obj in [json.loads(raw or "null"), *(f.get("agent_session") for f in facts)]:
        known.append(_native(_worker_session_fields(obj, kind)) if obj is not None else None)
    args_value = json.loads(args)
    if not isinstance(args_value, list) or not all(isinstance(arg, str) for arg in args_value):
        raise ValueError("invalid worker arguments")
    if kind in _POST_SUBMIT_NATIVE_HARNESSES and "argv" in start_payload:
        argv = start_payload["argv"]
        if (not isinstance(argv, list) or argv[:7] != [
                "agent", "start", name, "--kind", kind, "--pane", pane]
                or (argv[argv.index("--")+1:] if "--" in argv else []) != args_value):
            raise ValueError("worker launch arguments changed")
    if kind == HARNESS_AGY:
        if selection is not None:
            if args_value != ["--model", selection.get("model")]:
                raise ValueError("worker launch arguments changed")
        else:
            derived_model = _agy_model_from_args(args_value)
            if derived_model is not None:
                selection = {
                    "harness": HARNESS_AGY,
                    "provider": "google",
                    "model": derived_model,
                }
    if kind == HARNESS_CLAUDE:
        if selection is not None:
            if args_value != ["--model", selection.get("model")]:
                raise ValueError("worker launch arguments changed")
        else:
            derived_model = _claude_model_from_args(args_value)
            if derived_model is not None:
                selection = {
                    "harness": HARNESS_CLAUDE,
                    "provider": "anthropic",
                    "model": derived_model,
                }
    if kind == HARNESS_CODEX and any(arg in ("resume", "fork") for arg in args_value):
        raise ValueError("shared worker ledger")
    transport = max(15, prompt["timeout_ms"] / 1000 + 5) if prompt.get("wait") else 15
    readiness = 10 if kind == HARNESS_AGY else 0
    expires = datetime.fromisoformat(requested) + timedelta(seconds=transport + 25 + readiness)
    payload = dict(schema_version=1, attempt_id=attempt.id, session_id=session, command_id=cid,
                   start_command_id=start, member=name, harness=kind, pane_id=pane, terminal_id=terminal)
    return _WorkerBinding(payload, expires, submitted, reconciled, raw, tuple(known), selection)


def _worker_value_matches(conn, binding, native):
    p = binding.payload
    return (valid_native(p["harness"], native)
            and native not in (p["pane_id"], p["terminal_id"], p["session_id"])
            and all(not item or item == native for item in binding.known)
            and not _shared_native(conn, p["harness"], native, p["session_id"], p["attempt_id"]))


def _worker_native_evidence(conn: storage.TeamCraftConnection, project_id: str,
                            attempt: domain.Attempt) -> tuple[str, str | None]:
    """Return current durable worker evidence without trusting a member snapshot."""
    return _worker_evidence_at(conn, project_id, attempt, clock=None)


def _worker_evidence_at(conn, project_id, attempt, *, clock, binding=None):
    rows = conn.execute(
        """SELECT kind,event_id,project_id,task_id,attempt_id,payload_json FROM events
           WHERE kind IN ('member.native_window','member.native_verified','member.native_conflict')
             AND (attempt_id=? OR json_extract(payload_json,'$.attempt_id')=?)
           ORDER BY seq""", (attempt.id, attempt.id)).fetchall()
    if not rows:
        return "absent", None
    conflict = ("conflict", None)
    try:
        binding = binding or _worker_binding(conn, project_id, attempt)
        base = binding.payload
        window = False
        native = None
        for kind, key, project, task, owner, raw in rows:
            if ((project, task, owner) != (project_id, attempt.task_id, attempt.id)
                    or key != _native_key(kind, base) or kind == "member.native_conflict"):
                return conflict
            payload = json.loads(raw)
            if kind == "member.native_window":
                if window or native or _canonical(payload) != _canonical(dict(base, expires_at=_iso(binding.expires))):
                    return conflict
                window = True
            else:
                if native or (base["harness"] in _POST_SUBMIT_NATIVE_HARNESSES and not window):
                    return conflict
                native = payload["native_session_id"]
                source = payload["source"]
                member = json.loads(binding.member_json or "null")
                if (not binding.submitted or not worker_source_valid(base["harness"], source)
                        or _canonical(payload) != _canonical(dict(base, native_session_id=native, source=source))
                        or _native(member) != native or member.get("source") != source
                        or not _worker_value_matches(conn, binding, native)):
                    return conflict
        if (binding.reconciled or base["harness"] in _POST_SUBMIT_NATIVE_HARNESSES) and not window:
            return conflict
        if native:
            return "verified", native
        return ("pending" if _now(clock) < binding.expires else "missing"), None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, NotFoundError):
        return conflict


def _route_identity(conn, project_id, attempt, kind):
    """Return the frozen route's cloud/locality facts, or None if malformed."""
    routes = conn.execute(
        "SELECT kind,project_id,task_id,payload_json FROM events WHERE attempt_id=? "
        "AND kind IN ('scheduler.cloud_reserved','route.decided')", (attempt.id,)).fetchall()
    cloud = False
    locality = None
    frozen = None
    for event_kind, project, route_task, raw in routes:
        try:
            route = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(route, dict):
            return None
        selection = route.get("selection")
        if (project != project_id or route_task != attempt.task_id
                or not isinstance(selection, dict) or selection.get("harness") != kind
                or route.get("attempt_id") != attempt.id):
            return None
        if frozen and frozen != selection:
            return None
        frozen = selection
        cloud |= event_kind == "scheduler.cloud_reserved" or route.get("locality") == "cloud"
        if (event_kind == "route.decided" and route.get("catalog_digest")
                and route.get("locality") in ("cloud", "local")):
            if locality and locality != route["locality"]:
                return None
            locality = route["locality"]
    if cloud and locality == "local":
        return None
    return cloud, locality


def _shared_native(conn, kind, native, session, owner):
    """Return a row when this native id is used outside its one Attempt."""
    return conn.execute(
        """SELECT 1 FROM sessions WHERE id=? OR
             (backend=? AND native_session_id=? AND id<>?)
           UNION ALL SELECT 1 FROM members WHERE session_id=? AND attempt_id IS NOT ?
           UNION ALL SELECT 1 FROM members WHERE kind=? AND attempt_id IS NOT ?
             AND json_extract(agent_session_json,'$.value')=?
           UNION ALL SELECT 1 FROM commands WHERE state='confirmed'
             AND kind IN ('agent.start','agent.prompt')
             AND json_extract(evidence_json,'$.attempt_id') IS NOT ?
             AND json_extract(result_json,'$.evidence.agent_session.value')=?
           UNION ALL SELECT 1 FROM events WHERE kind='usage.session_binding'
             AND attempt_id IS NOT ? AND json_extract(payload_json,'$.harness')=?
             AND json_extract(payload_json,'$.native_session_id')=?
           UNION ALL SELECT 1 FROM events WHERE kind='member.native_verified'
             AND attempt_id IS NOT ? AND json_extract(payload_json,'$.native_session_id')=?
             LIMIT 1""",
        (native, kind, native, session, session, owner, kind, owner, native,
         owner, native, owner, kind, native, owner, native)).fetchone()


def _identity(conn, project_id, attempt, *, clock: Clock | None = None):
    rows = conn.execute(
        "SELECT m.name,m.kind,m.role,m.terminal_id,m.pane_id,m.agent_session_json,m.agent_args_json,"
        "m.task_id,m.session_id,s.attempt_id,s.backend,s.pane_id,s.native_session_id "
        "FROM members m LEFT JOIN sessions s ON s.id=m.session_id WHERE m.attempt_id=?",
        (attempt.id,)).fetchall()
    evidence_state, evidence_native = (
        _worker_native_evidence(conn, project_id, attempt) if clock is None
        else _worker_evidence_at(conn, project_id, attempt, clock=clock))
    if len(rows) != 1:
        ambiguous = bool(rows) or evidence_state != "absent"
        return _Identity(None, reason="ambiguous_session" if ambiguous else "identity_missing")
    (name, kind, role, terminal, pane, agent_json, agent_args, task, session,
     owner, backend, session_pane, stored) = rows[0]
    harness = kind if kind in SUPPORTED_HARNESSES else None
    ambiguous = _Identity(harness, reason="ambiguous_session")
    missing = _Identity(harness, reason="identity_missing")
    route_identity = _route_identity(conn, project_id, attempt, kind)
    if route_identity is None or evidence_state == "conflict":
        return ambiguous
    cloud, locality = route_identity
    if (kind not in _WORKER_POLICIES
            or (kind in _POST_SUBMIT_NATIVE_HARNESSES and role == "ceo")):
        return _Identity(harness, reason="reader_unavailable", applicable=cloud)
    if not all((terminal, pane, session, owner, session_pane)):
        return missing
    if (task, owner, backend, session_pane) != (attempt.task_id, attempt.id, kind, pane):
        return ambiguous
    project_root = None
    if kind in _POST_SUBMIT_NATIVE_HARNESSES:
        project_root = domain.get_project(conn, project_id).repo_path
        if not project_root or not attempt.started_at or not attempt.finished_at:
            return missing
        if not Path(project_root).is_absolute():
            return ambiguous
        if kind in {HARNESS_AGY, HARNESS_CLAUDE}:
            if attempt.worktree_path is not None and (
                    not isinstance(attempt.worktree_path, str)
                    or "\x00" in attempt.worktree_path
                    or not Path(attempt.worktree_path).is_absolute()
                    or ".." in Path(attempt.worktree_path).parts):
                return ambiguous
        elif attempt.worktree_path not in (None, project_root):
            return ambiguous
    confirmed = conn.execute(
        "SELECT c.kind,json_extract(c.payload_json,'$.member'),"
        "json_extract(c.evidence_json,'$.task_id'),c.result_json,p.session_id,p.attempt_id "
        "FROM commands c LEFT JOIN prompt_deliveries p ON p.command_id=c.id "
        "WHERE c.state='confirmed' AND c.kind IN ('agent.start','agent.prompt') "
        "AND json_extract(c.evidence_json,'$.attempt_id')=?", (attempt.id,))
    # A post-submit native id is usable only when the durable event verifies
    # it.  The mutable member JSON remains a conflict detector below.
    if evidence_state == "pending":
        return _Identity(harness, reason="native_pending")
    if evidence_state == "missing":
        return missing
    if evidence_state not in ("absent", "verified"):
        return ambiguous
    ids = set()
    for stage, member, command_task, raw, delivery_session, delivery_attempt in confirmed:
        try:
            result = json.loads(raw or "{}")
        except (TypeError, json.JSONDecodeError):
            return ambiguous
        evidence = result.get("evidence") if isinstance(result, dict) else None
        if not isinstance(evidence, dict):
            if kind in _POST_SUBMIT_NATIVE_HARNESSES:
                return ambiguous
            continue
        if kind in _POST_SUBMIT_NATIVE_HARNESSES:
            if (member, command_task) != (name, task):
                return ambiguous
            if stage == "agent.prompt" and (delivery_attempt, delivery_session) != (owner, session):
                return ambiguous
            if not result.get("reconciled") and (
                    evidence.get("terminal_id"), evidence.get("pane_id")) != (terminal, pane):
                return ambiguous
        candidate = evidence.get("agent_session")
        if candidate is None:
            continue
        if kind in _POST_SUBMIT_NATIVE_HARNESSES:
            try:
                native = _native(_worker_session_fields(candidate, kind))
            except ValueError:
                return ambiguous
        else:
            native = _native(candidate)
            if not valid_native(kind, native):
                continue
        if ((member, command_task, evidence.get("terminal_id"), evidence.get("pane_id"))
                != (name, task, terminal, pane)
                or (delivery_attempt and delivery_attempt != owner)
                or (delivery_session and delivery_session != session)):
            return ambiguous
        ids.add(native)
    if evidence_state == "verified":
        if not valid_native(kind, evidence_native):
            return ambiguous
        ids.add(evidence_native)
    # Managed post-submit Harnesses have no historical confirmed-only route.
    # A verified Herdr observation is their sole native-session proof.
    if kind in _POST_SUBMIT_NATIVE_HARNESSES and evidence_state != "verified":
        return missing
    if not ids:
        return missing
    native = next(iter(ids))
    member_native = _native(json.loads(agent_json or "null"))
    if len(ids) != 1 or native == session or any(
            value and value != native for value in (stored, member_native)):
        return ambiguous
    shared = _shared_native(conn, kind, native, session, owner)
    if shared:
        return ambiguous
    selection = None
    if kind in _POST_SUBMIT_NATIVE_HARNESSES:
        try:
            selection = _worker_binding(conn, project_id, attempt).selection
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, NotFoundError):
            return ambiguous
        # An unrouted local worker may have no frozen route selection.  When
        # present, the reader treats it as an equality constraint.
        if selection is not None and not isinstance(selection, Mapping):
            return ambiguous
        try:
            native_args = json.loads(agent_args)
        except (TypeError, json.JSONDecodeError):
            return ambiguous
        if kind == HARNESS_OPENCODE:
            # Current launches record --auto; --standalone is accepted only
            # as a legacy form in historical records.
            if (not isinstance(native_args, list)
                    or not all(isinstance(x, str) for x in native_args)
                    or any(x not in ("--auto", "--standalone") for x in native_args)):
                return ambiguous
        elif kind == HARNESS_AGY:
            if (not isinstance(native_args, list)
                    or not all(isinstance(x, str) for x in native_args)):
                return ambiguous
            try:
                derived_model = _agy_model_from_args(native_args)
            except ValueError:
                return ambiguous
            if selection is not None:
                if derived_model != selection.get("model"):
                    return ambiguous
            elif derived_model is not None:
                return ambiguous
        elif kind == HARNESS_CLAUDE:
            if (not isinstance(native_args, list)
                    or not all(isinstance(x, str) for x in native_args)):
                return ambiguous
            try:
                derived_model = _claude_model_from_args(native_args)
            except ValueError:
                return ambiguous
            if selection is not None:
                if derived_model != selection.get("model"):
                    return ambiguous
            elif derived_model is not None:
                return ambiguous
    return _Identity(kind, native, role if role in ("ceo", "verifier") else "worker",
                     locality, session=session, terminal=terminal, pane=pane,
                     project_root=project_root, started_at=attempt.started_at,
                     finished_at=attempt.finished_at, selection=selection,
                     worktree_path=attempt.worktree_path)


def _request(conn, project_id, attempt_id):
    attempt = domain.get_attempt(conn, attempt_id)
    if domain.get_task(conn, attempt.task_id).project_id != project_id:
        raise NotFoundError("attempt not found in project")
    if attempt.status not in domain.TERMINAL_ATTEMPT_STATUSES:
        raise ValidationError("terminal attempt required")
    try:
        event = events.get_event(conn, "evt-ucq-" + _digest(attempt_id)[:40])
    except NotFoundError as exc:
        raise ValidationError("collection request required") from exc
    if ((event.project_id, event.task_id, event.attempt_id, event.kind)
            != (project_id, attempt.task_id, attempt.id, "usage.collection_requested")
            or json.loads(event.payload_json) != {
                "schema_version": 1, "attempt_id": attempt.id, "status": attempt.status,
                "finished_at": attempt.finished_at}):
        raise ConflictError("inconsistent collection request")
    return attempt


def _final(conn, project_id, attempt, key):
    try:
        event = events.get_event(conn, key)
    except NotFoundError:
        return None
    if ((event.project_id, event.task_id, event.attempt_id, event.kind)
            != (project_id, attempt.task_id, attempt.id, "usage.collection_finalized")):
        raise ConflictError("inconsistent collection marker")
    return event


def _observe(identity, root):
    if identity.reason:
        return None, identity.reason
    try:
        ledger = _WORKER_POLICIES[identity.harness].reader(identity, root)
    except FileNotFoundError:
        return None, "ledger_missing"
    except (OSError, ValidationError) as exc:
        return None, "ambiguous_session" if str(exc) == "ambiguous_session" else "ledger_refused"
    if ledger is None:
        return None, "reader_unavailable"
    if not ledger.available:
        return None, ledger.reason if ledger.reason in (
            "ledger_missing", "ledger_changed", "ledger_refused",
            "ambiguous_session", "reader_unavailable") else "ledger_invalid"
    if ledger.forked_from_id or ledger.session_id != identity.native:
        return None, "ambiguous_session"
    return ledger, None


def _binding_conflict(conn, project, attempt, identity, ledger):
    rows = conn.execute(
        "SELECT event_id,project_id,task_id,attempt_id,payload_json FROM events "
        "WHERE kind=? AND (attempt_id=? OR json_extract(payload_json,'$.attempt_id')=?) LIMIT 2",
        (SESSION_BINDING_EVENT, attempt.id, attempt.id)).fetchall()
    if len(rows) > 1:
        return True
    for key, scope, task, owner, raw in rows:
        if owner != attempt.id:
            return True
        if identity.harness in _POST_SUBMIT_NATIVE_HARNESSES:
            digest = _digest({"attempt_id": attempt.id, "ledger_digest": ledger.ledger_digest})
            if key != "evt-session-binding-" + digest[:40] or task != attempt.task_id:
                return True
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return True
        ref = payload.get("ledger_ref")
        ref_path = ref.get("path") if isinstance(ref, dict) else None
        path_matches = ref_path == ledger.path
        if (not path_matches and identity.harness == HARNESS_CLAUDE
                and ledger.path == _claude_logical_ledger_ref(identity.native)
                and _is_legacy_claude_ledger_path(ref_path)):
            path_matches = True
        if (scope != project or task not in (None, attempt.task_id)
                or payload.get("attempt_id") != attempt.id
                or payload.get("native_session_id") != identity.native
                or payload.get("harness") != identity.harness
                or not isinstance(ref, dict) or not path_matches
                or (identity.harness in _POST_SUBMIT_NATIVE_HARNESSES
                    and ref.get("digest") != ledger.ledger_digest)):
            return True
    return False


def _collect_terminal_usage(conn: storage.TeamCraftConnection, project_id: str,
                            attempt_id: str, *, sessions_root: Path,
                            clock: Clock | None = None, retry: bool = False) -> events.Event:
    """Seal one committed terminal request. Never hold a write lock across file I/O."""
    if conn.in_transaction:
        raise ValidationError("collector requires a committed request")
    attempt = _request(conn, project_id, attempt_id)
    key = "evt-ucf-" + _digest(attempt_id)[:40]
    prior = _final(conn, project_id, attempt, key)
    if prior:
        return prior
    identity = _identity(conn, project_id, attempt, clock=clock)
    if identity.reason == "native_pending":
        raise CollectionPending("worker native identity is still being observed")
    ledger, reason = _observe(identity, Path(sessions_root))
    record = None
    if ledger:
        try:
            record = replace(ledger.to_record(
                role=identity.role, task_id=attempt.task_id, attempt_id=attempt_id,
                harness=identity.harness, recorded_at=ledger.recorded_at or attempt.finished_at),
                locality=identity.locality)
        except ValidationError:
            reason = "ledger_invalid"
    try:
        with storage.transaction(conn):
            attempt = _request(conn, project_id, attempt_id)
            prior = _final(conn, project_id, attempt, key)
            if prior:
                return prior
            current_identity = _identity(conn, project_id, attempt, clock=clock)
            if current_identity.reason == "native_pending":
                raise CollectionPending("worker native identity is still being observed")
            if identity.reason == "identity_missing" and not current_identity.reason:
                if retry:
                    raise CollectionPending("worker native identity changed during collection")
                raise _RetryCollection()
            if identity != current_identity:
                identity = _Identity(identity.harness, reason="ambiguous_session")
                reason = identity.reason
            binding = None
            if not reason:
                if _binding_conflict(conn, project_id, attempt, identity, ledger):
                    reason = "binding_conflict"
                else:
                    try:
                        binding = emit_session_binding(
                            conn, project_id, attempt_id=attempt_id, task_id=attempt.task_id,
                            native_session_id=identity.native, harness=identity.harness,
                            ledger_path=ledger.path, ledger_digest=ledger.ledger_digest, clock=clock)
                    except ConflictError:
                        reason = "binding_conflict"
                    else:
                        usage.record_usage(conn, project_id, record)
            status = "unavailable" if identity.applicable else "not_applicable"
            payload = {
                "schema_version": 1, "attempt_id": attempt_id, "harness": identity.harness,
                "native_session_id": identity.native, "status": "exact" if binding else status,
                "reason_code": reason or "collected",
                "binding_event_id": binding.event_id if binding else None,
                "ledger_digest": ledger.ledger_digest if binding else None,
                "usage_id": record.usage_id if binding else None,
            }
            return events.append_event_idempotent(
                conn, "usage.collection_finalized", project_id=project_id,
                task_id=attempt.task_id, attempt_id=attempt_id, event_id=key,
                payload_json=_canonical(payload), clock=clock)[0]
    except _RetryCollection:
        return _collect_terminal_usage(
            conn, project_id, attempt_id, sessions_root=sessions_root, clock=clock, retry=True)


def collect_terminal_usage(conn: storage.TeamCraftConnection, project_id: str,
                           attempt_id: str, *, sessions_root: Path,
                           clock: Clock | None = None) -> events.Event:
    """Seal one committed terminal request after a stable identity observation."""
    return _collect_terminal_usage(
        conn, project_id, attempt_id, sessions_root=sessions_root, clock=clock)


def drain_terminal_usage(conn: storage.TeamCraftConnection, project_id: str, *,
                         sessions_root: Path, limit: int = 32,
                         clock: Clock | None = None) -> tuple[events.Event, ...]:
    """Consume a bounded page of pending requests in durable sequence order."""
    if conn.in_transaction:
        raise ValidationError("drain requires committed requests")
    _validate_bound("limit", limit)
    domain.get_project(conn, project_id)
    rows = conn.execute(
        """SELECT q.attempt_id FROM events q
           WHERE q.project_id=? AND q.kind='usage.collection_requested'
           AND NOT EXISTS (SELECT 1 FROM events f WHERE f.project_id=q.project_id
             AND f.attempt_id=q.attempt_id AND f.kind='usage.collection_finalized')
           AND NOT EXISTS (
             SELECT 1 FROM events w WHERE w.project_id=q.project_id
               AND w.attempt_id=q.attempt_id AND w.kind='member.native_window'
               AND json_extract(w.payload_json,'$.expires_at')>?
               AND NOT EXISTS (SELECT 1 FROM events r WHERE r.project_id=q.project_id
                 AND r.attempt_id=q.attempt_id
                 AND r.kind IN ('member.native_verified','member.native_conflict')))
           ORDER BY q.seq LIMIT ?""",
        (project_id, _iso(_now(clock)), min(limit, 2**63 - 1))).fetchall()
    finalized = []
    for row in rows:
        try:
            finalized.append(collect_terminal_usage(
                conn, project_id, row[0], sessions_root=sessions_root, clock=clock))
        except CollectionPending:
            # Pending windows retain their request for a later bounded tick.
            continue
    return tuple(finalized)


# ---------------------------------------------------------------------------
# Safe re-collection / reconciliation of finalized-unavailable Attempts
#
# A terminal Attempt whose collection finalized ``unavailable`` (the ledger
# was unreadable when the collector ran) keeps that immutable marker forever:
# events are append-only and the marker is the Attempt's sealed history.  The
# ONLY sanctioned correction is a SUPERSEDING ``usage.collection_reconciled``
# marker appended after the real facts are durably recorded:
#
# * preconditions (fail closed): the Attempt is TERMINAL, its canonical
#   ``usage.collection_requested`` is intact, and exactly one
#   ``usage.collection_finalized`` marker exists for it with
#   ``status == "unavailable"`` — an exact or not_applicable seal is never
#   superseded, and a missing marker is never invented;
# * success path (one transaction, nothing invented): re-observe the ledger
#   through the SAME identity/observation pipeline as collection; on an
#   available ledger emit the idempotent session binding, durably record the
#   real :class:`teamcraft.usage.UsageRecord` via ``usage.record_usage``,
#   then append the reconciled marker carrying the exact
#   status/binding/usage/ledger/record digests and the operator audit;
# * idempotency: the marker's event id is derived from
#   ``(attempt_id, ledger digest)``, and an already-valid reconciled marker
#   is re-verified against the durable events and replayed — a second run
#   never appends a second marker; a conflicting one fails closed;
# * still unavailable: the honest reason is returned and NOTHING is written
#   — no zero, no fabricated tokens, no fake success.
# ---------------------------------------------------------------------------

#: Identity fields a reconciled marker must carry to be replayable.
_RECONCILE_ID_FIELDS = ("harness", "native_session_id", "binding_event_id",
                        "ledger_digest", "usage_id", "record_digest")


def _audit(actor: Any, reason: Any) -> dict[str, str]:
    """Operator attestation carried by every reconciled marker."""

    for name, value, limit in (("actor", actor, 128), ("reason", reason, 1024)):
        if (not isinstance(value, str) or not value.strip()
                or len(value) > limit or not value.isprintable()):
            raise ValidationError(f"invalid reconcile {name}")
        _reject_secrets(value)
    return {"actor": actor.strip(), "reason": reason.strip()}


def _unavailable_result(attempt_id: str, reason_code: str) -> dict[str, Any]:
    """The honest nothing-was-written result: NULL quantities, no marker."""

    return {
        "schema_version": 1, "attempt_id": attempt_id,
        "status": "unavailable", "reason_code": reason_code, "replayed": False,
        "event_id": None, "supersedes_event_id": None,
        "binding_event_id": None, "usage_id": None, "record_digest": None,
        "ledger_digest": None, "harness": None, "native_session_id": None,
        "input_tokens": None, "output_tokens": None, "total_tokens": None,
    }


def _finalized_marker(conn: storage.TeamCraftConnection, project_id: str,
                      attempt: domain.Attempt) -> tuple[str, dict] | None:
    """The one ``usage.collection_finalized`` marker of an Attempt, or None.

    Fail closed: duplicate markers or malformed payloads raise
    :class:`ConflictError`; a marker is returned only after its scope
    (task/attempt envelope and payload identity) verifies.
    """

    rows = conn.execute(
        "SELECT event_id,task_id,payload_json FROM events "
        "WHERE project_id=? AND attempt_id=? AND kind='usage.collection_finalized'"
        " ORDER BY seq", (project_id, attempt.id)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ConflictError("duplicate usage.collection_finalized markers")
    event_id, owner, raw = rows[0]
    try:
        payload = json.loads(str(raw))
    except (TypeError, ValueError) as exc:
        raise ConflictError("malformed usage.collection_finalized marker") from exc
    if (not isinstance(payload, dict) or str(owner) != attempt.task_id
            or payload.get("attempt_id") != attempt.id):
        raise ConflictError("invalid usage.collection_finalized marker scope")
    return str(event_id), payload


def _reconcilable_attempt(conn: storage.TeamCraftConnection, project_id: str,
                          attempt_id: str) -> tuple[domain.Attempt, tuple[str, dict]]:
    """Validate the reconcile preconditions; return ``(attempt, marker)``.

    * the Attempt exists in the project and is TERMINAL (its canonical
      ``usage.collection_requested`` must be intact — :func:`_request`);
    * exactly one ``usage.collection_finalized`` marker exists and it sealed
      ``unavailable``: reconciliation never rewrites an exact or
      not_applicable seal, and never invents a collection that never ran.
    """

    attempt = _request(conn, project_id, attempt_id)
    marker = _finalized_marker(conn, project_id, attempt)
    if marker is None:
        raise NotFoundError("attempt has no finalized usage collection marker")
    event_id, payload = marker
    if payload.get("status") != "unavailable":
        raise ConflictError(
            "reconcile requires a finalized-unavailable marker; found "
            f"status={payload.get('status')!r}")
    return attempt, (event_id, payload)


def _reconciled_marker(conn: storage.TeamCraftConnection, project_id: str,
                       attempt: domain.Attempt) -> tuple[str, dict] | None:
    """The one ``usage.collection_reconciled`` marker of an Attempt, or None.

    Strictly validated: malformed payloads, duplicates, or scope errors raise
    :class:`ConflictError` — a damaged supersession fact is never replayed
    as success.
    """

    rows = conn.execute(
        "SELECT event_id,task_id,payload_json FROM events "
        "WHERE project_id=? AND attempt_id=? AND kind=? ORDER BY seq",
        (project_id, attempt.id, COLLECTION_RECONCILED_EVENT)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ConflictError("duplicate usage.collection_reconciled markers")
    event_id, owner, raw = rows[0]
    try:
        payload = json.loads(str(raw))
    except (TypeError, ValueError) as exc:
        raise ConflictError("malformed usage.collection_reconciled marker") from exc
    if (not isinstance(payload, dict) or str(owner) != attempt.task_id
            or payload.get("schema_version") != 1
            or payload.get("attempt_id") != attempt.id):
        raise ConflictError("invalid usage.collection_reconciled marker scope")
    return str(event_id), payload


def _resolve_reconciled(conn: storage.TeamCraftConnection, project_id: str,
                        attempt: domain.Attempt, marker_event_id: str,
                        marker: dict, finalized_event_id: str) -> dict[str, Any]:
    """Re-verify a stored reconciled marker against the durable events.

    Returns the projected result (``replayed=True``) only when the marker
    still supersedes ``finalized_event_id`` and its binding/usage/ledger
    digests resolve to the very same facts; ANY mismatch raises
    :class:`ConflictError` — a supersession that no longer verifies is
    never served as success.
    """

    def conflict() -> ConflictError:
        return ConflictError("conflicting usage.collection_reconciled marker")

    if (marker.get("status") != "exact"
            or marker.get("supersedes_event_id") != finalized_event_id):
        raise conflict()
    for name in _RECONCILE_ID_FIELDS:
        value = marker.get(name)
        if not isinstance(value, str) or not value:
            raise conflict()
    if (not _SHA256_HEX.fullmatch(marker["ledger_digest"])
            or not _SHA256_HEX.fullmatch(marker["record_digest"])):
        raise conflict()
    binding_row = conn.execute(
        "SELECT kind,project_id,task_id,attempt_id,payload_json FROM events"
        " WHERE event_id=?", (marker["binding_event_id"],)).fetchone()
    if (binding_row is None or str(binding_row[0]) != SESSION_BINDING_EVENT
            or str(binding_row[1]) != project_id
            or str(binding_row[3]) != attempt.id
            or (binding_row[2] is not None
                and str(binding_row[2]) != attempt.task_id)):
        raise conflict()
    try:
        binding = json.loads(str(binding_row[4]))
    except (TypeError, ValueError) as exc:
        raise conflict() from exc
    ref = binding.get("ledger_ref") if isinstance(binding, dict) else None
    if (not isinstance(ref, dict)
            or ref.get("digest") != marker["ledger_digest"]
            or binding.get("attempt_id") != attempt.id
            or binding.get("native_session_id") != marker["native_session_id"]
            or binding.get("harness") != marker["harness"]):
        raise conflict()
    record_row = conn.execute(
        "SELECT payload_json FROM events WHERE project_id=? AND task_id=? "
        "AND attempt_id=? AND kind=? AND event_id=?",
        (project_id, attempt.task_id, attempt.id, usage.USAGE_EVENT,
         "evt-usage-" + marker["record_digest"][:40])).fetchone()
    if record_row is None:
        raise conflict()
    try:
        record = usage.decode_usage_event(str(record_row[0]))
    except ConflictError as exc:
        raise conflict() from exc
    if (record.usage_id != marker["usage_id"]
            or record.record_digest != marker["record_digest"]
            or record.source != usage.HARNESS_SESSION_LEDGER_SOURCE
            or record.precision != "exact"
            or record.task_id != attempt.task_id
            or record.attempt_id != attempt.id
            or record.harness != marker["harness"]):
        raise conflict()
    return {
        "schema_version": 1, "attempt_id": attempt.id, "status": "reconciled",
        "reason_code": None, "replayed": True,
        "event_id": marker_event_id,
        "supersedes_event_id": finalized_event_id,
        "binding_event_id": marker["binding_event_id"],
        "usage_id": record.usage_id, "record_digest": record.record_digest,
        "ledger_digest": marker["ledger_digest"],
        "harness": record.harness,
        "native_session_id": marker["native_session_id"],
        "input_tokens": record.input_tokens,
        "output_tokens": record.output_tokens,
        "total_tokens": record.total_tokens,
    }


def reconcile_terminal_usage(conn: storage.TeamCraftConnection, project_id: str,
                             attempt_id: str, *, sessions_root: Path,
                             actor: str, reason: str,
                             clock: Clock | None = None) -> dict[str, Any]:
    """Safely re-collect usage for one terminal Attempt finalized unavailable.

    Append-only by construction: the existing ``usage.collection_finalized``
    marker is never updated or deleted.  On success the real ledger record
    is durably stored (:func:`teamcraft.usage.record_usage`), the session
    binding is emitted idempotently (:func:`emit_session_binding`), and a
    validated ``usage.collection_reconciled`` marker is appended carrying
    the exact status/binding/usage/ledger/record digests plus the operator
    audit.  Replaying a completed reconcile re-verifies and returns the
    stored marker (``replayed=True``) without appending; a conflicting or
    malformed marker fails closed.  While the ledger is still unavailable
    the honest reason is returned and NOTHING is written — unknown stays
    unknown, never zero.
    """

    if conn.in_transaction:
        raise ValidationError("reconcile requires committed state")
    audit = _audit(actor, reason)
    project_id = require_entity_id(project_id)
    attempt_id = require_entity_id(attempt_id)
    attempt, (finalized_event_id, finalized) = _reconcilable_attempt(
        conn, project_id, attempt_id)

    # An existing validated reconciled marker IS the idempotent replay:
    # re-verify it against the durable events and report it, never append.
    existing = _reconciled_marker(conn, project_id, attempt)
    if existing is not None:
        return _resolve_reconciled(conn, project_id, attempt, existing[0],
                                   existing[1], finalized_event_id)

    identity = _identity(conn, project_id, attempt, clock=clock)
    if identity.reason == "native_pending":
        raise CollectionPending("worker native identity is still being observed")
    ledger, unavailable = _observe(identity, Path(sessions_root))
    record = None
    if ledger is not None:
        try:
            record = replace(ledger.to_record(
                role=identity.role, task_id=attempt.task_id, attempt_id=attempt_id,
                harness=identity.harness,
                recorded_at=ledger.recorded_at or attempt.finished_at),
                locality=identity.locality)
        except ValidationError:
            unavailable = "ledger_invalid"
    if record is None or unavailable:
        # Still unavailable: report the honest reason.  Nothing is appended
        # and no quantity is invented — an unavailable ledger stays NULL.
        return _unavailable_result(attempt_id, unavailable or "ledger_invalid")

    with storage.transaction(conn):
        attempt, (finalized_event_id, finalized) = _reconcilable_attempt(
            conn, project_id, attempt_id)
        existing = _reconciled_marker(conn, project_id, attempt)
        if existing is not None:
            return _resolve_reconciled(conn, project_id, attempt, existing[0],
                                       existing[1], finalized_event_id)
        current = _identity(conn, project_id, attempt, clock=clock)
        if current.reason == "native_pending":
            raise CollectionPending("worker native identity is still being observed")
        if current.reason or current != identity:
            # The identity drifted under the observation: refuse without
            # writing rather than seal facts for a session that moved.
            return _unavailable_result(attempt_id,
                                       current.reason or "ambiguous_session")
        if _binding_conflict(conn, project_id, attempt, current, ledger):
            raise ConflictError(
                "session binding conflict: the Attempt already names a "
                "different session or ledger")
        binding = emit_session_binding(
            conn, project_id, attempt_id=attempt_id, task_id=attempt.task_id,
            native_session_id=current.native, harness=current.harness,
            ledger_path=ledger.path, ledger_digest=ledger.ledger_digest,
            clock=clock)
        usage.record_usage(conn, project_id, record)
        payload = {
            "schema_version": 1,
            "attempt_id": attempt_id,
            "supersedes_event_id": finalized_event_id,
            "superseded_status": finalized.get("status"),
            "superseded_reason_code": finalized.get("reason_code"),
            "status": "exact",
            "harness": current.harness,
            "native_session_id": current.native,
            "binding_event_id": binding.event_id,
            "ledger_digest": ledger.ledger_digest,
            "usage_id": record.usage_id,
            "record_digest": record.record_digest,
            "actor": audit["actor"],
            "reason": audit["reason"],
            "reconciled_at": _iso(_now(clock)),
        }
        _reject_secrets(payload)
        event_id = "evt-ucr-" + _digest(
            {"attempt_id": attempt_id,
             "ledger_digest": ledger.ledger_digest})[:40]
        try:
            event, inserted = events.append_event_idempotent(
                conn, COLLECTION_RECONCILED_EVENT, project_id=project_id,
                task_id=attempt.task_id, attempt_id=attempt_id,
                event_id=event_id, payload_json=_canonical(payload), clock=clock)
        except StorageError as exc:
            raise ConflictError(
                "reconciled marker identity collision: the same Attempt "
                "already names a different reconciliation") from exc
    return {
        "schema_version": 1, "attempt_id": attempt_id, "status": "reconciled",
        "reason_code": None, "replayed": not inserted,
        "event_id": event.event_id,
        "supersedes_event_id": finalized_event_id,
        "binding_event_id": binding.event_id,
        "usage_id": record.usage_id, "record_digest": record.record_digest,
        "ledger_digest": ledger.ledger_digest,
        "harness": current.harness, "native_session_id": current.native,
        "input_tokens": record.input_tokens,
        "output_tokens": record.output_tokens,
        "total_tokens": record.total_tokens,
    }


def _unreconciled_unavailable_attempts(conn: storage.TeamCraftConnection,
                                       project_id: str) -> list[str]:
    """Terminal Attempts finalized unavailable and not yet reconciled.

    Deterministic order (Attempt id); an Attempt with a reconciled marker
    has already left this candidate set, which is what makes the
    project-scoped replay idempotent.
    """

    placeholders = ",".join("?" for _ in domain.TERMINAL_ATTEMPT_STATUSES)
    rows = conn.execute(
        "SELECT a.id FROM attempts a JOIN tasks t ON t.id=a.task_id "
        "WHERE t.project_id=? AND a.status IN (" + placeholders + ") "
        "AND EXISTS (SELECT 1 FROM events f WHERE f.attempt_id=a.id "
        "  AND f.kind='usage.collection_finalized' "
        "  AND json_extract(f.payload_json,'$.status')='unavailable') "
        "AND NOT EXISTS (SELECT 1 FROM events r WHERE r.attempt_id=a.id "
        "  AND r.kind='usage.collection_reconciled') "
        "ORDER BY a.id",
        (project_id, *sorted(domain.TERMINAL_ATTEMPT_STATUSES))).fetchall()
    return [str(row[0]) for row in rows]


def reconcile_unavailable_attempts(conn: storage.TeamCraftConnection,
                                   project_id: str, *, sessions_root: Path,
                                   actor: str, reason: str,
                                   clock: Clock | None = None,
                                   limit: int = 32) -> tuple[dict[str, Any], ...]:
    """Project-scoped reconcile over every finalized-unavailable Attempt.

    Deterministic idempotent replay: already-reconciled Attempts are not
    candidates, and re-running the driver appends nothing new.  A still-open
    native observation window is reported as ``pending`` and skipped, never
    forced; other refusals propagate.
    """

    if conn.in_transaction:
        raise ValidationError("reconcile requires committed state")
    _validate_bound("limit", limit)
    domain.get_project(conn, project_id)
    audit = _audit(actor, reason)
    results: list[dict[str, Any]] = []
    candidates = _unreconciled_unavailable_attempts(conn, project_id)
    for attempt_id in candidates[:min(limit, len(candidates))]:
        try:
            results.append(reconcile_terminal_usage(
                conn, project_id, attempt_id, sessions_root=sessions_root,
                clock=clock, actor=audit["actor"], reason=audit["reason"]))
        except CollectionPending:
            pending = dict(_unavailable_result(attempt_id, "native_pending"))
            pending["status"] = "pending"
            results.append(pending)
    return tuple(results)


__all__ = [
    "COLLECTION_RECONCILED_EVENT",
    "DEFAULT_MAX_LINE_BYTES",
    "DEFAULT_MAX_ROLLOUT_BYTES",
    "DEFAULT_MAX_ROLLOUT_LINES",
    "HARNESS_CLAUDE",
    "HARNESS_AGY",
    "HARNESS_CODEX",
    "HARNESS_OPENCODE",
    "REFUSED_CREDENTIAL_BASENAMES",
    "SESSION_BINDING_EVENT",
    "SUPPORTED_HARNESSES",
    "CollectionPending",
    "valid_native",
    "worker_source_valid",
    "RolloutUsage",
    "collect_terminal_usage",
    "drain_terminal_usage",
    "default_sessions_root",
    "emit_session_binding",
    "parse_codex_rollout",
    "read_session_ledger",
    "reconcile_terminal_usage",
    "reconcile_unavailable_attempts",
    "split_strict_advisory",
]
