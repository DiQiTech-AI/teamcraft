"""Identifier boundary for TeamCraft core entities."""

from __future__ import annotations

import re
import uuid
from typing import NewType, Protocol

from .errors import ValidationError

EntityId = NewType("EntityId", str)

# Canonical lowercase UUID string form (8-4-4-4-12 hex digits).
_UUID4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)

# Characters allowed in namespace LABELS (the ``namespace`` argument and the cosmetic factory prefix).
_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class IdFactory(Protocol):
    """Injectable identifier generator for future domain services."""

    def new(self, namespace: str) -> EntityId:
        """Return a new stable identifier for a domain namespace."""


class Uuid4IdFactory:
    """Production:class:`IdFactory`: canonical lowercase UUIDv4 strings."""

    def __init__(self, prefix: str | None = None) -> None:
        if prefix is not None:
            prefix = require_namespace(prefix)
        self._prefix = prefix

    @property
    def prefix(self) -> str | None:
        return self._prefix

    def new(self, namespace: str) -> EntityId:
        require_namespace(namespace)
        value = str(uuid.uuid4())
        if self._prefix is not None:
            value = f"{self._prefix}_{value}"
        return require_entity_id(value)


# Shared default production factory (stateless; UUID4 needs no per-instance state).
DEFAULT_ID_FACTORY = Uuid4IdFactory()


def require_namespace(namespace: str) -> str:
    """Validate a domain namespace label (e.g. ``task``, ``attempt``)."""

    if not isinstance(namespace, str) or not _NAMESPACE_RE.match(namespace):
        raise ValidationError(
            f"invalid ID namespace {namespace!r}: use letters, digits, '.', '_' or '-'"
        )
    return namespace


def require_entity_id(value: str) -> EntityId:
    """Validate the representation shared at package boundaries."""

    if not isinstance(value, str) or not value.strip():
        raise ValidationError("entity ID must be a non-empty string")
    return EntityId(value)


def is_uuid4_string(value: str) -> bool:
    """True for the canonical lowercase UUIDv4 text form this build produces."""

    return isinstance(value, str) and bool(_UUID4_RE.match(value))
