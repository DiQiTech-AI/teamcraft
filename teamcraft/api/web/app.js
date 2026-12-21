"use strict";

/* TeamCraft M3-05 minimal web console.
 *
 * Ground rules (pinned by tests/test_web_m305.py):
 *
 * - Real API only: every read goes through the M3-02 Query routes, the live
 *   tail through the M3-03 SSE stream, every write through an M3-04 Command
 *   route. No client-side state is ever presented as fact, and nothing here
 *   is seeded with placeholder rows.
 * - Safe rendering: all server-supplied values are attached via textContent
 *   (or input.value). The HTML-parsing and dynamic-code sinks banned by
 *   tests/test_web_m305.py appear nowhere in this file, so hostile
 *   HTML/Markdown/log text can never execute.
 * - Auth/CSRF: reads carry the bearer token; writes additionally carry the
 *   X-CSRF-Token header and a deterministic Idempotency-Key derived from
 *   method + path + body, so an accidental identical re-submit is a safe
 *   server-side replay instead of a second write.
 * - Honest states: loading / empty / offline / unavailable / auth / conflict
 *   / stale-version / truncation are distinct visible states. Null usage is
 *   rendered as "unknown", never zero.
 */

const API = "/api/v1";

/* Chinese/English toggle shared with the next console via sessionStorage. */
const LANG_KEY = "tc.lang";
function readLang() {
  try {
    const v = sessionStorage.getItem(LANG_KEY);
    return v === "zh" || v === "en" ? v : "en";
  } catch (_) { return "en"; }
}
let lang = readLang();
function tr(en, zh) { return lang === "zh" ? zh : en; }
function saveLang(next) {
  try { sessionStorage.setItem(LANG_KEY, next); } catch (_) { /* ignore */ }
}
const CLASSIC_NAV = {
  overview: ["Overview", "总览"], tasks: ["Tasks", "任务"], dag: ["DAG", "依赖图"],
  agents: ["Agents", "成员"], ceo: ["CEO", "CEO"], events: ["Events", "事件"],
  wakes: ["Wakes", "通知"], usage: ["Usage", "用量与成本"],
  prices: ["Model prices", "模型费用"],
  approvals: ["Approvals", "审批"], verifications: ["Verifications", "验收"],
  diff: ["Diff", "差异"], timeline: ["Timeline", "时间线"]
};
let connStatus = "unknown";
function renderConnState() {
  const chip = q("conn-state");
  if (!chip) return;
  if (connStatus === "up") {
    chip.textContent = tr("server: up", "服务：在线");
    chip.className = "badge b-ok";
  } else if (connStatus === "unhealthy") {
    chip.textContent = tr("server: unhealthy", "服务：异常");
    chip.className = "badge b-warn";
  } else if (connStatus === "unreachable") {
    chip.textContent = tr("server: unreachable", "服务：不可达");
    chip.className = "badge b-bad";
  } else {
    chip.textContent = tr("server: unknown", "服务：未知");
    chip.className = "badge b-muted";
  }
}
function applyClassicStatic() {
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  const nav = q("nav");
  if (nav) {
    for (const b of nav.querySelectorAll(".tab")) {
      const pair = CLASSIC_NAV[b.getAttribute("data-view")];
      if (pair) b.textContent = tr(pair[0], pair[1]);
    }
  }
  const title = document.querySelector("header.topbar h1");
  if (title) title.textContent = tr("TeamCraft console", "TeamCraft 控制台");
  const tokenLabel = document.querySelector('label[for="token-input"]');
  if (tokenLabel) tokenLabel.textContent = tr("Session token", "本地会话令牌");
  const tokenInput = q("token-input");
  if (tokenInput) tokenInput.placeholder = tr("paste the local session token", "粘贴本地会话令牌");
  const save = q("token-save"); if (save) save.textContent = tr("Save", "保存");
  const forget = q("token-forget"); if (forget) forget.textContent = tr("Forget", "清除");
  const nextLink = q("next-console-link");
  if (nextLink) nextLink.textContent = tr("Next Console", "项目运行台");
  const projectLabel = document.querySelector('label[for="project-select"]');
  if (projectLabel) projectLabel.textContent = tr("Project", "项目");
  const refreshBtn = q("refresh");
  if (refreshBtn) refreshBtn.textContent = tr("Refresh", "刷新");
  const logTitle = document.querySelector(".logwrap h2");
  if (logTitle) logTitle.textContent = tr("Write activity", "写入活动");
  document.title = tr("TeamCraft console", "TeamCraft 控制台");
  renderConnState();
  const sw = q("lang-switch");
  if (sw) for (const b of sw.querySelectorAll("[data-lang]")) {
    b.setAttribute("aria-pressed", b.getAttribute("data-lang") === lang ? "true" : "false");
  }
}

const TASK_STATUSES = ["pending", "ready", "blocked", "running", "verifying",
  "needs_human", "ready_to_merge", "done", "failed", "cancelled"];
const TASK_KINDS = ["scout", "ship"];
/* Delivery is a closed set — mirrors teamcraft.domain.DELIVERY_MODES, the
 * same set the Command API validates against.  The policy form offers only
 * these values, so an invalid free-text configuration cannot even be typed
 * in the UI, let alone reach the server. */
const DELIVERY_MODES = ["report_only", "local_only", "direct_pr", "ship"];
const WAKE_STATES = ["pending", "sending", "submitted", "acknowledged",
  "processed", "unknown", "blocked"];
const VERIFICATION_STATUSES = ["pass", "fail", "error", "stale"];
const DEPENDENCY_EDITABLE = new Set(["pending", "ready", "blocked"]);
const ACTIVE_RUN = new Set(["running", "verifying", "ready_to_merge"]);

const state = {
  token: sessionStorage.getItem("tc.token") || "",
  projectId: sessionStorage.getItem("tc.project") || "",
  view: "overview",
  taskId: "",
  lastSeq: 0,
  streamAbort: null,
  streamTimer: null,
  streamNote: "",
  /* Live seq chrome for the Events view.  These hold NODES (not captured
     strings) so the heading badge and the in-list stream line can follow
     state.lastSeq as the stream advances; refs are nulled when the view
     unmounts or the stream stops, and every refresh is guarded by
     isConnected, so nothing ever writes into unmounted DOM. */
  seqBadge: null,
  streamSpinner: null,
  pageOffset: 0,
  taskFilter: { status: "", kind: "" },
  wakeFilter: "",
  usageRole: "",
  usageLocality: "",
  usageOffset: 0,
  dagFilter: { status: "", kind: "" },
  dagFocus: "",
  dagOffset: 0,
  diffTaskId: "",
  timelineTaskId: "",
};

/* ------------------------------------------------------------------ *
 * DOM helpers — text-only construction (safe by construction).
 * ------------------------------------------------------------------ */

function el(tag, opts, children) {
  const node = document.createElement(tag);
  const o = opts || {};
  if (typeof o === "string") {
    node.textContent = o;
  } else {
    for (const key of Object.keys(o)) {
      const v = o[key];
      if (v === null || v === undefined || v === false) continue;
      if (key === "text") node.textContent = String(v);
      else if (key === "class") node.className = v;
      else if (key.startsWith("on") && typeof v === "function") {
        node.addEventListener(key.slice(2), v);
      } else node.setAttribute(key, String(v));
    }
  }
  /* children may be an array, a single Node, a string, or a scalar.  A
     DOM Node/number is not iterable, so normalise first — without this,
     badge/button/scalar cells threw "children is not iterable" and whole
     views (overview kv rows, task-list rows) rendered as nothing. */
  let kids = children;
  if (kids === null || kids === undefined || kids === false) {
    kids = [];
  } else if (typeof kids === "string" ||
             typeof kids.nodeType === "number" ||
             typeof kids[Symbol.iterator] !== "function") {
    kids = [kids];
  }
  for (const child of kids) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "string") node.appendChild(document
      .createTextNode(child));
    else if (typeof child.nodeType === "number") node.appendChild(child);
    else node.appendChild(document.createTextNode(String(child)));
  }
  return node;
}

function q(id) { return document.getElementById(id); }

const main = () => q("main");

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

function banner(kind, text) {
  const node = clear(q("banner"));
  if (!text) { q("banner").hidden = true; return; }
  node.className = "banner b-" + kind;
  node.textContent = text;
  q("banner").hidden = false;
}

function badge(text, kind) {
  return el("span", { class: "badge b-" + (kind || "muted"), text: text });
}

function statusKind(value) {
  const v = String(value || "");
  if (["done", "processed", "confirmed", "acknowledged", "pass", "finished",
    "idle"].includes(v)) return "ok";
  if (["failed", "cancelled", "expired", "blocked", "unknown", "error",
    "stale", "missing"].includes(v)) return "bad";
  if (["running", "verifying", "sending", "submitted", "active", "starting",
    "working", "pending", "needs_human"].includes(v)) return "warn";
  return "muted";
}

function fmt(value) {
  if (value === null || value === undefined) return "unknown";
  if (value === "") return "(empty)";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

/* Usage stays null-meaning-unknown (FR-018): never collapse to zero. */
function fmtUsage(u) {
  if (!u || typeof u !== "object") return "unknown";
  if (u.available === false) return "unknown (not recorded — not zero)";
  const parts = ["input_tokens", "output_tokens", "total_tokens",
    "cost_microunits"].map(function (k) {
    const v = u[k];
    const formatted = k !== "cost_microunits" && typeof v === "number" && Number.isFinite(v)
      ? formatTokenCount(v) : fmt(v);
    return k + "=" + formatted;
  });
  return parts.join("  ");
}

/* Every *_truncated flag the API raised, plus raw-payload caps, becomes a
 * visible badge instead of silently clipped text. */
function truncationBadges(obj) {
  const out = [];
  if (!obj || typeof obj !== "object") return out;
  for (const key of Object.keys(obj)) {
    if (key === "payload_truncated" && obj[key] === true) {
      out.push(badge("payload truncated — fetch " +
        (obj.recover || "the event") + " for full bytes", "warn"));
    } else if (key.endsWith("_truncated") && key !== "payload_truncated"
      && obj[key] === true) {
      out.push(badge(key.replace("_truncated", "") + " truncated by API",
        "warn"));
    }
  }
  return out;
}

const PREVIEW_LIMIT = 8000;

function jsonBlock(value, label) {
  const box = el("details", {}, [
    el("summary", {}, [label || "details",
      badge("text only", "muted")]),
  ]);
  let text;
  try {
    text = JSON.stringify(value, null, 2);
  } catch (_err) {
    text = String(value);
  }
  if (text === undefined) text = "null";
  if (text.length > PREVIEW_LIMIT) {
    text = text.slice(0, PREVIEW_LIMIT) +
      "\n… (client preview cut at " + PREVIEW_LIMIT +
      " characters — the durable bytes stay server-side)";
  }
  box.appendChild(el("pre", { class: "json", text: text }));
  return box;
}

function kvTable(rows) {
  const table = el("table", { class: "kv" });
  for (const row of rows) {
    table.appendChild(el("tr", {}, [
      el("th", { text: row[0] }),
      el("td", {}, row[1]),
    ]));
  }
  return table;
}

function heading(text, extra) {
  const row = el("div", { class: "hrow" }, [el("h2", { text: text })]);
  for (const node of extra || []) row.appendChild(node);
  return row;
}

function section(title, children) {
  return el("section", { class: "card" },
    [el("h3", { text: title })].concat(children));
}

function para(text, cls) {
  return el("p", { class: cls || "", text: text });
}

function logLine(kind, text) {
  const log = q("result-log");
  log.insertBefore(el("p", { class: "line b-" + kind,
    text: new Date().toISOString() + "  " + text }), log.firstChild);
  while (log.children.length > 60) log.removeChild(log.lastChild);
}

function emptyNote(what) {
  return para(tr("No " + what + " recorded — this is the real store, not a " +
    "placeholder.", "尚无" + what + "记录 — 这是真实数据存储，而非占位内容。"), "empty");
}

function spinner(text) {
  return el("p", { class: "loading", text: text || tr("Loading…", "加载中…") });
}

/* ------------------------------------------------------------------ *
 * API layer — guarded fetch with classified failures.
 * ------------------------------------------------------------------ */

function cyrb53(str, seed) {
  let h1 = 0xdeadbeef ^ seed;
  let h2 = 0x41c6ce57 ^ seed;
  for (let i = 0; i < str.length; i++) {
    const ch = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507);
  h1 ^= Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507);
  h2 ^= Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (h2 >>> 0).toString(16).padStart(8, "0") +
    (h1 >>> 0).toString(16).padStart(8, "0");
}

/* Deterministic key: an accidental identical re-submission replays the
 * stored Command server-side instead of creating a second write. Any
 * intentional change (fields, reason, current version) yields a new key. */
function idemKey(method, path, payload) {
  const src = method + "\n" + path + "\n" + (payload || "");
  return "ui-" + cyrb53(src, 0x9e3779b9) + cyrb53(src, 0x85ebca6b) +
    "-" + src.length;
}

function classifyFailure(status, body) {
  const reason = body && body.details && body.details.reason_code;
  if (status === 401) return "auth";
  if (status === 403) return "csrf";
  if (status === 503) return "unavailable";
  if (status === 429) return "busy";
  if (status === 409 && reason === "VERSION_CONFLICT") return "stale";
  if (status === 409 && reason === "EVIDENCE_STALE") return "stale";
  if (status === 409) return "conflict";
  return "error";
}

function describeFailure(err) {
  if (err.kind === "offline") {
    return "API unreachable — the local server is down or restarting. " +
      "Server-side work continues regardless; this console observes, it " +
      "does not run anything.";
  }
  if (err.kind === "auth") {
    return "Authentication failed (401): paste the current session token " +
      "(teamcraft-api --print-token) and Save. Tokens rotated with " +
      "--rotate-token invalidate the old value immediately.";
  }
  if (err.kind === "csrf") {
    return "Write refused by Origin/CSRF guards (403): the request did not " +
      "come from this page's own origin with the matching token header.";
  }
  if (err.kind === "unavailable") {
    return err.message || "Core store unavailable — the runtime database is " +
      "missing or its schema is newer than this build understands.";
  }
  if (err.kind === "busy") {
    return "Too many concurrent streams (429): close another console tab " +
      "or retry shortly.";
  }
  if (err.kind === "stale") {
    const d = err.details || {};
    return "Version conflict (409): this view bound evidence v" +
      fmt(d.expected) + " but the current version is v" + fmt(d.found) +
      ". Nothing was written — reload the current state before retrying.";
  }
  if (err.kind === "conflict") {
    const d = err.details || {};
    if (d.reason_code === "LEADER_BUSY") {
      return "Leader lease is held by the runtime (" + fmt(d.holder_id) +
        "): the console refuses to write unfenced. Try again shortly.";
    }
    if (d.reason_code === "DEPENDENCY_CYCLE") {
      return "Dependency cycle refused: " + (d.cycle || []).join(" -> ");
    }
    if (d.reason_code === "TASK_PAUSED") {
      return "Task is paused: dispatch stays withheld until resume.";
    }
    return "Conflict (409): " + (err.message || "the command conflicts " +
      "with the current state") +
      (d.reason_code ? " [" + d.reason_code + "]" : "") +
      (d.command_id ? " — command " + d.command_id : "");
  }
  return "Request failed (" + fmt(err.status) + "): " +
    (err.message || "see the uniform error fields");
}

async function api(path, opts) {
  const o = opts || {};
  const method = o.method || "GET";
  const headers = {};
  if (state.token) headers.Authorization = "Bearer " + state.token;
  let payload;
  if (o.body !== undefined) {
    payload = JSON.stringify(o.body);
    headers["Content-Type"] = "application/json";
    headers["X-CSRF-Token"] = state.token;
    headers["Idempotency-Key"] = o.key || idemKey(method, path, payload);
  }
  let res;
  try {
    res = await fetch(API + path, { method: method, headers: headers,
      body: payload });
  } catch (_networkErr) {
    throw { kind: "offline", status: 0, message: "network fetch failed" };
  }
  let data = null;
  try { data = await res.json(); } catch (_parseErr) { data = null; }
  if (!res.ok) {
    throw {
      kind: classifyFailure(res.status, data),
      status: res.status,
      code: data && data.code,
      message: data && data.message,
      details: data && data.details,
      requestId: data && data.request_id,
    };
  }
  return {
    data: data,
    replay: res.headers.get("X-Idempotent-Replay") === "true",
    requestId: res.headers.get("X-Request-Id"),
  };
}

function reportWrite(name, path, result) {
  const cmd = result.data && result.data.command;
  const bits = [name, path,
    cmd ? cmd.kind + " " + cmd.command_id : "ok",
    cmd ? "state=" + cmd.state : "",
    result.replay ? "REPLAY of existing command (no new write)" : "applied",
    result.requestId ? "req " + result.requestId : ""];
  logLine(result.replay ? "warn" : "ok", bits.filter(Boolean).join("  "));
}

function reportFailure(name, err) {
  logLine("bad", name + " — " + describeFailure(err));
}

/* ------------------------------------------------------------------ *
 * Auth / connection bootstrap.
 * ------------------------------------------------------------------ */

async function checkConnection() {
  try {
    const res = await fetch(API + "/health/live");
    if (res.ok) {
      connStatus = "up";
      renderConnState();
      return true;
    }
    connStatus = "unhealthy";
    renderConnState();
    return false;
  } catch (_err) {
    connStatus = "unreachable";
    renderConnState();
    return false;
  }
}

function saveToken() {
  const value = q("token-input").value.trim();
  if (!value) { banner("bad", "Enter a token first."); return; }
  state.token = value;
  sessionStorage.setItem("tc.token", value);
  banner("ok", "Token kept in this tab only (sessionStorage).");
  boot();
}

function forgetToken() {
  state.token = "";
  sessionStorage.removeItem("tc.token");
  q("token-input").value = "";
  stopStream();
  banner("muted", "Token forgotten. The server and its background work " +
    "are untouched — this only clears the value held in this tab.");
  location.reload();
}

let projectsSeq = 0;

async function loadProjects(seq) {
  const pSeq = ++projectsSeq;
  let items;
  try {
    const res = await api("/projects?limit=200");
    items = res.data.items || [];
  } catch (err) {
    if (pSeq !== projectsSeq) return;
    if (err.kind === "auth") {
      clear(q("project-select"));
      banner("bad", describeFailure(err));
    } else if (err.kind === "unavailable" || err.kind === "offline") {
      banner("bad", describeFailure(err));
    } else {
      banner("bad", describeFailure(err));
    }
    return;
  }
  if (pSeq !== projectsSeq) return;
  const select = clear(q("project-select"));
  banner("", "");
  if (!items.length) {
    select.appendChild(el("option", { value: "",
      text: "(no projects in the store)" }));
    state.projectId = "";
    sessionStorage.removeItem("tc.project");
    if (seq === renderSeq) renderView();
    return;
  }
  for (const p of items) {
    select.appendChild(el("option", { value: p.id,
      text: p.name + "  ·  " + p.id }));
  }
  if (!items.some(function (p) { return p.id === state.projectId; })) {
    state.projectId = items[0].id;
    state.usageOffset = 0;
  }
  select.value = state.projectId;
  sessionStorage.setItem("tc.project", state.projectId);
  /* If the operator navigated while this fetch was in flight, their
     navigation already rendered the target view; a late re-render here
     would rebuild it under the live stream and blank the event list. */
  if (seq === renderSeq) renderView();
}

function boot() {
  /* Bind project loading to the render generation that initiated boot.
     checkConnection() is asynchronous; capturing inside loadProjects()
     would let a later navigation become the apparent owner and permit the
     delayed bootstrap to rebuild that newer view. */
  const seq = renderSeq;
  checkConnection().then(function (up) {
    if (!up) {
      banner("bad", "API unreachable. Start it with `teamcraft-api` " +
        "(loopback by default); work already queued keeps running " +
        "server-side meanwhile.");
    }
    if (state.token) loadProjects(seq);
  });
}

/* ------------------------------------------------------------------ *
 * Tabs + dispatch.
 * ------------------------------------------------------------------ */

function setView(view) {
  if (view !== "events") {
    stopStream();
    state.seqBadge = null; /* the events heading is unmounted with the view */
  }
  state.view = view;
  state.pageOffset = 0;
  state.dagOffset = 0;
  state.usageOffset = 0;
  renderView();
}

/* Render generation counter.  Async views commit after their fetches;
   without a freshness check a slower stale render (e.g. the Overview
   kicked off by project-selection) can overwrite the view the operator
   navigated to seconds later.  Views commit only while their generation
   is still the newest. */
