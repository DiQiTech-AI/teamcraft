"""Comprehensive tests for Phase 3 role_presets, model-catalog & role-presets API,
and QueryService.project_roster configured_model_source/locality projections.

Covers API-01 through API-32 from the Phase 3 frozen architecture spec.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from teamcraft import (
    dispatch_routing,
    domain,
    events,
    providers,
    query as query_core,
    role_presets,
    storage,
)
from teamcraft.api.app import create_app
from teamcraft.api.command import CommandService
from teamcraft.api.model_catalog import (
    CATALOG_ENTRY_NOT_FOUND,
    CATALOG_LAST_ENTRY,
    CATALOG_REVISION_CONFLICT,
    CATALOG_SOURCE_INVALID,
    IDEMPOTENCY_CONFLICT,
    MAX_CATALOG_BODY_BYTES,
    MAX_PRESET_BODY_BYTES,
    PRESET_REVISION_CONFLICT,
    PRESET_SOURCE_INVALID,
    UNSUPPORTED_MEDIA_TYPE,
)
from teamcraft.api.security import SessionTokenStore
from teamcraft.errors import ValidationError

FIXED_NOW = datetime(2026, 12, 24, 8, 0, 0, tzinfo=timezone.utc)
ORIGIN = "http://testserver"


def _make_harness_snapshot(
    name: str,
    *,
    health: str = "healthy",
    observed_at: datetime = FIXED_NOW,
    ttl_seconds: int = 300,
) -> providers.CapabilitySnapshot:
    return providers.CapabilitySnapshot(
        entity_type="harness",
        name=name,
        version="1.0.0",
        provider=None,
        models=(),
        discovery={"model_catalog": "unknown"},
        capabilities={"inference_request": "supported"},
        health=health,
        reason_code="ok" if health == "healthy" else "failed",
        source=f"cli/{name}",
        observed_at=observed_at.isoformat(),
        valid_until=(observed_at + timedelta(seconds=ttl_seconds)).isoformat(),
    )


def _make_local_provider_snapshot(
    name: str,
    models: tuple[str, ...],
    *,
    health: str = "healthy",
    observed_at: datetime = FIXED_NOW,
    ttl_seconds: int = 300,
    source: str = "http://127.0.0.1:8000/v1/models",
    provider_kind: str = "openai_compatible",
    catalog_disc: str = "supported",
) -> providers.CapabilitySnapshot:
    return providers.CapabilitySnapshot(
        entity_type="provider",
        name=name,
        version="0.9.0",
        provider=provider_kind,
        models=models,
        discovery={"model_catalog": catalog_disc},
        capabilities={"inference_request": "unknown"},
        health=health,
        reason_code="ok" if health == "healthy" else "http_error",
        source=source,
        observed_at=observed_at.isoformat(),
        valid_until=(observed_at + timedelta(seconds=ttl_seconds)).isoformat(),
    )


def _make_cloud_attestation_snapshot(
    harness: str,
    provider_name: str,
    model: str,
    *,
    observed_at: datetime = FIXED_NOW,
    ttl_seconds: int = 300,
) -> providers.CapabilitySnapshot:
    digest = hashlib.sha256(f"{harness}:{provider_name}:{model}".encode()).hexdigest()
    return providers.CapabilitySnapshot(
        entity_type="provider",
        name=provider_name,
        version=None,
        provider=provider_name,
        models=(model,),
        discovery={"model_catalog": "unknown", "session_ledger": "supported"},
        capabilities={
            "inference_request": "supported",
            "event_stream": "unknown",
            "prompt_ack": "unknown",
        },
        health="healthy",
        reason_code="ledger_attested",
        source=f"harness_ledger/{harness}/{digest}",
        observed_at=observed_at.isoformat(),
        valid_until=(observed_at + timedelta(seconds=ttl_seconds)).isoformat(),
    )


class ModelCatalogApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tc-p3-api-")
        self.root = Path(self._tmp.name)
        self.db_path = self.root / ".teamcraft" / "state.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        storage.migrate_to_head(self.db_path)
        self.root2 = self.root / "other-project"
        self.root2.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(storage.connect(self.db_path)) as conn:
            with storage.transaction(conn):
                proj = domain.create_project(conn, "phase3-demo", str(self.root))
                self.project_id = proj.id
                proj2 = domain.create_project(conn, "phase3-other", str(self.root2))
                self.project2_id = proj2.id
        self.token_store = SessionTokenStore()
        self.token = self.token_store.ensure()
        self.qs = query_core.QueryService(self.db_path)
        self.cs = CommandService(self.db_path)
        self.app = create_app(
            token_store=self.token_store,
            query_service=self.qs,
            command_service=self.cs,
        )
        # Pin service clock for deterministic probe TTL calculations.
        self.app.state.model_catalog_service._clock = lambda: FIXED_NOW
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _auth_headers(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.token}"}

    def _write_headers(
        self,
        *,
        idem: str = "idem-1",
        token: str | None = None,
        origin: str | None = ORIGIN,
        csrf: str | None = None,
        content_type: str | None = "application/json",
    ) -> dict[str, str]:
        tok = token if token is not None else self.token
        headers: dict[str, str] = {"Authorization": f"Bearer {tok}"}
        if origin is not None:
            headers["Origin"] = origin
        if csrf is not None:
            headers["X-CSRF-Token"] = csrf
        else:
            headers["X-CSRF-Token"] = tok
        if content_type is not None:
            headers["Content-Type"] = content_type
        if idem is not None:
            headers["Idempotency-Key"] = idem
        return headers

    def _route_methods(self, app) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}

        def _walk(routes, prefix: str = "") -> None:
            for route in routes:
                orig = getattr(route, "original_router", None)
                if orig is not None:
                    sub_prefix = prefix + (getattr(orig, "prefix", "") or "")
                    _walk(getattr(orig, "routes", ()), sub_prefix)
                    continue
                sub = getattr(route, "routes", None)
                if sub is not None:
                    sub_prefix = prefix + (getattr(route, "prefix", "") or "")
                    _walk(sub, sub_prefix)
                    continue
                path = getattr(route, "path", None)
                methods = getattr(route, "methods", None)
                if path and methods:
                    full = path if path.startswith(prefix) else prefix + path
                    out.setdefault(full, set()).update(methods)

        _walk(app.routes)
        return out

    # -- API-01 & API-32: Route registration matrix & read-only capability ----

    def test_api01_and_api32_route_registration_matrix_and_readonly(self) -> None:
        cat_path = "/api/v1/projects/{project_id}/model-catalog"
        pre_path = "/api/v1/projects/{project_id}/role-presets"

        # 1. No Query, No Command -> neither GET nor POST
        app_none = create_app()
        m_none = self._route_methods(app_none)
        self.assertNotIn(cat_path, m_none)
        self.assertNotIn(pre_path, m_none)

        # 2. Query only -> GET registered, POST NOT registered, writable=False
        ts_ro = SessionTokenStore()
        tok_ro = ts_ro.ensure()
        app_ro = create_app(token_store=ts_ro, query_service=self.qs)
        m_ro = self._route_methods(app_ro)
        self.assertEqual(m_ro.get(cat_path), {"GET"})
        self.assertEqual(m_ro.get(pre_path), {"GET"})
        ro_client = TestClient(app_ro)
        h = {"Authorization": f"Bearer {tok_ro}"}
        r_cat = ro_client.get(f"/api/v1/projects/{self.project_id}/model-catalog", headers=h)
        r_pre = ro_client.get(f"/api/v1/projects/{self.project_id}/role-presets", headers=h)
        r_prc = ro_client.get(f"/api/v1/projects/{self.project_id}/model-prices", headers=h)
        self.assertEqual(r_cat.status_code, 200)
        self.assertIs(r_cat.json()["writable"], False)
        self.assertIs(r_pre.json()["writable"], False)
        self.assertIs(r_prc.json()["writable"], False)

        # 3. Command only -> neither GET nor POST
        app_cmd = create_app(command_service=self.cs)
        m_cmd = self._route_methods(app_cmd)
        self.assertNotIn(cat_path, m_cmd)
        self.assertNotIn(pre_path, m_cmd)

        # 4. Query + Command -> both GET and POST registered, writable=True
        m_rw = self._route_methods(self.app)
        self.assertEqual(m_rw.get(cat_path), {"GET", "POST"})
        self.assertEqual(m_rw.get(pre_path), {"GET", "POST"})
        r_rw = self.client.get(
            f"/api/v1/projects/{self.project_id}/model-catalog",
            headers=self._auth_headers(),
        )
        self.assertIs(r_rw.json()["writable"], True)

    # -- API-02, API-03, API-04, API-31: Auth, Origin, CSRF, Cache-Control ----

    def test_api02_03_04_31_security_guards_and_no_store(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"

        # Missing & wrong bearer -> 401 + no-store
        r_noauth = self.client.get(cat_url)
        self.assertEqual(r_noauth.status_code, 401)
        self.assertEqual(r_noauth.headers.get("cache-control"), "no-store")
        self.assertNotIn(self.token, r_noauth.text)

        r_badauth = self.client.get(cat_url, headers=self._auth_headers("wrong-tok"))
        self.assertEqual(r_badauth.status_code, 401)

        # Rotate token -> old token rejected, new token accepted
        old_token = self.token
        new_token = self.app.state.rotate_session_token()
        self.token = new_token
        self.assertEqual(
            self.client.get(cat_url, headers=self._auth_headers(old_token)).status_code,
            401,
        )
        r_ok = self.client.get(cat_url, headers=self._auth_headers(new_token))
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.headers.get("cache-control"), "no-store")
        rev = r_ok.json()["revision"]

        payload = {
            "action": "upsert",
            "expected_revision": rev,
            "entry": {
                "harness": "opencode",
                "provider": "razer",
                "model": "qwen4-35b-a3b",
                "locality": "local",
                "assurance": 2,
                "cost_rank": 1,
            },
        }

        # Missing Origin -> 403 FORBIDDEN_ORIGIN (file unchanged)
        r_no_origin = self.client.post(
            cat_url,
            headers=self._write_headers(origin=None),
            content=json.dumps(payload),
        )
        self.assertEqual(r_no_origin.status_code, 403)
        self.assertEqual(r_no_origin.json()["code"], "FORBIDDEN_ORIGIN")
        self.assertFalse((self.root / ".teamcraft" / "routes.json").exists())

        # Cross-origin -> 403 FORBIDDEN_ORIGIN
        r_bad_origin = self.client.post(
            cat_url,
            headers=self._write_headers(origin="https://evil.example"),
            content=json.dumps(payload),
        )
        self.assertEqual(r_bad_origin.status_code, 403)
        self.assertEqual(r_bad_origin.json()["code"], "FORBIDDEN_ORIGIN")

        # Bad CSRF -> 403 CSRF_CHECK_FAILED
        r_bad_csrf = self.client.post(
            cat_url,
            headers=self._write_headers(csrf="bad-csrf"),
            content=json.dumps(payload),
        )
        self.assertEqual(r_bad_csrf.status_code, 403)
        self.assertEqual(r_bad_csrf.json()["code"], "CSRF_CHECK_FAILED")

        # Valid same-origin POST -> 200 + no-store
        r_write = self.client.post(
            cat_url,
            headers=self._write_headers(idem="valid-write-1"),
            content=json.dumps(payload),
        )
        self.assertEqual(r_write.status_code, 200)
        self.assertEqual(r_write.headers.get("cache-control"), "no-store")
        self.assertTrue((self.root / ".teamcraft" / "routes.json").is_file())

    # -- API-05, API-06, API-07, API-08: Strict JSON, 413, 415, Idem key ------

    def test_api05_06_07_08_body_media_strict_json_and_idempotency_validation(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"
        pre_url = f"/api/v1/projects/{self.project_id}/role-presets"
        rev = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]

        # API-07: Non-JSON Content-Type -> 415
        r_ct = self.client.post(
            cat_url,
            headers=self._write_headers(content_type="text/plain"),
            content="{}",
        )
        self.assertEqual(r_ct.status_code, 415)
        self.assertEqual(r_ct.json()["code"], UNSUPPORTED_MEDIA_TYPE)

        # API-05: Duplicate keys, NaN, Infinity, invalid UTF-8, bool as int -> 422
        bad_bodies = [
            b'{"action":"upsert","action":"delete"}',
            b'{"action":"upsert","expected_revision":"' + rev.encode() + b'","entry":{"cost_rank":NaN}}',
            b'{"action":"upsert","expected_revision":"' + rev.encode() + b'","entry":{"cost_rank":Infinity}}',
            b"\xff\xfe",
            json.dumps({
                "action": "upsert",
                "expected_revision": rev,
                "entry": {
                    "harness": "opencode",
                    "provider": "razer",
                    "model": "m1",
                    "locality": "local",
                    "assurance": True,
                    "cost_rank": 1,
                },
            }).encode(),
        ]
        for idx, raw in enumerate(bad_bodies):
            res = self.client.post(
                cat_url,
                headers=self._write_headers(idem=f"bad-json-{idx}"),
                content=raw,
            )
            self.assertEqual(res.status_code, 422, f"case {idx} got {res.status_code}")

        # API-06: Oversized body for presets (> 8 KiB) & catalog (> 1 MiB) -> 413
        big_preset = b'{"x":"' + b"a" * (MAX_PRESET_BODY_BYTES + 10) + b'"}'
        r_big_pre = self.client.post(
            pre_url, headers=self._write_headers(idem="big-pre"), content=big_preset
        )
        self.assertEqual(r_big_pre.status_code, 413)

        big_cat = b'{"x":"' + b"a" * (MAX_CATALOG_BODY_BYTES + 10) + b'"}'
        r_big_cat = self.client.post(
            cat_url, headers=self._write_headers(idem="big-cat"), content=big_cat
        )
        self.assertEqual(r_big_cat.status_code, 413)

        # Chunked transfer (no Content-Length) exceeding limit -> 413
        def _chunked():
            chunk = b"a" * 2048
            for _ in range(6):
                yield chunk

        r_chunked = self.client.post(
            pre_url, headers=self._write_headers(idem="chunked-big"), content=_chunked()
        )
        self.assertEqual(r_chunked.status_code, 413)

        # API-08: Missing, overly long, whitespace, or secret-shaped Idempotency-Key -> 422
        valid_body = json.dumps({
            "action": "upsert",
            "expected_revision": rev,
            "entry": {
                "harness": "opencode",
                "provider": "razer",
                "model": "m1",
                "locality": "local",
                "assurance": 1,
                "cost_rank": 1,
            },
        })
        for bad_idem in ("", "   ", "a b", "k" * 201, "sk-1234567890abcdefghijklmnop"):
            r_idem = self.client.post(
                cat_url,
                headers=self._write_headers(idem=bad_idem),
                content=valid_body,
            )
            self.assertEqual(r_idem.status_code, 422, f"idem={bad_idem!r}")

    # -- API-09, API-10, API-11: Idempotency replay, conflict, scoping --------

    def test_api09_10_11_idempotency_replay_conflict_and_isolation(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"
        pre_url = f"/api/v1/projects/{self.project_id}/role-presets"
        cat2_url = f"/api/v1/projects/{self.project2_id}/model-catalog"

        rev = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]
        body1 = {
            "action": "upsert",
            "expected_revision": rev,
            "entry": {
                "harness": "opencode",
                "provider": "razer",
                "model": "qwen4-35b-a3b",
                "locality": "local",
                "assurance": 2,
                "cost_rank": 1,
            },
        }
        r1 = self.client.post(
            cat_url, headers=self._write_headers(idem="shared-key"), json=body1
        )
        self.assertEqual(r1.status_code, 200)
        self.assertIs(r1.json()["replayed"], False)

        # Replay with identical key + payload -> replayed=True, header set
        r2 = self.client.post(
            cat_url, headers=self._write_headers(idem="shared-key"), json=body1
        )
        self.assertEqual(r2.status_code, 200)
        self.assertIs(r2.json()["replayed"], True)
        self.assertEqual(r2.headers.get("x-idempotent-replay"), "true")
        self.assertEqual(r2.json()["revision"], r1.json()["revision"])

        # Same key, different payload -> 409 IDEMPOTENCY_CONFLICT
        body2 = {
            "action": "upsert",
            "expected_revision": rev,
            "entry": {**body1["entry"], "cost_rank": 9},
        }
        r3 = self.client.post(
            cat_url, headers=self._write_headers(idem="shared-key"), json=body2
        )
        self.assertEqual(r3.status_code, 409)
        self.assertEqual(r3.json()["code"], IDEMPOTENCY_CONFLICT)

        # Same key on different resource (role-presets) -> independent, succeeds
        pre_rev = self.client.get(pre_url, headers=self._auth_headers()).json()["revision"]
        r_pre = self.client.post(
            pre_url,
            headers=self._write_headers(idem="shared-key"),
            json={
                "action": "set_role",
                "expected_revision": pre_rev,
                "role": "cto",
                "preset": {
                    "harness": "codex",
                    "provider": "openai",
                    "model": "gpt-6.3-astra",
                    "reasoning_effort": "high",
                },
            },
        )
        self.assertEqual(r_pre.status_code, 200)
        self.assertIs(r_pre.json()["replayed"], False)

        # Same key on different project -> independent, succeeds
        rev2 = self.client.get(cat2_url, headers=self._auth_headers()).json()["revision"]
        r_p2 = self.client.post(
            cat2_url,
            headers=self._write_headers(idem="shared-key"),
            json={**body1, "expected_revision": rev2},
        )
        self.assertEqual(r_p2.status_code, 200)
        self.assertIs(r_p2.json()["replayed"], False)

    # -- API-12, API-13, API-14: Concurrency, revision stability, external mod -

    def test_api12_13_14_concurrency_and_revision_stability(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"
        rev0 = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]

        # API-13: Adding capability probes does NOT change catalog revision
        with contextlib.closing(storage.connect(self.db_path)) as conn:
            with storage.transaction(conn):
                providers.record_capability_probe(
                    conn, self.project_id, _make_harness_snapshot("opencode")
                )
        rev_after_probe = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]
        self.assertEqual(rev0, rev_after_probe)

        # API-12: Two concurrent writes with same revision -> 1 wins (200), 1 conflicts (409)
        def _post(idx: int):
            return self.client.post(
                cat_url,
                headers=self._write_headers(idem=f"conc-{idx}"),
                json={
                    "action": "upsert",
                    "expected_revision": rev0,
                    "entry": {
                        "harness": "opencode",
                        "provider": "razer",
                        "model": f"model-{idx}",
                        "locality": "local",
                        "assurance": 1,
                        "cost_rank": idx,
                    },
                },
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_post, 1)
            f2 = pool.submit(_post, 2)
            statuses = sorted([f1.result().status_code, f2.result().status_code])
        self.assertEqual(statuses, [200, 409])

        # API-14: External modification invalidates old revision -> 409
        rev_curr = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]
        routes_path = self.root / ".teamcraft" / "routes.json"
        routes_path.write_text(routes_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        r_stale = self.client.post(
            cat_url,
            headers=self._write_headers(idem="after-ext-mod"),
            json={
                "action": "upsert",
                "expected_revision": rev_curr,
                "entry": {
                    "harness": "opencode",
                    "provider": "razer",
                    "model": "new-model",
                    "locality": "local",
                    "assurance": 1,
                    "cost_rank": 5,
                },
            },
        )
        self.assertEqual(r_stale.status_code, 409)
        self.assertEqual(r_stale.json()["code"], CATALOG_REVISION_CONFLICT)

    # -- API-15..API-19, API-25: CRUD, last entry, reserved local, assurance 0 -

    def test_api15_16_17_18_19_25_catalog_crud_and_invariants(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"
        rev = self.client.get(cat_url, headers=self._auth_headers()).json()["revision"]

        # Create entry with assurance=0 (API-18)
        e1 = {
            "harness": "opencode",
            "provider": "razer",
            "model": "qwen4-35b-a3b",
            "locality": "local",
            "assurance": 0,
            "cost_rank": 1,
        }
        r1 = self.client.post(
            cat_url,
            headers=self._write_headers(idem="c1"),
            json={"action": "upsert", "expected_revision": rev, "entry": e1},
        )
        self.assertEqual(r1.status_code, 200)
        rev = r1.json()["revision"]

        # API-16: Deleting last entry -> 409 CATALOG_LAST_ENTRY, file untouched
        routes_path = self.root / ".teamcraft" / "routes.json"
        before_bytes = routes_path.read_bytes()
        r_del_last = self.client.post(
            cat_url,
            headers=self._write_headers(idem="del-last"),
            json={
                "action": "delete",
                "expected_revision": rev,
                "target": {"harness": "opencode", "provider": "razer", "model": "qwen4-35b-a3b"},
            },
        )
        self.assertEqual(r_del_last.status_code, 409)
        self.assertEqual(r_del_last.json()["code"], CATALOG_LAST_ENTRY)
        self.assertEqual(routes_path.read_bytes(), before_bytes)

        # replace_all: [] -> 422
        r_empty = self.client.post(
            cat_url,
            headers=self._write_headers(idem="rep-empty"),
            json={"action": "replace_all", "expected_revision": rev, "entries": []},
        )
        self.assertEqual(r_empty.status_code, 422)

        # API-19: Reserved cloud pair marked local -> 422
        r_res = self.client.post(
            cat_url,
            headers=self._write_headers(idem="reserved-local"),
            json={
                "action": "upsert",
                "expected_revision": rev,
                "entry": {
                    "harness": "codex",
                    "provider": "openai",
                    "model": "gpt-6.3-astra",
                    "locality": "local",
                    "assurance": 2,
                    "cost_rank": 1,
                },
            },
        )
        self.assertEqual(r_res.status_code, 422)

        # Add second entry (cloud), verify assurance=0 preserved on first entry
        e2 = {
            "harness": "codex",
            "provider": "openai",
            "model": "gpt-6.3-astra",
            "locality": "cloud",
            "assurance": 3,
            "cost_rank": 5,
        }
        r2 = self.client.post(
            cat_url,
            headers=self._write_headers(idem="c2"),
            json={"action": "upsert", "expected_revision": rev, "entry": e2},
        )
        self.assertEqual(r2.status_code, 200)
        rev = r2.json()["revision"]

        # API-25: load_catalog round-trip & digest match
        loaded = dispatch_routing.load_catalog(routes_path)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0].assurance, 0)
        self.assertEqual(dispatch_routing.catalog_digest(loaded), r2.json()["catalog_digest"])

        # Delete missing entry -> 404 CATALOG_ENTRY_NOT_FOUND
        r_nf = self.client.post(
            cat_url,
            headers=self._write_headers(idem="del-nf"),
            json={
                "action": "delete",
                "expected_revision": rev,
                "target": {"harness": "opencode", "provider": "razer", "model": "absent"},
            },
        )
        self.assertEqual(r_nf.status_code, 404)
        self.assertEqual(r_nf.json()["code"], CATALOG_ENTRY_NOT_FOUND)

        # Delete second entry -> succeeds, 1 entry left
        r_del2 = self.client.post(
            cat_url,
            headers=self._write_headers(idem="del-2"),
            json={
                "action": "delete",
                "expected_revision": rev,
                "target": {"harness": "codex", "provider": "openai", "model": "gpt-6.3-astra"},
            },
        )
        self.assertEqual(r_del2.status_code, 200)
        rev = r_del2.json()["revision"]

        # API-17: Duplicate keys in replace_all -> 422
        r_dup = self.client.post(
            cat_url,
            headers=self._write_headers(idem="rep-dup"),
            json={"action": "replace_all", "expected_revision": rev, "entries": [e1, e1]},
        )
        self.assertEqual(r_dup.status_code, 422)

    # -- API-20 & API-21: Role presets 6 roles, set/clear, null effort --------

    def test_api20_21_role_presets_crud_and_validation(self) -> None:
        pre_url = f"/api/v1/projects/{self.project_id}/role-presets"
        g0 = self.client.get(pre_url, headers=self._auth_headers())
        self.assertEqual(g0.status_code, 200)
        body0 = g0.json()
        self.assertEqual(body0["status"], "absent")
        self.assertEqual([i["role"] for i in body0["items"]], list(role_presets.ROLE_KEYS))
        rev = body0["revision"]
        self.assertFalse((self.root / ".teamcraft" / "role_presets.json").exists())

        # set_role with null reasoning_effort
        r_set = self.client.post(
            pre_url,
            headers=self._write_headers(idem="set-design"),
            json={
                "action": "set_role",
                "expected_revision": rev,
                "role": "design",
                "preset": {
                    "harness": "opencode",
                    "provider": "omlx",
                    "model": "qwen4-35b-a3b",
                    "reasoning_effort": None,
                },
            },
        )
        self.assertEqual(r_set.status_code, 200)
        rev = r_set.json()["revision"]

        g1 = self.client.get(pre_url, headers=self._auth_headers()).json()
        design_item = next(i for i in g1["items"] if i["role"] == "design")
        self.assertEqual(design_item["source"], "override")
        self.assertEqual(design_item["effective"]["model"], "qwen4-35b-a3b")
        self.assertIsNone(design_item["effective"]["reasoning_effort"])
        self.assertEqual(design_item["default"]["model"], "gemini-4-neon-medium")

        # clear_role restores default and saves {"schema_version":1,"roles":{}}
        r_clr = self.client.post(
            pre_url,
            headers=self._write_headers(idem="clr-design"),
            json={"action": "clear_role", "expected_revision": rev, "role": "design"},
        )
        self.assertEqual(r_clr.status_code, 200)
        raw_doc = json.loads((self.root / ".teamcraft" / "role_presets.json").read_text("utf-8"))
        self.assertEqual(raw_doc, {"schema_version": 1, "roles": {}})

        # API-21: Reject custom & legacy long role names
        rev2 = r_clr.json()["revision"]
        for bad_role in ("custom", "developer", "designer", "tester", "unknown"):
            r_bad = self.client.post(
                pre_url,
                headers=self._write_headers(idem=f"bad-role-{bad_role}"),
                json={"action": "clear_role", "expected_revision": rev2, "role": bad_role},
            )
            self.assertEqual(r_bad.status_code, 422, f"role={bad_role}")

        # Stale revision -> 409 PRESET_REVISION_CONFLICT
        r_stale = self.client.post(
            pre_url,
            headers=self._write_headers(idem="stale-pre"),
            json={"action": "clear_role", "expected_revision": rev, "role": "cto"},
        )
        self.assertEqual(r_stale.status_code, 409)
        self.assertEqual(r_stale.json()["code"], PRESET_REVISION_CONFLICT)

    # -- API-22, API-23, API-24, API-28: Corrupt files, symlinks, atomic fail -

    def test_api22_23_24_28_corrupt_symlink_atomic_and_secret_redaction(self) -> None:
        cat_url = f"/api/v1/projects/{self.project_id}/model-catalog"
        pre_url = f"/api/v1/projects/{self.project_id}/role-presets"

        # Corrupt routes.json -> GET degrades (status=invalid, writable=False), POST 409
        routes_path = self.root / ".teamcraft" / "routes.json"
        routes_path.write_text("{corrupt-json-with-secret-sk-1234567890abcdef", encoding="utf-8")
        g_bad = self.client.get(cat_url, headers=self._auth_headers())
        self.assertEqual(g_bad.status_code, 200)
        self.assertEqual(g_bad.json()["status"], "invalid")
        self.assertEqual(g_bad.json()["error_code"], CATALOG_SOURCE_INVALID)
        self.assertIs(g_bad.json()["writable"], False)
        self.assertNotIn("corrupt-json", g_bad.text)
        self.assertNotIn(str(self.root), g_bad.text)

        p_bad = self.client.post(
            cat_url,
            headers=self._write_headers(idem="overwrite-corrupt"),
            json={
                "action": "upsert",
                "expected_revision": g_bad.json()["revision"],
                "entry": {
                    "harness": "opencode",
                    "provider": "razer",
                    "model": "m1",
                    "locality": "local",
                    "assurance": 1,
                    "cost_rank": 1,
                },
            },
        )
        self.assertEqual(p_bad.status_code, 409)
        self.assertEqual(p_bad.json()["code"], CATALOG_SOURCE_INVALID)
        routes_path.unlink()

        # Corrupt role_presets.json -> GET degrades, default visible, effective=None, POST 409
        pre_path = self.root / ".teamcraft" / "role_presets.json"
        pre_path.write_text('{"schema_version": 1, "roles": {"ceo": "bad"}}', encoding="utf-8")
        gp_bad = self.client.get(pre_url, headers=self._auth_headers())
        self.assertEqual(gp_bad.status_code, 200)
        self.assertEqual(gp_bad.json()["status"], "invalid")
        self.assertEqual(gp_bad.json()["error_code"], PRESET_SOURCE_INVALID)
        self.assertIs(gp_bad.json()["writable"], False)
        self.assertTrue(all(i["effective"] is None for i in gp_bad.json()["items"]))
        self.assertTrue(all(i["default"] is not None for i in gp_bad.json()["items"]))
        pre_path.unlink()

        # API-23: Symlink target (including dangling) rejected
        outside = self.root / "outside.json"
        routes_path.symlink_to(outside)
        g_sym = self.client.get(cat_url, headers=self._auth_headers())
        self.assertEqual(g_sym.json()["status"], "invalid")
        self.assertIs(g_sym.json()["writable"], False)
        with self.assertRaises(ValidationError):
            role_presets.write_catalog(
                self.root,
                [{"harness": "opencode", "provider": "razer", "model": "m1",
                  "locality": "local", "assurance": 1, "cost_rank": 1}],
            )
        self.assertFalse(outside.exists())
        routes_path.unlink()

        # API-24: Failure before os.replace leaves original intact and cleans temp file
        role_presets.write_role_presets(self.root, {})
        orig_bytes = pre_path.read_bytes()
        with mock.patch("teamcraft.role_presets.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(Exception):
                role_presets.write_role_presets(
                    self.root,
                    {"cto": {"harness": "codex", "provider": "openai", "model": "m2", "reasoning_effort": "high"}},
                )
        self.assertEqual(pre_path.read_bytes(), orig_bytes)
        leftover_tmps = list((self.root / ".teamcraft").glob("*.tmp.*"))
        self.assertEqual(leftover_tmps, [])

    # -- API-26 & API-27: Probe correlation & local candidate discovery -------

    def test_api26_27_probe_correlation_and_local_discovery(self) -> None:
        role_presets.write_catalog(
            self.root,
            [
                {"harness": "opencode", "provider": "omlx", "model": "qwen-healthy",
                 "locality": "local", "assurance": 1, "cost_rank": 1},
                {"harness": "opencode", "provider": "expiredp", "model": "qwen-exp",
                 "locality": "local", "assurance": 1, "cost_rank": 2},
                {"harness": "codex", "provider": "openai", "model": "gpt-6.3-astra",
                 "locality": "cloud", "assurance": 3, "cost_rank": 3},
                {"harness": "agy", "provider": "google", "model": "gemini-4-neon-high",
                 "locality": "cloud", "assurance": 2, "cost_rank": 4},
            ],
        )
        with contextlib.closing(storage.connect(self.db_path)) as conn:
            with storage.transaction(conn):
                providers.record_capability_probe(
                    conn, self.project_id, _make_harness_snapshot("opencode", ttl_seconds=200)
                )
                providers.record_capability_probe(
                    conn,
                    self.project_id,
                    _make_local_provider_snapshot(
                        "omlx",
                        ("qwen-healthy", "qwen-discoverable"),
                        ttl_seconds=120,
                        source="http://127.0.0.1:8000/v1/models",
                    ),
                )
                # Inference snapshot must NOT appear in discovered candidates
                providers.record_capability_probe(
                    conn,
                    self.project_id,
                    _make_local_provider_snapshot(
                        "omlx-inference",
                        ("qwen-inf-only",),
                        ttl_seconds=120,
                        provider_kind="omlx",
                        catalog_disc="unknown",
                    ),
                )
                # Expired provider
                providers.record_capability_probe(
                    conn,
                    self.project_id,
                    _make_local_provider_snapshot(
                        "expiredp",
                        ("qwen-exp",),
                        observed_at=FIXED_NOW - timedelta(seconds=500),
                        ttl_seconds=300,
                    ),
                )
                # Valid cloud attestation for codex/openai
                providers.record_capability_probe(
                    conn, self.project_id, _make_harness_snapshot("codex", ttl_seconds=250)
                )
                providers.record_capability_probe(
                    conn,
                    self.project_id,
                    _make_cloud_attestation_snapshot("codex", "openai", "gpt-6.3-astra", ttl_seconds=180),
                )

        r = self.client.get(
            f"/api/v1/projects/{self.project_id}/model-catalog",
            headers=self._auth_headers(),
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["probe_source_status"], "available")
        by_model = {item["model"]: item for item in data["items"]}

        self.assertEqual(by_model["qwen-healthy"]["probe_status"], "healthy")
        self.assertEqual(by_model["qwen-healthy"]["ttl_remaining_s"], 120)
        self.assertEqual(by_model["qwen-exp"]["probe_status"], "expired")
        self.assertEqual(by_model["qwen-exp"]["ttl_remaining_s"], 0)
        self.assertEqual(by_model["gpt-6.3-astra"]["probe_status"], "healthy")
        self.assertEqual(by_model["gpt-6.3-astra"]["ttl_remaining_s"], 180)
        self.assertEqual(by_model["gemini-4-neon-high"]["probe_status"], "unprobed")
        self.assertIsNone(by_model["gemini-4-neon-high"]["ttl_remaining_s"])

        # Discovered local candidates: only qwen-discoverable, NO URL/source leaked
        discovered = data["discovered_local_candidates"]
        self.assertEqual(len(discovered), 1)
        cand = discovered[0]
        self.assertEqual(
            set(cand.keys()),
            {"harness", "provider", "model", "locality", "ttl_remaining_s", "importable"},
        )
        self.assertEqual(cand["model"], "qwen-discoverable")
        self.assertIs(cand["importable"], True)
        self.assertNotIn("127.0.0.1", r.text)
        self.assertNotIn("harness_ledger", r.text)

    # -- API-29 & API-30: 404/503, no side effects on Attempts/Events ---------

    def test_api29_30_not_found_and_no_runtime_mutation(self) -> None:
        r404 = self.client.get(
            "/api/v1/projects/nonexistent-project-id/model-catalog",
            headers=self._auth_headers(),
        )
        self.assertEqual(r404.status_code, 404)

        with contextlib.closing(storage.connect(self.db_path)) as conn:
            events_before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.client.get(
            f"/api/v1/projects/{self.project_id}/model-catalog",
            headers=self._auth_headers(),
        )
        self.client.get(
            f"/api/v1/projects/{self.project_id}/role-presets",
            headers=self._auth_headers(),
        )
        with contextlib.closing(storage.connect(self.db_path)) as conn:
            events_after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(events_before, events_after)

    # -- QueryService.project_roster configured_model_source & locality -------

    def test_project_roster_configured_model_source_and_frozen_locality(self) -> None:
        with contextlib.closing(storage.connect(self.db_path)) as conn:
            with storage.transaction(conn):
                conn.execute(
                    "INSERT INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                    " VALUES (1, 'team-1', ?, '{}', 1000)",
                    (str(self.root),),
                )
                task = domain.create_task(conn, self.project_id, "Phase 3 task", description="desc")
                task = domain.apply_task_event(conn, task.id, "dependencies_satisfied", expected_version=task.version)
                attempt = domain.create_attempt(conn, task.id, expected_version=task.version)
                events.append_event_idempotent(
                    conn,
                    "route.decided",
                    project_id=self.project_id,
                    task_id=task.id,
                    attempt_id=attempt.id,
                    payload_json=json.dumps({
                        "attempt_id": attempt.id,
                        "catalog_digest": "a" * 64,
                        "locality": "local",
                    }),
                    event_id="evt-route-loc-1",
                )
                conn.execute(
                    "INSERT INTO members ("
                    " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                    " opencode_config_content, direction, start_timeout_ms, phase,"
                    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                    " session_id, created_at, updated_at"
                    ") VALUES ('dev1', 'developer', 'impl', 'codex', 'task', '[]', 0, ?, NULL,"
                    " 'p1', 't1', NULL, '[\"--model\", \"gpt-6.3-astra\"]', NULL, 'right', 15000,"
                    " 'active', 1, 'working', NULL, ?, ?, NULL, 1000, 1000)",
                    (str(self.root), task.id, attempt.id),
                )

        roster = self.qs.project_roster(self.project_id)
        self.assertEqual(len(roster["items"]), 1)
        m = roster["items"][0]
        self.assertEqual(m["configured_model"], "gpt-6.3-astra")
        self.assertEqual(m["configured_model_source"], "launch_config")
        self.assertEqual(m["locality"], "local")

    def test_role_presets_and_catalog_fifo_rejected_without_blocking(self) -> None:
        import os
        import time

        if not hasattr(os, "mkfifo"):
            self.skipTest("mkfifo unavailable on this platform")
        with tempfile.TemporaryDirectory(prefix="tc-fifo-") as tmp:
            tc_dir = Path(tmp) / ".teamcraft"
            tc_dir.mkdir(parents=True, exist_ok=True)
            for fname, reader in (
                (role_presets.PRESETS_FILENAME, role_presets.read_role_preset_state),
                (role_presets.CATALOG_FILENAME, role_presets.read_catalog_state),
            ):
                fifo_path = tc_dir / fname
                os.mkfifo(fifo_path)
                started = time.monotonic()
                with self.assertRaises(ValidationError):
                    reader(tmp)
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 2.0, f"{fname} FIFO read blocked for {elapsed:.2f}s")
                fifo_path.unlink()


if __name__ == "__main__":
    unittest.main()
