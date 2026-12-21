"""Usage pagination and compact token unit formatting tests (Classic + Next).

Covers:
1. Classic console static wiring (usageOffset, pagination query, Prev/Next
   controls, disabled state, filter/project reset, out-of-bounds clamp,
   forbidden sinks / external URL checks).
2. Next console static wiring (usageOffset, refresh pagination query,
   Prev/Next controls, i18n keys in zh/en, card ordering, out-of-bounds
   clamp, forbidden sinks / external URL checks).
3. Node execution of formatTokenCount extracted from BOTH consoles over
   boundary, rounding, trailing-zero, negative, and non-numeric values.
4. Node execution of Classic usageAmountText (token vs non-token dimensions)
   and Next usageDimText / usageQtyText / usageExactVal preserving
   unavailable/partial honesty semantics.
5. Node syntax check (`node --check`) on both shipped JS bundles and
   pagination state transition verification.
6. API pagination contract check for limit/offset/total/has_more.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

try:
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app
    from teamcraft.query import QueryService

    WEB_AVAILABLE = True
except ImportError:  # pragma: no cover
    WEB_AVAILABLE = False

from teamcraft import domain, fresh_start, storage, usage

WEB_ROOT = Path(__file__).resolve().parent.parent / "teamcraft" / "api" / "web"
CLASSIC_JS_PATH = WEB_ROOT / "app.js"
NEXT_JS_PATH = WEB_ROOT / "next" / "app.js"

FORBIDDEN_SINKS = (
    "innerHTML",
    "outerHTML",
    "document.write",
    "insertAdjacentHTML",
    "new Function",
    "eval(",
    "localStorage",
)


def _extract_fn(source: str, signature: str) -> str:
    start = source.index(signature)
    end = source.index("\n}", start) + 2
    return source[start:end]


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class UsageUnitsAndPaginationStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.classic_js = CLASSIC_JS_PATH.read_text(encoding="utf-8")
        cls.next_js = NEXT_JS_PATH.read_text(encoding="utf-8")

    def test_classic_pagination_and_unit_wiring(self) -> None:
        js = self.classic_js
        self.assertIn("usageOffset: 0,", js)
        self.assertIn("function formatTokenCount(value)", js)

        usage_start = js.index("async function viewUsage(m)")
        usage_end = js.index("async function viewApprovals(m)", usage_start)
        usage_block = js[usage_start:usage_end]

        self.assertIn('"/usage?limit=200&offset="', usage_block)
        self.assertIn("state.usageOffset", usage_block)
        self.assertIn("state.usageRole = this.value; state.usageOffset = 0; renderView();", usage_block)
        self.assertIn("state.usageLocality = this.value; state.usageOffset = 0; renderView();", usage_block)
        self.assertIn("disabled: pageOffset <= 0", usage_block)
        self.assertIn("disabled: !proj.has_more", usage_block)
        self.assertIn('tr("Previous", "上一页")', usage_block)
        self.assertIn('tr("Next", "下一页")', usage_block)
        self.assertIn("totalCount > 0 && state.usageOffset >= totalCount", usage_block)
        self.assertIn("Math.floor((totalCount - 1) / pageLimit) * pageLimit", usage_block)

        # Project switch resets usageOffset
        proj_switch = js[js.index('q("project-select").addEventListener("change"'):]
        proj_switch = proj_switch[:proj_switch.index("});") + 3]
        self.assertIn("state.usageOffset = 0;", proj_switch)

        # Safety posture preserved
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, js, f"classic app.js contains sink {sink!r}")
        self.assertIsNone(re.search(r"https?://", js))

    def test_next_pagination_and_unit_wiring(self) -> None:
        js = self.next_js
        self.assertIn("let usageOffset = 0;", js)
        self.assertIn("function formatTokenCount(value)", js)
        self.assertIn('api(path+"/usage?limit=200&offset="+usageOffset)', js)
        self.assertIn("usageTotal > 0 && usageOffset >= usageTotal", js)
        self.assertIn("Math.floor((usageTotal - 1) / usageLimit) * usageLimit", js)

        # reset() clears usageOffset (covers project switch and reconnect)
        reset_block = _extract_fn(js, "function reset() {")
        self.assertIn("usageOffset=0;", reset_block)

        # Pagination controls & card order in usageView()
        usage_block = _extract_fn(js, "function usageView() {")
        self.assertIn('t("usage.page.prev")', usage_block)
        self.assertIn('t("usage.page.next")', usage_block)
        self.assertIn('t("usage.page.range"', usage_block)
        self.assertIn('t("usage.page.empty"', usage_block)
        self.assertIn("prevBtn.disabled = pageOffset <= 0;", usage_block)
        self.assertIn("nextBtn.disabled = !u.has_more;", usage_block)
        savings_pos = usage_block.index("usageSavingsPanel(u.savings, u.estimates)")
        detail_pos = usage_block.index("usageRowsTable(u.items)")
        dq_pos = usage_block.index("usageDataQualityCard(u.data_quality, u.estimates)")
        self.assertLess(savings_pos, detail_pos)
        self.assertLess(detail_pos, dq_pos)

        # i18n keys in both zh and en
        zh_start = js.index("zh: {")
        en_start = js.index("en: {", zh_start)
        runtime_start = js.index("function readStoredLang()", en_start)
        zh_block = js[zh_start:en_start]
        en_block = js[en_start:runtime_start]
        for key in ("usage.page.prev", "usage.page.next", "usage.page.range", "usage.page.empty"):
            self.assertIn(f'"{key}":', zh_block)
            self.assertIn(f'"{key}":', en_block)

        # Safety posture preserved
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, js, f"next/app.js contains sink {sink!r}")
        self.assertIsNone(re.search(r"https?://", js))


class UsageUnitsAndPaginationNodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        cls.classic_js = CLASSIC_JS_PATH.read_text(encoding="utf-8")
        cls.next_js = NEXT_JS_PATH.read_text(encoding="utf-8")

    def _run_node(self, script: str, stdin_data: str = "") -> str:
        if self.node is None:
            self.skipTest("node unavailable")
        proc = subprocess.run(
            [self.node, "-e", script],
            input=stdin_data,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        return proc.stdout.strip()

    def test_node_syntax_check_both_js_files(self) -> None:
        if self.node is None:
            self.skipTest("node unavailable")
        for path in (CLASSIC_JS_PATH, NEXT_JS_PATH):
            proc = subprocess.run(
                [self.node, "--check", str(path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"node --check failed for {path}:\n{proc.stderr}",
            )

    def test_format_token_count_both_consoles(self) -> None:
        cases = [
            (0, "0"),
            (999, "999"),
            (1000, "1K"),
            (1500, "1.5K"),
            (10000, "10K"),
            (15551, "15.6K"),
            (999950, "1M"),
            (1312472, "1.31M"),
            (171671713, "172M"),
            (2500000000, "2.5B"),
            (1000000000000, "1T"),
            (-15551, "-15.6K"),
            (-500, "-500"),
            (None, "unavailable"),
            ("1000", "unavailable"),
        ]
        for label, source in (("classic", self.classic_js), ("next", self.next_js)):
            fn_src = _extract_fn(source, "function formatTokenCount(value) {")
            script = fn_src + """
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const results = [];
for (const [val, expected] of cases) {
  const actual = formatTokenCount(val);
  if (actual !== expected) {
    console.error("MISMATCH", val, "expected:", expected, "actual:", actual);
    process.exit(1);
  }
  results.push(actual);
}
for (const special of [undefined, NaN, Infinity, -Infinity]) {
  const actual = formatTokenCount(special);
  if (actual !== "unavailable") {
    console.error("SPECIAL MISMATCH", special, actual);
    process.exit(1);
  }
  results.push(actual);
}
const joined = results.join("|");
if (/undefined|null|NaN/.test(joined)) {
  console.error("FORBIDDEN TOKEN IN OUTPUT:", joined);
  process.exit(1);
}
console.log("ok:" + results.length);
"""
            out = self._run_node(script, json.dumps(cases))
            self.assertIn("ok:", out, f"{label} formatTokenCount failed")

    def test_classic_usage_amount_text_formats_only_token_dimensions(self) -> None:
        fn_fmt = _extract_fn(self.classic_js, "function formatTokenCount(value) {")
        fn_amt = _extract_fn(self.classic_js, "function usageAmountText(totals, name) {")
        script = "function tr(en, zh) { return en; }\n" + fn_fmt + "\n" + fn_amt + """
