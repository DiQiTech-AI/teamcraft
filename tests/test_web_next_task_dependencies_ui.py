"""Next Web Console Task Creation & Dependency Management ([UI-2]) static + Chrome E2E tests."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from teamcraft import domain, milestones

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


class TaskDependenciesUIStaticTests(unittest.TestCase):
    def test_security_zero_dangerous_sinks_and_external_urls(self) -> None:
        allowed_html_urls = {"https://github.com/DiQiTech-AI/teamcraft"}
        for asset in OWNED_NEXT_ASSETS:
            text = _read_next(asset)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"forbidden sink {sink!r} in {asset}")
            found = set(re.findall(r"https?://[^\s\"'<>)]+", text))
            unexpected = found - allowed_html_urls if asset == "index.html" else found
            self.assertEqual(unexpected, set(), f"unexpected external URL in {asset}: {sorted(unexpected)}")

    def test_index_html_cache_versions(self) -> None:
        html = _read_next("index.html")
        self.assertRegex(html, r'href="style\.css\?v=\d{8}[a-z]?"')
        self.assertRegex(html, r'src="app\.js\?v=\d{8}[a-z]?"')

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

        for key in (
            "deps.action.newTask",
            "deps.action.manageDeps",
            "deps.create.modalTitle",
            "deps.create.milestoneBindFailed",
            "deps.manage.modalTitle",
            "deps.manage.cycleError",
            "deps.manage.versionConflict",
            "toast.taskCreated",
            "toast.depAdded",
            "toast.depRemoved",
        ):
            self.assertIn(key, zh_pairs, f"missing i18n key {key}")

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
        self.assertIsNone(
            re.search(r'\bt\(\s*"[^"]*"\s*\+', runtime_block),
            "app.js must not dynamically concatenate translation keys",
        )
        all_zh_keys = {
            m.group(1) or m.group(2)
            for m in re.finditer(r'(?:"([^"]+)"|\b([A-Za-z_]\w*))\s*:\s*"', zh_block)
        }
        used_keys = set(re.findall(r'\bt\(\s*"([^"]+)"', runtime_block))
        self.assertEqual(used_keys - all_zh_keys, set(), "dangling i18n keys in app.js")

    def test_required_selectors_and_hooks_present(self) -> None:
        js = _read_next("app.js")
        css = _read_next("style.css")

        for token in (
            "function openCreateTaskModal()",
            "function openManageDependenciesModal(task)",
            '"dep-new-task"',
            '"dep-manage"',
            '"dep-remove"',
            '"dep-add"',
            '"dep-picker-list"',
            '"dep-manage-current"',
            '"dep-manage-add"',
            '"/tasks/" + enc(task.id)',
        ):
            self.assertIn(token, js, f"missing expected hook {token!r} in app.js")

        for selector in (
            ".task-create-form",
            ".dep-picker-list",
            ".dep-manage-modal",
            ".dep-manage-list",
            ".dep-manage-row",
            ".dep-manage-add",
        ):
            self.assertIn(selector, css, f"missing expected CSS selector {selector!r} in style.css")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_node_syntax_check(self) -> None:
        chk = subprocess.run(
            ["node", "--check", str(NEXT_DIR / "app.js")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(chk.returncode, 0, chk.stderr)


@m306.requires_e2e
class TaskDependenciesUIChromeE2ETests(m306._E2EBase):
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
            what="overview rendered",
        )

    def _open_dependencies_view(self) -> None:
        self.page.js("document.querySelector('#nav [data-view=dependencies]').click()")
        self.page.wait(
            "document.querySelector('#nav [data-view=dependencies]')?.getAttribute('aria-current') === 'page' && "
            "document.querySelector('[data-action=\"dep-new-task\"]') !== null",
            what="dependencies view rendered with new task button",
        )

    def test_create_task_and_manage_dependencies_full_e2e(self) -> None:
        # Seed baseline tasks and a milestone
        task_a = domain.create_task(self.conn, self.project_id, "Task-Alpha")
        task_b = domain.create_task(self.conn, self.project_id, "Task-Beta")
        stage = milestones.create_milestone(
            self.conn,
            self.project_id,
            "Stage One",
            description="Initial delivery stage",
            status="active",
            position=10,
        )

        self._login_next()
        self._open_dependencies_view()

        # 1. Create a new task with upstream dependency (Task-Alpha) and milestone (Stage One)
        self.page.js("document.querySelector('[data-action=\"dep-new-task\"]').click()")
        self.page.wait(
            "document.querySelector('#detail')?.open === true && "
            "document.querySelector('#detail .task-create-form') !== null",
            what="create task modal open",
        )
        self.assertEqual("ok", self.page.rpc("setInput", '#detail [data-field="title"]', "Task-Gamma"))
        self.page.js(
            f"(() => {{ "
            f"const desc = document.querySelector('#detail [data-field=\"description\"]'); "
            f"desc.value = 'End-to-end UI created task'; "
            f"desc.dispatchEvent(new Event('input', {{bubbles:true}})); "
            f"const prio = document.querySelector('#detail [data-field=\"priority\"]'); "
            f"prio.value = '80'; "
            f"prio.dispatchEvent(new Event('input', {{bubbles:true}})); "
            f"const risk = document.querySelector('#detail [data-field=\"risk\"]'); "
            f"risk.value = 'high'; "
            f"risk.dispatchEvent(new Event('change', {{bubbles:true}})); "
            f"const ms = document.querySelector('#detail [data-field=\"milestone_id\"]'); "
            f"ms.value = {json.dumps(stage.id)}; "
            f"ms.dispatchEvent(new Event('change', {{bubbles:true}})); "
            f"const cb = document.querySelector('#detail .dep-picker-list input[type=checkbox][value=' + JSON.stringify({json.dumps(task_a.id)}) + ']'); "
            f"cb.checked = true; "
            f"cb.dispatchEvent(new Event('change', {{bubbles:true}})); "
            f"}})()"
        )
        self.page.js("document.querySelector('#detail [data-action=\"dep-create-submit\"]').click()")
        self.page.wait(
            "!document.querySelector('#detail').open && "
            "(document.querySelector('main table')?.innerText || '').includes('Task-Gamma') && "
            "document.querySelectorAll('.dep-graph-svg .dep-node').length >= 2 && "
            "document.querySelectorAll('.dep-graph-svg .dep-edge').length >= 1",
            what="Task-Gamma created and rendered in table and SVG DAG",
        )

        # Verify DB state for Task-Gamma: upstream dependency + milestone assignment
        all_tasks = domain.list_tasks(self.conn, self.project_id)
        gamma = next((item for item in all_tasks if item.title == "Task-Gamma"), None)
        self.assertIsNotNone(gamma)
        assert gamma is not None
        self.assertEqual(gamma.priority, 80)
        self.assertEqual(gamma.risk, "high")
        self.assertEqual(domain.dependencies_of(self.conn, gamma.id), [task_a.id])
        self.assertEqual(
            milestones.current_task_milestone(self.conn, self.project_id, gamma.id),
            stage.id,
        )

        edges_before_add = int(self.page.js("document.querySelectorAll('.dep-graph-svg .dep-edge').length"))

        # 2. Open Manage Dependencies modal for Task-Gamma and add Task-Beta as upstream
        self.page.js(
            f"document.querySelector('main table [data-action=\"dep-manage\"][data-task-id=' + JSON.stringify({json.dumps(gamma.id)}) + ']').click()"
        )
        self.page.wait(
            "document.querySelector('#detail')?.open === true && "
            "document.querySelector('#detail .dep-manage-modal') !== null && "
            "document.querySelector('#detail [data-action=\"dep-add\"]')?.disabled === false",
            what="manage dependencies modal loaded",
        )
        self.page.js(
            f"(() => {{ "
            f"const sel = document.querySelector('#detail [data-field=\"depends_on_id\"]'); "
            f"sel.value = {json.dumps(task_b.id)}; "
            f"sel.dispatchEvent(new Event('change', {{bubbles:true}})); "
            f"}})()"
        )
        self.page.js("document.querySelector('#detail [data-action=\"dep-add\"]').click()")
        self.page.wait(
            "document.querySelectorAll('#detail .dep-manage-current .dep-manage-row').length === 2 && "
            "(document.querySelector('#detail .dep-manage-current')?.innerText || '').includes('Task-Beta')",
            what="Task-Beta added in manage dependencies modal",
        )
        edges_after_add = int(self.page.js("document.querySelectorAll('.dep-graph-svg .dep-edge').length"))
        self.assertGreater(edges_after_add, edges_before_add)
        self.assertEqual(sorted(domain.dependencies_of(self.conn, gamma.id)), sorted([task_a.id, task_b.id]))

        # Close modal before testing cycle on Task-Alpha
        self.page.click_css("#close")
        self.page.wait("!document.querySelector('#detail').open", what="manage modal closed")

        # 3. Try to create a cycle: Task-Alpha depends on Task-Gamma (Gamma already depends on Alpha)
        self.page.js(
            f"document.querySelector('main table [data-action=\"dep-manage\"][data-task-id=' + JSON.stringify({json.dumps(task_a.id)}) + ']').click()"
        )
        self.page.wait(
            "document.querySelector('#detail')?.open === true && "
            "document.querySelector('#detail [data-action=\"dep-add\"]')?.disabled === false",
            what="manage dependencies modal loaded for Task-Alpha",
        )
        self.page.js(
            f"(() => {{ "
            f"const sel = document.querySelector('#detail [data-field=\"depends_on_id\"]'); "
            f"sel.value = {json.dumps(gamma.id)}; "
            f"sel.dispatchEvent(new Event('change', {{bubbles:true}})); "
            f"}})()"
        )
        self.page.js("document.querySelector('#detail [data-action=\"dep-add\"]').click()")
        self.page.wait(
            "document.querySelector('#detail')?.open === true && "
            "document.querySelector('#detail [role=\"alert\"]')?.hidden === false && "
            "(document.querySelector('#detail [role=\"alert\"]')?.textContent || '').trim().length > 0",
            what="409 cycle conflict shown inline in modal",
        )
        self.assertEqual(domain.dependencies_of(self.conn, task_a.id), [])
        self.assertEqual(sorted(domain.dependencies_of(self.conn, gamma.id)), sorted([task_a.id, task_b.id]))

        # Close Task-Alpha modal and re-open Task-Gamma modal to remove Task-Beta dependency
        self.page.click_css("#close")
        self.page.wait("!document.querySelector('#detail').open", what="alpha modal closed")

        # 4. Remove Task-Beta dependency from Task-Gamma
        self.page.js(
            f"document.querySelector('main table [data-action=\"dep-manage\"][data-task-id=' + JSON.stringify({json.dumps(gamma.id)}) + ']').click()"
        )
        self.page.wait(
            "document.querySelector('#detail')?.open === true && "
            f"document.querySelector('#detail [data-action=\"dep-remove\"][data-upstream-id=' + JSON.stringify({json.dumps(task_b.id)}) + ']')?.disabled === false",
            what="gamma manage modal loaded with remove button",
        )
        self.page.js(
            f"document.querySelector('#detail [data-action=\"dep-remove\"][data-upstream-id=' + JSON.stringify({json.dumps(task_b.id)}) + ']').click()"
        )
        self.page.wait(
            "document.querySelectorAll('#detail .dep-manage-current .dep-manage-row').length === 1 && "
            "!(document.querySelector('#detail .dep-manage-current')?.innerText || '').includes('Task-Beta')",
            what="Task-Beta removed from manage modal",
        )
        self.assertEqual(domain.dependencies_of(self.conn, gamma.id), [task_a.id])
        self.assertFalse(self.page.exceptions, self.page.exceptions)


if __name__ == "__main__":
    unittest.main()
