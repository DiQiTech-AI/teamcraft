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
  session, harness, path, digest) fails loudly.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from . import domain, events, usage
from .clock import Clock, SystemClock
from .errors import ConflictError, NotFoundError, ValidationError
from .ids import require_entity_id

#: Harness names this module may bind and read ledgers for (Lane B P2).
HARNESS_CODEX = "codex"
HARNESS_OPENCODE = "opencode"
HARNESS_CLAUDE = "claude"

#: The complete harness set allowed at the binding/reader boundaries.
SUPPORTED_HARNESSES = frozenset(
    {HARNESS_CODEX, HARNESS_OPENCODE, HARNESS_CLAUDE})

#: Event kind of the session-binding record: ties one Attempt to one native
#: harness session and one consumed ledger digest.
SESSION_BINDING_EVENT = "usage.session_binding"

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


def _normalize_ledger_timestamp(value: Any) -> str | None:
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
        cross_check_notes=())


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

    def _overflow(reason: str) -> None:
        nonlocal failure
        if failure is None:
            failure = reason

    def _process(raw: bytes) -> None:
        nonlocal session_id, forked_from_id, model, provider, recorded_at
        nonlocal thread_usage, token_count_totals, token_count_seen
        nonlocal compacted_seen, total_sum, total_seen, responses
        nonlocal session_meta_seen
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
        elif kind == "session_meta":
            # The FIRST session_meta describes this file's OWN session (its id
            # matches the rollout filename); later session_meta entries are
            # fork/resume lineage (parent threads) and never override it —
            # corpus-verified: in every multi-meta rollout the first id is the
            # file's own session and the last one is not.
            if not session_meta_seen:
                session_meta_seen = True
                candidate = payload.get("id")
                if not isinstance(candidate, str) or not candidate.strip():
                    candidate = payload.get("session_id")
                if isinstance(candidate, str) and candidate.strip():
                    session_id = candidate.strip()
                forked = payload.get("forked_from_id")
                if isinstance(forked, str) and forked.strip():
                    forked_from_id = forked.strip()
                label = _safe_optional_name(payload.get("model_provider"))
                if label is not None:
                    provider = label
        elif kind == "turn_context":
            label = _safe_optional_name(payload.get("model"))
            if label is not None:
                model = label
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

    try:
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
    finally:
        handle.close()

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
        cross_check_notes=tuple(notes))


# ---------------------------------------------------------------------------
# Harness-aware ledger reading (Lane B P2 parameterization)
# ---------------------------------------------------------------------------

def read_session_ledger(harness: str, path: str | os.PathLike[str], *,
                        sessions_root: Path) -> RolloutUsage | None:
    """Read ONE harness session ledger through its harness-appropriate reader.

    ``codex`` parses with the SAME bounded, read-only parser
    (:func:`parse_codex_rollout`) — including its hard byte/line/line-length
    limits and the credential-path refusal.  ``opencode`` and ``claude`` have
    no registered reader yet: they return ``None`` with ZERO file reads (the
    path is never opened, stat'ed or otherwise touched).  An unknown harness
    raises :class:`ValidationError`.

    ``sessions_root`` is the trusted sessions tree the ledger is expected to
    live under; it is part of the collection contract (the terminal collector
    enforces the safe-open constraints against it) and is deliberately NOT
    used here to guess or redirect to a different file.
    """

    harness = _require_harness(harness)
    if harness == HARNESS_CODEX:
        return parse_codex_rollout(path)
    # opencode / claude: no reader registered — None without any file read.
    return None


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
    the caller's ``harness`` argument (one of codex/opencode/claude; anything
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
        same_identity = (
            isinstance(stored, dict)
            and stored.get("attempt_id") == attempt_id
            and stored.get("harness") == harness
            and stored.get("native_session_id") == native_session_id
            and isinstance(stored_ref, dict)
            and stored_ref.get("path") == ledger_path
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


__all__ = [
    "DEFAULT_MAX_LINE_BYTES",
    "DEFAULT_MAX_ROLLOUT_BYTES",
    "DEFAULT_MAX_ROLLOUT_LINES",
    "HARNESS_CLAUDE",
    "HARNESS_CODEX",
    "HARNESS_OPENCODE",
    "REFUSED_CREDENTIAL_BASENAMES",
    "SESSION_BINDING_EVENT",
    "SUPPORTED_HARNESSES",
    "RolloutUsage",
    "emit_session_binding",
    "parse_codex_rollout",
    "read_session_ledger",
    "split_strict_advisory",
]
