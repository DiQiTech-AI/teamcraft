"""B4 approval and CEO handoff contracts.

The scheduler owns the transaction.  These tests intentionally exercise its
public surfaces directly so the durable Command/Event records remain the
acceptance boundary regardless of which trusted CLI invokes them.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from teamcraft import (dispatch_routing, domain, escalation, leader, router,
                       scheduler, storage, wake)
from teamcraft.errors import ConflictError, ValidationError, VersionConflictError


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)

    def now(self):
        return self.value


class B4ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.db = Path(self.tmp.name) / "b4.sqlite"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(self.conn, "b4", "/repo/b4",
                                             clock=self.clock)
        self.lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id), "b4",
            ttl_seconds=600, clock=self.clock)
        self.task = domain.create_task(
            self.conn, self.project.id, "review cloud route",
            ownership_json='["src/b4/**"]', clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, self.task.id, "dependencies_satisfied",
            expected_version=self.task.version, clock=self.clock)
        self.selection = router.RouteSelection("codex", "openai", "gpt-test")
        self.catalog = (dispatch_routing.CatalogEntry(
            "codex", "openai", "gpt-test", "cloud", 3, 0),)
        self.limits = escalation.BudgetLimits(max_input_tokens=1000,
                                              max_output_tokens=500,
                                              max_cost_microunits=9000)
        scheduler.configure_cloud_budget(
            self.conn, self.project.id, self.lease, limits=self.limits,
            actor="owner", reason="bounded B4 acceptance", clock=self.clock)
        self.ceo = SimpleNamespace(
            state="initialized", teamcraft_session_id="ceo-session-b4",
            protocol_version="1.1.0")
        self.init = mock.patch.object(scheduler.ceo_initialization,
                                      "require_initialized", return_value=self.ceo)
        self.route = mock.patch.object(
            scheduler.dispatch_routing, "decide",
            return_value=SimpleNamespace(
                locality="cloud", decision=SimpleNamespace(
                    selection=self.selection, override_audit=SimpleNamespace(applied=True))))
        self.init.start()
        self.route.start()
        self.addCleanup(self.init.stop)
        self.addCleanup(self.route.stop)

    def approval(self, **changes):
        args = dict(
            selection=self.selection, limits=self.limits,
            actor="ceo:ceo-session-b4", reason="bounded and reviewable",
            idempotency_key="b4-approval", lease=self.lease,
            ceo_session_id="ceo-session-b4", expected_version=self.task.version,
            projected=escalation.TokenUsage(input_tokens=100,
                                             output_tokens=40,
                                             total_tokens=140,
                                             cost_microunits=400),
            catalog=self.catalog, tags=(), required_capabilities=(), clock=self.clock,
        )
        args.update(changes)
        return scheduler.approve_cloud_escalation(
            self.conn, self.project.id, self.task.id, **args)

    def test_v2_approval_is_idempotent_and_binds_the_audit_payload(self):
        command, replayed = self.approval()
        self.assertFalse(replayed)
        self.assertEqual(command.state, "confirmed")
        again, replayed = self.approval()
        self.assertTrue(replayed)
        self.assertEqual(again.id, command.id)
        rows = self.conn.execute(
            "SELECT payload_json FROM events WHERE kind=? AND task_id=?",
            (scheduler.CLOUD_APPROVAL_EVENT, self.task.id)).fetchall()
        self.assertEqual(len(rows), 1)
        payload = json.loads(str(rows[0][0]))
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["ceo_session_id"], "ceo-session-b4")
        self.assertEqual(payload["task_version"], self.task.version)
        self.assertEqual(payload["next_attempt_no"], 1)
        binding = {
            "contract": "cloud-escalation-approval-v2",
            "project_id": self.project.id, "task_id": self.task.id,
            "selection": self.selection.__dict__, "limits": self.limits.payload(),
            "schema_version": 2, "task_version": self.task.version, "next_attempt_no": 1,
            "ceo_session_id": "ceo-session-b4",
            "catalog_digest": payload["catalog_digest"], "tags": [],
            "required_capabilities": [], "projected": payload["projected"],
            "actor": "ceo:ceo-session-b4", "reason": "bounded and reviewable",
        }
        encoded = json.dumps(binding, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        self.assertEqual(payload["binding_digest"], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM attempts WHERE task_id=?", (self.task.id,)
        ).fetchone()[0], 0)

    def test_stale_version_and_changed_replay_leave_no_new_approval(self):
        self.approval()
        with self.assertRaises((ConflictError, VersionConflictError)):
            self.approval(reason="changed", expected_version=self.task.version + 1)
        with self.assertRaises((ConflictError, VersionConflictError)):
            self.approval(expected_version=self.task.version + 1,
                          idempotency_key="b4-stale")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind=?", (scheduler.CLOUD_APPROVAL_EVENT,)
        ).fetchone()[0], 1)

    def test_needs_human_is_one_command_one_event_one_wake(self):
        command, replayed = scheduler.escalate_cloud_to_human(
            self.conn, self.project.id, self.task.id,
            expected_version=self.task.version, ceo_session_id="ceo-session-b4",
            reason="CEO cannot establish safe assumptions", idempotency_key="b4-review",
            lease=self.lease, clock=self.clock)
        self.assertFalse(replayed)
        self.assertEqual(command.kind, "cloud.review_requested")
        self.assertEqual(domain.get_task(self.conn, self.task.id).status, "needs_human")
        again, replayed = scheduler.escalate_cloud_to_human(
            self.conn, self.project.id, self.task.id,
            expected_version=self.task.version, ceo_session_id="ceo-session-b4",
            reason="CEO cannot establish safe assumptions", idempotency_key="b4-review",
            lease=self.lease, clock=self.clock)
        self.assertTrue(replayed)
        self.assertEqual(again.id, command.id)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind='escalation.cloud_needs_human'"
        ).fetchone()[0], 1)
        first = wake.ingest_events(self.conn, self.project.id, self.lease,
                                   clock=self.clock)
        second = wake.ingest_events(self.conn, self.project.id, self.lease,
                                    clock=self.clock)
        self.assertEqual(len(first.wakes), 1)
        self.assertEqual(len(second.wakes), 0)
        self.assertEqual(first.wakes[0].dedupe_key, "cloud-review:" + self.task.id)
        self.assertEqual(first.wakes[0].priority, 100)

    def test_critical_approval_is_referred_to_human_review(self):
        critical = domain.create_task(
            self.conn, self.project.id, "critical", risk="critical",
            ownership_json='["src/b4/critical/**"]', clock=self.clock)
        critical = domain.apply_task_event(
            self.conn, critical.id, "dependencies_satisfied",
            expected_version=critical.version, clock=self.clock)
        with self.assertRaisesRegex(ValidationError, "human_review_required"):
            scheduler.approve_cloud_escalation(
                self.conn, self.project.id, critical.id,
                selection=self.selection, limits=self.limits,
                actor="ceo:ceo-session-b4", reason="critical estimate",
                idempotency_key="b4-critical", lease=self.lease,
                ceo_session_id="ceo-session-b4", expected_version=critical.version,
                projected=escalation.TokenUsage(input_tokens=1, output_tokens=1,
                                                 total_tokens=2, cost_microunits=1),
                catalog=self.catalog, tags=(), required_capabilities=(), clock=self.clock)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE task_id=? AND kind=?",
            (critical.id, scheduler.CLOUD_APPROVAL_EVENT)).fetchone()[0], 0)

    def test_new_key_replaces_unconsumed_grant_in_event_sequence_order(self):
        first, _ = self.approval(idempotency_key="b4-first")
        second, replayed = self.approval(idempotency_key="b4-second",
                                        reason="new estimate after review")
        self.assertFalse(replayed)
        self.assertNotEqual(first.id, second.id)
        rows = self.conn.execute(
            "SELECT seq, payload_json FROM events WHERE kind=? AND task_id=? ORDER BY seq",
            (scheduler.CLOUD_APPROVAL_EVENT, self.task.id)).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertLess(rows[0][0], rows[1][0])
        latest = scheduler._latest_cloud_grant(self.conn, self.project.id, self.task.id)
        self.assertEqual(latest.approval.reason, "new estimate after review")
        self.assertEqual(json.loads(str(rows[1][1]))["reason"],
                         "new estimate after review")

    def test_inflight_attempt_refuses_handoff_but_unknown_is_preserved(self):
        inflight = domain.create_attempt(
            self.conn, self.task.id, expected_version=self.task.version,
            clock=self.clock)
        running = domain.get_task(self.conn, self.task.id)
        with self.assertRaises(ConflictError):
            scheduler.escalate_cloud_to_human(
                self.conn, self.project.id, self.task.id,
                expected_version=running.version, ceo_session_id="ceo-session-b4",
                reason="must settle runtime first", idempotency_key="b4-inflight",
                lease=self.lease, clock=self.clock)
        domain.transition_attempt(self.conn, inflight.id, "start", clock=self.clock)
        domain.transition_attempt(self.conn, inflight.id, "activated", clock=self.clock)
        domain.transition_attempt(self.conn, inflight.id, "runtime_lost", clock=self.clock)
        command, replayed = scheduler.escalate_cloud_to_human(
            self.conn, self.project.id, self.task.id,
            expected_version=running.version, ceo_session_id="ceo-session-b4",
            reason="unknown runtime needs human review", idempotency_key="b4-unknown",
            lease=self.lease, clock=self.clock)
        self.assertFalse(replayed)
        self.assertEqual(command.state, "confirmed")
        self.assertEqual(domain.get_task(self.conn, self.task.id).status, "needs_human")
        self.assertEqual(domain.get_attempt(self.conn, inflight.id).status, "unknown")

    def test_cross_project_and_stale_lease_write_no_approval(self):
        other = domain.create_project(self.conn, "other", "/repo/other", clock=self.clock)
        other_task = domain.create_task(
            self.conn, other.id, "foreign", ownership_json='["src/other/**"]',
            clock=self.clock)
        other_task = domain.apply_task_event(
            self.conn, other_task.id, "dependencies_satisfied",
            expected_version=other_task.version, clock=self.clock)
        with self.assertRaises(ValidationError):
            scheduler.approve_cloud_escalation(
                self.conn, self.project.id, other_task.id,
                selection=self.selection, limits=self.limits,
                actor="ceo:ceo-session-b4", reason="foreign task",
                idempotency_key="b4-foreign", lease=self.lease,
                ceo_session_id="ceo-session-b4", expected_version=other_task.version,
                projected=escalation.TokenUsage(input_tokens=1, output_tokens=1,
                                                 total_tokens=2, cost_microunits=1),
                catalog=self.catalog, clock=self.clock)
        leader.release(self.conn, self.lease.scope, self.lease.holder_id,
                       epoch=self.lease.epoch, clock=self.clock)
        with self.assertRaises(leader.StaleLeaderError):
            self.approval(idempotency_key="b4-stale-lease")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind=?", (scheduler.CLOUD_APPROVAL_EVENT,)
        ).fetchone()[0], 0)


    def test_latest_v1_remains_audit_only_and_cannot_revive_v2(self):
        self.approval()
        scheduler.approve_cloud_escalation(
            self.conn, self.project.id, self.task.id, selection=self.selection,
            limits=self.limits, actor="historical", reason="audit only",
            idempotency_key="legacy", lease=self.lease, clock=self.clock)
        latest = scheduler._latest_cloud_grant(self.conn, self.project.id, self.task.id)
        self.assertEqual(latest.approval.actor, "historical")
        self.assertIsNone(latest.projected)
        decision = scheduler.cloud_dispatch_decision(self.conn, self.project.id, self.task.id)
        self.assertEqual(decision.action, "denied")
        self.assertTrue(self.approval()[1])
        self.assertEqual(scheduler._latest_cloud_grant(
            self.conn, self.project.id, self.task.id), latest)

    def test_forged_actor_session_and_incomplete_projection(self):
        for changes in (dict(actor="owner"), dict(ceo_session_id="other", actor="ceo:other"),
                        dict(projected=escalation.TokenUsage(input_tokens=0))):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.approval(**changes)
        self.assertIsNone(scheduler._latest_cloud_grant(self.conn, self.project.id, self.task.id))

    def test_review_recovery_invalidates_grant_even_on_replay(self):
        initial, _ = self.approval()
        scheduler.escalate_cloud_to_human(
            self.conn, self.project.id, self.task.id, expected_version=self.task.version,
            ceo_session_id="ceo-session-b4", reason="uncertain", idempotency_key="review",
            lease=self.lease, clock=self.clock)
        review = domain.get_task(self.conn, self.task.id)
        ready = domain.apply_task_event(self.conn, self.task.id, "human_reconciled",
                                        expected_version=review.version, target="ready",
                                        clock=self.clock)
        self.assertEqual(self.approval(), (initial, True))
        decision = scheduler.cloud_dispatch_decision(self.conn, self.project.id, self.task.id)
        self.assertEqual(decision.reason_code, "cloud_approval_stale")
        renewed, reused = self.approval(expected_version=ready.version, idempotency_key="renew")
        self.assertFalse(reused)
        self.assertNotEqual(initial.id, renewed.id)
        grant = scheduler._latest_cloud_grant(self.conn, self.project.id, self.task.id)
        self.assertEqual(grant.binding["task_version"], ready.version)


class B4CliTests(unittest.TestCase):
    """Real bootstrap, project lease, route catalog and synthetic B1 evidence."""

    seed_provider = True

    def setUp(self):
        from test_ceo_initialization_m208 import CEOInitializationM208Tests
        from test_teamctl import _load_teamctl
        from test_providers_attested import AttestedProviderTests
        from teamcraft import ceo_initialization as init, providers

        self.cli = _load_teamctl()
        f = self.fixture = CEOInitializationM208Tests()
        self.addCleanup(f.doCleanups)
        # Match the CLI's canonical root even where /var aliases /private/var.
        with mock.patch.object(tempfile, "tempdir", str(Path(tempfile.gettempdir()).resolve())):
            f.setUp()
        self.conn = f.conn
        _, nonce = f.issue()
        init.mark_bootstrap_unknown(f.conn, f.project_id, nonce, lease=f.lease, clock=f.clock)
        self.ceo = init.record_bootstrap_submitted_assumed(
            f.conn, f.project_id, nonce, native_session_id="native-m208",
            session_state="working", lease=f.lease, clock=f.clock)
        scheduler.configure_cloud_budget(
            f.conn, f.project_id, f.lease, limits=escalation.BudgetLimits(max_input_tokens=10),
            actor="owner", reason="bounded", clock=f.clock)
        scheduler.release(f.conn, f.lease, clock=f.clock)
        entry = dict(harness="codex", provider="openai", model="gpt-6",
                     locality="cloud", assurance=3, cost_rank=0)
        self.catalog = self.cli._route_catalog_path(SimpleNamespace(), f.root)
        self.catalog.write_text(json.dumps([entry]))
        probes = self.probes = AttestedProviderTests()
        self.addCleanup(probes.doCleanups)
        probes.setUp()
        probes.write()
        providers.record_capability_probe(f.conn, f.project_id, probes.harness())
        if self.seed_provider:
            providers.record_capability_probe(f.conn, f.project_id, probes.probe())
        self.pane = dict(pane_id="w1:p1", terminal_id="terminal-m208")
        self.agent = dict(self.pane, name="ceo", agent="codex",
                          agent_session={"kind": "native", "value": "native-m208"})
        for patch in (
            mock.patch.object(self.cli, "require_herdr"),
            mock.patch.object(self.cli, "current_session_identity", return_value=f.state["herdr_session"]),
            mock.patch.object(self.cli, "resolve_pane", return_value=self.pane.copy()),
            mock.patch.object(self.cli, "verify_recorded_occupant", return_value=(self.pane, self.agent)),
            mock.patch.object(scheduler, "SystemClock", return_value=probes.clock),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def ready(self, risk="normal"):
        task = domain.create_task(self.conn, self.fixture.project_id, "cloud", risk=risk)
        self.task = domain.apply_task_event(self.conn, task.id, "dependencies_satisfied",
                                            expected_version=task.version)

    def invoke(self, decision="approve", extra=()):
        import contextlib
        import io

        argv = ["cloud-decide", "--cwd", str(self.fixture.root), "--decision", decision,
                "--task-id", self.task.id, "--task-version", str(self.task.version),
                "--reason", "bounded estimate", "--idempotency-key", "cli-key"]
        if decision == "approve":
            argv += ["--harness", "codex", "--provider", "openai", "--model", "gpt-6",
                     "--projected-input", "0"]
        ns = self.cli.build_parser().parse_args(argv + list(extra))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(ns.handler(ns), 0)
        return json.loads(output.getvalue())

    def test_high_approved_once(self):
        self.ready("high")
        one = self.invoke()
        self.assertEqual((one["state"], one["replayed"]), ("confirmed", False))
        self.assertEqual(self.invoke(), dict(one, replayed=True))
        grant = scheduler._latest_cloud_grant(self.conn, self.fixture.project_id, self.task.id)
        self.assertEqual(grant.approval.actor, "ceo:" + self.ceo.teamcraft_session_id)
        self.assertIsNone(grant.projected.output_tokens)
        self.assertEqual(grant.projected.input_tokens, 0)

    def test_identity_drift_refused(self):
        self.ready()
        with mock.patch.object(self.cli, "resolve_pane", return_value={"pane_id": "other"}):
            with self.assertRaises(self.cli.TeamctlError):
                self.invoke()
        with mock.patch.object(self.cli, "current_session_identity", return_value={}):
            with self.assertRaises(self.cli.TeamctlError):
                self.invoke()
        store = self.cli.StateStore(self.fixture.root)
        state = store.read_unlocked()
        state["members"]["ceo"]["session_id"] = "another-session"
        with mock.patch.object(self.cli.StateStore, "read_unlocked", return_value=state):
            with self.assertRaises(self.cli.TeamctlError):
                self.invoke()
        self.agent["agent_session"]["value"] = "different"
        with self.assertRaises(self.cli.TeamctlError):
            self.invoke()
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM events WHERE kind='escalation.cloud_approved'").fetchone()[0], 0)

    def test_critical_auto_review(self):
        self.ready("critical")
        self.check_review("approve", "human_review_required")

    def test_explicit_review(self):
        self.ready()
        self.check_review("needs-human", "ceo_uncertain")

    def check_review(self, decision, code):
        one = self.invoke(decision)
        self.assertEqual(self.invoke(decision), dict(one, replayed=True))
        self.assertEqual(one["kind"], "cloud.review_requested")
        rows = self.conn.execute(
            "SELECT kind,payload_json FROM events WHERE task_id=? AND kind LIKE 'escalation.%'",
            (self.task.id,)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "escalation.cloud_needs_human")
        self.assertEqual(json.loads(rows[0][1])["reason_code"], code)
        task = domain.get_task(self.conn, self.task.id)
        self.assertEqual((task.status, task.version), ("needs_human", self.task.version + 1))

    def test_review_wake_respects_working_ceo_and_exhausted_budget(self):
        self.ready()
        self.invoke("needs-human")
        project = self.fixture.project_id
        loop = scheduler.Scheduler(self.conn, project, "tick", concurrency_limit=1)
        loop.tick()
        loop.tick()
        items = [w for w in wake.list_wakes(self.conn, project)
                 if w.dedupe_key == "cloud-review:" + self.task.id]
        self.assertEqual(len(items), 1)
        item, = items
        self.assertEqual((item.priority, item.event_count), (100, 1))
        deferred = wake.admit_pending_wake(self.conn, project, item.id, loop.lease)
        self.assertIsNone(deferred.command)
        self.assertEqual(deferred.deferred_reason, "ceo_working")
        domain.observe_session(self.conn, self.ceo.teamcraft_session_id, "idle")
        wake.record_wake_budget(self.conn, project, loop.lease,
                                max_wakes_per_window=0, actor="owner", reason="pause")
        exhausted = wake.admit_pending_wake(self.conn, project, item.id, loop.lease)
        self.assertIsNone(exhausted.command)
        self.assertEqual(exhausted.deferred_reason, "urgent_wake_budget_exhausted:0/0")

    def test_forbidden_options_and_changed_reason(self):
        self.ready()
        for option in ("--tag", "--model", "--require-capability", "--projected-input"):
            with self.subTest(option=option), self.assertRaises(self.cli.TeamctlError):
                self.invoke("needs-human", [option, "1"])
        with self.assertRaises(self.cli.TeamctlError):
            self.invoke(extra=["--projected-input", "-1"])
        self.invoke()
        with self.assertRaises(self.cli.TeamctlError):
            self.invoke(extra=["--reason", "different reason"])

    def test_high_risk_cannot_override_low_assurance(self):
        self.ready("high")
        entries = json.loads(self.catalog.read_text())
        entries[0]["assurance"] = 0
        self.catalog.write_text(json.dumps(entries))
        with self.assertRaisesRegex(self.cli.TeamctlError, "cloud_route_unavailable"):
            self.invoke()
        self.assertIsNone(scheduler._latest_cloud_grant(
            self.conn, self.fixture.project_id, self.task.id))
