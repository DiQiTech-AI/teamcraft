"""Web console tests for the independent Model prices page (Classic + Next).

Covers:
1. Classic console static wiring: ``data-view="prices"`` nav tab,
   ``CLASSIC_NAV`` bilingual label, ``viewModelPrices`` handler, GET/POST
   ``/model-prices`` routes, USD/1M explanation, edit/reset/read-only/409
   handling, zero forbidden sinks or external URLs.
2. Next console static wiring: ``data-view="prices"`` nav tab, zh/en I18N
   parity, ``prices:modelPricesView`` renderer, on-demand ``loadModelPrices``
   (not forced in ``refresh()`` for other views), ``writeApi`` guard headers,
   zero forbidden sinks or external URLs.
3. Node execution of ``formatUsdRate``, ``formatUsdInput``, and
   ``parseUsdRate`` extracted from BOTH Classic and Next JS bundles across
   decimal/integer/null/zero/overflow/invalid edge cases.
4. ``node --check`` syntax validation on both JS bundles.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from teamcraft import model_prices, usage

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

WEB_ROOT = Path(__file__).resolve().parent.parent / "teamcraft" / "api" / "web"
CLASSIC_HTML_PATH = WEB_ROOT / "index.html"
CLASSIC_JS_PATH = WEB_ROOT / "app.js"
NEXT_HTML_PATH = WEB_ROOT / "next" / "index.html"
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


class ModelPricesWebStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.classic_html = CLASSIC_HTML_PATH.read_text(encoding="utf-8")
        cls.classic_js = CLASSIC_JS_PATH.read_text(encoding="utf-8")
        cls.next_html = NEXT_HTML_PATH.read_text(encoding="utf-8")
        cls.next_js = NEXT_JS_PATH.read_text(encoding="utf-8")

    def test_classic_model_prices_wiring_and_safety(self) -> None:
        self.assertEqual(self.classic_html.count('data-view="prices"'), 1)
        self.assertIn('prices: ["Model prices", "模型费用"]', self.classic_js)
        self.assertIn("prices: viewModelPrices,", self.classic_js)
        self.assertEqual(self.classic_js.count("async function viewModelPrices(m)"), 1)

        block = self.classic_js[self.classic_js.index("async function viewModelPrices(m)"):]
        for token in (
            '"/model-prices?limit=200"',
            '"/model-prices"',
            'action: "set"',
            'action: "reset_default"',
            "expected_revision: payload.revision",
            'inputmode: "decimal"',
            "formatUsdRate(",
            "formatUsdInput(",
            "parseUsdRate(",
            "pricing_status",
            "can_reset_default",
            "!item.editable",
            "e.status === 409",
            "USD per 1M tokens",
        ):
            self.assertIn(token, block, f"classic viewModelPrices missing {token!r}")

        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, self.classic_js)
            self.assertNotIn(sink, self.classic_html)
        self.assertIsNone(re.search(r"https?://", self.classic_js))
        self.assertIsNone(re.search(r"https?://", self.classic_html))

    def test_next_model_prices_wiring_i18n_and_safety(self) -> None:
        self.assertEqual(self.next_html.count('data-view="prices"'), 1)
        self.assertIn("prices:modelPricesView", self.next_js)
        self.assertIn('prices:"模型费用"', self.next_js)
        self.assertIn('prices:"Model Prices"', self.next_js)
        self.assertIn('"/model-prices?limit=200"', self.next_js)
        self.assertIn('"/model-prices"', self.next_js)
        self.assertIn("async function writeApi(", self.next_js)
        self.assertIn('"X-CSRF-Token"', self.next_js)
        self.assertIn('"Idempotency-Key"', self.next_js)
        self.assertIn("crypto.randomUUID()", self.next_js)
        self.assertIn('action: "set"', self.next_js)
        self.assertIn('action: "reset_default"', self.next_js)
        self.assertIn('if (next === "prices") loadModelPrices();', self.next_js)
        self.assertIn('inputmode", "decimal"', self.next_js)

        # refresh() does not unconditionally fetch model-prices for other views
        refresh_block = _extract_fn(self.next_js, "async function refresh() {")
        self.assertNotIn("/model-prices", refresh_block)

        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, self.next_js)
            self.assertNotIn(sink, self.next_html)
        self.assertIsNone(re.search(r"https?://", self.next_js))
        self.assertIsNone(re.search(r"https?://", self.next_html))


class ModelPricesWebNodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        cls.classic_js = CLASSIC_JS_PATH.read_text(encoding="utf-8")
        cls.next_js = NEXT_JS_PATH.read_text(encoding="utf-8")

    def _run_node(self, script: str) -> str:
        if self.node is None:
            self.skipTest("node unavailable")
        proc = subprocess.run(
            [self.node, "-e", script],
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

    def test_node_syntax_check_both_bundles(self) -> None:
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
                proc.returncode, 0, f"node --check failed for {path}: {proc.stderr}"
            )

    def test_decimal_parse_and_format_helpers_both_consoles(self) -> None:
        for label, source in (("classic", self.classic_js), ("next", self.next_js)):
            with self.subTest(console=label):
                prelude = "\n".join([
                    "const MAX_RATE_MICROUNITS = 1000000000000n;",
                    "const USD_DECIMAL_RE = /^\\d+(?:\\.\\d{1,6})?$/;",
                    _extract_fn(source, "function formatUsdInput(microunits) {"),
                    _extract_fn(source, "function formatUsdRate(microunits) {"),
                    _extract_fn(source, "function parseUsdRate(raw) {"),
                ])
                script = prelude + """
