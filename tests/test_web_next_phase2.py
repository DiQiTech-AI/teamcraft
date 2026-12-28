"""Phase 2 tests for backend query enhancements and Next SVG topology dashboard.

Covers:
1. Backend ``query.py`` helpers: ``_normalize_role_key``, ``_launch_models``,
   ``_launch_models_with_source``, and ``QueryService.project_roster()``
   on a real temporary SQLite database.
2. Frontend offline/security contracts across all ``teamcraft/api/web/*``
   assets including ``topology.js`` and ``topology.css``.
3. Strict I18N symmetry, zero Chinese in ``I18N.en`` and JS runtime, and
   zero ``t`` shadowing in both ``app.js`` and ``topology.js``.
4. Node runtime tests for ``topology.js`` ``computeLayout()``: hierarchical
   layering, CEO at layer 0, spawn & dependency edges, cycle safety,
   ``activeOnly`` fallback, isolated member placement, finite non-overlapping
   coordinates.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from teamcraft import domain, query, storage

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


def _fake_launch_row(
    *,
    agent_args: list[str] | None = None,
    opencode_config: dict | None = None,
) -> dict[str, str | None]:
    return {
        "agent_args_json": json.dumps(agent_args) if agent_args is not None else None,
        "opencode_config_content": (
            json.dumps(opencode_config) if opencode_config is not None else None
        ),
    }


class QueryPhase2BackendTests(unittest.TestCase):
    def test_normalize_role_key_all_roles_aliases_and_unknown(self) -> None:
        cases = {
            "ceo": "ceo",
            "CEO": "ceo",
            "  cto  ": "cto",
            "developer": "dev",
            "Developer": "dev",
            "dev": "dev",
            "designer": "design",
            "design": "design",
            "tester": "test",
            "test": "test",
            "doc": "doc",
            "custom": "custom",
            "architect": "custom",
            "": "custom",
            "   ": "custom",
            None: "custom",
        }
        for raw, expected in cases.items():
            self.assertEqual(query._normalize_role_key(raw), expected, f"raw={raw!r}")

    def test_launch_models_with_source_explicit_args_and_model_suffix(self) -> None:
        # Codex -c model_reasoning_effort=medium
        row = _fake_launch_row(
            agent_args=["--model", "gpt-5.4", "-c", 'model_reasoning_effort="medium"']
        )
        self.assertEqual(
            query._launch_models_with_source(row),  # type: ignore[arg-type]
            ("gpt-5.4", "medium", "explicit_arg"),
        )
        self.assertEqual(
            query._launch_models(row),  # type: ignore[arg-type]
            ("gpt-5.4", "medium"),
        )

        # --effort high and --reasoning-effort=xhigh
        row_effort = _fake_launch_row(agent_args=["-m", "claude-opus", "--effort", "high"])
        self.assertEqual(
            query._launch_models_with_source(row_effort),  # type: ignore[arg-type]
            ("claude-opus", "high", "explicit_arg"),
        )
        row_re = _fake_launch_row(agent_args=["--model=o3", "--reasoning-effort=xhigh"])
        self.assertEqual(
            query._launch_models_with_source(row_re),  # type: ignore[arg-type]
            ("o3", "xhigh", "explicit_arg"),
        )

        # agy model suffix recognition preserves configured_model verbatim
        for suffix in ("low", "medium", "high", "xhigh"):
            model_name = f"gemini-4-neon-{suffix}"
            row_suffix = _fake_launch_row(agent_args=["--model", model_name])
            self.assertEqual(
                query._launch_models_with_source(row_suffix),  # type: ignore[arg-type]
                (model_name, suffix, "model_suffix"),
            )

        # Explicit arg takes precedence over model suffix
        row_both = _fake_launch_row(
            agent_args=["--model", "gemini-4-neon-low", "--effort", "high"]
        )
        self.assertEqual(
            query._launch_models_with_source(row_both),  # type: ignore[arg-type]
            ("gemini-4-neon-low", "high", "explicit_arg"),
        )

        # Unconfigured never fabricates a default
        row_none = _fake_launch_row(agent_args=["--model", "gpt-5.4"])
        self.assertEqual(
            query._launch_models_with_source(row_none),  # type: ignore[arg-type]
            ("gpt-5.4", None, "unconfigured"),
        )

    def test_project_roster_returns_role_key_and_effort_source_on_real_sqlite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-p2-roster-") as tmp:
            root = Path(tmp)
            db_path = root / ".teamcraft" / "state.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            storage.migrate_to_head(db_path)
            conn = storage.connect(db_path)
            try:
                proj = domain.create_project(conn, "Phase2Proj", str(root))
                members_seed = [
                    (
                        "ceo",
                        "ceo",
                        "codex",
                        json.dumps(["--model", "gpt-5.4", "-c", "model_reasoning_effort=high"]),
                    ),
                    (
                        "dev_a",
                        "developer",
                        "agy",
                        json.dumps(["--model", "gemini-4-neon-medium"]),
                    ),
                    (
                        "qa_b",
                        "tester",
                        "claude",
                        json.dumps(["--model", "claude-sonnet-4"]),
                    ),
                ]
                with storage.transaction(conn) as tx:
                    tx.execute(
                        "INSERT INTO runtime_meta"
                        " (id, team_id, project_root, herdr_session_json, created_at)"
                        " VALUES (1, 'team-p2', ?, '{}', 1000)",
                        (str(root),),
                    )
                    for idx, (name, role, kind, args_json) in enumerate(members_seed, start=1):
                        tx.execute(
                            "INSERT INTO members ("
                            " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                            " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                            " opencode_config_content, direction, start_timeout_ms, phase,"
                            " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                            " session_id, created_at, updated_at"
                            ") VALUES (?, ?, 'resp', ?, 'task', '[]', 0, ?, NULL, ?, ?, NULL, ?,"
                            " NULL, 'right', 15000, 'active', 1, 'working', NULL, NULL, NULL, NULL, ?, ?)",
                            (name, role, kind, str(root), f"pane-{idx}", f"term-{idx}", args_json, idx, idx),
                        )
            finally:
                conn.close()

            svc = query.QueryService(db_path)
            roster = svc.project_roster(proj.id)
            by_name = {m["name"]: m for m in roster["items"]}

            self.assertEqual(by_name["ceo"]["role"], "ceo")
            self.assertEqual(by_name["ceo"]["role_key"], "ceo")
            self.assertEqual(by_name["ceo"]["reasoning_effort"], "high")
            self.assertEqual(by_name["ceo"]["effort_source"], "explicit_arg")

            self.assertEqual(by_name["dev_a"]["role"], "developer")
            self.assertEqual(by_name["dev_a"]["role_key"], "dev")
            self.assertEqual(by_name["dev_a"]["configured_model"], "gemini-4-neon-medium")
            self.assertEqual(by_name["dev_a"]["reasoning_effort"], "medium")
            self.assertEqual(by_name["dev_a"]["effort_source"], "model_suffix")

            self.assertEqual(by_name["qa_b"]["role"], "tester")
            self.assertEqual(by_name["qa_b"]["role_key"], "test")
            self.assertIsNone(by_name["qa_b"]["reasoning_effort"])
            self.assertEqual(by_name["qa_b"]["effort_source"], "unconfigured")


class NextPhase2SecurityAndContractTests(unittest.TestCase):
    def test_no_forbidden_sinks_urls_or_strings_across_next_assets(self) -> None:
        allowed_html_urls = {"https://github.com/DiQiTech-AI/teamcraft"}
        for name in ALL_NEXT_ASSETS:
            text = _read_next(name)
            for sink in FORBIDDEN_SINKS:
                self.assertNotIn(sink, text, f"{name} contains forbidden sink {sink!r}")
            found = set(re.findall(r"https?://[^\s\"'<>)]+", text))
            unexpected = found - allowed_html_urls if name == "index.html" else found
            self.assertEqual(
                unexpected,
                set(),
                f"{name} must not contain unexpected external http(s):// URLs: {sorted(unexpected)}",
            )
            for forbidden in FORBIDDEN_STRINGS:
                self.assertNotIn(forbidden, text, f"{name} contains forbidden string {forbidden!r}")

    def test_index_html_loads_topology_before_app(self) -> None:
        html = _read_next("index.html")
        self.assertIn("topology.css", html)
        topo_idx = html.index("topology.js")
        app_idx = html.index("app.js")
        self.assertLess(topo_idx, app_idx, "topology.js must load before app.js")
        self.assertRegex(html, r'<script\s+src="topology\.js[^"]*"\s+defer>')

    def test_ci_wheel_required_assets_include_topology(self) -> None:
        ci_text = CI_YML.read_text(encoding="utf-8")
        self.assertIn('"teamcraft/api/web/topology.js"', ci_text)
        self.assertIn('"teamcraft/api/web/topology.css"', ci_text)

    def test_i18n_symmetry_and_no_chinese_or_t_shadowing_in_runtime(self) -> None:
        app_js = _read_next("app.js")
        zh_start = app_js.index("zh: {")
        en_start = app_js.index("en: {", zh_start)
        runtime_start = app_js.index("function readStoredLang()", en_start)

        zh_block = app_js[zh_start:en_start]
        en_block = app_js[en_start:runtime_start]
        runtime_block = app_js[runtime_start:]

        zh_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', zh_block))
        en_pairs = dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', en_block))
        self.assertEqual(set(zh_pairs), set(en_pairs))

        for key, zh_val in zh_pairs.items():
            zh_vars = sorted(re.findall(r"\{(\w+)\}", zh_val))
            en_vars = sorted(re.findall(r"\{(\w+)\}", en_pairs[key]))
            self.assertEqual(zh_vars, en_vars, f"placeholder mismatch for {key}")

        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", en_block), [])

        for label, src in (("app.js", runtime_block), ("topology.js", _read_next("topology.js"))):
            cleaned = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
            cleaned = re.sub(r"//.*", "", cleaned)
            self.assertEqual(
                re.findall(r"[\u4e00-\u9fff]+", cleaned),
                [],
                f"{label} runtime must not contain hardcoded Chinese",
            )
            self.assertIsNone(
                re.search(
                    r"function\s+\w+\([^)]*\bt\b|\b(const|let|var)\s+t\b|\bt\s*=>",
                    cleaned,
                ),
                f"{label} must not shadow translation helper t",
            )

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_node_syntax_check_all_next_js(self) -> None:
        for name in ("app.js", "relationships.js", "topology.js"):
            proc = subprocess.run(
                ["node", "--check", str(NEXT_DIR / name)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"node --check failed for {name}: {proc.stderr}")


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class TopologyNodeRuntimeTests(unittest.TestCase):
    def test_compute_layout_hierarchy_edges_cycles_fallback_and_no_overlap(self) -> None:
        topo_path = str(NEXT_DIR / "topology.js")
        script = f"""
