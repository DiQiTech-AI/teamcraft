"""Offline OpenCode attestation and scheduled launch using synthetic V2 SQLite."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_cloud_e2e_phase4 as phase4
import test_opencode_attestation_db as db
from teamcraft import dispatch_routing, domain, harness_usage, opencode_usage as reader
from teamcraft import experiment, providers, scheduler, usage, storage
from teamcraft.harness_usage import RolloutUsage
from teamcraft.errors import ValidationError
from tests.test_teamctl import _load_teamctl


class FixedClock:
    def __init__(self):
        self.value = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)

    def now(self):
        return self.value


class OpenCodeAttestationAndCloudTests(unittest.TestCase):
    native = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def setUp(self):
        self.clock = FixedClock()
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-opencode-cloud-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def _ledger(self, *, response_at=None, attested=True):
        timestamp = (response_at or self.clock.now()).isoformat()
        return RolloutUsage(
            path="synthetic.db", available=True, reason=None,
            session_id=self.native, forked_from_id=None, model="deepseek-flash",
            provider="deepseek", input_tokens=3, output_tokens=2, total_tokens=5,
            cached_input_tokens=0, cache_write_input_tokens=0,
            reasoning_output_tokens=0, response_count=1, ledger_digest="a" * 64,
            bytes_consumed=5, recorded_at=timestamp, thread_token_usage=None,
            token_count_totals=None, cross_check_notes=(),
            attested_model="deepseek-flash" if attested else None,
            attested_response_at=timestamp if attested else None,
        )

    def test_reader_pair_and_probe_use_only_native_project_inputs(self):
        ledger = self._ledger()
        with mock.patch("teamcraft.opencode_usage.read_opencode_attestation", return_value=ledger) as read:
            snapshot = providers.probe_attested_provider(
                "opencode", "deepseek", ledger_path=None, sessions_root=None,
                native_session_id=self.native, project_root=self.root, clock=self.clock)
        read.assert_called_once_with(self.native, project_root=self.root, now=self.clock.now())
        self.assertTrue(providers.has_attestation_reader("opencode", "deepseek"))
        self.assertEqual(snapshot.models, ("deepseek-flash",))
        self.assertEqual(snapshot.source, "harness_ledger/opencode/" + "a" * 64)
        self.assertEqual(snapshot.observed_at, self.clock.now().isoformat())
        self.assertEqual(snapshot.valid_until, (self.clock.now() + timedelta(seconds=300)).isoformat())
        self.assertTrue(providers.matches_cloud_attestation(
            snapshot, harness="opencode", provider="deepseek", model="deepseek-flash"))

    def test_opencode_probe_rejects_mixed_file_inputs_and_future_evidence(self):
        with self.assertRaises(ValidationError):
            providers.probe_attested_provider("opencode", "deepseek",
                ledger_path=self.root / "x", sessions_root=None,
                native_session_id=self.native, project_root=self.root, clock=self.clock)
        with mock.patch("teamcraft.opencode_usage.read_opencode_attestation",
                        return_value=self._ledger(response_at=self.clock.now() + timedelta(microseconds=1))):
            future = providers.probe_attested_provider("opencode", "deepseek",
                ledger_path=None, sessions_root=None, native_session_id=self.native,
                project_root=self.root, clock=self.clock)
        self.assertEqual((future.health, future.reason_code), ("unknown", "ledger_future"))
        self.assertFalse(providers.matches_cloud_attestation(
            future, harness="opencode", provider="deepseek", model="deepseek-flash"))

    def test_projection_failures(self):
        def probe(result):
            with mock.patch.object(reader, "read_opencode_attestation", return_value=result):
                return providers.probe_attested_provider(
                    "opencode", "deepseek", ledger_path=None, sessions_root=None,
                    native_session_id=self.native, project_root=self.root, clock=self.clock)

        for reason, expected in (("reader_unavailable", "reader_unavailable"),
                                 ("ledger_changed", "ledger_unavailable"),
                                 ("ledger_invalid", "ledger_unavailable"),
                                 ("ledger_missing", "ledger_unavailable"),
                                 ("ambiguous_session", "ledger_unattributed")):
            snap = probe(harness_usage._unavailable("", reason))
            self.assertEqual(snap.reason_code, expected)
            self.assertEqual(snap.health, "unsupported" if reason == "reader_unavailable" else "unknown")
            self.assertEqual(snap.discovery["session_ledger"],
                             "unsupported" if reason == "reader_unavailable" else "supported")
            self.assertEqual(snap.models, ())
            self.assertEqual(snap.observed_at, snap.valid_until)
        with self.assertRaises(ValidationError):
            probe(harness_usage._unavailable("", "ledger_refused"))
        for fields in (dict(session_id="other"), dict(forked_from_id=self.native),
                       dict(provider="other"), dict(response_count=0), dict(attested_response_at=None),
                       dict(model="other", attested_model="other")):
            self.assertEqual(probe(replace(self._ledger(), **fields)).reason_code, "ledger_unattributed")
        self.assertEqual(probe(replace(self._ledger(), ledger_digest="bad")).reason_code,
                         "ledger_unavailable")
        good = probe(self._ledger())
        for bad in (replace(good, source=good.source.replace("opencode", "codex")),
                    replace(good, models=("other",))):
            self.assertFalse(providers.matches_cloud_attestation(
                bad, harness="opencode", provider="deepseek", model=bad.models[0]))


class OpenCodeLifecycle(unittest.TestCase):
    def test_two_sessions_one_charge(self):
        probe_harness = providers.probe_harness
        f = phase4.CloudPhase4Tests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        b, c, pid = f.b, f.conn, f.pid
        root = b.fixture.root
        profile = root / ".opencode/agents/herdr-developer.md"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("# developer")
        selection = dict(harness="opencode", provider="deepseek", model="deepseek-flash")
        b.catalog.write_text(json.dumps([dict(selection, locality="cloud", assurance=3, cost_rank=0)]))
        harness = probe_harness("opencode", root, clock=f.clock, runner=lambda *args: (0, "opencode 2.4.1"))
        providers.record_capability_probe(c, pid, harness)
        sql = db.ProjectionFixture()
        self.addCleanup(sql.doCleanups)
        sql.setUp()
        sql.conn.execute("UPDATE project SET worktree=?", (str(root),))
        worker = "ses_" + "B" * 26
        t = int(f.clock.now().timestamp() * 1000)
        for native, stamp in ((db.NATIVE, t-1000), (worker, t+1000)):
            with mock.patch.object(db, "NATIVE", native):
                sql._session(directory=str(root))
                sql._assistant(mid="m"+native, completed=stamp)
            sql.conn.execute("UPDATE session_v2 SET time_created=?,time_updated=? WHERE id=?",
                             (stamp-1, stamp, native))
            sql.conn.execute("UPDATE session_message SET time_created=?, "
                             "data=json_set(data,'$.time.created',?) WHERE session_id=?",
                             (stamp-1, stamp-1, native))
        schema = sql._schema()
        digests = {}

        def project(path, snapshot, params, deadline):
            result = reader._project(sql.conn, *params, schema)
            digests[params[0]] = result["digest"]
            return result

        for patch in (mock.patch.object(reader, "_default_root", return_value=sql.path.parent),
                      mock.patch.object(reader, "_snapshot", return_value=()),
                      mock.patch.object(reader, "_run", side_effect=project),
                      mock.patch.object(reader, "sys", platform="darwin"),
                      mock.patch.object(reader, "os", access=lambda *args: True),
                      mock.patch.dict(os.environ, OPENCODE_CONFIG="", OPENCODE_CONFIG_CONTENT="")):
            patch.start()
            self.addCleanup(patch.stop)
        probe = ["providers-probe", "--attest-opencode-session", db.NATIVE]
        output = f.run_cli(b.cli, probe)
        self.assertEqual(output, f.run_cli(b.cli, probe))
        snap, = json.loads(output)["snapshots"]
        self.assertEqual(snap["reason"], "ledger_attested")
        self.assertFalse(usage.list_usage(c, pid))
        b.ready()
        plan = experiment.ExperimentPlan(
            "attestation", experiment.AcceptanceRules("v1", ("check",)),
            (experiment.PinnedTask(b.task.id, "a"*64),),
            (experiment.ArmSpec("cloud_only", "opencode", ("deepseek",), ("deepseek-flash",)),
             experiment.ArmSpec("mixed", "opencode", ("omlx", "other"), ("other",))),
            f.clock.now().isoformat())
        requirements = experiment.live_requirements(c, pid, plan, clock=f.clock)
        statuses = {r.subject: r.status for r in requirements.requirements if r.kind == "provider_adapter"}
        self.assertEqual(statuses["deepseek"], "satisfied")
        self.assertEqual(statuses["other"], "unsupported")
        with self.assertRaises(ValidationError):
            dispatch_routing.decide(c, pid, catalog=[dispatch_routing.CatalogEntry(
                "opencode", "deepseek", "deepseek-flash", "local", 3, 0)], now=f.clock.now())
        usage.record_usage(c, pid, usage.UsageRecord(
            role="worker", source="billing", precision="exact", task_id=b.task.id,
            input_tokens=0, output_tokens=0, total_tokens=0, recorded_at=f.clock.now().isoformat()))
        f.run_cli(b.cli, ["cloud-decide", "--decision", "approve", "--task-id", b.task.id,
                          "--task-version", str(b.task.version), "--reason", "bounded",
                          "--idempotency-key", "oc", "--harness", "opencode", "--provider",
                          "deepseek", "--model", "deepseek-flash", "--projected-input", "3"])
        grant = f.one(scheduler.CLOUD_APPROVAL_EVENT)
        self.assertEqual(grant["schema_version"], 2)
        options = dict(concurrency_limit=2, clock=f.clock, catalog=dispatch_routing.load_catalog(b.catalog),
                       transports=(scheduler.CloudTransport("opencode"),))
        before = c.total_changes
        for _ in range(2):
            self.assertEqual(scheduler.plan(c, pid, **options).selected_task_ids, (b.task.id,))
        self.assertEqual(c.total_changes, before)
        lease = scheduler.acquire_or_renew(c, pid, "reserve", clock=f.clock)
        attempt, = scheduler.dispatch_ready(c, pid, lease, **options).attempts
        scheduler.release(c, lease, clock=f.clock)
        f.aid = attempt.id
        self.assertEqual(attempt.status, "created")
        self.assertEqual(domain.get_task(c, b.task.id).status, "running")
        reserved = f.one(scheduler.CLOUD_RESERVED_EVENT)
        audit = f.one(scheduler.CLOUD_DECISION_EVENT)
        route = f.one(dispatch_routing.ROUTE_DECIDED_EVENT)
        caps = f.one(providers.ATTEMPT_CAPABILITY_EVENT)
        for row in (reserved, audit, route, caps):
            self.assertEqual(row["selection"], selection)
            self.assertEqual(row["attempt_id"], f.aid)
        self.assertEqual(reserved["approval_command_id"], grant["command_id"])
        self.assertEqual(reserved["binding_digest"], grant["binding_digest"])
        self.assertEqual(reserved["catalog_digest"], grant["catalog_digest"])
        self.assertEqual(reserved["harness_digest"], harness.snapshot_digest)
        self.assertEqual(audit["effect"], "reserved")
        self.assertEqual(reserved["provider_digest"], snap["snapshot_digest"])
        self.assertEqual(reserved["decision_digest"], audit["decision_digest"])
        self.assertEqual(reserved["route_decision_digest"], route["decision_digest"])
        fake = phase4.FakeHerdr()
        fake.agents["ceo"] = dict(b.agent, agent_status="working")
        current = fake.current_pane
        fake.current_pane = lambda target=None: current(target) if target == "p1" else fake.agents["ceo"]
        fake.after["start"] = lambda: fake.agents["clouddev"].update(
            agent_session={"kind": "id", "source": "herdr:opencode", "value": worker})
        fake.split_pane = mock.Mock(wraps=fake.split_pane)
        for _ in range(2):
            cli = _load_teamctl()
            with mock.patch.object(cli, "_herdr_adapter", return_value=fake), \
                    mock.patch.object(cli, "current_session_identity", return_value=b.fixture.state["herdr_session"]), \
                    mock.patch.object(cli, "require_herdr"), mock.patch.object(cli, "preflight_kind"):
                f.run_cli(cli, ["launch", "--role", "developer", "--name", "clouddev",
                                "--route", "--scheduled-task-id", b.task.id])
        self.assertEqual(fake.effects, ["split", "start", "prompt"])
        self.assertEqual(fake.argv, ["--auto", "--standalone"])
        self.assertIn(f.aid, fake.prompt)
        self.assertEqual(domain.get_attempt(c, f.aid).status, "active")
        start, = c.execute("SELECT payload_json FROM commands WHERE kind='agent.start' "
                           "AND json_extract(evidence_json,'$.attempt_id')=?", (f.aid,))
        self.assertEqual(json.loads(start[0])["argv"][-3:], ["--", "--auto", "--standalone"])
        self.assertEqual(fake.agents["clouddev"]["agent"], "opencode")
        config = ('{"default_agent":"herdr-developer","model":"deepseek/deepseek-flash",'
                  '"agents":{"herdr-developer":{"model":"deepseek/deepseek-flash"}}}')
        self.assertEqual(fake.split_pane.call_args.kwargs["extra"],
                         ["--env", "OPENCODE_CONFIG_CONTENT=" + config])
        f.clock.value += timedelta(seconds=2)
        with storage.transaction(c):
            f.report()
        harness_usage.drain_terminal_usage(c, pid, sessions_root=f.p.sessions, clock=f.clock)
        marker = f.one("usage.collection_finalized")
        self.assertEqual(marker["status"], "exact", marker)
        self.assertEqual(marker["native_session_id"], worker)
        self.assertEqual(marker["ledger_digest"], digests[worker])
        self.assertNotEqual(digests[worker], digests[db.NATIVE])
        self.assertEqual(f.one("usage.session_binding")["ledger_ref"]["digest"], digests[worker])
        ledger, = [r for r in usage.list_usage(c, pid) if r.source == "harness_session_ledger"]
        self.assertEqual(ledger.total_tokens, 5)
        self.assertEqual(scheduler._durable_token_usage(c, pid, b.task.id).total_tokens, 5)
        self.assertFalse(harness_usage.drain_terminal_usage(c, pid, sessions_root=f.p.sessions))
