"""Tests for QueryService.project_roster() task_cancel_context derivation."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

from teamcraft import domain, events, fresh_start, storage
from teamcraft.query import QueryService


class FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class ProjectRosterCancelContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-roster-cancel-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.clock = FixedClock(datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc))
        self.conn = storage.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(
            self.conn, "cancel-ctx-proj", self.root, clock=self.clock
        )
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta"
                " (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-cancel-ctx', ?, '{}', 1000)",
                (self.root,),
            )
        self.service = QueryService(self.db_path)
        self._pane_seq = 0

    def _next_pane(self) -> str:
        self._pane_seq += 1
        return f"p{self._pane_seq}"

    def _insert_member(
        self,
        name: str,
        *,
        role: str = "developer",
        phase: str = "completed",
        task_id: str | None = None,
        attempt_id: str | None = None,
    ) -> None:
        pane = self._next_pane()
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO members ("
                " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                " opencode_config_content, direction, start_timeout_ms, phase,"
                " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                " session_id, created_at, updated_at"
                ") VALUES (?, ?, 'resp', 'codex', 'work', '[]', 0, ?, NULL, ?, 't1', NULL,"
                " '[\"--model\", \"gpt-5.4\"]', NULL, 'right', 15000, ?, 1, 'idle', NULL,"
                " ?, ?, NULL, 1000, 1000)",
                (name, role, self.root, pane, phase, task_id, attempt_id),
            )

    def _create_cancelled_task(
        self,
        title: str,
        *,
        from_verifying: bool = True,
        event_payloads: list[str] | None = None,
    ) -> tuple[domain.Task, str | None]:
        t = domain.create_task(self.conn, self.project.id, title, clock=self.clock)
        t = domain.apply_task_event(
            self.conn, t.id, "dependencies_satisfied", expected_version=t.version, clock=self.clock
        )
        attempt_id: str | None = None
        if from_verifying:
            att = domain.create_attempt(
                self.conn, t.id, expected_version=t.version, clock=self.clock
            )
            att = domain.transition_attempt(self.conn, att.id, "start", clock=self.clock)
            att = domain.transition_attempt(self.conn, att.id, "activated", clock=self.clock)
            att = domain.transition_attempt(self.conn, att.id, "finish", clock=self.clock)
            attempt_id = att.id
            t = domain.get_task(self.conn, t.id)
            t = domain.apply_task_event(
                self.conn, t.id, "worker_reported_done", expected_version=t.version, clock=self.clock
            )
        t = domain.apply_task_event(
            self.conn, t.id, "user_cancel", expected_version=t.version, clock=self.clock
        )
        if event_payloads is not None:
            with storage.transaction(self.conn):
                for raw in event_payloads:
                    events.append_event(
                        self.conn,
                        "task.cancelled",
                        project_id=self.project.id,
                        task_id=t.id,
                        attempt_id=attempt_id,
                        payload_json=raw,
                        clock=self.clock,
                    )
        return t, attempt_id

    def _insert_raw_event(
        self,
        task_id: str,
        payload_json: str,
        *,
        attempt_id: str | None = None,
        kind: str = "task.cancelled",
    ) -> None:
        self._pane_seq += 1
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT INTO events (event_id, kind, project_id, task_id, attempt_id, payload_json, occurred_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    f"raw-ev-{self._pane_seq}",
                    kind,
                    self.project.id,
                    task_id,
                    attempt_id,
                    payload_json,
                    self.clock.now().isoformat(),
                ),
            )

    def _roster_by_name(self) -> dict[str, dict]:
        payload = self.service.project_roster(self.project.id, limit=200)
        return {item["name"]: item for item in payload["items"]}

    def test_classification_matrix_and_no_raw_reason_leak(self) -> None:
        # 1. historical_delivery_record_closed: + verifying -> historical_archive
        t_deliv, a_deliv = self._create_cancelled_task("delivery archive", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_deliv.id,
                attempt_id=a_deliv,
                payload_json=json.dumps({
                    "task_id": t_deliv.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_deliv.version,
                    "reason": "historical_delivery_record_closed: SECRET_DELIVERY_DETAIL",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_deliv", phase="completed", task_id=t_deliv.id, attempt_id=a_deliv)

        # 2. historical_review_record_closed: + verifying -> historical_archive
        t_rev, a_rev = self._create_cancelled_task("review archive", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_rev.id,
                attempt_id=a_rev,
                payload_json=json.dumps({
                    "task_id": t_rev.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_rev.version,
                    "reason": "historical_review_record_closed: SECRET_REVIEW_DETAIL",
                }),
                clock=self.clock,
            )
        self._insert_member("cto_rev", role="cto", phase="completed", task_id=t_rev.id, attempt_id=a_rev)

        # 3. released_assignment_abandoned: -> abandoned (from ready)
        t_aban, a_aban = self._create_cancelled_task("abandoned work", from_verifying=False)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_aban.id,
                attempt_id=a_aban,
                payload_json=json.dumps({
                    "task_id": t_aban.id,
                    "status": "cancelled",
                    "previous_status": "ready",
                    "version": t_aban.version,
                    "reason": "released_assignment_abandoned: SECRET_ABANDON_DETAIL",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_aban", phase="released", task_id=t_aban.id, attempt_id=a_aban)

        # 4. Free-text / unknown reason -> None
        t_free, a_free = self._create_cancelled_task("free text", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_free.id,
                attempt_id=a_free,
                payload_json=json.dumps({
                    "task_id": t_free.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_free.version,
                    "reason": "user changed mind about historical_delivery_record_closed: substring",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_free", phase="completed", task_id=t_free.id, attempt_id=a_free)

        # 5. Mismatched previous_status (ready instead of verifying) for historical_delivery_record_closed -> None
        t_badprev, a_badprev = self._create_cancelled_task("bad prev", from_verifying=False)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_badprev.id,
                attempt_id=a_badprev,
                payload_json=json.dumps({
                    "task_id": t_badprev.id,
                    "status": "cancelled",
                    "previous_status": "ready",
                    "version": t_badprev.version,
                    "reason": "historical_delivery_record_closed: wrong prev status",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_badprev", phase="completed", task_id=t_badprev.id, attempt_id=a_badprev)

        # 6. Malformed JSON -> None
        t_badjson, a_badjson = self._create_cancelled_task("bad json", from_verifying=True)
        self._insert_raw_event(t_badjson.id, "{not-valid-json", attempt_id=a_badjson)
        self._insert_member("dev_badjson", phase="completed", task_id=t_badjson.id, attempt_id=a_badjson)

        # 7. Mismatched version -> None
        t_badver, a_badver = self._create_cancelled_task("bad ver", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_badver.id,
                attempt_id=a_badver,
                payload_json=json.dumps({
                    "task_id": t_badver.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_badver.version + 99,
                    "reason": "historical_delivery_record_closed: stale version",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_badver", phase="completed", task_id=t_badver.id, attempt_id=a_badver)

        # 8. Mismatched payload task_id -> None
        t_badtid, a_badtid = self._create_cancelled_task("bad tid", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_badtid.id,
                attempt_id=a_badtid,
                payload_json=json.dumps({
                    "task_id": "other-task-id",
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_badtid.version,
                    "reason": "historical_delivery_record_closed: wrong task_id",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_badtid", phase="completed", task_id=t_badtid.id, attempt_id=a_badtid)

        # 9. Non-cancelled task (verifying) with stray task.cancelled event -> None
        t_noncancel = domain.create_task(self.conn, self.project.id, "still verifying", clock=self.clock)
        t_noncancel = domain.apply_task_event(
            self.conn, t_noncancel.id, "dependencies_satisfied",
            expected_version=t_noncancel.version, clock=self.clock
        )
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_noncancel.id,
                payload_json=json.dumps({
                    "task_id": t_noncancel.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_noncancel.version,
                    "reason": "historical_delivery_record_closed: stray",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_noncancel", phase="completed", task_id=t_noncancel.id)

        # 10. Unlinked member (task_id IS NULL) -> None
        self._insert_member("dev_unlinked", phase="completed", task_id=None)

        by_name = self._roster_by_name()
        self.assertEqual(by_name["dev_deliv"]["task_status"], "cancelled")
        self.assertEqual(by_name["dev_deliv"]["task_cancel_context"], "historical_archive")
        self.assertEqual(by_name["cto_rev"]["task_status"], "cancelled")
        self.assertEqual(by_name["cto_rev"]["task_cancel_context"], "historical_archive")
        self.assertEqual(by_name["dev_aban"]["task_status"], "cancelled")
        self.assertEqual(by_name["dev_aban"]["task_cancel_context"], "abandoned")

        for name in (
            "dev_free",
            "dev_badprev",
            "dev_badjson",
            "dev_badver",
            "dev_badtid",
            "dev_noncancel",
            "dev_unlinked",
        ):
            self.assertIsNone(by_name[name]["task_cancel_context"], f"{name} must be None")

        # Raw cancel reason text must NEVER appear anywhere in the roster DTO
        serialized = json.dumps(by_name)
        for secret in (
            "SECRET_DELIVERY_DETAIL",
            "SECRET_REVIEW_DETAIL",
            "SECRET_ABANDON_DETAIL",
            "historical_delivery_record_closed:",
            "historical_review_record_closed:",
            "released_assignment_abandoned:",
        ):
            self.assertNotIn(secret, serialized)
        for item in by_name.values():
            self.assertNotIn("cancel_reason", item)
            self.assertNotIn("task_cancel_reason", item)

        # list_members() must NOT add task_cancel_context
        members_page = self.service.list_members(limit=200)
        self.assertGreater(len(members_page["items"]), 0)
        for item in members_page["items"]:
            self.assertNotIn("task_cancel_context", item)

    def test_latest_event_wins_and_single_batched_query(self) -> None:
        # Task A: older abandoned, newer historical_archive -> historical_archive
        t_a, a_a = self._create_cancelled_task("latest wins archive", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_a.id,
                attempt_id=a_a,
                payload_json=json.dumps({
                    "task_id": t_a.id,
                    "status": "cancelled",
                    "previous_status": "ready",
                    "version": t_a.version,
                    "reason": "released_assignment_abandoned: older",
                }),
                clock=self.clock,
            )
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_a.id,
                attempt_id=a_a,
                payload_json=json.dumps({
                    "task_id": t_a.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_a.version,
                    "reason": "historical_delivery_record_closed: newer",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_a", phase="completed", task_id=t_a.id, attempt_id=a_a)

        # Task B: older historical_archive, newer malformed -> None (no fallback to older!)
        t_b, a_b = self._create_cancelled_task("latest malformed blocks fallback", from_verifying=True)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_b.id,
                attempt_id=a_b,
                payload_json=json.dumps({
                    "task_id": t_b.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_b.version,
                    "reason": "historical_review_record_closed: older valid",
                }),
                clock=self.clock,
            )
        self._insert_raw_event(t_b.id, "{corrupt-newer}", attempt_id=a_b)
        self._insert_member("dev_b", phase="completed", task_id=t_b.id, attempt_id=a_b)

        # Task C: third cancelled task to prove single batched SQL query (zero N+1)
        t_c, a_c = self._create_cancelled_task("third cancelled", from_verifying=False)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project.id,
                task_id=t_c.id,
                attempt_id=a_c,
                payload_json=json.dumps({
                    "task_id": t_c.id,
                    "status": "cancelled",
                    "previous_status": "ready",
                    "version": t_c.version,
                    "reason": "released_assignment_abandoned: c",
                }),
                clock=self.clock,
            )
        self._insert_member("dev_c", phase="released", task_id=t_c.id, attempt_id=a_c)

        # Trace SQL statements issued during project_roster()
        executed_sql: list[str] = []
        orig_connect = sqlite3.connect

        class TracingConnection(sqlite3.Connection):
            pass

        def _connect_wrapper(*args, **kwargs):
            conn = orig_connect(*args, **kwargs)
            conn.set_trace_callback(executed_sql.append)
            return conn

        orig_read = self.service._read
        from contextlib import contextmanager

        @contextmanager
        def _traced_read():
            with orig_read() as conn:
                conn.set_trace_callback(executed_sql.append)
                try:
                    yield conn
                finally:
                    conn.set_trace_callback(None)

        self.service._read = _traced_read  # type: ignore[method-assign]
        try:
            by_name = self._roster_by_name()
        finally:
            self.service._read = orig_read  # type: ignore[method-assign]

        self.assertEqual(by_name["dev_a"]["task_cancel_context"], "historical_archive")
        self.assertIsNone(by_name["dev_b"]["task_cancel_context"])
        self.assertEqual(by_name["dev_c"]["task_cancel_context"], "abandoned")

        cancel_queries = [q for q in executed_sql if "task.cancelled" in q]
        self.assertEqual(
            len(cancel_queries),
            1,
            f"expected exactly 1 batched task.cancelled query for 3 cancelled tasks, got {len(cancel_queries)}",
        )


if __name__ == "__main__":
    unittest.main()
