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

  const FALLBACK_LABELS = {
    "relations.pickerAria": "View member relationships",
    "relations.title": "Relationships",
    "relations.emptyMembers": "No registered members yet.",
    "relations.emptyLinks": "No recorded pane lineage or task dependencies for this member.",
    "relations.spawnedPane": "Spawned pane",
    "relations.unassigned": "Unassigned",
    "relations.upstreamTask": "Upstream task",
    "relations.depSatisfied": "Dependency satisfied",
    "relations.depUpstream": "Depends on",
    "common.listSep": ", "
  };

  let previousMember;
  window.teamRelationships = function teamRelationships(members, graph, translate) {
    const tr = typeof translate === "function"
      ? translate
      : key => FALLBACK_LABELS[key] ?? key;
    const panel = node("section", "card relation-panel");
    const heading = node("div", "card-head");
    const picker = node("select", "relation-picker");
    picker.setAttribute("aria-label", tr("relations.pickerAria"));
    heading.append(node("h2", "", tr("relations.title")), picker);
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
        diagram.append(node("li", "relation-empty", tr("relations.emptyMembers")));
        return;
      }
      for (const child of members) {
        if (!child.from_pane_id) continue;
        const parent = members.find(member => member.pane_id === child.from_pane_id);
        if (!parent || parent === child || (child !== focus && parent !== focus)) continue;
        diagram.append(link(endpoint(parent.name, parent.role), tr("relations.spawnedPane"),
                            endpoint(child.name, child.role), child.task_title));
      }
      const taskNode = task => {
        const owners = members.filter(member => member.task_id === task.id);
        return endpoint(
          owners.map(member => member.name).join(tr("common.listSep")) || tr("relations.unassigned"),
          task.title
        );
      };
      for (const task of tasks.values()) {
        for (const upstreamId of task.depends_on) {
          if (task.id !== focus.task_id && upstreamId !== focus.task_id) continue;
          const upstream = tasks.get(upstreamId);
          const prereq = upstream ? taskNode(upstream) : endpoint(tr("relations.upstreamTask"), upstreamId);
          diagram.append(link(prereq, upstream?.status === "done" ? tr("relations.depSatisfied") : tr("relations.depUpstream"),
                              taskNode(task), upstreamId + " → " + task.id));
        }
      }
      if (!diagram.children.length) {
        diagram.append(node("li", "relation-empty", tr("relations.emptyLinks")));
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
