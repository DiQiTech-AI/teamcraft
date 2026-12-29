# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式，版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

`0.3.0` 为当前正式发布版本（2026-12-29），由人类 release manager 授权创建注解 tag `v0.3.0` 与 GitHub Release；此前历史版本为 `0.2.0`（2026-11-30）与 `0.2.1`（2026-12-06）。本文件只记录仓库中已经存在的能力，不补写历史日期或未发生的发布记录。发布步骤见 [doc/RELEASING.md](doc/RELEASING.md)。

## [Unreleased]

## [0.3.0] - 2026-12-29

### Added

- `3c54fc5` 在 `README.md` 与 `README.zh-CN.md` 新增支持暗色/亮色主题自动切换的 Star History 历史曲线图。
- `2b51cd8` 在统一 Web 运行台顶栏新增 GitHub 仓库入口链接及对应测试覆盖。
- `1d430ad` 全面精简 `doc/TEAMCRAFT_BEST_PRACTICES.md`（289 行 → 122 行），新增完整对应英文版 `doc/TEAMCRAFT_BEST_PRACTICES.en.md` 并同步 README / `.gitignore` 链接。
- `924a91e` 在 `estimates.exact_savings` 新增增量部分下界字段（`known_avoided_cloud_cost_microunits`、`known_estimated_cloud_cost_microunits`、`known_currency`、`known_estimated_saved_ratio`、`unpriced_local_models`、`unpriced_cloud_models`）并在统一 Web 运行台总览与用量节省面板展示覆盖条数与未定价模型提示（100% 保持严格 `null` 语义不变；新增 `tests/test_partial_savings_lower_bound.py`）。
- §12.103（2026-12-28，`6fcd5de`）审批绑定的云端调度启动支持 `teamctl cloud-decide --reasoning-effort`。仅 `approve` 可指定一次。Codex 支持 `low/medium/high/xhigh`，Agy 要求匹配型号后缀，Claude 仅支持 `low/medium/high`，OpenCode/DeepSeek 拒绝显式强度。新增 25 项调度回归测试。
- `7be9f4a`、`8a3021d`、`62fc7c8` 新增会话模型探测与推理强度推导、拓扑卡片多行 Prompt 和 CEO 实时阶段摘要。`teamctl complete` 与 `release` 新增 `--close-pane`，可关闭空闲窗格。
- `bdcff96` 宿主机 `console_worker` 自动补采因沙箱拒绝访问而缺失的用量账本。
- §12.98（2026-12-26）新增纯标准库 `teamcraft/milestone_sync.py`、Web API（只读 `GET /api/v1/projects/{project_id}/milestones/export`、只读预览 `POST .../milestones/import/preview`、单事务幂等 `POST .../milestones/import`）及 Next「里程碑」页导出下载与「预览 → 确认」导入弹窗（含可选同步状态开关与双语对称）；新增 `tests/test_api_milestone_sync.py` 与 `tests/test_web_next_milestone_sync_and_topology.py`。
- §12.97（2026-12-25）新增 `teamctl milestone-export` 与 `teamctl milestone-import` 声明式跨机里程碑规划同步（`schema_version: 1` 确定性 JSON、NFC 精确标题匹配、默认保留本地状态 / `--sync-status` 显式覆盖、不删本地阶段不解绑任务、路径与敏感内容双端 fail-closed、私有隔离快照零写入只读与 Python 3.10+ / WAL 兼容、租约保护下单事务幂等导入），补充 [doc/milestones.md](doc/milestones.md) 指南与 `tests/test_milestone_sync.py` T01–T18 验收测试矩阵。
- §12.96（2026-12-25）`c176279` 为 Next 详情抽屉新增遮罩点击外部关闭（含内部拖选守卫）、统一 `closeModal()` 及开关动画；`6669b27` 新增 CEO 自回声 Wake 抑制与经审计的 `teamctl wake-dismiss` 命令。
- §12.95（2026-12-25）`1e24ef3` 新增 `teamctl direct-status`、`direct-review`、`direct-accept` 与 `worker-report-submit`。`project_root` 下的 `ship` 和 `scout` 可经独立复核受控结项（`verifying → done`），与 M4 worktree/PR/merge 流程互斥，无需数据库迁移。
- §12.94（2026-12-25）新增 `milestone-list`、`milestone-create`、`milestone-update`、`milestone-assign`、`milestone-unassign`、`task-ready` 和任务解绑 DELETE 接口。建任务可用 `--milestone-id`，普通 `launch` 可用 `--milestone`。
- §12.93（2026-12-25）新增 `teamctl launch --task-kind scout`（须显式指定 `--read-only --delivery report_only`）、`complete --accept-report` 和仅限无占用 Attempt 的事务性 `task-cancel`。
- §12.92（2026-12-25）新增 `teamctl launch --use-role-preset`，按角色合成四种 harness 的启动参数。默认不读取 `.teamcraft/role_presets.json`。开关与 `--route*`、`--scheduled-task-id` 互斥，五个保留云端默认组合仍须审批调度。
- §12.91（2026-12-24）Next 运行台新增实时 SVG 成员拓扑、活动流及三页签配置中心。项目级 `model-catalog` 和 `role-presets` 支持 GET 与受保护的 POST，只读模式不注册写路由。可编辑模型目录和六角色预设、对照运行态并管理费用。显式启动开关见 §12.92。
- §12.90（2026-12-23）`teamcraft/supervisor.py`（`teamcraft-console`）新增单锁原子 `restart`（支持 `--if-running`、停前 fail-closed 预检、配置持久化继承/旧态兼容及 `session-token` 保持），并新增 `tests/test_supervisor_restart.py`（17 项测试含真实回环集成）。
- Task 2 前置（2026-12-23，§12.89）。`c1eefbe` 支持 `providers-probe --provider-name` 和显式启用的本地 scheduled transport，冻结本地选择且不写 `scheduler.cloud_reserved`。
- §12.85（`0b6dc10`）新增 Claude 受控探测、云端启动与复查环境守卫及 Scheduled Transport 离线测试。版本门和云路由保持关闭。
- §12.84（`a2ca346`）用量 API 新增独立的按币种估算和覆盖度。Classic 与 Next 优先显示上报成本，缺失时标注「预估」或「部分预估」，不合计两者，不回填账单。
- §12.83 新增 Classic/Next 人工接管表单隔离 Chrome 提交测试（`1978e3a`）及独立「模型费用」页与项目覆盖 API（`35d8417`），支持按模型组保存和重置 USD/百万 tokens 费率。
- A7（§12.82，`46cfadc`）Classic 与 Next 在任务详情提供人工接管表单，支持 `ready/blocked/failed`，要求 actor、reason 和任务版本，禁止携带 attempt_id。
- **Claude Phase-2 隔离真实 worker smoke（§12.81）** 终结采集得到 `exact` 用量 `input=2 output=207 total=209 cache=13244`。
- **Claude worker Phase-2（§12.80）** 按 `message.id` 去重采集终结用量。总量只计非缓存输入与输出，缓存读取单列，`cache_creation_input_tokens` 仅留在 RolloutUsage。新增 Claude 连字符价格别名及 `anthropic/` 前缀形式，费率与版本不变。修复 M1 中 settled worker 补采跳过 Claude 的问题。
- **A4 Slice 1（§12.79）** 按 D1–D4 方案 A 实现 Claude 真实格式 Phase-1 attestation reader，token 全 NULL。修复 tester_a4_slice1 初审发现的 R1–R3，强制组内 `apiBlockIndex` 从 0 连续递增，通过 `parse_float` 拒绝非有限浮点，并移除对 `serverClassifierRequest` 值的访问。

