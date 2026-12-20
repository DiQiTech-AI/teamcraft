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
from teamcraft.api.query import (
    _exact_savings_estimate_dto,
    _project_usage_view,
    _task_usage_view,
    _usage_savings_dto,
)
from teamcraft.errors import ConflictError
from teamcraft.query import QueryService


class _Clock:
    def now(self):
        return datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


class SavingsRatioTests(unittest.TestCase):
    def test_estimates_require_complete_sides_and_comparable_costs(self):
        prices = {
            model: usage.PriceSnapshot(
                model=model, currency=model, price_version="v1",
                rates=dict.fromkeys(("input", "output", "cache"), 1_000_000),
                source="provider_pricing_page",
                observed_at="2026-11-30T00:00:00+00:00")
            for model in ("USD", "EUR")
        }

        def row(side, model="USD", tokens=1):
            return usage.UsageRecord(
                role="worker", source="usage_api", precision="exact",
                locality=side, model=model, input_tokens=tokens,
                output_tokens=0, cache_tokens=0, total_tokens=tokens,
                recorded_at="2026-12-01T09:00:00+00:00")

        local, cloud = row("local"), row("cloud")
        euro = row("cloud", "EUR")
        for records, cost, reason in (
            ([local, cloud, row("cloud", tokens=None)], None, "cloud record(s) missing token"),
            ([local, cloud, row("cloud", "unknown")], None, "no PriceSnapshot for cloud"),
            ([row("local", "unknown"), cloud], 1, "no PriceSnapshot for local"),
            ([local, euro], 1, "multiple currencies"),
            ([local, cloud, euro], None, "multiple currencies"),
            ([row("local", tokens=0), row("cloud", tokens=0)], 0, "zero combined"),
        ):
            with self.subTest(reason=reason, cost=cost):
                savings = _usage_savings_dto(records, prices, None)
                self.assertEqual(savings["estimated_cloud_cost_microunits"], cost)
                self.assertIsNone(savings["estimated_saved_ratio"])
                self.assertIn(reason, " ".join(savings["reasons"]))

    def test_exact_savings_excludes_unavailable_and_refuses_incomplete_exact(self):
        prices = {
            model: usage.PriceSnapshot(
                model=model, currency=model, price_version="v1",
                rates=dict.fromkeys(("input", "output", "cache"), 1_000_000),
                source="provider_pricing_page",
                observed_at="2026-11-30T00:00:00+00:00")
            for model in ("USD", "EUR")
        }

        def row(side, model="USD", tokens=1, precision="exact", partial=False):
            if partial:
                return usage.UsageRecord(
                    role="worker", source="usage_api", precision=precision,
                    locality=side, model=model, input_tokens=tokens,
                    output_tokens=None, cache_tokens=None, total_tokens=None,
                    recorded_at="2026-12-01T09:00:00+00:00")
            return usage.UsageRecord(
                role="worker", source="usage_api", precision=precision,
                locality=side, model=model, input_tokens=tokens,
                output_tokens=0 if tokens is not None else None,
                cache_tokens=0 if tokens is not None else None,
                total_tokens=tokens,
                recorded_at="2026-12-01T09:00:00+00:00")

        # Unavailable & estimated records keep strict savings NULL while
        # exact_savings computes ratio strictly over exact records.
        mixed = [
            row("local", tokens=2),
            row("local", tokens=None, precision="unavailable"),
            row("local", tokens=99, precision="estimated"),
            row("cloud", tokens=6),
            row("cloud", tokens=None, precision="unavailable"),
        ]
        strict = _usage_savings_dto(mixed, prices, None)
        self.assertIsNone(strict["avoided_cloud_cost_microunits"])
        self.assertIsNone(strict["estimated_cloud_cost_microunits"])
        self.assertIsNone(strict["estimated_saved_ratio"])

        exact_only = _exact_savings_estimate_dto(mixed, prices, None)
        self.assertEqual(exact_only["avoided_cloud_cost_microunits"], 2)
        self.assertEqual(exact_only["estimated_cloud_cost_microunits"], 6)
        self.assertEqual(exact_only["estimated_saved_ratio"], 0.25)
        self.assertIs(exact_only["estimated"], True)
        self.assertEqual(exact_only["currency"], "USD")
        self.assertEqual(exact_only["excluded_unavailable_records"], 2)
        self.assertEqual(exact_only["excluded_estimated_records"], 1)

        # Refusal cases on exact records: missing tokens, unpriced, currency
        # mismatch, and zero combined cost all keep estimated_saved_ratio NULL.
        for records, reason in (
            ([row("local"), row("cloud"), row("cloud", partial=True)],
             "exact cloud record(s) missing token"),
            ([row("local", "unknown"), row("cloud")],
             "no PriceSnapshot for exact local"),
            ([row("local", "USD"), row("cloud", "EUR")],
             "multiple currencies"),
            ([row("local", tokens=0), row("cloud", tokens=0)],
             "zero combined exact-only"),
        ):
            with self.subTest(reason=reason):
                res = _exact_savings_estimate_dto(records, prices, None)
                self.assertIsNone(res["estimated_saved_ratio"])
                self.assertIn(reason, " ".join(res["reasons"]))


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


