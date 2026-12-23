"""B3 cloud reservation acceptance checks.

The CLI tests use SQLite and fake Herdr effects alongside scheduler checks.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json
import contextlib
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
from unittest import mock

from teamcraft import (dispatch_routing, domain, escalation, events, leader, providers,
                       router, scheduler, storage, usage, fresh_start, runtime_adapter)
from tests.test_teamctl import TEAMCTL
from teamcraft.errors import ConflictError, ValidationError


CANONICAL_CLAUDE_SKILL = (
    Path(__file__).resolve().parents[1] / ".agents/skills/teamcraft-ceo"
)


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)

    def now(self):
        return self.value


class CloudReservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-b3-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.clock = Clock()
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(self.conn, "b3", str(self.root),
                                             clock=self.clock)
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id), "b3",
            ttl_seconds=300, clock=self.clock)
        raw = domain.create_task(self.conn, self.project.id, "cloud work",
                                 ownership_json='["src/b3/**"]', clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, raw.id, "dependencies_satisfied", expected_version=raw.version,
            clock=self.clock)
        self.selection = router.RouteSelection("codex", "openai", "gpt-test")
        self.catalog = (dispatch_routing.CatalogEntry(
            "codex", "openai", "gpt-test", "cloud", 3, 0),)
        self.limits = escalation.BudgetLimits(max_input_tokens=150,
                                              max_output_tokens=150,
                                              max_cost_microunits=1500)
        scheduler.configure_cloud_budget(
            self.conn, self.project.id, self.lease, limits=self.limits,
            actor="owner", reason="B3 acceptance", clock=self.clock)
        self.ceo = SimpleNamespace(state="initialized", teamcraft_session_id="ceo-b3",
                                   protocol_version="1.0.0")
        self.init = mock.patch.object(scheduler.ceo_initialization,
                                      "require_initialized", return_value=self.ceo)
        self.init.start()
        self.addCleanup(self.init.stop)
        self._probe("harness", "codex", models=(), capabilities={
            "event_stream": "supported", "prompt_ack": "supported"})
        sessions = self.root / "sessions"
        ledger = (sessions / "2026" / "12" / "15"
                  / "rollout-test-11111111-2222-3333-4444-555555555555.jsonl")
        ledger.parent.mkdir(parents=True)
        stamp = self.clock.now().isoformat()
        ledger.write_text("\n".join(json.dumps(item) for item in (
            {"timestamp": stamp, "type": "session_meta", "payload": {
                "id": "11111111-2222-3333-4444-555555555555",
                "session_id": "11111111-2222-3333-4444-555555555555",
                "model_provider": "openai"}},
            {"timestamp": stamp, "type": "turn_context", "payload": {"model": "gpt-test"}},
            {"timestamp": stamp, "type": "token_usage_record", "payload": {"usage": {
                "input_tokens": 1, "cached_input_tokens": 0, "cache_write_input_tokens": 0,
                "output_tokens": 1, "reasoning_output_tokens": 0, "total_tokens": 2}}},
        )) + "\n", encoding="utf-8")
        providers.record_capability_probe(
            self.conn, self.project.id,
            providers.probe_attested_provider("codex", "openai", ledger_path=ledger,
                                              sessions_root=sessions, clock=self.clock))

    def _probe(self, entity_type, name, *, models, capabilities):
        snapshot = providers.CapabilitySnapshot(
            entity_type, name, "1", None, models, {}, capabilities, "healthy", "ok",
            "test", self.clock.now().isoformat(),
            (self.clock.now() + timedelta(minutes=5)).isoformat())
        providers.record_capability_probe(self.conn, self.project.id, snapshot)

    def approve(self, *, projected=None, selection=None, catalog=None,
                idempotency_key="b3-grant", tags=(), required_capabilities=()):
        return scheduler.approve_cloud_escalation(
            self.conn, self.project.id, self.task.id, selection=selection or self.selection,
            limits=self.limits, actor="ceo:ceo-b3", reason="bounded cloud work",
            idempotency_key=idempotency_key, lease=self.lease, ceo_session_id="ceo-b3",
            expected_version=self.task.version,
            projected=projected or escalation.TokenUsage(
                input_tokens=50, output_tokens=50, total_tokens=100, cost_microunits=500),
            catalog=catalog or self.catalog, tags=tags,
            required_capabilities=required_capabilities, clock=self.clock)

    def opencode_route(self):
        """Install only the durable facts an OpenCode cloud route can consume."""
        selection = router.RouteSelection("opencode", "deepseek", "deepseek-flash")
        catalog = (dispatch_routing.CatalogEntry(
            "opencode", "deepseek", "deepseek-flash", "cloud", 3, 0),)
        self._probe("harness", "opencode", models=(), capabilities={
            "event_stream": "supported", "prompt_ack": "supported"})
        observed = self.clock.now().isoformat()
        valid = (self.clock.now() + timedelta(minutes=5)).isoformat()
        providers.record_capability_probe(self.conn, self.project.id,
            providers.CapabilitySnapshot(
                "provider", "deepseek", None, "deepseek", ("deepseek-flash",),
                {"model_catalog": "unknown", "session_ledger": "supported"},
                {"inference_request": "supported", "event_stream": "unknown",
                 "prompt_ack": "unknown"}, "healthy", "ledger_attested",
                "harness_ledger/opencode/" + "d" * 64, observed, valid))
        return selection, catalog

    def inputs(self):
        return dict(catalog=self.catalog,
                    transports=(scheduler.CloudTransport(self.selection.harness),), clock=self.clock)

    def test_plan_is_read_only_and_dispatch_freezes_four_evidence_records(self):
        command, _ = self.approve()
        used = escalation.TokenUsage(input_tokens=100, output_tokens=100,
                                     total_tokens=200, cost_microunits=1000)
        with mock.patch.object(scheduler, "_durable_token_usage", return_value=used):
            before = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            self.assertEqual(scheduler.plan(self.conn, self.project.id, concurrency_limit=1,
                                            **self.inputs()).selected_task_ids, (self.task.id,))
            self.assertEqual(scheduler.plan(self.conn, self.project.id, concurrency_limit=1,
                                            **self.inputs()).selected_task_ids, (self.task.id,))
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], before)
            result = scheduler.dispatch_ready(self.conn, self.project.id, self.lease,
                                              concurrency_limit=1, **self.inputs())
        self.assertEqual(len(result.attempts), 1)
        attempt = result.attempts[0]
        self.assertEqual(attempt.status, "created")
        row = self.conn.execute("SELECT payload_json FROM events WHERE kind=?",
                                (scheduler.CLOUD_RESERVED_EVENT,)).fetchone()
        self.assertIsNotNone(row)
        reserved = json.loads(row[0])
        self.assertEqual((reserved["project_id"], reserved["task_id"], reserved["attempt_id"]),
                         (self.project.id, self.task.id, attempt.id))
        self.assertEqual(reserved["approval_command_id"], command.id)
        self.assertEqual(scheduler.get_reserved_cloud_selection(
            self.conn, self.project.id, attempt.id), self.selection)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind=?",
                         (dispatch_routing.ROUTE_DECIDED_EVENT,)).fetchone()[0], 1)

    def test_transport_and_budget_refusals_never_create_attempt(self):
        self.approve()
        within = escalation.TokenUsage(input_tokens=100, output_tokens=100,
                                       total_tokens=200, cost_microunits=1000)
        with mock.patch.object(scheduler, "_durable_token_usage", return_value=within):
            no_transport = scheduler.plan(self.conn, self.project.id, concurrency_limit=1,
                                          catalog=self.catalog, transports=(), clock=self.clock)
            self.assertEqual(no_transport.deferred[0].reason, "cloud_transport_unavailable")
        over_used = escalation.TokenUsage(input_tokens=101, output_tokens=101,
                                          total_tokens=202, cost_microunits=1001)
        with mock.patch.object(scheduler, "_durable_token_usage", return_value=over_used):
            over = scheduler.plan(self.conn, self.project.id, concurrency_limit=1,
                                  catalog=self.catalog,
                                  transports=(scheduler.CloudTransport(self.selection.harness),), clock=self.clock)
        self.assertEqual(over.deferred[0].reason, "budget_exceeded")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_corrupt_reservation_never_falls_back_to_a_new_route(self):
        self.approve()
        used = escalation.TokenUsage(input_tokens=100, output_tokens=100,
                                     total_tokens=200, cost_microunits=1000)
        with mock.patch.object(scheduler, "_durable_token_usage", return_value=used):
            attempt = scheduler.dispatch_ready(self.conn, self.project.id, self.lease,
                                               concurrency_limit=1, **self.inputs()).attempts[0]
        with storage.transaction(self.conn):
            events.append_event(self.conn, scheduler.CLOUD_RESERVED_EVENT,
                                project_id=self.project.id, task_id=self.task.id,
                                attempt_id=attempt.id, payload_json="{}", clock=self.clock)
        with self.assertRaises(ConflictError):
            scheduler.get_reserved_cloud_selection(self.conn, self.project.id, attempt.id)

    def charge(self, amount=100):
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="billing", precision="exact", task_id=self.task.id,
            input_tokens=amount, output_tokens=0, cost_microunits=0, currency="USD", price_version="v1",
            recorded_at=self.clock.now().isoformat()))

    def dispatch(self, **changes):
        return scheduler.dispatch_ready(
            self.conn, self.project.id, self.lease, concurrency_limit=1,
            **{**self.inputs(), **changes})

    def decisions(self):
        return [json.loads(r[0]) for r in self.conn.execute(
            "SELECT payload_json FROM events WHERE task_id=? AND kind=? ORDER BY seq",
            (self.task.id, scheduler.CLOUD_DECISION_EVENT))]

    def test_p3_equality_survives_reservation_without_self_charging(self):
        grant, _ = self.approve()
        self.charge()
        attempt, = self.dispatch().attempts
        self.assertEqual(self.decisions()[0]["used"]["input_tokens"], 100)
        self.assertEqual(self.decisions()[0]["projected"]["input_tokens"], 50)
        evidence = self.conn.execute(
            "SELECT kind,task_id,project_id,payload_json FROM events WHERE attempt_id=?",
            (attempt.id,)).fetchall()
        self.assertCountEqual([e[0] for e in evidence], [
            scheduler.CLOUD_RESERVED_EVENT, scheduler.CLOUD_DECISION_EVENT,
            providers.ATTEMPT_CAPABILITY_EVENT, dispatch_routing.ROUTE_DECIDED_EVENT])
        for _, tid, pid, raw in evidence:
            self.assertEqual((tid, pid), (self.task.id, self.project.id))
            self.assertEqual(json.loads(raw)["selection"], vars(self.selection))
            self.assertEqual(json.loads(raw)["attempt_id"], attempt.id)
        self.assertEqual(scheduler.cloud_dispatch_decision(
            self.conn, self.project.id, self.task.id, **self.inputs()).reason_code,
            "cloud_approval_consumed")
        self.assertEqual(self.approve()[0].id, grant.id)
        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            self.assertEqual(scheduler.validate_reserved_cloud(
                self.conn, self.project.id, self.task.id, attempt.id, self.lease,
                clock=self.clock), self.selection)
            self.charge(1)
            with self.assertRaisesRegex(ConflictError, "budget_exceeded"):
                scheduler.validate_reserved_cloud(
                    self.conn, self.project.id, self.task.id, attempt.id, self.lease,
                    clock=self.clock)

    def test_fake_evaluate_and_denial_polling_are_separate_families(self):
        self.approve()
        for _ in range(2):
            self.assertEqual(self.dispatch().deferred[0].reason, "budget_unknown_conservative_denied")
            scenario = scheduler.evaluate_cloud_escalation(
                self.conn, self.project.id, self.task.id, selection=self.selection,
                locality="cloud", limits=self.limits, clock=self.clock,
                used=escalation.TokenUsage(input_tokens=0, output_tokens=0, cost_microunits=0))
            self.assertEqual(scenario.action, "authorized")
        self.assertEqual([d["effect"] for d in self.decisions()],
                         ["reservation_denied", "evidence_only_no_dispatch"])
        self.charge(101)
        self.assertEqual(self.dispatch().deferred[0].reason, "budget_exceeded")
        self.assertIsNone(domain.occupying_attempt(self.conn, self.task.id))

    def test_audit_tracks_selection_even_when_decision_digest_does_not(self):
        for model in ("a", "a", "b", "a"):
            scheduler.evaluate_cloud_escalation(
                self.conn, self.project.id, self.task.id,
                selection=replace(self.selection, model=model), locality="cloud",
                limits=self.limits, used=escalation.TokenUsage(), clock=self.clock)
        rows = self.decisions()
        self.assertEqual([r["selection"]["model"] for r in rows], ["a", "b", "a"])
        self.assertEqual(len({r["decision_digest"] for r in rows}), 1)
        self.assertEqual(len({r["audit_digest"] for r in rows}), 2)

    def test_catalog_missing_duplicate_and_expired_probe(self):
        self.approve()
        self.charge()
        for catalog in ((), self.catalog * 2, (replace(self.catalog[0], model="other"),)):
            self.assertEqual(self.dispatch(catalog=catalog).deferred[0].reason, "cloud_catalog_mismatch")
        self.clock.value += timedelta(seconds=301)
        self.lease = scheduler.acquire_or_renew(
            self.conn, self.project.id, "b3", ttl_seconds=300, clock=self.clock)
        self.assertEqual(self.dispatch().deferred[0].reason, "cloud_route_unavailable")
        self.assertIn("reason_code", self.decisions()[-1]["route_reason"])
        self.assertIsNone(domain.occupying_attempt(self.conn, self.task.id))

    def test_new_invalid_event_does_not_restore_an_older_approval(self):
        self.approve()
        self.charge()
        events.append_event(self.conn, scheduler.CLOUD_APPROVAL_EVENT,
                            project_id=self.project.id, task_id=self.task.id, payload_json="{}")
        self.assertEqual(self.dispatch().deferred[0].reason, "cloud_approval_invalid")

    def test_plan_then_cap_drift(self):
        self.approve()
        self.charge()
        plan = scheduler.plan(self.conn, self.project.id, concurrency_limit=1, **self.inputs())
        self.assertEqual(plan.selected_task_ids, (self.task.id,))
        scheduler.configure_cloud_budget(
            self.conn, self.project.id, self.lease, limits=replace(self.limits, max_input_tokens=149),
            actor="owner", reason="lower cap", clock=self.clock)
        self.assertEqual(self.dispatch().deferred[0].reason, "approval_limits_mismatch")

    def test_opencode_two_connections_one_winner(self):
        self.selection, self.catalog = self.opencode_route()
        self._race_dispatch()

    def test_two_connections_one_winner(self):
        self._race_dispatch()

    def _race_dispatch(self):
        self.approve()
        self.charge()
        barrier = Barrier(2)

        def reserve():
            conn = storage.connect(self.db)
            try:
                barrier.wait(timeout=5)
                return scheduler.dispatch_ready(conn, self.project.id, self.lease,
                                                concurrency_limit=1, **self.inputs()).attempts
            finally:
                conn.close()

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(reserve) for _ in range(2)]
            self.assertCountEqual([len(f.result()) for f in futures], [1, 0])
        self.assertEqual(len(self.decisions()), 1)

    def test_opencode_binding_and_audit_rollback(self):
        self.selection, self.catalog = self.opencode_route()
        self._abort_reservation()

    def test_abort_after_capability_binding_and_after_audit(self):
        self._abort_reservation()

    def _abort_reservation(self):
        self.approve()
        self.charge()
        original = events.append_event_idempotent

        def fail_after_bind(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[1] == providers.ATTEMPT_CAPABILITY_EVENT:
                raise RuntimeError("after binding")
            return result

        with mock.patch.object(events, "append_event_idempotent", side_effect=fail_after_bind):
            with self.assertRaisesRegex(RuntimeError, "after binding"):
                self.dispatch()
        with mock.patch.object(scheduler, "_write_cloud_reserved", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.dispatch()
        self.assertEqual(domain.get_task(self.conn, self.task.id), self.task)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE attempt_id IS NOT NULL"
                                           ).fetchone()[0], 0)
        self.assertIsNone(domain.occupying_attempt(self.conn, self.task.id))

    def test_fences_pause_and_bad_transport(self):
        self.approve()
        self.charge()
        with self.assertRaises(ValidationError):
            self.dispatch(transports=self.inputs()["transports"] * 2)
        with self.assertRaises(ValidationError):
            scheduler.CloudTransport("codex", "other")
        with mock.patch.object(scheduler.ceo_initialization, "require_initialized",
                               side_effect=scheduler.ceo_initialization.CEOInitializationGateClosed):
            with self.assertRaises(scheduler.ceo_initialization.CEOInitializationGateClosed):
                self.dispatch()
        scheduler.pause_schedule(self.conn, self.project.id, actor="owner", reason="pause",
                                 idempotency_key="b3pause", clock=self.clock)
        self.assertEqual(self.dispatch().deferred[0].reason, "scheduler_paused")
        self.clock.value += timedelta(seconds=301)
        with self.assertRaises(leader.StaleLeaderError):
            self.dispatch()
        self.assertFalse(self.decisions())

    def test_opencode_transport_is_a_first_class_frozen_transport(self):
        """The scheduler accepts the implemented OpenCode adapter only once.

        This is deliberately a scheduler-level contract.  Launch construction
        is checked separately by the CLI tests, while this protects the gate
        from silently treating OpenCode as an unregistered transport.
        """
        transport = scheduler.CloudTransport("opencode")
        self.assertEqual(transport.harness, "opencode")
        self.assertEqual(transport.adapter, "teamctl.launch_reserved")
        with self.assertRaises(ValidationError):
            scheduler.CloudTransport("opencode", "other")
        with self.assertRaises(ValidationError):
            scheduler._validate_transports((transport, transport))
        with self.assertRaises(ValidationError):
            scheduler._validate_transports([transport])

    def test_opencode_assurance_and_capability_gates(self):
        self.selection, catalog = self.opencode_route()
        self.catalog = (replace(catalog[0], assurance=1),)
        for risk, tags, capabilities in (("normal", ("auth",), ()), ("high", (), ()),
                                         ("normal", (), ("missing_feature",))):
            task = domain.create_task(self.conn, self.project.id, "gated", risk=risk, clock=self.clock)
            self.task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied",
                                                expected_version=task.version, clock=self.clock)
            with self.subTest(risk=risk, tags=tags, capabilities=capabilities), \
                    self.assertRaisesRegex(ValidationError, "cloud_route_unavailable"):
                self.approve(tags=tags, required_capabilities=capabilities)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_opencode_reservation_uses_only_deepseek_flash_attestation(self):
        selection, catalog = self.opencode_route()
        self.approve(selection=selection, catalog=catalog,
                     idempotency_key="opencode-grant")
        self.charge()
        dispatched = self.dispatch(
            catalog=catalog, transports=(scheduler.CloudTransport("opencode"),))
        self.assertEqual(dispatched.attempts[0].status, "created")
        self.assertEqual(scheduler.get_reserved_cloud_selection(
            self.conn, self.project.id, dispatched.attempts[0].id), selection)

    def test_opencode_unknown_and_exceeded_budgets_create_no_attempts(self):
        selection, catalog = self.opencode_route()
        self.limits = replace(self.limits, max_input_tokens=149)
        scheduler.configure_cloud_budget(self.conn, self.project.id, self.lease,
                                         limits=self.limits, actor="owner",
                                         reason="OpenCode 149", clock=self.clock)
        self.approve(selection=selection, catalog=catalog,
                     idempotency_key="opencode-budget")
        transports = (scheduler.CloudTransport("opencode"),)
        self.charge(100)
        self.assertEqual(self.dispatch(catalog=catalog, transports=transports).deferred[0].reason,
                         "budget_exceeded")
        self.assertFalse(domain.occupying_attempt(self.conn, self.task.id))

        # A fresh task has no durable usage, so a capped cloud launch remains
        # conservatively denied instead of treating its usage as zero.
        raw = domain.create_task(self.conn, self.project.id, "OpenCode cap",
                                 ownership_json='["src/opencode/**"]', clock=self.clock)
        task = domain.apply_task_event(self.conn, raw.id, "dependencies_satisfied",
                                       expected_version=raw.version, clock=self.clock)
        self.task = task
        self.approve(selection=selection, catalog=catalog,
                     idempotency_key="opencode-149")
        unknown = self.dispatch(catalog=catalog, transports=transports, only_task_id=task.id)
        self.assertEqual(unknown.deferred[0].reason, "budget_unknown_conservative_denied")
        self.assertIsNone(domain.occupying_attempt(self.conn, task.id))

    def test_opencode_reader_catalog_and_lease_refusals_have_no_reservation(self):
        selection, catalog = self.opencode_route()
        self.approve(selection=selection, catalog=catalog,
                     idempotency_key="opencode-preflight")
        self.charge()
        transports = (scheduler.CloudTransport("opencode"),)
        self.assertEqual(self.dispatch(catalog=catalog, transports=()).deferred[0].reason,
                         "cloud_transport_unavailable")
        self.assertEqual(self.dispatch(catalog=(), transports=transports).deferred[0].reason,
                         "cloud_catalog_mismatch")
        self.assertFalse(domain.occupying_attempt(self.conn, self.task.id))

        # A newer malformed reader observation closes the durable proof.
        bad = providers.CapabilitySnapshot(
            "provider", "deepseek", None, "deepseek", ("deepseek-flash",),
            {"model_catalog": "unknown", "session_ledger": "supported"},
            {"inference_request": "unknown", "event_stream": "unknown", "prompt_ack": "unknown"},
            "unknown", "ledger_unavailable", "harness_ledger/opencode/unavailable",
            self.clock.now().isoformat(), self.clock.now().isoformat())
        providers.record_capability_probe(self.conn, self.project.id, bad)
        self.assertEqual(self.dispatch(catalog=catalog, transports=transports).deferred[0].reason,
                         "cloud_route_unavailable")
        self.assertFalse(domain.occupying_attempt(self.conn, self.task.id))
        self.clock.value += timedelta(seconds=301)
        with self.assertRaises(leader.StaleLeaderError):
            self.dispatch(catalog=catalog, transports=transports)

    def test_opencode_cap_drift_invalidates_an_unconsumed_approval(self):
        selection, catalog = self.opencode_route()
        self.approve(selection=selection, catalog=catalog,
                     idempotency_key="opencode-drift")
        self.charge()
        scheduler.configure_cloud_budget(
            self.conn, self.project.id, self.lease,
            limits=replace(self.limits, max_input_tokens=149), actor="owner",
            reason="OpenCode cap drift", clock=self.clock)
        result = self.dispatch(
            catalog=catalog, transports=(scheduler.CloudTransport("opencode"),))
        self.assertEqual(result.deferred[0].reason, "approval_limits_mismatch")
        self.assertIsNone(domain.occupying_attempt(self.conn, self.task.id))

    def test_only_task_id_preserves_project_ownership(self):
        self.approve()
        self.charge()
        other = domain.create_task(self.conn, self.project.id, "local",
                                   ownership_json='["src/b3/x"]', clock=self.clock)
        domain.apply_task_event(self.conn, other.id, "dependencies_satisfied",
                                expected_version=other.version, clock=self.clock)
        local, = self.dispatch(only_task_id=other.id).attempts
        self.assertIsNone(scheduler.get_reserved_cloud_selection(self.conn, self.project.id, local.id))
        self.assertEqual(self.dispatch(only_task_id=self.task.id).deferred[0].reason,
                         "ownership_conflict")
        self.assertFalse(self.decisions())


    def test_cap_149_is_exceeded_and_no_projection_is_not_free(self):
        self.limits = replace(self.limits, max_input_tokens=149)
        scheduler.configure_cloud_budget(
            self.conn, self.project.id, self.lease, limits=self.limits,
            actor="owner", reason="lower cap", clock=self.clock)
        with self.assertRaises(ValidationError):
            self.approve(projected=escalation.TokenUsage(output_tokens=0, cost_microunits=0))
        self.approve()
        self.charge()
        self.assertEqual(self.dispatch().deferred[0].reason, "budget_exceeded")
        self.assertFalse(domain.occupying_attempt(self.conn, self.task.id))

    def test_lease_loss_at_audit_rolls_back_consumption(self):
        self.approve()
        self.charge()
        write = scheduler._write_cloud_reserved

        def expire(*args):
            write(*args)
            self.clock.value += timedelta(seconds=301)

        with mock.patch.object(scheduler, "_write_cloud_reserved", side_effect=expire):
            with self.assertRaises(leader.StaleLeaderError):
                self.dispatch()
        self.assertFalse(self.decisions())
        self.assertEqual(domain.get_task(self.conn, self.task.id), self.task)


class PollClock:
    elapsed = 0.0

    def monotonic(self):
        return self.elapsed

    def sleep(self, seconds):
        self.elapsed += seconds

    def time(self):
        return 1770000000 + self.elapsed


class FakeHerdr:
    def __init__(self, *, native_session_id: str = "n1"):
        self.effects = []
        self.agents = {}
        self.after = {}
        self.requests = []
        self.agent_responses = {}
        self.pane_responses = {}
        self.native_session_id = native_session_id

    def list_agents(self):
        return list(self.agents.values())

    def current_pane(self, target=None):
        if target == "p1":
            return self.agents.get(
                "clouddev",
                next((a for a in self.agents.values() if a.get("pane_id") == target),
                     {"pane_id": "p1", "terminal_id": "t1"}),
            )
        return {"pane_id": "p0", "terminal_id": "t0"}

    def layout(self, pane):
        return {"result": {"layout": {"panes": [
            {"pane_id": pane, "rect": {"width": 200, "height": 60}}]}}}

    def record(self, stage):
        self.effects.append(stage)
        if stage in self.after:
            self.after[stage]()

    def split_pane(self, parent, direction, cwd, extra=()):
        self.record("split")
        return {"pane_id": "p1", "terminal_id": "t1"}

    def process_info(self, pane):
        return {"result": {"process_info": {
            "shell_pid": 1, "foreground_processes": [{"pid": 1}], "foreground_process_group_id": 1}}}

    def start_agent(self, name, kind, pane, timeout, argv):
        self.argv = list(argv)
        if kind == "claude":
            agent_session = {
                "agent": "claude",
                "kind": "id",
                "source": "herdr:claude",
                "value": self.native_session_id,
            }
        else:
            agent_session = {"kind": "native", "value": self.native_session_id}
        self.agents[name] = {
            "name": name, "agent": kind, "pane_id": pane, "terminal_id": "t1",
            "agent_status": "idle", "agent_session": agent_session,
        }
        self.record("start")

    def get_agent(self, name):
        return self.agents[name]

    def request(self, argv, *, timeout=15):
        """Small programmable read surface used by native-report polling."""
        key = tuple(argv)
        self.requests.append((key, timeout))
        if len(argv) == 3 and argv[:2] == ["agent", "get"]:
            queued = self.agent_responses.get(argv[2])
            value = queued.pop(0) if queued else self.agents[argv[2]]
            return {"result": {"agent": value}}
        if len(argv) == 3 and argv[:2] == ["pane", "get"]:
            queued = self.pane_responses.get(argv[2])
            value = queued.pop(0) if queued else self.current_pane(argv[2])
            return {"result": {"pane": value}}
        raise AssertionError(f"unexpected request: {argv}")

    @staticmethod
    def agent(payload):
        return payload["result"]["agent"]

    @staticmethod
    def pane(payload):
        return payload["result"]["pane"]

    def get_pane(self, pane):
        return self.current_pane(pane)

    def prompt_agent(self, name, prompt, *, wait, timeout_ms):
        self.prompt = prompt
        self.wait = wait
        self.record("prompt")


class ScheduledCloudLaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        fresh_start.initialize_project_root(str(self.root))
        folder = self.root / ".teamcraft"
        self.catalog = (dispatch_routing.CatalogEntry("codex", "openai", "gpt-test", "cloud", 3, 0),)
        (folder / "routes.json").write_text(json.dumps([self.catalog[0].payload()]), encoding="utf-8")
        self.conn = storage.connect(folder / "teamcraft.db")
        self.addCleanup(self.conn.close)
        self.pid = runtime_adapter.ensure_project(self.conn, str(self.root))
        task = domain.create_task(self.conn, self.pid, "cloud cli", ownership_json='["src/cloud/**"]')
        domain.recompute_ready(self.conn, self.pid)
        self.task = domain.get_task(self.conn, task.id)
        self.lease = scheduler.acquire_or_renew(self.conn, self.pid, "fixture", ttl_seconds=600)
        self.selection = router.RouteSelection("codex", "openai", "gpt-test")
        self.limits = escalation.BudgetLimits(max_input_tokens=150)
        scheduler.configure_cloud_budget(self.conn, self.pid, self.lease, limits=self.limits,
                                         actor="owner", reason="CLI cap")
        now = datetime.now(timezone.utc)
        times = (now.isoformat(), (now + timedelta(minutes=5)).isoformat())
        self.harness = providers.CapabilitySnapshot(
            "harness", "codex", "1", None, (), {},
            {"event_stream": "supported", "prompt_ack": "supported"}, "healthy", "ok", "test", *times)
        providers.record_capability_probe(self.conn, self.pid, self.harness)
        providers.record_capability_probe(self.conn, self.pid, providers.CapabilitySnapshot(
            "provider", "openai", None, "openai", ("gpt-test",),
            {"model_catalog": "unknown", "session_ledger": "supported"},
            {"inference_request": "supported", "event_stream": "unknown", "prompt_ack": "unknown"},
            "healthy", "ledger_attested", "harness_ledger/codex/" + "a" * 64, *times))
        self.herdr = FakeHerdr()
        timer = mock.patch.object(TEAMCTL, "time", PollClock())
        timer.start()
        self.addCleanup(timer.stop)
        ceo = SimpleNamespace(state="initialized", teamcraft_session_id="ceo-cloud")
        for obj, method, value in (
                (scheduler.ceo_initialization, "require_initialized", ceo),
                (TEAMCTL.StateStore, "require_ceo_initialized", ceo),
                (TEAMCTL, "current_session_identity", {"socket_path": "/fake/herdr"}),
                (TEAMCTL, "_herdr_adapter", self.herdr),
                (TEAMCTL, "require_herdr", None), (TEAMCTL, "preflight_kind", None)):
            patch = mock.patch.object(obj, method, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        scheduler.approve_cloud_escalation(
            self.conn, self.pid, task.id, selection=self.selection, limits=self.limits,
            actor="ceo:ceo-cloud", reason="CLI reservation", idempotency_key="scheduled-grant",
            lease=self.lease, ceo_session_id="ceo-cloud", expected_version=self.task.version,
            projected=escalation.TokenUsage(input_tokens=50), catalog=self.catalog)
        usage.record_usage(self.conn, self.pid, usage.UsageRecord(
            role="worker", source="billing", precision="exact", task_id=task.id,
            input_tokens=100, recorded_at=times[0]))

    def invoke(self, *extra, expected=0):
        args = ["launch", "--role", "developer", "--name", "clouddev", "--route",
                "--scheduled-task-id", self.task.id, "--cwd", str(self.root), *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(TEAMCTL.main(args), expected, err.getvalue())
        return err.getvalue()

    def test_takeover_replay_and_frozen_argv(self):
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1, catalog=self.catalog,
            transports=(scheduler.CloudTransport("codex"),)).attempts
        scheduler.release(self.conn, self.lease)
        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            self.invoke()
            self.invoke("--kind", "codex")
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.herdr.agents["clouddev"]["agent"], "codex")
        self.assertEqual(self.herdr.argv, ["--no-daemon", "-m", "gpt-test"])
        self.assertIn(attempt.id, self.herdr.prompt)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)

    def test_preflight_override_and_lift_do_not_consume(self):
        for args in [("--kind", "claude"), ("--agent-arg=-mX",), ("--route-tag", "other"),
                     ("--ownership", "other"), ("--concurrency-limit", "0")]:
            self.invoke(*args, expected=1)
        scheduler.configure_cloud_budget(self.conn, self.pid, self.lease, limits=self.limits,
                                         enabled=False, actor="owner", reason="lift")
        scheduler.release(self.conn, self.lease)
        self.assertIn("cloud_intent_inactive", self.invoke(expected=1))
        self.assertFalse(self.herdr.effects)
        self.assertIsNone(domain.occupying_attempt(self.conn, self.task.id))

    def test_split_timeout_is_inspect_only(self):
        scheduler.release(self.conn, self.lease)
        self.herdr.after["split"] = mock.Mock(side_effect=TEAMCTL.TeamctlError("timeout"))
        self.invoke(expected=1)
        self.invoke()
        self.assertEqual(self.herdr.effects, ["split"])
        self.assertEqual(self.conn.execute("SELECT state FROM commands WHERE kind=?",
                                          (runtime_adapter.STAGE_SPLIT,)).fetchone()[0], "unknown")

    def test_probe_superseded_after_start_stops_prompt(self):
        scheduler.release(self.conn, self.lease)
        self.herdr.after["start"] = lambda: providers.record_capability_probe(
            self.conn, self.pid, replace(self.harness, version="2"))
        self.assertIn("cloud_route_unavailable", self.invoke(expected=1))
        self.assertEqual(self.herdr.effects, ["split", "start"])

    def test_lease_loss_during_prompt_never_resends(self):
        scheduler.release(self.conn, self.lease)

        def lose_lease():
            lease = leader.current_lease(self.conn, leader.project_scope(self.pid))
            scheduler.release(self.conn, lease)

        self.herdr.after["prompt"] = lose_lease
        self.invoke(expected=1)
        self.invoke()
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute("SELECT state FROM commands WHERE kind=?",
                                          (runtime_adapter.STAGE_PROMPT,)).fetchone()[0], "unknown")


    def test_fresh_cli_dispatch_and_replay(self):
        scheduler.release(self.conn, self.lease)
        self.invoke("--kind", "codex", "--concurrency-limit", "2")
        self.invoke()
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)

    def test_expired_probe_before_takeover_retains_created_attempt(self):
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1, catalog=self.catalog,
            transports=(scheduler.CloudTransport("codex"),)).attempts
        scheduler.release(self.conn, self.lease)
        later = datetime.now(timezone.utc) + timedelta(minutes=6)
        with mock.patch.object(scheduler.SystemClock, "now", return_value=later):
            error = self.invoke(expected=1)
        self.assertIn("cloud_route_unavailable", error)
        self.assertIn(attempt.id, error)
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "created")
        self.assertFalse(self.herdr.effects)


class ClaudeScheduledCloudLaunchTests(unittest.TestCase):
    """M3: Dedicated offline integration tests for Claude scheduled cloud transport.

    Uses FakeHerdr + injected clock + real CLAUDE_COMPATIBLE_VERSIONS (exact
    pinned 2.1.348 / 2.1.353 allowlist).  Never invokes a real ``claude`` CLI
    or external network.
    """

    PINNED_VERSION = "2.1.348 (Claude Code)"
    PINNED_VERSION_353 = "2.1.353 (Claude Code)"
    UNAPPROVED_VERSION = "2.1.354 (Claude Code)"
    MODEL = "claude-opus-5-5"
    NATIVE_UUID = "11111111-2222-3333-4444-555555555555"

    def setUp(self):
        # Verify production gate is pinned to the exact verified versions.
        self.assertEqual(
            providers.CLAUDE_COMPATIBLE_VERSIONS,
            frozenset({self.PINNED_VERSION, self.PINNED_VERSION_353}),
        )
        clean_env = {k: "" for k in TEAMCTL._CLAUDE_CLOUD_FORBIDDEN_ENV_VARS}
        env_patch = mock.patch.dict(os.environ, clean_env, clear=False)
        env_patch.start()
        self.addCleanup(env_patch.stop)

        temp = tempfile.TemporaryDirectory(prefix="tc-b3-claude-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        fresh_start.initialize_project_root(str(self.root))
        shutil.copytree(
            CANONICAL_CLAUDE_SKILL,
            self.root / ".claude/skills/teamcraft-ceo",
        )
        folder = self.root / ".teamcraft"
        self.catalog = (
            dispatch_routing.CatalogEntry(
                "claude", "anthropic", self.MODEL, "cloud", 3, 0
            ),
        )
        (folder / "routes.json").write_text(
            json.dumps([self.catalog[0].payload()]), encoding="utf-8"
        )
        self.conn = storage.connect(folder / "teamcraft.db")
        self.addCleanup(self.conn.close)
        self.pid = runtime_adapter.ensure_project(self.conn, str(self.root))
        task = domain.create_task(
            self.conn, self.pid, "claude cloud scout", ownership_json="[]"
        )
        domain.recompute_ready(self.conn, self.pid)
        self.task = domain.get_task(self.conn, task.id)
        self.lease = scheduler.acquire_or_renew(
            self.conn, self.pid, "fixture", ttl_seconds=600
        )
        self.selection = router.RouteSelection("claude", "anthropic", self.MODEL)
        self.limits = escalation.BudgetLimits(max_input_tokens=150)
        scheduler.configure_cloud_budget(
            self.conn, self.pid, self.lease, limits=self.limits,
            actor="owner", reason="Claude scout cap",
        )
        self.now = datetime.now(timezone.utc)
        self.clock = SimpleNamespace(now=lambda: self.now)
        self._record_claude_harness(self.PINNED_VERSION)
        self._record_claude_provider(self.MODEL)

        self.herdr = FakeHerdr(native_session_id=self.NATIVE_UUID)
        timer = mock.patch.object(TEAMCTL, "time", PollClock())
        timer.start()
        self.addCleanup(timer.stop)
        ceo = SimpleNamespace(state="initialized", teamcraft_session_id="ceo-claude-cloud")
        for obj, method, value in (
                (scheduler.ceo_initialization, "require_initialized", ceo),
                (TEAMCTL.StateStore, "require_ceo_initialized", ceo),
                (TEAMCTL, "current_session_identity", {"socket_path": "/fake/herdr"}),
                (TEAMCTL, "_herdr_adapter", self.herdr),
                (TEAMCTL, "require_herdr", None),
                (TEAMCTL, "preflight_kind", None)):
            patch = mock.patch.object(obj, method, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

        scheduler.approve_cloud_escalation(
            self.conn, self.pid, task.id, selection=self.selection,
            limits=self.limits, actor="ceo:ceo-claude-cloud",
            reason="Claude scheduled grant", idempotency_key="claude-scheduled-grant",
            lease=self.lease, ceo_session_id="ceo-claude-cloud",
            expected_version=self.task.version,
            projected=escalation.TokenUsage(input_tokens=50),
            catalog=self.catalog,
        )
        usage.record_usage(
            self.conn, self.pid,
            usage.UsageRecord(
                role="worker", source="billing", precision="exact",
                task_id=task.id, input_tokens=100,
                recorded_at=self.now.isoformat(),
            ),
        )

    def _record_claude_harness(self, version_text: str, *, allow: frozenset[str] | None = None):
        runner = lambda argv, cwd, timeout: (0, f"{version_text}\n")
        if allow is None:
            snap = providers.probe_harness("claude", self.root, runner=runner, clock=self.clock)
        else:
            with mock.patch.object(providers, "CLAUDE_COMPATIBLE_VERSIONS", allow):
                snap = providers.probe_harness("claude", self.root, runner=runner, clock=self.clock)
        providers.record_capability_probe(self.conn, self.pid, snap)
        self.harness = snap
        return snap

    def _record_claude_provider(self, model: str, *, observed_at: datetime | None = None):
        obs = observed_at or self.now
        snap = providers.CapabilitySnapshot(
            "provider", "anthropic", None, "anthropic", (model,),
            {"model_catalog": "unknown", "session_ledger": "supported"},
            {"inference_request": "supported", "event_stream": "unknown", "prompt_ack": "unknown"},
            "healthy", "ledger_attested",
            "harness_ledger/claude/" + "b" * 64,
            obs.isoformat(), (obs + timedelta(minutes=5)).isoformat(),
        )
        providers.record_capability_probe(self.conn, self.pid, snap)
        self.provider = snap
        return snap

    def invoke(self, *extra, expected=0):
        args = [
            "launch", "--role", "developer", "--name", "clouddev", "--route",
            "--scheduled-task-id", self.task.id, "--cwd", str(self.root), *extra,
        ]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(TEAMCTL.main(args), expected, err.getvalue())
        return err.getvalue()

    def test_happy_path_exact_argv_native_lineage_and_idempotent_replay(self):
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog,
            transports=(scheduler.CloudTransport("claude"),),
        ).attempts
        scheduler.release(self.conn, self.lease)

        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            self.invoke("--kind", "claude")
            self.invoke("--kind", "claude")

        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.herdr.agents["clouddev"]["agent"], "claude")
        self.assertEqual(self.herdr.argv, ["--model", self.MODEL])
        self.assertNotIn("--auto", self.herdr.argv)
        self.assertNotIn("--dangerously-skip-permissions", self.herdr.argv)
        self.assertIn(attempt.id, self.herdr.prompt)
        # Native UUID lineage is bound in sessions table.
        native_rows = self.conn.execute(
            "SELECT native_session_id, backend FROM sessions WHERE attempt_id=?",
            (attempt.id,),
        ).fetchall()
        self.assertEqual(len(native_rows), 1)
        self.assertEqual(native_rows[0][0], self.NATIVE_UUID)
        self.assertEqual(native_rows[0][1], "claude")
        # Replay is idempotent: 1 Attempt, no duplicate usage/budget records.
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM events WHERE kind='usage.recorded'").fetchone()[0],
            1,
        )

    def test_happy_path_2_1_353_uses_real_compatible_versions(self):
        snap = self._record_claude_harness(self.PINNED_VERSION_353)
        self.assertEqual((snap.health, snap.reason_code), ("healthy", "ok"))
        self.assertEqual(snap.capabilities, {"event_stream": "unknown", "prompt_ack": "unknown"})
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog,
            transports=(scheduler.CloudTransport("claude"),),
        ).attempts
        scheduler.release(self.conn, self.lease)

        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            self.invoke("--kind", "claude")
            self.invoke("--kind", "claude")

        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.herdr.agents["clouddev"]["agent"], "claude")
        self.assertEqual(self.herdr.argv, ["--model", self.MODEL])
        self.assertNotIn("--auto", self.herdr.argv)
        self.assertNotIn("--dangerously-skip-permissions", self.herdr.argv)
        self.assertIn(attempt.id, self.herdr.prompt)
        native_rows = self.conn.execute(
            "SELECT native_session_id, backend FROM sessions WHERE attempt_id=?",
            (attempt.id,),
        ).fetchall()
        self.assertEqual(len(native_rows), 1)
        self.assertEqual(native_rows[0][0], self.NATIVE_UUID)
        self.assertEqual(native_rows[0][1], "claude")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)

    def test_environment_contamination_fails_closed_before_herdr_without_leaking_secrets(self):
        scheduler.release(self.conn, self.lease)
        cases = (
            ("ANTHROPIC_BASE_URL", "https://evil.example/SECRET_ENDPOINT_MARKER_1"),
            ("ANTHROPIC_AUTH_TOKEN", "tok-SECRET_AUTH_MARKER_2"),
            ("CLAUDE_CODE_USE_BEDROCK", "1-SECRET_BEDROCK_MARKER_3"),
            ("HTTPS_PROXY", "http://user:SECRET_PROXY_MARKER_4@127.0.0.1:9999"),
            ("ANTHROPIC_API_KEY", "sk-ant-SECRET_API_KEY_MARKER_5"),
            ("CLAUDE_CODE_USE_VERTEX", "SECRET_VERTEX_MARKER_6"),
        )
        for env_name, secret_val in cases:
            with self.subTest(env_name=env_name):
                with mock.patch.dict(os.environ, {env_name: secret_val}, clear=False):
                    err = self.invoke("--kind", "claude", expected=1)
                self.assertIn("claude_cloud_env_forbidden", err)
                self.assertIn(env_name, err)
                self.assertNotIn(secret_val, err)
                self.assertEqual(self.herdr.effects, [])
                self.assertEqual(
                    self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0
                )
                all_events = "\n".join(
                    str(row[0]) for row in self.conn.execute("SELECT payload_json FROM events").fetchall()
                )
                self.assertNotIn(secret_val, all_events)

    def test_unapproved_versions_are_refused_by_real_compatible_versions(self):
        scheduler.release(self.conn, self.lease)
        for rejected in (
            self.UNAPPROVED_VERSION,
            "2.1.348",
            "2.1.353",
            "3.0.0 (Claude Code)",
        ):
            with self.subTest(rejected=rejected):
                snap = self._record_claude_harness(rejected)
                self.assertEqual(snap.health, "unsupported")
                self.assertEqual(snap.reason_code, "adapter_pending_version_seen")
                err = self.invoke("--kind", "claude", expected=1)
                self.assertIn("cloud_route_unavailable", err)
                self.assertEqual(self.herdr.effects, [])
                self.assertEqual(
                    self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0
                )

    def test_missing_and_symlinked_claude_skill_refused(self):
        scheduler.release(self.conn, self.lease)
        skill_md = self.root / ".claude/skills/teamcraft-ceo/SKILL.md"
        original_bytes = skill_md.read_bytes()

        # Missing SKILL.md -> probe stays unsupported -> launch fails closed.
        skill_md.unlink()
        for version in (self.PINNED_VERSION, self.PINNED_VERSION_353):
            with self.subTest(case="missing", version=version):
                snap_missing = self._record_claude_harness(version)
                self.assertEqual(snap_missing.health, "unsupported")
                self.assertEqual(snap_missing.discovery["skill_rules"], "unsupported")
                self.assertIn("cloud_route_unavailable", self.invoke("--kind", "claude", expected=1))
                self.assertEqual(self.herdr.effects, [])

        # Symlinked SKILL.md -> probe stays unsupported -> launch fails closed.
        outside = self.root / "outside-skill.md"
        outside.write_bytes(original_bytes)
        skill_md.symlink_to(outside)
        for version in (self.PINNED_VERSION, self.PINNED_VERSION_353):
            with self.subTest(case="symlink", version=version):
                snap_sym = self._record_claude_harness(version)
                self.assertEqual(snap_sym.health, "unsupported")
                self.assertEqual(snap_sym.discovery["skill_rules"], "unsupported")
                self.assertIn("cloud_route_unavailable", self.invoke("--kind", "claude", expected=1))
                self.assertEqual(self.herdr.effects, [])
                self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_stale_probe_budget_provider_user_args_and_lost_lease_fail_closed(self):
        # 1. User --agent-arg refused without echoing secret marker.
        secret_arg = "sk-ant-USER-ARG-SECRET-MARKER"
        err = self.invoke("--kind", "claude", "--agent-arg", secret_arg, expected=1)
        self.assertIn("--agent-arg", err)
        self.assertNotIn(secret_arg, err)
        self.assertEqual(self.herdr.effects, [])

        # 2. Non-anthropic provider refused at build_routed_launch_args.
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "anthropic"):
            TEAMCTL.build_routed_launch_args(
                self.root, role="developer", kind="claude", user_args=(),
                selection=router.RouteSelection("claude", "openai", self.MODEL),
                cloud=True,
            )

        # 3. Stale probe refused before any Herdr effect.
        scheduler.release(self.conn, self.lease)
        later = self.now + timedelta(minutes=6)
        with mock.patch.object(scheduler.SystemClock, "now", return_value=later):
            stale_err = self.invoke("--kind", "claude", expected=1)
        self.assertIn("cloud_route_unavailable", stale_err)
        self.assertEqual(self.herdr.effects, [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

        # 4. Budget exceeded (100 + 20 + projected 50 = 170 > 150) -> refused.
        usage.record_usage(
            self.conn, self.pid,
            usage.UsageRecord(
                role="worker", source="billing", precision="exact",
                task_id=self.task.id, input_tokens=20,
                recorded_at=self.now.isoformat(),
            ),
        )
        self.assertIn("budget", self.invoke("--kind", "claude", expected=1))
        self.assertEqual(self.herdr.effects, [])

        # 5. Unknown budget (usage with NULL tokens) -> refused before any Herdr effect.
        usage.record_usage(
            self.conn, self.pid,
            usage.UsageRecord(
                role="worker", source="billing", precision="unavailable",
                task_id=self.task.id, input_tokens=None,
                recorded_at=self.now.isoformat(),
            ),
        )
        self.assertIn("budget", self.invoke("--kind", "claude", expected=1))
        self.assertEqual(self.herdr.effects, [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_lost_lease_during_prompt_never_resends(self):
        scheduler.release(self.conn, self.lease)

        def lose_lease():
            active = leader.current_lease(self.conn, leader.project_scope(self.pid))
            scheduler.release(self.conn, active)

        self.herdr.after["prompt"] = lose_lease
        self.invoke("--kind", "claude", expected=1)
        self.invoke("--kind", "claude")
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(
            self.conn.execute(
                "SELECT state FROM commands WHERE kind=?",
                (runtime_adapter.STAGE_PROMPT,),
            ).fetchone()[0],
            "unknown",
        )

    def _run_cli(self, argv, *, expected=0):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = TEAMCTL.main(argv)
            self.assertEqual(code, expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_start_ambiguous_resume_inspect_send_complete_activates_attempt(self):
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog,
            transports=(scheduler.CloudTransport("claude"),),
        ).attempts
        scheduler.release(self.conn, self.lease)

        def fail_start_not_ready():
            raise TEAMCTL.HerdrCommandError(
                ["herdr", "agent", "start"], 1,
                json.dumps({"error": {"code": "agent_not_ready", "message": "Trust this folder?"}}),
            )

        self.herdr.after["start"] = fail_start_not_ready
        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            err = self.invoke("--kind", "claude", expected=1)
        self.assertIn("agent start is ambiguous", err)
        self.assertEqual(self.herdr.effects, ["split", "start"])

        member = runtime_adapter.team_view(self.conn)["members"]["clouddev"]
        self.assertEqual(member["phase"], "start_ambiguous")
        self.assertEqual(
            self.conn.execute(
                "SELECT state FROM commands WHERE kind=?",
                (runtime_adapter.STAGE_START,),
            ).fetchone()[0],
            "unknown",
        )
        attempt_row = domain.get_attempt(self.conn, attempt.id)
        self.assertEqual(attempt_row.status, "starting")
        self.assertIsNone(attempt_row.started_at)

        # Resume --prompt-action inspect: confirms STAGE_START, advances to
        # agent_started, activates Attempt (sets started_at), without sending prompt.
        self.herdr.after.pop("start", None)
        self._run_cli(["resume", "clouddev", "--prompt-action", "inspect", "--cwd", str(self.root)])
        self.assertEqual(self.herdr.effects, ["split", "start"])
        member = runtime_adapter.team_view(self.conn)["members"]["clouddev"]
        self.assertEqual(member["phase"], "agent_started")
        self.assertIsNone(member["error"])
        self.assertEqual(
            self.conn.execute(
                "SELECT state FROM commands WHERE kind=?",
                (runtime_adapter.STAGE_START,),
            ).fetchone()[0],
            "confirmed",
        )
        attempt_row = domain.get_attempt(self.conn, attempt.id)
        self.assertEqual(attempt_row.status, "active")
        self.assertIsNotNone(attempt_row.started_at)
        first_started_at = attempt_row.started_at

        # Repeated inspect is idempotent and does not send prompt or alter started_at.
        self._run_cli(["resume", "clouddev", "--prompt-action", "inspect", "--cwd", str(self.root)])
        self.assertEqual(self.herdr.effects, ["split", "start"])
        attempt_row = domain.get_attempt(self.conn, attempt.id)
        self.assertEqual(attempt_row.status, "active")
        self.assertEqual(attempt_row.started_at, first_started_at)

        # Resume --prompt-action send submits the prompt.
        self._run_cli(["resume", "clouddev", "--prompt-action", "send", "--cwd", str(self.root)])
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        member = runtime_adapter.team_view(self.conn)["members"]["clouddev"]
        self.assertEqual(member["phase"], "prompt_submitted")

        # Complete succeeds without IllegalTransitionError: Attempt=finished, Task=review.
        self._run_cli(["complete", "clouddev", "--cwd", str(self.root)])
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "finished")
        self.assertEqual(domain.get_task(self.conn, self.task.id).status, "verifying")

    def test_start_ambiguous_resume_direct_send_and_complete(self):
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog,
            transports=(scheduler.CloudTransport("claude"),),
        ).attempts
        scheduler.release(self.conn, self.lease)

        def fail_start_not_ready():
            raise TEAMCTL.HerdrCommandError(
                ["herdr", "agent", "start"], 1,
                json.dumps({"error": {"code": "agent_not_ready", "message": "Trust this folder?"}}),
            )

        self.herdr.after["start"] = fail_start_not_ready
        with mock.patch.object(dispatch_routing, "decide", side_effect=AssertionError):
            self.invoke("--kind", "claude", expected=1)
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "starting")
        self.assertIsNone(domain.get_attempt(self.conn, attempt.id).started_at)

        # Direct resume --prompt-action send (without prior inspect) activates
        # Attempt before submitting prompt.
        self.herdr.after.pop("start", None)
        self._run_cli(["resume", "clouddev", "--prompt-action", "send", "--cwd", str(self.root)])
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        member = runtime_adapter.team_view(self.conn)["members"]["clouddev"]
        self.assertEqual(member["phase"], "prompt_submitted")
        attempt_row = domain.get_attempt(self.conn, attempt.id)
        self.assertEqual(attempt_row.status, "active")
        self.assertIsNotNone(attempt_row.started_at)

        self._run_cli(["complete", "clouddev", "--cwd", str(self.root)])
        self.assertEqual(domain.get_attempt(self.conn, attempt.id).status, "finished")
        self.assertEqual(domain.get_task(self.conn, self.task.id).status, "verifying")


class LocalScheduledReservationTests(unittest.TestCase):
    """Offline regression tests for local routed reservations and scheduled CLI."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-local-sched-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        fresh_start.initialize_project_root(str(self.root))
        (self.root / ".opencode" / "agents").mkdir(parents=True)
        (self.root / ".opencode" / "agents" / "herdr-developer.md").write_text(
            "# developer\n", encoding="utf-8"
        )
        folder = self.root / ".teamcraft"
        self.local_entry = dispatch_routing.CatalogEntry(
            "opencode", "razer", "qwen4-35b-a3b", "local", 1, 0,
        )
        self.cloud_entry = dispatch_routing.CatalogEntry(
            "codex", "openai", "gpt-test", "cloud", 3, 10,
        )
        self.catalog = (self.local_entry, self.cloud_entry)
        (folder / "routes.json").write_text(
            json.dumps([e.payload() for e in self.catalog]), encoding="utf-8"
        )
        self.conn = storage.connect(folder / "teamcraft.db")
        self.addCleanup(self.conn.close)
        self.pid = runtime_adapter.ensure_project(self.conn, str(self.root))
        self.lease = scheduler.acquire_or_renew(self.conn, self.pid, "local-fixture", ttl_seconds=600)
        self.now = datetime.now(timezone.utc)
        self.times = (self.now.isoformat(), (self.now + timedelta(minutes=5)).isoformat())
        self.opencode_harness = providers.CapabilitySnapshot(
            "harness", "opencode", "2.2.6", None, (), {},
            {"event_stream": "unknown", "prompt_ack": "unknown"},
            "healthy", "ok", "local_process", *self.times,
        )
        self.razer_provider = providers.CapabilitySnapshot(
            "provider", "razer", "1.0", "openai_compatible", ("qwen4-35b-a3b",),
            {"model_catalog": "supported"},
            {"inference_request": "unknown", "event_stream": "unsupported", "prompt_ack": "unsupported"},
            "healthy", "ok", "http://127.0.0.1:8080/v1/models", *self.times,
        )
        self.codex_harness = providers.CapabilitySnapshot(
            "harness", "codex", "1.0", None, (), {},
            {"event_stream": "supported", "prompt_ack": "supported"},
            "healthy", "ok", "local_process", *self.times,
        )
        self.openai_provider = providers.CapabilitySnapshot(
            "provider", "openai", None, "openai", ("gpt-test",),
            {"model_catalog": "unknown", "session_ledger": "supported"},
            {"inference_request": "supported", "event_stream": "unknown", "prompt_ack": "unknown"},
            "healthy", "ledger_attested", "harness_ledger/codex/" + "b" * 64, *self.times,
        )
        for snap in (self.opencode_harness, self.razer_provider,
                     self.codex_harness, self.openai_provider):
            providers.record_capability_probe(self.conn, self.pid, snap)

        self.herdr = FakeHerdr()
        self.herdr.native_session_id = "ses_" + "a" * 26
        self.split_extras: list[tuple[str, ...]] = []
        orig_split = self.herdr.split_pane
        orig_start = self.herdr.start_agent

        def recording_split(parent, direction, cwd, extra=()):
            self.split_extras.append(tuple(extra))
            return orig_split(parent, direction, cwd, extra=extra)

        def opencode_start(name, kind, pane, timeout, argv):
            orig_start(name, kind, pane, timeout, argv)
            if kind == "opencode" and name in self.herdr.agents:
                self.herdr.agents[name]["agent_session"] = {
                    "agent": "opencode",
                    "kind": "id",
                    "source": "herdr:opencode",
                    "value": self.herdr.native_session_id,
                }

        self.herdr.split_pane = recording_split
        self.herdr.start_agent = opencode_start
        timer = mock.patch.object(TEAMCTL, "time", PollClock())
        timer.start()
        self.addCleanup(timer.stop)
        ceo = SimpleNamespace(state="initialized", teamcraft_session_id="ceo-local")
        for obj, method, value in (
            (scheduler.ceo_initialization, "require_initialized", ceo),
            (TEAMCTL.StateStore, "require_ceo_initialized", ceo),
            (TEAMCTL, "current_session_identity", {"socket_path": "/fake/herdr"}),
            (TEAMCTL, "_herdr_adapter", self.herdr),
            (TEAMCTL, "require_herdr", None),
            (TEAMCTL, "preflight_kind", None),
        ):
            patch = mock.patch.object(obj, method, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def _ready_task(self, title="local work", *, risk="normal", ownership='["src/local/**"]'):
        task = domain.create_task(self.conn, self.pid, title, ownership_json=ownership, risk=risk)
        domain.recompute_ready(self.conn, self.pid)
        return domain.get_task(self.conn, task.id)

    def _invoke_cli(self, task_id, *extra, name="localdev", expected=0):
        args = ["launch", "--role", "developer", "--name", name, "--route",
                "--scheduled-task-id", task_id, "--cwd", str(self.root), *extra]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(TEAMCTL.main(args), expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_dispatch_ready_route_local_commits_local_route_without_cloud_reserved(self):
        task = self._ready_task()
        result = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog, route_local=True, only_task_id=task.id,
        )
        self.assertEqual(len(result.attempts), 1)
        attempt = result.attempts[0]
        expected_sel = router.RouteSelection("opencode", "razer", "qwen4-35b-a3b")
        self.assertEqual(
            scheduler.get_reserved_local_selection(self.conn, self.pid, attempt.id),
            expected_sel,
        )
        self.assertIsNone(
            scheduler.get_reserved_cloud_selection(self.conn, self.pid, attempt.id)
        )
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM events WHERE kind=?",
                              (scheduler.CLOUD_RESERVED_EVENT,)).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM events WHERE kind=?",
                              (scheduler.CLOUD_DECISION_EVENT,)).fetchone()[0],
            0,
        )
        # Verify harness_usage derives cloud=False, locality="local" from route.decided.
        from teamcraft import harness_usage
        self.assertEqual(
            harness_usage._route_identity(self.conn, self.pid, attempt, "opencode"),
            (False, "local"),
        )

    def test_dispatch_ready_route_local_defers_high_risk_sensitive_tag_and_stale_probe(self):
        high_task = self._ready_task("high risk work", risk="high", ownership='["src/high/**"]')
        high_res = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=2,
            catalog=self.catalog, route_local=True, only_task_id=high_task.id,
        )
        self.assertEqual(high_res.attempts, ())
        self.assertEqual(high_res.deferred[0].reason, "local_route_requires_cloud_approval")

        normal_task = self._ready_task("cred work", risk="normal", ownership='["src/cred/**"]')
        tag_res = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=2,
            catalog=self.catalog, route_local=True, local_tags=("credential",),
            only_task_id=normal_task.id,
        )
        self.assertEqual(tag_res.attempts, ())
        self.assertEqual(tag_res.deferred[0].reason, "local_route_requires_cloud_approval")

        no_cat = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=2,
            catalog=(), route_local=True, only_task_id=normal_task.id,
        )
        self.assertEqual(no_cat.attempts, ())
        self.assertEqual(no_cat.deferred[0].reason, "local_catalog_required")

        # Stale local provider snapshot -> fail-closed defer.
        stale_past = (self.now - timedelta(minutes=10)).isoformat()
        stale_end = (self.now - timedelta(minutes=5)).isoformat()
        providers.record_capability_probe(
            self.conn, self.pid,
            replace(self.razer_provider, observed_at=stale_past, valid_until=stale_end),
        )
        stale_res = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=2,
            catalog=self.catalog, route_local=True, only_task_id=normal_task.id,
        )
        self.assertEqual(stale_res.attempts, ())
        self.assertTrue(stale_res.deferred)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_scheduled_local_cli_end_to_end_and_idempotent_replay(self):
        task = self._ready_task()
        scheduler.release(self.conn, self.lease)
        out1, _ = self._invoke_cli(task.id, "--kind", "opencode")
        payload = json.loads(out1)
        self.assertEqual(payload["task_id"], task.id)
        attempt_id = payload["attempt_id"]
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.herdr.agents["localdev"]["agent"], "opencode")
        # OPENCODE_CONFIG_CONTENT carries razer/qwen4-35b-a3b.
        env_arg = next(a for a in self.split_extras[0] if a.startswith("OPENCODE_CONFIG_CONTENT="))
        config = json.loads(env_arg.split("=", 1)[1])
        self.assertEqual(config["model"], "razer/qwen4-35b-a3b")
        self.assertEqual(config["agents"]["herdr-developer"]["model"], "razer/qwen4-35b-a3b")
        self.assertIn(attempt_id, self.herdr.prompt)

        # Repeated invocation is idempotent (inspect only; does not re-send prompt).
        self._invoke_cli(task.id, "--kind", "opencode")
        self.assertEqual(self.herdr.effects, ["split", "start", "prompt"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)

        from teamcraft import harness_usage
        attempt_obj = domain.get_attempt(self.conn, attempt_id)
        self.assertEqual(
            harness_usage._route_identity(self.conn, self.pid, attempt_obj, "opencode"),
            (False, "local"),
        )

    def test_scheduled_local_cli_fail_closed_guards_zero_side_effects(self):
        task = self._ready_task("guard work")
        high_task = self._ready_task("high guard", risk="high", ownership='["src/h/**"]')
        other_project = domain.create_project(self.conn, "other", str(self.root / "other"))
        other_task = domain.create_task(self.conn, other_project.id, "foreign", ownership_json='["src/o/**"]')
        scheduler.release(self.conn, self.lease)

        cases = [
            (other_task.id, ()),
            (task.id, ("--kind", "codex")),
            (task.id, ("--agent-arg=--model=evil",)),
            (task.id, ("--opencode-model", "razer/other")),
            (task.id, ("--route-risk", "high")),
            (task.id, ("--route-tag", "credential")),
            (high_task.id, ()),
        ]
        for tid, extra in cases:
            with self.subTest(task_id=tid, extra=extra):
                self._invoke_cli(tid, *extra, expected=1)
        self.assertFalse(self.herdr.effects)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_launch_reserved_local_guards_refuse_overrides_and_duplicates(self):
        task = self._ready_task("direct launch_reserved")
        attempt, = scheduler.dispatch_ready(
            self.conn, self.pid, self.lease, concurrency_limit=1,
            catalog=self.catalog, route_local=True, only_task_id=task.id,
        ).attempts
        store = TEAMCTL.StateStore(self.root)
        session = {"socket_path": "/fake/herdr"}
        base_member = {
            "name": "localdev", "role": "developer", "responsibility": "dev",
            "kind": "opencode", "task": "ignored", "ownership": ["src/local/**"],
            "read_only": False, "cwd": str(self.root), "from_pane_id": "p0",
            "agent_session": None, "direction": "right", "start_timeout_ms": 15000,
            "live_state": "missing", "created_at": 1, "updated_at": 1, "error": None,
        }
        bad_variants = [
            {**base_member, "role": "ceo"},
            {**base_member, "kind": "codex"},
            {**base_member, "opencode_model": "razer/other"},
            {**base_member, "opencode_config_content": "{}"},
            {**base_member, "agent_args": ["--model=evil"]},
        ]
        for variant in bad_variants:
            with self.assertRaises(TEAMCTL.TeamctlError):
                TEAMCTL.launch_reserved(
                    store, session, variant, task_id=task.id,
                    attempt_id=attempt.id, lease=self.lease,
                )
        self.assertFalse(self.herdr.effects)


class OpenCodeV2StandaloneLaunchTests(unittest.TestCase):
    """Regression coverage for OpenCode v2 --standalone injection vs v1 omission."""

    def _setup_project(self, *, opencode_version: str):
        tmp = tempfile.TemporaryDirectory(prefix="tc-oc-standalone-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        fresh_start.initialize_project_root(str(root))
        (root / ".opencode" / "agents").mkdir(parents=True)
        (root / ".opencode" / "agents" / "herdr-developer.md").write_text(
            "# developer\n", encoding="utf-8"
        )
        folder = root / ".teamcraft"
        local_entry = dispatch_routing.CatalogEntry(
            "opencode", "razer", "qwen4-35b-a3b", "local", 1, 0,
        )
        cloud_entry = dispatch_routing.CatalogEntry(
            "opencode", "deepseek", "deepseek-flash", "cloud", 3, 10,
        )
        catalog = (local_entry, cloud_entry)
        (folder / "routes.json").write_text(
            json.dumps([e.payload() for e in catalog]), encoding="utf-8"
        )
        conn = storage.connect(folder / "teamcraft.db")
        self.addCleanup(conn.close)
        pid = runtime_adapter.ensure_project(conn, str(root))
        lease = scheduler.acquire_or_renew(conn, pid, "oc-fixture", ttl_seconds=600)
        now = datetime.now(timezone.utc)
        times = (now.isoformat(), (now + timedelta(minutes=5)).isoformat())
        snaps = (
            providers.CapabilitySnapshot(
                "harness", "opencode", opencode_version, None, (), {},
                {"event_stream": "supported", "prompt_ack": "supported"},
                "healthy", "ok", "local_process", *times,
            ),
            providers.CapabilitySnapshot(
                "provider", "razer", "1.0", "openai_compatible", ("qwen4-35b-a3b",),
                {"model_catalog": "supported"},
                {"inference_request": "unknown", "event_stream": "unsupported",
                 "prompt_ack": "unsupported"},
                "healthy", "ok", "http://127.0.0.1:8080/v1/models", *times,
            ),
            providers.CapabilitySnapshot(
                "provider", "deepseek", None, "deepseek", ("deepseek-flash",),
                {"model_catalog": "unknown", "session_ledger": "supported"},
                {"inference_request": "supported", "event_stream": "unknown",
                 "prompt_ack": "unknown"},
                "healthy", "ledger_attested", "harness_ledger/opencode/" + "d" * 64, *times,
            ),
        )
        for snap in snaps:
            providers.record_capability_probe(conn, pid, snap)

        herdr = FakeHerdr()
        herdr.native_session_id = "ses_" + "b" * 26
        split_extras: list[tuple[str, ...]] = []
        orig_split = herdr.split_pane
        orig_start = herdr.start_agent

        def recording_split(parent, direction, cwd, extra=()):
            split_extras.append(tuple(extra))
            return orig_split(parent, direction, cwd, extra=extra)

        def opencode_start(name, kind, pane, timeout, argv):
            orig_start(name, kind, pane, timeout, argv)
            if kind == "opencode" and name in herdr.agents:
                herdr.agents[name]["agent_session"] = {
                    "agent": "opencode",
                    "kind": "id",
                    "source": "herdr:opencode",
                    "value": herdr.native_session_id,
                }

        herdr.split_pane = recording_split
        herdr.start_agent = opencode_start
        ceo = SimpleNamespace(state="initialized", teamcraft_session_id="ceo-oc")
        patches = [
            mock.patch.object(TEAMCTL, "time", PollClock()),
            mock.patch.object(scheduler.ceo_initialization, "require_initialized", return_value=ceo),
            mock.patch.object(TEAMCTL.StateStore, "require_ceo_initialized", return_value=ceo),
            mock.patch.object(TEAMCTL, "current_session_identity", return_value={"socket_path": "/fake/herdr"}),
            mock.patch.object(TEAMCTL, "_herdr_adapter", return_value=herdr),
            mock.patch.object(TEAMCTL, "require_herdr", return_value=None),
            mock.patch.object(TEAMCTL, "preflight_kind", return_value=None),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return SimpleNamespace(
            root=root, conn=conn, pid=pid, lease=lease, catalog=catalog,
            herdr=herdr, split_extras=split_extras, times=times,
        )

    def _run_scheduled_cli(self, env, task_id: str, name: str) -> dict:
        args = [
            "launch", "--role", "developer", "--name", name, "--route",
            "--scheduled-task-id", task_id, "--kind", "opencode",
            "--cwd", str(env.root),
        ]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(TEAMCTL.main(args), 0, err.getvalue())
        return json.loads(out.getvalue())

    def test_opencode_v2_scheduled_cloud_launch_emits_standalone_and_passes_harness_usage(self):
        env = self._setup_project(opencode_version="opencode v2.6.6")
        task = domain.create_task(
            env.conn, env.pid, "cloud oc v2", ownership_json='["src/cloud/**"]'
        )
        domain.recompute_ready(env.conn, env.pid)
        task = domain.get_task(env.conn, task.id)
        limits = escalation.BudgetLimits(max_input_tokens=150)
        scheduler.configure_cloud_budget(
            env.conn, env.pid, env.lease, limits=limits, actor="owner", reason="oc cap"
        )
        selection = router.RouteSelection("opencode", "deepseek", "deepseek-flash")
        scheduler.approve_cloud_escalation(
            env.conn, env.pid, task.id, selection=selection, limits=limits,
            actor="ceo:ceo-oc", reason="cloud opencode v2",
            idempotency_key="oc-v2-cloud", lease=env.lease,
            ceo_session_id="ceo-oc", expected_version=task.version,
            projected=escalation.TokenUsage(input_tokens=50), catalog=env.catalog,
        )
        usage.record_usage(env.conn, env.pid, usage.UsageRecord(
            role="worker", source="billing", precision="exact", task_id=task.id,
            input_tokens=100, recorded_at=env.times[0],
        ))
        scheduler.release(env.conn, env.lease)

        payload = self._run_scheduled_cli(env, task.id, "cloudoc")
        self.assertEqual(env.herdr.argv, ["--auto", "--standalone"])
        persisted_args = json.loads(env.conn.execute(
            "SELECT agent_args_json FROM members WHERE name='cloudoc'"
        ).fetchone()[0])
        self.assertEqual(persisted_args, ["--auto", "--standalone"])
        env_arg = next(a for a in env.split_extras[0] if a.startswith("OPENCODE_CONFIG_CONTENT="))
        config = json.loads(env_arg.split("=", 1)[1])
        self.assertEqual(config["model"], "deepseek/deepseek-flash")

        from teamcraft import harness_usage
        attempt_obj = replace(
            domain.get_attempt(env.conn, payload["attempt_id"]),
            finished_at=env.times[1],
        )
        ident = harness_usage._identity(env.conn, env.pid, attempt_obj)
        self.assertIsNone(ident.reason)
        self.assertEqual(ident.harness, "opencode")
        self.assertEqual(ident.native, env.herdr.native_session_id)
        self.assertEqual(ident.locality, "cloud")
        self.assertTrue(ident.applicable)
        self.assertEqual(
            ident.selection,
            {"harness": "opencode", "provider": "deepseek", "model": "deepseek-flash"},
        )

    def test_opencode_v2_scheduled_local_launch_emits_standalone_and_passes_harness_usage(self):
        env = self._setup_project(opencode_version="opencode v2.6.6")
        task = domain.create_task(
            env.conn, env.pid, "local oc v2", ownership_json='["src/local/**"]'
        )
        domain.recompute_ready(env.conn, env.pid)
        scheduler.release(env.conn, env.lease)

        payload = self._run_scheduled_cli(env, task.id, "localoc")
        self.assertEqual(env.herdr.argv, ["--auto", "--standalone"])
        persisted_args = json.loads(env.conn.execute(
            "SELECT agent_args_json FROM members WHERE name='localoc'"
        ).fetchone()[0])
        self.assertEqual(persisted_args, ["--auto", "--standalone"])
        env_arg = next(a for a in env.split_extras[0] if a.startswith("OPENCODE_CONFIG_CONTENT="))
        config = json.loads(env_arg.split("=", 1)[1])
        self.assertEqual(config["model"], "razer/qwen4-35b-a3b")

        from teamcraft import harness_usage
        attempt_obj = replace(
            domain.get_attempt(env.conn, payload["attempt_id"]),
            finished_at=env.times[1],
        )
        ident = harness_usage._identity(env.conn, env.pid, attempt_obj)
        self.assertIsNone(ident.reason)
        self.assertEqual(ident.harness, "opencode")
        self.assertEqual(ident.native, env.herdr.native_session_id)
        self.assertEqual(ident.locality, "local")
        self.assertTrue(ident.applicable)
        self.assertEqual(
            ident.selection,
            {"harness": "opencode", "provider": "razer", "model": "qwen4-35b-a3b"},
        )

    def test_opencode_v1_scheduled_cloud_and_local_launch_omit_standalone(self):
        for version in ("1.18.29", "1.0"):
            with self.subTest(version=version, mode="local"):
                env = self._setup_project(opencode_version=version)
                task = domain.create_task(
                    env.conn, env.pid, f"local oc {version}", ownership_json='["src/local/**"]'
                )
                domain.recompute_ready(env.conn, env.pid)
                scheduler.release(env.conn, env.lease)
                self._run_scheduled_cli(env, task.id, "localoc")
                self.assertEqual(env.herdr.argv, ["--auto"])

            with self.subTest(version=version, mode="cloud"):
                env = self._setup_project(opencode_version=version)
                task = domain.create_task(
                    env.conn, env.pid, f"cloud oc {version}", ownership_json='["src/cloud/**"]'
                )
                domain.recompute_ready(env.conn, env.pid)
                task = domain.get_task(env.conn, task.id)
                limits = escalation.BudgetLimits(max_input_tokens=150)
                scheduler.configure_cloud_budget(
                    env.conn, env.pid, env.lease, limits=limits, actor="owner", reason="oc cap"
                )
                selection = router.RouteSelection("opencode", "deepseek", "deepseek-flash")
                scheduler.approve_cloud_escalation(
                    env.conn, env.pid, task.id, selection=selection, limits=limits,
                    actor="ceo:ceo-oc", reason="cloud opencode v1",
                    idempotency_key=f"oc-v1-{version}", lease=env.lease,
                    ceo_session_id="ceo-oc", expected_version=task.version,
                    projected=escalation.TokenUsage(input_tokens=50), catalog=env.catalog,
                )
                usage.record_usage(env.conn, env.pid, usage.UsageRecord(
                    role="worker", source="billing", precision="exact", task_id=task.id,
                    input_tokens=100, recorded_at=env.times[0],
                ))
                scheduler.release(env.conn, env.lease)
                self._run_scheduled_cli(env, task.id, "cloudoc")
                self.assertEqual(env.herdr.argv, ["--auto"])