const totals = {
  dimensions: {
    input_tokens: { completeness: "complete", known_sum: 1312472, known_count: 3, unknown_count: 0 },
    output_tokens: { completeness: "partial", known_sum: 15551, known_count: 2, unknown_count: 1 },
    cache_tokens: { completeness: "unavailable", known_sum: null, known_count: 0, unknown_count: 3 },
    elapsed_ms: { completeness: "complete", known_sum: 15551, known_count: 3, unknown_count: 0 },
    wake_count: { completeness: "complete", known_sum: 1200, known_count: 3, unknown_count: 0 },
    cost_microunits: { completeness: "complete", known_sum: 5250250, known_count: 3, unknown_count: 0 }
  }
};
const checks = [
  ["input_tokens", "1.31M"],
  ["output_tokens", "15.6K  (partial — 1 of 3 records unknown)"],
  ["cache_tokens", "unavailable — not recorded (not zero)"],
  ["elapsed_ms", "15551"],
  ["wake_count", "1200"],
  ["cost_microunits", "5250250"]
];
for (const [dim, expected] of checks) {
  const actual = usageAmountText(totals, dim);
  if (actual !== expected) {
    console.error("MISMATCH", dim, "expected:", expected, "actual:", actual);
    process.exit(1);
  }
}
console.log("classic-amount-ok");
"""
        out = self._run_node(script)
        self.assertEqual(out, "classic-amount-ok")

    def test_next_usage_helpers_format_tokens_and_preserve_honesty(self) -> None:
        fn_fmt = _extract_fn(self.next_js, "function formatTokenCount(value) {")
        fn_dim = _extract_fn(self.next_js, "function usageDimText(d) {")
        fn_qty = _extract_fn(self.next_js, "function usageQtyText(q) {")
        fn_exact = _extract_fn(self.next_js, "function usageExactVal(v) {")
        script = """
