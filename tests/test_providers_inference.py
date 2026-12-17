"""Explicit oMLX inference probe acceptance (real chat completion evidence).

The catalog probe (:func:`providers.probe_omlx`) reads ``/v1/models`` and must
keep reporting ``inference_request="unknown"`` (D3).  This module covers the
separate, opt-in inference probe: only an actual HTTP 200 chat completion with
non-blank ``message.content`` may declare ``inference_request="supported"``.
"""

from __future__ import annotations

import contextlib
import http.server
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import fresh_start, providers, storage
from teamcraft.errors import ValidationError

SCRIPT = (Path(__file__).resolve().parents[1]
          / ".agents/skills/teamcraft/scripts/teamctl.py")


def _load_teamctl():
    spec = importlib.util.spec_from_file_location(
        "teamctl_inference_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEAMCTL = _load_teamctl()


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class _RedirectServer(http.server.BaseHTTPRequestHandler):
    """Loopback server that tries to redirect the probe off-host."""

    requests = 0

    def do_POST(self) -> None:
        type(self).requests += 1
        self.send_response(302)
        self.send_header("Location", "http://example.com/collected")
        self.end_headers()

    def log_message(self, *args) -> None:  # keep test output quiet
        pass


class InferenceProbeTests(unittest.TestCase):
    MODEL = "Qwen3.8-Flash-Next-oQ4e-mtp"

    def setUp(self) -> None:
        self.clock = FixedClock(
            datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc))

    def _probe(self, body, *, model=None):
        return providers.probe_omlx_inference(
            model=model or self.MODEL,
            poster=lambda url, payload, timeout: (200, body),
            clock=self.clock,
        )

    # -- success -----------------------------------------------------------

    def test_success_declares_supported_and_echoes_model(self) -> None:
        calls: list[tuple[str, bytes, float]] = []

        def poster(url, body, timeout):
            calls.append((url, body, timeout))
            return 200, json.dumps(
                {"choices": [{"message": {"content": "OK"}}]}
            ).encode("utf-8")

        snapshot = providers.probe_omlx_inference(
            model=self.MODEL, poster=poster, clock=self.clock)

        self.assertEqual(snapshot.entity_type, "provider")
        self.assertEqual(snapshot.name, "omlx-inference")
        self.assertEqual(snapshot.provider, "omlx")
        self.assertEqual(snapshot.models, (self.MODEL,))
        self.assertEqual(snapshot.discovery, {"model_catalog": "unknown"})
        self.assertEqual(snapshot.capabilities,
                         {"inference_request": "supported"})
        self.assertEqual(snapshot.health, "healthy")
        self.assertEqual(snapshot.reason_code, "ok")
        self.assertEqual(snapshot.source,
                         "http://127.0.0.1:8000/v1/chat/completions")
        self.assertEqual(snapshot.observed_at, self.clock.now().isoformat())
        self.assertEqual(
            snapshot.valid_until,
            (self.clock.now() + timedelta(
                seconds=providers.DEFAULT_TTL_SECONDS)).isoformat(),
        )

        self.assertEqual(len(calls), 1)
        url, body, timeout = calls[0]
        self.assertEqual(
            url, "http://127.0.0.1:8000/v1/chat/completions")
        self.assertEqual(timeout, 90.0)
        self.assertEqual(json.loads(body.decode("utf-8")), {
            "model": self.MODEL,
            "messages": [{"role": "user",
                          "content": "Reply with the single word OK."}],
            "temperature": 0,
            "max_tokens": 512,
        })

    def test_default_budget_and_timeout_fit_reasoning_cold_start(self) -> None:
        """A reasoning model must get budget for reasoning plus a short answer.

        The first real probe returned HTTP 200 with ``finish_reason=length``,
        ``content=null`` and reasoning-only output under ``max_tokens=16``; the
        default timeout of 30s also raced measured 24-32s cold starts.
        """

        self.assertEqual(providers.INFERENCE_PROBE_MAX_TOKENS, 512)
        self.assertEqual(providers.INFERENCE_PROBE_TIMEOUT_SECONDS, 90.0)

        captured: dict[str, object] = {}

        def poster(url, body, timeout):
            captured["document"] = json.loads(body.decode("utf-8"))
            captured["timeout"] = timeout
            return 200, b'{"choices":[{"message":{"content":"OK"}}]}'

        providers.probe_omlx_inference(
            model=self.MODEL, poster=poster, clock=self.clock)

        self.assertEqual(captured["timeout"],
                         providers.INFERENCE_PROBE_TIMEOUT_SECONDS)
        self.assertGreaterEqual(
            captured["document"]["max_tokens"],
            providers.INFERENCE_PROBE_MAX_TOKENS)
        self.assertEqual(captured["document"]["max_tokens"], 512)
        # The budget is the only lever widened here: prompt, temperature and
        # support semantics stay frozen.
        self.assertEqual(captured["document"]["messages"],
                         [{"role": "user",
                           "content": "Reply with the single word OK."}])
        self.assertEqual(captured["document"]["temperature"], 0)

    def test_custom_base_path_and_timeout_are_honored(self) -> None:
        seen: list[tuple[str, float]] = []

        def poster(url, body, timeout):
            seen.append((url, timeout))
            return 200, b'{"choices":[{"message":{"content":"OK"}}]}'

        providers.probe_omlx_inference(
            "http://127.0.0.1:9000/v1", model=self.MODEL,
            poster=poster, clock=self.clock, timeout=1.5)
        self.assertEqual(
            seen, [("http://127.0.0.1:9000/v1/chat/completions", 1.5)])

    # -- invalid/empty content --------------------------------------------

    def test_blank_content_with_reasoning_is_empty_content(self) -> None:
        cases = (
            {"choices": [{"message": {
                "content": "", "reasoning_content": "thinking..."}}]},
            {"choices": [{"message": {
                "reasoning_content": "thinking..."}}]},
            {"choices": [{"message": {
                "content": "   ", "reasoning_content": "thinking..."}}]},
        )
        for document in cases:
            with self.subTest(document=document):
                snapshot = self._probe(json.dumps(document).encode())
                self.assertEqual(snapshot.health, "unhealthy")
                self.assertEqual(snapshot.reason_code, "empty_content")
                self.assertNotEqual(
                    snapshot.capabilities["inference_request"], "supported")
                self.assertEqual(snapshot.models, (self.MODEL,))

    def test_blank_content_without_reasoning_is_invalid_response(self) -> None:
        for content in ("", "   "):
            with self.subTest(content=content):
                snapshot = self._probe(json.dumps(
                    {"choices": [{"message": {"content": content}}]}
                ).encode())
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertNotEqual(
                    snapshot.capabilities["inference_request"], "supported")

    def test_non_string_content_is_invalid_response_even_with_reasoning(self) -> None:
        for content in (42, {"text": "OK"}, ["OK"], True):
            with self.subTest(content=content):
                snapshot = self._probe(json.dumps(
                    {"choices": [{"message": {
                        "content": content, "reasoning_content": "thinking"}}]}
                ).encode())
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertNotEqual(
                    snapshot.capabilities["inference_request"], "supported")

    def test_catalog_shaped_and_malformed_bodies_are_invalid_response(self) -> None:
        bodies = (
            b'{"data":[]}',
            b"[]",
            b"null",
            b'"hello"',
            b"{}",
            b'{"choices":[]}',
            b'{"choices":[{}]}',
            b'{"choices":[{"message":{"content":42}}]}',
            b"not-json",
        )
        for body in bodies:
            with self.subTest(body=body):
                snapshot = self._probe(body)
                self.assertEqual(snapshot.health, "unhealthy")
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertNotEqual(
                    snapshot.capabilities["inference_request"], "supported")

    def test_oversized_response_is_invalid_response(self) -> None:
        body = json.dumps(
            {"choices": [{"message": {"content": "OK"}}]}
        ).encode() + b" " * 262144
        snapshot = self._probe(body)
        self.assertEqual(snapshot.reason_code, "invalid_response")
        self.assertNotEqual(
            snapshot.capabilities["inference_request"], "supported")

    # -- endpoint constraints ---------------------------------------------

    def test_non_loopback_endpoints_are_refused_before_request(self) -> None:
        poster = mock.Mock(return_value=(200, b'{"choices":[]}'))
        urls = (
            "http://example.com/v1",
            "http://localhost:8000/v1",
            "https://127.0.0.1:8000/v1",
            "http://user:secret@127.0.0.1:8000/v1",
            "http://127.0.0.1:8000/v1?api_key=abc",
            "http://127.0.0.1:8000/v1#fragment",
        )
        for url in urls:
            with self.subTest(url=url), self.assertRaisesRegex(
                    ValidationError, "loopback"):
                providers.probe_omlx_inference(
                    url, model=self.MODEL, poster=poster)
        poster.assert_not_called()

    # -- transport failures ------------------------------------------------

    def test_transport_failures_have_distinct_reasons(self) -> None:
        disconnected = self._probe_with(
            lambda url, body, timeout: (0, b""))
        self.assertEqual(disconnected.health, "unhealthy")
        self.assertEqual(disconnected.reason_code, "service_disconnected")

        def timed_out(url, body, timeout):
            raise TimeoutError("timed out")

        timeout = self._probe_with(timed_out)
        self.assertEqual(timeout.health, "unhealthy")
        self.assertEqual(timeout.reason_code, "timeout")

        http_error = self._probe_with(
            lambda url, body, timeout: (500, b"boom"))
        self.assertEqual(http_error.health, "unhealthy")
        self.assertEqual(http_error.reason_code, "http_error")

        for snapshot in (disconnected, timeout, http_error):
            self.assertNotEqual(
                snapshot.capabilities["inference_request"], "supported")

    def _probe_with(self, poster):
        return providers.probe_omlx_inference(
            model=self.MODEL, poster=poster, clock=self.clock)

    def test_real_loopback_302_is_refused_not_followed(self) -> None:
        _RedirectServer.requests = 0
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _RedirectServer)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        snapshot = providers.probe_omlx_inference(
            f"http://127.0.0.1:{port}/v1", model=self.MODEL,
            clock=self.clock)

        self.assertEqual(snapshot.health, "unhealthy")
        # 302 must surface as an HTTP error; following it would either reach
        # example.com (forbidden) or degrade to service_disconnected.
        self.assertEqual(snapshot.reason_code, "http_error")
        self.assertNotEqual(
            snapshot.capabilities["inference_request"], "supported")
        self.assertEqual(_RedirectServer.requests, 1)

    def test_default_post_has_no_authorization_or_ambient_proxy(self) -> None:
        recorded: dict[str, object] = {}
        response = mock.MagicMock()
        response.status = 200
        response.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
        response.__enter__.return_value = response

        class _Opener:
            def open(self, request, timeout):
                recorded["request"] = request
                recorded["timeout"] = timeout
                return response

        opener = _Opener()
        with mock.patch.object(
                providers.urllib.request, "build_opener",
                return_value=opener) as build_opener:
            status, body = providers._default_http_post(
                "http://127.0.0.1:8000/v1/chat/completions", b"{}", 2.0)

        self.assertEqual(status, 200)
        self.assertEqual(body, b'{"choices":[{"message":{"content":"OK"}}]}')
        handlers = build_opener.call_args.args
        self.assertIsInstance(handlers[0], providers.urllib.request.ProxyHandler)
        self.assertEqual(handlers[0].proxies, {})
        self.assertTrue(any(
            isinstance(item, providers._RefuseRedirectHandler)
            for item in handlers))
        request = recorded["request"]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.data, b"{}")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertIsNone(request.get_header("Proxy-authorization"))

    # -- credential shapes -------------------------------------------------

    def test_credential_shaped_model_is_refused_before_request(self) -> None:
        poster = mock.Mock(return_value=(200, b"{}"))
        for model in ("api_key=abc123", "Bearer tokensecret123",
                      "token:abcdef1234"):
            with self.subTest(model=model), self.assertRaisesRegex(
                    ValidationError, "credential-shaped"):
                providers.probe_omlx_inference(
                    model=model, poster=poster, clock=self.clock)
        poster.assert_not_called()

    def test_credential_shaped_content_fails_closed(self) -> None:
        for content in ("api_key=abc123", "Bearer tokensecret123",
                        "sk-abcdefgh12345678"):
            with self.subTest(content=content):
                snapshot = self._probe(json.dumps(
                    {"choices": [{"message": {"content": content}}]}
                ).encode())
                self.assertEqual(snapshot.health, "unhealthy")
                self.assertEqual(snapshot.reason_code, "invalid_response")
                self.assertNotEqual(
                    snapshot.capabilities["inference_request"], "supported")

    def test_snapshot_payload_has_no_credentials_or_environment_leak(self) -> None:
        snapshot = self._probe(
            b'{"choices":[{"message":{"content":"OK"}}]}')
        rendered = json.dumps(snapshot.payload(), sort_keys=True)
        for forbidden in ("api_key", "Authorization", "Bearer",
                          "HTTP_PROXY", "HTTPS_PROXY", "/Users/"):
            self.assertNotIn(forbidden, rendered)
        self.assertTrue(snapshot.source.startswith("http://127.0.0.1:"))

    # -- D3 regression -----------------------------------------------------

    def test_catalog_probe_still_reports_inference_unknown(self) -> None:
        body = json.dumps(
            {"version": "0.9.1", "data": [{"id": "model-a"}]}).encode()
        snapshot = providers.probe_omlx(
            getter=lambda url, timeout: (200, body), clock=self.clock)
        self.assertEqual(snapshot.health, "healthy")
        self.assertEqual(snapshot.discovery["model_catalog"], "supported")
        self.assertEqual(
            snapshot.capabilities["inference_request"], "unknown")


class ProvidersProbeCliInferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = str(Path(tempfile.mkdtemp(
            prefix="tc-inference-cli-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = Path(self.root) / ".teamcraft" / "teamcraft.db"
        self.clock = FixedClock(
            datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc))

    def _snapshot(self, entity_type, name, *, models=(), provider=None,
                  capabilities=None, health="healthy", reason="ok"):
        now = self.clock.now()
        return providers.CapabilitySnapshot(
            entity_type, name, None, provider, tuple(models), {},
            capabilities or {"inference_request": "unknown"}, health, reason,
            "test", now.isoformat(),
            (now + timedelta(seconds=300)).isoformat(),
        )

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = TEAMCTL.main([*argv, "--cwd", self.root])
        return code, out.getvalue(), err.getvalue()

    def _provider_events(self):
        conn = storage.connect(str(self.db_path))
        try:
            rows = conn.execute(
                "SELECT json_extract(payload_json, '$.snapshot.name'),"
                " json_extract(payload_json, '$.snapshot.provider')"
                " FROM events WHERE kind = ?"
                " AND json_extract(payload_json, '$.snapshot.entity_type')"
                " = 'provider'",
                (providers.CAPABILITY_PROBE_EVENT,),
            ).fetchall()
        finally:
            conn.close()
        return [(str(name), None if provider is None else str(provider))
                for name, provider in rows]

    def test_inference_switch_requires_a_model(self) -> None:
        poster = mock.Mock()
        with mock.patch.object(
                TEAMCTL._providers, "probe_omlx_inference", poster):
            code, _, err = self._run(
                ["providers-probe", "--inference"])
        self.assertEqual(code, 1)
        self.assertIn("must be used together", err)
        poster.assert_not_called()

    def test_inference_model_requires_the_switch(self) -> None:
        poster = mock.Mock()
        with mock.patch.object(
                TEAMCTL._providers, "probe_omlx_inference", poster):
            code, _, err = self._run(
                ["providers-probe", "--inference-model", "model-a"])
        self.assertEqual(code, 1)
        self.assertIn("must be used together", err)
        poster.assert_not_called()

    def test_model_must_be_in_catalog_before_request(self) -> None:
        omlx = self._snapshot(
            "provider", "omlx", models=("other-model",),
            provider="openai_compatible")
        probe_inference = mock.Mock()
        with mock.patch.object(
                TEAMCTL._providers, "probe_harness", return_value=self._snapshot(
                    "harness", "opencode")), mock.patch.object(
                TEAMCTL._providers, "probe_omlx", return_value=omlx), \
                mock.patch.object(
                    TEAMCTL._providers, "probe_omlx_inference",
                    probe_inference):
            code, _, err = self._run([
                "providers-probe", "--inference",
                "--inference-model", "model-a",
            ])
        self.assertEqual(code, 1)
        self.assertIn("must appear in the oMLX catalog", err)
        probe_inference.assert_not_called()

    def test_paired_switch_records_catalog_and_inference_snapshots(self) -> None:
        omlx = self._snapshot(
            "provider", "omlx", models=("model-a",),
            provider="openai_compatible")
        inference = self._snapshot(
            "provider", "omlx-inference", models=("model-a",),
            provider="omlx",
            capabilities={"inference_request": "supported"})
        probe_inference = mock.Mock(return_value=inference)
        with mock.patch.object(
                TEAMCTL._providers, "probe_harness", return_value=self._snapshot(
                    "harness", "opencode")), mock.patch.object(
                TEAMCTL._providers, "probe_omlx", return_value=omlx), \
                mock.patch.object(
                    TEAMCTL._providers, "probe_omlx_inference",
                    probe_inference):
            code, out, err = self._run([
                "providers-probe", "--harness", "opencode",
                "--inference", "--inference-model", "model-a",
            ])

        self.assertEqual(code, 0, err)
        probe_inference.assert_called_once_with(
            "http://127.0.0.1:8000/v1", model="model-a")
        result = json.loads(out)
        names = [item["name"] for item in result["snapshots"]]
        self.assertEqual(names, ["opencode", "omlx", "omlx-inference"])
        inference_item = result["snapshots"][-1]
        self.assertEqual(inference_item["health"], "healthy")
        self.assertEqual(inference_item["reason"], "ok")
        self.assertEqual(
            inference_item["capabilities"]["inference_request"], "supported")
        self.assertIn("snapshot_digest", inference_item)
        self.assertEqual(inference_item["snapshot_digest"],
                         inference.snapshot_digest)

        provider_events = self._provider_events()
        self.assertEqual(
            sorted(name for name, _ in provider_events),
            ["omlx", "omlx-inference"],
        )
        self.assertEqual(len(provider_events), 2)


if __name__ == "__main__":
    unittest.main()
