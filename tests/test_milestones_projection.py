"""Unit tests for Project Milestones core folding and query projection (C01-C16)."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from teamcraft import domain, milestones, storage
from teamcraft.errors import ConflictError, NotFoundError, ValidationError
from teamcraft.query import QueryService, _task_breakdown


class MilestoneProjectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "teamcraft.db"
        storage.migrate_to_head(self.path)
        conn = storage.connect(self.path)
        try:
            self.project = domain.create_project(conn, "proj", "/tmp/ms-proj")
            self.other = domain.create_project(conn, "other", "/tmp/ms-other")
        finally:
            conn.close()
        self.query = QueryService(self.path)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _set_task_status(self, conn, task_id: str, status: str) -> None:
        with storage.transaction(conn):
            conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))

    def test_empty_project_projection(self) -> None:
        # C01: empty project -> items=[], all summary counts zero
        result = self.query.list_milestones(self.project.id)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["unassigned_tasks"], [])
        self.assertEqual(
            result["summary"],
            {
                "milestone_counts": {
                    "total": 0, "planned": 0, "active": 0, "blocked": 0, "completed": 0,
                },
                "task_breakdown": {
                    "total": 0, "done": 0, "in_progress": 0, "pending": 0,
                    "attention": 0, "cancelled": 0, "effective_total": 0, "remaining": 0,
                },
                "unassigned_count": 0,
                "unassigned_active_count": 0,
            },
        )

    def test_empty_milestone_and_duplicate_position_ordering_and_updates(self) -> None:
        # C02, C03, C04
        conn = storage.connect(self.path)
        try:
            m1 = milestones.create_milestone(conn, self.project.id, "Stage A", description="initial", position=10)
            m2 = milestones.create_milestone(conn, self.project.id, "Stage B", description="second", position=10)
            milestones.update_milestone(conn, self.project.id, m2.id, description="", position=0, status="active")
        finally:
            conn.close()

        result = self.query.list_milestones(self.project.id)
        self.assertEqual([item["id"] for item in result["items"]], [m2.id, m1.id])
        self.assertEqual(result["items"][0]["description"], "")
        self.assertEqual(result["items"][0]["position"], 0)
        self.assertEqual(result["items"][0]["status"], "active")
        self.assertEqual(result["items"][0]["task_breakdown"]["effective_total"], 0)
        self.assertEqual(result["summary"]["milestone_counts"], {
            "total": 2, "planned": 1, "active": 1, "blocked": 0, "completed": 0,
        })

    def test_assign_reassign_unassign_and_stale_unassign(self) -> None:
        # C05, C06, C07, C08, C09
        conn = storage.connect(self.path)
        try:
            m_a = milestones.create_milestone(conn, self.project.id, "A", position=10)
            m_b = milestones.create_milestone(conn, self.project.id, "B", position=20)
            t1 = domain.create_task(conn, self.project.id, "Task 1")
            foreign = domain.create_task(conn, self.other.id, "Foreign")

            # Cross-project rejected
            with self.assertRaises(ValidationError):
                milestones.assign_task(conn, self.project.id, m_a.id, foreign.id)

            # Assign + duplicate assign (no duplicate event)
            milestones.assign_task(conn, self.project.id, m_a.id, t1.id)
            count_after_first = conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind = 'project.milestone.task_assigned'"
            ).fetchone()[0]
            milestones.assign_task(conn, self.project.id, m_a.id, t1.id)
            count_after_second = conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind = 'project.milestone.task_assigned'"
            ).fetchone()[0]
            self.assertEqual(count_after_first, 1)
            self.assertEqual(count_after_second, 1)
            self.assertEqual(milestones.current_task_milestone(conn, self.project.id, t1.id), m_a.id)

            # Reassign A -> B
            milestones.assign_task(conn, self.project.id, m_b.id, t1.id)
            self.assertEqual(milestones.current_task_milestone(conn, self.project.id, t1.id), m_b.id)

            # Stale unassign against A raises ConflictError and keeps B
            with self.assertRaises(ConflictError):
                milestones.unassign_task(conn, self.project.id, m_a.id, t1.id)
            self.assertEqual(milestones.current_task_milestone(conn, self.project.id, t1.id), m_b.id)

            # Valid unassign against B returns True
            self.assertTrue(milestones.unassign_task(conn, self.project.id, m_b.id, t1.id))
            self.assertIsNone(milestones.current_task_milestone(conn, self.project.id, t1.id))

            # Repeat unassign is idempotent no-op returning False
            self.assertFalse(milestones.unassign_task(conn, self.project.id, m_b.id, t1.id))
            unassign_events = conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind = 'project.milestone.task_unassigned'"
            ).fetchone()[0]
            self.assertEqual(unassign_events, 1)

            # Unknown milestone/task rejected
            with self.assertRaises(NotFoundError):
                milestones.unassign_task(conn, self.project.id, "ms-missing", t1.id)
        finally:
            conn.close()

        result = self.query.list_milestones(self.project.id)
        self.assertEqual(len(result["items"][0]["tasks"]), 0)
        self.assertEqual(len(result["items"][1]["tasks"]), 0)
        self.assertEqual([t["id"] for t in result["unassigned_tasks"]], [t1.id])
        self.assertEqual(result["summary"]["unassigned_count"], 1)
        self.assertEqual(result["summary"]["unassigned_active_count"], 1)

    def test_all_ten_real_task_statuses_and_breakdown(self) -> None:
        # C10, C11, C12, C14, C15, C16
        statuses = [
            "pending", "ready", "running", "verifying", "ready_to_merge",
            "done", "blocked", "needs_human", "failed", "cancelled",
        ]
        conn = storage.connect(self.path)
        try:
            m1 = milestones.create_milestone(conn, self.project.id, "All Statuses", status="active", position=10)
            created = {}
            for idx, st in enumerate(statuses):
                t = domain.create_task(conn, self.project.id, f"task-{st}", priority=100 - idx)
                self._set_task_status(conn, t.id, st)
                milestones.assign_task(conn, self.project.id, m1.id, t.id)
                created[st] = t

            # Add dependency: pending depends on running (not done) -> legacy blocked includes it
            domain.add_dependency(
                conn, created["pending"].id, created["running"].id,
                expected_version=created["pending"].version,
            )

            # Add an unassigned active task + an unassigned done task + an unassigned cancelled task
            u_active = domain.create_task(conn, self.project.id, "unassigned-running", priority=50)
            self._set_task_status(conn, u_active.id, "running")
            u_done = domain.create_task(conn, self.project.id, "unassigned-done", priority=40)
            self._set_task_status(conn, u_done.id, "done")
            u_cancel = domain.create_task(conn, self.project.id, "unassigned-cancelled", priority=30)
            self._set_task_status(conn, u_cancel.id, "cancelled")

            # Attach a member assignee to running task to verify batch assignee projection
            with storage.transaction(conn):
                conn.execute(
                    "INSERT INTO members (name, role, responsibility, kind, task, ownership_json,"
                    " read_only, cwd, phase, live_state, created_at, updated_at, task_id)"
                    " VALUES ('dev1', 'developer', 'impl', 'codex', 'work', '[]', 0, '/tmp/ms-proj',"
                    " 'running', 'working', 1.0, 1.0, ?)",
                    (created["running"].id,),
                )
        finally:
            conn.close()

        result = self.query.list_milestones(self.project.id)
        item = result["items"][0]
        self.assertEqual(
            item["task_breakdown"],
            {
                "total": 10,
                "done": 1,
                "in_progress": 3,
                "pending": 2,
                "attention": 3,
                "cancelled": 1,
                "effective_total": 9,
                "remaining": 8,
            },
        )
        # Legacy task_counts exact 4 keys & semantics
        self.assertEqual(
            set(item["task_counts"].keys()),
            {"total", "done", "open", "blocked"},
        )
        self.assertEqual(item["task_counts"]["total"], 10)
        self.assertEqual(item["task_counts"]["done"], 1)
        self.assertEqual(item["task_counts"]["open"], 9)
        # blocked = status=='blocked' (1) + pending with unfinished dep (1) = 2
        self.assertEqual(item["task_counts"]["blocked"], 2)

        # Assignees batch-loaded
        running_dto = next(t for t in item["tasks"] if t["id"] == created["running"].id)
        self.assertEqual(running_dto["assignees"], [{"name": "dev1", "role": "developer"}])
        self.assertEqual(running_dto["required_by"], [created["pending"].id])

        # Project summary includes both assigned (10) and unassigned (3) = 13 total
        self.assertEqual(
            result["summary"]["task_breakdown"],
            {
                "total": 13,
                "done": 2,
                "in_progress": 4,
                "pending": 2,
                "attention": 3,
                "cancelled": 2,
                "effective_total": 11,
                "remaining": 9,
            },
        )
        self.assertEqual(result["summary"]["unassigned_count"], 3)
        self.assertEqual(result["summary"]["unassigned_active_count"], 1)

    def test_all_cancelled_and_fallback_statuses(self) -> None:
        # C13: all cancelled -> effective_total=0, remaining=0
        bd = _task_breakdown([
            {"status": "cancelled"},
            {"status": "cancelled"},
        ])
        self.assertEqual(bd["total"], 2)
        self.assertEqual(bd["cancelled"], 2)
        self.assertEqual(bd["effective_total"], 0)
        self.assertEqual(bd["remaining"], 0)

        # draft -> pending, unknown -> attention
        bd2 = _task_breakdown([
            {"status": "draft"},
            {"status": "mystery_state"},
        ])
        self.assertEqual(bd2["pending"], 1)
        self.assertEqual(bd2["attention"], 1)
        self.assertEqual(bd2["effective_total"], 2)
        self.assertEqual(bd2["remaining"], 2)


if __name__ == "__main__":
    unittest.main()
