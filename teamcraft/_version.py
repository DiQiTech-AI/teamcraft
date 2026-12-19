"""Single source of truth for the TeamCraft application version (P1.5).

Resolution order — pure stdlib, offline, and deliberately importing nothing
from the rest of the package, so this module can never participate in an
import cycle and is safe to import from any layer:

1. **Source checkout**: when ``pyproject.toml`` sits directly above the
   package directory, its ``[project].version`` is canonical.  Extraction
   uses a line-anchored regex instead of :mod:`tomllib` because this project
   supports Python 3.10, where :mod:`tomllib` does not exist (3.11+ only).
2. **Installed distribution** (wheel/sdist install):
   ``importlib.metadata.version("teamcraft")``.
3. **Offline fallback**: :data:`FALLBACK_VERSION`, used only when neither
   source above can resolve a value (import must never crash the package).

:data:`APP_VERSION` defined here is the one value the whole package reports:
``teamcraft.storage.APP_VERSION`` (re-exported by ``teamcraft/__init__.py``)
and the FastAPI application version in ``teamcraft.api.app`` both derive
from this single name, so the storage manifest, the diagnostics surface and
the HTTP API can never disagree again.
"""

from __future__ import annotations

import re
from pathlib import Path

__all__ = [
    "APP_VERSION",
    "DISTRIBUTION_NAME",
    "FALLBACK_VERSION",
    "resolve_version",
]

#: Distribution name used for the installed-metadata lookup.
DISTRIBUTION_NAME = "teamcraft"

#: Last-resort version when neither the source checkout's ``pyproject.toml``
#: nor installed distribution metadata can resolve a value.  This is the
#: canonical public version; only the degenerate offline path uses it.
FALLBACK_VERSION = "0.2.1"

#: Line-anchored ``version = "..."`` (double or single quotes) key matcher.
#: The ``^[ \t]*`` anchor plus the ``[ \t]*=`` shape prevent sibling keys
#: such as ``requires-python`` or ``dynamic = ["version"]`` from ever being
#: mistaken for the project version.
_VERSION_KEY_RE = re.compile(
    r"""^[ \t]*version[ \t]*=[ \t]*"""
    r"""(?:"(?P<double>[^"\r\n]+)"|'(?P<single>[^'\r\n]+)')""",
    re.MULTILINE,
)

#: A TOML table header line (``[table]`` or ``[[array-of-tables]]``, optional
#: trailing comment).  Used to bound the ``[project]`` slice so keys of later
#: tables — for example a ``version`` under ``[tool.something]`` — can never
#: win the match.
_TABLE_HEADER_RE = re.compile(
    r"^[ \t]*\[\[?[^\]\r\n]+\]\]?[ \t]*(?:#.*)?$",
    re.MULTILINE,
)

#: Exact ``[project]`` table header (not ``[project.something]`` siblings).
_PROJECT_HEADER_RE = re.compile(
    r"^[ \t]*\[project\][ \t]*(?:#.*)?$",
    re.MULTILINE,
)


def _project_section(text: str) -> str:
    """Return the body of the top-level ``[project]`` table (``""`` if absent)."""

    header = _PROJECT_HEADER_RE.search(text)
    if header is None:
        return ""
    rest = text[header.end() :]
    following = _TABLE_HEADER_RE.search(rest)
    return rest if following is None else rest[: following.start()]


def _version_from_pyproject_text(text: str) -> str:
    """Extract ``[project].version`` from raw ``pyproject.toml`` text.

    Raises :class:`ValueError` when the ``[project]`` table, its quoted
    ``version`` key, or a non-empty value is missing.  Regex-based on
    purpose: :mod:`tomllib` is Python 3.11+ and this project supports 3.10.
    """

    text = text.replace("\r\n", "\n")
    section = _project_section(text)
    if not section:
        raise ValueError("pyproject.toml has no [project] table")
    match = _VERSION_KEY_RE.search(section)
    if match is None:
        raise ValueError("[project] table has no quoted version key")
    value = (match.group("double") or match.group("single")).strip()
    if not value:
        raise ValueError("[project].version is empty")
    return value


def _version_from_pyproject(pyproject_path: Path) -> str:
    """Read and parse ``pyproject.toml`` at *pyproject_path*."""

    return _version_from_pyproject_text(pyproject_path.read_text(encoding="utf-8"))


def _version_from_metadata(distribution: str = DISTRIBUTION_NAME) -> str | None:
    """Installed-distribution version via :mod:`importlib.metadata`.

    Returns ``None`` when the distribution is not installed or metadata is
    unavailable for any reason — never raises, so offline/air-gapped import
    always succeeds via the caller's fallback.
    """

    try:
        from importlib import metadata
    except ImportError:  # pragma: no cover - stdlib since Python 3.8
        return None
    try:
        value = metadata.version(distribution)
    except Exception:  # noqa: BLE001 — offline safety: any metadata failure
        # (missing distribution, unreadable metadata, odd backends) must
        # fall through to the caller's fallback instead of crashing.
        return None
    value = (value or "").strip()
    return value or None


def _package_root() -> Path:
    """Directory that contains the ``teamcraft`` package directory."""

    return Path(__file__).resolve().parent.parent


def resolve_version() -> str:
    """Resolve the single source-of-truth application version.

    Order (see the module docstring): source-checkout ``pyproject.toml`` →
    installed distribution metadata → :data:`FALLBACK_VERSION`.
    """

    pyproject_path = _package_root() / "pyproject.toml"
    if pyproject_path.is_file():
        try:
            return _version_from_pyproject(pyproject_path)
        except (OSError, ValueError):
            # A source checkout whose pyproject.toml is unreadable or
            # unparsable must not crash every import of the package; fall
            # through to the remaining sources instead.
            pass
    return _version_from_metadata() or FALLBACK_VERSION


#: The one version value the whole package reports.  ``storage.APP_VERSION``
#: and the FastAPI application version are this exact object.
APP_VERSION = resolve_version()
