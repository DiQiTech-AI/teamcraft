"use strict";

const $ = id => document.getElementById(id);
const LANG_KEY = "tc.lang";
const I18N = {
  zh: {
    docTitle: "TeamCraft · 项目运行台",
    navAria: "运行台导航",
    pages: {overview:"项目总览", agents:"成员与运行参数", milestones:"里程碑", dependencies:"任务依赖", events:"事件与通知", usage:"用量与成本", config:"配置中心", prices:"模型费用"},
    nav: {overview:"总览", agents:"成员", milestones:"里程碑", dependencies:"任务依赖", events:"事件与通知", usage:"用量与成本", config:"配置中心", prices:"模型费用"},
    "shell.project": "项目",
    "shell.refresh": "刷新",
    "shell.access": "连接设置",
    "shell.token": "本地会话令牌",
    "shell.connect": "连接",
    "shell.forget": "清除令牌",
    "shell.tokenHint": "令牌保存在项目目录的 .teamcraft/api/session-token 文件中。",
    "shell.close": "关闭",
    "shell.noProjects": "当前数据库尚无项目。",
    "shell.subtitle": "运行台",
    "shell.navGroup.monitor": "监控运行",
    "shell.navGroup.govern": "治理审计",
    "shell.navGroup.config": "系统配置",
    "shell.sidebarCollapse": "折叠侧边栏",
    "shell.sidebarExpand": "展开侧边栏",
    "shell.themeToLight": "切换为浅色主题",
    "shell.themeToDark": "切换为暗色主题",
    "shell.github": "GitHub 仓库 (DiQiTech-AI/teamcraft)",
    "shell.modeOnline": "实时流在线",
    "shell.modeOffline": "等待实时流",
    "shell.allProjects": "项目运行台",
    "toast.connected": "已连接到项目运行台",
    "toast.refreshed": "数据已刷新",
    "toast.priceSaved": "模型费用已保存并重算",
    "toast.priceReset": "已恢复默认模型费用",
    "toast.catalogSaved": "候选模型配置已保存",
    "toast.presetSaved": "角色预设已保存",
    "toast.presetReset": "角色预设已恢复默认",
    "toast.reconciled": "人工接管已提交",
    "toast.milestoneSaved": "里程碑已保存",
    "toast.milestoneExported": "已导出 {count} 个里程碑规划",
    "toast.milestoneImported": "导入完成：新增 {create} · 更新 {update} · 未变更 {unchanged}",
    "toast.taskUnassigned": "已解除任务里程碑归属",
    "toast.tokenCleared": "已清除本地会话令牌",
    "signal.waitingConnect": "等待连接",
    "signal.waitingSync": "等待同步",
    "signal.streamOnline": "事件流在线",
    "signal.streamReconnecting": "事件流重连中",
    "sync.lastSynced": "上次同步 {time}",
    "error.requestFailed": "请求失败",
    "error.syncFailed": "同步失败 · {message}",
    "table.empty": "暂无记录",
    "common.unreported": "未上报",
    "common.unrecorded": "未记录",
    "usage.dim.unavailable": "unavailable（未上报，非 0）",
    "usage.dim.partial": "{sum}（部分 — {count} 条未知）",
    "usage.cost.partialSuffix": "（部分）",
    "usage.cost.unavailable": "unavailable — 未上报成本且无法预估",
    "usage.cost.estimatedSuffix": "（预估）",
    "usage.cost.partialEstimate": "（部分预估，{priced}/{total}{extra}）",
    "usage.cost.partialReported": "（部分上报，{known}/{total}{more}）",
    "usage.cost.moreEstimable": "；另有 {count} 条可预估",
    "usage.cost.unknownCount": "未知 {count} 条",
    "usage.cost.excludedCount": "排除 {count} 条",
    "usage.overall.costSummary": "按币种成本：{cost}",
    "usage.group.empty": "暂无分组记录",
    "usage.group.col.group": "分组",
    "usage.group.col.records": "记录数",
    "usage.group.col.input": "输入 tokens",
    "usage.group.col.output": "输出 tokens",
    "usage.group.col.total": "总 tokens",
    "usage.group.col.cost": "成本（按币种）",
    "usage.dq.title": "数据质量与口径说明",
    "usage.dq.empty": "暂无数据质量汇总",
    "usage.dq.exactTokens": "输入 {input} · 输出 {output} · 缓存 {cache} · 总计 {total}（{records} 条 exact）",
    "usage.dq.exactTokensEmpty": "unavailable（无 exact 记录，非 0）",
    "usage.dq.exactCloudEmpty": "unavailable（无可用 exact 云端预估，非 0）",
    "usage.dq.exactCloudExcl": "，不含 {count} 条 unavailable 云端记录",
    "usage.dq.exactCloudValue": "{amount} microunits{unit} · estimated（仅 {records} 条 exact 云端记录{excl}）",
    "usage.dq.noMissingReasons": "无缺失模型用量记录",
    "usage.dq.desc": "数据按来源严格区分：exact 为源上报可核验记录；历史 unavailable 为模型调用未能采集到用量（绝不按 0 计入）；非模型本地校验/命令记录为本地命令执行（不调用模型）。严格总计与节省面板维持 partial/unavailable 口径，不混入部分和。",
    "usage.dq.field.categories": "记录分类",
    "usage.dq.field.categoriesVal": "exact {exact} · estimated {estimated} · 缺失模型用量 {missing} · 非模型本地命令 {nonModel}",
    "usage.dq.field.exactTokens": "exact-only tokens（仅 exact 已知和，非严格总计）",
    "usage.dq.field.exactCloud": "exact-only 云端费用预估（estimated，不计入严格节省）",
    "usage.dq.field.missingReasons": "缺失模型用量原因分布",
    "usage.rows.nonModelTag": "非模型本地校验/命令",
    "usage.rows.nonModelHarness": "非模型本地命令",
    "usage.rows.unavailableNoReason": "unavailable（未记录原因）",
    "usage.rows.exactSource": "exact 源上报",
    "usage.rows.estimatedDerived": "estimated 推导",
    "usage.rows.col.role": "角色",
    "usage.rows.col.harness": "harness",
    "usage.rows.col.model": "model",
    "usage.rows.col.locality": "本地性",
    "usage.rows.col.precision": "精度",
    "usage.rows.col.detail": "数据说明",
    "usage.rows.col.input": "输入",
    "usage.rows.col.output": "输出",
    "usage.rows.col.total": "总计",
    "usage.rows.col.cost": "成本",
    "usage.rows.col.outcome": "尝试结果",
    "usage.savings.title": "节省面板（estimated）",
    "usage.savings.empty": "暂无可用数据",
    "usage.savings.badgeSaved": "预估节省 {pct}",
    "usage.savings.badgeSavedPartial": "部分预估节省 {pct}",
    "usage.savings.badgeLocal": "本地占比 {pct}%",
    "usage.savings.badgeNoLocal": "暂无本地用量",
    "usage.savings.localTokens": "本地 tokens",
    "usage.savings.cloudTokens": "云端 tokens",
    "usage.savings.localShareSub": "本地承担 {tokens}（{pct}%）",
    "usage.savings.cloudShareSub": "云端消耗 {tokens}（{pct}%）",
    "usage.savings.allCloudSub": "若全部走云端 ≈ {amount}",
    "usage.savings.tokenShareLabel": "本地用量占比",
    "usage.savings.tokenShareSub": "共 {total} tokens",
    "usage.savings.noLocalSub": "暂未检测到本地模型用量",
    "usage.savings.localBar": "本地 {tokens}（{pct}%）",
    "usage.savings.cloudBar": "云端 {tokens}（{pct}%）",
    "usage.savings.totalBar": "总用量 {tokens}",
    "usage.savings.avoidedExactOnly": "节省预估费用（exact-only · estimated）",
    "usage.savings.avoidedPartial": "节省预估费用（部分计价）",
    "usage.savings.avoided": "节省预估费用",
    "usage.savings.cloudExactOnly": "云端预估费用（exact-only · estimated）",
    "usage.savings.cloudPartial": "云端预估费用（部分计价）",
    "usage.savings.cloud": "云端预估费用（estimated）",
    "usage.savings.ratioExactOnly": "预估节省比例（exact-only · estimated）",
    "usage.savings.ratioPartial": "估算节省比例（部分计价）",
    "usage.savings.ratio": "预估节省比例",
    "usage.savings.noteExcl": "exact-only estimated：基于 {local} 条 exact 本地与 {cloud} 条 exact 云端记录估算（严格总计不含 {excl} 条 unavailable 记录，仍保持 null）。",
    "usage.savings.noteNoExcl": "exact-only estimated：基于 exact 记录估算，严格总计独立保留。",
    "usage.savings.notePartial": "部分计价下界：已计价本地 {localPriced}/{localTotal} 条、云端 {cloudPriced}/{cloudTotal} 条 exact 记录；完整严格总计保持 null。",
    "usage.savings.notePartialModels": "部分计价下界：已计价本地 {localPriced}/{localTotal} 条、云端 {cloudPriced}/{cloudTotal} 条 exact 记录；未定价模型：{models}（可在「模型费用」补录）。完整严格总计保持 null。",
    "usage.view.unavailable": "用量数据不可用（接口未返回）",
    "usage.metric.records": "用量记录",
    "usage.metric.recordsInfo": "durable ledger · 失败尝试已计入",
    "usage.metric.exactInfo": "源上报",
    "usage.metric.estimatedInfo": "推导",
    "usage.metric.unavailableInfo": "未上报（非 0）",
    "usage.overall.prefix": "整体口径：{label}",
    "usage.overall.corrupt": " · {count} 条损坏记录已跳过",
    "usage.card.byHarness": "按 harness 分组",
    "usage.card.byModel": "按 model 分组",
    "usage.card.byHarnessModel": "按 harness / model 分组",
    "usage.card.details": "用量明细",
    "usage.card.detailsMore": "（分页展示；分组与节省聚合覆盖全部筛选记录）",
    "usage.page.prev": "上一页",
    "usage.page.next": "下一页",
    "usage.page.range": "显示第 {start}–{end} 条，共 {total} 条记录",
    "usage.page.empty": "显示 0 / {total} 条记录",
    labels: {
      active:"执行中", running:"进行中", idle:"空闲", working:"工作中", done:"已完成",
      planned:"计划中", completed:"已完成", pending:"待处理", submitted:"已提交",
      acknowledged:"已确认", processed:"已处理", blocked:"阻塞", failed:"失败",
      unknown:"未知", missing:"未发现", ready:"就绪", verifying:"待验收",
      ready_to_merge:"等待合并", needs_human:"需要人工处理", cancelled:"已取消",
      exited:"已退出", sending:"投递中", starting:"启动中", finished:"已结束",
      released:"已释放", reserved:"已预留", pane_created:"窗格已创建",
      agent_started:"代理已启动", prompt_submitting:"任务下发中",
      prompt_submitted:"任务已下发", prompt_skipped:"已跳过下发",
      split_requested:"申请分屏", split_ambiguous:"分屏待确认",
      start_requested:"申请启动", start_ambiguous:"启动待确认",
      prompt_ambiguous:"下发待确认"
    },
    "common.none": "无",
    "common.yes": "是",
    "common.no": "否",
    "common.listSep": "、",
    "common.cancel": "取消",
    "state.history": "历史 · {state}",
    "state.unobserved": "未观测",
    "members.cardTitle": "成员",
    "members.col.member": "成员",
    "members.col.role": "角色",
    "members.col.phase": "成员状态",
    "members.col.session": "会话",
    "members.col.task": "当前任务",
    "members.col.taskStatus": "任务状态",
    "members.col.model": "模型",
    "members.col.effort": "推理强度",
    "members.col.lastUpdate": "最近进展",
    "members.cancel.archive": "历史归档",
    "members.cancel.abandoned": "放弃执行",
    "members.cancel.archiveHint": "任务记录曾以取消方式归档",
    "members.unlinkedTask": "未关联任务",
    "members.effort.unconfigured": "未配置",
    "members.filter.all": "全部成员",
    "members.filter.active": "仅看活跃",
    "members.filter.placeholder": "筛选成员、角色、模型或任务…",
    "members.filter.aria": "筛选成员列表",
    "members.filter.count": "显示 {shown} / {total} 名成员",
    "members.filter.empty": "没有匹配当前筛选条件的成员",
    "member.field.role": "角色",
    "member.field.phase": "生命周期",
    "member.field.responsibility": "职责",
    "member.field.sessionState": "会话状态",
    "member.field.observedAt": "观测时间",
    "member.field.task": "任务",
    "member.field.taskStatus": "任务状态",
    "member.field.attemptStatus": "执行状态",
    "member.field.lastReport": "最近报告",
    "member.field.kind": "运行框架",
    "member.field.provider": "供应商",
    "member.field.configuredModel": "配置模型",
    "member.field.reportedModel": "用量记录模型",
    "member.field.observedModel": "实时观测模型",
    "member.field.reasoningEffort": "推理强度",
    "member.field.totalTokens": "Token 总量",
    "member.field.partialRecords": "（部分记录）",
    "member.field.elapsed": "执行时长",
    "member.field.elapsedUnit": "{seconds} 秒",
    "member.field.startTimeout": "启动超时",
    "member.field.readOnly": "只读",
    "member.field.branch": "分支",
    "member.field.taskId": "任务 ID",
    "member.field.attemptId": "执行 ID",
    "member.field.sessionId": "会话 ID",
    "task.field.status": "状态",
    "task.field.milestone": "所属里程碑",
    "task.field.owner": "负责人",
    "task.field.unassigned": "暂无负责人",
    "task.field.upstream": "前置任务",
    "task.field.blockingPath": "阻塞路径",
    "task.field.taskId": "任务 ID",
    "task.reconcile.title": "人工接管",
    "task.reconcile.resolution": "处置结果",
    "task.reconcile.actor": "操作人",
    "task.reconcile.reason": "原因",
    "task.reconcile.submit": "提交人工接管",
    "task.reconcile.loading": "正在读取任务版本…",
    "task.reconcile.required": "操作人与原因均为必填。",
    "task.reconcile.notNeedsHuman": "任务当前状态为 {status}，人工接管仅适用于需要人工处理的任务。",
    "task.reconcile.hint": "ready 要求无 Attempt 且依赖全部完成；blocked/failed 允许已终结 Attempt。最终以 API 校验为准。",
    "overview.metric.members": "团队成员",
    "overview.metric.membersInfo": "已登记成员",
    "overview.metric.running": "运行任务",
    "overview.metric.runningInfo": "正在执行",
    "overview.metric.blocked": "受阻任务",
    "overview.metric.blockedInfo": "含未满足的依赖",
    "overview.metric.pendingCeo": "待 CEO 确认",
    "overview.metric.pendingCeoInfo": "含排队与投递中",
    "overview.kpi.activeMembers": "活跃成员",
    "overview.kpi.activeMembersSub": "工作中 {working} · 空闲 {idle} · 阻塞 {blocked}",
    "overview.kpi.taskProgress": "任务进度",
    "overview.kpi.taskProgressSub": "进行中 {running} · 就绪 {ready} · 待验收 {verifying}",
    "overview.kpi.alerts": "待处理告警",
    "overview.kpi.alertsSub": "需人工 {needsHuman} · 阻塞 {blocked} · 失败 {failed}",
    "overview.kpi.alertsClear": "运行平稳，无异常告警",
    "overview.kpi.usage": "用量与本地化",
    "overview.kpi.savings": "费用节省 / 用量",
    "overview.kpi.usageExact": "{count} 条 exact",
    "overview.kpi.usageSub": "本地 {local} · 云端 {cloud}",
    "overview.kpi.usageUnreported": "未上报（非 0）",
    "overview.cost.title": "项目开销与费用节省",
    "overview.cost.viewUsage": "查看用量 →",
    "overview.cost.overallLabel": "项目整体开销",
    "overview.cost.savingsLabel": "本地模型费用节省",
    "overview.cost.totalTokens": "总 Token：{tokens}",
    "overview.cost.avoidedSub": "节省云端 {amount}",
    "overview.cost.avoidedExactSub": "仅 exact 节省 {amount}",
    "overview.cost.avoidedPartialSub": "节省云端 {amount} · 部分预估 · 已计价 {priced}/{total} 条本地记录",
    "overview.cost.partialBadge": "部分预估",
    "overview.cost.unpricedHint": "未定价: {models}，可在「模型费用」补录",
    "overview.cost.localHandled": "本地处理 {tokens}",
    "overview.cost.noBaseline": "暂无云端对比基准",
    "overview.cost.exactBadge": "精确 {exact}/{total}",
    "overview.cost.unreportedBadge": "未上报（非 0）",
    "overview.cost.localShare": "本地 {tokens}（{pct}%）",
    "overview.cost.cloudShare": "云端 {tokens}",
    "overview.cost.cloudEquiv": "等价云端 {amount}",
    "overview.cost.noTokens": "暂无 Token 统计（未上报不计为 0）",
    "overview.cost.estimatedNote": "定价估算",
    "overview.cost.reportedNote": "接口上报",
    "overview.alerts.badgeCount": "{count} 项告警",
    "overview.alerts.badgeClear": "运行平稳",
    "overview.alerts.clearText": "当前无阻断、失败或异常告警",
    "overview.alerts.more": "查看全部 {count} 项待处理告警 →",
    "overview.alerts.wakeTitle": "通知异常 · {member}",
    "overview.card.liveFeed": "实时活动与告警",
    "overview.action.viewEvents": "查看全部 →",
    "overview.feed.empty": "暂无近期活动或告警",
    "overview.feed.alertTag": "告警",
    "overview.feed.wakeTag": "通知",
    "overview.feed.eventTag": "事件",
    "overview.feed.justNow": "刚刚",
    "overview.feed.minsAgo": "{n} 分钟前",
    "overview.feed.hoursAgo": "{n} 小时前",
    "overview.feed.daysAgo": "{n} 天前",
    "topo.title": "实时成员状态与关系拓扑",
    "topo.stats": "活跃 {active} / 全部 {total}",
    "topo.fallbackAll": "暂无活跃成员，已展示全部",
    "topo.filter.activeOnly": "仅活跃",
    "topo.filter.allMembers": "含历史",
    "topo.zoom.in": "放大",
    "topo.zoom.out": "缩小",
    "topo.zoom.fit": "适应画布",
    "topo.view.graph": "图形视图",
    "topo.view.list": "列表视图",
    "topo.empty": "暂无已登记的成员",
    "topo.emptyActive": "暂无活跃成员",
    "topo.action.showHistory": "包含历史",
    "topo.unlinkedTask": "未关联任务",
    "topo.unconfigured": "未配置",
    "topo.modelUnset": "未指定模型",
    "topo.effortUnset": "推理未配置",
    "topo.ceo.stage": "阶段：{title}",
    "topo.ceo.stageProgress": "阶段：{title} ({done}/{total})",
    "topo.ceo.phaseAttention": "处理异常 {count} 项：{detail}",
    "topo.ceo.phaseAttentionOnly": "处理阻塞/待确认（{count} 项）",
    "topo.ceo.phaseVerifying": "验收复核中（{verifying} 待验 / {idle} 待收口）",
    "topo.ceo.phaseVerifyingOnly": "验收复核中（{count} 项待验）",
    "topo.ceo.phaseCloseout": "待复核收口（{count} 名空闲成员）",
    "topo.ceo.phaseOrchestrating": "统筹推进（{working} 成员工作中）：{detail}",
    "topo.ceo.phaseOrchestratingOnly": "统筹推进（{working} 成员工作中）",
    "topo.ceo.phaseDispatching": "待派发 {count} 项就绪任务",
    "topo.ceo.phasePlanning": "正在拆解需求与规划阶段任务",
    "topo.ceo.phaseDone": "当前阶段已全部完成，待命接收新目标",
    "topo.ceo.phaseStandby": "待命 · 等待分配下一阶段目标",
    "topo.svgAria": "团队成员实时状态与关系拓扑图",
    "topo.legend.spawn": "派工关系",
    "topo.legend.spawnBridged": "穿透谱系",
    "topo.legend.depSatisfied": "已满足依赖",
    "topo.legend.depWaiting": "等待前置依赖",
    "topo.legend.working": "工作中",
    "topo.legend.attention": "待确认 / 失败",
    "topo.alert.needs_human": "待确认 · 需要人工处理",
    "topo.alert.blocked": "已阻塞 · 等待处理",
    "topo.alert.verifying": "待验收确认 · 点击查看",
    "topo.alert.failed": "执行失败 · 点击查看详情",
    "topo.list.spawnedBy": "派工来源",
    "topo.list.spawns": "派工目标",
    "topo.list.dependsOn": "前置依赖",
    "topo.list.blocks": "解锁下游",
    "topo.list.noLinks": "暂无直接关联",
    "topo.action.viewMembers": "查看成员 →",
    "overview.stage.progress": "{done} / {total} 项任务已验收",
    "overview.stage.noActive": "暂无进行中的里程碑",
    "overview.stage.none": "尚未建立项目里程碑",
    "overview.attention.reconcile": "{count} 条通知需要对账",
    "overview.attention.clear": "当前没有阻塞任务或异常通知",
    "overview.card.milestone": "当前里程碑",
    "overview.action.viewPlan": "查看计划",
    "overview.milestones.title": "项目里程碑进度",
    "overview.milestones.stagesDone": "{done} / {total} 阶段完成",
    "overview.milestones.viewAll": "查看全部 →",
    "overview.milestones.empty": "尚未建立项目里程碑，可在里程碑页面规划交付阶段。",
    "overview.milestones.gotoMilestones": "前往里程碑",
    "overview.milestones.activePill": "进行中 {count}",
    "overview.milestones.blockedPill": "阻塞 {count}",
    "overview.milestones.plannedPill": "计划中 {count}",
    "overview.milestones.unassignedPill": "未归属 {count}",
    "overview.milestones.effectiveLabel": "{done} / {total} 项有效任务完成",
    "overview.milestones.noEffective": "暂无有效任务（—）",
    "overview.milestones.currentStage": "当前推进：{title}",
    "overview.milestones.completedPill": "已完成 {count}",
    "overview.milestones.taskDone": "已完成 {count}",
    "overview.milestones.taskInProgress": "进行中 {count}",
    "overview.milestones.taskPending": "待开始 {count}",
    "overview.milestones.taskAttention": "需处理 {count}",
    "overview.milestones.stageCount": "{done}/{total}",
    "overview.milestones.stageNoTasks": "无任务",
    "overview.milestones.progressAria": "项目里程碑总体完成进度",
    "overview.card.attention": "需要关注",
    "overview.card.members": "成员运行状态",
    "overview.action.viewMembers": "查看成员",
    "overview.card.events": "最近事件",
    "events.col.time": "记录时间",
    "events.col.event": "事件",
    "events.col.task": "关联任务",
    "editor.assignLabel": "选择要归入本阶段的任务",
    "editor.titleLabel": "里程碑名称",
    "editor.descriptionLabel": "阶段描述（支持多行）",
    "editor.descriptionPlaceholder": "填写阶段目标、范围或退出条件…",
    "editor.statusLabel": "阶段状态",
    "editor.positionLabel": "排序位置（非负整数）",
    "editor.save": "保存",
    "editor.modal.assign": "归属任务",
    "editor.modal.edit": "编辑里程碑",
    "editor.modal.new": "新建里程碑",
    "editor.invalidTitle": "里程碑名称不能为空。",
    "editor.titleTooLong": "里程碑名称超过 512 字节上限。",
    "editor.descTooLong": "阶段描述超过 4096 字节上限。",
    "editor.invalidPosition": "排序位置必须为非负整数。",
    "editor.noChanges": "未修改任何字段。",
    "editor.assignEmpty": "项目中的所有任务均已归属至本里程碑，暂无可归属任务。",
    "editor.assignMoveHint": "该任务当前归属于「{from}」，保存后将改派至「{to}」。",
    "plans.accepted": "{done}/{total} 已验收",
    "plans.edit": "编辑",
    "plans.assign": "归属任务",
    "plans.action.unassign": "解除归属",
    "plans.col.completion": "完成情况",
    "plans.col.task": "任务",
    "plans.col.status": "实际状态",
    "plans.col.upstreamStage": "前置依赖",
    "plans.col.stage": "里程碑",
    "plans.col.owner": "负责人",
    "plans.col.dependsOn": "上游依赖",
    "plans.col.actions": "操作",
    "plans.unarchived": "未归属里程碑",
    "plans.empty": "尚未建立里程碑，可先创建阶段，再归属现有任务。",
    "plans.card.milestones": "项目里程碑",
    "plans.action.new": "新建里程碑",
    "plans.action.export": "导出规划",
    "plans.action.import": "导入规划",
    "plans.import.title": "导入里程碑规划",
    "plans.import.hint": "采用增量合并：按标题匹配并更新描述与排序，默认保留本地阶段状态、不删除本地阶段、不解绑已关联任务。",
    "plans.import.fileLabel": "选择规划 JSON 文件（≤ 1 MiB）",
    "plans.import.jsonLabel": "或直接粘贴规划 JSON",
    "plans.import.placeholder": "粘贴 schema_version 1 的里程碑规划 JSON…",
    "plans.import.syncStatus": "同步阶段状态（覆盖本地 status）",
    "plans.import.preview": "预览变更",
    "plans.import.confirm": "确认导入",
    "plans.import.digest": "规划摘要 SHA-256：{digest}",
    "plans.import.countCreate": "新增 {count}",
    "plans.import.countUpdate": "更新 {count}",
    "plans.import.countUnchanged": "未变更 {count}",
    "plans.import.countLocalOnly": "本地保留 {count}",
    "plans.import.noChanges": "无需要变更的阶段。",
    "plans.import.action.create": "新增",
    "plans.import.action.update": "更新",
    "plans.import.emptyInput": "请先选择 JSON 文件或粘贴里程碑规划内容。",
    "plans.import.fileTooLarge": "规划内容超过 1 MiB 大小限制。",
    "plans.import.errorGeneric": "里程碑规划操作失败，请检查内容后重试。",
    "plans.card.tasks": "任务与依赖",
    "plans.summary.totalStages": "共 {count} 个阶段",
    "plans.summary.completed": "已完成 {count}",
    "plans.summary.active": "进行中 {count}",
    "plans.summary.planned": "计划中 {count}",
    "plans.summary.blocked": "阻塞 {count}",
    "plans.summary.unassignedActive": "未归属活跃任务 {count}",
    "plans.progress.effective": "已完成 {done} / {total} 项有效任务",
    "plans.progress.noEffective": "暂无有效任务",
    "plans.filter.all": "全部",
    "plans.filter.notDone": "未完成",
    "plans.filter.done": "已完成",
    "plans.filter.hideCancelled": "隐藏已取消",
    "plans.breakdown.done": "已完成",
    "plans.breakdown.in_progress": "进行中",
    "plans.breakdown.pending": "待开始",
    "plans.breakdown.attention": "需处理",
    "plans.breakdown.cancelled": "已取消",
    "plans.stage.tasksSummary": "查看任务（{shown} / {total}）",
    "plans.stage.tasksSummaryAll": "查看任务（{total}）",
    "plans.stage.completedWarning": "阶段已标记完成，但仍有 {remaining} 项有效任务未完成",
    "plans.stage.depBlockedBadge": "等待上游",
    "plans.empty.stageNoTasks": "该里程碑尚未归属任务。",
    "plans.empty.allCancelled": "该阶段所有任务均已取消（取消勾选「隐藏已取消」可查看）。",
    "plans.empty.filterMismatch": "当前筛选条件下无匹配任务。",
    "plans.unassigned.title": "未归属里程碑的任务",
    "plans.unassigned.viewInDeps": "在任务依赖中查看 →",
    "plans.unassigned.empty": "当前没有未归属里程碑的任务。",
    "plans.unassigned.emptyHidden": "未归属任务均已取消（取消勾选「隐藏已取消」可查看）。",
    "deps.summary.effective": "有效任务",
    "deps.summary.effectiveSub": "共 {total} 项（已取消 {cancelled}）",
    "deps.summary.withDeps": "存在依赖",
    "deps.summary.withDepsSub": "含前置或下游关系",
    "deps.summary.blocked": "受上游阻塞",
    "deps.summary.blockedSub": "前置任务尚未完成",
    "deps.summary.ready": "可推进 / 未阻塞",
    "deps.summary.readySub": "前置依赖已全部满足",
    "deps.summary.unassigned": "未归属里程碑",
    "deps.summary.unassignedSub": "活跃且未关联阶段",
    "deps.graph.title": "任务依赖关系图",
    "deps.graph.aria": "项目任务依赖关系有向无环图",
    "deps.graph.empty": "当前项目暂无任务依赖边；当任务配置前置依赖后将自动展示拓扑图。",
    "deps.graph.legendMet": "依赖已满足",
    "deps.graph.legendWait": "等待前置完成",
    "deps.table.title": "全部任务与依赖明细",
    "deps.filter.all": "全部",
    "deps.filter.notDone": "未完成",
    "deps.filter.done": "已完成",
    "deps.filter.depBlocked": "受上游阻塞",
    "deps.filter.unassigned": "未归属里程碑",
    "deps.filter.searchPlaceholder": "搜索任务、里程碑、负责人或状态…",
    "deps.filter.searchAria": "筛选任务依赖列表",
    "deps.filter.count": "显示 {shown} / {total} 项任务",
    "deps.col.upstream": "上游依赖",
    "deps.col.downstream": "下游解锁",
    "deps.dep.met": "已满足",
    "deps.dep.wait": "未完成",
    "deps.empty.noTasks": "当前项目尚无任务。",
    "deps.empty.allCancelled": "所有任务均已取消（取消勾选「隐藏已取消」可查看）。",
    "deps.empty.noUnassigned": "当前不存在未归属里程碑的任务。",
    "deps.empty.filterMismatch": "当前筛选条件下没有匹配的任务。",
    "deps.action.newTask": "新建任务",
    "deps.action.manageDeps": "管理依赖",
    "deps.create.modalTitle": "新建任务",
    "deps.create.titleLabel": "任务标题",
    "deps.create.titlePlaceholder": "例如：实现登录表单校验",
    "deps.create.descLabel": "任务描述（选填）",
    "deps.create.descPlaceholder": "补充验收范围、上下文或注意事项…",
    "deps.create.kindLabel": "类型",
    "deps.create.kindShip": "交付 (ship)",
    "deps.create.kindScout": "探索 (scout)",
    "deps.create.riskLabel": "风险等级",
    "deps.create.riskNormal": "普通 (normal)",
    "deps.create.riskHigh": "高 (high)",
    "deps.create.riskCritical": "极高 (critical)",
    "deps.create.priorityLabel": "优先级",
    "deps.create.milestoneLabel": "所属里程碑（选填）",
    "deps.create.milestoneNone": "暂不归属",
    "deps.create.depsLabel": "前置依赖（选填）",
    "deps.create.depsEmpty": "当前项目暂无可勾选的前置任务。",
    "deps.create.submit": "创建任务",
    "deps.create.submitting": "创建中…",
    "deps.create.titleRequired": "请填写任务标题。",
    "deps.create.priorityInvalid": "优先级必须为整数。",
    "deps.create.milestoneBindFailed": "任务已创建，但归属到所选里程碑失败：{message}",
    "deps.manage.modalTitle": "管理前置依赖",
    "deps.manage.loading": "正在读取任务最新状态与版本…",
    "deps.manage.currentTitle": "当前前置依赖",
    "deps.manage.currentEmpty": "该任务暂无前置依赖。",
    "deps.manage.remove": "移除",
    "deps.manage.addTitle": "添加前置依赖",
    "deps.manage.addPlaceholder": "选择上游前置任务…",
    "deps.manage.addBtn": "添加依赖",
    "deps.manage.noCandidates": "暂无可添加的候选上游任务。",
    "deps.manage.terminalHint": "当前任务状态为「{status}」，已终态不可增删前置依赖。",
    "deps.manage.notEditableHint": "当前任务状态为「{status}」，仅待开始 / 就绪 / 阻塞状态允许增删前置依赖。",
    "deps.manage.selectRequired": "请先选择一个上游前置任务。",
    "deps.manage.cycleError": "无法添加：该依赖会形成环路（{message}）。",
    "deps.manage.versionConflict": "任务状态已变化（版本冲突），已为你刷新最新状态，请确认后重试。",
    "toast.taskCreated": "任务已创建",
    "toast.depAdded": "已添加前置依赖",
    "toast.depRemoved": "已移除前置依赖",
    "activity.filterPlaceholder": "筛选类型、任务或通知状态",
    "activity.filterAria": "筛选事件与通知",
    "activity.col.recipient": "接收成员",
    "activity.col.deliveryStatus": "投递状态",
    "activity.col.source": "来源",
    "activity.col.updatedAt": "更新时间",
    "activity.wake.title": "通知记录",
    "activity.wake.id": "通知 ID",
    "activity.wake.eventCount": "记录事件数",
    "activity.wake.eventSeq": "事件序号",
    "activity.wake.submitted": "提交",
    "activity.wake.acknowledged": "确认",
    "activity.wake.processed": "处理",
    "activity.wake.detail": "说明",
    "activity.card.wakes": "CEO 通知",
    "activity.card.events": "最近 100 条事件",
    "relations.title": "成员关系",
    "relations.pickerAria": "查看成员关系",
    "relations.emptyMembers": "暂无已登记的成员",
    "relations.emptyLinks": "当前记录中没有与这名成员关联的启动窗格或任务依赖。",
    "relations.spawnedPane": "启动窗格",
    "relations.bridgedPane": "穿透创建",
    "relations.unassigned": "未分配成员",
    "relations.upstreamTask": "前置任务",
    "relations.depSatisfied": "已满足依赖",
    "relations.depUpstream": "前置依赖",
    "prices.card.title": "模型费用（USD / 1M tokens）",
    "prices.desc": "单位：USD / 1M tokens（按整数 microunits 存储）。以下费率仅用于费用估算；保存或恢复默认后会立即重算历史估算，不修改原始 token 或精确账单。留空表示未知（非 0），0 表示明确免费。",
    "prices.loading": "正在加载模型费用…",
    "prices.reload": "重新加载",
    "prices.unavailable": "模型费用当前不可用（{code}）：{message}",
    "prices.col.model": "模型",
    "prices.col.input": "输入 (USD/1M)",
    "prices.col.output": "输出 (USD/1M)",
    "prices.col.cache": "缓存读取 (USD/1M)",
    "prices.col.source": "来源与版本",
    "prices.col.actions": "操作",
    "prices.badge.used": "已使用",
    "prices.source.default": "默认",
    "prices.source.override": "项目覆盖",
    "prices.source.registered": "已注册快照（只读）",
    "prices.source.unavailable": "不可用",
    "prices.defaultNote": "默认：{value}",
    "prices.readonlyHint": "只读（已注册快照优先）",
    "prices.action.edit": "编辑",
    "prices.action.reset": "恢复默认",
    "prices.action.save": "保存调整",
    "prices.action.cancel": "取消",
    "prices.editor.title": "调整模型费用 · {model}",
    "prices.editor.aliases": "同步生效别名：{aliases}",
    "prices.editor.defaultSummary": "默认价：输入 {input} · 输出 {output} · 缓存 {cache}",
    "prices.editor.placeholder": "留空 = 未知",
    "prices.editor.invalidRate": "请输入非负十进制数字，最多 6 位小数（留空 = 未知，0 = 免费）。",
    "prices.editor.allEmpty": "至少填写一项费率；如需移除覆盖请点击恢复默认。",
    "prices.editor.saving": "正在保存…",
    "prices.editor.conflict": "冲突（409）：{message} — 请重新加载最新价格后再重试。",
    "config.tabs.aria": "配置中心分组",
    "config.tab.members": "成员与模型配置",
    "config.tab.models": "可选模型目录",
    "config.tab.prices": "模型费用",
    "config.loading": "正在加载配置…",
    "config.readonlyBanner": "当前后端处于只读模式（未启用 Command 写服务），配置仅可查看，所有写操作已禁用。",
    "config.action.reload": "重新加载",
    "config.action.edit": "编辑",
    "config.action.delete": "删除",
    "config.action.save": "保存",
    "config.action.cancel": "取消",
    "config.action.saving": "正在保存…",
    "config.action.confirmDelete": "确认删除",
    "config.conflict.banner": "配置冲突（409）：{message} — 草稿已保留，已重新加载最新配置，请确认后手动重试。",
    "config.conflict.generic": "配置版本已变化，请确认最新配置后重试。",
    "config.locality.local": "本地",
    "config.locality.cloud": "云端",
    "config.members.title": "成员当前配置总览",
    "config.members.desc": "展示团队成员的运行框架、配置模型与来源、冻结本地性、推理强度、实际用量模型及角色预设对照；不推断未知事实。",
    "config.members.empty": "暂无已登记成员",
    "config.members.col.member": "角色与成员",
    "config.members.col.status": "运行状态",
    "config.members.memberState": "成员",
    "config.members.taskState": "任务",
    "config.members.col.harness": "运行框架",
    "config.members.col.configuredModel": "配置模型",
    "config.members.col.provider": "供应商",
    "config.members.col.locality": "本地性",
    "config.members.col.effort": "推理强度",
    "config.members.col.reportedModel": "实际用量模型",
    "config.members.col.presetCompare": "预设对照",
    "config.members.modelSource.launch_config": "来源：启动参数",
    "config.members.modelSource.route_decided": "来源：路由决策",
    "config.members.modelSource.agent_record": "来源：代理记录",
    "config.members.effortSource.explicit_arg": "来源：显式参数",
    "config.members.effortSource.model_suffix": "来源：模型后缀",
    "config.members.effortSource.observed_session": "来源：活跃会话",
    "config.members.effortSource.unconfigured": "来源：未配置",
    "config.members.deviation": "模型偏差",
    "config.members.preset.matches": "符合预设",
    "config.members.preset.differs": "与预设不同",
    "config.members.preset.insufficient": "信息不足",
    "config.probe.healthy": "探针健康",
    "config.probe.expired": "探针过期",
    "config.probe.unprobed": "无有效探针",
    "config.probe.ttl": "剩余 {seconds}s",
    "config.probe.sourceUnavailable": "能力探针快照校验失败，探针状态已降级且本地导入已关闭。",
    "config.probe.reason.missing": "缺少探针快照",
    "config.probe.reason.unhealthy": "探针不健康",
    "config.probe.reason.model_missing": "模型不在快照中",
    "config.probe.reason.unsupported": "能力不支持",
    "config.probe.reason.future": "探针时间异常",
    "config.probe.reason.evidence_mismatch": "证据不匹配",
    "config.catalog.title": "可选模型列表（.teamcraft/routes.json）",
    "config.catalog.desc": "维护项目路由候选模型；探针状态来自持久化能力快照，仅表示已有证据状态，不代表已通过派发验证。",
    "config.catalog.assuranceHint": "保障等级说明：普通任务 >= 1，高风险（high）任务要求 >= 2，关键（critical）任务要求 >= 3。",
    "config.catalog.empty": "尚未配置路由候选模型，可点击新增或从本地健康服务导入。",
    "config.catalog.addBtn": "新增候选模型",
    "config.catalog.drawerAdd": "新增候选模型",
    "config.catalog.drawerEdit": "编辑候选模型",
    "config.catalog.invalidBanner": "路由目录文件损坏或包含重复主键（{code}），已禁用写入；请在本地修复后重新加载。",
    "config.catalog.lastEntryLocked": "路由目录至少需保留 1 条候选模型，最后一条不可删除。",
    "config.catalog.deleteTitle": "删除候选模型",
    "config.catalog.deleteConfirm": "确定要从项目路由目录中删除 {model} 吗？",
    "config.catalog.invalidIdentifier": "供应商与模型必须为安全标识符（仅限字母、数字及 ._+: -，不能含空格或斜杠）。",
    "config.catalog.invalidNumber": "保障等级须为 0–3 整数，成本排序须为非负整数。",
    "config.catalog.col.harness": "运行框架",
    "config.catalog.col.provider": "供应商",
    "config.catalog.col.model": "模型",
    "config.catalog.col.locality": "本地性",
    "config.catalog.col.assurance": "保障等级",
    "config.catalog.col.costRank": "成本排序",
    "config.catalog.col.probe": "探针状态",
    "config.catalog.col.actions": "操作",
    "config.discovered.title": "已探针健康本地服务模型",
    "config.discovered.desc": "以下本地模型来自持久化能力快照且尚未加入路由目录，可勾选后一次性原子导入。",
    "config.discovered.startCostRank": "起始成本排序",
    "config.discovered.importBtn": "批量导入选中模型",
    "config.discovered.importable": "可导入",
    "config.discovered.notImportable": "opencode 探针未就绪",
    "config.discovered.col.select": "选择",
    "config.discovered.col.status": "导入状态",
    "config.presets.title": "成员与模型配置（.teamcraft/role_presets.json）",
    "config.presets.desc": "仅展示并配置 6 个默认角色（CEO / CTO / Dev / Design / Test / Doc）绑定的模型与推理强度；带 _ 后缀的具体工作成员不在此处单独配置。未覆盖角色使用内置默认，保存不自动改动运行中成员。",
    "config.presets.invalidBanner": "角色预设文件损坏（{code}），当前有效配置不可用且已禁用写入；内置默认仍仅供对照。",
    "config.presets.staleBackendHint": "后端返回 404：当前运行中的 API 服务可能版本较旧，尚未提供 role-presets 接口。请重启最新版本的 TeamCraft API 服务后点击「重新加载」。",
    "config.presets.notInCatalog": "当前未加入候选目录",
    "config.presets.resetBtn": "恢复默认",
    "config.presets.col.role": "默认角色",
    "config.presets.col.default": "内置默认",
    "config.presets.col.model": "绑定模型",
    "config.presets.col.effort": "推理强度",
    "config.presets.source.default": "内置默认",
    "config.presets.source.override": "项目覆盖",
    "config.presets.source.invalid": "配置损坏",
    "config.preset.unavailable": "不可用",
    "config.preset.effortUnspecified": "未指定"
  },
  en: {
    docTitle: "TeamCraft · Project Console",
    navAria: "Console navigation",
    pages: {overview:"Project Overview", agents:"Members & Runtime", milestones:"Milestones", dependencies:"Dependencies", events:"Events & Notifications", usage:"Usage & Cost", config:"Configuration Center", prices:"Model Prices"},
    nav: {overview:"Overview", agents:"Members", milestones:"Milestones", dependencies:"Dependencies", events:"Events & Notifications", usage:"Usage & Cost", config:"Config Center", prices:"Model Prices"},
    "shell.project": "Project",
    "shell.refresh": "Refresh",
    "shell.access": "Connection",
    "shell.token": "Local session token",
    "shell.connect": "Connect",
    "shell.forget": "Clear token",
    "shell.tokenHint": "Token is stored in .teamcraft/api/session-token inside the project directory.",
    "shell.close": "Close",
    "shell.noProjects": "No projects in the current database.",
    "shell.subtitle": "Operations Console",
    "shell.navGroup.monitor": "Monitoring",
    "shell.navGroup.govern": "Governance",
    "shell.navGroup.config": "Configuration",
    "shell.sidebarCollapse": "Collapse sidebar",
    "shell.sidebarExpand": "Expand sidebar",
    "shell.themeToLight": "Switch to light theme",
    "shell.themeToDark": "Switch to dark theme",
    "shell.github": "GitHub Repository (DiQiTech-AI/teamcraft)",
    "shell.modeOnline": "Live stream",
    "shell.modeOffline": "Stream standby",
    "shell.allProjects": "Project Console",
    "toast.connected": "Connected to project console",
    "toast.refreshed": "Data refreshed",
    "toast.priceSaved": "Model price saved and recalculated",
    "toast.priceReset": "Model price reset to default",
    "toast.catalogSaved": "Model catalog saved",
    "toast.presetSaved": "Role preset saved",
    "toast.presetReset": "Role preset reset to default",
    "toast.reconciled": "Human reconcile submitted",
    "toast.milestoneSaved": "Milestone saved",
    "toast.milestoneExported": "Exported {count} milestones",
    "toast.milestoneImported": "Import complete: {create} created · {update} updated · {unchanged} unchanged",
    "toast.taskUnassigned": "Task unassigned from milestone",
    "toast.tokenCleared": "Local session token cleared",
    "signal.waitingConnect": "Waiting to connect",
    "signal.waitingSync": "Waiting to sync",
    "signal.streamOnline": "Event stream online",
    "signal.streamReconnecting": "Reconnecting event stream",
    "sync.lastSynced": "Last synced {time}",
    "error.requestFailed": "Request failed",
    "error.syncFailed": "Sync failed · {message}",
    "table.empty": "No records",
    "common.unreported": "Unreported",
    "common.unrecorded": "Not recorded",
    "usage.dim.unavailable": "unavailable (unreported, not 0)",
    "usage.dim.partial": "{sum} (partial — {count} unknown)",
    "usage.cost.partialSuffix": " (partial)",
    "usage.cost.unavailable": "unavailable — no cost reported or estimable",
    "usage.cost.estimatedSuffix": " (estimated)",
    "usage.cost.partialEstimate": " (partial estimate, {priced}/{total}{extra})",
    "usage.cost.partialReported": " (partial reported, {known}/{total}{more})",
    "usage.cost.moreEstimable": "; {count} more estimable",
    "usage.cost.unknownCount": "{count} unknown",
    "usage.cost.excludedCount": "{count} excluded",
    "usage.overall.costSummary": "Cost (by currency): {cost}",
    "usage.group.empty": "No grouped records",
    "usage.group.col.group": "Group",
    "usage.group.col.records": "Records",
    "usage.group.col.input": "Input tokens",
    "usage.group.col.output": "Output tokens",
    "usage.group.col.total": "Total tokens",
    "usage.group.col.cost": "Cost (by currency)",
    "usage.dq.title": "Data Quality & Methodology",
    "usage.dq.empty": "No data quality summary available",
    "usage.dq.exactTokens": "Input {input} · Output {output} · Cache {cache} · Total {total} ({records} exact)",
    "usage.dq.exactTokensEmpty": "unavailable (no exact records, not 0)",
    "usage.dq.exactCloudEmpty": "unavailable (no exact cloud estimate, not 0)",
    "usage.dq.exactCloudExcl": ", excluding {count} unavailable cloud records",
    "usage.dq.exactCloudValue": "{amount} microunits{unit} · estimated ({records} exact cloud records only{excl})",
    "usage.dq.noMissingReasons": "No missing model usage records",
    "usage.dq.desc": "Records are strictly separated by source: exact records are provider-reported and verifiable; legacy unavailable records are model calls whose usage could not be captured (never counted as 0); non-model local check/command records are local commands (no model invoked). Strict totals and the savings panel preserve partial/unavailable semantics without mixing partial sums.",
    "usage.dq.field.categories": "Record categories",
    "usage.dq.field.categoriesVal": "exact {exact} · estimated {estimated} · missing model usage {missing} · non-model local commands {nonModel}",
    "usage.dq.field.exactTokens": "exact-only tokens (exact known sum only, not strict total)",
    "usage.dq.field.exactCloud": "exact-only cloud cost estimate (estimated, excluded from strict savings)",
    "usage.dq.field.missingReasons": "Missing model usage reasons",
    "usage.rows.nonModelTag": "Non-model local check/command",
    "usage.rows.nonModelHarness": "non-model local command",
    "usage.rows.unavailableNoReason": "unavailable (no reason recorded)",
    "usage.rows.exactSource": "exact provider-reported",
    "usage.rows.estimatedDerived": "estimated derived",
    "usage.rows.col.role": "Role",
    "usage.rows.col.harness": "Harness",
    "usage.rows.col.model": "Model",
    "usage.rows.col.locality": "Locality",
    "usage.rows.col.precision": "Precision",
    "usage.rows.col.detail": "Details",
    "usage.rows.col.input": "Input",
    "usage.rows.col.output": "Output",
    "usage.rows.col.total": "Total",
    "usage.rows.col.cost": "Cost",
    "usage.rows.col.outcome": "Outcome",
    "usage.savings.title": "Savings Panel (estimated)",
    "usage.savings.empty": "No available data",
    "usage.savings.badgeSaved": "Est. saved {pct}",
    "usage.savings.badgeSavedPartial": "Partial est. saved {pct}",
    "usage.savings.badgeLocal": "Local {pct}%",
    "usage.savings.badgeNoLocal": "No local usage",
    "usage.savings.localTokens": "Local tokens",
    "usage.savings.cloudTokens": "Cloud tokens",
    "usage.savings.localShareSub": "Local handled {tokens} ({pct}%)",
    "usage.savings.cloudShareSub": "Cloud used {tokens} ({pct}%)",
    "usage.savings.allCloudSub": "If all-cloud ≈ {amount}",
    "usage.savings.tokenShareLabel": "Local token share",
    "usage.savings.tokenShareSub": "Total {total} tokens",
    "usage.savings.noLocalSub": "No local model usage detected yet",
    "usage.savings.localBar": "Local {tokens} ({pct}%)",
    "usage.savings.cloudBar": "Cloud {tokens} ({pct}%)",
    "usage.savings.totalBar": "Total {tokens}",
    "usage.savings.avoidedExactOnly": "Estimated avoided cost (exact-only · estimated)",
    "usage.savings.avoidedPartial": "Avoided Cloud Cost (Partial)",
    "usage.savings.avoided": "Estimated avoided cost",
    "usage.savings.cloudExactOnly": "Estimated cloud cost (exact-only · estimated)",
    "usage.savings.cloudPartial": "Est. Cloud Cost (Partial)",
    "usage.savings.cloud": "Estimated cloud cost (estimated)",
    "usage.savings.ratioExactOnly": "Estimated savings ratio (exact-only · estimated)",
    "usage.savings.ratioPartial": "Estimated Savings (Partial)",
    "usage.savings.ratio": "Estimated savings ratio",
    "usage.savings.noteExcl": "exact-only estimated: computed from {local} exact local and {cloud} exact cloud records (strict totals exclude {excl} unavailable records and remain null).",
    "usage.savings.noteNoExcl": "exact-only estimated: computed from exact records; strict totals are preserved separately.",
    "usage.savings.notePartial": "Partial lower bound: priced {localPriced}/{localTotal} local and {cloudPriced}/{cloudTotal} cloud exact records; strict totals remain null.",
    "usage.savings.notePartialModels": "Partial lower bound: priced {localPriced}/{localTotal} local and {cloudPriced}/{cloudTotal} cloud exact records; unpriced model(s): {models} (configure in Model Prices). Strict totals remain null.",
    "usage.view.unavailable": "Usage data unavailable (not returned by API)",
    "usage.metric.records": "Usage Records",
    "usage.metric.recordsInfo": "durable ledger · failed attempts included",
    "usage.metric.exactInfo": "provider-reported",
    "usage.metric.estimatedInfo": "derived",
    "usage.metric.unavailableInfo": "unreported (not 0)",
    "usage.overall.prefix": "Overall status: {label}",
    "usage.overall.corrupt": " · {count} corrupt records skipped",
    "usage.card.byHarness": "By Harness",
    "usage.card.byModel": "By Model",
    "usage.card.byHarnessModel": "By Harness / Model",
    "usage.card.details": "Usage Details",
    "usage.card.detailsMore": " (paginated; groupings & savings cover all filtered records)",
    "usage.page.prev": "Previous",
    "usage.page.next": "Next",
    "usage.page.range": "Showing {start}–{end} of {total} rows",
    "usage.page.empty": "Showing 0 of {total} rows",
    labels: {
      active:"Active", running:"Running", idle:"Idle", working:"Working", done:"Done",
      planned:"Planned", completed:"Completed", pending:"Pending", submitted:"Submitted",
      acknowledged:"Acknowledged", processed:"Processed", blocked:"Blocked", failed:"Failed",
      unknown:"Unknown", missing:"Missing", ready:"Ready", verifying:"Verifying",
      ready_to_merge:"Ready to Merge", needs_human:"Needs Human", cancelled:"Cancelled",
      exited:"Exited", sending:"Sending", starting:"Starting", finished:"Finished",
      released:"Released", reserved:"Reserved", pane_created:"Pane Created",
      agent_started:"Agent Started", prompt_submitting:"Submitting Prompt",
      prompt_submitted:"Prompt Submitted", prompt_skipped:"Prompt Skipped",
      split_requested:"Split Requested", split_ambiguous:"Split Ambiguous",
      start_requested:"Start Requested", start_ambiguous:"Start Ambiguous",
      prompt_ambiguous:"Prompt Ambiguous"
    },
    "common.none": "None",
    "common.yes": "Yes",
    "common.no": "No",
    "common.listSep": ", ",
    "common.cancel": "Cancel",
    "state.history": "History · {state}",
    "state.unobserved": "Unobserved",
    "members.cardTitle": "Members",
    "members.col.member": "Member",
    "members.col.role": "Role",
    "members.col.phase": "Member lifecycle",
    "members.col.session": "Session",
    "members.col.task": "Current Task",
    "members.col.taskStatus": "Task Status",
    "members.col.model": "Model",
    "members.col.effort": "Effort",
    "members.col.lastUpdate": "Last Update",
    "members.cancel.archive": "Historical archive",
    "members.cancel.abandoned": "Assignment abandoned",
    "members.cancel.archiveHint": "Task record was archived through cancellation",
    "members.unlinkedTask": "No task",
    "members.effort.unconfigured": "Unconfigured",
    "members.filter.all": "All members",
    "members.filter.active": "Active only",
    "members.filter.placeholder": "Filter member, role, model, or task...",
    "members.filter.aria": "Filter members",
    "members.filter.count": "Showing {shown} of {total} members",
    "members.filter.empty": "No members match the current filter",
    "member.field.role": "Role",
    "member.field.phase": "Lifecycle Phase",
    "member.field.responsibility": "Responsibility",
    "member.field.sessionState": "Session State",
    "member.field.observedAt": "Observed At",
    "member.field.task": "Task",
    "member.field.taskStatus": "Task Status",
    "member.field.attemptStatus": "Attempt Status",
    "member.field.lastReport": "Last Report",
    "member.field.kind": "Harness",
    "member.field.provider": "Provider",
    "member.field.configuredModel": "Configured Model",
    "member.field.reportedModel": "Reported Model",
    "member.field.observedModel": "Observed Model",
    "member.field.reasoningEffort": "Reasoning Effort",
    "member.field.totalTokens": "Total Tokens",
    "member.field.partialRecords": " (partial)",
    "member.field.elapsed": "Elapsed",
    "member.field.elapsedUnit": "{seconds}s",
    "member.field.startTimeout": "Start Timeout",
    "member.field.readOnly": "Read-only",
    "member.field.branch": "Branch",
    "member.field.taskId": "Task ID",
    "member.field.attemptId": "Attempt ID",
    "member.field.sessionId": "Session ID",
    "task.field.status": "Status",
    "task.field.milestone": "Milestone",
    "task.field.owner": "Owner",
    "task.field.unassigned": "No owner",
    "task.field.upstream": "Dependencies",
    "task.field.blockingPath": "Blocking Path",
    "task.field.taskId": "Task ID",
    "task.reconcile.title": "Human Reconcile",
    "task.reconcile.resolution": "Resolution",
    "task.reconcile.actor": "Actor",
    "task.reconcile.reason": "Reason",
    "task.reconcile.submit": "Submit Human Reconcile",
    "task.reconcile.loading": "Loading task version…",
    "task.reconcile.required": "Actor and reason are required.",
    "task.reconcile.notNeedsHuman": "Task status is {status}; human reconcile applies only to needs-human tasks.",
    "task.reconcile.hint": "ready requires zero Attempts and all dependencies done; blocked/failed accept terminal prior Attempts. The API decides.",
    "overview.metric.members": "Team Members",
    "overview.metric.membersInfo": "registered members",
    "overview.metric.running": "Running Tasks",
    "overview.metric.runningInfo": "currently executing",
    "overview.metric.blocked": "Blocked Tasks",
    "overview.metric.blockedInfo": "including unmet dependencies",
    "overview.metric.pendingCeo": "Pending CEO",
    "overview.metric.pendingCeoInfo": "queued and delivering",
    "overview.kpi.activeMembers": "Active Members",
    "overview.kpi.activeMembersSub": "Working {working} · Idle {idle} · Blocked {blocked}",
    "overview.kpi.taskProgress": "Task Progress",
    "overview.kpi.taskProgressSub": "Running {running} · Ready {ready} · Verifying {verifying}",
    "overview.kpi.alerts": "Pending Alerts",
    "overview.kpi.alertsSub": "Needs Human {needsHuman} · Blocked {blocked} · Failed {failed}",
    "overview.kpi.alertsClear": "Healthy — no active alerts",
    "overview.kpi.usage": "Usage & Locality",
    "overview.kpi.savings": "Savings & Usage",
    "overview.kpi.usageExact": "{count} exact",
    "overview.kpi.usageSub": "Local {local} · Cloud {cloud}",
    "overview.kpi.usageUnreported": "Unreported (not 0)",
    "overview.cost.title": "Cost & Savings",
    "overview.cost.viewUsage": "View Usage →",
    "overview.cost.overallLabel": "Overall Cost",
    "overview.cost.savingsLabel": "Local Cost Savings",
    "overview.cost.totalTokens": "Total tokens: {tokens}",
    "overview.cost.avoidedSub": "Saved cloud {amount}",
    "overview.cost.avoidedExactSub": "Exact-only saved {amount}",
    "overview.cost.avoidedPartialSub": "Saved cloud {amount} · Partial est. · {priced}/{total} local priced",
    "overview.cost.partialBadge": "Partial est.",
    "overview.cost.unpricedHint": "Unpriced: {models} — configure in Model Prices",
    "overview.cost.localHandled": "Local handled {tokens}",
    "overview.cost.noBaseline": "No cloud baseline yet",
    "overview.cost.exactBadge": "Exact {exact}/{total}",
    "overview.cost.unreportedBadge": "Unreported (not 0)",
    "overview.cost.localShare": "Local {tokens} ({pct}%)",
    "overview.cost.cloudShare": "Cloud {tokens}",
    "overview.cost.cloudEquiv": "Cloud equiv. {amount}",
    "overview.cost.noTokens": "No token telemetry yet (unreported is not 0)",
    "overview.cost.estimatedNote": "Estimated",
    "overview.cost.reportedNote": "Reported",
    "overview.alerts.badgeCount": "{count} alerts",
    "overview.alerts.badgeClear": "Healthy",
    "overview.alerts.clearText": "No blocked, failed, or pending alerts",
    "overview.alerts.more": "View all {count} pending alerts →",
    "overview.alerts.wakeTitle": "Wake alert · {member}",
    "overview.card.liveFeed": "Live Activity & Alerts",
    "overview.action.viewEvents": "View All →",
    "overview.feed.empty": "No recent activity or alerts",
    "overview.feed.alertTag": "Alert",
    "overview.feed.wakeTag": "Wake",
    "overview.feed.eventTag": "Event",
    "overview.feed.justNow": "Just now",
    "overview.feed.minsAgo": "{n}m ago",
    "overview.feed.hoursAgo": "{n}h ago",
    "overview.feed.daysAgo": "{n}d ago",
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
    "topo.action.viewMembers": "View Members →",
    "overview.stage.progress": "{done} / {total} tasks accepted",
    "overview.stage.noActive": "No active milestone",
    "overview.stage.none": "No project milestones yet",
    "overview.attention.reconcile": "{count} notifications need reconciliation",
    "overview.attention.clear": "No blocked tasks or alert notifications",
    "overview.card.milestone": "Current Milestone",
    "overview.action.viewPlan": "View Plan",
    "overview.milestones.title": "Project Milestones",
    "overview.milestones.stagesDone": "{done} / {total} stages completed",
    "overview.milestones.viewAll": "View All →",
    "overview.milestones.empty": "No project milestones yet. Plan delivery stages on the Milestones page.",
    "overview.milestones.gotoMilestones": "Go to Milestones",
    "overview.milestones.activePill": "Active {count}",
    "overview.milestones.blockedPill": "Blocked {count}",
    "overview.milestones.plannedPill": "Planned {count}",
    "overview.milestones.unassignedPill": "Unassigned {count}",
    "overview.milestones.effectiveLabel": "{done} / {total} effective tasks done",
    "overview.milestones.noEffective": "No effective tasks (—)",
    "overview.milestones.currentStage": "Active: {title}",
    "overview.milestones.completedPill": "Done {count}",
    "overview.milestones.taskDone": "Done {count}",
    "overview.milestones.taskInProgress": "In progress {count}",
    "overview.milestones.taskPending": "Pending {count}",
    "overview.milestones.taskAttention": "Attention {count}",
    "overview.milestones.stageCount": "{done}/{total}",
    "overview.milestones.stageNoTasks": "No tasks",
    "overview.milestones.progressAria": "Overall project milestone completion",
    "overview.card.attention": "Needs Attention",
    "overview.card.members": "Member Runtime Status",
    "overview.action.viewMembers": "View Members",
    "overview.card.events": "Recent Events",
    "events.col.time": "Time",
    "events.col.event": "Event",
    "events.col.task": "Task",
    "editor.assignLabel": "Select task to assign to this stage",
    "editor.titleLabel": "Milestone Name",
    "editor.descriptionLabel": "Description (multi-line supported)",
    "editor.descriptionPlaceholder": "Describe stage goals, scope, or exit criteria...",
    "editor.statusLabel": "Stage Status",
    "editor.positionLabel": "Sort Position (non-negative integer)",
    "editor.save": "Save",
    "editor.modal.assign": "Assign Task",
    "editor.modal.edit": "Edit Milestone",
    "editor.modal.new": "New Milestone",
    "editor.invalidTitle": "Milestone name is required.",
    "editor.titleTooLong": "Milestone name exceeds the 512-byte limit.",
    "editor.descTooLong": "Description exceeds the 4096-byte limit.",
    "editor.invalidPosition": "Position must be a non-negative integer.",
    "editor.noChanges": "No fields were changed.",
    "editor.assignEmpty": "All project tasks are already assigned to this milestone.",
    "editor.assignMoveHint": "Currently assigned to '{from}'. Saving will move it to '{to}'.",
    "plans.accepted": "{done}/{total} accepted",
    "plans.edit": "Edit",
    "plans.assign": "Assign Task",
    "plans.action.unassign": "Unassign",
    "plans.col.completion": "Completion",
    "plans.col.task": "Task",
    "plans.col.status": "Status",
    "plans.col.upstreamStage": "Dependencies",
    "plans.col.stage": "Milestone",
    "plans.col.owner": "Owner",
    "plans.col.dependsOn": "Depends On",
    "plans.col.actions": "Actions",
    "plans.unarchived": "No milestone",
    "plans.empty": "No milestones yet. Create a stage first, then assign existing tasks.",
    "plans.card.milestones": "Project Milestones",
    "plans.action.new": "New Milestone",
    "plans.action.export": "Export Plan",
    "plans.action.import": "Import Plan",
    "plans.import.title": "Import Milestone Plan",
    "plans.import.hint": "Incremental merge by title: updates descriptions and positions, preserves local statuses by default, never deletes local stages, and never unbinds tasks.",
    "plans.import.fileLabel": "Choose plan JSON file (<= 1 MiB)",
    "plans.import.jsonLabel": "Or paste plan JSON",
    "plans.import.placeholder": "Paste schema_version 1 milestone plan JSON...",
    "plans.import.syncStatus": "Sync stage status (overwrite local status)",
    "plans.import.preview": "Preview Changes",
    "plans.import.confirm": "Confirm Import",
    "plans.import.digest": "Plan SHA-256: {digest}",
    "plans.import.countCreate": "Create {count}",
    "plans.import.countUpdate": "Update {count}",
    "plans.import.countUnchanged": "Unchanged {count}",
    "plans.import.countLocalOnly": "Local only {count}",
    "plans.import.noChanges": "No stages require changes.",
    "plans.import.action.create": "Create",
    "plans.import.action.update": "Update",
    "plans.import.emptyInput": "Select a JSON file or paste a milestone plan first.",
    "plans.import.fileTooLarge": "Plan content exceeds the 1 MiB size limit.",
    "plans.import.errorGeneric": "Milestone plan operation failed. Check the content and try again.",
    "plans.card.tasks": "Tasks & Dependencies",
    "plans.summary.totalStages": "{count} stages",
    "plans.summary.completed": "Completed {count}",
    "plans.summary.active": "Active {count}",
    "plans.summary.planned": "Planned {count}",
    "plans.summary.blocked": "Blocked {count}",
    "plans.summary.unassignedActive": "Unassigned active {count}",
    "plans.progress.effective": "{done} / {total} effective tasks done",
    "plans.progress.noEffective": "No effective tasks",
    "plans.filter.all": "All",
    "plans.filter.notDone": "Not done",
    "plans.filter.done": "Done",
    "plans.filter.hideCancelled": "Hide cancelled",
    "plans.breakdown.done": "Done",
    "plans.breakdown.in_progress": "In progress",
    "plans.breakdown.pending": "Pending",
    "plans.breakdown.attention": "Needs attention",
    "plans.breakdown.cancelled": "Cancelled",
    "plans.stage.tasksSummary": "Tasks ({shown} / {total})",
    "plans.stage.tasksSummaryAll": "Tasks ({total})",
    "plans.stage.completedWarning": "Stage marked completed with {remaining} effective tasks remaining",
    "plans.stage.depBlockedBadge": "Waiting upstream",
    "plans.empty.stageNoTasks": "No tasks assigned to this milestone yet.",
    "plans.empty.allCancelled": "All tasks in this stage are cancelled (uncheck 'Hide cancelled' to view).",
    "plans.empty.filterMismatch": "No tasks match the current filter.",
    "plans.unassigned.title": "Tasks Without Milestone",
    "plans.unassigned.viewInDeps": "Inspect in Dependencies →",
    "plans.unassigned.empty": "All tasks are assigned to a milestone.",
    "plans.unassigned.emptyHidden": "All unassigned tasks are cancelled (uncheck 'Hide cancelled' to view).",
    "deps.summary.effective": "Effective Tasks",
    "deps.summary.effectiveSub": "{total} total ({cancelled} cancelled)",
    "deps.summary.withDeps": "With Dependencies",
    "deps.summary.withDepsSub": "Has upstream or downstream links",
    "deps.summary.blocked": "Dep Blocked",
    "deps.summary.blockedSub": "Upstream task not done",
    "deps.summary.ready": "Unblocked",
    "deps.summary.readySub": "All upstream dependencies met",
    "deps.summary.unassigned": "No Milestone",
    "deps.summary.unassignedSub": "Active and unassigned to stage",
    "deps.graph.title": "Task Dependency Graph",
    "deps.graph.aria": "Project task dependency directed acyclic graph",
    "deps.graph.empty": "No task dependency edges yet. Edges appear automatically once tasks declare upstream dependencies.",
    "deps.graph.legendMet": "Dependency met",
    "deps.graph.legendWait": "Waiting upstream",
    "deps.table.title": "All Tasks & Dependencies",
    "deps.filter.all": "All",
    "deps.filter.notDone": "Not done",
    "deps.filter.done": "Done",
    "deps.filter.depBlocked": "Blocked by upstream",
    "deps.filter.unassigned": "No milestone",
    "deps.filter.searchPlaceholder": "Filter by task, milestone, owner, or status...",
    "deps.filter.searchAria": "Filter task dependencies",
    "deps.filter.count": "Showing {shown} of {total} tasks",
    "deps.col.upstream": "Upstream",
    "deps.col.downstream": "Downstream",
    "deps.dep.met": "Met",
    "deps.dep.wait": "Pending",
    "deps.empty.noTasks": "No tasks in this project yet.",
    "deps.empty.allCancelled": "All tasks are cancelled (uncheck 'Hide cancelled' to view).",
    "deps.empty.noUnassigned": "No unassigned tasks right now.",
    "deps.empty.filterMismatch": "No tasks match the current filter.",
    "deps.action.newTask": "New Task",
    "deps.action.manageDeps": "Manage Deps",
    "deps.create.modalTitle": "Create Task",
    "deps.create.titleLabel": "Task Title",
    "deps.create.titlePlaceholder": "e.g. Implement login form validation",
    "deps.create.descLabel": "Description (optional)",
    "deps.create.descPlaceholder": "Optional scope, context, or acceptance notes...",
    "deps.create.kindLabel": "Kind",
    "deps.create.kindShip": "Ship (ship)",
    "deps.create.kindScout": "Scout (scout)",
    "deps.create.riskLabel": "Risk",
    "deps.create.riskNormal": "Normal (normal)",
    "deps.create.riskHigh": "High (high)",
    "deps.create.riskCritical": "Critical (critical)",
    "deps.create.priorityLabel": "Priority",
    "deps.create.milestoneLabel": "Milestone (optional)",
    "deps.create.milestoneNone": "Unassigned",
    "deps.create.depsLabel": "Upstream Dependencies (optional)",
    "deps.create.depsEmpty": "No eligible upstream tasks in this project yet.",
    "deps.create.submit": "Create Task",
    "deps.create.submitting": "Creating...",
    "deps.create.titleRequired": "Task title is required.",
    "deps.create.priorityInvalid": "Priority must be an integer.",
    "deps.create.milestoneBindFailed": "Task created, but milestone assignment failed: {message}",
    "deps.manage.modalTitle": "Manage Dependencies",
    "deps.manage.loading": "Loading latest task state and version...",
    "deps.manage.currentTitle": "Current Upstream Dependencies",
    "deps.manage.currentEmpty": "This task has no upstream dependencies.",
    "deps.manage.remove": "Remove",
    "deps.manage.addTitle": "Add Upstream Dependency",
    "deps.manage.addPlaceholder": "Select an upstream task...",
    "deps.manage.addBtn": "Add Dependency",
    "deps.manage.noCandidates": "No eligible upstream tasks available to add.",
    "deps.manage.terminalHint": "Task status is '{status}' (terminal); dependencies are read-only.",
    "deps.manage.notEditableHint": "Task status is '{status}'; dependencies can only be edited when pending, ready, or blocked.",
    "deps.manage.selectRequired": "Please select an upstream task first.",
    "deps.manage.cycleError": "Cannot add: this dependency would form a cycle ({message}).",
    "deps.manage.versionConflict": "Task version changed (conflict); refreshed latest state, please retry.",
    "toast.taskCreated": "Task created",
    "toast.depAdded": "Dependency added",
    "toast.depRemoved": "Dependency removed",
    "activity.filterPlaceholder": "Filter event kind, task, or wake state",
    "activity.filterAria": "Filter events and notifications",
    "activity.col.recipient": "Recipient",
    "activity.col.deliveryStatus": "Delivery Status",
    "activity.col.source": "Source",
    "activity.col.updatedAt": "Updated",
    "activity.wake.title": "Notification Record",
    "activity.wake.id": "Wake ID",
    "activity.wake.eventCount": "Event Count",
    "activity.wake.eventSeq": "Event Sequence",
    "activity.wake.submitted": "Submitted",
    "activity.wake.acknowledged": "Acknowledged",
    "activity.wake.processed": "Processed",
    "activity.wake.detail": "Detail",
    "activity.card.wakes": "CEO Notifications",
    "activity.card.events": "Recent 100 Events",
    "relations.title": "Member Relationships",
    "relations.pickerAria": "Inspect member relationships",
    "relations.emptyMembers": "No registered members yet",
    "relations.emptyLinks": "No spawned panes or task dependencies linked to this member.",
    "relations.spawnedPane": "Spawned pane",
    "relations.bridgedPane": "Bridged spawn",
    "relations.unassigned": "Unassigned member",
    "relations.upstreamTask": "Upstream task",
    "relations.depSatisfied": "Dependency met",
    "relations.depUpstream": "Upstream dependency",
    "prices.card.title": "Model Prices (USD / 1M tokens)",
    "prices.desc": "Units: USD per 1M tokens (stored as integer microunits). Rates are for estimation only; saving or resetting recalculates historical estimates without modifying recorded tokens or exact bills. Blank = unknown (never 0); 0 = explicitly free.",
    "prices.loading": "Loading model prices...",
    "prices.reload": "Reload",
    "prices.unavailable": "Model prices unavailable ({code}): {message}",
    "prices.col.model": "Model",
    "prices.col.input": "Input (USD/1M)",
    "prices.col.output": "Output (USD/1M)",
    "prices.col.cache": "Cache Read (USD/1M)",
    "prices.col.source": "Source & Version",
    "prices.col.actions": "Actions",
    "prices.badge.used": "used",
    "prices.source.default": "default",
    "prices.source.override": "project override",
    "prices.source.registered": "registered (read-only)",
    "prices.source.unavailable": "unavailable",
    "prices.defaultNote": "default: {value}",
    "prices.readonlyHint": "read-only (registered snapshot)",
    "prices.action.edit": "Edit",
    "prices.action.reset": "Reset default",
    "prices.action.save": "Save adjustment",
    "prices.action.cancel": "Cancel",
    "prices.editor.title": "Adjust Model Price · {model}",
    "prices.editor.aliases": "Affected aliases: {aliases}",
    "prices.editor.defaultSummary": "Default: Input {input} · Output {output} · Cache {cache}",
    "prices.editor.placeholder": "blank = unknown",
    "prices.editor.invalidRate": "Enter a non-negative decimal with up to 6 decimal places (blank = unknown, 0 = free).",
    "prices.editor.allEmpty": "At least one rate must be set; use Reset default to remove an override.",
    "prices.editor.saving": "Saving...",
    "prices.editor.conflict": "Conflict (409): {message} — reload latest prices before retrying.",
    "config.tabs.aria": "Configuration sections",
    "config.tab.members": "Default Role Models",
    "config.tab.models": "Model Catalog",
    "config.tab.prices": "Model Prices",
    "config.loading": "Loading configuration...",
    "config.readonlyBanner": "Backend is running in read-only mode (Command service disabled). Configuration can be inspected but all write actions are disabled.",
    "config.action.reload": "Reload",
    "config.action.edit": "Edit",
    "config.action.delete": "Delete",
    "config.action.save": "Save",
    "config.action.cancel": "Cancel",
    "config.action.saving": "Saving...",
    "config.action.confirmDelete": "Confirm delete",
    "config.conflict.banner": "Conflict (409): {message} — your draft was preserved and latest config was reloaded; review and retry manually.",
    "config.conflict.generic": "Configuration changed; review latest state and retry.",
    "config.locality.local": "Local",
    "config.locality.cloud": "Cloud",
    "config.members.title": "Member Current Configuration",
    "config.members.desc": "Displays each member's harness, configured model and source, frozen locality, reasoning effort, reported usage model, and role preset comparison without guessing unknown facts.",
    "config.members.empty": "No registered members",
    "config.members.col.member": "Role & Member",
    "config.members.col.status": "Status",
    "config.members.memberState": "Member",
    "config.members.taskState": "Task",
    "config.members.col.harness": "Harness",
    "config.members.col.configuredModel": "Configured Model",
    "config.members.col.provider": "Provider",
    "config.members.col.locality": "Locality",
    "config.members.col.effort": "Reasoning Effort",
    "config.members.col.reportedModel": "Reported Usage Model",
    "config.members.col.presetCompare": "Preset Match",
    "config.members.modelSource.launch_config": "Source: launch config",
    "config.members.modelSource.route_decided": "Source: route decided",
    "config.members.modelSource.agent_record": "Source: agent record",
    "config.members.effortSource.explicit_arg": "Source: explicit arg",
    "config.members.effortSource.model_suffix": "Source: model suffix",
    "config.members.effortSource.observed_session": "Source: live session",
    "config.members.effortSource.unconfigured": "Source: unconfigured",
    "config.members.deviation": "Model mismatch",
    "config.members.preset.matches": "Matches preset",
    "config.members.preset.differs": "Differs from preset",
    "config.members.preset.insufficient": "Insufficient info",
    "config.probe.healthy": "Probe healthy",
    "config.probe.expired": "Probe expired",
    "config.probe.unprobed": "No valid probe",
    "config.probe.ttl": "{seconds}s left",
    "config.probe.sourceUnavailable": "Capability probe snapshot verification failed; probe statuses are degraded and local import is disabled.",
    "config.probe.reason.missing": "Missing probe snapshot",
    "config.probe.reason.unhealthy": "Probe unhealthy",
    "config.probe.reason.model_missing": "Model absent from snapshot",
    "config.probe.reason.unsupported": "Capability unsupported",
    "config.probe.reason.future": "Future probe timestamp",
    "config.probe.reason.evidence_mismatch": "Evidence mismatch",
    "config.catalog.title": "Candidate Model Catalog (.teamcraft/routes.json)",
    "config.catalog.desc": "Manage project route candidates. Probe status reflects persisted capability snapshots only and does not guarantee dispatch readiness.",
    "config.catalog.assuranceHint": "Assurance levels: normal >= 1, high risk requires >= 2, critical risk requires >= 3.",
    "config.catalog.empty": "No route catalog candidates yet. Add one or import from healthy local services.",
    "config.catalog.addBtn": "Add candidate",
    "config.catalog.drawerAdd": "Add Model Candidate",
    "config.catalog.drawerEdit": "Edit Model Candidate",
    "config.catalog.invalidBanner": "Route catalog file is invalid or contains duplicate keys ({code}). Writes are disabled until repaired locally.",
    "config.catalog.lastEntryLocked": "At least one candidate must remain in routes.json; deleting the last entry is disabled.",
    "config.catalog.deleteTitle": "Delete Model Candidate",
    "config.catalog.deleteConfirm": "Delete {model} from the project route catalog?",
    "config.catalog.invalidIdentifier": "Provider and model must be safe identifiers (letters, digits, and . _ + : - only; no spaces or slashes).",
    "config.catalog.invalidNumber": "Assurance must be an integer 0-3 and cost rank must be a non-negative integer.",
    "config.catalog.col.harness": "Harness",
    "config.catalog.col.provider": "Provider",
    "config.catalog.col.model": "Model",
    "config.catalog.col.locality": "Locality",
    "config.catalog.col.assurance": "Assurance",
    "config.catalog.col.costRank": "Cost Rank",
    "config.catalog.col.probe": "Probe Status",
    "config.catalog.col.actions": "Actions",
    "config.discovered.title": "Healthy Local Service Models",
    "config.discovered.desc": "Discovered from persisted local capability snapshots and not yet in the catalog. Select models to import atomically.",
    "config.discovered.startCostRank": "Starting cost rank",
    "config.discovered.importBtn": "Import selected",
    "config.discovered.importable": "Importable",
    "config.discovered.notImportable": "opencode probe unavailable",
    "config.discovered.col.select": "Select",
    "config.discovered.col.status": "Status",
    "config.presets.title": "Default Role Model Config (.teamcraft/role_presets.json)",
    "config.presets.desc": "Configure the bound model and reasoning effort for the 6 canonical default roles (CEO / CTO / Dev / Design / Test / Doc) only. Concrete runtime workers are not listed here; unset roles inherit built-in defaults without altering running members.",
    "config.presets.invalidBanner": "Role presets file is invalid ({code}). Effective presets are unavailable and writes are disabled; built-in defaults remain visible.",
    "config.presets.staleBackendHint": "Backend returned 404: the running API server may be outdated and missing the role-presets endpoint. Restart the latest TeamCraft API server, then click Reload.",
    "config.presets.notInCatalog": "Not currently in catalog",
    "config.presets.resetBtn": "Reset default",
    "config.presets.col.role": "Default Role",
    "config.presets.col.default": "Built-in Default",
    "config.presets.col.model": "Bound Model",
    "config.presets.col.effort": "Reasoning Effort",
    "config.presets.source.default": "Built-in default",
    "config.presets.source.override": "Project override",
    "config.presets.source.invalid": "Invalid",
    "config.preset.unavailable": "unavailable",
    "config.preset.effortUnspecified": "Unspecified"
  }
};
function readStoredLang() {
  try {
    const saved = window.sessionStorage && sessionStorage.getItem(LANG_KEY);
    return saved === "en" || saved === "zh" ? saved : "zh";
  } catch {
    return "zh";
  }
}
function saveLang(next) {
  try {
    if (window.sessionStorage) sessionStorage.setItem(LANG_KEY, next);
  } catch { /* ignore storage restrictions */ }
}
let lang = readStoredLang();
function t(key, vars) {
  const dict = I18N[lang] || I18N.zh;
  let text = Object.prototype.hasOwnProperty.call(dict, key)
    ? dict[key]
    : (Object.prototype.hasOwnProperty.call(I18N.zh, key) ? I18N.zh[key] : key);
  if (vars) {
    for (const [k, v] of Object.entries(vars)) text = text.replaceAll("{" + k + "}", String(v));
  }
  return text;
}
function pageTitle(v) {
  return (I18N[lang]?.pages || I18N.zh.pages)[v] || I18N.zh.pages[v] || v;
}
function navLabel(v) {
  return (I18N[lang]?.nav || I18N.zh.nav)[v] || I18N.zh.nav[v] || v;
}
function labelOf(s) {
  const map = I18N[lang]?.labels || I18N.zh.labels;
  return (s && (map[s] || I18N.zh.labels[s])) || s;
}
const THEME_KEY = "tc.theme";
const SIDEBAR_KEY = "tc.sidebar";
function readStoredTheme() {
  try {
    const saved = window.sessionStorage && sessionStorage.getItem(THEME_KEY);
    return saved === "light" || saved === "dark" ? saved : "dark";
  } catch {
    return "dark";
  }
}
function saveTheme(next) {
  try {
    if (window.sessionStorage) sessionStorage.setItem(THEME_KEY, next);
  } catch { /* ignore storage restrictions */ }
}
function readStoredSidebar() {
  try {
    return Boolean(window.sessionStorage && sessionStorage.getItem(SIDEBAR_KEY) === "collapsed");
  } catch {
    return false;
  }
}
function saveSidebar(collapsed) {
  try {
    if (window.sessionStorage) sessionStorage.setItem(SIDEBAR_KEY, collapsed ? "collapsed" : "expanded");
  } catch { /* ignore storage restrictions */ }
}
let theme = readStoredTheme();
let sidebarCollapsed = readStoredSidebar();
function applyTheme(next) {
  theme = next === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  saveTheme(theme);
  const btn = $("theme-toggle");
  if (btn) {
    const label = theme === "light" ? t("shell.themeToDark") : t("shell.themeToLight");
    btn.setAttribute("aria-label", label);
    btn.setAttribute("title", label);
    btn.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
  }
}
function applySidebar(collapsed) {
  sidebarCollapsed = Boolean(collapsed);
  document.body.classList.toggle("sidebar-collapsed", sidebarCollapsed);
  saveSidebar(sidebarCollapsed);
  const btn = $("sidebar-toggle");
  if (btn) {
    const label = sidebarCollapsed ? t("shell.sidebarExpand") : t("shell.sidebarCollapse");
    btn.setAttribute("aria-label", label);
    btn.setAttribute("title", label);
    btn.setAttribute("aria-expanded", sidebarCollapsed ? "false" : "true");
  }
}
function updateBreadcrumb() {
  const crumb = $("crumb-project");
  if (!crumb) return;
  const sel = $("project-select");
  const opt = sel && sel.selectedOptions && sel.selectedOptions[0];
  crumb.textContent = (opt && opt.textContent) || t("shell.allProjects");
}
function showToast(message, tone="ok") {
  const stack = $("toast-stack");
  if (!stack || !message) return;
  const node = el("div", message, "toast " + tone);
  stack.append(node);
  while (stack.childElementCount > 4) stack.firstElementChild.remove();
  setTimeout(() => { node.remove(); }, 3200);
}
function setNavButtonLabel(btn, text) {
  const span = btn.querySelector(".nav-label");
  if (span) span.textContent = text;
  else btn.textContent = text;
  btn.setAttribute("title", text);
}
function applyStatic() {
  document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
  document.title = t("docTitle");
  $("nav")?.setAttribute("aria-label", t("navAria"));
  document.querySelectorAll("#nav [data-view]").forEach(b => { setNavButtonLabel(b, navLabel(b.dataset.view)); });
  const ids = { "label-project":"shell.project", "refresh":"shell.refresh", "access":"shell.access",
    "label-token":"shell.token", "connect-btn":"shell.connect", "forget":"shell.forget",
    "token-hint":"shell.tokenHint", "close":"shell.close",
    "brand-subtitle":"shell.subtitle", "nav-group-monitor":"shell.navGroup.monitor",
    "nav-group-govern":"shell.navGroup.govern", "nav-group-config":"shell.navGroup.config" };
  for (const [id, key] of Object.entries(ids)) { const n = $(id); if (n) n.textContent = t(key); }
  document.querySelectorAll("#lang-switch [data-lang]").forEach(b => {
    b.setAttribute("aria-pressed", b.dataset.lang === lang ? "true" : "false");
  });
  $("page-title").textContent = pageTitle(view);
  const gh = $("github-link");
  if (gh) {
    const ghLabel = t("shell.github");
    gh.setAttribute("aria-label", ghLabel);
    gh.setAttribute("title", ghLabel);
  }
  applyTheme(theme);
  applySidebar(sidebarCollapsed);
  updateBreadcrumb();
  renderSignal();
  renderSynced();
  renderError();
}
let project = sessionStorage.getItem("tc.project") || "";
let view = "overview";
let data;
let version = 0;
let stream;
let refreshTimer;
let busy = false;
let filter = "";
let memberScope = "all";
let memberQuery = "";
const topologyState = {
  activeOnly: true,
  viewMode: "graph",
  scale: 1,
  panX: 0,
  panY: 0,
  selectedName: null,
  userTransformed: false
};
let usageOffset = 0;
let modelPrices = null;
let modelPricesError = "";
let modelPricesLoading = false;
let modelPricesTicket = 0;
let editingPriceModel = null;
let priceDraft = null;
let priceActionError = "";
let priceConflict = false;
let configTab = "members";
let probeExpiryTimer = null;
let lastFocusedBeforeModal = null;
let drawerClosing = false;
let drawerCloseTimer = null;
let drawerCloseAnimHandler = null;
let drawerPointerDownInside = false;
function makeConfigResourceState() {
  return {
    projectId: "",
    revision: "",
    writable: false,
    status: "absent",
    loading: false,
    requestTicket: 0,
    data: null,
    error: "",
    errorStatus: null,
    draft: null,
    pendingIdempotencyKey: "",
    pendingPayloadHash: "",
    conflict: false,
    actionError: ""
  };
}
let catalogState = makeConfigResourceState();
let presetsState = makeConfigResourceState();
let signalKey = "signal.waitingConnect";
let signalLive = false;
let lastSyncedAt = null;
let lastError = null;
let emptyProjectsShown = false;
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
function emptyState(message) {
  const box = el("div", null, "empty-state");
  box.append(el("span", "—", "empty-state-mark"), el("p", message || t("table.empty")));
  return box;
}
function table(headings, rows, emptyMessage) {
  if (!rows.length) return emptyState(emptyMessage || t("table.empty"));
  const shell = el("div", null, "scroll");
  const tbl = el("table");
  const header = tbl.createTHead().insertRow();
  headings.forEach(h => header.append(el("th", h)));
  const body = tbl.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    values.forEach(v => row.insertCell().append(v ?? "—"));
  }
  shell.append(tbl);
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
  if (!s) return el("span", t("common.unreported"), "muted");
  const color = ["working","active","running","starting","sending"].includes(s) ? "working" :
    ["failed","unknown","exited","missing","cancelled"].includes(s) ? "bad" :
    ["blocked","pending","needs_human","verifying","submitted","split_ambiguous","start_ambiguous","prompt_ambiguous"].includes(s) ? "warn" :
    ["idle","planned","released","reserved","pane_created","split_requested","start_requested","agent_started","prompt_submitting","prompt_submitted","prompt_skipped"].includes(s) ? "idle" : "ok";
  return el("span", labelOf(s) || t("common.unreported"), "tag "+color);
}
const ROLE_BADGE_MAP = {
  ceo: {key: "ceo", label: "CEO"},
  cto: {key: "cto", label: "CTO"},
  developer: {key: "dev", label: "Dev"},
  dev: {key: "dev", label: "Dev"},
  designer: {key: "design", label: "Design"},
  design: {key: "design", label: "Design"},
  tester: {key: "test", label: "Test"},
  test: {key: "test", label: "Test"},
  doc: {key: "doc", label: "Doc"},
  custom: {key: "custom", label: "Custom"}
};
function normalizeRole(role) {
  const raw = String(role || "").trim();
  const hit = ROLE_BADGE_MAP[raw.toLowerCase()];
  if (hit) return hit;
  return {key: "custom", label: raw || "Custom"};
}
function roleBadge(role) {
  const info = normalizeRole(role);
  return el("span", info.label, "role-badge role-" + info.key);
}
function effortBadge(effort) {
  const raw = effort == null ? "" : String(effort).trim();
  if (!raw) return el("span", t("members.effort.unconfigured"), "effort-badge effort-none");
  const norm = raw.toLowerCase();
  const tone = ["low","medium","high","xhigh"].includes(norm) ? "effort-" + norm : "effort-none";
  return el("span", raw, "effort-badge " + tone);
}
function date(x) {
  if (!x) return t("common.unrecorded");
  const d = new Date(x);
  return Number.isNaN(d.getTime()) ? t("common.unrecorded") : d.toLocaleString(lang === "en" ? "en-US" : "zh-CN", {hour12:false});
}
function fields(values) {
  const dl = el("dl");
  for (const [name,value] of values) {
    const dd = el("dd");
    if (value instanceof Node) dd.append(value);
    else dd.textContent = value ?? t("common.unreported");
    dl.append(el("dt",name), dd);
  }
  return dl;
}
function isOutsideDialogBox(dlg, e) {
  const rect = dlg.getBoundingClientRect();
  return e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom;
}
function cancelPendingDrawerClose() {
  const dlg = $("detail");
  if (drawerCloseTimer !== null) {
    clearTimeout(drawerCloseTimer);
    drawerCloseTimer = null;
  }
  if (dlg && drawerCloseAnimHandler) {
    dlg.removeEventListener("animationend", drawerCloseAnimHandler);
    drawerCloseAnimHandler = null;
  }
  drawerClosing = false;
  if (dlg) dlg.classList.remove("closing");
}
function modal(title, content) {
  const dlg = $("detail");
  const wasOpen = dlg.open;
  if (drawerClosing) {
    cancelPendingDrawerClose();
  }
  if (!wasOpen && document.activeElement instanceof HTMLElement) {
    lastFocusedBeforeModal = document.activeElement;
  }
  $("detail-title").textContent = title;
  $("detail-body").replaceChildren(content);
  if (!dlg.open) dlg.showModal();
}
function closeModal(opts = {}) {
  const dlg = $("detail");
  if (!dlg || !dlg.open) {
    cancelPendingDrawerClose();
    return;
  }
  if (opts && opts.immediate) {
    cancelPendingDrawerClose();
    HTMLDialogElement.prototype.close.call(dlg);
    return;
  }
  if (drawerClosing) return;
  drawerClosing = true;
  const finish = () => {
    if (!drawerClosing) return;
    cancelPendingDrawerClose();
    if (dlg.open) HTMLDialogElement.prototype.close.call(dlg);
  };
  drawerCloseAnimHandler = ev => {
    if (ev.target !== dlg) return;
    if (ev.animationName === "drawer-out" || ev.animationName === "drawer-out-reduced") {
      finish();
    }
  };
  dlg.addEventListener("animationend", drawerCloseAnimHandler);
  drawerCloseTimer = setTimeout(finish, 260);
  dlg.classList.add("closing");
}
function renderError() {
  const message = !lastError ? "" : lastError.kind === "sync"
    ? t("error.syncFailed", {message: lastError.message})
    : lastError.message;
  $("error").textContent = message;
  $("error").hidden = !message;
}
function error(message, kind="raw") {
  lastError = message ? {kind, message} : null;
  renderError();
}
async function api(path, opts={}) {
  const token = sessionStorage.getItem("tc.token") || "";
  const headers = {Authorization:"Bearer "+token, ...opts.headers};
  const r = await fetch("/api/v1"+path,{...opts, headers});
  if (!r.ok) {
    if (r.status === 401) $("connection").hidden = false;
    const problem = await r.json().catch(() => ({}));
    const err = new Error(r.status+" · "+(problem.message || t("error.requestFailed")));
    err.status = r.status;
    err.code = problem.code || "";
    err.rawMessage = problem.message || "";
    err.details = problem.details || null;
    throw err;
  }
  return r.json();
}
async function writeApi(path, body, key) {
  const token = sessionStorage.getItem("tc.token") || "";
  return api(path, {
    method: "POST",
    body: JSON.stringify(body),
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": token,
      "Idempotency-Key": key || crypto.randomUUID()
    }
  });
}
async function deleteApi(path, key) {
  const token = sessionStorage.getItem("tc.token") || "";
  return api(path, {
    method: "DELETE",
    headers: {
      "X-CSRF-Token": token,
      "Idempotency-Key": key || crypto.randomUUID()
    }
  });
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
const TERMINAL_MEMBER_PHASES = new Set(["completed", "released"]);
function observedSessionState(m) {
  if (!m) return t("state.unobserved");
  if (m.observation_time && Date.now()-Date.parse(m.observation_time)<60000)
    return labelOf(m.observation_state) || m.observation_state;
  const saved = m.observation_time ? m.observation_state : m.session_state;
  return saved ? t("state.history", {state: labelOf(saved) || saved}) : t("state.unobserved");
}
function latestState(m) {
  if (m && TERMINAL_MEMBER_PHASES.has(m.phase))
    return labelOf(m.phase) || m.phase;
  return observedSessionState(m);
}
function memberCancelContextInfo(m) {
  if (!m || m.task_status !== "cancelled") return null;
  if (m.task_cancel_context === "historical_archive") {
    return { label: t("members.cancel.archive"), hint: t("members.cancel.archiveHint") };
  }
  if (m.task_cancel_context === "abandoned") {
    return { label: t("members.cancel.abandoned"), hint: "" };
  }
  return null;
}
function memberDetails(m) {
  const tokens = m.usage?.dimensions.total_tokens;
  const elapsed = m.started_at ? Math.floor(((m.finished_at ? Date.parse(m.finished_at) : Date.now())-Date.parse(m.started_at))/1000) : null;
  const cancelCtx = memberCancelContextInfo(m);
  const taskStatusText = labelOf(m.task_status) || m.task_status;
  const taskStatusDetail = cancelCtx && taskStatusText ? taskStatusText + " · " + cancelCtx.label : taskStatusText;
  modal(m.name,fields([
    [t("member.field.role"),roleBadge(m.role)],[t("member.field.phase"),labelOf(m.phase) || m.phase],[t("member.field.responsibility"),m.responsibility],[t("member.field.sessionState"),observedSessionState(m)],
    [t("member.field.observedAt"),date(m.observation_time || m.last_observed_at)],[t("member.field.task"),m.task_title || m.task],
    [t("member.field.taskStatus"),taskStatusDetail],[t("member.field.attemptStatus"),labelOf(m.attempt_status) || m.attempt_status],
    [t("member.field.lastReport"),date(m.last_report_at)],[t("member.field.kind"),m.kind],[t("member.field.provider"),m.provider],
    [t("member.field.configuredModel"),m.configured_model],[t("member.field.reportedModel"),m.reported_model],
    ...(m.observed_model ? [[t("member.field.observedModel"),m.observed_model]] : []),
    [t("member.field.reasoningEffort"),effortBadge(m.reasoning_effort)],
    [t("member.field.totalTokens"),tokens?.available ? tokens.known_sum+(tokens.complete?"":t("member.field.partialRecords")) : null],
    [t("member.field.elapsed"),Number.isFinite(elapsed) ? t("member.field.elapsedUnit",{seconds: Math.max(0,elapsed)}) : null],
    [t("member.field.startTimeout"),m.start_timeout_ms+" ms"],[t("member.field.readOnly"),m.read_only?t("common.yes"):t("common.no")],[t("member.field.branch"),m.branch],
    [t("member.field.taskId"),m.task_id],[t("member.field.attemptId"),m.attempt_id],[t("member.field.sessionId"),m.session_id]
  ]));
}
function isMemberActive(m) {
  if (!m || TERMINAL_MEMBER_PHASES.has(m.phase)) return false;
  const activeStates = ["working","active","running","idle","starting","sending","blocked","verifying","needs_human","failed"];
  if (m.observation_time && Date.now() - Date.parse(m.observation_time) < 60000) {
    if (activeStates.includes(m.observation_state)) return true;
  }
  if (activeStates.includes(m.session_state)) return true;
  if (["running","verifying","ready","blocked","needs_human","failed"].includes(m.task_status)) return true;
  if (m.phase === "failed") return true;
  return false;
}
function memberAlertInfo(m) {
  if (!m || TERMINAL_MEMBER_PHASES.has(m.phase)) return null;
  const obsFresh = m.observation_time && Date.now() - Date.parse(m.observation_time) < 60000;
  const raw = (obsFresh && m.observation_state) || m.session_state || m.task_status || m.phase || "";
  if (raw === "failed" || raw === "error" || m.task_status === "failed") {
    return { kind: "failed", tone: "bad", text: t("topo.alert.failed") };
  }
  if (m.task_status === "needs_human" || raw === "needs_human") {
    return { kind: "needs_human", tone: "warn", text: t("topo.alert.needs_human") };
  }
  if (m.task_status === "blocked" || raw === "blocked") {
    return { kind: "blocked", tone: "warn", text: t("topo.alert.blocked") };
  }
  if (m.task_status === "verifying" || raw === "verifying") {
    return { kind: "verifying", tone: "warn", text: t("topo.alert.verifying") };
  }
  return null;
}
function memberPhaseCell(m) {
  const cell = el("div", null, "member-phase-cell");
  cell.append(status(m.phase));
  return cell;
}
function memberTaskStatusCell(m) {
  const alert = memberAlertInfo(m);
  const cancelCtx = memberCancelContextInfo(m);
  if (!alert && !cancelCtx) return status(m.task_status);
  const box = el("div", null, "member-status-cell");
  const badge = status(m.task_status || (alert && alert.kind));
  if (alert) {
    badge.classList.add("attention-pulse");
    box.append(badge, el("small", alert.text, "member-alert-hint " + alert.tone));
  } else {
    box.append(badge);
  }
  if (cancelCtx) {
    const note = el("small", cancelCtx.label, "muted member-cancel-context");
    if (cancelCtx.hint) note.setAttribute("title", cancelCtx.hint);
    box.append(note);
  }
  return box;
}
function membersTable(members, emptyMessage) {
  return table([
    t("members.col.member"),t("members.col.role"),t("members.col.phase"),t("members.col.session"),t("members.col.task"),
    t("members.col.taskStatus"),t("members.col.model"),t("members.col.effort"),t("members.col.lastUpdate")
  ], members.map(m => [
    button(m.name,()=>memberDetails(m),"link role-name role-" + normalizeRole(m.role_key || m.role).key),
    roleBadge(m.role),
    memberPhaseCell(m),
    el("span",observedSessionState(m),"session-label"),
    el("span",m.task_title || t("members.unlinkedTask"),"task-preview"),
    memberTaskStatusCell(m),
    el("code",m.model || t("common.unreported")),
    effortBadge(m.reasoning_effort),
    date(m.last_report_at)
  ]), emptyMessage);
}
function membersPanel(members) {
  const wrap = el("div");
  const bar = el("div", null, "filter-bar");
  const controls = el("div", null, "filter-controls");
  const toggle = el("div", null, "segmented-toggle");
  const allBtn = button(t("members.filter.all"), () => { memberScope = "all"; applyMembersFilter(); });
  const activeBtn = button(t("members.filter.active"), () => { memberScope = "active"; applyMembersFilter(); });
  toggle.append(allBtn, activeBtn);

  const search = el("input", null, "filter-input");
  search.type = "search";
  search.value = memberQuery;
  search.placeholder = t("members.filter.placeholder");
  search.setAttribute("aria-label", t("members.filter.aria"));

  const count = el("span", "", "filter-count");
  controls.append(toggle, search);
  bar.append(controls, count);
  const tableSlot = el("div");

  function applyMembersFilter() {
    allBtn.setAttribute("aria-pressed", memberScope === "all" ? "true" : "false");
    activeBtn.setAttribute("aria-pressed", memberScope === "active" ? "true" : "false");
    const q = memberQuery.trim().toLowerCase();
    const filtered = members.filter(m => {
      if (memberScope === "active" && !isMemberActive(m)) return false;
      if (!q) return true;
      const cancelCtx = memberCancelContextInfo(m);
      const hay = [
        m.name, m.role, normalizeRole(m.role).label, m.phase, labelOf(m.phase), m.model, m.configured_model, m.observed_model,
        m.reasoning_effort, m.task_title, m.task, m.task_status, labelOf(m.task_status),
        m.task_cancel_context, cancelCtx && cancelCtx.label, cancelCtx && cancelCtx.hint
      ].filter(Boolean).join(" ").toLowerCase();
      return hay.includes(q);
    });
    count.textContent = t("members.filter.count", {shown: filtered.length, total: members.length});
    tableSlot.replaceChildren(membersTable(filtered, members.length ? t("members.filter.empty") : t("table.empty")));
  }

  search.oninput = () => { memberQuery = search.value; applyMembersFilter(); };
  applyMembersFilter();
  wrap.append(bar, tableSlot);
  return wrap;
}
function taskDetails(task) {
  if (!task) return;
  task = data?.tasks?.get(task.id) || task;
  const owners = (task.assignees && task.assignees.length)
    ? task.assignees.map(a => a.name).filter(Boolean)
    : data.members.filter(m => m.task_id === task.id).map(m => m.name);
  const deps = Array.isArray(task.depends_on) ? task.depends_on : [];
  const upstream = deps.map(id => data.tasks.get(id)?.title || id);
  const blocking = Array.isArray(task.blocking_path) ? task.blocking_path : [];
  const assignedStage = (data.stages || []).find(stage => (stage.tasks || []).some(item => item.id === task.id));
  modal(task.title || task.id, fields([
    [t("task.field.status"), labelOf(task.status) || task.status],
    [t("task.field.milestone"), assignedStage ? assignedStage.title : t("plans.unarchived")],
    [t("task.field.owner"), owners.join(t("common.listSep")) || t("task.field.unassigned")],
    [t("task.field.upstream"), upstream.join(t("common.listSep")) || t("common.none")],
    [t("task.field.blockingPath"), blocking.map(x => x.title).join(" ← ") || t("common.none")],
    [t("task.field.taskId"), task.id]
  ]));
  if (task.status !== "done" && task.status !== "cancelled") {
    const actionRow = el("div", null, "task-detail-actions");
    const manageDepsBtn = button(
      t("deps.action.manageDeps"),
      () => openManageDependenciesModal(task),
      "ghost"
    );
    manageDepsBtn.dataset.action = "dep-manage";
    manageDepsBtn.dataset.taskId = task.id;
    actionRow.append(manageDepsBtn);
    $("detail-body").append(actionRow);
  }
  if (task.status==="needs_human") $("detail-body").append(reconcileForm(task));
}
const RECONCILE_RESOLUTIONS=["ready","blocked","failed"];
function reconcileForm(task) {
  const form=el("form",null,"reconcile-form");
  form.append(el("h3",t("task.reconcile.title")));
  const resolution=el("select");
  for (const v of RECONCILE_RESOLUTIONS) resolution.append(new Option(labelOf(v)+" ("+v+")",v));
  const actor=el("input"); actor.required=true; actor.value="web-console";
  const reason=el("input"); reason.required=true;
  const input=(label,node)=>{const l=el("label",label);l.append(node);form.append(l);};
  input(t("task.reconcile.resolution"),resolution);input(t("task.reconcile.actor"),actor);input(t("task.reconcile.reason"),reason);
  const submit=el("button",t("task.reconcile.submit"));
  submit.disabled=true;
  const message=el("p",t("task.reconcile.loading"),"muted");
  form.append(submit,el("p",t("task.reconcile.hint"),"muted"),message);
  let current=null, previousBody, key;
  // expected_version comes from the guarded task read, never from the graph.
  api("/tasks/"+enc(task.id)).then(fresh=>{
    current=fresh;
    if (fresh.status!=="needs_human") {message.textContent=t("task.reconcile.notNeedsHuman",{status:labelOf(fresh.status)||fresh.status}); return;}
    message.textContent=""; message.className="bad"; submit.disabled=false;
  }).catch(err=>{message.className="bad"; message.textContent=err.message;});
  form.onsubmit=async ev=>{
    ev.preventDefault();
    if (!current || current.status!=="needs_human" || submit.disabled) return;
    if (!actor.value.trim() || !reason.value.trim() || !RECONCILE_RESOLUTIONS.includes(resolution.value)) {message.textContent=t("task.reconcile.required"); return;}
    const body=JSON.stringify({action:"human_reconcile",expected_version:current.version,actor:actor.value.trim(),reason:reason.value.trim(),resolution:resolution.value});
    if (body!==previousBody) {key=crypto.randomUUID(); previousBody=body;}
    submit.disabled=true;
    try {
      await api("/tasks/"+enc(task.id)+"/commands",{method:"POST",body,headers:{
        "Content-Type":"application/json","X-CSRF-Token":sessionStorage.getItem("tc.token"),"Idempotency-Key":key
      }});
      $("detail").close(); await refresh();
      showToast(t("toast.reconciled"), "ok");
    } catch (err) {message.textContent=err.message; submit.disabled=false;}
  };
  return form;
}
function relativeTime(iso) {
  if (!iso) return t("common.unrecorded");
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return t("common.unrecorded");
  const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diffSec < 60) return t("overview.feed.justNow");
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return t("overview.feed.minsAgo", {n: mins});
  const hours = Math.floor(mins / 60);
  if (hours < 24) return t("overview.feed.hoursAgo", {n: hours});
  return t("overview.feed.daysAgo", {n: Math.floor(hours / 24)});
}
function memberLiveBucket(m) {
  if (!m || TERMINAL_MEMBER_PHASES.has(m.phase)) return "other";
  const obsFresh = m.observation_time && Date.now() - Date.parse(m.observation_time) < 60000;
  const st = (obsFresh && m.observation_state) || m.session_state || m.task_status || "";
  if (m.task_status === "needs_human" || st === "blocked" || st === "needs_human") return "blocked";
  if (["working", "active", "running", "starting", "sending"].includes(st)) return "working";
  if (st === "idle") return "idle";
  return "other";
}
function findMemberForActivity(item) {
  if (!data || !Array.isArray(data.members)) return null;
  if (item.memberName) {
    const direct = data.members.find(m => m.name === item.memberName);
    if (direct) return direct;
  }
  if (item.attemptId) {
    const byAttempt = data.members.find(m => m.attempt_id === item.attemptId);
    if (byAttempt) return byAttempt;
  }
  if (item.taskId) {
    const byTask = data.members.find(m => m.task_id === item.taskId);
    if (byTask) return byTask;
  }
  return null;
}
function liveActivityFeed() {
  const entries = [];
  for (const taskItem of data.nodes) {
    if (["needs_human", "blocked", "failed"].includes(taskItem.status)) {
      entries.push({
        priority: 3,
        time: taskItem.updated_at || "",
        tag: t("overview.feed.alertTag"),
        tone: taskItem.status === "failed" ? "bad" : "warn",
        summary: taskItem.title + " · " + (labelOf(taskItem.status) || taskItem.status),
        taskId: taskItem.id,
        onClick: () => {
          const member = findMemberForActivity({taskId: taskItem.id});
          if (member) memberDetails(member);
          else taskDetails(taskItem);
        }
      });
    }
  }
  for (const w of data.wakes) {
    if (["unknown", "blocked", "pending", "sending", "submitted"].includes(w.state)) {
      entries.push({
        priority: ["unknown", "blocked"].includes(w.state) ? 2 : 1,
        time: w.updated_at || w.created_at || "",
        tag: t("overview.feed.wakeTag"),
        tone: ["unknown", "blocked"].includes(w.state) ? "warn" : "working",
        summary: w.target_ceo_name + " · " + (labelOf(w.state) || w.state) + " · " + w.dedupe_key,
        memberName: w.target_ceo_name,
        onClick: () => {
          const member = findMemberForActivity({memberName: w.target_ceo_name});
          if (member) memberDetails(member);
          else modal(t("activity.wake.title"), fields([
            [t("activity.wake.id"), w.id], [t("activity.wake.eventCount"), w.event_count],
            [t("activity.wake.submitted"), date(w.submitted_at)], [t("activity.wake.detail"), w.detail?.detail]
          ]));
        }
      });
    }
  }
  for (const ev of data.events.slice(0, 12)) {
    const payloadMember = ev.payload && typeof ev.payload === "object"
      ? (ev.payload.member || ev.payload.member_name || ev.payload.agent_name || null)
      : null;
    const taskTitle = data.tasks.get(ev.task_id)?.title;
    entries.push({
      priority: 0,
      time: ev.occurred_at || "",
      tag: t("overview.feed.eventTag"),
      tone: ev.kind.includes("fail") || ev.kind.includes("error") ? "bad"
        : ev.kind.includes("block") || ev.kind.includes("needs_human") ? "warn" : "idle",
      summary: ev.kind + (taskTitle ? " · " + taskTitle : ""),
      taskId: ev.task_id,
      attemptId: ev.attempt_id,
      memberName: payloadMember,
      onClick: () => {
        const member = findMemberForActivity({
          memberName: payloadMember, attemptId: ev.attempt_id, taskId: ev.task_id
        });
        if (member) memberDetails(member);
        else modal(ev.kind, el("pre", JSON.stringify(ev, null, 2)));
      }
    });
  }
  entries.sort((a, b) => {
    const ta = Date.parse(a.time) || 0;
    const tb = Date.parse(b.time) || 0;
    if (tb !== ta) return tb - ta;
    return b.priority - a.priority;
  });
  const top = entries.slice(0, 10);
  if (!top.length) return emptyState(t("overview.feed.empty"));
  const ul = el("ul", null, "activity-feed");
  for (const entry of top) {
    const li = el("li", null, "activity-feed-item");
    const head = el("div", null, "activity-feed-head");
    head.append(el("span", entry.tag, "tag " + entry.tone), el("time", relativeTime(entry.time), "activity-feed-time"));
    const bodyBtn = button(entry.summary, entry.onClick, "link activity-feed-summary");
    const linked = findMemberForActivity(entry);
    li.append(head, bodyBtn);
    if (linked) {
      const meta = el("div", null, "activity-feed-meta");
      const linkedRoleKey = normalizeRole(linked.role_key || linked.role).key;
      meta.append(roleBadge(linked.role_key || linked.role), el("span", linked.name, "role-name role-" + linkedRoleKey));
      li.append(meta);
    }
    ul.append(li);
  }
  return ul;
}
function makeCardClickable(node, onActivate) {
  node.classList.add("overview-clickable-card");
  node.tabIndex = 0;
  node.addEventListener("click", ev => {
    if (ev.target.closest("button, a, input, select, textarea")) return;
    onActivate();
  });
  node.addEventListener("keydown", ev => {
    if (ev.target !== node) return;
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      onActivate();
    }
  });
}
function formatShortCurrency(microunits, currency, prefix="~") {
  if (typeof microunits !== "number" || !Number.isFinite(microunits)) return null;
  if (currency === "USD") return prefix + "$" + formatUsdAmount(microunits);
  return prefix + microunits + " " + (currency || "");
}
function resolveOverviewCostSummary(u) {
  const totals = u?.totals || null;
  const s = u?.savings || null;
  const es = u?.estimates?.exact_savings || null;
  const ec = u?.estimates?.exact_cloud_cost || null;

  let costMain = t("overview.kpi.usageUnreported");
  let costSourceTag = "";
  const repBy = totals?.cost_by_currency || {};
  const repKeys = Object.keys(repBy).sort().filter(k => typeof repBy[k]?.known_sum === "number" && Number.isFinite(repBy[k].known_sum));
  const estBy = totals?.estimated_cost_by_currency || {};
  const estKeys = Object.keys(estBy).sort().filter(k => typeof estBy[k]?.known_sum === "number" && Number.isFinite(estBy[k].known_sum));

  if (repKeys.length) {
    const k = repKeys.includes("USD") ? "USD" : repKeys[0];
    costMain = formatShortCurrency(repBy[k].known_sum, k, "");
    costSourceTag = t("overview.cost.reportedNote");
  } else if (estKeys.length) {
    const k = estKeys.includes("USD") ? "USD" : estKeys[0];
    costMain = formatShortCurrency(estBy[k].known_sum, k, "~");
    costSourceTag = t("overview.cost.estimatedNote");
  } else if (ec && typeof ec.cost_microunits === "number" && Number.isFinite(ec.cost_microunits)) {
    costMain = formatShortCurrency(ec.cost_microunits, ec.currency || "USD", "~");
    costSourceTag = t("overview.cost.estimatedNote");
  }

  const strictRatio = s?.estimated_saved_ratio;
  const strictAvoided = s?.avoided_cloud_cost_microunits;
  const strictCloud = s?.estimated_cloud_cost_microunits;

  let ratio = null;
  let ratioSource = "none";
  if (strictRatio != null) {
    ratio = strictRatio;
    ratioSource = "strict";
  } else if (es && es.estimated_saved_ratio != null) {
    ratio = es.estimated_saved_ratio;
    ratioSource = "exact";
  } else if (es && es.known_estimated_saved_ratio != null) {
    ratio = es.known_estimated_saved_ratio;
    ratioSource = "partial";
  }

  let avoided = null;
  let avoidedSource = "none";
  if (strictAvoided != null) {
    avoided = strictAvoided;
    avoidedSource = "strict";
  } else if (es && es.avoided_cloud_cost_microunits != null) {
    avoided = es.avoided_cloud_cost_microunits;
    avoidedSource = "exact";
  } else if (es && es.known_avoided_cloud_cost_microunits != null) {
    avoided = es.known_avoided_cloud_cost_microunits;
    avoidedSource = "partial";
  }

  let cloudEquiv = null;
  let cloudSource = "none";
  if (strictCloud != null) {
    cloudEquiv = strictCloud;
    cloudSource = "strict";
  } else if (es && es.estimated_cloud_cost_microunits != null) {
    cloudEquiv = es.estimated_cloud_cost_microunits;
    cloudSource = "exact";
  } else if (es && es.known_estimated_cloud_cost_microunits != null) {
    cloudEquiv = es.known_estimated_cloud_cost_microunits;
    cloudSource = "partial";
  }

  const isPartialAvoided = avoidedSource === "partial";
  const isPartialRatio = ratioSource === "partial";
  const isPartialCloud = cloudSource === "partial";
  const isPartialSavings = isPartialAvoided || isPartialRatio || isPartialCloud;
  const isExactOnlyAvoided = avoidedSource === "exact";

  let currency = "USD";
  if (avoidedSource === "strict" || cloudSource === "strict") {
    currency = s?.currency || "USD";
  } else if (isPartialSavings) {
    currency = es?.known_currency || es?.currency || "USD";
  } else if (avoidedSource === "exact" || cloudSource === "exact" || ratioSource === "exact") {
    currency = es?.currency || "USD";
  } else {
    currency = s?.currency || es?.known_currency || es?.currency || "USD";
  }

  const localCov = es?.coverage?.local || null;
  const localPriced = typeof localCov?.priced_records === "number" ? localCov.priced_records : 0;
  const localExactTotal = typeof localCov?.exact_records === "number" ? localCov.exact_records : (es?.exact_local_records || 0);
  const unpricedLocalModels = Array.isArray(es?.unpriced_local_models) ? es.unpriced_local_models.filter(Boolean) : [];
  const unpricedCloudModels = Array.isArray(es?.unpriced_cloud_models) ? es.unpriced_cloud_models.filter(Boolean) : [];
  const unpricedModels = [];
  for (const m of unpricedLocalModels) {
    if (!unpricedModels.includes(m)) unpricedModels.push(m);
  }
  for (const m of unpricedCloudModels) {
    if (!unpricedModels.includes(m)) unpricedModels.push(m);
  }

  const localTok = s?.local_tokens;
  const cloudTok = s?.cloud_tokens;
  const localSum = localTok && localTok.known_count > 0 ? localTok.known_sum : 0;
  const cloudSum = cloudTok && cloudTok.known_count > 0 ? cloudTok.known_sum : 0;
  const hasSplit = Boolean((localTok && localTok.known_count > 0) || (cloudTok && cloudTok.known_count > 0));
  const splitTotal = localSum + cloudSum;
  const localPct = splitTotal > 0 ? Math.round((localSum / splitTotal) * 100) : 0;

  const totalTokensDim = totals?.dimensions?.total_tokens;
  const totalTokensText = totalTokensDim && totalTokensDim.completeness !== "unavailable"
    ? formatTokenCount(totalTokensDim.known_sum)
    : t("common.unreported");

  const exactCount = typeof totals?.exact_count === "number" ? totals.exact_count : null;
  const recordCount = typeof u?.record_count === "number" ? u.record_count : 0;

  const allCloudEquiv = (avoided != null && cloudEquiv != null) ? (avoided + cloudEquiv) : cloudEquiv;

  return {
    costMain,
    costSourceTag,
    totalTokensText,
    ratio,
    ratioText: ratio != null ? (ratio * 100).toFixed(1) + "%" : "—",
    avoided,
    avoidedText: avoided != null ? formatShortCurrency(avoided, currency, "≈ ") : null,
    isExactOnlyAvoided,
    isPartialAvoided,
    isPartialRatio,
    isPartialSavings,
    localPriced,
    localExactTotal,
    unpricedLocalModels,
    unpricedModels,
    cloudEquivText: allCloudEquiv != null ? formatShortCurrency(allCloudEquiv, currency, "≈ ") : null,
    localTok,
    cloudTok,
    hasSplit,
    localPct,
    exactCount,
    recordCount
  };
}
function overviewCostSavingsCard() {
  const u = data.usage;
  const info = resolveOverviewCostSummary(u);
  const section = el("section", null, "card overview-cost-card");
  makeCardClickable(section, () => navigate("usage"));

  const head = el("div", null, "overview-hero-head");
  const titleGroup = el("div", null, "overview-hero-title");
  titleGroup.append(el("h2", t("overview.cost.title")));
  if (info.exactCount !== null && info.recordCount > 0) {
    const tone = info.exactCount === info.recordCount ? "ok" : info.exactCount > 0 ? "warn" : "idle";
    titleGroup.append(el("span", t("overview.cost.exactBadge", {exact: info.exactCount, total: info.recordCount}), "tag " + tone));
  } else {
    titleGroup.append(el("span", t("overview.cost.unreportedBadge"), "tag idle"));
  }
  const headActions = el("div", null, "overview-hero-actions");
  headActions.append(button(t("overview.cost.viewUsage"), () => navigate("usage"), "ghost"));
  head.append(titleGroup, headActions);
  section.append(head);

  const grid = el("div", null, "overview-cost-grid");

  const costBox = el("div", null, "overview-cost-box");
  const costHead = el("div", null, "overview-cost-box-head");
  costHead.append(el("span", t("overview.cost.overallLabel"), "overview-cost-label"));
  if (info.costSourceTag) costHead.append(el("span", info.costSourceTag, "tag idle"));
  costBox.append(
    costHead,
    el("strong", info.costMain, "overview-cost-val"),
    el("small", t("overview.cost.totalTokens", {tokens: info.totalTokensText}), "overview-cost-sub")
  );

  const savingsBox = el("div", null, "overview-cost-box" + (info.ratio != null || info.avoided != null ? " is-savings" : ""));
  const savingsHead = el("div", null, "overview-cost-box-head");
  savingsHead.append(el("span", t("overview.cost.savingsLabel"), "overview-cost-label"));
  if (info.isPartialSavings) {
    savingsHead.append(el("span", t("overview.cost.partialBadge"), "tag warn"));
  }
  savingsBox.append(
    savingsHead,
    el("strong", info.ratioText, "overview-cost-val" + (info.ratio != null ? " overview-savings-val" : ""))
  );
  let savingsSub;
  if (info.avoidedText) {
    if (info.isPartialAvoided) {
      savingsSub = t("overview.cost.avoidedPartialSub", {
        amount: info.avoidedText,
        priced: info.localPriced,
        total: info.localExactTotal
      });
    } else if (info.isExactOnlyAvoided) {
      savingsSub = t("overview.cost.avoidedExactSub", {amount: info.avoidedText});
    } else {
      savingsSub = t("overview.cost.avoidedSub", {amount: info.avoidedText});
    }
  } else if (info.localTok && info.localTok.known_count > 0) {
    savingsSub = t("overview.cost.localHandled", {tokens: formatTokenCount(info.localTok.known_sum)});
  } else {
    savingsSub = t("overview.cost.noBaseline");
  }
  savingsBox.append(el("small", savingsSub, "overview-cost-sub"));
  if (info.isPartialSavings && info.unpricedModels.length > 0) {
    savingsBox.append(
      el(
        "small",
        t("overview.cost.unpricedHint", {models: info.unpricedModels.join(", ")}),
        "overview-cost-sub muted"
      )
    );
  }

  grid.append(costBox, savingsBox);

  const splitBlock = el("div", null, "overview-locality-block");
  if (info.hasSplit) {
    const bar = el("div", null, "overview-locality-bar");
    const localSeg = el("div", "", "overview-locality-seg is-local");
    localSeg.style.width = info.localPct + "%";
    const cloudSeg = el("div", "", "overview-locality-seg is-cloud");
    cloudSeg.style.width = Math.max(0, 100 - info.localPct) + "%";
    bar.append(localSeg, cloudSeg);

    const caption = el("div", null, "overview-locality-caption");
    const localText = info.localTok && info.localTok.known_count > 0
      ? formatTokenCount(info.localTok.known_sum)
      : t("common.unreported");
    const cloudText = info.cloudTok && info.cloudTok.known_count > 0
      ? formatTokenCount(info.cloudTok.known_sum)
      : t("common.unreported");
    const leftMeta = el("div", null, "overview-locality-items");
    leftMeta.append(
      el("span", t("overview.cost.localShare", {tokens: localText, pct: info.localPct}), "overview-locality-item is-local"),
      el("span", t("overview.cost.cloudShare", {tokens: cloudText}), "overview-locality-item is-cloud")
    );
    caption.append(leftMeta);
    if (info.cloudEquivText) {
      caption.append(el("span", t("overview.cost.cloudEquiv", {amount: info.cloudEquivText}), "muted overview-cost-equiv"));
    }
    splitBlock.append(bar, caption);
  } else {
    splitBlock.append(el("p", t("overview.cost.noTokens"), "muted overview-cost-empty"));
  }

  section.append(grid, splitBlock);
  return section;
}
function overviewAlertsFeedCard(alertTotal) {
  const section = el("section", null, "card overview-feed-card");
  const head = el("div", null, "card-head");
  const titleGroup = el("div", null, "overview-feed-title");
  titleGroup.append(el("h2", t("overview.card.liveFeed")));
  if (alertTotal > 0) {
    titleGroup.append(el("span", t("overview.alerts.badgeCount", {count: alertTotal}), "tag bad"));
  } else {
    titleGroup.append(el("span", t("overview.alerts.badgeClear"), "tag ok"));
  }
  head.append(titleGroup, button(t("overview.action.viewEvents"), () => navigate("events"), "ghost"));
  section.append(head);

  const alerts = [];
  for (const taskItem of data.nodes) {
    if (["failed", "needs_human", "blocked"].includes(taskItem.status) || taskItem.blocked_by_dependencies) {
      const tone = taskItem.status === "failed" ? "bad" : "warn";
      const severity = taskItem.status === "failed" ? 3 : taskItem.status === "needs_human" ? 2 : 1;
      alerts.push({
        severity,
        tone,
        badge: labelOf(taskItem.status) || taskItem.status,
        title: taskItem.title,
        onClick: () => taskDetails(taskItem)
      });
    }
  }
  for (const w of data.wakes) {
    if (["blocked", "unknown"].includes(w.state)) {
      alerts.push({
        severity: 2,
        tone: "warn",
        badge: t("overview.feed.wakeTag"),
        title: t("overview.alerts.wakeTitle", {member: w.target_ceo_name || "CEO"}),
        onClick: () => navigate("events")
      });
    }
  }
  alerts.sort((a, b) => b.severity - a.severity);

  const alertsBox = el("div", null, "overview-alerts-box");
  if (alerts.length) {
    for (const item of alerts.slice(0, 3)) {
      const row = el("button", null, "overview-alert-item tone-" + item.tone);
      row.type = "button";
      row.onclick = item.onClick;
      row.append(
        el("span", item.badge, "tag " + item.tone),
        el("span", item.title, "overview-alert-title")
      );
      alertsBox.append(row);
    }
    if (alerts.length > 3) {
      alertsBox.append(
        button(
          t("overview.alerts.more", {count: alerts.length}),
          () => openDependenciesWithFilter("attention"),
          "link overview-alerts-more"
        )
      );
    }
  } else {
    alertsBox.append(el("div", "✓ " + t("overview.alerts.clearText"), "overview-alerts-clear"));
  }

  section.append(alertsBox, liveActivityFeed());
  return section;
}
function overview() {
  const counts = data.snapshot.counts;
  const tasksByStatus = counts.tasks_by_status || {};
  const activeMembers = data.members.filter(isMemberActive);
  let workingCount = 0;
  let idleCount = 0;
  let blockedMemberCount = 0;
  for (const m of activeMembers) {
    const bucket = memberLiveBucket(m);
    if (bucket === "working") workingCount++;
    else if (bucket === "idle") idleCount++;
    else if (bucket === "blocked") blockedMemberCount++;
  }

  const totalTasks = data.nodes.length;
  const doneTasks = tasksByStatus.done || 0;
  const runningTasks = tasksByStatus.running || 0;
  const readyTasks = tasksByStatus.ready || 0;
  const verifyingTasks = tasksByStatus.verifying || 0;

  const needsHumanCount = tasksByStatus.needs_human || 0;
  const blockedTasksCount = data.nodes.filter(taskItem => taskItem.blocked_by_dependencies || taskItem.status === "blocked").length;
  const failedTasksCount = tasksByStatus.failed || 0;
  const wakeAlertCount = data.wakes.filter(w => ["blocked", "unknown"].includes(w.state)).length;
  const alertTotal = needsHumanCount + blockedTasksCount + failedTasksCount + wakeAlertCount;

  const costInfo = resolveOverviewCostSummary(data.usage);
  const usageMain = costInfo.ratio != null
    ? costInfo.ratioText
    : (costInfo.exactCount !== null
      ? t("overview.kpi.usageExact", {count: costInfo.exactCount})
      : t("overview.kpi.usageUnreported"));
  const usageSub = costInfo.hasSplit
    ? t("overview.kpi.usageSub", {
        local: costInfo.localTok && costInfo.localTok.known_count > 0 ? formatTokenCount(costInfo.localTok.known_sum) : t("common.unreported"),
        cloud: costInfo.cloudTok && costInfo.cloudTok.known_count > 0 ? formatTokenCount(costInfo.cloudTok.known_sum) : t("common.unreported")
      })
    : t("overview.kpi.usageUnreported");

  const heroGrid = el("div", null, "overview-hero-grid");
  heroGrid.append(milestoneOverviewStrip(), overviewCostSavingsCard());

  const metrics = el("div", null, "metrics");
  for (const [name, value, info, tone, onClick] of [
    [
      t("overview.kpi.activeMembers"),
      String(activeMembers.length),
      t("overview.kpi.activeMembersSub", {working: workingCount, idle: idleCount, blocked: blockedMemberCount}),
      activeMembers.length > 0 ? " accent" : "",
      () => navigate("agents")
    ],
    [
      t("overview.kpi.taskProgress"),
      doneTasks + " / " + totalTasks,
      t("overview.kpi.taskProgressSub", {running: runningTasks, ready: readyTasks, verifying: verifyingTasks}),
      doneTasks > 0 && doneTasks === totalTasks ? " metric-ok" : " accent",
      () => navigate("dependencies")
    ],
    [
      t("overview.kpi.alerts"),
      String(alertTotal),
      alertTotal > 0
        ? t("overview.kpi.alertsSub", {needsHuman: needsHumanCount, blocked: blockedTasksCount, failed: failedTasksCount})
        : t("overview.kpi.alertsClear"),
      failedTasksCount > 0 ? " metric-bad" : alertTotal > 0 ? " metric-warn" : " metric-ok",
      () => (needsHumanCount + blockedTasksCount + failedTasksCount > 0
        ? openDependenciesWithFilter("attention")
        : navigate("events"))
    ],
    [
      t("overview.kpi.savings"),
      usageMain,
      usageSub,
      costInfo.ratio != null || (costInfo.exactCount !== null && costInfo.exactCount > 0) ? " metric-ok" : "",
      () => navigate("usage")
    ]
  ]) {
    const m = el("div", null, "metric metric-clickable" + tone);
    m.tabIndex = 0;
    m.setAttribute("role", "button");
    m.onclick = onClick;
    m.onkeydown = ev => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        onClick();
      }
    };
    const mHead = el("div", null, "metric-head");
    mHead.append(el("span", name), el("span", "↗", "metric-arrow"));
    m.append(mHead, el("strong", value), el("small", info));
    metrics.append(m);
  }

  const overviewGrid = el("div", null, "overview-grid");
  const milestoneModel = buildMilestoneModel();
  const topoCard = window.teamTopology
    ? window.teamTopology.render({
        members: data.members,
        graph: {nodes: data.nodes},
        milestones: milestoneModel.stages,
        translate: t,
        labelOf,
        onSelectMember: memberDetails,
        onOpenMembers: () => navigate("agents"),
        state: topologyState
      })
    : card(t("topo.title"), emptyState(t("topo.empty")), button(t("overview.action.viewMembers"), () => navigate("agents"), "ghost"));
  overviewGrid.append(topoCard, overviewAlertsFeedCard(alertTotal));

  return [
    heroGrid,
    metrics,
    overviewGrid
  ];
}
const SVG_NS = ["http", "://www.w3.org/2000/svg"].join("");
const MAX_MILESTONE_TITLE_BYTES = 512;
const MAX_MILESTONE_DESC_BYTES = 4096;
const MILESTONE_IMPORT_MAX_BYTES = 1048576;
const milestoneUiStateByProject = new Map();
const depUiStateByProject = new Map();