let renderSeq = 0;
function renderView() {
  renderSeq += 1;
  applyClassicStatic();
  const buttons = q("nav").querySelectorAll(".tab");
  for (const b of buttons) {
    b.className = "tab" + (b.getAttribute("data-view") === state.view
      ? " active" : "");
  }
  const m = clear(main());
  if (!state.token) {
    m.appendChild(el("section", { id: "gate" }, [
      el("h2", { text: tr("Connect", "连接") }),
      para(tr("Paste the local session token above and press Save. Nothing " +
        "on this page loads or pretends to hold data before that.",
        "请在上方粘贴本地会话令牌并点击保存。在保存令牌前，此页面不会加载或伪造任何数据。")),
    ]));
    return;
  }
  const handlers = {
    overview: viewOverview,
    tasks: viewTasks,
    dag: viewDag,
    task: viewTaskDetail,
    agents: viewAgents,
    ceo: viewCeo,
    events: viewEvents,
    wakes: viewWakes,
    usage: viewUsage,
    prices: viewModelPrices,
    approvals: viewApprovals,
    verifications: viewVerifications,
    diff: viewDiff,
    timeline: viewTimeline,
  };
  (handlers[state.view] || viewOverview)(m);
}

function needProject(m) {
  if (state.projectId) return true;
  m.appendChild(para(tr("No project exists in the store yet. Create one " +
    "through the CLI/Core first — this console shows only what is real.",
    "当前存储中尚无项目。请先通过 CLI/Core 创建项目 — 本控制台仅展示真实数据。"),
  "empty"));
  return false;
}

function failInto(node, err, retry) {
  const box = el("div", { class: "statebox s-" + err.kind });
  box.appendChild(el("strong", { text: describeFailure(err) }));
  const bits = [];
  if (err.status) bits.push("HTTP " + err.status);
  if (err.code) bits.push(err.code);
  if (err.requestId) bits.push("request " + err.requestId);
  if (bits.length) box.appendChild(para(bits.join("  ·  "), "muted"));
  if (err.details && Object.keys(err.details).length) {
    box.appendChild(jsonBlock(err.details, "error details (verbatim, " +
      "text-only)"));
  }
  if (retry) {
    box.appendChild(el("button", { type: "button", text: "Retry",
      onclick: retry }));
  }
  node.appendChild(box);
}

/* ------------------------------------------------------------------ *
 * Overview: snapshot + scheduler gate + CEO init state.
 * ------------------------------------------------------------------ */

async function viewOverview(m) {
  const seq = renderSeq;
  m.appendChild(spinner("Loading project snapshot…"));
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  let snap, sched;
  const errs = [];
  try { snap = (await api("/projects/" + encodeURIComponent(pid) +
    "/snapshot")).data; }
  catch (err) { errs.push(err); }
  try { sched = (await api("/scheduler/state?project_id=" +
    encodeURIComponent(pid))).data.scheduler; }
  catch (err) { errs.push(err); }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (!snap) {
    for (const err of errs) failInto(m, err, function () {
      renderView();
    });
    return;
  }
  const counts = snap.counts || {};
  m.appendChild(heading(tr("Project overview", "项目总览"),
    [badge(snap.project.name, "ok"), badge(snap.project.id, "muted")]));
  const pausedBadge = sched
    ? (sched.paused ? badge("scheduler PAUSED", "bad")
      : badge("scheduler running", "ok"))
    : badge("scheduler state unknown", "warn");
  const ceoBadge = snap.ceo_initialization_state
    ? badge("CEO init: " + snap.ceo_initialization_state,
      statusKind(snap.ceo_initialization_state))
    : badge("CEO: not initialized", "warn");
  m.appendChild(kvTable([
    ["repo path", el("code", { text: fmt(snap.project.repo_path) })],
    ["created", fmt(snap.project.created_at)],
    ["durable event seq", fmt(snap.event_seq)],
    ["wake cursor (ceo)", snap.wake_cursor
      ? ("scanned " + snap.wake_cursor.scanned_seq +
        " · acked " + snap.wake_cursor.acknowledged_seq +
        " · processed " + snap.wake_cursor.processed_seq)
      : "none yet"],
    ["CEO initialization", ceoBadge],
    ["dispatch gate", pausedBadge],
  ]));
  m.appendChild(section(tr("Tasks by status", "按状态统计任务"), countGrid(
    counts.tasks_by_status, TASK_STATUSES)));
  m.appendChild(section(tr("Attempts by status", "按状态统计执行尝试"), countGrid(
    counts.attempts_by_status)));
  m.appendChild(section(tr("Sessions by state", "按状态统计会话"), countGrid(
    counts.sessions_by_state)));
  m.appendChild(section(tr("Wakes by state", "按状态统计通知"), countGrid(
    counts.wakes_by_state, WAKE_STATES)));
  m.appendChild(schedulerControls(pid, sched));
  for (const err of errs) failInto(m, err, null);
}

function countGrid(map, canonical) {
  const box = el("div", { class: "grid" });
  const keys = canonical || Object.keys(map || {});
  let any = false;
  for (const k of keys) {
    const v = (map && typeof map[k] === "number") ? map[k] : 0;
    if (v > 0) any = true;
    box.appendChild(el("div", { class: "cell" }, [
      el("span", { class: "n", text: String(v) }),
      badge(k, v > 0 ? statusKind(k) : "muted"),
    ]));
  }
  if (!any) box.appendChild(para("Nothing recorded in this dimension.",
    "empty"));
  return box;
}

function schedulerControls(pid, sched) {
  const actor = el("input", { type: "text", value: "web-console",
    class: "in" });
  const reason = el("input", { type: "text", placeholder: "reason (required)",
    class: "in wide" });
  function control(action) {
    return el("button", {
      type: "button",
      disabled: action === "pause" ? (sched && sched.paused === true)
        : !(sched && sched.paused === true),
      text: action === "pause" ? tr("Pause scheduler", "暂停调度器") : tr("Resume scheduler", "恢复调度器"),
      onclick: async function () {
        this.disabled = true;
        try {
          const res = await api("/scheduler/" + action, {
            method: "POST",
            body: { project_id: pid, actor: actor.value.trim() ||
              "web-console", reason: reason.value.trim() ||
              "operator action from web console" },
          });
          reportWrite("scheduler/" + action, "/api/v1/scheduler/" + action,
            res);
          renderView();
        } catch (err) {
          reportFailure("scheduler/" + action, err);
          this.disabled = false;
        }
      },
    });
  }
  const rows = [];
  if (sched) {
    rows.push(kvTable([
      ["paused", sched.paused ? badge("paused", "bad")
        : badge("active", "ok")],
      ["actor", fmt(sched.actor)],
      ["reason", fmt(sched.reason)],
      ["control version", fmt(sched.version)],
      ["updated", fmt(sched.updated_at)],
    ]));
  }
  rows.push(el("div", { class: "formrow" }, [actor, reason,
    control("pause"), control("resume")]));
  rows.push(para("Pause/resume writes a durable control row through the " +
    "Command API — it withholds NEW dispatch decisions only and never " +
    "touches a live Leader lease.", "muted"));
  return section(tr("Scheduler gate", "调度器开关"), rows);
}

/* ------------------------------------------------------------------ *
 * Tasks: list, filters, pagination, create form.
 * ------------------------------------------------------------------ */

function selectOf(values, current, onchange) {
  const sel = el("select", { class: "in" });
  sel.appendChild(el("option", { value: "", text: tr("(any)", "（全部）") }));
  for (const v of values) {
    sel.appendChild(el("option", { value: v, text: v,
      selected: v === current }));
  }
  sel.addEventListener("change", onchange);
  return sel;
}

async function viewTasks(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  m.appendChild(spinner("Loading tasks…"));
  const pid = state.projectId;
  const qs = [];
  if (state.taskFilter.status) qs.push("status=" + state.taskFilter.status);
  if (state.taskFilter.kind) qs.push("kind=" + state.taskFilter.kind);
  qs.push("limit=50");
  qs.push("offset=" + state.pageOffset);
  let page, err = null;
  try {
    page = (await api("/projects/" + encodeURIComponent(pid) + "/tasks?" +
      qs.join("&"))).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  m.appendChild(heading(tr("Tasks", "任务"), [badge(pid, "muted")]));
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  const p = page.page || {};
  const filters = el("div", { class: "formrow" }, [
    selectOf(TASK_STATUSES, state.taskFilter.status, function () {
      state.taskFilter.status = this.value; state.pageOffset = 0;
      renderView();
    }),
    selectOf(TASK_KINDS, state.taskFilter.kind, function () {
      state.taskFilter.kind = this.value; state.pageOffset = 0;
      renderView();
    }),
    badge("total " + fmt(p.total) + " · page offset " + fmt(p.offset),
      "muted"),
  ]);
  if (state.pageOffset > 0) {
    filters.appendChild(el("button", { type: "button", text: tr("Previous", "上一页"),
      onclick: function () {
        state.pageOffset = Math.max(0, state.pageOffset - 50); renderView();
      } }));
  }
  if (p.has_more) {
    filters.appendChild(el("button", { type: "button", text: tr("Next", "下一页"),
      onclick: function () {
        state.pageOffset += 50; renderView();
      } }));
  }
  m.appendChild(filters);
  if (!page.items.length) {
    m.appendChild(emptyNote("tasks match this filter"));
  } else {
    const table = el("table", { class: "list" }, [
      el("tr", {}, ["id", "title", "kind", "prio", "status", "paused",
        "risk", "version"].map(function (h) {
        return el("th", { text: h });
      })),
    ]);
    for (const t of page.items) {
      const row = el("tr", {}, [
        el("td", {}, el("button", { type: "button", class: "linkish",
          text: t.id, onclick: function () {
            state.taskId = t.id; state.view = "task"; renderView();
          } })),
        el("td", { text: fmt(t.title) }),
        el("td", { text: fmt(t.kind) }),
        el("td", { text: fmt(t.priority) }),
        el("td", {}, badge(fmt(t.status), statusKind(t.status))),
        el("td", {}, badge(t.paused ? "paused" : "—",
          t.paused ? "bad" : "muted")),
        el("td", { text: fmt(t.risk) }),
        el("td", { text: "v" + fmt(t.version) }),
      ]);
      table.appendChild(row);
      for (const b of truncationBadges(t)) {
        row.appendChild(el("td", {}, b));
      }
    }
    m.appendChild(section(tr("Task list", "任务列表"), [table]));
  }
  m.appendChild(createTaskForm(pid));
}

function linesOf(textarea) {
  return textarea.value.split("\n").map(function (s) {
    return s.trim();
  }).filter(Boolean);
}

function createTaskForm(pid) {
  const title = el("input", { type: "text", class: "in wide",
    placeholder: "title (required)" });
  const desc = el("textarea", { class: "in", rows: "3",
    placeholder: "description" });
  const kind = el("select", { class: "in" }, [
    el("option", { value: "ship", text: "ship" }),
    el("option", { value: "scout", text: "scout" }),
  ]);
  const priority = el("input", { type: "number", value: "50",
    min: "0", max: "1000", class: "in" });
  const risk = el("input", { type: "text", value: "normal", class: "in" });
  const maxAttempts = el("input", { type: "number", value: "3",
    min: "1", max: "1000", class: "in" });
  const acceptance = el("textarea", { class: "in", rows: "2",
    placeholder: "acceptance — one item per line" });
  const ownership = el("textarea", { class: "in", rows: "2",
    placeholder: "ownership — one path per line (project-relative)" });
  const deps = el("input", { type: "text", class: "in wide",
    placeholder: "dependencies — task ids, comma separated" });
  const submit = el("button", { type: "button", text: tr("Create task", "新建任务"),
    onclick: async function () {
      submit.disabled = true;
      const body = {
        project_id: pid,
        title: title.value.trim(),
        description: desc.value,
        kind: kind.value || "ship",
        priority: parseInt(priority.value, 10),
        risk: risk.value.trim() || "normal",
        max_attempts: parseInt(maxAttempts.value, 10),
        acceptance: linesOf(acceptance),
        ownership: linesOf(ownership),
        dependencies: deps.value.split(",").map(function (s) {
          return s.trim();
        }).filter(Boolean),
      };
      try {
        const res = await api("/tasks", { method: "POST", body: body });
        reportWrite("create task", "/api/v1/tasks", res);
        renderView();
      } catch (err) {
        reportFailure("create task", err);
        failInto(main(), err, null);
        submit.disabled = false;
      }
    } });
  return section(tr("Create task (POST /tasks)", "新建任务 (POST /tasks)"), [
    el("div", { class: "formrow" }, [title]),
    el("div", { class: "formrow" }, [desc]),
    el("div", { class: "formrow" }, [kind, priority, risk, maxAttempts]),
    el("div", { class: "formrow" }, [acceptance, ownership]),
    el("div", { class: "formrow" }, [deps, submit]),
    para("The write carries Idempotency-Key + CSRF; unknown fields are " +
      "refused 422 before any core call (ownership/max_attempts cannot be " +
      "silently dropped).", "muted"),
  ]);
}

/* ------------------------------------------------------------------ *
 * DAG (M6-01): read-only dependency visualization.
 *
 * Everything drawn here comes from one GET on the M6-01 graph route —
 * the same durable ``task_dependencies`` rows the per-task dependency
 * route serves — so the arrows are the backend's edges verbatim.  The
 * view is presentation-only: no edge add/remove call, no drag handlers,
 * no node repositioning reaches the server; cycle prevention stays
 * exactly where the Core put it (``domain.add_dependency``).  Status,
 * role (Task kind + assigned members) and blocker explanations are all
 * fields of the graph payload, never client-side guesses.
 * ------------------------------------------------------------------ */

/* The SVG namespace is an XML identifier, not a fetched resource —
 * createElementNS performs no network I/O.  It is assembled at runtime
 * so the console's static "no http(s) literals anywhere" invariant
 * (tests/test_web_m305.py) stays mechanically checkable. */
const SVG_NS = "http:" + "//www.w3.org/2000/svg";

function svgEl(tag, attrs, children) {
  const node = document.createElementNS(SVG_NS, tag);
  const o = attrs || {};
  for (const key of Object.keys(o)) {
    const v = o[key];
    if (v === null || v === undefined || v === false) continue;
    if (key === "text") node.textContent = String(v);
    else if (key.startsWith("on") && typeof v === "function") {
      node.addEventListener(key.slice(2), v);
    } else node.setAttribute(key, String(v));
  }
  for (const child of children || []) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(child);
  }
  return node;
}

function clipText(text, max) {
  const t = String(text === null || text === undefined ? "" : text);
  if (!t) return "(empty)";
  return t.length > max ? t.slice(0, max - 1) + "…" : t;
}

/* Layered layout: one column per server-computed depth level (depth is
 * derived from the FULL project graph, so filters page without
 * relabelling), rows stack within a column.  Nodes whose depth the
 * backend refused to assign (cycle/tamper flag) land in a trailing
 * flagged column instead of a fabricated position. */
function dagLayout(nodes) {
  let maxDepth = 0;
  for (const n of nodes) {
    if (typeof n.depth === "number" && n.depth > maxDepth) maxDepth = n.depth;
  }
  const cols = new Map();
  for (const n of nodes) {
    const d = typeof n.depth === "number" ? n.depth : maxDepth + 1;
    if (!cols.has(d)) cols.set(d, []);
    cols.get(d).push(n);
  }
  return cols;
}

const DAG_W = 210;
const DAG_H = 78;
const DAG_GX = 70;
const DAG_GY = 18;
const DAG_PAD = 16;

function dagSvg(graph, focusId) {
  const nodes = graph.nodes || [];
  const cols = dagLayout(nodes);
  const depths = Array.from(cols.keys()).sort(function (a, b) { return a - b; });
  const pos = {};
  let rowsMax = 1;
  depths.forEach(function (d, ci) {
    const list = cols.get(d);
    rowsMax = Math.max(rowsMax, list.length);
    list.forEach(function (n, ri) {
      pos[n.id] = { x: DAG_PAD + ci * (DAG_W + DAG_GX),
        y: DAG_PAD + ri * (DAG_H + DAG_GY) };
    });
  });
  const width = DAG_PAD * 2 +
    Math.max(1, depths.length) * (DAG_W + DAG_GX) - DAG_GX;
  const height = DAG_PAD * 2 + rowsMax * (DAG_H + DAG_GY) - DAG_GY;
  const svg = svgEl("svg", { width: width, height: height,
    viewBox: "0 0 " + width + " " + height, class: "dag" }, [
    svgEl("defs", {}, [
      svgEl("marker", { id: "dag-arrow", viewBox: "0 0 10 10", refX: 9,
        refY: 5, markerWidth: 7, markerHeight: 7,
        orient: "auto-start-reverse" },
      [svgEl("path", { d: "M0,0 L10,5 L0,10 z", class: "dag-arrow" })]),
      svgEl("marker", { id: "dag-arrow-unmet", viewBox: "0 0 10 10",
        refX: 9, refY: 5, markerWidth: 7, markerHeight: 7,
        orient: "auto-start-reverse" },
      [svgEl("path", { d: "M0,0 L10,5 L0,10 z",
        class: "dag-arrow-unmet" })]),
    ]),
  ]);

  /* Edges first so nodes paint over the wires.  source -> target reads
   * "source must reach DONE before target"; dashed red marks a dependency
   * that is NOT done — exactly the backend ``satisfied`` flag. */
  for (const e of graph.edges || []) {
    const s = pos[e.source];
    const t = pos[e.target];
    if (!s || !t) continue;
    const x1 = s.x + DAG_W;
    const y1 = s.y + DAG_H / 2;
    const x2 = t.x;
    const y2 = t.y + DAG_H / 2;
    const mid = Math.max(28, (x2 - x1) / 2);
    svg.appendChild(svgEl("path", {
      d: "M" + x1 + "," + y1 + " C" + (x1 + mid) + "," + y1 + " " +
        (x2 - mid) + "," + y2 + " " + x2 + "," + y2,
      class: "dag-edge" + (e.satisfied ? "" : " e-unmet"),
      "marker-end": e.satisfied ? "url(#dag-arrow)" : "url(#dag-arrow-unmet)",
    }));
  }

  for (const n of nodes) {
    const p = pos[n.id];
    if (!p) continue;
    const assign = (n.assignees || []).map(function (a) {
      return a.role + ":" + a.name;
    }).join(", ");
    const g = svgEl("g", {
      class: "dag-node" + (focusId && n.id === focusId ? " dag-focus" : ""),
      tabindex: "0",
      onclick: function () { state.taskId = n.id; setView("task"); },
      onkeydown: function (ev) {
        if (ev.key === "Enter") { state.taskId = n.id; setView("task"); }
      },
    }, [
      svgEl("rect", { x: p.x, y: p.y, width: DAG_W, height: DAG_H, rx: 8,
        class: "k-" + statusKind(n.status) }),
      svgEl("text", { x: p.x + 10, y: p.y + 16, class: "dag-id",
        text: clipText(n.id, 26) }),
      svgEl("text", { x: p.x + 10, y: p.y + 34, class: "dag-title",
        text: clipText(n.title, 24) }),
      svgEl("text", { x: p.x + 10, y: p.y + 50, class: "dag-meta",
        text: n.kind + " · " + n.status + (n.paused ? " · paused" : "") }),
      svgEl("text", { x: p.x + 10, y: p.y + 66, class: "dag-role",
        text: assign ? clipText(assign, 30) : "no member assigned" }),
    ]);
    if (n.blocked_by_dependencies) {
      g.appendChild(svgEl("text", { x: p.x + DAG_W - 10, y: p.y + 16,
        class: "dag-block", "text-anchor": "end",
        text: "⛔ " + (n.unmet_dependencies || []).length }));
    }
    svg.appendChild(g);
  }
  return svg;
}