class ExplicitCatalogLocalityTests(unittest.TestCase):
    """Locality fallback for records WITHOUT frozen evidence: a reserved
    cloud harness/provider pair classifies as ``cloud`` (the pair itself is
    the evidence and wins over any catalog), otherwise a UNIQUE explicit
    project route catalog entry classifies as its declared ``local``/
    ``cloud``.  Nothing else does (no model-name guessing, no overwrite of
    frozen evidence, silent degradation on any catalog problem).
    """

    LOCAL_ENTRY = {
        "harness": "opencode", "provider": "qwen4", "model": "Qwen4-35B-A3B",
        "locality": "local", "assurance": 2, "cost_rank": 0,
    }
    TOTAL = 6_901_922

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-catalog-")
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
            self.conn, "catalog-usage", str(self.repo), clock=self.clock)
        self.routes = self.repo / ".teamcraft" / "routes.json"
        self.service = QueryService(self.db)

    def write_routes(self, text: str) -> None:
        self.routes.parent.mkdir(parents=True, exist_ok=True)
        self.routes.write_text(text, encoding="utf-8")

    def seal_opencode_attempt(self, title: str, *, harness: str = "opencode",
                              provider: str = "qwen4",
                              model: str = "Qwen4-35B-A3B"):
        """One sealed ``<harness>/<provider>/<model>`` ledger record,
        locality NULL — exactly the manual-launch shape the locality
        fallback serves."""
        task = domain.create_task(self.conn, self.project.id, title,
                                  clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        stamp = self.clock.now().isoformat()
        ledger = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness=harness, provider=provider,
            model=model, locality=None,
            input_tokens=5_000_000, output_tokens=1_901_922,
            total_tokens=self.TOTAL, cache_tokens=0,
            task_id=task.id, attempt_id=attempt.id, recorded_at=stamp)
        usage.record_usage(self.conn, self.project.id, ledger)
        binding_id = "binding-" + attempt.id
        digest = "a" * 64
        binding = {"attempt_id": attempt.id,
                   "native_session_id": "ses_" + "b" * 26,
                   "harness": harness, "ledger_ref": {"digest": digest}}
        events.append_event(
            self.conn, "usage.session_binding", project_id=self.project.id,
            task_id=task.id, attempt_id=attempt.id, event_id=binding_id,
            payload_json=json.dumps(binding), clock=self.clock)
        marker = {"attempt_id": attempt.id, "binding_event_id": binding_id,
                  "native_session_id": "ses_" + "b" * 26,
                  "harness": harness, "ledger_digest": digest,
                  "usage_id": ledger.usage_id, "status": "exact"}
        events.append_event(
            self.conn, "usage.collection_finalized",
            project_id=self.project.id, task_id=task.id,
            attempt_id=attempt.id, event_id="final-" + attempt.id,
            payload_json=json.dumps(marker), clock=self.clock)
        return task, attempt, ledger

    def views(self, task_id: str):
        task_view = _task_usage_view(
            self.service, task_id, role=None, locality=None, precision=None,
            since=None, until=None)
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        return task_view, project_view

    def test_unique_local_entry_classifies_the_record_on_every_surface(self):
        self.write_routes(json.dumps([self.LOCAL_ENTRY]))
        task, _attempt, _ledger = self.seal_opencode_attempt("local-classified")

        # The strict projection (budget / scheduler / experiment seam).
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual([row.locality for row in strict], ["local"])
        self.assertEqual(usage.task_token_usage(
            self.conn, self.project.id, task.id).total_tokens, self.TOTAL)
        self.assertEqual(len(usage.strict_task_records(
            self.conn, self.project.id, task.id, locality="local")), 1)
        self.assertEqual(usage.strict_task_records(
            self.conn, self.project.id, task.id, locality="cloud"), ())

        # Task and project API views stay same-source: classified locality,
        # real local token data, and the explicit token-savings field.
        for view in self.views(task.id):
            self.assertEqual(
                [item["locality"] for item in view["items"]], ["local"])
            self.assertEqual(
                [item["locality_label"] for item in view["items"]],
                ["local"])
            savings = view["savings"]
            self.assertEqual(savings["local_records"], 1)
            self.assertEqual(savings["locality_unknown_records"], 0)
            self.assertEqual(
                savings["local_tokens"]["known_sum"], self.TOTAL)
            self.assertEqual(
                savings["local_tokens"]["strict_total"], self.TOTAL)
            self.assertEqual(
                savings["estimated_saved_tokens"], self.TOTAL)
            # No project PriceSnapshot is registered, but the BUILT-IN
            # default price catalog covers Qwen4-35B-A3B: the money becomes
            # an explicit estimate — 5_000_000*60_000 + 1_901_922*360_000,
            # ceiling -> 984_692 microunits (never exact, never a %).
            self.assertEqual(
                savings["avoided_cloud_cost_microunits"], 984_692)
            self.assertIs(savings["estimated"], True)
            self.assertEqual(savings["price_version"],
                             "openrouter-2026-12-18")
            self.assertEqual(savings["currency"], "USD")
            self.assertIsNone(savings["estimated_saved_ratio"])
            self.assertIn("no cloud usage", " ".join(savings["reasons"]))

        # The real HTTP surface serves the same facts (never a 500).
        app = create_app(query_service=self.service)
        client = TestClient(app)
        token = app.state.token_store.ensure()
        response = client.get(f"/api/v1/tasks/{task.id}/usage",
                              headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["locality"] for item in body["items"]],
                         ["local"])
        self.assertEqual(body["savings"]["local_records"], 1)
        self.assertEqual(body["savings"]["estimated_saved_tokens"], self.TOTAL)

    def test_unique_cloud_entry_classifies_the_record_as_cloud(self):
        # The catalog schema is closed (locality is local|cloud), so a UNIQUE
        # exact match may classify CLOUD too — an explicit declaration, never
        # an inference.
        self.write_routes(json.dumps([{**self.LOCAL_ENTRY,
                                       "locality": "cloud"}]))
        task, _attempt, _ledger = self.seal_opencode_attempt("cloud-classified")

        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual([row.locality for row in strict], ["cloud"])
        self.assertEqual(len(usage.strict_task_records(
            self.conn, self.project.id, task.id, locality="cloud")), 1)
        self.assertEqual(usage.strict_task_records(
            self.conn, self.project.id, task.id, locality="local"), ())

        for view in self.views(task.id):
            self.assertEqual(
                [item["locality"] for item in view["items"]], ["cloud"])
            self.assertEqual(
                [item["locality_label"] for item in view["items"]],
                ["cloud"])
            savings = view["savings"]
            self.assertEqual(savings["cloud_records"], 1)
            self.assertEqual(savings["local_records"], 0)
            self.assertEqual(savings["locality_unknown_records"], 0)
            # no local side -> no token savings, no money, never invented
            self.assertIsNone(savings["estimated_saved_tokens"])
            self.assertIsNone(savings["avoided_cloud_cost_microunits"])

    def test_reserved_cloud_pairs_classify_without_events_or_catalog(self):
        # codex/openai, claude/anthropic, opencode/deepseek are RESERVED
        # cloud pairs: with NO route catalog and NO route events, the pair
        # itself is the durable evidence — every record classifies as cloud
        # on every surface (no model-name guessing involved).
        self.assertFalse(self.routes.exists())
        reserved = (("codex", "openai", "gpt-6.3-astra"),
                    ("claude", "anthropic", "claude-sonnet-5.5"),
                    ("opencode", "deepseek", "deepseek-flash"))
        for harness, provider, model in reserved:
            with self.subTest(pair=harness + "/" + provider):
                task, _attempt, _ledger = self.seal_opencode_attempt(
                    f"reserved-{harness}-{provider}",
                    harness=harness, provider=provider, model=model)
                strict = usage.strict_task_records(
                    self.conn, self.project.id, task.id)
                self.assertEqual([row.locality for row in strict], ["cloud"])
                task_view = _task_usage_view(
                    self.service, task.id, role=None, locality=None,
                    precision=None, since=None, until=None)
                item, = task_view["items"]
                self.assertEqual(item["locality"], "cloud")
                self.assertEqual(item["locality_label"], "cloud")
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        self.assertEqual([item["locality"] for item in project_view["items"]],
                         ["cloud"] * len(reserved))
        self.assertEqual([item["locality_label"] for item in project_view["items"]],
                         ["cloud"] * len(reserved))
        savings = project_view["savings"]
        self.assertEqual(savings["cloud_records"], len(reserved))
        self.assertEqual(savings["local_records"], 0)
        self.assertEqual(savings["locality_unknown_records"], 0)

    def test_codex_and_claude_harnesses_always_classify_as_cloud(self):
        # Owner policy: every token from the codex / claude harnesses is a
        # cloud token, even when a provider spelling is not one of the
        # reserved pairs and no catalog/route evidence exists.
        cases = (
            ("codex", "custom-provider", "custom-codex-model"),
            ("claude", "custom-provider", "custom-claude-model"),
        )
        for harness, provider, model in cases:
            with self.subTest(harness=harness):
                task, _attempt, _ledger = self.seal_opencode_attempt(
                    f"harness-cloud-{harness}", harness=harness,
                    provider=provider, model=model)
                strict = usage.strict_task_records(
                    self.conn, self.project.id, task.id)
                self.assertEqual([row.locality for row in strict], ["cloud"])
                task_view = _task_usage_view(
                    self.service, task.id, role=None, locality=None,
                    precision=None, since=None, until=None)
                item, = task_view["items"]
                self.assertEqual(item["locality"], "cloud")
                self.assertEqual(item["locality_label"], "cloud")
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        self.assertEqual(len(project_view["items"]), len(cases))
        self.assertTrue(all(item["locality"] == "cloud"
                            for item in project_view["items"]))
        self.assertEqual(
            project_view["savings"]["cloud_records"], len(cases))
        self.assertEqual(
            project_view["savings"]["locality_unknown_records"], 0)

    def test_cloud_model_list_classifies_without_harness_or_pair_match(self):
        # A model in the explicit default cloud-model list is cloud even on
        # the opencode harness with an arbitrary provider and no catalog.
        cases = (
            ("custom", "gpt-6.3-astra"),
            ("custom", "gemini-3.8-flash"),
        )
        for provider, model in cases:
            with self.subTest(model=model):
                task, _attempt, _ledger = self.seal_opencode_attempt(
                    "cloud-list-" + model, provider=provider, model=model)
                strict = usage.strict_task_records(
                    self.conn, self.project.id, task.id)
                self.assertEqual([row.locality for row in strict], ["cloud"])
                task_view = _task_usage_view(
                    self.service, task.id, role=None, locality=None,
                    precision=None, since=None, until=None)
                item, = task_view["items"]
                self.assertEqual(item["locality"], "cloud")
                self.assertEqual(item["locality_label"], "cloud")

    def test_explicit_local_catalog_entry_wins_over_cloud_model_list(self):
        # A cloud-list model explicitly declared local by the project catalog
        # stays local (e.g. a self-hosted model that also exists in the cloud).
        self.write_routes(json.dumps([{
            "harness": "opencode", "provider": "custom",
            "model": "gemini-3.8-flash", "locality": "local",
            "assurance": 2, "cost_rank": 0}]))
        task, _attempt, _ledger = self.seal_opencode_attempt(
            "local-over-cloud-list", provider="custom",
            model="gemini-3.8-flash")
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual([row.locality for row in strict], ["local"])
        task_view = _task_usage_view(
            self.service, task.id, role=None, locality=None,
            precision=None, since=None, until=None)
        self.assertEqual(task_view["items"][0]["locality_label"], "local")

    def test_reserved_pair_wins_over_an_erroneous_local_catalog_entry(self):
        # The dispatch router refuses a local entry for a reserved pair; if a
        # catalog file still carries one, the fallback keeps the SAFE cloud
        # classification — a reserved pair is never a local route.
        self.write_routes(json.dumps([{
            "harness": "codex", "provider": "openai",
            "model": "gpt-6.3-astra", "locality": "local",
            "assurance": 1, "cost_rank": 0}]))
        task, _attempt, _ledger = self.seal_opencode_attempt(
            "reserved-vs-catalog", harness="codex", provider="openai",
            model="gpt-6.3-astra")
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual([row.locality for row in strict], ["cloud"])
        task_view = _task_usage_view(
            self.service, task.id, role=None, locality=None, precision=None,
            since=None, until=None)
        self.assertEqual([item["locality_label"] for item in task_view["items"]],
                         ["cloud"])

    def test_catalog_problems_keep_locality_unknown_and_never_error(self):
        # NOTE: an explicit CATALOG CLOUD entry is no longer a "problem" —
        # it classifies the record as cloud (see the dedicated tests below);
        # only ambiguity / malformed / missing evidence stays unknown.
        cases = {
            "bad_json": "[{oops",
            "bad_schema": json.dumps([{"harness": "opencode"}]),
            "no_match": json.dumps([{**self.LOCAL_ENTRY, "model": "other"}]),
            "multi_match": json.dumps([self.LOCAL_ENTRY, self.LOCAL_ENTRY]),
            "diff_provider": json.dumps([{**self.LOCAL_ENTRY,
                                          "provider": "other"}]),
            "diff_model": json.dumps([{**self.LOCAL_ENTRY,
                                       "model": "Other-Model"}]),
            "diff_harness": json.dumps([{**self.LOCAL_ENTRY,
                                         "harness": "claude"}]),
        }
        # A MISSING catalog is the first (default) case: never written.
        sealed_count = 0
        for name in ("missing",) + tuple(cases) + ("non_utf8",):
            with self.subTest(case=name):
                if name == "missing":
                    if self.routes.exists():
                        self.routes.unlink()
                elif name == "non_utf8":
                    self.routes.parent.mkdir(parents=True, exist_ok=True)
                    self.routes.write_bytes(b"\xff\xfe not utf-8")
                else:
                    self.write_routes(cases[name])
                task, _attempt, _ledger = self.seal_opencode_attempt(
                    "case-" + name)
                sealed_count += 1
                strict = usage.strict_task_records(
                    self.conn, self.project.id, task.id)
                self.assertIsNone(strict[0].locality)
                # The task view is exact per case; the project view stays
                # error-free with EVERY record unknown (never assumed local).
                task_view = _task_usage_view(
                    self.service, task.id, role=None, locality=None,
                    precision=None, since=None, until=None)
                self.assertIsNone(task_view["items"][0]["locality"])
                savings = task_view["savings"]
                self.assertEqual(savings["local_records"], 0)
                self.assertEqual(savings["locality_unknown_records"], 1)
                self.assertIsNone(savings["local_tokens"]["known_sum"])
                self.assertIsNone(savings["estimated_saved_tokens"])
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        self.assertEqual(len(project_view["items"]), sealed_count)
        self.assertTrue(all(item["locality"] is None
                            for item in project_view["items"]))
        self.assertEqual(
            project_view["savings"]["locality_unknown_records"], sealed_count)
        self.assertEqual(project_view["savings"]["local_records"], 0)

    def test_frozen_evidence_wins_and_cloud_is_never_downgraded(self):
        # Frozen route.decided LOCAL evidence survives even a broken catalog:
        # the fallback never touches evidence-backed locality.
        self.write_routes("[{oops")
        task, attempt, _ledger = self.seal_opencode_attempt("frozen-local")
        events.append_event(
            self.conn, "route.decided", project_id=self.project.id,
            task_id=task.id, attempt_id=attempt.id,
            payload_json=json.dumps({"attempt_id": attempt.id,
                                     "catalog_digest": "c" * 64,
                                     "locality": "local"}),
            clock=self.clock)
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual([row.locality for row in strict], ["local"])
        task_view = _task_usage_view(
            self.service, task.id, role=None, locality=None, precision=None,
            since=None, until=None)
        self.assertEqual([item["locality"] for item in task_view["items"]],
                         ["local"])

        # Frozen cloud evidence is NEVER downgraded by a local catalog entry.
        self.write_routes(json.dumps([self.LOCAL_ENTRY]))
        task2, attempt2, _ledger2 = self.seal_opencode_attempt("frozen-cloud")
        events.append_event(
            self.conn, "scheduler.cloud_reserved", project_id=self.project.id,
            task_id=task2.id, attempt_id=attempt2.id,
            payload_json=json.dumps({"attempt_id": attempt2.id}),
            clock=self.clock)
        strict2 = usage.strict_task_records(
            self.conn, self.project.id, task2.id)
        self.assertEqual([row.locality for row in strict2], ["cloud"])
        task_view2 = _task_usage_view(
            self.service, task2.id, role=None, locality=None, precision=None,
            since=None, until=None)
        self.assertEqual([item["locality"] for item in task_view2["items"]],
                         ["cloud"])
        savings2 = task_view2["savings"]
        self.assertEqual(savings2["cloud_records"], 1)
        self.assertEqual(savings2["local_records"], 0)
        self.assertIsNone(savings2["estimated_saved_tokens"])

        # Both surfaces agree across the whole project: the evidence-backed
        # local record and the evidence-backed cloud record coexist, and the
        # local catalog entry contributed NOTHING to either.
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        self.assertEqual(
            sorted(item["locality"] for item in project_view["items"]),
            ["cloud", "local"])
        self.assertEqual(project_view["savings"]["local_records"], 1)
        self.assertEqual(project_view["savings"]["cloud_records"], 1)
        self.assertEqual(project_view["savings"]["locality_unknown_records"], 0)
        self.assertEqual(
            project_view["savings"]["estimated_saved_tokens"], self.TOTAL)