function getMilestoneUiState() {
  const key = project || "__default__";
  let st = milestoneUiStateByProject.get(key);
  if (!st) {
    st = { filter: "all", hideCancelled: true, expanded: new Map() };
    milestoneUiStateByProject.set(key, st);
  }
  return st;
}
function getDepUiState() {
  const key = project || "__default__";
  let st = depUiStateByProject.get(key);
  if (!st) {
    st = { filter: "all", hideCancelled: true, query: "" };
    depUiStateByProject.set(key, st);
  }
  return st;
}
function utf8ByteLength(str) {
  return new TextEncoder().encode(String(str || "")).length;
}
function taskBucket(statusVal) {
  if (statusVal === "done") return "done";
  if (statusVal === "running" || statusVal === "verifying" || statusVal === "ready_to_merge") return "in_progress";
  if (statusVal === "pending" || statusVal === "ready" || statusVal === "draft") return "pending";
  if (statusVal === "blocked" || statusVal === "failed" || statusVal === "needs_human") return "attention";
  if (statusVal === "cancelled") return "cancelled";
  return "attention";
}
function computeTaskBreakdown(taskList) {
  const counts = {
    total: 0,
    done: 0,
    in_progress: 0,
    pending: 0,
    attention: 0,
    cancelled: 0,
    effective_total: 0,
    remaining: 0
  };
  for (const item of (taskList || [])) {
    counts.total += 1;
    const bucket = taskBucket(item.status);
    counts[bucket] += 1;
  }
  counts.effective_total = counts.total - counts.cancelled;
  counts.remaining = counts.effective_total - counts.done;
  return counts;
}
function normalizeBreakdown(raw, fallbackTasks) {
  if (raw && typeof raw.effective_total === "number" && typeof raw.done === "number") {
    return raw;
  }
  return computeTaskBreakdown(fallbackTasks);
}
function isTaskDependencyBlocked(taskItem, taskMap) {
  if (!taskItem || !Array.isArray(taskItem.depends_on) || !taskItem.depends_on.length) return false;
  for (const depId of taskItem.depends_on) {
    const dep = taskMap.get(depId);
    if (!dep || dep.status !== "done") return true;
  }
  return false;
}
function buildMilestoneModel() {
  const stages = Array.isArray(data?.stages) ? data.stages : [];
  const assignmentMap = new Map();
  const taskById = new Map();
  for (const node of (data?.nodes || [])) {
    taskById.set(node.id, node);
  }
  for (const stage of stages) {
    for (const item of (stage.tasks || [])) {
      assignmentMap.set(item.id, stage);
      if (!taskById.has(item.id)) taskById.set(item.id, item);
    }
  }
  const allTasks = Array.from(taskById.values());
  const enrichedStages = stages.map(stage => {
    const stageTasks = Array.isArray(stage.tasks) ? stage.tasks : [];
    return {
      stage,
      tasks: stageTasks,
      breakdown: normalizeBreakdown(stage.task_breakdown, stageTasks)
    };
  });
  const unassignedTasks = Array.isArray(data?.unassignedTasks)
    ? data.unassignedTasks
    : allTasks.filter(item => !assignmentMap.has(item.id));
  const rawSummary = data?.milestoneSummary;
  let summary;
  if (rawSummary && rawSummary.milestone_counts && rawSummary.task_breakdown) {
    summary = rawSummary;
  } else {
    const mc = { total: stages.length, planned: 0, active: 0, blocked: 0, completed: 0 };
    for (const stage of stages) {
      if (Object.prototype.hasOwnProperty.call(mc, stage.status)) mc[stage.status] += 1;
    }
    const unassignedActive = unassignedTasks.filter(
      item => item.status !== "done" && item.status !== "cancelled"
    ).length;
    summary = {
      milestone_counts: mc,
      task_breakdown: computeTaskBreakdown(allTasks),
      unassigned_count: unassignedTasks.length,
      unassigned_active_count: unassignedActive
    };
  }
  return { stages: enrichedStages, assignmentMap, unassignedTasks, summary, allTasks, taskById };
}
function formatProgressPct(done, effectiveTotal) {
  if (!effectiveTotal || effectiveTotal <= 0) return "—";
  return Math.round((done / effectiveTotal) * 100) + "%";
}
function bucketGlyph(bucket) {
  if (bucket === "done") return "✓";
  if (bucket === "in_progress") return "◐";
  if (bucket === "pending") return "○";
  if (bucket === "attention") return "!";
  return "—";
}
function bucketTone(bucket) {
  if (bucket === "done") return "ok";
  if (bucket === "in_progress") return "working";
  if (bucket === "pending") return "idle";
  if (bucket === "attention") return "warn";
  return "muted";
}
function breakdownLabel(bucket) {
  if (bucket === "done") return t("plans.breakdown.done");
  if (bucket === "in_progress") return t("plans.breakdown.in_progress");
  if (bucket === "pending") return t("plans.breakdown.pending");
  if (bucket === "attention") return t("plans.breakdown.attention");
  if (bucket === "cancelled") return t("plans.breakdown.cancelled");
  return bucket;
}
function bucketIndicator(statusVal) {
  const bucket = taskBucket(statusVal);
  const label = bucketGlyph(bucket) + " " + breakdownLabel(bucket);
  return el("span", label, "bucket-pill bucket-" + bucket + " " + bucketTone(bucket));
}
function taskOwnersText(taskItem) {
  const full = data?.tasks?.get(taskItem.id) || taskItem;
  const assignees = Array.isArray(full.assignees) && full.assignees.length
    ? full.assignees.map(a => a.name).filter(Boolean)
    : (Array.isArray(taskItem.assignees) && taskItem.assignees.length
      ? taskItem.assignees.map(a => a.name).filter(Boolean)
      : (data?.members || []).filter(m => m.task_id === taskItem.id).map(m => m.name));
  return assignees.length ? assignees.join(t("common.listSep")) : t("task.field.unassigned");
}
function taskOwnersCell(taskItem) {
  const full = data?.tasks?.get(taskItem.id) || taskItem;
  const memberByName = new Map((data?.members || []).map(m => [m.name, m]));
  const rawList = Array.isArray(full.assignees) && full.assignees.length
    ? full.assignees
    : (Array.isArray(taskItem.assignees) && taskItem.assignees.length
      ? taskItem.assignees
      : (data?.members || []).filter(m => m.task_id === taskItem.id));
  const owners = rawList.filter(a => a && a.name);
  if (!owners.length) return el("span", t("task.field.unassigned"), "muted");
  const wrap = el("span", null, "owner-name-list");
  owners.forEach((owner, idx) => {
    if (idx > 0) wrap.append(document.createTextNode(t("common.listSep")));
    const member = memberByName.get(owner.name);
    const roleVal = owner.role_key || owner.role || member?.role_key || member?.role || "";
    const roleKey = roleVal ? normalizeRole(roleVal).key : "";
    wrap.append(el("span", owner.name, roleKey ? ("role-name role-" + roleKey) : ""));
  });
  return wrap;
}
function resolveFullTask(taskItem) {
  return data?.tasks?.get(taskItem.id) || taskItem;
}
function openDependenciesWithFilter(nextFilter) {
  const depState = getDepUiState();
  depState.filter = nextFilter || "all";
  navigate("dependencies");
}
async function unassignMilestoneTask(stageId, taskId, triggerBtn) {
  if (triggerBtn) triggerBtn.disabled = true;
  const path = "/projects/" + enc(project) + "/milestones/" + enc(stageId) + "/tasks/" + enc(taskId);
  try {
    await api(path, {
      method: "DELETE",
      headers: {
        "X-CSRF-Token": sessionStorage.getItem("tc.token") || "",
        "Idempotency-Key": crypto.randomUUID()
      }
    });
    await refresh();
    showToast(t("toast.taskUnassigned"), "ok");
  } catch (err) {
    error(err.message);
    if (triggerBtn) triggerBtn.disabled = false;
  }
}
function milestoneOverviewStrip() {
  const model = buildMilestoneModel();
  const mc = model.summary.milestone_counts;
  const bd = model.summary.task_breakdown;
  const strip = el("section", null, "card milestone-strip");
  makeCardClickable(strip, () => navigate("milestones"));

  const head = el("div", null, "milestone-strip-head");
  const titleGroup = el("div", null, "milestone-strip-title");
  titleGroup.append(
    el("h2", t("overview.milestones.title")),
    el("span", t("overview.milestones.stagesDone", {done: mc.completed, total: mc.total}), "milestone-stage-summary")
  );
  const activeStageEntry = model.stages.find(item => item.stage.status === "active");

  const headRight = el("div", null, "milestone-strip-actions");
  headRight.append(button(t("overview.milestones.viewAll"), () => navigate("milestones"), "ghost"));
  head.append(titleGroup, headRight);
  strip.append(head);

  const body = el("div", null, "milestone-strip-body");
  if (!mc.total) {
    const emptyRow = el("div", null, "milestone-strip-empty");
    emptyRow.append(
      el("span", t("overview.milestones.empty"), "muted"),
      button(t("overview.milestones.gotoMilestones"), () => navigate("milestones"))
    );
    body.append(emptyRow);
    strip.append(body);
    return strip;
  }

  const effective = bd.effective_total > 0 ? bd.effective_total : 0;
  const donePct = effective > 0 ? Math.min(100, (bd.done / effective) * 100) : 0;
  const inProgPct = effective > 0 ? Math.min(100 - donePct, (bd.in_progress / effective) * 100) : 0;
  const attnPct = effective > 0 ? Math.min(100 - donePct - inProgPct, (bd.attention / effective) * 100) : 0;
  const roundedPct = effective > 0 ? Math.round((bd.done / effective) * 100) : 0;
  const pct = formatProgressPct(bd.done, bd.effective_total);

  const progressBlock = el("div", null, "milestone-hero-progress");
  const headlineRow = el("div", null, "milestone-hero-headline");
  const headlineLeft = el("div", null, "milestone-hero-left");
  const pctClass = bd.effective_total > 0 && bd.done === bd.effective_total
    ? "milestone-hero-pct is-complete"
    : "milestone-hero-pct";
  headlineLeft.append(el("strong", pct, pctClass));
  if (activeStageEntry) {
    headlineLeft.append(
      el("span", t("overview.milestones.currentStage", {title: activeStageEntry.stage.title}), "tag working milestone-current-tag")
    );
  }
  const labelText = effective > 0
    ? t("overview.milestones.effectiveLabel", {done: bd.done, total: effective})
    : t("overview.milestones.noEffective");
  headlineRow.append(
    headlineLeft,
    el("span", labelText, "milestone-hero-label")
  );

  const track = el("div", null, "milestone-hero-track");
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-label", t("overview.milestones.progressAria"));
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  track.setAttribute("aria-valuenow", String(roundedPct));
  if (donePct > 0) {
    const segDone = el("div", "", "milestone-seg milestone-seg-done");
    segDone.style.width = donePct.toFixed(2) + "%";
    track.append(segDone);
  }
  if (inProgPct > 0) {
    const segProg = el("div", "", "milestone-seg milestone-seg-progress");
    segProg.style.width = inProgPct.toFixed(2) + "%";
    track.append(segProg);
  }
  if (attnPct > 0) {
    const segAttn = el("div", "", "milestone-seg milestone-seg-attention");
    segAttn.style.width = attnPct.toFixed(2) + "%";
    track.append(segAttn);
  }

  const legend = el("div", null, "milestone-breakdown-legend");
  const addLegendItem = (tone, text) => {
    const item = el("span", null, "milestone-legend-item tone-" + tone);
    item.append(el("span", "", "milestone-legend-dot"), el("span", text));
    legend.append(item);
  };
  addLegendItem("done", t("overview.milestones.taskDone", {count: bd.done}));
  addLegendItem("progress", t("overview.milestones.taskInProgress", {count: bd.in_progress}));
  addLegendItem("pending", t("overview.milestones.taskPending", {count: bd.pending}));
  if (bd.attention > 0) {
    addLegendItem("attention", t("overview.milestones.taskAttention", {count: bd.attention}));
  }
  progressBlock.append(headlineRow, track, legend);

  const footer = el("div", null, "milestone-strip-footer");
  const pills = el("div", null, "milestone-strip-pills");
  pills.append(
    el("span", t("overview.milestones.completedPill", {count: mc.completed}), "tag " + (mc.completed > 0 ? "ok" : "idle")),
    el("span", t("overview.milestones.activePill", {count: mc.active}), "tag " + (mc.active > 0 ? "working" : "idle")),
    el("span", t("overview.milestones.blockedPill", {count: mc.blocked}), "tag " + (mc.blocked > 0 ? "warn" : "idle")),
    el("span", t("overview.milestones.plannedPill", {count: mc.planned}), "tag idle")
  );
  const unassignedBtn = button(
    t("overview.milestones.unassignedPill", {count: model.summary.unassigned_active_count}),
    () => openDependenciesWithFilter("unassigned"),
    "pill-btn" + (model.summary.unassigned_active_count > 0 ? " warn" : "")
  );
  pills.append(unassignedBtn);
  footer.append(pills);

  body.append(progressBlock, footer);
  strip.append(body);
  return strip;
}
function eventsTable(events) {
  return table([t("events.col.time"),t("events.col.event"),t("events.col.task")],events.map(x=>[
    date(x.occurred_at),button(x.kind,()=>modal(x.kind,el("pre",JSON.stringify(x,null,2))),"link"),
    data.tasks.get(x.task_id)?.title || x.task_id || "—"
  ]));
}
function editor(stage, assignment=false) {
  const form = el("form", null, "milestone-editor-form");
  const model = buildMilestoneModel();
  const message = el("p", "", "bad");
  const submit = el("button", t("editor.save"));
  submit.type = "submit";
  let previousBody = "";
  let key = "";
  const path = "/projects/" + enc(project) + "/milestones" + (stage ? "/" + enc(stage.id) : "") + (assignment ? "/tasks" : "");

  if (assignment) {
    const currentIds = new Set((stage?.tasks || []).map(item => item.id));
    const candidates = model.allTasks.filter(item => !currentIds.has(item.id));
    const tasksSelect = el("select");
    const moveHint = el("p", "", "muted editor-hint");
    for (const item of candidates) {
      const currentStage = model.assignmentMap.get(item.id);
      const stageLabel = currentStage ? currentStage.title : t("plans.unarchived");
      const statusText = labelOf(item.status) || item.status;
      tasksSelect.append(new Option(item.title + " · " + statusText + " · " + stageLabel, item.id));
    }
    const updateMoveHint = () => {
      const selectedId = tasksSelect.value;
      const fromStage = selectedId ? model.assignmentMap.get(selectedId) : null;
      if (fromStage && stage && fromStage.id !== stage.id) {
        moveHint.textContent = t("editor.assignMoveHint", {from: fromStage.title, to: stage.title});
        moveHint.className = "warn editor-hint";
        moveHint.hidden = false;
      } else {
        moveHint.textContent = "";
        moveHint.hidden = true;
      }
    };
    if (!candidates.length) {
      form.append(el("p", t("editor.assignEmpty"), "empty"));
      submit.disabled = true;
    } else {
      tasksSelect.selectedIndex = 0;
      tasksSelect.onchange = updateMoveHint;
      const lbl = el("label", t("editor.assignLabel"));
      lbl.append(tasksSelect);
      form.append(lbl, moveHint);
      updateMoveHint();
    }
    form.append(submit, message);
    form.onsubmit = async ev => {
      ev.preventDefault();
      if (!candidates.length || !tasksSelect.value) return;
      const body = JSON.stringify({task_id: tasksSelect.value});
      if (body !== previousBody) { key = crypto.randomUUID(); previousBody = body; }
      submit.disabled = true;
      message.textContent = "";
      try {
        await api(path, {
          method: "POST",
          body,
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": sessionStorage.getItem("tc.token") || "",
            "Idempotency-Key": key
          }
        });
        closeModal();
        await refresh();
        showToast(t("toast.milestoneSaved"), "ok");
      } catch (err) {
        message.textContent = err.message;
        submit.disabled = false;
      }
    };
    modal(t("editor.modal.assign"), form);
    return;
  }

  const initial = {
    title: stage?.title ?? "",
    description: stage?.description ?? "",
    status: stage?.status ?? "planned",
    position: typeof stage?.position === "number" ? stage.position : 0
  };

  // Title <input> MUST remain the first <input> inside #detail for E2E compatibility.
  const titleInput = el("input");
  titleInput.type = "text";
  titleInput.required = true;
  titleInput.value = initial.title;

  const descInput = el("textarea");
  descInput.rows = 4;
  descInput.placeholder = t("editor.descriptionPlaceholder");
  descInput.value = initial.description;

  const stateSelect = el("select");
  for (const v of ["planned", "active", "blocked", "completed"]) {
    stateSelect.append(new Option(labelOf(v), v));
  }
  stateSelect.value = initial.status;

  const posInput = el("input");
  posInput.type = "number";
  posInput.min = "0";
  posInput.step = "1";
  posInput.value = String(initial.position);

  const addField = (labelText, node) => {
    const l = el("label", labelText);
    l.append(node);
    form.append(l);
  };
  addField(t("editor.titleLabel"), titleInput);
  addField(t("editor.descriptionLabel"), descInput);
  addField(t("editor.statusLabel"), stateSelect);
  addField(t("editor.positionLabel"), posInput);

  const parsePosition = raw => {
    const trimmed = String(raw ?? "").trim();
    if (!/^\d+$/.test(trimmed)) return null;
    const num = Number(trimmed);
    if (!Number.isSafeInteger(num) || num < 0) return null;
    return num;
  };

  const computePatch = () => {
    const nextTitle = titleInput.value.trim();
    const nextDesc = descInput.value;
    const nextStatus = stateSelect.value;
    const nextPos = parsePosition(posInput.value);
    if (!stage) {
      return {
        validPos: nextPos !== null,
        payload: { title: nextTitle, description: nextDesc, status: nextStatus, position: nextPos ?? 0 },
        hasChanges: true
      };
    }
    const diff = {};
    if (nextTitle !== initial.title) diff.title = nextTitle;
    if (nextDesc !== initial.description) diff.description = nextDesc;
    if (nextStatus !== initial.status) diff.status = nextStatus;
    if (nextPos !== initial.position) diff.position = nextPos;
    return {
      validPos: nextPos !== null,
      payload: diff,
      hasChanges: Object.keys(diff).length > 0
    };
  };

  const syncSaveState = () => {
    if (!stage) return;
    const res = computePatch();
    submit.disabled = !res.hasChanges;
  };
  titleInput.oninput = syncSaveState;
  descInput.oninput = syncSaveState;
  stateSelect.onchange = syncSaveState;
  posInput.oninput = syncSaveState;
  if (stage) syncSaveState();

  form.append(submit, message);
  form.onsubmit = async ev => {
    ev.preventDefault();
    const nextTitle = titleInput.value.trim();
    const nextDesc = descInput.value;
    if (!nextTitle) {
      message.textContent = t("editor.invalidTitle");
      return;
    }
    if (utf8ByteLength(nextTitle) > MAX_MILESTONE_TITLE_BYTES) {
      message.textContent = t("editor.titleTooLong");
      return;
    }
    if (utf8ByteLength(nextDesc) > MAX_MILESTONE_DESC_BYTES) {
      message.textContent = t("editor.descTooLong");
      return;
    }
    const res = computePatch();
    if (!res.validPos) {
      message.textContent = t("editor.invalidPosition");
      return;
    }
    if (stage && !res.hasChanges) {
      message.textContent = t("editor.noChanges");
      return;
    }
    const body = JSON.stringify(res.payload);
    if (body !== previousBody) { key = crypto.randomUUID(); previousBody = body; }
    submit.disabled = true;
    message.textContent = "";
    try {
      await api(path, {
        method: stage ? "PATCH" : "POST",
        body,
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": sessionStorage.getItem("tc.token") || "",
          "Idempotency-Key": key
        }
      });
      closeModal();
      await refresh();
      showToast(t("toast.milestoneSaved"), "ok");
    } catch (err) {
      message.textContent = err.message;
      submit.disabled = false;
    }
  };
  modal(stage ? t("editor.modal.edit") : t("editor.modal.new"), form);
}
function renderDependencyChips(depIds, model, showSatisfaction) {
  const ids = Array.isArray(depIds) ? depIds : [];
  if (!ids.length) return el("span", t("common.none"), "muted");
  const wrap = el("div", null, "dep-chip-list");
  for (const depId of ids) {
    const depTask = model.taskById.get(depId);
    const depStage = model.assignmentMap.get(depId);
    const met = Boolean(depTask && depTask.status === "done");
    const labelParts = [depTask?.title || depId];
    if (depStage) labelParts.push(depStage.title);
    const prefix = showSatisfaction ? (met ? "✓ " : "! ") : "";
    const chipCls = "dep-chip" + (showSatisfaction ? (met ? " met" : " wait") : "");
    if (depTask) {
      const btn = button(prefix + labelParts.join(" · "), () => taskDetails(resolveFullTask(depTask)), chipCls);
      if (showSatisfaction) {
        btn.setAttribute("title", met ? t("deps.dep.met") : t("deps.dep.wait"));
      }
      wrap.append(btn);
    } else {
      wrap.append(el("span", prefix + labelParts.join(" · "), chipCls));
    }
  }
  return wrap;
}
async function exportMilestonePlan(btn) {
  if (!project) return;
  if (btn) btn.disabled = true;
  try {
    const resp = await api("/projects/" + enc(project) + "/milestones/export");
    const blob = new Blob([resp.canonical_json || ""], {type: "application/json;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const link = el("a");
    link.href = url;
    link.download = "milestones-plan.json";
    link.style.display = "none";
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(t("toast.milestoneExported", {count: resp.count ?? 0}), "ok");
  } catch (err) {
    showToast(err.message || t("plans.import.errorGeneric"), "bad");
  } finally {
    if (btn) btn.disabled = false;
  }
}

function openMilestoneImportModal() {
  if (!project) return;
  const wrap = el("div", null, "milestone-import-modal");
  wrap.append(el("p", t("plans.import.hint"), "muted milestone-import-hint"));

  const fileLabel = el("label", null, "milestone-import-field");
  fileLabel.append(el("span", t("plans.import.fileLabel")));
  const fileInput = el("input");
  fileInput.type = "file";
  fileInput.accept = ".json,application/json";
  fileLabel.append(fileInput);

  const jsonLabel = el("label", null, "milestone-import-field");
  jsonLabel.append(el("span", t("plans.import.jsonLabel")));
  const textarea = el("textarea", null, "milestone-import-textarea");
  textarea.rows = 10;
  textarea.spellcheck = false;
  textarea.placeholder = t("plans.import.placeholder");
  jsonLabel.append(textarea);

  const syncLabel = el("label", null, "checkbox-toggle");
  const syncBox = el("input");
  syncBox.type = "checkbox";
  syncBox.checked = false;
  syncLabel.append(syncBox, el("span", t("plans.import.syncStatus")));

  const errBox = el("p", "", "milestone-import-error");
  errBox.setAttribute("role", "alert");
  errBox.hidden = true;

  const previewBox = el("div", null, "milestone-import-preview");
  previewBox.hidden = true;

  let previewState = null;

  function showInlineError(msg) {
    errBox.textContent = msg || "";
    errBox.hidden = !msg;
  }

  function invalidatePreview() {
    previewState = null;
    confirmBtn.disabled = true;
    previewBox.replaceChildren();
    previewBox.hidden = true;
  }

  function renderPreview(res) {
    previewBox.replaceChildren();
    const digestStr = String(res.plan_sha256 || "").slice(0, 12);
    previewBox.append(
      el("div", t("plans.import.digest", {digest: digestStr}), "milestone-import-digest mono")
    );
    const counts = res.counts || {};
    const pills = el("div", null, "milestone-import-pills");
    pills.append(
      el("span", t("plans.import.countCreate", {count: counts.create || 0}), "tag working"),
      el("span", t("plans.import.countUpdate", {count: counts.update || 0}), "tag warn"),
      el("span", t("plans.import.countUnchanged", {count: counts.unchanged || 0}), "tag ok"),
      el("span", t("plans.import.countLocalOnly", {count: counts.local_only || 0}), "tag idle")
    );
    previewBox.append(pills);

    const changes = Array.isArray(res.changes) ? res.changes : [];
    if (!changes.length) {
      previewBox.append(el("p", t("plans.import.noChanges"), "muted milestone-import-empty"));
    } else {
      const list = el("ul", null, "milestone-import-changes");
      for (const ch of changes) {
        const li = el("li", null, "milestone-import-change-item");
        const actKey = ch.action === "create" ? "plans.import.action.create" : "plans.import.action.update";
        const actCls = ch.action === "create" ? "tag working" : "tag warn";
        li.append(
          el("span", t(actKey), actCls),
          el("strong", ch.title || "", "milestone-import-change-title")
        );
        if (Array.isArray(ch.fields) && ch.fields.length) {
          li.append(el("span", ch.fields.join(", "), "muted milestone-import-fields mono"));
        }
        list.append(li);
      }
      previewBox.append(list);
    }
    previewBox.hidden = false;
  }

  const actions = el("div", null, "row milestone-import-actions");
  const previewBtn = button(t("plans.import.preview"), async () => {
    showInlineError("");
    const raw = textarea.value;
    const syncFlag = Boolean(syncBox.checked);
    if (!raw.trim()) {
      invalidatePreview();
      showInlineError(t("plans.import.emptyInput"));
      return;
    }
    if (utf8ByteLength(raw) > MILESTONE_IMPORT_MAX_BYTES) {
      invalidatePreview();
      showInlineError(t("plans.import.fileTooLarge"));
      return;
    }
    previewBtn.disabled = true;
    confirmBtn.disabled = true;
    try {
      const token = sessionStorage.getItem("tc.token") || "";
      const res = await api("/projects/" + enc(project) + "/milestones/import/preview", {
        method: "POST",
        body: JSON.stringify({raw_json: raw, sync_status: syncFlag}),
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": token
        }
      });
      if (textarea.value !== raw || Boolean(syncBox.checked) !== syncFlag) {
        return;
      }
      previewState = {
        raw_json: raw,
        sync_status: syncFlag,
        idemKey: crypto.randomUUID(),
        response: res
      };
      renderPreview(res);
      confirmBtn.disabled = false;
    } catch (err) {
      invalidatePreview();
      showInlineError(err.message || t("plans.import.errorGeneric"));
    } finally {
      previewBtn.disabled = false;
    }
  }, "ghost");
  previewBtn.dataset.action = "milestone-import-preview";

  const confirmBtn = button(t("plans.import.confirm"), async () => {
    if (!previewState) return;
    showInlineError("");
    previewBtn.disabled = true;
    confirmBtn.disabled = true;
    const snapshot = previewState;
    try {
      const res = await writeApi(
        "/projects/" + enc(project) + "/milestones/import",
        {raw_json: snapshot.raw_json, sync_status: snapshot.sync_status},
        snapshot.idemKey
      );
      closeModal();
      await refresh();
      const c = res.counts || {};
      showToast(
        t("toast.milestoneImported", {
          create: c.create || 0,
          update: c.update || 0,
          unchanged: c.unchanged || 0
        }),
        "ok"
      );
    } catch (err) {
      showInlineError(err.message || t("plans.import.errorGeneric"));
      previewBtn.disabled = false;
      confirmBtn.disabled = !previewState;
    }
  });
  confirmBtn.dataset.action = "milestone-import-confirm";
  confirmBtn.disabled = true;

  fileInput.onchange = async () => {
    invalidatePreview();
    showInlineError("");
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    if (file.size > MILESTONE_IMPORT_MAX_BYTES) {
      showInlineError(t("plans.import.fileTooLarge"));
      return;
    }
    try {
      const text = await file.text();
      textarea.value = text;
      invalidatePreview();
    } catch (_err) {
      showInlineError(t("plans.import.errorGeneric"));
    }
  };
  textarea.oninput = () => {
    invalidatePreview();
  };
  syncBox.onchange = () => {
    invalidatePreview();
  };

  actions.append(previewBtn, confirmBtn);
  wrap.append(fileLabel, jsonLabel, syncLabel, errBox, previewBox, actions);
  modal(t("plans.import.title"), wrap);
}

function plans() {
  const model = buildMilestoneModel();
  const uiState = getMilestoneUiState();
  const mc = model.summary.milestone_counts;
  const bd = model.summary.task_breakdown;

  // 1. Project Milestone Summary Card
  const summaryBody = el("div", null, "milestone-summary-body");
  const stagePills = el("div", null, "milestone-summary-pills");
  stagePills.append(
    el("span", t("plans.summary.totalStages", {count: mc.total}), "tag idle"),
    el("span", t("plans.summary.completed", {count: mc.completed}), "tag ok"),
    el("span", t("plans.summary.active", {count: mc.active}), "tag working"),
    el("span", t("plans.summary.planned", {count: mc.planned}), "tag idle"),
    el("span", t("plans.summary.blocked", {count: mc.blocked}), "tag " + (mc.blocked > 0 ? "warn" : "idle"))
  );
  const unassignedBadge = button(
    t("plans.summary.unassignedActive", {count: model.summary.unassigned_active_count}),
    () => openDependenciesWithFilter("unassigned"),
    "pill-btn" + (model.summary.unassigned_active_count > 0 ? " warn" : "")
  );
  stagePills.append(unassignedBadge);

  const progRow = el("div", null, "milestone-progress-row");
  const totalBar = el("progress");
  totalBar.max = bd.effective_total > 0 ? bd.effective_total : 1;
  totalBar.value = bd.effective_total > 0 ? bd.done : 0;
  const pctText = formatProgressPct(bd.done, bd.effective_total);
  const progLabel = bd.effective_total > 0
    ? t("plans.progress.effective", {done: bd.done, total: bd.effective_total})
    : t("plans.progress.noEffective");
  progRow.append(totalBar, el("strong", pctText, "milestone-pct"), el("span", progLabel, "muted"));

  summaryBody.append(stagePills, progRow);
  const summaryActions = el("div", null, "milestone-summary-actions");
  const exportBtn = button(t("plans.action.export"), () => exportMilestonePlan(exportBtn), "ghost");
  exportBtn.dataset.action = "milestone-export";
  const importBtn = button(t("plans.action.import"), () => openMilestoneImportModal(), "ghost");
  importBtn.dataset.action = "milestone-import";
  const newBtn = button(t("plans.action.new"), () => editor());
  summaryActions.append(exportBtn, importBtn, newBtn);
  const summaryCard = card(
    t("plans.card.milestones"),
    summaryBody,
    summaryActions
  );
  summaryCard.classList.add("milestone-summary-card");

  // 2. Stage Task Filter & Options Bar
  const filterBarCard = el("div", null, "card");
  const filterBar = el("div", null, "filter-bar milestone-filter-bar");
  const filterControls = el("div", null, "filter-controls");
  const seg = el("div", null, "segmented-toggle");
  for (const [key, labelKey] of [
    ["all", "plans.filter.all"],
    ["notDone", "plans.filter.notDone"],
    ["done", "plans.filter.done"]
  ]) {
    const b = button(t(labelKey), () => {
      uiState.filter = key;
      paint();
    });
    b.setAttribute("aria-pressed", uiState.filter === key ? "true" : "false");
    seg.append(b);
  }
  const hideLabel = el("label", null, "checkbox-toggle");
  const hideBox = el("input");
  hideBox.type = "checkbox";
  hideBox.checked = Boolean(uiState.hideCancelled);
  hideBox.onchange = () => {
    uiState.hideCancelled = hideBox.checked;
    paint();
  };
  hideLabel.append(hideBox, el("span", t("plans.filter.hideCancelled")));
  filterControls.append(seg, hideLabel);
  filterBar.append(filterControls);
  filterBarCard.append(filterBar);

  // 3. Milestone Stage Cards
  const stagesWrap = el("div", null, "stages-list");
  for (const entry of model.stages) {
    const m = entry.stage;
    const sbd = entry.breakdown;
    const item = el("section", null, "stage card");
    item.dataset.milestoneId = m.id;

    const head = el("div", null, "stage-head");
    const headLeft = el("div", null, "stage-head-left");
    const posStr = "#" + String(typeof m.position === "number" ? m.position : 0);
    headLeft.append(el("span", posStr, "stage-pos"), el("h3", m.title), status(m.status));
    if (m.status === "completed" && sbd.remaining > 0) {
      headLeft.append(
        el("span", t("plans.stage.completedWarning", {remaining: sbd.remaining}), "tag warn")
      );
    }

    // button[0] MUST be Edit and button[1] MUST be Assign Task inside section.stage.
    const controls = el("div", null, "stage-actions");
    controls.append(
      button(t("plans.edit"), () => editor(m), "ghost"),
      button(t("plans.assign"), () => editor(m, true), "ghost")
    );
    head.append(headLeft, controls);
    item.append(head);

    if (m.description) {
      item.append(el("p", m.description, "stage-desc"));
    }

    const stageProg = el("div", null, "stage-progress-row");
    const progress = el("progress");
    progress.max = sbd.effective_total > 0 ? sbd.effective_total : 1;
    progress.value = sbd.effective_total > 0 ? sbd.done : 0;
    const stagePct = formatProgressPct(sbd.done, sbd.effective_total);
    const countLabel = sbd.effective_total > 0
      ? sbd.done + " / " + sbd.effective_total + " (" + stagePct + ")"
      : "0 / 0 (" + stagePct + ")";
    stageProg.append(progress, el("span", countLabel, "stage-count-label"));
    item.append(stageProg);

    const breakdownBar = el("div", null, "stage-breakdown");
    for (const bKey of ["done", "in_progress", "pending", "attention", "cancelled"]) {
      const countVal = sbd[bKey] || 0;
      const pill = el(
        "span",
        bucketGlyph(bKey) + " " + countVal + " " + breakdownLabel(bKey),
        "breakdown-pill bucket-" + bKey + (countVal === 0 ? " zero" : "")
      );
      breakdownBar.append(pill);
    }
    item.append(breakdownBar);

    const visibleTasks = entry.tasks.filter(row => {
      if (uiState.hideCancelled && row.status === "cancelled") return false;
      if (uiState.filter === "done") return row.status === "done";
      if (uiState.filter === "notDone") return row.status !== "done" && row.status !== "cancelled";
      return true;
    });

    const details = el("details", null, "stage-tasks");
    const defaultOpen = m.status === "active" || m.status === "blocked";
    details.open = uiState.expanded.has(m.id) ? Boolean(uiState.expanded.get(m.id)) : defaultOpen;
    details.ontoggle = () => {
      uiState.expanded.set(m.id, details.open);
    };
    const summaryText = visibleTasks.length === entry.tasks.length
      ? t("plans.stage.tasksSummaryAll", {total: entry.tasks.length})
      : t("plans.stage.tasksSummary", {shown: visibleTasks.length, total: entry.tasks.length});
    details.append(el("summary", summaryText));

    if (!visibleTasks.length) {
      const emptyMsg = !entry.tasks.length
        ? t("plans.empty.stageNoTasks")
        : (uiState.hideCancelled && sbd.effective_total === 0 && sbd.cancelled > 0)
          ? t("plans.empty.allCancelled")
          : t("plans.empty.filterMismatch");
      details.append(el("p", emptyMsg, "empty stage-empty"));
    } else {
      const taskRows = visibleTasks.map(row => {
        const full = resolveFullTask(row);
        const statusCell = el("div", null, "row");
        statusCell.append(status(row.status));
        if (row.status !== "done" && row.status !== "cancelled" && isTaskDependencyBlocked(full, model.taskById)) {
          statusCell.append(el("span", t("plans.stage.depBlockedBadge"), "tag warn"));
        }
        const unassignBtn = button(
          t("plans.action.unassign"),
          () => unassignMilestoneTask(m.id, row.id, unassignBtn),
          "ghost small-btn"
        );
        return [
          bucketIndicator(row.status),
          button(row.title, () => taskDetails(full), "link"),
          statusCell,
          taskOwnersCell(row),
          renderDependencyChips(full.depends_on, model, true),
          unassignBtn
        ];
      });
      details.append(table([
        t("plans.col.completion"),
        t("plans.col.task"),
        t("plans.col.status"),
        t("plans.col.owner"),
        t("plans.col.upstreamStage"),
        t("plans.col.actions")
      ], taskRows));
    }
    item.append(details);
    stagesWrap.append(item);
  }
  if (!stagesWrap.childElementCount) {
    stagesWrap.append(card(t("plans.card.milestones"), emptyState(t("plans.empty"))));
  }

  // 4. Compact Unassigned Tasks Card
  const visibleUnassigned = model.unassignedTasks.filter(row => {
    if (uiState.hideCancelled && row.status === "cancelled") return false;
    return true;
  });
  let unassignedBody;
  if (!visibleUnassigned.length) {
    const emptyMsg = model.unassignedTasks.length > 0 && uiState.hideCancelled
      ? t("plans.unassigned.emptyHidden")
      : t("plans.unassigned.empty");
    unassignedBody = emptyState(emptyMsg);
  } else {
    unassignedBody = table([
      t("plans.col.completion"),
      t("plans.col.task"),
      t("plans.col.status"),
      t("plans.col.owner"),
      t("plans.col.upstreamStage")
    ], visibleUnassigned.map(row => {
      const full = resolveFullTask(row);
      return [
        bucketIndicator(row.status),
        button(row.title, () => taskDetails(full), "link"),
        status(row.status),
        taskOwnersCell(row),
        renderDependencyChips(full.depends_on, model, true)
      ];
    }));
  }
  const unassignedCard = card(
    t("plans.unassigned.title"),
    unassignedBody,
    button(t("plans.unassigned.viewInDeps"), () => openDependenciesWithFilter("unassigned"), "ghost")
  );

  return [summaryCard, filterBarCard, stagesWrap, unassignedCard];
}
function svgEl(tag, attrs, text) {
  const n = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v != null) n.setAttribute(k, String(v));
    }
  }
  if (text != null) n.textContent = String(text);
  return n;
}
function clipText(str, maxChars) {
  const s = String(str || "");
  return s.length > maxChars ? s.slice(0, maxChars - 1) + "…" : s;
}
function renderDependencyGraphCard(model, hideCancelled) {
  const visibleNodes = model.allTasks.filter(item => !(hideCancelled && item.status === "cancelled"));
  const visibleMap = new Map(visibleNodes.map(item => [item.id, item]));
  const edges = [];
  const connectedIds = new Set();
  for (const item of visibleNodes) {
    for (const upId of (item.depends_on || [])) {
      if (visibleMap.has(upId) && upId !== item.id) {
        edges.push({ from: upId, to: item.id, met: visibleMap.get(upId).status === "done" });
        connectedIds.add(upId);
        connectedIds.add(item.id);
      }
    }
  }
  if (!edges.length) {
    return card(t("deps.graph.title"), emptyState(t("deps.graph.empty")));
  }

  const graphNodes = visibleNodes.filter(item => connectedIds.has(item.id));
  const upstreamById = new Map();
  for (const item of graphNodes) upstreamById.set(item.id, []);
  for (const edge of edges) upstreamById.get(edge.to).push(edge.from);

  // Compute topological depth layers with defensive cycle guard.
  const depthMemo = new Map();
  const visiting = new Set();
  const computeDepth = id => {
    if (depthMemo.has(id)) return depthMemo.get(id);
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let maxParent = -1;
    for (const upId of (upstreamById.get(id) || [])) {
      const d = computeDepth(upId);
      if (d > maxParent) maxParent = d;
    }
    visiting.delete(id);
    const depth = maxParent + 1;
    depthMemo.set(id, depth);
    return depth;
  };
  for (const item of graphNodes) computeDepth(item.id);

  const columns = new Map();
  let maxDepth = 0;
  for (const item of graphNodes) {
    const d = depthMemo.get(item.id) || 0;
    if (d > maxDepth) maxDepth = d;
    if (!columns.has(d)) columns.set(d, []);
    columns.get(d).push(item);
  }

  const NODE_W = 216;
  const NODE_H = 68;
  const COL_GAP = 64;
  const ROW_GAP = 18;
  const PAD = 24;

  let maxRows = 1;
  for (const col of columns.values()) {
    if (col.length > maxRows) maxRows = col.length;
  }
  const svgW = PAD * 2 + (maxDepth + 1) * NODE_W + maxDepth * COL_GAP;
  const svgH = PAD * 2 + maxRows * NODE_H + (maxRows - 1) * ROW_GAP;

  const pos = new Map();
  for (let colIdx = 0; colIdx <= maxDepth; colIdx++) {
    const col = columns.get(colIdx) || [];
    const colH = col.length * NODE_H + Math.max(0, col.length - 1) * ROW_GAP;
    const startY = PAD + Math.floor((svgH - PAD * 2 - colH) / 2);
    const x = PAD + colIdx * (NODE_W + COL_GAP);
    col.forEach((item, rowIdx) => {
      pos.set(item.id, { x, y: startY + rowIdx * (NODE_H + ROW_GAP) });
    });
  }

  const svg = svgEl("svg", {
    class: "dep-graph-svg",
    viewBox: "0 0 " + svgW + " " + svgH,
    width: svgW,
    height: svgH,
    role: "img",
    "aria-label": t("deps.graph.aria")
  });

  const defs = svgEl("defs");
  for (const [id, cls] of [["dep-arrow-met", "dep-arrow-met"], ["dep-arrow-wait", "dep-arrow-wait"]]) {
    const marker = svgEl("marker", {
      id,
      viewBox: "0 0 10 10",
      refX: "8.5",
      refY: "5",
      markerWidth: "6",
      markerHeight: "6",
      orient: "auto-start-reverse"
    });
    marker.append(svgEl("path", { d: "M 0 1 L 10 5 L 0 9 z", class: cls }));
    defs.append(marker);
  }
  svg.append(defs);

  const edgeLayer = svgEl("g", { class: "dep-edges" });
  for (const edge of edges) {
    const fromP = pos.get(edge.from);
    const toP = pos.get(edge.to);
    if (!fromP || !toP) continue;
    const x1 = fromP.x + NODE_W;
    const y1 = fromP.y + NODE_H / 2;
    const x2 = toP.x - 2;
    const y2 = toP.y + NODE_H / 2;
    const dx = Math.max(28, Math.abs(x2 - x1) * 0.45);
    const dPath = "M " + x1 + " " + y1 + " C " + (x1 + dx) + " " + y1 + ", " + (x2 - dx) + " " + y2 + ", " + x2 + " " + y2;
    edgeLayer.append(svgEl("path", {
      d: dPath,
      class: "dep-edge " + (edge.met ? "dep-edge-met" : "dep-edge-wait"),
      "marker-end": "url(#" + (edge.met ? "dep-arrow-met" : "dep-arrow-wait") + ")"
    }));
  }
  svg.append(edgeLayer);

  const nodeLayer = svgEl("g", { class: "dep-nodes" });
  for (const item of graphNodes) {
    const p = pos.get(item.id);
    if (!p) continue;
    const bucket = taskBucket(item.status);
    const stageObj = model.assignmentMap.get(item.id);
    const g = svgEl("g", {
      class: "dep-node dep-bucket-" + bucket,
      transform: "translate(" + p.x + "," + p.y + ")",
      tabindex: "0",
      role: "button",
      "data-task-id": item.id
    });
    g.append(
      svgEl("rect", { class: "dep-node-bg", x: 0, y: 0, width: NODE_W, height: NODE_H, rx: 8 }),
      svgEl("rect", { class: "dep-node-bar", x: 0, y: 0, width: 4, height: NODE_H, rx: 2 }),
      svgEl("text", { class: "dep-node-title", x: 14, y: 26 }, clipText(item.title, 22)),
      svgEl("circle", { class: "dep-node-dot", cx: 18, cy: 48, r: 4 }),
      svgEl("text", { class: "dep-node-meta", x: 28, y: 52 }, clipText(
        (labelOf(item.status) || item.status) + " · " + (stageObj ? stageObj.title : t("plans.unarchived")),
        24
      ))
    );
    const openTask = () => taskDetails(resolveFullTask(item));
    g.addEventListener("click", openTask);
    g.addEventListener("keydown", ev => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openTask();
      }
    });
    nodeLayer.append(g);
  }
  svg.append(nodeLayer);

  const body = el("div", null, "dep-graph-body");
  const legend = el("div", null, "dep-graph-legend");
  legend.append(
    el("span", "━━▸ " + t("deps.graph.legendMet"), "dep-legend-item met"),
    el("span", "━━▸ " + t("deps.graph.legendWait"), "dep-legend-item wait"),
    el("span", bucketGlyph("done") + " " + t("plans.breakdown.done"), "dep-legend-item done"),
    el("span", bucketGlyph("in_progress") + " " + t("plans.breakdown.in_progress"), "dep-legend-item in_progress"),
    el("span", bucketGlyph("attention") + " " + t("plans.breakdown.attention"), "dep-legend-item attention")
  );
  const scrollWrap = el("div", null, "dep-graph-scroll");
  scrollWrap.append(svg);
  body.append(legend, scrollWrap);
  return card(t("deps.graph.title"), body);
}
const TERMINAL_TASK_STATUSES = new Set(["done", "cancelled"]);
const DEPENDENCY_EDITABLE_STATUSES = new Set(["pending", "ready", "blocked"]);