const out = {
  fmt: {
    nil: formatUsdRate(null),
    undef: formatUsdRate(undefined),
    zero: formatUsdRate(0),
    oneMicro: formatUsdRate(1),
    eight: formatUsdRate(8000000),
    pointFour: formatUsdRate(400000),
    deepseekCache: formatUsdRate(16500),
    maxVal: formatUsdRate(1000000000000),
    neg: formatUsdRate(-5),
    flt: formatUsdRate(1.5),
  },
  inp: {
    nil: formatUsdInput(null),
    zero: formatUsdInput(0),
    pointFour: formatUsdInput(400000),
    deepseekCache: formatUsdInput(16500),
  },
  parseOk: {
    empty: parseUsdRate(""),
    spaces: parseUsdRate("   "),
    zero: parseUsdRate("0"),
    zeroDec: parseUsdRate("0.000000"),
    oneMicro: parseUsdRate("0.000001"),
    eight: parseUsdRate("8"),
    pointFour: parseUsdRate("0.4"),
    deepseekCache: parseUsdRate("0.0165"),
    noFloatErr1: parseUsdRate("0.14"),
    noFloatErr2: parseUsdRate("19.99"),
    noFloatErr3: parseUsdRate("999999.999999"),
    maxExact: parseUsdRate("1000000"),
  },
  parseBad: {
    neg: parseUsdRate("-1"),
    plus: parseUsdRate("+1"),
    sci: parseUsdRate("1e3"),
    sciLower: parseUsdRate("1e-3"),
    tooManyDec: parseUsdRate("0.0000001"),
    leadingDot: parseUsdRate(".5"),
    trailingDot: parseUsdRate("5."),
    alpha: parseUsdRate("abc"),
    overflow: parseUsdRate("1000000.000001"),
  },
};
console.log(JSON.stringify(out));
"""
                res = json.loads(self._run_node(script))
                self.assertEqual(res["fmt"]["nil"], "unavailable")
                self.assertEqual(res["fmt"]["undef"], "unavailable")
                self.assertEqual(res["fmt"]["zero"], "$0")
                self.assertEqual(res["fmt"]["oneMicro"], "$0.000001")
                self.assertEqual(res["fmt"]["eight"], "$8")
                self.assertEqual(res["fmt"]["pointFour"], "$0.4")
                self.assertEqual(res["fmt"]["deepseekCache"], "$0.0165")
                self.assertEqual(res["fmt"]["maxVal"], "$1000000")
                self.assertEqual(res["fmt"]["neg"], "unavailable")
                self.assertEqual(res["fmt"]["flt"], "unavailable")

                self.assertEqual(res["inp"]["nil"], "")
                self.assertEqual(res["inp"]["zero"], "0")
                self.assertEqual(res["inp"]["pointFour"], "0.4")
                self.assertEqual(res["inp"]["deepseekCache"], "0.0165")

                self.assertEqual(res["parseOk"]["empty"], {"ok": True, "value": None})
                self.assertEqual(res["parseOk"]["spaces"], {"ok": True, "value": None})
                self.assertEqual(res["parseOk"]["zero"], {"ok": True, "value": 0})
                self.assertEqual(res["parseOk"]["zeroDec"], {"ok": True, "value": 0})
                self.assertEqual(res["parseOk"]["oneMicro"], {"ok": True, "value": 1})
                self.assertEqual(res["parseOk"]["eight"], {"ok": True, "value": 8_000_000})
                self.assertEqual(res["parseOk"]["pointFour"], {"ok": True, "value": 400_000})
                self.assertEqual(res["parseOk"]["deepseekCache"], {"ok": True, "value": 16_500})
                self.assertEqual(res["parseOk"]["noFloatErr1"], {"ok": True, "value": 140_000})
                self.assertEqual(res["parseOk"]["noFloatErr2"], {"ok": True, "value": 19_990_000})
                self.assertEqual(
                    res["parseOk"]["noFloatErr3"], {"ok": True, "value": 999_999_999_999}
                )
                self.assertEqual(
                    res["parseOk"]["maxExact"], {"ok": True, "value": 1_000_000_000_000}
                )

                for name, bad in res["parseBad"].items():
                    self.assertIs(bad["ok"], False, f"{label}: {name} should be rejected")


class _ModelPricesE2EBase(m306._E2EBase):
    """Isolated temporary root + DB + loopback backend + Chrome tab."""

    project_name = "prices-e2e"
    team_id = "team-prices-e2e"

    def _after_project(self) -> None:
        # Local Qwen usage record: default rates = 1M*60k + 100k*360k = 96_000.
        usage.record_usage(
            self.conn,
            self.project_id,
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
                recorded_at="2026-12-20T12:00:00+00:00",
            ),
        )
        # Divergent registered snapshots on two aliases of gemini-4-neon
        # -> must render unavailable + registered_alias_rates_differ + read-only.
        usage.record_price_snapshot(
            self.conn,
            self.project_id,
            usage.PriceSnapshot(
                model="gemini-4-neon",
                currency="USD",
                price_version="reg-e2e-1",
                rates={"input": 2_000_000, "output": 10_000_000, "cache": 100_000},
                source="provider_pricing_page",
                observed_at="2026-12-20T12:00:00+00:00",
            ),
        )
        usage.record_price_snapshot(
            self.conn,
            self.project_id,
            usage.PriceSnapshot(
                model="gemini-4-neon-medium",
                currency="USD",
                price_version="reg-e2e-1",
                rates={"input": 3_500_000, "output": 16_000_000, "cache": 175_000},
                source="provider_pricing_page",
                observed_at="2026-12-20T12:01:00+00:00",
            ),
        )

    def _row_info(self, model_name: str) -> dict[str, object]:
        expr = (
            "(function(name){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const code = tr.querySelector('code');"
            "  if (code && code.textContent.trim() === name) {"
            "    const btns = Array.from(tr.querySelectorAll('button')).map(b => ({"
            "      text: b.textContent.trim(), disabled: !!b.disabled"
            "    }));"
            "    return JSON.stringify({found: true, text: tr.innerText, buttons: btns});"
            "  }"
            "}"
            "return JSON.stringify({found: false, text: '', buttons: []});"
            f"}})({json.dumps(model_name)})"
        )
        return json.loads(str(self.page.js(expr)))

    def _click_row_button(self, model_name: str, button_index: int) -> None:
        expr = (
            "(function(name, idx){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const code = tr.querySelector('code');"
            "  if (code && code.textContent.trim() === name) {"
            "    const btns = tr.querySelectorAll('button');"
            "    const b = btns[idx];"
            "    if (!b || b.disabled) return '';"
            "    return window.__e2e.centre(b);"
            "  }"
            "}"
            "return '';"
            f"}})({json.dumps(model_name)}, {button_index})"
        )
        raw = str(self.page.js(expr))
        self.assertTrue(
            raw,
            f"enabled button #{button_index} not found in row {model_name!r}",
        )
        self.page._click_rect(raw)

    def _fill_price_editor_inputs(
        self, inp: str, out: str, cache: str
    ) -> None:
        expr = (
            "(function(vIn, vOut, vCache){"
            "const fields = document.querySelectorAll('#main form input[inputmode=\"decimal\"]');"
            "if (fields.length < 3) return 'missing:' + fields.length;"
            "const vals = [vIn, vOut, vCache];"
            "for (let i = 0; i < 3; i++) {"
            "  fields[i].value = vals[i];"
            "  fields[i].dispatchEvent(new Event('input', {bubbles: true}));"
            "}"
            "return 'ok';"
            f"}})({json.dumps(inp)}, {json.dumps(out)}, {json.dumps(cache)})"
        )
        self.assertEqual("ok", self.page.js(expr))

    def _click_editor_submit(self) -> None:
        expr = (
            "(function(){"
            "const form = document.querySelector('#main form');"
            "if (!form) return '';"
            "const btn = form.querySelector('button[type=\"submit\"]') || form.querySelector('button');"
            "if (!btn || btn.disabled) return '';"
            "return window.__e2e.centre(btn);"
            "})()"
        )
        raw = str(self.page.js(expr))
        self.assertTrue(raw, "enabled price editor submit button not found")
        self.page._click_rect(raw)

    def _assert_no_browser_errors(self) -> None:
        self.page.drain()
        self.assertEqual(
            self.page.exceptions,
            [],
            f"unexpected browser JS exceptions: {self.page.exceptions}",
        )
        self.assertEqual(
            self.page.dialogs,
            [],
            f"unexpected browser JS dialogs: {self.page.dialogs}",
        )


@m306.requires_e2e
class ClassicModelPricesE2ETests(_ModelPricesE2EBase):
    """Real headless Chrome E2E test for Classic Console Model prices page."""

    def test_classic_prices_edit_save_recalculates_usage_reset_and_divergent_registered(
        self,
    ) -> None:
        self.open_console()
        self.login()
        self.select_project()

        # Navigate to Model prices tab
        self.page.click_css('#nav button[data-view="prices"]')
        self.page.wait(
            "__e2e.mainText().indexOf('USD per 1M tokens') !== -1 && "
            "__e2e.mainText().indexOf('Qwen4-35B-A3B') !== -1",
            what="Classic model prices table rendered",
        )

        # No override file written on read
        ov_path = model_prices.override_path(self.root)
        self.assertFalse(ov_path.exists())

        # Default Qwen USD/1M rates displayed
        qwen0 = self._row_info("Qwen4-35B-A3B")
        self.assertTrue(qwen0["found"])
        self.assertIn("$0.06", qwen0["text"])
        self.assertIn("$0.36", qwen0["text"])
        self.assertIn("$0.003", qwen0["text"])
        self.assertIs(qwen0["buttons"][0]["disabled"], False)  # Edit
        self.assertIs(qwen0["buttons"][1]["disabled"], True)   # Reset default

        # Divergent registered group fails closed in UI (unavailable + reason + read-only)
        neon = self._row_info("gemini-4-neon")
        self.assertTrue(neon["found"])
        self.assertIn("unavailable", neon["text"])
        self.assertIn("registered_alias_rates_differ", neon["text"])
        self.assertNotIn("$2", neon["text"])
        self.assertNotIn("$3.5", neon["text"])
        self.assertIs(neon["buttons"][0]["disabled"], True)
        self.assertIs(neon["buttons"][1]["disabled"], True)

        # Baseline Usage estimate before override
        u0 = self.api_get(f"/api/v1/projects/{self.project_id}/usage")
        self.assertEqual(u0["savings"]["avoided_cloud_cost_microunits"], 96_000)

        # Click Edit on Qwen4-35B-A3B, enter new rates, Save
        self._click_row_button("Qwen4-35B-A3B", 0)
        self.page.wait(
            "document.querySelectorAll('#main form input[inputmode=\"decimal\"]').length === 3",
            what="Classic price editor form opened",
        )
        self._fill_price_editor_inputs("0.2", "1", "0.01")
        self._click_editor_submit()

        # Table re-renders with updated effective rates & enabled Reset button
        self.page.wait(
            "(function(){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const c = tr.querySelector('code');"
            "  if (c && c.textContent.trim() === 'Qwen4-35B-A3B') {"
            "    const btns = tr.querySelectorAll('button');"
            "    return tr.innerText.indexOf('$0.2') !== -1 && "
            "      tr.innerText.indexOf('$1') !== -1 && "
            "      btns.length >= 2 && !btns[1].disabled;"
            "  }"
            "}"
            "return false;"
            "})()",
            what="Classic Qwen row updated after Save",
        )

        # Override file written inside isolated temp root with canonical + aliases
        self.assertTrue(ov_path.is_file())
        doc = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertEqual(
            doc["models"]["Qwen4-35B-A3B"],
            {"input": 200_000, "output": 1_000_000, "cache": 10_000},
        )
        self.assertEqual(
            doc["models"]["qwen4/Qwen4-35B-A3B"],
            {"input": 200_000, "output": 1_000_000, "cache": 10_000},
        )

        # Usage estimate recalculated immediately (1M*200k + 100k*1M = 300_000 = $0.30)
        u1 = self.api_get(f"/api/v1/projects/{self.project_id}/usage")
        self.assertEqual(u1["savings"]["avoided_cloud_cost_microunits"], 300_000)

        # Check Usage view in Classic UI reflects updated estimate in cost columns, then return
        self.page.click_css('#nav button[data-view="usage"]')
        self.page.wait(
            "__e2e.mainText().indexOf('~$0.3000') !== -1 && "
            "__e2e.mainText().indexOf('300000 microunits') !== -1 && "
            "__e2e.mainText().indexOf('(estimated)') !== -1",
            what="Classic Usage tab shows recalculated ~$0.3000 estimated cost column",
        )
        self.assertEqual(u1["totals"]["cost_by_currency"], {})
        self.assertEqual(
            u1["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 300_000
        )
        self.page.click_css('#nav button[data-view="prices"]')
        self.page.wait(
            "__e2e.mainText().indexOf('Qwen4-35B-A3B') !== -1 && "
            "__e2e.mainText().indexOf('$0.2') !== -1",
            what="Classic prices tab reloaded with override",
        )

        # Click Reset default on Qwen4-35B-A3B
        self._click_row_button("Qwen4-35B-A3B", 1)
        self.page.wait(
            "(function(){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const c = tr.querySelector('code');"
            "  if (c && c.textContent.trim() === 'Qwen4-35B-A3B') {"
            "    const btns = tr.querySelectorAll('button');"
            "    return tr.innerText.indexOf('$0.2') === -1 && "
            "      tr.innerText.indexOf('$0.06') !== -1 && "
            "      btns.length >= 2 && btns[1].disabled;"
            "  }"
            "}"
            "return false;"
            "})()",
            what="Classic Qwen row restored to default after Reset",
        )

        doc_after = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertNotIn("Qwen4-35B-A3B", doc_after["models"])
        u2 = self.api_get(f"/api/v1/projects/{self.project_id}/usage")
        self.assertEqual(u2["savings"]["avoided_cloud_cost_microunits"], 96_000)
        self.assertEqual(u2["totals"]["cost_by_currency"], {})
        self.assertEqual(
            u2["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 96_000
        )
        self.page.click_css('#nav button[data-view="usage"]')
        self.page.wait(
            "__e2e.mainText().indexOf('~$0.0960') !== -1 && "
            "__e2e.mainText().indexOf('96000 microunits') !== -1",
            what="Classic Usage tab restored to ~$0.0960 after Reset",
        )
        self._assert_no_browser_errors()


@m306.requires_e2e
class NextModelPricesE2ETests(_ModelPricesE2EBase):
    """Real headless Chrome E2E test for Next Console Model prices page."""

    @property
    def next_console_url(self) -> str:
        return f"{self.backend.base_url}/static/next/index.html"

    def _open_next_and_login(self) -> None:
        self.page.open(self.next_console_url)
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="Next Console login form visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(self.project_id)})",
            what="Next Console connected and project loaded",
        )
        self.assertEqual(
            "ok",
            self.page.rpc("setSelect", "#project-select", self.project_id),
        )
        self.page.wait(
            "document.getElementById('main').innerText.trim().length > 0",
            what="Next Console overview rendered",
        )

    def test_next_prices_edit_save_recalculates_usage_reset_and_divergent_registered(
        self,
    ) -> None:
        self._open_next_and_login()

        # Navigate to Model prices tab
        self.page.click_css('#nav button[data-view="prices"]')
        self.page.wait(
            'document.querySelector(\'#nav button[data-view="prices"]\')'
            '.getAttribute("aria-current") === "page" && '
            "__e2e.mainText().indexOf('Qwen4-35B-A3B') !== -1",
            what="Next model prices table rendered",
        )

        # Default Qwen USD/1M rates displayed
        qwen0 = self._row_info("Qwen4-35B-A3B")
        self.assertTrue(qwen0["found"])
        self.assertIn("$0.06", qwen0["text"])
        self.assertIn("$0.36", qwen0["text"])
        self.assertIn("$0.003", qwen0["text"])
        self.assertIs(qwen0["buttons"][0]["disabled"], False)
        self.assertIs(qwen0["buttons"][1]["disabled"], True)

        # Divergent registered group fails closed in Next UI
        neon = self._row_info("gemini-4-neon")
        self.assertTrue(neon["found"])
        self.assertIn("unavailable", neon["text"])
        self.assertIn("registered_alias_rates_differ", neon["text"])
        self.assertNotIn("$2", neon["text"])
        self.assertNotIn("$3.5", neon["text"])
        self.assertIs(neon["buttons"][0]["disabled"], True)
        self.assertIs(neon["buttons"][1]["disabled"], True)

        # Edit Qwen4-35B-A3B, enter new rates, Save
        self._click_row_button("Qwen4-35B-A3B", 0)
        self.page.wait(
            "document.querySelectorAll('#main form input[inputmode=\"decimal\"]').length === 3",
            what="Next price editor form opened",
        )
        self._fill_price_editor_inputs("0.2", "1", "0.01")
        self._click_editor_submit()

        self.page.wait(
            "(function(){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const c = tr.querySelector('code');"
            "  if (c && c.textContent.trim() === 'Qwen4-35B-A3B') {"
            "    const btns = tr.querySelectorAll('button');"
            "    return tr.innerText.indexOf('$0.2') !== -1 && "
            "      tr.innerText.indexOf('$1') !== -1 && "
            "      btns.length >= 2 && !btns[1].disabled;"
            "  }"
            "}"
            "return false;"
            "})()",
            what="Next Qwen row updated after Save",
        )

        ov_path = model_prices.override_path(self.root)
        self.assertTrue(ov_path.is_file())
        doc = json.loads(ov_path.read_text(encoding="utf-8"))
        self.assertEqual(
            doc["models"]["Qwen4-35B-A3B"],
            {"input": 200_000, "output": 1_000_000, "cache": 10_000},
        )
        u1 = self.api_get(f"/api/v1/projects/{self.project_id}/usage")
        self.assertEqual(u1["savings"]["avoided_cloud_cost_microunits"], 300_000)
        self.assertEqual(u1["totals"]["cost_by_currency"], {})
        self.assertEqual(
            u1["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 300_000
        )

        # Verify Next Usage view shows recalculated ~$0.3000 in grouped cost columns & details
        self.page.click_css('#nav button[data-view="usage"]')
        self.page.wait(
            "__e2e.mainText().indexOf('~$0.3000') !== -1 && "
            "__e2e.mainText().indexOf('300000 microunits') !== -1",
            what="Next Usage tab shows recalculated ~$0.3000 estimated cost columns",
        )
        self.page.click_css('#nav button[data-view="prices"]')
        self.page.wait(
            "__e2e.mainText().indexOf('Qwen4-35B-A3B') !== -1 && "
            "__e2e.mainText().indexOf('$0.2') !== -1",
            what="Next prices tab reloaded with override",
        )

        # Reset default on Qwen4-35B-A3B
        self._click_row_button("Qwen4-35B-A3B", 1)
        self.page.wait(
            "(function(){"
            "for (const tr of document.querySelectorAll('#main table tr')) {"
            "  const c = tr.querySelector('code');"
            "  if (c && c.textContent.trim() === 'Qwen4-35B-A3B') {"
            "    const btns = tr.querySelectorAll('button');"
            "    return tr.innerText.indexOf('$0.2') === -1 && "
            "      tr.innerText.indexOf('$0.06') !== -1 && "
            "      btns.length >= 2 && btns[1].disabled;"
            "  }"
            "}"
            "return false;"
            "})()",
            what="Next Qwen row restored to default after Reset",
        )

        u2 = self.api_get(f"/api/v1/projects/{self.project_id}/usage")
        self.assertEqual(u2["savings"]["avoided_cloud_cost_microunits"], 96_000)
        self.assertEqual(u2["totals"]["cost_by_currency"], {})
        self.assertEqual(
            u2["totals"]["estimated_cost_by_currency"]["USD"]["known_sum"], 96_000
        )
        self.page.click_css('#nav button[data-view="usage"]')
        self.page.wait(
            "__e2e.mainText().indexOf('~$0.0960') !== -1 && "
            "__e2e.mainText().indexOf('96000 microunits') !== -1",
            what="Next Usage tab restored to ~$0.0960 after Reset",
        )
        self._assert_no_browser_errors()


if __name__ == "__main__":
    unittest.main()
