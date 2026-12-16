"""Offline Codex cloud dispatch, recovery and terminal accounting."""
import contextlib
import hashlib
import io
import json
import os
import unittest
from unittest import mock

import test_b4_approval
from test_b3_cloud_transport import FakeHerdr
from test_providers_attested import SESSION, usage_line
from test_teamctl import _load_teamctl
from teamcraft import dispatch_routing, domain, harness_usage, providers, scheduler, usage
from teamcraft import briefs, storage, worker_reports
from teamcraft.clock import SystemClock


WORKER = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class CloudPhase4Tests(unittest.TestCase):
    def setUp(self):
        b = self.b = test_b4_approval.B4CliTests()
        b.seed_provider = False
        self.addCleanup(b.doCleanups)
        b.setUp()
        self.conn = b.conn
        self.pid = b.fixture.project_id
        self.p = b.probes
        self.clock = self.p.clock
        self.probe = ["providers-probe", "--attest-codex-rollout", str(self.p.path)]
        for patch in (
            mock.patch.dict(os.environ, CODEX_HOME=str(self.p.root)),
            mock.patch.object(SystemClock, "now", self.clock.now),
            mock.patch("socket.socket.connect", side_effect=AssertionError("network")),
            mock.patch.object(providers, "probe_omlx", side_effect=AssertionError),
            mock.patch.object(providers, "probe_harness", side_effect=AssertionError),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, cli, argv, expected=0):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            result = cli.main([*argv, "--cwd", str(self.b.fixture.root)])
        self.assertEqual(result, expected, err.getvalue())
        return out.getvalue()

    def one(self, kind):
        rows = self.conn.execute("SELECT payload_json FROM events WHERE kind=?", (kind,)).fetchall()
        self.assertEqual(len(rows), 1, kind)
        return json.loads(rows[0][0])

    def test_attestation_excludes_other_probes(self):
        for extra in (["--harness", "codex"], ["--omlx-url", "http://127.0.0.1:8000/v1"],
                      ["--inference", "--inference-model", "gpt-6"]):
            self.run_cli(self.b.cli, self.probe + extra, expected=1)

    def launch(self, reserve_first, *, delayed_native=True, skip_reconcile=False):
        b = self.b
        c, pid = self.conn, self.pid
        output = self.run_cli(b.cli, self.probe)
        self.assertEqual(self.run_cli(b.cli, self.probe), output)
        snapshot, = json.loads(output)["snapshots"]
        self.assertEqual(snapshot["reason"], "ledger_attested")
        self.assertEqual(snapshot["snapshot_digest"], self.p.probe().snapshot_digest)
        self.assertFalse(usage.list_usage(c, pid))
        self.assertEqual(c.execute(
            "SELECT COUNT(*) FROM events WHERE kind=? AND json_extract(payload_json, '$.snapshot_digest')=?",
            (providers.CAPABILITY_PROBE_EVENT, snapshot["snapshot_digest"])).fetchone()[0], 1)
        b.ready()
        self.args = c, pid, b.task.id
        usage.record_usage(c, pid, usage.UsageRecord(
            role="worker", source="billing", precision="exact", task_id=b.task.id,
            input_tokens=0, output_tokens=0, total_tokens=0, recorded_at=self.clock.now().isoformat()))
        approval = b.invoke()
        self.assertEqual(b.invoke(), dict(approval, replayed=True))
        grant = self.one(scheduler.CLOUD_APPROVAL_EVENT)
        self.assertEqual(grant["actor"], "ceo:" + b.ceo.teamcraft_session_id)
        self.assertEqual(grant["schema_version"], 2)
        options = dict(concurrency_limit=2, clock=self.clock,
                       catalog=dispatch_routing.load_catalog(b.catalog),
                       transports=(scheduler.CloudTransport("codex"),))
        before = c.total_changes
        for _ in range(2):
            plan = scheduler.plan(c, pid, **options)
            self.assertEqual(plan.selected_task_ids, (b.task.id,), plan)
        self.assertEqual(c.total_changes, before)
        if reserve_first:
            lease = scheduler.acquire_or_renew(c, pid, "reserve", clock=self.clock)
            attempt, = scheduler.dispatch_ready(c, pid, lease, **options).attempts
            self.assertFalse(scheduler.dispatch_ready(c, pid, lease, **options).attempts)
            scheduler.release(c, lease, clock=self.clock)

        fake = self.fake = FakeHerdr()
        fake.agents["ceo"] = dict(b.agent, agent_status="working")
        current = fake.current_pane
        fake.current_pane = lambda target=None: current(target) if target == "p1" else fake.agents["ceo"]
        # A native session may be absent in the start response and arrive only
        # after the first submitted prompt.  This is the production shape that
        # needs the bounded worker-native reconciliation path.
        fake.after["start"] = lambda: fake.agents["clouddev"].update(
            agent_session={"kind": "native", "value": None})
        if delayed_native:
            fake.after["prompt"] = lambda: fake.agents["clouddev"]["agent_session"].update(value=WORKER)
        for _ in range(2):
            cli = _load_teamctl()
            reconcile = (mock.patch.object(cli, "_reconcile_worker_native", return_value="sealed")
                         if skip_reconcile else contextlib.nullcontext())
            with mock.patch.object(cli, "_herdr_adapter", return_value=fake), \
                    mock.patch.object(cli, "current_session_identity", return_value=b.fixture.state["herdr_session"]), \
                    mock.patch.object(cli, "require_herdr"), mock.patch.object(cli, "preflight_kind"), \
                    reconcile:
                self.run_cli(cli, ["launch", "--role", "developer", "--name", "clouddev",
                                   "--route", "--concurrency-limit", "2", "--scheduled-task-id", b.task.id])
                if reserve_first:
                    store = cli.StateStore(b.fixture.root)
                    member = store.read_unlocked()["members"]["clouddev"]
                    lease = store.acquire_lease("clouddev", 60)
                    try:
                        with self.assertRaisesRegex(cli.TeamctlError, "unstarted"):
                            cli.launch_reserved(store, b.fixture.state["herdr_session"], member,
                                                task_id=b.task.id, attempt_id=attempt.id, lease=lease)
                    finally:
                        store.release_lease(lease)
        self.assertEqual(fake.effects, ["split", "start", "prompt"])
        self.assertEqual(fake.agents["clouddev"]["agent"], "codex")
        self.assertEqual(fake.argv, ["--no-daemon", "-m", "gpt-6"])
        (self.aid, status), = c.execute("SELECT id,status FROM attempts WHERE task_id=?", (b.task.id,))
        self.assertEqual(status, "active")
        self.assertIn(self.aid, fake.prompt)
        # The prompt was submitted exactly once and its delayed native identity
        # is durable evidence, rather than an inference from the member row.
        native_events = self.conn.execute(
            "SELECT kind, payload_json FROM events WHERE kind IN "
            "('member.native_window', 'member.native_verified', 'member.native_conflict') "
            "AND json_extract(payload_json, '$.attempt_id')=? ORDER BY seq",
            (self.aid,)).fetchall()
        expected_native_kinds = (["member.native_window"] if skip_reconcile
                                 else ["member.native_window", "member.native_verified"])
        self.assertEqual([row[0] for row in native_events], expected_native_kinds)
        if not skip_reconcile:
            verified = json.loads(native_events[-1][1])
            self.assertEqual(verified["native_session_id"], WORKER)
        store = _load_teamctl().StateStore(b.fixture.root)
        native = store.read_unlocked()["members"]["clouddev"]["agent_session"]
        self.assertEqual(native and native["value"], WORKER if delayed_native else None)
        if reserve_first:
            self.assertEqual(self.aid, attempt.id)
        reserved = self.one(scheduler.CLOUD_RESERVED_EVENT)
        audit = self.one(scheduler.CLOUD_DECISION_EVENT)
        route = self.one(dispatch_routing.ROUTE_DECIDED_EVENT)
        caps = self.one(providers.ATTEMPT_CAPABILITY_EVENT)
        self.assertEqual(audit["effect"], "reserved")
        digest = audit.pop("audit_digest")
        canonical = json.dumps(audit, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(digest, hashlib.sha256(canonical.encode()).hexdigest())
        self.assertEqual(caps["provider_snapshot"]["source"], "harness_ledger/codex/" +
                         hashlib.sha256(self.p.path.read_bytes()).hexdigest())
        stages = c.execute(
            "SELECT kind,state FROM commands WHERE json_extract(evidence_json,'$.attempt_id')=? "
            "AND kind IN ('pane.split','agent.start','agent.prompt')", (self.aid,))
        self.assertCountEqual(list(stages), [(k, "confirmed") for k in
                                             ("pane.split", "agent.start", "agent.prompt")])
        self.assertEqual(reserved["provider_digest"], snapshot["snapshot_digest"])
        self.assertEqual(reserved["approval_command_id"], grant["command_id"])
        self.assertEqual(reserved["binding_digest"], grant["binding_digest"])
        self.assertEqual(reserved["decision_digest"], audit["decision_digest"])
        self.assertEqual(reserved["route_decision_digest"], route["decision_digest"])
        for row in (audit, reserved, route, caps):
            self.assertEqual(row["attempt_id"], self.aid)
            self.assertEqual(row["selection"], dict(harness="codex", provider="openai", model="gpt-6"))

    def report(self):
        brief = briefs.get_attempt_brief(self.conn, self.aid)
        report = dict(schema_version=1, task_id=self.b.task.id, attempt_id=self.aid,
                      task_version=brief.task_version, brief_digest=brief.brief_digest,
                      report_kind="final", outcome="completed", milestone_id="final",
                      summary="done", usage={"total_tokens": 99})
        worker_reports.record_worker_report(self.conn, report, clock=self.clock)
        self.assertEqual(domain.get_attempt(self.conn, self.aid).status, "finished")

    def test_pending_then_unavailable_after_restart(self):
        self.launch(True)
        with storage.transaction(self.conn):
            self.report()
        self.assertEqual(self.one("usage.collection_requested")["attempt_id"], self.aid)
        self.assertFalse(self.conn.execute(
            "SELECT 1 FROM events WHERE kind='usage.collection_finalized'").fetchone())
        self.assertIsNone(scheduler._durable_token_usage(*self.args).total_tokens)
        service = scheduler.Scheduler(self.conn, self.pid, "restart",
                                      concurrency_limit=2, clock=self.clock)
        for _ in range(2):
            self.assertFalse(service.tick().attempts)
        marker = self.one("usage.collection_finalized")
        self.assertEqual(marker["status"], "unavailable")
        self.assertEqual(marker["reason_code"], "ledger_missing")
        self.assertIsNone(marker["usage_id"])
        used = scheduler._durable_token_usage(*self.args)
        self.assertIsNone(used.input_tokens)
        self.assertIsNone(used.total_tokens)

    def test_automatic_finalization_seals_only_second_digest(self):
        self.launch(False)
        path = self.p.path.with_name(self.p.path.name.replace(SESSION, WORKER))
        lines = self.p.path.read_text().replace(SESSION, WORKER).splitlines()[:2]

        def append_response(total):
            line = usage_line()
            line["payload"]["usage"].update(input_tokens=total - 2, total_tokens=total)
            lines.append(json.dumps(line))
            path.write_text("\n".join(lines) + "\n")
            return hashlib.sha256(path.read_bytes()).hexdigest()

        first = append_response(40)
        ledger = harness_usage.parse_codex_rollout(path)
        harness_usage.emit_session_binding(
            self.conn, self.pid, attempt_id=self.aid, task_id=self.b.task.id,
            native_session_id=WORKER, ledger_path=str(path), ledger_digest=first,
            clock=self.clock)
        usage.record_usage(self.conn, self.pid, ledger.to_record(
            task_id=self.b.task.id, attempt_id=self.aid))
        second = append_response(30)
        self.report()
        marker = self.one("usage.collection_finalized")
        self.assertEqual(marker["status"], "exact", marker)
        self.assertEqual(marker["ledger_digest"], second)
        self.assertEqual(marker["native_session_id"], WORKER)
        append_response(20)
        self.report()
        self.assertFalse(harness_usage.drain_terminal_usage(
            self.conn, self.pid, sessions_root=self.p.sessions, clock=self.clock))
        self.assertEqual(self.one("usage.collection_finalized"), marker)
        self.assertEqual(self.one("usage.collection_requested")["attempt_id"], self.aid)
        records = [r for r in usage.list_usage(self.conn, self.pid) if r.attempt_id == self.aid]
        ledgers, advisory = harness_usage.split_strict_advisory(records)
        self.assertCountEqual([r.total_tokens for r in ledgers], [40, 70])
        self.assertEqual([r.total_tokens for r in advisory], [99])
        strict, = usage.strict_task_records(*self.args, locality="cloud")
        self.assertEqual(strict.usage_id, marker["usage_id"])
        self.assertEqual(strict.total_tokens, 70)
        self.assertEqual(scheduler._durable_token_usage(*self.args).total_tokens, 70)

    def test_delayed_native_records_one_binding_and_one_ledger_usage(self):
        """A newly dispatched cloud worker produces one strict terminal charge."""
        self.launch(False)
        path = self.p.path.with_name(self.p.path.name.replace(SESSION, WORKER))
        path.write_text(self.p.path.read_text().replace(SESSION, WORKER), encoding="utf-8")
        expected = harness_usage.parse_codex_rollout(path)

        self.report()

        bindings = self.conn.execute(
            "SELECT payload_json FROM events WHERE kind='usage.session_binding' "
            "AND attempt_id=?", (self.aid,)).fetchall()
        self.assertEqual(len(bindings), 1)
        binding = json.loads(bindings[0][0])
        self.assertEqual(binding["native_session_id"], WORKER)
        marker = self.one("usage.collection_finalized")
        self.assertEqual(marker["status"], "exact")
        self.assertEqual(marker["native_session_id"], WORKER)
        records = [record for record in usage.strict_task_records(*self.args, locality="cloud")
                   if record.attempt_id == self.aid]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].usage_id, marker["usage_id"])
        self.assertEqual(records[0].total_tokens, expected.total_tokens)

    def test_cloud_resume_inspects_submitted_prompt_without_resending(self):
        """An early cloud-history return may be reconciled after a restart."""
        self.launch(False, delayed_native=False, skip_reconcile=True)
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        self.fake.agents["clouddev"]["agent_session"] = {
            "kind": "native", "value": WORKER, "source": "herdr:codex"}
        cli = _load_teamctl()
        with mock.patch.object(cli, "_herdr_adapter", return_value=self.fake), \
                mock.patch.object(cli, "current_session_identity",
                                  return_value=self.b.fixture.state["herdr_session"]), \
                mock.patch.object(cli, "require_herdr"), mock.patch.object(cli, "preflight_kind"):
            self.run_cli(cli, ["resume", "clouddev", "--prompt-action", "send"])
        self.assertEqual(self.fake.effects, ["split", "start", "prompt"])
        events = self.conn.execute(
            "SELECT kind FROM events WHERE attempt_id=? AND kind='member.native_verified'",
            (self.aid,)).fetchall()
        self.assertEqual(events, [("member.native_verified",)])
