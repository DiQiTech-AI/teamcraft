"""Regression tests for approval-bound scheduled launch reasoning_effort (M80 / 4c66dff5).

Covers CTO design Section 10 Matrices A–E:
- A: Approval v3 / v2 binding, digest, idempotency, conflict, tamper, critical review
- B: Four-harness argument synthesis & fail-closed validation
- C: Reservation v2 / v1 tamper resistance & version pairing
- D: Scheduled launch, launch_reserved, and 4-harness stage argv anti-bypass
- E: End-to-end FakeHerdr verification, historical compatibility, and query round-trip
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from teamcraft import (
    dispatch_routing,
    domain,
    escalation,
    events,
    harness_usage,
    leader,
    providers,
    query,
    role_presets,
    router,
    runtime_adapter,
    scheduler,
    storage,
    usage,
)
from teamcraft.clock import SystemClock
from teamcraft.errors import ConflictError, ValidationError


REPO_ROOT = Path(__file__).resolve().parents[1]
TEAMCTL_PATH = REPO_ROOT / ".agents" / "skills" / "teamcraft" / "scripts" / "teamctl.py"


def _load_teamctl():
    """Dynamically load teamctl.py with sys.modules registration (Py 3.10–3.15 safe)."""
    name = "teamctl_sched_effort_mod"
    spec = importlib.util.spec_from_file_location(name, TEAMCTL_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


TEAMCTL = _load_teamctl()


class _FixedClock:
    def __init__(self, dt: datetime | None = None) -> None:
        self.value = dt or datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.value


class _FakeHerdr:
    """Minimal Herdr double recording exact split extra args, start argv, and prompts."""

    def __init__(self) -> None:
        self.effects: list[str] = []
        self.split_extras: list[list[str]] = []
        self.start_calls: list[dict] = []
        self.prompts: list[str] = []
        self.panes = {
            "p0": {"pane_id": "p0", "terminal_id": "t0", "width": 200, "height": 80},
        }
        self.agents: dict[str, dict] = {}
        self.next_pane = 1

    def layout(self, pane_id: str) -> dict:
        return {
            "result": {
                "layout": {
                    "panes": [
                        {
                            "pane_id": pane_id,
                            "rect": {"x": 0, "y": 0, "width": 200, "height": 80},
                        }
                    ]
                }
            }
        }

    def process_info(self, _pane_id: str) -> dict:
        return {
            "result": {
                "process_info": {
                    "shell_pid": 1,
                    "foreground_processes": [{"pid": 1}],
                    "foreground_process_group_id": 1,
                }
            }
        }

    def current_pane(self, pane_id: str | None = None) -> dict:
        pid = pane_id or "p0"
        return dict(self.panes[pid])

    def get_pane(self, pane_id: str) -> dict:
        return dict(self.panes[pane_id])

    def list_agents(self) -> list[dict]:
        return list(self.agents.values())

    def get_agent(self, name: str) -> dict:
        return dict(self.agents[name])

    def split_pane(self, pane_id: str, direction: str, cwd: str, extra=None) -> dict:
        self.effects.append("split")
        self.split_extras.append(list(extra or []))
        new_id = f"p{self.next_pane}"
        self.next_pane += 1
        pane = {
            "pane_id": new_id,
            "terminal_id": f"t{self.next_pane}",
            "cwd": cwd,
            "width": 100,
            "height": 80,
        }
        self.panes[new_id] = pane
        return dict(pane)

    def start_agent(self, name: str, kind: str, pane_id: str, timeout_ms: int, agent_args=None) -> dict:
        self.effects.append("start")
        args_list = list(agent_args or [])
        self.start_calls.append({
            "name": name,
            "kind": kind,
            "pane_id": pane_id,
            "timeout_ms": timeout_ms,
            "agent_args": args_list,
        })
        n = len(self.start_calls)
        if kind == "claude":
            agent_session = {
                "agent": "claude",
                "kind": "id",
                "source": "herdr:claude",
                "value": f"11111111-2222-3333-4444-{n:012d}",
            }
        elif kind == "agy":
            agent_session = {
                "agent": "agy",
                "kind": "id",
                "source": "herdr:antigravity_cli",
                "value": f"agy-conv-{n}",
            }
        elif kind == "opencode":
            agent_session = {
                "agent": "opencode",
                "kind": "id",
                "source": "herdr:opencode",
                "value": f"ses_{n:026d}",
            }
        else:
            agent_session = {
                "agent": "codex",
                "kind": "id",
                "source": "herdr:codex",
                "value": f"22222222-2222-3333-4444-{n:012d}",
            }
        agent = {
            "name": name,
            "agent": kind,
            "pane_id": pane_id,
            "terminal_id": self.panes[pane_id]["terminal_id"],
            "agent_status": "idle",
            "agent_session": agent_session,
        }
        if kind == "agy":
            agent["interactive_ready"] = True
        self.agents[name] = agent
        return dict(agent)

    def request(self, argv, *, timeout=15):
        if len(argv) == 3 and argv[:2] == ["agent", "get"]:
            return {"result": {"agent": dict(self.agents[argv[2]])}}
        if len(argv) == 3 and argv[:2] == ["pane", "get"]:
            return {"result": {"pane": dict(self.panes[argv[2]])}}
        raise AssertionError(f"unexpected Herdr request: {argv}")

    @staticmethod
    def agent(payload):
        return payload["result"]["agent"]

    @staticmethod
    def pane(payload):
        return payload["result"]["pane"]

    def prompt_agent(self, name: str, prompt: str, *, wait: bool, timeout_ms: int) -> dict:
        self.effects.append("prompt")
        self.prompts.append(prompt)
        return {"status": "submitted"}

    def submit_prompt(self, name: str, prompt: str, **_kwargs) -> dict:
        self.effects.append("prompt")
        self.prompts.append(prompt)
        return {"status": "submitted"}

    def send_prompt(self, name: str, prompt: str, **_kwargs) -> dict:
        return self.submit_prompt(name, prompt)


def _record_cloud_probes(
    conn,
    project_id: str,
    selection: router.RouteSelection,
    clock: _FixedClock,
    *,
    harness_version: str = "1.6.0",
) -> None:
    """Record healthy harness + attested provider snapshots for any of the 4 cloud pairs."""
    observed = clock.now().isoformat()
    valid = (clock.now() + timedelta(minutes=5)).isoformat()
    harness_snap = providers.CapabilitySnapshot(
        "harness",
        selection.harness,
        harness_version,
        None,
        (),
        {"skill_rules": "supported", "project_rules": "supported"},
        {"event_stream": "supported", "prompt_ack": "supported"},
        "healthy",
        "ok",
        "local_process",
        observed,
        valid,
    )
    digest_hex = hashlib.sha256(
        f"{selection.harness}:{selection.provider}:{selection.model}".encode("utf-8")
    ).hexdigest()
    provider_snap = providers.CapabilitySnapshot(
        "provider",
        selection.provider,
        None,
        selection.provider,
        (selection.model,),
        {"model_catalog": "unknown", "session_ledger": "supported"},
        {"inference_request": "supported", "event_stream": "unknown", "prompt_ack": "unknown"},
        "healthy",
        "ledger_attested",
        f"harness_ledger/{selection.harness}/{digest_hex}",
        observed,
        valid,
    )
    providers.record_capability_probe(conn, project_id, harness_snap)
    providers.record_capability_probe(conn, project_id, provider_snap)


class _SealedBaseTest(unittest.TestCase):
    """Base fixture with sealed Herdr env, initialized project/CEO, budget, and task."""

    def setUp(self) -> None:
        self._env_patch = mock.patch.dict(os.environ, {}, clear=False)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        for key in (
            "HERDR_ENV", "HERDR_SOCKET_PATH",
            "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        ):
            os.environ.pop(key, None)

        self.tmp = tempfile.TemporaryDirectory(prefix="tc-sched-effort-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.clock = _FixedClock()
        self._clock_patch = mock.patch.object(SystemClock, "now", self.clock.now)
        self._clock_patch.start()
        self.addCleanup(self._clock_patch.stop)

        self.tc_dir = self.root / ".teamcraft"
        self.tc_dir.mkdir(parents=True, exist_ok=True)
        oc_agents = self.root / ".opencode" / "agents"
        oc_agents.mkdir(parents=True, exist_ok=True)
        (oc_agents / "herdr-developer.md").write_text("# developer\n", encoding="utf-8")
        self.db_path = self.tc_dir / "teamcraft.db"
        storage.migrate_to_head(self.db_path)
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)

        self.project = domain.create_project(
            self.conn, "sched-effort", str(self.root), clock=self.clock
        )
        self.lease = leader.acquire_or_renew(
            self.conn,
            leader.project_scope(self.project.id),
            "test-leader",
            ttl_seconds=3600,
            clock=self.clock,
        )
        self.limits = escalation.BudgetLimits(
            max_input_tokens=100_000,
            max_output_tokens=50_000,
            max_cost_microunits=10_000_000,
        )
        scheduler.configure_cloud_budget(
            self.conn,
            self.project.id,
            self.lease,
            limits=self.limits,
            actor="owner",
            reason="scheduled reasoning_effort tests",
            clock=self.clock,
        )
        self.ceo_session_id = "ceo-sess-m80"
        self.ceo_record = SimpleNamespace(
            state="initialized",
            teamcraft_session_id=self.ceo_session_id,
            protocol_version="1.1.0",
        )
        self._init_patch = mock.patch.object(
            scheduler.ceo_initialization,
            "require_initialized",
            return_value=self.ceo_record,
        )
        self._init_patch.start()
        self.addCleanup(self._init_patch.stop)

    def _exec_write(self, sql: str, params: tuple = ()) -> None:
        raw = sqlite3.connect(self.db_path)
        try:
            triggers = raw.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='events'"
            ).fetchall()
            for name, _ in triggers:
                raw.execute(f"DROP TRIGGER IF EXISTS {name}")
            raw.execute(sql, params)
            for _, create_sql in triggers:
                if create_sql:
                    raw.execute(create_sql)
            raw.commit()
        finally:
            raw.close()

    def make_ready_task(self, title: str = "cloud task", *, risk: str = "normal", ownership: str = '["src/a/**"]'):
        task = domain.create_task(
            self.conn,
            self.project.id,
            title,
            risk=risk,
            ownership_json=ownership,
            clock=self.clock,
        )
        task = domain.apply_task_event(
            self.conn,
            task.id,
            "dependencies_satisfied",
            expected_version=task.version,
            clock=self.clock,
        )
        usage.record_usage(
            self.conn,
            self.project.id,
            usage.UsageRecord(
                role="worker",
                source="billing",
                precision="exact",
                task_id=task.id,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                cost_microunits=0,
                currency="USD",
                price_version="test-v1",
                recorded_at=self.clock.now().isoformat(),
            ),
        )
        return task

    def write_routes_catalog(self, entries: tuple[dispatch_routing.CatalogEntry, ...]) -> Path:
        path = self.tc_dir / dispatch_routing.CATALOG_FILENAME
        path.write_text(
            json.dumps([e.payload() for e in entries], indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return path

    def default_projected(self) -> escalation.TokenUsage:
        return escalation.TokenUsage(
            input_tokens=1000,
            output_tokens=500,
            total_tokens=1500,
            cost_microunits=10_000,
        )

    def approve(
        self,
        task,
        selection: router.RouteSelection,
        catalog: tuple[dispatch_routing.CatalogEntry, ...],
        *,
        reasoning_effort: str | None = None,
        idempotency_key: str = "k-approve-1",
        reason: str = "bounded approval",
    ):
        return scheduler.approve_cloud_escalation(
            self.conn,
            self.project.id,
            task.id,
            selection=selection,
            limits=self.limits,
            actor=f"ceo:{self.ceo_session_id}",
            reason=reason,
            idempotency_key=idempotency_key,
            lease=self.lease,
            ceo_session_id=self.ceo_session_id,
            expected_version=task.version,
            projected=self.default_projected(),
            catalog=catalog,
            tags=(),
            required_capabilities=(),
            reasoning_effort=reasoning_effort,
            clock=self.clock,
        )


class MatrixAApprovalTests(_SealedBaseTest):
    """Matrix A (A01–A15): Approval v3/v2, digest, idempotency, conflict, tamper."""

    def test_a01_codex_medium_approval_v3_and_digest(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task()
        cmd, replayed = self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="a01")
        self.assertFalse(replayed)
        self.assertEqual(cmd.state, "confirmed")
        row = self.conn.execute(
            "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
            (scheduler.CLOUD_APPROVAL_EVENT, task.id),
        ).fetchone()
        payload = json.loads(row[0])
        self.assertEqual(payload["schema_version"], 3)
        self.assertEqual(payload["reasoning_effort"], "medium")
        binding = {k: v for k, v in payload.items() if k not in ("command_id", "binding_digest")}
        expected_digest = hashlib.sha256(
            json.dumps(
                {"contract": "cloud-escalation-approval-v3", **binding},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(payload["binding_digest"], expected_digest)

    def test_a02_agy_high_matching_suffix_v3(self) -> None:
        sel = router.RouteSelection("agy", "google", "gemini-4-neon-high")
        cat = (dispatch_routing.CatalogEntry("agy", "google", "gemini-4-neon-high", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task()
        cmd, replayed = self.approve(task, sel, cat, reasoning_effort="high", idempotency_key="a02")
        self.assertFalse(replayed)
        grant = scheduler._latest_cloud_grant(self.conn, self.project.id, task.id)
        self.assertEqual(grant.binding["schema_version"], 3)
        self.assertEqual(grant.binding["reasoning_effort"], "high")
        self.assertEqual(grant.command_id, cmd.id)

    def test_a03_no_effort_stays_v2_without_field(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task()
        self.approve(task, sel, cat, reasoning_effort=None, idempotency_key="a03")
        row = self.conn.execute(
            "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
            (scheduler.CLOUD_APPROVAL_EVENT, task.id),
        ).fetchone()
        payload = json.loads(row[0])
        self.assertEqual(payload["schema_version"], 2)
        self.assertNotIn("reasoning_effort", payload)
        binding = {k: v for k, v in payload.items() if k not in ("command_id", "binding_digest")}
        expected_v2 = hashlib.sha256(
            json.dumps(
                {"contract": "cloud-escalation-approval-v2", **binding},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(payload["binding_digest"], expected_v2)

    def test_a04_a05_a06_a07_idempotency_and_replay_conflicts(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task()

        # A04: same key + same effort -> idempotent replay
        cmd1, rep1 = self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="key-v3")
        cmd2, rep2 = self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="key-v3")
        self.assertFalse(rep1)
        self.assertTrue(rep2)
        self.assertEqual(cmd1.id, cmd2.id)

        # A05: same key + low -> high -> Conflict
        with self.assertRaises(ConflictError):
            self.approve(task, sel, cat, reasoning_effort="high", idempotency_key="key-v3")

        # A06: same key + v3 -> v2 (no effort) -> Conflict
        with self.assertRaises(ConflictError):
            self.approve(task, sel, cat, reasoning_effort=None, idempotency_key="key-v3")

        # A07: same key + v2 -> v3 -> Conflict
        self.approve(task, sel, cat, reasoning_effort=None, idempotency_key="key-v2")
        with self.assertRaises(ConflictError):
            self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="key-v2")

    def test_a08_a09_a10_a11_approval_tamper_rejected(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)

        # A08: v3 deleting reasoning_effort
        t8 = self.make_ready_task("t8", ownership='["src/t8/**"]')
        cmd8, _ = self.approve(t8, sel, cat, reasoning_effort="medium", idempotency_key="a08")
        ev8 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
                (scheduler.CLOUD_APPROVAL_EVENT, t8.id),
            ).fetchone()[0]
        )
        ev8.pop("reasoning_effort")
        cmd_p8 = {k: v for k, v in ev8.items() if k != "command_id"}
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND task_id=?",
            (scheduler._canonical_json(ev8), scheduler.CLOUD_APPROVAL_EVENT, t8.id),
        )
        self._exec_write(
            "UPDATE commands SET payload_json=? WHERE id=?",
            (scheduler._canonical_json(cmd_p8), cmd8.id),
        )
        with self.assertRaises(ConflictError):
            scheduler._latest_cloud_grant(self.conn, self.project.id, t8.id)

        # A09: v2 injecting reasoning_effort
        t9 = self.make_ready_task("t9", ownership='["src/t9/**"]')
        cmd9, _ = self.approve(t9, sel, cat, reasoning_effort=None, idempotency_key="a09")
        ev9 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
                (scheduler.CLOUD_APPROVAL_EVENT, t9.id),
            ).fetchone()[0]
        )
        ev9["reasoning_effort"] = "high"
        cmd_p9 = {k: v for k, v in ev9.items() if k != "command_id"}
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND task_id=?",
            (scheduler._canonical_json(ev9), scheduler.CLOUD_APPROVAL_EVENT, t9.id),
        )
        self._exec_write(
            "UPDATE commands SET payload_json=? WHERE id=?",
            (scheduler._canonical_json(cmd_p9), cmd9.id),
        )
        with self.assertRaises(ConflictError):
            scheduler._latest_cloud_grant(self.conn, self.project.id, t9.id)

        # A10: event vs command mismatch
        t10 = self.make_ready_task("t10", ownership='["src/t10/**"]')
        self.approve(t10, sel, cat, reasoning_effort="low", idempotency_key="a10")
        ev10 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
                (scheduler.CLOUD_APPROVAL_EVENT, t10.id),
            ).fetchone()[0]
        )
        ev10["reasoning_effort"] = "high"
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND task_id=?",
            (scheduler._canonical_json(ev10), scheduler.CLOUD_APPROVAL_EVENT, t10.id),
        )
        with self.assertRaises(ConflictError):
            scheduler._latest_cloud_grant(self.conn, self.project.id, t10.id)

        # A11: both event and command modified without recomputing digest
        t11 = self.make_ready_task("t11", ownership='["src/t11/**"]')
        cmd11, _ = self.approve(t11, sel, cat, reasoning_effort="low", idempotency_key="a11")
        ev11 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
                (scheduler.CLOUD_APPROVAL_EVENT, t11.id),
            ).fetchone()[0]
        )
        ev11["reasoning_effort"] = "high"
        cmd_p11 = {k: v for k, v in ev11.items() if k != "command_id"}
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND task_id=?",
            (scheduler._canonical_json(ev11), scheduler.CLOUD_APPROVAL_EVENT, t11.id),
        )
        self._exec_write(
            "UPDATE commands SET payload_json=? WHERE id=?",
            (scheduler._canonical_json(cmd_p11), cmd11.id),
        )
        with self.assertRaises(ConflictError):
            scheduler._latest_cloud_grant(self.conn, self.project.id, t11.id)

    def test_a12_missing_ceo_session_with_effort_rejected(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        task = self.make_ready_task()
        with self.assertRaisesRegex(ValidationError, "missing CEO session"):
            scheduler.approve_cloud_escalation(
                self.conn,
                self.project.id,
                task.id,
                selection=sel,
                limits=self.limits,
                actor="human:owner",
                reason="no ceo session",
                idempotency_key="a12",
                lease=self.lease,
                reasoning_effort="medium",
                clock=self.clock,
            )

    def test_a13_needs_human_with_reasoning_effort_rejected(self) -> None:
        task = self.make_ready_task()
        args = argparse.Namespace(
            cwd=str(self.root),
            task_id=task.id,
            task_version=task.version,
            decision="needs-human",
            harness=None,
            provider=None,
            model=None,
            reasoning_effort="medium",
            projected_input=None,
            projected_output=None,
            projected_cost_microunits=None,
            tag=[],
            require_capability=[],
            reason="uncertain",
            idempotency_key="a13",
        )
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "needs-human"):
            TEAMCTL.cloud_decide(args)

    def test_a14_corrupted_latest_approval_never_falls_back_to_older_valid(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task()
        self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="a14-old")
        cmd_new, _ = self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="a14-new")
        self._exec_write(
            "UPDATE events SET payload_json='{\"corrupted\":true}' WHERE kind=? AND task_id=? "
            "AND json_extract(payload_json, '$.command_id')=?",
            (scheduler.CLOUD_APPROVAL_EVENT, task.id, cmd_new.id),
        )
        with self.assertRaises(ConflictError):
            scheduler._latest_cloud_grant(self.conn, self.project.id, task.id)

    def test_a15_critical_risk_with_effort_refers_to_human_and_replays_safely(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task("crit", risk="critical", ownership='["src/crit/**"]')
        with self.assertRaisesRegex(ValidationError, "human_review_required"):
            self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="a15")
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind=? AND task_id=?",
                (scheduler.CLOUD_APPROVAL_EVENT, task.id),
            ).fetchone()[0],
            0,
        )
        # Escalate to human using the same key, then retry approve -> still human_review_required
        scheduler.escalate_cloud_to_human(
            self.conn,
            self.project.id,
            task.id,
            expected_version=task.version,
            ceo_session_id=self.ceo_session_id,
            reason="bounded approval",
            idempotency_key="a15",
            lease=self.lease,
            reason_code="human_review_required",
            clock=self.clock,
        )
        with self.assertRaisesRegex(ValidationError, "human_review_required"):
            self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="a15")


class MatrixBHarnessArgsTests(_SealedBaseTest):
    """Matrix B (B01–B14): Harness argument synthesis and strict validation."""

    def test_b01_b02_b03_codex_args_and_model_allowlist(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        # B01
        res = TEAMCTL.build_routed_launch_args(
            self.root, role="cto", kind="codex", user_args=(),
            selection=sel, cloud=True, reasoning_effort="medium",
        )
        self.assertEqual(
            res.agent_args,
            ("--no-daemon", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="medium"'),
        )
        # B02
        res_none = TEAMCTL.build_routed_launch_args(
            self.root, role="cto", kind="codex", user_args=(),
            selection=sel, cloud=True, reasoning_effort=None,
        )
        self.assertEqual(res_none.agent_args, ("--no-daemon", "-m", "gpt-6.3-astra"))
        # B03: unverified model rejected
        unknown_sel = router.RouteSelection("codex", "openai", "gpt-99-unverified")
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="cto", kind="codex", user_args=(),
                selection=unknown_sel, cloud=True, reasoning_effort="medium",
            )

    def test_b04_b05_b06_agy_suffix_enforcement(self) -> None:
        # B04
        sel = router.RouteSelection("agy", "google", "gemini-4-neon-medium")
        res = TEAMCTL.build_routed_launch_args(
            self.root, role="developer", kind="agy", user_args=(),
            selection=sel, cloud=True, reasoning_effort="medium",
        )
        self.assertEqual(res.agent_args, ("--model", "gemini-4-neon-medium"))
        # B05: mismatched suffix
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="agy", user_args=(),
                selection=sel, cloud=True, reasoning_effort="high",
            )
        # B06: unsuffixed agy model
        unsuffixed = router.RouteSelection("agy", "google", "gemini-4-neon")
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="agy", user_args=(),
                selection=unsuffixed, cloud=True, reasoning_effort="medium",
            )

    def test_b07_b08_b09_claude_effort_and_env(self) -> None:
        sel = router.RouteSelection("claude", "anthropic", "claude-opus-5-5")
        # B07
        res = TEAMCTL.build_routed_launch_args(
            self.root, role="developer", kind="claude", user_args=(),
            selection=sel, cloud=True, reasoning_effort="high",
        )
        self.assertEqual(res.agent_args, ("--model", "claude-opus-5-5", "--effort", "high"))
        # B08: xhigh rejected
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="claude", user_args=(),
                selection=sel, cloud=True, reasoning_effort="xhigh",
            )
        # Unknown claude-* model rejected (no wildcard prefix)
        unknown_claude = router.RouteSelection("claude", "anthropic", "claude-unknown-99")
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="claude", user_args=(),
                selection=unknown_claude, cloud=True, reasoning_effort="high",
            )
        # B09: env violation
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://proxy.invalid"}):
            with self.assertRaises(TEAMCTL.TeamctlError):
                TEAMCTL.build_routed_launch_args(
                    self.root, role="developer", kind="claude", user_args=(),
                    selection=sel, cloud=True, reasoning_effort="high",
                )

    def test_b10_b11_b12_opencode_cloud_effort_refused(self) -> None:
        sel = router.RouteSelection("opencode", "deepseek", "deepseek-flash")
        # B10
        res = TEAMCTL.build_routed_launch_args(
            self.root, role="developer", kind="opencode", user_args=(),
            selection=sel, cloud=True, standalone=False, reasoning_effort=None,
        )
        self.assertEqual(res.agent_args, ("--auto",))
        self.assertIn("deepseek/deepseek-flash", res.opencode_config_content)
        # B11: non-empty effort refused
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="opencode", user_args=(),
                selection=sel, cloud=True, reasoning_effort="medium",
            )
        # B12: v2 standalone preserved
        res_v2 = TEAMCTL.build_routed_launch_args(
            self.root, role="developer", kind="opencode", user_args=(),
            selection=sel, cloud=True, standalone=True, reasoning_effort=None,
        )
        self.assertEqual(res_v2.agent_args, ("--auto", "--standalone"))

    def test_b13_b14_invalid_effort_values_duplicate_cli_and_local_refusal(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        for bad in ("", " ", " medium", "medium ", "MEDIUM", "ultra", True, False, 1):
            with self.assertRaisesRegex(ValidationError, "cloud_effort_invalid"):
                scheduler.validate_cloud_reasoning_effort(sel, bad)  # type: ignore[arg-type]
        # Duplicate --reasoning-effort on CLI parser
        parser = TEAMCTL.build_parser()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                parser.parse_args([
                    "cloud-decide",
                    "--task-id", "t1", "--task-version", "1",
                    "--decision", "approve",
                    "--harness", "codex", "--provider", "openai", "--model", "gpt-6.3-astra",
                    "--reasoning-effort", "low", "--reasoning-effort", "high",
                    "--reason", "dup", "--idempotency-key", "k1",
                ])
            self.assertEqual(cm.exception.code, 2)
        # B14: local route with non-None reasoning_effort refused
        local_sel = router.RouteSelection("opencode", "razer", "qwen4-35b-a3b")
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_effort_unsupported"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="tester", kind="opencode", user_args=(),
                selection=local_sel, cloud=False, reasoning_effort="medium",
            )


class MatrixCReservationTests(_SealedBaseTest):
    """Matrix C (C01–C14): Reservation v2/v1 pairing and tamper resistance."""

    def _dispatch_one(self, sel: router.RouteSelection, *, reasoning_effort: str | None, key: str):
        cat = (dispatch_routing.CatalogEntry(sel.harness, sel.provider, sel.model, "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task(f"task-{key}", ownership=f'["src/{key}/**"]')
        cmd, _ = self.approve(task, sel, cat, reasoning_effort=reasoning_effort, idempotency_key=key)
        res = scheduler.dispatch_ready(
            self.conn,
            self.project.id,
            self.lease,
            concurrency_limit=20,
            catalog=cat,
            transports=(scheduler.CloudTransport(sel.harness),),
            only_task_id=task.id,
            clock=self.clock,
        )
        self.assertEqual(len(res.attempts), 1, f"deferred={res.deferred}")
        return task, res.attempts[0], cmd, cat

    def test_c01_c02_v3_to_v2_and_v2_to_v1_pairing(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        # C01: v3 -> v2
        _, att_v3, cmd_v3, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c01")
        ev_v3 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att_v3.id),
            ).fetchone()[0]
        )
        self.assertEqual(ev_v3["schema_version"], 2)
        self.assertEqual(ev_v3["reasoning_effort"], "medium")
        frozen_v3 = scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att_v3.id)
        self.assertIsNotNone(frozen_v3)
        self.assertEqual(frozen_v3.selection, sel)
        self.assertEqual(frozen_v3.reasoning_effort, "medium")
        self.assertEqual(frozen_v3.approval_command_id, cmd_v3.id)
        self.assertEqual(frozen_v3.approval_schema_version, 3)

        # C02: v2 -> v1
        _, att_v2, cmd_v2, _ = self._dispatch_one(sel, reasoning_effort=None, key="c02")
        ev_v2 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att_v2.id),
            ).fetchone()[0]
        )
        self.assertEqual(ev_v2["schema_version"], 1)
        self.assertNotIn("reasoning_effort", ev_v2)
        frozen_v2 = scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att_v2.id)
        self.assertIsNotNone(frozen_v2)
        self.assertIsNone(frozen_v2.reasoning_effort)
        self.assertEqual(frozen_v2.approval_command_id, cmd_v2.id)
        self.assertEqual(frozen_v2.approval_schema_version, 2)
        self.assertEqual(scheduler.get_reserved_cloud_selection(self.conn, self.project.id, att_v2.id), sel)

    def test_c03_c04_c05_c06_c08_c14_reservation_tampering_refused(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")

        # C03: v3 approval + tampered v1 reservation
        _, att3, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c03")
        raw3 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att3.id),
            ).fetchone()[0]
        )
        tampered3 = dict(raw3, schema_version=1)
        tampered3.pop("reasoning_effort")
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
            (scheduler._canonical_json(tampered3), scheduler.CLOUD_RESERVED_EVENT, att3.id),
        )
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att3.id)

        # C04: v2 approval + tampered v2 reservation
        _, att4, _, _ = self._dispatch_one(sel, reasoning_effort=None, key="c04")
        raw4 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att4.id),
            ).fetchone()[0]
        )
        tampered4 = dict(raw4, schema_version=2, reasoning_effort="medium")
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
            (scheduler._canonical_json(tampered4), scheduler.CLOUD_RESERVED_EVENT, att4.id),
        )
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att4.id)

        # C05: reservation effort changed medium -> high
        _, att5, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c05")
        raw5 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att5.id),
            ).fetchone()[0]
        )
        raw5["reasoning_effort"] = "high"
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
            (scheduler._canonical_json(raw5), scheduler.CLOUD_RESERVED_EVENT, att5.id),
        )
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att5.id)

        # C06: reservation effort deleted on v2
        _, att6, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c06")
        raw6 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att6.id),
            ).fetchone()[0]
        )
        raw6.pop("reasoning_effort")
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
            (scheduler._canonical_json(raw6), scheduler.CLOUD_RESERVED_EVENT, att6.id),
        )
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att6.id)

        # C08: route.decided injected with reasoning_effort
        _, att8, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c08")
        route8 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (dispatch_routing.ROUTE_DECIDED_EVENT, att8.id),
            ).fetchone()[0]
        )
        route8["reasoning_effort"] = "high"
        self._exec_write(
            "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
            (scheduler._canonical_json(route8), dispatch_routing.ROUTE_DECIDED_EVENT, att8.id),
        )
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att8.id)

        # C14: boolean or unknown schema_version
        _, att14, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c14")
        raw14 = json.loads(
            self.conn.execute(
                "SELECT payload_json FROM events WHERE kind=? AND attempt_id=?",
                (scheduler.CLOUD_RESERVED_EVENT, att14.id),
            ).fetchone()[0]
        )
        for bad_ver in (True, 3, "2"):
            raw14["schema_version"] = bad_ver
            self._exec_write(
                "UPDATE events SET payload_json=? WHERE kind=? AND attempt_id=?",
                (scheduler._canonical_json(raw14), scheduler.CLOUD_RESERVED_EVENT, att14.id),
            )
            with self.assertRaises(ConflictError):
                scheduler.get_reserved_cloud_launch(self.conn, self.project.id, att14.id)

    def test_c11_stale_probe_blocks_validate_reserved_cloud(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        task, att, _, _ = self._dispatch_one(sel, reasoning_effort="medium", key="c11")
        future_clock = _FixedClock(self.clock.now() + timedelta(minutes=10))
        with self.assertRaisesRegex(ConflictError, "cloud_route_unavailable"):
            scheduler.validate_reserved_cloud(
                self.conn, self.project.id, task.id, att.id, self.lease, clock=future_clock
            )


class MatrixDAndEE2EAndAntiBypassTests(_SealedBaseTest):
    """Matrices D & E: CLI E2E, anti-bypass on all 4 harnesses, compatibility, and query round-trip."""

    def setUp(self) -> None:
        super().setUp()
        self.fake = _FakeHerdr()
        self.session_identity = {"session_id": "herdr-sess-1", "tab_id": "tab-1", "pane_id": "p0"}
        self.store = TEAMCTL.StateStore(self.root)
        self._patches = [
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=self.fake),
            mock.patch.object(TEAMCTL, "current_session_identity", return_value=self.session_identity),
            mock.patch.object(TEAMCTL, "require_herdr"),
            mock.patch.object(TEAMCTL, "preflight_kind"),
            mock.patch.object(
                TEAMCTL,
                "_cloud_decide_ceo_identity",
                return_value=(f"ceo:{self.ceo_session_id}", self.ceo_record),
            ),
            mock.patch.object(TEAMCTL.StateStore, "require_ceo_initialized", return_value=self.ceo_record),
            mock.patch.object(TEAMCTL, "_reconcile_worker_native", return_value="sealed"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

    def _run_cli(self, argv: list[str], *, expected: int = 0) -> tuple[str, str]:
        scheduler.release(self.conn, self.lease, clock=self.clock)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = TEAMCTL.main([*argv, "--cwd", str(self.root)])
        finally:
            self.lease = leader.acquire_or_renew(
                self.conn,
                leader.project_scope(self.project.id),
                "test-leader",
                ttl_seconds=600,
                clock=self.clock,
            )
        self.assertEqual(rc, expected, f"argv={argv}\nstdout={out.getvalue()}\nstderr={err.getvalue()}")
        return out.getvalue(), err.getvalue()

    def _approve_and_launch(
        self,
        *,
        role: str,
        name: str,
        selection: router.RouteSelection,
        reasoning_effort: str | None,
        key: str,
        harness_version: str = "1.6.0",
    ):
        cat = (dispatch_routing.CatalogEntry(selection.harness, selection.provider, selection.model, "cloud", 3, 0),)
        self.write_routes_catalog(cat)
        self.clock.value = self.clock.value + timedelta(seconds=1)
        _record_cloud_probes(self.conn, self.project.id, selection, self.clock, harness_version=harness_version)
        task = self.make_ready_task(f"task-{name}", ownership=f'["src/{name}/**"]')
        decide_argv = [
            "cloud-decide",
            "--task-id", task.id,
            "--task-version", str(task.version),
            "--decision", "approve",
            "--harness", selection.harness,
            "--provider", selection.provider,
            "--model", selection.model,
            "--projected-input", "1000",
            "--projected-output", "500",
            "--projected-cost-microunits", "10000",
            "--reason", f"approve {name}",
            "--idempotency-key", key,
        ]
        if reasoning_effort is not None:
            decide_argv.extend(["--reasoning-effort", reasoning_effort])
        self._run_cli(decide_argv)
        launch_out, _ = self._run_cli([
            "launch",
            "--role", role,
            "--name", name,
            "--route",
            "--concurrency-limit", "20",
            "--scheduled-task-id", task.id,
        ])
        return task, json.loads(launch_out)

    def test_e01_e02_e03_e04_e05_e06_e07_e08_e09_e10_full_matrix_and_query_roundtrip(self) -> None:
        cases = [
            # E01: CTO default (codex medium)
            ("cto", "cto_w", router.RouteSelection("codex", "openai", "gpt-6.3-astra"),
             "medium", ["--no-daemon", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="medium"'],
             "medium", "explicit_arg"),
            # E02: Doc default (codex medium)
            ("doc", "doc_w", router.RouteSelection("codex", "openai", "gpt-6.3-astra"),
             "medium", ["--no-daemon", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="medium"'],
             "medium", "explicit_arg"),
            # E03: Developer default (agy medium)
            ("developer", "dev_w", router.RouteSelection("agy", "google", "gemini-4-neon-medium"),
             "medium", ["--model", "gemini-4-neon-medium"],
             "medium", "model_suffix"),
            # E04: Designer default (agy medium)
            ("designer", "des_w", router.RouteSelection("agy", "google", "gemini-4-neon-medium"),
             "medium", ["--model", "gemini-4-neon-medium"],
             "medium", "model_suffix"),
            # E05: CEO config used by a valid non-CEO worker (agy high)
            ("developer", "dev_hi", router.RouteSelection("agy", "google", "gemini-4-neon-high"),
             "high", ["--model", "gemini-4-neon-high"],
             "high", "model_suffix"),
            # E06: Claude high
            ("developer", "cl_w", router.RouteSelection("claude", "anthropic", "claude-opus-5-5"),
             "high", ["--model", "claude-opus-5-5", "--effort", "high"],
             "high", "explicit_arg"),
            # E07: Historical Codex without effort
            ("cto", "codex_hist", router.RouteSelection("codex", "openai", "gpt-6.3-astra"),
             None, ["--no-daemon", "-m", "gpt-6.3-astra"],
             None, "unconfigured"),
            # E08: Historical Agy suffixed without effort
            ("developer", "agy_hist", router.RouteSelection("agy", "google", "gemini-4-neon-medium"),
             None, ["--model", "gemini-4-neon-medium"],
             "medium", "model_suffix"),
            # E09: OpenCode historical cloud launch
            ("developer", "oc_hist", router.RouteSelection("opencode", "deepseek", "deepseek-flash"),
             None, ["--auto"],
             None, "unconfigured"),
        ]
        for idx, (role, name, sel, effort, expected_argv, q_effort, q_source) in enumerate(cases):
            before_starts = len(self.fake.start_calls)
            _, launched = self._approve_and_launch(
                role=role,
                name=name,
                selection=sel,
                reasoning_effort=effort,
                key=f"e-key-{idx}",
                harness_version="1.0.0" if sel.harness == "opencode" else "1.6.0",
            )
            self.assertEqual(len(self.fake.start_calls), before_starts + 1)
            call = self.fake.start_calls[-1]
            self.assertEqual(call["kind"], sel.harness)
            self.assertEqual(call["agent_args"], expected_argv)
            if sel.harness == "opencode":
                self.assertTrue(
                    any("OPENCODE_CONFIG_CONTENT=" in item for item in self.fake.split_extras[-1])
                )
            # E10: query.py round-trip
            member_row = self.conn.execute(
                "SELECT agent_args_json, opencode_config_content FROM members WHERE name=?",
                (name,),
            ).fetchone()
            self.assertIsNotNone(member_row, f"member row missing for {name}")
            _, parsed_effort, parsed_source = query._launch_models_with_source({
                "agent_args_json": member_row[0],
                "opencode_config_content": member_row[1],
            })
            self.assertEqual(parsed_effort, q_effort, f"case {name}")
            self.assertEqual(parsed_source, q_source, f"case {name}")

    def test_d01_d02_agent_arg_override_refused_before_attempt_creation(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        self.write_routes_catalog(cat)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task("d01-task", ownership='["src/d01/**"]')
        self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="d01-key")

        for extra_arg in ('-c', 'model_reasoning_effort="high"', "--effort=high"):
            self._run_cli(
                [
                    "launch", "--role", "cto", "--name", "cto_bad",
                    "--route", "--scheduled-task-id", task.id,
                    f"--agent-arg={extra_arg}",
                ],
                expected=1,
            )
        # No Attempt created, no Herdr effects
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM attempts WHERE task_id=?", (task.id,)).fetchone()[0],
            0,
        )
        self.assertEqual(self.fake.effects, [])

    def test_d03_launch_reserved_refuses_member_effort_fields(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task("d03-task", ownership='["src/d03/**"]')
        self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="d03-key")
        res = scheduler.dispatch_ready(
            self.conn, self.project.id, self.lease, concurrency_limit=2,
            catalog=cat, transports=(scheduler.CloudTransport("codex"),),
            only_task_id=task.id, clock=self.clock,
        )
        att = res.attempts[0]
        for bad_key in ("reasoning_effort", "effort"):
            member = {
                "name": "cto_d03",
                "role": "cto",
                "responsibility": "review",
                "kind": "codex",
                "cwd": str(self.root),
                "from_pane_id": "p0",
                "direction": "right",
                "start_timeout_ms": 30_000,
                bad_key: "high",
            }
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "refuses model or config overrides"):
                TEAMCTL.launch_reserved(
                    self.store, self.session_identity, member,
                    task_id=task.id, attempt_id=att.id, lease=self.lease,
                )
        self.assertEqual(self.fake.effects, [])

    def test_d04_d05_d06_d07_four_harness_stage_argv_and_admission_anti_bypass(self) -> None:
        for harness, provider, model, effort, tampered_arg in (
            ("codex", "openai", "gpt-6.3-astra", "low", 'model_reasoning_effort="high"'),
            ("claude", "anthropic", "claude-opus-5-5", "low", "high"),
            ("agy", "google", "gemini-4-neon-medium", "medium", "gemini-4-neon-high"),
        ):
            sel = router.RouteSelection(harness, provider, model)
            cat = (dispatch_routing.CatalogEntry(harness, provider, model, "cloud", 3, 0),)
            _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
            task = self.make_ready_task(f"d05-{harness}", ownership=f'["src/d05_{harness}/**"]')
            self.approve(task, sel, cat, reasoning_effort=effort, idempotency_key=f"d05-{harness}")
            att = scheduler.dispatch_ready(
                self.conn, self.project.id, self.lease, concurrency_limit=4,
                catalog=cat, transports=(scheduler.CloudTransport(harness),),
                only_task_id=task.id, clock=self.clock,
            ).attempts[0]
            expected = TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind=harness, user_args=(),
                selection=sel, cloud=True, reasoning_effort=effort,
            )
            name = f"w_{harness}"
            member = {
                "name": name,
                "role": "developer",
                "responsibility": "dev",
                "kind": harness,
                "task": task.title,
                "task_id": task.id,
                "attempt_id": att.id,
                "ownership": [f"src/d05_{harness}/**"],
                "read_only": False,
                "cwd": str(self.root),
                "from_pane_id": "p0",
                "pane_id": "p99",
                "direction": "right",
                "start_timeout_ms": 30_000,
                "agent_args": list(expected.agent_args),
                "opencode_config_content": None,
                "phase": "pane_created",
                "live_state": "missing",
                "created_at": 1,
                "updated_at": 1,
                "error": None,
            }
            TEAMCTL.reserve_member(self.store, self.session_identity, member, lease=self.lease)

            # D06: tampered SPLIT argv with injected --env
            bad_split_argv = TEAMCTL._build_split_argv(
                parent_pane_id="p0", direction="right", cwd=str(self.root), kind=harness
            ) + ["--env", "INJECTED=1"]
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_launch_argv_mismatch"):
                self.store.stage_claim(
                    name, runtime_adapter.STAGE_SPLIT, lease=self.lease,
                    payload={"argv": bad_split_argv, "direction": "right"},
                )

            # D05: member is intact, but START payload argv is tampered
            bad_start_args = list(expected.agent_args)
            bad_start_args[-1] = tampered_arg
            bad_start_argv = TEAMCTL._build_start_argv(
                name=name, kind=harness, pane_id="p99",
                start_timeout_ms=30_000, agent_args=bad_start_args,
            )
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_launch_argv_mismatch"):
                self.store.stage_claim(
                    name, runtime_adapter.STAGE_START, lease=self.lease,
                    payload={"argv": bad_start_argv},
                )

            # D04: tampered persisted member.agent_args
            tampered_member = dict(member, agent_args=bad_start_args)
            TEAMCTL.update_member(
                self.store, self.session_identity, name, lease=self.lease,
                agent_args=bad_start_args,
            )
            good_start_argv = TEAMCTL._build_start_argv(
                name=name, kind=harness, pane_id="p99",
                start_timeout_ms=30_000, agent_args=expected.agent_args,
            )
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_launch_args_mismatch"):
                self.store.stage_claim(
                    name, runtime_adapter.STAGE_START, lease=self.lease,
                    payload={"argv": good_start_argv},
                )

            # Restore member, claim valid START, then tamper budget before admit_effect (D07)
            TEAMCTL.update_member(
                self.store, self.session_identity, name, lease=self.lease,
                agent_args=list(expected.agent_args),
            )
            cmd = self.store.stage_claim(
                name, runtime_adapter.STAGE_START, lease=self.lease,
                payload={"argv": good_start_argv},
            )
            # Tamper persisted member after claim -> admit_effect must refuse
            TEAMCTL.update_member(
                self.store, self.session_identity, name, lease=self.lease,
                agent_args=bad_start_args,
            )
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "cloud_launch_args_mismatch"):
                self.store.admit_effect(cmd.id, lease=self.lease)
            self.assertEqual(self.fake.effects, [])

    def test_d11_d12_d13_d14_preset_conflict_and_ceo_role_refused(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        self.write_routes_catalog(cat)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task("d14-task", ownership='["src/d14/**"]')
        self.approve(task, sel, cat, reasoning_effort="medium", idempotency_key="d14-key")

        # D11–D13: --use-role-preset + --route + --scheduled-task-id refused
        _, err = self._run_cli(
            [
                "launch", "--role", "cto", "--name", "cto_p08",
                "--use-role-preset", "--route", "--scheduled-task-id", task.id,
            ],
            expected=1,
        )
        self.assertIn(TEAMCTL.ROLE_PRESET_ERR_ROUTING_CONFLICT, err)

        # D14: CEO role refused on scheduled launch
        _, err_ceo = self._run_cli(
            [
                "launch", "--role", "ceo", "--name", "ceo",
                "--route", "--scheduled-task-id", task.id,
            ],
            expected=1,
        )
        self.assertIn("named worker", err_ceo)

    def test_d15_old_core_missing_new_interfaces_fails_closed(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        stub = SimpleNamespace(get_reserved_cloud_selection=scheduler.get_reserved_cloud_selection)
        with mock.patch.object(TEAMCTL, "_scheduler", stub):
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft core"):
                TEAMCTL.build_routed_launch_args(
                    self.root, role="cto", kind="codex", user_args=(),
                    selection=sel, cloud=True, reasoning_effort="medium",
                )
            with self.assertRaisesRegex(TEAMCTL.TeamctlError, "updated TeamCraft core"):
                TEAMCTL._get_reserved_cloud_launch(self.conn, self.project.id, "att-1")

    def test_c12_e12_role_preset_change_or_corruption_after_approval_ignored(self) -> None:
        sel = router.RouteSelection("codex", "openai", "gpt-6.3-astra")
        cat = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-6.3-astra", "cloud", 3, 0),)
        self.write_routes_catalog(cat)
        _record_cloud_probes(self.conn, self.project.id, sel, self.clock)
        task = self.make_ready_task("c12-task", ownership='["src/c12/**"]')
        self.approve(task, sel, cat, reasoning_effort="low", idempotency_key="c12-key")

        # Corrupt role_presets.json after approval
        (self.tc_dir / role_presets.PRESETS_FILENAME).write_text("{broken json", encoding="utf-8")

        self._run_cli([
            "launch", "--role", "cto", "--name", "cto_c12",
            "--route", "--concurrency-limit", "2", "--scheduled-task-id", task.id,
        ])
        self.assertEqual(
            self.fake.start_calls[-1]["agent_args"],
            ["--no-daemon", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="low"'],
        )

    def test_claude_harness_usage_args_parser_and_reservation_binding_guards(self) -> None:
        # 1. _claude_args_from_launch & _claude_model_from_args
        self.assertEqual(harness_usage._claude_args_from_launch([]), (None, None))
        self.assertEqual(
            harness_usage._claude_args_from_launch(["--model", "claude-opus-5-5"]),
            ("claude-opus-5-5", None),
        )
        self.assertEqual(
            harness_usage._claude_args_from_launch(
                ["--model", "claude-opus-5-5", "--effort", "high"]
            ),
            ("claude-opus-5-5", "high"),
        )
        self.assertEqual(
            harness_usage._claude_args_from_launch(
                ["--model=claude-opus-5-5", "--effort=medium"]
            ),
            ("claude-opus-5-5", "medium"),
        )
        self.assertEqual(
            harness_usage._claude_model_from_args(
                ["--model", "claude-opus-5-5", "--effort", "low"]
            ),
            "claude-opus-5-5",
        )
        for bad_args in (
            ["--model", "claude-opus-5-5", "--effort"],
            ["--model", "claude-opus-5-5", "--effort", ""],
            ["--model", "claude-opus-5-5", "--effort="],
            ["--model", "claude-opus-5-5", "--effort", "xhigh"],
            ["--model", "claude-opus-5-5", "--effort", "HIGH"],
            ["--model", "claude-opus-5-5", "--effort", "low", "--effort", "high"],
            ["--model", "claude-opus-5-5", "--effort=low", "--effort=medium"],
            ["--model", "claude-opus-5-5", "--effort", "high", "--unknown"],
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "ambiguous claude launch arguments"):
                    harness_usage._claude_args_from_launch(bad_args)

        # Helper: launch a Claude cloud task, verify native session, finish attempt,
        # and return (attempt, member_name, start_command_id).
        sel = router.RouteSelection("claude", "anthropic", "claude-opus-5-5")

        def _launch_and_finish_claude(name: str, effort: str | None, key: str):
            task, _ = self._approve_and_launch(
                role="developer",
                name=name,
                selection=sel,
                reasoning_effort=effort,
                key=key,
            )
            att_id, pane_id, terminal_id = self.conn.execute(
                "SELECT attempt_id, pane_id, terminal_id FROM members WHERE name=?",
                (name,),
            ).fetchone()
            prompt_cmd_id = self.conn.execute(
                "SELECT id FROM commands WHERE kind='agent.prompt' "
                "AND json_extract(payload_json,'$.member')=? "
                "ORDER BY requested_at DESC, id DESC LIMIT 1",
                (name,),
            ).fetchone()[0]
            native_id = self.fake.agents[name]["agent_session"]["value"]
            outcome = runtime_adapter.record_worker_native(
                self.conn,
                self.project.id,
                attempt_id=att_id,
                command_id=prompt_cmd_id,
                agent={
                    "pane_id": pane_id,
                    "terminal_id": terminal_id,
                    "name": name,
                    "agent": "claude",
                    "agent_session": {
                        "agent": "claude",
                        "kind": "id",
                        "value": native_id,
                        "source": "herdr:claude",
                    },
                },
                outcome="verified",
                lease=self.lease,
                clock=self.clock,
            )
            self.assertEqual(outcome, "verified")
            self.clock.value = self.clock.value + timedelta(seconds=5)
            attempt = domain.transition_attempt(
                self.conn, att_id, "finish", clock=self.clock
            )
            start_cmd_id = self.conn.execute(
                "SELECT id FROM commands WHERE kind='agent.start' "
                "AND json_extract(payload_json,'$.member')=? "
                "ORDER BY requested_at DESC, id DESC LIMIT 1",
                (name,),
            ).fetchone()[0]
            return attempt, start_cmd_id

        def _tamper_claude_args(name: str, start_cmd_id: str, new_args: list[str]) -> None:
            pane_id = self.conn.execute(
                "SELECT pane_id FROM members WHERE name=?", (name,)
            ).fetchone()[0]
            with storage.transaction(self.conn):
                self.conn.execute(
                    "UPDATE members SET agent_args_json=? WHERE name=?",
                    (json.dumps(new_args), name),
                )
            row = self.conn.execute(
                "SELECT payload_json FROM commands WHERE id=?", (start_cmd_id,)
            ).fetchone()
            payload = json.loads(row[0])
            payload["argv"] = [
                "agent", "start", name, "--kind", "claude", "--pane", pane_id,
                "--", *new_args,
            ]
            self._exec_write(
                "UPDATE commands SET payload_json=? WHERE id=?",
                (scheduler._canonical_json(payload), start_cmd_id),
            )

        # 2. Positive: Reservation v2 (high) + matching ["--model", ..., "--effort", "high"]
        att_ok, _ = _launch_and_finish_claude("cl_ok_hi", "high", "hu-ok-hi")
        binding_ok = harness_usage._worker_binding(self.conn, self.project.id, att_ok)
        self.assertEqual(binding_ok.reserved_effort, "high")
        ident_ok = harness_usage._identity(self.conn, self.project.id, att_ok, clock=self.clock)
        self.assertIsNone(ident_ok.reason)
        self.assertEqual(ident_ok.harness, "claude")
        self.assertEqual(ident_ok.selection["model"], "claude-opus-5-5")

        # 3. Negative: Reservation v1 (no effort) tampered to inject ["--effort", "high"]
        att_v1, start_v1 = _launch_and_finish_claude("cl_v1_sneak", None, "hu-v1-sneak")
        _tamper_claude_args(
            "cl_v1_sneak", start_v1, ["--model", "claude-opus-5-5", "--effort", "high"]
        )
        with self.assertRaisesRegex(ValueError, "worker launch arguments changed"):
            harness_usage._worker_binding(self.conn, self.project.id, att_v1)
        ident_v1 = harness_usage._identity(self.conn, self.project.id, att_v1, clock=self.clock)
        self.assertEqual(ident_v1.reason, "ambiguous_session")

        # 4. Negative: Reservation v2 (medium) tampered to ["--effort", "high"]
        att_v2, start_v2 = _launch_and_finish_claude("cl_v2_tamper", "medium", "hu-v2-tamper")
        _tamper_claude_args(
            "cl_v2_tamper", start_v2, ["--model", "claude-opus-5-5", "--effort", "high"]
        )
        with self.assertRaisesRegex(ValueError, "worker launch arguments changed"):
            harness_usage._worker_binding(self.conn, self.project.id, att_v2)
        ident_v2 = harness_usage._identity(self.conn, self.project.id, att_v2, clock=self.clock)
        self.assertEqual(ident_v2.reason, "ambiguous_session")

        # 5. Negative: Reservation v2 (medium) stripped of --effort
        att_strip, start_strip = _launch_and_finish_claude("cl_v2_strip", "medium", "hu-v2-strip")
        _tamper_claude_args("cl_v2_strip", start_strip, ["--model", "claude-opus-5-5"])
        with self.assertRaisesRegex(ValueError, "worker launch arguments changed"):
            harness_usage._worker_binding(self.conn, self.project.id, att_strip)
        ident_strip = harness_usage._identity(
            self.conn, self.project.id, att_strip, clock=self.clock
        )
        self.assertEqual(ident_strip.reason, "ambiguous_session")


if __name__ == "__main__":
    unittest.main()