- A7 新增 Core `reconcile_needs_human`、CLI `recovery-reconcile-needs-human` 和 API `human_reconcile`，支持首次 Attempt 前人工决定 ready、blocked 或 failed，无 Schema 变更。
- **A4 文档** 2026-12-21 登记 Claude 云路径 reader 设计评审（§12.77）、Stage 0 的 provider 与 `message.id` 去重证据及 D1–D7 待决事项。离线 Phase-1 探针为 Conditional GO，生产门禁开放与云 E2E 为 NO-GO。未改代码或门禁，A4 仍为 PENDING。
- **M6-07** 2026-12-21 Claude Code 2.1.353 在隔离临时项目通过直接 CLI E1/E2 最小发现复验（§12.76），单次 CLI 报告成本 `$0.0665888`。
- **M6-07** 2026-12-21 在隔离项目完成 E1/E2 直接 CLI 发现测试和 E3–E6 正式成员验证。Claude Code 2.1.348 担任 CEO，CTO/Dev 使用 agy 1.6.1（`gemini-4-neon-medium`）。CTO 只读检查后取消，Dev 完成 `local_only` 交付。同日 E7/E8 补跑通过（§12.75），real/mock 分栏，协议 7/7 MATCH、0 DRIFT。

- **2026-12-18** 本地提交 `0dd7f07` 新增 `teamctl task-usage-baseline --task-id ID --actor ACTOR --reason REASON`。首次写入 `budget_baseline` 要求无 Attempt、无 usage，事件保留审计信息，重放幂等。

- **首个真实 Codex 云端 transport 样本（2026-12-18，§12.72）** 新增 `codex/openai/gpt-6.3-astra` 单次 E2E 通过记录。rollout 与 `usage.recorded` 一致（input 14255、output 5、total 14260、cache 6272），Usage API 返回 `exact` + `cloud`。
- **默认模型价格目录与项目覆盖（`972829d`）**：新增代码内置的 OpenRouter 2026-12-18 价格目录，覆盖 35 个 canonical 模型和 81 个名称/别名；仓库根提供 `model_prices.example.json`，项目可用 `.teamcraft/model_prices.json` 覆盖单模型价格。每模型合并顺序为内置默认、项目覆盖、已注册 DB `PriceSnapshot`，未覆盖的默认项继续保留。
- **local/cloud 标签与云端模型列表（`0a81870`、`972829d`）**：用量 strict projection 与 API 提供 `locality_label`。`CLOUD_HARNESSES` 中的 `codex`、`claude` 一律归为 cloud，`default_cloud_models()` 提供 77 个明确云端模型名或别名，且排除本地专用的 Qwen4-35B-A3B 家族。冻结 route/cloud 证据和 sealed record locality 仍优先，无法证明的记录保持 unavailable。
- **cloud 侧成本与预估节省比例（`75107f8`）**：`savings` 新增 `estimated_cloud_cost_microunits` 与 `estimated_saved_ratio`。比例以 `round(avoided / (avoided + cloud_cost), 6)` 返回 0..1 小数，只有本地 avoided cost、云端估算和币种完整一致且分母为正时才给值。
- **Lane A — Codex 用量计量（`17dd5d1`）**：Codex rollout 会话账本采集器（`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`）投影到 M5-04 用量维度，写入 `usage.session_binding` 事件，并以 `split_strict_advisory` 区分权威账本与 advisory worker 自报；Web 用量/节省面板仅提供 estimated `PriceSnapshot`，不硬编码节省百分比。
- **Lane B P1/P2/P3 — 终结采集与严格口径（`73ededc`、`364ce62`、`ea51baa`）**：终结用量采集（`collect_terminal_usage`/`drain_terminal_usage` + 幂等 final marker）；harness 参数化（codex/opencode/claude）；严格预算与实验口径（按 Attempt 分组的 strict projection，未证明的 worker_report 视为 advisory，pending/unavailable 记为 NULL 而非 0）。
- **Lane B B1/B2 — 云 provider attestation 与路由启动映射（`cbc71f6`、`8276663`）**：Codex/Claude 云 provider 只读 attestation（harness 账本来源、不读凭据、TTL、`ledger_attested`）；按 harness 路由的 launch argv 构建器（opencode/codex/claude 的原子 argv）。
- **Lane B B3 — 调度器云预留与 scheduled transport（`93f857f`）**：调度器云预留（`scheduler.cloud_reserved`）、Codex/Claude 的 gated scheduled transport（`launch --route --scheduled-task-id`，仅自动化 + Fake Herdr 验证；OpenCode 无 adapter——后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 已由 `8a30725` 实现）、`--scheduled-task-id` 启动路径与 staged recheck/reconcile。
- **Lane B B4 — CEO 云决策与人工接管（`7db42a2`）**：`approve_cloud_escalation` v2、`escalate_cloud_to_human`、`teamctl cloud-decide`（approve|needs-human）与 CEO 双分支规则代码（协议仍保持 1.0.0，见 Changed；后续更新 2026-12-17，见 §12.67：Protocol 1.1.0 已由 `8edaa2b` 准备并经运行库 reset/reinit 后由新 CEO 初始化启用）。
- **Lane B Phase4 — 云 e2e 回归（`f716b47`）**：临时项目/注入时钟/Fake Herdr 的云 e2e 回归 + 安装目录离线验证。
- **Lane C — Codex worker 提交后 native session 对账与终结采集（`930ce22`）**：`record_worker_native`、`member.native_window`/`member.native_verified`/`member.native_conflict` 事件，提交后对账并触发终结采集。
- **Lane D — worker 停稳观察（`84688b3`）**：`watch.worker_settled` Wake 通知（轮询上限、submitted≠acknowledged、首次启用可能扫历史事件、每 prompt 投递至多一次）。
- **Lane E — OpenCode 只读用量 reader 与共享 worker 身份（`26ff2eb`）**：OpenCode SQLite 只读 usage reader（`read_opencode_session`，macOS `sandbox-exec`）、共享 worker 身份策略与 native 窗口/采集接入。
- **Lane E — OpenCode 2.4.1 `session_v2` schema 支持（`628348a`）**：优先按 id 读取 `session_v2`/`session_message`，旧 `session`/`message` 表回退 v1；v2 assistant 无 `tokens.total` 时按五维求和、模型取自嵌套 `model.id`/`providerID`，`session_v2.tokens_*` 仅作 `delta >= 0` 超集交叉校验；error/未完成/缺 tokens/多模型/fork 等 fail-closed；保留 v1 测试并新增 v2 合成库测试（30→32）。
- **Lane E — OpenCode 生产 exact 门禁启用（`550bebf`）**：`_PRODUCTION_VERIFIED=True` 在隔离实机验证后开启（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214，`deepseek/deepseek-flash`；真实 DB 2 条 assistant 求和 total 15919 / input 15551 / output 368 / cache 14464，自动采集记录 1 条 exact `harness_session_ledger` 用量并经隔离 HTTP Usage API 可查），并新增门禁测试（默认根解析与关闭门禁时 `reader_unavailable`）。
- **Claude cloud attestation reader（`claude/anthropic`，`8a30725`）**：`teamcraft/harness_usage.py` 新增 `default_claude_sessions_root()` 与严格 C1 合成格式只读解析（`_read_claude_rollout` / `_parse_claude_handle`）——有界单 fd、拒绝凭据/符号链接/硬链接/越界，解析 `attested_model`/`attested_response_at`/digest；`teamcraft/providers.py` 开放 `has_attestation_reader("claude","anthropic")=True`，`probe_attested_provider` 支持 Claude 文件 attestation 新参数组合校验；`teamctl providers-probe` 新增 `--attest-claude-rollout PATH`（保留 codex/opencode 选项，互斥/重复/组合拒绝、错误去敏）。**边界**：C1 是待核实的严格输入假设（未读取/验证真实私有 Claude 原生会话格式），`CLAUDE_COMPATIBLE_VERSIONS` 保持空集合、独立 harness 门仍关闭；真实 Claude 云调用/凭据/账单对账未验证。
- **OpenCode SQLite attestation（`opencode/deepseek`，仅 `deepseek/deepseek-flash`，`8a30725`）**：`teamcraft/opencode_usage.py` 新增 `read_opencode_attestation`，V2 `attestable` 严格投影（V1 永不证明），仅当双标签精确且完整响应时填 `attested_model="deepseek-flash"`/`attested_response_at`；原 `read_opencode_session` 行为、digest、usage/final 事件、sandbox/写拒绝/期限约束不变。`teamcraft/providers.py` 保留对/reader 开放 `("opencode","deepseek")`，`probe_attested_provider` 支持 OpenCode 分支（要求 native_session_id + project_root，ledger_path/sessions_root 为 None；其他 OpenCode provider 仍 unsupported/reader_unavailable 且零 I/O），`_attested_model_allowed` 约束 OpenCode 仅 `deepseek-flash`；`teamctl providers-probe` 新增 `--attest-opencode-session ID`（固定 provider `deepseek`、canonical 项目根、传入 native）。
- **OpenCode cloud scheduled transport adapter（`8a30725`）**：`teamcraft/scheduler.py` 的 `CloudTransport` 允许 `opencode`，预算/审批/lease/stage/catalog/risk/tag/恢复不变量保持；`teamctl.build_routed_launch_args(..., cloud=False)` 云 OpenCode 仅接受精确 `deepseek/deepseek-flash`，生成 argv `("--auto","--standalone")` 与单 pane-local `OPENCODE_CONFIG_CONTENT` JSON：`{"default_agent": P, "model": "deepseek/deepseek-flash", "agents": {P: {"model": "deepseek/deepseek-flash"}}}`（`P` = `opencode_profile(role)`），要求 profile 文件存在，拒绝任何非空用户 `--agent-arg`、非空环境 `OPENCODE_CONFIG_CONTENT`/`OPENCODE_CONFIG` 覆盖、member 私带 model/config/env/selection/agent_session 等，其他目标 `cloud_route_unavailable`；`_scheduled_launch_operation`/`launch_reserved`/`_check_cloud_stage` 三处显式 `cloud=True`，保留恢复/reconcile/不盲重发语义。**边界**：首期仅 `deepseek/deepseek-flash` 保留命名；部署前需管理员确认无同名 local catalog/provider 命名冲突与配置优先级；全部仅离线/Fake Herdr/合成 DB 验证，无真实 OpenCode 云调用/账单对账。

