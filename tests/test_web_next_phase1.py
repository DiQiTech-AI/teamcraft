"""Phase 1 offline contract tests for the Next Project Operations Console.

Verifies design tokens, dual dark/light themes, grouped collapsible sidebar,
sticky topbar, right slide-out detail drawer, unified role short badges,
reasoning_effort column, client-side member filter bar, I18N parity,
strict offline posture (zero external URLs), and zero forbidden DOM/storage
sinks across ``teamcraft/api/web/``.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

NEXT_DIR = Path(__file__).resolve().parents[1] / "teamcraft" / "api" / "web"

NEXT_ASSETS = (
    "index.html",
    "style.css",
    "relationships.css",
    "app.js",
    "relationships.js",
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

REQUIRED_HTML_IDS = (
    "nav",
    "page-title",
    "project-select",
    "refresh",
    "access",
    "lang-switch",
    "connection",
    "login",
    "token",
    "connect-btn",
    "forget",
    "token-hint",
    "signal",
    "synced",
    "error",
    "main",
    "detail",
    "detail-title",
    "detail-body",
    "close",
    "theme-toggle",
    "sidebar-toggle",
    "toast-stack",
)

REQUIRED_VIEWS = ("overview", "agents", "milestones", "events", "usage", "prices")


def _read(name: str) -> str:
    path = NEXT_DIR / name
    if not path.is_file():
        raise AssertionError(f"missing Next asset: {path}")
    return path.read_text(encoding="utf-8")


class NextPhase1SecurityAndOfflineTests(unittest.TestCase):
    def test_no_forbidden_sinks_in_any_next_asset(self) -> None:
        for name in NEXT_ASSETS:
            text = _read(name)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"{name} contains forbidden sink {sink!r}")

    def test_no_external_urls_in_any_next_asset(self) -> None:
        allowed_html_urls = {"https://github.com/DiQiTech-AI/teamcraft"}
        for name in NEXT_ASSETS:
            text = _read(name)
            found = set(re.findall(r"https?://[^\s\"'<>)]+", text))
            unexpected = found - allowed_html_urls if name == "index.html" else found
            self.assertEqual(
                unexpected,
                set(),
                f"{name} must not contain unexpected external http(s):// URLs: {sorted(unexpected)}",
            )

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_node_syntax_check_next_scripts(self) -> None:
        for name in ("app.js", "relationships.js"):
            path = NEXT_DIR / name
            proc = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"node --check failed for {name}: {proc.stderr}")


class NextPhase1LayoutAndStylesTests(unittest.TestCase):
    def test_index_html_preserves_ids_views_and_phase1_controls(self) -> None:
        html = _read("index.html")
        for elem_id in REQUIRED_HTML_IDS:
            self.assertIn(f'id="{elem_id}"', html, f"index.html missing id={elem_id!r}")
        for view_name in REQUIRED_VIEWS:
            self.assertEqual(
                html.count(f'data-view="{view_name}"'),
                1,
                f'index.html must contain data-view="{view_name}" exactly once',
            )
        self.assertGreaterEqual(html.count('class="nav-group"'), 3)
        self.assertNotIn("onclick=", html)
        self.assertNotIn("classic-link", html)
        self.assertNotIn('href="../index.html"', html)

    def test_style_css_defines_tokens_dual_themes_drawer_and_animations(self) -> None:
        css = _read("style.css")
        for token in (
            "--surface-canvas:",
            "--surface-sider:",
            "--surface-card:",
            "--surface-elevated:",
            "--border-subtle:",
            "--border-strong:",
            "--accent:",
            ':root[data-theme="light"]',
            "font-variant-numeric: tabular-nums",
            ".tag.locality-local",
            ".tag.locality-cloud",
            ".savings-ratio",
            "dialog#detail",
            "@keyframes status-pulse",
            "@keyframes drawer-in",
            "body.sidebar-collapsed",
            ".role-badge",
            ".effort-badge",
            ".filter-bar",
            ".toast-stack",
        ):
            self.assertIn(token, css, f"style.css missing {token!r}")

    def test_relationships_css_uses_design_tokens(self) -> None:
        css = _read("relationships.css")
        for token in ("var(--surface-elevated)", "var(--border-subtle)", "var(--accent)"):
            self.assertIn(token, css, f"relationships.css missing token {token!r}")


class NextPhase1AppLogicAndI18nTests(unittest.TestCase):
    def setUp(self) -> None:
        self.js = _read("app.js")

    def test_i18n_parity_no_chinese_in_en_or_runtime_and_no_t_shadowing(self) -> None:
        zh_start = self.js.index("zh: {")
        en_start = self.js.index("en: {", zh_start)
        runtime_start = self.js.index("function readStoredLang()", en_start)

        zh_block = self.js[zh_start:en_start]
        en_block = self.js[en_start:runtime_start]
        runtime_block = self.js[runtime_start:]

        zh_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', zh_block))
        en_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', en_block))
        self.assertEqual(set(zh_pairs), set(en_pairs))

        for key, zh_val in zh_pairs.items():
            zh_vars = sorted(re.findall(r"\{(\w+)\}", zh_val))
            en_vars = sorted(re.findall(r"\{(\w+)\}", en_pairs[key]))
            self.assertEqual(zh_vars, en_vars, f"placeholder mismatch for {key}")

        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", en_block), [])

        runtime_no_comments = re.sub(r"/\*.*?\*/", "", runtime_block, flags=re.S)
        runtime_no_comments = re.sub(r"//.*", "", runtime_no_comments)
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", runtime_no_comments), [])
        self.assertIsNone(
            re.search(
                r"function\s+\w+\([^)]*\bt\b|\b(const|let|var)\s+t\b|\bt\s*=>",
                runtime_no_comments,
            ),
            "app.js must not shadow translation helper t",
        )

    def test_theme_and_sidebar_persist_via_session_storage(self) -> None:
        for marker in (
            'const THEME_KEY = "tc.theme";',
            "sessionStorage.getItem(THEME_KEY)",
            "sessionStorage.setItem(THEME_KEY, next)",
            "document.documentElement.dataset.theme = theme;",
            "sessionStorage.getItem(LANG_KEY)",
            "sessionStorage.setItem(LANG_KEY, next)",
        ):
            self.assertIn(marker, self.js, f"app.js missing {marker!r}")

    def test_role_badge_effort_column_and_member_filter_wiring(self) -> None:
        for marker in (
            "function normalizeRole(role)",
            "function roleBadge(role)",
            "function effortBadge(effort)",
            "function membersPanel(members)",
            'let memberScope = "all";',
            't("members.col.role")',
            't("members.col.effort")',
            "effortBadge(m.reasoning_effort)",
            "roleBadge(m.role)",
        ):
            self.assertIn(marker, self.js, f"app.js missing {marker!r}")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_normalize_role_behavior_in_node(self) -> None:
        start = self.js.index("const ROLE_BADGE_MAP = {")
        end = self.js.index("function roleBadge(role)", start)
        snippet = self.js[start:end]
        script = snippet + """