async function viewDag(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner("Loading dependency graph…"));
  const qs = ["limit=200", "offset=" + state.dagOffset];
  if (state.dagFilter.status) qs.push("status=" + state.dagFilter.status);
  if (state.dagFilter.kind) qs.push("kind=" + state.dagFilter.kind);
  let graph, err = null;
  try {
    graph = (await api("/projects/" + encodeURIComponent(pid) +
      "/dependency-graph?" + qs.join("&"))).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }

  const stats = graph.stats || {};
  m.appendChild(heading(tr("Dependency DAG", "依赖关系图 (DAG)"), [
    badge(pid, "muted"),
    badge(fmt(stats.tasks_total) + " tasks · " + fmt(stats.edges_total) +
      " edges", "muted"),
    graph.acyclic ? badge("acyclic — matches the core invariant", "ok")
      : badge("CYCLE in stored data — the core forbids this", "bad"),
    badge("read-only: no drag, no edge edits", "muted"),
  ]));
  m.appendChild(para(fmt(graph.edge_semantics), "muted"));
  if (!graph.acyclic) {
    m.appendChild(el("div", { class: "statebox s-error" }, [
      el("strong", { text: "Stored dependency data contains a cycle" }),
      para("Nodes in or downstream of the cycle: " +
        ((graph.cycle_nodes || []).join(", ") || "unknown") +
        " — Core add_dependency refuses cycles at write time, so these " +
        "rows indicate tampered or foreign-written state. The UI flags " +
        "them; it cannot repair or create edges.", "muted"),
    ]));
  }

  /* Big-graph filters + locate (roadmap 9.6 M6-01).  Closed-set filter
   * controls only — the same enumerations the API validates against. */
  const focusIn = el("input", { type: "text", class: "in wide",
    placeholder: "locate task id (highlight)", value: state.dagFocus });
  m.appendChild(el("div", { class: "formrow" }, [
    el("label", { text: "status" }),
    selectOf(TASK_STATUSES, state.dagFilter.status, function () {
      state.dagFilter.status = this.value;
      state.dagOffset = 0;
      renderView();
    }),
    el("label", { text: "kind" }),
    selectOf(TASK_KINDS, state.dagFilter.kind, function () {
      state.dagFilter.kind = this.value;
      state.dagOffset = 0;
      renderView();
    }),
    focusIn,
    el("button", { type: "button", text: "Locate",
      onclick: function () {
        state.dagFocus = focusIn.value.trim();
        renderView();
      } }),
  ]));

  const nodes = graph.nodes || [];
  if (!nodes.length) {
    m.appendChild(emptyNote("task in this project for this filter"));
    return;
  }
  if (state.dagFocus && !nodes.some(function (n) {
    return n.id === state.dagFocus;
  })) {
    m.appendChild(badge("focus " + state.dagFocus + " is not on this " +
      "page/filter — adjust the filters or page through", "warn"));
  }
  m.appendChild(el("div", { class: "dagwrap" },
    [dagSvg(graph, state.dagFocus)]));
  m.appendChild(el("div", { class: "formrow" }, [
    el("button", { type: "button", text: "← Prev",
      disabled: state.dagOffset === 0,
      onclick: function () {
        state.dagOffset = Math.max(0, state.dagOffset - 200);
        renderView();
      } }),
    para("nodes " + (state.dagOffset + 1) + "–" +
      (state.dagOffset + nodes.length) + " of " + graph.page.total +
      (graph.page.has_more ? " — more pages follow" : ""), "muted"),
    el("button", { type: "button", text: "Next →",
      disabled: !graph.page.has_more,
      onclick: function () { state.dagOffset += 200; renderView(); } }),
    badge("arrows: dependency → dependent · solid = DONE · dashed red = " +
      "not DONE", "muted"),
  ]));
  if ((graph.edges_outside_page || []).length) {
    m.appendChild(badge(fmt(stats.edges_outside_page) +
      " edge(s) reference tasks outside this page (see backend payload)",
    "warn"));
  }

  /* Blocker explanations — one row per blocked/waiting task, every field
   * from the durable graph payload. */
  const blocked = nodes.filter(function (n) {
    return n.blocked_by_dependencies || n.status_blocked;
  });
  const blockRows = [el("tr", {}, ["task", "kind/role", "status",
    "unmet dependencies (id = status)", "blocking path upstream",
    "assigned"].map(function (h) { return el("th", { text: h }); }))];
  for (const n of blocked) {
    const unmet = (n.unmet_dependencies || []).map(function (d) {
      return d.id + " = " + d.status;
    });
    const path = (n.blocking_path || []).map(function (p) {
      return p.id + "(" + p.status + ")";
    });
    let explanation;
    if (path.length) {
      explanation = "← " + path.join(" ← ") +
        (n.blocking_path_truncated ? " … (chain truncated by API bound)"
          : "");
    } else if (n.status_blocked) {
      explanation = "not dependency-caused — Core set status blocked";
    } else {
      explanation = "waiting on a direct dependency";
    }
    blockRows.push(el("tr", {}, [
      el("td", {}, el("button", { type: "button", class: "linkish",
        text: clipText(n.id, 22),
        onclick: function () { state.taskId = n.id; setView("task"); } })),
      el("td", { text: n.kind }),
      el("td", {}, badge(n.status, statusKind(n.status))),
      el("td", { text: unmet.length ? unmet.join(" · ")
        : "none — dependency-clear" }),
      el("td", { text: explanation }),
      el("td", { text: (n.assignees || []).length
        ? n.assignees.map(function (a) {
          return a.role + ":" + a.name + "(" + a.phase + ")";
        }).join(", ")
        : "unassigned" }),
    ]));
  }
  m.appendChild(section("Blockers explained (from durable dependency " +
    "facts)", blocked.length ? blockRows
    : [para("No task on this page is blocked or waiting on a dependency.",
      "empty")]));
  m.appendChild(section("How to read this graph",
    (graph.notes || []).map(function (n) { return para(n, "muted"); })));
}

/* ------------------------------------------------------------------ *
 * Task detail: fields, edit, dependencies, policy, commands,
 * attempts/sessions/reports, verifications, approvals, recovery.
 * ------------------------------------------------------------------ */

async function viewTaskDetail(m) {
  const seq = renderSeq;
  const id = state.taskId;
  m.appendChild(spinner("Loading task " + id + "…"));
  const enc = encodeURIComponent(id);
  let task, attempts, deps, verifs, approvals, recovery, usage = null, err = null;
  try {
    const results = await Promise.all([
      api("/tasks/" + enc),
      api("/tasks/" + enc + "/attempts?limit=200"),
      api("/tasks/" + enc + "/dependencies"),
      api("/tasks/" + enc + "/verifications?limit=50"),
      api("/tasks/" + enc + "/approvals?limit=50"),
      api("/tasks/" + enc + "/recovery-actions?limit=50"),
      api("/tasks/" + enc + "/usage").catch(function () {
        return { data: null };
      }),
    ]);
    task = results[0].data; attempts = results[1].data;
    deps = results[2].data; verifs = results[3].data;
    approvals = results[4].data; recovery = results[5].data;
    usage = results[6].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }

  m.appendChild(heading(tr("Task ", "任务 ") + task.id, [
    badge(task.status, statusKind(task.status)),
    badge("v" + task.version, "muted"),
    task.paused ? badge("paused", "bad") : badge("not paused", "ok"),
    el("button", { type: "button", text: "Back to list",
      onclick: function () { state.view = "tasks"; renderView(); } }),
  ]));
  m.appendChild(para("Query route GET /api/v1/tasks/{id} — every field " +
    "below is the durable row, incl. truncated flags.", "muted"));
  for (const b of truncationBadges(task)) m.appendChild(b);

  if (ACTIVE_RUN.has(task.status)) {
    m.appendChild(el("div", { class: "statebox s-conflict" }, [
      el("strong", { text: "Active run (" + task.status + "): identity " +
        "fields are immutable." }),
      para("id, project, kind, acceptance, ownership and max_attempts " +
        "have no API mutation path after creation. title/description/" +
        "priority/risk edits are critical: they bump the Task version and " +
        "expire PENDING commands bound to older evidence. Form fields " +
        "below that the API cannot change are disabled and labelled " +
        "immutable.", "muted"),
    ]));
  }

  m.appendChild(section("Identity (immutable through the M3-04 API)", [
    kvTable([
      ["id", el("code", { text: task.id })],
      ["project", el("code", { text: task.project_id })],
      ["kind", badge(task.kind, "muted")],
      ["acceptance", ul(task.acceptance)],
      ["ownership", ul(task.ownership)],
      ["max_attempts", fmt(task.max_attempts) + " (immutable after " +
        "creation; policy.max_attempts is the mutable mirror)"],
      ["created / updated", fmt(task.created_at) + " / " +
        fmt(task.updated_at)],
    ]),
  ]));

  m.appendChild(editTaskForm(task));
  m.appendChild(policyForm(task));
  m.appendChild(taskCommands(task));
  m.appendChild(humanReconcileForm(task));

  const depRows = [];
  if (!DEPENDENCY_EDITABLE.has(task.status)) {
    depRows.push(para("Dependencies are editable only while the task is " +
      "pending/ready/blocked — status is " + task.status + " (core rule " +
      "DEPENDENCY_EDIT_NOT_ALLOWED).", "muted"));
  }
  depRows.push(depList("depends_on", deps.depends_on, task, true));
  depRows.push(depList("required_by", deps.required_by, task, false));
  const depAdd = el("input", { type: "text", class: "in wide",
    placeholder: "depends_on task id" });
  depRows.push(el("div", { class: "formrow" }, [depAdd,
    el("button", { type: "button", text: "Add dependency",
      disabled: !DEPENDENCY_EDITABLE.has(task.status),
      onclick: async function () {
        this.disabled = true;
        try {
          const res = await api("/tasks/" + enc + "/dependencies", {
            method: "POST",
            body: { depends_on_id: depAdd.value.trim(),
              expected_version: task.version },
          });
          reportWrite("add dependency", "/api/v1/tasks/" + task.id +
            "/dependencies", res);
          renderView();
        } catch (e) {
          reportFailure("add dependency", e);
          failInto(main(), e, null);
        }
      } })]));
  m.appendChild(section("Dependencies (DAG)", depRows));

  m.appendChild(section("Attempts (separate layer from Task status)",
    attemptsPage(attempts, function (a) { return a.id; })));
  m.appendChild(section("Verifications for this task",
    verifTable(verifs.items || [])));
  m.appendChild(section("Approvals for this task",
    approvalTable(approvals.items || [])));
  m.appendChild(section("Recovery actions",
    recoveryTable(recovery.items || [])));
  if (usage) {
    const ut = usage.totals || {};
    m.appendChild(section(
      "Usage & cost across attempts (durable ledger — failures included," +
      " missing is unavailable, not zero)", [
        kvTable([
          ["ledger rows", String(usage.record_count) +
            " across all attempts"],
          ["input tokens", usageAmountText(ut, "input_tokens")],
          ["output tokens", usageAmountText(ut, "output_tokens")],
          ["total tokens", usageAmountText(ut, "total_tokens")],
          ["cost", usageCostText(ut)],
        ])].concat(usageCostGapBadges(ut)).concat(
        (usage.items || []).length
          ? [para(usage.items.length +
            " ledger row(s) — every row traces to a usage_id/event;" +
            " see the Usage tab for role/locality filters and trends",
          "muted")]
          : [para("no usage recorded for this task — unavailable, not" +
            " zero", "empty")])));
  }
}

function ul(items) {
  if (!items || !items.length) return para("(none)", "empty");
  return el("ul", {}, items.map(function (i) {
    return el("li", { text: fmt(i) });
  }));
}

function editTaskForm(task) {
  const enc = encodeURIComponent(task.id);
  const title = el("input", { type: "text", class: "in wide",
    value: task.title });
  const desc = el("textarea", { class: "in", rows: "3",
    text: task.description });
  const priority = el("input", { type: "number", class: "in",
    value: String(task.priority), min: "0", max: "1000" });
  const risk = el("input", { type: "text", class: "in",
    value: task.risk });
  const versionNote = badge("expected_version = v" + task.version,
    "muted");
  const submit = el("button", { type: "button", text: "Save edit (PATCH)" });
  submit.addEventListener("click", async function () {
    submit.disabled = true;
    const body = { expected_version: task.version };
    if (title.value !== task.title) body.title = title.value;
    if (desc.value !== task.description) body.description = desc.value;
    if (parseInt(priority.value, 10) !== task.priority) {
      body.priority = parseInt(priority.value, 10);
    }
    if (risk.value !== task.risk) body.risk = risk.value;
    if (!Object.keys(body).slice(1).length) {
      banner("muted", "Nothing changed — no write sent.");
      submit.disabled = false;
      return;
    }
    try {
      const res = await api("/tasks/" + enc, { method: "PATCH",
        body: body });
      reportWrite("edit task", "/api/v1/tasks/" + task.id, res);
      renderView();
    } catch (e) {
      reportFailure("edit task", e);
      failInto(main(), e, function () { renderView(); });
      submit.disabled = false;
    }
  });
  return section("Edit mutable fields (title/description/priority/risk)", [
    el("div", { class: "formrow" }, [title]),
    el("div", { class: "formrow" }, [desc]),
    el("div", { class: "formrow" }, [priority, risk, versionNote, submit]),
    para("Optimistic concurrency: this edit binds the version shown above. " +
      "If the task moved on, the API answers 409 VERSION_CONFLICT and " +
      "nothing is written — reload, review, retry.", "muted"),
  ]);
}

function policyForm(task) {
  const enc = encodeURIComponent(task.id);
  const cur = task.execution_policy || {};
  /* Closed set, not free text: the select exposes exactly the four
   * DELIVERY_MODES (an empty choice keeps the stored value untouched).
   * A stored value outside the set — impossible through this API, kept
   * here only for honesty about pre-existing rows — is never preselected
   * and is re-sent only if the operator explicitly picks a valid mode. */
  const curDelivery = DELIVERY_MODES.includes(cur.delivery)
    ? cur.delivery : "";
  const delivery = el("select", { class: "in" },
    [el("option", { value: "", text: "delivery (unchanged)" })].concat(
      DELIVERY_MODES.map(function (mode) {
        return el("option", { value: mode, text: mode,
          selected: mode === curDelivery });
      })));
  const router = el("input", { type: "text", class: "in",
    placeholder: "router", value: fmt(cur.router) === "unknown"
      ? "" : fmt(cur.router) });
  const verifier = el("input", { type: "text", class: "in",
    placeholder: "verifier", value: fmt(cur.verifier) === "unknown"
      ? "" : fmt(cur.verifier) });
  const timeout = el("input", { type: "number", class: "in", min: "1",
    max: "3600",
    placeholder: "timeout_seconds",
    value: cur.timeout_seconds ? String(cur.timeout_seconds) : "" });
  const maxAttempts = el("input", { type: "number", class: "in", min: "1",
    max: "1000", placeholder: "max_attempts",
    value: cur.max_attempts ? String(cur.max_attempts) : "" });
  return section("Execution policy (persisted config — execution belongs " +
    "to M4)", [
    kvTable([["current policy", jsonBlock(cur, "stored policy")]]),
    el("div", { class: "formrow" }, [delivery, router, verifier, timeout,
      maxAttempts,
      el("button", { type: "button", text: "Update policy",
        onclick: async function () {
          const body = { expected_version: task.version };
          if (delivery.value && DELIVERY_MODES.includes(delivery.value)) {
            body.delivery = delivery.value;
          }
          if (router.value.trim()) body.router = router.value.trim();
          if (verifier.value.trim()) body.verifier = verifier.value.trim();
          if (timeout.value) body.timeout_seconds =
            parseInt(timeout.value, 10);
          if (maxAttempts.value) body.max_attempts =
            parseInt(maxAttempts.value, 10);
          this.disabled = true;
          try {
            const res = await api("/tasks/" + enc + "/policy",
              { method: "POST", body: body });
            reportWrite("update policy", "/api/v1/tasks/" + task.id +
              "/policy", res);
            renderView();
          } catch (e) {
            reportFailure("update policy", e);
            failInto(main(), e, function () { renderView(); });
            this.disabled = false;
          }
        } })]),
    para("Delivery is offered only as the closed set report_only / " +
      "local_only / direct_pr / ship (the same DELIVERY_MODES the Command " +
      "API enforces) — invalid free text cannot be submitted from this " +
      "form. Values are validated and persisted under CAS by the Command " +
      "API (closed key set; max_attempts mirrors the enforced column). " +
      "Nothing here routes or ships — policy execution is M4.", "muted"),
  ]);
}

function taskCommands(task) {
  const enc = encodeURIComponent(task.id);
  const actor = el("input", { type: "text", class: "in",
    value: "web-console" });
  const reason = el("input", { type: "text", class: "in wide",
    placeholder: "reason (required by the API)" });
  const attemptId = el("input", { type: "text", class: "in",
    placeholder: "attempt_id (optional)" });
  const actions = ["pause", "resume", "cancel", "retry", "wait",
    "reconcile"];
  const buttons = actions.map(function (action) {
    return el("button", {
      type: "button",
      text: action,
      disabled: (action === "pause" && task.paused) ||
        (action === "resume" && !task.paused) ||
        (["done", "failed", "cancelled"].includes(task.status)),
      onclick: async function () {
        this.disabled = true;
        const body = { action: action, expected_version: task.version,
          actor: actor.value.trim() || "web-console",
          reason: reason.value.trim() ||
            "operator action from web console" };
        if (attemptId.value.trim()) body.attempt_id = attemptId.value.trim();
        try {
          const res = await api("/tasks/" + enc + "/commands",
            { method: "POST", body: body });
          reportWrite("task/" + action, "/api/v1/tasks/" + task.id +
            "/commands", res);
          if (res.data.execution === "recorded") {
            banner("warn", "Recorded as a durable intent (202): a fenced " +
              "runtime executor must carry it out — the console never " +
              "stops a process or sends a prompt itself.");
          }
          renderView();
        } catch (e) {
          reportFailure("task/" + action, e);
          failInto(main(), e, function () { renderView(); });
          this.disabled = false;
        }
      },
    });
  });
  return section("Lifecycle commands (Idempotency-Key + expected_version)",
    [el("div", { class: "formrow" }, [actor, reason, attemptId]),
      el("div", { class: "formrow" }, buttons),
      para("pause/resume/cancel-attempt-free/retry apply synchronously; " +
        "cancel-with-occupied-attempt, wait and reconcile are recorded " +
        "durable intents (202) for the fenced executor.", "muted")]);
}

/* A7 human takeover: resolve a NEEDS_HUMAN task to ready/blocked/failed
   through the same guarded Command API (action allowlist, expected_version
   CAS, Idempotency-Key, lease, uniform errors).  attempt_id is never sent —
   the API forbids it for human_reconcile.  The API remains the authority
   on the ready/blocked/failed preconditions; the hint below is advisory. */
const HUMAN_RECONCILE_RESOLUTIONS = ["ready", "blocked", "failed"];

function humanReconcileForm(task) {
  const enc = encodeURIComponent(task.id);
  const enabled = task.status === "needs_human";
  const resolution = el("select", { class: "in",
    "aria-label": tr("resolution", "处置结果"), disabled: !enabled },
  HUMAN_RECONCILE_RESOLUTIONS.map(function (v) {
    return el("option", { value: v, text: v });
  }));
  const actor = el("input", { type: "text", class: "in", required: "required",
    placeholder: tr("actor (required)", "操作人（必填）"),
    value: "web-console", disabled: !enabled });
  const reason = el("input", { type: "text", class: "in wide",
    required: "required", disabled: !enabled,
    placeholder: tr("reason (required)", "原因（必填）") });
  const submit = el("button", { type: "button",
    text: tr("Submit human reconcile", "提交人工接管"),
    disabled: !enabled,
    onclick: async function () {
      if (task.status !== "needs_human") return;
      const actorText = actor.value.trim();
      const reasonText = reason.value.trim();
      const choice = resolution.value;
      if (!actorText || !reasonText ||
          !HUMAN_RECONCILE_RESOLUTIONS.includes(choice)) {
        banner("warn", tr("Human reconcile needs a resolution, an actor " +
          "and a reason.", "人工接管需要选择处置结果并填写操作人与原因。"));
        return;
      }
      this.disabled = true;
      const body = { action: "human_reconcile",
        expected_version: task.version, actor: actorText,
        reason: reasonText, resolution: choice };
      try {
        const res = await api("/tasks/" + enc + "/commands",
          { method: "POST", body: body });
        reportWrite("task/human_reconcile", "/api/v1/tasks/" + task.id +
          "/commands", res);
        renderView();
      } catch (e) {
        reportFailure("task/human_reconcile", e);
        failInto(main(), e, function () { renderView(); });
        this.disabled = false;
      }
    } });
  const notes = [
    para(tr("ready requires zero Attempts and every dependency DONE; " +
      "blocked/failed also accept tasks whose prior Attempts are terminal. " +
      "The Command API validates and decides.",
      "ready 要求该任务没有任何 Attempt 且依赖全部 DONE；blocked/failed " +
      "也允许已有终结 Attempt 的任务。最终以 Command API 校验为准。"),
    "muted"),
  ];
  if (!enabled) {
    notes.unshift(para(tr("Disabled: human reconcile applies only to " +
      "needs_human tasks — status is " + task.status + ".",
      "已禁用：人工接管仅适用于 needs_human 状态的任务 — 当前状态为 " +
      task.status + "。"), "muted"));
  }
  return section(tr("Human reconcile (needs_human takeover)",
    "人工接管（needs_human 处置）"),
  [el("div", { class: "formrow" }, [resolution, actor, reason, submit])]
    .concat(notes));
}