const assert = require("assert");
const topo = require({json.dumps(topo_path)});
assert.strictEqual(typeof topo.computeLayout, "function");
assert.strictEqual(typeof topo.render, "function");

const now = Date.now();
const freshIso = new Date(now - 5000).toISOString();

const members = [
  {{ name: "ceo", role: "ceo", role_key: "ceo", pane_id: "p0", from_pane_id: null, session_state: "working", observation_state: "working", observation_time: freshIso, task_id: null }},
  {{ name: "dev_1", role: "developer", role_key: "dev", pane_id: "p1", from_pane_id: "p0", session_state: "working", task_id: "t1", task_status: "running" }},
  {{ name: "design_1", role: "designer", role_key: "design", pane_id: "p2", from_pane_id: "p0", session_state: "idle", task_id: "t0", task_status: "done" }},
  {{ name: "test_1", role: "tester", role_key: "test", pane_id: "p3", from_pane_id: "p1", session_state: "blocked", task_id: "t2", task_status: "blocked" }},
  {{ name: "doc_1", role: "doc", role_key: "doc", pane_id: "p4", from_pane_id: null, session_state: "idle", task_id: null }},
  {{ name: "old_dev", role: "developer", role_key: "dev", pane_id: "p5", from_pane_id: "p0", session_state: "exited", task_id: "t9", task_status: "done" }}
];
const graph = {{
  nodes: [
    {{ id: "t0", title: "Spec", status: "done", depends_on: [] }},
    {{ id: "t1", title: "Build", status: "running", depends_on: ["t0"] }},
    {{ id: "t2", title: "Verify", status: "blocked", depends_on: ["t1"] }}
  ]
}};