function openCreateTaskModal() {
  if (!project) return;
  const form = el("form", null, "task-create-form");

  const titleLabel = el("label", null, "task-create-field");
  titleLabel.append(el("span", t("deps.create.titleLabel")));
  const titleInput = el("input");
  titleInput.type = "text";
  titleInput.required = true;
  titleInput.dataset.field = "title";
  titleInput.placeholder = t("deps.create.titlePlaceholder");
  titleLabel.append(titleInput);

  const descLabel = el("label", null, "task-create-field");
  descLabel.append(el("span", t("deps.create.descLabel")));
  const descInput = el("textarea");
  descInput.rows = 3;
  descInput.dataset.field = "description";
  descInput.placeholder = t("deps.create.descPlaceholder");
  descLabel.append(descInput);

  const metaGrid = el("div", null, "task-create-grid");

  const kindLabel = el("label", null, "task-create-field");
  kindLabel.append(el("span", t("deps.create.kindLabel")));
  const kindSelect = el("select");
  kindSelect.dataset.field = "kind";
  kindSelect.append(
    new Option(t("deps.create.kindShip"), "ship"),
    new Option(t("deps.create.kindScout"), "scout")
  );
  kindSelect.value = "ship";
  kindLabel.append(kindSelect);

  const riskLabel = el("label", null, "task-create-field");
  riskLabel.append(el("span", t("deps.create.riskLabel")));
  const riskSelect = el("select");
  riskSelect.dataset.field = "risk";
  riskSelect.append(
    new Option(t("deps.create.riskNormal"), "normal"),
    new Option(t("deps.create.riskHigh"), "high"),
    new Option(t("deps.create.riskCritical"), "critical")
  );
  riskSelect.value = "normal";
  riskLabel.append(riskSelect);

  const prioLabel = el("label", null, "task-create-field");
  prioLabel.append(el("span", t("deps.create.priorityLabel")));
  const prioInput = el("input");
  prioInput.type = "number";
  prioInput.step = "1";
  prioInput.value = "50";
  prioInput.dataset.field = "priority";
  prioLabel.append(prioInput);

  metaGrid.append(kindLabel, riskLabel, prioLabel);

  const msLabel = el("label", null, "task-create-field");
  msLabel.append(el("span", t("deps.create.milestoneLabel")));
  const msSelect = el("select");
  msSelect.dataset.field = "milestone_id";
  msSelect.append(new Option(t("deps.create.milestoneNone"), ""));
  const stages = Array.isArray(data?.stages) ? [...data.stages] : [];
  stages.sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
  for (const st of stages) {
    msSelect.append(new Option(st.title || st.id, st.id));
  }
  msLabel.append(msSelect);

  const depsSection = el("div", null, "task-create-field");
  depsSection.append(el("span", t("deps.create.depsLabel"), "task-create-field-title"));
  const pickerList = el("div", null, "dep-picker-list");
  const eligibleTasks = Array.from(data?.tasks?.values() || [])
    .filter(item => item.status !== "cancelled")
    .sort((a, b) => String(a.title || a.id).localeCompare(String(b.title || b.id)));
  const depCheckboxes = [];
  if (!eligibleTasks.length) {
    pickerList.append(el("p", t("deps.create.depsEmpty"), "muted dep-picker-empty"));
  } else {
    for (const item of eligibleTasks) {
      const row = el("label", null, "dep-picker-item");
      const cb = el("input");
      cb.type = "checkbox";
      cb.value = item.id;
      depCheckboxes.push(cb);
      row.append(cb, el("span", item.title || item.id, "dep-picker-title"), status(item.status));
      pickerList.append(row);
    }
  }
  depsSection.append(pickerList);

  const errBox = el("p", "", "form-inline-error");
  errBox.setAttribute("role", "alert");
  errBox.hidden = true;

  function showInlineError(msg) {
    errBox.textContent = msg || "";
    errBox.hidden = !msg;
  }

  const actions = el("div", null, "task-create-actions");
  const cancelBtn = button(t("common.cancel"), () => closeModal(), "ghost");
  const submitBtn = el("button", t("deps.create.submit"));
  submitBtn.type = "submit";
  submitBtn.dataset.action = "dep-create-submit";
  actions.append(cancelBtn, submitBtn);

  form.append(titleLabel, descLabel, metaGrid, msLabel, depsSection, errBox, actions);

  let previousBody = null;
  let idemKey = null;
  let milestoneKey = null;

  form.onsubmit = async ev => {
    ev.preventDefault();
    if (submitBtn.disabled) return;
    showInlineError("");

    const title = titleInput.value.trim();
    if (!title) {
      showInlineError(t("deps.create.titleRequired"));
      titleInput.focus();
      return;
    }
    const rawPriority = prioInput.value.trim();
    const priority = rawPriority === "" ? 50 : Number(rawPriority);
    if (!Number.isFinite(priority) || !Number.isInteger(priority)) {
      showInlineError(t("deps.create.priorityInvalid"));
      prioInput.focus();
      return;
    }
    const dependencies = depCheckboxes.filter(cb => cb.checked).map(cb => cb.value);
    const payload = {
      project_id: project,
      title,
      description: descInput.value,
      kind: kindSelect.value || "ship",
      priority,
      risk: riskSelect.value || "normal",
      dependencies
    };
    const milestoneId = msSelect.value || "";
    const bodySig = JSON.stringify(payload);
    if (bodySig !== previousBody) {
      previousBody = bodySig;
      idemKey = crypto.randomUUID();
      milestoneKey = crypto.randomUUID();
    }

    submitBtn.disabled = true;
    submitBtn.textContent = t("deps.create.submitting");
    try {
      const created = await writeApi("/tasks", payload, idemKey);
      const createdTaskId = created?.task?.id;
      if (milestoneId && createdTaskId) {
        try {
          await writeApi(
            "/projects/" + enc(project) + "/milestones/" + enc(milestoneId) + "/tasks",
            {task_id: createdTaskId},
            milestoneKey
          );
        } catch (bindErr) {
          closeModal();
          await refresh();
          showToast(
            t("deps.create.milestoneBindFailed", {message: bindErr.message || ""}),
            "warn"
          );
          return;
        }
      }
      closeModal();
      await refresh();
      showToast(t("toast.taskCreated"), "ok");
    } catch (err) {
      showInlineError(err.message || t("error.requestFailed"));
      submitBtn.disabled = false;
      submitBtn.textContent = t("deps.create.submit");
    }
  };

  modal(t("deps.create.modalTitle"), form);
}

