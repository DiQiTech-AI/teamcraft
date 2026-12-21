"""Lane D: worker settled wake chain tests (dev acceptance).

Everything runs against an isolated temporary project root, a real
migrated SQLite runtime, independent connections, and a fake Herdr
transport double.  The current project runtime database is never touched
and no real prompt is ever sent.  Counting is done by the deterministic
event ids (H) and their ``event_seq`` links; other business events are
inspected separately.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from teamcraft import (
    ceo_initialization as init,
    domain,
    events,
    leader,
    runtime_adapter,
    storage,
    wake,
)

TEAMCTL_SCRIPT = (Path(__file__).resolve().parents[1]
                  / ".agents" / "skills" / "teamcraft" / "scripts"
                  / "teamctl.py")


def _load_teamctl():
    spec = importlib.util.spec_from_file_location(
        "teamctl_worker_settled_wake", TEAMCTL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEAMCTL = _load_teamctl()

CEO = "ceo"
WORKER = "dev1"
WORKER2 = "dev2"
WORKER_PANE = "w1:dev1"
WORKER_TERMINAL = "terminal-dev1"
WORKER2_PANE = "w1:dev2"
WORKER2_TERMINAL = "terminal-dev2"
CEO_PANE = "w1:p1"
CEO_TERMINAL = "terminal-ceo"


class FakeHerdr:
    """Transport double for the CLI's only external seam (``_herdr_adapter``).

    Occupants are keyed by pane; per-name live states are settable.  A pane
    whose name has no recorded occupant fails closed, mirroring Herdr.
    """

    def __init__(self) -> None:
        self.states: dict[str, str] = {}
        self.natives: dict[str, str] = {}
        self.panes: dict[str, str] = {}
        self.terminals: dict[str, str] = {}
        self.agents: dict[str, str] = {}
        self.sessions: dict[str, dict] = {}
        self.shell_panes: set[str] = set()
        self.prompts: list[dict] = []

    def set(self, name: str, *, pane: str, terminal: str, native: str,
            state: str, agent: str = "codex",
            agent_session: dict | None = None) -> None:
        self.states[name] = state
        self.natives[name] = native
        self.panes[name] = pane
        self.terminals[name] = terminal
        self.agents[name] = agent
        if agent_session is not None:
            self.sessions[name] = agent_session
        else:
            self.sessions.pop(name, None)

    def _occupant(self, name: str) -> dict:
        session = self.sessions.get(
            name, {"kind": "native", "value": self.natives[name]})
        return {"pane_id": self.panes[name],
                "terminal_id": self.terminals[name],
                "name": name, "agent": self.agents.get(name, "codex"),
                "agent_status": self.states[name],
                "agent_session": session}

    def current_pane(self, pane_id: str) -> dict:
        for name, pane in self.panes.items():
            if pane == pane_id:
                if pane_id in self.shell_panes:
                    return {"pane_id": pane_id,
                            "terminal_id": self.terminals[name]}
                return self._occupant(name)
        raise TEAMCTL.TeamctlError(f"pane not found: {pane_id}")

    def get_agent(self, name: str) -> dict:
        if name in self.panes:
            return self._occupant(name)
        raise TEAMCTL.TeamctlError(f"agent not found: {name}")

    def process_info(self, pane_id: str) -> dict:
        return {"result": {"process_info": {
            "shell_pid": 4242, "foreground_processes": []}}}

    def prompt_agent(self, name, prompt, *, wait=False, timeout_ms=None) -> dict:
        self.prompts.append({"name": name, "wait": wait,
                             "timeout_ms": timeout_ms,
                             "prompt_len": len(prompt)})
        return {"accepted": True}


class WorkerWatchBase(unittest.TestCase):
    """Isolated temp project + real migrated SQLite + fake Herdr."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "repo"
        self.root.mkdir()
        source = Path(__file__).resolve().parents[1] / ".agents" / "skills"
        shutil.copytree(source / "teamcraft-ceo",
                        self.root / ".agents/skills/teamcraft-ceo")
        skill = self.root / ".agents/skills/teamcraft"
        skill.mkdir(parents=True)
        shutil.copy2(source / "teamcraft/SKILL.md", skill / "SKILL.md")
        env = {"HERDR_ENV": "1",
               "HERDR_SOCKET_PATH": str(self.root / "herdr.sock")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn, _ = runtime_adapter.open_runtime(self.root)
        self.addCleanup(self.conn.close)
        self.herdr = FakeHerdr()
        adapter_patcher = mock.patch.object(TEAMCTL, "_herdr_adapter",
                                            return_value=self.herdr)
        adapter_patcher.start()
        self.addCleanup(adapter_patcher.stop)
        self.parser = TEAMCTL.build_parser()
        self.worker_native = str(uuid.uuid4())
        self.worker2_native = str(uuid.uuid4())
        self.ceo_native = str(uuid.uuid4())
        self.herdr.set(CEO, pane=CEO_PANE, terminal=CEO_TERMINAL,
                       native=self.ceo_native, state="idle")
        self.herdr.set(WORKER, pane=WORKER_PANE, terminal=WORKER_TERMINAL,
                       native=self.worker_native, state="working")
        self.herdr.set(WORKER2, pane=WORKER2_PANE, terminal=WORKER2_TERMINAL,
                       native=self.worker2_native, state="idle")
        self.state = {
            "version": runtime_adapter.STATE_VERSION,
            "team_id": "team-lane-d",
            "project_root": str(self.root),
            "herdr_session": TEAMCTL.current_session_identity(),
            "created_at": 1,
            "members": {
                CEO: self._member(CEO, role="ceo", pane=CEO_PANE,
                                  terminal=CEO_TERMINAL,
                                  native=self.ceo_native),
                WORKER: self._member(WORKER, role="developer",
                                     pane=WORKER_PANE,
                                     terminal=WORKER_TERMINAL,
                                     native=self.worker_native),
                WORKER2: self._member(WORKER2, role="tester",
                                      pane=WORKER2_PANE,
                                      terminal=WORKER2_TERMINAL,
                                      native=self.worker2_native,
                                      task="lane D second worker task"),
            },
        }
        runtime_adapter.sync_state(self.conn, self.state)
        view = runtime_adapter.team_view(self.conn)
        self.team_id = str(view["team_id"])
        self.project_id = runtime_adapter.project_id_for_root(
            self.conn, str(self.root))
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "lane-d-fixture", ttl_seconds=1_000_000)
        self.command_id = self._submit_worker_prompt(lease, WORKER)
        self.command_id2 = self._submit_worker_prompt(lease, WORKER2)
        leader.release(self.conn, leader.project_scope(self.project_id),
                       "lane-d-fixture")

    # -- fixture helpers ---------------------------------------------------

    def _member(self, name: str, *, role: str, pane: str | None,
                terminal: str | None, native: str | None,
                task: str = "lane D test task") -> dict:
        return {
            "name": name, "role": role, "responsibility": "test",
            "kind": "codex", "task": task, "ownership": [],
            "read_only": True, "cwd": str(self.root),
            "from_pane_id": pane, "pane_id": pane, "terminal_id": terminal,
            "agent_session": ({"kind": "native", "value": native}
                              if native else None),
            "agent_args": [], "opencode_config_content": None,
            "direction": None, "start_timeout_ms": 30_000,
            "phase": "prompt_submitted",
            "prompt_may_have_been_delivered": True,
            "live_state": "working", "error": None, "task_id": None,
            "attempt_id": None, "session_id": None,
            "created_at": 1, "updated_at": 1,
        }

    def _submit_worker_prompt(self, lease, name: str, *,
                              prompt_text: str = "lane D fixture assignment",
                              attempt_id: str | None = None) -> str:
        member = self.member(name)
        command = runtime_adapter.stage_claim(
            self.conn, team_id=self.team_id, member=name,
            stage=runtime_adapter.STAGE_PROMPT, lease=lease,
            task_id=member["task_id"],
            attempt_id=attempt_id or member["attempt_id"],
            payload={"prompt_text": prompt_text},
        )
        runtime_adapter.stage_confirm(self.conn, command.id, lease=lease,
                                      evidence={"transport": "submitted"})
        runtime_adapter.record_prompt_delivery(self.conn, command.id,
                                               "submitted")
        return command.id

    def member(self, name: str) -> dict:
        return runtime_adapter.team_view(self.conn)["members"][name]

    def digest_for(self, name: str, task_id: str, attempt_id: str,
                   session_id: str, command_id: str) -> str:
        """The spec §3 H: canonical JSON list -> SHA-256 lowercase hex."""
        source = json.dumps(
            ["worker-settled-v1", self.project_id, name, task_id,
             attempt_id, session_id, command_id],
            ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    def ids_for(self, name: str) -> tuple[str, str, str]:
        member = self.member(name)
        digest = self.digest_for(name, member["task_id"],
                                 member["attempt_id"], member["session_id"],
                                 self.command_id if name == WORKER
                                 else self.command_id2)
        self.assertEqual(
            TEAMCTL._worker_watch_digest(self.project_id, name,
                                         member["task_id"],
                                         member["attempt_id"],
                                         member["session_id"],
                                         self.command_id if name == WORKER
                                         else self.command_id2),
            digest,
            "implementation digest must match the spec formula",
        )
        return digest, f"worker-active-v1-{digest}", \
            f"worker-settled-v1-{digest}"

    def rows_of_kind(self, kind: str) -> list:
        return self.conn.execute(
            "SELECT event_id, project_id, task_id, attempt_id, payload_json,"
            " seq FROM events WHERE kind=? ORDER BY seq",
            (kind,)).fetchall()

    def run_status(self, *, record: bool = False):
        argv = ["status", "--cwd", str(self.root)]
        if record:
            argv.append("--record-worker-activity")
        args = self.parser.parse_args(argv)
        buffer = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(buffer), \
                contextlib.redirect_stderr(errors):
            code = args.handler(args)
        self.assertEqual(code, 0)
        return json.loads(buffer.getvalue()), errors.getvalue()

    def run_status_expect_teamctl_error(self) -> None:
        args = self.parser.parse_args(
            ["status", "--record-worker-activity", "--cwd", str(self.root)])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(TEAMCTL.TeamctlError):
                args.handler(args)
        # Fail closed: a failed opt-in status prints no status payload.
        self.assertEqual(buffer.getvalue(), "")

    def run_wake_dispatch(self) -> dict:
        args = self.parser.parse_args(["wake-dispatch", "--cwd",
                                       str(self.root)])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = args.handler(args)
        self.assertEqual(code, 0)
        return json.loads(buffer.getvalue())

    def initialize_ceo(self):
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "lane-d-ceo-init", ttl_seconds=1_000_000)
        _, nonce = init.discover_and_issue(self.conn, self.project_id, CEO,
                                           nonce_ttl_seconds=300)
        init.mark_bootstrap_unknown(self.conn, self.project_id, nonce,
                                    lease=lease)
        initialized = init.record_bootstrap_submitted_assumed(
            self.conn, self.project_id, nonce,
            native_session_id=self.ceo_native, session_state="working",
            lease=lease)
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET session_id=? WHERE name=?",
                (initialized.teamcraft_session_id, CEO))
        leader.release(self.conn, leader.project_scope(self.project_id),
                       "lane-d-ceo-init")
        self.tsid = initialized.teamcraft_session_id
        return initialized

    def set_ceo_session(self, state: str) -> None:
        row = self.conn.execute(
            "SELECT state FROM sessions WHERE id=?", (self.tsid,)).fetchone()
        if str(row[0]) != state:
            domain.observe_session(self.conn, self.tsid, state)


