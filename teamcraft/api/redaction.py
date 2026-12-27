"""Log redaction for secrets."""

from __future__ import annotations

import logging
import traceback as traceback_module
from collections.abc import Iterable
from typing import Any

REDACTION_MARKER = "[REDACTED]"


def redact_secrets(text: str, secrets: Iterable[str]) -> str:
    """Replace every occurrence of each secret in ``text``."""

    if not isinstance(text, str) or not text:
        return text
    result = text
    for secret in sorted(
        (s for s in secrets if isinstance(s, str) and s),
        key=len,
        reverse=True,
    ):
        if secret in result:
            result = result.replace(secret, REDACTION_MARKER)
    return result


def redact_value(value: Any, secrets: Iterable[str]) -> Any:
    """Recursively scrub secrets from a JSON-shaped value."""

    material = [s for s in secrets if isinstance(s, str) and s]
    if not material:
        return value
    if isinstance(value, str):
        return redact_secrets(value, material)
    if isinstance(value, dict):
        return {
            redact_secrets(key, material) if isinstance(key, str) else key:
                redact_value(item, material)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item, material) for item in value]
    return value


class SecretRedactingFilter(logging.Filter):
    """Logging filter that erases registered secrets from records."""

    def __init__(self, name: str = "") -> None:
        super().__init__(name)
        self._secrets: set[str] = set()

    def register(self, *secrets: str) -> None:
        self._secrets.update(s for s in secrets if isinstance(s, str) and s)

    @property
    def secrets(self) -> frozenset[str]:
        """Snapshot of currently registered secret values (for redacting data)."""

        return frozenset(self._secrets)

    def clear(self) -> None:
        self._secrets.clear()

    @property
    def registered_count(self) -> int:
        """How many distinct secret values are being scrubbed."""

        return len(self._secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed user args
            return True
        redacted = redact_secrets(message, self._secrets)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        # Exception blocks (tracebacks) are formatted separately from msg and can carry the same secrets, so scrub them too.
        if record.exc_info:
            try:
                text = "".join(
                    traceback_module.format_exception(*record.exc_info)
                )
            except Exception:  # pragma: no cover - defensive
                text = None
            if text is not None:
                scrubbed = redact_secrets(text, self._secrets)
                if scrubbed != text:
                    record.exc_text = scrubbed
                    record.exc_info = None
        if record.exc_text:
            scrubbed = redact_secrets(record.exc_text, self._secrets)
            if scrubbed != record.exc_text:
                record.exc_text = scrubbed
        if record.stack_info:
            scrubbed = redact_secrets(str(record.stack_info), self._secrets)
            if scrubbed != record.stack_info:
                record.stack_info = scrubbed
        return True


def install_redaction(
    logger: logging.Logger, secrets: Iterable[str] = ()
) -> SecretRedactingFilter:
    """Attach a redacting filter to ``logger`` and all root handlers."""

    def _shared(obj):
        for existing in getattr(obj, "filters", ()):
            if isinstance(existing, SecretRedactingFilter):
                existing.register(*secrets)
                return existing
        return None

    redacting = _shared(logger)
    if redacting is None:
        redacting = SecretRedactingFilter()
        redacting.register(*secrets)
        logger.addFilter(redacting)
    root = logging.getLogger()
    for handler in (root, *list(root.handlers)):
        existing = _shared(handler)
        if existing is None:
            handler.addFilter(redacting)
        else:
            # Keep every already-installed filter up to date as well
            existing.register(*secrets)
    return redacting