// 1. Default activeOnly excludes exited old_dev
const layout = topo.computeLayout(members, graph, {{ activeOnly: true, nowMs: now }});
assert.strictEqual(layout.totalCount, 6);
assert.strictEqual(layout.activeCount, 5);
assert.strictEqual(layout.visibleCount, 5);
assert.strictEqual(layout.showingFallbackAll, false);

const byName = new Map(layout.nodes.map(n => [n.name, n]));
assert.strictEqual(byName.get("ceo").layer, 0);
assert.strictEqual(byName.get("design_1").layer, 1);
assert.ok(byName.get("dev_1").layer >= 1);
assert.ok(byName.get("test_1").layer > byName.get("dev_1").layer);
assert.strictEqual(byName.get("doc_1").isolated, true);
assert.ok(byName.get("doc_1").layer >= byName.get("test_1").layer);

// Check spawn and dependency edges
const spawnEdges = layout.edges.filter(e => e.kind === "spawn");
const depEdges = layout.edges.filter(e => e.kind === "dependency");
assert.ok(spawnEdges.some(e => e.source === "ceo" && e.target === "dev_1"));
assert.ok(spawnEdges.some(e => e.source === "dev_1" && e.target === "test_1"));
assert.ok(depEdges.some(e => e.source === "design_1" && e.target === "dev_1" && e.satisfied === true));
assert.ok(depEdges.some(e => e.source === "dev_1" && e.target === "test_1" && e.satisfied === false));