class WorkerWatchSnapshotTests(WorkerWatchBase):
    """Spec §2.3 eligibility: who is watchable, and what arms a member."""

    def test_confirmed_versioned_delivery_is_watchable_and_unarmed(self):
        # Snapshot BEFORE any recording round: a confirmed versioned
        # delivery is watchable, and without committed activity it is
        # unarmed (armed flips only after a wake.worker_active Event).
        snapshot = self._snapshot()
        self.assertEqual(sorted(snapshot), [WORKER, WORKER2])
        self.assertEqual(snapshot[WORKER], (self.command_id, False))
        self.assertEqual(snapshot[WORKER2], (self.command_id2, False))

    def _snapshot(self) -> dict:
        conn = self.conn
        return TEAMCTL._worker_watch_snapshot(
            conn, runtime_adapter.team_view(conn), self.project_id)

    def test_ceo_and_legacy_and_unbound_members_are_excluded(self):
        # dev2 loses its native binding -> identity missing -> skipped.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET agent_session_json=NULL WHERE name=?",
                (WORKER2,))
        snapshot = self._snapshot()
        self.assertEqual(sorted(snapshot), [WORKER])
        # The CEO is never watched, whatever its delivery state.
        self.assertNotIn(CEO, snapshot)

    def test_terminal_attempt_is_excluded(self):
        member = self.member(WORKER)
        domain.transition_attempt(self.conn, member["attempt_id"],
                                  "abandon")
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)

    def test_changed_native_identity_is_excluded(self):
        member = self.member(WORKER)
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE sessions SET native_session_id=? WHERE id=?",
                (str(uuid.uuid4()), member["session_id"]))
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)

    def test_legacy_unversioned_prompt_is_not_guessed(self):
        # A confirmed prompt command WITHOUT a versioned delivery row is
        # never guessed as a watchable delivery.
        with storage.transaction(self.conn):
            self.conn.execute(
                "DELETE FROM prompt_deliveries WHERE command_id=?",
                (self.command_id,))
            self.conn.execute(
                "INSERT INTO commands (id, idempotency_key, kind,"
                " payload_json, evidence_json, state, requested_at,"
                " updated_at) VALUES (?,?,?,?,?,?,?,?)",
                ("cmd-legacy-1", "key-legacy-1", "agent.prompt",
                 json.dumps({"member": WORKER, "prompt_text": "old"}),
                 "{}", "confirmed", "2026-12-01T00:00:00+00:00",
                 "2026-12-01T00:00:00+00:00"))
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)

    def test_inflight_or_ambiguous_delivery_pauses_with_coarse_diagnostic(self):
        # sending in flight -> pause + coarse stderr diagnostic.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE prompt_deliveries SET state='sending'"
                " WHERE command_id=?", (self.command_id,))
        args = self.parser.parse_args(
            ["status", "--record-worker-activity", "--cwd", str(self.root)])
        buffer, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buffer), \
                contextlib.redirect_stderr(errors):
            self.assertEqual(args.handler(args), 0)
        self.assertIn(WORKER, errors.getvalue())
        self.assertIn("paused", errors.getvalue())
        # No internal evidence leaks into the stdout status payload.
        payload = json.loads(buffer.getvalue())
        self.assertNotIn(self.command_id, buffer.getvalue())
        self.assertNotIn(self.worker_native, buffer.getvalue())
        # unknown delivery -> same fail-closed pause.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE prompt_deliveries SET state='unknown'"
                " WHERE command_id=?", (self.command_id,))
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)
        self.assertIn(WORKER2, snapshot)
        # Two competing submitted deliveries -> ambiguous -> pause.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE prompt_deliveries SET state='submitted'"
                " WHERE command_id=?", (self.command_id,))
            self.conn.execute(
                "INSERT INTO commands (id, idempotency_key, kind,"
                " payload_json, evidence_json, state, requested_at,"
                " updated_at) VALUES (?,?,?,?,?,?,?,?)",
                ("cmd-rival-1", "key-rival-1", "agent.prompt",
                 json.dumps({"member": WORKER,
                             "attempt_id": self.member(WORKER)["attempt_id"]}),
                 "{}", "confirmed", "2026-12-01T00:00:00+00:00",
                 "2026-12-01T00:00:00+00:00"))
            self.conn.execute(
                "INSERT INTO prompt_deliveries (command_id, attempt_id,"
                " session_id, task_version, brief_version, brief_digest,"
                " evidence_version, state, updated_at, note)"
                " SELECT ?, attempt_id, session_id, task_version,"
                " brief_version, brief_digest, evidence_version, 'submitted',"
                " updated_at, NULL FROM prompt_deliveries"
                " WHERE command_id=?", ("cmd-rival-1", self.command_id))
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)

    def test_committed_activity_arms_and_settled_skips(self):
        member = self.member(WORKER)
        digest, active_id, settled_id = self.ids_for(WORKER)
        active_payload = json.dumps(
            {"member": WORKER, "prompt_command_id": self.command_id},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        events.append_event(
            self.conn, "wake.worker_active", event_id=active_id,
            project_id=self.project_id, task_id=member["task_id"],
            attempt_id=member["attempt_id"], payload_json=active_payload)
        snapshot = self._snapshot()
        self.assertEqual(snapshot[WORKER], (self.command_id, True))
        settled_payload = json.dumps(
            {"member": WORKER, "prompt_command_id": self.command_id,
             "priority": 50, "dedupe_key": settled_id},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        events.append_event(
            self.conn, "watch.worker_settled", event_id=settled_id,
            project_id=self.project_id, task_id=member["task_id"],
            attempt_id=member["attempt_id"], payload_json=settled_payload)
        snapshot = self._snapshot()
        self.assertNotIn(WORKER, snapshot)  # already settled: never again


class WorkerWatchStateMachineTests(WorkerWatchBase):
    """Spec §3 two-step state machine through the real status handler."""

    def test_working_writes_exactly_one_active_and_no_domain_effects(self):
        before_members = runtime_adapter.team_view(self.conn)["members"]
        payload, _ = self.run_status(record=True)
        self.assertEqual(payload["session_match"], True)
        active = self.rows_of_kind("wake.worker_active")
        # dev1 is working -> armed; dev2 is idle with no activity evidence
        # -> nothing is written for it (no activity, no settled).
        self.assertEqual(len(active), 1)
        kinds = {row[0] for row in active}
        _, active_id, _ = self.ids_for(WORKER)
        self.assertIn(active_id, kinds)
        _, active_id2, _ = self.ids_for(WORKER2)
        self.assertNotIn(active_id2, kinds)
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        # No domain transition, no report, no phase/live_state change.
        after_members = runtime_adapter.team_view(self.conn)["members"]
        self.assertEqual(after_members[WORKER]["phase"], "prompt_submitted")
        self.assertEqual(after_members[WORKER]["live_state"], "working")
        self.assertEqual(
            int(self.conn.execute(
                "SELECT COUNT(*) FROM worker_reports").fetchone()[0]), 0)
        member = self.member(WORKER)
        attempt = domain.get_attempt(self.conn, member["attempt_id"])
        self.assertNotIn(attempt.status,
                         domain.TERMINAL_ATTEMPT_STATUSES)
        # The active event carries the strict whitelist payload.
        row = [r for r in active if r[0] == active_id][0]
        self.assertEqual(json.loads(row[4]),
                         {"member": WORKER,
                          "prompt_command_id": self.command_id})
        self.assertEqual(row[1], self.project_id)
        self.assertEqual(row[2], member["task_id"])
        self.assertEqual(row[3], member["attempt_id"])
        # Active events alone never queue a Wake.
        self.assertEqual(wake.list_wakes(self.conn, self.project_id), ())

    def test_initial_idle_or_done_never_writes(self):
        self.run_status(record=True)  # dev2 idle: no events for it
        settled = self.rows_of_kind("watch.worker_settled")
        self.assertEqual(settled, [])
        active = self.rows_of_kind("wake.worker_active")
        _, active_id2, _ = self.ids_for(WORKER2)
        self.assertNotIn(active_id2, {row[0] for row in active})
        # done is equally a no-op before any activity evidence.
        self.herdr.states[WORKER2] = "done"
        self.run_status(record=True)
        self.assertNotIn(active_id2,
                         {row[0] for row in self.rows_of_kind("wake.worker_active")})
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_blocked_to_done_settles_once_and_repeats_are_silent(self):
        self.herdr.states[WORKER2] = "blocked"
        self.run_status(record=True)
        _, _, settled_id2 = self.ids_for(WORKER2)
        active = self.rows_of_kind("wake.worker_active")
        self.assertIn(f"worker-active-v1-"
                      f"{self.ids_for(WORKER2)[0]}", {r[0] for r in active})
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        self.herdr.states[WORKER2] = "done"
        payload, _ = self.run_status(record=True)
        settled = self.rows_of_kind("watch.worker_settled")
        self.assertEqual(len(settled), 1)
        self.assertEqual(settled[0][0], settled_id2)
        member = self.member(WORKER2)
        self.assertEqual(settled[0][1], self.project_id)
        self.assertEqual(settled[0][2], member["task_id"])
        self.assertEqual(settled[0][3], member["attempt_id"])
        self.assertEqual(json.loads(settled[0][4]),
                         {"member": WORKER2,
                          "prompt_command_id": self.command_id2,
                          "priority": 50, "dedupe_key": settled_id2})
        # Repeated status rounds after settling never duplicate.
        for _ in range(3):
            self.run_status(record=True)
        self.assertEqual(len(self.rows_of_kind("watch.worker_settled")), 1)
        # No NEW active Event after settling: dev1's arm already existed
        # in the captured list; repeats are byte-identical no-ops.
        self.assertEqual(len(self.rows_of_kind("wake.worker_active")),
                         len(active))

    def test_working_after_settled_never_renotifies(self):
        self.herdr.states[WORKER2] = "idle"
        self.run_status(record=True)   # dev2: armed? no active yet -> nothing
        # First give dev2 activity, then settle, then flip back to working.
        self.herdr.states[WORKER2] = "working"
        self.run_status(record=True)   # active
        self.herdr.states[WORKER2] = "idle"
        self.run_status(record=True)   # settled
        self.assertEqual(len(self.rows_of_kind("watch.worker_settled")), 1)
        active_count = len(self.rows_of_kind("wake.worker_active"))
        self.herdr.states[WORKER2] = "working"
        self.run_status(record=True)   # activity after settling: no write
        self.herdr.states[WORKER2] = "idle"
        self.run_status(record=True)   # still silent
        self.assertEqual(len(self.rows_of_kind("watch.worker_settled")), 1)
        self.assertEqual(len(self.rows_of_kind("wake.worker_active")),
                         active_count)

    def test_unknown_and_missing_samples_never_advance_or_erase(self):
        self.run_status(record=True)  # dev1 working -> active
        _, active_id, _ = self.ids_for(WORKER)
        self.assertIn(active_id, {r[0] for r in self.rows_of_kind("wake.worker_active")})
        # unknown observation: no advance, proven activity is not erased.
        self.herdr.states[WORKER] = "unknown"
        self.run_status(record=True)
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        self.assertIn(active_id, {r[0] for r in self.rows_of_kind("wake.worker_active")})
        # missing occupant (bare shell in the pane): same.
        self.herdr.shell_panes.add(WORKER_PANE)
        self.run_status(record=True)
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        self.herdr.shell_panes.discard(WORKER_PANE)
        # identity recovers to the same native session; only a proven
        # idle sample may settle the armed member.
        self.herdr.states[WORKER] = "idle"
        self.run_status(record=True)
        settled = self.rows_of_kind("watch.worker_settled")
        self.assertEqual(len(settled), 1)
        self.assertEqual(settled[0][0],
                         self.ids_for(WORKER)[2])

    def test_bare_status_and_disabled_dispatch_write_nothing(self):
        baseline = int(self.conn.execute(
            "SELECT COUNT(*) FROM events").fetchone()[0])
        self.run_status(record=False)  # plain status: read-only
        self.assertEqual(int(self.conn.execute(
            "SELECT COUNT(*) FROM events").fetchone()[0]), baseline)
        self.assertEqual(self.rows_of_kind("wake.worker_active"), [])
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_session_mismatch_writes_nothing(self):
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE runtime_meta SET herdr_session_json=? WHERE id=1",
                (json.dumps({"socket_path": "/nowhere/else.sock",
                             "socket_device": None, "socket_inode": None},
                            sort_keys=True),))
        payload, _ = self.run_status(record=True)
        self.assertEqual(payload["session_match"], False)
        self.assertEqual(self.rows_of_kind("wake.worker_active"), [])
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_no_team_writes_nothing(self):
        empty_root = Path(self.temp.name).resolve() / "empty"
        empty_root.mkdir()
        args = self.parser.parse_args(
            ["status", "--record-worker-activity", "--cwd", str(empty_root)])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(args.handler(args), 0)
        self.assertEqual(json.loads(buffer.getvalue())["team"], None)


class WorkerWatchWritePhaseTests(WorkerWatchBase):
    """Spec §2.5/§3 race guards, exercised white-box on the private writer."""

    def _store(self) -> TEAMCTL.StateStore:
        return TEAMCTL.StateStore(self.root)

    def _snapshot_dict(self) -> dict:
        return runtime_adapter.team_view(self.conn)

    def test_settled_requires_committed_active_even_when_armed(self):
        # A stale "armed" view must not consume a concurrent activity
        # window: with no committed active event, an idle sample writes
        # nothing at all.
        store = self._store()
        TEAMCTL._record_worker_activity(
            store, self._snapshot_dict(), self.project_id,
            {WORKER: (self.command_id, True)}, {WORKER: "idle"})
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_stale_sample_is_dropped_when_identity_changed(self):
        store = self._store()
        snapshot = self._snapshot_dict()
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET phase='prompt_skipped' WHERE name=?",
                (WORKER,))
        TEAMCTL._record_worker_activity(
            store, snapshot, self.project_id,
            {WORKER: (self.command_id, True)}, {WORKER: "idle"})
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET phase='prompt_submitted' WHERE name=?",
                (WORKER,))

    def test_stale_sample_is_dropped_when_command_changed(self):
        store = self._store()
        snapshot = self._snapshot_dict()
        # The delivery turns ambiguous after the snapshot: the write phase
        # re-reads it and must drop the sample instead of writing.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE prompt_deliveries SET state='unknown'"
                " WHERE command_id=?", (self.command_id,))
        TEAMCTL._record_worker_activity(
            store, snapshot, self.project_id,
            {WORKER: (self.command_id, True)}, {WORKER: "idle"})
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_busy_project_lease_fails_closed(self):
        other = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "lane-d-rival", ttl_seconds=1_000_000)
        try:
            self.run_status_expect_teamctl_error()
        finally:
            leader.release(self.conn, leader.project_scope(self.project_id),
                           "lane-d-rival")
        self.assertEqual(self.rows_of_kind("wake.worker_active"), [])
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])
        self.assertIsNotNone(other)

    def test_event_id_collision_fails_closed(self):
        member = self.member(WORKER)
        _, active_id, _ = self.ids_for(WORKER)
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO events (event_id, kind, project_id, task_id,"
                " attempt_id, payload_json, occurred_at)"
                " VALUES (?, 'wake.worker_active', ?, ?, ?, '{\"wrong\": true}',"
                " '2026-12-15T00:00:00+00:00')",
                (active_id, self.project_id, member["task_id"],
                 member["attempt_id"]))
        self.run_status_expect_teamctl_error()
        self.assertEqual(self.rows_of_kind("watch.worker_settled"), [])

    def test_replayed_active_write_is_idempotent(self):
        # Two observers racing on the same armed=False working sample must
        # converge on ONE event: the deterministic id makes the second
        # append a byte-identical no-op.
        store = self._store()
        snapshot = self._snapshot_dict()
        watched = {WORKER: (self.command_id, False)}
        samples = {WORKER: "working"}
        TEAMCTL._record_worker_activity(store, snapshot, self.project_id,
                                        watched, samples)
        TEAMCTL._record_worker_activity(store, snapshot, self.project_id,
                                        watched, samples)
        active = self.rows_of_kind("wake.worker_active")
        _, active_id, _ = self.ids_for(WORKER)
        self.assertEqual([row[0] for row in active], [active_id])


