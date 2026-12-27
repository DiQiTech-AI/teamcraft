"""Tests for live session model probing, reported-model effort suffix, and topology pill display."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from teamcraft import console_worker, domain, events, query, session_probe, storage, usage

REPO_ROOT = Path(__file__).resolve().parents[1]
TOPOLOGY_JS = REPO_ROOT / "teamcraft" / "api" / "web" / "topology.js"


def _seed_project_with_member(
    root: Path,
    *,
    name: str = "ceo",
    role: str = "ceo",
    kind: str = "agy",
    phase: str = "prompt_submitted",
    pane_id: str = "w6:p3",
    terminal_id: str = "term_ceo_1",
    agent_args: list[str] | None = None,
    agent_session: dict[str, str] | None = None,
    with_attempt: bool = False,
) -> tuple[Path, str, str | None, str | None]:
    db_path = root / ".teamcraft" / "teamcraft.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    storage.migrate_to_head(db_path)
    conn = storage.connect(db_path)
    try:
        proj = domain.create_project(conn, "ProbeProj", str(root))
        task_id: str | None = None
        attempt_id: str | None = None
        if with_attempt:
            created = domain.create_task(
                conn, proj.id, f"Task for {name}", kind="ship"
            )
            domain.recompute_ready(conn, proj.id)
            task = domain.get_task(conn, created.id)
            task_id = task.id
            attempt = domain.create_attempt(
                conn, task.id, expected_version=task.version
            )
            attempt_id = attempt.id
        with storage.transaction(conn) as tx:
            tx.execute(
                "INSERT INTO runtime_meta"
                " (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-probe', ?, '{}', 1000)",
                (str(root),),
            )
            tx.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES (?, ?, 'resp', ?, 'task', '[]', 0, ?, NULL, ?, ?, ?, ?,"
                " NULL, 'down', 30000, ?, 1, 'working', NULL, ?, ?, NULL, 1, 1)",
                (
                    name,
                    role,
                    kind,
                    str(root),
                    pane_id,
                    terminal_id,
                    json.dumps(agent_session) if agent_session is not None else None,
                    json.dumps(agent_args or []),
                    phase,
                    task_id,
                    attempt_id,
                ),
            )
        return db_path, proj.id, task_id, attempt_id
    finally:
        conn.close()


class LiveSessionProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        session_probe.clear_probe_cache()

    def tearDown(self) -> None:
        session_probe.clear_probe_cache()

    def test_probe_agy_returns_latest_model_and_rejects_symlink(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-probe-agy-") as tmp:
            brain = Path(tmp).resolve() / "brain"
            conv = "a96ca764-cde6-4fd8-a82f-5186021cc2c2"
            log_dir = brain / conv / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            transcript = log_dir / "transcript.jsonl"
            transcript.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER"}),
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "model": "gemini-4-neon-medium",
                        "status": "DONE",
                    }),
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "model": "gemini-4-neon-high",
                        "status": "DONE",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            probed = session_probe.probe_live_session_model(
                "agy", conv, agy_brain_root=brain
            )
            self.assertEqual(
                probed,
                session_probe.LiveSessionModel(
                    model="gemini-4-neon-high", provider="google", effort=None
                ),
            )

            # Updating transcript invalidates stat cache and reflects latest model.
            with transcript.open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "model": "gemini-4-neon-xhigh",
                        "status": "DONE",
                    }) + "\n"
                )
            probed2 = session_probe.probe_live_session_model(
                "agy", conv, agy_brain_root=brain
            )
            self.assertEqual(probed2.model, "gemini-4-neon-xhigh")

            # Symlinked transcript must fail closed.
            outside = Path(tmp).resolve() / "outside.jsonl"
            outside.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
            transcript.unlink()
            transcript.symlink_to(outside)
            session_probe.clear_probe_cache()
            self.assertIsNone(
                session_probe.probe_live_session_model("agy", conv, agy_brain_root=brain)
            )

    def test_probe_codex_reads_provider_model_and_effort(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-probe-codex-") as tmp:
            root = Path(tmp).resolve() / "sessions"
            native = "11111111-2222-3333-4444-555555555555"
            day_dir = root / "2026" / "12" / "27"
            day_dir.mkdir(parents=True)
            rollout = day_dir / f"rollout-2026-12-27T10-00-00-{native}.jsonl"
            rollout.write_text(
                "\n".join([
                    json.dumps({
                        "type": "session_meta",
                        "payload": {"id": native, "model_provider": "openai"},
                    }),
                    json.dumps({
                        "type": "turn_context",
                        "payload": {"model": "gpt-6.3-astra", "effort": "medium"},
                    }),
                    json.dumps({
                        "type": "turn_context",
                        "payload": {"model": "gpt-6.3-astra", "effort": "high"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            probed = session_probe.probe_live_session_model(
                "codex", native, codex_sessions_root=root
            )
            self.assertEqual(
                probed,
                session_probe.LiveSessionModel(
                    model="gpt-6.3-astra", provider="openai", effort="high"
                ),
            )

    def test_probe_claude_reads_latest_assistant_model(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-probe-claude-") as tmp:
            root = Path(tmp).resolve() / "claude-projects"
            native = "22222222-3333-4444-5555-666666666666"
            proj_dir = root / "proj-a"
            proj_dir.mkdir(parents=True)
            rollout = proj_dir / f"{native}.jsonl"
            rollout.write_text(
                "\n".join([
                    json.dumps({
                        "type": "assistant",
                        "sessionId": native,
                        "message": {"model": "claude-sonnet-4-5"},
                    }),
                    json.dumps({
                        "type": "assistant",
                        "sessionId": native,
                        "message": {"model": "claude-opus-4-6"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            probed = session_probe.probe_live_session_model(
                "claude", native, claude_sessions_root=root
            )
            self.assertEqual(
                probed,
                session_probe.LiveSessionModel(
                    model="claude-opus-4-6", provider="anthropic", effort=None
                ),
            )

    def test_probe_opencode_reads_latest_v2_and_v1_assistant_model(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-probe-oc-") as tmp:
            tmp_root = Path(tmp).resolve()
            native = "ses_01JABCDEF12345678901234567"
            db_v2 = tmp_root / "opencode_v2.db"
            conn = sqlite3.connect(db_v2)
            conn.execute(
                "CREATE TABLE session_message ("
                " id TEXT, session_id TEXT, type TEXT, time_created INTEGER, data TEXT)"
            )
            conn.execute(
                "INSERT INTO session_message VALUES (?, ?, 'assistant', 100, ?)",
                ("m1", native, json.dumps({"model": {"id": "Qwen4-35B-A3B-oQ8e-mtp", "providerID": "omlx"}})),
            )
            conn.commit()
            conn.close()
            probed_v2 = session_probe.probe_live_session_model(
                "opencode", native, opencode_db_path=db_v2
            )
            self.assertEqual(
                probed_v2,
                session_probe.LiveSessionModel(
                    model="Qwen4-35B-A3B-oQ8e-mtp", provider="omlx", effort=None
                ),
            )

            session_probe.clear_probe_cache()
            db_v1 = tmp_root / "opencode_v1.db"
            conn = sqlite3.connect(db_v1)
            conn.execute(
                "CREATE TABLE message ("
                " id TEXT, session_id TEXT, time_created INTEGER, data TEXT)"
            )
            conn.execute(
                "INSERT INTO message VALUES (?, ?, 200, ?)",
                ("m2", native, json.dumps({"role": "assistant", "modelID": "deepseek-chat", "providerID": "deepseek"})),
            )
            conn.commit()
            conn.close()
            probed_v1 = session_probe.probe_live_session_model(
                "opencode", native, opencode_db_path=db_v1
            )
            self.assertEqual(
                probed_v1,
                session_probe.LiveSessionModel(
                    model="deepseek-chat", provider="deepseek", effort=None
                ),
            )


class RosterModelAndEffortResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        session_probe.clear_probe_cache()

    def test_reported_model_suffix_populates_reasoning_effort(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-reported-effort-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id, task_id, attempt_id = _seed_project_with_member(
                root, name="ceo", role="ceo", kind="agy", agent_args=[], with_attempt=True
            )
            conn = storage.connect(db_path)
            try:
                with storage.transaction(conn):
                    usage.record_usage(
                        conn,
                        proj_id,
                        usage.UsageRecord(
                            role="ceo",
                            source=usage.HARNESS_SESSION_LEDGER_SOURCE,
                            precision="exact",
                            harness="agy",
                            provider="google",
                            model="gemini-4-neon-high",
                            locality="cloud",
                            input_tokens=100,
                            output_tokens=50,
                            total_tokens=150,
                            cache_tokens=0,
                            response_count=1,
                            wake_count=None,
                            elapsed_ms=None,
                            cost_microunits=None,
                            currency=None,
                            price_version=None,
                            task_id=task_id,
                            attempt_id=attempt_id,
                            recorded_at=datetime.now(timezone.utc).isoformat(),
                        ),
                    )
            finally:
                conn.close()

            roster = query.QueryService(db_path).project_roster(proj_id)
            ceo = roster["items"][0]
            self.assertIsNone(ceo["configured_model"])
            self.assertEqual(ceo["reported_model"], "gemini-4-neon-high")
            self.assertEqual(ceo["model"], "gemini-4-neon-high")
            self.assertEqual(ceo["reasoning_effort"], "high")
            self.assertEqual(ceo["effort_source"], "model_suffix")

    def test_live_observed_agy_session_flows_through_console_worker_into_roster(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-live-ceo-") as tmp:
            tmp_root = Path(tmp).resolve()
            root = tmp_root / "proj"
            brain = tmp_root / "brain"
            conv = "a96ca764-cde6-4fd8-a82f-5186021cc2c2"
            log_dir = brain / conv / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            (log_dir / "transcript.jsonl").write_text(
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "source": "MODEL",
                    "model": "gemini-4-neon-high",
                    "status": "DONE",
                }) + "\n",
                encoding="utf-8",
            )
            db_path, proj_id, _, _ = _seed_project_with_member(
                root,
                name="ceo",
                role="ceo",
                kind="agy",
                pane_id="w6:p3",
                terminal_id="term_ceo_1",
                agent_args=[],
                agent_session={
                    "agent": "agy",
                    "kind": "id",
                    "source": "herdr:antigravity_cli",
                    "value": conv,
                },
            )
            status_mock = mock.Mock(
                returncode=0,
                stdout=json.dumps({
                    "team_id": "team-probe",
                    "session_match": True,
                    "members": [{
                        "name": "ceo",
                        "pane_id": "w6:p3",
                        "terminal_id": "term_ceo_1",
                        "agent_state": "working",
                        "inspection_error": False,
                    }],
                }),
            )
            with (
                mock.patch("teamcraft.console_worker.subprocess.run", return_value=status_mock),
                mock.patch("teamcraft.agy_usage.default_agy_brain_root", return_value=brain),
            ):
                console_worker.observe(Path("teamctl.py"), root, 1)

            roster = query.QueryService(db_path).project_roster(proj_id)
            ceo = roster["items"][0]
            self.assertIsNone(ceo["configured_model"])
            self.assertIsNone(ceo["reported_model"])
            self.assertEqual(ceo["observed_model"], "gemini-4-neon-high")
            self.assertEqual(ceo["model"], "gemini-4-neon-high")
            self.assertEqual(ceo["provider"], "google")
            self.assertEqual(ceo["reasoning_effort"], "high")
            self.assertEqual(ceo["effort_source"], "model_suffix")

    def test_observed_effort_from_codex_live_session_and_fail_closed_mismatch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-live-codex-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id, _, _ = _seed_project_with_member(
                root,
                name="cto",
                role="cto",
                kind="codex",
                pane_id="w6:p4",
                terminal_id="term_cto_1",
                agent_args=[],
            )
            obs_path = root / ".teamcraft" / "console-observation.json"
            obs_path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "source": "teamctl.status",
                    "project_root": os.path.realpath(str(root)),
                    "team_id": "team-probe",
                    "session_match": True,
                    "error_kind": None,
                    "members": [{
                        "name": "cto",
                        "pane_id": "w6:p4",
                        "terminal_id": "term_cto_1",
                        "agent_state": "working",
                        "inspection_error": False,
                        "observed_model": "gpt-6.3-astra",
                        "observed_provider": "openai",
                        "observed_effort": "high",
                    }],
                }),
                encoding="utf-8",
            )
            cto = query.QueryService(db_path).project_roster(proj_id)["items"][0]
            self.assertEqual(cto["observed_model"], "gpt-6.3-astra")
            self.assertEqual(cto["model"], "gpt-6.3-astra")
            self.assertEqual(cto["provider"], "openai")
            self.assertEqual(cto["reasoning_effort"], "high")
            self.assertEqual(cto["effort_source"], "observed_session")

            # Mismatched terminal_id must fail closed.
            bad_obs = json.loads(obs_path.read_text(encoding="utf-8"))
            bad_obs["members"][0]["terminal_id"] = "term_wrong"
            obs_path.write_text(json.dumps(bad_obs), encoding="utf-8")
            cto_bad = query.QueryService(db_path).project_roster(proj_id)["items"][0]
            self.assertIsNone(cto_bad["observed_model"])
            self.assertIsNone(cto_bad["model"])
            self.assertIsNone(cto_bad["reasoning_effort"])
            self.assertEqual(cto_bad["effort_source"], "unconfigured")

    def test_degraded_member_suppresses_observed_model_and_effort(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-live-degraded-") as tmp:
            root = Path(tmp).resolve()
            db_path, proj_id, task_id, attempt_id = _seed_project_with_member(
                root,
                name="ceo",
                role="ceo",
                kind="agy",
                pane_id="w6:p3",
                terminal_id="term_ceo_1",
                agent_args=[],
                with_attempt=True,
            )
            conn = storage.connect(db_path)
            try:
                with storage.transaction(conn):
                    events.append_event(
                        conn,
                        usage.USAGE_EVENT,
                        project_id=proj_id,
                        task_id=task_id,
                        attempt_id=attempt_id,
                        payload_json='{"corrupt": true}',
                    )
            finally:
                conn.close()
            obs_path = root / ".teamcraft" / "console-observation.json"
            obs_path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "source": "teamctl.status",
                    "project_root": os.path.realpath(str(root)),
                    "team_id": "team-probe",
                    "session_match": True,
                    "error_kind": None,
                    "members": [{
                        "name": "ceo",
                        "pane_id": "w6:p3",
                        "terminal_id": "term_ceo_1",
                        "agent_state": "working",
                        "inspection_error": False,
                        "observed_model": "gemini-4-neon-high",
                        "observed_provider": "google",
                    }],
                }),
                encoding="utf-8",
            )
            ceo = query.QueryService(db_path).project_roster(proj_id)["items"][0]
            self.assertIsNone(ceo["observed_model"])
            self.assertIsNone(ceo["model"])
            self.assertIsNone(ceo["reasoning_effort"])
            self.assertEqual(ceo["effort_source"], "unconfigured")


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class TopologyConfigPillTests(unittest.TestCase):
    def test_build_config_pill_distinguishes_model_and_effort_unset(self) -> None:
        script = f"""
