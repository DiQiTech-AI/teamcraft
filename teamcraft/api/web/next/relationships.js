/* Project-local relationships derived from pane lineage and task dependencies. */
(function () {
  "use strict";

  function node(tag, className, text) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text) result.textContent = text;
    return result;
  }

  function endpoint(name, detail) {
    const result = node("div", "relation-endpoint");
    result.append(node("strong", "", name), node("small", "", detail));
    return result;
  }

  function link(source, label, target, evidence) {
    const row = node("li", "relation-row");
    const direction = node("span", "relation-direction", label);
    row.append(source, direction, target);
    if (evidence) row.append(node("small", "relation-evidence", evidence));
    return row;
  }

  let previousMember;
  window.teamRelationships = function teamRelationships(members, graph) {
    const panel = node("section", "card relation-panel");
    const heading = node("div", "card-head");
    const picker = node("select", "relation-picker");
    picker.setAttribute("aria-label", "查看成员关系");
    heading.append(node("h2", "", "成员关系"), picker);
    const diagram = node("ul", "relation-list");
    panel.append(heading, diagram);
    const tasks = new Map((graph?.nodes || []).map(task => [task.id, task]));
    for (const member of members) {
      picker.append(new Option(member.name, member.name));
    }
    if (members.some(member => member.name === previousMember)) {
      picker.value = previousMember;
    }

    function render() {
      diagram.replaceChildren();
      const focus = members.find(member => member.name === picker.value);
      if (!focus) {
        diagram.append(node("li", "relation-empty", "暂无已登记的成员"));
        return;
      }
      for (const child of members) {
        if (!child.from_pane_id) continue;
        const parent = members.find(member => member.pane_id === child.from_pane_id);
        if (!parent || parent === child || (child !== focus && parent !== focus)) continue;
        diagram.append(link(endpoint(parent.name, parent.role), "启动窗格",
                            endpoint(child.name, child.role), child.task_title));
      }
      const taskNode = task => {
        const owners = members.filter(member => member.task_id === task.id);
        return endpoint(owners.map(member => member.name).join("、") || "未分配成员", task.title);
      };
      for (const task of tasks.values()) {
        for (const upstreamId of task.depends_on) {
          if (task.id !== focus.task_id && upstreamId !== focus.task_id) continue;
          const upstream = tasks.get(upstreamId);
          const prereq = upstream ? taskNode(upstream) : endpoint("前置任务", upstreamId);
          diagram.append(link(prereq, upstream?.status === "done" ? "已满足依赖" : "前置依赖",
                              taskNode(task), upstreamId + " → " + task.id));
        }
      }
      if (!diagram.children.length) {
        diagram.append(node("li", "relation-empty", "当前记录中没有与这名成员关联的启动窗格或任务依赖。"));
      }
    }
    picker.addEventListener("change", () => {
      previousMember = picker.value;
      render();
    });
    render();
    return panel;
  };
})();
