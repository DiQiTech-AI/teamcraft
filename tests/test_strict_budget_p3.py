import json
import unittest

import test_experiment_m506 as fixtures
from teamcraft import domain, events, experiment, harness_usage, scheduler, usage
from teamcraft.errors import ConflictError


class StrictBudgetTests(unittest.TestCase):
    base = fixtures.ExperimentM506Tests
    _make_task = base._make_task
    _plan = base._plan
    _pinned = base._pinned
    _observation = base._observation

    def setUp(self):
        self.base.setUp(self)
        self.task = self.tasks[0]
        self.args = self.conn, self.project.id, self.task.id
        self.start()

    def start(self):
        task = domain.get_task(self.conn, self.task.id)
        if task.status == "running":
            task = domain.apply_task_event(self.conn, task.id, "retry_approved",
                                           expected_version=task.version)
        self.aid = domain.create_attempt(
            self.conn, task.id, expected_version=task.version).id

    def finish(self):
        for action in ("start", "activated", "finish"):
            domain.transition_attempt(self.conn, self.aid, action)

    def event(self, kind, **data):
        events.append_event(self.conn, kind, project_id=self.project.id,
                            task_id=self.task.id, attempt_id=self.aid,
                            payload_json=json.dumps(dict(data, attempt_id=self.aid)))

    def record(self, source, n, role="worker", locality="cloud", **kwargs):
        row = usage.UsageRecord(
            role=role, source=source, precision="exact", harness="codex",
            task_id=self.task.id, attempt_id=self.aid, locality=locality,
            input_tokens=n, output_tokens=0, total_tokens=n, cache_tokens=n,
            recorded_at=self.clock.now().isoformat(), **kwargs)
        usage.record_usage(self.conn, self.project.id, row)
        return row.usage_id

    def seal(self, bad=False):
        self.finish()
        for digit, n in (("1", 40), ("2", 70)):
            binding = harness_usage.emit_session_binding(
                self.conn, self.project.id, attempt_id=self.aid,
                native_session_id="native-1", ledger_path="/fixture/ledger",
                ledger_digest=digit * 64)
            uid = self.record("harness_session_ledger", n)
        self.event("usage.collection_finalized", schema_version=1, status="exact",
                   native_session_id="native-1", harness="codex", reason_code="collected",
                   binding_event_id=binding.event_id, ledger_digest=("1" if bad else "2") * 64,
                   usage_id=uid)
        return uid

    def test_sealed_only_and_observation_boundary(self):
        report = self.record("worker_report", 99)
        uid = self.seal()
        used = scheduler._durable_token_usage(*self.args)
        self.assertEqual(used.total_tokens, 70)
        self.assertIsNone(used.cost_microunits)
        self.assertEqual(usage.get_usage(*self.args[:2], report).total_tokens, 99)
        plan = self._plan()
        for ids, expected in [((report,), None), ((report, uid), 70)]:
            obs = self._observation(plan, "cloud_only", 0, usage_ids=ids, attempts=(
                experiment.AttemptEvidence(self.aid, "succeeded", locality="cloud"),))
            arm = experiment._summarize_arm(*self.args[:2], plan, "cloud_only", [obs])
            self.assertEqual(arm.cloud_total_tokens.strict_total, expected)
            self.assertCountEqual(arm.usage_ids, ids)
        self.assertEqual(len(usage.list_usage(*self.args[:2])), 3)

    def test_pending_then_unavailable(self):
        self.seal()
        self.start()
        self.event("scheduler.cloud_reserved")
        self.record("worker_report", 99)
        self.assertEqual(usage.task_token_usage(*self.args).total_tokens, 70)
        self.finish()
        self.assertIsNone(usage.task_token_usage(*self.args).total_tokens)
        self.event("usage.collection_finalized", status="unavailable")
        self.assertIsNone(usage.task_token_usage(*self.args).input_tokens)

    def test_local_zero_and_verifier(self):
        self.record("worker_report", 0, locality="local")
        self.record("worker_report", 99, locality=None)
        self.assertEqual(usage.task_token_usage(*self.args).total_tokens, 0)
        self.record("verification", 4, role="verifier")
        self.assertEqual(usage.task_token_usage(*self.args).total_tokens, 4)

    def test_bills_only_supply_cost(self):
        self.seal()
        self.record("provider_billing", 70, cost_microunits=5, currency="USD")
        self.assertEqual(usage.task_token_usage(*self.args).cost_microunits, 5)
        self.record("usage_api", 70, cost_microunits=5, currency="USD")
        used = usage.task_token_usage(*self.args)
        self.assertEqual(used.total_tokens, 70)
        self.assertIsNone(used.cost_microunits)

    def test_bad_marker(self):
        self.seal(bad=True)
        with self.assertRaises(ConflictError):
            usage.task_token_usage(*self.args)

    def test_cloud_report_only(self):
        self.event("route.decided", locality="cloud")
        self.record("worker_report", 99)
        self.finish()
        self.assertIsNone(usage.task_token_usage(*self.args).total_tokens)

    def test_independent_roles_and_mixed_currency(self):
        self.seal()
        self.record("provider_billing", 100, currency="USD", cost_microunits=0)
        self.record("verification", 4, role="verifier", currency="USD",
                    cost_microunits=2, price_version="v1")
        self.assertEqual(usage.task_token_usage(*self.args).cost_microunits, 2)
        self.record("ceo_meter", 8, role="ceo", currency="EUR",
                    cost_microunits=0, price_version="v1")
        used = usage.task_token_usage(*self.args)
        self.assertEqual(used.total_tokens, 82)
        self.assertIsNone(used.cost_microunits)

    def test_unsealed_bindings_and_independent_meter(self):
        self.finish()
        self.record("harness_session_ledger", 40)
        self.record("verification", 9, role="verifier", locality="local")
        self.assertIsNone(usage.task_token_usage(*self.args).total_tokens)
        self.assertEqual(usage.task_token_usage(*self.args, locality="local").total_tokens, 9)

    def test_arm_excludes_other_attempt_and_honors_direct_cost(self):
        uid = self.seal()
        bill = self.record("usage_api", 70, currency="USD", cost_microunits=5)
        aid = self.aid
        self.start()
        self.event("scheduler.cloud_reserved")
        self.finish()
        plan = self._plan()
        obs = self._observation(plan, "cloud_only", 0, usage_ids=(uid, bill), attempts=(
            experiment.AttemptEvidence(aid, "succeeded", locality="cloud"),))
        arm = experiment._summarize_arm(*self.args[:2], plan, "cloud_only", [obs])
        self.assertEqual(arm.cloud_total_tokens.strict_total, 70)
        self.assertEqual(arm.cloud_cost.amount, 5)
        self.assertIsNone(usage.task_token_usage(*self.args).total_tokens)

    def test_claude_exact_ledger_tokens_enter_budget_and_null_cost_denies(self):
        from teamcraft import escalation

        self.finish()
        native = "01234567-89ab-cdef-0123-456789abcdef"
        digest = "a" * 64
        binding = harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=self.aid,
            native_session_id=native, ledger_path="/fixture/claude.jsonl",
            ledger_digest=digest, harness="claude")
        row = usage.UsageRecord(
            role="worker", source="harness_session_ledger", precision="exact",
            harness="claude", provider="anthropic", model="claude-opus-5-5",
            task_id=self.task.id, attempt_id=self.aid, locality="cloud",
            input_tokens=8, output_tokens=675, total_tokens=683,
            cache_tokens=19509, response_count=3,
            cost_microunits=None, currency=None, price_version=None,
            recorded_at=self.clock.now().isoformat())
        usage.record_usage(self.conn, self.project.id, row)
        self.event(
            "usage.collection_finalized", schema_version=1, status="exact",
            native_session_id=native, harness="claude", reason_code="collected",
            binding_event_id=binding.event_id, ledger_digest=digest,
            usage_id=row.usage_id)

        strict = usage.strict_task_records(*self.args)
        self.assertEqual(len(strict), 1)
        self.assertEqual(strict[0].harness, "claude")
        self.assertEqual(strict[0].cache_tokens, 19509)

        used = usage.task_token_usage(*self.args)
        self.assertEqual(used.input_tokens, 8)
        self.assertEqual(used.output_tokens, 675)
        self.assertEqual(used.total_tokens, 683)
        self.assertIsNone(used.cost_microunits)

        within = escalation.evaluate_budget(
            escalation.BudgetLimits(max_input_tokens=10, max_output_tokens=700),
            used)
        self.assertEqual(within.aggregate, "within")
        exceeded = escalation.evaluate_budget(
            escalation.BudgetLimits(max_output_tokens=500), used)
        self.assertEqual(exceeded.aggregate, "exceeded")
        cost_unknown = escalation.evaluate_budget(
            escalation.BudgetLimits(max_cost_microunits=1_000_000), used)
        self.assertEqual(cost_unknown.aggregate, "unknown")
