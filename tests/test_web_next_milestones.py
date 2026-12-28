"""Next Web Console Milestones & Task Dependencies split static + Chrome E2E tests."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from teamcraft import domain, milestones, storage

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

REPO_ROOT = Path(__file__).resolve().parents[1]
NEXT_DIR = REPO_ROOT / "teamcraft" / "api" / "web"

OWNED_NEXT_ASSETS = ("index.html", "app.js", "style.css")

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


def _read_next(name: str) -> str:
    path = NEXT_DIR / name
    if not path.is_file():
        raise AssertionError(f"missing Next asset: {path}")
    return path.read_text(encoding="utf-8")


class MilestonesWebStaticTests(unittest.TestCase):
    def test_split_navigation_views_in_index_html(self) -> None:
        html = _read_next("index.html")
        for view_name in (
            "overview",
            "agents",
            "milestones",
            "dependencies",
            "events",
            "usage",
            "config",
            "prices",
        ):
            self.assertEqual(
                html.count(f'data-view="{view_name}"'),
                1,
                f'index.html must contain data-view="{view_name}" exactly once',
            )
        self.assertLess(html.index('data-view="milestones"'), html.index('data-view="dependencies"'))
        self.assertLess(html.index('data-view="usage"'), html.index('data-view="events"'))
        self.assertNotIn("onclick=", html)

    def test_security_zero_dangerous_sinks_and_external_urls(self) -> None:
        allowed_html_urls = {"https://github.com/DiQiTech-AI/teamcraft"}
        for asset in OWNED_NEXT_ASSETS:
            text = _read_next(asset)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"forbidden sink {sink!r} in {asset}")
            found = set(re.findall(r"https?://[^\s\"'<>)]+", text))
            unexpected = found - allowed_html_urls if asset == "index.html" else found
            self.assertEqual(unexpected, set(), f"unexpected external URL in {asset}: {sorted(unexpected)}")

    def test_reduced_motion_preserves_live_pulse_animations(self) -> None:
        css = _read_next("style.css")
        marker = "@media (prefers-reduced-motion: reduce)"
        self.assertIn(marker, css)
        start = css.index(marker)
        brace_open = css.index("{", start)
        depth = 0
        end = brace_open
        for idx in range(brace_open, len(css)):
            if css[idx] == "{":
                depth += 1
            elif css[idx] == "}":
                depth -= 1
                if depth == 0:
                    end = idx + 1
                    break
        media_block = css[brace_open + 1 : end - 1]
        for rule_match in re.finditer(r"([^{}]+)\{([^{}]*)\}", media_block):
            selector = rule_match.group(1)
            body = rule_match.group(2)
            if "*" in selector:
                self.assertNotIn(
                    "animation-duration",
                    body,
                    "prefers-reduced-motion must not override animation-duration on global * selector",
                )
                self.assertNotIn(
                    "animation-iteration-count",
                    body,
                    "prefers-reduced-motion must not override animation-iteration-count on global * selector",
                )

    def test_i18n_symmetry_placeholders_and_no_runtime_cjk(self) -> None:
        js = _read_next("app.js")
        zh_start = js.index("zh: {")
        en_start = js.index("en: {", zh_start)
        runtime_start = js.index("function readStoredLang()", en_start)

        zh_block = js[zh_start:en_start]
        en_block = js[en_start:runtime_start]
        runtime_block = js[runtime_start:]

        zh_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', zh_block))
        en_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', en_block))
        self.assertEqual(set(zh_pairs), set(en_pairs))

        for key, zh_val in zh_pairs.items():
            zh_vars = sorted(re.findall(r"\{(\w+)\}", zh_val))
            en_vars = sorted(re.findall(r"\{(\w+)\}", en_pairs[key]))
            self.assertEqual(zh_vars, en_vars, f"placeholder mismatch for {key}")

        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", en_block), [])
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", runtime_block), [])
        self.assertIsNone(
            re.search(
                r"function\s+\w+\([^)]*\bt\b|\b(const|let|var)\s+t\b|\bt\s*=>",
                runtime_block,
            ),
            "app.js must not shadow translation helper t",
        )

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_node_syntax_and_task_breakdown_helpers(self) -> None:
        app_path = NEXT_DIR / "app.js"
        chk = subprocess.run(
            ["node", "--check", str(app_path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(chk.returncode, 0, chk.stderr)

        js = _read_next("app.js")
        start = js.index("function utf8ByteLength(str)")
        end = js.index("function buildMilestoneModel()", start)
        pct_start = js.index("function formatProgressPct(")
        pct_end = js.index("function bucketGlyph(", pct_start)
        snippet = js[start:end] + "\n" + js[pct_start:pct_end]
        script = snippet + """
