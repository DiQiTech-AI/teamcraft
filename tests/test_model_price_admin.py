"""Service & atomic-IO tests for per-project model price administration.

Exercises :mod:`teamcraft.model_prices` and
:class:`teamcraft.api.model_prices.ModelPricesService` against temporary
SQLite databases and temporary project roots only (never the live store).
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teamcraft import domain, fresh_start, model_prices, storage, usage
from teamcraft.api.errors import ApiError
from teamcraft.api.model_prices import (
    IDEMPOTENCY_CONFLICT,
    PRICE_REGISTERED_OVERRIDE,
    PRICE_REVISION_CONFLICT,
    PRICE_SOURCE_INVALID,
    ModelPricesService,
)
from teamcraft.api.query import _project_usage_view
from teamcraft.errors import ValidationError
from teamcraft.query import QueryService

STAMP = "2026-12-20T10:00:00+00:00"


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class ModelPriceAdminServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-price-admin-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock(datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc))
        self.repo = os.path.join(self.root, "project-repo")
        os.makedirs(self.repo, exist_ok=True)
        self.project = domain.create_project(
            self.conn, "price-admin-test", self.repo, clock=self.clock
        )
        self.query_service = QueryService(self.db_path)
        self.service = ModelPricesService(self.query_service)

    def _usage_view(self) -> dict:
        return _project_usage_view(
            self.query_service,
            self.project.id,
            role=None,
            locality=None,
            precision=None,
            since=None,
            until=None,
            limit=200,
            offset=0,
        )

    def test_list_groups_aliases_used_flag_and_stable_revision(self) -> None:
        usage.record_usage(
            self.conn,
            self.project.id,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="agy",
                model="gemini-4-neon-medium",
                locality="cloud",
                input_tokens=1_000_000,
                output_tokens=100_000,
                cache_tokens=0,
                total_tokens=1_100_000,
                recorded_at=STAMP,
            ),
        )
        res1 = self.service.list_model_prices(self.project.id)
        self.assertEqual(res1["project_id"], self.project.id)
        self.assertEqual(res1["currency"], "USD")
        self.assertEqual(res1["rates_unit"], "microunits_per_million_tokens")
        self.assertEqual(res1["unit_label"], "USD per 1M tokens")
        self.assertIs(res1["estimated"], True)
        self.assertEqual(res1["pricing_status"], "available")
        self.assertTrue(res1["revision"].startswith("sha256:"))
        self.assertFalse(model_prices.override_path(self.repo).exists())

        by_model = {item["model"]: item for item in res1["items"]}
        neon = by_model["gemini-4-neon"]
        self.assertIn("gemini-4-neon-medium", neon["aliases"])
        self.assertIs(neon["used"], True)
        self.assertEqual(neon["source"], "default")
        self.assertEqual(neon["price_version"], model_prices.DEFAULT_PRICE_VERSION)
        self.assertEqual(
            neon["rates_default"],
            {"input": 3_000_000, "output": 15_000_000, "cache": 150_000},
        )
        self.assertEqual(neon["rates_effective"], neon["rates_default"])
        self.assertIsNone(neon["rates_override"])
        self.assertIs(neon["editable"], True)
        self.assertIs(neon["can_reset_default"], False)

        # Adding more usage tokens must NOT change revision.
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
                input_tokens=500_000,
                output_tokens=50_000,
                cache_tokens=0,
                total_tokens=550_000,
                recorded_at="2026-12-20T10:01:00+00:00",
            ),
        )
        res2 = self.service.list_model_prices(self.project.id)
        self.assertEqual(res1["revision"], res2["revision"])

    def test_set_expands_aliases_updates_estimates_preserves_exact_cost_and_resets(
        self,
    ) -> None:
        # Local Qwen record (default: 1M*60k + 100k*360k = 96_000)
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
        # Cloud record with an exact provider bill — must NEVER be altered.
        usage.record_usage(
            self.conn,
            self.project.id,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="codex",
                model="gpt-6.3-astra",
                locality="cloud",
                input_tokens=1_000_000,
                output_tokens=100_000,
                cache_tokens=0,
                total_tokens=1_100_000,
                cost_microunits=12_345_678,
                currency="USD",
                recorded_at="2026-12-20T10:01:00+00:00",
            ),
        )

        before_usage = self._usage_view()
        self.assertEqual(
            before_usage["savings"]["avoided_cloud_cost_microunits"], 96_000
        )

        listing = self.service.list_model_prices(self.project.id)
        rev0 = listing["revision"]

        # Set Qwen via an alias -> affects canonical + all aliases.
        res, replayed = self.service.apply_action(
            self.project.id,
            {
                "action": "set",
                "model": "qwen4/Qwen4-35B-A3B",
                "expected_revision": rev0,
                "rates": {"input": 120_000, "output": 720_000, "cache": 6_000},
            },
            idempotency_key="set-qwen-1",
        )
        self.assertFalse(replayed)
        self.assertEqual(res["model"], "Qwen4-35B-A3B")
        self.assertIn("Qwen4-35B-A3B", res["affected_models"])
        self.assertIn("qwen4/Qwen4-35B-A3B", res["affected_models"])
        self.assertIn("Qwen4-35B-A3B-oQ8e-mtp", res["affected_models"])
        self.assertNotEqual(res["revision"], rev0)

        # File exists, no temp files left behind, valid schema.
        ov_path = model_prices.override_path(self.repo)
        self.assertTrue(ov_path.is_file())
        leftovers = [
            p.name for p in ov_path.parent.iterdir() if ".tmp." in p.name
        ]
        self.assertEqual(leftovers, [])
        doc = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertEqual(doc["models"]["Qwen4-35B-A3B"]["input"], 120_000)
        self.assertEqual(doc["models"]["qwen4/Qwen4-35B-A3B"]["output"], 720_000)

        # Usage estimate immediately reflects the new Qwen rate (192_000).
        after_usage = self._usage_view()
        self.assertEqual(
            after_usage["savings"]["avoided_cloud_cost_microunits"], 192_000
        )
        # Exact provider bill is completely untouched.
        exact_rows = [
            row for row in after_usage["items"] if row["model"] == "gpt-6.3-astra"
        ]
        self.assertEqual(len(exact_rows), 1)
        self.assertEqual(
            exact_rows[0]["quantities"]["cost_microunits"]["value"], 12_345_678
        )

        # Setting another model preserves Qwen override.
        res2, _ = self.service.apply_action(
            self.project.id,
            {
                "action": "set",
                "model": "gpt-6.3-astra",
                "expected_revision": res["revision"],
                "rates": {"input": 7_500_000, "output": 38_000_000, "cache": 0},
            },
            idempotency_key="set-astra-1",
        )
        doc2 = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertIn("Qwen4-35B-A3B", doc2["models"])
        self.assertEqual(doc2["models"]["gpt-6.3-astra"]["cache"], 0)

        # Reset Qwen -> restores default estimate (96_000) while keeping astra.
        res3, _ = self.service.apply_action(
            self.project.id,
            {
                "action": "reset_default",
                "model": "Qwen4-35B-A3B",
                "expected_revision": res2["revision"],
            },
            idempotency_key="reset-qwen-1",
        )
        self.assertNotEqual(res3["revision"], res2["revision"])
        restored_usage = self._usage_view()
        self.assertEqual(
            restored_usage["savings"]["avoided_cloud_cost_microunits"], 96_000
        )
        doc3 = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertNotIn("Qwen4-35B-A3B", doc3["models"])
        self.assertIn("gpt-6.3-astra", doc3["models"])

        # clear_adjustment works as synonym for reset_default.
        res4, _ = self.service.apply_action(
            self.project.id,
            {
                "action": "clear_adjustment",
                "model": "gpt-6.3-astra",
                "expected_revision": res3["revision"],
            },
            idempotency_key="clear-astra-1",
        )
        doc4 = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertEqual(doc4["models"], {})
        self.assertNotEqual(res4["revision"], res3["revision"])

    def test_validation_conflicts_registered_override_and_corrupt_file(self) -> None:
        listing = self.service.list_model_prices(self.project.id)
        rev = listing["revision"]

        bad_payloads = [
            {"action": "delete", "model": "gpt-6.3-astra", "expected_revision": rev},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": None, "output": None, "cache": None}},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": -1, "output": 0, "cache": 0}},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": True, "output": 0, "cache": 0}},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": 1.5, "output": 0, "cache": 0}},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": 10**12 + 1, "output": 0, "cache": 0}},
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": 1, "output": 2}},  # missing cache
            {"action": "set", "model": "gpt-6.3-astra", "expected_revision": rev,
             "rates": {"input": 1, "output": 2, "cache": 3}, "extra": 1},
            {"action": "set", "model": "../escape", "expected_revision": rev,
             "rates": {"input": 1, "output": 2, "cache": 3}},
            {"action": "set", "model": "sk-1234567890abcdef1234567890",
             "expected_revision": rev,
             "rates": {"input": 1, "output": 2, "cache": 3}},
            {"action": "reset_default", "model": "gpt-6.3-astra",
             "expected_revision": rev,
             "rates": {"input": 1, "output": 2, "cache": 3}},
        ]
        for idx, body in enumerate(bad_payloads):
            with self.subTest(idx=idx):
                with self.assertRaises(ApiError) as ctx:
                    self.service.apply_action(
                        self.project.id, body, idempotency_key=f"bad-{idx}"
                    )
                self.assertEqual(ctx.exception.status_code, 422)

        # Missing Idempotency-Key -> 422
        with self.assertRaises(ApiError) as ctx:
            self.service.apply_action(
                self.project.id,
                {"action": "set", "model": "gpt-6.3-astra",
                 "expected_revision": rev,
                 "rates": {"input": 1, "output": 2, "cache": 3}},
                idempotency_key="   ",
            )
        self.assertEqual(ctx.exception.status_code, 422)

        # Wrong expected_revision -> 409 PRICE_REVISION_CONFLICT
        with self.assertRaises(ApiError) as ctx:
            self.service.apply_action(
                self.project.id,
                {"action": "set", "model": "gpt-6.3-astra",
                 "expected_revision": "sha256:" + "0" * 64,
                 "rates": {"input": 1, "output": 2, "cache": 3}},
                idempotency_key="stale-1",
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, PRICE_REVISION_CONFLICT)

        # Idempotent replay + conflict on same key with different payload
        ok_res, replayed = self.service.apply_action(
            self.project.id,
            {"action": "set", "model": "gpt-6.3-astra",
             "expected_revision": rev,
             "rates": {"input": 7_000_000, "output": None, "cache": 0}},
            idempotency_key="idem-same",
        )
        self.assertFalse(replayed)
        replay_res, replayed2 = self.service.apply_action(
            self.project.id,
            {"action": "set", "model": "gpt-6.3-astra",
             "expected_revision": rev,
             "rates": {"input": 7_000_000, "output": None, "cache": 0}},
            idempotency_key="idem-same",
        )
        self.assertTrue(replayed2)
        self.assertEqual(replay_res["revision"], ok_res["revision"])
        with self.assertRaises(ApiError) as ctx:
            self.service.apply_action(
                self.project.id,
                {"action": "set", "model": "gpt-6.3-astra",
                 "expected_revision": rev,
                 "rates": {"input": 9_000_000, "output": None, "cache": 0}},
                idempotency_key="idem-same",
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, IDEMPOTENCY_CONFLICT)

        # Registered PriceSnapshot makes group read-only -> 409 PRICE_REGISTERED_OVERRIDE
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon-medium",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 2_500_000, "output": 12_000_000, "cache": 100_000},
                source="provider_pricing_page",
                observed_at=STAMP,
            ),
        )
        after_reg = self.service.list_model_prices(self.project.id)
        neon = next(i for i in after_reg["items"] if i["model"] == "gemini-4-neon")
        self.assertEqual(neon["source"], "registered")
        self.assertIs(neon["editable"], False)
        self.assertIs(neon["can_reset_default"], False)
        self.assertEqual(neon["reason"], "registered_price_snapshot")
        with self.assertRaises(ApiError) as ctx:
            self.service.apply_action(
                self.project.id,
                {"action": "set", "model": "gemini-4-neon",
                 "expected_revision": after_reg["revision"],
                 "rates": {"input": 1, "output": 2, "cache": 3}},
                idempotency_key="reg-blocked",
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, PRICE_REGISTERED_OVERRIDE)

        # Corrupt override file -> GET unavailable, POST 409 PRICE_SOURCE_INVALID
        ov_path = model_prices.override_path(self.repo)
        ov_path.write_text("{corrupt-secret-marker", encoding="utf-8")
        corrupt_get = self.service.list_model_prices(self.project.id)
        self.assertEqual(corrupt_get["pricing_status"], "unavailable")
        self.assertEqual(corrupt_get["items"], [])
        self.assertEqual(corrupt_get["total"], 0)
        self.assertEqual(corrupt_get["error_code"], PRICE_SOURCE_INVALID)
        self.assertNotIn("corrupt-secret-marker", json.dumps(corrupt_get))
        with self.assertRaises(ApiError) as ctx:
            self.service.apply_action(
                self.project.id,
                {"action": "set", "model": "gpt-6.3-astra",
                 "expected_revision": corrupt_get["revision"],
                 "rates": {"input": 1, "output": 2, "cache": 3}},
                idempotency_key="corrupt-blocked",
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, PRICE_SOURCE_INVALID)

    def test_symlink_oversized_duplicate_keys_and_temp_cleanup(self) -> None:
        outside = Path(self.root) / "outside.json"
        outside.write_text('{"models": {}}', encoding="utf-8")

        # Symlink target file rejected on read & write
        tc_dir = Path(self.repo) / ".teamcraft"
        tc_dir.mkdir(parents=True, exist_ok=True)
        link_file = tc_dir / "model_prices.json"
        link_file.symlink_to(outside)
        with self.assertRaises(ValidationError):
            model_prices.load_project_price_overrides(self.repo)
        with self.assertRaises(ValidationError):
            model_prices.write_project_price_overrides(
                self.repo, {"gpt-6.3-astra": {"input": 1, "output": 2, "cache": 3}}
            )
        link_file.unlink()

        # Symlink .teamcraft directory rejected on read & write
        shutil.rmtree(tc_dir)
        outside_dir = Path(self.root) / "outside-dir"
        outside_dir.mkdir(parents=True, exist_ok=True)
        tc_dir.symlink_to(outside_dir)
        with self.assertRaises(ValidationError):
            model_prices.load_project_price_overrides(self.repo)
        with self.assertRaises(ValidationError):
            model_prices.write_project_price_overrides(
                self.repo, {"gpt-6.3-astra": {"input": 1, "output": 2, "cache": 3}}
            )
        tc_dir.unlink()
        tc_dir.mkdir(parents=True, exist_ok=True)

        # Oversized file (> 1 MiB) rejected
        (tc_dir / "model_prices.json").write_bytes(b" " * (model_prices.OVERRIDE_MAX_BYTES + 1))
        with self.assertRaises(ValidationError):
            model_prices.load_project_price_overrides(self.repo)

        # Duplicate JSON keys rejected
        (tc_dir / "model_prices.json").write_text(
            '{"models": {"m1": {"input": 1}, "m1": {"input": 2}}}',
            encoding="utf-8",
        )
        with self.assertRaises(ValidationError):
            model_prices.load_project_price_overrides(self.repo)
        (tc_dir / "model_prices.json").unlink()

        # Temp file cleaned up if os.replace fails
        with mock.patch("teamcraft.model_prices.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ValidationError):
                model_prices.write_project_price_overrides(
                    self.repo, {"gpt-6.3-astra": {"input": 1, "output": 2, "cache": 3}}
                )
        leftovers = [p.name for p in tc_dir.iterdir() if ".tmp." in p.name]
        self.assertEqual(leftovers, [])

    def test_registered_alias_divergence_fail_closed_and_uniform_consensus(
        self,
    ) -> None:
        # 1. Single registered alias -> displays normally, read-only.
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon-medium",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 2_500_000, "output": 12_000_000, "cache": 100_000},
                source="provider_pricing_page",
                observed_at=STAMP,
            ),
        )
        res_single = self.service.list_model_prices(self.project.id)
        neon_single = next(
            i for i in res_single["items"] if i["model"] == "gemini-4-neon"
        )
        self.assertEqual(neon_single["source"], "registered")
        self.assertEqual(
            neon_single["rates_effective"],
            {"input": 2_500_000, "output": 12_000_000, "cache": 100_000},
        )
        self.assertEqual(neon_single["price_version"], "reg-2026-12")
        self.assertEqual(neon_single["observed_at"], STAMP)
        self.assertIs(neon_single["editable"], False)
        self.assertIs(neon_single["can_reset_default"], False)
        self.assertEqual(neon_single["reason"], "registered_price_snapshot")

        # 2. Second alias in same group with identical rates & version -> uniform consensus.
        later_stamp = "2026-12-20T10:05:00+00:00"
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon-high",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 2_500_000, "output": 12_000_000, "cache": 100_000},
                source="provider_pricing_page",
                observed_at=later_stamp,
            ),
        )
        res_uniform = self.service.list_model_prices(self.project.id)
        neon_uniform = next(
            i for i in res_uniform["items"] if i["model"] == "gemini-4-neon"
        )
        self.assertEqual(neon_uniform["source"], "registered")
        self.assertEqual(
            neon_uniform["rates_effective"],
            {"input": 2_500_000, "output": 12_000_000, "cache": 100_000},
        )
        self.assertEqual(neon_uniform["price_version"], "reg-2026-12")
        self.assertEqual(neon_uniform["observed_at"], later_stamp)
        self.assertIs(neon_uniform["editable"], False)
        self.assertIs(neon_uniform["can_reset_default"], False)
        self.assertEqual(neon_uniform["reason"], "registered_price_snapshot")

        # 3. Divergent rates across aliases in same group -> fail-closed (no misleading rate).
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gemini-4-neon",
                currency="USD",
                price_version="reg-2026-12",
                rates={"input": 4_000_000, "output": 18_000_000, "cache": 200_000},
                source="provider_pricing_page",
                observed_at="2026-12-20T10:10:00+00:00",
            ),
        )
        res_div = self.service.list_model_prices(self.project.id)
        neon_div = next(
            i for i in res_div["items"] if i["model"] == "gemini-4-neon"
        )
        self.assertEqual(neon_div["source"], "registered")
        self.assertIsNone(neon_div["rates_effective"])
        self.assertIsNone(neon_div["price_version"])
        self.assertIsNone(neon_div["observed_at"])
        self.assertIs(neon_div["editable"], False)
        self.assertIs(neon_div["can_reset_default"], False)
        self.assertEqual(neon_div["reason"], "registered_alias_rates_differ")

        # Writes remain blocked with 409 PRICE_REGISTERED_OVERRIDE.
        for action_body in (
            {
                "action": "set",
                "model": "gemini-4-neon",
                "expected_revision": res_div["revision"],
                "rates": {"input": 1, "output": 2, "cache": 3},
            },
            {
                "action": "reset_default",
                "model": "gemini-4-neon",
                "expected_revision": res_div["revision"],
            },
        ):
            with self.assertRaises(ApiError) as ctx:
                self.service.apply_action(
                    self.project.id,
                    action_body,
                    idempotency_key=f"div-{action_body['action']}",
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, PRICE_REGISTERED_OVERRIDE)

        # 4. Same rates but differing price_version across aliases -> also fail-closed.
        usage.record_price_snapshot(
            self.conn,
            self.project.id,
            usage.PriceSnapshot(
                model="gpt-6.3-astra",
                currency="USD",
                price_version="reg-v1",
                rates={"input": 7_500_000, "output": 38_000_000, "cache": 350_000},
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
                price_version="reg-v2",
                rates={"input": 7_500_000, "output": 38_000_000, "cache": 350_000},
                source="provider_pricing_page",
                observed_at=later_stamp,
            ),
        )
        res_ver = self.service.list_model_prices(self.project.id)
        astra = next(
            i for i in res_ver["items"] if i["model"] == "gpt-6.3-astra"
        )
        self.assertEqual(astra["source"], "registered")
        self.assertIsNone(astra["rates_effective"])
        self.assertIsNone(astra["price_version"])
        self.assertIsNone(astra["observed_at"])
        self.assertIs(astra["editable"], False)
        self.assertIs(astra["can_reset_default"], False)
        self.assertEqual(astra["reason"], "registered_alias_rates_differ")


if __name__ == "__main__":
    unittest.main()