### Changed

- §12.103（`6fcd5de`）Approval v3 与 Reservation v2 绑定推理强度，重放校验版本配对，兼容历史记录，无需迁移数据库。四种 Harness 在 `SPLIT` 和 `START` 核对启动参数，禁止成员覆盖审批强度。Claude 用量核验拒绝向旧预留注入 `--effort` 或篡改冻结值。
- `3dd8677`、`202851b`、`62cb6d7` 移除经典控制台，统一入口为 `/static/index.html`。执行概览顶部展示里程碑分段进度，汇总成本节省、实时拓扑与告警。角色颜色固定，Test 改用粉色（`5137b60`、`f22729f`）。
- `6d9cc23` CI 跳过纯文档变更，macOS 基线检查移至独立工作流。
- §12.102（2026-12-26）`ecd98e3` 补齐 `app.js` 缺失的 `common.cancel` 双语键并在 `tests/test_web_next_task_dependencies_ui.py` 增加 i18n 悬挂键断言（`index.html` 升至 `app.js?v=20261226d`，GitHub Actions run `51919826566` 4/4 全绿）；`[QA-1]` 独立只读全量回归 **451/451 OK**（0 失败、0 跳过），Milestone 80（`Web Console Next & Ops Hardening`）正式结项。
- §12.101（2026-12-26）`[UI-2]` 在 Next 控制台「任务依赖」页及任务抽屉新增界面内「新建任务」（支持标题/描述/类型/风险/优先级/可选里程碑归属/多选前置依赖与内容级稳定 `Idempotency-Key`）与「管理前置依赖」（实时拉取权威任务版本、携带 `expected_version` 增删前置依赖并实时联动刷新 SVG DAG、409 环路冲突与版本冲突内联报错，双语 634/634 对称，零后端改动）。
- §12.100（2026-12-26）`[OPS-2]` 为 `POST /api/v1/projects/{project_id}/milestones/import` 与 `/import/preview` 增加流式有界体前置拦截（`_MAX_MILESTONE_IMPORT_BODY_BYTES = 2_200_000`，`Content-Length` 零分块 413 与 chunked 中断 413，同步对齐 `CommandService` 的 `is_file()` 与 `resolve().as_uri()`）；`[UI-1]` 为成员关系面板（`relationships.js`）增加隐藏/终态中间祖先穿透（`resolveLineage` + `.relation-direction-bridged`）并在总览拓扑图例新增 `.swatch-spawn-bridged` 穿透谱系项（双语 539/539 对称）；`f508650` 适度调大 Next 控制台表格文字字号。
- §12.99（2026-12-26）`[OPS-1]` 重构 `.agents/skills/teamcraft/scripts/teamctl.py` 复用纯标准库共享核心 `teamcraft/milestone_sync.py`（净删 384 行重复校验/diff/导入代码），陈旧 bundled core 缺失该模块时 fail-closed 返回 `RUNTIME_REFUSED`，并在 `tests/test_milestone_sync.py` 补充 CLI ↔ 共享核心单源一致与跨通道幂等回归测试。
- §12.95（2026-12-25）`9370eae` 将 USD 金额四舍五入至两位小数，保留模型单价与底层精度。Next 对调「用量与成本」与「事件与通知」，移除经典控制台入口，实时拓扑仅保留在总览。配置中心仅展示六个默认角色，移除重复角色表。
- §12.95（2026-12-25）`1e24ef3` 将 Next 成员表扩为九列，分列展示成员生命周期和任务状态。新增 `task_cancel_context`，以「历史归档」或「放弃执行」补充取消原因，保留任务终态。
- §12.94（2026-12-25）Next 分设「里程碑」与「任务依赖」页，支持按阶段查看进度、编辑里程碑及点击依赖图节点查看任务。首页保留四张 KPI 卡并增加里程碑进度条。已取消任务不计入进度分母，经典控制台与原有 `task_counts` 四键保持不变。
- §12.93（2026-12-25）Next 首页拓扑、列表和成员表为非终态的待确认、阻塞、待验收及失败状态提供动态告警与双语提示。详情分列生命周期、会话观测、任务与 Attempt 状态。
- §12.92（2026-12-25）Next 关系面板直接调用翻译回调，移除按中文查找 DOM 的本地化逻辑，覆盖双语和成员切换。经典控制台未改动。
- §12.91（2026-12-24）Next 采用分组侧栏、双主题、详情抽屉、成员筛选及角色与推理强度徽标，侧栏和 favicon 使用正式透明 Logo。统一 `ceo / cto / dev / design / test / doc` 短标识，兼容历史角色值。经典控制台未改动，保持向后兼容。
- §12.87 同步 `teamcraft/providers.py` 与 bundled core 的版本证据注释（零运行逻辑改动），本机三态探针确认自动升级至 `2.1.355 (Claude Code)` 后仍按精确版本门 fail-closed 拒绝。
- §12.86（`1410941` 及本轮补强）A4 D5-C 精确 pin Claude Code `2.1.348 (Claude Code)` 与 `2.1.353 (Claude Code)` 契约版本，持续强制 Skill/协议校验并 fail-closed 拒绝所有未列版本。`event_stream` 与 `prompt_ack` 保持 `unknown`。本轮补强区分双版本验证深度，并补齐前缀、通配符与额外后缀拒绝测试。
- §12.85（`fa73ff2`）Claude 用量绑定改用逻辑引用，读取旧路径时脱敏，采集与补采均校验工作目录和时间窗。摘要改用有界迭代。
- §12.83（`a74facf`）双端 Usage 每页 200 条，支持前后翻页，token 数以 K/M/B/T 缩写，API 保留精确值。模型费用沿用 `openrouter-2026-12-18` 默认价与版本，项目调整仅重算估算。
- Claude 交互会话（§12.82，`b41359e`）允许同一会话内的单根分支 DAG 和 file-history-delta，忽略 wireIngestContext 的值。主项目补采得到 25 次响应、15601 个非缓存输入输出 tokens，缓存读取 1312472 单列。
- **用量控制台节省面板同步（`0a81870`、`6459c4a`、`75107f8`、`d971ff3`、`749409d`）**：新版“用量与成本”和经典控制台 Usage 页只在数据可用时展示本地 tokens、云端 tokens、节省预估费用与预估节省比例。比例由 UI 格式化为百分比，API JSON 不含百分号或 `percent`/`pct` 字段。local/cloud 用量标签分别采用绿色和蓝色。静态资源响应为 `Cache-Control: no-store`，新版资源 URL 使用 `?v=20261218b`。
- **`matches_cloud_attestation` 泛化与时区检查（`8a30725`）**：`teamcraft/providers.py` 的 `matches_cloud_attestation` 泛化为 `harness_ledger/<harness>/<hex64>` 形态并保持 codex/claude 模型范围；`dispatch_routing.py` 时区检查改为 `utcoffset()`。
- **Codex 默认 `--no-daemon`（`beea156`）**：使 Codex 的 `SessionStart` hook 在新创建的 pane 内运行，而不是继承共享 app-server daemon pane 身份。
- **Wake 忽略 `usage.*` 内部事件（`beea156`）**：用量采集事件不再进入 Wake 队列。
- **stage_reconcile 持久化 evidence（`beea156`）**。
- **CEO 协议保持 1.0.0（`67372ff`）**：B4 实现（approve_cloud_escalation v2、escalate_cloud_to_human、cloud-decide、domain 转换、Wake 去重）全部保留，但协议文件/manifest 回退到 1.0.0，1.1.0 采纳推迟至授权后的 CEO reset/reinit。（后续更新 2026-12-17，见 §12.67：`8edaa2b` 已准备 Protocol 1.1.0，运行库 reset/reinit 后新 CEO 初始化 pin 住 `1.1.0` / `256baa3f…6451` 并生效；`receipt_source=assumed_default` 为临时假设，非 host-trusted receipt。）
- **CEO Protocol 1.1.0 实际采纳（`8edaa2b`，2026-12-17 reset/reinit；§12.67）**：`8edaa2b`（2026-12-17 11:25:05 +0800，`feat: prepare CEO Protocol 1.1.0 adoption`）将 `CEO_PROTOCOL.md` 版本改为 `1.1.0`、`protocol.manifest.json` 更新为 `protocol_version=1.1.0` / `sha256=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`，并同步 `scripts/install.sh`、`scripts/m606_opencode_e2e.py`、`scripts/m606_verify_opencode_skill.py` 及相关测试。2026-12-17 15:01（CST）运行库已重置，旧运行库归档于 `.teamcraft/archive-20261217T150155-caaa1d18`；15:03（CST）新 CEO 初始化成功（`ceo_initializations`）：`state=initialized`、`protocol_version=1.1.0`、`protocol_hash=256baa3f…6451`、`runtime_skill_hash=087f6c8b0ed3e09e85dedadc76c1d3f0648caa04e6fab720b412be953cdec08c`、`snapshot_digest=ba059e4dcb027aff6dea0a817b52840327f6b3500826c4d521e3094617bb7f9c`、`identity_mode=native`（`ses_d7d3000e3ffe0J8e2ObIuH6Stj`、`term_662cefc1344ab53`），审计事件 `ceo.initialization.assumed`（`native_session_bound=true`）；当前 CEO Task `b108185a-3e3f-4ea2-b721-98a6b64a95a3` / Attempt `d260e51e-60ea-4050-ad62-9830e8a4b4b4` 已 pin `1.1.0` / `256baa…6451`。**边界**：`receipt_source=assumed_default` 是临时假设，**不是** host-trusted receipt；真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 PENDING；GAP-7 仍 OPEN；上述采纳不改变 M2–M6 34/34 里程碑验收结论。
- **Usage API 自报降级为 unavailable（`dd5c937` 行为变更）**：同一 Attempt 仅有 `worker_report` 自报、无权威 harness session ledger / cloud reservation / binding 证据时，任务/项目 Usage API 的 strict 投影将其渲染为 `precision="unavailable"`、token 为 NULL（不再回退到自报 exact 值），与 strict budget/experiment 口径一致；独立 verifier 与非自报记录不受影响。

