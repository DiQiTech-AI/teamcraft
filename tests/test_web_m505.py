"""M5-05 usage/cost console contract tests (static + served shell).

Follows the M3-05 discipline: the console is checked by construction
(text-only rendering, no external resources, no new sinks) and by
behavioural string contracts specific to the Usage view:

* a Usage tab exists in the shell and routes to ``viewUsage``;
* the view only calls the authorized M5-05 query routes
  (``/projects/{id}/usage``, ``/projects/{id}/ceo/usage``,
  ``/tasks/{id}/usage``) through the guarded ``api()`` helper;
* filters are closed sets (ceo/worker/verifier, local/cloud) matching the
  core enumerations — free-text filters cannot be forged from this page;
* missing quantities render as ``unavailable`` and partial totals carry a
  visible partial badge — never a bare zero;
* failed attempts are explicitly labelled as included;
* the task detail view embeds a task-level usage section that degrades to
  "no usage recorded — unavailable, not zero".

Not covered here (recorded, not claimed): real-browser rendering and
click-through (that matrix belongs to the M3-06 Chromium suite).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app

    WEB_AVAILABLE = True
except ImportError:  # pragma: no cover
    WEB_AVAILABLE = False

WEB_ROOT = Path(__file__).resolve().parent.parent / "teamcraft" / "api" / "web"

DANGEROUS_SINKS = ("innerHTML", "outerHTML", "document.write", "eval(",
                   "new Function", "localStorage")


class UsageConsoleM505Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        cls.js = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
        cls.css = (WEB_ROOT / "style.css").read_text(encoding="utf-8")

    # -- shell wiring ---------------------------------------------------------

    def test_usage_tab_exists_without_disturbing_existing_tabs(self) -> None:
        for view in ("overview", "tasks", "agents", "ceo", "events",
                     "wakes", "approvals", "verifications"):
            self.assertIn(f'data-view="{view}"', self.html)
        self.assertIn('data-view="usage"', self.html)
        self.assertEqual(self.html.count('data-view="usage"'), 1)

    def test_view_usage_registered_and_defined_once(self) -> None:
        self.assertIn("usage: viewUsage,", self.js)
        self.assertEqual(self.js.count("async function viewUsage(m)"), 1)

    # -- route surface ----------------------------------------------------------

    def test_usage_view_calls_only_guarded_local_api_routes(self) -> None:
        usage_block = self.js[self.js.index("async function viewUsage(m)"):]
        usage_block = usage_block[:usage_block.index("async function "
                                                    "viewApprovals")]
        for path in ('"/usage?limit=200&offset="', '"/ceo/usage"'):
            self.assertIn(path, usage_block)
        self.assertIn('api("/tasks/" + enc + "/usage")', self.js)
        # every fetch still goes through API (relative /api/v1) only
        self.assertNotIn("fetch(", usage_block)
        self.assertIsNone(re.search(r"https?://", self.js))
        self.assertIsNone(re.search(r"https?://", self.html))
        self.assertIsNone(re.search(r"url\(\s*['\"]?https?://", self.css))

    # -- closed-set filters ------------------------------------------------------

    def test_filters_are_closed_sets_matching_core(self) -> None:
        from teamcraft import usage as usage_core

        match = re.search(r"const USAGE_ROLES = \[([^\]]+)\]", self.js)
        self.assertIsNotNone(match)
        roles = sorted(x.strip().strip('"') for x in match.group(1).split(","))
        self.assertEqual(roles, sorted(usage_core.USAGE_ROLES))
        match = re.search(r"const USAGE_LOCALITIES = \[([^\]]+)\]", self.js)
        self.assertIsNotNone(match)
        localities = sorted(x.strip().strip('"')
                           for x in match.group(1).split(","))
        self.assertEqual(localities, sorted(usage_core.USAGE_LOCALITIES))
        # filters flow through the guarded api() helper as query params
        self.assertIn('"&role=" + state.usageRole', self.js)
        self.assertIn('"&locality=" + state.usageLocality', self.js)

    # -- honesty labels -----------------------------------------------------------

    def test_missing_is_unavailable_never_zero_and_partial_is_visible(
            self) -> None:
        self.assertIn('"unavailable — not recorded (not zero)"', self.js)
        self.assertIn('"partial — some records unknown"', self.js)
        self.assertIn("unavailable, not zero", self.js)
        # amount text never prints null/undefined as a number
        self.assertIn('if (!d || d.completeness === "unavailable")', self.js)
        self.assertIn("never merge", self.js)  # mixed-currency refusal badge

    def test_failed_attempts_labelled_included(self) -> None:
        self.assertIn('"failed attempts included"', self.js)
        self.assertIn(
            'badge(outcome + tr(" — still counted", " — 已计入"), "bad")',
            self.js,
        )
        # task detail: usage across attempts, failures included
        self.assertIn("failures included", self.js)

    def test_currency_and_precision_labels_rendered(self) -> None:
        self.assertIn("currency_label", self.js)
        self.assertIn('[" + r.currency_label + "]', self.js)
        self.assertIn("price versions", self.js)
        self.assertIn('price_version ? " @ " + r.price_version', self.js)
        # the three precision states are distinguishable badges
        self.assertIn('r.precision === "exact"', self.js)
        self.assertIn('r.precision === "estimated"', self.js)
        self.assertIn('"bad")', self.js)

    def test_trend_renderer_uses_the_shared_totals_shape(self) -> None:
        """M5-05 QA blocker regression (static side of the contract).

        The day-trend rows must be rendered through the same helpers as
        the grand totals, fed with each bucket's ``totals`` object — the
        old parallel cell renderer read fields the API never sent and
        printed ``undefined`` costs.
        """

        block = self.js[self.js.index("async function viewUsage(m)"):]
        block = block[:block.index("async function viewApprovals")]
        self.assertIn("const dt = day.totals || {};", block)
        self.assertIn('usageAmountText(dt, "input_tokens")', block)
        self.assertIn('usageAmountText(dt, "output_tokens")', block)
        self.assertIn("usageCostText(dt)", block)
        # the divergent shape/reader is gone from the view entirely
        self.assertNotIn("usageCostText(day)", block)
        self.assertNotIn("d.value", block)
        self.assertNotIn('completeness === "partial" ? " (partial)"', block)

    def test_overall_total_label_surfaced_with_matching_tone(self) -> None:
        """Label-inconsistency fix: the derived overall verdict is shown."""

        self.assertIn("total_label", self.js)
        self.assertIn("overall: ", self.js)
        self.assertIn("function totalLabelKind(label)", self.js)
        # the ok/warn/bad tones mirror the API's complete/partial/unavailable
        self.assertIn('indexOf("partial") === 0', self.js)
        self.assertIn('indexOf("unavailable") === 0', self.js)

    # -- safety posture preserved (M3-05 invariants) ----------------------------

    def test_no_new_dangerous_sinks_anywhere_in_console(self) -> None:
        for sink in DANGEROUS_SINKS:
            self.assertNotIn(sink, self.js, f"sink {sink!r} appeared")
        self.assertNotIn("onclick=", self.html)  # handlers via addEventListener
        self.assertNotIn("<script src=\"http", self.html)

    def test_ceo_wake_card_honest_labels(self) -> None:
        self.assertIn("CEO / Wake attention", self.js)
        self.assertIn("never double-counted", self.js)
        self.assertIn("no wakes recorded", self.js)

    def test_estimated_cost_fallback_wiring_both_consoles(self) -> None:
        next_js = (WEB_ROOT / "next" / "app.js").read_text(encoding="utf-8")
        for token in (
            "estimated_cost_by_currency",
            "estimated_cost_coverage",
            "r.estimated_cost",
            "partial reported",
            "partial estimate",
            "部分上报",
            "部分预估",
            "cost (by currency)",
            "成本（按币种）",
        ):
            self.assertIn(token, self.js, f"classic app.js missing {token!r}")
        for token in (
            "estimated_cost_by_currency",
            "estimated_cost_coverage",
            "r.estimated_cost",
            "usage.cost.estimatedSuffix",
            "usage.cost.partialEstimate",
            "usage.cost.partialReported",
            "usage.cost.unavailable",
            "usage.overall.costSummary",
        ):
            self.assertIn(token, next_js, f"next/app.js missing {token!r}")

    def test_next_usage_cost_text_node_behavior(self) -> None:
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if node is None:
            self.skipTest("node unavailable")
        next_js = (WEB_ROOT / "next" / "app.js").read_text(encoding="utf-8")
        fmt_sig = "function formatUsdAmount(microunits) {"
        fmt_start = next_js.index(fmt_sig)
        fmt_src = next_js[fmt_start:next_js.index("\n}", fmt_start) + 2]
        sig = "function usageCostText(totals) {"
        start = next_js.index(sig)
        fn_src = fmt_src + "\n" + next_js[start:next_js.index("\n}", start) + 2]
        script = (
            """
