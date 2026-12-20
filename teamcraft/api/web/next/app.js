"use strict";

const $ = id => document.getElementById(id);
const pages = {overview:"项目总览", agents:"成员与运行参数", milestones:"里程碑与依赖", events:"事件与通知", usage:"用量与成本"};
const labels = {
  active:"执行中", running:"进行中", idle:"空闲", working:"工作中", done:"已完成",
  planned:"计划中", completed:"已完成", pending:"待处理", submitted:"已提交",
  acknowledged:"已确认", processed:"已处理", blocked:"阻塞", failed:"失败",
  unknown:"未知", missing:"未发现", ready:"就绪", verifying:"待验收",
  ready_to_merge:"等待合并", needs_human:"需要人工处理", cancelled:"已取消",
  exited:"已退出", sending:"投递中", starting:"启动中", finished:"已结束"
};
let project = sessionStorage.getItem("tc.project") || "";
let view = "overview";
let data;
let version = 0;
let stream;
let refreshTimer;
let busy = false;
let filter = "";
const enc = encodeURIComponent;

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = String(text);
  if (cls) n.className = cls;
  return n;
}
function button(label, action, cls) {
  const b = el("button", label, cls);
  b.type = "button";
  b.onclick = action;
  return b;
}
function table(headings, rows) {
  if (!rows.length) return el("p", "暂无记录", "empty");
  const shell = el("div", null, "scroll");
  const t = el("table");
  const header = t.createTHead().insertRow();
  headings.forEach(h => header.append(el("th", h)));
  const body = t.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    values.forEach(v => row.insertCell().append(v ?? "—"));
  }
  shell.append(t);
  return shell;
}
function card(title, body, action) {
  const c = el("section", null, "card");
  const h = el("div", null, "card-head");
  h.append(el("h2", title));
  if (action) h.append(action);
  c.append(h, body);
  return c;
}
function status(s) {
  const color = ["failed","unknown","exited","missing"].includes(s) ? "bad" :
    ["blocked","pending","needs_human","verifying","submitted"].includes(s) ? "warn" : "ok";
  return el("span", labels[s] || s || "未上报", s ? "tag "+color : "muted");
}
function date(x) {
  if (!x) return "未记录";
  const d = new Date(x);
  return Number.isNaN(d.getTime()) ? "未记录" : d.toLocaleString("zh-CN", {hour12:false});
}
function fields(values) {
  const dl = el("dl");
  for (const [name,value] of values) dl.append(el("dt",name),el("dd",value ?? "未上报"));
  return dl;
}
function modal(title, content) {
  $("detail-title").textContent = title;
  $("detail-body").replaceChildren(content);
  if (!$("detail").open) $("detail").showModal();
}
function error(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}
async function api(path, opts={}) {
  const token = sessionStorage.getItem("tc.token") || "";
  const headers = {Authorization:"Bearer "+token, ...opts.headers};
  const r = await fetch("/api/v1"+path,{...opts, headers});
  if (!r.ok) {
    if (r.status === 401) $("connection").hidden = false;
    const problem = await r.json().catch(() => ({}));
    throw new Error(r.status+" · "+(problem.message || "请求失败"));
  }
  return r.json();
}
async function allPages(path, key="items") {
  const items = [];
  for (let offset=0;;) {
    const sep = path.includes("?") ? "&" : "?";
    const page = await api(path+sep+"limit=200&offset="+offset);
    items.push(...page[key]);
    if (!page.page.has_more || !page[key].length) return items;
    offset += page[key].length;
  }
}
function latestState(m) {
  if (m.observation_time && Date.now()-Date.parse(m.observation_time)<60000)
    return labels[m.observation_state] || m.observation_state;
  const saved = m.observation_time ? m.observation_state : m.session_state;
  return saved ? "历史 · "+(labels[saved] || saved) : "未观测";
}
function memberDetails(m) {
  const tokens = m.usage?.dimensions.total_tokens;
  const elapsed = m.started_at ? Math.floor(((m.finished_at ? Date.parse(m.finished_at) : Date.now())-Date.parse(m.started_at))/1000) : null;
  modal(m.name,fields([
    ["角色",m.role],["职责",m.responsibility],["会话状态",latestState(m)],
    ["观测时间",date(m.observation_time || m.last_observed_at)],["任务",m.task_title || m.task],
    ["任务状态",labels[m.task_status] || m.task_status],["执行状态",labels[m.attempt_status] || m.attempt_status],
    ["最近报告",date(m.last_report_at)],["运行框架",m.kind],["供应商",m.provider],
    ["配置模型",m.configured_model],["用量记录模型",m.reported_model],["推理强度",m.reasoning_effort],
    ["Token 总量",tokens?.available ? tokens.known_sum+(tokens.complete?"":"（部分记录）") : null],
    ["执行时长",Number.isFinite(elapsed) ? Math.max(0,elapsed)+" 秒" : null],
    ["启动超时",m.start_timeout_ms+" ms"],["只读",m.read_only?"是":"否"],["分支",m.branch],
    ["任务 ID",m.task_id],["执行 ID",m.attempt_id],["会话 ID",m.session_id]
  ]));
}
function membersTable(members) {
  return table(["成员","会话","当前任务","任务状态","模型","最近进展"], members.map(m => [
    button(m.name,()=>memberDetails(m),"link"),el("span",latestState(m),"session-label"),
    el("span",m.task_title || "未关联任务","task-preview"),
    status(m.task_status),el("code",m.model || "未上报"),date(m.last_report_at)
  ]));
}
function taskDetails(t) {
  const owners = data.members.filter(m=>m.task_id===t.id).map(m=>m.name);
  const upstream = t.depends_on.map(id=>data.tasks.get(id)?.title || id);
  modal(t.title, fields([["状态",labels[t.status] || t.status],["负责人",owners.join("、") || "未分配"],
    ["前置任务",upstream.join("、") || "无"],["阻塞路径",t.blocking_path.map(x=>x.title).join(" ← ") || "无"],
    ["任务 ID",t.id]]));
}
function overview() {
  const metrics = el("div",null,"metrics");
  const counts = data.snapshot.counts;
  const blocked = data.nodes.filter(t=>t.blocked_by_dependencies || t.status==="blocked");
  const wc = counts.wakes_by_state;
  const current = data.stages.find(m=>m.status==="active") || data.stages.find(m=>m.status==="planned");
  for (const [name,value,info] of [
    ["团队成员",data.members.length,"已登记成员"],["运行任务",counts.tasks_by_status.running,"正在执行"],
    ["受阻任务",blocked.length,"含未满足的依赖"],["待 CEO 确认",wc.pending+wc.sending+wc.submitted,"含排队与投递中"]
  ]) {
    const m = el("div",null,"metric"+(name==="运行任务"?" accent":""));
    m.append(el("span",name),el("strong",value),el("small",info));
    metrics.append(m);
  }
  const stage = el("div",null,"block");
  if (current) stage.append(el("h3",current.title),el("p",current.task_counts.done+" / "+current.task_counts.total+" 项任务已验收"));
  else stage.textContent = data.stages.length ? "暂无进行中的里程碑" : "尚未建立项目里程碑";
  const attention = el("div",null,"block");
  attention.replaceChildren(...blocked.slice(0,3).map(t=>{
    const p=el("p");p.append(button(t.title,()=>taskDetails(t),"link"));return p;
  }));
  if (wc.unknown+wc.blocked) attention.append(button((wc.unknown+wc.blocked)+" 条通知需要对账",()=>navigate("events"),"link"));
  if (!attention.childElementCount) attention.textContent="当前没有阻塞任务或异常通知";
  const split=el("div",null,"split");
  split.append(card("当前里程碑",stage,button("查看计划",()=>navigate("milestones"))),card("需要关注",attention));
  return [metrics,card("成员运行状态",membersTable(data.members),button("查看成员",()=>navigate("agents"))),split,
    card("最近事件",eventsTable(data.events.slice(0,4)))];
}
function eventsTable(events) {
  return table(["记录时间","事件","关联任务"],events.map(x=>[
    date(x.occurred_at),button(x.kind,()=>modal(x.kind,el("pre",JSON.stringify(x,null,2))),"link"),
    data.tasks.get(x.task_id)?.title || x.task_id || "—"
  ]));
}
function editor(stage, assignment=false) {
  const form=el("form");
  const title=el("input"); title.required=true; title.value=stage?.title || "";
  const state=el("select");
  for (const v of ["planned","active","blocked","completed"]) state.append(new Option(labels[v],v));
  state.value=stage?.status || "planned";
  const tasks=el("select");
  for (const task of data.nodes) tasks.append(new Option(task.title,task.id));
  const input=(label,node)=>{const l=el("label",label);l.append(node);form.append(l);};
  if (assignment) input("选择要归入本阶段的任务",tasks);
  else {input("里程碑名称",title);input("阶段状态",state);}
  const submit=el("button","保存");
  const message=el("p",null,"bad");
  form.append(submit,message);
  let previousBody, key;
  const path="/projects/"+enc(project)+"/milestones"+(stage?"/"+enc(stage.id):"")+(assignment?"/tasks":"");
  form.onsubmit=async ev=>{
    ev.preventDefault();
    const body=JSON.stringify(assignment?{task_id:tasks.value}:{title:title.value.trim(),status:state.value});
    if (body!==previousBody) {key=crypto.randomUUID(); previousBody=body;}
    submit.disabled=true;
    try {
      await api(path,{method:stage&&!assignment?"PATCH":"POST",body,headers:{
        "Content-Type":"application/json","X-CSRF-Token":sessionStorage.getItem("tc.token"),"Idempotency-Key":key
      }});
      $("detail").close(); await refresh();
    } catch (err) {message.textContent=err.message;} finally {submit.disabled=false;}
  };
  modal(assignment?"关联任务":stage?"编辑里程碑":"新建里程碑",form);
}
function plans() {
  const list=el("div");
  const assigned=new Map();
  for (const m of data.stages) for (const t of m.tasks) assigned.set(t.id,m.title);
  for (const m of data.stages) {
    const item=el("section",null,"stage");
    const line=el("div",null,"row");
    const progress=el("progress"); progress.max=m.task_counts.total || 1;progress.value=m.task_counts.done;
    line.append(el("h3",m.title),status(m.status),progress,el("small",m.task_counts.done+"/"+m.task_counts.total+" 已验收"));
    item.append(line);
    if (m.description) item.append(el("p",m.description));
    const controls=el("div",null,"row");
    controls.append(button("编辑",()=>editor(m)),button("关联任务",()=>editor(m,true)));
    item.append(controls);
    if (m.tasks.length) item.append(table(["任务","状态","前置任务 / 阶段"],m.tasks.map(t=>[
      button(t.title,()=>taskDetails(data.tasks.get(t.id)),"link"),status(t.status),
      t.depends_on.map(id=>(data.tasks.get(id)?.title||id)+" · "+(assigned.get(id)||"未归档")).join("、") || "无"
    ])));
    list.append(item);
  }
  if (!list.childElementCount) list.append(el("p","尚未建立里程碑，可先创建阶段，再关联现有任务。","empty"));
  const rows=data.nodes.map(t=>[button(t.title,()=>taskDetails(t),"link"), assigned.get(t.id)||"未归档",
    t.assignees.map(a=>a.name).join("、") || "未分配",status(t.status),
    t.depends_on.map(id=>data.tasks.get(id)?.title||id).join("、")||"无"]);
  return [card("项目里程碑",list,button("新建里程碑",()=>editor())),card("任务与依赖",table(["任务","阶段","负责人","状态","依赖于"],rows))];
}
function activity() {
  const input=el("input");input.type="search";input.placeholder="筛选类型、任务或通知状态";input.value=filter;
  input.setAttribute("aria-label","筛选事件与通知");
  const ledger=el("div"), inbox=el("div");
  function apply() {
    const matches=(...fields)=>fields.join(" ").toLowerCase().includes(filter.toLowerCase());
    ledger.replaceChildren(eventsTable(data.events.filter(x=>matches(x.kind,x.task_id,x.attempt_id,data.tasks.get(x.task_id)?.title))));
    inbox.replaceChildren(table(["接收成员","投递状态","来源","更新时间"],data.wakes.filter(w=>matches(w.target_ceo_name,w.state,labels[w.state],w.dedupe_key)).map(w=>[
      w.target_ceo_name,status(w.state),button(w.dedupe_key,()=>modal("通知记录",fields([
        ["通知 ID",w.id],["记录事件数",w.event_count],["事件序号",w.first_seq+" – "+w.last_seq],
        ["提交",date(w.submitted_at)],["确认",date(w.acknowledged_at)],["处理",date(w.processed_at)],["说明",w.detail?.detail]
      ])),"link"),date(w.updated_at)
    ])));
  }
  input.oninput=()=>{filter=input.value;apply();};apply();
  return [input,card("CEO 通知",inbox),card("最近 100 条事件",ledger)];
}
/* -- Usage & cost (Lane A5) -------------------------------------------------
 * All figures come from the durable ledger endpoint (/projects/{id}/usage):
 * exact vs estimated vs unavailable stay visibly distinct, NULL is always
 * "未上报（非 0）".  The avoided cloud cost exists only as an estimate over
 * the effective price table. The panel omits missing estimates and only
 * shows a ratio when both sides are comparable.
 * Rendering stays createElement/textContent only (el/table helpers). */

