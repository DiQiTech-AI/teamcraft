/* Pure inline SVG live member status & relationship topology engine.
 * Zero external assets, zero unsafe DOM sinks, strict createElementNS + textContent.
 */
(function (root) {
  "use strict";

  const SVG_NS = ["http", "://www.w3.org/2000/svg"].join("");

  const NODE_W = 268;
  const NODE_H = 138;
  const H_GAP = 44;
  const V_GAP = 72;
  const PAD_X = 36;
  const PAD_Y = 32;

  const ROLE_MAP = {
    ceo: { key: "ceo", label: "CEO", order: 0 },
    cto: { key: "cto", label: "CTO", order: 1 },
    designer: { key: "design", label: "Design", order: 2 },
    design: { key: "design", label: "Design", order: 2 },
    developer: { key: "dev", label: "Dev", order: 3 },
    dev: { key: "dev", label: "Dev", order: 3 },
    tester: { key: "test", label: "Test", order: 4 },
    test: { key: "test", label: "Test", order: 4 },
    doc: { key: "doc", label: "Doc", order: 5 },
    custom: { key: "custom", label: "Custom", order: 6 }
  };

  const TERMINAL_MEMBER_PHASES = new Set(["completed", "released"]);
  const ACTIVE_STATES = new Set([
    "working", "active", "running", "idle", "starting", "sending", "blocked", "verifying", "needs_human", "failed"
  ]);
  const ACTIVE_TASK_STATES = new Set([
    "running", "verifying", "ready", "blocked", "needs_human", "failed"
  ]);

  const FALLBACK_LABELS = {
    "topo.title": "Live Team Topology",
    "topo.stats": "Active {active} / All {total}",
    "topo.fallbackAll": "No active members; showing all",
    "topo.filter.activeOnly": "Active only",
    "topo.filter.allMembers": "Include history",
    "topo.zoom.in": "Zoom in",
    "topo.zoom.out": "Zoom out",
    "topo.zoom.fit": "Fit",
    "topo.view.graph": "Graph view",
    "topo.view.list": "List view",
    "topo.empty": "No registered members yet",
    "topo.emptyActive": "No active members",
    "topo.action.showHistory": "Include history",
    "topo.unlinkedTask": "No linked task",
    "topo.unconfigured": "Unconfigured",
    "topo.modelUnset": "Model unset",
    "topo.effortUnset": "Effort unset",
    "topo.ceo.stage": "Stage: {title}",
    "topo.ceo.stageProgress": "Stage: {title} ({done}/{total})",
    "topo.ceo.phaseAttention": "Handling {count} attention item(s): {detail}",
    "topo.ceo.phaseAttentionOnly": "Handling {count} attention item(s)",
    "topo.ceo.phaseVerifying": "Reviewing ({verifying} verifying, {idle} idle)",
    "topo.ceo.phaseVerifyingOnly": "Reviewing {count} item(s) awaiting verification",
    "topo.ceo.phaseCloseout": "Awaiting closeout ({count} idle worker(s))",
    "topo.ceo.phaseOrchestrating": "Orchestrating ({working} working): {detail}",
    "topo.ceo.phaseOrchestratingOnly": "Orchestrating ({working} active worker(s))",
    "topo.ceo.phaseDispatching": "{count} ready task(s) to dispatch",
    "topo.ceo.phasePlanning": "Decomposing requirements & planning stage",
    "topo.ceo.phaseDone": "All current stages complete; standing by",
    "topo.ceo.phaseStandby": "Standby · Awaiting next objective",
    "topo.svgAria": "Team member status and relationship topology",
    "topo.legend.spawn": "Spawn lineage",
    "topo.legend.spawnBridged": "Bridged lineage",
    "topo.legend.depSatisfied": "Dependency met",
    "topo.legend.depWaiting": "Waiting upstream",
    "topo.legend.working": "Working",
    "topo.legend.attention": "Attention / Failed",
    "topo.alert.needs_human": "Needs confirmation · Action required",
    "topo.alert.blocked": "Blocked · Needs attention",
    "topo.alert.verifying": "Awaiting verification · Click to review",
    "topo.alert.failed": "Failed · Click for details",
    "topo.list.spawnedBy": "Spawned by",
    "topo.list.spawns": "Spawns",
    "topo.list.dependsOn": "Depends on",
    "topo.list.blocks": "Unblocks",
    "topo.list.noLinks": "No direct links",
    "topo.action.viewMembers": "View Members →"
  };

  const defaultState = {
    activeOnly: true,
    viewMode: "graph",
    scale: 1,
    panX: 0,
    panY: 0,
    selectedName: null,
    userTransformed: false
  };

  function makeTranslator(translate) {
    return function lookup(key, vars) {
      let text;
      if (typeof translate === "function") {
        text = translate(key, vars);
        if (text && text !== key) return text;
      }
      text = Object.prototype.hasOwnProperty.call(FALLBACK_LABELS, key)
        ? FALLBACK_LABELS[key]
        : key;
      if (vars) {
        for (const [varName, varVal] of Object.entries(vars)) {
          text = text.replaceAll("{" + varName + "}", String(varVal));
        }
      }
      return text;
    };
  }

  function normalizeRoleInfo(member) {
    const rawKey = member && typeof member.role_key === "string"
      ? member.role_key.trim().toLowerCase()
      : "";
    if (rawKey && Object.prototype.hasOwnProperty.call(ROLE_MAP, rawKey)) {
      return ROLE_MAP[rawKey];
    }
    const rawRole = member && typeof member.role === "string"
      ? member.role.trim().toLowerCase()
      : "";
    if (rawRole && Object.prototype.hasOwnProperty.call(ROLE_MAP, rawRole)) {
      return ROLE_MAP[rawRole];
    }
    return ROLE_MAP.custom;
  }

  function isMemberActive(member, nowMs) {
    if (!member || TERMINAL_MEMBER_PHASES.has(member.phase)) return false;
    const now = typeof nowMs === "number" && Number.isFinite(nowMs) ? nowMs : Date.now();
    if (member.observation_time) {
      const obsMs = Date.parse(member.observation_time);
      if (Number.isFinite(obsMs) && now - obsMs < 60000 && ACTIVE_STATES.has(member.observation_state)) {
        return true;
      }
    }
    if (ACTIVE_STATES.has(member.session_state)) return true;
    if (ACTIVE_TASK_STATES.has(member.task_status)) return true;
    if (member.phase === "failed") return true;
    return false;
  }

  function resolveMemberStatus(member, nowMs) {
    if (TERMINAL_MEMBER_PHASES.has(member?.phase)) {
      return {
        state: member.phase,
        tone: member.phase === "completed" ? "ok" : "idle",
        pulse: false,
        alertKind: null
      };
    }
    const now = typeof nowMs === "number" && Number.isFinite(nowMs) ? nowMs : Date.now();
    let liveState = null;
    if (member && member.observation_time) {
      const obsMs = Date.parse(member.observation_time);
      if (Number.isFinite(obsMs) && now - obsMs < 60000 && member.observation_state) {
        liveState = member.observation_state;
      }
    }
    const raw = liveState || member?.session_state || member?.task_status || member?.phase || "idle";
    if (raw === "failed" || raw === "error" || member?.task_status === "failed") {
      return { state: "failed", tone: "bad", pulse: true, alertKind: "failed" };
    }
    if (member?.task_status === "needs_human" || raw === "needs_human") {
      return { state: "needs_human", tone: "warn", pulse: true, alertKind: "needs_human" };
    }
    if (member?.task_status === "blocked" || raw === "blocked") {
      return { state: "blocked", tone: "warn", pulse: true, alertKind: "blocked" };
    }
    if (member?.task_status === "verifying" || raw === "verifying") {
      return { state: "verifying", tone: "warn", pulse: true, alertKind: "verifying" };
    }
    if (raw === "working" || raw === "active" || raw === "running" || raw === "starting") {
      return { state: raw, tone: "working", pulse: true, alertKind: null };
    }
    if (raw === "done" || raw === "completed" || raw === "ready_to_merge") {
      return { state: raw, tone: "ok", pulse: false, alertKind: null };
    }
    if (raw === "exited" || raw === "missing" || raw === "unknown" || raw === "cancelled") {
      return { state: raw, tone: "idle", pulse: false, alertKind: null };
    }
    return { state: raw, tone: "idle", pulse: false, alertKind: null };
  }

  function alertMessageFor(alertKind, tr) {
    if (!alertKind) return "";
    return tr("topo.alert." + alertKind);
  }

  function clipText(value, maxChars) {
    const str = value == null ? "" : String(value).trim();
    if (str.length <= maxChars) return str;
    return str.slice(0, Math.max(1, maxChars - 1)) + "…";
  }

  function canReach(startName, targetName, adjMap) {
    if (startName === targetName) return true;
    const seen = new Set([startName]);
    const queue = [startName];
    while (queue.length) {
      const curr = queue.shift();
      const nextList = adjMap.get(curr) || [];
      for (const nxt of nextList) {
        if (nxt === targetName) return true;
        if (!seen.has(nxt)) {
          seen.add(nxt);
          queue.push(nxt);
        }
      }
    }
    return false;
  }

  function computeLayout(members, graph, opts) {
    const options = opts && typeof opts === "object" ? opts : {};
    const activeOnly = options.activeOnly !== undefined ? Boolean(options.activeOnly) : true;
    const fallbackAllIfEmpty = options.fallbackAllIfEmpty !== false;
    const nowMs = typeof options.nowMs === "number" && Number.isFinite(options.nowMs)
      ? options.nowMs
      : Date.now();

    const allMembers = Array.isArray(members) ? members.filter(m => m && typeof m.name === "string") : [];
    const totalCount = allMembers.length;
    const activeList = allMembers.filter(m => isMemberActive(m, nowMs));
    const activeCount = activeList.length;

    let visible = allMembers.slice();
    let showingFallbackAll = false;
    if (activeOnly) {
      if (activeList.length > 0) {
        visible = activeList;
      } else if (fallbackAllIfEmpty) {
        const nonTerminalFallback = allMembers.filter(m => !TERMINAL_MEMBER_PHASES.has(m.phase));
        if (nonTerminalFallback.length > 0) {
          visible = nonTerminalFallback;
          showingFallbackAll = true;
        } else {
          visible = [];
        }
      } else {
        visible = [];
      }
    }

    if (!visible.length) {
      return {
        nodes: [],
        edges: [],
        layers: [],
        width: 360,
        height: 180,
        viewBox: "0 0 360 180",
        totalCount,
        activeCount,
        visibleCount: 0,
        activeOnly,
        showingFallbackAll
      };
    }

    const byName = new Map();
    const byTaskId = new Map();
    const roleInfoByName = new Map();

    for (const member of visible) {
      byName.set(member.name, member);
      roleInfoByName.set(member.name, normalizeRoleInfo(member));
      if (member.task_id) {
        if (!byTaskId.has(member.task_id)) byTaskId.set(member.task_id, []);
        byTaskId.get(member.task_id).push(member);
      }
    }

    const allByPane = new Map();
    for (const member of allMembers) {
      if (!member.pane_id) continue;
      const prev = allByPane.get(member.pane_id);
      if (!prev || !byName.has(prev.name) || byName.has(member.name)) {
        allByPane.set(member.pane_id, member);
      }
    }

    const sortByRoleAndName = (aName, bName) => {
      const ra = roleInfoByName.get(aName)?.order ?? 6;
      const rb = roleInfoByName.get(bName)?.order ?? 6;
      if (ra !== rb) return ra - rb;
      return aName.localeCompare(bName);
    };

    // 1. Collect spawn edges and dependency edges among visible members
    const rawEdges = [];
    const spawnOut = new Map();
    const spawnIn = new Map();
    const depOut = new Map();
    const depIn = new Map();
    const incident = new Set();

    const addMapEdge = (map, from, to) => {
      if (!map.has(from)) map.set(from, []);
      const list = map.get(from);
      if (!list.includes(to)) list.push(to);
    };

    const spawnEdgeMap = new Map();
    for (const child of visible) {
      if (!child.from_pane_id) continue;
      const seenPanes = new Set();
      if (child.pane_id) seenPanes.add(child.pane_id);
      let cursorPane = child.from_pane_id;
      let hops = 0;
      let parent = null;
      while (cursorPane && !seenPanes.has(cursorPane)) {
        seenPanes.add(cursorPane);
        const candidate = allByPane.get(cursorPane);
        if (!candidate) break;
        if (byName.has(candidate.name) && candidate.name !== child.name) {
          parent = candidate;
          break;
        }
        cursorPane = candidate.from_pane_id || null;
        hops += 1;
      }
      if (!parent) continue;
      const bridged = hops > 0;
      const edgeKey = parent.name + "->" + child.name;
      const existing = spawnEdgeMap.get(edgeKey);
      if (existing) {
        if (existing.bridged && !bridged) {
          existing.bridged = false;
        }
        continue;
      }
      const edge = {
        id: "spawn:" + edgeKey,
        kind: "spawn",
        source: parent.name,
        target: child.name,
        satisfied: true,
        bridged
      };
      spawnEdgeMap.set(edgeKey, edge);
      rawEdges.push(edge);
      addMapEdge(spawnOut, parent.name, child.name);
      addMapEdge(spawnIn, child.name, parent.name);
      incident.add(parent.name);
      incident.add(child.name);
    }

    const graphNodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
    const taskMap = new Map(graphNodes.map(item => [item.id, item]));
    const depEdgeMap = new Map();

    for (const taskItem of graphNodes) {
      const downstream = byTaskId.get(taskItem.id) || [];
      if (!downstream.length) continue;
      const deps = Array.isArray(taskItem.depends_on) ? taskItem.depends_on : [];
      for (const upstreamId of deps) {
        const upstreamTask = taskMap.get(upstreamId);
        const upstream = byTaskId.get(upstreamId) || [];
        if (!upstream.length) continue;
        const satisfied = Boolean(upstreamTask && upstreamTask.status === "done");
        for (const upMember of upstream) {
          for (const downMember of downstream) {
            if (upMember.name === downMember.name) continue;
            const depKey = upMember.name + "->" + downMember.name;
            const existing = depEdgeMap.get(depKey);
            if (!existing) {
              const edge = {
                id: "dep:" + depKey,
                kind: "dependency",
                source: upMember.name,
                target: downMember.name,
                satisfied,
                upstreamTaskId: upstreamId,
                targetTaskId: taskItem.id
              };
              depEdgeMap.set(depKey, edge);
              rawEdges.push(edge);
              addMapEdge(depOut, upMember.name, downMember.name);
              addMapEdge(depIn, downMember.name, upMember.name);
              incident.add(upMember.name);
              incident.add(downMember.name);
            } else if (!satisfied) {
              existing.satisfied = false;
            }
          }
        }
      }
    }

    // 2. Assign hierarchical layers with strict cycle safety
    const layerOf = new Map();
    const ceoNames = visible
      .filter(m => roleInfoByName.get(m.name)?.key === "ceo")
      .map(m => m.name)
      .sort(sortByRoleAndName);

    const hasCeo = ceoNames.length > 0;
    const isolatedNames = [];
    const connectedNames = [];

    for (const member of visible) {
      const isCeo = roleInfoByName.get(member.name)?.key === "ceo";
      if (!isCeo && !incident.has(member.name)) {
        isolatedNames.push(member.name);
      } else {
        connectedNames.push(member.name);
      }
    }

    const visited = new Set();
    const queue = [];

    // Layer 0: CEO nodes
    for (const name of ceoNames) {
      layerOf.set(name, 0);
      visited.add(name);
      queue.push(name);
    }

    // BFS along spawn hierarchy from CEO
    while (queue.length) {
      const current = queue.shift();
      const currLayer = layerOf.get(current) ?? 0;
      const children = (spawnOut.get(current) || []).slice().sort(sortByRoleAndName);
      for (const childName of children) {
        if (!visited.has(childName)) {
          visited.add(childName);
          layerOf.set(childName, currLayer + 1);
          queue.push(childName);
        }
      }
    }

    // Assign remaining connected nodes (non-CEO roots or dependency-only components)
    const unassignedConnected = connectedNames
      .filter(name => !visited.has(name))
      .sort(sortByRoleAndName);

    const baseLayerForNonCeo = hasCeo ? 1 : 0;

    // Start from nodes with no incoming edges among remaining nodes first
    const remainingSet = new Set(unassignedConnected);
    const roots = unassignedConnected.filter(name => {
      const parents = (spawnIn.get(name) || []).concat(depIn.get(name) || []);
      return !parents.some(p => remainingSet.has(p));
    });
    const seedOrder = roots.concat(unassignedConnected.filter(name => !roots.includes(name)));

    for (const seed of seedOrder) {
      if (visited.has(seed)) continue;
      visited.add(seed);
      layerOf.set(seed, baseLayerForNonCeo);
      const bfs = [seed];
      while (bfs.length) {
        const curr = bfs.shift();
        const currLayer = layerOf.get(curr) ?? baseLayerForNonCeo;
        const nexts = (spawnOut.get(curr) || [])
          .concat(depOut.get(curr) || [])
          .sort(sortByRoleAndName);
        for (const nxt of nexts) {
          if (!visited.has(nxt)) {
            visited.add(nxt);
            layerOf.set(nxt, currLayer + 1);
            bfs.push(nxt);
          }
        }
      }
    }

    // Relax dependency edges downward only when acyclic (bounded iterations)
    const depEdges = rawEdges.filter(e => e.kind === "dependency");
    const combinedAdj = new Map();
    for (const edge of rawEdges) {
      addMapEdge(combinedAdj, edge.source, edge.target);
    }
    const maxIters = Math.min(visible.length, 32);
    for (let iter = 0; iter < maxIters; iter++) {
      let changed = false;
      for (const edge of depEdges) {
        if (roleInfoByName.get(edge.target)?.key === "ceo") continue;
        // Skip back-edges in cycles so relaxation always converges
        if (canReach(edge.target, edge.source, combinedAdj)) continue;
        const srcLayer = layerOf.get(edge.source) ?? baseLayerForNonCeo;
        const dstLayer = layerOf.get(edge.target) ?? baseLayerForNonCeo;
        if (dstLayer <= srcLayer) {
          layerOf.set(edge.target, srcLayer + 1);
          changed = true;
        }
      }
      if (!changed) break;
    }

    // Place isolated non-CEO members in a clean dedicated bottom row
    let maxConnectedLayer = -1;
    for (const name of connectedNames) {
      const l = layerOf.get(name);
      if (typeof l === "number" && l > maxConnectedLayer) maxConnectedLayer = l;
    }
    const isolatedLayer = maxConnectedLayer >= 0 ? maxConnectedLayer + 1 : 0;
    isolatedNames.sort(sortByRoleAndName);
    for (const name of isolatedNames) {
      layerOf.set(name, isolatedLayer);
    }

    // 3. Group into sorted layers and compute exact non-overlapping coordinates
    const layerBuckets = new Map();
    for (const member of visible) {
      const l = layerOf.get(member.name) ?? 0;
      if (!layerBuckets.has(l)) layerBuckets.set(l, []);
      layerBuckets.get(l).push(member.name);
    }

    const sortedLayerKeys = Array.from(layerBuckets.keys()).sort((a, b) => a - b);
    const layers = sortedLayerKeys.map(k => layerBuckets.get(k).sort(sortByRoleAndName));

    let maxRowWidth = NODE_W;
    for (const rowNames of layers) {
      const rowWidth = rowNames.length * NODE_W + Math.max(0, rowNames.length - 1) * H_GAP;
      if (rowWidth > maxRowWidth) maxRowWidth = rowWidth;
    }

    const nodeByName = new Map();
    const nodes = [];
    const isolatedSet = new Set(isolatedNames);

    layers.forEach((rowNames, rowIdx) => {
      const rowWidth = rowNames.length * NODE_W + Math.max(0, rowNames.length - 1) * H_GAP;
      const startX = PAD_X + (maxRowWidth - rowWidth) / 2;
      const y = PAD_Y + rowIdx * (NODE_H + V_GAP);
      rowNames.forEach((name, colIdx) => {
        const member = byName.get(name);
        const roleInfo = roleInfoByName.get(name) || ROLE_MAP.custom;
        const st = resolveMemberStatus(member, nowMs);
        const x = startX + colIdx * (NODE_W + H_GAP);
        const nodeObj = {
          id: name,
          name,
          member,
          roleKey: roleInfo.key,
          roleLabel: roleInfo.label,
          statusKey: st.state,
          statusTone: st.tone,
          pulse: st.pulse,
          alertKind: st.alertKind,
          layer: rowIdx,
          isolated: isolatedSet.has(name),
          x,
          y,
          w: NODE_W,
          h: NODE_H
        };
        nodes.push(nodeObj);
        nodeByName.set(name, nodeObj);
      });
    });

    const width = Math.max(360, Math.round(maxRowWidth + PAD_X * 2));
    const height = Math.max(
      180,
      Math.round(layers.length * NODE_H + Math.max(0, layers.length - 1) * V_GAP + PAD_Y * 2)
    );

    // 4. Compute smooth SVG paths for all edges
    const edges = [];
    for (const edge of rawEdges) {
      const src = nodeByName.get(edge.source);
      const dst = nodeByName.get(edge.target);
      if (!src || !dst) continue;
      let x1;
      let y1;
      let x2;
      let y2;
      let path;
      if (src.layer < dst.layer) {
        x1 = src.x + src.w / 2;
        y1 = src.y + src.h;
        x2 = dst.x + dst.w / 2;
        y2 = dst.y;
        const dy = Math.max(28, (y2 - y1) * 0.52);
        path = "M " + x1 + " " + y1 + " C " + x1 + " " + (y1 + dy) + ", " + x2 + " " + (y2 - dy) + ", " + x2 + " " + y2;
      } else if (src.layer > dst.layer) {
        // Upward back-edge (e.g. cycle): curve around outer edge
        x1 = src.x + src.w;
        y1 = src.y + src.h / 2;
        x2 = dst.x + dst.w;
        y2 = dst.y + dst.h / 2;
        const arcX = Math.max(x1, x2) + 34;
        path = "M " + x1 + " " + y1 + " C " + arcX + " " + y1 + ", " + arcX + " " + y2 + ", " + x2 + " " + y2;
      } else {
        // Same-layer edge: curve gently above or side-to-side
        const goingRight = src.x <= dst.x;
        x1 = goingRight ? src.x + src.w : src.x;
        y1 = src.y + src.h / 2;
        x2 = goingRight ? dst.x : dst.x + dst.w;
        y2 = dst.y + dst.h / 2;
        const midX = (x1 + x2) / 2;
        const liftY = Math.min(y1, y2) - 24;
        path = "M " + x1 + " " + y1 + " Q " + midX + " " + liftY + " " + x2 + " " + y2;
      }
      edges.push({
        ...edge,
        x1,
        y1,
        x2,
        y2,
        path
      });
    }

    return {
      nodes,
      edges,
      layers,
      width,
      height,
      viewBox: "0 0 " + width + " " + height,
      totalCount,
      activeCount,
      visibleCount: nodes.length,
      activeOnly,
      showingFallbackAll
    };
  }

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== null && v !== undefined) node.setAttribute(k, String(v));
      }
    }
    if (text !== null && text !== undefined) {
      node.textContent = String(text);
    }
    return node;
  }

  function domEl(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== null && text !== undefined) node.textContent = String(text);
    return node;
  }

  function buildMarker(id, cls) {
    const marker = svgEl("marker", {
      id,
      viewBox: "0 0 10 10",
      refX: "8.5",
      refY: "5",
      markerWidth: "6",
      markerHeight: "6",
      orient: "auto-start-reverse"
    });
    marker.appendChild(svgEl("path", {
      d: "M 0 1.5 L 8.5 5 L 0 8.5 z",
      class: cls
    }));
    return marker;
  }

  function buildConfigPillText(member, tr) {
    const kind = member && member.kind ? String(member.kind).trim() : "";
    const rawModel = member ? (member.configured_model || member.model || "") : "";
    const model = rawModel ? String(rawModel).trim() : "";
    const effort = member && member.reasoning_effort ? String(member.reasoning_effort).trim() : "";
    if (!kind && !model && !effort) return tr("topo.unconfigured");
    const parts = [];
    if (kind) parts.push(kind);
    parts.push(model || tr("topo.modelUnset"));
    parts.push(effort || tr("topo.effortUnset"));
    return parts.join(" · ");
  }

  function escapeRegExp(text) {
    return String(text || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function cleanMarkdownFragment(raw) {
    if (!raw) return "";
    let text = String(raw);
    // Strip markdown links [label](url) -> label
    text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
    // Strip heading prefixes and list bullets
    text = text.replace(/^\s{0,3}#{1,6}\s+/, "");
    text = text.replace(/^\s*[-*+]\s+/, "");
    // Strip emphasis and inline code delimiters
    text = text.replace(/[*_`~]+/g, "");
    return text.replace(/\s+/g, " ").trim();
  }

  function stripMemberNamePrefix(text, memberName) {
    if (!text) return "";
    let cleaned = String(text).trim();
    if (memberName) {
      const escaped = escapeRegExp(String(memberName).trim());
      if (escaped) {
        const prefixRe = new RegExp("^" + escaped + "\\s*[:\\uFF1A\\-\\u2014|\\u00B7]\\s*", "i");
        cleaned = cleaned.replace(prefixRe, "");
        const parenRe = new RegExp("[\\(\\uFF08]\\s*" + escaped + "\\s*[\\)\\uFF09]", "gi");
        cleaned = cleaned.replace(parenRe, "");
      }
    }
    return cleaned.trim();
  }

  function extractPromptSummary(raw, memberName) {
    if (!raw) return "";
    const strippedRaw = stripMemberNamePrefix(String(raw), memberName);
    const lines = strippedRaw.split(/\r?\n/);
    const collected = [];
    for (const rawLine of lines) {
      const trimmed = rawLine.trim();
      if (!trimmed) {
        if (collected.length) break;
        continue;
      }
      if (/^[-=*_]{3,}$/.test(trimmed)) continue;
      if (collected.length && /^#{2,6}\s+/.test(trimmed)) break;
      const lineClean = cleanMarkdownFragment(stripMemberNamePrefix(trimmed, memberName));
      if (!lineClean) continue;
      collected.push(lineClean);
      if (collected.join(" ").length >= 110 || collected.length >= 2) break;
    }
    let summary = collected.join(" ").replace(/\s+/g, " ").trim();
    // Strip common task-prompt boilerplate prefixes while preserving concrete work IDs & goals
    const boilerplatePrefixes = [
      /^(?:\u72EC\u7ACB)?(?:\u53EA\u8BFB)?(?:\u5168\u91CF)?\u9A8C\u6536\u4EFB\u52A1\s*[:\uFF1A]\s*/,
      /^\u6267\u884C\u5F85\u529E\u4EFB\u52A1\s*/,
      /^\u4EFB\u52A1(?:\u76EE\u6807|\u8BF4\u660E|\u6982\u8FF0)?\s*[:\uFF1A]\s*/,
      /^(?:task|assignment|objective)\s*:\s*/i
    ];
    for (const re of boilerplatePrefixes) {
      const next = summary.replace(re, "").trim();
      if (next.length >= 6) summary = next;
    }
    // Tidy leading colon left after stripping inline tag prefixes like "[UI-2]: ..."
    summary = summary.replace(/^[:\uFF1A]\s*/, "").trim();
    return summary;
  }

  function isGenericCeoBootstrap(text) {
    if (!text) return true;
    const lowered = String(text).toLowerCase();
    return (
      lowered.includes("ceo_protocol.md") ||
      /\u62C5\u4EFB\u9879\u76EE\s*ceo/.test(lowered) ||
      /\u521D\u59CB\u5316\u540E\u7B49\u5F85/.test(lowered) ||
      /\u63A5\u7BA1.*ceo\s*\u804C\u8D23/.test(lowered) ||
      /wait(?:ing)? for (?:my|your|the) (?:task|objective|assignment)/i.test(lowered)
    );
  }

  function buildCeoStageSummary(member, context, tr) {
    const ctx = context && typeof context === "object" ? context : {};
    const allMembers = Array.isArray(ctx.members) ? ctx.members : [];
    const nodes = Array.isArray(ctx.nodes) ? ctx.nodes : [];
    const milestones = Array.isArray(ctx.milestones) ? ctx.milestones : [];
    const nowMs = typeof ctx.nowMs === "number" ? ctx.nowMs : Date.now();

    // 1. Current stage/milestone line
    let stageEntry = milestones.find(item => item && item.stage && item.stage.status === "active");
    if (!stageEntry) {
      stageEntry = milestones.find(item => item && item.stage && item.stage.status === "planned");
    }
    const allStagesDone = milestones.length > 0 && milestones.every(
      item => item && item.stage && item.stage.status === "completed"
    );
    if (!stageEntry && allStagesDone) {
      stageEntry = milestones[milestones.length - 1];
    }

    let stageLine = "";
    if (stageEntry && stageEntry.stage && stageEntry.stage.title) {
      const cleanTitle = cleanMarkdownFragment(stageEntry.stage.title);
      const c = stageEntry.counts || {};
      const effTotal = typeof c.effective_total === "number" ? c.effective_total : (c.total || 0);
      const done = typeof c.done === "number" ? c.done : 0;
      stageLine = effTotal > 0
        ? tr("topo.ceo.stageProgress", { title: cleanTitle, done, total: effTotal })
        : tr("topo.ceo.stage", { title: cleanTitle });
    }

    // 2. Live coordination phase from active workers & tasks
    const otherActive = allMembers.filter(
      other => other && other.name !== member.name && normalizeRoleInfo(other).key !== "ceo" && isMemberActive(other, nowMs)
    );
    const workingWorkers = [];
    const idleWorkers = [];
    const blockedWorkers = [];
    for (const w of otherActive) {
      const st = resolveMemberStatus(w, nowMs);
      if (st.state === "working" || st.state === "active" || st.state === "starting" || st.state === "sending" || st.state === "running") {
        workingWorkers.push(w);
      } else if (st.state === "blocked" || st.state === "failed" || st.state === "needs_human") {
        blockedWorkers.push(w);
      } else if (st.state === "idle" || st.state === "done") {
        idleWorkers.push(w);
      }
    }

    const attentionTasks = nodes.filter(
      n => n && (["needs_human", "blocked", "failed"].includes(n.status) || n.blocked_by_dependencies)
    );
    const verifyingTasks = nodes.filter(n => n && n.status === "verifying");
    const runningTasks = nodes.filter(n => n && n.status === "running");
    const readyTasks = nodes.filter(n => n && n.status === "ready");
    const nonCancelledTasks = nodes.filter(n => n && n.status !== "cancelled");
    const allTasksDone = nonCancelledTasks.length > 0 && nonCancelledTasks.every(n => n.status === "done");

    let phaseLine = "";
    const attentionCount = Math.max(attentionTasks.length, blockedWorkers.length);
    if (attentionCount > 0) {
      const detail = attentionTasks.length
        ? extractPromptSummary(attentionTasks[0].title, "")
        : extractPromptSummary(blockedWorkers[0].task || blockedWorkers[0].task_title, blockedWorkers[0].name);
      phaseLine = detail
        ? tr("topo.ceo.phaseAttention", { count: attentionCount, detail })
        : tr("topo.ceo.phaseAttentionOnly", { count: attentionCount });
    } else if (verifyingTasks.length > 0 && idleWorkers.length > 0) {
      phaseLine = tr("topo.ceo.phaseVerifying", {
        verifying: verifyingTasks.length,
        idle: idleWorkers.length
      });
    } else if (verifyingTasks.length > 0) {
      phaseLine = tr("topo.ceo.phaseVerifyingOnly", { count: verifyingTasks.length });
    } else if (workingWorkers.length > 0) {
      const snippets = workingWorkers
        .slice(0, 2)
        .map(w => clipDisplayText(extractPromptSummary(w.task || w.task_title, w.name), 16))
        .filter(Boolean);
      phaseLine = snippets.length
        ? tr("topo.ceo.phaseOrchestrating", { working: workingWorkers.length, detail: snippets.join(" / ") })
        : tr("topo.ceo.phaseOrchestratingOnly", { working: workingWorkers.length });
    } else if (idleWorkers.length > 0) {
      phaseLine = tr("topo.ceo.phaseCloseout", { count: idleWorkers.length });
    } else if (runningTasks.length > 0) {
      const firstRunning = extractPromptSummary(runningTasks[0].title, "");
      phaseLine = firstRunning
        ? tr("topo.ceo.phaseOrchestrating", { working: runningTasks.length, detail: clipDisplayText(firstRunning, 22) })
        : tr("topo.ceo.phaseOrchestratingOnly", { working: runningTasks.length });
    } else if (readyTasks.length > 0) {
      phaseLine = tr("topo.ceo.phaseDispatching", { count: readyTasks.length });
    } else if (allStagesDone || allTasksDone) {
      phaseLine = tr("topo.ceo.phaseDone");
    } else {
      const ceoStatus = resolveMemberStatus(member, nowMs);
      const rawTask = member.task || member.task_title || "";
      const cleanedCeoTask = extractPromptSummary(rawTask, member.name);
      if (cleanedCeoTask && !isGenericCeoBootstrap(rawTask)) {
        phaseLine = cleanedCeoTask;
      } else if (ceoStatus.state === "working" || ceoStatus.state === "active" || ceoStatus.state === "starting") {
        phaseLine = tr("topo.ceo.phasePlanning");
      } else {
        phaseLine = tr("topo.ceo.phaseStandby");
      }
    }

    if (stageLine && phaseLine) {
      return { lines: [stageLine, phaseLine], fullText: stageLine + " · " + phaseLine };
    }
    const single = stageLine || phaseLine || tr("topo.unlinkedTask");
    return { lines: [single], fullText: single };
  }

  function buildMemberTaskOverview(member, context, tr) {
    if (!member) return { lines: [tr("topo.unlinkedTask")], fullText: tr("topo.unlinkedTask") };
    const roleKey = normalizeRoleInfo(member).key;
    if (roleKey === "ceo") {
      return buildCeoStageSummary(member, context, tr);
    }
    const rawTitle = String(member.task_title || "").trim();
    const cleanedTitle = extractPromptSummary(rawTitle, member.name);
    const cleanedTask = extractPromptSummary(member.task, member.name);
    const titleHadNamePrefix = Boolean(
      member.name && rawTitle && stripMemberNamePrefix(rawTitle, member.name) !== rawTitle
    );
    let chosen = "";
    if (cleanedTitle && cleanedTask) {
      // Auto-generated task titles carry the member-name prefix or truncate the prompt; prefer the fuller prompt summary.
      const titleHead = cleanedTitle.slice(0, 20);
      chosen = (titleHadNamePrefix || cleanedTask.startsWith(titleHead)) ? cleanedTask : cleanedTitle;
    } else {
      chosen = cleanedTask || cleanedTitle;
    }
    const finalText = chosen || tr("topo.unlinkedTask");
    return { lines: [finalText], fullText: finalText };
  }

  function charDisplayUnits(ch) {
    const code = ch.charCodeAt(0);
    if (
      (code >= 0x1100 && code <= 0x115f) ||
      (code >= 0x2e80 && code <= 0xa4cf) ||
      (code >= 0xac00 && code <= 0xd7a3) ||
      (code >= 0xf900 && code <= 0xfaff) ||
      (code >= 0xfe10 && code <= 0xfe6f) ||
      (code >= 0xff00 && code <= 0xff60) ||
      (code >= 0xffe0 && code <= 0xffe6)
    ) {
      return 1.85;
    }
    return 1;
  }

  function clipDisplayText(text, maxUnits) {
    const str = String(text || "");
    let units = 0;
    let out = "";
    for (const ch of str) {
      const w = charDisplayUnits(ch);
      if (units + w > maxUnits) {
        return out.trimEnd() + "\u2026";
      }
      units += w;
      out += ch;
    }
    return out;
  }

  function wrapTextLines(inputLines, maxUnitsPerLine, maxLines) {
    const paragraphs = Array.isArray(inputLines) ? inputLines : [String(inputLines || "")];
    const result = [];
    for (let pIdx = 0; pIdx < paragraphs.length; pIdx++) {
      const text = String(paragraphs[pIdx] || "").trim();
      if (!text) continue;
      let cursor = 0;
      const chars = Array.from(text);
      while (cursor < chars.length && result.length < maxLines) {
        const isLastLine = result.length === maxLines - 1;
        let units = 0;
        let end = cursor;
        let lastSpace = -1;
        while (end < chars.length) {
          const ch = chars[end];
          const w = charDisplayUnits(ch);
          const budget = isLastLine ? maxUnitsPerLine - 1.5 : maxUnitsPerLine;
          if (units + w > budget) break;
          units += w;
          if (ch === " ") lastSpace = end;
          end++;
        }
        if (end >= chars.length) {
          const segment = chars.slice(cursor, end).join("").trim();
          if (segment) result.push(segment);
          cursor = end;
        } else if (isLastLine) {
          let cut = end;
          if (cut <= cursor) cut = Math.min(cursor + 1, chars.length);
          const segment = chars.slice(cursor, cut).join("").trimEnd();
          result.push(segment + "\u2026");
          cursor = chars.length;
        } else {
          let cut = end;
          if (lastSpace > cursor && end - lastSpace <= 12) {
            cut = lastSpace;
          }
          if (cut <= cursor) cut = Math.min(cursor + 1, chars.length);
          const segment = chars.slice(cursor, cut).join("").trim();
          if (segment) result.push(segment);
          cursor = cut;
          while (cursor < chars.length && chars[cursor] === " ") cursor++;
        }
      }
      if (result.length >= maxLines) {
        // If there are remaining paragraphs after reaching maxLines, mark truncation on last line.
        const hasMoreParagraphs = paragraphs.slice(pIdx + 1).some(p => String(p || "").trim());
        if (hasMoreParagraphs && result.length && !result[result.length - 1].endsWith("\u2026")) {
          result[result.length - 1] = clipDisplayText(result[result.length - 1], maxUnitsPerLine - 1.5);
        }
        break;
      }
    }
    return result;
  }

  function renderListView(layout, tr, labelOfStatus, onSelectMember, overviewContext) {
    const wrap = domEl("div", "topo-list-wrap");
    if (!layout.nodes.length) {
      wrap.append(domEl("p", "empty", tr("topo.empty")));
      return wrap;
    }
    const ul = domEl("ul", "topo-list");
    for (const nodeItem of layout.nodes) {
      const m = nodeItem.member;
      const li = domEl(
        "li",
        "topo-list-item role-card role-" + nodeItem.roleKey +
          " topo-tone-" + nodeItem.statusTone +
          (nodeItem.alertKind ? " topo-has-alert" : "")
      );
      li.setAttribute("data-role", nodeItem.roleKey);
      if (nodeItem.alertKind) {
        li.setAttribute("data-alert-kind", nodeItem.alertKind);
      }

      const header = domEl("div", "topo-list-head");
      const left = domEl("div", "topo-list-id");
      left.append(domEl("span", "role-badge role-" + nodeItem.roleKey, nodeItem.roleLabel));
      const nameBtn = domEl("button", "link topo-list-name role-name role-" + nodeItem.roleKey, m.name);
      nameBtn.type = "button";
      nameBtn.addEventListener("click", () => {
        if (typeof onSelectMember === "function") onSelectMember(m);
      });
      left.append(nameBtn);
      const statusText = typeof labelOfStatus === "function"
        ? labelOfStatus(nodeItem.statusKey)
        : nodeItem.statusKey;
      const tag = domEl(
        "span",
        "tag " + nodeItem.statusTone + (nodeItem.alertKind ? " attention-pulse" : ""),
        statusText
      );
      header.append(left, tag);

      const taskOverview = buildMemberTaskOverview(m, overviewContext, tr);
      const meta = domEl("div", "topo-list-meta");
      meta.append(
        domEl("code", "topo-list-config", buildConfigPillText(m, tr)),
        domEl("span", "topo-list-task", taskOverview.fullText)
      );

      const alertBanner = nodeItem.alertKind
        ? domEl("div", "topo-list-alert topo-alert-" + nodeItem.statusTone, alertMessageFor(nodeItem.alertKind, tr))
        : null;

      const spawnedBy = layout.edges.filter(e => e.kind === "spawn" && e.target === m.name).map(e => e.source);
      const spawns = layout.edges.filter(e => e.kind === "spawn" && e.source === m.name).map(e => e.target);
      const depsIn = layout.edges.filter(e => e.kind === "dependency" && e.target === m.name).map(e => e.source);
      const depsOut = layout.edges.filter(e => e.kind === "dependency" && e.source === m.name).map(e => e.target);

      const rels = domEl("div", "topo-list-rels");
      const addRel = (labelText, names) => {
        if (!names.length) return;
        rels.append(domEl("span", "topo-rel-chip", labelText + ": " + names.join(", ")));
      };
      addRel(tr("topo.list.spawnedBy"), spawnedBy);
      addRel(tr("topo.list.spawns"), spawns);
      addRel(tr("topo.list.dependsOn"), depsIn);
      addRel(tr("topo.list.blocks"), depsOut);
      if (!rels.childElementCount) {
        rels.append(domEl("span", "muted", tr("topo.list.noLinks")));
      }

      if (alertBanner) {
        li.append(header, alertBanner, meta, rels);
      } else {
        li.append(header, meta, rels);
      }
      ul.append(li);
    }
    wrap.append(ul);
    return wrap;
  }

  function render(opts) {
    const options = opts && typeof opts === "object" ? opts : {};
    const members = Array.isArray(options.members) ? options.members : [];
    const graph = options.graph || { nodes: [] };
    const milestones = Array.isArray(options.milestones) ? options.milestones : [];
    const tr = makeTranslator(options.translate);
    const labelOfStatus = typeof options.labelOf === "function" ? options.labelOf : (s => s || "");
    const onSelectMember = typeof options.onSelectMember === "function" ? options.onSelectMember : null;
    const onOpenMembers = typeof options.onOpenMembers === "function" ? options.onOpenMembers : null;
    const state = options.state && typeof options.state === "object" ? options.state : defaultState;

    if (typeof state.activeOnly !== "boolean") state.activeOnly = true;
    if (state.viewMode !== "graph" && state.viewMode !== "list") state.viewMode = "graph";
    if (typeof state.scale !== "number" || !Number.isFinite(state.scale)) state.scale = 1;
    if (typeof state.panX !== "number" || !Number.isFinite(state.panX)) state.panX = 0;
    if (typeof state.panY !== "number" || !Number.isFinite(state.panY)) state.panY = 0;

    const cardEl = domEl("section", "card topo-card");
    const head = domEl("div", "card-head topo-head");
    const titleGroup = domEl("div", "topo-title-group");
    const titleNode = domEl("h2", "", tr("topo.title"));
    const statsPill = domEl("span", "topo-stats-pill", "");
    const fallbackNote = domEl("span", "topo-fallback-pill", tr("topo.fallbackAll"));
    fallbackNote.hidden = true;
    titleGroup.append(titleNode, statsPill, fallbackNote);

    const controls = domEl("div", "topo-controls");

    const filterBtn = domEl("button", "ghost topo-btn", "");
    filterBtn.type = "button";

    const zoomGroup = domEl("div", "topo-zoom-group");
    const zoomOutBtn = domEl("button", "ghost topo-icon-btn", "−");
    zoomOutBtn.type = "button";
    zoomOutBtn.setAttribute("aria-label", tr("topo.zoom.out"));
    zoomOutBtn.title = tr("topo.zoom.out");

    const zoomReadout = domEl("span", "topo-zoom-pct", Math.round(state.scale * 100) + "%");

    const zoomInBtn = domEl("button", "ghost topo-icon-btn", "+");
    zoomInBtn.type = "button";
    zoomInBtn.setAttribute("aria-label", tr("topo.zoom.in"));
    zoomInBtn.title = tr("topo.zoom.in");

    const fitBtn = domEl("button", "ghost topo-btn", tr("topo.zoom.fit"));
    fitBtn.type = "button";

    zoomGroup.append(zoomOutBtn, zoomReadout, zoomInBtn, fitBtn);

    const viewBtn = domEl("button", "ghost topo-btn", "");
    viewBtn.type = "button";

    controls.append(filterBtn, zoomGroup, viewBtn);
    if (onOpenMembers) {
      const membersBtn = domEl("button", "ghost topo-nav-btn", tr("topo.action.viewMembers"));
      membersBtn.type = "button";
      membersBtn.addEventListener("click", () => onOpenMembers());
      controls.append(membersBtn);
    }
    head.append(titleGroup, controls);

    const bodySlot = domEl("div", "topo-body");

    const legend = domEl("div", "topo-legend");
    const addLegendItem = (cls, text) => {
      const item = domEl("span", "topo-legend-item");
      item.append(domEl("span", "topo-legend-swatch " + cls), domEl("span", "", text));
      legend.append(item);
    };
    addLegendItem("swatch-spawn", tr("topo.legend.spawn"));
    addLegendItem("swatch-spawn-bridged", tr("topo.legend.spawnBridged"));
    addLegendItem("swatch-dep-ok", tr("topo.legend.depSatisfied"));
    addLegendItem("swatch-dep-wait", tr("topo.legend.depWaiting"));
    addLegendItem("swatch-working", tr("topo.legend.working"));
    addLegendItem("swatch-attention", tr("topo.legend.attention"));

    cardEl.append(head, bodySlot, legend);

    let stageEl = null;

    function applyTransform() {
      state.scale = Math.min(2.0, Math.max(0.45, Math.round(state.scale * 100) / 100));
      zoomReadout.textContent = Math.round(state.scale * 100) + "%";
      if (stageEl) {
        stageEl.setAttribute(
          "transform",
          "translate(" + state.panX.toFixed(1) + " " + state.panY.toFixed(1) + ") scale(" + state.scale.toFixed(2) + ")"
        );
      }
    }

    function resetFit() {
      state.scale = 1;
      state.panX = 0;
      state.panY = 0;
      state.userTransformed = false;
      applyTransform();
    }

    function draw() {
      const layout = computeLayout(members, graph, {
        activeOnly: state.activeOnly,
        fallbackAllIfEmpty: true
      });
      statsPill.textContent = tr("topo.stats", {
        active: layout.activeCount,
        total: layout.totalCount
      });
      fallbackNote.hidden = !layout.showingFallbackAll;

      filterBtn.textContent = state.activeOnly
        ? tr("topo.filter.activeOnly")
        : tr("topo.filter.allMembers");
      filterBtn.setAttribute("aria-pressed", state.activeOnly ? "true" : "false");

      viewBtn.textContent = state.viewMode === "graph"
        ? tr("topo.view.list")
        : tr("topo.view.graph");
      zoomGroup.hidden = state.viewMode !== "graph";

      bodySlot.replaceChildren();
      stageEl = null;

      if (!layout.nodes.length) {
        const emptyBox = domEl("div", "empty-state");
        if (state.activeOnly && layout.totalCount > 0) {
          const showAllBtn = domEl("button", "ghost topo-btn topo-empty-action", tr("topo.action.showHistory"));
          showAllBtn.type = "button";
          showAllBtn.addEventListener("click", () => {
            state.activeOnly = false;
            draw();
          });
          emptyBox.append(
            domEl("span", "empty-state-mark", "—"),
            domEl("p", "", tr("topo.emptyActive")),
            showAllBtn
          );
        } else {
          emptyBox.append(domEl("span", "empty-state-mark", "—"), domEl("p", "", tr("topo.empty")));
        }
        bodySlot.append(emptyBox);
        return;
      }

      const overviewContext = {
        members,
        nodes: Array.isArray(graph.nodes) ? graph.nodes : [],
        milestones,
        nowMs: Date.now()
      };
      if (state.viewMode === "list") {
        bodySlot.append(renderListView(layout, tr, labelOfStatus, onSelectMember, overviewContext));
        return;
      }

      const viewport = domEl("div", "topo-viewport");
      const svg = svgEl("svg", {
        class: "topo-svg",
        viewBox: layout.viewBox,
        role: "img",
        "aria-label": tr("topo.svgAria")
      });

      const defs = svgEl("defs");
      defs.appendChild(buildMarker("topo-arrow-spawn", "topo-marker-spawn"));
      defs.appendChild(buildMarker("topo-arrow-dep-ok", "topo-marker-dep-ok"));
      defs.appendChild(buildMarker("topo-arrow-dep-wait", "topo-marker-dep-wait"));
      svg.appendChild(defs);

      const stage = svgEl("g", { class: "topo-stage" });
      stageEl = stage;
      const edgesGroup = svgEl("g", { class: "topo-edges" });
      const nodesGroup = svgEl("g", { class: "topo-nodes" });

      // Neighbor index for hover/focus highlighting
      const neighbors = new Map();
      const incidentEdges = new Map();
      for (const n of layout.nodes) {
        neighbors.set(n.name, new Set([n.name]));
        incidentEdges.set(n.name, new Set());
      }
      const edgeElements = new Map();
      for (const edge of layout.edges) {
        neighbors.get(edge.source)?.add(edge.target);
        neighbors.get(edge.target)?.add(edge.source);
        incidentEdges.get(edge.source)?.add(edge.id);
        incidentEdges.get(edge.target)?.add(edge.id);

        const edgeCls = edge.kind === "spawn"
          ? ("topo-edge topo-edge-spawn" + (edge.bridged ? " topo-edge-spawn-bridged" : ""))
          : edge.satisfied
            ? "topo-edge topo-edge-dep topo-edge-dep-ok"
            : "topo-edge topo-edge-dep topo-edge-dep-wait";
        const markerUrl = edge.kind === "spawn"
          ? "url(#topo-arrow-spawn)"
          : edge.satisfied
            ? "url(#topo-arrow-dep-ok)"
            : "url(#topo-arrow-dep-wait)";
        const pathAttrs = {
          d: edge.path,
          class: edgeCls,
          "marker-end": markerUrl,
          "data-edge": edge.id
        };
        if (edge.bridged) {
          pathAttrs["data-bridged"] = "true";
        }
        const pathNode = svgEl("path", pathAttrs);
        edgesGroup.appendChild(pathNode);
        edgeElements.set(edge.id, pathNode);
      }

      const nodeElements = new Map();

      function setFocusHighlight(memberName) {
        if (!memberName) {
          svg.classList.remove("topo-focus-active");
          nodeElements.forEach(elNode => elNode.classList.remove("topo-focused"));
          edgeElements.forEach(elEdge => elEdge.classList.remove("topo-focused"));
          return;
        }
        svg.classList.add("topo-focus-active");
        const activeNodes = neighbors.get(memberName) || new Set([memberName]);
        const activeEdges = incidentEdges.get(memberName) || new Set();
        nodeElements.forEach((elNode, name) => {
          elNode.classList.toggle("topo-focused", activeNodes.has(name));
        });
        edgeElements.forEach((elEdge, id) => {
          elEdge.classList.toggle("topo-focused", activeEdges.has(id));
        });
      }

      let dragMoved = false;

      for (const nodeItem of layout.nodes) {
        const m = nodeItem.member;
        const statusText = labelOfStatus(nodeItem.statusKey) || nodeItem.statusKey;
        const alertText = nodeItem.alertKind ? alertMessageFor(nodeItem.alertKind, tr) : "";
        const g = svgEl("g", {
          class: "topo-node topo-role-" + nodeItem.roleKey +
            " topo-tone-" + nodeItem.statusTone +
            (nodeItem.alertKind ? " topo-has-alert" : "") +
            (state.selectedName === m.name ? " topo-selected" : ""),
          transform: "translate(" + nodeItem.x + " " + nodeItem.y + ")",
          tabindex: "0",
          role: "button",
          "aria-label": nodeItem.roleLabel + " " + m.name + " · " + statusText +
            (alertText ? " · " + alertText : ""),
          "data-member": m.name,
          "data-role": nodeItem.roleKey,
          "data-alert-kind": nodeItem.alertKind || null
        });

        // Card background
        g.appendChild(svgEl("rect", {
          class: "topo-node-bg",
          x: 0,
          y: 0,
          width: nodeItem.w,
          height: nodeItem.h,
          rx: 10,
          ry: 10
        }));

        // Left status accent stripe
        g.appendChild(svgEl("rect", {
          class: "topo-node-stripe",
          x: 1,
          y: 10,
          width: 4,
          height: nodeItem.h - 20,
          rx: 2
        }));

        // Top row: status dot (+ pulse ring), role badge, member name, status text
        if (nodeItem.pulse) {
          g.appendChild(svgEl("circle", {
            class: "topo-pulse-ring",
            cx: 18,
            cy: 21,
            r: 5
          }));
        }
        g.appendChild(svgEl("circle", {
          class: "topo-status-dot",
          cx: 18,
          cy: 21,
          r: 4
        }));

        const badgeW = Math.max(36, nodeItem.roleLabel.length * 7.2 + 12);
        g.appendChild(svgEl("rect", {
          class: "topo-role-pill topo-role-" + nodeItem.roleKey,
          x: 28,
          y: 12,
          width: badgeW,
          height: 18,
          rx: 4
        }));
        g.appendChild(svgEl("text", {
          class: "topo-role-text topo-role-" + nodeItem.roleKey,
          x: 28 + badgeW / 2,
          y: 24.5,
          "text-anchor": "middle"
        }, nodeItem.roleLabel));

        g.appendChild(svgEl("text", {
          class: "topo-member-name topo-role-" + nodeItem.roleKey,
          x: 28 + badgeW + 7,
          y: 25
        }, clipText(m.name, 15)));

        g.appendChild(svgEl("text", {
          class: "topo-status-text",
          x: nodeItem.w - 11,
          y: 25,
          "text-anchor": "end"
        }, clipText(statusText, 10)));

        // Middle row: compact config pill (kind · configured_model · reasoning_effort)
        g.appendChild(svgEl("rect", {
          class: "topo-config-bg",
          x: 14,
          y: 36,
          width: nodeItem.w - 28,
          height: 22,
          rx: 6
        }));
        const configPillFull = buildConfigPillText(m, tr);
        const configTextEl = svgEl("text", {
          class: "topo-config-text",
          x: 21,
          y: 50.5
        }, clipText(configPillFull, 34));
        configTextEl.appendChild(svgEl("title", {}, configPillFull));
        g.appendChild(configTextEl);

        // Bottom area: compact multi-line task/stage overview (smaller font, no member name repeat)
        const hasAlert = Boolean(nodeItem.alertKind && alertText);
        const taskOverview = buildMemberTaskOverview(m, overviewContext, tr);
        const maxLines = hasAlert ? 2 : 3;
        const wrappedLines = wrapTextLines(taskOverview.lines, 42, maxLines);
        const taskStatusText = m.task_status ? (labelOfStatus(m.task_status) || m.task_status) : "";

        const taskTextEl = svgEl("text", {
          class: "topo-task-text" + (nodeItem.roleKey === "ceo" ? " topo-task-ceo" : ""),
          x: 15,
          y: 72
        });
        wrappedLines.forEach((lineText, idx) => {
          const tspan = svgEl("tspan", {
            x: 15,
            dy: idx === 0 ? 0 : 14
          }, lineText);
          if (nodeItem.roleKey === "ceo" && idx === 0 && taskOverview.lines.length > 1) {
            tspan.setAttribute("class", "topo-ceo-stage-line");
          }
          taskTextEl.appendChild(tspan);
        });
        taskTextEl.appendChild(svgEl("title", {}, taskOverview.fullText));
        g.appendChild(taskTextEl);

        if (taskStatusText && !hasAlert) {
          g.appendChild(svgEl("text", {
            class: "topo-task-status",
            x: nodeItem.w - 12,
            y: nodeItem.h - 10,
            "text-anchor": "end"
          }, clipText(taskStatusText, 12)));
        }

        // Alert hint bar for attention / failure states (zero overlap with config/task rows)
        if (hasAlert) {
          g.appendChild(svgEl("rect", {
            class: "topo-alert-pill topo-alert-" + nodeItem.statusTone,
            x: 14,
            y: 104,
            width: nodeItem.w - 28,
            height: 24,
            rx: 5
          }));
          g.appendChild(svgEl("text", {
            class: "topo-alert-text topo-alert-" + nodeItem.statusTone,
            x: 22,
            y: 119.5
          }, clipText(alertText, 42)));
        }

        const activate = () => {
          state.selectedName = m.name;
          nodeElements.forEach((elNode, name) => {
            elNode.classList.toggle("topo-selected", name === m.name);
          });
          if (onSelectMember) onSelectMember(m);
        };

        g.addEventListener("mouseenter", () => setFocusHighlight(m.name));
        g.addEventListener("mouseleave", () => setFocusHighlight(null));
        g.addEventListener("focus", () => setFocusHighlight(m.name));
        g.addEventListener("blur", () => setFocusHighlight(null));
        g.addEventListener("click", ev => {
          if (dragMoved) return;
          ev.stopPropagation();
          activate();
        });
        g.addEventListener("keydown", ev => {
          if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            activate();
          }
        });

        nodesGroup.appendChild(g);
        nodeElements.set(m.name, g);
      }

      stage.appendChild(edgesGroup);
      stage.appendChild(nodesGroup);
      svg.appendChild(stage);
      viewport.appendChild(svg);

      // Drag-to-pan on viewport
      let dragging = false;
      let startClientX = 0;
      let startClientY = 0;
      let originPanX = 0;
      let originPanY = 0;

      viewport.addEventListener("pointerdown", ev => {
        if (ev.button !== 0) return;
        dragging = true;
        dragMoved = false;
        startClientX = ev.clientX;
        startClientY = ev.clientY;
        originPanX = state.panX;
        originPanY = state.panY;
        viewport.classList.add("topo-dragging");
      });

      viewport.addEventListener("pointermove", ev => {
        if (!dragging) return;
        const dx = ev.clientX - startClientX;
        const dy = ev.clientY - startClientY;
        if (Math.abs(dx) > 4 || Math.abs(dy) > 4) dragMoved = true;
        if (!dragMoved) return;
        const rect = svg.getBoundingClientRect();
        const unitX = rect.width > 0 ? layout.width / rect.width : 1;
        const unitY = rect.height > 0 ? layout.height / rect.height : 1;
        state.panX = originPanX + dx * unitX;
        state.panY = originPanY + dy * unitY;
        state.userTransformed = true;
        applyTransform();
      });

      const stopDrag = () => {
        if (!dragging) return;
        dragging = false;
        viewport.classList.remove("topo-dragging");
        setTimeout(() => { dragMoved = false; }, 0);
      };
      viewport.addEventListener("pointerup", stopDrag);
      viewport.addEventListener("pointerleave", stopDrag);
      viewport.addEventListener("pointercancel", stopDrag);

      // Wheel zoom
      viewport.addEventListener("wheel", ev => {
        ev.preventDefault();
        const factor = ev.deltaY < 0 ? 1.1 : 0.9;
        state.scale = state.scale * factor;
        state.userTransformed = true;
        applyTransform();
      }, { passive: false });

      bodySlot.append(viewport);
      applyTransform();
    }

    filterBtn.addEventListener("click", () => {
      state.activeOnly = !state.activeOnly;
      draw();
    });
    zoomInBtn.addEventListener("click", () => {
      state.scale = state.scale + 0.15;
      state.userTransformed = true;
      applyTransform();
    });
    zoomOutBtn.addEventListener("click", () => {
      state.scale = state.scale - 0.15;
      state.userTransformed = true;
      applyTransform();
    });
    fitBtn.addEventListener("click", () => {
      resetFit();
    });
    viewBtn.addEventListener("click", () => {
      state.viewMode = state.viewMode === "graph" ? "list" : "graph";
      draw();
    });

    draw();
    return cardEl;
  }

  const api = {
    computeLayout,
    render,
    isMemberActive,
    resolveMemberStatus,
    buildConfigPillText,
    extractPromptSummary,
    buildMemberTaskOverview,
    wrapTextLines
  };
  if (typeof root !== "undefined" && root) {
    root.teamTopology = api;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