const DICT = {
  en: {
    "common.listSep": ", ",
    "usage.cost.partialSuffix": " (partial)",
    "usage.cost.unavailable": "unavailable — no cost reported or estimable",
    "usage.cost.estimatedSuffix": " (estimated)",
    "usage.cost.partialEstimate": " (partial estimate, {priced}/{total}{extra})",
    "usage.cost.partialReported": " (partial reported, {known}/{total}{more})",
    "usage.cost.moreEstimable": "; {count} more estimable",
    "usage.cost.unknownCount": "{count} unknown",
    "usage.cost.excludedCount": "{count} excluded"
  },
  zh: {
    "common.listSep": "、",
    "usage.cost.partialSuffix": "（部分）",
    "usage.cost.unavailable": "unavailable — 未上报成本且无法预估",
    "usage.cost.estimatedSuffix": "（预估）",
    "usage.cost.partialEstimate": "（部分预估，{priced}/{total}{extra}）",
    "usage.cost.partialReported": "（部分上报，{known}/{total}{more}）",
    "usage.cost.moreEstimable": "；另有 {count} 条可预估",
    "usage.cost.unknownCount": "未知 {count} 条",
    "usage.cost.excludedCount": "排除 {count} 条"
  }
};
let LANG = "en";
function t(key, vars) {
  let text = (DICT[LANG] && DICT[LANG][key]) || key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      text = text.replaceAll("{" + k + "}", String(v));
    }
  }
  return text;
}
"""
            + fn_src
            + """