function openManageDependenciesModal(task) {
  if (!task || !task.id) return;
  const wrap = el("div", null, "dep-manage-modal");

  const header = el("div", null, "dep-manage-header");
  const titleEl = el("strong", task.title || task.id, "dep-manage-task-title");
  const statusSlot = el("span", null, "dep-manage-status-slot");
  header.append(titleEl, statusSlot);

  const errBox = el("p", "", "form-inline-error");
  errBox.setAttribute("role", "alert");
  errBox.hidden = true;

  const statusNote = el("p", t("deps.manage.loading"), "muted dep-manage-note");

  const currentSection = el("section", null, "dep-manage-current");
  currentSection.append(el("h3", t("deps.manage.currentTitle")));
  const currentList = el("div", null, "dep-manage-list");
  currentSection.append(currentList);

  const addSection = el("section", null, "dep-manage-add");
  addSection.append(el("h3", t("deps.manage.addTitle")));
  const addRow = el("div", null, "dep-manage-add-row");
  const candSelect = el("select");
  candSelect.dataset.field = "depends_on_id";
  const addBtn = button(t("deps.manage.addBtn"), () => handleAdd());
  addBtn.dataset.action = "dep-add";
  addBtn.disabled = true;
  candSelect.disabled = true;
  addRow.append(candSelect, addBtn);
  const addHint = el("p", "", "muted dep-manage-note");
  addHint.hidden = true;
  addSection.append(addRow, addHint);

  wrap.append(header, errBox, statusNote, currentSection, addSection);

  let freshTask = null;
  let loading = true;
  let busy = false;

  function showInlineError(msg) {
    errBox.textContent = msg || "";
    errBox.hidden = !msg;
  }

  function renderBody() {
    if (!wrap.isConnected) return;
    const effectiveStatus = freshTask?.status || task.status;
    titleEl.textContent = freshTask?.title || task.title || task.id;
    statusSlot.replaceChildren(status(effectiveStatus));

    const isTerminal = Boolean(freshTask && TERMINAL_TASK_STATUSES.has(freshTask.status));
    const canEdit = Boolean(
      !loading && freshTask && DEPENDENCY_EDITABLE_STATUSES.has(freshTask.status)
    );

    if (loading) {
      statusNote.textContent = t("deps.manage.loading");
      statusNote.hidden = false;
    } else if (isTerminal) {
      statusNote.textContent = t("deps.manage.terminalHint", {
        status: labelOf(freshTask.status) || freshTask.status
      });
      statusNote.hidden = false;
    } else if (freshTask && !canEdit) {
      statusNote.textContent = t("deps.manage.notEditableHint", {
        status: labelOf(freshTask.status) || freshTask.status
      });
      statusNote.hidden = false;
    } else {
      statusNote.textContent = "";
      statusNote.hidden = true;
    }

    const currentDeps = Array.isArray(freshTask?.depends_on)
      ? freshTask.depends_on
      : Array.isArray(task.depends_on)
        ? task.depends_on
        : [];

    currentList.replaceChildren();
    if (!currentDeps.length) {
      currentList.append(el("p", t("deps.manage.currentEmpty"), "muted dep-manage-empty"));
    } else {
      for (const upId of currentDeps) {
        const upTask = data?.tasks?.get(upId);
        const row = el("div", null, "dep-manage-row");
        const info = el("div", null, "dep-manage-row-info");
        info.append(
          el("span", upTask?.title || upId, "dep-manage-row-title"),
          status(upTask?.status)
        );
        row.append(info);
        if (!isTerminal) {
          const removeBtn = button(
            t("deps.manage.remove"),
            () => handleRemove(upId),
            "ghost small-btn"
          );
          removeBtn.dataset.action = "dep-remove";
          removeBtn.dataset.upstreamId = upId;
          removeBtn.disabled = loading || busy || !canEdit;
          row.append(removeBtn);
        }
        currentList.append(row);
      }
    }

    if (isTerminal) {
      addSection.hidden = true;
      return;
    }
    addSection.hidden = false;

    const depSet = new Set(currentDeps);
    const candidates = Array.from(data?.tasks?.values() || [])
      .filter(cand => cand.id !== task.id && !depSet.has(cand.id) && cand.status !== "cancelled")
      .sort((a, b) => String(a.title || a.id).localeCompare(String(b.title || b.id)));

    const prevSelection = candSelect.value;
    candSelect.replaceChildren(new Option(t("deps.manage.addPlaceholder"), ""));
    for (const cand of candidates) {
      const label = (cand.title || cand.id) + " (" + (labelOf(cand.status) || cand.status) + ")";
      candSelect.append(new Option(label, cand.id));
    }
    if (candidates.some(c => c.id === prevSelection)) {
      candSelect.value = prevSelection;
    } else {
      candSelect.value = "";
    }

    const noCands = !candidates.length;
    candSelect.disabled = loading || busy || !canEdit || noCands;
    addBtn.disabled = loading || busy || !canEdit || noCands;
    if (noCands && !loading) {
      addHint.textContent = t("deps.manage.noCandidates");
      addHint.hidden = false;
    } else {
      addHint.textContent = "";
      addHint.hidden = true;
    }
  }

  async function loadFreshTask(preserveError = false) {
    loading = true;
    if (!preserveError) showInlineError("");
    renderBody();
    try {
      const fetched = await api("/tasks/" + enc(task.id));
      freshTask = fetched;
      loading = false;
      renderBody();
    } catch (err) {
      loading = false;
      showInlineError(err.message || t("error.requestFailed"));
      renderBody();
    }
  }

  async function handleAdd() {
    if (loading || busy || !freshTask) return;
    const upId = candSelect.value;
    if (!upId) {
      showInlineError(t("deps.manage.selectRequired"));
      return;
    }
    showInlineError("");
    busy = true;
    renderBody();
    try {
      await writeApi(
        "/tasks/" + enc(task.id) + "/dependencies",
        {depends_on_id: upId, expected_version: freshTask.version},
        crypto.randomUUID()
      );
      candSelect.value = "";
      await refresh();
      busy = false;
      await loadFreshTask();
      showToast(t("toast.depAdded"), "ok");
    } catch (err) {
      busy = false;
      const reasonCode = err.details && err.details.reason_code;
      if (err.status === 409 && reasonCode === "DEPENDENCY_CYCLE") {
        showInlineError(
          t("deps.manage.cycleError", {message: err.rawMessage || err.message || ""})
        );
        renderBody();
      } else if (err.status === 409 && reasonCode === "VERSION_CONFLICT") {
        showInlineError(t("deps.manage.versionConflict"));
        await loadFreshTask(true);
      } else {
        showInlineError(err.message || t("error.requestFailed"));
        renderBody();
      }
    }
  }

  async function handleRemove(upId) {
    if (loading || busy || !freshTask) return;
    showInlineError("");
    busy = true;
    renderBody();
    try {
      await deleteApi(
        "/tasks/" + enc(task.id) + "/dependencies/" + enc(upId) +
          "?expected_version=" + encodeURIComponent(String(freshTask.version)),
        crypto.randomUUID()
      );
      await refresh();
      busy = false;
      await loadFreshTask();
      showToast(t("toast.depRemoved"), "ok");
    } catch (err) {
      busy = false;
      const reasonCode = err.details && err.details.reason_code;
      if (err.status === 409 && reasonCode === "VERSION_CONFLICT") {
        showInlineError(t("deps.manage.versionConflict"));
        await loadFreshTask(true);
      } else {
        showInlineError(err.message || t("error.requestFailed"));
        renderBody();
      }
    }
  }

  modal(t("deps.manage.modalTitle"), wrap);
  renderBody();
  loadFreshTask();
}

