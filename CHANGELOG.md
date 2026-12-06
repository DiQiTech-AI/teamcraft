# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式，版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

`0.2.0` 为首个正式版本（2026-11-30）；`0.2.1` 为其后的补丁版本（2026-12-06），尚未上传公共包索引。本文件只记录仓库中已经存在的能力，不补写历史日期或未发生的发布记录。发布步骤见 [doc/RELEASING.md](doc/RELEASING.md)。

## [Unreleased]

### Added

- 暂无。后续变更在此累积，发布时移入对应版本小节。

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