const payloads = {
  completeUsd: {
    cost_by_currency: {},
    estimated_cost_by_currency: { USD: { known_sum: 96000, known_count: 1, price_versions: ["openrouter-2026-12-18"] } },
    estimated_cost_coverage: { status: "complete", priced_count: 1, unknown_count: 0, excluded_count: 0 }
  },
  tinyUsd: {
    cost_by_currency: {},
    estimated_cost_by_currency: { USD: { known_sum: 12, known_count: 1, price_versions: ["v1"] } },
    estimated_cost_coverage: { status: "complete", priced_count: 1, unknown_count: 0, excluded_count: 0 }
  },
  partialEst: {
    cost_by_currency: {},
    estimated_cost_by_currency: { USD: { known_sum: 96000, known_count: 2, price_versions: ["v1"] } },
    estimated_cost_coverage: { status: "partial", priced_count: 2, unknown_count: 1, excluded_count: 0 }
  },
  reportedPriority: {
    cost_by_currency: { USD: { known_sum: 250, completeness: "complete" } },
    dimensions: { cost_microunits: { known_count: 1, unknown_count: 2 } },
    estimated_cost_by_currency: { USD: { known_sum: 96000, known_count: 2, price_versions: ["v1"] } },
    estimated_cost_coverage: { status: "partial", priced_count: 2, unknown_count: 0, excluded_count: 1 }
  },
  empty: { cost_by_currency: {} }
};
const out = { en: {}, zh: {} };
for (const lang of ["en", "zh"]) {
  LANG = lang;
  for (const [k, v] of Object.entries(payloads)) {
    const s = usageCostText(v);
    if (/undefined|null|NaN/.test(s)) { console.error("BAD", lang, k, s); process.exit(1); }
    out[lang][k] = s;
  }
}
console.log(JSON.stringify(out));
"""
        )
        proc = subprocess.run(
            [node, "-e", script], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(proc.returncode, 0, f"{proc.stdout}\n{proc.stderr}")
        res = json.loads(proc.stdout)
        self.assertIn("USD ~$0.10", res["en"]["completeUsd"])
        self.assertIn("(estimated)", res["en"]["completeUsd"])
        self.assertIn("（预估）", res["zh"]["completeUsd"])
        self.assertIn("~$0.00", res["en"]["tinyUsd"])
        self.assertIn("partial estimate, 2/3", res["en"]["partialEst"])
        self.assertIn("部分预估，2/3", res["zh"]["partialEst"])
        self.assertIn("USD 250", res["en"]["reportedPriority"])
        self.assertNotIn("96250", res["en"]["reportedPriority"])
        self.assertIn("partial reported, 1/3", res["en"]["reportedPriority"])
        self.assertIn("unavailable", res["en"]["empty"])

    # -- served shell -----------------------------------------------------------

    @unittest.skipUnless(WEB_AVAILABLE, "web test dependencies unavailable")
    def test_served_shell_exposes_usage_tab(self) -> None:
        client = TestClient(create_app(static_root=str(WEB_ROOT)))
        shell = client.get("/static/index.html")
        self.assertEqual(shell.status_code, 200)
        self.assertIn('data-view="usage"', shell.text)
        script = client.get("/static/app.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("function viewUsage", script.text)


if __name__ == "__main__":
    unittest.main()