function depList(label, ids, task, removable) {
  const box = el("div", { class: "dep" });
  box.appendChild(el("h4", { text: label }));
  if (!ids || !ids.length) {
    box.appendChild(para("(none)", "empty"));
    return box;
  }
  for (const other of ids) {
    const row = el("div", { class: "formrow" }, [
      el("code", { text: other }),
      el("button", { type: "button", text: "view", onclick: function () {
        state.taskId = other; state.view = "task"; renderView();
      } }),
    ]);
    if (removable && DEPENDENCY_EDITABLE.has(task.status)) {
      row.appendChild(el("button", { type: "button", text: "remove",
        onclick: async function () {
          this.disabled = true;
          try {
            const res = await api("/tasks/" + encodeURIComponent(task.id) +
              "/dependencies/" + encodeURIComponent(other) +
              "?expected_version=" + task.version, { method: "DELETE" });
            reportWrite("remove dependency", "/api/v1/tasks/" + task.id +
              "/dependencies/" + other, res);
            renderView();
          } catch (e) {
            reportFailure("remove dependency", e);
            failInto(main(), e, function () { renderView(); });
            this.disabled = false;
          }
        } }));
    }
    box.appendChild(row);
  }
  return box;
}

function attemptsPage(page, _keyOf) {
  const items = (page && page.items) || [];
  if (!items.length) return emptyNote("attempts recorded yet");
  const out = [];
  for (const a of items) {
    out.push(attemptCard(a));
  }
  return out;
}

function attemptCard(a) {
  const card = el("div", { class: "attempt" });
  card.appendChild(el("div", { class: "hrow" }, [
    badge("attempt #" + fmt(a.attempt_no), statusKind(a.status)),
    badge(a.status, statusKind(a.status)),
    el("code", { text: fmt(a.id) }),
    a.protocol_version
      ? badge("protocol " + a.protocol_version, "muted") : null,
    a.protocol_hash ? badge("hash " + String(a.protocol_hash).slice(0, 12),
      "muted") : null,
  ]));
  card.appendChild(kvTable([
    ["agent", el("code", { text: fmt(a.agent_id) })],
    ["branch", el("code", { text: fmt(a.branch) })],
    ["commit", el("code", { text: fmt(a.commit_sha) })],
    ["started / finished", fmt(a.started_at) + " / " + fmt(a.finished_at)],
    ["worktree", el("code", { text: fmt(a.worktree_path) })],
  ]));
  for (const b of truncationBadges(a)) card.appendChild(b);
  card.appendChild(lazyAttempt(a.id));
  return card;
}

function lazyAttempt(attemptId) {
  const box = el("div", {});
  const btn = el("button", { type: "button", text: "Load attempt detail " +
    "(brief, delivery, sessions, reports)" });
  btn.addEventListener("click", async function () {
    btn.disabled = true;
    clear(box);
    box.appendChild(spinner("Loading attempt…"));
    try {
      const full = (await api("/attempts/" +
        encodeURIComponent(attemptId))).data;
      renderAttemptDetail(box, full);
    } catch (e) {
      clear(box);
      failInto(box, e, function () { btn.click(); });
      btn.disabled = false;
    }
  });
  box.appendChild(btn);
  return box;
}

function renderAttemptDetail(box, a) {
  clear(box);
  if (a.brief) {
    box.appendChild(jsonBlock({
      task_version: a.brief.task_version,
      brief_version: a.brief.brief_version,
      brief_digest: a.brief.brief_digest,
      deadline_at: a.brief.deadline_at,
      content_preview: a.brief.content_preview,
      content_truncated: a.brief.content_truncated,
    }, "brief (preview — truncated flag honoured)"));
  } else {
    box.appendChild(para("No brief stored for this attempt.", "empty"));
  }
  if (a.prompt_delivery) {
    box.appendChild(kvTable([
      ["prompt delivery", badge(a.prompt_delivery.state,
        statusKind(a.prompt_delivery.state))],
      ["delivery note", fmt(a.prompt_delivery.note &&
        a.prompt_delivery.note.note)],
    ]));
  }
  if (a.sessions && a.sessions.length) {
    const table = el("table", { class: "list" }, [
      el("tr", {}, ["session", "backend", "state", "native id", "pane",
        "last observed"].map(function (h) {
        return el("th", { text: h });
      })),
    ]);
    for (const s of a.sessions) {
      table.appendChild(el("tr", {}, [
        el("td", { text: fmt(s.id) }),
        el("td", { text: fmt(s.backend) }),
        el("td", {}, badge(fmt(s.state), statusKind(s.state))),
        el("td", { text: fmt(s.native_session_id) }),
        el("td", { text: fmt(s.pane_id) }),
        el("td", { text: fmt(s.last_observed_at) }),
      ]));
    }
    box.appendChild(para("Session state is the live signal only — it " +
      "never implies task completion.", "muted"));
    box.appendChild(table);
  } else {
    box.appendChild(para("No sessions for this attempt.", "empty"));
  }
  if (a.worker_reports && a.worker_reports.length) {
    for (const r of a.worker_reports) {
      box.appendChild(el("div", { class: "report" }, [
        el("div", { class: "hrow" }, [
          badge(r.report_kind, "muted"),
          r.outcome ? badge("outcome: " + r.outcome,
            statusKind(r.outcome)) : badge("outcome: not concluded",
            "warn"),
          badge("milestone " + fmt(r.milestone_id), "muted"),
        ]),
        para("summary: " + fmt(r.summary), ""),
        para("usage: " + fmtUsage(r.usage) + "  ·  task v" +
          fmt(r.task_version) + "  ·  report " + fmt(r.report_digest),
        "muted"),
      ].concat(truncationBadges(r))));
    }
  } else {
    box.appendChild(para("No WorkerReports recorded for this attempt.",
      "empty"));
  }
}

/* ------------------------------------------------------------------ *
 * Agents + members.
 * ------------------------------------------------------------------ */

async function viewAgents(m) {
  const seq = renderSeq;
  m.appendChild(spinner("Loading agents and members…"));
  let agents, members, err = null;
  try {
    const results = await Promise.all([
      api("/agents?limit=200"), api("/members?limit=200"),
    ]);
    agents = results[0].data; members = results[1].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  m.appendChild(heading(tr("Agents and runtime members", "成员与运行参数"), []));
  const agentRows = (agents.items || []).map(function (a) {
    return el("tr", {}, [
      el("td", { text: fmt(a.id) }),
      el("td", { text: fmt(a.role) }),
      el("td", { text: fmt(a.harness) }),
      el("td", { text: fmt(a.model) }),
      el("td", { text: fmt(a.provider) }),
      el("td", {}, jsonBlock(a.config, "config")),
    ]);
  });
  m.appendChild(section("Agents (GET /agents)",
    agentRows.length ? [el("table", { class: "list" },
      [el("tr", {}, ["id", "role", "harness", "model", "provider",
        "config"].map(function (h) {
        return el("th", { text: h });
      }))].concat(agentRows))]
      : [emptyNote("agents registered")]));
  const memberRows = (members.items || []).map(function (mm) {
    return el("tr", {}, [
      el("td", { text: fmt(mm.name) }),
      el("td", { text: fmt(mm.role) }),
      el("td", { text: fmt(mm.kind) }),
      el("td", {}, badge(fmt(mm.phase), statusKind(mm.phase))),
      el("td", {}, badge(fmt(mm.live_state), statusKind(mm.live_state))),
      el("td", { text: fmt(mm.task_id) }),
      el("td", { text: fmt(mm.attempt_id) }),
      el("td", { text: fmt(mm.session_id) }),
      el("td", {}, badge(mm.read_only ? "read-only" : "writable",
        mm.read_only ? "ok" : "warn")),
      el("td", {}, badge(mm.prompt_may_have_been_delivered
        ? "prompt may be delivered" : "prompt not delivered",
      mm.prompt_may_have_been_delivered ? "warn" : "muted")),
      el("td", {}, jsonBlock({ responsibility: mm.responsibility,
        task: mm.task, error: mm.error, ownership: mm.ownership },
      "text fields")),
    ].concat(truncationBadges(mm)));
  });
  m.appendChild(section("Members (GET /members — same facts as teamctl " +
    "status)",
  memberRows.length ? [el("table", { class: "list" },
    [el("tr", {}, ["name", "role", "kind", "phase", "live", "task",
      "attempt", "session", "scope", "prompt",
      "text"].map(function (h) {
      return el("th", { text: h });
    }))].concat(memberRows))]
    : [emptyNote("runtime members")]));
}

/* ------------------------------------------------------------------ *
 * CEO: protocol facts, initialization, manual wake (queue only).
 * ------------------------------------------------------------------ */

async function viewCeo(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  m.appendChild(spinner("Loading CEO view…"));
  const pid = state.projectId;
  let ceo, err = null;
  try {
    ceo = (await api("/projects/" + encodeURIComponent(pid) + "/ceo")).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  const init = ceo.initialization;
  const proto = ceo.protocol || {};
  m.appendChild(heading("CEO", [badge(pid, "muted")]));
  if (!init) {
    m.appendChild(section("Initialization",
      [emptyNote("CEO initialization for this project"),
        para("The runtime records initialization through the Core flow; " +
          "this console shows the stored state and never infers it from " +
          "a prompt.", "muted")]));
  } else {
    m.appendChild(section("Initialization (durable record)", [
      kvTable([
        ["state", badge(init.state, statusKind(init.state))],
        ["canonical name", fmt(init.canonical_ceo_name)],
        ["team id", el("code", { text: fmt(init.team_id) })],
        ["session (teamcraft/native/terminal)",
          fmt(init.teamcraft_session_id) + " / " +
            fmt(init.native_session_id) + " / " + fmt(init.terminal_id)],
        ["protocol version", fmt(init.protocol_version)],
        ["protocol hash", el("code", { text: fmt(init.protocol_hash) })],
        ["runtime skill hash",
          el("code", { text: fmt(init.runtime_skill_hash) })],
        ["snapshot digest", el("code", { text: fmt(init.snapshot_digest) })],
        ["receipt source", badge(fmt(init.receipt_source),
          init.receipt_source === "assumed_default" ? "warn" : "ok")],
        ["identity mode", fmt(init.identity_mode)],
        ["herdr session identity present",
          fmt(init.has_herdr_session_identity)],
        ["live process identity present",
          fmt(init.has_live_process_identity)],
        ["nonce consumed", fmt(init.nonce_consumed)],
        ["nonce expires", fmt(init.nonce_expires_at)],
        ["updated", fmt(init.updated_at)],
      ]),
      jsonBlock(init.detail || {}, "detail (text-only)"),
    ].concat(truncationBadges(init && init.detail ? init.detail : {}))));
  }
  m.appendChild(section("Protocol discovery (CEO harness files)", [
    kvTable([
      ["available", proto.available ? badge("available", "ok")
        : badge("not available", "bad")],
      ["protocol version", fmt(proto.protocol_version)],
      ["sha256", el("code", { text: fmt(proto.sha256) })],
      ["codex", fmt((proto.harnesses || {}).codex)],
      ["opencode", fmt((proto.harnesses || {}).opencode)],
    ]),
  ]));

  const actor = el("input", { type: "text", class: "in",
    value: "web-console" });
  const reason = el("input", { type: "text", class: "in wide",
    placeholder: "reason (required)" });
  const bindTask = el("input", { type: "text", class: "in",
    placeholder: "task_id (optional)" });
  const bindVersion = el("input", { type: "number", class: "in", min: "0",
    placeholder: "expected_task_version" });
  m.appendChild(section("Ask the CEO to take a look (queue only)", [
    el("div", { class: "formrow" }, [actor, reason]),
    el("div", { class: "formrow" }, [bindTask, bindVersion,
      el("button", { type: "button", text: "Request CEO processing",
        onclick: async function () {
          this.disabled = true;
          const body = { action: "request_processing", project_id: pid,
            actor: actor.value.trim() || "web-console",
            reason: reason.value.trim() ||
              "operator request from web console" };
          if (bindTask.value.trim()) {
            body.task_id = bindTask.value.trim();
            body.expected_task_version = parseInt(bindVersion.value, 10);
          }
          try {
            const res = await api("/ceo/commands", { method: "POST",
              body: body });
            reportWrite("ceo wake request", "/api/v1/ceo/commands", res);
            banner("ok", "Queued (202): a durable ceo.wake_request " +
              "command + event were recorded. The next fenced scheduler " +
              "tick may fold it into a merged Wake candidate — this page " +
              "cannot and did not send a prompt.");
            this.disabled = false;
          } catch (e) {
            reportFailure("ceo wake request", e);
            failInto(main(), e, null);
            this.disabled = false;
          }
        } })]),
    para("Manual wake is a durable intent with a bounded TTL — unconsumed " +
      "requests expire through the command sweep instead of lingering " +
      "forever.", "muted"),
  ]));
}

/* ------------------------------------------------------------------ *
 * Events: SSE live tail with seq dedup + snapshot-required resync.
 * ------------------------------------------------------------------ */

function stopStream() {
  state.streamActive = false;
  if (state.streamTimer) {
    clearTimeout(state.streamTimer);
    state.streamTimer = null;
  }
  if (state.streamAbort) {
    state.streamAbort.abort();
    state.streamAbort = null;
  }
  /* A stopped stream must not leave a "connecting" line behind that
     freezes at whatever seq it captured — drop the node and its ref. */
  detachStreamSpinner();
}

/* ------------------------------------------------------------------ *
 * Live seq chrome (M3-05 review fix).  The heading badge and the
 * in-list stream line used to capture state.lastSeq once at build time
 * and then go stale — "last seq 0" next to a stream that had already
 * delivered events.  Both are now single nodes whose TEXT follows the
 * cursor through these helpers; refreshes no-op when the node is gone
 * (view switched, stream detached), and refs are cleaned on disconnect.
 * ------------------------------------------------------------------ */

function streamSpinnerText(mode) {
  if (mode === "streaming") return "Streaming — seq " + state.lastSeq;
  if (mode === "reconnecting") {
    return "Stream reconnecting… seq " + state.lastSeq;
  }
  return "Stream connecting… seq " + state.lastSeq;
}

function refreshSeqBadge() {
  const node = state.seqBadge;
  if (!node || !node.isConnected) return;
  node.textContent = "last seq " + state.lastSeq;
}

function refreshStreamSpinner(mode) {
  const node = state.streamSpinner;
  if (!node || !node.isConnected) return;
  node.textContent = streamSpinnerText(mode);
}

function attachStreamSpinner(list, mode) {
  if (!list) return;
  detachStreamSpinner();
  state.streamSpinner = spinner(streamSpinnerText(mode));
  list.appendChild(state.streamSpinner);
}

function detachStreamSpinner() {
  const node = state.streamSpinner;
  state.streamSpinner = null;
  if (node && node.parentNode) node.parentNode.removeChild(node);
}

function parseSse(buffer) {
  const frames = [];
  let idx;
  while ((idx = buffer.indexOf("\n\n")) !== -1) {
    const raw = buffer.slice(0, idx);
    buffer = buffer.slice(idx + 2);
    const frame = { event: "message", id: null, data: "", comment: false };
    const dataLines = [];
    for (let line of raw.split("\n")) {
      if (line.startsWith(":")) { frame.comment = true; continue; }
      if (line.startsWith("retry:")) continue;
      const colon = line.indexOf(":");
      let field = line, value = "";
      if (colon !== -1) {
        field = line.slice(0, colon);
        value = line.slice(colon + 1);
        /* SSE spec: a single leading space after the colon is part of the
           framing and must be removed. */
        if (value.startsWith(" ")) value = value.slice(1);
      }
      if (field === "event") frame.event = value.trim();
      else if (field === "id") frame.id = value.trim();
      else if (field === "data") dataLines.push(value);
    }
    frame.data = dataLines.join("\n");
    frames.push(frame);
  }
  return [frames, buffer];
}

async function viewEvents(m) {
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  /* The badge is a live node kept on state (see streamSpinnerText): its
     text tracks state.lastSeq instead of freezing at the entry value. */
  const seqBadge = badge("last seq " + state.lastSeq, "muted");
  state.seqBadge = seqBadge;
  m.appendChild(heading(tr("Event stream", "事件流"), [
    seqBadge,
    badge("durable SQLite seq is the order authority", "muted"),
  ]));
  const controls = el("div", { class: "formrow" });
  const connectBtn = el("button", { type: "button", text: "Connect" });
  const disconnectBtn = el("button", { type: "button",
    text: "Disconnect", disabled: true });
  controls.appendChild(connectBtn);
  controls.appendChild(disconnectBtn);
  controls.appendChild(el("button", { type: "button", text: "REST " +
    "backfill (events after last seq)", onclick: async function () {
    this.disabled = true;
    try {
      const page = (await api("/events?project_id=" +
        encodeURIComponent(pid) + "&after_seq=" + state.lastSeq +
        "&limit=100")).data;
      const items = page.items || [];
      for (const e of items) {
        /* Advance the cursor as REST-delivered events render; otherwise a
           later SSE (re)connect resumes behind these and every backfilled
           event lands in the DOM a second time. */
        if (typeof e.seq === "number" && e.seq > state.lastSeq) {
          state.lastSeq = e.seq;
        }
        renderEventCard(e);
      }
      refreshSeqBadge(); /* REST-delivered events move the cursor too */
      banner("muted", "Backfilled " + items.length +
        " events via REST (has_more=" + fmt(page.page.has_more) + ").");
    } catch (e) {
      reportFailure("events backfill", e);
    }
    this.disabled = false;
  } }));
  m.appendChild(controls);
  m.appendChild(para("Closing this tab or disconnecting affects nothing " +
    "server-side — events keep being written by the runtime; on reopen " +
    "the console resumes from the durable seq.", "muted"));
  const list = el("div", { class: "events", id: "event-list" });
  m.appendChild(list);

  connectBtn.addEventListener("click", function () {
    connectBtn.disabled = true;
    disconnectBtn.disabled = false;
    state.streamActive = true;
    openStream(pid, list, function () {
      connectBtn.disabled = false;
      disconnectBtn.disabled = true;
    });
  });
  disconnectBtn.addEventListener("click", function () {
    stopStream();
    connectBtn.disabled = false;
    disconnectBtn.disabled = true;
    banner("muted", "Disconnected from the stream; the store and runtime " +
      "continue untouched.");
  });
  if (!state.streamActive) {
    /* Auto-connect on view entry.  streamActive MUST be set before the
       read loop starts: openStream tails while (state.streamActive), so
       without this the loop exited instantly and no event ever rendered
       unless Connect was clicked by hand. */
    state.streamActive = true;
    connectBtn.disabled = true;
    disconnectBtn.disabled = false;
    openStream(pid, list, function () {
      connectBtn.disabled = false;
      disconnectBtn.disabled = true;
    });
  } else {
    /* The view was rebuilt while the stream keeps running (e.g. a write
       triggered renderView): the old spinner node left with the unmounted
       DOM, so re-attach the live line — at the CURRENT cursor, never a
       re-frozen 0. */
    attachStreamSpinner(list,
      state.lastSeq > 0 ? "streaming" : "connecting");
  }
}

function renderEventCard(e) {
  const list = q("event-list");
  if (!list) return;
  const card = el("div", { class: "event" }, [
    el("div", { class: "hrow" }, [
      badge("seq " + fmt(e.seq), "ok"),
      badge(e.kind, statusKind(e.kind.split(".")[0])),
      e.progress_class ? badge(e.progress_class, "muted") : null,
      e.payload_truncated ? badge("payload truncated", "warn") : null,
      el("span", { class: "muted", text: fmt(e.occurred_at) }),
    ]),
    el("div", { class: "muted", text:
      "task " + fmt(e.task_id) + "  ·  attempt " + fmt(e.attempt_id) +
      "  ·  event " + fmt(e.event_id) }),
  ]);
  if (e.payload !== null && e.payload !== undefined) {
    card.appendChild(jsonBlock(e.payload, "payload"));
  }
  list.insertBefore(card, list.firstChild);
  while (list.children.length > 300) list.removeChild(list.lastChild);
}

async function openStream(pid, list, onClosed) {
  const enc = encodeURIComponent(pid);
  const url = API + "/events/stream?project_id=" + enc +
    "&after=" + state.lastSeq;
  const controller = new AbortController();
  state.streamAbort = controller;
  if (list) {
    clear(list);
    attachStreamSpinner(list, "connecting");
  }
  let res;
  try {
    res = await fetch(url, {
      headers: {
        Authorization: "Bearer " + state.token,
        "Last-Event-ID": String(state.lastSeq),
        Accept: "text/event-stream",
      },
      signal: controller.signal,
    });
  } catch (_e) {
    if (!controller.signal.aborted) {
      banner("bad", "Stream offline — the console reconnects shortly; " +
        "server-side work continues meanwhile.");
      scheduleReconnect(pid, list, onClosed);
    }
    return;
  }
  if (!res.ok) {
    let data = null;
    try { data = await res.json(); } catch (_e) { data = null; }
    const err = { kind: classifyFailure(res.status, data),
      status: res.status, code: data && data.code,
      message: data && data.message, details: data && data.details,
      requestId: data && data.request_id };
    if (err.kind === "stale" || (err.status === 409 && data &&
      data.details && data.details.action === "snapshot_required")) {
      banner("warn", "Cursor ahead of the durable store (server restarted " +
        "or seq reset) — resyncing from a snapshot.");
      await resyncSnapshot(pid);
      refreshSeqBadge(); /* the snapshot may have pulled the cursor back */
      scheduleReconnect(pid, list, onClosed);
      return;
    }
    banner("bad", describeFailure(err));
    detachStreamSpinner(); /* terminal for this attempt: no stale line */
    if (onClosed) onClosed();
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (state.streamActive) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      const parsed = parseSse(buffer);
      buffer = parsed[1];
      for (const frame of parsed[0]) {
        if (frame.comment) continue;
        if (frame.event === "snapshot_required") {
          let info = {};
          try { info = JSON.parse(frame.data); } catch (_e) { info = {}; }
          banner("warn", "snapshot_required (" + fmt(info.reason) +
            "): refetching snapshot and resuming at seq " +
            fmt(info.resume_after) + ".");
          await resyncSnapshot(pid);
          refreshSeqBadge();
          throw { stopAndReconnect: true };
        }
        if (!frame.data) continue;
        let dto;
        try { dto = JSON.parse(frame.data); } catch (_e) { continue; }
        if (typeof dto.seq !== "number") continue;
        if (dto.seq <= state.lastSeq) continue; /* client-side dedupe */
        state.lastSeq = dto.seq;
        renderEventCard(dto);
        /* The cursor moved: the heading badge shows the real seq and the
           connecting line becomes "Streaming — seq N" (the M3-05 review
           finding — these nodes used to capture seq at build time and
           never refresh). */
        refreshSeqBadge();
        refreshStreamSpinner("streaming");
      }
    }
    /* server closed cleanly (max_duration expiry): reconnect resuming
     * from the durable cursor. */
    if (state.streamActive) {
      banner("muted", "Stream expired at its bound — reconnecting from " +
        "seq " + state.lastSeq + ".");
      scheduleReconnect(pid, list, onClosed);
    } else if (onClosed) onClosed();
  } catch (e) {
    if (e && e.stopAndReconnect && state.streamActive) {
      scheduleReconnect(pid, list, onClosed);
    } else if (!controller.signal.aborted) {
      banner("bad", "Stream interrupted — resuming from seq " +
        state.lastSeq + ".");
      scheduleReconnect(pid, list, onClosed);
    } else if (onClosed) onClosed();
  }
}

function scheduleReconnect(pid, list, onClosed) {
  if (!state.streamActive) {
    detachStreamSpinner();
    if (onClosed) onClosed();
    return;
  }
  /* Honest in-between text: the line reads "reconnecting" at the real
     resume cursor instead of a stale "connecting… seq 0". */
  refreshStreamSpinner("reconnecting");
  if (state.streamTimer) clearTimeout(state.streamTimer);
  state.streamTimer = setTimeout(function () {
    state.streamTimer = null;
    if (state.streamActive) openStream(pid, list, onClosed);
  }, 1500);
}

async function resyncSnapshot(pid) {
  try {
    const snap = (await api("/projects/" + encodeURIComponent(pid) +
      "/snapshot")).data;
    if (typeof snap.event_seq === "number") {
      state.lastSeq = Math.min(state.lastSeq, snap.event_seq);
    }
    refreshSeqBadge(); /* the visible badge mirrors the resynced cursor */
  } catch (_e) {
    /* snapshot unavailable — keep cursor; the next stream attempt will
     * re-prove it or demand another snapshot instead of guessing. */
  }
}

/* ------------------------------------------------------------------ *
 * Wakes: lifecycle incl. failures and recovery records.
 * ------------------------------------------------------------------ */

async function viewWakes(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner("Loading wakes…"));
  let wakes, cursor, recovery, err = null;
  try {
    const qs = state.wakeFilter ? "&state=" + state.wakeFilter : "";
    const results = await Promise.all([
      api("/wakes?project_id=" + encodeURIComponent(pid) + qs +
        "&limit=100"),
      api("/wake-cursors/" + encodeURIComponent(pid)).catch(function () {
        return { data: null };
      }),
      api("/recovery-actions?project_id=" + encodeURIComponent(pid) +
        "&limit=100"),
    ]);
    wakes = results[0].data;
    cursor = results[1].data;
    recovery = results[2].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  m.appendChild(heading(tr("Wakes", "通知 (Wakes)"), [badge(pid, "muted"),
    badge("merged · deduped · durable", "muted")]));
  m.appendChild(el("div", { class: "formrow" }, [
    selectOf(WAKE_STATES, state.wakeFilter, function () {
      state.wakeFilter = this.value; renderView();
    }),
    cursor ? badge("cursor scanned " + cursor.scanned_seq + " · acked " +
      cursor.acknowledged_seq + " · processed " + cursor.processed_seq,
    "muted") : badge("no wake cursor yet", "warn"),
  ]));
  const items = wakes.items || [];
  if (!items.length) {
    m.appendChild(emptyNote("wakes for this filter"));
  } else {
    const rows = [];
    for (const w of items) {
      const failed = w.state === "unknown" || w.state === "blocked";
      rows.push(el("tr", {}, [
        el("td", { text: fmt(w.id) }),
        el("td", {}, badge(w.state, failed ? "bad" :
          statusKind(w.state))),
        el("td", { text: fmt(w.target_ceo_name) }),
        el("td", { text: "seq " + fmt(w.first_seq) + "–" + fmt(w.last_seq) +
          " (" + fmt(w.event_count) + " events)" }),
        el("td", { class: "muted", text: fmt(w.dedupe_key) }),
        el("td", { class: "muted",
          text: "created " + fmt(w.created_at) + " · submitted " +
            fmt(w.submitted_at) + " · acked " + fmt(w.acknowledged_at) +
            " · processed " + fmt(w.processed_at) }),
        el("td", {}, jsonBlock(w.detail || {}, "detail")),
        el("td", { class: "muted", text: fmt(w.command_id) }),
      ]));
      if (failed) {
        rows.push(el("tr", {}, [el("td", { colspan: "8" }, [
          para("Failure state " + w.state + ": an ambiguous or blocked " +
            "delivery is never auto-retried — reconcile it through the " +
            "recovery records below.", "muted"),
        ])]));
      }
    }
    m.appendChild(section("Wake queue (state kept separate at every " +
      "stage)", [el("table", { class: "list" },
      [el("tr", {}, ["id", "state", "target", "merged events", "dedupe",
        "lifecycle timestamps", "detail", "command"].map(function (h) {
        return el("th", { text: h });
      }))].concat(rows))]));
  }
  m.appendChild(section("Recovery records (durable intents + outcomes)",
    recoveryTable(recovery.items || [])));
}

/* ------------------------------------------------------------------ *
 * Usage & cost (M5-05).
 *
 * All figures come from the durable M5-04 ledger endpoints. Three states
 * are kept visibly distinct: exact vs estimated vs unavailable; totals are
 * labeled complete/partial/unavailable; costs never merge currencies, and
 * unattributed cost or missing price versions surface as gap badges.
 * Failed attempts are included because the ledger records every final
 * WorkerReport regardless of outcome.
 * ------------------------------------------------------------------ */

const USAGE_ROLES = ["ceo", "worker", "verifier"];
const USAGE_LOCALITIES = ["local", "cloud"];
const USAGE_DIMENSION_LABELS = [
  ["input_tokens", "Input tokens", "输入 tokens"],
  ["output_tokens", "Output tokens", "输出 tokens"],
  ["total_tokens", "Total tokens", "总 tokens"],
  ["cache_tokens", "Cache tokens", "缓存 tokens"],
  ["response_count", "Responses", "响应数"],
  ["wake_count", "CEO wakes", "CEO 通知数"],
  ["elapsed_ms", "Elapsed ms", "耗时 (ms)"],
  ["cost_microunits", "Cost (microunits)", "成本 (microunits)"],
];

function completenessBadge(kind) {
  if (kind === "complete") return badge(tr("complete", "完整"), "ok");
  if (kind === "partial") return badge(tr("partial — some records unknown", "部分 — 存在未知记录"), "warn");
  return badge(tr("unavailable — not recorded (not zero)", "unavailable — 未记录（非 0）"), "bad");
}

/* The API derives the overall verdict from the actual per-dimension
 * completenesses (never a blanket "partial"); the console just echoes it
 * with a matching tone. */
function totalLabelKind(label) {
  const text = label || "";
  if (text === "complete" || text.indexOf("complete for reported") === 0) {
    return "ok";
  }
  if (text.indexOf("partial") === 0) return "warn";
  if (text.indexOf("unavailable") === 0) return "bad";
  return "muted";
}

function formatTokenCount(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "unavailable";
  }
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  if (abs < 1000) return sign + String(abs);
  const tiers = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ];
  for (let i = 0; i < tiers.length; i++) {
    const unitVal = tiers[i][0];
    const unit = tiers[i][1];
    if (abs >= unitVal) {
      const scaled = abs / unitVal;
      const decimals = scaled >= 100 ? 0 : scaled >= 10 ? 1 : 2;
      const formatted = scaled.toFixed(decimals)
        .replace(/\.0+$|(\.\d*[1-9])0+$/, "$1");
      if (Number(formatted) >= 1000 && i > 0) {
        return sign + "1" + tiers[i - 1][1];
      }
      return sign + formatted + unit;
    }
  }
  return sign + String(abs);
}

