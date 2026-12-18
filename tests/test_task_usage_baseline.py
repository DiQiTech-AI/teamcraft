"""Acceptance coverage for the explicit task zero-usage baseline."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from teamcraft import domain, escalation, fresh_start, runtime_adapter, scheduler, storage, usage
from teamcraft.errors import ConflictError, NotFoundError, ValidationError


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class ZeroBaselineCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-baseline-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = FixedClock(datetime(2026, 12, 18, tzinfo=timezone.utc))
        self.project = domain.create_project(self.conn, "baseline", str(self.root), clock=self.clock)
        self.task = domain.create_task(self.conn, self.project.id, "ready", clock=self.clock)

    def test_known_zero_and_replay(self) -> None:
        first = usage.record_zero_baseline(
            self.conn, self.project.id, self.task.id, clock=self.clock)
        records = usage.strict_task_records(self.conn, self.project.id, self.task.id)
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual((record.source, record.precision, record.role),
                         ("budget_baseline", "exact", "worker"))
        self.assertEqual((record.input_tokens, record.output_tokens,
                          record.total_tokens, record.cache_tokens,
                          record.cost_microunits, record.currency),
                         (0, 0, 0, 0, 0, "USD"))
        self.assertIsNone(record.attempt_id)
        totals = usage.strict_usage_totals(records)
        self.assertEqual(totals.dimension("cost_microunits").strict_total, 0)
        task_usage = usage.task_token_usage(self.conn, self.project.id, self.task.id)
        self.assertEqual((task_usage.input_tokens, task_usage.output_tokens,
                          task_usage.total_tokens, task_usage.cost_microunits),
                         (0, 0, 0, 0))
        replay = usage.record_zero_baseline(
            self.conn, self.project.id, self.task.id, clock=self.clock)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["usage_id"], first["usage_id"])
        self.assertEqual(len(usage.list_usage(self.conn, self.project.id)), 1)

    def test_attempt_or_nonbaseline_usage_refuses_without_writing(self) -> None:
        ready = domain.apply_task_event(self.conn, self.task.id, "dependencies_satisfied",
                                        expected_version=self.task.version, clock=self.clock)
        domain.create_attempt(self.conn, self.task.id, expected_version=ready.version,
                              clock=self.clock)
        with self.assertRaises(ConflictError):
            usage.record_zero_baseline(self.conn, self.project.id, self.task.id, clock=self.clock)
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

        other = domain.create_task(self.conn, self.project.id, "used", clock=self.clock)
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="worker_report", precision="exact",
            input_tokens=1, output_tokens=0, total_tokens=1, cache_tokens=0,
            task_id=other.id, recorded_at=self.clock.now().isoformat()))
        before = len(usage.list_usage(self.conn, self.project.id))
        with self.assertRaises(ConflictError):
            usage.record_zero_baseline(self.conn, self.project.id, other.id, clock=self.clock)
        self.assertEqual(len(usage.list_usage(self.conn, self.project.id)), before)

    def test_scope_and_invalid_inputs_fail_closed(self) -> None:
        with self.assertRaises(ValidationError):
            usage.record_zero_baseline(self.conn, self.project.id, " ")
        other_project = domain.create_project(self.conn, "other", str(self.root / "other"),
                                              clock=self.clock)
        with self.assertRaises((NotFoundError, ValidationError)):
            usage.record_zero_baseline(self.conn, other_project.id, self.task.id, clock=self.clock)
        with self.assertRaises((NotFoundError, ValidationError)):
            usage.record_zero_baseline(self.conn, self.project.id, "task-missing", clock=self.clock)
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

    def test_baseline_is_task_scoped_and_unknown_stays_unknown(self) -> None:
        usage.record_zero_baseline(self.conn, self.project.id, self.task.id, clock=self.clock)
        other = domain.create_task(self.conn, self.project.id, "unreported", clock=self.clock)
        zero = usage.task_token_usage(self.conn, self.project.id, self.task.id)
        unknown = usage.task_token_usage(self.conn, self.project.id, other.id)
        self.assertEqual((zero.input_tokens, zero.output_tokens, zero.cost_microunits), (0, 0, 0))
        self.assertEqual((unknown.input_tokens, unknown.output_tokens, unknown.cost_microunits),
                         (None, None, None))
        second = usage.record_zero_baseline(self.conn, self.project.id, other.id)
        self.assertFalse(second["replayed"])
        usage.record_usage(self.conn, self.project.id, usage.UsageRecord(
            role="worker", source="usage_api", precision="unavailable",
            task_id=other.id, recorded_at=self.clock.now().isoformat()))
        self.assertFalse(usage.task_token_usage(self.conn, self.project.id, other.id).is_known)
        totals = usage.strict_usage_totals(usage.list_usage(self.conn, self.project.id))
        self.assertIsNone(totals.dimension("cost_microunits").strict_total)
        with self.assertRaises(ConflictError):
            usage.record_zero_baseline(self.conn, self.project.id, other.id)


class CloudBaselineTests(unittest.TestCase):
    def test_all_cap_cloud_approval_accepts_baselined_task(self) -> None:
        from test_b4_approval import B4CliTests

        case = B4CliTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.ready("high")
        root = case.fixture.root
        store = case.cli.StateStore(root)
        lease = store.acquire_lease("budget", 60)
        try:
            scheduler.configure_cloud_budget(
                case.conn, case.fixture.project_id, lease,
                limits=escalation.BudgetLimits(max_input_tokens=1000, max_output_tokens=500,
                                               max_cost_microunits=9000),
                actor="owner", reason="test caps")
        finally:
            store.release_lease(lease)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(case.cli.main([
                "task-usage-baseline", "--cwd", str(root), "--task-id", case.task.id,
                "--actor", "owner", "--reason", "new task"]), 0)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(case.cli.main([
                "cloud-decide", "--cwd", str(root), "--decision", "approve",
                "--task-id", case.task.id, "--task-version", str(case.task.version),
                "--reason", "bounded estimate", "--idempotency-key", "baseline-approval",
                "--harness", "codex", "--provider", "openai", "--model", "gpt-6",
                "--projected-input", "100", "--projected-output", "40",
                "--projected-cost-microunits", "400"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual((result["state"], result["replayed"]), ("confirmed", False))


class ZeroBaselineCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = str(Path(tempfile.mkdtemp(prefix="teamcraft-baseline-cli-")).resolve())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        script = Path(__file__).resolve().parents[1] / ".agents/skills/teamcraft/scripts/teamctl.py"
        spec = importlib.util.spec_from_file_location("teamctl_baseline_test", script)
        assert spec is not None and spec.loader is not None
        self.teamctl = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.teamctl
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.teamctl)

    def _task(self) -> str:
        conn = storage.connect(Path(self.root) / ".teamcraft" / "teamcraft.db")
        try:
            project_id = runtime_adapter.ensure_project(conn, self.root)
            return domain.create_task(conn, project_id, "CLI baseline").id
        finally:
            conn.close()

    def _run(self, argv: list[str]) -> tuple[int, object, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = self.teamctl.main(argv + ["--cwd", self.root])
        raw = stdout.getvalue().strip()
        return code, json.loads(raw) if raw else raw, stderr.getvalue()

    def test_command_reports_baseline_and_replay(self) -> None:
        task_id = self._task()
        args = ["task-usage-baseline", "--task-id", task_id,
                "--actor", "operator", "--reason", "initial baseline"]
        code, output, stderr = self._run(args)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(output["task_id"], task_id)
        self.assertFalse(output["replayed"])
        self.assertTrue(output["usage_id"])
        self.assertTrue(output["event_id"])
        conn = storage.connect(Path(self.root) / ".teamcraft" / "teamcraft.db")
        try:
            payload = json.loads(conn.execute(
                "SELECT payload_json FROM events WHERE event_id = ?",
                (output["event_id"],)).fetchone()[0])
            self.assertEqual(payload["audit"], {
                "actor": "operator", "reason": "initial baseline"})
        finally:
            conn.close()
        code, replay, stderr = self._run(args)
        self.assertEqual(code, 0, stderr)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["usage_id"], output["usage_id"])

    def test_command_refuses_existing_usage_without_disclosing_reason(self) -> None:
        task_id = self._task()
        conn = storage.connect(Path(self.root) / ".teamcraft" / "teamcraft.db")
        try:
            project_id = runtime_adapter.ensure_project(conn, self.root)
            usage.record_usage(conn, project_id, usage.UsageRecord(
                role="worker", source="worker_report", precision="exact",
                input_tokens=1, output_tokens=0, total_tokens=1, cache_tokens=0,
                task_id=task_id, recorded_at=datetime.now(timezone.utc).isoformat()))
        finally:
            conn.close()
        code, output, stderr = self._run([
            "task-usage-baseline", "--task-id", task_id, "--actor", "operator",
            "--reason", "hidden-credential"])
        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("cannot declare baseline", stderr)
        self.assertNotIn("hidden-credential", stderr)

    def test_invalid_audit_refused_on_empty_task(self) -> None:
        task_id = self._task()
        for actor, reason in ((" ", "valid"), ("valid", ""), ("x" * 129, "valid"),
                              ("valid", "x" * 1025), ("valid", "Bearer hidden-credential"),
                              ("api_key=hidden-credential", "valid")):
            code, output, stderr = self._run([
                "task-usage-baseline", "--task-id", task_id,
                "--actor", actor, "--reason", reason])
            self.assertEqual((code, output), (1, ""))
            self.assertNotIn("hidden-credential", stderr)
