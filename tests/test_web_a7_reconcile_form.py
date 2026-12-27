"""A7 Web Console human-reconcile form (Classic + Next consoles).

Static wiring checks for the NEEDS_HUMAN takeover form in
``teamcraft/api/web/app.js`` (Classic) and ``teamcraft/api/web/next/app.js``
(Next), plus an API contract check that the exact body shape the UI sends is
accepted by ``POST /api/v1/tasks/{id}/commands`` (and that ``attempt_id`` —
which the UI never sends — is refused).  Temporary SQLite stores only.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from teamcraft.api import create_app
    from teamcraft.api.command import CommandService, IDEMPOTENCY_HEADER
    from teamcraft.query import QueryService
    _WEB_OK = True
except ImportError:  # pragma: no cover - web stack optional
    _WEB_OK = False

from teamcraft import domain, storage

WEB_DIR = Path(__file__).resolve().parents[1] / "teamcraft" / "api" / "web"
NEXT_DIR = WEB_DIR

FORBIDDEN_SINKS = (
    "innerHTML",
    "outerHTML",
    "document.write",
    "insertAdjacentHTML",
    "new Function",
    "eval(",
    "localStorage",
)

RECONCILE_I18N_KEYS = (
    "task.reconcile.title",
    "task.reconcile.resolution",
    "task.reconcile.actor",
    "task.reconcile.reason",
    "task.reconcile.submit",
    "task.reconcile.loading",
    "task.reconcile.required",
    "task.reconcile.notNeedsHuman",
    "task.reconcile.hint",
)


def _function_body(source: str, name: str) -> str:
    """Return the source of top-level ``function name(...) { ... }``."""
    match = re.search(r"^(?:async )?function " + re.escape(name) + r"\(",
                      source, re.M)
    if match is None:
        raise AssertionError(f"function {name} not found")
    end = re.search(r"^}\s*$", source[match.start():], re.M)
    if end is None:
        raise AssertionError(f"function {name} has no closing brace")
    return source[match.start():match.start() + end.end()]


class NextReconcileFormTests(unittest.TestCase):
    def setUp(self) -> None:
        self.js = (NEXT_DIR / "app.js").read_text(encoding="utf-8")
        self.form = _function_body(self.js, "reconcileForm")

    def test_form_is_attached_only_for_needs_human_details(self) -> None:
        details = _function_body(self.js, "taskDetails")
        self.assertIn(
            'if (task.status==="needs_human") '
            '$("detail-body").append(reconcileForm(task));',
            details,
        )

    def test_body_route_and_guard_headers(self) -> None:
        self.assertIn('const RECONCILE_RESOLUTIONS=["ready","blocked","failed"];',
                      self.js)
        self.assertIn('action:"human_reconcile"', self.form)
        for field in ("expected_version:current.version",
                      "actor:actor.value.trim()", "reason:reason.value.trim()",
                      "resolution:resolution.value"):
            self.assertIn(field, self.form)
        self.assertNotIn("attempt_id", self.form)
        self.assertIn('api("/tasks/"+enc(task.id))', self.form)  # fresh version
        self.assertIn('api("/tasks/"+enc(task.id)+"/commands",{method:"POST"',
                      self.form)
        for header in ('"X-CSRF-Token"', '"Idempotency-Key":key',
                       '"Content-Type":"application/json"'):
            self.assertIn(header, self.form)
        self.assertIn('fresh.status!=="needs_human"', self.form)
        self.assertIn('$("detail").close(); await refresh();', self.form)
        self.assertIn("message.textContent=err.message", self.form)
        self.assertIn("submit.disabled=true;", self.form)

    def test_i18n_keys_exist_in_both_languages(self) -> None:
        zh_start = self.js.index("  zh: {")
        en_start = self.js.index("  en: {")
        zh_block = self.js[zh_start:en_start]
        en_block = self.js[en_start:self.js.index("function readStoredLang")]
        for key in RECONCILE_I18N_KEYS:
            self.assertEqual(zh_block.count(f'"{key}":'), 1, key)
            self.assertEqual(en_block.count(f'"{key}":'), 1, key)
            self.assertIn(f't("{key}"', self.js, f"{key} unused")

    def test_no_forbidden_sinks_or_external_urls(self) -> None:
        for sink in FORBIDDEN_SINKS:
            self.assertNotIn(sink, self.js)
        self.assertNotIn("http://", self.js)
        self.assertNotIn("https://", self.js)


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class ScriptSyntaxTests(unittest.TestCase):
    def test_console_parses(self) -> None:
        for path in (WEB_DIR / "app.js",):
            result = subprocess.run(["node", "--check", str(path)],
                                    capture_output=True, text=True,
                                    timeout=60)
            self.assertEqual(result.returncode, 0, f"{path}: {result.stderr}")


@unittest.skipUnless(_WEB_OK, "FastAPI test stack unavailable")
class UiBodyMatchesApiContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "state.sqlite"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.project = domain.create_project(
            self.conn, "web-a7", str(Path(self.temp.name).resolve()))
        self.app = create_app(query_service=QueryService(str(self.db)),
                              command_service=CommandService(str(self.db)))
        self.client = TestClient(self.app)
        self.token = self.app.state.token_store.ensure()

    def _headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}",
                "X-CSRF-Token": self.token, IDEMPOTENCY_HEADER: key}

    def _needs_human(self, title: str) -> domain.Task:
        task = domain.create_task(self.conn, self.project.id, title,
                                  kind="scout")
        for event in ("dependencies_satisfied", "cloud_review_requested"):
            task = domain.apply_task_event(self.conn, task.id, event,
                                           expected_version=task.version)
        self.assertEqual(task.status, "needs_human")
        return task

    @staticmethod
    def _ui_body(task: dict, resolution: str) -> dict:
        # Exactly the keys both consoles send (no attempt_id).
        return {"action": "human_reconcile",
                "expected_version": task["version"], "actor": "web-console",
                "reason": "operator takeover", "resolution": resolution}

    def test_ui_body_is_accepted_for_every_resolution(self) -> None:
        for resolution in ("ready", "blocked", "failed"):
            with self.subTest(resolution=resolution):
                task = self._needs_human(f"ui-{resolution}")
                read = self.client.get(f"/api/v1/tasks/{task.id}",
                                       headers=self._headers("unused"))
                self.assertEqual(read.status_code, 200, read.text)
                fresh = read.json()
                self.assertEqual(fresh["status"], "needs_human")
                body = self._ui_body(fresh, resolution)
                self.assertNotIn("attempt_id", body)
                res = self.client.post(
                    f"/api/v1/tasks/{task.id}/commands",
                    headers=self._headers(f"ui-a7-{resolution}"), json=body)
                self.assertEqual(res.status_code, 200, res.text)
                self.assertEqual(res.json()["task"]["status"], resolution)

    def test_attempt_id_and_bad_resolution_are_refused(self) -> None:
        task = self._needs_human("ui-refuse")
        base = self._ui_body({"version": task.version}, "ready")
        bad = [dict(base, attempt_id="a" * 8), dict(base, resolution="done")]
        for i, body in enumerate(bad):
            with self.subTest(body=body):
                res = self.client.post(f"/api/v1/tasks/{task.id}/commands",
                                       headers=self._headers(f"ui-bad-{i}"),
                                       json=body)
                self.assertEqual(res.status_code, 422, res.text)
        stale = self.client.post(
            f"/api/v1/tasks/{task.id}/commands",
            headers=self._headers("ui-stale"),
            json=dict(base, expected_version=task.version + 5))
        self.assertEqual(stale.status_code, 409, stale.text)


if __name__ == "__main__":
    unittest.main()
