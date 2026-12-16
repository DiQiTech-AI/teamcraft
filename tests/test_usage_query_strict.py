"""Regression coverage for strict usage records on the query surfaces."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from teamcraft import domain, events, experiment, scheduler, storage, usage
from teamcraft.api import create_app
from teamcraft.api.errors import CONFLICT
from teamcraft.api.query import _project_usage_view, _task_usage_view
from teamcraft.errors import ConflictError
from teamcraft.query import QueryService


class _Clock:
    def now(self):
        return datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


class StrictUsageQueryTests(unittest.TestCase):
    """A self-report can never inflate an Attempt sealed by its ledger."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-usage-query-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db = root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = _Clock()
        self.project = domain.create_project(
            self.conn, "usage-query", str(root), clock=self.clock)
        task = domain.create_task(self.conn, self.project.id, "measure", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        self.task = task
        self.attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        self._record_sealed_ledger_and_advisory_report()
        self.service = QueryService(self.db)

    def _record_sealed_ledger_and_advisory_report(self):
        stamp = self.clock.now().isoformat()
        ledger = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness="codex", model="astra", locality="local",
            input_tokens=18, output_tokens=7, total_tokens=25,
            task_id=self.task.id, attempt_id=self.attempt.id, recorded_at=stamp)
        usage.record_usage(self.conn, self.project.id, ledger)
        binding_id = "binding-" + self.attempt.id
        digest = "a" * 64
        binding = {
            "attempt_id": self.attempt.id, "native_session_id": "session-1",
            "harness": "codex", "ledger_ref": {"digest": digest},
        }
        events.append_event(
            self.conn, "usage.session_binding", project_id=self.project.id,
            task_id=self.task.id, attempt_id=self.attempt.id, event_id=binding_id,
            payload_json=json.dumps(binding), clock=self.clock)
        marker = {
            "attempt_id": self.attempt.id, "binding_event_id": binding_id,
            "native_session_id": "session-1", "harness": "codex",
            "ledger_digest": digest, "usage_id": ledger.usage_id, "status": "exact",
        }
        events.append_event(
            self.conn, "usage.collection_finalized", project_id=self.project.id,
            task_id=self.task.id, attempt_id=self.attempt.id,
            event_id="final-" + self.attempt.id, payload_json=json.dumps(marker),
            clock=self.clock)
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact",
            harness="codex", model="astra", locality="local",
            input_tokens=900, output_tokens=100, total_tokens=1000,
            task_id=self.task.id, attempt_id=self.attempt.id, recorded_at=stamp))

    def test_query_and_api_views_use_the_strict_attempt_projection(self):
        strict = usage.strict_task_records(self.conn, self.project.id, self.task.id)
        self.assertEqual([row.total_tokens for row in strict], [25])
        self.assertEqual(usage.task_token_usage(
            self.conn, self.project.id, self.task.id).total_tokens, 25)
        self.assertEqual(scheduler._durable_token_usage(
            self.conn, self.project.id, self.task.id).total_tokens, 25)
        all_records = usage.list_usage(self.conn, self.project.id)
        plan = experiment.ExperimentPlan(
            title="strict usage", pinned_at=self.clock.now().isoformat(),
            acceptance=experiment.AcceptanceRules("v1", ("tests",), "a" * 64),
            tasks=(experiment.PinnedTask(
                self.task.id, acceptance_digest="a" * 64, difficulty="low"),),
            arms=tuple(experiment.ArmSpec(
                arm=arm, harness="codex", providers=("openai",), models=("astra",))
                for arm in ("cloud_only", "mixed")))
        observation = experiment.TaskObservation(
            arm="mixed", task_id=self.task.id, data_origin="synthetic",
            outcome="verified", evidence_ref="fixture:strict-usage",
            observed_at=self.clock.now().isoformat(),
            attempts=(experiment.AttemptEvidence(
                self.attempt.id, "succeeded", locality="local"),),
            usage_ids=tuple(row.usage_id for row in all_records),
            synthetic_note="strict query regression", elapsed_ms=1,
            intervention_count=0, recovery_count=0)
        summary = experiment._summarize_arm(
            self.conn, self.project.id, plan, "mixed", [observation])
        self.assertEqual(
            summary.usage_totals.dimension("total_tokens").strict_total, 25)

        project = self.service.get_project_usage(self.project.id)
        task = self.service.get_task_usage(self.task.id)
        project_api = _project_usage_view(
            self.service, self.project.id, role=None, locality=None, precision=None,
            since=None, until=None, limit=None, offset=None)
        task_api = _task_usage_view(
            self.service, self.task.id, role=None, locality=None, precision=None,
            since=None, until=None)

        for view in (project, task, project_api, task_api):
            self.assertEqual(view["record_count"], 1)
            self.assertEqual(view["totals"]["dimensions"]["total_tokens"]["known_sum"], 25)
            self.assertNotIn(1000, self._numbers(view))
            self.assertNotIn(1025, self._numbers(view))
            self.assertEqual(
                view["items"][0]["quantities"]["total_tokens"]["value"], 25)
        for view in (project_api, task_api):
            self.assertEqual(
                view["breakdown"]["by_harness"]["codex"]
                ["dimensions"]["total_tokens"]["known_sum"], 25)
            self.assertEqual(
                view["breakdown"]["by_model"]["astra"]
                ["dimensions"]["total_tokens"]["known_sum"], 25)
            self.assertEqual(
                view["breakdown"]["by_harness_model"]["codex / astra"]
                ["dimensions"]["total_tokens"]["known_sum"], 25)
            self.assertEqual(view["savings"]["local_tokens"]["known_sum"], 25)

    @staticmethod
    def _numbers(value):
        if isinstance(value, dict):
            return [number for child in value.values()
                    for number in StrictUsageQueryTests._numbers(child)]
        if isinstance(value, list):
            return [number for child in value
                    for number in StrictUsageQueryTests._numbers(child)]
        return [value] if isinstance(value, int) and not isinstance(value, bool) else []

    def test_reservation_without_ledger_is_unknown_even_without_report(self):
        task = domain.create_task(self.conn, self.project.id, "cloud", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        for kind in ("scheduler.cloud_reserved", "usage.collection_requested"):
            events.append_event(self.conn, kind, project_id=self.project.id,
                                task_id=task.id, attempt_id=attempt.id, clock=self.clock)
        filters = dict(role="worker", locality="cloud", precision="unavailable",
                       since=None, until=None)
        for with_report in (False, True):
            if with_report:
                usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
                    role="worker", source="worker_report", precision="exact",
                    locality="local", total_tokens=1000, task_id=task.id,
                    attempt_id=attempt.id, recorded_at=self.clock.now().isoformat()))
            self.assertEqual(self.service.get_task_usage(task.id, precision="exact")["items"], [])
            for view in (_task_usage_view(self.service, task.id, **filters),
                         _project_usage_view(self.service, self.project.id,
                                             limit=None, offset=None, **filters)):
                self.assertEqual(view["record_count"], 1)
                item, = view["items"]
                self.assertEqual(item["attempt_id"], attempt.id)
                self.assertIsNone(item["quantities"]["total_tokens"]["value"])
                self.assertIsNone(item["event_id"])
                tokens = view["totals"]["dimensions"]["total_tokens"]
                self.assertEqual(tokens["completeness"], "unavailable")
                self.assertIsNone(tokens["known_sum"])
                self.assertIsNone(view["savings"]["cloud_tokens"]["known_sum"])

    def test_independent_verifier_pagination_and_corrupt_scan(self):
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="verifier", source="verification_run", precision="exact",
            locality="local", total_tokens=6, task_id=self.task.id,
            attempt_id=self.attempt.id, recorded_at="2026-12-17T12:00:00+00:00"))
        events.append_event(self.conn, usage.USAGE_EVENT, project_id=self.project.id,
                            payload_json="{}", clock=self.clock)
        filters = dict(role=None, locality="local", precision="exact",
                       since="2026-12-16T00:00:00+00:00", until=None)
        page = _project_usage_view(self.service, self.project.id, limit=1, offset=1, **filters)
        self.assertEqual(page["record_count"], 2)
        self.assertEqual(page["corrupt_records"], 1)
        self.assertEqual([item["role"] for item in page["items"]], ["verifier"])
        self.assertEqual(page["savings"]["local_tokens"]["known_sum"], 31)
        self.assertEqual(page["totals"]["dimensions"]["total_tokens"]["known_sum"], 31)
        filters.update(role="verifier", since="2026-12-17T00:00:00+00:00",
                       until="2026-12-18T00:00:00+00:00")
        task = _task_usage_view(self.service, self.task.id, **filters)
        self.assertEqual(task["corrupt_records"], 1)
        self.assertEqual(task["record_count"], 1)
        self.assertEqual(task["savings"]["local_tokens"]["known_sum"], 6)

    def test_malformed_terminal_evidence_is_clean_409(self):
        task = domain.create_task(
            self.conn, self.project.id, "corrupt-evidence", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        # A collection_finalized marker whose payload is not JSON: the strict
        # projection must fail closed at the service layer.
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO events (event_id, kind, project_id, task_id,"
                " attempt_id, payload_json, occurred_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("event-malformed-final", "usage.collection_finalized",
                 self.project.id, task.id, attempt.id, "not json",
                 self.clock.now().isoformat()))
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)

        # The same failure through the real FastAPI surface is a clean typed
        # 409 — never a 500, and the body never echoes the exception or path.
        app = create_app(query_service=self.service)
        client = TestClient(app)
        token = app.state.token_store.ensure()
        response = client.get(
            f"/api/v1/tasks/{task.id}/usage",
            headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotEqual(response.status_code, 500)
        body = response.json()
        self.assertEqual(set(body.keys()),
                         {"code", "message", "details", "request_id"})
        self.assertEqual(body["code"], CONFLICT)
        self.assertNotIn("malformed", body["message"])
        self.assertNotIn("usage evidence", response.text)
        self.assertNotIn(str(self.db), response.text)

    def test_corrupt_sealed_record_degrades_to_unavailable(self):
        # An authoritative sealed ledger whose stored payload no longer
        # verifies (digest mismatch) is withheld by the lenient scan. The
        # strict projection must then emit an unavailable
        # harness_session_ledger placeholder — never fall back to the 1000
        # token worker self-report for the same Attempt.
        task = domain.create_task(
            self.conn, self.project.id, "corrupt-sealed", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        stamp = self.clock.now().isoformat()
        sealed = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness="codex", model="astra", locality="local",
            input_tokens=18, output_tokens=7, total_tokens=25,
            task_id=task.id, attempt_id=attempt.id, recorded_at=stamp)
        # Corrupt the sealed ledger's stored event: valid facts, tampered
        # digest — ``list_usage_lenient`` decodes it to None and withholds it.
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO events (event_id, kind, project_id, task_id,"
                " attempt_id, payload_json, occurred_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("evt-usage-" + sealed.record_digest[:40], usage.USAGE_EVENT,
                 self.project.id, task.id, attempt.id,
                 json.dumps({"schema_version": 1, "usage_id": sealed.usage_id,
                             "record": sealed.payload(),
                             "record_digest": "e" * 64}),
                 stamp))
        binding_id = "binding-" + attempt.id
        digest = "a" * 64
        binding = {
            "attempt_id": attempt.id, "native_session_id": "session-1",
            "harness": "codex", "ledger_ref": {"digest": digest},
        }
        events.append_event(
            self.conn, "usage.session_binding", project_id=self.project.id,
            task_id=task.id, attempt_id=attempt.id, event_id=binding_id,
            payload_json=json.dumps(binding), clock=self.clock)
        marker = {
            "attempt_id": attempt.id, "binding_event_id": binding_id,
            "native_session_id": "session-1", "harness": "codex",
            "ledger_digest": digest, "usage_id": sealed.usage_id, "status": "exact",
        }
        events.append_event(
            self.conn, "usage.collection_finalized", project_id=self.project.id,
            task_id=task.id, attempt_id=attempt.id,
            event_id="final-" + attempt.id, payload_json=json.dumps(marker),
            clock=self.clock)
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact",
            harness="codex", model="astra", locality="local",
            input_tokens=900, output_tokens=100, total_tokens=1000,
            task_id=task.id, attempt_id=attempt.id, recorded_at=stamp))

        task_view = self.service.get_task_usage(task.id)
        task_api = _task_usage_view(
            self.service, task.id, role=None, locality=None, precision=None,
            since=None, until=None)
        for view in (task_view, task_api):
            self.assertGreater(view["corrupt_records"], 0)
            self.assertEqual(view["record_count"], 1)
            item, = view["items"]
            self.assertEqual(item["source"], "harness_session_ledger")
            self.assertEqual(item["precision"], "unavailable")
            self.assertIsNone(item["event_id"])
            self.assertIsNone(item["quantities"]["total_tokens"]["value"])
            self.assertNotIn(1000, self._numbers(view))
            self.assertNotIn(1025, self._numbers(view))

        # The project surface reports the withheld record and never serves
        # the self-report either.
        project = self.service.get_project_usage(self.project.id)
        self.assertGreater(project["corrupt_records"], 0)
        self.assertNotIn(1000, self._numbers(project))
        self.assertNotIn(1025, self._numbers(project))
        unavailable = [item for item in project["items"]
                       if item["source"] == "harness_session_ledger"
                       and item["precision"] == "unavailable"]
        self.assertEqual(len(unavailable), 1)
        self.assertIsNone(unavailable[0]["event_id"])
        self.assertIsNone(
            unavailable[0]["quantities"]["total_tokens"]["value"])
