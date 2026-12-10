"""Project milestone event projection and command API coverage."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from teamcraft import domain, storage
from teamcraft.api.command import (
    CommandService,
    MilestoneAssignmentRequest,
    MilestoneCreateRequest,
    MilestoneUpdateRequest,
)
from teamcraft.errors import ValidationError
from teamcraft.query import QueryService


class MilestoneConsoleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "teamcraft.db"
        storage.migrate_to_head(self.path)
        conn = storage.connect(self.path)
        try:
            self.project = domain.create_project(conn, "console", "/tmp/milestone-console")
            self.other = domain.create_project(conn, "other", "/tmp/milestone-other")
            self.first = domain.create_task(conn, self.project.id, "first")
            self.second = domain.create_task(conn, self.project.id, "second")
            domain.add_dependency(conn, self.second.id, self.first.id, expected_version=self.second.version)
            self.foreign = domain.create_task(conn, self.other.id, "foreign")
        finally:
            conn.close()
        self.service = CommandService(self.path)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_create_update_assign_replay_and_progress(self) -> None:
        status, created, replayed = self.service.create_milestone(
            self.project.id, MilestoneCreateRequest(title="Build", position=1), "milestone-create")
        self.assertEqual((status, replayed), (201, False))
        milestone_id = created["milestone_id"]
        status, again, replayed = self.service.create_milestone(
            self.project.id, MilestoneCreateRequest(title="Build", position=1), "milestone-create")
        self.assertEqual((status, replayed, again["milestone_id"]), (201, True, milestone_id))
        self.service.update_milestone(self.project.id, milestone_id, MilestoneUpdateRequest(status="active"), "milestone-update")
        self.service.assign_milestone_task(self.project.id, milestone_id, MilestoneAssignmentRequest(task_id=self.second.id), "milestone-assign")
        item = QueryService(self.path).list_milestones(self.project.id)["items"][0]
        self.assertEqual(item["status"], "active")
        self.assertEqual(item["task_counts"], {"total": 1, "done": 0, "open": 1, "blocked": 1})
        self.assertEqual(item["tasks"][0]["depends_on"], [self.first.id])

    def test_cross_project_task_is_rejected(self) -> None:
        _, body, _ = self.service.create_milestone(self.project.id, MilestoneCreateRequest(title="Build"), "cross-create")
        with self.assertRaises(ValidationError):
            self.service.assign_milestone_task(self.project.id, body["milestone_id"], MilestoneAssignmentRequest(task_id=self.foreign.id), "cross-assign")

