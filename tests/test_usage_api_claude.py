"""Offline API/Web usage acceptance tests for Claude Phase-2 (Slice 4).

Uses temporary SQLite databases and FastAPI ``TestClient`` only.
Never invokes real Claude, reads ``~/.claude``, or touches the network.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import test_claude_attestation as claude_fixtures
from teamcraft import (
    domain,
    events,
    harness_usage,
    leader,
    runtime_adapter,
    storage,
    usage,
)
from teamcraft.api import create_app
from teamcraft.query import QueryService


class _Clock:
    def __init__(self) -> None:
        self._now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: int) -> None:
        self._now = self._now + timedelta(seconds=seconds)


class ClaudeUsageApiTests(unittest.TestCase):
    """Verify ``GET /api/v1/projects/{pid}/usage`` for Claude exact/unavailable/savings."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-usage-api-claude-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.db = root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = _Clock()
        self.project = domain.create_project(
            self.conn, "claude-usage-api", str(self.repo), clock=self.clock,
        )
        self.service = QueryService(self.db)
        self.app = create_app(query_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

    def _get_project_usage(self) -> dict:
        response = self.client.get(
            f"/api/v1/projects/{self.project.id}/usage",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _create_attempt(self, title: str):
        task = domain.create_task(
            self.conn, self.project.id, title, clock=self.clock,
        )
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock,
        )
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock,
        )
        return task, attempt

    def _seal_exact_attempt(
        self,
        title: str,
        *,
        harness: str,
        provider: str,
        model: str,
        locality: str | None,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
        cache_tokens: int,
        response_count: int,
        native_session_id: str,
        digest: str,
    ):
        task, attempt = self._create_attempt(title)
        stamp = self.clock.now().isoformat()
        record = usage.UsageRecord(
            role="worker",
            source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact",
            harness=harness,
            provider=provider,
            model=model,
            locality=locality,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cache_tokens=cache_tokens,
            response_count=response_count,
            cost_microunits=None,
            currency=None,
            price_version=None,
            task_id=task.id,
            attempt_id=attempt.id,
            recorded_at=stamp,
        )
        usage.record_usage(self.conn, self.project.id, record)
        binding_id = "binding-" + attempt.id
        events.append_event(
            self.conn,
            "usage.session_binding",
            project_id=self.project.id,
            task_id=task.id,
            attempt_id=attempt.id,
            event_id=binding_id,
            payload_json=json.dumps({
                "schema_version": 1,
                "attempt_id": attempt.id,
                "native_session_id": native_session_id,
                "harness": harness,
                "ledger_ref": {"path": f"/tmp/{native_session_id}.jsonl", "digest": digest},
                "collected_at": stamp,
            }),
            clock=self.clock,
        )
        events.append_event(
            self.conn,
            "usage.collection_finalized",
            project_id=self.project.id,
            task_id=task.id,
            attempt_id=attempt.id,
            event_id="final-" + attempt.id,
            payload_json=json.dumps({
                "schema_version": 1,
                "attempt_id": attempt.id,
                "binding_event_id": binding_id,
                "native_session_id": native_session_id,
                "harness": harness,
                "ledger_digest": digest,
                "usage_id": record.usage_id,
                "status": "exact",
                "reason_code": "collected",
            }),
            clock=self.clock,
        )
        return task, attempt, record

    def _seal_claude_exact(self, title: str = "claude-worker-exact"):
        return self._seal_exact_attempt(
            title,
            harness="claude",
            provider="anthropic",
            model="claude-opus-5-5",
            locality=None,  # reserved pair / cloud harness classifies as cloud
            input_tokens=8,
            output_tokens=675,
            total_tokens=683,
            cache_tokens=19509,
            response_count=3,
            native_session_id="11111111-2222-3333-4444-555555555555",
            digest="a" * 64,
        )

    def _seal_local_exact(self, title: str = "local-worker-exact"):
        return self._seal_exact_attempt(
            title,
            harness="opencode",
            provider="qwen4",
            model="Qwen4-35B-A3B",
            locality="local",
            input_tokens=5_000_000,
            output_tokens=1_000_000,
            total_tokens=6_000_000,
            cache_tokens=0,
            response_count=2,
            native_session_id="ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            digest="b" * 64,
        )

    def _seal_claude_unavailable(self, title: str = "claude-worker-unavailable"):
        task, attempt = self._create_attempt(title)
        session = domain.register_session(
            self.conn, attempt.id, "claude", pane_id="pane-unavail", clock=self.clock,
        )
        with storage.transaction(self.conn):
            self.conn.execute(
                """INSERT INTO members(name,role,responsibility,kind,task,cwd,pane_id,
                   terminal_id,phase,task_id,attempt_id,session_id,agent_args_json,
                   created_at,updated_at)
                   VALUES ('dev_claude_unavail','developer','test','claude','work','.',
                           'pane-unavail','term-unavail','completed',?,?,?,?,1,1)""",
                (task.id, attempt.id, session.id, json.dumps(["--model", "claude-opus-5-5"])),
            )
        events.append_event(
            self.conn,
            "scheduler.cloud_reserved",
            project_id=self.project.id,
            task_id=task.id,
            attempt_id=attempt.id,
            payload_json=json.dumps({
                "attempt_id": attempt.id,
                "selection": {"harness": "claude", "provider": "anthropic", "model": "claude-opus-5-5"},
            }),
            clock=self.clock,
        )
        events.append_event(
            self.conn,
            "usage.collection_requested",
            project_id=self.project.id,
            task_id=task.id,
            attempt_id=attempt.id,
            payload_json=json.dumps({"attempt_id": attempt.id}),
            clock=self.clock,
        )
        events.append_event(
            self.conn,
            "usage.collection_finalized",
            project_id=self.project.id,
            task_id=task.id,
            attempt_id=attempt.id,
            event_id="final-" + attempt.id,
            payload_json=json.dumps({
                "schema_version": 1,
                "attempt_id": attempt.id,
                "binding_event_id": None,
                "native_session_id": None,
                "harness": "claude",
                "ledger_digest": None,
                "usage_id": None,
                "status": "unavailable",
                "reason_code": "ledger_missing",
            }),
            clock=self.clock,
        )
        return task, attempt

    def test_single_claude_exact_usage_breakdown_and_cloud_cost_estimate(self) -> None:
        self._seal_claude_exact()
        body = self._get_project_usage()

        self.assertEqual(body["record_count"], 1)
        item, = body["items"]
        self.assertEqual(item["harness"], "claude")
        self.assertEqual(item["provider"], "anthropic")
        self.assertEqual(item["model"], "claude-opus-5-5")
        self.assertEqual(item["locality"], "cloud")
        self.assertEqual(item["locality_label"], "cloud")
        self.assertEqual(item["precision"], "exact")
        self.assertEqual(item["quantities"]["input_tokens"]["value"], 8)
        self.assertEqual(item["quantities"]["output_tokens"]["value"], 675)
        self.assertEqual(item["quantities"]["total_tokens"]["value"], 683)
        self.assertEqual(item["quantities"]["cache_tokens"]["value"], 19509)
        self.assertEqual(item["quantities"]["response_count"]["value"], 3)
        self.assertIsNone(item["quantities"]["cost_microunits"]["value"])

        dims = body["totals"]["dimensions"]
        self.assertEqual(dims["input_tokens"]["strict_total"], 8)
        self.assertEqual(dims["output_tokens"]["strict_total"], 675)
        self.assertEqual(dims["total_tokens"]["strict_total"], 683)
        self.assertEqual(dims["cache_tokens"]["strict_total"], 19509)
        self.assertIsNone(dims["cost_microunits"]["strict_total"])

        breakdown = body["breakdown"]
        for bucket in (
            breakdown["by_harness"]["claude"],
            breakdown["by_model"]["claude-opus-5-5"],
            breakdown["by_harness_model"]["claude / claude-opus-5-5"],
        ):
            self.assertEqual(bucket["record_count"], 1)
            self.assertEqual(bucket["dimensions"]["input_tokens"]["known_sum"], 8)
            self.assertEqual(bucket["dimensions"]["output_tokens"]["known_sum"], 675)
            self.assertEqual(bucket["dimensions"]["total_tokens"]["known_sum"], 683)
            self.assertEqual(bucket["dimensions"]["cache_tokens"]["known_sum"], 19509)

        # ceil((8*4_000_000 + 675*20_000_000 + 19509*200_000) / 1_000_000) = 17434
        cloud_est = body["estimates"]["exact_cloud_cost"]
        self.assertIs(cloud_est["estimated"], True)
        self.assertEqual(cloud_est["currency"], "USD")
        self.assertEqual(cloud_est["price_version"], "openrouter-2026-12-18")
        self.assertEqual(cloud_est["cost_microunits"], 17_434)
        self.assertEqual(cloud_est["exact_cloud_records"], 1)
        self.assertEqual(cloud_est["priced_records"], 1)
        self.assertEqual(cloud_est["excluded_unavailable_cloud_records"], 0)

        dq = body["data_quality"]
        self.assertEqual(dq["counts"], {"exact": 1, "estimated": 0, "unavailable": 0})
        self.assertEqual(dq["exact_only_tokens"]["input_tokens"], 8)
        self.assertEqual(dq["exact_only_tokens"]["output_tokens"], 675)
        self.assertEqual(dq["exact_only_tokens"]["total_tokens"], 683)
        self.assertEqual(dq["exact_only_tokens"]["cache_tokens"], 19509)

    def test_mixed_local_and_claude_exact_savings_and_ratio(self) -> None:
        self._seal_claude_exact()
        self._seal_local_exact()
        body = self._get_project_usage()

        self.assertEqual(body["record_count"], 2)
        self.assertIn("claude", body["breakdown"]["by_harness"])
        self.assertIn("opencode", body["breakdown"]["by_harness"])

        # Local Qwen4-35B-A3B: (5M*60k + 1M*360k)/1M = 660_000 microunits.
        # Cloud claude-opus-5-5: 17_434 microunits.
        expected_local = 660_000
        expected_cloud = 17_434
        expected_ratio = round(expected_local / (expected_local + expected_cloud), 6)

        savings = body["savings"]
        self.assertIs(savings["estimated"], True)
        self.assertEqual(savings["currency"], "USD")
        self.assertEqual(savings["price_version"], "openrouter-2026-12-18")
        self.assertEqual(savings["cloud_records"], 1)
        self.assertEqual(savings["local_records"], 1)
        self.assertEqual(savings["estimated_cloud_cost_microunits"], expected_cloud)
        self.assertEqual(savings["avoided_cloud_cost_microunits"], expected_local)
        self.assertEqual(savings["estimated_saved_ratio"], expected_ratio)

        exact_savings = body["estimates"]["exact_savings"]
        self.assertIs(exact_savings["estimated"], True)
        self.assertEqual(exact_savings["currency"], "USD")
        self.assertEqual(exact_savings["price_version"], "openrouter-2026-12-18")
        self.assertEqual(exact_savings["estimated_cloud_cost_microunits"], expected_cloud)
        self.assertEqual(exact_savings["avoided_cloud_cost_microunits"], expected_local)
        self.assertEqual(exact_savings["estimated_saved_ratio"], expected_ratio)
        self.assertEqual(exact_savings["excluded_unavailable_records"], 0)

    def test_claude_unavailable_keeps_strict_partial_and_exact_estimates_separate(self) -> None:
        self._seal_claude_exact()
        self._seal_local_exact()
        _, unavail_attempt = self._seal_claude_unavailable()
        body = self._get_project_usage()

        self.assertEqual(body["record_count"], 3)
        unavail_items = [
            item for item in body["items"]
            if item["attempt_id"] == unavail_attempt.id
        ]
        self.assertEqual(len(unavail_items), 1)
        unavail = unavail_items[0]
        self.assertEqual(unavail["precision"], "unavailable")
        self.assertEqual(unavail["harness"], "claude")
        self.assertEqual(unavail["provider"], "anthropic")
        self.assertEqual(unavail["model"], "claude-opus-5-5")
        self.assertEqual(unavail["locality"], "cloud")
        self.assertIsNone(unavail["quantities"]["input_tokens"]["value"])
        self.assertIsNone(unavail["quantities"]["output_tokens"]["value"])
        self.assertIsNone(unavail["quantities"]["total_tokens"]["value"])
        self.assertIsNone(unavail["quantities"]["cache_tokens"]["value"])

        # Strict totals degrade to partial (NULL strict_total, never treating NULL as 0).
        for dim in ("input_tokens", "output_tokens", "total_tokens", "cache_tokens"):
            info = body["totals"]["dimensions"][dim]
            self.assertEqual(info["completeness"], "partial")
            self.assertIsNone(info["strict_total"])
            self.assertEqual(info["unknown_count"], 1)

        # Strict savings refuses to mix unavailable cloud records; exact-only estimates still report.
        savings = body["savings"]
        self.assertIsNone(savings["estimated_cloud_cost_microunits"])
        self.assertIsNone(savings["estimated_saved_ratio"])

        cloud_est = body["estimates"]["exact_cloud_cost"]
        self.assertIs(cloud_est["estimated"], True)
        self.assertEqual(cloud_est["cost_microunits"], 17_434)
        self.assertEqual(cloud_est["excluded_unavailable_cloud_records"], 1)

        exact_savings = body["estimates"]["exact_savings"]
        self.assertIs(exact_savings["estimated"], True)
        self.assertEqual(exact_savings["estimated_cloud_cost_microunits"], 17_434)
        self.assertEqual(exact_savings["avoided_cloud_cost_microunits"], 660_000)
        self.assertEqual(
            exact_savings["estimated_saved_ratio"],
            round(660_000 / (660_000 + 17_434), 6),
        )
        self.assertEqual(exact_savings["excluded_unavailable_records"], 1)

        dq = body["data_quality"]
        self.assertEqual(dq["counts"], {"exact": 2, "estimated": 0, "unavailable": 1})
        self.assertEqual(dq["unavailable_breakdown"]["total"], 1)
        self.assertEqual(dq["unavailable_breakdown"]["missing_model_usage"], 1)
        self.assertEqual(dq["unavailable_breakdown"]["by_reason"], {"ledger_missing": 1})
        self.assertEqual(dq["exact_only_tokens"]["records"], 2)
        self.assertEqual(dq["exact_only_tokens"]["input_tokens"], 5_000_008)
        self.assertEqual(dq["exact_only_tokens"]["output_tokens"], 1_000_675)
        self.assertEqual(dq["exact_only_tokens"]["total_tokens"], 6_000_683)
        self.assertEqual(dq["exact_only_tokens"]["cache_tokens"], 19509)

    def test_collector_to_api_end_to_end_claude_exact_usage(self) -> None:
        """L1: Real collect_terminal_usage -> SQLite -> QueryService -> HTTP API."""
        claude_root = Path(self.tmp.name).resolve() / "claude_projects"
        project_dir = claude_root / claude_fixtures.PROJECT
        project_dir.mkdir(parents=True)
        os.chmod(claude_root, 0o700)
        os.chmod(project_dir, 0o700)
        rollout_path = project_dir / f"{claude_fixtures.SESSION}.jsonl"
        entries = json.loads(json.dumps(claude_fixtures._session_21353()))
        base = datetime(2026, 12, 21, 12, 1, 0, tzinfo=timezone.utc)
        for idx, row in enumerate(entries):
            if row.get("type") == "assistant" or (row.get("type") == "user" and "cwd" in row):
                row["cwd"] = str(self.repo)
            if "timestamp" in row:
                row["timestamp"] = (base + timedelta(seconds=idx)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        raw = b"".join(
            json.dumps(item, separators=(",", ":")).encode("utf-8") + b"\n"
            for item in entries
        )
        rollout_path.write_bytes(raw)
        os.chmod(rollout_path, 0o600)

        task, attempt = self._create_attempt("claude-e2e-collector-api")
        state = {
            "team_id": "team-claude-e2e",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude-e2e"},
            "created_at": 1,
            "members": {
                "dev": {
                    "name": "dev", "role": "developer",
                    "responsibility": "usage", "kind": "claude",
                    "task": "claude e2e", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term", "agent_session": None,
                    "agent_args": ["--model", "claude-opus-5-5"],
                    "phase": "start_requested",
                    "live_state": None, "task_id": task.id,
                    "attempt_id": attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id),
            "claude-e2e", ttl_seconds=600, clock=self.clock)
        claim = dict(
            team_id="team-claude-e2e", member="dev",
            task_id=task.id, attempt_id=attempt.id,
            lease=lease, clock=self.clock)
        start = runtime_adapter.stage_claim(
            self.conn, stage="agent.start",
            payload={"argv": ["agent", "start", "dev", "--kind", "claude",
                              "--pane", "pane", "--", "--model",
                              "claude-opus-5-5"]},
            **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(
            self.conn, start.id, lease=lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt",
            payload={"wait": False, "timeout_ms": 30000}, **claim)
        runtime_adapter.record_prompt_delivery(
            self.conn, prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(
            self.conn, prompt.id, lease=lease,
            evidence={**coords, "transport": "submitted", "agent_session": None},
            clock=self.clock)
        outcome = runtime_adapter.record_worker_native(
            self.conn, self.project.id, attempt_id=attempt.id,
            command_id=prompt.id,
            agent={
                **coords, "name": "dev", "agent": "claude",
                "agent_session": {
                    "agent": "claude", "kind": "id",
                    "value": claude_fixtures.SESSION,
                    "source": "herdr:claude",
                },
            },
            outcome="verified", lease=lease, clock=self.clock)
        self.assertEqual(outcome, "verified")
        self.clock.advance(600)
        domain.transition_attempt(
            self.conn, attempt.id, "finish", clock=self.clock)

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=Path(self.tmp.name).resolve() / "codex-unused",
                clock=self.clock)

        fin_payload = json.loads(final.payload_json)
        self.assertEqual(fin_payload["status"], "exact")
        self.assertEqual(fin_payload["reason_code"], "collected")

        body = self._get_project_usage()
        self.assertEqual(body["record_count"], 1)
        item, = body["items"]
        self.assertEqual(item["attempt_id"], attempt.id)
        self.assertEqual(item["harness"], "claude")
        self.assertEqual(item["provider"], "anthropic")
        self.assertEqual(item["model"], "claude-opus-5-5")
        self.assertEqual(item["locality"], "cloud")
        self.assertEqual(item["precision"], "exact")
        self.assertEqual(item["quantities"]["input_tokens"]["value"], 8)
        self.assertEqual(item["quantities"]["output_tokens"]["value"], 675)
        self.assertEqual(item["quantities"]["total_tokens"]["value"], 683)
        self.assertEqual(item["quantities"]["cache_tokens"]["value"], 19509)
        self.assertEqual(item["quantities"]["response_count"]["value"], 3)
        self.assertIsNone(item["quantities"]["cost_microunits"]["value"])

        cloud_est = body["estimates"]["exact_cloud_cost"]
        self.assertIs(cloud_est["estimated"], True)
        self.assertEqual(cloud_est["currency"], "USD")
        self.assertEqual(cloud_est["price_version"], "openrouter-2026-12-18")
        self.assertEqual(cloud_est["cost_microunits"], 17_434)
        self.assertEqual(cloud_est["exact_cloud_records"], 1)
        self.assertEqual(cloud_est["priced_records"], 1)
        self.assertEqual(
            body["data_quality"]["counts"],
            {"exact": 1, "estimated": 0, "unavailable": 0},
        )

        # M1: None of usage/task-usage/events APIs leak the rollout filesystem path.
        auth = {"Authorization": f"Bearer {self.token}"}
        task_usage = self.client.get(
            f"/api/v1/tasks/{task.id}/usage", headers=auth)
        self.assertEqual(task_usage.status_code, 200, task_usage.text)
        events_list = self.client.get(
            f"/api/v1/events?project_id={self.project.id}", headers=auth)
        self.assertEqual(events_list.status_code, 200, events_list.text)
        binding_evt = self.client.get(
            f"/api/v1/events/{fin_payload['binding_event_id']}", headers=auth)
        self.assertEqual(binding_evt.status_code, 200, binding_evt.text)
        for text in (
            json.dumps(body), task_usage.text, events_list.text, binding_evt.text,
        ):
            self.assertNotIn(str(claude_root), text)
            self.assertNotIn(str(rollout_path), text)
        self.assertEqual(
            binding_evt.json()["payload"]["ledger_ref"]["path"],
            f"claude-session://{claude_fixtures.SESSION}",
        )

    def test_m1_legacy_claude_session_binding_path_redacted_on_query_without_mutating_db(self) -> None:
        task, attempt = self._create_attempt("legacy-claude-binding-privacy")
        legacy_path = (
            "/Users/alice_private/.claude/projects/"
            "-Users-alice_private-secret-repo/"
            f"{claude_fixtures.SESSION}.jsonl"
        )
        digest = "e" * 64
        evt = harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=attempt.id,
            native_session_id=claude_fixtures.SESSION,
            ledger_path=legacy_path, ledger_digest=digest,
            harness="claude", clock=self.clock,
        )
        # Also create a codex binding to ensure non-Claude bindings stay intact.
        task_codex, attempt_codex = self._create_attempt("codex-binding-unchanged")
        codex_path = "/Users/codex_user/.codex/sessions/2026/12/21/rollout-1.jsonl"
        codex_evt = harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=attempt_codex.id,
            native_session_id=claude_fixtures.OTHER_SESSION,
            ledger_path=codex_path, ledger_digest="f" * 64,
            harness="codex", clock=self.clock,
        )

        # QueryService DTO redacts legacy Claude path.
        single = self.service.get_event(evt.event_id)
        self.assertEqual(
            single["payload"]["ledger_ref"]["path"],
            f"claude-session://{claude_fixtures.SESSION}",
        )
        self.assertEqual(single["payload"]["ledger_ref"]["digest"], digest)
        self.assertNotIn("alice_private", json.dumps(single))

        # HTTP Event API list and single endpoints also redact legacy Claude path.
        auth = {"Authorization": f"Bearer {self.token}"}
        res_single = self.client.get(f"/api/v1/events/{evt.event_id}", headers=auth)
        self.assertEqual(res_single.status_code, 200, res_single.text)
        self.assertNotIn("alice_private", res_single.text)
        self.assertEqual(
            res_single.json()["payload"]["ledger_ref"]["path"],
            f"claude-session://{claude_fixtures.SESSION}",
        )
        res_list = self.client.get(
            f"/api/v1/events?project_id={self.project.id}&kind=usage.session_binding",
            headers=auth,
        )
        self.assertEqual(res_list.status_code, 200, res_list.text)
        self.assertNotIn("alice_private", res_list.text)

        # Codex binding is unchanged.
        codex_dto = self.service.get_event(codex_evt.event_id)
        self.assertEqual(codex_dto["payload"]["ledger_ref"]["path"], codex_path)

        # Underlying append-only SQLite event was NOT mutated.
        raw_db = self.conn.execute(
            "SELECT payload_json FROM events WHERE event_id=?",
            (evt.event_id,),
        ).fetchone()[0]
        self.assertEqual(json.loads(raw_db)["ledger_ref"]["path"], legacy_path)


if __name__ == "__main__":
    unittest.main()
