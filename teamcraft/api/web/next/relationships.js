/* Project-local relationships derived from pane lineage and task dependencies. */
(function (root) {
  "use strict";

  const TERMINAL_PHASES = new Set(["completed", "released"]);

  function node(tag, className, text) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text) result.textContent = text;
    return result;
  }

  const ROLE_KEYS = {
    ceo: "ceo",
    cto: "cto",
    developer: "dev",
    dev: "dev",
    designer: "design",
    design: "design",
    tester: "test",
    test: "test",
    qa: "test",
    doc: "doc",
    docs: "doc",
    documentation: "doc",
    custom: "custom"
  };

  function normalizeRoleKey(role) {
    const raw = String(role || "").trim().toLowerCase();
    if (!raw) return "";
    return ROLE_KEYS[raw] || "custom";
  }

  function endpoint(name, detail, role) {
    const roleKey = normalizeRoleKey(role);
    const cardClass = roleKey ? ("relation-endpoint role-card role-" + roleKey) : "relation-endpoint";
    const nameClass = roleKey ? ("role-name role-" + roleKey) : "";
    const result = node("div", cardClass);
    if (roleKey) result.setAttribute("data-role", roleKey);
    result.append(node("strong", nameClass, name), node("small", "", detail));
    return result;
  }

  function link(source, label, target, evidence, opts) {
    const bridged = Boolean(opts && opts.bridged);
    const row = node("li", bridged ? "relation-row relation-row-bridged" : "relation-row");
    if (bridged) {
      row.setAttribute("data-bridged", "true");
    }
    const directionClass = bridged
      ? "relation-direction relation-direction-bridged"
      : "relation-direction";
    const direction = node("span", directionClass, label);
    row.append(source, direction, target);
    if (evidence) row.append(node("small", "relation-evidence", evidence));
    return row;
  }

  function resolveLineage(members, focusTarget) {
    const list = Array.isArray(members)
      ? members.filter(member => member && typeof member.name === "string")
      : [];
    const focusName = typeof focusTarget === "string"
      ? focusTarget
      : (focusTarget && typeof focusTarget.name === "string" ? focusTarget.name : null);
    const focus = focusName ? list.find(member => member.name === focusName) : null;
    if (!focus) return [];

    const allByPane = new Map();
    for (const member of list) {
      if (!member.pane_id) continue;
      const prev = allByPane.get(member.pane_id);
      if (!prev || TERMINAL_PHASES.has(prev.phase) || !TERMINAL_PHASES.has(member.phase)) {
        allByPane.set(member.pane_id, member);
      }
    }

    const edges = [];
    const directKeys = new Set();

    for (const child of list) {
      if (!child.from_pane_id) continue;
      const directParent = allByPane.get(child.from_pane_id);
      if (!directParent || directParent.name === child.name) continue;
      if (child.name !== focus.name && directParent.name !== focus.name) continue;
      const key = directParent.name + "->" + child.name;
      if (directKeys.has(key)) continue;
      directKeys.add(key);
      edges.push({
        parent: directParent,
        child,
        bridged: false,
        via: [],
        evidence: child.task_title || ""
      });
    }

    const bridgedKeys = new Set();
    for (const child of list) {
      if (!child.from_pane_id || TERMINAL_PHASES.has(child.phase)) continue;
      const directParent = allByPane.get(child.from_pane_id);
      if (!directParent || !TERMINAL_PHASES.has(directParent.phase)) continue;

      const seenPanes = new Set();
      if (child.pane_id) seenPanes.add(child.pane_id);
      seenPanes.add(child.from_pane_id);
      const viaReverse = [];
      let current = directParent;
      let ancestor = null;
      while (current) {
        if (current.name && current.name !== child.name) {
          viaReverse.push(current.name);
        }
        const nextPane = current.from_pane_id;
        if (!nextPane || seenPanes.has(nextPane)) break;
        seenPanes.add(nextPane);
        const candidate = allByPane.get(nextPane);
        if (!candidate) break;
        if (!TERMINAL_PHASES.has(candidate.phase) && candidate.name !== child.name) {
          ancestor = candidate;
          break;
        }
        current = candidate;
      }

      if (!ancestor) continue;
      if (ancestor.name !== focus.name && child.name !== focus.name) continue;
      const key = ancestor.name + "->" + child.name;
      if (directKeys.has(key) || bridgedKeys.has(key)) continue;
      bridgedKeys.add(key);
      const via = viaReverse.reverse();
      const parts = [];
      if (via.length) parts.push(via.join(" → "));
      if (child.task_title) parts.push(child.task_title);
      edges.push({
        parent: ancestor,
        child,
        bridged: true,
        via,
        evidence: parts.join(" · ")
      });
    }

    return edges;
  }

  const FALLBACK_LABELS = {
    "relations.pickerAria": "View member relationships",
    "relations.title": "Relationships",
    "relations.emptyMembers": "No registered members yet.",
    "relations.emptyLinks": "No recorded pane lineage or task dependencies for this member.",
    "relations.spawnedPane": "Spawned pane",
    "relations.bridgedPane": "Bridged spawn",
    "relations.unassigned": "Unassigned",
    "relations.upstreamTask": "Upstream task",
    "relations.depSatisfied": "Dependency satisfied",
    "relations.depUpstream": "Depends on",
    "common.listSep": ", "
  };

  let previousMember;
  function teamRelationships(members, graph, translate) {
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
      for (const edge of resolveLineage(members, focus)) {
        diagram.append(link(
          endpoint(edge.parent.name, edge.parent.role, edge.parent.role_key || edge.parent.role),
          edge.bridged ? tr("relations.bridgedPane") : tr("relations.spawnedPane"),
          endpoint(edge.child.name, edge.child.role, edge.child.role_key || edge.child.role),
          edge.evidence,
          { bridged: edge.bridged }
        ));
      }
      const taskNode = task => {
        const owners = members.filter(member => member.task_id === task.id);
        const primaryRole = owners.length ? (owners[0].role_key || owners[0].role) : "";
        return endpoint(
          owners.map(member => member.name).join(tr("common.listSep")) || tr("relations.unassigned"),
          task.title,
          primaryRole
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
  }

  teamRelationships.resolveLineage = resolveLineage;
  teamRelationships.TERMINAL_PHASES = TERMINAL_PHASES;

  if (typeof root !== "undefined" && root) {
    root.teamRelationships = teamRelationships;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = teamRelationships;
  }
})(typeof window !== "undefined" ? window : globalThis);