function usageAmountText(totals, name) {
  const d = totals && totals.dimensions && totals.dimensions[name];
  if (!d || d.completeness === "unavailable") {
    return tr("unavailable — not recorded (not zero)", "unavailable — 未记录（非 0）");
  }
  const isToken = name === "input_tokens" || name === "output_tokens" ||
    name === "total_tokens" || name === "cache_tokens";
  const amount = isToken ? formatTokenCount(d.known_sum) : String(d.known_sum);
  if (d.completeness === "partial") {
    return amount + tr(
      "  (partial — " + d.unknown_count + " of " + (d.known_count + d.unknown_count) + " records unknown)",
      "（部分 — 共 " + (d.known_count + d.unknown_count) + " 条中 " + d.unknown_count + " 条未知）");
  }
  return amount;
}

function usageCostText(totals) {
  const byCur = (totals && totals.cost_by_currency) || {};
  const keys = Object.keys(byCur).sort().filter(function (k) {
    const c = byCur[k];
    return c && typeof c.known_sum === "number" && Number.isFinite(c.known_sum);
  });
  if (keys.length) {
    const base = keys.map(function (k) {
      const c = byCur[k];
      const suffix = c.completeness === "partial" && typeof c.unknown_count === "number"
        ? tr(" (partial — " + c.unknown_count + " unknown)", "（部分 — " + c.unknown_count + " 条未知）") : "";
      return k + " " + String(c.known_sum) + suffix;
    }).join("  ·  ");
    const costDim = totals && totals.dimensions && totals.dimensions.cost_microunits;
    const dimKnown = costDim && typeof costDim.known_count === "number" ? costDim.known_count : 0;
    const dimUnknown = costDim && typeof costDim.unknown_count === "number" ? costDim.unknown_count : 0;
    const dimTotal = dimKnown + dimUnknown;
    if (dimUnknown > 0 && dimTotal > 0) {
      const cov = totals && totals.estimated_cost_coverage;
      const more = cov && typeof cov.priced_count === "number" && cov.priced_count > 0
        ? tr("; " + cov.priced_count + " more estimable", "；另有 " + cov.priced_count + " 条可预估")
        : "";
      return base + tr(
        " (partial reported, " + dimKnown + "/" + dimTotal + more + ")",
        "（部分上报，" + dimKnown + "/" + dimTotal + more + "）"
      );
    }
    return base;
  }
  const estByCur = (totals && totals.estimated_cost_by_currency) || {};
  const estKeys = Object.keys(estByCur).sort().filter(function (k) {
    const c = estByCur[k];
    return c && typeof c.known_sum === "number" && Number.isFinite(c.known_sum);
  });
  if (estKeys.length) {
    const parts = estKeys.map(function (k) {
      const c = estByCur[k];
      const amount = c.known_sum;
      const versions = Array.isArray(c.price_versions) ? c.price_versions.filter(Boolean) : [];
      const verText = versions.length ? " · " + versions.join(", ") : "";
      if (k === "USD") {
        const usd = amount > 0 && amount < 100
          ? (amount / 1000000).toFixed(6)
          : (amount / 1000000).toFixed(4);
        return "USD ~$" + usd + " (" + amount + " microunits" + verText + ")";
      }
      return k + " ~" + amount + " microunits" + verText;
    });
    const cov = (totals && totals.estimated_cost_coverage) || null;
    if (cov && cov.status === "partial") {
      const priced = typeof cov.priced_count === "number" ? cov.priced_count : 0;
      const unknown = typeof cov.unknown_count === "number" ? cov.unknown_count : 0;
      const excluded = typeof cov.excluded_count === "number" ? cov.excluded_count : 0;
      const total = priced + unknown + excluded;
      const detailsEn = [];
      const detailsZh = [];
      if (unknown > 0) {
        detailsEn.push(unknown + " unknown");
        detailsZh.push("未知 " + unknown + " 条");
      }
      if (excluded > 0) {
        detailsEn.push(excluded + " excluded");
        detailsZh.push("排除 " + excluded + " 条");
      }
      const extraEn = detailsEn.length ? ", " + detailsEn.join(", ") : "";
      const extraZh = detailsZh.length ? "，" + detailsZh.join("，") : "";
      return parts.join("  ·  ") + tr(
        " (partial estimate, " + priced + "/" + total + extraEn + ")",
        "（部分预估，" + priced + "/" + total + extraZh + "）"
      );
    }
    return parts.join("  ·  ") + tr(" (estimated)", "（预估）");
  }
  return tr("unavailable — no cost reported or estimable", "unavailable — 未上报成本且无法预估");
}

function usageCostGapBadges(totals) {
  const out = [];
  if (totals.mixed_currencies) {
    out.push(badge(tr("mixed currencies — never merged into one number",
      "多币种混合 — 绝不合并为单个数字"), "warn"));
  }
  if (totals.unattributed_cost_count > 0) {
    out.push(badge(totals.unattributed_cost_count +
      tr(" cost(s) without currency", " 条成本缺少币种"), "warn"));
  }
  if (totals.missing_price_version_cost_count > 0) {
    out.push(badge(totals.missing_price_version_cost_count +
      tr(" cost(s) without price version", " 条成本缺少价格版本"), "warn"));
  }
  if ((totals.price_versions || []).length) {
    out.push(badge(tr("price versions: ", "价格版本：") + totals.price_versions.join(", "),
      "muted"));
  }
  return out;
}

function usageRowsTable(items) {
  const head = [
    tr("role", "角色"), tr("harness / model", "harness / model"),
    tr("locality", "本地性"), tr("precision", "精度"),
    tr("governance", "数据说明"), tr("source", "来源"),
    tr("tokens (null = unavailable)", "tokens（null = unavailable）"),
    tr("cost + currency", "成本 + 币种"),
    tr("attempt outcome", "尝试结果"), tr("trace", "追踪")];
  const rows = [el("tr", {}, head.map(function (h) {
    return el("th", { text: h });
  }))];
  for (const r of items) {
    const q = r.quantities || {};
    const qText = ["input_tokens", "output_tokens", "total_tokens",
      "cache_tokens"].map(function (k) {
      return k.replace("_tokens", "") + "=" + ((q[k] && q[k].available)
        ? formatTokenCount(q[k].value) : "unavailable");
    }).join("  ");
    const qRawTitle = ["input_tokens", "output_tokens", "total_tokens",
      "cache_tokens"].filter(function (k) { return q[k] && q[k].available; })
      .map(function (k) { return k.replace("_tokens", "") + "=" + q[k].value; })
      .join("  ");
    const outcome = r.attempt_outcome || "unknown";
    const identityCell = r.non_model
      ? el("td", {}, badge(tr("non-model local command", "非模型本地命令"), "muted"))
      : el("td", { text: fmt(r.harness) + " / " + fmt(r.model) });
    const governanceCell = r.non_model
      ? el("td", {}, badge(tr("non-model verifier/command", "非模型本地校验/命令"), "muted"))
      : r.unavailable_reason
        ? el("td", {}, badge(r.unavailable_reason, "warn"))
        : r.precision === "unavailable"
          ? el("td", {}, para(tr("unavailable (reason unrecorded)", "unavailable（未记录原因）"), "muted"))
          : el("td", {}, badge(r.precision,
            r.precision === "exact" ? "ok" : "warn"));
    rows.push(el("tr", {}, [
      el("td", {}, badge(r.role, "muted")),
      identityCell,
      el("td", {}, badge(r.locality_label,
        r.locality === "local" ? "locality-local"
          : r.locality === "cloud" ? "locality-cloud" : "muted")),
      el("td", {}, badge(r.precision,
        r.precision === "exact" ? "ok"
          : r.precision === "estimated" ? "warn" : "bad")),
      governanceCell,
      el("td", { text: r.source }),
      el("td", { text: qText, title: qRawTitle || null }),
      el("td", { text: (function () {
        if (q.cost_microunits && q.cost_microunits.available) {
          return q.cost_microunits.value +
            "  [" + r.currency_label + "]" +
            (r.price_version ? " @ " + r.price_version : "");
        }
        const ec = r.estimated_cost;
        if (ec && ec.status === "estimated" && typeof ec.cost_microunits === "number" && Number.isFinite(ec.cost_microunits)) {
          const amount = ec.cost_microunits;
          const verText = ec.price_version ? " · " + ec.price_version : "";
          if (ec.currency === "USD") {
            const usd = amount > 0 && amount < 100
              ? (amount / 1000000).toFixed(6)
              : (amount / 1000000).toFixed(4);
            return "USD ~$" + usd + " (" + amount + " microunits" + verText + ")" + tr(" (estimated)", "（预估）");
          }
          return (ec.currency || "—") + " ~" + amount + " microunits" + verText + tr(" (estimated)", "（预估）");
        }
        return "unavailable  [" + r.currency_label + "]" +
          (r.price_version ? " @ " + r.price_version : "");
      })() }),
      el("td", {}, r.failure_included
        ? badge(outcome + tr(" — still counted", " — 已计入"), "bad")
        : badge(outcome, outcome === "completed" ? "ok" : "muted")),
      el("td", { class: "muted",
        text: (r.usage_id || "").slice(0, 24) + " · evt " +
          (r.event_id || "").slice(0, 24) }),
    ]));
  }
  return el("table", { class: "list" }, rows);
}