### Fixed

- §12.103（`6fcd5de`）直接结项测试隔离宿主 `HERDR_ENV`、`HERDR_SOCKET_PATH` 与 `HERDR_PANE_ID`，修复活跃 Herdr 会话干扰测试的问题并补充回归用例。
- `d2960fd` 修复本地 OpenCode provider 识别错误和缓存重复计费，重构成本节省面板。
- `66b7ebf` 修复 Toast 阻挡操作的问题，稳定 macOS E2E 视图切换。
- §12.98（2026-12-26）修复 Next 总览页拓扑图在默认「仅活跃」模式隐藏已完成/已释放中间成员后 `ceo → tester` 谱系箭头断开的问题：`topology.js` 沿全量 `from_pane_id` 链带环路防护向上穿透至最近可见祖先并绘制 `.topo-edge-spawn-bridged` 有向箭头，切换「包含历史」时恢复直接边；同步放宽 `tests/test_web_next_drawer.py` 缓存版本号硬编码断言为通用格式校验。
- §12.96（2026-12-25）`2dea4e7` 移除 `c176279` 在 `@keyframes drawer-in` / `drawer-in-reduced` 中重新引入的水平位移（恢复 `854eaea` 零点击目标漂移不变量），修复 5 项 Next Chrome E2E 超时失败并补充防回归静态契约与无降噪模式即时点击断言。
- §12.95（2026-12-25）`9370eae` 修复里程碑测试的 `sys.modules` 预注册、`app.js` 静态 `t()` 调用及 `taskDetails` 的 `needs_human` 对账行。`66f9847`、`527df03` 恢复 macOS 减少动态效果模式下的工作与告警脉冲，补齐 CI 的 `HERDR_SOCKET_PATH` mock。
- §12.93（2026-12-25）修复历史任务仍为 `verifying` 或 `running` 时终态成员误计为活跃的问题。`completed`、`released` 成员不再进入默认活跃拓扑或触发脉冲。
- §12.92（2026-12-25）预设文件以 `O_NONBLOCK` 打开，避免 FIFO 阻塞。隔离 Skill 严格模式测试的父进程环境变量，统一回收 Web 测试后端的子进程、管道和读线程。
- §12.91（2026-12-24）修复 `fields()` 将 DOM 节点转为字符串、部分测试命名空间缺少 `role` 时报错及抽屉动画在慢速 CI 中造成点击目标漂移的问题。
- Task 1（`b7705f6`，2026-12-23）修复 §12.88 的启动恢复缺陷。`start_requested` / `start_ambiguous` 经核验确认启动后推进到 `agent_started`，使 Attempt 从 `starting` 进入 `active` 并写入 `started_at`，避免 complete 触发 `IllegalTransitionError`。
- `53c7311` 为探针确认的 OpenCode v2+ 路由及调度启动加入 `--standalone`，避免共享后台忽略 pane 内配置导致本地任务误走云端，v1.x 保持原参数。
- §12.85（`fa73ff2`、`9ddcc57`）补齐 DAG 连续父链校验，移除云参数错误回显，补导入 `Mapping` 修复 ruff F821。
- §12.84（`1ece374`）仅同时提供 Query 和 Command 服务时注册模型费用 POST 路由，修正 M6-02 时间线测试误包含模型费用视图的切片边界。
- §12.83（`35d8417`）已注册别名的价格或版本不一致时，模型组只读并显示有效价不可用，避免误用首个别名的价格。
- Classic Usage（§12.82，`b8be109`）将读取上限从 50 提至 200，主项目第 58 条 Claude worker 记录已可见。当时超过 200 行仍可能截断，§12.83 已增加分页。
- **2026-12-18** A8 解决新任务同时设输入、输出和成本上限时需要手工 seed 的问题，未知用量仍为 NULL。CEO 复跑 173 passed、105 subtests passed。