function dependenciesView() {
  const model = buildMilestoneModel();
  const uiState = getDepUiState();
  const bd = model.summary.task_breakdown;

  let withDepsCount = 0;
  let depBlockedCount = 0;
  let readyUnblockedCount = 0;
  for (const item of model.allTasks) {
    const hasDeps = (item.depends_on && item.depends_on.length > 0) || (item.required_by && item.required_by.length > 0);
    if (hasDeps) withDepsCount += 1;
    if (item.status !== "done" && item.status !== "cancelled") {
      if (isTaskDependencyBlocked(item, model.taskById)) depBlockedCount += 1;
      else readyUnblockedCount += 1;
    }
  }

  // 1. Dependency Summary Bar
  const summaryBar = el("div", null, "metrics dep-metrics");
  for (const [label, value, sub, tone] of [
    [t("deps.summary.effective"), String(bd.effective_total), t("deps.summary.effectiveSub", {total: bd.total, cancelled: bd.cancelled}), " accent"],
    [t("deps.summary.withDeps"), String(withDepsCount), t("deps.summary.withDepsSub"), ""],
    [t("deps.summary.blocked"), String(depBlockedCount), t("deps.summary.blockedSub"), depBlockedCount > 0 ? " metric-warn" : " metric-ok"],
    [t("deps.summary.ready"), String(readyUnblockedCount), t("deps.summary.readySub"), " metric-ok"],
    [t("deps.summary.unassigned"), String(model.summary.unassigned_active_count), t("deps.summary.unassignedSub"), model.summary.unassigned_active_count > 0 ? " metric-warn" : ""]
  ]) {
    const box = el("div", null, "metric" + tone);
    box.append(el("span", label), el("strong", value), el("small", sub));
    summaryBar.append(box);
  }

  // 2. Visual Dependency Graph Card
  const graphCard = renderDependencyGraphCard(model, uiState.hideCancelled);

  // 3. All Tasks & Dependencies Table Card
  const tableWrap = el("div");
  const bar = el("div", null, "filter-bar");
  const controls = el("div", null, "filter-controls");
  const seg = el("div", null, "segmented-toggle");
  const filterBtns = [];
  for (const [key, labelKey] of [
    ["all", "deps.filter.all"],
    ["notDone", "deps.filter.notDone"],
    ["done", "deps.filter.done"],
    ["depBlocked", "deps.filter.depBlocked"],
    ["unassigned", "deps.filter.unassigned"]
  ]) {
    const b = button(t(labelKey), () => {
      uiState.filter = key;
      applyDepFilter();
    });
    b.dataset.depFilter = key;
    filterBtns.push(b);
    seg.append(b);
  }
  const hideLabel = el("label", null, "checkbox-toggle");
  const hideBox = el("input");
  hideBox.type = "checkbox";
  hideBox.checked = Boolean(uiState.hideCancelled);
  hideBox.onchange = () => {
    uiState.hideCancelled = hideBox.checked;
    paint();
  };
  hideLabel.append(hideBox, el("span", t("plans.filter.hideCancelled")));

  const search = el("input", null, "filter-input");
  search.type = "search";
  search.value = uiState.query || "";
  search.placeholder = t("deps.filter.searchPlaceholder");
  search.setAttribute("aria-label", t("deps.filter.searchAria"));

  const countSpan = el("span", "", "filter-count");
  controls.append(seg, hideLabel, search);
  bar.append(controls, countSpan);

  const tableSlot = el("div");

  function applyDepFilter() {
    for (const b of filterBtns) {
      b.setAttribute("aria-pressed", b.dataset.depFilter === uiState.filter ? "true" : "false");
    }
    const q = (uiState.query || "").trim().toLowerCase();
    const filtered = model.allTasks.filter(item => {
      if (uiState.hideCancelled && item.status === "cancelled") return false;
      if (uiState.filter === "notDone" && (item.status === "done" || item.status === "cancelled")) return false;
      if (uiState.filter === "done" && item.status !== "done") return false;
      if (uiState.filter === "depBlocked") {
        if (item.status === "done" || item.status === "cancelled") return false;
        if (!isTaskDependencyBlocked(item, model.taskById)) return false;
      }
      if (uiState.filter === "unassigned" && model.assignmentMap.has(item.id)) return false;
      if (q) {
        const stageTitle = model.assignmentMap.get(item.id)?.title || t("plans.unarchived");
        const hay = [
          item.title,
          item.status,
          labelOf(item.status),
          stageTitle,
          taskOwnersText(item)
        ].filter(Boolean).join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    countSpan.textContent = t("deps.filter.count", {shown: filtered.length, total: model.allTasks.length});

    let emptyMsg = t("deps.empty.filterMismatch");
    if (!model.allTasks.length) emptyMsg = t("deps.empty.noTasks");
    else if (uiState.hideCancelled && bd.effective_total === 0 && bd.cancelled > 0) emptyMsg = t("deps.empty.allCancelled");
    else if (uiState.filter === "unassigned" && !model.unassignedTasks.length) emptyMsg = t("deps.empty.noUnassigned");

    const rows = filtered.map(row => {
      const stageObj = model.assignmentMap.get(row.id);
      const manageBtn = button(
        t("deps.action.manageDeps"),
        () => openManageDependenciesModal(resolveFullTask(row)),
        "ghost small-btn"
      );
      manageBtn.dataset.action = "dep-manage";
      manageBtn.dataset.taskId = row.id;
      return [
        bucketIndicator(row.status),
        button(row.title, () => taskDetails(resolveFullTask(row)), "link"),
        stageObj ? el("span", stageObj.title) : el("span", t("plans.unarchived"), "muted"),
        taskOwnersCell(row),
        status(row.status),
        renderDependencyChips(row.depends_on, model, true),
        renderDependencyChips(row.required_by, model, false),
        manageBtn
      ];
    });
    tableSlot.replaceChildren(table([
      t("plans.col.completion"),
      t("plans.col.task"),
      t("plans.col.stage"),
      t("plans.col.owner"),
      t("plans.col.status"),
      t("deps.col.upstream"),
      t("deps.col.downstream"),
      t("plans.col.actions")
    ], rows, emptyMsg));
  }

  search.oninput = () => {
    uiState.query = search.value;
    applyDepFilter();
  };
  applyDepFilter();
  tableWrap.append(bar, tableSlot);
  const newTaskBtn = button(t("deps.action.newTask"), () => openCreateTaskModal());
  newTaskBtn.dataset.action = "dep-new-task";
  const tableCard = card(t("deps.table.title"), tableWrap, newTaskBtn);

  return [summaryBar, graphCard, tableCard];
}
function activity() {
  const bar=el("div",null,"card");
  const inner=el("div",null,"filter-bar");
  const input=el("input",null,"filter-input");input.type="search";input.placeholder=t("activity.filterPlaceholder");input.value=filter;
  input.setAttribute("aria-label",t("activity.filterAria"));
  inner.append(input);
  bar.append(inner);
  const ledger=el("div"), inbox=el("div");
  function apply() {
    const matches=(...vals)=>vals.join(" ").toLowerCase().includes(filter.toLowerCase());
    ledger.replaceChildren(eventsTable(data.events.filter(x=>matches(x.kind,x.task_id,x.attempt_id,data.tasks.get(x.task_id)?.title))));
    inbox.replaceChildren(table([t("activity.col.recipient"),t("activity.col.deliveryStatus"),t("activity.col.source"),t("activity.col.updatedAt")],data.wakes.filter(w=>matches(w.target_ceo_name,w.state,labelOf(w.state),w.dedupe_key)).map(w=>[
      w.target_ceo_name,status(w.state),button(w.dedupe_key,()=>modal(t("activity.wake.title"),fields([
        [t("activity.wake.id"),w.id],[t("activity.wake.eventCount"),w.event_count],[t("activity.wake.eventSeq"),w.first_seq+" – "+w.last_seq],
        [t("activity.wake.submitted"),date(w.submitted_at)],[t("activity.wake.acknowledged"),date(w.acknowledged_at)],[t("activity.wake.processed"),date(w.processed_at)],[t("activity.wake.detail"),w.detail?.detail]
      ])),"link"),date(w.updated_at)
    ])));
  }
  input.oninput=()=>{filter=input.value;apply();};apply();
  return [bar,card(t("activity.card.wakes"),inbox),card(t("activity.card.events"),ledger)];
}
/* Usage & cost */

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
    [1e3, "K"]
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
function usageDimText(d) {
  if (!d || d.completeness === "unavailable") return t("usage.dim.unavailable");
  const val = formatTokenCount(d.known_sum);
  if (d.completeness === "partial") return t("usage.dim.partial", {sum: val, count: d.unknown_count});
  return val;
}
function usageQtyText(q) {
  return q && q.available ? formatTokenCount(q.value) : "unavailable";
}
function formatUsdAmount(microunits) {
  if (typeof microunits !== "number" || !Number.isFinite(microunits)) return "0.00";
  const sign = microunits < 0 ? "-" : "";
  const abs = Math.abs(Math.round(microunits));
  const cents = Math.floor((abs + 5000) / 10000);
  const dollars = Math.floor(cents / 100);
  const rem = String(cents % 100).padStart(2, "0");
  return sign + dollars + "." + rem;
}
function usageCostText(totals) {
  const by = (totals && totals.cost_by_currency) || {};
  const keys = Object.keys(by).sort().filter(k => {
    const c = by[k];
    return c && typeof c.known_sum === "number" && Number.isFinite(c.known_sum);
  });
  if (keys.length) {
    const base = keys.map(k => {
      const c = by[k];
      return k + " " + c.known_sum + (c.completeness === "partial" ? t("usage.cost.partialSuffix") : "");
    }).join(" · ");
    const costDim = totals && totals.dimensions && totals.dimensions.cost_microunits;
    const dimKnown = costDim && typeof costDim.known_count === "number" ? costDim.known_count : 0;
    const dimUnknown = costDim && typeof costDim.unknown_count === "number" ? costDim.unknown_count : 0;
    const dimTotal = dimKnown + dimUnknown;
    if (dimUnknown > 0 && dimTotal > 0) {
      const cov = totals && totals.estimated_cost_coverage;
      const more = cov && typeof cov.priced_count === "number" && cov.priced_count > 0
        ? t("usage.cost.moreEstimable", {count: cov.priced_count})
        : "";
      return base + t("usage.cost.partialReported", {known: dimKnown, total: dimTotal, more});
    }
    return base;
  }
  const estBy = (totals && totals.estimated_cost_by_currency) || {};
  const estKeys = Object.keys(estBy).sort().filter(k => {
    const c = estBy[k];
    return c && typeof c.known_sum === "number" && Number.isFinite(c.known_sum);
  });
  if (estKeys.length) {
    const parts = estKeys.map(k => {
      const c = estBy[k];
      const amount = c.known_sum;
      const versions = Array.isArray(c.price_versions) ? c.price_versions.filter(Boolean) : [];
      const verText = versions.length ? " · " + versions.join(", ") : "";
      if (k === "USD") {
        return "USD ~$" + formatUsdAmount(amount) + " (" + amount + " microunits" + verText + ")";
      }
      return k + " ~" + amount + " microunits" + verText;
    });
    const cov = (totals && totals.estimated_cost_coverage) || null;
    if (cov && cov.status === "partial") {
      const priced = typeof cov.priced_count === "number" ? cov.priced_count : 0;
      const unknown = typeof cov.unknown_count === "number" ? cov.unknown_count : 0;
      const excluded = typeof cov.excluded_count === "number" ? cov.excluded_count : 0;
      const total = priced + unknown + excluded;
      const extraBits = [];
      if (unknown > 0) extraBits.push(t("usage.cost.unknownCount", {count: unknown}));
      if (excluded > 0) extraBits.push(t("usage.cost.excludedCount", {count: excluded}));
      const sep = t("common.listSep");
      const extra = extraBits.length ? sep + extraBits.join(sep) : "";
      return parts.join(" · ") + t("usage.cost.partialEstimate", {priced, total, extra});
    }
    return parts.join(" · ") + t("usage.cost.estimatedSuffix");
  }
  return t("usage.cost.unavailable");
}
function usageGroupTable(bucket) {
  const keys = Object.keys(bucket || {}).sort();
  if (!keys.length) return el("p", t("usage.group.empty"), "empty");
  return table([t("usage.group.col.group"), t("usage.group.col.records"), t("usage.group.col.input"),
    t("usage.group.col.output"), t("usage.group.col.total"), t("usage.group.col.cost")],
    keys.map(k => {
      const item = bucket[k];
      return [el("code", k), String(item.record_count),
        usageDimText(item.dimensions.input_tokens), usageDimText(item.dimensions.output_tokens),
        usageDimText(item.dimensions.total_tokens), usageCostText(item)];
    }));
}
function usageExactVal(v) {
  return v == null ? t("usage.dim.unavailable") : formatTokenCount(v);
}
function usageDataQualityCard(dq, estimates) {
  if (!dq) return card(t("usage.dq.title"), el("p", t("usage.dq.empty"), "empty"));
  const c = dq.counts || {};
  const et = dq.exact_only_tokens || {};
  const ub = dq.unavailable_breakdown || {};
  const byReason = ub.by_reason || {};
  const reasonKeys = Object.keys(byReason).sort();
  const ec = estimates && estimates.exact_cloud_cost;

  const exactTokensText = et.records > 0
    ? t("usage.dq.exactTokens", {input: usageExactVal(et.input_tokens),
        output: usageExactVal(et.output_tokens), cache: usageExactVal(et.cache_tokens),
        total: usageExactVal(et.total_tokens), records: et.records})
    : t("usage.dq.exactTokensEmpty");

  let exactCloudCostText = t("usage.dq.exactCloudEmpty");
  if (ec && ec.cost_microunits != null) {
    const unit = ec.currency === "USD"
      ? " (≈ $" + formatUsdAmount(ec.cost_microunits) + " USD)"
      : ec.currency ? " (" + ec.currency + ")" : "";
    const excl = ec.excluded_unavailable_cloud_records
      ? t("usage.dq.exactCloudExcl", {count: ec.excluded_unavailable_cloud_records}) : "";
    exactCloudCostText = t("usage.dq.exactCloudValue", {amount: ec.cost_microunits, unit: unit,
      records: ec.exact_cloud_records, excl: excl});
  }

  const reasonText = reasonKeys.length
    ? reasonKeys.map(k => k + ": " + byReason[k]).join(" · ")
    : t("usage.dq.noMissingReasons");

  const body = el("div", null, "block");
  body.append(
    el("p", t("usage.dq.desc"), "muted"),
    fields([
      [t("usage.dq.field.categories"),
        t("usage.dq.field.categoriesVal", {exact: c.exact ?? 0, estimated: c.estimated ?? 0,
          missing: ub.missing_model_usage ?? 0, nonModel: ub.non_model_command ?? 0})],
      [t("usage.dq.field.exactTokens"), exactTokensText],
      [t("usage.dq.field.exactCloud"), exactCloudCostText],
      [t("usage.dq.field.missingReasons"), reasonText]
    ])
  );
  return card(t("usage.dq.title"), body);
}
function usageRowsTable(items) {
  const rows = (items || []).map(r => {
    const q = r.quantities || {};
    const detailCell = r.non_model
      ? el("span", t("usage.rows.nonModelTag"), "tag muted")
      : r.unavailable_reason
        ? el("span", r.unavailable_reason, "tag warn")
        : r.precision === "unavailable"
          ? el("span", t("usage.rows.unavailableNoReason"), "muted")
          : el("span", r.precision === "exact" ? t("usage.rows.exactSource") : t("usage.rows.estimatedDerived"), "muted");
    return [
      el("span", r.role || "—", "tag muted"),
      el("code", r.non_model ? t("usage.rows.nonModelHarness") : (r.harness || t("common.unreported"))),
      el("code", r.non_model ? (r.source || "non-model") : (r.model || t("common.unreported"))),
      el("span", r.locality_label || t("common.unreported"),
        "tag " + (r.locality === "local" ? "locality-local" : r.locality === "cloud" ? "locality-cloud" : "muted")),
      el("span", r.precision || "—", "tag " + (r.precision === "exact" ? "ok" : r.precision === "estimated" ? "warn" : "bad")),
      detailCell,
      usageQtyText(q.input_tokens), usageQtyText(q.output_tokens), usageQtyText(q.total_tokens),
      (function () {
        if (q.cost_microunits && q.cost_microunits.available) {
          return q.cost_microunits.value + " [" + (r.currency_label || "—") + "]";
        }
        const ec = r.estimated_cost;
        if (ec && ec.status === "estimated" && typeof ec.cost_microunits === "number" && Number.isFinite(ec.cost_microunits)) {
          const amount = ec.cost_microunits;
          const verText = ec.price_version ? " · " + ec.price_version : "";
          if (ec.currency === "USD") {
            return "USD ~$" + formatUsdAmount(amount) + " (" + amount + " microunits" + verText + ")" + t("usage.cost.estimatedSuffix");
          }
          return (ec.currency || "—") + " ~" + amount + " microunits" + verText + t("usage.cost.estimatedSuffix");
        }
        return "unavailable";
      })(),
      el("span", r.attempt_outcome || "unknown", "tag muted")
    ];
  });
  return table([t("usage.rows.col.role"), t("usage.rows.col.harness"), t("usage.rows.col.model"),
    t("usage.rows.col.locality"), t("usage.rows.col.precision"), t("usage.rows.col.detail"),
    t("usage.rows.col.input"), t("usage.rows.col.output"), t("usage.rows.col.total"),
    t("usage.rows.col.cost"), t("usage.rows.col.outcome")], rows);
}
function usageMicrounitsText(amount, currency) {
  const unit = currency === "USD"
    ? " (≈ $" + formatUsdAmount(amount) + " USD)"
    : currency ? " (" + currency + ")" : "";
  return String(amount) + " microunits" + unit;
}
function usageSavingsPanel(s, estimates) {
  if (!s) return card(t("usage.savings.title"), el("p", t("usage.savings.empty"), "empty"));
  const es = estimates && estimates.exact_savings;
  const strictCost = s.avoided_cloud_cost_microunits;
  const strictCloud = s.estimated_cloud_cost_microunits;
  const strictRatio = s.estimated_saved_ratio;

  let cost = null;
  let costMode = "none";
  if (strictCost != null) {
    cost = strictCost;
    costMode = "strict";
  } else if (es && es.avoided_cloud_cost_microunits != null) {
    cost = es.avoided_cloud_cost_microunits;
    costMode = "exact";
  } else if (es && es.known_avoided_cloud_cost_microunits != null) {
    cost = es.known_avoided_cloud_cost_microunits;
    costMode = "partial";
  }

  let cloudCost = null;
  let cloudMode = "none";
  if (strictCloud != null) {
    cloudCost = strictCloud;
    cloudMode = "strict";
  } else if (es && es.estimated_cloud_cost_microunits != null) {
    cloudCost = es.estimated_cloud_cost_microunits;
    cloudMode = "exact";
  } else if (es && es.known_estimated_cloud_cost_microunits != null) {
    cloudCost = es.known_estimated_cloud_cost_microunits;
    cloudMode = "partial";
  }

  let ratio = null;
  let ratioMode = "none";
  if (strictRatio != null) {
    ratio = strictRatio;
    ratioMode = "strict";
  } else if (es && es.estimated_saved_ratio != null) {
    ratio = es.estimated_saved_ratio;
    ratioMode = "exact";
  } else if (es && es.known_estimated_saved_ratio != null) {
    ratio = es.known_estimated_saved_ratio;
    ratioMode = "partial";
  }

  const hasPartialMode = costMode === "partial" || cloudMode === "partial" || ratioMode === "partial";
  const hasExactMode = costMode === "exact" || cloudMode === "exact" || ratioMode === "exact";

  let currency = s.currency;
  if (costMode === "strict" || cloudMode === "strict") {
    currency = s.currency;
  } else if (hasPartialMode) {
    currency = (es && (es.known_currency || es.currency)) || s.currency;
  } else if (hasExactMode) {
    currency = (es && es.currency) || s.currency;
  }

  const hasLocal = Boolean(s.local_tokens && s.local_tokens.known_count > 0);
  const hasCloud = Boolean(s.cloud_tokens && s.cloud_tokens.known_count > 0);
  const localSum = hasLocal ? s.local_tokens.known_sum : 0;
  const cloudSum = hasCloud ? s.cloud_tokens.known_sum : 0;
  const totalSplit = localSum + cloudSum;
  const localPct = totalSplit > 0 ? Math.round((localSum / totalSplit) * 100) : 0;
  const cloudPct = totalSplit > 0 ? Math.max(0, 100 - localPct) : 0;
  const localText = hasLocal ? formatTokenCount(localSum) : "0";
  const cloudText = hasCloud ? formatTokenCount(cloudSum) : "0";
  const allCloudCost = (cost != null && cloudCost != null) ? (cost + cloudCost) : null;

  const hasAnyData = hasLocal || hasCloud || cost != null || cloudCost != null || ratio != null;
  if (!hasAnyData) {
    return card(t("usage.savings.title"), el("p", t("usage.savings.empty"), "muted"));
  }

  let headerBadge;
  if (ratio != null) {
    headerBadge = ratioMode === "partial"
      ? el("span", t("usage.savings.badgeSavedPartial", {pct: (ratio * 100).toFixed(1) + "%"}), "tag warn")
      : el("span", t("usage.savings.badgeSaved", {pct: (ratio * 100).toFixed(1) + "%"}), "tag ok");
  } else if (hasLocal && totalSplit > 0) {
    headerBadge = el("span", t("usage.savings.badgeLocal", {pct: localPct}), "tag ok");
  } else {
    headerBadge = el("span", t("usage.savings.badgeNoLocal"), "tag idle");
  }

  const body = el("div", null, "usage-savings-body");
  const kpiGrid = el("div", null, "usage-savings-grid");

  // KPI 1: Savings Ratio (or Local Token Share when monetary ratio unavailable)
  const ratioBox = el("div", null, "usage-savings-kpi" + (ratio != null || hasLocal ? " is-highlight" : ""));
  const ratioLabel = ratio != null
    ? (ratioMode === "partial"
      ? t("usage.savings.ratioPartial")
      : ratioMode === "exact"
        ? t("usage.savings.ratioExactOnly")
        : t("usage.savings.ratio"))
    : (hasLocal ? t("usage.savings.tokenShareLabel") : t("usage.savings.ratio"));
  const ratioValueText = ratio != null
    ? (ratio * 100).toFixed(1) + "%"
    : (hasLocal && totalSplit > 0 ? localPct + "%" : "—");
  const ratioSubText = allCloudCost != null
    ? t("usage.savings.allCloudSub", {amount: formatShortCurrency(allCloudCost, currency || "USD", "")})
    : (totalSplit > 0
      ? t("usage.savings.tokenShareSub", {total: formatTokenCount(totalSplit)})
      : t("usage.savings.noLocalSub"));
  ratioBox.append(
    el("span", ratioLabel, "usage-savings-label"),
    el("strong", ratioValueText, "usage-savings-val savings-ratio"),
    el("small", ratioSubText, "usage-savings-sub")
  );

  // KPI 2: Avoided Cloud Cost (Local)
  const avoidedBox = el("div", null, "usage-savings-kpi");
  const avoidedVal = el(
    "strong",
    cost != null ? formatShortCurrency(cost, currency || "USD", "≈ ") : "—",
    "usage-savings-val is-local"
  );
  if (cost != null) avoidedVal.setAttribute("title", usageMicrounitsText(cost, currency));
  const avoidedLabel = costMode === "partial"
    ? t("usage.savings.avoidedPartial")
    : costMode === "exact"
      ? t("usage.savings.avoidedExactOnly")
      : t("usage.savings.avoided");
  avoidedBox.append(
    el("span", avoidedLabel, "usage-savings-label"),
    avoidedVal,
    el("small",
      hasLocal
        ? t("usage.savings.localShareSub", {tokens: localText, pct: localPct})
        : t("usage.savings.noLocalSub"),
      "usage-savings-sub")
  );

  // KPI 3: Estimated Cloud Cost
  const cloudBox = el("div", null, "usage-savings-kpi");
  const cloudVal = el(
    "strong",
    cloudCost != null ? formatShortCurrency(cloudCost, currency || "USD", "≈ ") : "—",
    "usage-savings-val is-cloud"
  );
  if (cloudCost != null) cloudVal.setAttribute("title", usageMicrounitsText(cloudCost, currency));
  const cloudLabel = cloudMode === "partial"
    ? t("usage.savings.cloudPartial")
    : cloudMode === "exact"
      ? t("usage.savings.cloudExactOnly")
      : t("usage.savings.cloud");
  cloudBox.append(
    el("span", cloudLabel, "usage-savings-label"),
    cloudVal,
    el("small",
      t("usage.savings.cloudShareSub", {tokens: cloudText, pct: cloudPct}),
      "usage-savings-sub")
  );

  kpiGrid.append(ratioBox, avoidedBox, cloudBox);
  body.append(kpiGrid);

  // Proportional local vs cloud visual bar
  if (totalSplit > 0) {
    const splitWrap = el("div", null, "usage-savings-split");
    const bar = el("div", null, "overview-locality-bar");
    const localSeg = el("div", "", "overview-locality-seg is-local");
    localSeg.style.width = localPct + "%";
    const cloudSeg = el("div", "", "overview-locality-seg is-cloud");
    cloudSeg.style.width = cloudPct + "%";
    bar.append(localSeg, cloudSeg);

    const caption = el("div", null, "overview-locality-caption");
    const itemsLeft = el("div", null, "overview-locality-items");
    itemsLeft.append(
      el("span", t("usage.savings.localBar", {tokens: localText, pct: localPct}), "overview-locality-item is-local"),
      el("span", t("usage.savings.cloudBar", {tokens: cloudText, pct: cloudPct}), "overview-locality-item is-cloud")
    );
    caption.append(
      itemsLeft,
      el("span", t("usage.savings.totalBar", {tokens: formatTokenCount(totalSplit)}), "muted")
    );
    splitWrap.append(bar, caption);
    body.append(splitWrap);
  }

  if (hasPartialMode && es) {
    const localCov = (es.coverage && es.coverage.local) || {};
    const cloudCov = (es.coverage && es.coverage.cloud) || {};
    const localPriced = typeof localCov.priced_records === "number" ? localCov.priced_records : 0;
    const localTotal = typeof localCov.exact_records === "number" ? localCov.exact_records : (es.exact_local_records || 0);
    const cloudPriced = typeof cloudCov.priced_records === "number" ? cloudCov.priced_records : 0;
    const cloudTotal = typeof cloudCov.exact_records === "number" ? cloudCov.exact_records : (es.exact_cloud_records || 0);
    const missingModels = [];
    for (const m of (Array.isArray(es.unpriced_local_models) ? es.unpriced_local_models : [])) {
      if (m && !missingModels.includes(m)) missingModels.push(m);
    }
    for (const m of (Array.isArray(es.unpriced_cloud_models) ? es.unpriced_cloud_models : [])) {
      if (m && !missingModels.includes(m)) missingModels.push(m);
    }
    const note = missingModels.length > 0
      ? t("usage.savings.notePartialModels", {
          localPriced,
          localTotal,
          cloudPriced,
          cloudTotal,
          models: missingModels.join(", ")
        })
      : t("usage.savings.notePartial", {
          localPriced,
          localTotal,
          cloudPriced,
          cloudTotal
        });
    body.append(el("p", note, "muted usage-savings-note"));
  } else if (hasExactMode && es) {
    const excl = es.excluded_unavailable_records || 0;
    const note = excl > 0
      ? t("usage.savings.noteExcl", {local: es.exact_local_records || 0,
          cloud: es.exact_cloud_records || 0, excl: excl})
      : t("usage.savings.noteNoExcl");
    body.append(el("p", note, "muted usage-savings-note"));
  }

  return card(t("usage.savings.title"), body, headerBadge);
}
function usageView() {
  const u = data.usage;
  if (!u) return [card(pageTitle("usage"), el("p", t("usage.view.unavailable"), "empty"))];
  const totals = u.totals || {};
  const bd = u.breakdown || {};
  const metrics = el("div", null, "metrics");
  for (const [name, value, info] of [
    [t("usage.metric.records"), u.record_count, t("usage.metric.recordsInfo")],
    ["exact", totals.exact_count, t("usage.metric.exactInfo")],
    ["estimated", totals.estimated_count, t("usage.metric.estimatedInfo")],
    ["unavailable", totals.unavailable_count, t("usage.metric.unavailableInfo")]
  ]) {
    const m = el("div", null, "metric");
    m.append(el("span", name), el("strong", value), el("small", info));
    metrics.append(m);
  }
  const overall = el("p", t("usage.overall.prefix", {label: totals.total_label || t("common.unreported")}) +
    (u.corrupt_records ? t("usage.overall.corrupt", {count: u.corrupt_records}) : ""), "muted");
  const costSummary = el("p", t("usage.overall.costSummary", {cost: usageCostText(totals)}), "muted");
  const savingsCard = usageSavingsPanel(u.savings, u.estimates);
  const pageLimit = u.limit || 200;
  const totalRows = typeof u.total === "number" ? u.total : (u.record_count || 0);
  const pageOffset = typeof u.offset === "number" ? u.offset : usageOffset;
  const items = u.items || [];
  const rangeText = items.length
    ? t("usage.page.range", {start: pageOffset + 1, end: pageOffset + items.length, total: totalRows})
    : t("usage.page.empty", {total: totalRows});
  const prevBtn = button(t("usage.page.prev"), () => {
    usageOffset = Math.max(0, pageOffset - pageLimit);
    refresh();
  }, "ghost");
  prevBtn.disabled = pageOffset <= 0;
  const nextBtn = button(t("usage.page.next"), () => {
    usageOffset = pageOffset + pageLimit;
    refresh();
  }, "ghost");
  nextBtn.disabled = !u.has_more;
  const pager = el("div", null, "row");
  pager.append(prevBtn, el("span", rangeText, "muted"), nextBtn);
  const detailsBody = el("div", null, "block");
  detailsBody.append(usageRowsTable(u.items), pager);
  return [metrics, overall, costSummary,
    savingsCard,
    card(t("usage.card.byHarness"), usageGroupTable(bd.by_harness)),
    card(t("usage.card.byModel"), usageGroupTable(bd.by_model)),
    card(t("usage.card.byHarnessModel"), usageGroupTable(bd.by_harness_model)),
    card(t("usage.card.details") + (u.has_more || pageOffset > 0 ? t("usage.card.detailsMore") : ""),
      detailsBody)];
}
const MAX_RATE_MICROUNITS = 1000000000000n;
const USD_DECIMAL_RE = /^\d+(?:\.\d{1,6})?$/;

function formatUsdInput(microunits) {
  if (microunits === null || microunits === undefined) return "";
  if (typeof microunits !== "number" || !Number.isInteger(microunits) || microunits < 0) {
    return "";
  }
  const whole = Math.floor(microunits / 1000000);
  const frac = String(microunits % 1000000).padStart(6, "0").replace(/0+$/, "");
  return frac ? whole + "." + frac : String(whole);
}
function formatUsdRate(microunits) {
  if (microunits === null || microunits === undefined) return "unavailable";
  if (typeof microunits !== "number" || !Number.isInteger(microunits) || microunits < 0) {
    return "unavailable";
  }
  return "$" + formatUsdInput(microunits);
}
function parseUsdRate(raw) {
  const text = raw === null || raw === undefined ? "" : String(raw).trim();
  if (text === "") return {ok: true, value: null};
  if (!USD_DECIMAL_RE.test(text)) {
    return {ok: false, error: "invalid"};
  }
  const parts = text.split(".");
  const whole = BigInt(parts[0]);
  const frac = BigInt((parts[1] || "").padEnd(6, "0"));
  const microunits = whole * 1000000n + frac;
  if (microunits > MAX_RATE_MICROUNITS) {
    return {ok: false, error: "overflow"};
  }
  return {ok: true, value: Number(microunits)};
}
async function loadModelPrices() {
  if (!project || !sessionStorage.getItem("tc.token")) return;
  const ticket = ++modelPricesTicket;
  modelPricesLoading = true;
  modelPricesError = "";
  if (view === "prices" || (view === "config" && configTab === "prices")) paint();
  try {
    const res = await api("/projects/" + enc(project) + "/model-prices?limit=200");
    if (ticket !== modelPricesTicket) return;
    modelPrices = res;
    modelPricesError = "";
  } catch (err) {
    if (ticket !== modelPricesTicket) return;
    modelPricesError = err.message;
  } finally {
    if (ticket === modelPricesTicket) {
      modelPricesLoading = false;
      if (view === "prices" || (view === "config" && configTab === "prices")) paint();
    }
  }
}
function clearProbeExpiryTimer() {
  if (probeExpiryTimer) {
    clearTimeout(probeExpiryTimer);
    probeExpiryTimer = null;
  }
}
function scheduleProbeExpiryReload() {
  clearProbeExpiryTimer();
  const items = (catalogState.data && Array.isArray(catalogState.data.items)) ? catalogState.data.items : [];
  let minTtl = null;
  items.forEach(item => {
    if (item.probe_status === "healthy" && typeof item.ttl_remaining_s === "number" && item.ttl_remaining_s >= 0) {
      minTtl = minTtl === null ? item.ttl_remaining_s : Math.min(minTtl, item.ttl_remaining_s);
    }
  });
  if (minTtl !== null && view === "config" && configTab === "models") {
    probeExpiryTimer = setTimeout(() => {
      probeExpiryTimer = null;
      if (view === "config" && configTab === "models") loadModelCatalog();
    }, Math.min(Math.max(1, minTtl + 1), 3600) * 1000);
  }
}
async function loadModelCatalog() {
  if (!project || !sessionStorage.getItem("tc.token")) return;
  const targetProject = project;
  const ticket = ++catalogState.requestTicket;
  catalogState.projectId = targetProject;
  catalogState.loading = true;
  catalogState.error = "";
  catalogState.errorStatus = null;
  if (view === "config") paint();
  try {
    const res = await api("/projects/" + enc(targetProject) + "/model-catalog");
    if (ticket !== catalogState.requestTicket || project !== targetProject) return;
    catalogState.data = res;
    catalogState.revision = res.revision || "";
    catalogState.writable = res.writable === true;
    catalogState.status = res.status || "absent";
    catalogState.error = "";
    catalogState.errorStatus = null;
    scheduleProbeExpiryReload();
  } catch (err) {
    if (ticket !== catalogState.requestTicket || project !== targetProject) return;
    catalogState.error = err.message;
    catalogState.errorStatus = err.status || null;
    catalogState.writable = false;
  } finally {
    if (ticket === catalogState.requestTicket && project === targetProject) {
      catalogState.loading = false;
      if (view === "config") paint();
    }
  }
}
async function loadRolePresets() {
  if (!project || !sessionStorage.getItem("tc.token")) return;
  const targetProject = project;
  const ticket = ++presetsState.requestTicket;
  presetsState.projectId = targetProject;
  presetsState.loading = true;
  presetsState.error = "";
  presetsState.errorStatus = null;
  if (view === "config") paint();
  try {
    const res = await api("/projects/" + enc(targetProject) + "/role-presets");
    if (ticket !== presetsState.requestTicket || project !== targetProject) return;
    presetsState.data = res;
    presetsState.revision = res.revision || "";
    presetsState.writable = res.writable === true;
    presetsState.status = res.status || "absent";
    presetsState.error = "";
    presetsState.errorStatus = null;
  } catch (err) {
    if (ticket !== presetsState.requestTicket || project !== targetProject) return;
    presetsState.error = err.message;
    presetsState.errorStatus = err.status || null;
    presetsState.writable = false;
  } finally {
    if (ticket === presetsState.requestTicket && project === targetProject) {
      presetsState.loading = false;
      if (view === "config") paint();
    }
  }
}
async function submitCatalogAction(payload) {
  if (!catalogState.writable) throw new Error(t("config.readonlyBanner"));
  const serialized = JSON.stringify(payload);
  if (serialized !== catalogState.pendingPayloadHash || !catalogState.pendingIdempotencyKey) {
    catalogState.pendingPayloadHash = serialized;
    catalogState.pendingIdempotencyKey = crypto.randomUUID();
  }
  const res = await writeApi(
    "/projects/" + enc(project) + "/model-catalog",
    payload,
    catalogState.pendingIdempotencyKey
  );
  catalogState.pendingPayloadHash = "";
  catalogState.pendingIdempotencyKey = "";
  await loadModelCatalog();
  showToast(t("toast.catalogSaved"), "ok");
  return res;
}
async function submitPresetAction(payload) {
  if (!presetsState.writable) throw new Error(t("config.readonlyBanner"));
  const serialized = JSON.stringify(payload);
  if (serialized !== presetsState.pendingPayloadHash || !presetsState.pendingIdempotencyKey) {
    presetsState.pendingPayloadHash = serialized;
    presetsState.pendingIdempotencyKey = crypto.randomUUID();
  }
  const res = await writeApi(
    "/projects/" + enc(project) + "/role-presets",
    payload,
    presetsState.pendingIdempotencyKey
  );
  presetsState.pendingPayloadHash = "";
  presetsState.pendingIdempotencyKey = "";
  await loadRolePresets();
  showToast(payload.action === "clear_role" ? t("toast.presetReset") : t("toast.presetSaved"), "ok");
  return res;
}
function priceSourceTag(source) {
  if (source === "project_override") return el("span", t("prices.source.override"), "tag ok");
  if (source === "registered") return el("span", t("prices.source.registered"), "tag warn");
  if (source === "default") return el("span", t("prices.source.default"), "tag muted");
  return el("span", t("prices.source.unavailable"), "tag bad");
}
function modelPriceEditorCard(item, revision) {
  const form = el("form");
  const draft = priceDraft || {
    input: formatUsdInput(item.rates_effective?.input),
    output: formatUsdInput(item.rates_effective?.output),
    cache: formatUsdInput(item.rates_effective?.cache)
  };
  const def = item.rates_default || {};
  const inp = el("input"); inp.type = "text"; inp.setAttribute("inputmode", "decimal");
  inp.placeholder = t("prices.editor.placeholder"); inp.value = draft.input;
  const out = el("input"); out.type = "text"; out.setAttribute("inputmode", "decimal");
  out.placeholder = t("prices.editor.placeholder"); out.value = draft.output;
  const cache = el("input"); cache.type = "text"; cache.setAttribute("inputmode", "decimal");
  cache.placeholder = t("prices.editor.placeholder"); cache.value = draft.cache;
  const syncDraft = () => { priceDraft = {input: inp.value, output: out.value, cache: cache.value}; };
  inp.oninput = syncDraft; out.oninput = syncDraft; cache.oninput = syncDraft;

  const addField = (labelText, node) => { const l = el("label", labelText); l.append(node); form.append(l); };
  if (item.aliases && item.aliases.length) {
    form.append(el("p", t("prices.editor.aliases", {aliases: item.aliases.join(", ")}), "muted"));
  }
  form.append(el("p", t("prices.editor.defaultSummary", {
    input: formatUsdRate(def.input),
    output: formatUsdRate(def.output),
    cache: formatUsdRate(def.cache)
  }), "muted"));
  addField(t("prices.col.input"), inp);
  addField(t("prices.col.output"), out);
  addField(t("prices.col.cache"), cache);

  const submit = el("button", t("prices.action.save"));
  const cancel = button(t("prices.action.cancel"), () => {
    editingPriceModel = null; priceDraft = null; priceActionError = ""; priceConflict = false; paint();
  }, "ghost");
  const controls = el("div", null, "row");
  controls.append(submit, cancel);
  if (priceConflict) {
    controls.append(button(t("prices.reload"), () => {
      priceConflict = false; priceActionError = ""; loadModelPrices();
    }, "ghost"));
  }
  const msg = el("p", priceActionError, priceActionError ? "bad" : "muted");
  form.append(controls, msg);

  let prevBody = "";
  let reqKey = "";
  form.onsubmit = async ev => {
    ev.preventDefault();
    syncDraft();
    const pIn = parseUsdRate(inp.value);
    const pOut = parseUsdRate(out.value);
    const pCache = parseUsdRate(cache.value);
    if (!pIn.ok || !pOut.ok || !pCache.ok) {
      priceActionError = t("prices.editor.invalidRate");
      priceConflict = false;
      msg.className = "bad";
      msg.textContent = priceActionError;
      return;
    }
    if (pIn.value === null && pOut.value === null && pCache.value === null) {
      priceActionError = t("prices.editor.allEmpty");
      priceConflict = false;
      msg.className = "bad";
      msg.textContent = priceActionError;
      return;
    }
    const payload = {
      action: "set",
      model: item.model,
      expected_revision: revision,
      rates: {input: pIn.value, output: pOut.value, cache: pCache.value}
    };
    const serialized = JSON.stringify(payload);
    if (serialized !== prevBody) { reqKey = crypto.randomUUID(); prevBody = serialized; }
    submit.disabled = true;
    msg.className = "muted";
    msg.textContent = t("prices.editor.saving");
    try {
      await writeApi("/projects/" + enc(project) + "/model-prices", payload, reqKey);
      editingPriceModel = null;
      priceDraft = null;
      priceActionError = "";
      priceConflict = false;
      await loadModelPrices();
      refresh();
      showToast(t("toast.priceSaved"), "ok");
    } catch (err) {
      priceConflict = err.status === 409;
      priceActionError = priceConflict
        ? t("prices.editor.conflict", {message: err.rawMessage || err.message})
        : err.message;
      msg.className = "bad";
      msg.textContent = priceActionError;
      submit.disabled = false;
      if (priceConflict) paint();
    }
  };
  return card(t("prices.editor.title", {model: item.display_model}), form);
}
function modelPricesView(opts) {
  const withHeader = nodes => (
    !(opts && opts.skipTabs) && window.teamConfigCenter
      ? [window.teamConfigCenter.renderTabsHeader({
          el, translate: t, activeTab: "prices", onSelectTab: selectConfigTab
        }), ...nodes]
      : nodes
  );
  const intro = el("p", t("prices.desc"), "muted");
  const reloadBtn = button(t("prices.reload"), () => loadModelPrices(), "ghost");
  if (modelPricesLoading && !modelPrices) {
    return withHeader([card(t("prices.card.title"), el("p", t("prices.loading"), "muted"), reloadBtn)]);
  }
  if (modelPricesError && !modelPrices) {
    const body = el("div", null, "block");
    body.append(intro, el("p", modelPricesError, "bad"));
    return withHeader([card(t("prices.card.title"), body, reloadBtn)]);
  }
  if (!modelPrices) {
    return withHeader([card(t("prices.card.title"), el("p", t("prices.loading"), "muted"), reloadBtn)]);
  }
  if (modelPrices.pricing_status !== "available") {
    const body = el("div", null, "block");
    body.append(
      intro,
      el("p", t("prices.unavailable", {
        code: modelPrices.error_code || "PRICE_SOURCE_INVALID",
        message: modelPrices.error_message || ""
      }), "bad")
    );
    return withHeader([card(t("prices.card.title"), body, reloadBtn)]);
  }

  const items = modelPrices.items || [];
  const pricesWritable = modelPrices.writable !== false;
  const cards = [];
  if (!pricesWritable) {
    cards.push(el("p", t("config.readonlyBanner"), "config-banner warn"));
  }
  if (editingPriceModel && pricesWritable) {
    const target = items.find(x => x.model === editingPriceModel);
    if (target && target.editable) {
      cards.push(modelPriceEditorCard(target, modelPrices.revision));
    }
  }

  const rows = items.map(item => {
    const eff = item.rates_effective || {};
    const def = item.rates_default || null;
    const modelCell = el("div", null, "block");
    const titleRow = el("div", null, "row");
    titleRow.append(el("code", item.display_model));
    if (item.used) titleRow.append(el("span", t("prices.badge.used"), "tag ok"));
    modelCell.append(titleRow);
    if (item.aliases && item.aliases.length) {
      modelCell.append(el("small", item.aliases.join(", "), "muted"));
    }

    const rateCell = field => {
      const box = el("div", null, "block");
      const valText = formatUsdRate(eff[field]);
      box.append(el("span", valText, valText === "unavailable" ? "muted" : ""));
      if (item.source === "project_override" && def) {
        box.append(el("small", t("prices.defaultNote", {value: formatUsdRate(def[field])}), "muted"));
      }
      return box;
    };

    const sourceBox = el("div", null, "block");
    sourceBox.append(priceSourceTag(item.source));
    if (item.price_version) sourceBox.append(el("small", item.price_version, "muted"));
    if (!item.editable && item.reason) sourceBox.append(el("small", item.reason, "muted"));

    const actionBox = el("div", null, "row");
    const canEditRow = pricesWritable && Boolean(item.editable);
    const editBtn = button(t("prices.action.edit"), () => {
      if (!canEditRow) return;
      editingPriceModel = item.model;
      priceDraft = {
        input: formatUsdInput(eff.input),
        output: formatUsdInput(eff.output),
        cache: formatUsdInput(eff.cache)
      };
      priceActionError = "";
      priceConflict = false;
      paint();
    }, "ghost");
    editBtn.disabled = !canEditRow;
    const resetBtn = button(t("prices.action.reset"), async () => {
      if (!canEditRow || !item.can_reset_default) return;
      resetBtn.disabled = true;
      try {
        await writeApi("/projects/" + enc(project) + "/model-prices", {
          action: "reset_default",
          model: item.model,
          expected_revision: modelPrices.revision
        });
        if (editingPriceModel === item.model) { editingPriceModel = null; priceDraft = null; }
        priceActionError = "";
        priceConflict = false;
        await loadModelPrices();
        refresh();
        showToast(t("toast.priceReset"), "ok");
      } catch (err) {
        error(err.message);
        resetBtn.disabled = false;
      }
    }, "ghost");
    resetBtn.disabled = !canEditRow || !item.can_reset_default;
    actionBox.append(editBtn, resetBtn);
    if (!item.editable) actionBox.append(el("small", t("prices.readonlyHint"), "muted"));

    return [modelCell, rateCell("input"), rateCell("output"), rateCell("cache"), sourceBox, actionBox];
  });

  const body = el("div", null, "block");
  body.append(intro, table([
    t("prices.col.model"), t("prices.col.input"), t("prices.col.output"),
    t("prices.col.cache"), t("prices.col.source"), t("prices.col.actions")
  ], rows));
  cards.push(card(t("prices.card.title"), body, reloadBtn));
  return withHeader(cards);
}
function selectConfigTab(tabId) {
  if (tabId === "prices") {
    if (view === "prices") {
      loadModelPrices();
      paint();
      return;
    }
    configTab = "prices";
    clearProbeExpiryTimer();
    if (!modelPrices && !modelPricesLoading) loadModelPrices();
    paint();
    return;
  }
  configTab = tabId === "models" ? "models" : "members";
  if (view !== "config") {
    navigate("config", configTab);
    return;
  }
  if (configTab === "members") {
    if (!presetsState.data && !presetsState.loading) loadRolePresets();
    if (!catalogState.data && !catalogState.loading) loadModelCatalog();
  }
  if (configTab === "models") {
    if (!catalogState.data && !catalogState.loading) loadModelCatalog();
  }
  paint();
}
function configCenterView(activeTabOverride) {
  const activeTab = activeTabOverride || configTab;
  if (!window.teamConfigCenter) return modelPricesView();
  return window.teamConfigCenter.render({
    el, button, card, table, status, roleBadge, effortBadge, latestState,
    modal, closeModal, paint, translate: t,
    activeTab,
    onSelectTab: selectConfigTab,
    members: data ? data.members : [],
    onSelectMember: memberDetails,
    onReload: () => { refresh(); loadRolePresets(); },
    catalogState,
    presetsState,
    renderPrices: () => modelPricesView({skipTabs: true}),
    actions: {
      reloadCatalog: loadModelCatalog,
      reloadPresets: loadRolePresets,
      submitCatalog: submitCatalogAction,
      submitPreset: submitPresetAction
    }
  });
}
function paint() {
  if (!data) {
    if (emptyProjectsShown) $("main").replaceChildren(el("p",t("shell.noProjects"),"empty"));
    return;
  }
  const renderers={
    overview,
    agents:()=>[
      card(t("members.cardTitle"),membersPanel(data.members)),
      window.teamRelationships(data.members, {nodes: data.nodes}, t)
    ],
    milestones:plans,
    dependencies:dependenciesView,
    events:activity,
    usage:usageView,
    config:()=>configCenterView(configTab),
    prices:modelPricesView
  };
  $("main").replaceChildren(...renderers[view]());
}
function navigate(next, tabOverride) {
  view=next;
  if (next === "config") {
    configTab = tabOverride || "members";
  } else {
    clearProbeExpiryTimer();
  }
  $("page-title").textContent=pageTitle(next);
  document.querySelectorAll("#nav button").forEach(b=>{
    setNavButtonLabel(b, navLabel(b.dataset.view));
    b.setAttribute("aria-current",b.dataset.view===next?"page":"false");
  });
  if (next === "prices") loadModelPrices();
  if (next === "config") {
    if (configTab === "members") {
      if (!presetsState.data && !presetsState.loading) loadRolePresets();
      if (!catalogState.data && !catalogState.loading) loadModelCatalog();
    }
    if (configTab === "models" && !catalogState.data && !catalogState.loading) loadModelCatalog();
    if (configTab === "prices" && !modelPrices && !modelPricesLoading) loadModelPrices();
  }
  paint();
}
async function refresh() {
  if (!project || !sessionStorage.getItem("tc.token")) return;
  const ticket=++version;
  const path="/projects/"+enc(project);
  try {
    const snapshot=await api(path+"/snapshot");
    let [members,nodes,plan,events,wakes,usage]=await Promise.all([
      allPages(path+"/roster"),allPages(path+"/dependency-graph","nodes"),api(path+"/milestones"),
      api("/events?newest_first=true&limit=100&project_id="+enc(project)),allPages("/wakes?project_id="+enc(project)),
      api(path+"/usage?limit=200&offset="+usageOffset).catch(()=>null)
    ]);
    if (ticket!==version) return;
    const usageLimit = (usage && usage.limit) || 200;
    const usageTotal = usage ? (typeof usage.total === "number" ? usage.total : (usage.record_count || 0)) : 0;
    if (usage && usageTotal === 0 && usageOffset > 0) {
      usageOffset = 0;
    } else if (usage && usageTotal > 0 && usageOffset >= usageTotal) {
      const clamped = Math.floor((usageTotal - 1) / usageLimit) * usageLimit;
      if (clamped !== usageOffset) {
        usageOffset = clamped;
        const fallbackUsage = await api(path+"/usage?limit=200&offset="+usageOffset).catch(()=>null);
        if (ticket!==version) return;
        if (fallbackUsage) usage = fallbackUsage;
      }
    }
    data={
      snapshot,
      members,
      nodes,
      stages:Array.isArray(plan?.items)?plan.items:[],
      milestoneSummary:plan?.summary || null,
      unassignedTasks:Array.isArray(plan?.unassigned_tasks)?plan.unassigned_tasks:null,
      events:events.items,
      wakes,
      usage,
      tasks:new Map(nodes.map(item=>[item.id,item]))
    };
    emptyProjectsShown=false;
    if (view==="prices" && !modelPrices && !modelPricesLoading) loadModelPrices();
    if (view==="config") {
      if (configTab==="members") {
        if (!presetsState.data && !presetsState.loading) loadRolePresets();
        if (!catalogState.data && !catalogState.loading) loadModelCatalog();
      }
      if (configTab==="models" && !catalogState.data && !catalogState.loading) loadModelCatalog();
      if (configTab==="prices" && !modelPrices && !modelPricesLoading) loadModelPrices();
    }
    const editingInMain = $("main").contains(document.activeElement) && document.activeElement.matches("input,select,textarea");
    const hasConfigDraft = view === "config" && (
      (configTab === "models" && Boolean(catalogState.draft)) ||
      (configTab === "members" && Boolean(presetsState.draft && Object.keys(presetsState.draft).length > 0))
    );
    if (!editingInMain && !hasConfigDraft) paint();
    lastSyncedAt=new Date();
    renderSynced();
    error("");
    if (!stream) subscribe(snapshot.stream_cursor);
  } catch(err) {if(ticket===version) error(err.message,"sync");}
}
function scheduleRefresh() {
  if (!refreshTimer) refreshTimer=setTimeout(()=>{refreshTimer=null;refresh();},300);
}
function renderSignal() {
  const n=$("signal"); if (n) {
    n.textContent=t(signalKey);
    n.classList.toggle("online",signalLive);
  }
  const mode=$("sidebar-mode");
  if (mode) mode.classList.toggle("online",signalLive);
  const modeText=$("sidebar-mode-text");
  if (modeText) modeText.textContent=t(signalLive ? "shell.modeOnline" : "shell.modeOffline");
}
function renderSynced() {
  const n=$("synced"); if (!n) return;
  n.textContent=lastSyncedAt
    ? t("sync.lastSynced", {time: lastSyncedAt.toLocaleTimeString(lang === "en" ? "en-US" : "zh-CN", {hour12:false})})
    : "";
}
function signal(key,live) {
  signalKey=key; signalLive=live;
  renderSignal();
}
async function subscribe(after) {
  const ac=new AbortController();stream=ac;
  try {
    const r=await fetch("/api/v1/events/stream?after="+after,{signal:ac.signal,
      headers:{Authorization:"Bearer "+sessionStorage.getItem("tc.token")}});
    if (!r.ok) throw new Error(String(r.status));
    signal("signal.streamOnline",true);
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
      ac.abort();stream=null;signal("signal.streamReconnecting",false);setTimeout(scheduleRefresh,1500);
    }
  }
}
function reset() {
  version++; clearTimeout(refreshTimer);refreshTimer=null;clearProbeExpiryTimer();
  const previous=stream;stream=null;previous?.abort();
  const prevCatTicket = catalogState.requestTicket + 1;
  const prevPreTicket = presetsState.requestTicket + 1;
  catalogState = makeConfigResourceState(); catalogState.requestTicket = prevCatTicket;
  presetsState = makeConfigResourceState(); presetsState.requestTicket = prevPreTicket;
  data=null;filter="";memberQuery="";topologyState.selectedName=null;usageOffset=0;modelPrices=null;modelPricesError="";modelPricesLoading=false;modelPricesTicket++;editingPriceModel=null;priceDraft=null;priceActionError="";priceConflict=false;lastSyncedAt=null;emptyProjectsShown=false;$("main").replaceChildren();renderSynced();error("");
  signal("signal.waitingSync",false);closeModal({immediate: true});
}
async function connect() {
  reset();
  const ticket=version;
  $("project-select").replaceChildren();
  if (!sessionStorage.getItem("tc.token")) { $("connection").hidden=false;signal("signal.waitingConnect",false);return; }
  try {
    const projects=await allPages("/projects");
    if (version!==ticket) return;
    for(const p of projects) $("project-select").append(new Option(p.name,p.id));
    if (!projects.some(p=>p.id===project)) project=projects[0]?.id || "";
    $("project-select").value=project;
    updateBreadcrumb();
    $("connection").hidden=true;
    if(project) await refresh(); else {emptyProjectsShown=true;paint();}
  } catch(err){if(ticket===version){error(err.message);$("connection").hidden=false;}}
}
$("detail").close = () => closeModal();
$("close").onclick=()=>closeModal();
$("detail").addEventListener("cancel",e=>{
  e.preventDefault();
  closeModal();
});
$("detail").addEventListener("pointerdown",e=>{
  const dlg = $("detail");
  drawerPointerDownInside = (e.target !== dlg) || !isOutsideDialogBox(dlg, e);
});
$("detail").addEventListener("click",e=>{
  const dlg = $("detail");
  if (drawerPointerDownInside) {
    drawerPointerDownInside = false;
    return;
  }
  if (dlg.open && !drawerClosing && e.target === dlg && (e.clientX !== 0 || e.clientY !== 0) && isOutsideDialogBox(dlg, e)) {
    closeModal();
  }
});
$("detail").addEventListener("close",()=>{
  cancelPendingDrawerClose();
  drawerPointerDownInside = false;
  if (lastFocusedBeforeModal && typeof lastFocusedBeforeModal.focus === "function") {
    try { lastFocusedBeforeModal.focus(); } catch { /* ignore detached node */ }
  }
  lastFocusedBeforeModal = null;
});
$("nav").onclick=e=>{const page=e.target.closest("[data-view]")?.dataset.view;if(page) navigate(page);};
$("access").onclick=()=>{$("connection").hidden=!$("connection").hidden;};
$("login").onsubmit=async e=>{e.preventDefault();sessionStorage.setItem("tc.token",$("token").value.trim());$("token").value="";await connect();if(data) showToast(t("toast.connected"),"ok");};
$("forget").onclick=()=>{sessionStorage.removeItem("tc.token");connect();showToast(t("toast.tokenCleared"),"warn");};
$("project-select").onchange=e=>{reset();project=e.target.value;sessionStorage.setItem("tc.project",project);updateBreadcrumb();refresh();};
$("refresh").onclick=async ()=>{if(data){await refresh();showToast(t("toast.refreshed"),"ok");}else{await connect();}};
$("theme-toggle")?.addEventListener("click",()=>applyTheme(theme==="light"?"dark":"light"));
$("sidebar-toggle")?.addEventListener("click",()=>applySidebar(!sidebarCollapsed));
$("lang-switch").onclick=e=>{
  const b=e.target.closest("[data-lang]"); if(!b) return;
  const next=b.dataset.lang; if(next!=="zh" && next!=="en") return;
  saveLang(next); lang=next; applyStatic(); paint();
};
setInterval(async()=>{if(!document.hidden && !busy && data){busy=true;try{await refresh();}finally{busy=false;}}},15000);
applyStatic(); navigate("overview"); connect();