class WorkerWakeDispatchChainTests(WorkerWatchBase):
    """Spec §4: settled flows through the existing ingest/budget/ack chain."""

    def test_active_advances_cursor_without_wake_and_settled_dispatches_once(
            self):
        self.initialize_ceo()
        self.set_ceo_session("idle")
        # Round 1: working -> active only.
        self.run_status(record=True)
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "idle")
        self.assertEqual(self.herdr.prompts, [])
        self.assertEqual(wake.list_wakes(self.conn, self.project_id), ())
        cursor = wake.get_cursor(self.conn, self.project_id)
        self.assertIsNotNone(cursor)
        active = self.rows_of_kind("wake.worker_active")
        self.assertEqual(len(active), 1)
        self.assertEqual(cursor.scanned_seq, active[0][5])
        # Round 2: idle -> settled; dispatch delivers exactly once.
        self.herdr.states[WORKER] = "idle"
        self.run_status(record=True)
        settled = self.rows_of_kind("watch.worker_settled")
        self.assertEqual(len(settled), 1)
        _, _, settled_id = self.ids_for(WORKER)
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "submitted")
        self.assertEqual(self.herdr.prompts, [{"name": CEO, "wait": False,
                                               "timeout_ms": 120_000,
                                               "prompt_len":
                                               self.herdr.prompts[0]["prompt_len"]}])
        rows = wake.list_wakes(self.conn, self.project_id)
        self.assertEqual(len(rows), 1)
        item = rows[0]
        self.assertEqual(item.state, "submitted")
        self.assertEqual(item.priority, 50)
        self.assertEqual(item.dedupe_key, settled_id)
        self.assertEqual(item.target_ceo_name, CEO)
        links = self.conn.execute(
            "SELECT event_seq FROM wake_events WHERE wake_id=?",
            (item.id,)).fetchall()
        self.assertEqual([int(row[0]) for row in links], [settled[0][5]])
        # A later round never re-notifies and never re-sends.
        self.run_status(record=True)
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "idle")
        self.assertEqual(len(self.herdr.prompts), 1)
        self.assertEqual(len(self.rows_of_kind("watch.worker_settled")), 1)
        # ack/process then re-poll: still no duplicates anywhere.
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "lane-d-ack", ttl_seconds=1_000_000)
        wake.acknowledge_wake(self.conn, self.project_id, item.id, lease,
                              target_session_id=self.ceo_native,
                              acknowledged_through_seq=item.last_seq)
        wake.mark_processed(self.conn, self.project_id, item.id, lease)
        leader.release(self.conn, leader.project_scope(self.project_id),
                       "lane-d-ack")
        self.run_status(record=True)
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "idle")
        self.assertEqual(len(self.herdr.prompts), 1)
        self.assertEqual(len(wake.list_wakes(self.conn, self.project_id)), 1)

    def test_working_ceo_defers_settled_wake_until_idle(self):
        self.initialize_ceo()
        self.run_status(record=True)   # dev1 working -> active
        self.herdr.states[WORKER] = "idle"
        self.run_status(record=True)   # dev1 idle -> settled
        self.herdr.states[CEO] = "working"
        self.set_ceo_session("working")
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "deferred")
        self.assertEqual(out["reason"], "ceo_working")
        self.assertEqual(self.herdr.prompts, [])
        # Core session still working keeps waiting even if Herdr flaps.
        self.herdr.states[CEO] = "idle"
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "deferred")
        self.assertEqual(self.herdr.prompts, [])
        # Both sides idle -> delivered exactly once.
        self.set_ceo_session("idle")
        out = self.run_wake_dispatch()
        self.assertEqual(out["status"], "submitted")
        self.assertEqual(len(self.herdr.prompts), 1)


