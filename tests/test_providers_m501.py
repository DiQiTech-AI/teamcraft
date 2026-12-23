"""M5-01 capability registry, health, and Attempt snapshot acceptance.

Claude offline discovery probe tests (at the bottom): ``probe_harness("claude")``
uses the same controlled bounded ``--version`` runner as ``agy`` (no test runs a
real ``claude`` binary: every test injects a runner or mocks the default
runner), validates the managed ``.claude/skills/teamcraft-ceo`` Skill and
protocol tree, enforces the exact pinned ``CLAUDE_COMPATIBLE_VERSIONS``
allowlist (``2.1.348 (Claude Code)`` and ``2.1.353 (Claude Code)``) so unlisted
versions or missing/drifted/symlinked skills stay ``unsupported``, and leaves
``event_stream``/``prompt_ack`` as ``unknown``.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import domain, providers, storage
from teamcraft.errors import ConflictError, ValidationError
from teamcraft.query import QueryService

CANONICAL_CLAUDE_SKILL = (
    Path(__file__).resolve().parents[1] / ".agents/skills/teamcraft-ceo"
)


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class ProviderCapabilitiesM501Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-m501-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc))
        self.project = domain.create_project(
            self.conn, "m501", str(self.root / "repo"), clock=self.clock
        )
        self.task = domain.create_task(self.conn, self.project.id, "probe", clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, self.task.id, "dependencies_satisfied",
            expected_version=self.task.version, clock=self.clock,
        )
        self.attempt = domain.create_attempt(
            self.conn, self.task.id, expected_version=self.task.version, clock=self.clock
        )

    def test_harness_probe_records_version_discovery_and_claude_pending(self) -> None:
        repo = self.root / "checkout"
        (repo / ".agents/skills/teamcraft-ceo").mkdir(parents=True)
        (repo / ".agents/skills/teamcraft-ceo/SKILL.md").write_text("ok", encoding="utf-8")
        (repo / "AGENTS.md").write_text("rules", encoding="utf-8")

        snapshot = providers.probe_harness(
            "codex", repo, runner=lambda argv, cwd, timeout: (
                0, "WARNING: could not create PATH aliases\ncodex-cli 0.166.0\n"
            ),
            clock=self.clock,
        )
        self.assertEqual(snapshot.version, "codex-cli 0.166.0")
        self.assertEqual(snapshot.health, "healthy")
        self.assertEqual(snapshot.discovery["skill_rules"], "supported")
        self.assertEqual(snapshot.capabilities["prompt_ack"], "unknown")

        claude = providers.probe_harness(
            "claude", repo,
            runner=lambda argv, cwd, timeout: (0, "2.1.348 (Claude Code)\n"),
            clock=self.clock,
        )
        self.assertEqual(claude.health, "unsupported")
        self.assertEqual(claude.reason_code, "adapter_pending_version_seen")
        self.assertEqual(claude.source, "local_process")

    def test_default_harness_runner_uses_isolated_minimal_environment(self) -> None:
        observed: dict[str, object] = {}

        def run(argv, **kwargs):
            env = kwargs["env"]
            observed["argv"] = argv
            observed["env"] = dict(env)
            self.assertEqual(
                set(env),
                {"PATH", "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                 "XDG_CACHE_HOME"},
            )
            home = Path(env["HOME"])
            self.assertTrue(home.is_dir())
            for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
                location = Path(env[name])
                self.assertTrue(location.is_dir())
                self.assertEqual(location.parent, home)
            return mock.Mock(
                returncode=0,
                stdout="opencode v2.2.6\n" + "x" * 5000,
            )

        with mock.patch.object(providers.subprocess, "run", side_effect=run):
            code, output = providers._default_process_runner(
                ("opencode", "--version"), str(self.root), 5.0
            )

        self.assertEqual(code, 0)
        self.assertEqual(observed["argv"], ["opencode", "--version"])
        self.assertEqual(len(output), providers.MAX_HARNESS_VERSION_OUTPUT_BYTES)
        self.assertFalse(Path(observed["env"]["HOME"]).exists())

    def test_default_harness_runner_classifies_process_errors(self) -> None:
        cases = (
            (FileNotFoundError(), 127),
            (providers.subprocess.TimeoutExpired(["codex", "--version"], 5), 124),
            (PermissionError("denied"), 126),
            (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"), 126),
        )
        for error, expected in cases:
            with self.subTest(expected=expected), mock.patch.object(
                providers.subprocess, "run", side_effect=error
            ):
                self.assertEqual(
                    providers._default_process_runner(
                        ("codex", "--version"), str(self.root), 5.0
                    ),
                    (expected, ""),
                )

    def test_version_parser_skips_diagnostics_and_unsafe_lines(self) -> None:
        self.assertEqual(
            providers._bounded_version(
                "Warning: setup failed\nPlatformError: denied\nopencode v2.2.6\n"
            ),
            "opencode v2.2.6",
        )
        self.assertIsNone(providers._bounded_version("warning 2\nno-version\n"))

    def test_omlx_probe_detects_models_disconnect_and_refuses_non_loopback(self) -> None:
        body = json.dumps({"version": "0.9.1", "data": [{"id": "model-a"}]}).encode()
        healthy = providers.probe_omlx(
            getter=lambda url, timeout: (200, body), clock=self.clock
        )
        self.assertEqual(healthy.models, ("model-a",))
        self.assertTrue(healthy.effective_health(now=self.clock.now())["healthy"])

        disconnected = providers.probe_omlx(
            getter=lambda url, timeout: (0, b""), clock=self.clock
        )
        self.assertEqual(disconnected.health, "unhealthy")
        self.assertEqual(disconnected.reason_code, "service_disconnected")
        self.assertFalse(disconnected.effective_health(now=self.clock.now())["healthy"])

        with self.assertRaisesRegex(ValidationError, "loopback"):
            providers.probe_omlx("https://example.com/v1", getter=lambda u, t: (200, body))
        with self.assertRaisesRegex(ValidationError, "loopback"):
            providers.probe_omlx("http://localhost:8000/v1", getter=lambda u, t: (200, body))
        with self.assertRaisesRegex(ValidationError, "loopback"):
            providers.probe_omlx("http://user:secret@127.0.0.1:8000/v1")

    def test_default_omlx_transport_disables_ambient_proxy_handlers(self) -> None:
        response = mock.MagicMock()
        response.status = 200
        response.read.return_value = b'{"data":[]}'
        response.__enter__.return_value = response
        opener = mock.MagicMock()
        opener.open.return_value = response
        with mock.patch.object(
            providers.urllib.request, "build_opener", return_value=opener
        ) as build_opener:
            status, body = providers._default_http_get(
                "http://127.0.0.1:8000/v1/models", 1.0
            )
        self.assertEqual((status, body), (200, b'{"data":[]}'))
        handler = build_opener.call_args.args[0]
        self.assertIsInstance(handler, providers.urllib.request.ProxyHandler)
        self.assertEqual(handler.proxies, {})

    def test_unknown_and_stale_are_never_healthy(self) -> None:
        unknown = providers.CapabilitySnapshot(
            "harness", "codex", None, None, (), {}, {"prompt_ack": "unknown"},
            "unknown", "not_probed", "test", self.clock.now().isoformat(),
            (self.clock.now() + timedelta(seconds=1)).isoformat(),
        )
        self.assertFalse(unknown.effective_health(now=self.clock.now())["healthy"])
        stale = unknown.effective_health(now=self.clock.now() + timedelta(seconds=2))
        self.assertEqual(stale, {"status": "stale", "healthy": False,
                                 "reason_code": "probe_stale"})

    def test_registry_and_attempt_snapshot_are_durable_idempotent_and_queryable(self) -> None:
        harness = providers.CapabilitySnapshot(
            "harness", "opencode", "2.0.29", None, (),
            {"skill_rules": "supported"}, {"prompt_ack": "unknown"},
            "healthy", "ok", "local_process", self.clock.now().isoformat(),
            (self.clock.now() + timedelta(minutes=5)).isoformat(),
        )
        provider = providers.probe_omlx(
            getter=lambda url, timeout: (
                200, b'{"data":[{"id":"model-a"},{"id":"other-model"}]}'
            ),
            clock=self.clock,
        )
        unregistered = providers.CapabilitySnapshot(
            "harness", "opencode", "2.0.30", None, (),
            {"skill_rules": "supported"}, {"prompt_ack": "unknown"},
            "healthy", "ok", "local_process", self.clock.now().isoformat(),
            (self.clock.now() + timedelta(minutes=5)).isoformat(),
        )
        with self.assertRaisesRegex(ValidationError, "not durably registered"):
            providers.bind_attempt_capabilities(
                self.conn, self.attempt.id, harness=unregistered,
                provider=provider, model="model-a", clock=self.clock,
            )
        first = providers.record_capability_probe(self.conn, self.project.id, harness)
        replay = providers.record_capability_probe(self.conn, self.project.id, harness)
        self.assertEqual(first.event_id, replay.event_id)
        providers.record_capability_probe(self.conn, self.project.id, provider)
        bound = providers.bind_attempt_capabilities(
            self.conn, self.attempt.id, harness=harness, provider=provider,
            model="model-a", clock=self.clock,
        )
        self.assertEqual(
            bound.event_id,
            providers.bind_attempt_capabilities(
                self.conn, self.attempt.id, harness=harness, provider=provider,
                model="model-a", clock=self.clock,
            ).event_id,
        )
        with self.assertRaises(ConflictError):
            providers.bind_attempt_capabilities(
                self.conn, self.attempt.id, harness=harness, provider=provider,
                model="other-model", clock=self.clock,
            )

        unhealthy = providers.probe_omlx(
            getter=lambda url, timeout: (0, b""), clock=self.clock
        )
        providers.record_capability_probe(self.conn, self.project.id, unhealthy)
        with self.assertRaisesRegex(ValidationError, "not currently healthy"):
            providers.bind_attempt_capabilities(
                self.conn, self.attempt.id, harness=harness,
                provider=unhealthy, model="model-a", clock=self.clock,
            )
        unsupported = providers.probe_harness(
            "claude", self.root,
            runner=lambda argv, cwd, timeout: (0, "2.1.348 (Claude Code)\n"),
            clock=self.clock,
        )
        providers.record_capability_probe(self.conn, self.project.id, unsupported)
        with self.assertRaisesRegex(ValidationError, "not currently healthy"):
            providers.bind_attempt_capabilities(
                self.conn, self.attempt.id, harness=unsupported,
                provider=provider, model="model-a", clock=self.clock,
            )

        service = QueryService(self.db)
        registry = service.get_project_capabilities(self.project.id)
        self.assertEqual(
            {item["name"] for item in registry["items"]},
            {"opencode", "omlx", "claude"},
        )
        attempt = service.get_attempt(self.attempt.id)
        self.assertEqual(
            attempt["capability_snapshot"]["selection"],
            {"harness": "opencode", "provider": "omlx", "model": "model-a"},
        )
        self.assertIn("healthy", attempt["capability_snapshot"]["harness_effective_health"])
        self.assertIn("healthy", attempt["capability_snapshot"]["provider_effective_health"])
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
            from teamcraft.api.query import build_query_router
        except ImportError:
            self.skipTest("web test dependencies unavailable")
        app = FastAPI()
        app.include_router(build_query_router(service))
        api_payload = TestClient(app).get(
            f"/api/v1/projects/{self.project.id}/capabilities"
        ).json()
        self.assertEqual(
            {item["name"] for item in api_payload["items"]},
            {"opencode", "omlx", "claude"},
        )

    def test_secret_shaped_metadata_is_rejected_and_not_persisted(self) -> None:
        before = int(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind IN (?, ?)",
            (providers.CAPABILITY_PROBE_EVENT, providers.ATTEMPT_CAPABILITY_EVENT),
        ).fetchone()[0])
        with self.assertRaisesRegex(ValidationError, "credential-shaped"):
            providers.CapabilitySnapshot(
                "harness", "codex", "1.0", None, (), {"api_key": "supported"},
                {}, "healthy", "ok", "test", self.clock.now().isoformat(),
                (self.clock.now() + timedelta(minutes=5)).isoformat(),
            )
        with self.assertRaisesRegex(ValidationError, "credential-shaped"):
            providers.CapabilitySnapshot(
                "harness", "codex", "1.0", None, (), {}, {},
                "healthy", "ok", "Bearer secret-material",
                self.clock.now().isoformat(),
                (self.clock.now() + timedelta(minutes=5)).isoformat(),
            )
        after = int(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind IN (?, ?)",
            (providers.CAPABILITY_PROBE_EVENT, providers.ATTEMPT_CAPABILITY_EVENT),
        ).fetchone()[0])
        self.assertEqual(after, before, "rejected credential metadata must write no event")

    def test_credential_shaped_values_are_rejected_across_untrusted_fields(self) -> None:
        observed = self.clock.now().isoformat()
        valid_until = (self.clock.now() + timedelta(minutes=5)).isoformat()

        def snapshot(**overrides):
            values = {
                "entity_type": "harness", "name": "codex", "version": None,
                "provider": None, "models": (), "discovery": {},
                "capabilities": {}, "health": "healthy", "reason_code": "ok",
                "source": "local_process", "observed_at": observed,
                "valid_until": valid_until,
            }
            values.update(overrides)
            return providers.CapabilitySnapshot(**values)

        credential_values = (
            "password:hunter2",
            "passwd=hunter2",
            "token:abc123",
            "api_key=abc123",
            "apikey:abc123",
            "secret:abc123",
            "Authorization: Basic dXNlcjpwYXNz",
            "ssh:identity-material",
            "ssh_key=identity-material",
            "iam:role-material",
            "iam_role=role-material",
            "credential:material",
            "credential_file=/tmp/credential",
        )
        for value in credential_values:
            for field, overrides in (
                    ("version", {"version": value}),
                    ("source", {"source": value}),
                    ("model", {"models": (value,)})):
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(ValidationError, "credential-shaped"):
                        snapshot(**overrides)
        for source in ("http://user:pass@127.0.0.1:8000/v1/models",
                       "https://alice:secret@example.com/v1",
                       "//alice:secret@example.com/v1"):
            with self.subTest(field="source", value=source):
                with self.assertRaisesRegex(ValidationError, "credential-shaped"):
                    snapshot(source=source)
        for key in ("passwd", "apikey", "iam", "credential", "x-api-key"):
            with self.subTest(field=key):
                with self.assertRaisesRegex(ValidationError, "credential-shaped"):
                    snapshot(discovery={key: "supported"})
        # The boundary-anchored key rule must not reject ordinary words.
        snapshot(discovery={"monkey": "supported"})

    def test_omlx_invalid_response_shapes_are_not_healthy(self) -> None:
        for body in (b"[]", b"null", b'"hello"', b"42", b"{}", b'{"data":{}}'):
            with self.subTest(body=body):
                snapshot = providers.probe_omlx(
                    getter=lambda url, timeout, payload=body: (200, payload),
                    clock=self.clock,
                )
                self.assertEqual(snapshot.health, "unhealthy")
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertEqual(snapshot.models, ())
                self.assertIsNone(snapshot.version)
                self.assertEqual(
                    snapshot.capabilities["inference_request"], "unknown")

    def test_omlx_credential_shaped_catalog_and_version_fail_closed(self) -> None:
        cases = (
            {"version": "password:hunter2", "data": [{"id": "model-a"}]},
            {"version": "Authorization: Basic dXNlcjpwYXNz",
             "data": [{"id": "model-a"}]},
            {"data": [{"id": "token:abcdef1234"}]},
        )
        for document in cases:
            body = json.dumps(document).encode()
            with self.subTest(document=document):
                snapshot = providers.probe_omlx(
                    getter=lambda url, timeout, payload=body: (200, payload),
                    clock=self.clock,
                )
                self.assertEqual(snapshot.health, "unhealthy")
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertEqual(snapshot.models, ())
                self.assertIsNone(snapshot.version)

    def test_omlx_catalog_read_is_not_inference_support(self) -> None:
        body = json.dumps(
            {"version": "0.9.1", "data": [{"id": "model-a"}]}
        ).encode()
        snapshot = providers.probe_omlx(
            getter=lambda url, timeout: (200, body), clock=self.clock
        )
        self.assertEqual(snapshot.health, "healthy")
        self.assertEqual(snapshot.discovery["model_catalog"], "supported")
        self.assertEqual(snapshot.capabilities["inference_request"], "unknown")

        empty = providers.probe_omlx(
            getter=lambda url, timeout: (200, b'{"data":[]}'),
            clock=self.clock,
        )
        self.assertEqual(empty.health, "healthy")
        self.assertEqual(empty.models, ())
        self.assertEqual(empty.capabilities["inference_request"], "unknown")

    def test_default_omlx_transport_refuses_redirects(self) -> None:
        request = providers.urllib.request.Request(
            "http://127.0.0.1:8000/v1/models"
        )
        handler = providers._RefuseRedirectHandler()
        with self.assertRaises(providers.urllib.error.HTTPError) as caught:
            handler.redirect_request(
                request, None, 302, "Found", {},
                "http://example.com/collected",
            )
        self.assertEqual(caught.exception.code, 302)

        opener = mock.MagicMock()
        opener.open.side_effect = providers.urllib.error.HTTPError(
            request.full_url, 302, "Found", {}, None
        )
        with mock.patch.object(
                providers.urllib.request, "build_opener",
                return_value=opener) as build_opener:
            status, body = providers._default_http_get(request.full_url, 1.0)
        self.assertEqual((status, body), (302, b""))
        handlers = build_opener.call_args.args
        self.assertIsInstance(
            handlers[0], providers.urllib.request.ProxyHandler)
        self.assertEqual(handlers[0].proxies, {})
        self.assertTrue(any(
            isinstance(item, providers._RefuseRedirectHandler)
            for item in handlers
        ))

    def test_same_snapshot_in_two_projects_gets_distinct_event_ids(self) -> None:
        other = domain.create_project(
            self.conn, "m501-other", str(self.root / "other-repo"),
            clock=self.clock,
        )
        snapshot = providers.CapabilitySnapshot(
            "provider", "omlx", "0.9.1", "openai_compatible", ("model-a",),
            {"model_catalog": "supported"},
            {"inference_request": "unknown", "event_stream": "unsupported",
             "prompt_ack": "unsupported"},
            "healthy", "ok", "http://127.0.0.1:8000/v1/models",
            self.clock.now().isoformat(),
            (self.clock.now() + timedelta(minutes=5)).isoformat(),
        )
        first = providers.record_capability_probe(
            self.conn, self.project.id, snapshot)
        replay = providers.record_capability_probe(
            self.conn, self.project.id, snapshot)
        second = providers.record_capability_probe(
            self.conn, other.id, snapshot)
        self.assertEqual(first.event_id, replay.event_id)
        self.assertNotEqual(first.event_id, second.event_id)
        self.assertEqual(first.project_id, self.project.id)
        self.assertEqual(second.project_id, other.id)
        self.assertEqual(
            providers.latest_capability_probes(
                self.conn, self.project.id)[0].name,
            "omlx",
        )
        self.assertEqual(
            providers.latest_capability_probes(
                self.conn, other.id)[0].name,
            "omlx",
        )

    def test_harness_exit_zero_without_recognizable_version_is_unhealthy(self) -> None:
        missing_version = providers.probe_harness(
            "opencode", self.root,
            runner=lambda argv, cwd, timeout: (0, "opencode\n"),
            clock=self.clock,
        )
        self.assertIsNone(missing_version.version)
        self.assertEqual(missing_version.health, "unhealthy")
        self.assertEqual(missing_version.reason_code, "version_unparsable")

        parsed = providers.probe_harness(
            "opencode", self.root,
            runner=lambda argv, cwd, timeout: (0, "opencode v2.2.6\n"),
            clock=self.clock,
        )
        self.assertEqual(parsed.version, "opencode v2.2.6")
        self.assertEqual(parsed.health, "healthy")
        self.assertEqual(parsed.reason_code, "ok")

        failed = providers.probe_harness(
            "opencode", self.root,
            runner=lambda argv, cwd, timeout: (1, "opencode v2.2.6\n"),
            clock=self.clock,
        )
        self.assertIsNone(failed.version)
        self.assertEqual(failed.health, "unhealthy")
        self.assertEqual(failed.reason_code, "version_probe_failed")


class ClaudeProbeM606P1Tests(unittest.TestCase):
    """Offline bounded Claude version/discovery reporting (H2/D5-B).

    No test in this class runs a real ``claude`` binary: every probe uses an
    injected runner or mocks ``_default_process_runner``.  Health is only
    ``healthy`` when the observed version matches the exact pinned
    :data:`providers.CLAUDE_COMPATIBLE_VERSIONS` set AND managed
    ``.claude/skills/teamcraft-ceo`` validation passes; ``event_stream`` and
    ``prompt_ack`` always stay ``unknown``.
    """

    PINNED = "2.1.348 (Claude Code)"
    PINNED_353 = "2.1.353 (Claude Code)"
    EXPECTED_COMPATIBLE = frozenset({
        "2.1.348 (Claude Code)",
        "2.1.353 (Claude Code)",
    })
    UNAPPROVED_VERSIONS = (
        "2.1.354 (Claude Code)",
        "2.1.348",
        "2.1.353",
        "2.1.35",
        "2.1.*",
        "2.1.353 (Claude Code) extra",
        "3.0.0 (Claude Code)",
    )

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-m606p1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.clock = FixedClock(datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc))

    def _with_skill(self) -> Path:
        target = self.repo / ".claude/skills/teamcraft-ceo"
        shutil.copytree(CANONICAL_CLAUDE_SKILL, target)
        return target

    def _recording_runner(self, code: int, output: str):
        calls: list[tuple[tuple[str, ...], str, float]] = []

        def run(argv, cwd, timeout):
            calls.append((tuple(argv), cwd, timeout))
            return code, output

        return run, calls

    # -- default runner observation (mocked, never spawns real claude) ------

    def test_default_runner_path_observes_version_and_enforces_pinned_contract(self) -> None:
        self._with_skill()
        for version in (self.PINNED, self.PINNED_353):
            with self.subTest(approved=version):
                calls: list[tuple[tuple[str, ...], str, float]] = []

                def fake_default(argv, cwd, timeout, v=version):
                    calls.append((tuple(argv), cwd, timeout))
                    return 0, f"{v}\n"

                with (
                    mock.patch.object(providers.shutil, "which", return_value="/mock/bin/claude"),
                    mock.patch.object(providers, "_default_process_runner", side_effect=fake_default),
                ):
                    snapshot = providers.probe_harness("claude", self.repo, clock=self.clock)
                self.assertEqual(
                    calls, [(("/mock/bin/claude", "--version"), str(self.repo.resolve()), 5.0)]
                )
                self.assertEqual(snapshot.health, "healthy")
                self.assertEqual(snapshot.reason_code, "ok")
                self.assertEqual(snapshot.source, "local_process")
                self.assertEqual(snapshot.version, version)
                self.assertEqual(
                    snapshot.discovery,
                    {"skill_rules": "supported", "project_rules": "unsupported"},
                )
                self.assertEqual(
                    snapshot.capabilities,
                    {"event_stream": "unknown", "prompt_ack": "unknown"},
                )
                self.assertTrue(
                    snapshot.effective_health(now=self.clock.now())["healthy"]
                )

        # Unapproved version via mocked default runner stays unsupported.
        with (
            mock.patch.object(providers.shutil, "which", return_value="/mock/bin/claude"),
            mock.patch.object(
                providers, "_default_process_runner",
                return_value=(0, "2.1.354 (Claude Code)\n"),
            ),
        ):
            unlisted = providers.probe_harness("claude", self.repo, clock=self.clock)
        self.assertEqual(unlisted.health, "unsupported")
        self.assertEqual(unlisted.reason_code, "adapter_pending_version_seen")
        self.assertFalse(unlisted.effective_health(now=self.clock.now())["healthy"])

    def test_contract_registry_is_pinned_exact_versions(self) -> None:
        self.assertEqual(providers.CLAUDE_COMPATIBLE_VERSIONS, self.EXPECTED_COMPATIBLE)
        self.assertTrue(providers.CLAUDE_CONTRACT_REQUIRES_SKILL)

    # -- injected-runner observation ----------------------------------------

    def test_version_seen_reports_facts_without_claiming_unmeasured_capabilities(self) -> None:
        self._with_skill()
        (self.repo / "CLAUDE.md").write_text("rules", encoding="utf-8")
        for version in (self.PINNED, self.PINNED_353):
            with self.subTest(version=version):
                run, calls = self._recording_runner(0, f"{version}\n")
                snapshot = providers.probe_harness("claude", self.repo, runner=run,
                                                  clock=self.clock)
                self.assertEqual(calls, [(("claude", "--version"),
                                         str(self.repo.resolve()), 5.0)])
                self.assertEqual(snapshot.version, version)
                self.assertEqual(snapshot.discovery,
                                 {"skill_rules": "supported",
                                  "project_rules": "supported"})
                self.assertEqual(snapshot.health, "healthy")
                self.assertEqual(snapshot.reason_code, "ok")
                # Even for pinned versions, ack/stream stay unmeasured.
                self.assertEqual(snapshot.capabilities,
                                 {"event_stream": "unknown", "prompt_ack": "unknown"})
                self.assertEqual(snapshot.source, "local_process")
                self.assertTrue(
                    snapshot.effective_health(now=self.clock.now())["healthy"])
                # clock/TTL honored on the new path
                self.assertEqual(snapshot.observed_at, self.clock.now().isoformat())
                self.assertGreater(snapshot.valid_until, snapshot.observed_at)

    def test_skill_absent_and_agents_only_never_fall_back(self) -> None:
        shutil.copytree(
            CANONICAL_CLAUDE_SKILL,
            self.repo / ".agents/skills/teamcraft-ceo",
        )
        for version in (self.PINNED, self.PINNED_353):
            with self.subTest(version=version):
                run, _ = self._recording_runner(0, f"{version}\n")
                snapshot = providers.probe_harness("claude", self.repo, runner=run,
                                                  clock=self.clock)
                self.assertEqual(snapshot.version, version)
                self.assertEqual(snapshot.discovery,
                                 {"skill_rules": "unsupported",
                                  "project_rules": "unsupported"})
                self.assertEqual(snapshot.health, "unsupported")
                self.assertEqual(snapshot.reason_code, "adapter_pending_version_seen")

    def test_failure_shapes_classified_and_stay_unsupported(self) -> None:
        cases = (
            (127, "", "executable_missing", None),
            (124, "", "version_probe_failed", None),
            (1, "boom\n", "version_probe_failed", None),
            (0, "no digits in this output\n", "version_unparsable", None),
        )
        for code, output, reason, version in cases:
            with self.subTest(code=code):
                run, _ = self._recording_runner(code, output)
                snapshot = providers.probe_harness("claude", self.repo,
                                                 runner=run, clock=self.clock)
                self.assertEqual(snapshot.health, "unsupported")
                self.assertEqual(snapshot.reason_code, reason)
                self.assertEqual(snapshot.version, version)
                self.assertEqual(snapshot.source, "local_process")
                self.assertEqual(snapshot.capabilities,
                                 {"event_stream": "unknown",
                                  "prompt_ack": "unknown"})

    def test_credential_shaped_probe_output_fails_closed(self) -> None:
        # digits keep the line version-shaped, so the credential text reaches
        # snapshot validation, where the secret rule refuses it fail-closed.
        run, _ = self._recording_runner(0, "Bearer tokensecret123 v2.1.0\n")
        with self.assertRaisesRegex(ValidationError, "credential-shaped"):
            providers.probe_harness("claude", self.repo, runner=run,
                                   clock=self.clock)

    # -- pinned exact-version contract path ---------------------------------

    def test_contract_path_flags_health_only_for_exact_version_and_valid_skill(self) -> None:
        self._with_skill()
        for approved in (self.PINNED, self.PINNED_353):
            with self.subTest(approved=approved):
                run, _ = self._recording_runner(0, f"{approved}\n")
                snapshot = providers.probe_harness("claude", self.repo, runner=run,
                                                  clock=self.clock)
                self.assertEqual(snapshot.health, "healthy")
                self.assertEqual(snapshot.reason_code, "ok")
                self.assertEqual(snapshot.source, "local_process")
                # Even contract-conformant observations leave ack/stream unmeasured.
                self.assertEqual(snapshot.capabilities,
                                 {"event_stream": "unknown", "prompt_ack": "unknown"})
        for rejected in self.UNAPPROVED_VERSIONS:
            with self.subTest(rejected=rejected):
                unlisted_run, _ = self._recording_runner(0, f"{rejected}\n")
                unlisted = providers.probe_harness("claude", self.repo, runner=unlisted_run,
                                                  clock=self.clock)
                self.assertEqual(unlisted.health, "unsupported")
                expected_reason = (
                    "version_unparsable"
                    if rejected == "2.1.*"
                    else "adapter_pending_version_seen"
                )
                self.assertEqual(unlisted.reason_code, expected_reason)
                self.assertEqual(unlisted.capabilities["event_stream"], "unknown")
                self.assertEqual(unlisted.capabilities["prompt_ack"], "unknown")
                self.assertFalse(unlisted.effective_health(now=self.clock.now())["healthy"])

    def test_contract_version_without_skill_or_with_drifted_or_symlinked_skill_stays_unsupported(self) -> None:
        for version in (self.PINNED, self.PINNED_353):
            run, _ = self._recording_runner(0, f"{version}\n")
            # 1. Missing skill
            missing = providers.probe_harness("claude", self.repo, runner=run,
                                             clock=self.clock)
            self.assertEqual(missing.health, "unsupported")
            self.assertEqual(missing.discovery["skill_rules"], "unsupported")

            # 2. Bare SKILL.md without protocol references/manifest
            bare_root = self.root / f"bare-{version[:7]}"
            if not bare_root.exists():
                (bare_root / ".claude/skills/teamcraft-ceo").mkdir(parents=True)
                (bare_root / ".claude/skills/teamcraft-ceo/SKILL.md").write_text(
                    "---\nname: teamcraft-ceo\n---\n", encoding="utf-8"
                )
            bare = providers.probe_harness("claude", bare_root, runner=run,
                                          clock=self.clock)
            self.assertEqual(bare.health, "unsupported")
            self.assertEqual(bare.discovery["skill_rules"], "unsupported")

            # 3. Drifted CEO_PROTOCOL.md hash
            drifted_root = self.root / f"drifted-{version[:7]}"
            if not drifted_root.exists():
                shutil.copytree(
                    CANONICAL_CLAUDE_SKILL,
                    drifted_root / ".claude/skills/teamcraft-ceo",
                )
                protocol_md = (
                    drifted_root / ".claude/skills/teamcraft-ceo/references/CEO_PROTOCOL.md"
                )
                protocol_md.write_bytes(protocol_md.read_bytes() + b"\n# drift\n")
            drifted = providers.probe_harness("claude", drifted_root, runner=run,
                                             clock=self.clock)
            self.assertEqual(drifted.health, "unsupported")
            self.assertEqual(drifted.discovery["skill_rules"], "unsupported")

            # 4. Symlinked components in .claude/skills/teamcraft-ceo chain
            for case in ("claude_dir", "skills_dir", "skill_dir", "skill_md",
                         "references", "protocol_md", "manifest_json"):
                with self.subTest(version=version, symlink_case=case):
                    sym_root = self.root / f"sym-{version[:7]}-{case}"
                    skill = sym_root / ".claude/skills/teamcraft-ceo"
                    shutil.copytree(CANONICAL_CLAUDE_SKILL, skill)
                    outside = self.root / f"outside-{version[:7]}-{case}"
                    outside.mkdir()
                    targets = {
                        "claude_dir": (sym_root / ".claude", True),
                        "skills_dir": (sym_root / ".claude/skills", True),
                        "skill_dir": (skill, True),
                        "skill_md": (skill / "SKILL.md", False),
                        "references": (skill / "references", True),
                        "protocol_md": (skill / "references/CEO_PROTOCOL.md", False),
                        "manifest_json": (skill / "references/protocol.manifest.json", False),
                    }
                    path, is_dir = targets[case]
                    moved = outside / path.name
                    path.rename(moved)
                    path.symlink_to(moved, target_is_directory=is_dir)
                    snap = providers.probe_harness("claude", sym_root, runner=run,
                                                  clock=self.clock)
                    self.assertEqual(snap.health, "unsupported")
                    self.assertEqual(snap.discovery["skill_rules"], "unsupported")

    def test_unhealthy_claude_can_never_bind_an_attempt(self) -> None:
        run, _ = self._recording_runner(0, f"{self.PINNED}\n")
        snapshot = providers.probe_harness("claude", self.repo, runner=run,
                                          clock=self.clock)
        self.assertFalse(
            snapshot.effective_health(now=self.clock.now())["healthy"])
        # Routing-layer consumers see no healthy claude candidate either.
        self.assertEqual(
            snapshot.effective_health(now=self.clock.now())["reason_code"],
            "adapter_pending_version_seen")

    def test_omlx_probe_supports_custom_provider_name_and_rejects_reserved(self) -> None:
        body = json.dumps({"version": "1.0", "data": [{"id": "qwen4-35b-a3b"}]}).encode()
        default_snap = providers.probe_omlx(
            "http://127.0.0.1:8080/v1",
            getter=lambda url, timeout: (200, body),
            clock=self.clock,
        )
        self.assertEqual(default_snap.name, "omlx")

        custom_snap = providers.probe_omlx(
            "http://127.0.0.1:8080/v1",
            provider_name="razer",
            getter=lambda url, timeout: (200, body),
            clock=self.clock,
        )
        self.assertEqual(custom_snap.entity_type, "provider")
        self.assertEqual(custom_snap.name, "razer")
        self.assertEqual(custom_snap.provider, "openai_compatible")
        self.assertEqual(custom_snap.models, ("qwen4-35b-a3b",))
        self.assertEqual(custom_snap.health, "healthy")

        inf_body = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()
        default_inf = providers.probe_omlx_inference(
            "http://127.0.0.1:8080/v1",
            model="qwen4-35b-a3b",
            poster=lambda url, payload, timeout: (200, inf_body),
            clock=self.clock,
        )
        self.assertEqual(default_inf.name, "omlx-inference")
        self.assertEqual(default_inf.provider, "omlx")

        custom_inf = providers.probe_omlx_inference(
            "http://127.0.0.1:8080/v1",
            model="qwen4-35b-a3b",
            provider_name="razer",
            poster=lambda url, payload, timeout: (200, inf_body),
            clock=self.clock,
        )
        self.assertEqual(custom_inf.name, "razer-inference")
        self.assertEqual(custom_inf.provider, "razer")
        self.assertEqual(custom_inf.health, "healthy")

        for bad in (
            "", "Razer", "../bad", "bad/name", "has space", "a" * 33,
            "openai", "anthropic", "deepseek", "openrouter", "google", "gemini",
            "claude", "codex", "opencode", "agy", "my_secret", "api_key",
        ):
            with self.subTest(provider_name=bad):
                with self.assertRaises(ValidationError):
                    providers.probe_omlx(
                        "http://127.0.0.1:8080/v1",
                        provider_name=bad,
                        getter=lambda url, timeout: (_ for _ in ()).throw(AssertionError("must not fetch")),
                        clock=self.clock,
                    )
                with self.assertRaises(ValidationError):
                    providers.probe_omlx_inference(
                        "http://127.0.0.1:8080/v1",
                        model="qwen4-35b-a3b",
                        provider_name=bad,
                        poster=lambda url, payload, timeout: (_ for _ in ()).throw(AssertionError("must not post")),
                        clock=self.clock,
                    )


if __name__ == "__main__":
    unittest.main()