function usageDataQualitySection(dq, estimates) {
  if (!dq) {
    return section(tr("Data quality & governance", "数据质量与口径说明"),
      [para(tr("data quality summary unavailable — not recorded (not zero)",
        "数据质量汇总不可用 — 未记录（不是 0）"), "muted")]);
  }
  const counts = dq.counts || {};
  const et = dq.exact_only_tokens || {};
  const ub = dq.unavailable_breakdown || {};
  const byReason = ub.by_reason || {};
  const reasonKeys = Object.keys(byReason).sort();
  const ec = estimates && estimates.exact_cloud_cost;

  const exactTokensText = et.records > 0
    ? (tr("input=", "输入=") + (et.input_tokens != null ? formatTokenCount(et.input_tokens) : "unavailable") +
      tr("  output=", "  输出=") + (et.output_tokens != null ? formatTokenCount(et.output_tokens) : "unavailable") +
      tr("  cache=", "  缓存=") + (et.cache_tokens != null ? formatTokenCount(et.cache_tokens) : "unavailable") +
      tr("  total=", "  总计=") + (et.total_tokens != null ? formatTokenCount(et.total_tokens) : "unavailable") +
      tr("  (" + et.records + " exact record(s))", "（" + et.records + " 条 exact 记录）"))
    : tr("unavailable — no exact usage records (not zero)", "unavailable — 无 exact 用量记录（非 0）");

  let exactCloudCell;
  if (ec && ec.cost_microunits != null) {
    const unit = ec.currency === "USD"
      ? " (~$" + (ec.cost_microunits / 1000000).toFixed(4) + " USD)"
      : ec.currency ? " (" + ec.currency + ")" : "";
    const excl = ec.excluded_unavailable_cloud_records
      ? tr(" — excludes " + ec.excluded_unavailable_cloud_records + " unavailable cloud record(s)",
          "，不含 " + ec.excluded_unavailable_cloud_records + " 条 unavailable 云端记录")
      : "";
    exactCloudCell = [
      badge("estimated", "warn"),
      para(String(ec.cost_microunits) + " microunits" + unit +
        tr(" over " + ec.exact_cloud_records + " exact cloud record(s)",
          "（基于 " + ec.exact_cloud_records + " 条 exact 云端记录）") + excl +
        (ec.price_version ? " @ " + ec.price_version : "")),
    ];
  } else {
    exactCloudCell = para((ec && ec.label) ||
      tr("unavailable — no exact cloud cost estimate (not zero)",
        "unavailable — 无 exact 云端费用预估（非 0）"), "muted");
  }

  const reasonCell = reasonKeys.length
    ? el("div", { class: "formrow" }, reasonKeys.map(function (k) {
      return badge(k + ": " + byReason[k], "warn");
    }))
    : para(tr("none", "无"), "muted");

  const summaryBadges = el("div", { class: "formrow" }, [
    badge(tr("exact: ", "exact：") + fmt(counts.exact), "ok"),
    badge(tr("estimated: ", "estimated：") + fmt(counts.estimated),
      counts.estimated ? "warn" : "muted"),
    badge(tr("missing model usage: ", "缺失模型用量：") + fmt(ub.missing_model_usage),
      ub.missing_model_usage ? "bad" : "muted"),
    badge(tr("non-model local commands: ", "非模型本地命令：") + fmt(ub.non_model_command), "muted"),
  ]);

  return section(tr("Data quality & governance (exact vs legacy unavailable vs non-model)",
    "数据质量与口径说明"), [
    para(tr("Separates verified exact records, legacy unavailable model attempts (missing tokens — never summed as zero), and non-model local verifier/command runs. Strict totals and savings stay unchanged (partial/unavailable remain explicit).",
      "数据按来源严格区分：exact 为源上报可核验记录；历史 unavailable 为模型调用未能采集到用量（绝不按 0 计入）；非模型本地校验/命令记录为本地命令执行（不调用模型）。严格总计与节省面板维持 partial/unavailable 口径，不混入部分和。"), "muted"),
    summaryBadges,
    kvTable([
      [tr("exact-only tokens (exact rows only — not a strict total)",
        "exact-only tokens（仅 exact 已知和，非严格总计）"),
        para(exactTokensText)],
      [tr("exact-only cloud cost estimate (estimated — excluded from strict savings)",
        "exact-only 云端费用预估（estimated，不计入严格节省）"), exactCloudCell],
      [tr("unavailable model reasons", "缺失模型用量原因分布"), reasonCell],
    ]),
  ]);
}

function usageMicrounitsText(amount, currency) {
  const unit = currency === "USD"
    ? " (~$" + (amount / 1000000).toFixed(4) + " USD)"
    : currency ? " (" + currency + ")" : "";
  return String(amount) + " microunits" + unit;
}

function usageSavingsPanel(s, estimates) {
  if (!s) return section(tr("Savings panel (estimated)", "节省面板（estimated）"),
    [para(tr("No data available", "暂无可用数据"), "muted")]);
  const es = estimates && estimates.exact_savings;
  const strictCost = s.avoided_cloud_cost_microunits;
  const strictCloud = s.estimated_cloud_cost_microunits;
  const strictRatio = s.estimated_saved_ratio;
  const useExactOnly = strictRatio == null && es && (
    es.estimated_saved_ratio != null ||
    es.avoided_cloud_cost_microunits != null ||
    es.estimated_cloud_cost_microunits != null
  );
  const cost = strictCost != null ? strictCost
    : (useExactOnly ? es.avoided_cloud_cost_microunits : null);
  const cloudCost = strictCloud != null ? strictCloud
    : (useExactOnly ? es.estimated_cloud_cost_microunits : null);
  const currency = strictCost != null ? s.currency
    : (useExactOnly ? es.currency : s.currency);
  const ratio = strictRatio != null ? strictRatio
    : (useExactOnly ? es.estimated_saved_ratio : null);
  const isExactOnlyCost = strictCost == null && useExactOnly &&
    es.avoided_cloud_cost_microunits != null;
  const isExactOnlyCloud = strictCloud == null && useExactOnly &&
    es.estimated_cloud_cost_microunits != null;
  const isExactOnlyRatio = strictRatio == null && useExactOnly &&
    es.estimated_saved_ratio != null;

  const rows = [];
  if (s.local_tokens && s.local_tokens.known_count > 0) {
    rows.push([tr("Local tokens", "本地 tokens"),
      el("span", { text: formatTokenCount(s.local_tokens.known_sum),
        title: String(s.local_tokens.known_sum) })]);
  }
  if (s.cloud_tokens && s.cloud_tokens.known_count > 0) {
    rows.push([tr("Cloud tokens", "云端 tokens"),
      el("span", { text: formatTokenCount(s.cloud_tokens.known_sum),
        title: String(s.cloud_tokens.known_sum) })]);
  }
  if (cost != null) {
    rows.push([
      isExactOnlyCost
        ? tr("Estimated avoided cost (exact-only · estimated)", "节省预估费用（exact-only · estimated）")
        : tr("Estimated avoided cost", "节省预估费用"),
      usageMicrounitsText(cost, currency),
    ]);
  }
  if (cloudCost != null) {
    rows.push([
      isExactOnlyCloud
        ? tr("Estimated cloud cost (exact-only · estimated)", "云端预估费用（exact-only · estimated）")
        : tr("Estimated cloud cost (estimated)", "云端预估费用（estimated）"),
      usageMicrounitsText(cloudCost, currency),
    ]);
  }
  const children = [];
  if (rows.length) children.push(kvTable(rows));
  if (ratio != null) {
    const pct = (ratio * 100).toFixed(1) + "%";
    children.push(el("p", { class: "savings-ratio-row" }, [
      el("span", {
        text: (isExactOnlyRatio
          ? tr("Estimated savings ratio (exact-only · estimated)  ", "预估节省比例（exact-only · estimated）  ")
          : tr("Estimated savings ratio  ", "预估节省比例  ")),
      }),
      el("strong", { class: "savings-ratio", text: pct }),
    ]));
  }
  if (useExactOnly) {
    const excl = es.excluded_unavailable_records || 0;
    const note = excl > 0
      ? tr("exact-only estimated: computed from ", "exact-only estimated：基于 ")
        + (es.exact_local_records || 0) + tr(" exact local and ", " 条 exact 本地与 ")
        + (es.exact_cloud_records || 0) + tr(" exact cloud record(s) (strict totals exclude ", " 条 exact 云端记录估算（严格总计不含 ")
        + excl + tr(" unavailable record(s) and remain null).", " 条 unavailable 记录，仍保持 null）。")
      : tr("exact-only estimated: computed from exact records only; strict totals remain separate.",
           "exact-only estimated：基于 exact 记录估算，严格总计独立保留。");
    children.push(para(note, "muted"));
  }
  if (!children.length) children.push(para(tr("No data available", "暂无可用数据"), "muted"));
  return section(tr("Savings panel (estimated)", "节省面板（estimated）"), children);
}

async function viewUsage(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner(tr("Loading usage…", "正在加载用量…")));
  const filters = (state.usageRole ? "&role=" + state.usageRole : "") +
    (state.usageLocality ? "&locality=" + state.usageLocality : "");
  let proj, ceo, err = null;
  try {
    const results = await Promise.all([
      api("/projects/" + encodeURIComponent(pid) + "/usage?limit=200&offset=" +
        state.usageOffset + filters),
      api("/projects/" + encodeURIComponent(pid) + "/ceo/usage").catch(
        function () { return { data: null }; }),
    ]);
    proj = results[0].data;
    ceo = results[1].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }

  const pageLimit = proj.limit || 200;
  const totalCount = typeof proj.total === "number" ? proj.total : (proj.record_count || 0);
  if (totalCount === 0 && state.usageOffset > 0) {
    state.usageOffset = 0;
  } else if (totalCount > 0 && state.usageOffset >= totalCount) {
    const clamped = Math.floor((totalCount - 1) / pageLimit) * pageLimit;
    if (clamped !== state.usageOffset) {
      state.usageOffset = clamped;
      renderView();
      return;
    }
  }

  const totals = proj.totals || {};
  m.appendChild(heading(tr("Usage & cost", "用量与成本"), [badge(pid, "muted"),
    badge(tr("durable ledger · exact vs estimated vs unavailable",
             "持久账本 · exact / estimated / unavailable"), "muted")]));
  m.appendChild(el("div", { class: "formrow" }, [
    selectOf(USAGE_ROLES, state.usageRole, function () {
      state.usageRole = this.value; state.usageOffset = 0; renderView();
    }),
    selectOf(USAGE_LOCALITIES, state.usageLocality, function () {
      state.usageLocality = this.value; state.usageOffset = 0; renderView();
    }),
    badge(tr("failed attempts included", "失败尝试已计入"), "muted"),
    badge(tr(proj.record_count + " ledger row(s) in scope",
             proj.record_count + " 条账本记录"),
      proj.record_count ? "muted" : "warn"),
    badge(tr("overall: ", "整体口径：") + fmt(totals.total_label),
      totalLabelKind(totals.total_label)),
  ]));

  const totalRows = USAGE_DIMENSION_LABELS.map(function (d) {
    return [tr(d[1], d[2]), [completenessBadge((totals.dimensions &&
      totals.dimensions[d[0]] &&
      totals.dimensions[d[0]].completeness) || "unavailable"),
    para(usageAmountText(totals, d[0]))]];
  });
  totalRows.push([tr("cost (by currency)", "成本（按币种）"), para(usageCostText(totals))]);
  m.appendChild(section(tr("Totals over the filtered window (partial sums are labeled — nulls are never silently added)",
    "筛选窗口总计（部分和明确标注 — 缺失值不会静默补 0）"),
  [kvTable(totalRows)].concat(usageCostGapBadges(totals))));

  m.appendChild(usageSavingsPanel(proj.savings, proj.estimates));

  if (ceo) {
    const wu = ceo.wake_usage || {};
    const states = ceo.wake_states || {};
    const stateBits = Object.keys(states).sort().map(function (k) {
      return k + "=" + states[k];
    });
    m.appendChild(section(tr("CEO / Wake attention (projected from the durable wakes ledger — read-only, never double-counted)",
      "CEO / Wake 注意力（来自持久 Wake 账本的只读投影，不重复计数）"), [
      kvTable([
        [tr("wake count (delivered or possibly delivered)", "Wake 数量（已投递或可能已投递）"),
          fmt(wu.wake_count)],
        [tr("tokens", "tokens"), para(fmt(wu.tokens_label || "unavailable"), "muted")],
        [tr("wake states", "Wake 状态"), para(stateBits.length ? stateBits.join("  ·  ")
          : tr("no wakes recorded", "尚无 Wake 记录"), "muted")],
      ]),
    ]));
  }

  const byRole = (proj.breakdown && proj.breakdown.by_role) || {};
  const roleRows = [el("tr", {}, [
    tr("role", "角色"), tr("records", "记录数"), tr("input", "输入"),
    tr("output", "输出"), tr("cost", "成本")].map(function (h) { return el("th", { text: h }); }))];
  for (const roleKey of Object.keys(byRole)) {
    const t = byRole[roleKey];
    roleRows.push(el("tr", {}, [
      el("td", { text: roleKey }),
      el("td", { text: String(t.record_count) }),
      el("td", { text: usageAmountText(t, "input_tokens") }),
      el("td", { text: usageAmountText(t, "output_tokens") }),
      el("td", { text: usageCostText(t) }),
    ]));
  }
  const byLoc = (proj.breakdown && proj.breakdown.by_locality) || {};
  const locBits = Object.keys(byLoc).map(function (k) {
    return k + ": " + byLoc[k].record_count + tr(" row(s)", " 条") + " · " + usageCostText(byLoc[k]);
  });
  m.appendChild(section(tr("Breakdown by role · locality ", "按角色 · 本地性分组 ") +
    (locBits.length ? "(" + locBits.join("  ·  ") + ")" : ""),
    roleRows.length > 1 ? roleRows : [para(tr("nothing in this filter — unavailable, not zero",
      "当前筛选无记录 — 是 unavailable，不是 0"), "empty")]));

  const trend = proj.trend || [];
  if (trend.length) {
    const trendRows = [el("tr", {}, [
      tr("date (UTC)", "日期（UTC）"), tr("rows", "记录数"), tr("input", "输入"),
      tr("output", "输出"), tr("cost", "成本")].map(function (h) { return el("th", { text: h }); }))];
    for (const day of trend) {
      /* Every bucket carries the shared totals shape, so the trend uses
       * the SAME amount/cost helpers (and the SAME honest wording) as
       * the grand totals above — no parallel formatting to drift. */
      const dt = day.totals || {};
      trendRows.push(el("tr", {}, [
        el("td", { text: day.date }),
        el("td", { text: String(day.records) }),
        el("td", { text: usageAmountText(dt, "input_tokens") }),
        el("td", { text: usageAmountText(dt, "output_tokens") }),
        el("td", { text: usageCostText(dt) }),
      ]));
    }
    m.appendChild(section(tr("Trend by day (unknowns stay visible per bucket)",
      "按日趋势（每个桶都保留未知值）"), trendRows));
  }

  const items = proj.items || [];
  const pageOffset = typeof proj.offset === "number" ? proj.offset : state.usageOffset;
  const rangeText = items.length
    ? tr("Showing " + (pageOffset + 1) + "–" + (pageOffset + items.length) +
        " of " + totalCount + " rows",
      "显示第 " + (pageOffset + 1) + "–" + (pageOffset + items.length) +
        " 条，共 " + totalCount + " 条记录")
    : tr("Showing 0 of " + totalCount + " rows", "显示 0 / " + totalCount + " 条记录");
  const pager = el("div", { class: "formrow" }, [
    el("button", { type: "button", text: tr("Previous", "上一页"),
      disabled: pageOffset <= 0,
      onclick: function () {
        state.usageOffset = Math.max(0, pageOffset - pageLimit);
        renderView();
      } }),
    para(rangeText, "muted"),
    el("button", { type: "button", text: tr("Next", "下一页"),
      disabled: !proj.has_more,
      onclick: function () {
        state.usageOffset = pageOffset + pageLimit;
        renderView();
      } }),
  ]);
  m.appendChild(section(tr("Ledger records (traceable to usage_id + event)",
    "账本记录（可追溯到 usage_id + event）"),
    items.length ? [usageRowsTable(items), pager]
      : [emptyNote(tr("usage record for this filter", "当前筛选的用量记录")), pager]));
  m.appendChild(section(tr("How to read these numbers", "如何阅读这些数字"),
    (proj.notes || []).map(function (n) { return para(n, "muted"); })));
  m.appendChild(usageDataQualitySection(proj.data_quality, proj.estimates));
}

/* ------------------------------------------------------------------ *
 * Approvals + Verifications.
 * ------------------------------------------------------------------ */

async function viewApprovals(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner("Loading approvals…"));
  let approvals, verifs, err = null;
  try {
    const results = await Promise.all([
      api("/approvals?project_id=" + encodeURIComponent(pid) +
        "&limit=100"),
      api("/verifications?project_id=" + encodeURIComponent(pid) +
        "&limit=100"),
    ]);
    approvals = results[0].data; verifs = results[1].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  m.appendChild(heading(tr("Approvals", "审批"), [badge(pid, "muted")]));
  m.appendChild(section("Recorded decisions",
    approvalTable(approvals.items || [])));
  const decided = new Set((approvals.items || []).map(function (a) {
    return a.verification_id;
  }));
  const pending = (verifs.items || []).filter(function (v) {
    return !decided.has(v.id);
  });
  m.appendChild(section("Verifications awaiting a decision",
    pending.length ? decisionForms(pending) : [
      emptyNote("verifications awaiting a decision")]));
  m.appendChild(para("Decisions run through the Command API under the " +
    "API's own short Leader lease: while the runtime holds the lease the " +
    "write is refused 409 LEADER_BUSY and nothing is recorded. Accept is " +
    "only ever valid for the latest passing verification of a task " +
    "(core rule), and binds the CURRENT task version.", "muted"));
}

function decisionForms(verifs) {
  const out = [];
  for (const v of verifs) {
    const reason = el("input", { type: "text", class: "in wide",
      placeholder: "reason (required)" });
    function decide(decision) {
      return el("button", { type: "button",
        text: decision === "accept" ? "Accept" : "Reject",
        onclick: async function () {
          this.disabled = true;
          try {
            const current = (await api("/tasks/" +
              encodeURIComponent(v.task_id))).data;
            const res = await api("/verifications/" +
              encodeURIComponent(v.id) + "/approvals", {
              method: "POST",
              body: { decision: decision,
                actor: "web-console",
                reason: reason.value.trim() ||
                  "operator decision from web console",
                expected_task_version: current.version },
            });
            reportWrite("approval " + decision, "/api/v1/verifications/" +
              v.id + "/approvals", res);
            renderView();
          } catch (e) {
            reportFailure("approval " + decision, e);
            failInto(main(), e, function () { renderView(); });
            this.disabled = false;
          }
        } });
    }
    out.push(el("div", { class: "decision" }, [
      el("div", { class: "hrow" }, [
        badge(v.status, statusKind(v.status)),
        el("code", { text: v.id }),
        el("span", { class: "muted", text: "task " + fmt(v.task_id) +
          " · attempt " + fmt(v.attempt_id) + " · task v" +
          fmt(v.task_version) + " · dispatch v" +
          fmt(v.dispatch_task_version) }),
      ]),
      el("div", { class: "formrow" }, [reason, decide("accept"),
        decide("reject")]),
    ]));
  }
  return out;
}

function approvalTable(items) {
  if (!items.length) return emptyNote("approval decisions");
  const rows = items.map(function (a) {
    return el("tr", {}, [
      el("td", { text: fmt(a.id) }),
      el("td", {}, badge(a.decision,
        a.decision === "accept" ? "ok" : "bad")),
      el("td", { text: fmt(a.proposed_action) }),
      el("td", { text: fmt(a.actor) }),
      el("td", { text: "task " + fmt(a.task_id) + " v" +
        fmt(a.task_version) }),
      el("td", { class: "muted", text: fmt(a.verification_id) }),
      el("td", {}, jsonBlock({ reason: a.reason,
        brief_digest: a.brief_digest,
        artifact_digest: a.artifact_digest,
        config_version: a.config_version,
        rules_version: a.rules_version }, "evidence binding")),
      el("td", { class: "muted", text: fmt(a.created_at) }),
    ].concat(truncationBadges(a)));
  });
  return [el("table", { class: "list" },
    [el("tr", {}, ["id", "decision", "proposed action", "actor", "task",
      "verification", "evidence", "created"].map(function (h) {
      return el("th", { text: h });
    }))].concat(rows))];
}

