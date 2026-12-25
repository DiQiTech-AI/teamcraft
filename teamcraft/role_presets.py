"""Project role presets and route catalog safe file I/O (pure stdlib Core).

Manages two project-local configuration files under ``<project_root>/.teamcraft``:

* ``role_presets.json`` — sparse per-role overrides (schema v1) layered on top
  of built-in project recommendations.
* ``routes.json`` — route catalog entries validated through
  :mod:`teamcraft.dispatch_routing`.

Both files use directory file descriptors, ``O_NOFOLLOW``, ``fstat`` regular
file checks, bounded reads, ``0600`` exclusive temporary files, ``fsync``,
atomic ``os.replace``, and directory ``fsync``.  GET operations never create
directories or files.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from typing import Any

from . import dispatch_routing, providers
from .errors import StorageError, ValidationError

ROLE_KEYS: tuple[str, ...] = ("ceo", "cto", "dev", "design", "test", "doc")
HARNESSES: tuple[str, ...] = ("opencode", "codex", "claude", "agy")
REASONING_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")

SCHEMA_VERSION = 1
DEFAULT_PRESET_VERSION = "phase3-v1"
MAX_PRESET_BYTES = 64 * 1024
MAX_CATALOG_BYTES = 1024 * 1024
MAX_CATALOG_ENTRIES = 1000

PRESETS_FILENAME = "role_presets.json"
CATALOG_FILENAME = dispatch_routing.CATALOG_FILENAME
ALLOWED_FILENAMES = frozenset({PRESETS_FILENAME, CATALOG_FILENAME})

_PRESET_TOP_KEYS = frozenset({"schema_version", "roles"})
_PRESET_ENTRY_KEYS = frozenset({"harness", "provider", "model", "reasoning_effort"})
_ROLE_KEY_SET = frozenset(ROLE_KEYS)
_HARNESS_SET = frozenset(HARNESSES)
_EFFORT_SET = frozenset(REASONING_EFFORTS)
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:-]{0,199}\Z")

_DEFAULT_ROLE_PRESETS: dict[str, dict[str, Any]] = {
    "ceo": {
        "harness": "agy",
        "provider": "google",
        "model": "gemini-4-neon-high",
        "reasoning_effort": "high",
    },
    "cto": {
        "harness": "codex",
        "provider": "openai",
        "model": "gpt-6.3-astra",
        "reasoning_effort": "medium",
    },
    "dev": {
        "harness": "agy",
        "provider": "google",
        "model": "gemini-4-neon-medium",
        "reasoning_effort": "medium",
    },
    "design": {
        "harness": "agy",
        "provider": "google",
        "model": "gemini-4-neon-medium",
        "reasoning_effort": "medium",
    },
    "test": {
        "harness": "opencode",
        "provider": "razer",
        "model": "qwen4-35b-a3b",
        "reasoning_effort": None,
    },
    "doc": {
        "harness": "codex",
        "provider": "openai",
        "model": "gpt-6.3-astra",
        "reasoning_effort": "medium",
    },
}


@dataclass(frozen=True)
class RolePresetFileState:
    """Validated snapshot of ``<project_root>/.teamcraft/role_presets.json``."""

    exists: bool
    raw_sha256: str | None
    roles: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class CatalogFileState:
    """Validated snapshot of ``<project_root>/.teamcraft/routes.json``."""

    exists: bool
    raw_sha256: str | None
    entries: tuple[dispatch_routing.CatalogEntry, ...]
    catalog_digest: str | None


def default_role_presets() -> dict[str, dict[str, Any]]:
    """Return a fresh copy of the built-in Phase 3 role recommendations."""

    return {role: dict(_DEFAULT_ROLE_PRESETS[role]) for role in ROLE_KEYS}


def validate_safe_identifier(value: Any, field: str) -> str:
    """Validate a bounded identifier (no spaces, slashes, control chars, or secrets)."""

    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise ValidationError(f"{field} must be a valid safe identifier")
    providers._reject_secrets(value, field)
    return value


def validate_role_preset_entry(value: Any, *, role: str = "preset") -> dict[str, Any]:
    """Validate a single role preset object against the closed 4-field schema."""

    if not isinstance(value, Mapping):
        raise ValidationError(f"role preset for {role} must be a JSON object")
    providers._reject_secrets(value, f"role_presets.{role}")
    if set(value.keys()) != _PRESET_ENTRY_KEYS:
        raise ValidationError(f"role preset for {role} has invalid fields")

    harness = value["harness"]
    if not isinstance(harness, str) or harness not in _HARNESS_SET:
        raise ValidationError(f"role preset harness for {role} is invalid")

    provider = validate_safe_identifier(value["provider"], f"role_presets.{role}.provider")
    model = validate_safe_identifier(value["model"], f"role_presets.{role}.model")

    effort = value["reasoning_effort"]
    if effort is not None:
        if not isinstance(effort, str) or effort not in _EFFORT_SET:
            raise ValidationError(
                f"role preset reasoning_effort for {role} is invalid"
            )

    return {
        "harness": harness,
        "provider": provider,
        "model": model,
        "reasoning_effort": effort,
    }


def parse_role_presets(value: Any) -> dict[str, dict[str, Any]]:
    """Parse and strictly validate a decoded ``role_presets.json`` document."""

    providers._reject_secrets(value, "role_presets")
    if not isinstance(value, Mapping):
        raise ValidationError("role presets document must be a JSON object")
    if set(value.keys()) != _PRESET_TOP_KEYS:
        raise ValidationError("role presets document has invalid top-level fields")

    schema_version = value["schema_version"]
    if isinstance(schema_version, bool) or schema_version != SCHEMA_VERSION:
        raise ValidationError("role presets schema_version must be integer 1")

    roles_raw = value["roles"]
    if not isinstance(roles_raw, Mapping):
        raise ValidationError("role presets roles must be a JSON object")
    if len(roles_raw) > len(ROLE_KEYS):
        raise ValidationError("role presets has too many role entries")

    normalized: dict[str, dict[str, Any]] = {}
    for role_key, entry in roles_raw.items():
        if not isinstance(role_key, str) or role_key not in _ROLE_KEY_SET:
            raise ValidationError("role presets contains an unknown role key")
        normalized[role_key] = validate_role_preset_entry(entry, role=role_key)
    return normalized


def _strict_json_loads(text: str, *, label: str) -> Any:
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
        return json.loads(
            text,
            object_pairs_hook=_no_dupes,
            parse_constant=_no_const,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ValidationError(f"{label} is not valid JSON") from exc


def _validate_filename(filename: str) -> str:
    if filename not in ALLOWED_FILENAMES:
        raise ValidationError("disallowed configuration filename")
    return filename


def _validate_project_root(project_root: str | Path) -> Path:
    if project_root is None or str(project_root) == "":
        raise ValidationError("project root is required")
    raw = str(project_root)
    if "\x00" in raw:
        raise ValidationError("project root is invalid")
    root = Path(raw)
    if not root.is_absolute():
        raise ValidationError("project root must be an absolute path")
    return root


def _open_dir_nofollow(path: str, *, dir_fd: int | None = None) -> int:
    flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    if dir_fd is None:
        fd = os.open(path, flags)
    else:
        fd = os.open(path, flags, dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ValidationError("configuration directory is not a directory")
        return fd
    except Exception:
        os.close(fd)
        raise


def _open_teamcraft_dir_ro(project_root: str | Path) -> tuple[int, int] | None:
    """Open ``(root_fd, tc_fd)`` read-only without creating anything.

    Returns ``None`` when ``.teamcraft`` does not exist.
    """

    root = _validate_project_root(project_root)
    try:
        root_fd = _open_dir_nofollow(str(root))
    except FileNotFoundError as exc:
        raise ValidationError("project root directory does not exist") from exc
    except OSError as exc:
        raise ValidationError("project root directory cannot be opened") from exc

    try:
        tc_fd = _open_dir_nofollow(".teamcraft", dir_fd=root_fd)
    except FileNotFoundError:
        os.close(root_fd)
        return None
    except OSError as exc:
        os.close(root_fd)
        raise ValidationError("configuration directory is invalid or unsafe") from exc
    return root_fd, tc_fd


def _open_teamcraft_dir_rw(project_root: str | Path) -> tuple[int, int]:
    """Open ``(root_fd, tc_fd)``, creating ``.teamcraft`` if absent."""

    root = _validate_project_root(project_root)
    try:
        root_fd = _open_dir_nofollow(str(root))
    except FileNotFoundError as exc:
        raise ValidationError("project root directory does not exist") from exc
    except OSError as exc:
        raise ValidationError("project root directory cannot be opened") from exc

    try:
        try:
            tc_fd = _open_dir_nofollow(".teamcraft", dir_fd=root_fd)
        except FileNotFoundError:
            try:
                os.mkdir(".teamcraft", 0o755, dir_fd=root_fd)
            except FileExistsError:
                pass
            except OSError as exc:
                raise ValidationError(
                    "configuration directory cannot be created"
                ) from exc
            tc_fd = _open_dir_nofollow(".teamcraft", dir_fd=root_fd)
    except ValidationError:
        os.close(root_fd)
        raise
    except OSError as exc:
        os.close(root_fd)
        raise ValidationError("configuration directory is invalid or unsafe") from exc
    return root_fd, tc_fd


def _read_config_bytes(
    project_root: str | Path, filename: str, *, max_bytes: int
) -> bytes | None:
    _validate_filename(filename)
    opened = _open_teamcraft_dir_ro(project_root)
    if opened is None:
        return None
    root_fd, tc_fd = opened
    file_fd: int | None = None
    try:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        try:
            file_fd = os.open(filename, flags, dir_fd=tc_fd)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ValidationError("configuration file cannot be opened safely") from exc

        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValidationError("configuration file must be a regular file")
        if st.st_size > max_bytes:
            raise ValidationError("configuration file exceeds size limit")

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(file_fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValidationError("configuration file exceeds size limit")
            chunks.append(chunk)
        return b"".join(chunks)
    except ValidationError:
        raise
    except OSError as exc:
        raise ValidationError("configuration file cannot be read") from exc
    finally:
        if file_fd is not None:
            try:
                os.close(file_fd)
            except OSError:
                pass
        os.close(tc_fd)
        os.close(root_fd)


def _check_target_not_unsafe(tc_fd: int, filename: str) -> None:
    try:
        st = os.lstat(filename, dir_fd=tc_fd)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValidationError("configuration file cannot be inspected") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValidationError("configuration file must be a regular file")


def _fsync_dir(dir_fd: int) -> None:
    try:
        os.fsync(dir_fd)
    except OSError as exc:
        if exc.errno in (errno.EINVAL, errno.EBADF, errno.EROFS):
            return
        raise StorageError(
            "configuration directory sync failed after replace; reload before retrying"
        ) from exc


def _write_config_bytes_atomic(
    project_root: str | Path,
    filename: str,
    encoded: bytes,
    *,
    max_bytes: int,
    verify_temp_path: Any = None,
) -> str:
    """Atomically write ``encoded`` to ``<project_root>/.teamcraft/<filename>``.

    Returns the SHA-256 hex digest of ``encoded``.
    """

    _validate_filename(filename)
    if len(encoded) > max_bytes:
        raise ValidationError("configuration file exceeds size limit")

    root = _validate_project_root(project_root)
    root_fd, tc_fd = _open_teamcraft_dir_rw(root)
    tmp_name = f".{filename}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    tmp_fd: int | None = None
    tmp_created = False
    replaced = False
    try:
        _check_target_not_unsafe(tc_fd, filename)
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            tmp_fd = os.open(tmp_name, flags, 0o600, dir_fd=tc_fd)
            tmp_created = True
        except OSError as exc:
            raise StorageError("unable to create temporary configuration file") from exc

        view = memoryview(encoded)
        written = 0
        while written < len(encoded):
            count = os.write(tmp_fd, view[written:])
            if count <= 0:
                raise StorageError("short write while saving configuration file")
            written += count
        os.fsync(tmp_fd)
        os.close(tmp_fd)
        tmp_fd = None

        if verify_temp_path is not None:
            verify_temp_path(root / ".teamcraft" / tmp_name)

        _check_target_not_unsafe(tc_fd, filename)
        if os.replace in os.supports_dir_fd:
            os.replace(tmp_name, filename, src_dir_fd=tc_fd, dst_dir_fd=tc_fd)
        else:  # pragma: no cover - non-POSIX fallback
            os.replace(
                str(root / ".teamcraft" / tmp_name),
                str(root / ".teamcraft" / filename),
            )
        replaced = True
        _fsync_dir(tc_fd)
        return hashlib.sha256(encoded).hexdigest()
    except (ValidationError, StorageError):
        if tmp_fd is not None:
            try:
                os.close(tmp_fd)
            except OSError:
                pass
        if tmp_created and not replaced:
            try:
                os.unlink(tmp_name, dir_fd=tc_fd)
            except OSError:
                pass
        raise
    except OSError as exc:
        if tmp_fd is not None:
            try:
                os.close(tmp_fd)
            except OSError:
                pass
        if tmp_created and not replaced:
            try:
                os.unlink(tmp_name, dir_fd=tc_fd)
            except OSError:
                pass
        raise StorageError("failed to persist configuration file") from exc
    finally:
        os.close(tc_fd)
        os.close(root_fd)


def read_role_preset_state(project_root: str | Path | None) -> RolePresetFileState:
    """Strictly read ``<project_root>/.teamcraft/role_presets.json``."""

    if project_root is None or str(project_root) == "":
        return RolePresetFileState(exists=False, raw_sha256=None, roles={})
    raw = _read_config_bytes(
        project_root, PRESETS_FILENAME, max_bytes=MAX_PRESET_BYTES
    )
    if raw is None:
        return RolePresetFileState(exists=False, raw_sha256=None, roles={})
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError("role presets file is not valid UTF-8") from exc
    document = _strict_json_loads(text, label="role presets file")
    roles = parse_role_presets(document)
    return RolePresetFileState(
        exists=True,
        raw_sha256=hashlib.sha256(raw).hexdigest(),
        roles=roles,
    )


def write_role_presets(
    project_root: str | Path,
    roles: Mapping[str, Mapping[str, Any]],
) -> RolePresetFileState:
    """Validate and atomically write ``<project_root>/.teamcraft/role_presets.json``."""

    if not isinstance(roles, Mapping):
        raise ValidationError("roles must be a JSON object")
    document = {
        "schema_version": SCHEMA_VERSION,
        "roles": {k: dict(v) if isinstance(v, Mapping) else v for k, v in roles.items()},
    }
    normalized = parse_role_presets(document)
    ordered_roles = {role: normalized[role] for role in ROLE_KEYS if role in normalized}
    payload = {
        "schema_version": SCHEMA_VERSION,
        "roles": ordered_roles,
    }
    encoded = (
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n"
    ).encode("utf-8")
    raw_sha256 = _write_config_bytes_atomic(
        project_root,
        PRESETS_FILENAME,
        encoded,
        max_bytes=MAX_PRESET_BYTES,
    )
    return RolePresetFileState(
        exists=True,
        raw_sha256=raw_sha256,
        roles=ordered_roles,
    )


def read_catalog_state(project_root: str | Path | None) -> CatalogFileState:
    """Strictly read ``<project_root>/.teamcraft/routes.json``."""

    if project_root is None or str(project_root) == "":
        return CatalogFileState(
            exists=False, raw_sha256=None, entries=(), catalog_digest=None
        )
    raw = _read_config_bytes(
        project_root, CATALOG_FILENAME, max_bytes=MAX_CATALOG_BYTES
    )
    if raw is None:
        return CatalogFileState(
            exists=False, raw_sha256=None, entries=(), catalog_digest=None
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError("route catalog file is not valid UTF-8") from exc
    document = _strict_json_loads(text, label="route catalog file")
    entries = dispatch_routing.parse_catalog(document)
    if len(entries) > MAX_CATALOG_ENTRIES:
        raise ValidationError("route catalog exceeds maximum entry count")
    return CatalogFileState(
        exists=True,
        raw_sha256=hashlib.sha256(raw).hexdigest(),
        entries=entries,
        catalog_digest=dispatch_routing.catalog_digest(entries),
    )


def write_catalog(
    project_root: str | Path,
    entries: Sequence[dispatch_routing.CatalogEntry | Mapping[str, Any]],
) -> CatalogFileState:
    """Validate, round-trip verify, and atomically write ``.teamcraft/routes.json``."""

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise ValidationError("route catalog must be a JSON array")
    if len(entries) > MAX_CATALOG_ENTRIES:
        raise ValidationError("route catalog exceeds maximum entry count")

    raw_payloads: list[dict[str, Any]] = []
    for item in entries:
        if isinstance(item, dispatch_routing.CatalogEntry):
            raw_payloads.append(item.payload())
        elif isinstance(item, Mapping):
            raw_payloads.append(dict(item))
        else:
            raise ValidationError("route catalog entry must be an object")

    parsed = dispatch_routing.parse_catalog(raw_payloads)
    if len(parsed) > MAX_CATALOG_ENTRIES:
        raise ValidationError("route catalog exceeds maximum entry count")

    for entry in parsed:
        if entry.locality == "local" and providers.is_reserved_pair(
            entry.harness, entry.provider
        ):
            raise ValidationError(
                "reserved cloud harness/provider pair cannot be local"
            )

    expected_digest = dispatch_routing.catalog_digest(parsed)
    serialized_entries = [entry.payload() for entry in parsed]
    encoded = (
        json.dumps(
            serialized_entries,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")

    def _verify_round_trip(tmp_path: Path) -> None:
        loaded = dispatch_routing.load_catalog(tmp_path)
        if dispatch_routing.catalog_digest(loaded) != expected_digest:
            raise ValidationError("route catalog round-trip digest mismatch")

    raw_sha256 = _write_config_bytes_atomic(
        project_root,
        CATALOG_FILENAME,
        encoded,
        max_bytes=MAX_CATALOG_BYTES,
        verify_temp_path=_verify_round_trip,
    )
    return CatalogFileState(
        exists=True,
        raw_sha256=raw_sha256,
        entries=parsed,
        catalog_digest=expected_digest,
    )


__all__ = [
    "CATALOG_FILENAME",
    "CatalogFileState",
    "DEFAULT_PRESET_VERSION",
    "HARNESSES",
    "MAX_CATALOG_BYTES",
    "MAX_CATALOG_ENTRIES",
    "MAX_PRESET_BYTES",
    "PRESETS_FILENAME",
    "REASONING_EFFORTS",
    "ROLE_KEYS",
    "RolePresetFileState",
    "SCHEMA_VERSION",
    "default_role_presets",
    "parse_role_presets",
    "read_catalog_state",
    "read_role_preset_state",
    "validate_role_preset_entry",
    "validate_safe_identifier",
    "write_catalog",
    "write_role_presets",
]
