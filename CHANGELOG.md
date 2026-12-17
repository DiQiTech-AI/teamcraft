# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式，版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

`0.2.0` 为首个正式版本（2026-11-30）；`0.2.1` 为其后的补丁版本（2026-12-06），尚未上传公共包索引。本文件只记录仓库中已经存在的能力，不补写历史日期或未发生的发布记录。发布步骤见 [doc/RELEASING.md](doc/RELEASING.md)。

## [Unreleased]

### Added

- **Lane A — Codex 用量计量（`17dd5d1`）**：Codex rollout 会话账本采集器（`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`）投影到 M5-04 用量维度，写入 `usage.session_binding` 事件，并以 `split_strict_advisory` 区分权威账本与 advisory worker 自报；Web 用量/节省面板仅提供 estimated `PriceSnapshot`，不硬编码节省百分比。
- **Lane B P1/P2/P3 — 终结采集与严格口径（`73ededc`、`364ce62`、`ea51baa`）**：终结用量采集（`collect_terminal_usage`/`drain_terminal_usage` + 幂等 final marker）；harness 参数化（codex/opencode/claude）；严格预算与实验口径（按 Attempt 分组的 strict projection，未证明的 worker_report 视为 advisory，pending/unavailable 记为 NULL 而非 0）。
- **Lane B B1/B2 — 云 provider attestation 与路由启动映射（`cbc71f6`、`8276663`）**：Codex/Claude 云 provider 只读 attestation（harness 账本来源、不读凭据、TTL、`ledger_attested`）；按 harness 路由的 launch argv 构建器（opencode/codex/claude 的原子 argv）。
- **Lane B B3 — 调度器云预留与 scheduled transport（`93f857f`）**：调度器云预留（`scheduler.cloud_reserved`）、Codex/Claude 的 gated scheduled transport（`launch --route --scheduled-task-id`，仅自动化 + Fake Herdr 验证；OpenCode 无 adapter）、`--scheduled-task-id` 启动路径与 staged recheck/reconcile。
- **Lane B B4 — CEO 云决策与人工接管（`7db42a2`）**：`approve_cloud_escalation` v2、`escalate_cloud_to_human`、`teamctl cloud-decide`（approve|needs-human）与 CEO 双分支规则代码（协议仍保持 1.0.0，见 Changed）。
- **Lane B Phase4 — 云 e2e 回归（`f716b47`）**：临时项目/注入时钟/Fake Herdr 的云 e2e 回归 + 安装目录离线验证。
- **Lane C — Codex worker 提交后 native session 对账与终结采集（`930ce22`）**：`record_worker_native`、`member.native_window`/`member.native_verified`/`member.native_conflict` 事件，提交后对账并触发终结采集。
- **Lane D — worker 停稳观察（`84688b3`）**：`watch.worker_settled` Wake 通知（轮询上限、submitted≠acknowledged、首次启用可能扫历史事件、每 prompt 投递至多一次）。
- **Lane E — OpenCode 只读用量 reader 与共享 worker 身份（`26ff2eb`）**：OpenCode SQLite 只读 usage reader（`read_opencode_session`，macOS `sandbox-exec`）、共享 worker 身份策略与 native 窗口/采集接入。
- **Lane E — OpenCode 2.4.1 `session_v2` schema 支持（`628348a`）**：优先按 id 读取 `session_v2`/`session_message`，旧 `session`/`message` 表回退 v1；v2 assistant 无 `tokens.total` 时按五维求和、模型取自嵌套 `model.id`/`providerID`，`session_v2.tokens_*` 仅作 `delta >= 0` 超集交叉校验；error/未完成/缺 tokens/多模型/fork 等 fail-closed；保留 v1 测试并新增 v2 合成库测试（30→32）。
- **Lane E — OpenCode 生产 exact 门禁启用（`550bebf`）**：`_PRODUCTION_VERIFIED=True` 在隔离实机验证后开启（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214，`deepseek/deepseek-flash`；真实 DB 2 条 assistant 求和 total 15919 / input 15551 / output 368 / cache 14464，自动采集记录 1 条 exact `harness_session_ledger` 用量并经隔离 HTTP Usage API 可查），并新增门禁测试（默认根解析与关闭门禁时 `reader_unavailable`）。

### Changed

- **Codex 默认 `--no-daemon`（`beea156`）**：使 Codex 的 `SessionStart` hook 在新创建的 pane 内运行，而不是继承共享 app-server daemon pane 身份。
- **Wake 忽略 `usage.*` 内部事件（`beea156`）**：用量采集事件不再进入 Wake 队列。
- **stage_reconcile 持久化 evidence（`beea156`）**。
- **CEO 协议保持 1.0.0（`67372ff`）**：B4 实现（approve_cloud_escalation v2、escalate_cloud_to_human、cloud-decide、domain 转换、Wake 去重）全部保留，但协议文件/manifest 回退到 1.0.0，1.1.0 采纳推迟至授权后的 CEO reset/reinit。
- **Usage API 自报降级为 unavailable（`dd5c937` 行为变更）**：同一 Attempt 仅有 `worker_report` 自报、无权威 harness session ledger / cloud reservation / binding 证据时，任务/项目 Usage API 的 strict 投影将其渲染为 `precision="unavailable"`、token 为 NULL（不再回退到自报 exact 值），与 strict budget/experiment 口径一致；独立 verifier 与非自报记录不受影响。

### Fixed

- **Usage API 与严格账本投影对齐（`dd5c937`）**：同 Attempt 的权威 ledger 不被 advisory `worker_report` 叠加；任务/项目 API、分组与 savings 同源。

### Docs

- **Lane A–E 正式验收登记与边界同步（2026-12-17）**：在 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 新增 §12.66，在 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 新增 §2.7，并同步 README/README.zh-CN/`doc/M2-09_WAKE_DISPATCH_STATUS.md` 的当前状态：Lane A–D 仅有自动化/Fake Herdr/开发记录（未登记独立 tester PASS）；Lane E 有 CTO 独立只读评审 approve 与 2026-12-16 隔离实机 harness 账本验证（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214；total 15919 / input 15551 / output 368 / cache 14464）；这些不并入 M2–M6 34/34 统计。

### Notes

- Protocol 1.1.0（CEO 云决策双分支）代码已落地但未启用——live CEO Attempt 仍 pin 1.0.0，待授权的 reset/reinit 后生效。
- OpenCode usage reader 的生产 exact 门禁已开启（`_PRODUCTION_VERIFIED=True`，`550bebf`），但仅经隔离 harness 账本实机验证（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214）——无独立 provider 账单对账，不能宣称与供应商计费逐 token 一致；手工 `--opencode-model` 启动无冻结 route locality 时 `locality=NULL`，不伪造本地/云端，无本地记录时不估算 savings；strict/unknown 的 NULL 语义不变。
- 云端正向派发路径已实现（Lane B B3，Codex/Claude scheduled transport），但真实云端 harness E2E、真实云端模型 token 对账与正式 transport 级 cloud-vs-mixed 对照仍未验证；B3/B4 仅由自动化测试 + Fake Herdr/注入账本覆盖，OpenCode 无 cloud transport adapter。
- Lane A–D 未登记独立 tester PASS；Lane E 有 CTO 独立只读评审 approve + 隔离 harness 账本验证（非里程碑独立 tester PASS）。真实 Qwen4/atower/目标模型用量对账未验证；GAP-7 人类第二方安全评审仍 OPEN；真实 GitHub/oMLX 等既有未验证项维持不变。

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
