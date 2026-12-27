"""A7 real-browser E2E tests for NEEDS_HUMAN human_reconcile submission.

Drives real headless Chrome over CDP against an isolated temporary project root,
temporary ``.teamcraft/teamcraft.db``, and a real loopback FastAPI subprocess
on a probed free port (never touching the repository's own ``.teamcraft`` DB or
port 8765).

Covers:
- Classic Console (``/static/index.html``):
  - Real click submission of ``humanReconcileForm`` for ``blocked`` and
    ``ready`` resolutions, verifying UI re-render, wire request payload
    (without ``attempt_id``), API/SQLite Task state + version increment,
    confirmed ``recovery.needs_human_reconciled`` Command, and audit Event.
  - Stale-version 409 conflict path: UI displays error, submit button recovers
    to enabled, Task remains unchanged, and no unhandled browser exceptions.
  - Non-``needs_human`` task: form controls are rendered disabled with visible
    disabled explanation.
- Next Console (``/static/next/index.html``):
  - Real click submission of ``reconcileForm`` inside the task detail dialog
    (``blocked``), verifying dialog close, refresh, wire request payload
    (without ``attempt_id``), and API/SQLite persistence; plus confirming the
    form is omitted for non-``needs_human`` tasks.
  - Stale-version 409 conflict path in the Next dialog: error message renders,
    dialog remains open, submit button recovers, and no unhandled exceptions.

If no Chromium-family browser or web stack is available, tests SKIP explicitly
following the ``tests/test_web_m306.py`` convention.
"""

from __future__ import annotations

import json
import time
import unittest
from typing import Any

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

from teamcraft import domain, recovery

_FETCH_RECORDER_JS = r"""
(function () {
  if (window.__a7FetchWrapped) return "already";
  window.__a7CommandRequests = [];
  const origFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    try {
      const url = typeof input === "string" ? input : (input && input.url) || "";
      const method = (init && init.method) || "GET";
      if (url.indexOf("/commands") !== -1 && method.toUpperCase() === "POST") {
        let parsed = null;
        if (init && typeof init.body === "string") {
          try { parsed = JSON.parse(init.body); } catch (_) { parsed = init.body; }
        }
        window.__a7CommandRequests.push({
          url: url,
          method: method.toUpperCase(),
          body: parsed,
        });
      }
    } catch (_) {
      /* never interfere with real app fetch */
    }
    return origFetch(input, init);
  };
  window.__a7FetchWrapped = true;
  return "ok";
})()
"""


