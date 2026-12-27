"""Side-by-side consoles share durable project state and tab authentication."""
from test_web_m306 import _E2EBase, requires_e2e
from teamcraft import domain, milestones


@requires_e2e
class ParallelConsoleTests(_E2EBase):
    def test_console_login_and_project_plan_sse_sync(self):
        task = domain.create_task(self.conn, self.project_id, "Review the monitor")
        stage = milestones.create_milestone(self.conn, self.project_id, "Console rollout")
        milestones.assign_task(self.conn, self.project_id, stage.id, task.id)
        self.page.open(self.backend.console_url)
        self.page.wait(
            "document.getElementById('token') !== null && !document.getElementById('connection').hidden",
            what="login visible",
        )
        self.assertEqual("ok", self.page.rpc("setInput", "#token", self.token))
        self.page.click_css("#connect-btn")
        self.page.wait("location.pathname.endsWith('/static/index.html')")
        self.page.wait("document.querySelector('#project-select')?.value === "
                       + repr(self.project_id))
        self.page.wait(
            "document.querySelector('#signal')?.classList.contains('online')",
            what="initial sync and SSE stream online",
        )
        self.page.js("document.querySelector('[data-view=milestones]').click()")
        self.page.wait("document.querySelector('main').innerText.includes('Console rollout')")
        self.page.click_button("新建里程碑")
        self.page.wait("document.querySelector('#detail')?.open === true")
        self.page.rpc("setInput", "#detail input", "第二阶段")
        self.page.click_button("保存")
        self.page.wait("!document.querySelector('dialog').open && document.querySelector('main').innerText.includes('第二阶段')")
        self.page.js("[...document.querySelectorAll('section.stage')].find(s => s.textContent.includes('第二阶段')).querySelectorAll('button')[1].click()")
        self.page.click_button("保存")
        self.page.wait("!document.querySelector('dialog').open")
        plan = self.api_get(f"/api/v1/projects/{self.project_id}/milestones")["items"]
        self.assertEqual(next(stage for stage in plan if stage["title"] == "第二阶段")["tasks"][0]["id"], task.id)
        milestones.create_milestone(self.conn, self.project_id, "Independent update")
        self.page.wait("document.querySelector('main').innerText.includes('Independent update')",
                       timeout=8, what="other writer's milestone arrives through SSE")
        self.assertFalse(self.page.exceptions, self.page.exceptions)
        self.page.open(self.backend.console_url)
        self.page.wait("document.querySelector('#project-select')?.value === "
                       + repr(self.project_id))
