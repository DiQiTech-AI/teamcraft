"""HTTP API package for TeamCraft."""

from ..query import QueryService, QueryUnavailableError
from .app import create_app
from .command import CommandService, build_command_router
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    ApiConfig,
    is_loopback_host,
    load_api_config,
)
from .errors import ApiError, error_payload, error_response
from .health import (
    STATUS_DEGRADED,
    STATUS_OK,
    STATUS_UNKNOWN,
    DependencyHealth,
    DependencyStatus,
    HealthRegistry,
    aggregate_status,
)
from .query import build_query_router
from .redaction import (
    SecretRedactingFilter,
    install_redaction,
    redact_secrets,
    redact_value,
)
from .security import SessionTokenStore
from .static import StaticPathError, resolve_static_path
from .stream import (
    EVENT_SNAPSHOT_REQUIRED,
    LAST_EVENT_ID_HEADER,
    SseConfig,
    StreamConnectionLimiter,
    build_events_router,
)

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "EVENT_SNAPSHOT_REQUIRED",
    "LAST_EVENT_ID_HEADER",
    "STATUS_DEGRADED",
    "STATUS_OK",
    "STATUS_UNKNOWN",
    "ApiConfig",
    "ApiError",
    "CommandService",
    "DependencyHealth",
    "DependencyStatus",
    "HealthRegistry",
    "QueryService",
    "QueryUnavailableError",
    "SecretRedactingFilter",
    "SessionTokenStore",
    "SseConfig",
    "StaticPathError",
    "StreamConnectionLimiter",
    "aggregate_status",
    "build_command_router",
    "build_events_router",
    "build_query_router",
    "create_app",
    "error_payload",
    "error_response",
    "install_redaction",
    "is_loopback_host",
    "load_api_config",
    "redact_secrets",
    "redact_value",
    "resolve_static_path",
]