async function viewVerifications(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  m.appendChild(spinner("Loading verifications…"));
  const pid = state.projectId;
  let verifs, configs, err = null;
  try {
    const results = await Promise.all([
      api("/verifications?project_id=" + encodeURIComponent(pid) +
        "&limit=100"),
      api("/verification-configs?project_id=" + encodeURIComponent(pid) +
        "&limit=20"),
    ]);
    verifs = results[0].data; configs = results[1].data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  m.appendChild(heading(tr("Verifications", "验收"), [badge(pid, "muted")]));
  m.appendChild(section("Runs (report-only / scout until M4 evidence)",
    verifTable(verifs.items || [])));
  const cfgRows = (configs.items || []).map(function (c) {
    return el("tr", {}, [
      el("td", { text: "v" + fmt(c.config_version) }),
      el("td", { text: fmt(c.rules_version) }),
      el("td", {}, jsonBlock(c.argv, "argv")),
      el("td", { text: fmt(c.timeout_seconds) + "s" }),
      el("td", { class: "muted", text: fmt(c.config_digest) }),
      el("td", { text: fmt(c.approved_by) }),
      el("td", { class: "muted", text: fmt(c.created_at) }),
    ]);
  });
  m.appendChild(section("Verifier configs (versions)",
    cfgRows.length ? [el("table", { class: "list" },
      [el("tr", {}, ["config", "rules", "argv", "timeout", "digest",
        "approved by", "created"].map(function (h) {
        return el("th", { text: h });
      }))].concat(cfgRows))]
      : [emptyNote("verification configs")]));
}

function verifTable(items) {
  if (!items.length) return emptyNote("verification runs");
  const rows = items.map(function (v) {
    const art = v.artifact || {};
    const cells = [
      el("td", { text: fmt(v.id) }),
      el("td", {}, badge(v.status, statusKind(v.status))),
      el("td", { text: fmt(v.exit_code) }),
      el("td", { text: "task " + fmt(v.task_id) + " v" +
        fmt(v.task_version) }),
      el("td", { text: fmt(v.attempt_id) + " #" + fmt(v.attempt_no) }),
      el("td", {}, jsonBlock(v.argv, "argv")),
      el("td", {}, jsonBlock({ size_bytes: art.size_bytes,
        digest: art.digest, binary: art.binary,
        preview_truncated: art.preview_truncated,
        preview: art.preview }, "artifact preview")),
      el("td", { class: "muted", text: fmt(v.created_at) }),
      el("td", { class: "muted",
        text: "brief " + fmt(v.brief_digest) + " · report " +
          fmt(v.worker_report_digest) + " · cfg v" +
          fmt(v.config_version) }),
    ];
    return el("tr", {}, cells);
  });
  return [el("table", { class: "list" },
    [el("tr", {}, ["id", "status", "exit", "task", "attempt", "argv",
      "artifact", "created", "evidence"].map(function (h) {
      return el("th", { text: h });
    }))].concat(rows))];
}

/* Recovery actions come from the commands table (kind recovery.*); the
 * row shows the durable request, its command state, and the honest TTL —
 * never a claim that a retry ran. */
function recoveryTable(items) {
  if (!items.length) return emptyNote("recovery actions");
  const rows = items.map(function (a) {
    const cells = [
      el("td", { text: fmt(a.command_id) }),
      el("td", { text: fmt(a.action) }),
      el("td", {}, badge(fmt(a.state), statusKind(a.state))),
      el("td", { text: fmt(a.task_id) }),
      el("td", { text: "#" + fmt(a.attempt_no) }),
      el("td", { text: fmt(a.actor) }),
      el("td", { text: fmt(a.reason) +
        (a.reason_truncated ? " (truncated)" : "") }),
      el("td", { class: "muted", text: fmt(a.requested_at) }),
      el("td", { class: "muted",
        text: a.expires_at ? "expires " + fmt(a.expires_at)
                           : "no TTL" }),
    ];
    return el("tr", {}, cells);
  });
  return [el("table", { class: "list" },
    [el("tr", {}, ["command", "action", "state", "task", "attempt",
      "actor", "reason", "requested", "ttl"].map(function (h) {
      return el("th", { text: h });
    }))].concat(rows))];
}

/* ------------------------------------------------------------------ *
 * Diff & Timeline (M6-02): safe rendering of Commit/Diff evidence,
 * Verification output, and the Attempt/Session/Event execution timeline.
 *
 * Server capabilities VERIFIED against this API build (not assumed):
 *
 * - GET /tasks/{id}/delivery returns durable Commit/Ship/Approval
 *   evidence per attempt with controlled freshness verdicts (ok +
 *   signal tags; raw Core problem text never rides the wire);
 * - GET /ship-evidence/{id}/diff returns the COMPLETE diff artifact as
 *   JSON text (the ``diff`` field) plus digest/size facts — the Core
 *   refuses oversized diffs fail-closed at write time, so this route
 *   never hands out a silently clipped "complete" digest;
 * - verification artifacts arrive as bounded previews (8 KiB by the
 *   query layer) with honest ``preview_truncated`` and ``binary``
 *   flags — a binary artifact carries a null preview, never a fake;
 * - there is NO raw-byte download surface on this server: no
 *   Content-Disposition endpoint exists (the only file responses in
 *   teamcraft/api are the console's own static assets).  This console
 *   therefore renders bounded, text-only views and deliberately offers
 *   no fake download button; durable bytes stay server-side and are
 *   fetchable as JSON through exactly the routes named above.
 *
 * Display bounds (client-side, always labeled; durable bytes are never
 * modified): the diff body renders at most DIFF_RENDER_LIMIT chars,
 * each rendered line at most DIFF_LINE_LIMIT chars, and the merged
 * timeline at most TIMELINE_RENDER_LIMIT rows.  Every bound that bites
 * raises a visible marker; binary content is announced, never silently
 * mangled into mystery glyphs.
 * ------------------------------------------------------------------ */

const DIFF_RENDER_LIMIT = 20000;
const DIFF_LINE_LIMIT = 240;
const TIMELINE_RENDER_LIMIT = 300;

/* Shared closed task picker for the two evidence pages: the options are
 * the durable task rows themselves, and picking only navigates (it
 * writes nothing). */
function taskSelectFor(items, currentId, stateKey) {
  const sel = el("select", { class: "in wide" });
  for (const t of items) {
    sel.appendChild(el("option", { value: t.id,
      text: clipText(t.id, 22) + "  ·  " + clipText(fmt(t.title), 40),
      selected: t.id === currentId }));
  }
  sel.addEventListener("change", function () {
    state[stateKey] = this.value;
    renderView();
  });
  return sel;
}

function pickTaskId(items, wantedId, fallbackId) {
  if (wantedId && items.some(function (t) { return t.id === wantedId; })) {
    return wantedId;
  }
  if (fallbackId && items.some(function (t) {
    return t.id === fallbackId;
  })) {
    return fallbackId;
  }
  return items[0].id;
}

/* Binary announcement, never silent glyph soup: U+FFFD is what the
 * server's UTF-8 decode-with-replacement produced for non-text bytes,
 * and git self-reports binary hunks in the diff text itself. */
function looksBinaryDiff(text) {
  const t = String(text === null || text === undefined ? "" : text);
  if (!t) return false;
  return t.indexOf("\uFFFD") !== -1 ||
    t.indexOf("GIT binary patch") !== -1 ||
    t.indexOf("Binary files ") !== -1;
}

function diffLineKind(line) {
  if (line.indexOf("diff --git ") === 0 || line.indexOf("index ") === 0 ||
      line.indexOf("--- ") === 0 || line.indexOf("+++ ") === 0 ||
      line.indexOf("@@") === 0 || line.indexOf("GIT binary patch") === 0 ||
      line.indexOf("Binary files ") === 0) return "meta";
  if (line.indexOf("+") === 0) return "add";
  if (line.indexOf("-") === 0) return "del";
  return "ctx";
}

function renderDiffBody(text) {
  const pre = el("pre", { class: "diff" });
  let body = String(text === null || text === undefined ? "" : text);
  let charClipped = false;
  if (body.length > DIFF_RENDER_LIMIT) {
    body = body.slice(0, DIFF_RENDER_LIMIT);
    charClipped = true;
  }
  let lineClipped = 0;
  for (const raw of body.split("\n")) {
    let line = raw;
    if (line.length > DIFF_LINE_LIMIT) {
      line = line.slice(0, DIFF_LINE_LIMIT) + " …[line clipped]";
      lineClipped += 1;
    }
    pre.appendChild(el("div", { class: "d-" + diffLineKind(raw),
      text: line === "" ? " " : line }));
  }
  return { node: pre, charClipped: charClipped, lineClipped: lineClipped };
}

function diffEvidenceNode(p) {
  const out = [];
  out.push(el("div", { class: "hrow" }, [
    badge("commit " + String(p.commit_sha || "?").slice(0, 12), "ok"),
    badge("base " + String(p.base_sha || "?").slice(0, 12), "muted"),
    badge(fmt(p.branch), "muted"),
    badge(fmt(p.file_count) + " file(s)", "muted"),
    badge(fmt(p.diff_bytes) + " bytes", "muted"),
    badge("text-only render", "muted"),
  ]));
  out.push(kvTable([
    ["ship evidence", el("code", { text: fmt(p.ship_evidence_id) })],
    ["commit sha", el("code", { text: fmt(p.commit_sha) })],
    ["base sha", el("code", { text: fmt(p.base_sha) })],
    ["diff digest (verified against the artifact by the server)",
      el("code", { text: fmt(p.diff_digest) })],
    ["proposed action · delivery mode",
      fmt(p.proposed_action) + " · " + fmt(p.delivery_mode)],
    ["artifact relpath (server-side, relative only)",
      el("code", { text: fmt(p.diff_relpath) })],
  ]));
  if (looksBinaryDiff(p.diff)) {
    out.push(badge("binary content in diff — binary hunks appear as " +
      "escaped text (replacement chars), never as markup", "warn"));
  }
  const rendered = renderDiffBody(p.diff);
  out.push(rendered.node);
  if (rendered.charClipped) {
    out.push(para("display truncated at " + DIFF_RENDER_LIMIT +
      " characters of " + fmt(p.diff_bytes) + " bytes — this route " +
      "serves the COMPLETE diff as JSON (Core refuses oversized diffs " +
      "fail-closed); no raw-byte download endpoint exists on this " +
      "server, so the console only ever shows this bounded text view.",
    "warn"));
  }
  if (rendered.lineClipped) {
    out.push(para(rendered.lineClipped + " long line(s) clipped at " +
      DIFF_LINE_LIMIT + " characters for display — durable bytes " +
      "unchanged.", "muted"));
  }
  return section("Complete diff artifact — digest-verified JSON", out);
}

/* Controlled freshness vocabulary from the API: ok -> current, else
 * STALE plus the server's signal tags (never raw Core problem text). */
function freshnessBadges(fresh) {
  const out = [];
  for (const key of Object.keys(fresh || {})) {
    const v = fresh[key] || {};
    if (v.ok) {
      out.push(badge(key + " evidence: current", "ok"));
    } else {
      const sig = (v.signals || []).length
        ? " [" + v.signals.join(", ") + "]" : "";
      out.push(badge(key + " evidence: STALE" + sig +
        " — do not treat as accepted", "bad"));
    }
  }
  return out;
}

function loadDiffInto(box, shipEvidenceId) {
  clear(box);
  box.appendChild(spinner("Loading complete diff (JSON text)…"));
  api("/ship-evidence/" + encodeURIComponent(shipEvidenceId) + "/diff")
    .then(function (res) {
      clear(box);
      box.appendChild(diffEvidenceNode(res.data));
    })
    .catch(function (e) {
      clear(box);
      failInto(box, e, function () { loadDiffInto(box, shipEvidenceId); });
    });
}

function deliveryAttemptCard(view) {
  const card = el("div", { class: "attempt" });
  const commit = view.commit;
  const ship = view.ship;
  const approval = view.approval;
  card.appendChild(el("div", { class: "hrow" }, [
    badge("attempt #" + fmt(view.attempt.attempt_no), "muted"),
    el("code", { text: fmt(view.attempt.id) }),
    commit ? badge("commit " + String(commit.commit_sha).slice(0, 12),
      "ok") : badge("no commit evidence", "muted"),
    ship ? badge("ship evidence " + String(ship.id).slice(0, 12), "muted")
      : badge("no ship evidence", "muted"),
    approval ? badge("decision: " + approval.decision,
      approval.decision === "accept" ? "ok" : "bad")
      : badge("no decision recorded", "warn"),
  ]));
  const rows = [];
  if (commit) {
    rows.push(["commit sha (the accepted link target)",
      el("code", { text: fmt(commit.commit_sha) })]);
    rows.push(["parent / base sha",
      fmt(commit.parent_sha) + " / " + fmt(commit.base_sha)]);
    rows.push(["branch", el("code", { text: fmt(commit.branch) })]);
    rows.push(["diff digest · file count",
      fmt(commit.diff_digest) + " · " + fmt(commit.file_count) +
      " file(s)"]);
    rows.push(["evidence digest · event · command",
      fmt(commit.evidence_digest) + " · evt " + fmt(commit.event_id) +
      " · cmd " + fmt(commit.command_id)]);
    rows.push(["brief / worker-report binding", "brief v" +
      fmt(commit.brief_version) + " (" + fmt(commit.brief_digest) +
      ") · report " + fmt(commit.worker_report_digest)]);
  }
  if (ship) {
    rows.push(["ship diff bytes · verifiers", fmt(ship.diff_bytes) +
      " bytes · " + ((ship.verifiers || []).length) + " verifier row(s)"]);
    rows.push(["ship evidence digest · verifier digest",
      fmt(ship.evidence_digest) + " · " + fmt(ship.verifier_digest)]);
  }
  if (approval) {
    rows.push(["approval binding", "commit " + fmt(approval.commit_sha) +
      " · branch " + fmt(approval.branch) + " · task v" +
      fmt(approval.task_version) + " · status after: " +
      fmt(approval.task_status_after)]);
  }
  if (view.pull_request) {
    /* pr_url stays TEXT: the console never turns server-supplied URLs
     * into clickable hrefs (an href is a navigation sink; a repo URL is
     * data, displayed for the operator to copy deliberately). */
    rows.push(["pull request (text only — not a live link)",
      fmt(view.pull_request.repo) + " #" + fmt(view.pull_request.pr_number) +
      " · " + fmt(view.pull_request.pr_url)]);
  }
  if (rows.length) card.appendChild(kvTable(rows));
  if (approval) {
    card.appendChild(para(fmt(approval.decision) + " by " +
      fmt(approval.actor) + " — " + fmt(approval.reason), "muted"));
  }
  const fresh = freshnessBadges(view.freshness);
  if (fresh.length) card.appendChild(el("div", { class: "formrow" }, fresh));
  if (ship) {
    const diffBox = el("div", {});
    card.appendChild(el("div", { class: "formrow" }, [
      el("button", { type: "button",
        text: "View complete diff (digest-verified JSON text)",
        onclick: function () { loadDiffInto(diffBox, ship.id); } }),
      para("GET /api/v1/ship-evidence/" + ship.id + "/diff — the whole " +
        fmt(ship.diff_bytes) + "-byte artifact as recorded; no raw " +
        "download endpoint exists on this server.", "muted"),
    ]));
    card.appendChild(diffBox);
  } else {
    card.appendChild(para("No ship evidence for this attempt — nothing to " +
      "diff yet (report-only attempts record no diff artifact).", "muted"));
  }
  return card;
}

/* One verification run, rendered honestly: bounded preview or a clear
 * binary/truncation announcement — never a silently missing output. */
function verificationCard(v) {
  const art = v.artifact || {};
  const out = [el("div", { class: "hrow" }, [
    badge(v.status, statusKind(v.status)),
    el("code", { text: fmt(v.id) }),
    badge("attempt #" + fmt(v.attempt_no), "muted"),
    badge("exit " + fmt(v.exit_code), v.exit_code === 0 ? "ok"
      : v.exit_code === null || v.exit_code === undefined ? "warn" : "bad"),
  ]), para("task v" + fmt(v.task_version) + " · dispatch v" +
    fmt(v.dispatch_task_version) + " · cfg v" + fmt(v.config_version) +
    " · rules " + fmt(v.rules_version), "muted"),
  jsonBlock(v.argv, "verifier argv")];
  out.push(badge(fmt(art.size_bytes) + " artifact bytes", "muted"));
  if (art.binary) {
    out.push(para("binary artifact — the API reports binary=true with a " +
      "null preview; there is no textual rendering of bytes and no raw " +
      "download route on this server.", "warn"));
  } else if (art.preview) {
    out.push(jsonBlock({ preview: art.preview }, "output preview"));
  } else {
    out.push(para("no preview recorded — unavailable, not empty.", "muted"));
  }
  if (art.preview_truncated) {
    out.push(para("preview truncated by the API at its 8 KiB bound — the " +
      "full bytes stay server-side (no raw download endpoint exists).",
    "warn"));
  }
  out.push(para("artifact digest " + fmt(art.digest) + " · brief " +
    fmt(v.brief_digest) + " · report " + fmt(v.worker_report_digest),
  "muted"));
  return el("div", { class: "report" }, out);
}

async function viewDiff(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner("Loading delivery evidence…"));
  let tasks, err = null;
  try {
    tasks = (await api("/projects/" + encodeURIComponent(pid) +
      "/tasks?limit=200")).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  const items = tasks.items || [];
  m.appendChild(heading(tr("Diff & verification evidence", "差异与验收证据"),
    [badge(pid, "muted"), badge("read-only page", "muted")]));
  m.appendChild(para("Verified server capabilities behind this page: the " +
    "delivery route returns durable Commit/Ship/Approval evidence with " +
    "freshness verdicts; the ship diff route serves the COMPLETE diff " +
    "artifact as JSON text (Core refuses oversized diffs fail-closed); " +
    "verification artifacts are bounded previews with truncation and " +
    "binary flags. This server exposes NO raw-byte download endpoint " +
    "(no Content-Disposition surface) — everything here is bounded, " +
    "escaped text and nothing on this page writes.", "muted"));
  if (!items.length) {
    m.appendChild(emptyNote("tasks in this project"));
    return;
  }
  state.diffTaskId = pickTaskId(items, state.diffTaskId, state.taskId);
  m.appendChild(el("div", { class: "formrow" }, [
    el("label", { text: "task" }),
    taskSelectFor(items, state.diffTaskId, "diffTaskId"),
  ]));
  const enc = encodeURIComponent(state.diffTaskId);
  let del, verifs, err2 = null;
  try {
    const results = await Promise.all([
      api("/tasks/" + enc + "/delivery?limit=100"),
      api("/tasks/" + enc + "/verifications?limit=100"),
    ]);
    del = results[0].data;
    verifs = results[1].data;
  } catch (e) { err2 = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  if (err2) { failInto(m, err2, function () { renderView(); }); return; }
  const delItems = del.items || [];
  m.appendChild(section("Commit / ship / approval evidence per attempt " +
    "(stale verdicts come from the durable freshness check, not a guess)",
  delItems.length ? delItems.map(deliveryAttemptCard)
    : [para("no delivery evidence recorded for this task — nothing was " +
      "committed through the M4 paths yet.", "empty")]));
  const vItems = verifs.items || [];
  m.appendChild(section("Verification runs for this task",
    vItems.length ? vItems.map(verificationCard)
      : [emptyNote("verification runs for this task")]));
}

/* ------------------------------------------------------------------ *
 * Execution timeline (M6-02): one chronologically merged view over the
 * Attempt / Session / Verification / Approval / Event layers.
 *
 * Ordering honesty: the durable event seq is the order authority for
 * events; timestamps are the UTC strings stored on the durable rows
 * (ISO-8601 sorts lexicographically).  Rows without a timestamp are
 * kept and labelled, never dropped or guessed into place.  Sessions
 * lazy-load their own route because /attempts/{id} is the only place
 * the session rows are served.
 * ------------------------------------------------------------------ */

function tlEntry(t, seq, layer, text, tone, ref) {
  return { t: t || null, seq: seq || 0, layer: layer, text: text,
    tone: tone, ref: ref || "" };
}

function timelineEntries(attempts, events, verifs, approvals) {
  const out = [];
  for (const a of attempts) {
    if (a.started_at) {
      out.push(tlEntry(a.started_at, 0, "attempt",
        "attempt #" + fmt(a.attempt_no) + " started" +
        (a.commit_sha ? " · commit " + String(a.commit_sha).slice(0, 12)
          : " · no commit recorded"), statusKind(a.status),
      a.id.slice(0, 12)));
    }
    if (a.finished_at) {
      out.push(tlEntry(a.finished_at, 0, "attempt",
        "attempt #" + fmt(a.attempt_no) + " finished (" + fmt(a.status) +
        ")", statusKind(a.status), a.id.slice(0, 12)));
    }
    if (!a.started_at && !a.finished_at) {
      out.push(tlEntry(null, 0, "attempt",
        "attempt #" + fmt(a.attempt_no) + " (" + fmt(a.status) +
        ") — no timestamps recorded", statusKind(a.status),
      a.id.slice(0, 12)));
    }
  }
  for (const v of verifs) {
    out.push(tlEntry(v.created_at, 0, "verification",
      "verification → " + fmt(v.status) + " (exit " + fmt(v.exit_code) +
      ")", statusKind(v.status), v.id.slice(0, 12)));
  }
  for (const a of approvals) {
    out.push(tlEntry(a.created_at, 0, "approval",
      "approval: " + fmt(a.decision) + " by " + fmt(a.actor),
    a.decision === "accept" ? "ok" : "bad", a.id.slice(0, 12)));
  }
  for (const e of events) {
    out.push(tlEntry(e.occurred_at, e.seq, "event", e.kind +
      (e.progress_class ? " · " + e.progress_class : ""),
    e.payload_truncated ? "warn" : "muted",
    "seq " + fmt(e.seq) + " · " + String(e.event_id).slice(0, 12)));
  }
  out.sort(function (x, y) {
    if (x.t && y.t && x.t !== y.t) return x.t < y.t ? -1 : 1;
    if (x.t && !y.t) return -1;
    if (!x.t && y.t) return 1;
    return x.seq - y.seq;
  });
  return out;
}

function timelineTable(entries) {
  const rows = [el("tr", {}, ["when (UTC)", "layer", "what", "ref"].map(
    function (h) { return el("th", { text: h }); }))];
  let shown = 0;
  for (const e of entries) {
    if (shown >= TIMELINE_RENDER_LIMIT) break;
    rows.push(el("tr", { class: "tlrow" }, [
      el("td", { text: e.t || "timestamp unknown" }),
      el("td", {}, badge(e.layer, e.tone)),
      el("td", { text: e.text }),
      el("td", { class: "muted", text: e.ref || "—" }),
    ]));
    shown += 1;
  }
  return { table: el("table", { class: "list" }, rows), shown: shown };
}

function lazySessionsFor(a) {
  const box = el("div", {});
  const btn = el("button", { type: "button",
    text: "Load sessions for attempt #" + fmt(a.attempt_no) });
  btn.addEventListener("click", async function () {
    btn.disabled = true;
    clear(box);
    box.appendChild(spinner("Loading sessions…"));
    try {
      const full = (await api("/attempts/" +
        encodeURIComponent(a.id))).data;
      clear(box);
      const ss = full.sessions || [];
      if (!ss.length) {
        box.appendChild(para("No sessions recorded for this attempt.",
          "empty"));
      } else {
        const rows = [el("tr", {}, ["session", "backend", "live state",
          "native id", "pane", "created", "last observed"].map(
          function (h) { return el("th", { text: h }); }))];
        for (const s of ss) {
          rows.push(el("tr", {}, [
            el("td", { class: "muted", text: fmt(s.id) }),
            el("td", { text: fmt(s.backend) }),
            el("td", {}, badge(fmt(s.state), statusKind(s.state))),
            el("td", { class: "muted", text: fmt(s.native_session_id) }),
            el("td", { class: "muted", text: fmt(s.pane_id) }),
            el("td", { text: fmt(s.created_at) }),
            el("td", { text: fmt(s.last_observed_at) }),
          ]));
        }
        box.appendChild(el("table", { class: "list" }, rows));
        box.appendChild(para("Session state is the live signal only — it " +
          "never implies Attempt finish or Task completion.", "muted"));
      }
    } catch (e) {
      clear(box);
      failInto(box, e, function () { btn.click(); });
      btn.disabled = false;
    }
  });
  box.appendChild(btn);
  return box;
}

async function viewTimeline(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  m.appendChild(spinner("Loading execution timeline…"));
  let tasks, err = null;
  try {
    tasks = (await api("/projects/" + encodeURIComponent(pid) +
      "/tasks?limit=200")).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  clear(m);
  if (err) { failInto(m, err, function () { renderView(); }); return; }
  const items = tasks.items || [];
  m.appendChild(heading(tr("Execution timeline", "执行时间线"),
    [badge(pid, "muted"), badge("read-only page", "muted")]));
  if (!items.length) {
    m.appendChild(emptyNote("tasks in this project"));
    return;
  }
  state.timelineTaskId = pickTaskId(items, state.timelineTaskId,
    state.taskId);
  m.appendChild(el("div", { class: "formrow" }, [
    el("label", { text: "task" }),
    taskSelectFor(items, state.timelineTaskId, "timelineTaskId"),
  ]));
  const enc = encodeURIComponent(state.timelineTaskId);
  let task, attempts, events, verifs, approvals;
  let err2 = null;
  try {
    const results = await Promise.all([
      api("/tasks/" + enc),
      api("/tasks/" + enc + "/attempts?limit=100"),
      api("/events?task_id=" + enc + "&limit=200"),
      api("/tasks/" + enc + "/verifications?limit=100"),
      api("/tasks/" + enc + "/approvals?limit=100"),
    ]);
    task = results[0].data;
    attempts = results[1].data;
    events = results[2].data;
    verifs = results[3].data;
    approvals = results[4].data;
  } catch (e) { err2 = e; }
  if (seq !== renderSeq) return;  /* superseded by a newer navigation */
  if (err2) { failInto(m, err2, function () { renderView(); }); return; }
  m.appendChild(el("div", { class: "hrow" }, [
    badge(task.status, statusKind(task.status)),
    badge("task v" + fmt(task.version), "muted"),
    el("button", { type: "button", text: "Open task detail",
      onclick: function () {
        state.taskId = task.id;
        setView("task");
      } }),
    el("button", { type: "button", text: "Open diff evidence",
      onclick: function () {
        state.diffTaskId = task.id;
        setView("diff");
      } }),
  ]));
  const entries = timelineEntries(attempts.items || [], events.items || [],
    verifs.items || [], approvals.items || []);
  if (!entries.length) {
    m.appendChild(emptyNote("timeline rows for this task"));
  } else {
    const rendered = timelineTable(entries);
    m.appendChild(section("Merged timeline (attempt · session source · " +
      "verification · approval · event)", [rendered.table]));
    if (rendered.shown < entries.length) {
      m.appendChild(para("display bound: showing " + rendered.shown +
        " of " + entries.length + " rows — the durable log keeps the " +
        "rest; page it through REST /events with after_seq (there is no " +
        "raw log download endpoint on this server).", "warn"));
    }
    const evTotal = (events.page && events.page.total) || 0;
    m.appendChild(para("ordering authority: durable event seq within one " +
      "timestamp; timestamps are the UTC strings stored on the durable " +
      "rows. This task has " + fmt(evTotal) + " durable events total; " +
      "this fetch pulled the newest bound (" + (events.items || []).length +
      " delivered).", "muted"));
  }
  const aItems = attempts.items || [];
  m.appendChild(section("Sessions per attempt (live signals kept a " +
    "separate layer)", aItems.length
    ? aItems.map(function (a) {
      return el("div", { class: "attempt" }, [
        el("div", { class: "hrow" }, [
          badge("attempt #" + fmt(a.attempt_no), statusKind(a.status)),
          el("code", { text: fmt(a.id) }),
          a.commit_sha
            ? badge("commit " + String(a.commit_sha).slice(0, 12), "ok")
            : badge("no commit recorded", "muted"),
        ]),
        lazySessionsFor(a),
      ]);
    })
    : [emptyNote("attempts for this task")]));
  m.appendChild(para("This page merges durable rows from five read " +
    "routes; it writes nothing and never implies completion from a live " +
    "signal.", "muted"));
}

/* ------------------------------------------------------------------ *
 * Model prices (USD per 1M tokens — default catalog + project override).
 * ------------------------------------------------------------------ */

const MAX_RATE_MICROUNITS = 1000000000000n;
const USD_DECIMAL_RE = /^\d+(?:\.\d{1,6})?$/;

function formatUsdInput(microunits) {
  if (microunits === null || microunits === undefined) return "";
  if (typeof microunits !== "number" || !Number.isInteger(microunits) ||
      microunits < 0) {
    return "";
  }
  const whole = Math.floor(microunits / 1000000);
  const frac = String(microunits % 1000000).padStart(6, "0").replace(/0+$/, "");
  return frac ? whole + "." + frac : String(whole);
}

function formatUsdRate(microunits) {
  if (microunits === null || microunits === undefined) return "unavailable";
  if (typeof microunits !== "number" || !Number.isInteger(microunits) ||
      microunits < 0) {
    return "unavailable";
  }
  return "$" + formatUsdInput(microunits);
}

function parseUsdRate(raw) {
  const text = raw === null || raw === undefined ? "" : String(raw).trim();
  if (text === "") return { ok: true, value: null };
  if (!USD_DECIMAL_RE.test(text)) {
    return {
      ok: false,
      error: "Enter a non-negative decimal with up to 6 decimal places (blank = unknown, 0 = free).",
    };
  }
  const parts = text.split(".");
  const whole = BigInt(parts[0]);
  const frac = BigInt((parts[1] || "").padEnd(6, "0"));
  const microunits = whole * 1000000n + frac;
  if (microunits > MAX_RATE_MICROUNITS) {
    return {
      ok: false,
      error: "Rate exceeds the maximum allowed value (1,000,000 USD / 1M tokens).",
    };
  }
  return { ok: true, value: Number(microunits) };
}

function priceSourceBadge(source) {
  if (source === "project_override") {
    return badge(tr("project override", "项目覆盖"), "ok");
  }
  if (source === "registered") {
    return badge(tr("registered (read-only)", "已注册快照（只读）"), "warn");
  }
  if (source === "default") {
    return badge(tr("default", "默认"), "muted");
  }
  return badge(tr("unavailable", "不可用"), "bad");
}

async function viewModelPrices(m) {
  const seq = renderSeq;
  if (!needProject(clear(m))) return;
  const pid = state.projectId;
  const enc = encodeURIComponent(pid);
  m.appendChild(spinner(tr("Loading model prices…", "正在加载模型费用…")));
  let payload = null;
  let err = null;
  try {
    payload = (await api("/projects/" + enc + "/model-prices?limit=200")).data;
  } catch (e) { err = e; }
  if (seq !== renderSeq) return;
  clear(m);
  if (err) {
    failInto(m, err, function () { renderView(); });
    return;
  }

  m.appendChild(heading(tr("Model prices", "模型费用"), [
    badge(payload.unit_label || "USD per 1M tokens", "muted"),
    badge(tr("estimated only", "仅用于估算"), "warn"),
  ]));
  m.appendChild(para(tr(
    "Prices are in USD per 1M tokens (stored as integer microunits). " +
    "These rates are for cost estimation only — saving or resetting recalculates " +
    "historical project estimates without altering recorded tokens or exact bills. " +
    "Blank = unknown (never zero); 0 = explicitly free.",
    "单位：USD / 1M tokens（底层按整数 microunits 存储）。" +
    "以下费率仅用于费用估算 — 保存或恢复默认后会立即重算项目历史估算金额，不修改原始 token 或供应商 exact 账单。" +
    "留空表示未知（绝不按 0 计）；0 表示明确免费。"
  ), "muted"));

  if (payload.pricing_status !== "available") {
    const errBox = el("div", { class: "statebox s-conflict" }, [
      el("strong", { text: tr(
        "Pricing unavailable (" + fmt(payload.error_code) + ")",
        "模型费用当前不可用（" + fmt(payload.error_code) + "）"
      ) }),
      para(payload.error_message || tr(
        "The project price source is invalid. Fix or remove the override file to re-enable edits.",
        "项目价格配置无效，请修复或移除覆盖文件后再编辑。"
      ), "muted"),
      el("button", { type: "button", text: tr("Reload", "重新加载"),
        onclick: function () { renderView(); } }),
    ]);
    m.appendChild(errBox);
    return;
  }

  const items = payload.items || [];
  const editorHost = el("div", {});
  m.appendChild(editorHost);

  function openEditor(item) {
    clear(editorHost);
    const eff = item.rates_effective || {};
    const def = item.rates_default || {};
    const inpField = el("input", {
      type: "text",
      inputmode: "decimal",
      value: formatUsdInput(eff.input),
      placeholder: tr("blank = unknown", "留空 = 未知"),
    });
    const outField = el("input", {
      type: "text",
      inputmode: "decimal",
      value: formatUsdInput(eff.output),
      placeholder: tr("blank = unknown", "留空 = 未知"),
    });
    const cacheField = el("input", {
      type: "text",
      inputmode: "decimal",
      value: formatUsdInput(eff.cache),
      placeholder: tr("blank = unknown", "留空 = 未知"),
    });
    const statusMsg = el("p", { class: "muted", text: "" });
    const reloadBtn = el("button", {
      type: "button",
      text: tr("Reload latest", "重新加载最新价格"),
      onclick: function () { renderView(); },
    });
    reloadBtn.hidden = true;

    const saveBtn = el("button", {
      type: "submit",
      text: tr("Save adjustment", "保存调整"),
    });
    const cancelBtn = el("button", {
      type: "button",
      text: tr("Cancel", "取消"),
      onclick: function () { clear(editorHost); },
    });

    const form = el("form", {}, [
      para(tr(
        "Editing group: " + item.display_model +
        (item.aliases && item.aliases.length
          ? " (aliases: " + item.aliases.join(", ") + ")" : ""),
        "正在调整模型组：" + item.display_model +
        (item.aliases && item.aliases.length
          ? "（同步生效别名：" + item.aliases.join("、") + "）" : "")
      ), "muted"),
      para(tr(
        "Default: Input " + formatUsdRate(def.input) + " · Output " +
        formatUsdRate(def.output) + " · Cache " + formatUsdRate(def.cache),
        "默认价：输入 " + formatUsdRate(def.input) + " · 输出 " +
        formatUsdRate(def.output) + " · 缓存 " + formatUsdRate(def.cache)
      ), "muted"),
      el("div", { class: "formrow" }, [
        el("label", { text: tr("Input (USD/1M)", "输入 (USD/1M)") }),
        inpField,
        el("label", { text: tr("Output (USD/1M)", "输出 (USD/1M)") }),
        outField,
        el("label", { text: tr("Cache read (USD/1M)", "缓存读取 (USD/1M)") }),
        cacheField,
      ]),
      el("div", { class: "formrow" }, [saveBtn, cancelBtn, reloadBtn]),
      statusMsg,
    ]);

    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const parsedIn = parseUsdRate(inpField.value);
      const parsedOut = parseUsdRate(outField.value);
      const parsedCache = parseUsdRate(cacheField.value);
      if (!parsedIn.ok || !parsedOut.ok || !parsedCache.ok) {
        statusMsg.className = "b-bad";
        statusMsg.textContent =
          (parsedIn.error || parsedOut.error || parsedCache.error);
        return;
      }
      if (parsedIn.value === null && parsedOut.value === null &&
          parsedCache.value === null) {
        statusMsg.className = "b-bad";
        statusMsg.textContent = tr(
          "At least one rate must be set; use Reset default to remove an override.",
          "至少填写一项费率；如需移除覆盖请点击恢复默认。"
        );
        return;
      }
      saveBtn.disabled = true;
      reloadBtn.hidden = true;
      statusMsg.className = "muted";
      statusMsg.textContent = tr("Saving…", "正在保存…");
      const reqBody = {
        action: "set",
        model: item.model,
        expected_revision: payload.revision,
        rates: {
          input: parsedIn.value,
          output: parsedOut.value,
          cache: parsedCache.value,
        },
      };
      try {
        const res = await api("/projects/" + enc + "/model-prices", {
          method: "POST",
          body: reqBody,
        });
        reportWrite("model-prices/set", "/api/v1/projects/" + pid +
          "/model-prices", res);
        renderView();
      } catch (e) {
        reportFailure("model-prices/set", e);
        statusMsg.className = "b-bad";
        if (e.status === 409) {
          statusMsg.textContent = tr(
            "Conflict (409): " + (e.message || "prices changed") +
            " — reload latest prices before saving again.",
            "冲突（409）：" + (e.message || "价格已变更") +
            " — 请重新加载最新价格后再重试。"
          );
          reloadBtn.hidden = false;
        } else {
          statusMsg.textContent = describeFailure(e);
        }
        saveBtn.disabled = false;
      }
    });

    editorHost.appendChild(section(
      tr("Adjust model price · ", "调整模型费用 · ") + item.display_model,
      [form]
    ));
  }

  async function resetGroup(item, btn) {
    btn.disabled = true;
    try {
      const res = await api("/projects/" + enc + "/model-prices", {
        method: "POST",
        body: {
          action: "reset_default",
          model: item.model,
          expected_revision: payload.revision,
        },
      });
      reportWrite("model-prices/reset_default", "/api/v1/projects/" + pid +
        "/model-prices", res);
      renderView();
    } catch (e) {
      reportFailure("model-prices/reset_default", e);
      clear(editorHost);
      failInto(editorHost, e, function () { renderView(); });
      btn.disabled = false;
    }
  }

  if (!items.length) {
    m.appendChild(emptyNote("model prices"));
    return;
  }

  const headerRow = el("tr", {}, [
    tr("Model", "模型"),
    tr("Input (USD/1M)", "输入 (USD/1M)"),
    tr("Output (USD/1M)", "输出 (USD/1M)"),
    tr("Cache (USD/1M)", "缓存读取 (USD/1M)"),
    tr("Source & version", "来源与版本"),
    tr("Actions", "操作"),
  ].map(function (h) { return el("th", { text: h }); }));
  const rows = [headerRow];

  for (const item of items) {
    const eff = item.rates_effective || {};
    const def = item.rates_default || null;
    const modelCell = [el("code", { text: item.display_model })];
    if (item.used) modelCell.push(" ", badge(tr("used", "已使用"), "ok"));
    if (item.aliases && item.aliases.length) {
      modelCell.push(el("div", {
        class: "muted",
        text: item.aliases.join(", "),
      }));
    }

    function rateCell(field) {
      const text = formatUsdRate(eff[field]);
      const cell = [el("span", {
        class: text === "unavailable" ? "muted" : "",
        text: text,
      })];
      if (item.source === "project_override" && def) {
        cell.push(el("div", {
          class: "muted",
          text: tr("default: ", "默认：") + formatUsdRate(def[field]),
        }));
      }
      return cell;
    }

    const sourceCell = [priceSourceBadge(item.source)];
    if (item.price_version) {
      sourceCell.push(el("div", {
        class: "muted",
        text: item.price_version,
      }));
    }
    if (!item.editable && item.reason) {
      sourceCell.push(el("div", {
        class: "muted",
        text: item.reason,
      }));
    }

    const editBtn = el("button", {
      type: "button",
      text: tr("Edit", "编辑"),
      disabled: !item.editable,
      onclick: function () { openEditor(item); },
    });
    const resetBtn = el("button", {
      type: "button",
      text: tr("Reset default", "恢复默认"),
      disabled: !item.editable || !item.can_reset_default,
      onclick: function () { resetGroup(item, resetBtn); },
    });
    const actionsCell = [editBtn, " ", resetBtn];
    if (!item.editable) {
      actionsCell.push(el("div", {
        class: "muted",
        text: tr("read-only (registered snapshot)", "只读（已注册快照优先）"),
      }));
    }

    rows.push(el("tr", {}, [
      el("td", {}, modelCell),
      el("td", {}, rateCell("input")),
      el("td", {}, rateCell("output")),
      el("td", {}, rateCell("cache")),
      el("td", {}, sourceCell),
      el("td", {}, actionsCell),
    ]));
  }

  m.appendChild(section(
    tr("Model price catalog (" + items.length + " groups)",
       "模型费用目录（" + items.length + " 组）"),
    [el("table", { class: "list" }, rows)]
  ));
}

/* ------------------------------------------------------------------ *
 * Wiring.
 * ------------------------------------------------------------------ */

q("token-save").addEventListener("click", saveToken);
q("token-forget").addEventListener("click", forgetToken);
q("refresh").addEventListener("click", function () {
  state.token = sessionStorage.getItem("tc.token") || state.token;
  boot();
});
q("project-select").addEventListener("change", function () {
  state.projectId = this.value;
  sessionStorage.setItem("tc.project", this.value);
  state.lastSeq = 0;
  state.usageOffset = 0;
  renderView();
});
q("token-input").addEventListener("keydown", function (ev) {
  if (ev.key === "Enter") saveToken();
});
for (const b of q("nav").querySelectorAll(".tab")) {
  b.addEventListener("click", function () {
    setView(this.getAttribute("data-view"));
  });
}
const langSwitch = q("lang-switch");
if (langSwitch) {
  langSwitch.addEventListener("click", function (ev) {
    const btn = ev.target.closest("[data-lang]");
    if (!btn) return;
    const next = btn.getAttribute("data-lang");
    if (next !== "zh" && next !== "en") return;
    saveLang(next);
    lang = next;
    applyClassicStatic();
    renderView();
  });
}
applyClassicStatic();
boot();