class ConsoleWorkerOptInTests(unittest.TestCase):
    """Spec §2.1: the worker loop opts in only with dispatch_wakes."""

    def _fake_status(self):
        return json.dumps({"team_id": "t", "session_match": True,
                           "members": []})

    def test_observe_appends_flag_only_when_opted_in(self):
        from teamcraft import console_worker
        seen: list[list[str]] = []

        def fake_run(command, timeout):
            seen.append(list(command))
            return 0, self._fake_status()

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".teamcraft").mkdir()
            with mock.patch("teamcraft.console_worker._run",
                            side_effect=fake_run):
                console_worker.observe(Path("teamctl.py"), root, 1)
                console_worker.observe(Path("teamctl.py"), root, 1,
                                       record_worker_activity=True)
        plain, opted = seen
        self.assertNotIn("--record-worker-activity", plain)
        self.assertEqual(opted[2], "status")
        self.assertEqual(opted[3], "--record-worker-activity")
        # --cwd keeps its last-argument root resolution contract.
        self.assertEqual(opted[opted.index("--cwd") + 1], str(root))
        self.assertEqual(plain, [opted[0], str(opted[1]), "status"]
                         + opted[4:])

    def test_loop_records_only_with_dispatch_wakes(self):
        from teamcraft import console_worker
        import threading

        for dispatch_wakes, expect_flag in ((True, True), (False, False)):
            seen: list[list[str]] = []

            def fake_run(command, timeout):
                seen.append(list(command))
                if command[2] == "status":
                    return 0, self._fake_status()
                return 0, ""

            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / ".teamcraft").mkdir()
                stop = threading.Event()
                calls = {"count": 0}

                def ready():
                    calls["count"] += 1
                    # ready() is polled by the wait loop, the outer loop,
                    # and (dispatch path only) the pre-dispatch guard: the
                    # dispatch-enabled round needs three True polls.
                    return calls["count"] <= (3 if dispatch_wakes else 2)

                with mock.patch("teamcraft.console_worker._run",
                                side_effect=fake_run):
                    console_worker.loop(Path("teamctl.py"), root, 0.01,
                                        dispatch_wakes, stop, ready)
            status_calls = [entry for entry in seen if entry[2] == "status"]
            dispatch_calls = [entry for entry in seen
                              if entry[2] == "wake-dispatch"]
            self.assertEqual(len(status_calls), 1)
            self.assertEqual("--record-worker-activity" in status_calls[0],
                             expect_flag)
            self.assertEqual(len(dispatch_calls), 1 if dispatch_wakes else 0)


