"""HTTP API tests for ``GET/POST /api/v1/projects/{project_id}/model-prices``.

Uses FastAPI ``TestClient`` with temporary SQLite DB and temporary project
root only.  Verifies auth/Origin/CSRF, 404, 409, 413, 422, ``Cache-Control:
no-store``, read-only GET, immediate Usage estimate recalculation, and zero
secret/path leakage.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone

try:
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app
    from teamcraft.api.command import CommandService
    from teamcraft.api.model_prices import (
        IDEMPOTENCY_CONFLICT,
        IDEMPOTENCY_HEADER,
        PRICE_REGISTERED_OVERRIDE,
        PRICE_REVISION_CONFLICT,
        REPLAY_HEADER,
    )
    from teamcraft.query import QueryService

    WEB_AVAILABLE = True
except ImportError:  # pragma: no cover
    WEB_AVAILABLE = False

from teamcraft import domain, fresh_start, model_prices, storage, usage

STAMP = "2026-12-20T11:00:00+00:00"
ERROR_KEYS = {"code", "message", "details", "request_id"}
MODEL_PRICES_ROUTE_PATH = "/api/v1/projects/{project_id}/model-prices"


def _iter_routes(app):
    """Flatten FastAPI routes, descending into included-router wrappers."""

    for route in app.routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _iter_routes(original)
        else:
            yield route


def _route_methods(app, target_path: str) -> set[str]:
    methods: set[str] = set()
    for route in _iter_routes(app):
        if getattr(route, "path", "") == target_path:
            methods.update(
                str(method).upper()
                for method in (getattr(route, "methods", None) or ())
            )
    return methods


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


@unittest.skipUnless(WEB_AVAILABLE, "web test dependencies unavailable")
class ModelPricesApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-api-prices-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock(datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc))
        self.repo = os.path.join(self.root, "repo-alpha")
        os.makedirs(self.repo, exist_ok=True)
        self.project = domain.create_project(
            self.conn, "api-prices", self.repo, clock=self.clock
        )
        usage.record_usage(
            self.conn,
            self.project.id,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="opencode",
                model="Qwen4-35B-A3B",
                locality="local",
                input_tokens=1_000_000,
                output_tokens=100_000,
                cache_tokens=0,
                total_tokens=1_100_000,
                recorded_at=STAMP,
            ),
        )
        self.service = QueryService(self.db_path)
        self.command_service = CommandService(self.db_path)
        self.app = create_app(
            query_service=self.service,
            command_service=self.command_service,
        )
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _write_headers(self, key: str = "req-key-1") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "X-CSRF-Token": self.token,
            IDEMPOTENCY_HEADER: key,
            "Content-Type": "application/json",
        }

    def test_security_guards_auth_origin_csrf_and_404(self) -> None:
        url = f"/api/v1/projects/{self.project.id}/model-prices"

        # 401 without Bearer
        r = self.client.get(url)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(set(r.json()), ERROR_KEYS)

        # 403 bad Origin on POST
        r = self.client.post(
            url,
            headers={**self._write_headers(), "Origin": "https://evil.example"},
            json={"action": "reset_default", "model": "Qwen4-35B-A3B",
                  "expected_revision": "sha256:" + "0" * 64},
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "FORBIDDEN_ORIGIN")

        # 403 missing CSRF token on POST
        r = self.client.post(
            url,
            headers={"Authorization": f"Bearer {self.token}",
                     IDEMPOTENCY_HEADER: "k1"},
            json={"action": "reset_default", "model": "Qwen4-35B-A3B",
                  "expected_revision": "sha256:" + "0" * 64},
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "CSRF_CHECK_FAILED")

        # 404 unknown project
        r = self.client.get(
            "/api/v1/projects/nonexistent-project-id/model-prices",
            headers=self._auth(),
        )
        self.assertEqual(r.status_code, 404)
        self.assertEqual(set(r.json()), ERROR_KEYS)
        self.assertNotIn(self.root, r.text)

    def test_get_model_prices_contract_no_store_and_no_side_effects(self) -> None:
        url = f"/api/v1/projects/{self.project.id}/model-prices?limit=200&offset=0"
        r = self.client.get(url, headers=self._auth())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")
        self.assertFalse(model_prices.override_path(self.repo).exists())
        self.assertNotIn(self.root, r.text)
        self.assertNotIn(self.token, r.text)

        body = r.json()
        self.assertEqual(body["project_id"], self.project.id)
        self.assertEqual(body["currency"], "USD")
        self.assertEqual(body["rates_unit"], "microunits_per_million_tokens")
        self.assertEqual(body["unit_label"], "USD per 1M tokens")
        self.assertIs(body["estimated"], True)
        self.assertEqual(body["pricing_status"], "available")
        self.assertGreater(body["total"], 0)
        self.assertEqual(body["items"][0]["model"], "Qwen4-35B-A3B")
        self.assertIs(body["items"][0]["used"], True)

        # Search query q filters by canonical or alias
        r_q = self.client.get(
            f"/api/v1/projects/{self.project.id}/model-prices?q=gemini-4-neon-medium",
            headers=self._auth(),
        )
        self.assertEqual(r_q.status_code, 200)
        self.assertEqual([i["model"] for i in r_q.json()["items"]], ["gemini-4-neon"])

    def test_post_set_updates_usage_estimates_and_reset_restores(self) -> None:
        prices_url = f"/api/v1/projects/{self.project.id}/model-prices"
        usage_url = f"/api/v1/projects/{self.project.id}/usage"

        u0 = self.client.get(usage_url, headers=self._auth()).json()
        self.assertEqual(u0["savings"]["avoided_cloud_cost_microunits"], 96_000)

        g0 = self.client.get(prices_url, headers=self._auth()).json()
        rev0 = g0["revision"]

        # POST set
        p1 = self.client.post(
            prices_url,
            headers=self._write_headers("api-set-1"),
            json={
                "action": "set",
                "model": "Qwen4-35B-A3B",
                "expected_revision": rev0,
                "rates": {"input": 200_000, "output": 1_000_000, "cache": 10_000},
            },
        )
        self.assertEqual(p1.status_code, 200, p1.text)
        self.assertEqual(p1.headers.get("Cache-Control"), "no-store")
        b1 = p1.json()
        self.assertEqual(b1["action"], "set")
        self.assertEqual(b1["model"], "Qwen4-35B-A3B")
        self.assertIs(b1["replayed"], False)
        self.assertEqual(b1["pricing_status"], "available")
        self.assertNotEqual(b1["revision"], rev0)

        # Replay with identical Idempotency-Key & payload
        p1_replay = self.client.post(
            prices_url,
            headers=self._write_headers("api-set-1"),
            json={
                "action": "set",
                "model": "Qwen4-35B-A3B",
                "expected_revision": rev0,
                "rates": {"input": 200_000, "output": 1_000_000, "cache": 10_000},
            },
        )
        self.assertEqual(p1_replay.status_code, 200)
        self.assertEqual(p1_replay.headers.get(REPLAY_HEADER), "true")
        self.assertIs(p1_replay.json()["replayed"], True)

        # Same key + different body -> 409 IDEMPOTENCY_CONFLICT
        p1_conflict = self.client.post(
            prices_url,
            headers=self._write_headers("api-set-1"),
            json={
                "action": "set",
                "model": "Qwen4-35B-A3B",
                "expected_revision": rev0,
                "rates": {"input": 300_000, "output": 1_000_000, "cache": 10_000},
            },
        )
        self.assertEqual(p1_conflict.status_code, 409)
        self.assertEqual(p1_conflict.json()["code"], IDEMPOTENCY_CONFLICT)

        # Usage estimate updated immediately: 1M*200k + 100k*1M = 300_000
        u1 = self.client.get(usage_url, headers=self._auth()).json()
        self.assertEqual(u1["savings"]["avoided_cloud_cost_microunits"], 300_000)

        # Stale revision -> 409 PRICE_REVISION_CONFLICT
        stale = self.client.post(
            prices_url,
            headers=self._write_headers("api-stale-1"),
            json={
                "action": "reset_default",
                "model": "Qwen4-35B-A3B",
                "expected_revision": rev0,
            },
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], PRICE_REVISION_CONFLICT)

        # Reset default with current revision -> restores 96_000
        p2 = self.client.post(
            prices_url,
            headers=self._write_headers("api-reset-1"),
            json={
                "action": "reset_default",
                "model": "Qwen4-35B-A3B",
                "expected_revision": b1["revision"],
            },
        )
        self.assertEqual(p2.status_code, 200, p2.text)
        u2 = self.client.get(usage_url, headers=self._auth()).json()
        self.assertEqual(u2["savings"]["avoided_cloud_cost_microunits"], 96_000)

    def test_post_validation_missing_idempotency_secrets_and_oversized_body(
        self,
    ) -> None:
        prices_url = f"/api/v1/projects/{self.project.id}/model-prices"
        rev = self.client.get(prices_url, headers=self._auth()).json()["revision"]

        # Missing Idempotency-Key -> 422
        r_no_idem = self.client.post(
            prices_url,
            headers={
                "Authorization": f"Bearer {self.token}",
                "X-CSRF-Token": self.token,
                "Content-Type": "application/json",
            },
            json={
                "action": "set",
                "model": "Qwen4-35B-A3B",
                "expected_revision": rev,
                "rates": {"input": 1, "output": 2, "cache": 3},
            },
        )
        self.assertEqual(r_no_idem.status_code, 422)
        self.assertEqual(set(r_no_idem.json()), ERROR_KEYS)

        # Secret-shaped payload rejected without echoing the secret
        secret_val = "sk-live-secret-999999999999999999999999"
        r_sec = self.client.post(
            prices_url,
            headers=self._write_headers("api-sec-1"),
            json={
                "action": "set",
                "model": secret_val,
                "expected_revision": rev,
                "rates": {"input": 1, "output": 2, "cache": 3},
            },
        )
        self.assertEqual(r_sec.status_code, 422)
        self.assertNotIn(secret_val, r_sec.text)
        self.assertNotIn(self.root, r_sec.text)

        # Oversized body (> 8 KiB) -> 413
        big_body = json.dumps({"action": "set", "pad": "x" * 9000}).encode("utf-8")
        r_big = self.client.post(
            prices_url,
            headers=self._write_headers("api-big-1"),
            content=big_body,
        )
        self.assertEqual(r_big.status_code, 413)
        self.assertEqual(set(r_big.json()), ERROR_KEYS)

    def test_get_and_post_registered_alias_divergence_and_uniform(self) -> None:
        prices_url = f"/api/v1/projects/{self.project.id}/model-prices"

        # Divergent registered snapshots on two aliases of gemini-4-neon
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 2_000_000, "output": 10_000_000, "cache": 100_000},
                source="provider_pricing_page",
                observed_at=STAMP,
            ),
        )
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon-medium",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 3_500_000, "output": 16_000_000, "cache": 175_000},
                source="provider_pricing_page",
                observed_at="2026-12-20T11:05:00+00:00",
            ),
        )

        # Uniform registered snapshots on two aliases of gpt-6.3-astra
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gpt-6.3-astra",
                currency="USD",
                price_version="reg-astra-1",
                rates={"input": 7_000_000, "output": 35_000_000, "cache": 350_000},
                source="provider_pricing_page",
                observed_at=STAMP,
            ),
        )
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="openai/gpt-6.3-astra",
                currency="USD",
                price_version="reg-astra-1",
                rates={"input": 7_000_000, "output": 35_000_000, "cache": 350_000},
                source="provider_pricing_page",
                observed_at="2026-12-20T11:02:00+00:00",
            ),
        )

        resp = self.client.get(prices_url, headers=self._auth())
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        by_model = {item["model"]: item for item in body["items"]}

        neon = by_model["gemini-4-neon"]
        self.assertEqual(neon["source"], "registered")
        self.assertIsNone(neon["rates_effective"])
        self.assertIsNone(neon["price_version"])
        self.assertIsNone(neon["observed_at"])
        self.assertIs(neon["editable"], False)
        self.assertIs(neon["can_reset_default"], False)
        self.assertEqual(neon["reason"], "registered_alias_rates_differ")

        astra = by_model["gpt-6.3-astra"]
        self.assertEqual(astra["source"], "registered")
        self.assertEqual(
            astra["rates_effective"],
            {"input": 7_000_000, "output": 35_000_000, "cache": 350_000},
        )
        self.assertEqual(astra["price_version"], "reg-astra-1")
        self.assertIs(astra["editable"], False)
        self.assertIs(astra["can_reset_default"], False)
        self.assertEqual(astra["reason"], "registered_price_snapshot")

        # POST against divergent registered group remains blocked (409)
        post_resp = self.client.post(
            prices_url,
            headers=self._write_headers("api-reg-div-1"),
            json={
                "action": "set",
                "model": "gemini-4-neon",
                "expected_revision": body["revision"],
                "rates": {"input": 1, "output": 2, "cache": 3},
            },
        )
        self.assertEqual(post_resp.status_code, 409)
        self.assertEqual(post_resp.json()["code"], PRICE_REGISTERED_OVERRIDE)

    def test_route_registration_matrix(self) -> None:
        # 1. No services: model-prices route is not mounted.
        shell_app = create_app()
        shell_paths = {getattr(r, "path", "") for r in _iter_routes(shell_app)}
        self.assertNotIn(MODEL_PRICES_ROUTE_PATH, shell_paths)
        self.assertEqual(_route_methods(shell_app, MODEL_PRICES_ROUTE_PATH), set())

        # 2. command_service only: model-prices route is not mounted.
        cmd_only_app = create_app(command_service=self.command_service)
        cmd_only_paths = {
            getattr(r, "path", "") for r in _iter_routes(cmd_only_app)
        }
        self.assertNotIn(MODEL_PRICES_ROUTE_PATH, cmd_only_paths)
        self.assertEqual(
            _route_methods(cmd_only_app, MODEL_PRICES_ROUTE_PATH), set()
        )

        # 3. query_service only: GET-only surface, POST is not registered.
        query_only_app = create_app(query_service=self.service)
        query_only_methods = _route_methods(
            query_only_app, MODEL_PRICES_ROUTE_PATH
        )
        self.assertIn("GET", query_only_methods)
        self.assertTrue(
            query_only_methods <= {"GET", "HEAD", "OPTIONS"},
            f"query-only app exposed non-read methods {query_only_methods}",
        )
        self.assertNotIn("POST", query_only_methods)

        # 4. Both query_service and command_service: GET and POST registered.
        both_methods = _route_methods(self.app, MODEL_PRICES_ROUTE_PATH)
        self.assertIn("GET", both_methods)
        self.assertIn("POST", both_methods)


if __name__ == "__main__":
    unittest.main()