function t(key, vars) {
  const map = {
    "usage.dim.unavailable": "unavailable (unreported, not 0)",
    "usage.dim.partial": "{sum} (partial — {count} unknown)"
  };
  let text = map[key] || key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) text = text.replaceAll("{" + k + "}", String(v));
  }
  return text;
}
""" + "\n".join((fn_fmt, fn_dim, fn_qty, fn_exact)) + """
const assertEq = (a, b, label) => {
  if (a !== b) { console.error("MISMATCH", label, "got:", a, "want:", b); process.exit(1); }
};
assertEq(usageDimText({completeness: "complete", known_sum: 171671713}), "172M", "dim complete");
assertEq(usageDimText({completeness: "partial", known_sum: 15551, unknown_count: 2}),
  "15.6K (partial — 2 unknown)", "dim partial");
assertEq(usageDimText({completeness: "unavailable", known_sum: null}),
  "unavailable (unreported, not 0)", "dim unavailable");
assertEq(usageQtyText({available: true, value: 1312472}), "1.31M", "qty available");
assertEq(usageQtyText({available: false, value: null}), "unavailable", "qty unavailable");
assertEq(usageExactVal(1000000000000), "1T", "exact val");
assertEq(usageExactVal(null), "unavailable (unreported, not 0)", "exact null");
console.log("next-helpers-ok");
"""
        out = self._run_node(script)
        self.assertEqual(out, "next-helpers-ok")

    def test_pagination_navigation_and_out_of_bounds_clamp_logic(self) -> None:
        script = """
