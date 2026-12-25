"""HTTP API tests for Project Milestones query & command endpoints."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

try:
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app
    from teamcraft.api.command import IDEMPOTENCY_HEADER, REPLAY_HEADER, CommandService
    from teamcraft.query import QueryService

    _WEB_STACK_OK = True
    _WEB_STACK_REASON = ""
except ImportError as exc:  # pragma: no cover
    _WEB_STACK_OK = False
    _WEB_STACK_REASON = f"web dependencies unavailable: {exc}"

from teamcraft import domain, fresh_start, storage

requires_web = unittest.skipUnless(_WEB_STACK_OK, _WEB_STACK_REASON)


@requires_web
class MilestoneApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-api-ms-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.command_service = CommandService(self.db_path)
        self.query_service = QueryService(self.db_path)
        self.app = create_app(
            query_service=self.query_service,
            command_service=self.command_service,
        )
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

        conn = storage.connect(self.db_path)
        try:
            self.project = domain.create_project(conn, "alpha", self.root)
            self.other = domain.create_project(conn, "beta", self.root + "-other")
            self.t1 = domain.create_task(conn, self.project.id, "Task 1")
            self.t2 = domain.create_task(conn, self.project.id, "Task 2")
            self.foreign = domain.create_task(conn, self.other.id, "Foreign")
        finally:
            conn.close()

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _write_headers(self, key: str | None = "k-1") -> dict[str, str]:
        headers = {**self._auth(), "X-CSRF-Token": self.token}
        if key is not None:
            headers[IDEMPOTENCY_HEADER] = key
        return headers

    def test_full_lifecycle_create_patch_assign_delete_and_get(self) -> None:
        # POST create with all fields -> 201
        r = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._write_headers("ms-create-1"),
            json={
                "title": "Foundation",
                "description": "Line 1\nLine 2",
                "status": "planned",
                "position": 10,
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        ms_id = r.json()["milestone_id"]

        # Replay POST -> 201 with X-Idempotent-Replay
        r_rep = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._write_headers("ms-create-1"),
            json={
                "title": "Foundation",
                "description": "Line 1\nLine 2",
                "status": "planned",
                "position": 10,
            },
        )
        self.assertEqual(r_rep.status_code, 201)
        self.assertTrue(r_rep.json()["replayed"])
        self.assertEqual(r_rep.headers.get(REPLAY_HEADER), "true")

        # Same key, different body -> 409
        r_conflict = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._write_headers("ms-create-1"),
            json={"title": "Other", "position": 10},
        )
        self.assertEqual(r_conflict.status_code, 409)

        # PATCH description to "" and position to 0 -> 200
        r_patch = self.client.patch(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}",
            headers=self._write_headers("ms-patch-1"),
            json={"description": "", "position": 0, "status": "active"},
        )
        self.assertEqual(r_patch.status_code, 200, r_patch.text)

        # PATCH empty body -> 422
        r_empty = self.client.patch(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}",
            headers=self._write_headers("ms-patch-empty"),
            json={},
        )
        self.assertEqual(r_empty.status_code, 422)

        # Create second milestone
        ms2_id = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._write_headers("ms-create-2"),
            json={"title": "Delivery", "position": 20},
        ).json()["milestone_id"]

        # Assign t1 to ms_id -> 200
        r_assign = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}/tasks",
            headers=self._write_headers("ms-assign-1"),
            json={"task_id": self.t1.id},
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.text)

        # Cross-project assign -> 422
        r_cross = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}/tasks",
            headers=self._write_headers("ms-assign-cross"),
            json={"task_id": self.foreign.id},
        )
        self.assertEqual(r_cross.status_code, 422)

        # Stale DELETE against ms2 (task belongs to ms_id) -> 409
        r_stale_del = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/{ms2_id}/tasks/{self.t1.id}",
            headers=self._write_headers("ms-del-stale"),
        )
        self.assertEqual(r_stale_del.status_code, 409, r_stale_del.text)

        # Valid DELETE against ms_id -> 200, changed=True
        r_del = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}/tasks/{self.t1.id}",
            headers=self._write_headers("ms-del-1"),
        )
        self.assertEqual(r_del.status_code, 200, r_del.text)
        self.assertTrue(r_del.json()["changed"])
        self.assertFalse(r_del.json()["replayed"])

        # Replay DELETE -> 200, replayed=True, changed=True
        r_del_rep = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}/tasks/{self.t1.id}",
            headers=self._write_headers("ms-del-1"),
        )
        self.assertEqual(r_del_rep.status_code, 200)
        self.assertTrue(r_del_rep.json()["replayed"])
        self.assertTrue(r_del_rep.json()["changed"])

        # New DELETE on already unassigned task -> 200, changed=False
        r_del_noop = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/{ms_id}/tasks/{self.t1.id}",
            headers=self._write_headers("ms-del-2"),
        )
        self.assertEqual(r_del_noop.status_code, 200)
        self.assertFalse(r_del_noop.json()["changed"])

        # GET returns summary, task_breakdown, unassigned_tasks, and legacy task_counts
        r_get = self.client.get(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._auth(),
        )
        self.assertEqual(r_get.status_code, 200)
        body = r_get.json()
        self.assertEqual(body["total"], 2)
        self.assertIn("summary", body)
        self.assertIn("unassigned_tasks", body)
        self.assertEqual(body["summary"]["unassigned_count"], 2)
        self.assertEqual(body["summary"]["unassigned_active_count"], 2)
        self.assertEqual(
            set(body["items"][0]["task_counts"].keys()),
            {"total", "done", "open", "blocked"},
        )
        self.assertIn("task_breakdown", body["items"][0])

    def test_security_guards_on_delete_and_create(self) -> None:
        # Missing Idempotency-Key -> 422
        r_nokey = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/ms-x/tasks/{self.t1.id}",
            headers=self._write_headers(None),
        )
        self.assertEqual(r_nokey.status_code, 422)

        # Missing CSRF -> 403
        r_nocsrf = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/ms-x/tasks/{self.t1.id}",
            headers={**self._auth(), IDEMPOTENCY_HEADER: "k-nocsrf"},
        )
        self.assertEqual(r_nocsrf.status_code, 403)

        # Bad Origin -> 403
        r_origin = self.client.delete(
            f"/api/v1/projects/{self.project.id}/milestones/ms-x/tasks/{self.t1.id}",
            headers={**self._write_headers("k-orig"), "Origin": "https://evil.example"},
        )
        self.assertEqual(r_origin.status_code, 403)

        # Negative position -> 422
        r_neg = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones",
            headers=self._write_headers("k-neg"),
            json={"title": "Bad", "position": -1},
        )
        self.assertEqual(r_neg.status_code, 422)


if __name__ == "__main__":
    unittest.main()