// Check finite coordinates and zero bounding-box overlaps
for (let i = 0; i < layout.nodes.length; i++) {{
  const a = layout.nodes[i];
  for (const field of ["x", "y", "w", "h"]) {{
    assert.ok(Number.isFinite(a[field]), "non-finite " + field);
  }}
  for (let j = i + 1; j < layout.nodes.length; j++) {{
    const b = layout.nodes[j];
    const overlap = a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
    assert.strictEqual(overlap, false, "overlap between " + a.name + " and " + b.name);
  }}
}}

// 2. Cycle protection (A -> B -> A) must terminate cleanly with finite coordinates
const cyclicMembers = [
  {{ name: "a", role: "dev", pane_id: "pa", from_pane_id: "pb", session_state: "working", task_id: "ta", task_status: "running" }},
  {{ name: "b", role: "test", pane_id: "pb", from_pane_id: "pa", session_state: "working", task_id: "tb", task_status: "running" }}
];
const cyclicGraph = {{
  nodes: [
    {{ id: "ta", title: "A", status: "running", depends_on: ["tb"] }},
    {{ id: "tb", title: "B", status: "running", depends_on: ["ta"] }}
  ]
}};
const cycLayout = topo.computeLayout(cyclicMembers, cyclicGraph, {{ activeOnly: true, nowMs: now }});
assert.strictEqual(cycLayout.nodes.length, 2);
for (const n of cycLayout.nodes) {{
  assert.ok(Number.isFinite(n.x) && Number.isFinite(n.y));
}}

// 3. activeOnly fallback when all members are inactive
const inactiveMembers = [
  {{ name: "hist_1", role: "ceo", session_state: "exited", task_status: "done" }},
  {{ name: "hist_2", role: "dev", session_state: "exited", task_status: "done" }}
];
const fbLayout = topo.computeLayout(inactiveMembers, {{ nodes: [] }}, {{ activeOnly: true, nowMs: now }});
assert.strictEqual(fbLayout.activeCount, 0);
assert.strictEqual(fbLayout.visibleCount, 2);
assert.strictEqual(fbLayout.showingFallbackAll, true);