const assert = require("assert");
const topo = require({json.dumps(str(TOPOLOGY_JS))});
assert.strictEqual(typeof topo.buildConfigPillText, "function");

const zh = {{
  "topo.unconfigured": "未配置",
  "topo.modelUnset": "未指定模型",
  "topo.effortUnset": "推理未配置"
}};
const trZh = (k) => zh[k] || k;
const trEn = (k) => ({{
  "topo.unconfigured": "Unconfigured",
  "topo.modelUnset": "Model unset",
  "topo.effortUnset": "Effort unset"
}}[k] || k);

// 1. All present
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "agy", configured_model: "gemini-4-neon-high", reasoning_effort: "high" }}, trZh),
  "agy · gemini-4-neon-high · high"
);
// 2. Model from observed/reported fallback when configured_model is null
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "agy", configured_model: null, model: "gemini-4-neon-high", reasoning_effort: "high" }}, trZh),
  "agy · gemini-4-neon-high · high"
);
// 3. Model present, effort unset
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "opencode", configured_model: "omlx/Qwen4", reasoning_effort: null }}, trZh),
  "opencode · omlx/Qwen4 · 推理未配置"
);
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "opencode", configured_model: "omlx/Qwen4", reasoning_effort: null }}, trEn),
  "opencode · omlx/Qwen4 · Effort unset"
);
// 4. Model unset, effort present
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "agy", configured_model: null, model: null, reasoning_effort: "high" }}, trZh),
  "agy · 未指定模型 · high"
);
// 5. Both model and effort unset
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "agy", configured_model: null, model: null, reasoning_effort: null }}, trZh),
  "agy · 未指定模型 · 推理未配置"
);
assert.strictEqual(
  topo.buildConfigPillText({{ kind: "agy", configured_model: null, model: null, reasoning_effort: null }}, trEn),
  "agy · Model unset · Effort unset"
);
// 6. Everything unset
assert.strictEqual(
  topo.buildConfigPillText({{ kind: null, configured_model: null, model: null, reasoning_effort: null }}, trZh),
  "未配置"
);
console.log("pill-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "pill-ok")

    def test_worker_prompt_summary_strips_member_name_and_wraps_multiline(self) -> None:
        script = f"""
const assert = require("assert");
const topo = require({json.dumps(str(TOPOLOGY_JS))});
assert.strictEqual(typeof topo.extractPromptSummary, "function");
assert.strictEqual(typeof topo.buildMemberTaskOverview, "function");
assert.strictEqual(typeof topo.wrapTextLines, "function");

const trZh = (k, vars) => {{
  const map = {{
    "topo.unlinkedTask": "未关联任务",
    "topo.ceo.stage": "阶段：{{title}}",
    "topo.ceo.stageProgress": "阶段：{{title}} ({{done}}/{{total}})",
    "topo.ceo.phaseAttention": "处理异常 {{count}} 项：{{detail}}",
    "topo.ceo.phaseAttentionOnly": "处理阻塞/待确认（{{count}} 项）",
    "topo.ceo.phaseVerifying": "验收复核中（{{verifying}} 待验 / {{idle}} 待收口）",
    "topo.ceo.phaseVerifyingOnly": "验收复核中（{{count}} 项待验）",
    "topo.ceo.phaseCloseout": "待复核收口（{{count}} 名空闲成员）",
    "topo.ceo.phaseOrchestrating": "统筹推进（{{working}} 成员工作中）：{{detail}}",
    "topo.ceo.phaseOrchestratingOnly": "统筹推进（{{working}} 成员工作中）",
    "topo.ceo.phaseDispatching": "待派发 {{count}} 项就绪任务",
    "topo.ceo.phasePlanning": "正在拆解需求与规划阶段任务",
    "topo.ceo.phaseDone": "当前阶段已全部完成，待命接收新目标",
    "topo.ceo.phaseStandby": "待命 · 等待分配下一阶段目标"
  }};
  let out = map[k] || k;
  if (vars) {{
    for (const [vk, vv] of Object.entries(vars)) out = out.replace(new RegExp("\\\\{{" + vk + "\\\\}}", "g"), String(vv));
  }}
  return out;
}};

// 1. Worker card strips repeated member name prefix & markdown noise
const worker = {{
  name: "dev_ui2_neon",
  role: "developer",
  role_key: "dev",
  task_title: "dev_ui2_neon: 执行待办任务 **`[UI-2]`**：基于既有后端 API 实现任务依赖页新建任务",
  task: "执行待办任务 **`[UI-2]`**：基于既有后端 API，在 Next 控制台「任务依赖」页面实现新建任务与管理前置依赖（`depends_on`）功能，实时联动刷新 DAG 图与任务表。\\n\\n### 严格文件归属\\n- app.js"
}};
const workerOv = topo.buildMemberTaskOverview(worker, {{}}, trZh);
assert.ok(!workerOv.fullText.includes("dev_ui2_neon"), "must not repeat member name: " + workerOv.fullText);
assert.ok(!workerOv.fullText.includes("**"), "must strip markdown bold: " + workerOv.fullText);
assert.ok(workerOv.fullText.includes("[UI-2]"), "must keep task ID: " + workerOv.fullText);
assert.ok(workerOv.fullText.includes("任务依赖"), "must preserve core description: " + workerOv.fullText);

// Multi-line wrapping: 3 lines without alert, 2 lines with alert
const lines3 = topo.wrapTextLines(workerOv.lines, 42, 3);
assert.ok(lines3.length >= 2 && lines3.length <= 3, "expected 2-3 wrapped lines, got " + lines3.length);
const lines2 = topo.wrapTextLines(workerOv.lines, 42, 2);
assert.strictEqual(lines2.length, 2);
assert.ok(lines2[1].endsWith("…"));

// 2. CEO live stage summary: active milestone + working workers
const now = Date.now();
const freshIso = new Date(now - 5000).toISOString();
const ceoMember = {{
  name: "ceo",
  role: "ceo",
  role_key: "ceo",
  task: "担任项目 CEO。初始化后等待我分配任务。",
  session_state: "working",
  observation_state: "working",
  observation_time: freshIso
}};
const ctxActive = {{
  nowMs: now,
  milestones: [
    {{ stage: {{ id: "m1", title: "M1 基础架构", status: "completed" }}, counts: {{ done: 3, effective_total: 3 }} }},
    {{ stage: {{ id: "m2", title: "M2 指标计算引擎", status: "active" }}, counts: {{ done: 2, effective_total: 5 }} }}
  ],
  members: [
    ceoMember,
    {{ name: "dev_calc", role: "developer", role_key: "dev", session_state: "working", task: "实现延迟分位数指标计算模块" }}
  ],
  nodes: [{{ id: "t1", title: "延迟计算", status: "running" }}]
}};
const ceoActive = topo.buildMemberTaskOverview(ceoMember, ctxActive, trZh);
assert.strictEqual(ceoActive.lines.length, 2);
assert.strictEqual(ceoActive.lines[0], "阶段：M2 指标计算引擎 (2/5)");
assert.ok(ceoActive.lines[1].includes("统筹推进（1 成员工作中）"), ceoActive.lines[1]);
assert.ok(ceoActive.lines[1].includes("实现延迟分位数"), ceoActive.lines[1]);
assert.ok(!ceoActive.fullText.includes("初始化后等待"), "must not show static bootstrap prompt");

// 3. CEO live stage summary: verifying + idle workers awaiting closeout
const ctxVerify = {{
  nowMs: now,
  milestones: [{{ stage: {{ id: "m2", title: "M2 指标计算引擎", status: "active" }}, counts: {{ done: 4, effective_total: 5 }} }}],
  members: [
    ceoMember,
    {{ name: "qa_1", role: "tester", role_key: "test", session_state: "idle", task: "回归验收" }}
  ],
  nodes: [{{ id: "t2", title: "验收报告", status: "verifying" }}]
}};
const ceoVerify = topo.buildMemberTaskOverview(ceoMember, ctxVerify, trZh);
assert.ok(ceoVerify.lines[1].includes("验收复核中（1 待验 / 1 待收口）"), ceoVerify.lines[1]);

// 4. CEO live stage summary: fresh project with no milestones/workers while CEO is working
const ceoPlanning = topo.buildMemberTaskOverview(ceoMember, {{ nowMs: now, milestones: [], members: [ceoMember], nodes: [] }}, trZh);
assert.strictEqual(ceoPlanning.lines[0], "正在拆解需求与规划阶段任务");

// 5. CEO live stage summary: all milestones completed
const ctxDone = {{
  nowMs: now,
  milestones: [{{ stage: {{ id: "m80", title: "Milestone 80", status: "completed" }}, counts: {{ done: 8, effective_total: 8 }} }}],
  members: [ceoMember],
  nodes: [{{ id: "t8", title: "收官", status: "done" }}]
}};
const ceoDone = topo.buildMemberTaskOverview(ceoMember, ctxDone, trZh);
assert.strictEqual(ceoDone.lines[0], "阶段：Milestone 80 (8/8)");
assert.strictEqual(ceoDone.lines[1], "当前阶段已全部完成，待命接收新目标");

console.log("overview-ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "overview-ok")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
