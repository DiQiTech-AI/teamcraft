"""Static contract + real Headless Chrome E2E tests for Next Detail Drawer UX.

Verifies:
- Click-outside backdrop dismissal on ``<dialog id="detail" class="drawer">``
  across Overview and all other console views (Members, Milestones, Config).
- Guard rails preventing accidental close when clicking inside the drawer or
  drag-selecting text from inside the drawer out onto the backdrop.
- Smooth open/close animations (``drawer-in`` / ``drawer-out`` /
  ``backdrop-in`` / ``backdrop-out`` and reduced-motion variants
  ``drawer-in-reduced`` / ``drawer-out-reduced``) for backdrop clicks, the
  Close button, and the Escape key.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from teamcraft import domain, milestones, storage

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

REPO_ROOT = Path(__file__).resolve().parents[1]
NEXT_DIR = REPO_ROOT / "teamcraft" / "api" / "web"


def _read_next(name: str) -> str:
    path = NEXT_DIR / name
    if not path.is_file():
        raise AssertionError(f"missing Next asset: {path}")
    return path.read_text(encoding="utf-8")


def _extract_css_block(css: str, marker: str) -> str:
    start = css.index(marker)
    brace_open = css.index("{", start)
    depth = 0
    for idx in range(brace_open, len(css)):
        if css[idx] == "{":
            depth += 1
        elif css[idx] == "}":
            depth -= 1
            if depth == 0:
                return css[brace_open + 1 : idx]
    raise AssertionError(f"unclosed CSS block for {marker!r}")


class DrawerUXStaticContractTests(unittest.TestCase):
    def test_index_html_cache_bust_and_drawer_ids(self) -> None:
        html = _read_next("index.html")
        self.assertRegex(html, r'href="style\.css\?v=\d{8}[a-z]?"')
        self.assertRegex(html, r'src="app\.js\?v=\d{8}[a-z]?"')
        for elem_id in ("detail", "detail-title", "detail-body", "close"):
            self.assertIn(f'id="{elem_id}"', html)

    def test_style_css_drawer_animations_and_reduced_motion(self) -> None:
        css = _read_next("style.css")
        for token in (
            "@keyframes drawer-in",
            "@keyframes drawer-out",
            "@keyframes backdrop-in",
            "@keyframes backdrop-out",
            "@keyframes drawer-in-reduced",
            "@keyframes drawer-out-reduced",
            "dialog#detail[open]",
            "dialog#detail[open]::backdrop",
            "dialog#detail.closing",
            "dialog#detail.closing::backdrop",
        ):
            self.assertIn(token, css, f"style.css missing {token!r}")

        drawer_in = _extract_css_block(css, "@keyframes drawer-in {")
        drawer_in_reduced = _extract_css_block(
            css, "@keyframes drawer-in-reduced {"
        )
        for name, keyframes in (
            ("drawer-in", drawer_in),
            ("drawer-in-reduced", drawer_in_reduced),
        ):
            for forbidden in ("translateX", "translate3d", "translate(", "transform"):
                self.assertNotIn(
                    forbidden,
                    keyframes,
                    f"{name} must keep drawer hit targets stationary",
                )
            self.assertIn("opacity: 0", keyframes)
            self.assertIn("opacity: 1", keyframes)

        drawer_out = _extract_css_block(css, "@keyframes drawer-out {")
        drawer_out_reduced = _extract_css_block(
            css, "@keyframes drawer-out-reduced {"
        )
        self.assertIn("transform: translateX(100%)", drawer_out)
        self.assertIn("opacity: 1", drawer_out)
        self.assertIn("opacity: 0", drawer_out_reduced)
        self.assertIn("opacity: 1", drawer_out_reduced)
        self.assertNotIn("transform", drawer_out_reduced)

        reduced_block = _extract_css_block(
            css, "@media (prefers-reduced-motion: reduce)"
        )
        self.assertIn("drawer-in-reduced", reduced_block)
        self.assertIn("drawer-out-reduced", reduced_block)
        self.assertIn("backdrop-in", reduced_block)
        self.assertIn("backdrop-out", reduced_block)

        for rule_match in re.finditer(r"([^{}]+)\{([^{}]*)\}", reduced_block):
            selector = rule_match.group(1)
            body = rule_match.group(2)
            if "*" in selector:
                self.assertNotIn("animation-duration", body)
                self.assertNotIn("animation-iteration-count", body)
            if "dialog#detail" in selector:
                self.assertNotIn("0.01ms", body)

    def test_app_js_drawer_interactions_and_unified_close_modal(self) -> None:
        js = _read_next("app.js")
        for marker in (
            "function isOutsideDialogBox(dlg, e)",
            "function cancelPendingDrawerClose()",
            "function modal(title, content)",
            "function closeModal(opts = {})",
            'addEventListener("cancel"',
            'addEventListener("pointerdown"',
            'addEventListener("click"',
            'addEventListener("close"',
            'closeModal({immediate: true})',
            'if (task.status==="needs_human") $("detail-body").append(reconcileForm(task));',
        ):
            self.assertIn(marker, js, f"app.js missing {marker!r}")

        # Direct $("detail").close() is only retained for the A7 reconcileForm contract
        # and routed through closeModal() via $("detail").close = () => closeModal().
        self.assertIn('$("detail").close = () => closeModal();', js)
        self.assertEqual(js.count('$("detail").close()'), 1)

        runtime_start = js.index("function readStoredLang()")
        runtime_code = js[runtime_start:]
        self.assertIsNone(
            re.search(r'\bt\(\s*"[^"]*"\s*\+', runtime_code),
            "app.js must not dynamically concatenate translation keys",
        )
        self.assertIsNone(
            re.search(r"[\u4e00-\u9fff]", runtime_code),
            "app.js runtime must not contain hardcoded CJK characters",
        )

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_node_syntax_check_app_js(self) -> None:
        proc = subprocess.run(
            ["node", "--check", str(NEXT_DIR / "app.js")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"node --check failed: {proc.stderr}")


@m306.requires_e2e
class DrawerUXChromeE2ETests(m306._E2EBase):
    """Real Headless Chrome E2E verifying drawer backdrop close & animations."""

    project_name = "drawer-ux-e2e"
    team_id = "team-drawer-ux-e2e"

    def _after_project(self) -> None:
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-drawer-ux-e2e', ?, '{}', 1000)",
                (str(self.root),),
            )

        task = domain.create_task(
            self.conn, self.project_id, "Drawer E2E Task", description="Verify drawer UX"
        )
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied", expected_version=task.version
        )
        att = domain.create_attempt(self.conn, task.id, expected_version=task.version)
        att = domain.transition_attempt(self.conn, att.id, "start")
        att = domain.transition_attempt(self.conn, att.id, "activated")
        sess = domain.register_session(
            self.conn, att.id, "codex", native_session_id="sess-drawer-1", pane_id="p1", state="working"
        )
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES (?, ?, 'Implement drawer UX', 'codex', 'Drawer E2E Task', '[]', 0, ?, 'p0', 'p1', 't1', NULL,"
                " '[\"--model\", \"gpt-5.4\", \"--effort\", \"medium\"]', NULL,"
                " 'right', 15000, 'prompt_submitted', 1, 'working', NULL, ?, ?, ?, 1000, 1000)",
                ("dev_alpha", "developer", str(self.root), task.id, att.id, sess.id),
            )

        milestones.create_milestone(
            self.conn,
            self.project_id,
            "Drawer Milestone",
            description="Milestone for drawer close test",
            status="active",
            position=1,
        )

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
            what="overview KPI cards rendered",
        )

    def _install_closing_observer(self) -> None:
        self.page.js(
            "(function(){"
            "  const dlg = document.getElementById('detail');"
            "  window.__drawerClosingSeen = false;"
            "  if (window.__drawerObserver) window.__drawerObserver.disconnect();"
            "  const obs = new MutationObserver(() => {"
            "    if (dlg.classList.contains('closing')) window.__drawerClosingSeen = true;"
            "  });"
            "  obs.observe(dlg, { attributes: true, attributeFilter: ['class'] });"
            "  window.__drawerObserver = obs;"
            "  return true;"
            "})()"
        )

    def _reset_closing_seen(self) -> None:
        self.page.js("window.__drawerClosingSeen = false; true;")

    def _click_at(self, x: float, y: float) -> None:
        self.page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.page.call(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1, "buttons": 1},
        )
        self.page.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1, "buttons": 0},
        )

    def _drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x1, "y": y1})
        self.page.call(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x1, "y": y1, "button": "left", "clickCount": 1, "buttons": 1},
        )
        self.page.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": x2, "y": y2, "button": "left", "buttons": 1},
        )
        self.page.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x2, "y": y2, "button": "left", "clickCount": 1, "buttons": 0},
        )

    def _press_escape(self) -> None:
        self.page.call(
            "Input.dispatchKeyEvent",
            {"type": "rawKeyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
        )
        self.page.call(
            "Input.dispatchKeyEvent",
            {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
        )

    def _wait_drawer_open(self, what: str = "drawer open") -> None:
        self.page.wait("document.getElementById('detail').open === true", what=what)

    def _wait_drawer_closed(self, what: str = "drawer closed") -> None:
        self.page.wait(
            "document.getElementById('detail').open === false && "
            "!document.getElementById('detail').classList.contains('closing')",
            what=what,
        )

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
            f"unexpected browser dialogs: {self.page.dialogs}",
        )

    def test_drawer_backdrop_close_drag_guard_and_animations_e2e(self) -> None:
        self._login_next()
        self._install_closing_observer()
        self.page.wait(
            "document.querySelector('.topo-node') !== null",
            what="overview topology member card rendered",
        )

        # Match the default CI media setting and prove that an immediate real
        # pointer click lands on #close while the entrance animation is active.
        self.page.call(
            "Emulation.setEmulatedMedia",
            {
                "features": [
                    {"name": "prefers-reduced-motion", "value": "no-preference"}
                ]
            },
        )
        self.assertFalse(
            self.page.js("matchMedia('(prefers-reduced-motion: reduce)').matches")
        )
        self.page.js(
            "window.__drawerImmediateCloseClicked = false;"
            "document.getElementById('close').addEventListener('click', () => {"
            "  window.__drawerImmediateCloseClicked = true;"
            "}, { once: true });"
            "true;"
        )
        self._reset_closing_seen()
        self.page.click_css(".topo-node")
        self._wait_drawer_open("drawer open for immediate close test")
        close_coords = json.loads(
            str(
                self.page.js(
                    "(function(){"
                    "  const rect = document.getElementById('close').getBoundingClientRect();"
                    "  return JSON.stringify({"
                    "    x: Math.round(rect.left + rect.width / 2),"
                    "    y: Math.round(rect.top + rect.height / 2)"
                    "  });"
                    "})()"
                )
            )
        )
        self._click_at(close_coords["x"], close_coords["y"])
        self._wait_drawer_closed("drawer immediately closed via stationary #close")
        self.assertTrue(self.page.js("window.__drawerImmediateCloseClicked === true"))
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 1. Overview: click member card (.topo-node) to open drawer
        self.page.click_css(".topo-node")
        self._wait_drawer_open("overview member drawer open")

        title = self.page.js("document.getElementById('detail-title').textContent || ''")
        self.assertIn("dev_alpha", str(title))

        anim_name = self.page.js("getComputedStyle(document.getElementById('detail')).animationName")
        self.assertIn(anim_name, ("drawer-in", "drawer-in-reduced"))

        # Compute a point inside #detail-body and a point on the outside backdrop
        coords = json.loads(
            str(
                self.page.js(
                    "(function(){"
                    "  const dlg = document.getElementById('detail').getBoundingClientRect();"
                    "  const body = document.getElementById('detail-body').getBoundingClientRect();"
                    "  return JSON.stringify({"
                    "    insideX: Math.round(body.left + body.width / 2),"
                    "    insideY: Math.round(body.top + Math.min(80, body.height / 2)),"
                    "    outsideX: Math.max(20, Math.round(Math.min(30, dlg.left - 30))),"
                    "    outsideY: 200"
                    "  });"
                    "})()"
                )
            )
        )

        # Clicking inside the drawer must NOT close it
        self._click_at(coords["insideX"], coords["insideY"])
        time.sleep(0.25)
        self.assertTrue(self.page.js("document.getElementById('detail').open"))

        # Dragging from inside the drawer out to the backdrop must NOT close it
        self._drag(
            coords["insideX"], coords["insideY"], coords["outsideX"], coords["outsideY"]
        )
        time.sleep(0.25)
        self.assertTrue(self.page.js("document.getElementById('detail').open"))

        # Clicking on the outside backdrop MUST trigger .closing animation and close the drawer
        self._reset_closing_seen()
        self._click_at(coords["outsideX"], coords["outsideY"])
        self._wait_drawer_closed("drawer closed via backdrop click on overview")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 2. Close button triggers smooth close
        self.page.click_css(".topo-node")
        self._wait_drawer_open("re-open drawer for close button test")
        self._reset_closing_seen()
        self.page.click_css("#close")
        self._wait_drawer_closed("drawer closed via #close button")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 3. Escape key triggers smooth close
        self.page.click_css(".topo-node")
        self._wait_drawer_open("re-open drawer for Escape test")
        self._reset_closing_seen()
        self._press_escape()
        self._wait_drawer_closed("drawer closed via Escape key")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 4. Members view: open member detail drawer -> backdrop click closes smoothly
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "document.querySelector('#nav [data-view=agents]')?.getAttribute('aria-current') === 'page'",
            what="navigated to agents view",
        )
        self.page.click_button("dev_alpha")
        self._wait_drawer_open("members view drawer open")
        self._reset_closing_seen()
        self._click_at(coords["outsideX"], coords["outsideY"])
        self._wait_drawer_closed("members view drawer closed via backdrop")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 5. Milestones view: open '新建里程碑' drawer -> backdrop click closes smoothly
        self.page.click_css('#nav button[data-view="milestones"]')
        self.page.wait(
            "document.querySelector('#nav [data-view=milestones]')?.getAttribute('aria-current') === 'page'",
            what="navigated to milestones view",
        )
        self.page.click_button("新建里程碑")
        self._wait_drawer_open("milestones drawer open")
        self._reset_closing_seen()
        self._click_at(coords["outsideX"], coords["outsideY"])
        self._wait_drawer_closed("milestones drawer closed via backdrop")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        # 6. Config Center view: open '新增候选模型' drawer -> backdrop click closes smoothly
        self.page.click_css('#nav button[data-view="config"]')
        self.page.wait(
            "document.querySelector('#nav [data-view=config]')?.getAttribute('aria-current') === 'page'",
            what="navigated to config view",
        )
        self.page.wait(
            "typeof presetsState !== 'undefined' && !presetsState.loading && !catalogState.loading && document.querySelector('#main table') !== null",
            what="config initial loads settled",
        )
        self.page.click_button("可选模型目录")
        self.page.wait(
            "[...document.querySelectorAll('#main button')].some(b => !b.disabled && b.textContent.trim() === '新增候选模型')",
            what="add candidate model button visible",
        )
        self.page.click_button("新增候选模型")
        self._wait_drawer_open("config catalog drawer open")
        self._reset_closing_seen()
        self._click_at(coords["outsideX"], coords["outsideY"])
        self._wait_drawer_closed("config catalog drawer closed via backdrop")
        self.assertTrue(self.page.js("window.__drawerClosingSeen === true"))

        self._assert_no_browser_errors()


if __name__ == "__main__":
    unittest.main()