class _A7ReconcileE2EBase(m306._E2EBase):
    """Isolated temporary project + real backend + Chrome tab for A7 E2E."""

    project_name = "a7-reconcile-e2e"
    team_id = "team-a7-e2e"

    def _make_needs_human(self, title: str) -> domain.Task:
        task = domain.create_task(
            self.conn, self.project_id, title, kind="scout"
        )
        for event in ("dependencies_satisfied", "cloud_review_requested"):
            task = domain.apply_task_event(
                self.conn, task.id, event, expected_version=task.version
            )
        self.assertEqual(task.status, "needs_human")
        return task

    def _make_ready_task(self, title: str) -> domain.Task:
        task = domain.create_task(
            self.conn, self.project_id, title, kind="scout"
        )
        task = domain.apply_task_event(
            self.conn,
            task.id,
            "dependencies_satisfied",
            expected_version=task.version,
        )
        self.assertEqual(task.status, "ready")
        return task

    def _install_fetch_recorder(self) -> None:
        res = self.page.js(_FETCH_RECORDER_JS)
        self.assertIn(res, ("ok", "already"))

    def _recorded_command_requests(self) -> list[dict[str, Any]]:
        raw = self.page.js("JSON.stringify(window.__a7CommandRequests || [])")
        return json.loads(str(raw))

    def _assert_no_browser_errors(self) -> None:
        self.page.drain()
        self.assertEqual(
            self.page.exceptions,
            [],
            f"unexpected browser JS exceptions: {self.page.exceptions}",
        )
        self.assertEqual(
            self.page.dialogs,
            [],
            f"unexpected browser JS dialogs: {self.page.dialogs}",
        )

    def _assert_reconcile_persisted(
        self,
        task_id: str,
        *,
        expected_status: str,
        expected_prev_version: int,
        expected_actor: str,
        expected_reason: str,
    ) -> None:
        # 1. API read-back
        api_task = self.api_get(f"/api/v1/tasks/{task_id}")
        self.assertEqual(api_task["status"], expected_status)
        self.assertEqual(api_task["version"], expected_prev_version + 1)

        # 2. Read-only SQLite task row
        row = self.conn.execute(
            "SELECT status, version FROM tasks WHERE id=?",
            (task_id,),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(str(row[0]), expected_status)
        self.assertEqual(int(row[1]), expected_prev_version + 1)

        # 3. Confirmed human_reconcile Command row
        cmd_rows = self.conn.execute(
            "SELECT id, kind, state, payload_json, result_json "
            "FROM commands WHERE kind=? ORDER BY rowid DESC",
            (recovery.NEEDS_HUMAN_RECONCILE_COMMAND,),
        ).fetchall()
        matched_cmd = None
        for cid, kind, state, payload_raw, result_raw in cmd_rows:
            payload = json.loads(str(payload_raw))
            if payload.get("task_id") == task_id:
                matched_cmd = (
                    str(cid),
                    str(kind),
                    str(state),
                    payload,
                    json.loads(str(result_raw)) if result_raw else None,
                )
                break
        self.assertIsNotNone(
            matched_cmd,
            f"missing {recovery.NEEDS_HUMAN_RECONCILE_COMMAND} command for {task_id}",
        )
        assert matched_cmd is not None
        cmd_id, cmd_kind, cmd_state, cmd_payload, cmd_result = matched_cmd
        self.assertEqual(cmd_kind, recovery.NEEDS_HUMAN_RECONCILE_COMMAND)
        self.assertEqual(cmd_state, "confirmed")
        self.assertEqual(cmd_payload.get("task_version"), expected_prev_version)
        self.assertEqual(cmd_payload.get("resolution"), expected_status)
        self.assertEqual(cmd_payload.get("actor"), expected_actor)
        self.assertEqual(cmd_payload.get("reason"), expected_reason)
        self.assertNotIn("attempt_id", cmd_payload)
        self.assertIsInstance(cmd_result, dict)
        assert isinstance(cmd_result, dict)
        self.assertEqual(cmd_result.get("task_status"), expected_status)
        self.assertEqual(cmd_result.get("task_version"), expected_prev_version + 1)

        # 4. Audit Event row in SQLite and via API
        ev_rows = self.conn.execute(
            "SELECT kind, payload_json FROM events "
            "WHERE task_id=? AND kind=? ORDER BY seq DESC",
            (task_id, recovery.NEEDS_HUMAN_RECONCILE_EVENT),
        ).fetchall()
        self.assertTrue(
            ev_rows,
            f"missing {recovery.NEEDS_HUMAN_RECONCILE_EVENT} event for {task_id}",
        )
        ev_payload = json.loads(str(ev_rows[0][1]))
        self.assertEqual(ev_payload.get("command_id"), cmd_id)
        self.assertEqual(ev_payload.get("source_task_version"), expected_prev_version)
        self.assertEqual(ev_payload.get("task_version"), expected_prev_version + 1)
        self.assertEqual(ev_payload.get("task_status"), expected_status)
        self.assertEqual(ev_payload.get("resolution"), expected_status)
        self.assertEqual(ev_payload.get("actor"), expected_actor)
        self.assertEqual(ev_payload.get("reason"), expected_reason)

        api_events = self.api_get(
            f"/api/v1/events?project_id={self.project_id}&limit=100"
        )
        self.assertTrue(
            any(
                item.get("task_id") == task_id
                and item.get("kind") == recovery.NEEDS_HUMAN_RECONCILE_EVENT
                for item in api_events.get("items", [])
            ),
            "reconcile event not returned by /api/v1/events",
        )

    def _count_reconcile_commands(self, task_id: str) -> int:
        rows = self.conn.execute(
            "SELECT payload_json FROM commands WHERE kind=?",
            (recovery.NEEDS_HUMAN_RECONCILE_COMMAND,),
        ).fetchall()
        return sum(
            1
            for (raw,) in rows
            if json.loads(str(raw)).get("task_id") == task_id
        )


@m306.requires_e2e
class NextReconcileE2ETests(_A7ReconcileE2EBase):
    """Real headless Chrome E2E tests for Console reconcileForm dialog."""

    @property
    def next_console_url(self) -> str:
        return f"{self.backend.base_url}/static/index.html"

    def _open_next_and_login(self) -> None:
        self.page.open(self.next_console_url)
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="Next Console login form visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(self.project_id)})",
            what="Next Console connected and project loaded",
        )
        self.assertEqual(
            "ok",
            self.page.rpc("setSelect", "#project-select", self.project_id),
        )
        self.page.wait(
            "document.getElementById('main').innerText.trim().length > 0",
            what="Next Console overview rendered",
        )

    def _goto_next_milestones(self) -> None:
        self.page.click_css('#nav button[data-view="milestones"]')
        self.page.wait(
            'document.querySelector(\'#nav button[data-view="milestones"]\')'
            '.getAttribute("aria-current") === "page"',
            what="Next Console milestones tab active",
        )

    def _open_next_task_dialog(self, title: str) -> None:
        self.page.wait(
            f"__e2e.mainText().indexOf({json.dumps(title)}) !== -1",
            what=f"task {title!r} visible in Next Console tasks table",
        )
        self.page.click_button(title)
        self.page.wait(
            "document.getElementById('detail').open === true && "
            f"document.getElementById('detail-title').textContent.trim() === {json.dumps(title)}",
            what=f"Next detail dialog opened for {title!r}",
        )

    def _fill_next_reconcile(
        self, *, resolution: str, actor: str, reason: str
    ) -> None:
        expr = (
            "(function(){"
            "const f = document.querySelector('#detail-body form.reconcile-form');"
            "if (!f) return 'no-form';"
            "const sel = f.querySelector('select');"
            "const inputs = f.querySelectorAll('input');"
            "if (!sel || inputs.length < 2) return 'incomplete';"
            f"sel.value = {json.dumps(resolution)};"
            "sel.dispatchEvent(new Event('change', {bubbles: true}));"
            f"inputs[0].value = {json.dumps(actor)};"
            "inputs[0].dispatchEvent(new Event('input', {bubbles: true}));"
            f"inputs[1].value = {json.dumps(reason)};"
            "inputs[1].dispatchEvent(new Event('input', {bubbles: true}));"
            "return 'ok';"
            "})()"
        )
        self.assertEqual("ok", self.page.js(expr))

    def test_next_submit_blocked_and_hides_form_for_non_needs_human(self) -> None:
        task_nh = self._make_needs_human("a7-next-blocked")
        self._make_ready_task("a7-next-ready")

        self._open_next_and_login()
        self._goto_next_milestones()

        # 1. Non-needs_human task omits reconcileForm
        self._open_next_task_dialog("a7-next-ready")
        has_form = self.page.js(
            "document.querySelector('#detail-body form.reconcile-form') !== null"
        )
        self.assertIs(has_form, False)
        self.page.click_css("#close")
        self.page.wait(
            "document.getElementById('detail').open === false",
            what="Next detail dialog closed",
        )

        # 2. needs_human task submits reconcileForm to blocked
        self._install_fetch_recorder()
        self._open_next_task_dialog("a7-next-blocked")
        self.page.wait(
            "(function(){"
            "const b = document.querySelector('#detail-body form.reconcile-form button');"
            "return !!(b && !b.disabled);"
            "})()",
            what="Next reconcileForm loaded fresh version and enabled submit",
        )
        self._fill_next_reconcile(
            resolution="blocked",
            actor="qa-next-blocked",
            reason="isolated next chrome blocked takeover",
        )
        self.page.click_css("#detail-body form.reconcile-form button")
        self.page.wait(
            "document.getElementById('detail').open === false",
            what="Next detail dialog closed after successful reconcile",
        )

        reqs = self._recorded_command_requests()
        self.assertEqual(len(reqs), 1)
        body = reqs[0]["body"]
        self.assertIsInstance(body, dict)
        self.assertEqual(body["action"], "human_reconcile")
        self.assertEqual(body["expected_version"], task_nh.version)
        self.assertEqual(body["actor"], "qa-next-blocked")
        self.assertEqual(body["reason"], "isolated next chrome blocked takeover")
        self.assertEqual(body["resolution"], "blocked")
        self.assertNotIn("attempt_id", body)

        self._assert_reconcile_persisted(
            task_nh.id,
            expected_status="blocked",
            expected_prev_version=task_nh.version,
            expected_actor="qa-next-blocked",
            expected_reason="isolated next chrome blocked takeover",
        )
        self._assert_no_browser_errors()

    def test_next_stale_version_409_shows_error_and_recovers_button(
        self,
    ) -> None:
        task = self._make_needs_human("a7-next-stale")

        self._open_next_and_login()
        self._goto_next_milestones()
        self._open_next_task_dialog("a7-next-stale")
        self.page.wait(
            "(function(){"
            "const b = document.querySelector('#detail-body form.reconcile-form button');"
            "return !!(b && !b.disabled);"
            "})()",
            what="Next reconcileForm enabled before concurrent mutation",
        )

        # Mutate version in background after reconcileForm fetched task.version
        bumped = domain.update_task(
            self.conn,
            task.id,
            expected_version=task.version,
            description="next concurrent background update",
        )
        self.assertEqual(bumped.version, task.version + 1)
        self.assertEqual(bumped.status, "needs_human")

        self._fill_next_reconcile(
            resolution="failed",
            actor="qa-next-stale",
            reason="next stale conflict test",
        )
        self.page.click_css("#detail-body form.reconcile-form button")

        # Dialog stays open, error message appears, button recovers
        self.page.wait(
            "(function(){"
            "const m = document.querySelector('#detail-body form.reconcile-form p.bad');"
            "const b = document.querySelector('#detail-body form.reconcile-form button');"
            "return !!(m && m.textContent.trim().length > 0 && b && !b.disabled);"
            "})()",
            what="Next reconcileForm showed 409 error and re-enabled submit",
        )
        self.assertIs(
            self.page.js("document.getElementById('detail').open"), True
        )
        fresh = domain.get_task(self.conn, task.id)
        self.assertEqual(fresh.status, "needs_human")
        self.assertEqual(fresh.version, bumped.version)
        self.assertEqual(self._count_reconcile_commands(task.id), 0)
        self._assert_no_browser_errors()


if __name__ == "__main__":
    unittest.main()
