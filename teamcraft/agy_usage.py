"""Bounded, read-only Antigravity transcript usage projection.

The production gate is open now that Antigravity token semantics, attempt
windowing, native conversation ID / transcript path layout, and DONE-row
projection have been verified against official ``agy`` CLI usage output.
For Antigravity transcripts, raw ``input_tokens`` excludes
``cache_read_tokens``, ``total_tokens == input_tokens + output_tokens``, and
``cache_read_tokens`` is tracked separately in ``cached_input_tokens`` as an
additive cost dimension.  ERROR/RUNNING rows inside the attempt window remain
fail-closed (``ledger_invalid``).  No transcript content, thinking, or tool
calls enter the result.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Iterator

from .errors import ValidationError

DEFAULT_MAX_ROLLOUT_BYTES = 128 * 1024 * 1024
DEFAULT_MAX_ROLLOUT_LINES = 200_000
DEFAULT_MAX_LINE_BYTES = 8 * 1024 * 1024
_MAX_QUANTITY = 2**63 - 1
# Antigravity's hook reports an opaque conversationId (observed values are
# UUIDs, but the hook itself does not require that shape).  Accept any safe
# bounded single path component; reject separators, dot-only names and NULs.
_CONVERSATION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_MODEL = re.compile(r"gemini-[a-z0-9][a-z0-9._-]{0,119}\Z")
_SAFE_TRUNCATED_FIELDS = frozenset({"content", "thinking", "tool_calls"})
_CREDENTIAL_BASENAMES = frozenset({
    ".env", "auth.json", "credentials.json", ".credentials.json",
    "tokens.json", "token.json", "id_token", "id_rsa", "id_ed25519",
    "oauth.json", "secrets.json", "service-account.json",
    "service_account.json",
})
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

# Release gate.  Open now that real harness usage reconciliation, attempt
# windowing, native conversation ID / transcript path layout, and DONE-row
# projection have been verified against official ``agy`` headless CLI output.
_PRODUCTION_VERIFIED = True


@dataclass(frozen=True)
class AgyUsage:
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
    thread_token_usage: None = None
    token_count_totals: None = None
    cross_check_notes: tuple[str, ...] = ()
    attested_model: str | None = None
    attested_response_at: str | None = None

    def to_record(self, *, role: str = "worker", task_id: str | None = None,
                  attempt_id: str | None = None,
                  recorded_at: str | None = None,
                  harness: str = "agy"):
        """Project onto the M5-04 UsageRecord shape (source = harness ledger)."""
        from . import usage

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
        # For Antigravity transcripts, raw input_tokens excludes
        # cache_read_tokens, total_tokens == input_tokens + output_tokens,
        # and cache_tokens is a separate additive cost dimension.
        return usage.UsageRecord(
            role=role, source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness=harness,
            provider=self.provider, model=self.model,
            locality=None,
            input_tokens=self.input_tokens, output_tokens=self.output_tokens,
            total_tokens=self.total_tokens,
            cache_tokens=self.cached_input_tokens,
            response_count=self.response_count, wake_count=None,
            elapsed_ms=None, cost_microunits=None, currency=None,
            price_version=None, task_id=task_id, attempt_id=attempt_id,
            recorded_at=effective)


def _unavailable(reason: str, *, consumed: int = 0) -> AgyUsage:
    return AgyUsage(
        path="transcript.jsonl", available=False, reason=reason,
        session_id=None, forked_from_id=None, model=None, provider=None,
        input_tokens=None, output_tokens=None, total_tokens=None,
        cached_input_tokens=None, cache_write_input_tokens=None,
        reasoning_output_tokens=None, response_count=None, ledger_digest=None,
        bytes_consumed=consumed, recorded_at=None,
    )


def default_agy_brain_root() -> Path:
    """Return the uid's default Antigravity brain directory without config reads."""
    try:
        import pwd

        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        if home.is_absolute():
            return home / ".gemini" / "antigravity-cli" / "brain"
    except (ImportError, AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    raise ValidationError("ledger_refused")


def is_agy_model(value: object) -> bool:
    return isinstance(value, str) and _MODEL.fullmatch(value) is not None


def _valid_conversation_id(value: object) -> bool:
    return isinstance(value, str) and _CONVERSATION_ID.fullmatch(value) is not None


def _check_path(path: Path) -> None:
    text = str(path)
    if "\x00" in text or ".." in path.parts:
        raise ValidationError("ledger_refused")
    if any(part.casefold() in _CREDENTIAL_BASENAMES for part in path.parts):
        raise ValidationError("ledger_refused")


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    """Open an absolute directory one no-follow component at a time."""
    _check_path(path)
    if not path.is_absolute():
        raise ValidationError("ledger_refused")
    fd = os.open(path.anchor, _DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.getuid()):
        raise ValidationError("ledger_refused")
    return (
        info.st_dev, info.st_ino, info.st_nlink, info.st_uid, info.st_mode,
        info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate JSON key")
    return value


def _invalid_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _quantity(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX_QUANTITY


def _timestamp(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except (ValueError, OverflowError):
        return None
    if parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def _instant(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        normalized = _timestamp(value)
        if normalized is None:
            return None
        parsed = datetime.fromisoformat(normalized)
    else:
        return None
    if parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _selected_model(selection: object) -> str | None:
    if isinstance(selection, str):
        value = selection
    elif isinstance(selection, dict):
        value = selection.get("model")
    else:
        value = getattr(selection, "model", None)
    return value if is_agy_model(value) else None


def _parse_handle(stream, conversation_id: str, *, started_at: datetime,
                  finished_at: datetime, selected_model: str,
                  max_bytes: int, max_lines: int,
                  max_line_bytes: int) -> AgyUsage:
    digest = hashlib.sha256()
    consumed = lines = responses = 0
    inputs = cached = outputs = 0
    model = recorded_at = None
    last_step_index: int | None = None
    failure = None

    while True:
        raw = stream.readline(max_line_bytes + 1)
        if not raw:
            break
        consumed += len(raw)
        lines += 1
        digest.update(raw)
        if consumed > max_bytes or lines > max_lines or len(raw) > max_line_bytes:
            failure = "ledger_invalid"
            break
        try:
            row = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_unique_object,
                parse_constant=_invalid_constant,
            )
        except (UnicodeError, ValueError, RecursionError, OverflowError):
            failure = "ledger_invalid"
            break
        if not isinstance(row, dict):
            failure = "ledger_invalid"
            break
        if row.get("type") != "PLANNER_RESPONSE" or row.get("source") != "MODEL":
            continue
        stamp = _timestamp(row.get("created_at"))
        if stamp is None:
            failure = "ledger_invalid"
            break
        current = datetime.fromisoformat(stamp)
        if current < started_at or current > finished_at:
            continue
        truncated = row.get("truncated_fields")
        if (truncated is not None
                and (not isinstance(truncated, list)
                     or any(not isinstance(item, str) for item in truncated)
                     or not set(truncated).issubset(_SAFE_TRUNCATED_FIELDS))):
            failure = "ledger_invalid"
            break
        error_code = row.get("error_code")
        exit_code = row.get("exit_code")
        step_index = row.get("step_index")
        if (row.get("status") != "DONE" or row.get("error") not in (None, "")
                or (error_code is not None
                    and (type(error_code) is not int or error_code != 0))
                or (exit_code is not None
                    and (type(exit_code) is not int or exit_code != 0))
                or (step_index is not None
                    and (type(step_index) is not int or step_index < 0
                         or (last_step_index is not None
                             and step_index < last_step_index)))):
            failure = "ledger_invalid"
            break
        label = row.get("model")
        counts = tuple(row.get(key) for key in (
            "input_tokens", "cache_read_tokens", "output_tokens"))
        if not is_agy_model(label) or stamp is None or not all(map(_quantity, counts)):
            failure = "ledger_invalid"
            break
        if model is not None and label != model:
            failure = "multiple_models"
            break
        if recorded_at is not None and datetime.fromisoformat(stamp) < datetime.fromisoformat(recorded_at):
            failure = "ledger_invalid"
            break
        model, recorded_at = label, stamp
        if step_index is not None:
            last_step_index = step_index
        raw_input, cache_read, raw_output = counts
        inputs += raw_input
        cached += cache_read
        outputs += raw_output
        if max(inputs, cached, outputs, inputs + outputs) > _MAX_QUANTITY:
            failure = "ledger_invalid"
            break
        responses += 1

    if failure is not None:
        return _unavailable(failure, consumed=consumed)
    if responses == 0:
        return _unavailable("ledger_unattributed", consumed=consumed)
    if model != selected_model:
        return _unavailable("ambiguous_session", consumed=consumed)
    return AgyUsage(
        path="transcript.jsonl", available=True, reason=None,
        session_id=conversation_id, forked_from_id=None,
        model=model, provider="google", input_tokens=inputs,
        output_tokens=outputs, total_tokens=inputs + outputs,
        cached_input_tokens=cached, cache_write_input_tokens=None,
        reasoning_output_tokens=None, response_count=responses,
        ledger_digest=digest.hexdigest(), bytes_consumed=consumed,
        recorded_at=recorded_at, attested_model=model,
        attested_response_at=recorded_at,
    )


def _validate_session_path(
    session_path: Path | str | None, conversation_id: str,
    *, root: Path | None = None,
) -> bool:
    if session_path is None:
        return True
    try:
        candidate = Path(session_path)
        _check_path(candidate)
    except (OSError, ValidationError, TypeError, ValueError):
        return False
    if not candidate.is_absolute():
        return False
    expected_tail = (
        conversation_id, ".system_generated", "logs", "transcript.jsonl",
    )
    if len(candidate.parts) < 5 or candidate.parts[-4:] != expected_tail:
        return False
    if root is not None:
        expected = root / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
        if candidate != expected:
            return False
    return True


def _read_verified(conversation_id: str, root: Path, *, started_at: object,
                   finished_at: object, selection: object, max_bytes: int,
                   max_lines: int, max_line_bytes: int,
                   session_path: Path | str | None = None) -> AgyUsage:
    if not _valid_conversation_id(conversation_id):
        return _unavailable("ledger_refused")
    if not root.is_absolute() or not _validate_session_path(
            session_path, conversation_id, root=root):
        return _unavailable("ledger_refused")
    if any(type(limit) is not int or limit <= 0 for limit in
           (max_bytes, max_lines, max_line_bytes)):
        return _unavailable("ledger_refused")
    start, finish = _instant(started_at), _instant(finished_at)
    selected = _selected_model(selection)
    if start is None or finish is None or finish < start or selected is None:
        return _unavailable("ledger_refused")
    path = root / conversation_id / ".system_generated" / "logs"
    try:
        with _directory(path) as parent:
            before = os.stat("transcript.jsonl", dir_fd=parent, follow_symlinks=False)
            identity = _file_identity(before)
            if before.st_size > max_bytes:
                return _unavailable("ledger_invalid")
            fd = os.open("transcript.jsonl", _FILE_FLAGS, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                if _file_identity(os.fstat(fd)) != identity:
                    return _unavailable("ledger_changed")
                result = _parse_handle(
                    stream, conversation_id, started_at=start,
                    finished_at=finish, selected_model=selected,
                    max_bytes=max_bytes,
                    max_lines=max_lines, max_line_bytes=max_line_bytes,
                )
                after_fd = _file_identity(os.fstat(fd))
            after_path = _file_identity(os.stat(
                "transcript.jsonl", dir_fd=parent, follow_symlinks=False))
            if identity != after_fd or identity != after_path:
                return _unavailable("ledger_changed")
            if result.available and result.bytes_consumed != before.st_size:
                return _unavailable("ledger_changed")
            return result
    except FileNotFoundError:
        return _unavailable("ledger_missing")
    except (OSError, ValidationError, ValueError, TypeError, OverflowError):
        return _unavailable("ledger_refused")


def read_agy_session(
    conversation_id: str, *, brain_root: Path | None = None,
    session_path: Path | str | None = None,
    started_at: object = None, finished_at: object = None,
    selection: object = None,
    max_bytes: int = DEFAULT_MAX_ROLLOUT_BYTES,
    max_lines: int = DEFAULT_MAX_ROLLOUT_LINES,
    max_line_bytes: int = DEFAULT_MAX_LINE_BYTES,
) -> AgyUsage:
    """Read one exact Antigravity conversation when the release gate is open."""
    if not _valid_conversation_id(conversation_id):
        return _unavailable("ledger_refused")
    explicit_root = None if brain_root is None else Path(brain_root)
    if explicit_root is not None:
        try:
            _check_path(explicit_root)
        except (OSError, ValidationError, TypeError, ValueError):
            return _unavailable("ledger_refused")
        if not explicit_root.is_absolute():
            return _unavailable("ledger_refused")
    if not _validate_session_path(
            session_path, conversation_id, root=explicit_root):
        return _unavailable("ledger_refused")
    if not _PRODUCTION_VERIFIED:
        return _unavailable("reader_unavailable")
    try:
        root = default_agy_brain_root() if explicit_root is None else explicit_root
    except (OSError, ValidationError, TypeError, ValueError):
        return _unavailable("ledger_refused")
    return _read_verified(
        conversation_id, root, started_at=started_at, finished_at=finished_at,
        selection=selection, max_bytes=max_bytes, max_lines=max_lines,
        max_line_bytes=max_line_bytes, session_path=session_path,
    )


def read_agy_attestation(
    path: Path, *, brain_root: Path, started_at: object = None,
    finished_at: object = None, selection: object = None,
) -> AgyUsage:
    """Validate an explicit transcript path and project its conversation facts."""
    try:
        path, root = Path(path), Path(brain_root)
        _check_path(path)
        _check_path(root)
        if not path.is_absolute() or not root.is_absolute():
            return _unavailable("ledger_refused")
        relative = path.relative_to(root)
        if (len(relative.parts) != 4 or relative.parts[1:] != (
                ".system_generated", "logs", "transcript.jsonl")
                or not _valid_conversation_id(relative.parts[0])):
            return _unavailable("ledger_refused")
    except (OSError, ValidationError, TypeError, ValueError):
        return _unavailable("ledger_refused")
    return read_agy_session(
        relative.parts[0], brain_root=root, session_path=path,
        started_at=started_at, finished_at=finished_at, selection=selection,
    )


__all__ = [
    "AgyUsage", "DEFAULT_MAX_LINE_BYTES", "DEFAULT_MAX_ROLLOUT_BYTES",
    "DEFAULT_MAX_ROLLOUT_LINES", "default_agy_brain_root", "is_agy_model",
    "read_agy_attestation", "read_agy_session",
]
