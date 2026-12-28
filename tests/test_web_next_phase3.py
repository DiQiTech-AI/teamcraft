"""Phase 3 Next UI Configuration Center static contract + isolated Headless Chrome E2E tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from teamcraft import domain, providers, storage
from teamcraft.api.app import create_app
from teamcraft.api.query import QueryService
from teamcraft.api.security import SessionTokenStore

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

REPO_ROOT = Path(__file__).resolve().parents[1]
NEXT_DIR = REPO_ROOT / "teamcraft" / "api" / "web"
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"

ALL_NEXT_ASSETS = (
    "index.html",
    "style.css",
    "relationships.css",
    "relationships.js",
    "topology.css",
    "topology.js",
    "config.js",
    "app.js",
)

FORBIDDEN_SINKS = (
    "innerHTML",
    "outerHTML",
    "document.write",
    "insertAdjacentHTML",
    "eval(",
    "new Function",
    "localStorage",
    "sessionStorage.clear()",
)

FORBIDDEN_STRINGS = (
    "覆盖度",
    "80%",
    "省 80",
)


def _read_next(name: str) -> str:
    path = NEXT_DIR / name
    if not path.is_file():
        raise AssertionError(f"missing Next asset: {path}")
    return path.read_text(encoding="utf-8")


class Phase3StaticContractTests(unittest.TestCase):
    def test_navigation_script_order_and_wheel_ci(self) -> None:
        html = _read_next("index.html")
        self.assertEqual(html.count('data-view="config"'), 1)
        self.assertEqual(html.count('data-view="prices"'), 1)
        for legacy in ("overview", "agents", "milestones", "events", "usage"):
            self.assertEqual(html.count(f'data-view="{legacy}"'), 1)

        rel_idx = html.index("relationships.js")
        topo_idx = html.index("topology.js")
        cfg_idx = html.index("config.js")
        app_idx = html.index("app.js")
        self.assertLess(rel_idx, topo_idx)
        self.assertLess(topo_idx, cfg_idx)
        self.assertLess(cfg_idx, app_idx)

        ci_text = CI_YML.read_text(encoding="utf-8")
        self.assertIn("teamcraft/api/web/config.js", ci_text)
        self.assertIn("teamcraft/api/web/logo.png", ci_text)
        self.assertTrue((NEXT_DIR / "logo.png").is_file())
        self.assertIn('src="logo.png"', html)
        self.assertIn('href="logo.png"', html)
        self.assertIn('id="github-link"', html)
        self.assertIn('href="https://github.com/DiQiTech-AI/teamcraft"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)

    def test_security_sinks_urls_and_forbidden_strings_across_all_next_assets(self) -> None:
        allowed_html_urls = {"https://github.com/DiQiTech-AI/teamcraft"}
        for asset in ALL_NEXT_ASSETS:
            text = _read_next(asset)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"forbidden sink {sink!r} in {asset}")
            for bad in FORBIDDEN_STRINGS:
                self.assertNotIn(bad, text, f"forbidden string {bad!r} in {asset}")
            found = set(re.findall(r"https?://[^\s\"'<>)]+", text))
            unexpected = found - allowed_html_urls if asset == "index.html" else found
            self.assertEqual(unexpected, set(), f"unexpected external URL in {asset}: {sorted(unexpected)}")

    def test_member_alert_ux_static_contracts(self) -> None:
        topo_css = _read_next("topology.css")
        style_css = _read_next("style.css")
        app_js = _read_next("app.js")
        topo_js = _read_next("topology.js")

        for selector in (
            ".topo-tone-warn .topo-pulse-ring",
            ".topo-tone-bad .topo-pulse-ring",
            ".topo-node.topo-tone-warn.topo-has-alert .topo-node-bg",
            ".topo-node.topo-tone-bad.topo-has-alert .topo-node-bg",
            ".topo-alert-pill",
            ".topo-alert-text",
        ):
            self.assertIn(selector, topo_css)

        for selector in (
            ".tag.attention-pulse::before",
            ".member-alert-hint",
        ):
            self.assertIn(selector, style_css)

        zh_start = app_js.index("zh: {")
        en_start = app_js.index("en: {", zh_start)
        runtime_start = app_js.index("function readStoredLang()", en_start)
        zh_block = app_js[zh_start:en_start]
        en_block = app_js[en_start:runtime_start]

        for key in (
            "topo.alert.needs_human",
            "topo.alert.blocked",
            "topo.alert.verifying",
            "topo.alert.failed",
            "topo.legend.attention",
        ):
            self.assertIn(f'"{key}":', zh_block, f"expected zh I18N key {key}")
            self.assertIn(f'"{key}":', en_block, f"expected en I18N key {key}")
            self.assertIn(f'"{key}"', topo_js, f"expected fallback label for {key}")

    def test_i18n_symmetry_placeholders_and_no_runtime_chinese(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node unavailable")
        app_js = _read_next("app.js")
        js_files = sorted(NEXT_DIR.glob("*.js"))
        self.assertGreaterEqual(len(js_files), 4)

        # localizeRelationshipsPanel DOM reverse-mapping must be completely removed
        self.assertNotIn("localizeRelationshipsPanel", app_js)

        # Extract exact I18N dictionary block from app.js
        start = app_js.index("const I18N = {")
        end = app_js.index("function readStoredLang()", start)
        i18n_src = app_js[start:end]
        app_runtime_only = app_js[:start] + app_js[end:]

        # Check every Next .js file: syntax, dangerous sinks, zero runtime Chinese, zero `t` shadowing
        for js_path in js_files:
            name = js_path.name
            raw_text = js_path.read_text(encoding="utf-8")
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, raw_text, f"forbidden sink {sink!r} in {name}")
            runtime_text = app_runtime_only if name == "app.js" else raw_text
            self.assertIsNone(
                re.search(r"[\u4e00-\u9fff]", runtime_text),
                f"hardcoded Chinese character found in runtime code of {name}",
            )
            self.assertIsNone(
                re.search(r"\bfunction\s+\w*\s*\([^)]*\bt\b", runtime_text),
                f"function parameter shadows `t` in {name}",
            )
            self.assertIsNone(
                re.search(r"\b(?:const|let|var)\s+t\s*=", runtime_text),
                f"local variable shadows `t` in {name}",
            )
            self.assertIsNone(
                re.search(r"(?:\([^()\n]*\bt\b[^()\n]*\)|\bt\b)\s*=>", runtime_text),
                f"arrow parameter shadows `t` in {name}",
            )
            proc = subprocess.run(
                [node, "--check", str(js_path)],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")

        # Verify zh/en key & placeholder symmetry
        script = i18n_src + """