class UnavailableAttemptMetadataTests(unittest.TestCase):
    """Unavailable Attempts keep safe harness/model/locality metadata."""

    def test_unavailable_codex_attempt_is_grouped_as_cloud_model(self):
        with tempfile.TemporaryDirectory(prefix="tc-usage-meta-") as tmp:
            root = Path(tmp)
            db = root / "teamcraft.db"
            storage.migrate_to_head(db)
            conn = storage.connect(db)
            self.addCleanup(conn.close)
            clock = _Clock()
            project = domain.create_project(
                conn, "meta", str(root), clock=clock)
            task = domain.create_task(
                conn, project.id, "meta", clock=clock)
            task = domain.apply_task_event(
                conn, task.id, "dependencies_satisfied",
                expected_version=task.version, clock=clock)
            attempt = domain.create_attempt(
                conn, task.id, expected_version=task.version, clock=clock)
            with storage.transaction(conn):
                conn.execute(
                    "INSERT INTO members (name, role, responsibility, kind, task,"
                    " cwd, agent_args_json, phase, task_id, attempt_id,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("dev_codex", "developer", "", "codex", "meta",
                     str(root), '["-m", "gpt-6.3-astra", "--no-daemon"]',
                     "completed", task.id, attempt.id, 1, 1))
            for kind, payload in (
                ("usage.collection_requested", {
                    "schema_version": 1, "attempt_id": attempt.id,
                    "status": attempt.status, "finished_at": attempt.finished_at,
                }),
                ("usage.collection_finalized", {
                    "schema_version": 1, "attempt_id": attempt.id,
                    "harness": "codex", "native_session_id": None,
                    "status": "unavailable", "reason_code": "identity_missing",
                    "binding_event_id": None, "ledger_digest": None,
                    "usage_id": None,
                }),
            ):
                events.append_event(
                    conn, kind, project_id=project.id, task_id=task.id,
                    attempt_id=attempt.id, payload_json=json.dumps(payload),
                    clock=clock)
            strict = usage.strict_task_records(conn, project.id, task.id)
            self.assertEqual(len(strict), 1)
            record = strict[0]
            self.assertEqual(record.precision, "unavailable")
            self.assertEqual(record.harness, "codex")
            self.assertEqual(record.provider, "openai")
            self.assertEqual(record.model, "gpt-6.3-astra")
            self.assertEqual(record.locality, "cloud")
            self.assertIsNone(record.total_tokens)
            view = _task_usage_view(
                QueryService(db), task.id, role=None, locality=None,
                precision=None, since=None, until=None)
            item, = view["items"]
            self.assertEqual(
                (item["harness"], item["provider"], item["model"],
                 item["locality_label"], item["precision"]),
                ("codex", "openai", "gpt-6.3-astra", "cloud", "unavailable"))
            self.assertIn("codex", view["breakdown"]["by_harness"])
            self.assertIn("gpt-6.3-astra", view["breakdown"]["by_model"])
            self.assertEqual(view["savings"]["cloud_records"], 1)
            self.assertEqual(view["savings"]["local_records"], 0)
            self.assertIsNone(view["savings"]["cloud_tokens"]["known_sum"])
            self.assertIs(item["non_model"], False)
            self.assertEqual(item["unavailable_reason"], "identity_missing")
            self.assertEqual(
                view["data_quality"]["unavailable_breakdown"]["by_reason"],
                {"identity_missing": 1})

    def test_governance_reasons_non_model_separation_and_exact_cloud_estimate(self):
        with tempfile.TemporaryDirectory(prefix="tc-usage-gov-") as tmp:
            root = Path(tmp)
            db = root / "teamcraft.db"
            storage.migrate_to_head(db)
            conn = storage.connect(db)
            self.addCleanup(conn.close)
            clock = _Clock()
            stamp = clock.now().isoformat()
            project = domain.create_project(
                conn, "gov", str(root), clock=clock)

            def new_attempt(title: str, member_name: str, kind: str,
                            args_json: str) -> tuple[domain.Task, domain.Attempt]:
                task = domain.create_task(conn, project.id, title, clock=clock)
                task = domain.apply_task_event(
                    conn, task.id, "dependencies_satisfied",
                    expected_version=task.version, clock=clock)
                attempt = domain.create_attempt(
                    conn, task.id, expected_version=task.version, clock=clock)
                with storage.transaction(conn):
                    conn.execute(
                        "INSERT INTO members (name, role, responsibility, kind,"
                        " task, cwd, agent_args_json, phase, task_id, attempt_id,"
                        " created_at, updated_at) VALUES"
                        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (member_name, "developer", "", kind, title, str(root),
                         args_json, "completed", task.id, attempt.id, 1, 1))
                return task, attempt

            # 1. Exact agy cloud attempt (priced by default catalog).
            t_exact, a_exact = new_attempt(
                "exact-agy", "dev_agy_ok", "agy", '["-m", "gemini-4-neon-high"]')
            exact_rec = usage.UsageRecord(
                role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
                precision="exact", harness="agy", provider="google",
                model="gemini-4-neon-high", locality="cloud",
                input_tokens=100_000, output_tokens=20_000,
                cache_tokens=400_000, total_tokens=120_000,
                task_id=t_exact.id, attempt_id=a_exact.id, recorded_at=stamp)
            usage.record_usage(conn, project.id, exact_rec)
            bind_id = "binding-" + a_exact.id
            digest = "b" * 64
            events.append_event(
                conn, "usage.session_binding", project_id=project.id,
                task_id=t_exact.id, attempt_id=a_exact.id, event_id=bind_id,
                payload_json=json.dumps({
                    "attempt_id": a_exact.id, "native_session_id": "agy-1",
                    "harness": "agy", "ledger_ref": {"digest": digest},
                }), clock=clock)
            events.append_event(
                conn, "usage.collection_finalized", project_id=project.id,
                task_id=t_exact.id, attempt_id=a_exact.id,
                event_id="final-" + a_exact.id,
                payload_json=json.dumps({
                    "attempt_id": a_exact.id, "binding_event_id": bind_id,
                    "native_session_id": "agy-1", "harness": "agy",
                    "ledger_digest": digest, "usage_id": exact_rec.usage_id,
                    "status": "exact",
                }), clock=clock)

            # 2-5. Unavailable model attempts with distinct durable reasons.
            unavailable_specs = (
                ("legacy-codex", "dev_codex", "codex",
                 '["-m", "gpt-6.3-astra"]', "identity_missing"),
                ("ambig-agy", "dev_agy_ambig", "agy",
                 '["-m", "gemini-4-neon-high"]', "ambiguous_session"),
                ("bad-opencode", "dev_oc_bad", "opencode",
                 '["-m", "qwen4/Qwen4-35B-A3B"]', "ledger_invalid"),
                ("reader-agy", "dev_agy_reader", "agy",
                 '["-m", "gemini-4-neon-high"]', "reader_unavailable"),
            )
            ambig_task = None
            for title, member, kind, args_json, reason in unavailable_specs:
                task, attempt = new_attempt(title, member, kind, args_json)
                if reason == "ambiguous_session":
                    ambig_task = (task, attempt)
                events.append_event(
                    conn, "usage.collection_requested", project_id=project.id,
                    task_id=task.id, attempt_id=attempt.id,
                    payload_json=json.dumps({"attempt_id": attempt.id}),
                    clock=clock)
                events.append_event(
                    conn, "usage.collection_finalized", project_id=project.id,
                    task_id=task.id, attempt_id=attempt.id,
                    payload_json=json.dumps({
                        "attempt_id": attempt.id, "harness": kind,
                        "status": "unavailable", "reason_code": reason,
                    }), clock=clock)

            # Attach a non-model verifier command row to the ambiguous_session
            # attempt to prove non_model stays separate from the worker reason.
            assert ambig_task is not None
            usage.record_usage(conn, project.id, usage.UsageRecord(
                role="verifier", source="worktree_verification_run",
                precision="unavailable", elapsed_ms=42,
                task_id=ambig_task[0].id, attempt_id=ambig_task[1].id,
                recorded_at=stamp))

            # 6. Pending collection (requested without finalized).
            t_pend, a_pend = new_attempt(
                "pending-codex", "dev_codex_pend", "codex",
                '["-m", "gpt-6.3-astra"]')
            events.append_event(
                conn, "usage.collection_requested", project_id=project.id,
                task_id=t_pend.id, attempt_id=a_pend.id,
                payload_json=json.dumps({"attempt_id": a_pend.id}),
                clock=clock)

            service = QueryService(db)
            view = _project_usage_view(
                service, project.id, role=None, locality=None, precision=None,
                since=None, until=None, limit=200, offset=0)

            dq = view["data_quality"]
            self.assertEqual(dq["record_count"], 7)
            self.assertEqual(dq["counts"],
                             {"exact": 1, "estimated": 0, "unavailable": 6})
            self.assertEqual(dq["non_model_records"], 1)
            self.assertEqual(dq["model_records"], 6)
            self.assertEqual(dq["exact_only_tokens"]["input_tokens"], 100_000)
            self.assertEqual(dq["exact_only_tokens"]["output_tokens"], 20_000)
            self.assertEqual(dq["exact_only_tokens"]["cache_tokens"], 400_000)
            self.assertEqual(dq["exact_only_tokens"]["total_tokens"], 120_000)
            ub = dq["unavailable_breakdown"]
            self.assertEqual(ub["total"], 6)
            self.assertEqual(ub["missing_model_usage"], 5)
            self.assertEqual(ub["non_model_command"], 1)
            self.assertEqual(ub["by_reason"], {
                "ambiguous_session": 1,
                "collection_pending": 1,
                "identity_missing": 1,
                "ledger_invalid": 1,
                "reader_unavailable": 1,
            })

            # Strict savings stay null while exact-only cloud estimate prices
            # the 1 exact agy record: 1e5*3e6 + 2e4*15e6 + 4e5*150e3 = 660_000.
            self.assertIsNone(view["savings"]["estimated_cloud_cost_microunits"])
            self.assertIsNone(view["savings"]["estimated_saved_ratio"])
            ec = view["estimates"]["exact_cloud_cost"]
            self.assertEqual(ec["cost_microunits"], 660_000)
            self.assertIs(ec["estimated"], True)
            self.assertEqual(ec["currency"], "USD")
            self.assertEqual(ec["exact_cloud_records"], 1)
            self.assertEqual(ec["excluded_unavailable_cloud_records"], 4)

            # Task view on the shared attempt separates verifier from worker.
            tview = _task_usage_view(
                service, ambig_task[0].id, role=None, locality=None,
                precision=None, since=None, until=None)
            self.assertEqual(tview["data_quality"]["unavailable_breakdown"], {
                "total": 2,
                "missing_model_usage": 1,
                "non_model_command": 1,
                "by_category": {
                    "missing_model_usage": 1,
                    "non_model_command": 1,
                },
                "by_reason": {"ambiguous_session": 1},
            })
            by_role = {item["role"]: item for item in tview["items"]}
            self.assertIs(by_role["verifier"]["non_model"], True)
            self.assertIsNone(by_role["verifier"]["unavailable_reason"])
            self.assertIs(by_role["worker"]["non_model"], False)
            self.assertEqual(by_role["worker"]["unavailable_reason"],
                             "ambiguous_session")

            # Paginated project view keeps per-item annotations aligned with
            # the page slice while data_quality stays full-set.
            paged = _project_usage_view(
                service, project.id, role=None, locality=None, precision=None,
                since=None, until=None, limit=2, offset=1)
            self.assertEqual(paged["data_quality"]["record_count"], 7)
            self.assertEqual(
                [(i["usage_id"], i["non_model"], i["unavailable_reason"])
                 for i in paged["items"]],
                [(i["usage_id"], i["non_model"], i["unavailable_reason"])
                 for i in view["items"][1:3]],
            )

    def test_corrupt_sealed_record_reports_ledger_invalid_reason(self):
        with tempfile.TemporaryDirectory(prefix="tc-usage-corrupt-reason-") as tmp:
            root = Path(tmp)
            db = root / "teamcraft.db"
            storage.migrate_to_head(db)
            conn = storage.connect(db)
            self.addCleanup(conn.close)
            clock = _Clock()
            stamp = clock.now().isoformat()
            project = domain.create_project(
                conn, "corrupt-reason", str(root), clock=clock)
            task = domain.create_task(conn, project.id, "corrupt", clock=clock)
            task = domain.apply_task_event(
                conn, task.id, "dependencies_satisfied",
                expected_version=task.version, clock=clock)
            attempt = domain.create_attempt(
                conn, task.id, expected_version=task.version, clock=clock)
            sealed = usage.UsageRecord(
                role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
                precision="exact", harness="codex", model="gpt-6.3-astra",
                locality="cloud", input_tokens=10, output_tokens=5,
                total_tokens=15, task_id=task.id, attempt_id=attempt.id,
                recorded_at=stamp)
            with storage.transaction(conn):
                conn.execute(
                    "INSERT INTO events (event_id, kind, project_id, task_id,"
                    " attempt_id, payload_json, occurred_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("evt-usage-" + sealed.record_digest[:40], usage.USAGE_EVENT,
                     project.id, task.id, attempt.id,
                     json.dumps({"schema_version": 1, "usage_id": sealed.usage_id,
                                 "record": sealed.payload(),
                                 "record_digest": "f" * 64}),
                     stamp))
            events.append_event(
                conn, "usage.collection_finalized", project_id=project.id,
                task_id=task.id, attempt_id=attempt.id,
                payload_json=json.dumps({
                    "attempt_id": attempt.id, "binding_event_id": "b-1",
                    "native_session_id": "s-1", "harness": "codex",
                    "ledger_digest": "a" * 64, "usage_id": sealed.usage_id,
                    "status": "exact",
                }), clock=clock)
            tview = _task_usage_view(
                QueryService(db), task.id, role=None, locality=None,
                precision=None, since=None, until=None)
            item, = tview["items"]
            self.assertIs(item["non_model"], False)
            self.assertEqual(item["unavailable_reason"], "ledger_invalid")
            self.assertEqual(
                tview["data_quality"]["unavailable_breakdown"]["by_reason"],
                {"ledger_invalid": 1})