function computePager(offset, limit, total, itemCount, hasMore) {
  let nextOffset = offset;
  let clamped = false;
  if (total === 0 && nextOffset > 0) {
    nextOffset = 0;
  } else if (total > 0 && nextOffset >= total) {
    const c = Math.floor((total - 1) / limit) * limit;
    if (c !== nextOffset) {
      nextOffset = c;
      clamped = true;
    }
  }
  return {
    offset: nextOffset,
    clamped,
    prevDisabled: nextOffset <= 0,
    nextDisabled: !hasMore,
    range: itemCount > 0 ? `${nextOffset + 1}-${nextOffset + itemCount} of ${total}` : `0 of ${total}`
  };
}
const assertEq = (a, b, label) => {
  if (a !== b) { console.error("FAIL", label, a, "!==", b); process.exit(1); }
};
// Page 1 of 450
const p1 = computePager(0, 200, 450, 200, true);
assertEq(p1.prevDisabled, true, "p1 prev");
assertEq(p1.nextDisabled, false, "p1 next");
assertEq(p1.range, "1-200 of 450", "p1 range");
// Page 2 of 450
const p2 = computePager(200, 200, 450, 200, true);
assertEq(p2.prevDisabled, false, "p2 prev");
assertEq(p2.nextDisabled, false, "p2 next");
assertEq(p2.range, "201-400 of 450", "p2 range");
// Page 3 of 450 (last page)
const p3 = computePager(400, 200, 450, 50, false);
assertEq(p3.prevDisabled, false, "p3 prev");
assertEq(p3.nextDisabled, true, "p3 next");
assertEq(p3.range, "401-450 of 450", "p3 range");
// Out-of-bounds clamp when data shrinks from 450 to 250
const oob = computePager(400, 200, 250, 0, false);
assertEq(oob.clamped, true, "oob clamped");
assertEq(oob.offset, 200, "oob offset");
// Data shrinks to 0
const empty = computePager(200, 200, 0, 0, false);
assertEq(empty.offset, 0, "empty offset");
assertEq(empty.prevDisabled, true, "empty prev");
assertEq(empty.nextDisabled, true, "empty next");
console.log("pager-ok");
"""
        out = self._run_node(script)
        self.assertEqual(out, "pager-ok")


@unittest.skipUnless(WEB_AVAILABLE, "web test dependencies unavailable")
class UsagePaginationApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-usage-page-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.service = QueryService(self.db_path)
        self.app = create_app(query_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()
        self.clock = FixedClock(datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc))
        conn = storage.connect(self.db_path)
        self.addCleanup(conn.close)
        repo = os.path.join(self.root, "repo")
        os.makedirs(repo, exist_ok=True)
        self.project_id = domain.create_project(conn, "paged", repo, clock=self.clock).id
        for idx in range(5):
            usage.record_usage(
                conn,
                self.project_id,
                usage.UsageRecord(
                    role="worker",
                    source="usage_api",
                    precision="exact",
                    harness="herdr",
                    model="m-test",
                    locality="local",
                    input_tokens=1000 * (idx + 1),
                    output_tokens=200 * (idx + 1),
                    total_tokens=1200 * (idx + 1),
                    recorded_at=f"2026-12-20T10:00:0{idx}+00:00",
                ),
            )

    def _get_page(self, limit: int, offset: int) -> dict:
        resp = self.client.get(
            f"/api/v1/projects/{self.project_id}/usage?limit={limit}&offset={offset}",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_usage_endpoint_paginates_across_pages_and_oob_offset(self) -> None:
        p1 = self._get_page(limit=2, offset=0)
        self.assertEqual(len(p1["items"]), 2)
        self.assertEqual(p1["offset"], 0)
        self.assertEqual(p1["limit"], 2)
        self.assertEqual(p1["total"], 5)
        self.assertTrue(p1["has_more"])

        p2 = self._get_page(limit=2, offset=2)
        self.assertEqual(len(p2["items"]), 2)
        self.assertEqual(p2["offset"], 2)
        self.assertTrue(p2["has_more"])
        self.assertNotEqual(p1["items"][0]["usage_id"], p2["items"][0]["usage_id"])

        p3 = self._get_page(limit=2, offset=4)
        self.assertEqual(len(p3["items"]), 1)
        self.assertEqual(p3["offset"], 4)
        self.assertFalse(p3["has_more"])

        # Out-of-bounds offset returns empty items with honest total & has_more=False
        oob = self._get_page(limit=2, offset=10)
        self.assertEqual(oob["items"], [])
        self.assertEqual(oob["total"], 5)
        self.assertFalse(oob["has_more"])


if __name__ == "__main__":
    unittest.main()
