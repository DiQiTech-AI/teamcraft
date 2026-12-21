"""Lane A5 — usage harness/model grouping + savings panel (API + web/next assets).

The contract pinned here (roadmap M5-05 extension, "cloud = harness CLI"):

* ``GET /projects/{id}/usage`` and ``GET /tasks/{id}/usage`` carry
  ``breakdown.by_harness`` / ``by_model`` / ``by_harness_model`` over the
  WHOLE filtered ledger set (pagination narrows ``items`` only).  NULL
  harness/model stays a visible ``unavailable`` group — never dropped,
  never assumed — and every group total reuses the shared totals DTO
  (known sums, unknown counts, completeness labels).
* ``savings.local_tokens`` / ``cloud_tokens`` are exact REPORTED figures:
  NULL stays NULL (never zero), partial sides keep the strict total NULL
  and label how many contributors were unknown.
* ``savings.avoided_cloud_cost_microunits`` is an ESTIMATE that exists when
  the effective price table covers every local record and its tokens are
  complete (``usage.estimate_cost_microunits``): the built-in default
  catalog (:mod:`teamcraft.model_prices`), the project's
  ``.teamcraft/model_prices.json`` overrides, and registered PriceSnapshots.
  It is labelled ``estimated`` with its ``price_version`` and a coverage
  verdict (complete/partial + the count of records missing tokens).  With no
  price for a local model it stays null WITH reasons — never a number; a
  corrupt override file fails closed (prices unavailable, tokens still
  shown).  A partially priced total is never presented as a total either.
* No percentage saving is ever emitted: nothing on this surface computes an
  unconditional "saved 80%" claim, and the web/next assets never hardcode
  one.
* The web/next usage view renders via createElement/textContent only — no
  innerHTML or other dynamic sinks — and shows "unavailable" (not a number)
  when no price is registered.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

try:  # the API needs the web stack; asset tests stay runnable without it
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app
    from teamcraft.query import QueryService

    WEB_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on CI install order
    WEB_AVAILABLE = False

from teamcraft import domain, fresh_start, model_prices, storage, usage

ERROR_KEYS = {"code", "message", "details", "request_id"}
NEXT_DIR = (Path(__file__).resolve().parents[1] / "teamcraft" / "api"
            / "web" / "next")

#: Rendering sinks the console must never contain (hostile free text rides
#: as text nodes only) — same discipline as the M3-05 console pin.
FORBIDDEN_SINKS = (
    "innerHTML",
    "outerHTML",
    "document.write",
    "insertAdjacentHTML",
    "new Function",
    "eval(",
    "localStorage",
)

STAMP = "2026-12-01T09:00:00+00:00"


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


def _snapshot(**overrides) -> usage.PriceSnapshot:
    base = dict(model="m-priced", currency="USD", price_version="2026-12",
                rates={"input": 2_500_000, "output": 10_000_000,
                       "cache": 250_000},
                source="provider_pricing_page",
                observed_at="2026-11-30T00:00:00+00:00")
    base.update(overrides)
    return usage.PriceSnapshot(**base)


@unittest.skipUnless(WEB_AVAILABLE, "web test dependencies unavailable")
class UsageGroupingSavingsApiTests(unittest.TestCase):
    """The two usage routes over four honest fixture projects."""

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-usage-view-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.service = QueryService(self.db_path)
        self.app = create_app(query_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()
        self.clock = FixedClock(datetime(2026, 12, 1, 10, 0,
                                         tzinfo=timezone.utc))
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.fx = self._seed()

    # -- seeding through the authentic core paths --------------------------

    def _project(self, name: str) -> str:
        # one durable project per repo_path is a core invariant: every
        # fixture project gets its own (real) repo directory
        repo = os.path.join(self.root, "repos", name)
        os.makedirs(repo, exist_ok=True)
        return domain.create_project(self.conn, name, repo,
                                     clock=self.clock).id

    def _record(self, project_id: str, record: usage.UsageRecord) -> None:
        usage.record_usage(self.conn, project_id, record)

    def _write_price_override(self, name: str, document: dict) -> None:
        """One ``<repo>/.teamcraft/model_prices.json`` for fixture ``name``."""
        directory = os.path.join(self.root, "repos", name, ".teamcraft")
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "model_prices.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(document, handle)

    def _seed(self) -> dict:
        fx: dict = {}
        fx["priced"] = self._project("priced")
        fx["unpriced"] = self._project("unpriced")
        fx["partial"] = self._project("partial")
        fx["empty"] = self._project("empty")
        fx["balanced"] = self._project("balanced")

        # -- priced: complete local tokens + a registered snapshot --------
        # L1 estimate: 1e6*2.5e6 + 1e5*1e7 + 0*2.5e5 = 3.5e12 -> 3_500_000
        self._record(fx["priced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000, recorded_at=STAMP))
        # L2 estimate: 5e5*2.5e6 + 5e4*1e7 + 1e3*2.5e5 = 1_750_250
        self._record(fx["priced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=500_000, output_tokens=50_000, cache_tokens=1_000,
            total_tokens=551_000, recorded_at=STAMP))
        self._record(fx["priced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="cloud-m", locality="cloud",
            input_tokens=2_000_000, output_tokens=200_000, cache_tokens=0,
            total_tokens=2_200_000, recorded_at=STAMP))
        # locality/harness/model all unknown: visible, never assumed.
        self._record(fx["priced"], usage.UsageRecord(
            role="verifier", source="verification_run",
            precision="unavailable", recorded_at=STAMP))
        usage.record_price_snapshot(self.conn, fx["priced"], _snapshot())

        # Both sides are completely priced in the same currency.
        # local = 4_500 and cloud = 6_000 microunits.
        self._record(fx["balanced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=1_000, output_tokens=200, cache_tokens=0,
            total_tokens=1_200, recorded_at="2026-12-01T09:00:03+00:00"))
        self._record(fx["balanced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="m-priced", locality="cloud",
            input_tokens=2_000, output_tokens=100, cache_tokens=0,
            total_tokens=2_100, recorded_at="2026-12-01T09:00:04+00:00"))
        usage.record_price_snapshot(
            self.conn, fx["balanced"],
            _snapshot(observed_at="2026-11-27T00:00:00+00:00"))

        # -- unpriced: local tokens complete, NO snapshot ever registered --
        self._record(fx["unpriced"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-noprice", locality="local",
            input_tokens=1_000, output_tokens=200, cache_tokens=0,
            total_tokens=1_200, recorded_at=STAMP))

        # -- partial: one local record missing output/cache tokens ---------
        self._record(fx["partial"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=1_000, output_tokens=200, cache_tokens=0,
            total_tokens=1_200, recorded_at=STAMP))
        self._record(fx["partial"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=300, recorded_at=STAMP))
        # a DIFFERENT snapshot identity per project (the event id is derived
        # from the digest alone, so identical lists collide across projects)
        usage.record_price_snapshot(
            self.conn, fx["partial"],
            _snapshot(observed_at="2026-11-29T00:00:00+00:00"))

        # -- task scope: one bound local record + one unbound cloud record -
        fx["taskscope"] = self._project("taskscope")
        task = domain.create_task(self.conn, fx["taskscope"], "task-bound",
                                  clock=self.clock)
        fx["task_id"] = task.id
        # estimate: 1e4*2.5e6 + 1e3*1e7 + 0 = 3.5e10 -> 35_000
        self._record(fx["taskscope"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="herdr", model="m-priced", locality="local",
            input_tokens=10_000, output_tokens=1_000, cache_tokens=0,
            total_tokens=11_000, task_id=task.id, recorded_at=STAMP))
        self._record(fx["taskscope"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="cloud-m", locality="cloud",
            input_tokens=5_000, output_tokens=500, cache_tokens=0,
            total_tokens=5_500, recorded_at=STAMP))
        usage.record_price_snapshot(
            self.conn, fx["taskscope"],
            _snapshot(observed_at="2026-11-28T00:00:00+00:00"))
        # -- defaults: a local record the BUILT-IN catalog already prices --
        # Qwen4-35B-A3B: 1e6*60_000 + 1e5*360_000 + 0 = 9.6e10 -> 96_000
        fx["defaults"] = self._project("defaults")
        self._record(fx["defaults"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000, recorded_at=STAMP))

        # -- override: same facts, a project price override file -----------
        # Qwen4-35B-A3B @ custom rates: 1e6*120_000 + 1e5*720_000 -> 192_000
        fx["override"] = self._project("override")
        self._write_price_override(
            "override", {
                "price_version": "custom-override-1",
                "currency": "USD",
                "source": "project_override",
                "observed_at": "2026-12-18T00:00:00+00:00",
                "models": {"Qwen4-35B-A3B": {
                    "input": 120_000, "output": 720_000, "cache": 6_000}},
            })
        self._record(fx["override"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000,
            recorded_at="2026-12-01T09:00:01+00:00"))

        # -- badcfg: a CORRUPT override file fails closed (never a 500) ----
        fx["badcfg"] = self._project("badcfg")
        bad_dir = os.path.join(self.root, "repos", "badcfg", ".teamcraft")
        os.makedirs(bad_dir, exist_ok=True)
        with open(os.path.join(bad_dir, "model_prices.json"), "w",
                  encoding="utf-8") as handle:
            handle.write("[{oops")
        self._record(fx["badcfg"], usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000,
            recorded_at="2026-12-01T09:00:02+00:00"))

        # fx["empty"] stays empty on purpose: unavailable, never zero.
        return fx

    # -- helpers ------------------------------------------------------------

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def ok(self, path: str, **params) -> dict:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        response = self.client.get(path + ("?" + query if query else ""),
                                   headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def project_usage(self, key: str, **params) -> dict:
        return self.ok(f"/api/v1/projects/{self.fx[key]}/usage", **params)

    # -- grouping -------------------------------------------------------------

    def test_project_usage_groups_by_harness_and_model(self) -> None:
        body = self.project_usage("priced")
        breakdown = body["breakdown"]
        # the pre-existing breakdown dimensions survive untouched
        self.assertIn("by_role", breakdown)
        self.assertIn("by_locality", breakdown)
        for bucket in ("by_harness", "by_model", "by_harness_model"):
            self.assertIn(bucket, breakdown, f"missing {bucket}")
        self.assertEqual(set(breakdown["by_harness"]),
                         {"herdr", "opencode", "unavailable"})
        self.assertEqual(set(breakdown["by_model"]),
                         {"m-priced", "cloud-m", "unavailable"})
        self.assertEqual(set(breakdown["by_harness_model"]),
                         {"herdr / m-priced", "opencode / cloud-m",
                          "unavailable / unavailable"})
        self.assertEqual(breakdown["by_harness"]["herdr"]["record_count"], 2)
        self.assertEqual(breakdown["by_harness"]["opencode"]["record_count"], 1)
        # NULL harness stays a VISIBLE group — never dropped, never assumed
        self.assertEqual(breakdown["by_harness"]["unavailable"]["record_count"], 1)

    def test_group_totals_reuse_the_shared_totals_contract(self) -> None:
        body = self.project_usage("priced")
        totals = body["totals"]
        group = body["breakdown"]["by_harness"]["herdr"]
        self.assertEqual(set(group), set(totals))  # one DTO contract
        self.assertEqual(set(group["dimensions"]), set(totals["dimensions"]))
        for name in totals["dimensions"]:
            self.assertEqual(set(group["dimensions"][name]),
                             set(totals["dimensions"][name]))
        # herdr group: both local records reported input/output/total
        self.assertEqual(group["dimensions"]["input_tokens"]["known_sum"],
                         1_500_000)
        self.assertEqual(group["dimensions"]["input_tokens"]["completeness"],
                         "complete")
        self.assertEqual(group["dimensions"]["input_tokens"]["unknown_count"], 0)
        # the unknown-identity group reported NOTHING: unavailable, not zero
        ghost = body["breakdown"]["by_harness"]["unavailable"]
        self.assertEqual(ghost["dimensions"]["input_tokens"]["completeness"],
                         "unavailable")
        self.assertIsNone(ghost["dimensions"]["input_tokens"]["known_sum"])
        self.assertIsNone(ghost["dimensions"]["input_tokens"]["strict_total"])
        self.assertNotEqual(ghost["dimensions"]["input_tokens"]["known_sum"], 0)

    def test_filters_narrow_grouping_and_savings_together(self) -> None:
        body = self.project_usage("priced", locality="local")
        breakdown = body["breakdown"]
        # the cloud record and the unknown-locality record are out of scope
        self.assertEqual(set(breakdown["by_harness"]), {"herdr"})
        self.assertEqual(set(breakdown["by_model"]), {"m-priced"})
        savings = body["savings"]
        self.assertEqual(savings["local_records"], 2)
        self.assertEqual(savings["cloud_records"], 0)
        self.assertEqual(savings["cloud_tokens"]["completeness"],
                         "unavailable")
        self.assertIsNone(savings["cloud_tokens"]["known_sum"])
        # the estimate itself is unchanged: same two local records priced
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 5_250_250)

    # -- savings: estimated with a registered price ---------------------------

    def test_savings_is_estimated_with_price_version_and_coverage(self) -> None:
        savings = self.project_usage("priced")["savings"]
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 5_250_250)
        self.assertIs(savings["estimated"], True)  # forever an estimate
        self.assertEqual(savings["price_version"], "2026-12")
        self.assertEqual(savings["price_versions"], ["2026-12"])
        self.assertEqual(savings["currency"], "USD")
        self.assertEqual(savings["coverage"]["status"], "complete")
        self.assertEqual(savings["coverage"]["records"], 2)
        self.assertEqual(savings["coverage"]["missing_token_records"], 0)
        self.assertIn("estimated", savings["label"])
        # local tokens are the EXACT reported side (never estimated here)
        self.assertEqual(savings["local_tokens"]["known_sum"], 1_651_000)
        self.assertEqual(savings["local_tokens"]["completeness"], "complete")
        self.assertIn("exact", savings["local_tokens"]["label"])
        self.assertEqual(savings["cloud_tokens"]["known_sum"], 2_200_000)
        self.assertIsNone(savings["estimated_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_saved_ratio"])
        # the unknown-locality record is visible, never folded into a side
        self.assertEqual(savings["locality_unknown_records"], 1)
        self.assertTrue(any("PriceSnapshot for cloud" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])

    def test_balanced_estimates_emit_cloud_cost_and_ratio(self) -> None:
        savings = self.project_usage("balanced")["savings"]
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 4_500)
        self.assertEqual(savings["estimated_cloud_cost_microunits"], 6_000)
        self.assertEqual(savings["estimated_saved_ratio"], 0.428571)
        self.assertGreaterEqual(savings["estimated_saved_ratio"], 0)
        self.assertLessEqual(savings["estimated_saved_ratio"], 1)
        self.assertTrue(any("estimated_saved_ratio" in note
                            for note in self.project_usage("balanced")["notes"]))

    def test_no_percentage_saving_is_ever_emitted(self) -> None:
        """The unconditional "saved 80%" claim has no representation."""

        for key in ("priced", "unpriced", "partial", "empty", "defaults",
                    "override", "badcfg", "balanced"):
            payload = self.project_usage(key)
            serialized = json.dumps(payload)
            self.assertNotIn("%", serialized,
                             f"{key}: a percentage leaked into the payload")
            savings = payload["savings"]
            for name in savings:
                lowered = name.lower()
                self.assertNotIn("percent", lowered)
                self.assertNotIn("pct", lowered)
                if name != "estimated_saved_ratio":
                    self.assertNotIn("ratio", lowered)

    def test_ratio_is_null_with_an_honest_reason_when_unavailable(self) -> None:
        for key, fragment in (
            ("unpriced", "no cloud usage"),
            ("priced", "PriceSnapshot for cloud"),
            ("partial", "no cloud usage"),
            ("empty", "no cloud usage"),
        ):
            savings = self.project_usage(key)["savings"]
            self.assertIsNone(savings["estimated_saved_ratio"])
            self.assertTrue(any(fragment in reason for reason in savings["reasons"]),
                            savings["reasons"])

    # -- savings: null + reason without a registered price --------------------

    def test_savings_is_null_with_reason_without_price(self) -> None:
        savings = self.project_usage("unpriced")["savings"]
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated"])  # no figure, nothing to label
        self.assertTrue(savings["reasons"])
        self.assertTrue(any("PriceSnapshot" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        self.assertIn("unavailable", savings["label"])
        # tokens are still exact facts even while the cost stays unavailable
        self.assertEqual(savings["local_tokens"]["known_sum"], 1_200)
        self.assertEqual(savings["local_tokens"]["completeness"], "complete")
        # coverage tracks TOKEN completeness: tokens were complete, yet the
        # figure stays null because no price was ever registered
        self.assertEqual(savings["coverage"]["status"], "complete")
        self.assertEqual(savings["coverage"]["records"], 1)
        self.assertEqual(savings["coverage"]["missing_token_records"], 0)
        self.assertEqual(savings["coverage"]["unpriced_records"], 1)
        self.assertIsNone(savings["price_version"])
        self.assertEqual(savings["price_versions"], [])

    # -- savings: the built-in default catalog prices known models ---------

    def test_default_catalog_estimates_local_qwen_record(self) -> None:
        """No snapshot registered, yet the default catalog prices the model."""

        savings = self.project_usage("defaults")["savings"]
        self.assertIsNotNone(savings["avoided_cloud_cost_microunits"])
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 96_000)
        self.assertIs(savings["estimated"], True)  # forever an estimate
        self.assertEqual(savings["price_version"], "openrouter-2026-12-18")
        self.assertEqual(savings["price_versions"], ["openrouter-2026-12-18"])
        self.assertEqual(savings["currency"], "USD")
        self.assertIsNone(savings["estimated_saved_ratio"])
        self.assertTrue(any("no cloud usage" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        self.assertEqual(savings["coverage"]["status"], "complete")
        # token savings restate the exact reported local tokens
        self.assertEqual(savings["estimated_saved_tokens"], 1_100_000)

    def test_project_override_file_changes_the_estimate(self) -> None:
        savings = self.project_usage("override")["savings"]
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 192_000)
        self.assertIs(savings["estimated"], True)
        self.assertEqual(savings["price_version"], "custom-override-1")
        self.assertEqual(savings["currency"], "USD")
        self.assertIsNone(savings["estimated_saved_ratio"])
        self.assertTrue(any("no cloud usage" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        # the override is per-project: the built-in table stays untouched
        self.assertEqual(
            model_prices.default_price_snapshots()["Qwen4-35B-A3B"]
            .rates["input"], 60_000)

    def test_bad_override_config_fails_closed_without_breaking_tokens(self) -> None:
        # A corrupt .teamcraft/model_prices.json disables cost derivation
        # (prices are never invented) but must NOT 500 and must NOT hide the
        # exact token facts.
        body = self.project_usage("badcfg")
        savings = body["savings"]
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated"])
        self.assertTrue(savings["reasons"])
        self.assertTrue(any("model_prices.json" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        self.assertIn("unavailable", savings["label"])
        # token savings still show: exact local tokens are not prices
        self.assertEqual(savings["estimated_saved_tokens"], 1_100_000)
        self.assertEqual(savings["local_tokens"]["known_sum"], 1_100_000)

    def test_default_catalog_does_not_cover_unknown_models(self) -> None:
        # m-noprice stays null: the default catalog is explicit, never a guess
        self.assertNotIn("m-noprice", model_prices.default_price_snapshots())
        savings = self.project_usage("unpriced")["savings"]
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated"])

    # -- savings: partial coverage is labelled, never summed -------------------

    def test_coverage_partial_when_tokens_are_missing(self) -> None:
        savings = self.project_usage("partial")["savings"]
        self.assertEqual(savings["coverage"]["status"], "partial")
        self.assertEqual(savings["coverage"]["records"], 2)
        self.assertEqual(savings["coverage"]["missing_token_records"], 1)
        # a partially priced total is never presented as a total
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertTrue(any("missing token" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        # the local side keeps the NULL-preserving totals discipline too
        self.assertEqual(savings["local_tokens"]["known_sum"], 1_200)
        self.assertEqual(savings["local_tokens"]["unknown_count"], 1)
        self.assertEqual(savings["local_tokens"]["completeness"], "partial")
        self.assertIsNone(savings["local_tokens"]["strict_total"])

    # -- savings: nothing recorded is unavailable, never zero ------------------

    def test_empty_ledger_is_unavailable_never_zero(self) -> None:
        body = self.project_usage("empty")
        self.assertEqual(body["record_count"], 0)
        savings = body["savings"]
        self.assertEqual(savings["local_records"], 0)
        self.assertEqual(savings["cloud_records"], 0)
        self.assertIsNone(savings["local_tokens"]["known_sum"])
        self.assertNotEqual(savings["local_tokens"]["known_sum"], 0)
        self.assertIsNone(savings["local_tokens"]["strict_total"])
        self.assertEqual(savings["local_tokens"]["completeness"],
                         "unavailable")
        self.assertEqual(savings["coverage"]["status"], "unavailable")
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertTrue(any("no local usage records" in reason
                            for reason in savings["reasons"]))
        # groupings over an empty set stay empty dicts (never invented rows)
        for bucket in ("by_harness", "by_model", "by_harness_model"):
            self.assertEqual(body["breakdown"][bucket], {})

    # -- savings: explicit token-savings field (never a percentage/price) ----

    def test_estimated_saved_tokens_restates_local_tokens_honestly(self) -> None:
        # priced: the local side is complete, so the explicit token-savings
        # figure equals the exact reported local tokens
        savings = self.project_usage("priced")["savings"]
        self.assertEqual(savings["estimated_saved_tokens"], 1_651_000)
        self.assertEqual(savings["estimated_saved_tokens"],
                         savings["local_tokens"]["known_sum"])
        self.assertEqual(savings["estimated_saved_tokens"],
                         savings["local_tokens"]["strict_total"])

        # unpriced: tokens complete but no PriceSnapshot — the token savings
        # still show while the MONEY stays null with explicit reasons
        savings = self.project_usage("unpriced")["savings"]
        self.assertEqual(savings["estimated_saved_tokens"], 1_200)
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertTrue(any("PriceSnapshot" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])
        self.assertTrue(any("estimated_saved_tokens" in reason
                            for reason in savings["reasons"]),
                        savings["reasons"])

        # partial: the local side is NOT fully known -> NULL, never a
        # partial sum presented as a total, never 0
        savings = self.project_usage("partial")["savings"]
        self.assertIsNone(savings["estimated_saved_tokens"])
        self.assertNotEqual(savings["estimated_saved_tokens"], 0)

        # empty: unavailable, never zero
        savings = self.project_usage("empty")["savings"]
        self.assertIsNone(savings["estimated_saved_tokens"])

        # the response notes pin the field's semantics
        body = self.project_usage("priced")
        self.assertTrue(any("estimated_saved_tokens" in note
                            for note in body["notes"]), body["notes"])

    # -- task-level usage carries the same projections -------------------------

    def test_task_usage_carries_grouping_and_savings(self) -> None:
        body = self.ok(f"/api/v1/tasks/{self.fx['task_id']}/usage")
        self.assertEqual(body["record_count"], 1)
        self.assertEqual(set(body["breakdown"]["by_harness"]), {"herdr"})
        self.assertEqual(set(body["breakdown"]["by_model"]), {"m-priced"})
        self.assertEqual(body["breakdown"]["by_harness"]["herdr"]["record_count"], 1)
        savings = body["savings"]
        self.assertEqual(savings["local_records"], 1)
        self.assertEqual(savings["cloud_records"], 0)
        self.assertEqual(savings["local_tokens"]["known_sum"], 11_000)
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 35_000)
        self.assertIs(savings["estimated"], True)
        self.assertEqual(savings["price_version"], "2026-12")
        self.assertEqual(savings["coverage"]["status"], "complete")

    # -- data governance: data_quality, exact-only sums, separate estimate ----

    def test_data_quality_counts_exact_only_sums_and_non_model_separation(self) -> None:
        body = self.project_usage("priced")
        dq = body["data_quality"]
        self.assertEqual(dq["record_count"], 4)
        self.assertEqual(dq["counts"], {"exact": 3, "estimated": 0, "unavailable": 1})
        self.assertEqual(dq["model_records"], 3)
        self.assertEqual(dq["non_model_records"], 1)
        exact_tokens = dq["exact_only_tokens"]
        self.assertEqual(exact_tokens["records"], 3)
        self.assertEqual(exact_tokens["input_tokens"], 3_500_000)
        self.assertEqual(exact_tokens["output_tokens"], 350_000)
        self.assertEqual(exact_tokens["cache_tokens"], 1_000)
        self.assertEqual(exact_tokens["total_tokens"], 3_851_000)
        self.assertNotIn("%", exact_tokens["label"])
        ub = dq["unavailable_breakdown"]
        self.assertEqual(ub["total"], 1)
        self.assertEqual(ub["missing_model_usage"], 0)
        self.assertEqual(ub["non_model_command"], 1)
        self.assertEqual(ub["by_category"],
                         {"missing_model_usage": 0, "non_model_command": 1})
        self.assertEqual(ub["by_reason"], {})
        non_model_items = [item for item in body["items"] if item["non_model"]]
        self.assertEqual(len(non_model_items), 1)
        self.assertEqual(non_model_items[0]["role"], "verifier")
        self.assertIsNone(non_model_items[0]["unavailable_reason"])
        for item in body["items"]:
            if not item["non_model"]:
                self.assertIs(item["non_model"], False)
                self.assertIsNone(item["unavailable_reason"])

        # Empty ledger: exact-only sums stay NULL (unavailable, never zero).
        empty = self.project_usage("empty")
        empty_dq = empty["data_quality"]
        self.assertEqual(empty_dq["counts"],
                         {"exact": 0, "estimated": 0, "unavailable": 0})
        for dim in ("input_tokens", "output_tokens", "cache_tokens", "total_tokens"):
            self.assertIsNone(empty_dq["exact_only_tokens"][dim])
            self.assertNotEqual(empty_dq["exact_only_tokens"][dim], 0)
        self.assertIsNone(empty["estimates"]["exact_cloud_cost"]["cost_microunits"])
        self.assertIsNone(empty["estimates"]["exact_cloud_cost"]["estimated"])

        # Task-level usage carries the same data_quality + estimates projection.
        task_body = self.ok(f"/api/v1/tasks/{self.fx['task_id']}/usage")
        self.assertEqual(task_body["data_quality"]["counts"],
                         {"exact": 1, "estimated": 0, "unavailable": 0})
        self.assertEqual(task_body["data_quality"]["exact_only_tokens"]["total_tokens"],
                         11_000)
        self.assertIn("exact_cloud_cost", task_body["estimates"])

    def test_exact_only_sums_exclude_estimated_and_separate_non_model(self) -> None:
        pid = self._project("governance-mix")
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000, output_tokens=200, cache_tokens=50,
            total_tokens=1_200, recorded_at=STAMP))
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="estimated",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=9_000, output_tokens=800, cache_tokens=100,
            total_tokens=9_800, recorded_at="2026-12-01T09:00:05+00:00"))
        self._record(pid, usage.UsageRecord(
            role="verifier", source="worktree_verification_run",
            precision="unavailable", elapsed_ms=120,
            recorded_at="2026-12-01T09:00:06+00:00"))
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="unavailable",
            harness="codex", model="gpt-6.3-astra", locality="cloud",
            recorded_at="2026-12-01T09:00:07+00:00"))

        body = self.ok(f"/api/v1/projects/{pid}/usage")
        dq = body["data_quality"]
        self.assertEqual(dq["counts"], {"exact": 1, "estimated": 1, "unavailable": 2})
        self.assertEqual(dq["non_model_records"], 1)
        self.assertEqual(dq["model_records"], 3)
        # Exact-only sums MUST exclude the estimated record's 9_800 tokens.
        et = dq["exact_only_tokens"]
        self.assertEqual(et["records"], 1)
        self.assertEqual(et["input_tokens"], 1_000)
        self.assertEqual(et["output_tokens"], 200)
        self.assertEqual(et["cache_tokens"], 50)
        self.assertEqual(et["total_tokens"], 1_200)
        ub = dq["unavailable_breakdown"]
        self.assertEqual(ub["total"], 2)
        self.assertEqual(ub["non_model_command"], 1)
        self.assertEqual(ub["missing_model_usage"], 1)
        self.assertEqual(ub["by_reason"], {"unspecified": 1})
        by_src = {item["source"] + ":" + item["precision"]: item
                  for item in body["items"]}
        self.assertIs(by_src["worktree_verification_run:unavailable"]["non_model"], True)
        self.assertIsNone(
            by_src["worktree_verification_run:unavailable"]["unavailable_reason"])
        self.assertIs(by_src["usage_api:unavailable"]["non_model"], False)
        self.assertIsNone(by_src["usage_api:unavailable"]["unavailable_reason"])

    def test_exact_cloud_cost_estimate_is_separate_and_strict_savings_unchanged(
            self) -> None:
        pid = self._project("exact-cloud-sep")
        # Exact cloud record priced by default catalog (gemini-4-neon-high:
        # input 3e6, output 15e6, cache 150e3 per M):
        # 1e6*3e6 + 1e5*15e6 + 2e5*150e3 = 4.53e12 -> 4_530_000 microunits.
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="agy", model="gemini-4-neon-high", locality="cloud",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=200_000,
            total_tokens=1_100_000, recorded_at=STAMP))
        # Legacy unavailable cloud record keeps strict cloud cost NULL.
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="unavailable",
            harness="codex", model="gpt-6.3-astra", locality="cloud",
            recorded_at="2026-12-01T09:00:05+00:00"))
        # Complete local record keeps strict avoided cost intact (96_000).
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000, recorded_at="2026-12-01T09:00:06+00:00"))

        body = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertNotIn("%", json.dumps(body))
        # Strict savings semantics are completely preserved.
        savings = body["savings"]
        self.assertEqual(savings["avoided_cloud_cost_microunits"], 96_000)
        self.assertIsNone(savings["estimated_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_saved_ratio"])
        self.assertEqual(savings["cloud_tokens"]["completeness"], "partial")
        self.assertIsNone(savings["cloud_tokens"]["strict_total"])
        # Separate exact-only cloud estimate is explicitly labelled estimated.
        ec = body["estimates"]["exact_cloud_cost"]
        self.assertEqual(ec["cost_microunits"], 4_530_000)
        self.assertIs(ec["estimated"], True)
        self.assertEqual(ec["currency"], "USD")
        self.assertEqual(ec["price_version"], "openrouter-2026-12-18")
        self.assertEqual(ec["exact_cloud_records"], 1)
        self.assertEqual(ec["priced_records"], 1)
        self.assertEqual(ec["excluded_unavailable_cloud_records"], 1)
        self.assertIn("estimated", ec["label"])
        self.assertIn("never mixed into strict savings", ec["label"])

        # Bad override config fails closed for exact_cloud_cost too.
        bad_ec = self.project_usage("badcfg")["estimates"]["exact_cloud_cost"]
        self.assertIsNone(bad_ec["cost_microunits"])
        self.assertIsNone(bad_ec["estimated"])
        self.assertTrue(any("model_prices.json" in reason
                            for reason in bad_ec["reasons"]),
                        bad_ec["reasons"])

    def test_exact_savings_estimate_with_unavailable_records_and_qwen_mtp_alias(
            self) -> None:
        pid = self._project("exact-savings-mtp")
        # Exact local Qwen4-35B-A3B-oQ8e-mtp (priced via default alias:
        # 1M*60k + 100k*360k + 0 = 96_000 microunits).
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B-oQ8e-mtp",
            locality="local", input_tokens=1_000_000, output_tokens=100_000,
            cache_tokens=0, total_tokens=1_100_000, recorded_at=STAMP))
        # Legacy unavailable local record keeps strict avoided cost NULL.
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="unavailable",
            harness="opencode", model="Qwen4-35B-A3B-oQ8e-mtp",
            locality="local", recorded_at="2026-12-01T09:00:01+00:00"))
        # Exact cloud gemini-4-neon-high (4_530_000 microunits).
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="agy", model="gemini-4-neon-high", locality="cloud",
            input_tokens=1_000_000, output_tokens=100_000,
            cache_tokens=200_000, total_tokens=1_100_000,
            recorded_at="2026-12-01T09:00:02+00:00"))
        # Legacy unavailable cloud record keeps strict cloud cost NULL.
        self._record(pid, usage.UsageRecord(
            role="worker", source="usage_api", precision="unavailable",
            harness="codex", model="gpt-6.3-astra", locality="cloud",
            recorded_at="2026-12-01T09:00:03+00:00"))

        body = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertNotIn("%", json.dumps(body))

        # Strict savings MUST remain NULL when unavailable records exist.
        savings = body["savings"]
        self.assertIsNone(savings["avoided_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_saved_ratio"])
        self.assertIsNone(savings["estimated"])
        self.assertIsNone(savings["local_tokens"]["strict_total"])
        self.assertIsNone(savings["cloud_tokens"]["strict_total"])

        # Separate exact-only savings estimate computes values & ratio.
        es = body["estimates"]["exact_savings"]
        ec = body["estimates"]["exact_cloud_cost"]
        self.assertEqual(es["exact_local_records"], 1)
        self.assertEqual(es["exact_cloud_records"], 1)
        self.assertEqual(es["excluded_unavailable_records"], 2)
        self.assertEqual(es["excluded_unavailable_local_records"], 1)
        self.assertEqual(es["excluded_unavailable_cloud_records"], 1)
        self.assertEqual(es["excluded_estimated_records"], 0)
        self.assertEqual(es["local_tokens"]["strict_total"], 1_100_000)
        self.assertEqual(es["cloud_tokens"]["strict_total"], 1_100_000)
        self.assertEqual(es["avoided_cloud_cost_microunits"], 96_000)
        self.assertEqual(es["estimated_cloud_cost_microunits"], 4_530_000)
        self.assertEqual(es["estimated_cloud_cost_microunits"],
                         ec["cost_microunits"])
        expected_ratio = round(96_000 / (96_000 + 4_530_000), 6)
        self.assertEqual(es["estimated_saved_ratio"], expected_ratio)
        self.assertIs(es["estimated"], True)
        self.assertEqual(es["currency"], "USD")
        self.assertEqual(es["price_version"], "openrouter-2026-12-18")
        self.assertEqual(es["price_versions"], ["openrouter-2026-12-18"])
        self.assertEqual(es["coverage"]["local"]["status"], "complete")
        self.assertEqual(es["coverage"]["local"]["excluded_unavailable_records"], 1)
        self.assertEqual(es["coverage"]["cloud"]["status"], "complete")
        self.assertEqual(es["coverage"]["cloud"]["excluded_unavailable_records"], 1)
        self.assertEqual(es["reasons"], [])
        self.assertIn("estimated", es["label"])
        self.assertIn("excludes 2 unavailable record(s)", es["label"])
        self.assertTrue(any("exact_savings" in note for note in body["notes"]))

    def test_exact_savings_refuses_unpriced_missing_tokens_and_bad_override(
            self) -> None:
        # Unpriced exact local model -> refused with explicit reason.
        unpriced_es = self.project_usage("unpriced")["estimates"]["exact_savings"]
        self.assertIsNone(unpriced_es["avoided_cloud_cost_microunits"])
        self.assertIsNone(unpriced_es["estimated_saved_ratio"])
        self.assertIsNone(unpriced_es["estimated"])
        self.assertEqual(unpriced_es["coverage"]["local"]["unpriced_records"], 1)
        self.assertTrue(any("PriceSnapshot" in r for r in unpriced_es["reasons"]),
                        unpriced_es["reasons"])

        # Missing tokens on an exact local record -> refused, never partial sum.
        partial_es = self.project_usage("partial")["estimates"]["exact_savings"]
        self.assertIsNone(partial_es["avoided_cloud_cost_microunits"])
        self.assertIsNone(partial_es["estimated_saved_ratio"])
        self.assertEqual(partial_es["coverage"]["local"]["missing_token_records"], 1)
        self.assertTrue(any("missing token" in r for r in partial_es["reasons"]),
                        partial_es["reasons"])

        # Corrupt override file -> fails closed for exact_savings too.
        bad_es = self.project_usage("badcfg")["estimates"]["exact_savings"]
        self.assertIsNone(bad_es["avoided_cloud_cost_microunits"])
        self.assertIsNone(bad_es["estimated_cloud_cost_microunits"])
        self.assertIsNone(bad_es["estimated_saved_ratio"])
        self.assertIsNone(bad_es["estimated"])
        self.assertTrue(any("model_prices.json" in r for r in bad_es["reasons"]),
                        bad_es["reasons"])

        # Empty ledger -> all exact_savings figures stay NULL, never 0.
        empty_es = self.project_usage("empty")["estimates"]["exact_savings"]
        self.assertIsNone(empty_es["avoided_cloud_cost_microunits"])
        self.assertIsNone(empty_es["estimated_cloud_cost_microunits"])
        self.assertIsNone(empty_es["estimated_saved_ratio"])
        self.assertIsNone(empty_es["estimated"])
        self.assertIsNone(empty_es["local_tokens"]["known_sum"])
        self.assertIsNone(empty_es["cloud_tokens"]["known_sum"])


class NextUsageAssetTests(unittest.TestCase):
    """The web/next usage view is safe by construction and never fakes it."""

    def read(self, name: str) -> str:
        path = NEXT_DIR / name
        self.assertTrue(path.is_file(), f"missing asset {name}")
        return path.read_text(encoding="utf-8")

    def test_next_assets_have_no_dynamic_sinks(self) -> None:
        for name in ("app.js", "index.html", "style.css", "relationships.js"):
            text = self.read(name)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"{name} contains {sink}")

    def test_usage_view_is_wired_into_the_next_console(self) -> None:
        html = self.read("index.html")
        self.assertEqual(html.count('data-view="usage"'), 1)
        js = self.read("app.js")
        self.assertIn("usage:usageView", js)  # renderer registered exactly once
        self.assertIn('api(path+"/usage?limit=200&offset="+usageOffset)', js)  # guarded api() only
        self.assertIn("usage:\"用量与成本\"", js)  # page title mapped

    def test_savings_panel_only_renders_tokens_cost_and_ratio(self) -> None:
        js = self.read("app.js")
        self.assertIn("节省面板（estimated）", js)
        self.assertIn("estimated_saved_ratio", js)
        self.assertIn("savings-ratio", js)
        self.assertIn('toFixed(1) + "%"', js)
        self.assertIn("节省预估费用", js)
        self.assertIn("预估节省比例", js)
        # useless explanatory/coverage/version noise is not rendered
        savings_block = js[js.index("function usageSavingsPanel("):js.index("function usageView()")]
        self.assertNotIn("price_version", savings_block)
        self.assertNotIn("覆盖度", js)
        self.assertNotIn("estimated — derived from", js)
        self.assertNotIn("never exact, never a fixed percentage", js)
        self.assertNotIn("省 80", js)
        self.assertNotIn("80%", js)

    def test_usage_rows_table_distinguishes_local_and_cloud_labels(self) -> None:
        # locality renders through the tag system: local -> ok, cloud -> a
        # distinct visible (warn) tag, unknown -> muted "unavailable" text.
        js = self.read("app.js")
        self.assertIn("locality-local", js)
        self.assertIn("locality-cloud", js)
        css = self.read("style.css")
        self.assertIn(".tag.locality-local", css)
        self.assertIn(".tag.locality-cloud", css)
        self.assertIn("locality_label", js)  # the API label, not a guess
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, js)

    def test_savings_panel_renders_token_data_cost_and_ratio_only(self) -> None:
        js = self.read("app.js")
        # consumed tokens come from the exact known_sum fields; estimated
        # cost comes from avoided_cloud_cost_microunits; ratio from
        # estimated_saved_ratio — never fabricated when null
        self.assertIn("local_tokens", js)
        self.assertIn("cloud_tokens", js)
        self.assertIn("known_sum", js)
        self.assertIn("avoided_cloud_cost_microunits", js)
        self.assertIn("estimated_saved_ratio", js)
        self.assertNotIn("usageSavedTokensText", js)
        self.assertNotIn("本地性未知记录", js)
        self.assertNotIn("注册价格快照", js)
        self.assertNotIn("暂无可用节省数据", js)
        # and the console still contains no dynamic sink
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, js)

    def test_data_quality_governance_ui_assets_next_and_classic(self) -> None:
        next_js = self.read("app.js")
        for token in (
            "usageDataQualityCard",
            "数据质量与口径说明",
            "data_quality",
            "exact_only_tokens",
            "unavailable_breakdown",
            "exact_cloud_cost",
            "non_model",
            "unavailable_reason",
            "非模型本地校验/命令",
            "exact-only 云端费用预估（estimated，不计入严格节省）",
        ):
            self.assertIn(token, next_js, f"next/app.js missing {token!r}")
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, next_js)

        classic_path = NEXT_DIR.parent / "app.js"
        self.assertTrue(classic_path.is_file(), "missing classic web/app.js")
        classic_js = classic_path.read_text(encoding="utf-8")
        for token in (
            "usageDataQualitySection",
            "Data quality & governance",
            "data_quality",
            "exact_only_tokens",
            "unavailable_breakdown",
            "exact_cloud_cost",
            "non_model",
            "unavailable_reason",
            "non-model verifier/command",
            "exact-only cloud cost estimate",
        ):
            self.assertIn(token, classic_js, f"classic app.js missing {token!r}")
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, classic_js)

        # Data quality & governance card/section must render at the bottom
        # of the Usage & Cost page (after savings and usage detail rows).
        next_usage_start = next_js.index("function usageView()")
        next_usage_end = next_js.index("function paint()", next_usage_start)
        next_usage_body = next_js[next_usage_start:next_usage_end]
        next_savings_pos = next_usage_body.index("usageSavingsPanel(u.savings, u.estimates)")
        next_detail_pos = next_usage_body.index("usageRowsTable(u.items)")
        next_dq_pos = next_usage_body.index("usageDataQualityCard(u.data_quality, u.estimates)")
        self.assertLess(next_savings_pos, next_detail_pos)
        self.assertLess(next_detail_pos, next_dq_pos)

        classic_usage_start = classic_js.index("async function viewUsage(m)")
        classic_usage_end = classic_js.index("async function viewApprovals(m)", classic_usage_start)
        classic_usage_body = classic_js[classic_usage_start:classic_usage_end]
        classic_totals_pos = classic_usage_body.index("Totals over the filtered window")
        classic_savings_pos = classic_usage_body.index("usageSavingsPanel(proj.savings, proj.estimates)")
        classic_detail_pos = classic_usage_body.index("Ledger records (traceable to usage_id + event)")
        classic_notes_pos = classic_usage_body.index("How to read these numbers")
        classic_dq_pos = classic_usage_body.index("usageDataQualitySection(proj.data_quality, proj.estimates)")
        self.assertLess(classic_totals_pos, classic_savings_pos)
        self.assertLess(classic_savings_pos, classic_detail_pos)
        self.assertLess(classic_detail_pos, classic_dq_pos)
        self.assertLess(classic_notes_pos, classic_dq_pos)

    def test_savings_panel_exact_only_ui_assets_next_and_classic(self) -> None:
        next_js = self.read("app.js")
        for token in (
            "usageSavingsPanel(u.savings, u.estimates)",
            "exact_savings",
            "estimated_cloud_cost_microunits",
            "excluded_unavailable_records",
            "exact-only · estimated",
            "云端预估费用",
        ):
            self.assertIn(token, next_js, f"next/app.js missing {token!r}")
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, next_js)

        classic_path = NEXT_DIR.parent / "app.js"
        classic_js = classic_path.read_text(encoding="utf-8")
        for token in (
            "usageSavingsPanel(proj.savings, proj.estimates)",
            "exact_savings",
            "estimated_cloud_cost_microunits",
            "excluded_unavailable_records",
            "exact-only · estimated",
            "strict totals exclude",
        ):
            self.assertIn(token, classic_js, f"classic app.js missing {token!r}")
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, classic_js)

    def test_language_toggle_assets_next_and_classic(self) -> None:
        # Next console: shared tc.lang key, visible zh/EN toggle, both dictionaries.
        next_html = self.read("index.html")
        self.assertIn('id="lang-switch"', next_html)
        self.assertIn('data-lang="zh"', next_html)
        self.assertIn('data-lang="en"', next_html)
        next_js = self.read("app.js")
        for token in (
            'LANG_KEY = "tc.lang"',
            "readStoredLang",
            "saveLang",
            "applyStatic",
            "function t(",
            '"usage.savings.title": "节省面板（estimated）"',
            '"usage.savings.title": "Savings Panel (estimated)"',
            '"usage.dq.title": "数据质量与口径说明"',
            '"usage.dq.title": "Data Quality & Methodology"',
            "#lang-switch",
            "data-lang",
        ):
            self.assertIn(token, next_js, f"next/app.js missing {token!r}")
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, next_js)

        # Classic console: shared tc.lang key, visible zh/EN toggle, tr(en, zh).
        classic_html = (NEXT_DIR.parent / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="lang-switch"', classic_html)
        self.assertIn('data-lang="zh"', classic_html)
        self.assertIn('data-lang="en"', classic_html)
        classic_js = (NEXT_DIR.parent / "app.js").read_text(encoding="utf-8")
        for token in (
            'LANG_KEY = "tc.lang"',
            "function tr(en, zh)",
            "applyClassicStatic",
            "renderConnState",
            "lang-switch",
            "数据质量与口径说明",
            "节省面板（estimated）",
            "Savings panel (estimated)",
            'tr("Project", "项目")',
            'tr("Refresh", "刷新")',
            'tr("Project overview", "项目总览")',
            'tr("Tasks", "任务")',
            'tr("Dependency DAG", "依赖关系图 (DAG)")',
            'tr("Agents and runtime members", "成员与运行参数")',
            'tr("Event stream", "事件流")',
            'tr("Wakes", "通知 (Wakes)")',
            'tr("Approvals", "审批")',
            'tr("Verifications", "验收")',
            'tr("Diff & verification evidence", "差异与验收证据")',
            'tr("Execution timeline", "执行时间线")',
        ):
            self.assertIn(token, classic_js, f"classic app.js missing {token!r}")
        # Default classic language remains English and persists via sessionStorage.
        self.assertIn('return v === "zh" || v === "en" ? v : "en";', classic_js)
        self.assertIn("sessionStorage.setItem(LANG_KEY, next)", classic_js)
        # No variable shadowing of tr() in classic console.
        self.assertIsNone(
            re.search(r"\b(const|let|var)\s+tr\b|function\s+\w+\([^)]*\btr\b", classic_js),
            "classic app.js shadows translation helper tr",
        )
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, classic_js)

    def test_next_i18n_dictionary_parity_english_no_chinese_and_all_views(
            self) -> None:
        next_js = self.read("app.js")
        zh_start = next_js.index("zh: {")
        en_start = next_js.index("en: {", zh_start)
        runtime_start = next_js.index("function readStoredLang()", en_start)

        zh_block = next_js[zh_start:en_start]
        en_block = next_js[en_start:runtime_start]
        runtime_block = next_js[runtime_start:]

        # Exact key parity for all quoted I18N keys in zh and en.
        zh_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', zh_block))
        en_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', en_block))
        self.assertEqual(set(zh_pairs), set(en_pairs))

        # Exact key parity for nested pages/nav/labels maps.
        for section in ("pages", "nav", "labels"):
            zh_sec = re.search(rf"{section}:\s*\{{([^}}]+)\}}", zh_block)
            en_sec = re.search(rf"{section}:\s*\{{([^}}]+)\}}", en_block)
            self.assertIsNotNone(zh_sec, f"missing {section} in zh")
            self.assertIsNotNone(en_sec, f"missing {section} in en")
            zh_sub = set(re.findall(r"(\w+)\s*:", zh_sec.group(1)))
            en_sub = set(re.findall(r"(\w+)\s*:", en_sec.group(1)))
            self.assertEqual(zh_sub, en_sub, f"mismatch in {section} keys")

        # Every t("...") key used in runtime code exists in both zh and en.
        used_keys = set(re.findall(r'\bt\("([^"]+)"', runtime_block))
        all_zh_keys = set(zh_pairs) | {"docTitle", "navAria"}
        all_en_keys = set(en_pairs) | {"docTitle", "navAria"}
        self.assertEqual(used_keys - all_zh_keys, set())
        self.assertEqual(used_keys - all_en_keys, set())

        # Placeholder parity ({var}) between zh and en for every key.
        for key, zh_val in zh_pairs.items():
            zh_vars = sorted(re.findall(r"\{(\w+)\}", zh_val))
            en_vars = sorted(re.findall(r"\{(\w+)\}", en_pairs[key]))
            self.assertEqual(zh_vars, en_vars, f"placeholder mismatch for {key}")

        # Coverage across all next console views, modals, shell, and usage.
        for prefix in (
            "shell.",
            "signal.",
            "sync.",
            "error.",
            "overview.",
            "members.",
            "member.field.",
            "task.field.",
            "events.col.",
            "editor.",
            "plans.",
            "activity.",
            "relations.",
            "usage.dim.",
            "usage.group.",
            "usage.dq.",
            "usage.rows.",
            "usage.savings.",
            "usage.metric.",
            "usage.card.",
        ):
            self.assertTrue(
                any(k.startswith(prefix) for k in en_pairs),
                f"missing next i18n keys for {prefix}",
            )

        # English dictionary (including core Usage) has zero Chinese characters.
        self.assertEqual(
            re.findall(r"[\u4e00-\u9fff]+", en_block),
            [],
            "next/app.js I18N.en contains Chinese characters",
        )

        # Runtime code (excluding comments) has zero hardcoded Chinese UI strings.
        runtime_no_comments = re.sub(r"/\*.*?\*/", "", runtime_block, flags=re.S)
        runtime_no_comments = re.sub(r"//.*", "", runtime_no_comments)
        self.assertEqual(
            re.findall(r"[\u4e00-\u9fff]+", runtime_no_comments),
            [],
            "next/app.js runtime code contains hardcoded Chinese UI",
        )

        # No variable shadowing of t() in next/app.js runtime code.
        self.assertIsNone(
            re.search(
                r"function\s+\w+\([^)]*\bt\b|\b(const|let|var)\s+t\b|\bt\s*=>",
                runtime_no_comments,
            ),
            "next/app.js shadows translation helper t",
        )

        # Modal close button and persistence are wired.
        self.assertIn('"close":"shell.close"', next_js)
        self.assertIn("sessionStorage.setItem(LANG_KEY, next)", next_js)
        self.assertIn("sessionStorage.getItem(LANG_KEY)", next_js)


@unittest.skipUnless(WEB_AVAILABLE, "web test dependencies unavailable")
class UsageTableEstimatedCostApiTests(unittest.TestCase):
    """CTO design acceptance tests for separate table/row cost estimation."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        fresh_start.initialize_project_root(str(self.root))
        self.db_path = self.root / ".teamcraft" / "teamcraft.db"
        self.service = QueryService(str(self.db_path))
        self.app = create_app(query_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()
        self.clock = FixedClock(datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc))
        self.conn = storage.connect(str(self.db_path))

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def ok(self, path: str, **params) -> dict:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        resp = self.client.get(
            path + ("?" + query if query else ""), headers=self.auth()
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def _new_project(self, name: str) -> str:
        repo = self.root / name
        repo.mkdir(parents=True, exist_ok=True)
        project = domain.create_project(
            self.conn, name=name, repo_path=str(repo), clock=self.clock
        )
        return project.id

    def _assert_coverage_invariant(self, totals_dto: dict) -> None:
        cov = totals_dto["estimated_cost_coverage"]
        self.assertEqual(
            cov["priced_count"] + cov["unknown_count"] + cov["excluded_count"],
            totals_dto["record_count"],
        )
        self.assertEqual(cov["excluded_count"], sum(cov["excluded"].values()))
        self.assertEqual(cov["unknown_count"], sum(cov["unknown"].values()))
        if cov["priced_count"] == 0:
            self.assertEqual(cov["status"], "unavailable")
            self.assertEqual(totals_dto["estimated_cost_by_currency"], {})
        elif cov["unknown_count"] == 0 and cov["excluded_count"] == 0:
            self.assertEqual(cov["status"], "complete")
        else:
            self.assertEqual(cov["status"], "partial")

    def test_classification_coverage_all_groups_trend_task_and_strict_separation(
        self,
    ) -> None:
        pid = self._new_project("est-mixed")
        task = domain.create_task(
            self.conn,
            project_id=pid,
            title="t-est",
            kind="ship",
            description="usage est",
            clock=self.clock,
        )
        task = domain.apply_task_event(
            self.conn,
            task.id,
            "dependencies_satisfied",
            expected_version=task.version,
            clock=self.clock,
        )
        attempt = domain.create_attempt(
            self.conn,
            task.id,
            expected_version=task.version,
            clock=self.clock,
        )
        # Register USD and EUR snapshots
        usage.record_price_snapshot(
            self.conn,
            pid,
            usage.PriceSnapshot(
                model="m-usd",
                currency="USD",
                price_version="v-usd-1",
                rates={"input": 2_000_000, "output": 4_000_000, "cache": 500_000},
                source="provider_pricing_page",
                observed_at="2026-12-10T08:00:00+00:00",
            ),
        )
        usage.record_price_snapshot(
            self.conn,
            pid,
            usage.PriceSnapshot(
                model="m-eur",
                currency="EUR",
                price_version="v-eur-1",
                rates={"input": 1_000_000, "output": 2_000_000, "cache": 0},
                source="provider_pricing_page",
                observed_at="2026-12-10T08:00:00+00:00",
            ),
        )
        # 1. Exact USD estimable (1M*2M + 500k*4M + 200k*500k = 4_100_000 microunits)
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="codex",
                model="m-usd",
                locality="cloud",
                task_id=task.id,
                attempt_id=attempt.id,
                input_tokens=1_000_000,
                output_tokens=500_000,
                cache_tokens=200_000,
                total_tokens=1_500_000,
                recorded_at="2026-12-10T09:00:00+00:00",
            ),
        )
        # 2. Exact EUR estimable (500k*1M + 250k*2M = 1_000_000 microunits)
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="claude",
                model="m-eur",
                locality="cloud",
                task_id=task.id,
                attempt_id=attempt.id,
                input_tokens=500_000,
                output_tokens=250_000,
                cache_tokens=0,
                total_tokens=750_000,
                recorded_at="2026-12-11T09:00:00+00:00",
            ),
        )
        # 3. Exact with legal 0 reported cost -> excluded.reported_cost
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="codex",
                model="m-usd",
                locality="local",
                input_tokens=100_000,
                output_tokens=50_000,
                cache_tokens=0,
                total_tokens=150_000,
                cost_microunits=0,
                currency="USD",
                price_version="bill-0",
                recorded_at="2026-12-10T09:01:00+00:00",
            ),
        )
        # 4. Non-model verifier command -> excluded.non_model
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="verifier",
                source="worktree_verification_run",
                precision="unavailable",
                locality="local",
                recorded_at="2026-12-10T09:02:00+00:00",
            ),
        )
        # 5. Model unavailable -> excluded.unavailable
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="unavailable",
                harness="codex",
                model="m-usd",
                locality="cloud",
                recorded_at="2026-12-10T09:03:00+00:00",
            ),
        )
        # 6. Precision estimated -> excluded.estimated
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="estimated",
                harness="codex",
                model="m-usd",
                locality="cloud",
                input_tokens=100_000,
                output_tokens=50_000,
                cache_tokens=0,
                total_tokens=150_000,
                recorded_at="2026-12-10T09:04:00+00:00",
            ),
        )
        # 7. Exact missing cache_tokens -> unknown.missing_tokens (never zero-filled)
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="codex",
                model="m-usd",
                locality="cloud",
                input_tokens=100_000,
                output_tokens=50_000,
                cache_tokens=None,
                total_tokens=150_000,
                recorded_at="2026-12-10T09:05:00+00:00",
            ),
        )
        # 8. Exact unpriced model -> unknown.unpriced
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="codex",
                model="m-unknown-xyz",
                locality="cloud",
                input_tokens=100_000,
                output_tokens=50_000,
                cache_tokens=0,
                total_tokens=150_000,
                recorded_at="2026-12-10T09:06:00+00:00",
            ),
        )

        body = self.ok(f"/api/v1/projects/{pid}/usage")
        totals = body["totals"]
        # Strict cost_by_currency only has the legal 0 reported record
        self.assertEqual(list(totals["cost_by_currency"].keys()), ["USD"])
        self.assertEqual(totals["cost_by_currency"]["USD"]["known_sum"], 0)
        self.assertEqual(totals["cost_by_currency"]["USD"]["known_count"], 1)

        # Separate estimated_cost_by_currency keeps USD and EUR separate
        est_by_cur = totals["estimated_cost_by_currency"]
        self.assertEqual(set(est_by_cur.keys()), {"USD", "EUR"})
        self.assertEqual(est_by_cur["USD"]["known_sum"], 4_100_000)
        self.assertEqual(est_by_cur["USD"]["known_count"], 1)
        self.assertEqual(est_by_cur["USD"]["price_versions"], ["v-usd-1"])
        self.assertEqual(est_by_cur["EUR"]["known_sum"], 1_000_000)
        self.assertEqual(est_by_cur["EUR"]["known_count"], 1)
        self.assertEqual(est_by_cur["EUR"]["price_versions"], ["v-eur-1"])

        cov = totals["estimated_cost_coverage"]
        self.assertEqual(cov["status"], "partial")
        self.assertEqual(cov["priced_count"], 2)
        self.assertEqual(cov["unknown_count"], 2)
        self.assertEqual(cov["excluded_count"], 4)
        self.assertEqual(
            cov["excluded"],
            {"reported_cost": 1, "non_model": 1, "unavailable": 1, "estimated": 1},
        )
        self.assertEqual(
            cov["unknown"],
            {"missing_tokens": 1, "unpriced": 1, "pricing_disabled": 0},
        )
        self._assert_coverage_invariant(totals)

        # All 6 breakdown dimensions + trend[] share exact same keys as totals & invariant
        for dim_name in (
            "by_role",
            "by_locality",
            "by_precision",
            "by_harness",
            "by_model",
            "by_harness_model",
        ):
            self.assertIn(dim_name, body["breakdown"])
            for g_dto in body["breakdown"][dim_name].values():
                self.assertEqual(set(g_dto), set(totals))
                self._assert_coverage_invariant(g_dto)
        for day_entry in body["trend"]:
            self.assertEqual(set(day_entry["totals"]), set(totals))
            self._assert_coverage_invariant(day_entry["totals"])

        # Task usage per_attempt also carries estimated_cost fields
        task_body = self.ok(f"/api/v1/tasks/{task.id}/usage")
        self.assertEqual(task_body["totals"]["estimated_cost_coverage"]["status"], "complete")
        self._assert_coverage_invariant(task_body["totals"])
        att_dto = task_body["per_attempt"][attempt.id]
        self.assertEqual(set(att_dto), set(task_body["totals"]))
        self.assertEqual(att_dto["estimated_cost_by_currency"]["USD"]["known_sum"], 4_100_000)
        self.assertEqual(att_dto["estimated_cost_by_currency"]["EUR"]["known_sum"], 1_000_000)
        self._assert_coverage_invariant(att_dto)
        # Strict item fields untouched, estimated_cost attached at top level
        for item in task_body["items"]:
            self.assertFalse(item["quantities"]["cost_microunits"]["available"])
            self.assertIsNone(item["price_version"])
            self.assertEqual(item["estimated_cost"]["status"], "estimated")
            self.assertNotIn("estimated_cost", item["quantities"])

        # Pagination changes items only, never totals/breakdown/trend estimates
        p0 = self.ok(f"/api/v1/projects/{pid}/usage", limit=2, offset=0)
        p1 = self.ok(f"/api/v1/projects/{pid}/usage", limit=2, offset=2)
        self.assertEqual(len(p0["items"]), 2)
        self.assertEqual(len(p1["items"]), 2)
        self.assertEqual(p0["totals"]["estimated_cost_by_currency"], est_by_cur)
        self.assertEqual(p1["totals"]["estimated_cost_by_currency"], est_by_cur)
        self.assertEqual(p0["totals"]["estimated_cost_coverage"], cov)
        self.assertEqual(p1["totals"]["estimated_cost_coverage"], cov)

        # Filters (role/locality/since) narrow estimates synchronously
        f_eur = self.ok(
            f"/api/v1/projects/{pid}/usage", since="2026-12-11T00:00:00%2B00:00"
        )
        self.assertEqual(
            list(f_eur["totals"]["estimated_cost_by_currency"].keys()), ["EUR"]
        )
        self.assertEqual(f_eur["totals"]["estimated_cost_coverage"]["status"], "complete")

    def test_zero_estimate_exact_cloud_alignment_and_price_lifecycle(self) -> None:
        pid = self._new_project("est-lifecycle")
        repo = self.root / "est-lifecycle"
        # Single exact cloud record with Qwen4-35B-A3B (default: 60k in, 360k out, 3k cache)
        usage.record_usage(
            self.conn,
            pid,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="opencode",
                model="Qwen4-35B-A3B",
                locality="cloud",
                input_tokens=1_000_000,
                output_tokens=100_000,
                cache_tokens=0,
                total_tokens=1_100_000,
                recorded_at="2026-12-10T10:00:00+00:00",
            ),
        )
        # Single-currency complete cloud scope matches exact_cloud_cost
        u0 = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertEqual(u0["totals"]["cost_by_currency"], {})
        self.assertEqual(u0["totals"]["estimated_cost_coverage"]["status"], "complete")
        self.assertEqual(
            u0["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"],
            u0["estimates"]["exact_cloud_cost"]["cost_microunits"],
        )
        self.assertEqual(
            u0["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 96_000
        )

        # Override file updates estimate immediately
        ov_path = model_prices.override_path(repo)
        ov_path.parent.mkdir(parents=True, exist_ok=True)
        ov_path.write_text(
            json.dumps(
                {
                    "price_version": "override-test-1",
                    "currency": "USD",
                    "source": "project_override",
                    "observed_at": "2026-12-10T09:00:00+00:00",
                    "models": {
                        "Qwen4-35B-A3B": {
                            "input": 200_000,
                            "output": 1_000_000,
                            "cache": 10_000,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        u1 = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertEqual(
            u1["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 300_000
        )
        self.assertEqual(
            u1["totals"]["estimated_cost_by_currency"]["USD"]["price_versions"],
            ["override-test-1"],
        )

        # Corrupt override file disables estimation cleanly without failing usage API
        ov_path.write_text("{not-json", encoding="utf-8")
        u_bad = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertEqual(u_bad["record_count"], 1)
        self.assertEqual(u_bad["totals"]["estimated_cost_by_currency"], {})
        self.assertEqual(
            u_bad["totals"]["estimated_cost_coverage"]["status"], "unavailable"
        )
        self.assertEqual(
            u_bad["totals"]["estimated_cost_coverage"]["unknown"]["pricing_disabled"], 1
        )
        self.assertEqual(
            u_bad["items"][0]["estimated_cost"]["reason"], "pricing_disabled"
        )

        # Reset (remove override) restores default
        ov_path.unlink()
        u_reset = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertEqual(
            u_reset["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 96_000
        )

        # DB registered PriceSnapshot takes precedence over project override
        usage.record_price_snapshot(
            self.conn,
            pid,
            usage.PriceSnapshot(
                model="Qwen4-35B-A3B",
                currency="USD",
                price_version="db-snap-1",
                rates={"input": 500_000, "output": 500_000, "cache": 0},
                source="provider_pricing_page",
                observed_at="2026-12-10T11:00:00+00:00",
            ),
        )
        u_db = self.ok(f"/api/v1/projects/{pid}/usage")
        self.assertEqual(
            u_db["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 550_000
        )
        self.assertEqual(
            u_db["totals"]["estimated_cost_by_currency"]["USD"]["price_versions"],
            ["db-snap-1"],
        )

        # Zero-token exact record produces explicit 0 estimate (complete, not unavailable)
        pid_zero = self._new_project("est-zero")
        usage.record_usage(
            self.conn,
            pid_zero,
            usage.UsageRecord(
                role="worker",
                source="usage_api",
                precision="exact",
                harness="opencode",
                model="Qwen4-35B-A3B",
                locality="local",
                input_tokens=0,
                output_tokens=0,
                cache_tokens=0,
                total_tokens=0,
                recorded_at="2026-12-10T10:00:00+00:00",
            ),
        )
        u_zero = self.ok(f"/api/v1/projects/{pid_zero}/usage")
        self.assertEqual(u_zero["totals"]["cost_by_currency"], {})
        self.assertEqual(
            u_zero["totals"]["estimated_cost_coverage"]["status"], "complete"
        )
        self.assertEqual(
            u_zero["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 0
        )
        self.assertEqual(u_zero["items"][0]["estimated_cost"]["cost_microunits"], 0)


if __name__ == "__main__":
    unittest.main()