class ClaudeWorkerWatchTests(WorkerWatchBase):
    """M1: Claude non-CEO workers participate in settled watch; invalid source/CEO skip."""

    CLAUDE_WORKER = "dev_claude"
    CLAUDE_PANE = "w1:dev_claude"
    CLAUDE_TERMINAL = "terminal-dev-claude"

    def setUp(self) -> None:
        super().setUp()
        self.claude_native = str(uuid.uuid4())
        self.claude_session = {
            "agent": "claude",
            "kind": "id",
            "value": self.claude_native,
            "source": "herdr:claude",
        }
        self.herdr.set(
            self.CLAUDE_WORKER,
            pane=self.CLAUDE_PANE,
            terminal=self.CLAUDE_TERMINAL,
            native=self.claude_native,
            state="working",
            agent="claude",
            agent_session=self.claude_session,
        )
        member = self._member(
            self.CLAUDE_WORKER,
            role="developer",
            pane=self.CLAUDE_PANE,
            terminal=self.CLAUDE_TERMINAL,
            native=self.claude_native,
            task="lane D claude worker task",
        )
        member["kind"] = "claude"
        member["agent_session"] = dict(self.claude_session)
        self.state["members"][self.CLAUDE_WORKER] = member
        runtime_adapter.sync_state(self.conn, self.state)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project_id),
            "lane-d-claude-fixture", ttl_seconds=1_000_000)
        self.claude_command_id = self._submit_worker_prompt(
            lease, self.CLAUDE_WORKER)
        leader.release(self.conn, leader.project_scope(self.project_id),
                       "lane-d-claude-fixture")

    def test_claude_worker_watch_binding_and_settled_closure(self):
        view = runtime_adapter.team_view(self.conn)
        ceo_names = TEAMCTL._worker_watch_ceo_names(view["members"])
        bound = TEAMCTL._worker_watch_binding(
            self.conn, self.CLAUDE_WORKER,
            view["members"][self.CLAUDE_WORKER], self.project_id, ceo_names)
        self.assertEqual(bound, self.claude_command_id)

        snapshot = TEAMCTL._worker_watch_snapshot(
            self.conn, view, self.project_id)
        self.assertEqual(
            snapshot[self.CLAUDE_WORKER], (self.claude_command_id, False))

        # working -> wake.worker_active, then idle -> watch.worker_settled.
        self.run_status(record=True)
        member = self.member(self.CLAUDE_WORKER)
        digest = self.digest_for(
            self.CLAUDE_WORKER, member["task_id"], member["attempt_id"],
            member["session_id"], self.claude_command_id)
        active_id = f"worker-active-v1-{digest}"
        settled_id = f"worker-settled-v1-{digest}"
        self.assertIn(
            active_id, {r[0] for r in self.rows_of_kind("wake.worker_active")})
        self.assertNotIn(
            settled_id,
            {r[0] for r in self.rows_of_kind("watch.worker_settled")})

        self.herdr.states[self.CLAUDE_WORKER] = "idle"
        self.run_status(record=True)
        settled_rows = [
            r for r in self.rows_of_kind("watch.worker_settled")
            if r[0] == settled_id
        ]
        self.assertEqual(len(settled_rows), 1)
        self.assertEqual(
            json.loads(settled_rows[0][4]),
            {"member": self.CLAUDE_WORKER,
             "prompt_command_id": self.claude_command_id,
             "priority": 50, "dedupe_key": settled_id},
        )

    def test_claude_illegal_source_and_ceo_are_skipped(self):
        view = runtime_adapter.team_view(self.conn)
        ceo_names = TEAMCTL._worker_watch_ceo_names(view["members"])

        # Illegal source fails closed -> skipped.
        for bad_session in (
            {**self.claude_session, "source": "herdr:codex"},
            {**self.claude_session, "source": "unknown"},
            {"agent": "claude", "kind": "id", "value": self.claude_native},
            {**self.claude_session, "value": "not-a-uuid"},
        ):
            with self.subTest(bad_session=bad_session):
                bad_member = dict(
                    view["members"][self.CLAUDE_WORKER],
                    agent_session=bad_session,
                )
                self.assertIsNone(
                    TEAMCTL._worker_watch_binding(
                        self.conn, self.CLAUDE_WORKER, bad_member,
                        self.project_id, ceo_names))

        # Claude CEO is never watched even with valid source/attempt/session.
        ceo_member = dict(view["members"][self.CLAUDE_WORKER], role="ceo")
        self.assertFalse(TEAMCTL._managed_settled_worker(ceo_member))
        self.assertIsNone(
            TEAMCTL._worker_watch_binding(
                self.conn, self.CLAUDE_WORKER, ceo_member,
                self.project_id, ceo_names))


if __name__ == "__main__":
    unittest.main()