console.log("topology-node-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "topology-node-ok")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_terminal_member_phases_52_fixture_and_empty_active_state(self) -> None:
        topo_path = (NEXT_DIR / "topology.js").resolve()
        script = f"""
const assert = require("assert");
const topo = require({json.dumps(str(topo_path))});
const now = Date.parse("2026-06-01T12:00:00.000Z");
const freshObs = "2026-06-01T11:59:50.000Z";

// UI-01 & UI-02: terminal phase overrides fresh working observation, active session, and task status
for (const phase of ["completed", "released"]) {{
  for (const taskStatus of ["running", "verifying", "ready", "blocked", "failed", "needs_human"]) {{
    const m = {{
      name: phase + "_" + taskStatus,
      role: "dev",
      phase,
      session_state: "active",
      observation_state: "working",
      observation_time: freshObs,
      task_status: taskStatus
    }};
    assert.strictEqual(topo.isMemberActive(m, now), false, "expected inactive: " + m.name);
    const resolved = topo.resolveMemberStatus(m, now);
    assert.strictEqual(resolved.state, phase);
    assert.strictEqual(resolved.tone, phase === "completed" ? "ok" : "idle");
    assert.strictEqual(resolved.pulse, false);
    assert.strictEqual(resolved.alertKind, null);
  }}
}}

// Alert statuses: needs_human / blocked / verifying / failed / error all pulse with matching alertKind
const alertCases = [
  {{ member: {{ name: "m_nh", role: "dev", phase: "active", session_state: "idle", task_status: "needs_human" }}, state: "needs_human", tone: "warn", pulse: true, alertKind: "needs_human" }},
  {{ member: {{ name: "m_blk", role: "dev", phase: "active", session_state: "blocked", task_status: "blocked" }}, state: "blocked", tone: "warn", pulse: true, alertKind: "blocked" }},
  {{ member: {{ name: "m_ver", role: "dev", phase: "active", session_state: "idle", task_status: "verifying" }}, state: "verifying", tone: "warn", pulse: true, alertKind: "verifying" }},
  {{ member: {{ name: "m_fail", role: "dev", phase: "active", session_state: "exited", task_status: "failed" }}, state: "failed", tone: "bad", pulse: true, alertKind: "failed" }},
  {{ member: {{ name: "m_err", role: "dev", phase: "active", session_state: "error", task_status: "running" }}, state: "failed", tone: "bad", pulse: true, alertKind: "failed" }},
  {{ member: {{ name: "m_work", role: "ceo", phase: "active", session_state: "working", task_status: "running" }}, state: "working", tone: "working", pulse: true, alertKind: null }},
  {{ member: {{ name: "m_idle", role: "doc", phase: "active", session_state: "idle", task_status: null }}, state: "idle", tone: "idle", pulse: false, alertKind: null }}
];
for (const c of alertCases) {{
  const res = topo.resolveMemberStatus(c.member, now);
  assert.strictEqual(res.state, c.state, "state mismatch for " + c.member.name);
  assert.strictEqual(res.tone, c.tone, "tone mismatch for " + c.member.name);
  assert.strictEqual(res.pulse, c.pulse, "pulse mismatch for " + c.member.name);
  assert.strictEqual(res.alertKind, c.alertKind, "alertKind mismatch for " + c.member.name);
}}
const alertLayout = topo.computeLayout(alertCases.map(c => c.member), {{ nodes: [] }}, {{ activeOnly: true, nowMs: now }});
const alertByName = new Map(alertLayout.nodes.map(n => [n.name, n]));
assert.strictEqual(alertByName.get("m_nh").alertKind, "needs_human");
assert.strictEqual(alertByName.get("m_blk").alertKind, "blocked");
assert.strictEqual(alertByName.get("m_ver").alertKind, "verifying");
assert.strictEqual(alertByName.get("m_fail").alertKind, "failed");
assert.strictEqual(alertByName.get("m_work").alertKind, null);
assert.strictEqual(alertByName.get("m_work").pulse, true);

// UI-03: 52-member现场模拟夹具 (1 active CEO + 51 historical completed/released)
const members52 = [
  {{
    name: "ceo", role: "ceo", pane_id: "wA:p2", phase: "prompt_submitted",
    session_state: "active", observation_state: "working", observation_time: freshObs,
    task_id: "t_ceo", task_title: "Lead project", task_status: "running"
  }}
];
for (let i = 1; i <= 21; i++) {{
  members52.push({{
    name: "dev_w_" + i, role: "developer", pane_id: "pw_" + i, from_pane_id: "wA:p2",
    phase: "completed", read_only: false, session_state: "active",
    observation_state: "working", observation_time: freshObs,
    task_id: "tw_" + i, task_title: "Writable " + i, task_status: "verifying"
  }});
}}
for (let i = 1; i <= 21; i++) {{
  members52.push({{
    name: "rev_ro_" + i, role: "cto", pane_id: "pro_" + i, from_pane_id: "wA:p2",
    phase: "completed", read_only: true, session_state: "active",
    observation_state: "working", observation_time: freshObs,
    task_id: "tro_" + i, task_title: "Readonly " + i, task_status: "verifying"
  }});
}}
members52.push({{
  name: "rel_ready_1", role: "tester", pane_id: "pr_0", from_pane_id: "wA:p2",
  phase: "released", session_state: "exited", task_id: "tr_0", task_status: "ready"
}});
for (let i = 1; i <= 8; i++) {{
  members52.push({{
    name: "rel_run_" + i, role: "developer", pane_id: "pr_" + i, from_pane_id: "wA:p2",
    phase: "released", session_state: "active",
    observation_state: "working", observation_time: freshObs,
    task_id: "tr_" + i, task_status: "running"
  }});
}}
assert.strictEqual(members52.length, 52);

const activeLayout = topo.computeLayout(members52, {{ nodes: [] }}, {{ activeOnly: true, nowMs: now }});
assert.strictEqual(activeLayout.totalCount, 52);
assert.strictEqual(activeLayout.activeCount, 1);
assert.strictEqual(activeLayout.visibleCount, 1);
assert.strictEqual(activeLayout.showingFallbackAll, false);
assert.strictEqual(activeLayout.nodes[0].name, "ceo");

const allLayout = topo.computeLayout(members52, {{ nodes: [] }}, {{ activeOnly: false, nowMs: now }});
assert.strictEqual(allLayout.totalCount, 52);
assert.strictEqual(allLayout.activeCount, 1);
assert.strictEqual(allLayout.visibleCount, 52);
for (const node of allLayout.nodes) {{
  if (node.name !== "ceo") {{
    assert.strictEqual(node.pulse, false, "terminal node must not pulse: " + node.name);
  }}
}}

// UI-04: all members explicitly terminal -> activeOnly returns empty (no fallbackAll)
const allTerminal = [
  {{ name: "c1", role: "dev", phase: "completed", session_state: "active", observation_state: "working", observation_time: freshObs, task_status: "verifying" }},
  {{ name: "r1", role: "tester", phase: "released", session_state: "active", observation_state: "working", observation_time: freshObs, task_status: "running" }}
];
const emptyLayout = topo.computeLayout(allTerminal, {{ nodes: [] }}, {{ activeOnly: true, nowMs: now }});
assert.strictEqual(emptyLayout.totalCount, 2);
assert.strictEqual(emptyLayout.activeCount, 0);
assert.strictEqual(emptyLayout.visibleCount, 0);
assert.strictEqual(emptyLayout.showingFallbackAll, false);

// UI-04 render check: empty state includes "Include history" button that switches to history
function makeEl(tag) {{
  const el = {{
    tagName: tag, className: "", textContent: "", hidden: false, children: [],
    attrs: {{}}, listeners: {{}}, classList: {{ add(){{}}, remove(){{}}, toggle(){{}} }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    append(...items) {{ this.children.push(...items); }},
    appendChild(item) {{ this.children.push(item); return item; }},
    replaceChildren(...items) {{ this.children = [...items]; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }},
    click() {{ for (const fn of (this.listeners.click || [])) fn({{ stopPropagation(){{}} }}); }}
  }};
  return el;
}}
global.document = {{ createElement: makeEl, createElementNS: (_, t) => makeEl(t) }};
const state = {{ activeOnly: true, viewMode: "list" }};
const card = topo.render({{ members: allTerminal, graph: {{ nodes: [] }}, state }});
function findByClass(node, cls) {{
  let out = [];
  const rawCls = (node && (node.className || node.attrs?.class)) || "";
  if (typeof rawCls === "string" && rawCls.split(" ").includes(cls)) out.push(node);
  for (const c of (node?.children || [])) out.push(...findByClass(c, cls));
  return out;
}}
const emptyBtns = findByClass(card, "topo-empty-action");
assert.strictEqual(emptyBtns.length, 1, "expected Include history button in empty state");
emptyBtns[0].click();
assert.strictEqual(state.activeOnly, false, "clicking Include history must toggle activeOnly to false");

// Render check for alert cards in both graph and list views
const graphState = {{ activeOnly: true, viewMode: "graph" }};
const alertMembers = alertCases.map(c => c.member);
const graphCard = topo.render({{ members: alertMembers, graph: {{ nodes: [] }}, state: graphState }});
const alertNodes = findByClass(graphCard, "topo-has-alert");
assert.strictEqual(alertNodes.length, 5, "expected 5 alert nodes in SVG graph");
for (const n of alertNodes) {{
  assert.ok(n.attrs["data-alert-kind"], "expected data-alert-kind attribute");
  assert.strictEqual(findByClass(n, "topo-pulse-ring").length, 1, "expected pulse ring on alert node");
  assert.strictEqual(findByClass(n, "topo-alert-pill").length, 1, "expected alert pill on alert node");
  assert.strictEqual(findByClass(n, "topo-alert-text").length, 1, "expected alert text on alert node");
}}
const attentionLegend = findByClass(graphCard, "swatch-attention");
assert.strictEqual(attentionLegend.length, 1, "expected attention legend swatch");

const listState = {{ activeOnly: true, viewMode: "list" }};
const listCard = topo.render({{ members: alertMembers, graph: {{ nodes: [] }}, state: listState }});
assert.strictEqual(findByClass(listCard, "topo-list-alert").length, 5, "expected 5 alert banners in list view");
assert.strictEqual(findByClass(listCard, "attention-pulse").length, 5, "expected 5 pulsing tags in list view");

console.log("terminal-topo-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "terminal-topo-ok")


if __name__ == "__main__":
    unittest.main()