const zhKeys = Object.keys(I18N.zh).sort();
const enKeys = Object.keys(I18N.en).sort();
if (JSON.stringify(zhKeys) !== JSON.stringify(enKeys)) {
  const onlyZh = zhKeys.filter(k => !enKeys.includes(k));
  const onlyEn = enKeys.filter(k => !zhKeys.includes(k));
  console.error("KEY_MISMATCH", JSON.stringify({onlyZh, onlyEn}));
  process.exit(2);
}
const ph = s => (String(s).match(/\\{[a-zA-Z0-9_]+\\}/g) || []).sort();
for (const k of zhKeys) {
  const zv = I18N.zh[k], ev = I18N.en[k];
  if (typeof zv === "string") {
    if (/[\\u4e00-\\u9fff]/.test(ev)) { console.error("ZH_IN_EN", k); process.exit(3); }
    if (JSON.stringify(ph(zv)) !== JSON.stringify(ph(ev))) {
      console.error("PH_MISMATCH", k); process.exit(4);
    }
  } else if (zv && typeof zv === "object") {
    const zsk = Object.keys(zv).sort(), esk = Object.keys(ev).sort();
    if (JSON.stringify(zsk) !== JSON.stringify(esk)) {
      console.error("SUBKEY_MISMATCH", k); process.exit(5);
    }
  }
}
console.log("I18N_OK", zhKeys.length);
"""
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("I18N_OK", proc.stdout)

    def test_relationships_js_standalone_and_i18n_behavior(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node unavailable")
        rel_src = _read_next("relationships.js")
        app_js = _read_next("app.js")
        start = app_js.index("const I18N = {")
        end = app_js.index("function readStoredLang()", start)
        i18n_src = app_js[start:end]

        harness = i18n_src + """