const assert = require("assert");
const allTen = [
  {id: "1", status: "pending"},
  {id: "2", status: "ready"},
  {id: "3", status: "running"},
  {id: "4", status: "verifying"},
  {id: "5", status: "ready_to_merge"},
  {id: "6", status: "done"},
  {id: "7", status: "blocked"},
  {id: "8", status: "needs_human"},
  {id: "9", status: "failed"},
  {id: "10", status: "cancelled"}
];
const bd = computeTaskBreakdown(allTen);
assert.deepStrictEqual(bd, {
  total: 10,
  done: 1,
  in_progress: 3,
  pending: 2,
  attention: 3,
  cancelled: 1,
  effective_total: 9,
  remaining: 8
});
const onlyCancelled = computeTaskBreakdown([{id: "c1", status: "cancelled"}]);
assert.strictEqual(onlyCancelled.effective_total, 0);
assert.strictEqual(onlyCancelled.remaining, 0);
assert.strictEqual(formatProgressPct(0, 0), "—");
assert.strictEqual(formatProgressPct(3, 4), "75%");
assert.strictEqual(utf8ByteLength("阶段一"), 9);
console.log("breakdown-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "breakdown-ok")


@m306.requires_e2e
class MilestonesAndDependenciesChromeE2ETests(m306._E2EBase):
    def _set_task_status(self, task_id: str, status: str) -> None:
        with storage.transaction(self.conn) as tx:
            tx.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))

    def _seed_plan_fixture(self) -> dict[str, str]:
        statuses = [
            "done",
            "running",
            "verifying",
            "ready_to_merge",
            "pending",
            "ready",
            "blocked",
            "needs_human",
            "failed",
            "cancelled",
        ]
        task_ids: dict[str, str] = {}
        for st in statuses:
            t_obj = domain.create_task(self.conn, self.project_id, f"Task-{st}")
            task_ids[st] = t_obj.id

        # Dependencies: done -> running -> pending; blocked -> ready
        domain.add_dependency(self.conn, task_ids["running"], task_ids["done"], expected_version=0)
        domain.add_dependency(self.conn, task_ids["pending"], task_ids["running"], expected_version=0)
        domain.add_dependency(self.conn, task_ids["ready"], task_ids["blocked"], expected_version=0)

        for st, tid in task_ids.items():
            if st != "pending":
                self._set_task_status(tid, st)

        # Stage 1: active, includes XSS payload in description
        stage_a = milestones.create_milestone(
            self.conn,
            self.project_id,
            "Phase Alpha",
            description='First line\n<img src=x onerror="window.__xss=1">',
            status="active",
            position=10,
        )
        for st in ("done", "running", "verifying", "ready_to_merge", "pending", "blocked", "needs_human", "failed"):
            milestones.assign_task(self.conn, self.project_id, stage_a.id, task_ids[st])

        # Stage 2: all-cancelled tasks (tests effective_total=0 -> "—")
        stage_c = milestones.create_milestone(
            self.conn,
            self.project_id,
            "Cancelled Stage",
            description="Only cancelled work",
            status="planned",
            position=30,
        )
        milestones.assign_task(self.conn, self.project_id, stage_c.id, task_ids["cancelled"])

        # Task-ready remains unassigned to any milestone
        return {
            "stage_a": stage_a.id,
            "stage_c": stage_c.id,
            **task_ids,
        }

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
            "document.querySelectorAll('.metrics .metric').length === 4",
            what="overview 4 KPI cards rendered",
        )

    def test_milestones_and_dependencies_full_e2e(self) -> None:
        ids = self._seed_plan_fixture()
        self._login_next()

        # 1. Overview renders executive hero grid (milestone progress + cost/savings) at the top,
        #    with NO per-milestone stage cards and NO duplicate bottom members table, followed by 4 clickable KPI cards
        kpi_count = self.page.js("document.querySelectorAll('.metrics .metric').length")
        self.assertEqual(kpi_count, 4)
        hero_ok = self.page.js(
            "document.querySelector('#main > .overview-hero-grid:first-child') !== null && "
            "document.querySelector('.overview-hero-grid > .milestone-strip') !== null && "
            "document.querySelector('.overview-hero-grid > .overview-cost-card') !== null && "
            "document.querySelector('.overview-hero-grid + .metrics') !== null && "
            "document.querySelector('.milestone-hero-track[role=\"progressbar\"]') !== null && "
            "document.querySelectorAll('.milestone-stage-rail, .milestone-stage-chip').length === 0 && "
            "document.querySelectorAll('#main > .card table').length === 0 && "
            "document.querySelector('.overview-alerts-box') !== null"
        )
        self.assertTrue(hero_ok)
        # Clicking Cost & Savings card navigates to Usage page
        self.page.click_css(".overview-cost-card")
        self.page.wait(
            "document.querySelector('#nav [data-view=usage]')?.getAttribute('aria-current') === 'page'",
            what="navigated to usage view from overview cost card",
        )
        # Return to Overview and navigate to Milestones via hero CTA
        self.page.click_css('#nav button[data-view="overview"]')
        self.page.wait(
            "document.querySelector('.overview-hero-grid > .milestone-strip') !== null",
            what="returned to overview",
        )
        self.page.click_button("查看全部 →")
        self.page.wait(
            "document.querySelector('#nav [data-view=milestones]')?.getAttribute('aria-current') === 'page'",
            what="navigated to milestones view from overview strip",
        )

        # 2. XSS check on milestone description (must render strictly as text)
        self.assertIsNone(self.page.js("window.__xss ?? null"))
        self.assertEqual(self.page.js("document.querySelectorAll('.stage-desc img').length"), 0)
        self.assertTrue(
            self.page.js("document.querySelector('.stage-desc')?.textContent?.includes('<img src=x')")
        )

        # 3. All-cancelled stage displays "—" and never NaN / Infinity / 100%
        cancelled_label = self.page.js(
            "[...document.querySelectorAll('section.stage')]"
            ".find(s => s.textContent.includes('Cancelled Stage'))"
            "?.querySelector('.stage-count-label')?.textContent || ''"
        )
        self.assertIn("—", cancelled_label)
        self.assertNotIn("NaN", cancelled_label)
        self.assertNotIn("100%", cancelled_label)

        # 4. Create new milestone with multi-line Chinese description and position=5 (sorts first)
        self.page.click_button("新建里程碑")
        self.page.wait("document.querySelector('#detail')?.open === true", what="create modal open")
        self.page.rpc("setInput", "#detail input", "零号里程碑")
        self.page.js(
            "(() => { const ta = document.querySelector('#detail textarea');"
            " ta.value = '第一行目标\\n第二行退出条件';"
            " ta.dispatchEvent(new Event('input', {bubbles:true}));"
            " const pos = document.querySelector('#detail input[type=number]');"
            " pos.value = '5'; pos.dispatchEvent(new Event('input', {bubbles:true})); })()"
        )
        self.page.click_button("保存")
        self.page.wait(
            "!document.querySelector('#detail').open && document.querySelector('main').innerText.includes('零号里程碑')",
            what="new milestone saved and rendered",
        )
        first_stage_title = self.page.js(
            "document.querySelector('section.stage h3')?.textContent?.trim()"
        )
        self.assertEqual(first_stage_title, "零号里程碑")

        # Verify section.stage button[0] = 编辑 and button[1] = 归属任务
        btn_labels = self.page.js(
            "[...document.querySelector('section.stage').querySelectorAll('button')]"
            ".slice(0, 2).map(b => b.textContent.trim())"
        )
        self.assertEqual(btn_labels, ["编辑", "归属任务"])

        # 5. Edit milestone position to 20 and status to active
        self.page.js("document.querySelector('section.stage').querySelectorAll('button')[0].click()")
        self.page.wait("document.querySelector('#detail')?.open === true", what="edit modal open")
        self.page.js(
            "(() => { const sel = document.querySelector('#detail select');"
            " sel.value = 'active'; sel.dispatchEvent(new Event('change', {bubbles:true}));"
            " const pos = document.querySelector('#detail input[type=number]');"
            " pos.value = '20'; pos.dispatchEvent(new Event('input', {bubbles:true})); })()"
        )
        self.page.click_button("保存")
        self.page.wait(
            "!document.querySelector('#detail').open && "
            "[...document.querySelectorAll('section.stage h3')].map(h => h.textContent.trim())[1] === '零号里程碑'",
            what="edited milestone reordered to position 20",
        )

        # 6. Assign Task-ready (currently unassigned) into 零号里程碑
        self.page.js(
            "[...document.querySelectorAll('section.stage')]"
            ".find(s => s.textContent.includes('零号里程碑'))"
            ".querySelectorAll('button')[1].click()"
        )
        self.page.wait("document.querySelector('#detail')?.open === true", what="assign modal open")
        self.page.js(
            f"(() => {{ const sel = document.querySelector('#detail select');"
            f" sel.value = {json.dumps(ids['ready'])};"
            f" sel.dispatchEvent(new Event('change', {{bubbles:true}})); }})()"
        )
        self.page.click_button("保存")
        self.page.wait(
            "!document.querySelector('#detail').open && "
            "[...document.querySelectorAll('section.stage')]"
            ".find(s => s.textContent.includes('零号里程碑'))?.textContent?.includes('Task-ready')",
            what="Task-ready assigned to 零号里程碑",
        )

        # 7. Navigate to Dependencies page (separate data-view="dependencies")
        self.page.js("document.querySelector('#nav [data-view=dependencies]').click()")
        self.page.wait(
            "document.querySelector('#nav [data-view=dependencies]')?.getAttribute('aria-current') === 'page' && "
            "document.querySelectorAll('.dep-graph-svg .dep-node').length >= 4",
            what="dependencies page and SVG DAG rendered",
        )
        edge_count = self.page.js("document.querySelectorAll('.dep-graph-svg .dep-edge').length")
        self.assertGreaterEqual(edge_count, 3)

        # Click an SVG DAG node -> opens taskDetails drawer
        self.page.js(
            "document.querySelector('.dep-graph-svg .dep-node').dispatchEvent(new MouseEvent('click', {bubbles:true}))"
        )
        self.page.wait("document.querySelector('#detail')?.open === true", what="SVG node opens task detail")
        self.page.click_css("#close")
        self.page.wait("!document.querySelector('#detail').open", what="detail closed")

        # Filter pills on Dependencies page: notDone includes pending/ready_to_merge/needs_human/failed
        self.page.js("document.querySelector('[data-dep-filter=notDone]').click()")
        not_done_titles = self.page.js(
            "[...document.querySelectorAll('main table tbody tr td:nth-child(2)')].map(c => c.textContent.trim())"
        )
        for expected in ("Task-pending", "Task-ready_to_merge", "Task-needs_human", "Task-failed"):
            self.assertIn(expected, not_done_titles)
        self.assertNotIn("Task-done", not_done_titles)
        self.assertNotIn("Task-cancelled", not_done_titles)

        # Filter pill: done -> only Task-done
        self.page.js("document.querySelector('[data-dep-filter=done]').click()")
        done_titles = self.page.js(
            "[...document.querySelectorAll('main table tbody tr td:nth-child(2)')].map(c => c.textContent.trim())"
        )
        self.assertEqual(done_titles, ["Task-done"])

        # Filter pill: all + uncheck hideCancelled -> Task-cancelled appears
        self.page.js("document.querySelector('[data-dep-filter=all]').click()")
        self.page.js(
            "(() => { const cb = document.querySelector('.checkbox-toggle input[type=checkbox]');"
            " cb.checked = false; cb.dispatchEvent(new Event('change', {bubbles:true})); })()"
        )
        self.page.wait(
            "(document.querySelector('main table')?.innerText || '').includes('Task-cancelled')",
            what="cancelled task visible when hideCancelled unchecked",
        )

        # 8. Bilingual switch EN -> ZH
        self.page.click_css('#lang-switch [data-lang="en"]')
        self.page.wait(
            "document.querySelector('#page-title')?.textContent?.trim() === 'Dependencies'",
            what="switched to English",
        )
        self.assertEqual(
            self.page.js("document.querySelector('#nav [data-view=milestones] .nav-label')?.textContent?.trim()"),
            "Milestones",
        )
        self.page.click_css('#lang-switch [data-lang="zh"]')
        self.page.wait(
            "document.querySelector('#page-title')?.textContent?.trim() === '任务依赖'",
            what="switched back to Chinese",
        )
        self.assertFalse(self.page.exceptions, self.page.exceptions)

    def test_agents_view_omits_live_topology_panel(self) -> None:
        task_obj = domain.create_task(self.conn, self.project_id, "Dev task", description="work")
        task_obj = domain.apply_task_event(
            self.conn, task_obj.id, "dependencies_satisfied", expected_version=task_obj.version
        )
        att = domain.create_attempt(self.conn, task_obj.id, expected_version=task_obj.version)
        att = domain.transition_attempt(self.conn, att.id, "start")
        att = domain.transition_attempt(self.conn, att.id, "activated")
        sess = domain.register_session(
            self.conn, att.id, "codex", native_session_id="ns-dev1",
            pane_id="wA:p3", state="working",
        )
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, ?, ?, '{}', 1000)",
                (self.team_id, str(self.root)),
            )
            self.conn.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES "
                " ('ceo', 'ceo', 'lead', 'codex', 'coordinate', '[]', 0, ?, NULL, 'wA:p2', 't1',"
                "  NULL, '[]', NULL, 'right', 15000, 'prompt_submitted', 1, 'working', NULL,"
                "  NULL, NULL, NULL, 1000, 1000),"
                " ('dev_1', 'developer', 'build', 'codex', 'work', '[]', 0, ?, 'wA:p2', 'wA:p3', 't2',"
                "  NULL, '[]', NULL, 'right', 15000, 'prompt_submitted', 1, 'working', NULL,"
                "  ?, ?, ?, 1000, 1000)",
                (str(self.root), str(self.root), task_obj.id, att.id, sess.id),
            )
        self._login_next()

        # Overview renders the live topology panel and SVG
        self.page.wait(
            "document.querySelector('#main .topo-card') !== null && "
            "document.querySelector('#main .topo-svg') !== null && "
            "document.querySelector('#main .topo-pulse-ring') !== null",
            what="overview topology card, SVG, and working pulse ring rendered",
        )

        pulse_style = self.page.js(
            "(() => {"
            " const el = document.querySelector('#main .topo-pulse-ring');"
            " if (!el) return null;"
            " const cs = getComputedStyle(el);"
            " return {"
            "   animationName: cs.animationName,"
            "   animationIterationCount: cs.animationIterationCount,"
            "   animationDuration: cs.animationDuration,"
            " };"
            "})()"
        )
        self.assertIsNotNone(pulse_style)
        self.assertEqual(pulse_style["animationName"], "topo-pulse")
        self.assertEqual(pulse_style["animationIterationCount"], "infinite")
        self.assertGreaterEqual(float(pulse_style["animationDuration"].rstrip("s")), 1.0)

        # Members (agents) view keeps members table and relation panel, omits live topology
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "document.querySelector('#nav button[data-view=\"agents\"]')?.getAttribute('aria-current') === 'page' && "
            "document.querySelector('#main table') !== null && "
            "document.querySelector('#main .relation-panel') !== null",
            what="agents view rendered with members table and relation panel",
        )

        self.assertFalse(self.page.js("document.querySelector('#main .topo-svg') !== null"))
        self.assertFalse(self.page.js("document.querySelector('#main .topo-card') !== null"))
        self.assertFalse(self.page.js("document.querySelector('#main .topo-panel') !== null"))
        self.assertTrue(self.page.js("document.querySelector('#main table') !== null"))
        self.assertTrue(self.page.js("document.querySelector('#main .relation-panel') !== null"))
        self.assertFalse(self.page.exceptions, self.page.exceptions)


if __name__ == "__main__":
    unittest.main()
