"""Static contract + real Headless Chrome E2E tests for Next Members 9-column lifecycle & task cancel context UI."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from teamcraft import domain, events, storage

try:
    from tests import test_web_m306 as m306
except ImportError:  # pragma: no cover - PYTHONPATH=tests invocation
    import test_web_m306 as m306

REPO_ROOT = Path(__file__).resolve().parents[1]
NEXT_DIR = REPO_ROOT / "teamcraft" / "api" / "web" / "next"


def _read_next(name: str) -> str:
    return (NEXT_DIR / name).read_text(encoding="utf-8")


class MemberLifecycleStaticContractTests(unittest.TestCase):
    def test_members_nine_columns_css_and_literal_i18n_keys(self) -> None:
        app_js = _read_next("app.js")
        style_css = _read_next("style.css")

        for selector in (".member-phase-cell", ".member-cancel-context"):
            self.assertIn(selector, style_css)

        for marker in (
            "function memberCancelContextInfo(m)",
            "function memberPhaseCell(m)",
            't("members.col.phase")',
            't("members.cancel.archive")',
            't("members.cancel.abandoned")',
            't("members.cancel.archiveHint")',
            "observedSessionState(m)",
            "function latestState(m)",
        ):
            self.assertIn(marker, app_js)

        # Ensure zero dynamic t("..." + ...) concatenation in app.js runtime
        runtime_start = app_js.index("function readStoredLang()")
        runtime_code = app_js[runtime_start:]
        self.assertIsNone(
            re.search(r'\bt\(\s*"[^"]*"\s*\+', runtime_code),
            "app.js must not dynamically concatenate translation keys",
        )


@m306.requires_e2e
class MemberLifecycleNineColumnChromeE2ETests(m306._E2EBase):
    """Real Headless Chrome E2E covering 9-column Members table, cancel context, search, and ZH/EN switch."""

    project_name = "member-lifecycle-9col"
    team_id = "team-member-lifecycle-9col"

    def _after_project(self) -> None:
        with storage.transaction(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO runtime_meta (id, team_id, project_root, herdr_session_json, created_at)"
                " VALUES (1, 'team-member-lifecycle-9col', ?, '{}', 1000)",
                (str(self.root),),
            )

        def _insert_member(
            name: str,
            role: str,
            phase: str,
            pane_id: str,
            task_id: str | None,
            attempt_id: str | None,
            session_id: str | None,
            from_pane_id: str | None = "p0",
        ) -> None:
            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO members ("
                    " name, role, responsibility, kind, task, ownership_json, read_only, cwd,"
                    " from_pane_id, pane_id, terminal_id, agent_session_json, agent_args_json,"
                    " opencode_config_content, direction, start_timeout_ms, phase,"
                    " prompt_may_have_been_delivered, live_state, error, task_id, attempt_id,"
                    " session_id, created_at, updated_at"
                    ") VALUES (?, ?, 'resp', 'codex', 'work', '[]', 0, ?, ?, ?, 't1', NULL,"
                    " '[\"--model\", \"gpt-5.4\", \"--effort\", \"medium\"]', NULL,"
                    " 'right', 15000, ?, 1, 'idle', NULL, ?, ?, ?, 1000, 1000)",
                    (name, role, str(self.root), from_pane_id, pane_id, phase, task_id, attempt_id, session_id),
                )

        def _make_task_running(title: str, pane_id: str, native_id: str):
            t = domain.create_task(self.conn, self.project_id, title, description=title)
            t = domain.apply_task_event(self.conn, t.id, "dependencies_satisfied", expected_version=t.version)
            att = domain.create_attempt(self.conn, t.id, expected_version=t.version)
            att = domain.transition_attempt(self.conn, att.id, "start")
            att = domain.transition_attempt(self.conn, att.id, "activated")
            sess = domain.register_session(
                self.conn, att.id, "codex", native_session_id=native_id, pane_id=pane_id, state="working"
            )
            t = domain.get_task(self.conn, t.id)
            return t, att, sess

        # 1. Active member: prompt_submitted + running (the ONLY active member)
        t_ceo, a_ceo, s_ceo = _make_task_running("Orchestrate delivery", "p0", "ns-ceo")
        _insert_member("ceo_active", "ceo", "prompt_submitted", "p0", t_ceo.id, a_ceo.id, s_ceo.id, from_pane_id=None)

        # 2. completed + done (via scout report acceptance or direct DB status update for fixture)
        t_done, a_done, s_done = _make_task_running("Completed ship task", "p1", "ns-done")
        domain.transition_attempt(self.conn, a_done.id, "finish")
        t_done = domain.get_task(self.conn, t_done.id)
        t_done = domain.apply_task_event(self.conn, t_done.id, "worker_reported_done", expected_version=t_done.version)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?", (t_done.id,))
            self.conn.execute("UPDATE sessions SET state = 'done' WHERE id = ?", (s_done.id,))
        _insert_member("dev_done", "developer", "completed", "p1", t_done.id, a_done.id, s_done.id)

        # 3. completed + verifying
        t_ver, a_ver, s_ver = _make_task_running("Awaiting verify task", "p2", "ns-ver")
        domain.transition_attempt(self.conn, a_ver.id, "finish")
        t_ver = domain.get_task(self.conn, t_ver.id)
        t_ver = domain.apply_task_event(self.conn, t_ver.id, "worker_reported_done", expected_version=t_ver.version)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE sessions SET state = 'idle' WHERE id = ?", (s_ver.id,))
        _insert_member("cto_verifying", "cto", "completed", "p2", t_ver.id, a_ver.id, s_ver.id)

        # 4. completed + cancelled + historical_archive
        t_arch, a_arch, s_arch = _make_task_running("Historical archived task", "p3", "ns-arch")
        domain.transition_attempt(self.conn, a_arch.id, "finish")
        t_arch = domain.get_task(self.conn, t_arch.id)
        t_arch = domain.apply_task_event(self.conn, t_arch.id, "worker_reported_done", expected_version=t_arch.version)
        t_arch = domain.apply_task_event(self.conn, t_arch.id, "user_cancel", expected_version=t_arch.version)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE sessions SET state = 'idle' WHERE id = ?", (s_arch.id,))
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project_id,
                task_id=t_arch.id,
                attempt_id=a_arch.id,
                payload_json=json.dumps({
                    "task_id": t_arch.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_arch.version,
                    "reason": "historical_delivery_record_closed: merged in earlier release",
                }),
            )
        _insert_member("dev_archived", "developer", "completed", "p3", t_arch.id, a_arch.id, s_arch.id)

        # 5. released + cancelled + abandoned
        t_aban = domain.create_task(self.conn, self.project_id, "Abandoned task", description="abandoned")
        t_aban = domain.apply_task_event(self.conn, t_aban.id, "dependencies_satisfied", expected_version=t_aban.version)
        t_aban = domain.apply_task_event(self.conn, t_aban.id, "user_cancel", expected_version=t_aban.version)
        with storage.transaction(self.conn):
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project_id,
                task_id=t_aban.id,
                payload_json=json.dumps({
                    "task_id": t_aban.id,
                    "status": "cancelled",
                    "previous_status": "ready",
                    "version": t_aban.version,
                    "reason": "released_assignment_abandoned: replaced by dev_archived",
                }),
            )
        _insert_member("dev_abandoned", "developer", "released", "p4", t_aban.id, None, None)

        # 6. completed + cancelled + null (plain cancellation)
        t_plain, a_plain, s_plain = _make_task_running("Plain cancelled task", "p5", "ns-plain")
        domain.transition_attempt(self.conn, a_plain.id, "finish")
        t_plain = domain.get_task(self.conn, t_plain.id)
        t_plain = domain.apply_task_event(self.conn, t_plain.id, "worker_reported_done", expected_version=t_plain.version)
        t_plain = domain.apply_task_event(self.conn, t_plain.id, "user_cancel", expected_version=t_plain.version)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE sessions SET state = 'idle' WHERE id = ?", (s_plain.id,))
            events.append_event(
                self.conn,
                "task.cancelled",
                project_id=self.project_id,
                task_id=t_plain.id,
                attempt_id=a_plain.id,
                payload_json=json.dumps({
                    "task_id": t_plain.id,
                    "status": "cancelled",
                    "previous_status": "verifying",
                    "version": t_plain.version,
                    "reason": "manual cancellation by operator",
                }),
            )
        _insert_member("dev_plain_cancel", "developer", "completed", "p5", t_plain.id, a_plain.id, s_plain.id)

        # 7. Unlinked member (task_id IS NULL)
        _insert_member("doc_unlinked", "doc", "completed", "p6", None, None, None)

    def _login_next(self) -> None:
        self.page.open(f"{self.backend.base_url}/static/next/index.html")
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait(
            "document.getElementById('connection').hidden === true && "
            f"[...document.getElementById('project-select').options].some(o => o.value === {json.dumps(self.project_id)})",
            what="connected",
        )
        self.assertEqual("ok", self.page.rpc("setSelect", "#project-select", self.project_id))
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 7",
            what="overview members table rendered with 7 rows",
        )

    def test_nine_columns_cancel_contexts_search_modal_and_bilingual(self) -> None:
        self._login_next()

        # 1. Overview KPI: active members count MUST be 1 (historical archive does not inflate active count)
        active_kpi = self.page.js(
            "document.querySelector('#main .metrics .metric strong')?.textContent?.trim()"
        )
        self.assertEqual(active_kpi, "1")

        # 2. Switch to Agents (Members) page
        self.page.click_css('#nav button[data-view="agents"]')
        self.page.wait(
            "document.querySelectorAll('#main table thead th').length === 9 && "
            "document.querySelectorAll('#main table tbody tr').length === 7",
            what="agents page 9-column table with 7 members",
        )

        # 3. Verify 9 column headings in ZH
        headers_zh = self.page.js(
            "[...document.querySelectorAll('#main table thead th')].map(th => th.textContent.trim())"
        )
        self.assertEqual(
            headers_zh,
            ["成员", "角色", "成员状态", "会话", "当前任务", "任务状态", "模型", "推理强度", "最近进展"],
        )

        # 4. Inspect every row's lifecycle cell, session cell, task status badge, cancel context, and pulse
        rows_zh = self.page.js(
            "(function(){"
            "const out = {};"
            "for (const tr of document.querySelectorAll('#main table tbody tr')) {"
            "  const tds = [...tr.querySelectorAll('td')];"
            "  const name = tds[0].querySelector('button.link')?.textContent?.trim();"
            "  if (!name) continue;"
            "  const cancelEl = tds[5].querySelector('.member-cancel-context');"
            "  out[name] = {"
            "    colCount: tds.length,"
            "    phaseText: tds[2].textContent.trim(),"
            "    sessionText: tds[3].textContent.trim(),"
            "    taskText: tds[4].textContent.trim(),"
            "    taskBadgeText: tds[5].querySelector('.tag')?.textContent?.trim() || tds[5].textContent.trim(),"
            "    taskBadgeClass: tds[5].querySelector('.tag')?.className || '',"
            "    hasPulse: !!tds[5].querySelector('.attention-pulse'),"
            "    cancelContext: cancelEl ? cancelEl.textContent.trim() : null,"
            "    cancelTitle: cancelEl ? (cancelEl.getAttribute('title') || '') : ''"
            "  };"
            "}"
            "return out;"
            "})()"
        )
        self.assertEqual(len(rows_zh), 7)
        for info in rows_zh.values():
            self.assertEqual(info["colCount"], 9)

        # completed + done
        self.assertEqual(rows_zh["dev_done"]["phaseText"], "已完成")
        self.assertEqual(rows_zh["dev_done"]["taskBadgeText"], "已完成")
        self.assertIsNone(rows_zh["dev_done"]["cancelContext"])

        # completed + verifying
        self.assertEqual(rows_zh["cto_verifying"]["phaseText"], "已完成")
        self.assertEqual(rows_zh["cto_verifying"]["taskBadgeText"], "待验收")
        self.assertFalse(rows_zh["cto_verifying"]["hasPulse"])
        self.assertIsNone(rows_zh["cto_verifying"]["cancelContext"])

        # completed + cancelled + historical_archive -> stays '已取消', muted subtitle, NO pulse, NO fake done
        self.assertEqual(rows_zh["dev_archived"]["phaseText"], "已完成")
        self.assertEqual(rows_zh["dev_archived"]["taskBadgeText"], "已取消")
        self.assertIn("bad", rows_zh["dev_archived"]["taskBadgeClass"])
        self.assertFalse(rows_zh["dev_archived"]["hasPulse"])
        self.assertEqual(rows_zh["dev_archived"]["cancelContext"], "历史归档")
        self.assertEqual(rows_zh["dev_archived"]["cancelTitle"], "任务记录曾以取消方式归档")

        # released + cancelled + abandoned
        self.assertEqual(rows_zh["dev_abandoned"]["phaseText"], "已释放")
        self.assertEqual(rows_zh["dev_abandoned"]["taskBadgeText"], "已取消")
        self.assertFalse(rows_zh["dev_abandoned"]["hasPulse"])
        self.assertEqual(rows_zh["dev_abandoned"]["cancelContext"], "放弃执行")

        # completed + cancelled + null
        self.assertEqual(rows_zh["dev_plain_cancel"]["phaseText"], "已完成")
        self.assertEqual(rows_zh["dev_plain_cancel"]["taskBadgeText"], "已取消")
        self.assertFalse(rows_zh["dev_plain_cancel"]["hasPulse"])
        self.assertIsNone(rows_zh["dev_plain_cancel"]["cancelContext"])

        # unlinked task
        self.assertEqual(rows_zh["doc_unlinked"]["phaseText"], "已完成")
        self.assertEqual(rows_zh["doc_unlinked"]["taskText"], "未关联任务")
        self.assertEqual(rows_zh["doc_unlinked"]["taskBadgeText"], "未上报")
        self.assertIsNone(rows_zh["doc_unlinked"]["cancelContext"])

        # active member
        self.assertEqual(rows_zh["ceo_active"]["phaseText"], "任务已下发")
        self.assertEqual(rows_zh["ceo_active"]["taskBadgeText"], "进行中")

        # 5. Search "历史归档" filters to dev_archived only
        self.assertEqual("ok", self.page.rpc("setInput", "#main .filter-input", "历史归档"))
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 1 && "
            "document.querySelector('#main table tbody tr button.link')?.textContent?.trim() === 'dev_archived'",
            what="search for 历史归档 matches dev_archived",
        )

        # Open member detail modal for dev_archived and verify independent fields + cancel context
        self.page.click_css("#main table tbody tr button.link")
        self.page.wait(
            "document.getElementById('detail').open === true && "
            "document.getElementById('detail-title').textContent === 'dev_archived'",
            what="dev_archived detail modal open",
        )
        detail_text = str(self.page.js("document.getElementById('detail-body').innerText"))
        self.assertIn("已完成", detail_text)
        self.assertIn("已取消 · 历史归档", detail_text)
        self.page.click_css("#close")
        self.page.wait("document.getElementById('detail').open === false", what="modal closed")

        # Clear search -> 7 rows restored
        self.assertEqual("ok", self.page.rpc("setInput", "#main .filter-input", ""))
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 7",
            what="all 7 rows restored",
        )

        # 6. Switch to EN and verify 9 headers, English labels, zero CJK, and EN search
        self.page.click_css('#lang-switch button[data-lang="en"]')
        self.page.wait(
            "document.querySelectorAll('#main table thead th')[2]?.textContent?.trim() === 'Member lifecycle'",
            what="EN headers applied",
        )
        headers_en = self.page.js(
            "[...document.querySelectorAll('#main table thead th')].map(th => th.textContent.trim())"
        )
        self.assertEqual(
            headers_en,
            ["Member", "Role", "Member lifecycle", "Session", "Current Task", "Task Status", "Model", "Effort", "Last Update"],
        )
        main_en = str(self.page.js("__e2e.mainText()"))
        self.assertIn("Historical archive", main_en)
        self.assertIn("Assignment abandoned", main_en)
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]+", main_en), [])

        # Search "Historical archive" in EN
        self.assertEqual("ok", self.page.rpc("setInput", "#main .filter-input", "Historical archive"))
        self.page.wait(
            "document.querySelectorAll('#main table tbody tr').length === 1 && "
            "document.querySelector('#main table tbody tr button.link')?.textContent?.trim() === 'dev_archived'",
            what="EN search for Historical archive matches dev_archived",
        )
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
