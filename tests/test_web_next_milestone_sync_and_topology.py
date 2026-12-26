"""Static contracts, Node layout checks, and Headless Chrome E2E tests for:

1. Overview topology hidden-ancestor transitive spawn edge bridging
   (``ceo -> completed dev -> active tester`` retains a directional arrow in
   active-only mode and expands back to direct edges in include-history mode).
2. Next Milestones page declarative Export Plan and Import Plan (preview ->
   confirm with optional ``sync_status`` toggle and sanitized error handling).
"""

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
NEXT_DIR = REPO_ROOT / "teamcraft" / "api" / "web" / "next"

FORBIDDEN_SINKS = (
    "innerHTML",
    "outerHTML",
    "document.write",
    "insertAdjacentHTML",
    "eval(",
    "new Function",
)


def _read_next(name: str) -> str:
    return (NEXT_DIR / name).read_text(encoding="utf-8")


class NextMilestoneSyncAndTopologyStaticTests(unittest.TestCase):
    def test_i18n_symmetry_zero_sinks_cache_bust_and_node_check(self) -> None:
        app_js = _read_next("app.js")
        topo_js = _read_next("topology.js")
        html = _read_next("index.html")

        for name, content in (("app.js", app_js), ("topology.js", topo_js)):
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, content, f"forbidden sink {sink!r} in {name}")

        zh_start = app_js.index("zh: {")
        en_start = app_js.index("en: {", zh_start)
        runtime_start = app_js.index("function readStoredLang()", en_start)
        zh_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', app_js[zh_start:en_start]))
        en_pairs = dict(
            re.findall(r'"([^"]+)":\s*"([^"]*)"', app_js[en_start:runtime_start])
        )
        self.assertEqual(set(zh_pairs), set(en_pairs))
        for key, zh_val in zh_pairs.items():
            self.assertEqual(
                sorted(re.findall(r"\{(\w+)\}", zh_val)),
                sorted(re.findall(r"\{(\w+)\}", en_pairs[key])),
                f"placeholder mismatch for {key}",
            )

        for pattern in (
            r'href="style\.css\?v=\d{8}[a-z]?"',
            r'href="topology\.css\?v=\d{8}[a-z]?"',
            r'src="topology\.js\?v=\d{8}[a-z]?"',
            r'src="app\.js\?v=\d{8}[a-z]?"',
        ):
            self.assertRegex(html, pattern)

        if shutil.which("node"):
            for js_file in ("topology.js", "app.js"):
                res = subprocess.run(
                    ["node", "--check", str(NEXT_DIR / js_file)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_topology_compute_layout_bridged_multihop_history_and_cycle_safety(
        self,
    ) -> None:
        topo_path = NEXT_DIR / "topology.js"
        script = f"""
const assert = require("assert");
const topo = require({json.dumps(str(topo_path))});

const members = [
  {{ name: "ceo", role: "ceo", phase: "prompt_submitted", session_state: "working", pane_id: "w6:p3", from_pane_id: null }},
  {{ name: "cto_done", role: "cto", phase: "completed", session_state: "done", pane_id: "w6:pA", from_pane_id: "w6:p3" }},
  {{ name: "dev_done", role: "developer", phase: "completed", session_state: "done", pane_id: "w6:pB", from_pane_id: "w6:p3" }},
  {{ name: "dev_multi_done", role: "developer", phase: "released", session_state: "exited", pane_id: "w6:pB2", from_pane_id: "w6:pA" }},
  {{ name: "tester_live", role: "tester", phase: "prompt_submitted", session_state: "working", pane_id: "w6:pC", from_pane_id: "w6:pB" }},
  {{ name: "tester_multi", role: "tester", phase: "prompt_submitted", session_state: "working", pane_id: "w6:pC2", from_pane_id: "w6:pB2" }},
];

const active = topo.computeLayout(members, {{ nodes: [] }}, {{ activeOnly: true }});
const activeNames = active.nodes.map(n => n.name).sort();
assert.deepStrictEqual(activeNames, ["ceo", "tester_live", "tester_multi"]);
const eLive = active.edges.find(e => e.id === "spawn:ceo->tester_live");
const eMulti = active.edges.find(e => e.id === "spawn:ceo->tester_multi");
assert(eLive && eLive.bridged === true, "expected bridged edge ceo->tester_live");
assert(eMulti && eMulti.bridged === true, "expected multi-hop bridged edge ceo->tester_multi");

const all = topo.computeLayout(members, {{ nodes: [] }}, {{ activeOnly: false }});
const direct1 = all.edges.find(e => e.id === "spawn:ceo->dev_done");
const direct2 = all.edges.find(e => e.id === "spawn:dev_done->tester_live");
assert(direct1 && direct1.bridged === false, "expected direct edge ceo->dev_done in history mode");
assert(direct2 && direct2.bridged === false, "expected direct edge dev_done->tester_live in history mode");
assert(!all.edges.some(e => e.id === "spawn:ceo->tester_live"), "no shortcut edge when intermediate visible");

// Cycle among hidden ancestors must terminate cleanly
const cyclic = [
  {{ name: "ceo", role: "ceo", phase: "prompt_submitted", session_state: "working", pane_id: "p0", from_pane_id: null }},
  {{ name: "h1", role: "developer", phase: "completed", pane_id: "p1", from_pane_id: "p2" }},
  {{ name: "h2", role: "developer", phase: "completed", pane_id: "p2", from_pane_id: "p1" }},
  {{ name: "orphan_live", role: "tester", phase: "prompt_submitted", session_state: "working", pane_id: "p3", from_pane_id: "p1" }},
];
const cycLayout = topo.computeLayout(cyclic, {{ nodes: [] }}, {{ activeOnly: true }});
assert.strictEqual(cycLayout.nodes.length, 2);
assert(cycLayout.nodes.every(n => Number.isFinite(n.x) && Number.isFinite(n.y)));
console.log("topo-bridge-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "topo-bridge-ok")


@m306.requires_e2e
class NextMilestoneSyncAndTopologyChromeE2ETests(m306._E2EBase):
    project_name = "topo-ms-sync-e2e"
    team_id = "team-topo-ms-sync-e2e"

    def _after_project(self) -> None:
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta "
                "(id, team_id, project_root, herdr_session_json, created_at) "
                "VALUES (1, ?, ?, '{}', 1000)",
                (self.team_id, str(self.root)),
            )

        def _insert_member(
            name: str,
            role: str,
            phase: str,
            pane_id: str,
            from_pane_id: str | None,
            task_id: str | None,
            attempt_id: str | None,
            session_id: str | None,
        ) -> None:
            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO members ("
                    " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                    " opencode_config_content, direction, start_timeout_ms, phase,"
                    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                    " session_id, created_at, updated_at"
                    ") VALUES (?, ?, 'resp', 'agy', 'work', '[]', 0, ?, ?, ?, 't1', NULL,"
                    " '[\"--model\", \"gemini-4-neon-medium\"]', NULL,"
                    " 'right', 15000, ?, 1, 'working', NULL, ?, ?, ?, 1000, 1000)",
                    (
                        name,
                        role,
                        str(self.root),
                        from_pane_id,
                        pane_id,
                        phase,
                        task_id,
                        attempt_id,
                        session_id,
                    ),
                )

        def _running_task(title: str, pane_id: str, native_id: str):
            t = domain.create_task(self.conn, self.project_id, title, description=title)
            t = domain.apply_task_event(
                self.conn, t.id, "dependencies_satisfied", expected_version=t.version
            )
            att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
            att = domain.transition_attempt(self.conn, att.id, "start")
            att = domain.transition_attempt(self.conn, att.id, "activated")
            sess = domain.register_session(
                self.conn,
                att.id,
                "agy",
                native_session_id=native_id,
                pane_id=pane_id,
                state="working",
            )
            return t.id, att.id, sess.id

        ceo_t, ceo_a, ceo_s = _running_task("CEO Lead", "w6:p3", "nat-ceo")
        t1, a1, s1 = _running_task("Live Tester 1", "w6:pC", "nat-t1")
        t2, a2, s2 = _running_task("Live Tester 2", "w6:pC2", "nat-t2")

        _insert_member("ceo", "ceo", "prompt_submitted", "w6:p3", None, ceo_t, ceo_a, ceo_s)
        _insert_member("cto_done", "cto", "completed", "w6:pA", "w6:p3", None, None, None)
        _insert_member("dev_done", "developer", "completed", "w6:pB", "w6:p3", None, None, None)
        _insert_member("dev_multi_done", "developer", "released", "w6:pB2", "w6:pA", None, None, None)
        _insert_member("tester_live", "tester", "prompt_submitted", "w6:pC", "w6:pB", t1, a1, s1)
        _insert_member("tester_multi", "tester", "prompt_submitted", "w6:pC2", "w6:pB2", t2, a2, s2)

        # Milestones + bound running task for Export / Import UI E2E
        self.alpha = milestones.create_milestone(
            self.conn,
            self.project_id,
            "Alpha",
            description="Initial alpha",
            status="active",
            position=10,
        )
        self.local_only = milestones.create_milestone(
            self.conn,
            self.project_id,
            "LocalOnly",
            description="Keep local stage",
            status="planned",
            position=90,
        )
        self.bound_task_id = t1
        milestones.assign_task(self.conn, self.project_id, self.alpha.id, self.bound_task_id)

    def _login_next(self) -> None:
        self.page.open(f"{self.backend.base_url}/static/next/index.html")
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
        self.assertEqual(
            "ok", self.page.rpc("setSelect", "#project-select", self.project_id)
        )
        self.page.wait(
            "document.querySelectorAll('.topo-svg .topo-node').length >= 3",
            what="topology SVG rendered",
        )

    def test_overview_topology_bridges_hidden_ancestors_and_restores_in_history(
        self,
    ) -> None:
        self._login_next()

        # Default active-only mode hides completed/released intermediates and bridges CEO -> testers
        active_info = self.page.js(
            """(() => {
              const nodes = [...document.querySelectorAll('.topo-svg .topo-node')].map(n => n.dataset.member);
              const e1 = document.querySelector('path[data-edge="spawn:ceo->tester_live"]');
              const e2 = document.querySelector('path[data-edge="spawn:ceo->tester_multi"]');
              return {
                nodes,
                e1: e1 ? { bridged: e1.getAttribute('data-bridged'), cls: e1.getAttribute('class'), marker: e1.getAttribute('marker-end') } : null,
                e2: e2 ? { bridged: e2.getAttribute('data-bridged'), cls: e2.getAttribute('class'), marker: e2.getAttribute('marker-end') } : null
              };
            })()"""
        )
        self.assertNotIn("dev_done", active_info["nodes"])
        self.assertNotIn("cto_done", active_info["nodes"])
        self.assertIsNotNone(active_info["e1"])
        self.assertEqual(active_info["e1"]["bridged"], "true")
        self.assertIn("topo-edge-spawn-bridged", active_info["e1"]["cls"])
        self.assertEqual(active_info["e1"]["marker"], "url(#topo-arrow-spawn)")
        self.assertIsNotNone(active_info["e2"])
        self.assertEqual(active_info["e2"]["bridged"], "true")

        # Toggle to "Include history" -> intermediates visible, direct edges restored without bridged attribute
        self.page.click_css(".topo-controls > button.topo-btn[aria-pressed]")
        self.page.wait(
            "document.querySelector('path[data-edge=\"spawn:ceo->dev_done\"]') !== null && "
            "document.querySelector('path[data-edge=\"spawn:dev_done->tester_live\"]') !== null",
            what="history mode direct edges rendered",
        )
        hist_info = self.page.js(
            """(() => {
              const d1 = document.querySelector('path[data-edge="spawn:ceo->dev_done"]');
              const d2 = document.querySelector('path[data-edge="spawn:dev_done->tester_live"]');
              const shortcut = document.querySelector('path[data-edge="spawn:ceo->tester_live"]');
              return {
                d1Bridged: d1 ? d1.getAttribute('data-bridged') : 'missing',
                d2Bridged: d2 ? d2.getAttribute('data-bridged') : 'missing',
                hasShortcut: Boolean(shortcut)
              };
            })()"""
        )
        self.assertIsNone(hist_info["d1Bridged"])
        self.assertIsNone(hist_info["d2Bridged"])
        self.assertFalse(hist_info["hasShortcut"])

    def test_milestones_export_and_import_modal_full_e2e(self) -> None:
        self._login_next()
        self.page.click_css('button[data-view="milestones"]')
        self.page.wait(
            "document.querySelector('[data-action=\"milestone-export\"]') !== null && "
            "document.querySelector('[data-action=\"milestone-import\"]') !== null",
            what="milestone export/import buttons visible",
        )

        # 1. Intercept Blob/anchor download and click Export Plan
        self.page.js(
            """(() => {
              window.__exported = null;
              const origCreate = URL.createObjectURL.bind(URL);
              URL.createObjectURL = (blob) => {
                blob.text().then(txt => { window.__exportedText = txt; });
                return origCreate(blob);
              };
              const origClick = HTMLAnchorElement.prototype.click;
              HTMLAnchorElement.prototype.click = function() {
                if (this.download) { window.__exportedName = this.download; return; }
                return origClick.apply(this, arguments);
              };
            })()"""
        )
        self.page.click_css('[data-action="milestone-export"]')
        self.page.wait(
            "window.__exportedName === 'milestones-plan.json' && typeof window.__exportedText === 'string'",
            what="milestone plan exported and downloaded",
        )
        exported_json = json.loads(self.page.js("window.__exportedText"))
        self.assertEqual(exported_json["schema_version"], 1)
        self.assertEqual(
            [m["title"] for m in exported_json["milestones"]],
            ["Alpha", "LocalOnly"],
        )

        # 2. Open Import Plan modal -> Confirm must be disabled before preview
        self.page.click_css('[data-action="milestone-import"]')
        self.page.wait(
            "document.querySelector('.milestone-import-textarea') !== null",
            what="import modal opened",
        )
        self.assertTrue(
            self.page.js("document.querySelector('[data-action=\"milestone-import-confirm\"]').disabled")
        )

        # 3. Sensitive content shows inline error without echoing secret; Confirm stays disabled
        secret_payload = json.dumps(
            {
                "schema_version": 1,
                "milestones": [
                    {
                        "title": "Bad",
                        "description": "password=supersecret123",
                        "status": "planned",
                        "position": 5,
                    }
                ],
            }
        )
        self.assertEqual(
            "ok", self.page.rpc("setInput", ".milestone-import-textarea", secret_payload)
        )
        self.page.click_css('[data-action="milestone-import-preview"]')
        self.page.wait(
            "document.querySelector('.milestone-import-error') && "
            "!document.querySelector('.milestone-import-error').hidden",
            what="inline error shown for sensitive content",
        )
        err_text = self.page.js("document.querySelector('.milestone-import-error').textContent")
        self.assertNotIn("supersecret123", err_text)
        self.assertTrue(
            self.page.js("document.querySelector('[data-action=\"milestone-import-confirm\"]').disabled")
        )

        # 4. Valid plan preview with sync_status=false -> Alpha updates description/position only
        valid_payload = json.dumps(
            {
                "schema_version": 1,
                "milestones": [
                    {
                        "title": "Alpha",
                        "description": "Updated from UI",
                        "status": "completed",
                        "position": 15,
                    },
                    {
                        "title": "Beta",
                        "description": "Added from UI",
                        "status": "planned",
                        "position": 20,
                    },
                ],
            },
            indent=2,
        )
        self.assertEqual(
            "ok", self.page.rpc("setInput", ".milestone-import-textarea", valid_payload)
        )
        self.page.click_css('[data-action="milestone-import-preview"]')
        self.page.wait(
            "!document.querySelector('.milestone-import-preview').hidden && "
            "!document.querySelector('[data-action=\"milestone-import-confirm\"]').disabled",
            what="preview rendered and confirm enabled",
        )
        preview_fields = self.page.js(
            """(() => {
              const items = [...document.querySelectorAll('.milestone-import-change-item')];
              return items.map(li => ({
                title: li.querySelector('.milestone-import-change-title')?.textContent,
                fields: li.querySelector('.milestone-import-fields')?.textContent
              }));
            })()"""
        )
        by_title = {item["title"]: item["fields"] for item in preview_fields}
        self.assertEqual(by_title["Alpha"], "description, position")

        # 5. Toggle sync_status checkbox -> preview clears and confirm re-disables
        self.page.click_css('.milestone-import-modal input[type="checkbox"]')
        self.page.wait(
            "document.querySelector('.milestone-import-preview').hidden && "
            "document.querySelector('[data-action=\"milestone-import-confirm\"]').disabled",
            what="sync_status toggle invalidates preview",
        )

        # 6. Re-preview with sync_status=true -> Alpha now includes status; confirm imports and refreshes UI
        self.page.click_css('[data-action="milestone-import-preview"]')
        self.page.wait(
            "!document.querySelector('.milestone-import-preview').hidden && "
            "!document.querySelector('[data-action=\"milestone-import-confirm\"]').disabled",
            what="re-preview rendered with sync_status=true",
        )
        preview_fields_sync = self.page.js(
            """(() => {
              const items = [...document.querySelectorAll('.milestone-import-change-item')];
              return items.map(li => ({
                title: li.querySelector('.milestone-import-change-title')?.textContent,
                fields: li.querySelector('.milestone-import-fields')?.textContent
              }));
            })()"""
        )
        by_title_sync = {item["title"]: item["fields"] for item in preview_fields_sync}
        self.assertEqual(by_title_sync["Alpha"], "description, status, position")

        self.page.click_css('[data-action="milestone-import-confirm"]')
        self.page.wait(
            "!document.getElementById('detail').open && "
            "[...document.querySelectorAll('.stage h3')].some(h => h.textContent === 'Beta')",
            what="import confirmed, modal closed, and Beta visible in stages list",
        )

        # Verify DB state: Alpha updated to completed, Beta added, LocalOnly kept, bound task still running & assigned
        rows = {
            m.title: m
            for m in milestones.project_milestones(self.conn, self.project_id)
        }
        self.assertEqual(set(rows), {"Alpha", "Beta", "LocalOnly"})
        self.assertEqual(rows["Alpha"].status, "completed")
        self.assertEqual(rows["Alpha"].description, "Updated from UI")
        self.assertEqual(rows["Alpha"].position, 15)
        self.assertEqual(
            milestones.current_task_milestone(self.conn, self.project_id, self.bound_task_id),
            self.alpha.id,
        )
        self.assertEqual(domain.get_task(self.conn, self.bound_task_id).status, "running")


if __name__ == "__main__":
    unittest.main()
