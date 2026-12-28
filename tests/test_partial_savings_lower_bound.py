"""Tests for Part B — additive partial lower-bound savings in API and unified Web Console UI.

Covers:
(a) Complete pricing: known_* matches complete values, unpriced_*_models == [].
(b) Partial local pricing (2 priced Qwen4-35B-A3B + 1 unpriced GLM-5.3-Flash + 1 unavailable):
    strict savings NULL; complete exact_savings.avoided_cloud_cost_microunits &
    estimated_saved_ratio NULL; known_avoided_cloud_cost_microunits equals exact sum of
    the 2 priced local records; known_estimated_cloud_cost_microunits equals cloud sum;
    known_estimated_saved_ratio equals accurate ratio; unpriced_local_models == ['GLM-5.3-Flash'].
(c) Zero priced local records (only unpriced local): known_avoided_cloud_cost_microunits is
    None (NEVER 0), known_estimated_saved_ratio is None, estimated is None when cloud absent.
(d) Multi-currency (USD + EUR on one side or across sides): known_* fails closed to None.
(e) Corrupt .teamcraft/model_prices.json: all known_* fail closed to None and
    unpriced_*_models == [].
(f) Exact local record with missing tokens alongside priced exact local record:
    complete avoided is None, known_avoided equals priced record cost.
(g) node --check teamcraft/api/web/app.js.
(h) Real Headless Chrome E2E test verifying Overview card & Usage savings panel render
    partial lower-bound avoided cost, partial ratio, coverage count, and unpriced model
    name ('GLM-5.3-Flash') without any console/page errors, AND complete pricing renders
    without partial label.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from fastapi.testclient import TestClient

from teamcraft import domain, fresh_start, storage, usage
from teamcraft.api import create_app
from teamcraft.api.query import (
    _estimate_usage_side,
    _exact_savings_estimate_dto,
    _usage_savings_dto,
)
from teamcraft.query import QueryService

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "teamcraft" / "api" / "web"
APP_JS_PATH = WEB_DIR / "app.js"


class _FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


def _snapshot(
    model: str,
    *,
    currency: str = "USD",
    input_rate: int | None = 1_000_000,
    output_rate: int | None = 2_000_000,
    cache_rate: int | None = 500_000,
    version: str = "v1",
) -> usage.PriceSnapshot:
    return usage.PriceSnapshot(
        model=model,
        currency=currency,
        price_version=version,
        rates={"input": input_rate, "output": output_rate, "cache": cache_rate},
        source="provider_pricing_page",
        observed_at="2026-12-20T00:00:00+00:00",
    )


def _record(
    *,
    locality: str,
    model: str | None,
    precision: str = "exact",
    input_tokens: int | None = 1_000_000,
    output_tokens: int | None = 500_000,
    cache_tokens: int | None = 0,
    total_tokens: int | None = None,
    harness: str = "opencode",
    recorded_at: str = "2026-12-28T09:00:00+00:00",
) -> usage.UsageRecord:
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    return usage.UsageRecord(
        role="worker",
        source="usage_api",
        precision=precision,
        harness=harness,
        model=model,
        locality=locality,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_tokens=cache_tokens,
        total_tokens=total_tokens,
        recorded_at=recorded_at,
    )


class PartialSavingsUnitTests(unittest.TestCase):
    def test_a_complete_pricing_known_matches_complete(self) -> None:
        snapshots = {
            "Qwen4-35B-A3B": _snapshot("Qwen4-35B-A3B", input_rate=100_000, output_rate=200_000, cache_rate=50_000),
            "claude-sonnet-5.5": _snapshot("claude-sonnet-5.5", input_rate=300_000, output_rate=600_000, cache_rate=100_000),
        }
        records = [
            _record(locality="local", model="Qwen4-35B-A3B", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0),
            _record(locality="cloud", model="claude-sonnet-5.5", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0),
        ]
        # local = 100_000 + 100_000 = 200_000; cloud = 300_000 + 300_000 = 600_000
        dto = _exact_savings_estimate_dto(records, snapshots, None)
        self.assertEqual(dto["avoided_cloud_cost_microunits"], 200_000)
        self.assertEqual(dto["estimated_cloud_cost_microunits"], 600_000)
        self.assertEqual(dto["estimated_saved_ratio"], 0.25)
        self.assertEqual(dto["known_avoided_cloud_cost_microunits"], 200_000)
        self.assertEqual(dto["known_estimated_cloud_cost_microunits"], 600_000)
        self.assertEqual(dto["known_currency"], "USD")
        self.assertEqual(dto["known_estimated_saved_ratio"], 0.25)
        self.assertEqual(dto["unpriced_local_models"], [])
        self.assertEqual(dto["unpriced_cloud_models"], [])
        self.assertIs(dto["estimated"], True)

    def test_b_partial_local_pricing_with_unpriced_and_unavailable(self) -> None:
        snapshots = {
            "Qwen4-35B-A3B": _snapshot("Qwen4-35B-A3B", input_rate=100_000, output_rate=200_000, cache_rate=50_000),
            "claude-sonnet-5.5": _snapshot("claude-sonnet-5.5", input_rate=300_000, output_rate=600_000, cache_rate=100_000),
        }
        # 2 priced Qwen4-35B-A3B (each 200_000 -> 400_000 total)
        # + 1 unpriced GLM-5.3-Flash + 1 unavailable local
        # + 1 priced cloud claude-sonnet-5.5 (600_000)
        records = [
            _record(locality="local", model="Qwen4-35B-A3B", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0, recorded_at="2026-12-28T09:00:01+00:00"),
            _record(locality="local", model="Qwen4-35B-A3B", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0, recorded_at="2026-12-28T09:00:02+00:00"),
            _record(locality="local", model="GLM-5.3-Flash", input_tokens=500_000, output_tokens=200_000, cache_tokens=0, recorded_at="2026-12-28T09:00:03+00:00"),
            _record(locality="local", model="Qwen4-35B-A3B", precision="unavailable", input_tokens=None, output_tokens=None, cache_tokens=None, total_tokens=None, recorded_at="2026-12-28T09:00:04+00:00"),
            _record(locality="cloud", model="claude-sonnet-5.5", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0, recorded_at="2026-12-28T09:00:05+00:00"),
        ]
        strict = _usage_savings_dto(records, snapshots, None)
        self.assertIsNone(strict["avoided_cloud_cost_microunits"])
        self.assertIsNone(strict["estimated_saved_ratio"])

        dto = _exact_savings_estimate_dto(records, snapshots, None)
        self.assertIsNone(dto["avoided_cloud_cost_microunits"])
        self.assertIsNone(dto["estimated_saved_ratio"])
        self.assertEqual(dto["estimated_cloud_cost_microunits"], 600_000)
        self.assertEqual(dto["known_avoided_cloud_cost_microunits"], 400_000)
        self.assertEqual(dto["known_estimated_cloud_cost_microunits"], 600_000)
        self.assertEqual(dto["known_currency"], "USD")
        self.assertEqual(dto["known_estimated_saved_ratio"], 0.4)
        self.assertEqual(dto["unpriced_local_models"], ["GLM-5.3-Flash"])
        self.assertEqual(dto["unpriced_cloud_models"], [])
        self.assertEqual(dto["coverage"]["local"]["priced_records"], 2)
        self.assertEqual(dto["coverage"]["local"]["exact_records"], 3)

    def test_c_zero_priced_local_records_never_zero_and_estimated_none_without_cloud(self) -> None:
        snapshots = {
            "Qwen4-35B-A3B": _snapshot("Qwen4-35B-A3B"),
        }
        records = [
            _record(locality="local", model="GLM-5.3-Flash"),
        ]
        dto = _exact_savings_estimate_dto(records, snapshots, None)
        self.assertIsNone(dto["avoided_cloud_cost_microunits"])
        self.assertIsNone(dto["estimated_cloud_cost_microunits"])
        self.assertIsNone(dto["estimated_saved_ratio"])
        self.assertIsNone(dto["estimated"])
        self.assertIsNone(dto["known_avoided_cloud_cost_microunits"])
        self.assertIsNone(dto["known_estimated_cloud_cost_microunits"])
        self.assertIsNone(dto["known_currency"])
        self.assertIsNone(dto["known_estimated_saved_ratio"])
        self.assertEqual(dto["unpriced_local_models"], ["GLM-5.3-Flash"])
        self.assertEqual(dto["unpriced_cloud_models"], [])

        side = _estimate_usage_side(records, snapshots, "exact local")
        self.assertEqual(side.priced_count, 0)
        self.assertIsNone(side.known_sum)
        self.assertIsNone(side.known_currency)
        self.assertEqual(side.unpriced_models, ["GLM-5.3-Flash"])

    def test_d_multi_currency_fails_closed_to_none(self) -> None:
        snapshots = {
            "local-usd": _snapshot("local-usd", currency="USD"),
            "local-eur": _snapshot("local-eur", currency="EUR"),
            "cloud-usd": _snapshot("cloud-usd", currency="USD"),
            "cloud-eur": _snapshot("cloud-eur", currency="EUR"),
        }
        # Multi-currency within local side
        within_side = [
            _record(locality="local", model="local-usd"),
            _record(locality="local", model="local-eur"),
            _record(locality="cloud", model="cloud-usd"),
        ]
        dto1 = _exact_savings_estimate_dto(within_side, snapshots, None)
        self.assertIsNone(dto1["known_avoided_cloud_cost_microunits"])
        self.assertEqual(dto1["known_estimated_cloud_cost_microunits"], 2_000_000)
        self.assertEqual(dto1["known_currency"], "USD")
        self.assertIsNone(dto1["known_estimated_saved_ratio"])

        # Multi-currency across local (USD) and cloud (EUR)
        across_sides = [
            _record(locality="local", model="local-usd"),
            _record(locality="cloud", model="cloud-eur"),
        ]
        dto2 = _exact_savings_estimate_dto(across_sides, snapshots, None)
        self.assertEqual(dto2["known_avoided_cloud_cost_microunits"], 2_000_000)
        self.assertEqual(dto2["known_estimated_cloud_cost_microunits"], 2_000_000)
        self.assertIsNone(dto2["known_currency"])
        self.assertIsNone(dto2["known_estimated_saved_ratio"])

    def test_f_exact_local_missing_tokens_alongside_priced_local(self) -> None:
        snapshots = {
            "Qwen4-35B-A3B": _snapshot("Qwen4-35B-A3B", input_rate=100_000, output_rate=200_000, cache_rate=50_000),
        }
        records = [
            _record(locality="local", model="Qwen4-35B-A3B", input_tokens=1_000_000, output_tokens=500_000, cache_tokens=0),
            _record(locality="local", model="Qwen4-35B-A3B", input_tokens=1_000_000, output_tokens=None, cache_tokens=None, total_tokens=None),
        ]
        dto = _exact_savings_estimate_dto(records, snapshots, None)
        self.assertIsNone(dto["avoided_cloud_cost_microunits"])
        self.assertIsNone(dto["estimated"])
        self.assertEqual(dto["known_avoided_cloud_cost_microunits"], 200_000)
        self.assertEqual(dto["known_currency"], "USD")
        self.assertEqual(dto["unpriced_local_models"], [])
        self.assertEqual(dto["coverage"]["local"]["priced_records"], 1)
        self.assertEqual(dto["coverage"]["local"]["missing_token_records"], 1)

    def test_snapshot_lacking_required_rate_lists_model_as_unpriced(self) -> None:
        snapshots = {
            "Partial-Rate-Model": _snapshot("Partial-Rate-Model", input_rate=100_000, output_rate=None, cache_rate=50_000),
        }
        records = [
            _record(locality="local", model="Partial-Rate-Model"),
        ]
        dto = _exact_savings_estimate_dto(records, snapshots, None)
        self.assertIsNone(dto["known_avoided_cloud_cost_microunits"])
        self.assertEqual(dto["unpriced_local_models"], ["Partial-Rate-Model"])


class PartialSavingsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-partial-savings-api-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo, exist_ok=True)
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.clock = _FixedClock()
        self.project_id = domain.create_project(
            self.conn, "partial-savings", self.repo, clock=self.clock
        ).id
        self.service = QueryService(self.db_path)
        self.app = create_app(query_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

    def _get_usage(self) -> dict:
        resp = self.client.get(
            f"/api/v1/projects/{self.project_id}/usage",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_api_partial_local_pricing_end_to_end(self) -> None:
        # Built-in catalog prices Qwen4-35B-A3B and claude-sonnet-5.5;
        # GLM-5.3-Flash is intentionally unpriced.
        for idx in range(2):
            usage.record_usage(
                self.conn,
                self.project_id,
                _record(
                    locality="local",
                    model="Qwen4-35B-A3B",
                    input_tokens=10_000_000,
                    output_tokens=2_000_000,
                    cache_tokens=0,
                    recorded_at=f"2026-12-28T09:00:0{idx}+00:00",
                ),
            )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="local",
                model="GLM-5.3-Flash",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:00:03+00:00",
            ),
        )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="local",
                model="Qwen4-35B-A3B",
                precision="unavailable",
                input_tokens=None,
                output_tokens=None,
                cache_tokens=None,
                total_tokens=None,
                recorded_at="2026-12-28T09:00:04+00:00",
            ),
        )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="cloud",
                model="claude-sonnet-5.5",
                harness="claude",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:00:05+00:00",
            ),
        )

        body = self._get_usage()
        savings = body["savings"]
        es = body["estimates"]["exact_savings"]

        # Strict savings remains NULL
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_saved_ratio"])

        # Complete exact_savings local/ratio remain NULL
        self.assertIsNone(es["avoided_cloud_cost_microunits"])
        self.assertIsNone(es["estimated_saved_ratio"])
        self.assertIsNotNone(es["estimated_cloud_cost_microunits"])

        # Additive partial lower-bound fields populated accurately
        self.assertIsNotNone(es["known_avoided_cloud_cost_microunits"])
        self.assertGreater(es["known_avoided_cloud_cost_microunits"], 0)
        self.assertEqual(
            es["known_estimated_cloud_cost_microunits"],
            es["estimated_cloud_cost_microunits"],
        )
        self.assertEqual(es["known_currency"], "USD")
        expected_ratio = round(
            es["known_avoided_cloud_cost_microunits"]
            / (
                es["known_avoided_cloud_cost_microunits"]
                + es["known_estimated_cloud_cost_microunits"]
            ),
            6,
        )
        self.assertEqual(es["known_estimated_saved_ratio"], expected_ratio)
        self.assertEqual(es["unpriced_local_models"], ["GLM-5.3-Flash"])
        self.assertEqual(es["unpriced_cloud_models"], [])

    def test_e_corrupt_model_prices_json_fails_closed(self) -> None:
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="local",
                model="Qwen4-35B-A3B",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
            ),
        )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="cloud",
                model="claude-sonnet-5.5",
                harness="claude",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
            ),
        )
        prices_file = Path(self.repo) / ".teamcraft" / "model_prices.json"
        prices_file.parent.mkdir(parents=True, exist_ok=True)
        prices_file.write_text("{corrupt json", encoding="utf-8")

        body = self._get_usage()
        es = body["estimates"]["exact_savings"]
        self.assertIsNone(es["avoided_cloud_cost_microunits"])
        self.assertIsNone(es["estimated_cloud_cost_microunits"])
        self.assertIsNone(es["estimated_saved_ratio"])
        self.assertIsNone(es["estimated"])
        self.assertIsNone(es["known_avoided_cloud_cost_microunits"])
        self.assertIsNone(es["known_estimated_cloud_cost_microunits"])
        self.assertIsNone(es["known_currency"])
        self.assertIsNone(es["known_estimated_saved_ratio"])
        self.assertEqual(es["unpriced_local_models"], [])
        self.assertEqual(es["unpriced_cloud_models"], [])


class PartialSavingsFrontendSyntaxTests(unittest.TestCase):
    def test_g_node_syntax_check_app_js(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node, "node must be available for syntax verification")
        assert node is not None
        proc = subprocess.run(
            [node, "--check", str(APP_JS_PATH)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


@m306.requires_e2e
class PartialSavingsChromeE2ETests(m306._E2EBase):
    def _login_console(self, project_id: str) -> None:
        self.page.open(f"{self.backend.base_url}/static/index.html")
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(project_id)})",
            what="connected",
        )
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", project_id))
        self.page.wait(
            "document.querySelector('.overview-cost-card') !== null",
            what="overview cost card rendered",
        )

    def test_h_partial_and_complete_pricing_in_overview_and_usage_panel(self) -> None:
        # 1. Seed partial local pricing in default project (self.project_id):
        #    2 priced Qwen4-35B-A3B + 1 unpriced GLM-5.3-Flash + 1 unavailable local
        #    + 1 priced cloud claude-sonnet-5.5.
        for idx in range(2):
            usage.record_usage(
                self.conn,
                self.project_id,
                _record(
                    locality="local",
                    model="Qwen4-35B-A3B",
                    input_tokens=10_000_000,
                    output_tokens=2_000_000,
                    cache_tokens=0,
                    recorded_at=f"2026-12-28T09:10:0{idx}+00:00",
                ),
            )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="local",
                model="GLM-5.3-Flash",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:10:03+00:00",
            ),
        )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="local",
                model="Qwen4-35B-A3B",
                precision="unavailable",
                input_tokens=None,
                output_tokens=None,
                cache_tokens=None,
                total_tokens=None,
                recorded_at="2026-12-28T09:10:04+00:00",
            ),
        )
        usage.record_usage(
            self.conn,
            self.project_id,
            _record(
                locality="cloud",
                model="claude-sonnet-5.5",
                harness="claude",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:10:05+00:00",
            ),
        )

        # 2. Seed a second project with COMPLETE pricing (no unpriced models).
        complete_repo = os.path.join(self.root, "complete-repo")
        os.makedirs(complete_repo, exist_ok=True)
        complete_project_id = domain.create_project(
            self.conn, "complete-pricing", complete_repo, clock=_FixedClock()
        ).id
        usage.record_usage(
            self.conn,
            complete_project_id,
            _record(
                locality="local",
                model="Qwen4-35B-A3B",
                input_tokens=10_000_000,
                output_tokens=2_000_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:20:01+00:00",
            ),
        )
        usage.record_usage(
            self.conn,
            complete_project_id,
            _record(
                locality="cloud",
                model="claude-sonnet-5.5",
                harness="claude",
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=0,
                recorded_at="2026-12-28T09:20:02+00:00",
            ),
        )

        # --- Verify partial pricing project in Overview ---
        self._login_console(self.project_id)
        self.page.wait(
            "(document.querySelector('.overview-cost-card')?.innerText || '').includes('GLM-5.3-Flash')",
            what="overview cost card renders partial savings and unpriced model",
        )
        overview_text = self.page.js("document.querySelector('.overview-cost-card').innerText")
        self.assertIn("部分预估", overview_text)
        self.assertIn("2/3", overview_text)
        self.assertIn("GLM-5.3-Flash", overview_text)
        self.assertIn("$", overview_text)
        self.assertIn("%", overview_text)
        self.assertNotIn("—", self.page.js("document.querySelector('.overview-savings-val').innerText"))

        # --- Verify partial pricing project in Usage savings panel ---
        self.page.js("document.querySelector('#nav [data-view=usage]').click()")
        self.page.wait(
            "(document.querySelector('.usage-savings-body')?.innerText || '').includes('GLM-5.3-Flash')",
            what="usage savings panel renders partial savings and unpriced model",
        )
        usage_panel_text = self.page.js(
            "document.querySelector('.usage-savings-body').closest('.card').innerText"
        )
        self.assertIn("估算节省比例（部分计价）", usage_panel_text)
        self.assertIn("节省预估费用（部分计价）", usage_panel_text)
        self.assertIn("2/3", usage_panel_text)
        self.assertIn("GLM-5.3-Flash", usage_panel_text)
        self.assertIn("$", usage_panel_text)
        self.assertIn("%", usage_panel_text)

        # --- Switch to complete pricing project: NO partial label ---
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", complete_project_id))
        self.page.wait(
            "!(document.querySelector('.usage-savings-body')?.innerText || '').includes('GLM-5.3-Flash') && "
            "(document.querySelector('.usage-savings-body')?.innerText || '').includes('$')",
            what="complete pricing usage panel rendered",
        )
        complete_usage_text = self.page.js(
            "document.querySelector('.usage-savings-body').closest('.card').innerText"
        )
        self.assertNotIn("部分计价", complete_usage_text)
        self.assertNotIn("部分预估", complete_usage_text)
        self.assertIn("%", complete_usage_text)
        self.assertIn("$", complete_usage_text)

        self.page.js("document.querySelector('#nav [data-view=overview]').click()")
        self.page.wait(
            "document.querySelector('.overview-cost-card') !== null && "
            "(document.querySelector('.overview-savings-val')?.innerText || '').includes('%')",
            what="complete pricing overview card rendered",
        )
        complete_overview_text = self.page.js("document.querySelector('.overview-cost-card').innerText")
        self.assertNotIn("部分预估", complete_overview_text)
        self.assertNotIn("GLM-5.3-Flash", complete_overview_text)

        # Zero page/console errors
        self.assertEqual(self.page.exceptions, [], f"unexpected page exceptions: {self.page.exceptions}")


if __name__ == "__main__":
    unittest.main()