function usageDimText(d) {
  if (!d || d.completeness === "unavailable") return "unavailable（未上报，非 0）";
  if (d.completeness === "partial") return d.known_sum + "（部分 — " + d.unknown_count + " 条未知）";
  return String(d.known_sum);
}
function usageQtyText(q) {
  return q && q.available ? String(q.value) : "unavailable";
}
function usageCostText(totals) {
  const by = (totals && totals.cost_by_currency) || {};
  const keys = Object.keys(by);
  if (!keys.length) return "unavailable";
  return keys.map(k => {
    const c = by[k];
    return k + " " + c.known_sum + (c.completeness === "partial" ? "（部分）" : "");
  }).join(" · ");
}
function usageGroupTable(bucket) {
  const keys = Object.keys(bucket || {}).sort();
  if (!keys.length) return el("p", "暂无分组记录", "empty");
  return table(["分组", "记录数", "输入 tokens", "输出 tokens", "总 tokens", "成本（按币种）"],
    keys.map(k => {
      const t = bucket[k];
      return [el("code", k), String(t.record_count),
        usageDimText(t.dimensions.input_tokens), usageDimText(t.dimensions.output_tokens),
        usageDimText(t.dimensions.total_tokens), usageCostText(t)];
    }));
}
function usageExactVal(v) {
  return v == null ? "unavailable（未上报，非 0）" : String(v);
}
function usageDataQualityCard(dq, estimates) {
  if (!dq) return card("数据质量与口径说明", el("p", "暂无数据质量汇总", "empty"));
  const c = dq.counts || {};
  const et = dq.exact_only_tokens || {};
  const ub = dq.unavailable_breakdown || {};
  const byReason = ub.by_reason || {};
  const reasonKeys = Object.keys(byReason).sort();
  const ec = estimates && estimates.exact_cloud_cost;

  const exactTokensText = et.records > 0
    ? ("输入 " + usageExactVal(et.input_tokens)
      + " · 输出 " + usageExactVal(et.output_tokens)
      + " · 缓存 " + usageExactVal(et.cache_tokens)
      + " · 总计 " + usageExactVal(et.total_tokens)
      + "（" + et.records + " 条 exact）")
    : "unavailable（无 exact 记录，非 0）";

  let exactCloudCostText = "unavailable（无可用 exact 云端预估，非 0）";
  if (ec && ec.cost_microunits != null) {
    const unit = ec.currency === "USD"
      ? " (≈ $" + (ec.cost_microunits / 1000000).toFixed(4) + " USD)"
      : ec.currency ? " (" + ec.currency + ")" : "";
    const excl = ec.excluded_unavailable_cloud_records
      ? "，不含 " + ec.excluded_unavailable_cloud_records + " 条 unavailable 云端记录"
      : "";
    exactCloudCostText = String(ec.cost_microunits) + " microunits" + unit
      + " · estimated（仅 " + ec.exact_cloud_records + " 条 exact 云端记录" + excl + "）";
  }

  const reasonText = reasonKeys.length
    ? reasonKeys.map(k => k + ": " + byReason[k]).join(" · ")
    : "无缺失模型用量记录";

  const body = el("div", null, "block");
  body.append(
    el("p",
      "数据按来源严格区分：exact 为源上报可核验记录；历史 unavailable 为模型调用未能采集到用量（绝不按 0 计入）；"
      + "非模型本地校验/命令记录为本地命令执行（不调用模型）。严格总计与节省面板维持 partial/unavailable 口径，不混入部分和。",
      "muted"),
    fields([
      ["记录分类",
        "exact " + (c.exact ?? 0) + " · estimated " + (c.estimated ?? 0)
        + " · 缺失模型用量 " + (ub.missing_model_usage ?? 0)
        + " · 非模型本地命令 " + (ub.non_model_command ?? 0)],
      ["exact-only tokens（仅 exact 已知和，非严格总计）", exactTokensText],
      ["exact-only 云端费用预估（estimated，不计入严格节省）", exactCloudCostText],
      ["缺失模型用量原因分布", reasonText]
    ])
  );
  return card("数据质量与口径说明", body);
}
function usageRowsTable(items) {
  const rows = (items || []).map(r => {
    const q = r.quantities || {};
    const detailCell = r.non_model
      ? el("span", "非模型本地校验/命令", "tag muted")
      : r.unavailable_reason
        ? el("span", r.unavailable_reason, "tag warn")
        : r.precision === "unavailable"
          ? el("span", "unavailable（未记录原因）", "muted")
          : el("span", r.precision === "exact" ? "exact 源上报" : "estimated 推导", "muted");
    return [
      el("span", r.role || "—", "tag muted"),
      el("code", r.non_model ? "非模型本地命令" : (r.harness || "未上报")),
      el("code", r.non_model ? (r.source || "non-model") : (r.model || "未上报")),
      el("span", r.locality_label || "未上报",
        "tag " + (r.locality === "local" ? "locality-local" : r.locality === "cloud" ? "locality-cloud" : "muted")),
      el("span", r.precision || "—", "tag " + (r.precision === "exact" ? "ok" : r.precision === "estimated" ? "warn" : "bad")),
      detailCell,
      usageQtyText(q.input_tokens), usageQtyText(q.output_tokens), usageQtyText(q.total_tokens),
      (q.cost_microunits && q.cost_microunits.available
        ? q.cost_microunits.value + " [" + (r.currency_label || "—") + "]"
        : "unavailable"),
      el("span", r.attempt_outcome || "unknown", "tag muted")
    ];
  });
  return table(["角色", "harness", "model", "本地性", "精度", "数据说明", "输入", "输出", "总计", "成本", "尝试结果"], rows);
}
function usageMicrounitsText(amount, currency) {
  const unit = currency === "USD"
    ? " (≈ $" + (amount / 1000000).toFixed(4) + " USD)"
    : currency ? " (" + currency + ")" : "";
  return String(amount) + " microunits" + unit;
}
function usageSavingsPanel(s, estimates) {
  if (!s) return card("节省面板（estimated）", el("p", "暂无可用数据", "empty"));
  const es = estimates && estimates.exact_savings;
  const strictCost = s.avoided_cloud_cost_microunits;
  const strictCloud = s.estimated_cloud_cost_microunits;
  const strictRatio = s.estimated_saved_ratio;
  const useExactOnly = strictRatio == null && es && (
    es.estimated_saved_ratio != null ||
    es.avoided_cloud_cost_microunits != null ||
    es.estimated_cloud_cost_microunits != null
  );
  const cost = strictCost != null ? strictCost : (useExactOnly ? es.avoided_cloud_cost_microunits : null);
  const cloudCost = strictCloud != null ? strictCloud : (useExactOnly ? es.estimated_cloud_cost_microunits : null);
  const currency = strictCost != null ? s.currency : (useExactOnly ? es.currency : s.currency);
  const ratio = strictRatio != null ? strictRatio : (useExactOnly ? es.estimated_saved_ratio : null);
  const isExactOnlyCost = strictCost == null && useExactOnly && es.avoided_cloud_cost_microunits != null;
  const isExactOnlyCloud = strictCloud == null && useExactOnly && es.estimated_cloud_cost_microunits != null;
  const isExactOnlyRatio = strictRatio == null && useExactOnly && es.estimated_saved_ratio != null;

  const rows = [];
  if (s.local_tokens && s.local_tokens.known_count > 0) {
    rows.push(["本地 tokens", String(s.local_tokens.known_sum)]);
  }
  if (s.cloud_tokens && s.cloud_tokens.known_count > 0) {
    rows.push(["云端 tokens", String(s.cloud_tokens.known_sum)]);
  }
  if (cost != null) {
    rows.push([
      isExactOnlyCost ? "节省预估费用（exact-only · estimated）" : "节省预估费用",
      usageMicrounitsText(cost, currency)
    ]);
  }
  if (cloudCost != null) {
    rows.push([
      isExactOnlyCloud ? "云端预估费用（exact-only · estimated）" : "云端预估费用（estimated）",
      usageMicrounitsText(cloudCost, currency)
    ]);
  }
  const body = el("div", null, "block");
  if (rows.length) body.append(fields(rows));
  if (ratio != null) {
    const pct = (ratio * 100).toFixed(1) + "%";
    const ratioLine = el("div", null, "row");
    ratioLine.append(
      el("span", isExactOnlyRatio ? "预估节省比例（exact-only · estimated）" : "预估节省比例"),
      el("strong", pct, "savings-ratio")
    );
    body.append(ratioLine);
  }
  if (useExactOnly) {
    const excl = es.excluded_unavailable_records || 0;
    const note = excl > 0
      ? "exact-only estimated：基于 " + (es.exact_local_records || 0) + " 条 exact 本地与 "
        + (es.exact_cloud_records || 0) + " 条 exact 云端记录估算（严格总计不含 "
        + excl + " 条 unavailable 记录，仍保持 null）。"
      : "exact-only estimated：基于 exact 记录估算，严格总计独立保留。";
    body.append(el("p", note, "muted"));
  }
  if (!rows.length && ratio == null) {
    body.append(el("p", "暂无可用数据", "muted"));
  }
  return card("节省面板（estimated）", body);
}
function usageView() {
  const u = data.usage;
  if (!u) return [card("用量与成本", el("p", "用量数据不可用（接口未返回）", "empty"))];
  const totals = u.totals || {};
  const bd = u.breakdown || {};
  const metrics = el("div", null, "metrics");
  for (const [name, value, info] of [
    ["用量记录", u.record_count, "durable ledger · 失败尝试已计入"],
    ["exact", totals.exact_count, "源上报"],
    ["estimated", totals.estimated_count, "推导"],
    ["unavailable", totals.unavailable_count, "未上报（非 0）"]
  ]) {
    const m = el("div", null, "metric");
    m.append(el("span", name), el("strong", value), el("small", info));
    metrics.append(m);
  }
  const overall = el("p", "整体口径：" + (totals.total_label || "未上报") +
    (u.corrupt_records ? " · " + u.corrupt_records + " 条损坏记录已跳过" : ""), "muted");
  return [metrics, overall,
    usageSavingsPanel(u.savings, u.estimates),
    card("按 harness 分组", usageGroupTable(bd.by_harness)),
    card("按 model 分组", usageGroupTable(bd.by_model)),
    card("按 harness / model 分组", usageGroupTable(bd.by_harness_model)),
    card("用量明细" + (u.has_more ? "（仅第一页；分组与节省聚合覆盖全部筛选记录）" : ""),
      usageRowsTable(u.items)),
    usageDataQualityCard(u.data_quality, u.estimates)];
}
function paint() {
  if (!data) return;
  const renderers={overview,agents:()=>[card("成员",membersTable(data.members)),window.teamRelationships(data.members,{nodes:data.nodes})],
    milestones:plans,events:activity,usage:usageView};
  $("main").replaceChildren(...renderers[view]());
}
function navigate(next) {
  view=next;
  $("page-title").textContent=pages[next];
  document.querySelectorAll("#nav button").forEach(b=>b.setAttribute("aria-current",b.dataset.view===next?"page":"false"));
  paint();
}
async function refresh() {
  if (!project || !sessionStorage.getItem("tc.token")) return;
  const ticket=++version;
  const path="/projects/"+enc(project);
  try {
    const snapshot=await api(path+"/snapshot");
    const [members,nodes,plan,events,wakes,usage]=await Promise.all([
      allPages(path+"/roster"),allPages(path+"/dependency-graph","nodes"),api(path+"/milestones"),
      api("/events?newest_first=true&limit=100&project_id="+enc(project)),allPages("/wakes?project_id="+enc(project)),
      api(path+"/usage?limit=200").catch(()=>null)
    ]);
    if (ticket!==version) return;
    data={snapshot,members,nodes,stages:plan.items,events:events.items,wakes,usage,tasks:new Map(nodes.map(t=>[t.id,t]))};
    if (!$("main").contains(document.activeElement) || !document.activeElement.matches("input,select")) paint();
    $("synced").textContent="上次同步 "+new Date().toLocaleTimeString();
    error("");
    if (!stream) subscribe(snapshot.stream_cursor);
  } catch(err) {if(ticket===version) error("同步失败 · "+err.message);}
}
function scheduleRefresh() {
  if (!refreshTimer) refreshTimer=setTimeout(()=>{refreshTimer=null;refresh();},300);
}
function signal(label,live) {
  $("signal").textContent=label;
  $("signal").classList.toggle("online",live);
}
async function subscribe(after) {
  const ac=new AbortController();stream=ac;
  try {
    const r=await fetch("/api/v1/events/stream?after="+after,{signal:ac.signal,
      headers:{Authorization:"Bearer "+sessionStorage.getItem("tc.token")}});
    if (!r.ok) throw new Error(String(r.status));
    signal("事件流在线",true);
    const reader=r.body.getReader(),decoder=new TextDecoder();
    let buffer="";
    while (!ac.signal.aborted) {
      const {done,value}=await reader.read();
      if(done) break;
      buffer+=decoder.decode(value,{stream:true});
      let i;
      while ((i=buffer.indexOf("\n\n"))>=0) {
        const frame=buffer.slice(0,i);buffer=buffer.slice(i+2);
        if (frame.includes("event: snapshot_required")) return;
        const line=frame.split("\n").find(l=>l.startsWith("data:"));
        if (line && JSON.parse(line.slice(5)).project_id===project) scheduleRefresh();
      }
    }
  } catch { /* A new snapshot restores the cursor after disconnect. */ }
  finally {
    if (stream===ac) {
      ac.abort();stream=null;signal("事件流重连中",false);setTimeout(scheduleRefresh,1500);
    }
  }
}
function reset() {
  version++; clearTimeout(refreshTimer);refreshTimer=null;
  const previous=stream;stream=null;previous?.abort();
  data=null;filter="";$("main").replaceChildren();$("synced").textContent="";error("");
  signal("等待同步",false);if ($("detail").open) $("detail").close();
}
async function connect() {
  reset();
  const ticket=version;
  $("project-select").replaceChildren();
  if (!sessionStorage.getItem("tc.token")) { $("connection").hidden=false;signal("等待连接",false);return; }
  try {
    const projects=await allPages("/projects");
    if (version!==ticket) return;
    for(const p of projects) $("project-select").append(new Option(p.name,p.id));
    if (!projects.some(p=>p.id===project)) project=projects[0]?.id || "";
    $("project-select").value=project;
    $("connection").hidden=true;
    if(project) await refresh(); else $("main").append(el("p","当前数据库尚无项目。","empty"));
  } catch(err){if(ticket===version){error(err.message);$("connection").hidden=false;}}
}
$("close").onclick=()=>$("detail").close();
$("nav").onclick=e=>{const page=e.target.closest("[data-view]")?.dataset.view;if(page) navigate(page);};
$("access").onclick=()=>{$("connection").hidden=!$("connection").hidden;};
$("login").onsubmit=e=>{e.preventDefault();sessionStorage.setItem("tc.token",$("token").value.trim());$("token").value="";connect();};
$("forget").onclick=()=>{sessionStorage.removeItem("tc.token");connect();};
$("project-select").onchange=e=>{reset();project=e.target.value;sessionStorage.setItem("tc.project",project);refresh();};
$("refresh").onclick=()=>data?refresh():connect();
setInterval(async()=>{if(!document.hidden && !busy && data){busy=true;try{await refresh();}finally{busy=false;}}},15000);
navigate("overview");connect();