function makeEl(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    className: "",
    textContent: "",
    value: "",
    attrs: {},
    children: [],
    listeners: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    append(...items) {
      for (const it of items) {
        this.children.push(it);
        if (this.tagName === "SELECT" && this.children.length === 1 && !this.value) {
          this.value = it.value;
        }
      }
    },
    replaceChildren(...items) { this.children = [...items]; },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    dispatch(ev) { for (const fn of (this.listeners[ev] || [])) fn(); }
  };
  return el;
}
global.window = {};
global.document = { createElement: makeEl };
global.Option = function(text, value) { return { text, value }; };
""" + rel_src + """
function collectText(el) {
  let out = [];
  if (el.textContent) out.push(el.textContent);
  for (const c of (el.children || [])) out.push(...collectText(c));
  return out;
}
const members = [
  { name: "ceo", role: "ceo", pane_id: "p0", from_pane_id: null, task_id: "t0", task_title: "Plan" },
  { name: "dev1", role: "developer", pane_id: "p1", from_pane_id: "p0", task_id: "t1", task_title: "Build" },
  { name: "dev2", role: "developer", pane_id: "p2", from_pane_id: "p0", task_id: "t1", task_title: "Build" },
  { name: "solo", role: "tester", pane_id: "p3", from_pane_id: null, task_id: "t2", task_title: "Verify" }
];
const graph = {
  nodes: [
    { id: "t0", title: "Plan", status: "done", depends_on: [] },
    { id: "t1", title: "Build", status: "active", depends_on: ["t0", "t_missing"] },
    { id: "t2", title: "Verify", status: "queued", depends_on: [] }
  ]
};
// 1. Standalone call without translate callback -> English fallback, no throw
const standalonePanel = window.teamRelationships([], { nodes: [] });
const standaloneText = collectText(standalonePanel).join(" | ");
if (!standaloneText.includes("Relationships") || !standaloneText.includes("No registered members")) {
  console.error("STANDALONE_FAIL", standaloneText); process.exit(10);
}
// 2. English translate callback with multi-owner separator & member switch
const enT = k => I18N.en[k] ?? k;
const enPanel = window.teamRelationships(members, graph, enT);
const picker = enPanel.children[0].children[1];
if (picker.attrs["aria-label"] !== I18N.en["relations.pickerAria"]) {
  console.error("ARIA_FAIL", picker.attrs["aria-label"]); process.exit(11);
}
picker.value = "dev1";
picker.dispatch("change");
const enDevText = collectText(enPanel).join(" | ");
if (!enDevText.includes("dev1, dev2") || !enDevText.includes(I18N.en["relations.spawnedPane"])
    || !enDevText.includes(I18N.en["relations.depSatisfied"])
    || !enDevText.includes(I18N.en["relations.upstreamTask"])) {
  console.error("EN_RENDER_FAIL", enDevText); process.exit(12);
}
// Switch to solo -> empty links stays English
picker.value = "solo";
picker.dispatch("change");
const enSoloText = collectText(enPanel).join(" | ");
if (!enSoloText.includes(I18N.en["relations.emptyLinks"])) {
  console.error("EN_SOLO_FAIL", enSoloText); process.exit(13);
}
// 3. Chinese translate callback
const zhT = k => I18N.zh[k] ?? k;
const zhPanel = window.teamRelationships(members, graph, zhT);
const zhPicker = zhPanel.children[0].children[1];
zhPicker.value = "dev1";
zhPicker.dispatch("change");
const zhDevText = collectText(zhPanel).join(" | ");
if (!zhDevText.includes("dev1、dev2") || !zhDevText.includes(I18N.zh["relations.spawnedPane"])) {
  console.error("ZH_RENDER_FAIL", zhDevText); process.exit(14);
}
console.log("REL_I18N_OK");
"""
        proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("REL_I18N_OK", proc.stdout)


@m306.requires_e2e
class Phase3ChromeE2ETests(m306._E2EBase):
    """Real isolated Headless Chrome E2E tests for Next Configuration Center."""

    project_name = "p3-alpha"
    team_id = "team-p3-e2e"

    def _after_project(self) -> None:
        now = datetime.now(timezone.utc)
        task = domain.create_task(self.conn, self.project_id, "Build config center", description="p3")
        task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied", expected_version=task.version)
        attempt = domain.create_attempt(self.conn, task.id, expected_version=task.version)
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-p3-e2e', ?, '{}', 1000)",
                (str(self.root),),
            )
            self.conn.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES ('dev1', 'developer', 'impl', 'codex', 'task', '[]', 0, ?, NULL,"
                " 'p1', 't1', NULL, '[\"--model\", \"gpt-6.3-astra\", \"--effort\", \"medium\"]', NULL,"
                " 'right', 15000, 'active', 1, 'working', NULL, ?, ?, NULL, 1000, 1000)",
                (str(self.root), task.id, attempt.id),
            )
            providers.record_capability_probe(
                self.conn,
                self.project_id,
                providers.CapabilitySnapshot(
                    entity_type="harness",
                    name="opencode",
                    version="1.2.0",
                    provider=None,
                    models=(),
                    discovery={"model_catalog": "unknown"},
                    capabilities={"inference_request": "supported"},
                    health="healthy",
                    reason_code="ok",
                    source="cli/opencode",
                    observed_at=now.isoformat(),
                    valid_until=(now + timedelta(seconds=600)).isoformat(),
                ),
            )
            providers.record_capability_probe(
                self.conn,
                self.project_id,
                providers.CapabilitySnapshot(
                    entity_type="provider",
                    name="omlx",
                    version="0.9.0",
                    provider="openai_compatible",
                    models=("qwen-local-discovered",),
                    discovery={"model_catalog": "supported"},
                    capabilities={"inference_request": "unknown"},
                    health="healthy",
                    reason_code="ok",
                    source="http://127.0.0.1:8000/v1/models",
                    observed_at=now.isoformat(),
                    valid_until=(now + timedelta(seconds=600)).isoformat(),
                ),
            )

    def _login_next(self, base_url: str, token: str, project_id: str) -> None:
        self.page.open(f"{base_url}/static/index.html")
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(project_id)})",
            what="connected",
        )
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", project_id))
        self.page.wait(
            "document.getElementById('main').innerText.trim().length > 0",
            what="overview rendered",
        )

    def test_config_center_full_e2e_flow(self) -> None:
        self._login_next(self.backend.base_url, self.token, self.project_id)

        # 1. Open Config Center -> Tab 1 renders ONLY the 6 canonical default roles (never concrete workers like dev1)
        self.page.click_css('#nav button[data-view="config"]')
        self.page.wait(
            "document.querySelector('[data-config-tab=\"members\"]').getAttribute('aria-selected') === 'true' && "
            "document.querySelectorAll('[data-preset-save]').length === 6",
            what="Tab 1 canonical 6 default roles rendered",
        )
        preset_roles = self.page.js(
            "[...document.querySelectorAll('[data-preset-save]')].map(b => b.getAttribute('data-preset-save'))"
        )
        self.assertEqual(set(preset_roles), {"ceo", "cto", "dev", "design", "test", "doc"})
        tab1_txt = str(self.page.js("__e2e.mainText()"))
        self.assertNotIn("dev1", tab1_txt)

        # 2. Switch to Tab 2 -> discovered local candidate visible without URL leak, and NO duplicate preset table
        self.page.click_css('[data-config-tab="models"]')
        self.page.wait(
            "__e2e.mainText().indexOf('qwen-local-discovered') !== -1",
            what="Tab 2 discovered local candidate visible",
        )
        main_txt = str(self.page.js("__e2e.mainText()"))
        self.assertNotIn("127.0.0.1", main_txt)
        self.assertIsNone(self.page.js("document.querySelector('[data-preset-role=\"dev\"]')"))

        # 3. Import discovered local candidate atomically
        self.page.js("document.querySelector('.config-discovered input[type=\"checkbox\"]').click()")
        self.page.js("document.querySelector('.config-discovered button.primary').click()")
        self.page.wait(
            "(function(){"
            "const rows = [...document.querySelectorAll('#main table tbody tr')];"
            "return rows.some(r => r.innerText.indexOf('qwen-local-discovered') !== -1 && r.innerText.indexOf('探针健康') !== -1);"
            "})()",
            what="discovered candidate imported into catalog table",
        )
        self.assertTrue((Path(self.root) / ".teamcraft" / "routes.json").is_file())

        # 4. Last entry delete button must be disabled
        last_del_disabled = self.page.js(
            "(function(){"
            "const card = document.querySelectorAll('#main section.card')[0];"
            "const btns = [...card.querySelectorAll('tbody tr button')];"
            "return btns.length >= 2 && btns[1].disabled === true;"
            "})()"
        )
        self.assertTrue(last_del_disabled)

        # 5. Add a second candidate via right drawer
        self.page.js("document.querySelector('#main section.card button.primary').click()")
        self.page.wait(
            "document.getElementById('detail').open === true && "
            "document.querySelector('#detail [data-field=\"provider\"]') !== null",
            what="add candidate drawer open",
        )
        self.assertEqual("ok", self.page.rpc("setInput", '#detail [data-field="provider"]', "razer"))
        self.assertEqual("ok", self.page.rpc("setInput", '#detail [data-field="model"]', "qwen4-35b-a3b"))
        self.page.click_css('#detail button[type="submit"]')
        self.page.wait(
            "document.getElementById('detail').open === false && "
            "__e2e.mainText().indexOf('qwen4-35b-a3b') !== -1",
            what="second candidate saved and rendered",
        )

        # 6. Switch back to Tab 1 -> edit `dev` role preset model & effort, save, verify persistence, then reset
        self.page.click_css('[data-config-tab="members"]')
        self.page.wait(
            "document.querySelector('[data-preset-role=\"dev\"][data-preset-field=\"model\"]') !== null && "
            "[...document.querySelectorAll('#config-catalog-models-list option')].some(o => o.value === 'qwen4-35b-a3b')",
            what="Tab 1 presets and catalog datalist ready",
        )
        self.assertEqual(
            "ok",
            self.page.rpc("setInput", '[data-preset-role="dev"][data-preset-field="model"]', "qwen4-35b-a3b"),
        )
        self.assertEqual(
            "ok",
            self.page.rpc("setSelect", '[data-preset-role="dev"][data-preset-field="reasoning_effort"]', "high"),
        )
        self.page.click_css('[data-preset-save="dev"]')
        self.page.wait(
            "!document.querySelector('[data-preset-reset=\"dev\"]').disabled",
            what="dev preset saved as override",
        )
        pre_doc = json.loads((Path(self.root) / ".teamcraft" / "role_presets.json").read_text("utf-8"))
        self.assertEqual(pre_doc["roles"]["dev"]["model"], "qwen4-35b-a3b")
        self.assertEqual(pre_doc["roles"]["dev"]["reasoning_effort"], "high")

        self.page.click_css('[data-preset-reset="dev"]')
        self.page.wait(
            "document.querySelector('[data-preset-reset=\"dev\"]').disabled === true",
            what="dev preset reset to default",
        )

        # 7. Switch to Tab 3 (Prices) and verify model prices rendered
        self.page.click_css('[data-config-tab="prices"]')
        self.page.wait(
            "__e2e.mainText().indexOf('Qwen4-35B-A3B') !== -1",
            what="Tab 3 prices loaded",
        )

        # 8. Language toggle to EN and verify clean English labels
        self.page.click_css('#lang-switch button[data-lang="en"]')
        self.page.wait(
            "__e2e.mainText().indexOf('Default Role Models') !== -1 && "
            "__e2e.mainText().indexOf('Model Catalog') !== -1",
            what="EN language applied",
        )
        # 9. Verify Agents -> Relationships panel stays English (direct translate callback)
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "document.querySelector('.relation-panel h2')?.textContent === 'Member Relationships'",
            what="Agents Relationships panel rendered in EN",
        )
        self.assert_no_page_errors()

    def test_readonly_backend_disables_all_writes(self) -> None:
        ts_ro = SessionTokenStore()
        tok_ro = ts_ro.ensure()
        qs_ro = QueryService(self.db_path)
        app_ro = create_app(
            token_store=ts_ro,
            query_service=qs_ro,
            static_root=REPO_ROOT / "teamcraft" / "api" / "web",
        )
        import socket
        import threading
        import uvicorn

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        server = uvicorn.Server(uvicorn.Config(app_ro, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            self._login_next(base, tok_ro, self.project_id)
            self.page.click_css('#nav button[data-view="config"]')
            self.page.wait(
                "document.querySelector('.config-banner.warn') !== null && "
                "document.querySelector('[data-preset-save=\"ceo\"]').disabled === true",
                what="Tab 1 read-only banner shown and preset write buttons disabled",
            )
            self.page.click_css('[data-config-tab="models"]')
            self.page.wait(
                "document.querySelector('.config-banner.warn') !== null && "
                "document.querySelector('#main section.card button.primary').disabled === true && "
                "document.querySelector('[data-preset-save=\"ceo\"]') === null",
                what="Tab 2 read-only banner shown, catalog write disabled, no duplicate presets",
            )
            self.assert_no_page_errors()
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@m306.requires_e2e
class MemberLifecycleChromeE2ETests(m306._E2EBase):
    """Real isolated Headless Chrome E2E tests for 52-member terminal lifecycle (UI-03, UI-06, UI-07)."""

    project_name = "lifecycle-52"
    team_id = "team-lifecycle-52"

    def _after_project(self) -> None:
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-lifecycle-52', ?, '{}', 1000)",
                (str(self.root),),
            )

        def _seed_member(
            name: str,
            role: str,
            phase: str,
            read_only: bool,
            task_status: str,
            attempt_status: str | None,
            live_state: str,
            pane_id: str,
            from_pane_id: str | None,
        ) -> None:
            t = domain.create_task(self.conn, self.project_id, f"{name}: work", description="work")
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            aid = None
            sid = None
            if attempt_status is not None:
                att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
                att = domain.transition_attempt(self.conn, att.id, "start")
                att = domain.transition_attempt(self.conn, att.id, "activated")
                sess = domain.register_session(
                    self.conn, att.id, "codex", native_session_id=f"ns-{name}",
                    pane_id=pane_id, state="working",
                )
                sid = sess.id
                if attempt_status == "finished":
                    att = domain.transition_attempt(self.conn, att.id, "finish")
                elif attempt_status == "unknown":
                    att = domain.transition_attempt(self.conn, att.id, "runtime_lost")
                aid = att.id
                if task_status == "verifying":
                    t = domain.get_task(self.conn, t.id)
                    domain.apply_task_event(self.conn, t.id, "worker_reported_done", expected_version=t.version)
            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO members ("
                    " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                    " opencode_config_content, direction, start_timeout_ms, phase,"
                    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                    " session_id, created_at, updated_at"
                    ") VALUES (?, ?, 'resp', 'codex', 'work', '[]', ?, ?, ?, ?, 't1', NULL, '[]', NULL,"
                    " 'right', 15000, ?, 1, ?, NULL, ?, ?, ?, 1000, 1000)",
                    (
                        name, role, 1 if read_only else 0, str(self.root),
                        from_pane_id, pane_id, phase, live_state, t.id, aid, sid,
                    ),
                )

        # 1 active CEO
        _seed_member("ceo", "ceo", "prompt_submitted", False, "running", "active", "working", "wA:p2", None)
        # 21 completed writable
        for i in range(1, 22):
            _seed_member(f"dev_w_{i:02d}", "developer", "completed", False, "verifying", "finished", "working", f"pw:{i}", "wA:p2")
        # 21 completed read-only
        for i in range(1, 22):
            _seed_member(f"rev_ro_{i:02d}", "cto", "completed", True, "verifying", "finished", "working", f"pro:{i}", "wA:p2")
        # 1 released ready no-attempt
        _seed_member("rel_ready_01", "tester", "released", False, "ready", None, "missing", "pr:0", "wA:p2")
        # 6 released running finished
        for i in range(1, 7):
            _seed_member(f"rel_fin_{i:02d}", "developer", "released", False, "running", "finished", "working", f"prf:{i}", "wA:p2")
        # 2 released running unknown
        for i in range(1, 3):
            _seed_member(f"rel_unk_{i:02d}", "developer", "released", False, "running", "unknown", "working", f"pru:{i}", "wA:p2")

    def _login_next(self) -> None:
        self.page.open(f"{self.backend.base_url}/static/index.html")
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(self.project_id)})",
            what="connected",
        )
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", self.project_id))
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 1",
            what="overview topology rendered with 1 active CEO node",
        )

    def test_52_member_terminal_lifecycle_e2e(self) -> None:
        self._login_next()

        # Overview KPI = 1, default topology = 1 node ('ceo'), no duplicate nodes
        kpi_val = self.page.js("document.querySelector('.metrics .metric strong')?.textContent?.trim()")
        self.assertEqual(kpi_val, "1")
        topo_names = self.page.js("[...document.querySelectorAll('.topo-node')].map(n => n.getAttribute('data-member'))")
        self.assertEqual(topo_names, ["ceo"])

        # Toggle topology to Include history -> 52 unique nodes, zero pulse on terminal members
        self.page.click_css(".topo-controls .topo-btn")
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 52",
            what="topology include history renders all 52 nodes",
        )
        all_names = self.page.js("[...document.querySelectorAll('.topo-node')].map(n => n.getAttribute('data-member'))")
        self.assertEqual(len(all_names), 52)
        self.assertEqual(len(set(all_names)), 52)
        terminal_pulses = self.page.js(
            "[...document.querySelectorAll('.topo-node')]"
            ".filter(n => n.getAttribute('data-member') !== 'ceo' && n.querySelector('.topo-pulse-ring'))"
            ".length"
        )
        self.assertEqual(terminal_pulses, 0)

        # Toggle back to Active only -> 1 node
        self.page.click_css(".topo-controls .topo-btn")
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 1",
            what="topology back to active only",
        )

        # Members page: default All = 52, Active only = 1
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 52",
            what="members page shows all 52 members by default",
        )
        self.page.js("document.querySelectorAll('.segmented-toggle button')[1].click()")
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 1",
            what="members active filter shows 1 active CEO",
        )
        self.page.js("document.querySelectorAll('.segmented-toggle button')[0].click()")
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 52",
            what="members back to all 52",
        )

        # Open a terminal member detail modal -> shows lifecycle phase + task status independently
        self.page.js(
            "[...document.querySelectorAll('#main table tbody tr button.link')]"
            ".find(b => b.textContent === 'rel_fin_01').click()"
        )
        self.page.wait(
            "document.getElementById('detail').open === true && "
            "document.getElementById('detail-body').innerText.includes('生命周期') && "
            "document.getElementById('detail-body').innerText.includes('已释放')",
            what="member details shows lifecycle phase",
        )
        self.page.click_css("#close")

        # Config Center Tab 1 renders ONLY the 6 canonical default roles (never concrete workers like rel_fin_01)
        self.page.click_css('#nav button[data-view="config"]')
        self.page.wait(
            "document.querySelectorAll('[data-preset-save]').length === 6",
            what="config tab 1 renders 6 canonical default roles",
        )
        cfg_roles = self.page.js(
            "[...document.querySelectorAll('[data-preset-save]')].map(b => b.getAttribute('data-preset-save'))"
        )
        self.assertEqual(set(cfg_roles), {"ceo", "cto", "dev", "design", "test", "doc"})
        cfg_txt = str(self.page.js("__e2e.mainText()"))
        self.assertNotIn("rel_fin_01", cfg_txt)
        self.assertNotIn("dev_w_01", cfg_txt)
        self.assertNotIn("rev_ro_01", cfg_txt)

        # Switch language to EN and verify Members terminal labels + overview refresh -> zero exceptions, zero duplicate nodes
        self.page.click_css('#lang-switch button[data-lang="en"]')
        self.page.wait(
            "__e2e.mainText().includes('Default Role Models') && __e2e.mainText().includes('Model Catalog')",
            what="EN config center labels rendered",
        )
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "__e2e.mainText().includes('Released') && __e2e.mainText().includes('Completed')",
            what="EN terminal labels rendered on Members page",
        )
        self.page.click_css('#nav button[data-view="overview"]')
        self.page.click_css("#refresh")
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 1",
            what="overview after refresh has 1 active node",
        )
        self.assert_no_page_errors()


@m306.requires_e2e
class MemberAlertUxChromeE2ETests(m306._E2EBase):
    """Real isolated Headless Chrome E2E tests for member alert pulse & bilingual hints."""

    project_name = "member-alert-ux"
    team_id = "team-alert-ux"

    def _after_project(self) -> None:
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-alert-ux', ?, '{}', 1000)",
                (str(self.root),),
            )

        def _seed(
            name: str,
            role: str,
            phase: str,
            target_task_status: str,
            live_state: str,
            pane_id: str,
            from_pane_id: str | None,
        ) -> None:
            t = domain.create_task(self.conn, self.project_id, f"{name} task", description="alert-ux")
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            aid = None
            sid = None
            if target_task_status in ("running", "verifying"):
                att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
                att = domain.transition_attempt(self.conn, att.id, "start")
                att = domain.transition_attempt(self.conn, att.id, "activated")
                sess = domain.register_session(
                    self.conn, att.id, "codex", native_session_id=f"ns-{name}",
                    pane_id=pane_id, state="working",
                )
                aid = att.id
                sid = sess.id
                if target_task_status == "verifying":
                    att = domain.transition_attempt(self.conn, att.id, "finish")
                    t = domain.get_task(self.conn, t.id)
                    domain.apply_task_event(self.conn, t.id, "worker_reported_done", expected_version=t.version)
            elif target_task_status in ("needs_human", "blocked", "failed"):
                t = domain.apply_task_event(self.conn, t.id, "cloud_review_requested", expected_version=t.version)
                if target_task_status in ("blocked", "failed"):
                    t = domain.apply_task_event(
                        self.conn,
                        t.id,
                        "human_reconciled",
                        expected_version=t.version,
                        target=target_task_status,
                    )

            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO members ("
                    " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                    " opencode_config_content, direction, start_timeout_ms, phase,"
                    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                    " session_id, created_at, updated_at"
                    ") VALUES (?, ?, 'resp', 'codex', 'work', '[]', 0, ?, ?, ?, 't1', NULL,"
                    " '[\"--model\", \"gpt-5.4\", \"--effort\", \"medium\"]', NULL,"
                    " 'right', 15000, ?, 1, ?, NULL, ?, ?, ?, 1000, 1000)",
                    (name, role, str(self.root), from_pane_id, pane_id, phase, live_state, t.id, aid, sid),
                )

        _seed("ceo", "ceo", "prompt_submitted", "running", "working", "p0", None)
        _seed("dev_confirm", "developer", "active", "needs_human", "idle", "p1", "p0")
        _seed("dev_fail", "developer", "active", "failed", "exited", "p2", "p0")
        _seed("dev_block", "tester", "active", "blocked", "blocked", "p3", "p0")
        _seed("dev_verify", "developer", "active", "verifying", "idle", "p4", "p0")
        _seed("dev_hist_done", "developer", "completed", "failed", "working", "p5", "p0")

    def _login_next(self) -> None:
        self.page.open(f"{self.backend.base_url}/static/index.html")
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(self.project_id)})",
            what="connected",
        )
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", self.project_id))
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 5",
            what="overview topology rendered with 5 active members (working + alerts)",
        )

    def test_overview_alert_cards_pulse_hints_and_bilingual_e2e(self) -> None:
        self._login_next()

        # 1. Inspect SVG topology nodes: working + needs_human + failed + blocked + verifying
        topo_info = self.page.js(
            "(function(){"
            "const out = {};"
            "for (const n of document.querySelectorAll('.topo-node')) {"
            "  const name = n.getAttribute('data-member');"
            "  const cfg = n.querySelector('.topo-config-bg')?.getBoundingClientRect();"
            "  const task = n.querySelector('.topo-task-text')?.getBoundingClientRect();"
            "  const pill = n.querySelector('.topo-alert-pill')?.getBoundingClientRect();"
            "  out[name] = {"
            "    hasPulse: !!n.querySelector('.topo-pulse-ring'),"
            "    hasAlertClass: n.classList.contains('topo-has-alert'),"
            "    alertKind: n.getAttribute('data-alert-kind'),"
            "    alertText: n.querySelector('.topo-alert-text')?.textContent || '',"
            "    noOverlap: pill && cfg && task ? (cfg.bottom <= task.top + 1 && task.bottom <= pill.top + 1) : true"
            "  };"
            "}"
            "return out;"
            "})()"
        )
        self.assertEqual(set(topo_info.keys()), {"ceo", "dev_confirm", "dev_fail", "dev_block", "dev_verify"})
        self.assertTrue(topo_info["ceo"]["hasPulse"])
        self.assertFalse(topo_info["ceo"]["hasAlertClass"])
        self.assertIsNone(topo_info["ceo"]["alertKind"])

        expected_zh = {
            "dev_confirm": ("needs_human", "待确认 · 需要人工处理"),
            "dev_fail": ("failed", "执行失败 · 点击查看详情"),
            "dev_block": ("blocked", "已阻塞 · 等待处理"),
            "dev_verify": ("verifying", "待验收确认 · 点击查看"),
        }
        for name, (kind, zh_hint) in expected_zh.items():
            info = topo_info[name]
            self.assertTrue(info["hasPulse"], f"{name} missing pulse ring")
            self.assertTrue(info["hasAlertClass"], f"{name} missing topo-has-alert")
            self.assertEqual(info["alertKind"], kind)
            self.assertEqual(info["alertText"], zh_hint)
            self.assertTrue(info["noOverlap"], f"{name} alert pill overlaps config/task row")

        # 2. Verify legend includes attention swatch
        has_legend = self.page.js("!!document.querySelector('.topo-legend .swatch-attention')")
        self.assertTrue(has_legend)

        # 3. Navigate from topology header CTA to Members view and verify membersTable:
        #    non-terminal alert rows pulse + hint; terminal row does NOT
        self.page.click_css(".topo-controls .topo-nav-btn")
        self.page.wait(
            "document.querySelector('#nav [data-view=agents]')?.getAttribute('aria-current') === 'page' && "
            "document.querySelectorAll('#main table tbody tr').length >= 6",
            what="members view opened from topology CTA",
        )
        table_info = self.page.js(
            "(function(){"
            "const out = {};"
            "for (const tr of document.querySelectorAll('#main table tbody tr')) {"
            "  const name = tr.querySelector('button.link')?.textContent?.trim();"
            "  if (!name) continue;"
            "  out[name] = {"
            "    hasPulse: !!tr.querySelector('.tag.attention-pulse'),"
            "    hint: tr.querySelector('.member-alert-hint')?.textContent || ''"
            "  };"
            "}"
            "return out;"
            "})()"
        )
        for name, (_, zh_hint) in expected_zh.items():
            self.assertTrue(table_info[name]["hasPulse"], f"table {name} missing attention-pulse")
            self.assertEqual(table_info[name]["hint"], zh_hint)
        self.assertFalse(table_info["dev_hist_done"]["hasPulse"], "terminal member must not pulse")
        self.assertEqual(table_info["dev_hist_done"]["hint"], "", "terminal member must not show alert hint")

        # Return to Overview for topology list view & EN i18n checks
        self.page.click_css('#nav button[data-view="overview"]')
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 5",
            what="returned to overview topology",
        )

        # 4. Switch to List view in topology -> alert banners & pulsing badges rendered
        self.page.js("document.querySelectorAll('.topo-controls .topo-btn')[2].click()")
        self.page.wait(
            "document.querySelectorAll('.topo-list-alert').length === 4",
            what="topology list view shows 4 alert banners",
        )
        # Switch back to Graph view
        self.page.js("document.querySelectorAll('.topo-controls .topo-btn')[2].click()")
        self.page.wait(
            "document.querySelectorAll('.topo-node').length === 5",
            what="topology back to graph view",
        )

        # 5. Switch language to EN -> English alert hints in both topology and members table
        self.page.click_css('#lang-switch button[data-lang="en"]')
        self.page.wait(
            "document.querySelector('.topo-node[data-member=\"dev_confirm\"] .topo-alert-text')?.textContent === 'Needs confirmation · Action required' && "
            "document.querySelector('.topo-node[data-member=\"dev_fail\"] .topo-alert-text')?.textContent === 'Failed · Click for details'",
            what="EN alert hints rendered in topology",
        )
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