- **最小 launch 参数的手动云任务检查（`7a9bc44`）**：`teamctl._launch_operation` 对 `kind` 使用守卫读取，避免最小参数或缺少 `kind` 时出现 `AttributeError`，原有 `cloud_task_required` 拒绝语义保持。
- **Usage API 与严格账本投影对齐（`dd5c937`）**：同 Attempt 的权威 ledger 不被 advisory `worker_report` 叠加；任务/项目 API、分组与 savings 同源。
- **2026-12-18** 当前 OpenCode（1.18.29）不再支持 `--standalone`：`teamctl` 不再注入该 flag，OpenCode 启动 argv 仅追加 `--auto`；m606 脚本、测试与面向当前的文档（README 双语、PROGRESS、最佳实践）已同步更新。

### Docs

- §12.103（`6fcd5de`）双语 README 的 [Herdr](https://github.com/herdrdev/herdr) 链接更新为官方 GitHub 仓库，使用 `target="_blank" rel="noopener noreferrer"`。独立只读审计 649/649 通过，47 个离线核心文件 SHA-256 与清单一致，分项结果见 [PROGRESS.md](PROGRESS.md)。
- `2c7a410`、`8c79c11`、`6990e23`、`2f7d8f7` 精简双语 README，更新执行概览、成本节省与任务依赖图截图，内部 `doc/` 资料改为仅本地保留。
- §12.96（2026-12-25）登记 `c176279`、`6669b27`、`2dea4e7` 的实现、独立只读 `tester_drawer_qwen4` PASS（50/50 Chrome E2E + A/B 漂移实测）、CI run `51786878706` Linux 3/3 转绿及本机任务结项；M2–M6 34/34 与 §3 边界不变。
- §12.95（2026-12-25）登记独立核验 124/124 及 15 条真实 Chrome E2E、76/76 与 GitHub Actions run `51756452058` 4/4、直接结项核验 648/648 及 45 个离线核心文件同步结果。本项目 19 个任务转为 `done`，里程碑 30 达到 14/14，里程碑 40 完成 5 项。
- §12.94（2026-12-25）新增[项目里程碑操作指南](doc/milestones.md)，登记 `90b1aa6` 独立只读核验 PASS（364 项测试、隔离 CLI 冒烟 12/12、离线安装清单 44/44 一致）。
- §12.93（2026-12-25）登记 `b19b079` 独立核验 PASS 和 run `51731411175` 的 Linux 3/3 success（macOS 3.13 登记时为 `in_progress`）。本项目经授权备份后取消 53 条历史任务，保留 2 条身份信息不足的 `unknown` Attempt，CEO 任务未变。
- §12.92（2026-12-25）登记 `aae2a9d` 实机预设启动与独立只读核验 PASS。run `51710234330` 登记时 Linux 3/3 success，macOS 3.13 queued。M2–M6 34/34 与既有未闭环项不变。
- §12.91（2026-12-24）新增 [Web 运行台优化方案](doc/WEB_CONSOLE_OPTIMIZATION_PLAN.md)，登记 Phase 1–3、正式 Logo 和独立核验证据。GitHub Actions run `51571156600` @ `854eaea` 4/4 success。M2–M6 34/34 与既有未闭环项不变。
- §12.90（2026-12-23）登记 `supervisor.restart` 实现（Codex `gpt-6.3-astra` `medium`）、独立只读 `tester_sup_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`）PASS（44/44 OK，0 跳过）、CEO 复跑 44/44 OK 及本机 `.git/hooks/post-merge` 实机重启验证；M2–M6 34/34 与既有 PENDING/BLOCKED/OPEN 边界不变。
- §12.89（2026-12-23）登记方案 A 正式 TeamCraft transport 级 cloud-vs-mixed 对照，**单轮受控隔离通过（范围限定：§12.89，N=1、8 题、OpenCode v2.6.6 + DeepSeek Flash / Razer Qwen4-35B-A3B）**。全云臂（8 云）与混合臂（2 云、6 本地）各 8/8 PASS，16/16 `exact` 零偏差。答题耗时合计分别为 142.608s 和 157.997s。按 `openrouter-2026-12-18` 费率，云端估算支出从 $0.007108 降至 $0.000912（降低 87.17%）。独立只读 `tester_task2_audit` PASS。
- §12.88 登记 A4 Slice 4（D6）首次真实 Claude scheduled cloud transport E2E。仅 `2.1.353 (Claude Code)` × `anthropic / claude-opus-5-5` × 隔离只读 scout 单样本受控隔离通过（范围限定）。独立只读 `tester_a4_d6_razer` PASS，离线回归 138/138。
- §12.87 补记 `2.1.353 (Claude Code)` 隔离 E1–E8 正式成员验证、离线 mock 130/130、协议副本 5/5 MATCH 及 `tester_a4_d5c` 600/600 PASS，完整保留 `ca45280`（§12.86）原文；A4 仍 PENDING，D6 与真实云端 attestation contract E2E 待独立授权。
- §12.86 登记 D5-C 独立只读 CTO 复核。`cto_d5c_astra` 对 `1410941` 给出 CONDITIONAL PASS，M1/L1 随后已修复。同步 GitHub Actions run `51048654225` 4/4 全绿、2548 项核心测试及双版本实测边界。2.1.348 已覆盖 E1–E8，2.1.353 已覆盖直接 CLI E1/E2、真实 worker smoke 与 Phase-2 exact 用量采集，尚未复跑完整正式成员 E3–E8。
- §12.85 登记 A4 Slice 2 人类签字、D5-A/D5-B 离线验证和 A7 方式 1 隔离 HTTP/CLI/Wake 接管证据。A4 仍 PENDING，D5-C 与 D6 未执行，A7 真实云端接管仍 PENDING。
- §12.83 登记 CEO 复跑结果（A7 5 项及回归 79 项、Usage 112 项、费用修复后含双端 Chrome 148 项、M3-06 21 项）。OpenCode Qwen4 独立审查均为有条件通过，Usage 112/112、A7 5/5，费用修复前 144/144 及合成检查 38/38。
- §12.82 登记主项目补采事件、API 与 Classic Chrome/CDP 只读核验。CEO 三组复跑分别通过 216、21、176 项，atower Qwen4 独立复验通过 216/216 与合成检查 11/11。
- §12.81 登记 Classic Web 与项目、任务 API 核对结果。Web 显示 6797 microunits（estimated，不含缓存写入的保守下界），账单字段 `cost_microunits=NULL`。
- §12.80 登记独立只读审查（有条件 PASS）与 CEO 复跑 418 tests OK。API 验证 Classic/Next 所用的分组、节省和估算（17434 microunits，USD，不含缓存写入）。预算验证输入输出扣减和成本未知时保守拒绝。
- §12.79 登记 CEO 离线复跑 174 tests OK 和双版本真实样本本地只读 smoke（2.1.353 为 `response_count=3`，2.1.348 为 `response_count=9`）。

- §12.78 登记 A7 恢复约束与离线验收（新增 18 项、回归 202 项及安装测试 23 项均通过），同步中英文 README、进度与验收摘要。
- **M6-07** §12.76 登记 JSONL 中的两项项目技能、项目级 `CLAUDE.md` 和 Skill/Read 调用。协议版本与摘要匹配，模型额外返回的 `"hash_verified":false` 不作为受信回执。
- **M6-07** §12.75 登记独立只读复核及离线 130 tests OK，协议与 manifest 均为 7/7 MATCH，0 DRIFT。
- **M6-07** M0 评审 §12.74 登记 Wake `f638d78e`（processed）、Attempt `b3e9f929` 和本地提交 `8057b174`（验证 pass、审批 accept）。

- **2026-12-18** §12.73 登记 A1–A8。OpenCode `deepseek/deepseek-flash`（7659）、Codex `gpt-6.3-astra` 重复只读（14263）和可写（29033）、`gpt-6.1-terra`（15130）均与原生账本一致。`gpt-5.6-terra` 未产生真实模型用量记录（仅保留事前 zero baseline）。`usage.collection_finalized` seq 3428 为 `unavailable` / `identity_missing` / `usage_id=null`，不计通过。

- **文档轮（2026-12-18）** M0 §12.72、验收摘要及双语 README 登记 CEO 的审批、预留、派发和终结采集证据。预算仅设输入上限，zero usage seed 仅提供基线。本轮无代码改动。
- **用量价格、标签、节省比例与控制台同步登记（2026-12-18，§12.71）**：登记 `7a9bc44`–`749409d` 的范围、验证与边界。CEO 定向 pytest 覆盖包括 66 passed/32 subtests、290 passed/320 subtests、189 passed/251 subtests、102 passed、129 passed；两份控制台脚本 `node --check` 通过。CI run `50265981760` @ `75107f8` 为 4/4 success。run `50274366711` @ `749409d` 在本次登记时仅 package success，三条测试腿仍 in_progress，未登记为全绿。
- **CI 恢复与新全绿基线登记（2026-12-17，§12.69）**：记录 `cbde2a3` 修复测试加载器及 `5d2baf4` 修复 OpenCode reader 兼容问题后的结果。当前 CI 基线（§12.69）为 run `50017980274` @ `5d2baf4`，4/4 jobs 全绿。三条测试腿各运行 2147 项核心测试和 95 项 Skill 测试，跳过项（7/7/5）不计为证据。仅覆盖离线 unittest、Skill 套件与安装/打包检查，不覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用。`package` 只构建与断言，**不发布**。`main` 未配置 branch protection 或 required status checks，"mandatory" 仅为 workflow 内声明。
- **Lane A–D 独立只读 tester 验收登记（2026-12-17）**：M0 评审 §12.68 与 `.teamcraft/tester_lanes_acceptance.md` 分列 `tester_lanes` 的判定和 CEO 复跑证据。PASS 不涵盖生产、真实云端或真实 Herdr 实机验证。
- **Lane A–E 正式验收登记与边界同步（2026-12-17）**：在 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 新增 §12.66，在 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 新增 §2.7，并同步 README/README.zh-CN/`doc/M2-09_WAKE_DISPATCH_STATUS.md` 的当前状态：Lane A–D 仅有自动化/Fake Herdr/开发记录（未登记独立 tester PASS）；Lane E 有 CTO 独立只读评审 approve 与 2026-12-16 隔离实机 harness 账本验证（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214；total 15919 / input 15551 / output 368 / cache 14464）；这些不并入 M2–M6 34/34 统计。**后续更新（2026-12-17，见 §12.68）**：Lane A–D 已分范围登记独立只读 tester PASS。
- **Protocol 1.1.0 采纳文档同步（2026-12-17，§12.67）**：在 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 新增 §12.67 登记 `8edaa2b` 准备与 2026-12-17 reset/reinit 后的 1.1.0 初始化事实，并同步 README/README.zh-CN/本文件与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 的当前边界；仅文档同步，不改代码、测试、协议、配置或运行库，不改变 M2–M6 34/34 统计与任何 PENDING/OPEN 项。
- **Claude attestation reader 与 OpenCode cloud transport adapter 实现登记（2026-12-18，§12.70）**：在 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 新增 §12.70 登记本地提交 `8a30725`（15 files changed, 2008 insertions(+), 87 deletions(-)）的实现范围、本地验证证据（8 文件定向 **183 passed, 374 subtests passed**、Lane B/transport 定向 **195 passed, 162 subtests passed**、Python 3.10 unittest **232 tests OK**、`git diff --check` exit 0；新增 `tests/test_claude_attestation.py`、`tests/test_opencode_attestation_db.py`、`tests/test_opencode_cloud.py`）与边界，并同步 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`、README/README.zh-CN 与本文件的当前口径；仅文档同步，不改代码、测试、配置、协议、CI 或运行库，不改变 34/34 统计与任何 PENDING/OPEN 项。

### Notes

- **§12.89** 云端估算支出降幅 87.17% 的计算不含本地电费、GPU 折旧与 SSH 运维成本，严格账单 `cost_microunits=NULL`。单轮结果无统计显著性，不保证普遍生产质量。独立供应商账单对账仍 DEFERRED / ACCEPTED LIMITATION。CI run `51281658092` 4/4 success，`51274723794` 与 `51292405971` 均为 package 和两项 Ubuntu 测试成功，macOS 排队取消。
- **2026-12-23（§12.88）** folder trust 后恢复投递仍停在 `starting`，本次按状态机推进至 `active` 后完成，当时自动推进待修（后续修复见 §12.89）。122 tokens 为 exact，费用 $0.005057 为 estimated，严格账单成本 NULL。无 host-trusted receipt，正式 cloud-vs-mixed 对照当时仍 PENDING（后续见 §12.89）。
- **2026-12-22（§12.86）** D5-C 已独立开门，但 A4 整体仍 PENDING，D6 真实 Claude cloud transport E2E 与真实云端 attestation contract E2E 仍 PENDING，且须独立授权云预算与调用。§12.85 的人类安全签字不包含 D5-C 开门或 D6 授权。A5 BLOCKED、GAP-7 OPEN、M5-06 真实本地 2-bit 对照与独立供应商账单对账仍 DEFERRED，34/34 不变。本地 JSONL 仍属弱信任，严格账单成本为 NULL，无 host-trusted receipt。
- **2026-12-21（§12.83）** A7 部分通过，真实样本仍为 `needs_human` v2、0 Attempt，完整人工接管与云 E2E 待验。A4 PENDING，双门禁关闭。主项目未写费用文件，估算未经供应商对账，正式 cloud-vs-mixed 对照 PENDING。A5 BLOCKED、M5-06 真实本地 2-bit 对照 DEFERRED、GAP-7 OPEN、34/34 不变。本轮 CI 尚未全部验证。
- **2026-12-21（§12.82）** A7 部分通过，真实样本仍为 needs_human v2、0 Attempt，完整人工接管与云 E2E 待验。A4 PENDING，双门禁关闭，账单成本 NULL，Web 费用为估算，独立对账及正式 cloud-vs-mixed 对照待验。GAP-7 OPEN，34/34 不变。三个提交登记时未推送，无新 CI 结论。
- **2026-12-21（§12.81）** 隔离 smoke 未改主库或主 Web 数据。已停止隔离 API 并关闭两个 smoke pane，保留隔离目录和脱敏响应供复核。A4 仍 PENDING。
- **2026-12-21（§12.80）** M2 仍待人工安全评审，ledger 的 cwd 和时间窗未与 worktree 和 Attempt 交叉校验。A4 PENDING，独立 harness 和云路由门禁关闭，当时尚未做真实 worker smoke、云 E2E 和独立账单对账。
- **2026-12-21（§12.79）** A4 仍 PENDING。兼容门和独立 harness 门禁关闭，待独立人类安全签字和版本契约评审。真实云 E2E 与账单对账未做，须用户明确授权预算。

- A7 仍部分通过。真实样本未改，仍为 `needs_human`，§12.78 时尚无 Web Console 表单，§12.82 已补齐。完整人工接管及云端 E2E 仍 PENDING，A4 PENDING、A5 BLOCKED、GAP-7 OPEN、34/34 不变。
- **M6-07** E3–E6 证据绑定 2.1.348。2.1.353 仅在隔离临时项目通过直接 CLI E1/E2 最小发现复验（§12.76），未作为正式成员运行，未复跑 E3–E6 或 E7/E8，云侧仍 PENDING。兼容版本列表仍为空，门禁关闭，GAP-7 OPEN，34/34 不变。
- **M6-07** 首次 Dev 验证产生越界 `__pycache__`，Diff Gate 拒绝后 Task 进入 `needs_human`。新 Task/Attempt 加 `-B` 后通过。Claude CLI 通过 OAuth 调用 Opus 5.5。TeamCraft 的 Claude cloud transport、真实 attestation reader / contract E2E、独立账单对账及正式 cloud-vs-mixed 对照仍 PENDING。

- **2026-12-18** A4 Claude 格式不兼容，门禁关闭。A5 账单对账阻塞，正式对照 PENDING。A7 样本在首次云审批前尚无 Attempt，缺少适用的恢复路径和产品 CLI 表单化入口，仍处于 `needs_human`。
- **2026-12-18** A1 CI run `50276702095` @ `6725ecd` 已 **4/4 success**（测试级，package、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。本地提交 `0dd7f07` 尚未推送，推送后将触发新 CI，结果待定。本轮文档尚未提交或推送，由 CEO 统一处理。A2 独立只读验收 PASS（离线）。

- **§12.72 时点** 独立 OpenAI 账单对账、Claude/OpenCode 真实云端 transport 调用、正式 transport 级 cloud-vs-mixed 对照仍 PENDING。单次只读任务无法证明重复运行稳定性。GAP-7 仍 OPEN，34/34 与 Lane A–E 不变，无新增独立 tester PASS。
- 价格目录是 OpenRouter Models API 于 2026-12-18 的快照，版本为 `openrouter-2026-12-18`，货币为 USD，价格单位为 microunits / 百万 tokens。NULL rate 仍阻断估算，不作 0；损坏的项目覆盖 fail-closed 为 `snapshot_error` 和 reasons，同时 token 事实继续返回。目录不写入 DB 或事件，不构成供应商账单对账。
- 2026-12-18 对项目 `558a2f45-bdb4-4e04-a1c8-8fcbd0ea1b52` 的只读 HTTP 查询快照为 local_records=3、cloud_records=12、locality_unknown_records=1，本地/云端 known_sum 分别为 32,194,916/15,422,985，avoided/cloud cost 为 2,000,182/109,514,458 microunits，`estimated_saved_ratio=0.017936`，UI 显示 1.8%。该查询未写 DB，数值会随新增用量变化。Qwen4 样本仅与 TeamCraft harness 账本一致，不构成独立供应商账单对账。
- **§12.72 前的历史记录** 真实云 E2E、真实云端 token 对账与正式 transport 对照仍 PENDING，GAP-7 仍 OPEN。此次文档登记不改变 M2–M6 的 34/34 统计。
- **§12.72 前的历史记录** Protocol 1.1.0（CEO 云决策双分支）已由 `8edaa2b` 准备，并在 2026-12-17 运行库 reset/reinit 后由新 CEO 初始化 pin 住（`protocol_version=1.1.0` / `protocol_hash=256baa3f…6451`）并生效；当前 CEO Task/Attempt 已 pin 该版本/hash（§12.67）。`receipt_source=assumed_default` 仅是临时假设，**不是** host-trusted receipt。真实云端 harness E2E、真实云端 token 对账与经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍未验证（PENDING）；GAP-7 仍 OPEN。
- OpenCode usage reader 的生产 exact 门禁已开启（`_PRODUCTION_VERIFIED=True`，`550bebf`），但仅经隔离 harness 账本实机验证（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214）——无独立 provider 账单对账，不能宣称与供应商计费逐 token 一致；手工 `--opencode-model` 启动无冻结 route locality 时 `locality=NULL`，不伪造本地/云端，无本地记录时不估算 savings；strict/unknown 的 NULL 语义不变。
- **§12.72 前的历史记录** 云端正向派发路径已实现（Lane B B3，Codex/Claude scheduled transport），但真实云端 harness E2E、真实云端模型 token 对账与正式 transport 级 cloud-vs-mixed 对照仍未验证；B3/B4 仅由自动化测试 + Fake Herdr/注入账本覆盖，OpenCode 无 cloud transport adapter。（后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 与 Claude cloud attestation reader 已由 `8a30725` 实现，仅离线/合成/Fake Herdr 验证，OpenCode 仅 `deepseek/deepseek-flash`；真实云端 E2E/token 对账/正式对照仍 PENDING。）
- Lane A–D 已登记独立只读 tester PASS（§12.68），范围分别为 A 自动化/API/Web、B Fake Herdr/注入账本/离线、C 自动化、D 契约/自动化；Lane E 有 CTO 独立只读评审 approve + 隔离 harness 账本验证（非里程碑独立 tester PASS）。真实 Qwen4/atower/目标模型用量对账未验证；GAP-7 人类第二方安全评审仍 OPEN；真实 GitHub/oMLX 等既有未验证项维持不变。

## [0.2.1] - 2026-12-06

`0.2.1` 是 `0.2.0` 之后的补丁版本，按 [doc/RELEASING.md](doc/RELEASING.md) 由人类 release manager 以本地注解 tag `v0.2.1` 标记；尚未上传公共包索引。

### Fixed

- **`teamctl reset` 发布独立数据库**：重置生成的新库在 checkpoint 后转换为 DELETE journal mode，并对转换结果做发布前二次校验；因为 reset 只发布主库文件，保留 WAL 头会在暂存目录留下 `-wal`/`-shm` 侧车文件并让只读探测失败（`85656b1`）。

### Added

- **`teamctl reset` 集成测试**：新增 5 项端到端覆盖——正常重置、`--confirm-project` 不匹配时拒绝、journal mode 转换失败、发布前二次校验失败，以及重置只在临时根内写入、不改变仓库工作区（`tests/test_teamctl.py`）。

### Changed

- **默认 pane 布局**：团队新建成员默认使用上下排列（`launch --direction` 默认 `down`）；显式 `right` 仍可用。
- **Agent 配置**：移除 `.opencode/agents/*` 中与具体机器绑定的模型 pin，模型改由启动参数/环境配置决定（`a8e491a`）。

### Docs

- **使用指南**：新增端到端使用指南与项目优势说明（`d91295d`）。
- **恢复指南**：在最佳实践中补充“升级 → 重置 → 重启”恢复流程（`5e221c3`）。

## [0.2.0] - 2026-11-30

`0.2.0` 以本地 Git tag `v0.2.0` 标记；尚未上传公共包索引。以下条目按 M0–M6 里程碑概括当前实现，不是已发布版本的变更历史。

### Added

- **本地优先编排（M0/M1）**：以本机进程和本地状态为核心的 TeamCraft 2.0 架构、兼容边界与审计基线，不依赖云端控制面。
- **SQLite 权威状态（M1）**：Task、Attempt、Session、Event、Command 持久化到 SQLite；支持 Fresh Start 初始化、完整性检查、重复初始化与一致性备份。
- **CLI 与 Skill 集成（M1）**：保留原有 `teamctl`/Skill 工作流，并将任务、成员与责任范围操作接入 Core Command Service。
- **CEO Protocol（M1/M2）**：协议版本与 hash 的单一来源；缺失或不兼容时 fail-closed；Codex/OpenCode 共享发现契约。
- **Watcher 与安全恢复（M2）**：单 Leader 调度、持久 Command 账本、失联/失租/回执丢失的 Reconcile，以及有界尝试与安全重置。
- **Wake 队列（M2）**：唤醒消息可合并、去重、确认与恢复；Dormant CEO 不产生持续 LLM 轮询。
- **本地 API（M3）**：FastAPI/ASGI 本地接口，默认仅绑定 loopback，并提供命令分发与权限门禁。
- **Web 控制台（M3）**：任务创建、编辑、查询、依赖、优先级与 CEO/Wake 观察；SSE 以 SQLite 持久事件序号为准，支持补拉与去重。
- **Worktree 隔离与交付（M4）**：并行编码的 Worktree 生命周期、完整 Diff、Commit、Verifier，以及 local-only 与 GitHub direct-PR 交付路径。
- **Worktree 冲突与清理（M4）**：检测集成冲突，提供安全的清理流程，不自动清理脏 Worktree 或合并 PR。
- **Provider 与 Model Router（M5）**：本地优先的模型路径、Harness 能力记录与规则路由；本地服务失效时有界阻塞或按批准升级。
- **用量与预算（M5）**：记录 CEO/Worker 用量、估算值与未知值；预算计算不把未知用量当作零。
- **模板（M6）**：面向 DAG、证据与常用任务的模板化体验。
- **诊断（M6）**：状态、故障矩阵与运行诊断入口，界面只展示真实 Core 数据。
- **实验与远端评估（M5/M6）**：可复现的本地与云端对照实验；远程/多机仅以 RFC 形式评估，不在单机本地优先架构中直接实现。
- **跨 Harness 适配（M6）**：Claude Code 适配，以及 Codex/OpenCode/Claude 的跨 Harness 交接与验证材料。

### Notes

- 本条目对应 `0.2.0`（正式发布）；后续补丁版本为 `0.2.1`（见上）。
- 本条目为初始版本说明，以本地 Git tag `v0.2.0` 标记；未推送到远端，也未上传到任何包索引。