const expected = [
  ["ceo", "ceo", "CEO"],
  ["cto", "cto", "CTO"],
  ["developer", "dev", "Dev"],
  ["dev", "dev", "Dev"],
  ["designer", "design", "Design"],
  ["design", "design", "Design"],
  ["tester", "test", "Test"],
  ["test", "test", "Test"],
  ["doc", "doc", "Doc"],
  ["custom", "custom", "Custom"],
  ["", "custom", "Custom"]
];
for (const [input, expKey, expLabel] of expected) {
  const got = normalizeRole(input);
  if (got.key !== expKey || got.label !== expLabel) {
    console.error("MISMATCH", input, got);
    process.exit(1);
  }
}
console.log("roles-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "roles-ok")

    def test_fields_preserves_dom_nodes_without_stringifying(self) -> None:
        start = self.js.index("function fields(values)")
        end = self.js.index("function modal(", start)
        block = self.js[start:end]
        self.assertIn("value instanceof Node", block)
        self.assertIn("dd.append(value)", block)

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_terminal_member_lifecycle_ui01_ui02_ui06(self) -> None:
        i18n_start = self.js.index("const I18N = {")
        i18n_end = self.js.index("function readStoredLang()", i18n_start)
        i18n_src = self.js[i18n_start:i18n_end]

        term_start = self.js.index("const TERMINAL_MEMBER_PHASES = new Set(")
        term_end = self.js.index("function membersTable(", term_start)
        term_src = self.js[term_start:term_end]

        bucket_start = self.js.index("function memberLiveBucket(m)")
        bucket_end = self.js.index("function findMemberForActivity(", bucket_start)
        bucket_src = self.js[bucket_start:bucket_end]

        script = (
            i18n_src
            + "\nlet lang = 'zh';\n"
            + "function t(key, vars) {\n"
            + "  let s = I18N[lang][key] ?? I18N.zh[key] ?? key;\n"
            + "  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll('{' + k + '}', String(v));\n"
            + "  return s;\n"
            + "}\n"
            + "function labelOf(k) { return I18N[lang].labels[k] || I18N.zh.labels[k] || k || ''; }\n"
            + "function roleBadge(r) { return String(r || ''); }\n"
            + "function effortBadge(e) { return String(e || ''); }\n"
            + "function date(v) { return v || ''; }\n"
            + "let capturedModal = null;\n"
            + "function fields(pairs) { return pairs; }\n"
            + "function modal(title, body) { capturedModal = { title, body }; }\n"
            + term_src + "\n"
            + bucket_src + "\n"
            + """
const assert = require('assert');
const freshIso = new Date().toISOString();

// UI-01: completed/released x running/verifying/ready x fresh working observation + active session -> inactive
for (const phase of ['completed', 'released']) {
  for (const taskStatus of ['running', 'verifying', 'ready']) {
    const m = {
      name: phase + '_' + taskStatus,
      role: 'dev',
      phase,
      task_status: taskStatus,
      attempt_status: 'finished',
      session_state: 'active',
      observation_state: 'working',
      observation_time: freshIso,
    };
    assert.strictEqual(isMemberActive(m), false, 'must be inactive: ' + m.name);
    assert.strictEqual(memberLiveBucket(m), 'other', 'must not be working/blocked: ' + m.name);
  }
}

// UI-02: terminal phase + blocked/failed/needs_human -> terminal phase takes precedence, task_status independent
for (const phase of ['completed', 'released']) {
  for (const taskStatus of ['blocked', 'failed', 'needs_human']) {
    const m = {
      name: phase + '_' + taskStatus,
      role: 'dev',
      phase,
      task_status: taskStatus,
      attempt_status: 'failed',
      session_state: 'blocked',
      observation_state: 'blocked',
      observation_time: freshIso,
    };
    assert.strictEqual(isMemberActive(m), false);
    assert.strictEqual(memberLiveBucket(m), 'other');
    lang = 'zh';
    assert.strictEqual(latestState(m), phase === 'completed' ? '已完成' : '已释放');
    lang = 'en';
    assert.strictEqual(latestState(m), phase === 'completed' ? 'Completed' : 'Released');
  }
}

// Non-terminal active member stays active
const activeCeo = {
  name: 'ceo',
  role: 'ceo',
  phase: 'prompt_submitted',
  task_status: 'running',
  attempt_status: 'active',
  session_state: 'active',
  observation_state: 'working',
  observation_time: freshIso,
};
assert.strictEqual(isMemberActive(activeCeo), true);
assert.strictEqual(memberLiveBucket(activeCeo), 'working');

// UI-06: memberDetails shows independent lifecycle phase, session observation, task status, attempt status
for (const testLang of ['zh', 'en']) {
  lang = testLang;
  capturedModal = null;
  memberDetails({
    name: 'hist_dev',
    role: 'developer',
    phase: 'released',
    responsibility: 'impl',
    observation_state: 'working',
    observation_time: freshIso,
    task_title: 'Legacy task',
    task_status: 'verifying',
    attempt_status: 'finished',
    start_timeout_ms: 15000,
    read_only: false,
  });
  assert.ok(capturedModal);
  const kv = new Map(capturedModal.body);
  assert.strictEqual(kv.get(t('member.field.phase')), labelOf('released'));
  assert.strictEqual(kv.get(t('member.field.sessionState')), labelOf('working'));
  assert.strictEqual(kv.get(t('member.field.taskStatus')), labelOf('verifying'));
  assert.strictEqual(kv.get(t('member.field.attemptStatus')), labelOf('finished'));
}
console.log('terminal-ui-ok');
"""
        )
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "terminal-ui-ok")


if __name__ == "__main__":
    unittest.main()
