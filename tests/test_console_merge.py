"""CTO review regressions for the console roster assembly path.

M1: one malformed ledger record (usage event / capability snapshot) must not
    500 the roster endpoint.  The affected member degrades its ledger-derived
    fields to null while every other member and the endpoint itself stay
    intact (teamcraft/query.py ``project_roster``).
M2: the supervisor observation cache -> roster merge
    (teamcraft/query.py ``_console_observations``) is fail-closed: only a
    host-verified, current-team, schema-1, tz-aware observation is merged;
    wrong team/root, session mismatch, error_kind, naive timestamps, corrupt
    JSON, missing files and oversized files all fall back to the database
    without raising.  One end-to-end assertion exercises the real writer
    (``teamcraft.console_worker.observe``) into the roster reader.

Low-risk #3/#4/#5 companion tests live in tests/test_console_worker.py.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from teamcraft import domain, events, fresh_start, providers, storage, usage
from teamcraft.query import QueryService

try:  # the API needs the web stack; core tests must stay runnable without it
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app

    _WEB_STACK_OK = True
except ImportError:  # pragma: no cover - depends on CI install order
    _WEB_STACK_OK = False

requires_web = unittest.skipUnless(_WEB_STACK_OK, "web dependencies unavailable")

#: Byte cap the observation reader applies before parsing (query.py).
OBSERVATION_READ_CAP_BYTES = 1024 * 1024


def _observation_payload(root: str, *, observed_at: object | None = None,
                         **overrides: object) -> dict:
    """A well-formed observation for the seeded ``dev_bad`` member."""

    when = observed_at if isinstance(observed_at, str) else (
        observed_at or datetime.now(timezone.utc)).isoformat()
    payload: dict = {
        "schema_version": 1,
        "observed_at": when,
        "source": "teamctl.status",
        "project_root": str(root),
        "team_id": "team-seed",
        "session_match": True,
        "members": [{"name": "dev_bad", "pane_id": "pane-bad",
                     "terminal_id": "term-bad", "agent_state": "working",
                     "inspection_error": False}],
        "error_kind": None,
    }
    payload.update(overrides)
    return payload


class RosterMergeFixture(unittest.TestCase):
    """Initialized root + one healthy and one ledger-corrupted member.

    ``dev_bad``  : its attempt carries malformed ledger records (usage event
                   and/or capability snapshot, per the ``corrupt_*`` flags;
                   CTO review M1 seeds).
    ``dev_good`` : healthy; its model/provider come from the agents table,
                   independent of the event ledger.
    """

    corrupt_usage = True
    corrupt_capability = True

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-console-merge-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.service = QueryService(self.db_path)
        self.observation_path = Path(self.root) / ".teamcraft" / "console-observation.json"
        self._seed()

    # -- seeding -------------------------------------------------------------

    def _seed(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            project = domain.create_project(conn, "alpha", self.root)
            self.project_id = project.id
            with storage.transaction(conn):
                conn.execute(
                    "INSERT INTO runtime_meta (id, team_id, project_root,"
                    " herdr_session_json, created_at) VALUES (1, 'team-seed', ?, '{}', 1)",
                    (self.root,))
                conn.execute(
                    "INSERT INTO agents (id, role, harness, model, provider, config_json)"
                    " VALUES ('agent_good', 'developer', 'codex',"
                    " 'good-model', 'good-provider', '{}')")
            self.task_bad, self.attempt_bad, self.session_bad = self._task_with_attempt(
                conn, "bad")
            self.task_good, self.attempt_good, self.session_good = self._task_with_attempt(
                conn, "good", agent_id="agent_good")
            # Corrupted ledger records, bound to the bad member's attempt.
            # Both payloads are valid JSON but structurally malformed, so
            # decode_usage_event / get_attempt_capabilities raise
            # ConflictError at read time (review M1 root cause).
            with storage.transaction(conn):
                if self.corrupt_usage:
                    events.append_event(
                        conn, usage.USAGE_EVENT, project_id=project.id,
                        task_id=self.task_bad.id, attempt_id=self.attempt_bad.id,
                        payload_json=json.dumps(
                            {"record": {"role": "worker"}, "record_digest": "0" * 64}))
                if self.corrupt_capability:
                    events.append_event(
                        conn, providers.ATTEMPT_CAPABILITY_EVENT, project_id=project.id,
                        task_id=self.task_bad.id, attempt_id=self.attempt_bad.id,
                        payload_json=json.dumps(
                            {"harness_snapshot": {"broken": True}, "provider_snapshot": {}}))
            self._seed_member(conn, "dev_bad", self.task_bad, self.attempt_bad,
                              self.session_bad, "pane-bad", "term-bad")
            self._seed_member(conn, "dev_good", self.task_good, self.attempt_good,
                              self.session_good, "pane-good", "term-good")
        finally:
            conn.close()

    def _task_with_attempt(self, conn, name: str, *, agent_id: str | None = None):
        created = domain.create_task(conn, self.project_id, f"work {name}")
        domain.recompute_ready(conn, self.project_id)
        task = domain.get_task(conn, created.id)
        attempt = domain.create_attempt(conn, task.id, expected_version=task.version,
                                        agent_id=agent_id)
        domain.transition_attempt(conn, attempt.id, "start")
        domain.transition_attempt(conn, attempt.id, "activated")
        session = domain.register_session(conn, attempt.id, "herdr",
                                          pane_id=f"pane-{name}", state="working")
        return task, attempt, session

    def _seed_member(self, conn, name: str, task, attempt, session,
                     pane_id: str, terminal_id: str) -> None:
        with storage.transaction(conn):
            conn.execute(
                "INSERT INTO members (name, role, responsibility, kind, task,"
                " ownership_json, read_only, cwd, from_pane_id, pane_id, terminal_id,"
                " agent_session_json, agent_args_json, opencode_config_content,"
                " direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id,"
                " attempt_id, session_id, created_at, updated_at)"
                " VALUES (?,?,?,?,?,'[]',0,?,NULL,?,?,NULL,'[]',NULL,NULL,30000,"
                " 'prompt_submitted',0,'idle',NULL,?,?,?,1,2)",
                (name, "developer", "console merge test member", "codex", "do work",
                 self.root, pane_id, terminal_id, task.id, attempt.id, session.id))

    # -- helpers ---------------------------------------------------------------

    def roster_members(self) -> dict:
        payload = self.service.project_roster(self.project_id)
        return {item["name"]: item for item in payload["items"]}

    def write_observation(self, content: str) -> None:
        self.observation_path.write_text(content, encoding="utf-8")

    def assert_bad_member_degraded(self, members: dict) -> None:
        bad = members["dev_bad"]
        # Ledger-derived fields degrade to null for the corrupt member ...
        self.assertIsNone(bad["reported_model"])
        self.assertIsNone(bad["model"])
        self.assertIsNone(bad["provider"])
        self.assertIsNone(bad["usage"])
        # ... while non-ledger facts stay intact.
        self.assertEqual(bad["task_status"], "running")
        self.assertEqual(bad["attempt_status"], "active")

    def assert_good_member_intact(self, members: dict) -> None:
        good = members["dev_good"]
        self.assertEqual(good["configured_model"], "good-model")
        self.assertEqual(good["model"], "good-model")
        self.assertEqual(good["provider"], "good-provider")
        self.assertIsNotNone(good["usage"])
        self.assertIsNone(good["reported_model"])


# ---------------------------------------------------------------------------
# M1: roster resilience against a single corrupted ledger record
# ---------------------------------------------------------------------------


class RosterLedgerResilienceTests(RosterMergeFixture):
    """Both ledger record kinds corrupted on the same member."""

    def test_corrupt_ledger_records_degrade_only_that_member(self) -> None:
        members = self.roster_members()  # must not raise
        self.assert_bad_member_degraded(members)
        self.assert_good_member_intact(members)

    @requires_web
    def test_roster_endpoint_returns_200_with_degraded_member(self) -> None:
        app = create_app(query_service=self.service)
        client = TestClient(app)
        token = app.state.token_store.ensure()
        response = client.get(
            f"/api/v1/projects/{self.project_id}/roster",
            headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200, response.text)
        members = {item["name"]: item for item in response.json()["items"]}
        self.assert_bad_member_degraded(members)
        self.assert_good_member_intact(members)


class CorruptUsageOnlyTests(RosterMergeFixture):
    corrupt_capability = False

    def test_corrupt_usage_record_degrades_member(self) -> None:
        members = self.roster_members()
        self.assert_bad_member_degraded(members)
        self.assert_good_member_intact(members)


class CorruptCapabilityOnlyTests(RosterMergeFixture):
    corrupt_usage = False

    def test_corrupt_capability_record_degrades_member(self) -> None:
        members = self.roster_members()
        self.assert_bad_member_degraded(members)
        self.assert_good_member_intact(members)


# ---------------------------------------------------------------------------
# M2: observation cache -> roster merge is fail-closed
# ---------------------------------------------------------------------------


class ConsoleObservationMergeTests(RosterMergeFixture):
    def test_valid_observation_is_merged(self) -> None:
        when = datetime.now(timezone.utc) - timedelta(seconds=30)  # "realtime"
        self.write_observation(json.dumps(_observation_payload(self.root, observed_at=when)))
        members = self.roster_members()
        self.assertEqual(members["dev_bad"]["observation_state"], "working")
        self.assertEqual(members["dev_bad"]["observation_time"], when.isoformat())
        # A member without an observation entry stays untouched.
        self.assertIsNone(members["dev_good"]["observation_state"])
        self.assertIsNone(members["dev_good"]["observation_time"])

    def test_symlinked_root_spelling_still_matches(self) -> None:
        # Review #4: writer and reader both normalize through realpath, so an
        # equivalent-but-differently-spelled root must still match.
        alias = Path(self.root).parent / (Path(self.root).name + "-alias")
        os.symlink(self.root, alias)

        def remove_alias() -> None:
            if alias.is_symlink():
                alias.unlink()

        self.addCleanup(remove_alias)
        self.write_observation(json.dumps(
            _observation_payload(self.root, project_root=os.path.realpath(str(alias)))))
        self.assertEqual(self.roster_members()["dev_bad"]["observation_state"], "working")

    def test_fail_closed_rejections_fall_back_to_database(self) -> None:
        good = _observation_payload(self.root)
        variants = [
            ("wrong_team_id", json.dumps({**good, "team_id": "another-team"})),
            ("wrong_project_root", json.dumps({**good, "project_root": "/somewhere/else"})),
            ("blank_project_root", json.dumps({**good, "project_root": "  "})),
            ("session_mismatch", json.dumps({**good, "session_match": False})),
            ("error_kind_set", json.dumps({**good, "error_kind": "teamctl_failed"})),
            ("naive_timestamp", json.dumps({**good, "observed_at": "2026-12-10T12:00:00"})),
            ("schema_version_mismatch", json.dumps({**good, "schema_version": 2})),
            ("not_an_object", json.dumps([{"name": "dev_bad"}])),
            ("corrupt_json", "{not json at all"),
            ("oversized_file", json.dumps(
                {**good, "padding": "x" * (OBSERVATION_READ_CAP_BYTES + 4096)})),
        ]
        for label, content in variants:
            with self.subTest(label):
                self.write_observation(content)
                # Must fall back to the database without raising.
                members = self.roster_members()
                self.assertIsNone(members["dev_bad"]["observation_state"])
                self.assertIsNone(members["dev_bad"]["observation_time"])
                self.assertEqual(members["dev_bad"]["task_status"], "running")

    def test_missing_observation_file_falls_back_to_database(self) -> None:
        self.assertFalse(self.observation_path.exists())
        members = self.roster_members()
        self.assertIsNone(members["dev_bad"]["observation_state"])
        self.assertIsNone(members["dev_bad"]["observation_time"])
        self.assertEqual(members["dev_bad"]["task_status"], "running")

    def test_worker_observation_flows_into_roster_end_to_end(self) -> None:
        # E2E: the real writer (console_worker.observe) produces a cache the
        # roster reader accepts, even for the ledger-corrupted member.
        from teamcraft.console_worker import observe

        status = mock.Mock(returncode=0, stdout=json.dumps({
            "team_id": "team-seed", "session_match": True,
            "members": [{"name": "dev_bad", "pane_id": "pane-bad",
                         "terminal_id": "term-bad", "agent_state": "idle",
                         "inspection_error": False}]}))
        with mock.patch("teamcraft.console_worker.subprocess.run", return_value=status):
            observe(Path("teamctl.py"), Path(self.root), 1)
        members = self.roster_members()
        self.assertEqual(members["dev_bad"]["observation_state"], "idle")
        self.assertIsNotNone(members["dev_bad"]["observation_time"])
        # M1 and M2 together: degraded ledger fields coexist with a live
        # observation on the same member.
        self.assertIsNone(members["dev_bad"]["model"])
        self.assertIsNone(members["dev_bad"]["usage"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
