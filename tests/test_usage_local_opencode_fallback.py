"""Tests for opencode.json loopback local provider locality fallback & savings calculation."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from teamcraft import domain, events, query, storage, usage
from teamcraft.api.query import _project_usage_view


class LocalOpenCodeLocalityFallbackTests(unittest.TestCase):
    def _seed_usage_project(
        self,
        root: Path,
        *,
        opencode_json: dict | None = None,
        routes_json: list[dict] | None = None,
        provider: str = "omlx",
        model: str = "Qwen4-35B-A3B-oQ8e-mtp",
    ) -> tuple[Path, str]:
        db_path = root / ".teamcraft" / "teamcraft.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if opencode_json is not None:
            (root / "opencode.json").write_text(
                json.dumps(opencode_json), encoding="utf-8"
            )
        if routes_json is not None:
            (root / ".teamcraft" / "routes.json").write_text(
                json.dumps(routes_json), encoding="utf-8"
            )
        storage.migrate_to_head(db_path)
        conn = storage.connect(db_path)
        try:
            proj = domain.create_project(conn, "LocalOcProj", str(root))
            now_iso = datetime.now(timezone.utc).isoformat()

            # 1. Local OpenCode worker attempt (sealed exact ledger, locality=None)
            t_local = domain.create_task(conn, proj.id, "Local QA")
            domain.recompute_ready(conn, proj.id)
            t_local = domain.get_task(conn, t_local.id)
            a_local = domain.create_attempt(conn, t_local.id, expected_version=t_local.version)
            a_local = domain.transition_attempt(conn, a_local.id, "start")
            a_local = domain.transition_attempt(conn, a_local.id, "activated")
            a_local = domain.transition_attempt(conn, a_local.id, "finish")

            # 2. Cloud agy worker attempt (sealed exact ledger, locality=None)
            t_cloud = domain.create_task(conn, proj.id, "Cloud Dev")
            domain.recompute_ready(conn, proj.id)
            t_cloud = domain.get_task(conn, t_cloud.id)
            a_cloud = domain.create_attempt(conn, t_cloud.id, expected_version=t_cloud.version)
            a_cloud = domain.transition_attempt(conn, a_cloud.id, "start")
            a_cloud = domain.transition_attempt(conn, a_cloud.id, "activated")
            a_cloud = domain.transition_attempt(conn, a_cloud.id, "finish")

            with storage.transaction(conn):
                for att, task, harness, prov, mdl, inp, outp, cache in (
                    (a_local, t_local, "opencode", provider, model, 8_000_000, 200_000, 7_000_000),
                    (a_cloud, t_cloud, "agy", "google", "gemini-4-neon-medium", 100_000, 20_000, 50_000),
                ):
                    rec = usage.UsageRecord(
                        role="worker",
                        source=usage.HARNESS_SESSION_LEDGER_SOURCE,
                        precision="exact",
                        harness=harness,
                        provider=prov,
                        model=mdl,
                        locality=None,
                        input_tokens=inp,
                        output_tokens=outp,
                        total_tokens=inp + outp,
                        cache_tokens=cache,
                        response_count=10,
                        wake_count=None,
                        elapsed_ms=None,
                        cost_microunits=None,
                        currency=None,
                        price_version=None,
                        task_id=task.id,
                        attempt_id=att.id,
                        recorded_at=now_iso,
                    )
                    usage.record_usage(conn, proj.id, rec)
                    bind_ev = events.append_event(
                        conn,
                        "usage.session_binding",
                        project_id=proj.id,
                        task_id=task.id,
                        attempt_id=att.id,
                        payload_json=json.dumps({
                            "schema_version": 1,
                            "attempt_id": att.id,
                            "harness": harness,
                            "native_session_id": f"sess-{att.id[:8]}",
                            "ledger_ref": {"path": "/tmp/ledger", "digest": "a" * 64},
                            "collected_at": now_iso,
                        }),
                    )
                    events.append_event(
                        conn,
                        "usage.collection_finalized",
                        project_id=proj.id,
                        task_id=task.id,
                        attempt_id=att.id,
                        payload_json=json.dumps({
                            "schema_version": 1,
                            "attempt_id": att.id,
                            "harness": harness,
                            "native_session_id": f"sess-{att.id[:8]}",
                            "status": "exact",
                            "reason_code": "collected",
                            "binding_event_id": bind_ev.event_id,
                            "ledger_digest": "a" * 64,
                            "usage_id": rec.usage_id,
                        }),
                    )
            return db_path, proj.id
        finally:
            conn.close()

    def test_loopback_opencode_json_classifies_local_and_computes_savings_without_routes_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-oc-local-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id = self._seed_usage_project(
                root,
                opencode_json={
                    "provider": {
                        "omlx": {
                            "options": {"baseURL": "http://127.0.0.1:8000/v1"},
                        }
                    }
                },
            )
            svc = query.QueryService(db_path)
            raw = svc.get_project_usage(proj_id)
            self.assertIn("local", raw["breakdown"]["by_locality"])
            self.assertEqual(
                raw["breakdown"]["by_locality"]["local"]["dimensions"]["total_tokens"]["known_sum"],
                8_200_000,
            )
            self.assertIn("cloud", raw["breakdown"]["by_locality"])
            self.assertNotIn("unavailable", raw["breakdown"]["by_locality"])

            view = _project_usage_view(
                svc, proj_id, role=None, locality=None, precision=None,
                since=None, until=None, limit=None, offset=None,
            )
            savings = view["savings"]
            self.assertEqual(savings["local_tokens"]["known_sum"], 8_200_000)
            self.assertEqual(savings["cloud_tokens"]["known_sum"], 120_000)
            self.assertIsNotNone(savings["avoided_cloud_cost_microunits"])
            self.assertGreater(savings["avoided_cloud_cost_microunits"], 0)
            self.assertIsNotNone(savings["estimated_cloud_cost_microunits"])
            self.assertGreater(savings["estimated_cloud_cost_microunits"], 0)
            self.assertIsNotNone(savings["estimated_saved_ratio"])
            self.assertGreater(savings["estimated_saved_ratio"], 0.0)
            self.assertLess(savings["estimated_saved_ratio"], 1.0)

    def test_remote_opencode_base_url_is_not_classified_as_local(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-oc-remote-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id = self._seed_usage_project(
                root,
                opencode_json={
                    "provider": {
                        "custom_remote": {
                            "options": {"baseURL": "https://api.example.com/v1"},
                        }
                    }
                },
                provider="custom_remote",
                model="my-unknown-model",
            )
            raw = query.QueryService(db_path).get_project_usage(proj_id)
            self.assertNotIn("local", raw["breakdown"]["by_locality"])
            self.assertIn("unavailable", raw["breakdown"]["by_locality"])

    def test_explicit_routes_json_overrides_opencode_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-oc-override-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id = self._seed_usage_project(
                root,
                opencode_json={
                    "provider": {
                        "omlx": {
                            "options": {"baseURL": "http://127.0.0.1:8000/v1"},
                        }
                    }
                },
                routes_json=[
                    {
                        "harness": "opencode",
                        "provider": "omlx",
                        "model": "Qwen4-35B-A3B-oQ8e-mtp",
                        "locality": "cloud",
                        "assurance": 2,
                        "cost_rank": 1,
                    }
                ],
            )
            raw = query.QueryService(db_path).get_project_usage(proj_id)
            self.assertNotIn("local", raw["breakdown"]["by_locality"])
            self.assertEqual(
                raw["breakdown"]["by_locality"]["cloud"]["record_count"], 2
            )

    def test_estimate_cost_avoids_cache_double_charging_for_codex_and_opencode(self) -> None:
        from teamcraft import model_prices

        now_iso = datetime.now(timezone.utc).isoformat()
        defaults = model_prices.default_price_snapshots()

        # Codex: input_tokens (3_010_990) includes cache_tokens (2_929_412).
        # Uncached = 81_578 * 8M + cache 2_929_412 * 400k + out 8_150 * 40M
        # = 652_624M + 1_171_764.8M + 326_000M = 2_150_388.8M -> 2_150_389 microunits (~$2.15, not ~$25.59).
        codex_rec = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE, precision="exact",
            harness="codex", provider="openai", model="gpt-6.3-astra", locality="cloud",
            input_tokens=3_010_990, output_tokens=8_150, total_tokens=3_019_140,
            cache_tokens=2_929_412, response_count=59, wake_count=None, elapsed_ms=None,
            cost_microunits=None, currency=None, price_version=None,
            task_id="t1", attempt_id="a1", recorded_at=now_iso,
        )
        self.assertEqual(
            usage.estimate_cost_microunits(codex_rec, defaults["gpt-6.3-astra"]),
            2_150_389,
        )

        # OpenCode: input_tokens (3_152_914) includes cache_tokens (3_037_022).
        # Uncached = 115_892 * 60k + cache 3_037_022 * 3k + out 24_047 * 360k
        # = 6_953.52M + 9_111.066M + 8_656.92M = 24_721.506M -> 24_722 microunits.
        oc_rec = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE, precision="exact",
            harness="opencode", provider="omlx", model="Qwen4-35B-A3B-oQ8e-mtp", locality="local",
            input_tokens=3_152_914, output_tokens=24_047, total_tokens=3_176_961,
            cache_tokens=3_037_022, response_count=17, wake_count=None, elapsed_ms=None,
            cost_microunits=None, currency=None, price_version=None,
            task_id="t2", attempt_id="a2", recorded_at=now_iso,
        )
        self.assertEqual(
            usage.estimate_cost_microunits(oc_rec, defaults["Qwen4-35B-A3B-oQ8e-mtp"]),
            24_722,
        )

        # AGY: input_tokens (108_588) is uncached-only, cache_tokens (1_022_135) is separate.
        # 108_588 * 3M + 1_022_135 * 150k + 42_130 * 15M = 1_111_034.25M -> 1_111_035 microunits.
        agy_rec = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE, precision="exact",
            harness="agy", provider="google", model="gemini-4-neon-medium", locality="cloud",
            input_tokens=108_588, output_tokens=42_130, total_tokens=150_718,
            cache_tokens=1_022_135, response_count=17, wake_count=None, elapsed_ms=None,
            cost_microunits=None, currency=None, price_version=None,
            task_id="t3", attempt_id="a3", recorded_at=now_iso,
        )
        self.assertEqual(
            usage.estimate_cost_microunits(agy_rec, defaults["gemini-4-neon-medium"]),
            1_111_035,
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
