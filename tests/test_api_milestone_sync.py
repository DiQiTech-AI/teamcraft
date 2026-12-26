"""HTTP API tests for declarative milestone plan export, preview, and import."""

from __future__ import annotations

import hashlib
import json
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

from teamcraft import domain, fresh_start, milestones, storage

requires_web = unittest.skipUnless(_WEB_STACK_OK, _WEB_STACK_REASON)


def _plan_dict(*items: dict) -> dict:
    return {"schema_version": 1, "milestones": list(items)}


def _item(
    title: str,
    description: str = "",
    status: str = "planned",
    position: int = 0,
) -> dict:
    return {
        "title": title,
        "description": description,
        "status": status,
        "position": position,
    }


@requires_web
class MilestoneSyncApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-api-ms-sync-")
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
            self.task = domain.create_task(conn, self.project.id, "Bound Task")
        finally:
            conn.close()

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _csrf(self) -> dict[str, str]:
        return {**self._auth(), "X-CSRF-Token": self.token}

    def _write_headers(self, key: str | None = "sync-k-1") -> dict[str, str]:
        headers = self._csrf()
        if key is not None:
            headers[IDEMPOTENCY_HEADER] = key
        return headers

    def _counts(self) -> tuple[int, int]:
        conn = storage.connect(self.db_path)
        try:
            ev = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            cmd = int(conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0])
            return ev, cmd
        finally:
            conn.close()

    def _milestone_event_count(self) -> int:
        conn = storage.connect(self.db_path)
        try:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM events WHERE kind IN "
                    "('project.milestone.created', 'project.milestone.updated')"
                ).fetchone()[0]
            )
        finally:
            conn.close()

    def test_export_canonical_empty_readonly_and_404(self) -> None:
        # Empty project export
        r_empty = self.client.get(
            f"/api/v1/projects/{self.project.id}/milestones/export",
            headers=self._auth(),
        )
        self.assertEqual(r_empty.status_code, 200, r_empty.text)
        body = r_empty.json()
        self.assertEqual(body["schema_version"], 1)
        self.assertEqual(body["count"], 0)
        self.assertEqual(body["plan"], {"schema_version": 1, "milestones": []})
        raw_bytes = body["canonical_json"].encode("utf-8")
        self.assertEqual(hashlib.sha256(raw_bytes).hexdigest(), body["plan_sha256"])

        # Non-existent project -> 404
        r_404 = self.client.get(
            "/api/v1/projects/missing-project-id/milestones/export",
            headers=self._auth(),
        )
        self.assertEqual(r_404.status_code, 404)

        # Seed stages in reverse order to verify deterministic sorting
        conn = storage.connect(self.db_path)
        try:
            milestones.create_milestone(
                conn, self.project.id, "Beta", description="Second", status="planned", position=20
            )
            milestones.create_milestone(
                conn, self.project.id, "Alpha", description="First", status="active", position=10
            )
        finally:
            conn.close()

        r = self.client.get(
            f"/api/v1/projects/{self.project.id}/milestones/export",
            headers=self._auth(),
        )
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data["count"], 2)
        self.assertEqual(
            [m["title"] for m in data["plan"]["milestones"]],
            ["Alpha", "Beta"],
        )
        self.assertTrue(data["canonical_json"].endswith("\n"))
        self.assertEqual(
            hashlib.sha256(data["canonical_json"].encode("utf-8")).hexdigest(),
            data["plan_sha256"],
        )

        # Read-only app (command_service=None) still allows GET export
        ro_app = create_app(query_service=self.query_service, command_service=None)
        ro_client = TestClient(ro_app)
        ro_token = ro_app.state.token_store.ensure()
        r_ro = ro_client.get(
            f"/api/v1/projects/{self.project.id}/milestones/export",
            headers={"Authorization": f"Bearer {ro_token}"},
        )
        self.assertEqual(r_ro.status_code, 200, r_ro.text)
        self.assertEqual(r_ro.json()["plan_sha256"], data["plan_sha256"])

    def test_export_rejects_sensitive_duplicate_and_non_nfc_without_echo(self) -> None:
        secret = "password=supersecret987"
        conn = storage.connect(self.db_path)
        try:
            p_sec = domain.create_project(conn, "sec", self.root + "-sec")
            milestones.create_milestone(
                conn, p_sec.id, "Stage", description=secret, status="planned", position=10
            )
            p_dup = domain.create_project(conn, "dup", self.root + "-dup")
            milestones.create_milestone(conn, p_dup.id, "Dup", position=10)
            milestones.create_milestone(conn, p_dup.id, "Dup", position=20)
            p_nfc = domain.create_project(conn, "nfc", self.root + "-nfc")
            milestones.create_milestone(conn, p_nfc.id, "Cafe\u0301", position=10)
        finally:
            conn.close()

        r_sec = self.client.get(
            f"/api/v1/projects/{p_sec.id}/milestones/export", headers=self._auth()
        )
        self.assertEqual(r_sec.status_code, 422, r_sec.text)
        self.assertEqual(r_sec.json()["details"]["sync_code"], "SENSITIVE_CONTENT")
        self.assertNotIn("supersecret987", r_sec.text)

        r_dup = self.client.get(
            f"/api/v1/projects/{p_dup.id}/milestones/export", headers=self._auth()
        )
        self.assertEqual(r_dup.status_code, 422, r_dup.text)
        self.assertEqual(r_dup.json()["details"]["sync_code"], "DUPLICATE_TITLE")

        r_nfc = self.client.get(
            f"/api/v1/projects/{p_nfc.id}/milestones/export", headers=self._auth()
        )
        self.assertEqual(r_nfc.status_code, 422, r_nfc.text)
        self.assertEqual(r_nfc.json()["details"]["sync_code"], "AMBIGUOUS_TITLE")

    def test_preview_strictly_readonly_diff_and_sync_status_modes(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            milestones.create_milestone(
                conn, self.project.id, "Alpha", description="Old", status="active", position=10
            )
            milestones.create_milestone(
                conn, self.project.id, "LocalOnly", description="Keep", status="planned", position=90
            )
        finally:
            conn.close()

        before = self._counts()
        incoming = _plan_dict(
            _item("Alpha", "New", "completed", 15),
            _item("Beta", "Fresh", "planned", 20),
        )

        # Preview via raw_json with sync_status=False (preserves local status)
        r_default = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import/preview",
            headers=self._csrf(),
            json={"raw_json": json.dumps(incoming), "sync_status": False},
        )
        self.assertEqual(r_default.status_code, 200, r_default.text)
        d = r_default.json()
        self.assertTrue(d["dry_run"])
        self.assertFalse(d["sync_status"])
        self.assertEqual(
            d["counts"], {"create": 1, "update": 1, "unchanged": 0, "local_only": 1}
        )
        by_title = {ch["title"]: ch for ch in d["changes"]}
        self.assertEqual(by_title["Alpha"]["fields"], ["description", "position"])
        self.assertEqual(
            by_title["Beta"]["fields"], ["title", "description", "status", "position"]
        )

        # Preview via plan dict with sync_status=True (includes status)
        r_sync = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import/preview",
            headers=self._csrf(),
            json={"plan": incoming, "sync_status": True},
        )
        self.assertEqual(r_sync.status_code, 200, r_sync.text)
        d_sync = r_sync.json()
        self.assertEqual(d_sync["plan_sha256"], d["plan_sha256"])
        by_title_sync = {ch["title"]: ch for ch in d_sync["changes"]}
        self.assertEqual(
            by_title_sync["Alpha"]["fields"], ["description", "status", "position"]
        )

        # Strictly zero DB writes during preview
        self.assertEqual(self._counts(), before)

        # Missing project -> 404
        r_404 = self.client.post(
            "/api/v1/projects/no-such-project/milestones/import/preview",
            headers=self._csrf(),
            json={"plan": incoming},
        )
        self.assertEqual(r_404.status_code, 404)

    def test_preview_rejects_malformed_bom_duplicate_keys_sensitive_and_oversize(self) -> None:
        cases = [
            ({"raw_json": "{not json"}, 422, "INVALID_JSON"),
            (
                {"raw_json": '{"schema_version":1,"schema_version":1,"milestones":[]}'},
                422,
                "INVALID_JSON",
            ),
            (
                {"raw_json": '\ufeff{"schema_version":1,"milestones":[]}'},
                422,
                "INVALID_UTF8",
            ),
            (
                {"raw_json": '{"schema_version":1,"milestones":[],"extra":1}'},
                422,
                "INVALID_PLAN",
            ),
            (
                {"raw_json": '{"schema_version":2,"milestones":[]}'},
                422,
                "UNSUPPORTED_SCHEMA",
            ),
            (
                {"raw_json": '{"schema_version":1,"milestones":[],"x":[[[[[[[[[0]]]]]]]]]}'},
                422,
                "INVALID_JSON",
            ),
            ({}, 422, "INVALID_PLAN"),
            (
                {"raw_json": '{"schema_version":1,"milestones":[]}', "plan": _plan_dict()},
                422,
                "INVALID_PLAN",
            ),
        ]
        for body, expected_status, expected_code in cases:
            with self.subTest(expected_code=expected_code, body_keys=sorted(body)):
                r = self.client.post(
                    f"/api/v1/projects/{self.project.id}/milestones/import/preview",
                    headers=self._csrf(),
                    json=body,
                )
                self.assertEqual(r.status_code, expected_status, r.text)
                self.assertEqual(r.json()["details"]["sync_code"], expected_code)

        # Sensitive content rejected without echoing secret
        secret_plan = _plan_dict(_item("Stage", "sk-live-secret-token-xyz"))
        r_sec = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import/preview",
            headers=self._csrf(),
            json={"raw_json": json.dumps(secret_plan)},
        )
        self.assertEqual(r_sec.status_code, 422, r_sec.text)
        self.assertEqual(r_sec.json()["details"]["sync_code"], "SENSITIVE_CONTENT")
        self.assertNotIn("sk-live-secret-token-xyz", r_sec.text)

        # Oversize (> 1 MiB) -> 413
        r_big = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import/preview",
            headers=self._csrf(),
            json={"raw_json": " " * (1_048_576 + 1)},
        )
        self.assertEqual(r_big.status_code, 413, r_big.text)
        self.assertEqual(r_big.json()["details"]["sync_code"], "FILE_TOO_LARGE")

    def test_import_atomic_replay_conflict_task_preservation_and_readonly_block(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            alpha = milestones.create_milestone(
                conn, self.project.id, "Alpha", description="Old", status="active", position=10
            )
            milestones.create_milestone(
                conn, self.project.id, "LocalOnly", description="Stay", status="planned", position=90
            )
            milestones.assign_task(conn, self.project.id, alpha.id, self.task.id)
        finally:
            conn.close()

        incoming = _plan_dict(
            _item("Alpha", "Updated", "completed", 15),
            _item("Beta", "Created", "planned", 20),
        )
        raw = json.dumps(incoming)

        # Missing Idempotency-Key -> 422
        r_nokey = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import",
            headers=self._csrf(),
            json={"raw_json": raw, "sync_status": False},
        )
        self.assertEqual(r_nokey.status_code, 422, r_nokey.text)

        # Formal import (sync_status=False -> Alpha keeps status="active")
        r = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import",
            headers=self._write_headers("imp-k-1"),
            json={"raw_json": raw, "sync_status": False},
        )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertFalse(body["dry_run"])
        self.assertFalse(body["replayed"])
        self.assertEqual(
            body["counts"], {"create": 1, "update": 1, "unchanged": 0, "local_only": 1}
        )
        events_after_first = self._milestone_event_count()

        # Verify DB state: Alpha updated but status preserved, Beta created, LocalOnly kept, task still bound
        conn = storage.connect(self.db_path)
        try:
            rows = {m.title: m for m in milestones.project_milestones(conn, self.project.id)}
            self.assertEqual(set(rows), {"Alpha", "Beta", "LocalOnly"})
            self.assertEqual(rows["Alpha"].description, "Updated")
            self.assertEqual(rows["Alpha"].position, 15)
            self.assertEqual(rows["Alpha"].status, "active")
            self.assertEqual(
                milestones.current_task_milestone(conn, self.project.id, self.task.id),
                alpha.id,
            )
            self.assertEqual(domain.get_task(conn, self.task.id).status, "pending")
        finally:
            conn.close()

        # Exact replay with same Idempotency-Key -> 200, replayed=True, header set, zero new milestone events
        r_rep = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import",
            headers=self._write_headers("imp-k-1"),
            json={"raw_json": raw, "sync_status": False},
        )
        self.assertEqual(r_rep.status_code, 200, r_rep.text)
        self.assertTrue(r_rep.json()["replayed"])
        self.assertEqual(r_rep.headers.get(REPLAY_HEADER), "true")
        self.assertEqual(
            r_rep.json()["command"]["command_id"],
            body["command"]["command_id"],
        )
        self.assertEqual(self._milestone_event_count(), events_after_first)

        # Same key with changed sync_status -> 409 IDEMPOTENCY_CONFLICT
        r_conf_policy = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import",
            headers=self._write_headers("imp-k-1"),
            json={"raw_json": raw, "sync_status": True},
        )
        self.assertEqual(r_conf_policy.status_code, 409, r_conf_policy.text)
        self.assertEqual(
            r_conf_policy.json()["details"]["sync_code"], "IDEMPOTENCY_CONFLICT"
        )

        # Same key with changed content -> 409 IDEMPOTENCY_CONFLICT
        r_conf_plan = self.client.post(
            f"/api/v1/projects/{self.project.id}/milestones/import",
            headers=self._write_headers("imp-k-1"),
            json={"plan": _plan_dict(_item("Gamma")), "sync_status": False},
        )
        self.assertEqual(r_conf_plan.status_code, 409, r_conf_plan.text)
        self.assertEqual(
            r_conf_plan.json()["details"]["sync_code"], "IDEMPOTENCY_CONFLICT"
        )

        # Read-only app (command_service=None) does NOT mount preview or import routes
        ro_app = create_app(query_service=self.query_service, command_service=None)
        ro_client = TestClient(ro_app)
        ro_token = ro_app.state.token_store.ensure()
        ro_headers = {
            "Authorization": f"Bearer {ro_token}",
            "X-CSRF-Token": ro_token,
            IDEMPOTENCY_HEADER: "ro-k-1",
        }
        for path in (
            f"/api/v1/projects/{self.project.id}/milestones/import/preview",
            f"/api/v1/projects/{self.project.id}/milestones/import",
        ):
            r_ro = ro_client.post(path, headers=ro_headers, json={"raw_json": raw})
            self.assertIn(r_ro.status_code, (404, 405), r_ro.text)


if __name__ == "__main__":
    unittest.main()
