"""M5-01 Harness/Provider capability discovery and Attempt snapshots.

The registry is an append-only projection over the existing event store.  Probe
code accepts no credentials, reads no environment variables, and the oMLX
transport is restricted to an unauthenticated loopback HTTP endpoint.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from . import ceo_protocol, events, storage
from .clock import Clock, SystemClock
from .errors import ConflictError, NotFoundError, StorageError, ValidationError

CAPABILITY_PROBE_EVENT = "provider.capability_probe"
ATTEMPT_CAPABILITY_EVENT = "attempt.capability_snapshot"
HEALTH_STATES = frozenset({"healthy", "unhealthy", "unknown", "unsupported"})
CAPABILITY_STATES = frozenset({"supported", "unsupported", "unknown"})
DEFAULT_TTL_SECONDS = 300
MAX_HARNESS_VERSION_OUTPUT_BYTES = 4096
#: Exact Claude Code releases pinned to their verified adapter scope:
#: ``"2.1.348 (Claude Code)"`` completed E1-E8 contract verification with
#: real/mock separation (sections 12.74/12.75); ``"2.1.353 (Claude Code)"``
#: completed direct-CLI E1/E2 discovery (section 12.76), isolated/main-project
#: real worker smoke and Phase-2 exact usage collection (sections 12.81/12.82),
#: and full formal-member E1-E8 equivalence verification in an isolated project
#: with real/mock separation and zero protocol drift (section 12.87).  Unlisted
#: versions (including bare numeric strings such as ``"2.1.348"`` /
#: ``"2.1.353"``, future releases, prefixes, wildcards, or additional suffixes)
#: fail closed as ``unsupported`` even when observed; Skill/protocol validation
#: remains required (:data:`CLAUDE_CONTRACT_REQUIRES_SKILL`) and
#: ``event_stream`` / ``prompt_ack`` stay ``"unknown"``.
CLAUDE_COMPATIBLE_VERSIONS: frozenset[str] = frozenset({
    "2.1.348 (Claude Code)",
    "2.1.353 (Claude Code)",
})
#: A contract version alone is insufficient: skill discovery must also pass.
#: (Kept as an explicit named requirement for the P3 contract review.)
CLAUDE_CONTRACT_REQUIRES_SKILL = True
#: Exact Antigravity releases independently verified against the adapter
#: contract (E1-E8).  Unlisted versions stay ``unsupported`` even when
#: observed; skill discovery remains required and ``usage_projection`` tracks
#: :data:`teamcraft.agy_usage._PRODUCTION_VERIFIED` (``supported`` when open,
#: ``unsupported`` while false).
AGY_COMPATIBLE_VERSIONS: frozenset[str] = frozenset({"1.6.0"})
AGY_CONTRACT_REQUIRES_SKILL = True
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}\Z")
_LOCAL_PROVIDER_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
_RESERVED_LOCAL_PROVIDER_NAMES = frozenset({
    "openai", "anthropic", "deepseek", "openrouter", "google", "gemini",
    "claude", "codex", "opencode", "agy",
})
_SAFE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+:/()-]{0,199}\Z")
_VERSION_DIAGNOSTIC = re.compile(r"(?:warning|warn|error|platformerror)\b", re.I)
#: Scan untrusted metadata for credential-shaped *fields* and *text*.  The
#: bare ``key`` alternative is boundary-anchored so ordinary words such as
#: "monkey" are not mistaken for credential material; ``password:hunter2``,
#: ``api_key=...``, ``Authorization: Basic ...``, URL userinfo, Bearer tokens
#: and ``sk-`` keys are all rejected before anything can be persisted.
_CREDENTIAL_NAMES = (
    r"api[_-]?key|apikey|authorization|bearer|password|passwd|secret|token|"
    r"ssh|iam|credential"
)
_SECRET_KEY = re.compile(
    rf"(?<![A-Za-z0-9])(?:{_CREDENTIAL_NAMES}|key)s?(?![A-Za-z0-9])", re.I
)
_CREDENTIAL_TEXT = re.compile(
    rf"(?:\bBearer\s+\S+"
    rf"|\bsk-[A-Za-z0-9_-]{{8,}}"
    rf"|(?<![A-Za-z0-9])(?:{_CREDENTIAL_NAMES}|key)[A-Za-z0-9_-]{{0,32}}\s*[:=]\s*\S+"
    rf"|(?:[A-Za-z][A-Za-z0-9+.-]*:)?//[^\s/?#]*@)",
    re.I,
)

ProcessRunner = Callable[[Sequence[str], str, float], tuple[int, str]]
HttpGetter = Callable[[str, float], tuple[int, bytes]]
HttpPoster = Callable[[str, bytes, float], tuple[int, bytes]]


def _now(clock: Clock | None) -> datetime:
    source = clock if clock is not None else SystemClock()
    now = source.now()
    if now.utcoffset() is None:
        raise ValidationError("clock must include a timezone")
    return now.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("capability snapshot has an invalid timestamp") from exc
    if parsed.tzinfo is None:
        raise ValidationError("capability snapshot timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _safe_name(value: str | None, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if isinstance(value, str):
        _reject_secrets(value, field)
    if not isinstance(value, str) or not _SAFE_NAME.fullmatch(value):
        raise ValidationError(f"{field} must be a bounded safe identifier")
    return value


def _safe_version(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    _reject_secrets(text, "version")
    if not _SAFE_VERSION.fullmatch(text):
        raise ValidationError("version must be bounded printable metadata")
    return text


def _reject_secrets(value: Any, path: str = "payload") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValidationError(f"{path} contains a forbidden credential-shaped field")
            _reject_secrets(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]")
    elif isinstance(value, str) and _CREDENTIAL_TEXT.search(value):
        raise ValidationError(f"{path} contains credential-shaped text")


@dataclass(frozen=True)
class CapabilitySnapshot:
    entity_type: str
    name: str
    version: str | None
    provider: str | None
    models: tuple[str, ...]
    discovery: Mapping[str, str]
    capabilities: Mapping[str, str]
    health: str
    reason_code: str
    source: str
    observed_at: str
    valid_until: str

    def __post_init__(self) -> None:
        if self.entity_type not in {"harness", "provider"}:
            raise ValidationError("entity_type must be harness or provider")
        _safe_name(self.name, "name")
        _safe_version(self.version)
        _safe_name(self.provider, "provider", optional=True)
        if self.health not in HEALTH_STATES:
            raise ValidationError("unknown health state")
        _safe_name(self.reason_code, "reason_code")
        if not isinstance(self.source, str) or not self.source:
            raise ValidationError("source must not be blank")
        observed, valid = _parse_time(self.observed_at), _parse_time(self.valid_until)
        if valid < observed:
            raise ValidationError("valid_until cannot precede observed_at")
        for model in self.models:
            _safe_name(model, "model")
        for mapping_name, mapping in (("discovery", self.discovery), ("capabilities", self.capabilities)):
            for key, state in mapping.items():
                _safe_name(str(key), f"{mapping_name} key")
                if state not in CAPABILITY_STATES:
                    raise ValidationError(f"{mapping_name} state must be supported, unsupported, or unknown")
        _reject_secrets(self.payload())

    def payload(self) -> dict[str, Any]:
        value = asdict(self)
        value["models"] = list(self.models)
        value["discovery"] = dict(self.discovery)
        value["capabilities"] = dict(self.capabilities)
        return value

    @property
    def snapshot_digest(self) -> str:
        return _digest(self.payload())

    def effective_health(self, *, now: datetime | None = None) -> dict[str, Any]:
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if current < _parse_time(self.observed_at):
            return {"status": "unknown", "healthy": False, "reason_code": "probe_future"}
        stale = current > _parse_time(self.valid_until)
        if stale:
            return {"status": "stale", "healthy": False, "reason_code": "probe_stale"}
        return {
            "status": self.health,
            "healthy": self.health == "healthy",
            "reason_code": self.reason_code,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "CapabilitySnapshot":
        try:
            return cls(
                entity_type=str(value["entity_type"]), name=str(value["name"]),
                version=None if value.get("version") is None else str(value["version"]),
                provider=None if value.get("provider") is None else str(value["provider"]),
                models=tuple(str(item) for item in value.get("models", [])),
                discovery={str(k): str(v) for k, v in dict(value["discovery"]).items()},
                capabilities={str(k): str(v) for k, v in dict(value["capabilities"]).items()},
                health=str(value["health"]), reason_code=str(value["reason_code"]),
                source=str(value["source"]), observed_at=str(value["observed_at"]),
                valid_until=str(value["valid_until"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError("malformed capability snapshot payload") from exc


def _default_process_runner(argv: Sequence[str], cwd: str, timeout: float) -> tuple[int, str]:
    # Harness version probes must not consult the user's config, logs, cache,
    # credentials, or proxy settings.  A fresh HOME/XDG scope also gives tools
    # such as OpenCode a writable log location without touching user state.
    with tempfile.TemporaryDirectory(prefix="teamcraft-harness-probe-") as home:
        root = Path(home)
        config, data, cache = root / "config", root / "data", root / "cache"
        for directory in (config, data, cache):
            directory.mkdir(mode=0o700)
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin",
            "HOME": str(root),
            "XDG_CONFIG_HOME": str(config),
            "XDG_DATA_HOME": str(data),
            "XDG_CACHE_HOME": str(cache),
        }
        try:
            result = subprocess.run(
                list(argv), cwd=cwd, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace",
                timeout=timeout, check=False, env=env,
            )
        except FileNotFoundError:
            return 127, ""
        except subprocess.TimeoutExpired:
            return 124, ""
        except (OSError, UnicodeError):
            return 126, ""
    output = result.stdout
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    return int(result.returncode), (output or "")[:MAX_HARNESS_VERSION_OUTPUT_BYTES]


def _is_regular_non_symlink(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode)


def _claude_skill_valid(root: Path) -> bool:
    """Verify the managed ``.claude/skills/teamcraft-ceo`` Skill and protocol.

    Never falls back to ``.agents/``.  Every path component through
    ``SKILL.md``, ``references/CEO_PROTOCOL.md``, and
    ``references/protocol.manifest.json`` must be a real directory/regular
    file (never a symlink) and pass :func:`ceo_protocol.discover_protocol`.
    """
    claude_dir = root / ".claude"
    skills_dir = claude_dir / "skills"
    skill_dir = skills_dir / "teamcraft-ceo"
    skill_md = skill_dir / "SKILL.md"
    refs_dir = skill_dir / "references"
    protocol_md = refs_dir / "CEO_PROTOCOL.md"
    manifest_json = refs_dir / "protocol.manifest.json"
    if any(
        path.is_symlink()
        for path in (
            claude_dir, skills_dir, skill_dir, skill_md,
            refs_dir, protocol_md, manifest_json,
        )
    ):
        return False
    if not all(
        _is_regular_non_symlink(path)
        for path in (skill_md, protocol_md, manifest_json)
    ):
        return False
    try:
        ceo_protocol.discover_protocol(root, "claude")
    except (ceo_protocol.ProtocolError, OSError):
        return False
    return True


def _bounded_version(output: str) -> str | None:
    for raw_line in output[:MAX_HARNESS_VERSION_OUTPUT_BYTES].splitlines():
        line = raw_line.strip()
        if (not line or len(line) > 200 or _VERSION_DIAGNOSTIC.match(line)
                or not any(char.isdigit() for char in line)):
            continue
        if _SAFE_VERSION.fullmatch(line):
            return line
    return None


def probe_harness(name: str, project_root: str | Path, *, runner: ProcessRunner | None = None,
                  clock: Clock | None = None, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> CapabilitySnapshot:
    """Probe one local harness into a capability snapshot.

    Both ``claude`` and ``agy`` run only the bounded ``<executable> --version``
    observation (via ``runner`` or :func:`_default_process_runner` with a 5 s
    timeout, isolated temporary HOME/XDG, minimal environment, and bounded
    output) plus project Skill/protocol checks.  Observing a version never
    claims support on its own: health stays ``unsupported`` unless the exact
    observed version is listed in the harness's compatible contract registry
    (pinned exact releases for Claude and Antigravity) and Skill/protocol
    validation passes.
    Unmeasured ``event_stream`` and ``prompt_ack`` capabilities stay
    ``unknown``.
    """

    name = str(_safe_name(name, "harness"))
    if ttl_seconds <= 0:
        raise ValidationError("ttl_seconds must be positive")
    observed = _now(clock)
    if name in {"claude", "agy"}:
        root = Path(project_root).resolve()
        run = runner or _default_process_runner
        # Default probes run with a minimal sanitized PATH.  Resolve the
        # executable against the caller's PATH first so user-local installs
        # (for example ~/.local/bin/agy) stay discoverable without leaking
        # any environment into the child process.
        executable = (shutil.which(name) or name) if runner is None else name
        code, output = run((executable, "--version"), str(root), 5.0)
        version = _bounded_version(output) if code == 0 else None
        if name == "claude":
            skill = _claude_skill_valid(root)
            rules = _is_regular_non_symlink(root / "CLAUDE.md")
            compatible = CLAUDE_COMPATIBLE_VERSIONS
            requires_skill = CLAUDE_CONTRACT_REQUIRES_SKILL
        else:
            skill = (root / ".agents/skills/teamcraft-ceo/SKILL.md").is_file()
            rules = (root / "GEMINI.md").is_file() or (root / "AGENTS.md").is_file()
            compatible = AGY_COMPATIBLE_VERSIONS
            requires_skill = AGY_CONTRACT_REQUIRES_SKILL
        contract_ok = (
            code == 0 and version is not None
            and version in compatible
            and (skill or not requires_skill)
        )
        if code != 0:
            reason = ("executable_missing" if code == 127
                     else "version_probe_failed")
        elif version is None:
            reason = "version_unparsable"
        elif contract_ok:
            reason = "ok"
        else:
            reason = "adapter_pending_version_seen"
        # Contract is required for health; observation alone never upgrades it,
        # and ack/event capabilities are deliberately left unmeasured.
        health = "healthy" if contract_ok else "unsupported"
        discovery = {
            "skill_rules": "supported" if skill else "unsupported",
            "project_rules": "supported" if rules else "unsupported",
        }
        capabilities = {"event_stream": "unknown", "prompt_ack": "unknown"}
        if name == "agy":
            from . import agy_usage

            discovery.update({
                "binary": (
                    "supported" if code == 0 and version is not None
                    else "unsupported"
                ),
                "skill": "supported" if skill else "unsupported",
                "rules": "supported" if rules else "unsupported",
                # The bounded version subprocess cannot attest Herdr state.
                "herdr_kind": "unknown",
                "integration": "unknown",
            })
            capabilities.update({
                "cli_preflight": (
                    "supported" if code == 0 and version is not None
                    else "unsupported"
                ),
                "interactive_ready": "unknown",
                "lifecycle": "unknown",
                "native_session": "unknown",
                "usage_projection": (
                    "supported" if agy_usage._PRODUCTION_VERIFIED
                    else "unsupported"
                ),
            })
        return CapabilitySnapshot("harness", name, version, None, (),
            discovery,
            capabilities,
            health, reason, "local_process", _iso(observed),
            _iso(observed + timedelta(seconds=ttl_seconds)))
    executable = {"codex": "codex", "opencode": "opencode"}.get(name)
    if executable is None:
        raise ValidationError("unsupported harness name")
    root = Path(project_root).resolve()
    run = runner or _default_process_runner
    code, output = run((executable, "--version"), str(root), 5.0)
    skill = (root / ".agents/skills/teamcraft-ceo/SKILL.md").is_file()
    rules = ((root / "AGENTS.md").is_file() if name == "codex"
             else (root / ".opencode/agents").is_dir())
    version = _bounded_version(output) if code == 0 else None
    if code == 0 and version is not None:
        health, reason = "healthy", "ok"
    elif code == 0:
        # Exit 0 proves the executable ran, NOT that its version is
        # identifiable.  Match the Claude path: unparsable version is
        # unhealthy rather than "healthy with unknown version".
        health, reason = "unhealthy", "version_unparsable"
    elif code == 127:
        health, reason = "unhealthy", "executable_missing"
    else:
        health, reason = "unhealthy", "version_probe_failed"
    return CapabilitySnapshot("harness", name, version, None, (),
        {"skill_rules": "supported" if skill else "unsupported",
         "project_rules": "supported" if rules else "unsupported"},
        {"event_stream": "unknown", "prompt_ack": "unknown"},
        health, reason, "local_process", _iso(observed),
        _iso(observed + timedelta(seconds=ttl_seconds)))


def _validated_loopback_base(base_url: str):
    """Validate the shared oMLX transport constraints and return the URL parts.

    Literal addresses only: accepting ``localhost`` would make the trust
    decision depend on mutable hosts/DNS resolution.  Only plain http without
    userinfo/query/fragment is allowed, so a probe can never be steered at a
    credential-bearing or non-loopback endpoint.
    """

    try:
        parsed = urlsplit(base_url)
        host = parsed.hostname
        try:
            loopback = host is not None and ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
    except ValueError as exc:
        raise ValidationError("oMLX base URL is invalid") from exc
    if parsed.scheme != "http" or not loopback or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValidationError("oMLX probe requires an unauthenticated loopback http URL")
    return parsed


def _loopback_models_url(base_url: str) -> str:
    parsed = _validated_loopback_base(base_url)
    path = parsed.path.rstrip("/")
    if path.endswith("/models"):
        model_path = path
    elif path.endswith("/v1"):
        model_path = path + "/models"
    else:
        model_path = path + "/v1/models"
    return urlunsplit((parsed.scheme, parsed.netloc, model_path, "", ""))


def _loopback_chat_url(base_url: str) -> str:
    parsed = _validated_loopback_base(base_url)
    path = parsed.path.rstrip("/")
    if path.endswith("/chat/completions"):
        chat_path = path
    elif path.endswith("/v1"):
        chat_path = path + "/chat/completions"
    else:
        chat_path = path + "/v1/chat/completions"
    return urlunsplit((parsed.scheme, parsed.netloc, chat_path, "", ""))


class _RefuseRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject every redirect so a loopback probe cannot be steered off-host.

    urllib follows 3xx responses by default, which would let a loopback
    endpoint hand the probe to an arbitrary external URL.  Refusing at the
    redirect hook keeps every request on the already-validated loopback
    origin; the resulting ``HTTPError`` is reported as a plain probe failure
    by :func:`_default_http_get`.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, "oMLX probe refuses HTTP redirects", headers, fp
        )


def _default_http_get(url: str, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    # A provider health probe must not inherit HTTP(S)_PROXY/NO_PROXY or any
    # authentication behavior from the host environment.  The endpoint is
    # already constrained to loopback; this explicit empty ProxyHandler keeps
    # urllib from consulting ambient proxy configuration on the request path.
    # The redirect handler is deliberately restrictive: a loopback service
    # must never be able to redirect the probe to a non-loopback origin.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _RefuseRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as response:
            return int(response.status), response.read(262145)
    except urllib.error.HTTPError as exc:
        return int(exc.code), b""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, b""


def _default_http_post(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
    """POST a bounded JSON body to an already-validated loopback URL.

    Deliberately separate from :func:`_default_http_get`: the inference probe
    sends a JSON request body and classifies timeouts distinctly from a
    disconnected service.  No Authorization header, no ambient proxy, and the
    same redirect-refusal guarantee apply.
    """

    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Accept": "application/json",
                 "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _RefuseRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as response:
            return int(response.status), response.read(262145)
    except urllib.error.HTTPError as exc:
        return int(exc.code), b""
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise TimeoutError("oMLX inference request timed out") from exc
        return 0, b""
    except TimeoutError:
        raise
    except OSError:
        return 0, b""


def _validate_local_provider_name(provider_name: str) -> str:
    if not isinstance(provider_name, str) or not _LOCAL_PROVIDER_NAME.fullmatch(provider_name):
        raise ValidationError(
            "provider_name must be a lowercase identifier matching [a-z][a-z0-9_-]{0,31}"
        )
    if _SECRET_KEY.search(provider_name) or _CREDENTIAL_TEXT.search(provider_name):
        raise ValidationError("provider_name contains forbidden credential-shaped text")
    if provider_name in _RESERVED_LOCAL_PROVIDER_NAMES:
        raise ValidationError(f"provider_name {provider_name!r} is reserved")
    return provider_name


def probe_omlx(base_url: str = "http://127.0.0.1:8000/v1", *, provider_name: str = "omlx",
               getter: HttpGetter | None = None,
               clock: Clock | None = None, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> CapabilitySnapshot:
    if ttl_seconds <= 0:
        raise ValidationError("ttl_seconds must be positive")
    provider_name = _validate_local_provider_name(provider_name)
    url = _loopback_models_url(base_url)
    observed = _now(clock)
    status, body = (getter or _default_http_get)(url, 5.0)
    models: tuple[str, ...] = ()
    version: str | None = None
    reason = "service_disconnected" if status == 0 else "http_error"
    health = "unhealthy"
    if status == 200 and len(body) <= 262144:
        try:
            document = json.loads(body.decode("utf-8"))
            if not isinstance(document, dict):
                raise TypeError("oMLX response must be a JSON object")
            raw_models = document.get("data")
            if not isinstance(raw_models, list):
                raise TypeError("oMLX response data must be a list")
            safe_models: set[str] = set()
            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                model_id = item.get("id")
                if not isinstance(model_id, str) or not _SAFE_NAME.fullmatch(model_id):
                    continue
                _reject_secrets(model_id, "omlx.models")
                safe_models.add(model_id)
            candidate_version = _safe_version(document.get("version"))
            _reject_secrets(candidate_version, "omlx.version")
            models = tuple(sorted(safe_models))
            version = candidate_version
            health, reason = "healthy", "ok"
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError,
                TypeError, ValueError, ValidationError):
            models, version = (), None
            health, reason = "unhealthy", "invalid_response"
    # A read-only /v1/models fetch establishes catalog readability only.  It
    # cannot prove that the service accepts an inference request, so that
    # capability stays "unknown" rather than being inferred from a GET.
    return CapabilitySnapshot("provider", provider_name, version, "openai_compatible", models,
        {"model_catalog": "supported" if health == "healthy" else "unknown"},
        {"inference_request": "unknown", "event_stream": "unsupported", "prompt_ack": "unsupported"},
        health, reason, url, _iso(observed), _iso(observed + timedelta(seconds=ttl_seconds)))


#: The only request this probe is allowed to send.  A fixed single-turn prompt
#: keeps the inference evidence narrow: it proves a chat completion round-trip
#: returned usable content, not model quality or task capability.
_INFERENCE_PROMPT = "Reply with the single word OK."
#: Completion budget for the probe.  Reasoning models spend tokens on private
#: ``reasoning_content`` before emitting ``message.content``, so a tiny budget
#: can make a healthy service look empty (``finish_reason="length"`` with
#: ``content=null``).  512 tokens is still a bounded probe but leaves room for
#: a short reasoning preamble plus the one-word answer.
INFERENCE_PROBE_MAX_TOKENS = 512
#: Wall-clock budget for the single probe request.  Loopback cold starts were
#: measured at 24-32s when the model is not resident, so the previous 30s
#: default raced the service's own warm-up and produced spurious timeouts.
INFERENCE_PROBE_TIMEOUT_SECONDS = 90.0


def _inference_body(model: str) -> bytes:
    return _canonical({
        "model": model,
        "messages": [{"role": "user", "content": _INFERENCE_PROMPT}],
        "temperature": 0,
        "max_tokens": INFERENCE_PROBE_MAX_TOKENS,
    }).encode("utf-8")


def probe_omlx_inference(base_url: str = "http://127.0.0.1:8000/v1", *, model: str,
                         provider_name: str = "omlx",
                         poster: HttpPoster | None = None, clock: Clock | None = None,
                         ttl_seconds: int = DEFAULT_TTL_SECONDS,
                         timeout: float = INFERENCE_PROBE_TIMEOUT_SECONDS) -> CapabilitySnapshot:
    """Probe one real chat completion on an unauthenticated loopback oMLX.

    ``inference_request`` is declared ``supported`` ONLY when a real POST to
    ``/chat/completions`` returns HTTP 200 with a JSON object whose first
    choice carries a non-blank ``message.content``.  Catalog readability
    (:func:`probe_omlx`) deliberately remains a separate, weaker observation.
    Credential-shaped model identifiers are refused before any request; a
    credential-shaped response is failed closed as ``invalid_response``.

    The request uses :data:`INFERENCE_PROBE_MAX_TOKENS` and defaults to
    :data:`INFERENCE_PROBE_TIMEOUT_SECONDS` so reasoning models and cold starts
    are measured rather than truncated.  A reasoning-only completion still
    stays ``empty_content``/``unhealthy``: a larger budget relaxes the probe's
    resource limits, never its support criteria.
    """

    if ttl_seconds <= 0:
        raise ValidationError("ttl_seconds must be positive")
    provider_name = _validate_local_provider_name(provider_name)
    # Validate the model before touching the network.  ``_safe_name`` applies
    # both the bounded-identifier rule and the existing secret detector, so a
    # credential-shaped model can never be echoed into a snapshot.
    model = str(_safe_name(model, "model"))
    url = _loopback_chat_url(base_url)
    observed = _now(clock)
    capabilities = {"inference_request": "unknown"}
    health, reason = "unhealthy", "invalid_response"
    try:
        status, body = (poster or _default_http_post)(
            url, _inference_body(model), timeout)
    except TimeoutError:
        status, body = 0, b""
        reason = "timeout"
    except (urllib.error.URLError, OSError):
        status, body = 0, b""
        reason = "service_disconnected"
    if reason != "timeout":
        if status == 0:
            reason = "service_disconnected"
        elif status != 200:
            reason = "http_error"
        elif len(body) > 262144:
            reason = "invalid_response"
        else:
            try:
                document = json.loads(body.decode("utf-8"))
                if not isinstance(document, dict):
                    raise TypeError("oMLX inference response must be a JSON object")
                choices = document.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise TypeError("oMLX inference response requires choices")
                first = choices[0]
                if not isinstance(first, dict):
                    raise TypeError("oMLX inference choice must be an object")
                message = first.get("message")
                if not isinstance(message, dict):
                    raise TypeError("oMLX inference choice requires a message")
                content = message.get("content")
                reasoning = message.get("reasoning_content")
                if isinstance(content, str) and content.strip():
                    # Only the declared content is untrusted text we would
                    # acknowledge; usage keys such as ``prompt_tokens`` are
                    # counters, not credentials, so the whole document is not
                    # scanned here.
                    _reject_secrets(content, "omlx.inference.content")
                    health, reason = "healthy", "ok"
                    capabilities = {"inference_request": "supported"}
                elif (content is None
                      or (isinstance(content, str) and not content.strip())) \
                        and isinstance(reasoning, str) and reasoning.strip():
                    # A reasoning-only completion: the service answered, but
                    # no usable content exists.  This is NOT inference support.
                    reason = "empty_content"
                else:
                    reason = "invalid_response"
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError,
                    TypeError, ValueError, ValidationError):
                reason = "invalid_response"
    return CapabilitySnapshot(
        "provider", f"{provider_name}-inference", None, provider_name, (model,),
        {"model_catalog": "unknown"}, capabilities, health, reason, url,
        _iso(observed), _iso(observed + timedelta(seconds=ttl_seconds)))


_RESERVED_PAIRS = {
    ("codex", "openai"), ("claude", "anthropic"),
    ("opencode", "deepseek"), ("agy", "google"),
}
_LEDGER_DISCOVERY = {"model_catalog": "unknown", "session_ledger": "supported"}
_LEDGER_CAPABILITIES = {"inference_request": "supported", "event_stream": "unknown",
                        "prompt_ack": "unknown"}


def is_reserved_pair(harness: str, provider: str) -> bool:
    return (harness, provider) in _RESERVED_PAIRS


def has_attestation_reader(harness: str, provider: str) -> bool:
    return is_reserved_pair(harness, provider)


def probe_attested_provider(harness: str, provider_name: str, *,
                            ledger_path: Path | None, sessions_root: Path | None,
                            clock: Clock | None = None,
                            ttl_seconds: int = DEFAULT_TTL_SECONDS,
                            native_session_id: str | None = None,
                            project_root: Path | None = None,
                            selection: object = None,
                            started_at: object = None,
                            finished_at: object = None) -> CapabilitySnapshot:
    """Project a complete local response without refreshing its timestamp."""
    _safe_name(harness, "harness")
    _safe_name(provider_name, "provider")
    if (provider_name.lower() in {"omlx", "omlx-inference"} or
            (harness != "opencode" and not is_reserved_pair(harness, provider_name))):
        raise ValidationError("unregistered cloud harness/provider pair")
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= DEFAULT_TTL_SECONDS:
        raise ValidationError("ledger TTL must be an integer from 1 to 300")
    now = _now(clock)
    supported = has_attestation_reader(harness, provider_name)
    if (harness != "agy"
            and any(value is not None for value in
                    (selection, started_at, finished_at))):
        raise ValidationError("Attempt window is only supported for Antigravity")
    ledger = None
    expected_session = None
    if supported and harness == "opencode":
        if (ledger_path is not None or sessions_root is not None
                or native_session_id is None or project_root is None):
            raise ValidationError("OpenCode attestation requires only a session ID and project root")
        from .opencode_usage import read_opencode_attestation
        expected_session = native_session_id
        ledger = read_opencode_attestation(native_session_id, project_root=project_root, now=now)
        if ledger is not None and ledger.reason == "ledger_refused":
            raise ValidationError("ledger_refused")
    elif supported and harness == "agy":
        if (ledger_path is None or native_session_id is not None
                or project_root is not None
                or selection is None or started_at is None
                or finished_at is None):
            raise ValidationError(
                "Antigravity attestation requires a transcript, selection,"
                " started_at, and finished_at")
        from .agy_usage import default_agy_brain_root, read_agy_attestation
        brain_root = default_agy_brain_root() if sessions_root is None else Path(sessions_root)
        transcript_path = Path(ledger_path)
        ledger = read_agy_attestation(
            transcript_path, brain_root=brain_root, selection=selection,
            started_at=started_at, finished_at=finished_at,
        )
        if ledger is not None and ledger.reason == "ledger_refused":
            raise ValidationError("ledger_refused")
        try:
            relative = transcript_path.relative_to(brain_root)
        except ValueError as exc:
            raise ValidationError("ledger_refused") from exc
        if len(relative.parts) != 4:
            raise ValidationError("ledger_refused")
        expected_session = relative.parts[0]
    elif supported:
        if not sessions_root or native_session_id is not None or project_root is not None:
            raise ValidationError("file attestation requires only a sessions root and optional ledger")
        if ledger_path is not None:
            from .harness_usage import read_session_ledger
            ledger = read_session_ledger(harness, ledger_path, sessions_root=sessions_root)
            if harness == "claude":
                expected_session = Path(ledger_path).stem

    digest = "unavailable"
    observed = valid = now
    models = ()
    health, reason = "unknown", "ledger_unavailable"
    if ledger is not None and ledger.reason == "reader_unavailable":
        supported = False
    if not supported:
        health, reason = "unsupported", "reader_unavailable"
    elif ledger is not None:
        if ledger.reason in ("ledger carries no usage observations", "invalid fork identity",
                             "ledger_unattributed", "ambiguous_session"):
            reason = "ledger_unattributed"
        if isinstance(ledger.ledger_digest, str) and re.fullmatch(r"[0-9a-f]{64}", ledger.ledger_digest):
            digest = ledger.ledger_digest
            if ledger.available:
                reason = "ledger_unattributed"
            if (ledger.available and type(ledger.response_count) is int and ledger.response_count > 0
                    and ledger.attested_model and ledger.attested_response_at
                    and _attested_model_allowed(harness, ledger.attested_model)
                    and (harness == "codex" or (
                        ledger.session_id == expected_session and ledger.forked_from_id is None
                        and ledger.provider == provider_name and ledger.model == ledger.attested_model))):
                response = _parse_time(ledger.attested_response_at)
                if response > now:
                    reason = "ledger_future"
                else:
                    health, reason = "healthy", "ledger_attested"
                    observed, valid = response, response + timedelta(seconds=ttl_seconds)
                    models = (ledger.attested_model,)
    return CapabilitySnapshot(
        "provider", provider_name, None, provider_name, models,
        {**_LEDGER_DISCOVERY, "session_ledger": "supported" if supported else "unsupported"},
        {**_LEDGER_CAPABILITIES, "inference_request": "supported" if models else "unknown"},
        health, reason, f"harness_ledger/{harness}/{digest}", _iso(observed), _iso(valid))


def _attested_model_allowed(harness: str, model: str) -> bool:
    if harness == "agy":
        from .agy_usage import is_agy_model
        return is_agy_model(model)
    if harness == "claude":
        from .harness_usage import _claude_model
        return _claude_model(model)
    if harness == "opencode":
        return model == "deepseek-flash"
    return harness == "codex"


def matches_cloud_attestation(snapshot: CapabilitySnapshot, *,
                              harness: str, provider: str, model: str) -> bool:
    """Validate evidence shape. Callers separately check health at decision time."""
    if not has_attestation_reader(harness, provider):
        return False
    ttl = (_parse_time(snapshot.valid_until) - _parse_time(snapshot.observed_at)).total_seconds()
    return (snapshot.entity_type == "provider" and snapshot.name == snapshot.provider == provider
            and snapshot.version is None and snapshot.models == (model,)
            and snapshot.health == "healthy" and snapshot.reason_code == "ledger_attested"
            and snapshot.discovery == _LEDGER_DISCOVERY
            and snapshot.capabilities == _LEDGER_CAPABILITIES
            and ttl.is_integer() and 1 <= ttl <= DEFAULT_TTL_SECONDS
            and _attested_model_allowed(harness, model)
            and re.fullmatch(r"harness_ledger/" + re.escape(harness) + r"/[0-9a-f]{64}",
                             snapshot.source) is not None)


def record_capability_probe(conn: storage.TeamCraftConnection, project_id: str,
                            snapshot: CapabilitySnapshot) -> events.Event:
    if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise NotFoundError(f"project not found: {project_id}")
    payload = {"schema_version": 1, "snapshot": snapshot.payload(),
               "snapshot_digest": snapshot.snapshot_digest}
    _reject_secrets(payload)
    # Snapshot digests are project-independent, so scope the deterministic
    # event ID by project: the SAME snapshot recorded in two projects must
    # produce two distinct events instead of conflicting on one global ID.
    scoped = hashlib.sha256(
        f"{project_id}\0{snapshot.snapshot_digest}".encode("utf-8")
    ).hexdigest()
    event_id = "evt-cap-" + scoped[:40]
    event, _ = events.append_event_idempotent(conn, CAPABILITY_PROBE_EVENT,
        project_id=project_id, payload_json=_canonical(payload), event_id=event_id)
    return event


def latest_capability_probes(conn: storage.TeamCraftConnection, project_id: str) -> tuple[CapabilitySnapshot, ...]:
    rows = conn.execute(
        "SELECT payload_json FROM events WHERE project_id = ? AND kind = ? ORDER BY seq DESC",
        (project_id, CAPABILITY_PROBE_EVENT)).fetchall()
    latest: dict[tuple[str, str], CapabilitySnapshot] = {}
    for row in rows:
        try:
            payload = json.loads(str(row[0]))
            snapshot = CapabilitySnapshot.from_payload(payload["snapshot"])
            if (payload["snapshot_digest"] != snapshot.snapshot_digest
                    or payload["snapshot"] != snapshot.payload()):
                raise ConflictError("stored capability probe digest mismatch")
        except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as exc:
            raise ConflictError("stored capability probe is malformed") from exc
        latest.setdefault((snapshot.entity_type, snapshot.name), snapshot)
    return tuple(latest[key] for key in sorted(latest))


def bind_attempt_capabilities(conn: storage.TeamCraftConnection, attempt_id: str, *,
                              harness: CapabilitySnapshot, provider: CapabilitySnapshot,
                              model: str, clock: Clock | None = None,
                              locality: str | None = None) -> events.Event:
    model = str(_safe_name(model, "model"))
    if harness.entity_type != "harness" or provider.entity_type != "provider":
        raise ValidationError("Attempt selection requires one harness and one provider snapshot")
    row = conn.execute("SELECT a.task_id, t.project_id FROM attempts a JOIN tasks t ON t.id=a.task_id WHERE a.id=?",
                       (attempt_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"attempt not found: {attempt_id}")
    if locality not in (None, "cloud", "local"):
        raise ValidationError("invalid selection locality")
    cloud = (locality == "cloud" or is_reserved_pair(harness.name, provider.name)
             or provider.source.startswith("harness_ledger/"))
    if cloud and (locality == "local" or not matches_cloud_attestation(
            provider, harness=harness.name, provider=provider.name, model=model)):
        raise ValidationError("selection requires matching cloud evidence")
    now = _now(clock)
    registered = {item.snapshot_digest for item in latest_capability_probes(conn, str(row[1]))}
    for label, snapshot in (("harness", harness), ("provider", provider)):
        if snapshot.snapshot_digest not in registered:
            raise ValidationError(
                f"selected {label} capability snapshot is not durably registered"
            )
        health = snapshot.effective_health(now=now)
        if not health["healthy"]:
            raise ValidationError(
                f"selected {label} capability snapshot is not currently healthy"
            )
    if model not in provider.models:
        raise ValidationError("selected model is absent from the provider capability snapshot")
    selection = {"harness": harness.name, "provider": provider.name, "model": model}
    payload = {"schema_version": 1, "attempt_id": attempt_id, "selection": selection,
               "harness_snapshot": harness.payload(), "provider_snapshot": provider.payload(),
               "harness_digest": harness.snapshot_digest, "provider_digest": provider.snapshot_digest}
    _reject_secrets(payload)
    try:
        event, _ = events.append_event_idempotent(conn, ATTEMPT_CAPABILITY_EVENT,
            project_id=str(row[1]), task_id=str(row[0]), attempt_id=attempt_id,
            payload_json=_canonical(payload), event_id="evt-atcap-" + hashlib.sha256(attempt_id.encode()).hexdigest()[:40])
    except StorageError as exc:
        raise ConflictError("Attempt capability selection is immutable") from exc
    return event


def get_attempt_capabilities(conn: storage.TeamCraftConnection, attempt_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT payload_json, occurred_at FROM events WHERE attempt_id=? AND kind=? ORDER BY seq DESC LIMIT 1",
                       (attempt_id, ATTEMPT_CAPABILITY_EVENT)).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(str(row[0]))
        harness = CapabilitySnapshot.from_payload(payload["harness_snapshot"])
        provider = CapabilitySnapshot.from_payload(payload["provider_snapshot"])
    except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as exc:
        raise ConflictError("stored Attempt capability snapshot is malformed") from exc
    if payload.get("harness_digest") != harness.snapshot_digest or payload.get("provider_digest") != provider.snapshot_digest:
        raise ConflictError("stored Attempt capability snapshot digest mismatch")
    return {
        **payload,
        "harness_effective_health": harness.effective_health(),
        "provider_effective_health": provider.effective_health(),
        "occurred_at": str(row[1]),
    }


__all__ = ["ATTEMPT_CAPABILITY_EVENT", "CAPABILITY_PROBE_EVENT", "CapabilitySnapshot",
           "CLAUDE_COMPATIBLE_VERSIONS", "CLAUDE_CONTRACT_REQUIRES_SKILL",
           "AGY_COMPATIBLE_VERSIONS", "AGY_CONTRACT_REQUIRES_SKILL",
           "INFERENCE_PROBE_MAX_TOKENS", "INFERENCE_PROBE_TIMEOUT_SECONDS",
           "bind_attempt_capabilities", "get_attempt_capabilities", "latest_capability_probes",
           "probe_attested_provider", "matches_cloud_attestation",
           "probe_harness", "probe_omlx", "probe_omlx_inference", "record_capability_probe"]
