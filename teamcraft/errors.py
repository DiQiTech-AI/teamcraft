"""Shared exception hierarchy for TeamCraft core boundaries."""


class TeamCraftError(Exception):
    """Base class for errors callers may handle without parsing messages."""


class ConfigurationError(TeamCraftError):
    """Configuration is missing or invalid."""


class ValidationError(TeamCraftError):
    """A value violates a core boundary contract."""


class StorageError(TeamCraftError):
    """Base class for SQLite storage boundary failures."""


class UnsupportedLocationError(StorageError):
    """The requested database path is outside the supported local-disk boundary."""


class SchemaTooNewError(StorageError):
    """The database schema is newer than this build supports."""


class MigrationError(StorageError):
    """Migration cannot proceed safely (partial junk, version mismatch, ...)."""


class BackupError(StorageError):
    """Backup or restore cannot be performed safely."""


class CorruptDatabaseError(StorageError):
    """The database failed an integrity gate and must not be written to."""


class WriteOutsideTransactionError(StorageError):
    """A write was attempted through a public entry point outside the gate."""


class DomainError(TeamCraftError):
    """Base class for M1-04 domain state-machine violations."""


class SchemaOutOfDateError(DomainError):
    """The database schema is valid but behind this build's head version."""


class NotFoundError(DomainError):
    """A referenced entity (project, task, attempt, session) does not exist."""


class ConflictError(DomainError):
    """A uniqueness rule at the storage boundary was violated."""


class IllegalTransitionError(DomainError):
    """A state-machine transition is not part of the transition table."""

    def __init__(
        self,
        message: str,
        *,
        entity: str,
        current: str,
        event: str,
        reason_code: str = "ILLEGAL_TRANSITION",
    ) -> None:
        super().__init__(message)
        self.entity = entity
        self.current = current
        self.event = event
        self.reason_code = reason_code


class DependencyCycleError(DomainError):
    """A task dependency edge would create (or already forms) a cycle."""

    def __init__(self, message: str, *, cycle: list[str]) -> None:
        super().__init__(message)
        self.cycle = list(cycle)


class VersionConflictError(DomainError):
    """An optimistic-locking (compare-and-swap) update found a newer version."""

    def __init__(
        self, message: str, *, entity_id: str, expected: int, found: int
    ) -> None:
        super().__init__(message)
        self.entity_id = entity_id
        self.expected = expected
        self.found = found


class AttemptSlotOccupiedError(DomainError):
    """The task's single occupying-attempt slot is taken (DB-enforced)."""

    def __init__(self, message: str, *, task_id: str, occupying_id: str) -> None:
        super().__init__(message)
        self.task_id = task_id
        self.occupying_id = occupying_id


class IdempotencyConflictError(ConflictError):
    """An idempotency key was reused with a DIFFERENT request."""

    def __init__(
        self, message: str, *, idempotency_key: str, existing_command_id: str
    ) -> None:
        super().__init__(message)
        self.idempotency_key = idempotency_key
        self.existing_command_id = existing_command_id


class CommandStateConflictError(DomainError):
    """Compare-and-swap against a command's state lost the race."""

    def __init__(
        self,
        message: str,
        *,
        command_id: str,
        expected_state: str,
        found_state: str,
    ) -> None:
        super().__init__(message)
        self.command_id = command_id
        self.expected_state = expected_state
        self.found_state = found_state
