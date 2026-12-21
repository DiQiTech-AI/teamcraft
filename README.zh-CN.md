<p align="right"><a href="README.md">English</a></p>

<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/TeamCraftLogoHorizontal-dark.png"><img src="assets/TeamCraftLogoHorizontal-transparent.png" alt="团匠 TeamCraft" width="560"></picture></h1>

<p align="center">
  <strong>让 AI 各司其职，协作交付。</strong>
</p>

团匠是一个基于 Herdr 的有状态开发团队编排 Skill。它先建立一名总工 CEO，再由 CEO 按任务需要组织 CTO、研发、设计、测试或自定义专家；每名成员在独立 pane 中运行，通过明确的职责、文件范围和验收证据共同完成交付。

项目当前的 Skill 技术名为 `teamcraft`。它提供了一套可执行的团队生命周期工具，而不是一个无需监督的全自动交付系统：CEO 负责拆解、派工和复核，最终集成与发布决策仍应由人确认。

## 它解决什么问题

普通的多 Agent 协作容易遇到重复派工、文件互相覆盖、失败后重复启动，以及无法判断任务是否已经发送等问题。团匠围绕这些问题提供：

- **按需组队**：默认只启动 CEO，由 CEO 判断是否需要 CTO、研发、设计、测试或其他专家。
- **Harness 与角色分离**：角色决定职责，`--kind` 选择 Herdr 支持的 Codex、OpenCode 等 harness。
- **责任范围协调**：编辑任务必须声明项目内的文件或目录范围，活动成员之间的重叠范围会被拒绝。
- **只读成员**：评审、调研和验收任务可使用 `--read-only`，不占用编辑范围。
- **状态持久化**：成员、pane 身份、责任范围和执行阶段保存在 SQLite 数据库 `.teamcraft/teamcraft.db`。
- **安全恢复**：`resume` 会核对 terminal 和原生 Agent session；结果不明确时默认只检查，不自动重复发送任务。
- **真实状态检查**：`status` 展示 `blocked`、`working`、`idle`、`done`、`unknown` 或 `missing`，避免把缓存状态当成实时状态。
- **并发保护**：运行状态变更在项目级 Leader 租约（含 epoch fencing）下以 SQLite 事务提交；成员生命周期操作另有 flock 守护，进一步降低并发创建或恢复造成的冲突。

## 与其他项目的区别

团匠不是一个通用的多 Agent 运行器，而是由几个刻意的设计选择塑造的：

- **云端 + 本地模型混合，控制成本：** 整合云端与本地模型——让能力更强的云端模型负责设计，本地模型承担编码、测试等执行性工作，在保证设计质量的同时降低 token 费用。
- **工作流可观测：** 通过本地 Web 界面实时监控每个成员的工作进展、出错情况以及需要人工处理的内容，让编排状态始终可见，而不是埋在滚动的日志里。
- **按成员隔离上下文：** 按成员拆分工作，使每个成员的 AI 上下文缓存保持精简、不溢出、不被有损压缩丢失信息；每个成员的上下文只保留与自己任务相关的内容，避免跨任务理解混乱。

## 团队结构

```mermaid
flowchart TD
    U[用户目标] --> T[teamctl 启动 CEO]
    T --> C[CEO：拆解、派工、复核、集成]
    C --> A[CTO：架构与技术风险]
    C --> D[Developer：实现与验证]
    C --> G[Designer：流程与视觉]
    C --> Q[Tester：验收与证据]
    C --> X[Custom：自定义职责]
    A --> R[变更、测试与风险证据]
    D --> R
    G --> R
    Q --> R
    X --> R
    R --> C
    C --> H[人工确认最终交付]
```

| 角色 | 主要职责 |
| --- | --- |
| CEO | 理解需求、规划、组建团队、分配任务、复核证据、集成与交付判断 |
| CTO | 架构、接口、技术取舍和风险 |
| Developer | 在已分配范围内实现并验证 |
| Designer | 产品流程、交互、视觉规范和设计资产 |
| Tester | 验收覆盖、问题复现和验证证据 |
| Custom | 通过 `--responsibility` 定义部署、文档、安全等其他职责 |

## 环境要求

- macOS 或 Linux。当前实现使用 Python 的 `fcntl` 文件锁，不支持原生 Windows。
- Python 3.10 或更高版本。
- 已安装 Herdr CLI，并从 Herdr pane 内运行；环境中应有 `HERDR_ENV=1` 和 `HERDR_SOCKET_PATH`。
- 至少一种 Herdr 支持的 Agent harness，其可执行文件需要位于 `PATH` 中。
- 使用内置 OpenCode 角色时，需要安装 OpenCode，并准备可用的模型 provider。
- 可选：仅当需要运行本地 API（`teamcraft/api/`：M3-01 安全壳，及已实现的 M3-02 Query、M3-03 SSE、M3-04 Command 路由与内置 M3-05 Web 控制台）时，需要 `fastapi` 和 `uvicorn`。

仓库中的示例配置使用本地 oMLX：

```text
provider: omlx
baseURL: http://127.0.0.1:8000/v1
model: omlx/Qwen3.8-Flash-Next-oQ4e-mtp
```

这只是当前开发机器的配置，不是团匠的固定依赖。

## 安装到项目

克隆团匠仓库，然后从克隆的仓库运行安装脚本：

```bash
git clone https://github.com/DiQiTech-AI/teamcraft.git
cd teamcraft
bash scripts/install.sh --target /path/to/project
```

省略 `--target` 时，安装脚本使用当前工作目录：

```bash
bash scripts/install.sh
```

可以先预览变更而不写入文件：

```bash
bash scripts/install.sh --target /path/to/project --dry-run
```

安装脚本会复制 `teamcraft` 运行 Skill、共享的 `teamcraft-ceo` 协议 Skill、六个 OpenCode 角色配置、精简 CEO 入口和示例模型配置，同时还会在 `.claude/skills/` 下安装这两棵 Skill 树的字节一致受管副本，使 Claude Code 加载同一协议，并生成一个指向这些 Skill 的精简受管 `CLAUDE.md`；受管 `CLAUDE.md` 带 TeamCraft 受管标记，仅在 `--force` 时升级。只有缺少 `opencode.json` 时才会创建该文件，已有的 `opencode.json` 始终保留。脚本会保留目标项目 `.gitignore` 原有内容并补充运行目录规则。脚本不会创建或编辑 `AGENTS.md`，也绝不会替换用户自有的 `CLAUDE.md` 或 `opencode.json`：没有受管标记且内容不同的 `CLAUDE.md` 即使带 `--force` 也会在预检阶段失败。

默认情况下，如果已存在的托管文件内容不同，安装会报错且不会覆盖。若 `.opencode/agents/teamcraft-ceo.md` 是用户自有配置，即使使用 `--force` 也会保留并在预检时报错。只有确定要替换团匠管理的 Skill、角色或模板文件时才使用 `--force`；CEO 入口必须带有团匠管理标记才能替换：

```bash
bash scripts/install.sh --target /path/to/project --force
```

`--force` 也绝不会覆盖已有的 `opencode.json`、用户自有 CEO 入口或用户自有 `CLAUDE.md`。相同内容可以安全重复安装，结果保持幂等。安装脚本不会安装依赖、访问网络、安装或探测 Claude Code 二进制，也不会修改全局配置。

`teamcraft-ceo` Skill 供 Codex、OpenCode 和 Claude Code 共用。Codex 和 OpenCode 从 `.agents/skills/` 发现它；Claude Code 从安装器管理的字节一致副本 `.claude/skills/teamcraft-ceo/` 发现。唯一协议位于 `references/CEO_PROTOCOL.md`，版本和正文精确 UTF-8 字节的 SHA-256 由 `references/protocol.manifest.json` 固定，安装器在写入前对任何协议版本或 hash 漂移 fail-closed。若当前 Attempt 绑定的协议无法恢复或校验，必须停止并请求人工处理。

M6-07 于 2026-11-28 关闭。Claude Code 2.1.332 使用本地非云端后端通过 local-only 验证（`prompt_ack=unknown`，无 host-trusted receipt）。2026-12-21 在隔离项目完成 E1/E2 直接 CLI 发现测试和 E3–E6 正式成员验证。Claude Code 2.1.348 担任 CEO，CTO/Dev 使用 agy 1.6.1（`gemini-4-neon-medium`）。CTO 只读检查后取消，Dev 完成 `local_only` 交付。同日 E7/E8 补跑通过（§12.75），real/mock 分栏，协议 7/7 MATCH、0 DRIFT。E3–E6 证据绑定 2.1.348。2.1.353 通过 E1/E2 最小发现复验（§12.76），并在用户授权后作为主项目真实 Claude worker 运行。其单根分支 transcript 经 §12.82 的 DAG 与遗留元数据修复后完成采集，exact harness-ledger 记录已在主 Web 控制台可见。TeamCraft 的 Claude cloud transport、真实云端 attestation contract E2E、独立账单对账及正式 cloud-vs-mixed 对照仍 PENDING。运行时兼容门保持关闭，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空。GAP-7 仍为 OPEN。 [M6-07](doc/M6_07_CLAUDE_ADAPTER.md) · [§12.47/§12.48, §12.74–§12.76, §12.82](doc/TEAMCRAFT_2_0_M0_REVIEW.md)

[A4 reader 设计评审（§12.77）](doc/TEAMCRAFT_2_0_M0_REVIEW.md) 后，团队采用 D1–D4 方案 A。§12.79 记录了 Slice 1 真实格式 Phase-1 reader 的实现。离线验收和本机 2.1.348、2.1.353 真实样本只读 smoke 均通过。Phase-2（§12.80）已离线验证 Claude worker 的 Attempt 终结用量采集、Classic/Next 界面显示和输入输出 token 预算扣减。Claude CEO 仍沿用 wake 投影。§12.81 记录了早期隔离项目 smoke。§12.82 记录用户授权的主项目 Claude Code 2.1.353 worker，其 exact `harness_session_ledger` 用量在分支 DAG 修复后重采集，并在 Classic Web 控制台可见。§12.83 补充了独立浏览器提交证据、Usage token 单位/分页和模型费用界面，不会打开任何 Claude 门禁。**A4 仍为 PENDING**，独立 harness 与云路由门禁均关闭。独立人类安全复审与签字尚未完成，云 E2E 与账单对账均待用户明确授权预算。

安装完成后：

1. 如果安装脚本创建了 `opencode.json`，请按目标机器修改 provider、`baseURL` 和模型。如果项目原本已有该文件，请手工检查；安装脚本不会改动它。
2. 如果使用其他模型，还需要同步修改已安装的 `.opencode/agents/herdr-*.md` 中的 `model`。
3. 从目标项目根目录确认 OpenCode 能加载配置：

```bash
opencode
```

退出试运行后，在 Herdr 中进入目标项目根目录。可用以下命令确认当前环境和本机 Herdr 语义：

```bash
test "$HERDR_ENV" = "1"
herdr --skill
```

### OpenCode V2 模型选择和帮助命令

用 TeamCraft 的 `--opencode-model PROVIDER/MODEL` 为新建的 OpenCode V2 成员指定模型。TeamCraft 会在提交任务前应用该窗格的本地模型/角色配置，无需额外启动参数：当前 OpenCode 已不再支持 `--standalone`。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer --kind opencode --name developer --direction right \
  --opencode-model deepseek/deepseek-flash --read-only \
  --task "确认角色和模型，然后等待派工。"
```

如果文件系统沙箱阻止 `opencode --help` 打开日志，可以为这条命令单独使用临时数据目录。

```bash
probe_dir="$(mktemp -d)"
XDG_DATA_HOME="$probe_dir" opencode --help
```

## 快速开始：建立一个 OpenCode 团队

下面的例子让 CEO 负责实现一个纯 HTML 待办页面。无需额外参数：当前 OpenCode 已不再支持 `--standalone`，`teamctl` 会自动以 `--auto` 启动 OpenCode：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role ceo \
  --kind opencode \
  --name ceo \
  --task "交付一个纯 HTML 待办页面。按需创建研发和只读测试成员，为每项任务写明验收标准，复核结果后汇报。"
```

`teamctl` 会在当前 Herdr tab 中创建 sibling pane、加载 `herdr-ceo` OpenCode 角色并提交任务。CEO 随后可以通过同一个 `teamcraft` Skill 创建所需 worker。

例如，CEO 创建研发成员时可以执行：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer \
  --kind opencode \
  --name web_dev \
  --ownership 'examples/todo/**' \
  --task "实现无外部依赖的待办页面；验收：可新增、完成和删除事项。"
```

再创建一名不修改文件的验收成员：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester \
  --kind opencode \
  --name acceptance \
  --read-only \
  --task "按需求验收待办页面并报告证据，不修改项目文件。"
```

## Ownership 与只读任务

每个会编辑文件的非 CEO 成员都必须声明至少一个 `--ownership`：

```bash
--ownership 'src/api/**'
--ownership 'tests/api/test_users.py'
```

- 路径必须相对于项目根目录。
- 支持精确文件或以 `/**` 结尾的目录范围。
- 不支持其他通配符、绝对路径和 `..` 路径穿越。
- 活动编辑成员的相同、父级或子级范围不能重叠。
- `--read-only` 成员不能同时声明 `--ownership`。

Ownership 是协作元数据，用来防止派工范围冲突；它不是操作系统级的文件访问隔离。CEO 和最终审阅者仍需检查成员实际改动。

## 查看、恢复和归档

查看团队及成员实时状态：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py status
```

恢复未完成的创建流程，默认只检查，不重复提交任务：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev
```

检查后确认任务从未执行或确实需要重发时，再明确选择：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --prompt-action send
```

如果任务已经送达，可跳过重发：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --prompt-action skip
```

当 pane split 的结果不明确时，先查看当前布局。只有确认没有创建 pane 后才重试：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --split-action retry
```

验收完成后归档任务并释放 ownership：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py complete web_dev
```

仅释放责任范围而不标记完成：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py release web_dev
```

`complete` 和 `release` 都不会关闭 pane 或终止 Agent。成员处于 `working`、`blocked` 或 `unknown` 时会拒绝操作；`--force` 只应在人工确认该成员不会继续产生冲突修改后使用。

## 恢复、有界重试与安全重置

对停滞或结果不明的 Task 记录明确的人工决定，任何情况下都不会自动重发：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-request \
  --task-id TASK_ID --action wait --actor human --reason "等待成员" \
  --idempotency-key wait-TASK_ID-1
```

`--action` 支持 `wait`、`cancel`、`reconcile`。针对 Watcher 记录的无进展或超时事件发起升级：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-timeout \
  --attempt-id ATTEMPT_ID --trigger-event-id EVENT_ID
```

请求经核验的取消、在核对 Herdr 事实后结算歧义 Command，或申请经批准的有界重试：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-cancel web_dev \
  --actor human --reason "人工取消" --idempotency-key cancel-web_dev-1
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-reconcile web_dev \
  --command-id COMMAND_ID --resolution finished \
  --actor human --reason "已核实 pane 事实"
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-retry \
  --task-id TASK_ID --actor human --reason "批准重试" \
  --idempotency-key retry-TASK_ID-1
```

超时本身不会停止或重启 Agent。`UNKNOWN` Attempt 持续占位，新 Attempt 必须经批准且在 Task 的 `max_attempts`（默认 3）内重试。

对 `needs_human` 任务，可使用以下命令或 API action `human_reconcile`（不传 `attempt_id`）。任务不能有占用中的 Attempt。`ready` 要求 0 Attempt 且所有依赖均为 DONE。已有 Attempt 时重试请用 `recovery-retry`。`blocked` 和 `failed` 均允许已有终结的 Attempt。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-reconcile-needs-human \
  --task-id TASK_ID --expected-version TASK_VERSION --resolution ready \
  --actor human --reason "review complete" --idempotency-key reconcile-TASK_ID-1
```

若旧版 ship Task 已停在 `VERIFYING`，且其最新 finished Attempt 产生于
WorkerReport 与 M4 证据链落地之前，先明确登记“结果缺失”，再单独批准重试：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-legacy-incomplete \
  --task-id TASK_ID --attempt-id ATTEMPT_ID --expected-version TASK_VERSION \
  --actor human --reason "旧 Attempt 没有报告或交付证据" \
  --idempotency-key legacy-incomplete-ATTEMPT_ID-1
```

该 fenced 操作仅接受最新的 finished ship Attempt，且要求不存在最终
WorkerReport、Worktree Verification、Verification、Approval、Worktree 分配或
交付证据，也不存在绑定该 Attempt 的未结算 Verification/Delivery Command。
它保留原 Attempt，只写入审计 Command/Event，并仅将
`VERIFYING` 转为 `NEEDS_HUMAN`。之后的 `recovery-retry` 会再次核对这些缺失
事实才转为 `READY`；它不会创建 Attempt，也不会宣称旧交付成功。顺序固定为：
登记缺失结果 → 独立批准重试 → 如需则更新 Task policy → 正常派发新 Attempt；
policy 的版本递增会有意使旧恢复证据失效。

若要从干净运行状态重新开始，`reset` 会先用 SQLite 在线备份把当前数据库归档到 `.teamcraft/archive-*`，再创建空数据库。它要求传入精确解析后的项目根，且绝不导入、移动或删除旧 JSON 状态：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py reset \
  --confirm-project /absolute/path/to/project
```

## CEO bootstrap 身份对账

若 harness 在 bootstrap Prompt 后的有界核对窗口内未上报 CEO 的 native Session，初始化保持 `UNKNOWN`，派工门禁继续阻断。先检查、再显式选择，任何环节都不会自动重发：

```bash
# 确认持久化投递记录已显示 submitted 的 Prompt（不重发）
python3 .agents/skills/teamcraft/scripts/teamctl.py prompt-reconcile-submitted ceo \
  --command-id COMMAND_ID --actor human --reason "已核对投递证据"

# 绑定 harness 迟到上报的 native Session
python3 .agents/skills/teamcraft/scripts/teamctl.py ceo-reconcile-native-session ceo \
  --actor human --reason "native session 已可见"

# 最后手段：显式非可移植 live-process 绑定——同一 pane/terminal、
# 同一 PID 启动时间指纹、同一 Herdr socket；Scheduler 与 Wake 仍然阻断
python3 .agents/skills/teamcraft/scripts/teamctl.py ceo-reconcile-live-process ceo \
  --actor human --reason "操作者已在 pane 内核实当前进程"
```

## Wake 队列（手动操作）

事件持久化在 SQLite 中并按窗口合并为 Wake 记录；Prompt 只是信号。以下命令用于手动操作队列，CEO 自动启动默认关闭：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-status --state pending
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-dispatch
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-ack \
  --wake-id WAKE_ID --through-seq SEQ --session-id NATIVE_SESSION_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-process --wake-id WAKE_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-reconcile --wake-id WAKE_ID \
  --resolution submitted --actor human --note "已核对 pane 记录" \
  --evidence-json '{"observed": "..."}'
```

投递结果不明的 Wake 会转为 `unknown`，绝不自动重发；`--resolution not-submitted` 会阻断该 Wake 而不触发重发；确认（ack）必须携带 Wake 提示中打印的 native CEO Session ID，确认游标单调递增。真实 Herdr 投递已复现到 runner 级 `submitted`/`delivered`（§12.54），但 **CEO 未 ack**（`ceo_acknowledged=false`、`acknowledged_seq=0`）；重启恢复未单列验证，身份漂移仅部分复现（旧 session-id 重放在身份 gate 即被拒、零 prompt 发送、无重发）；auto-start 保持关闭。云端正向派发已通过带门禁的 scheduled transport 实现：Codex/Claude 由 Lane B B3 承担（§12.66），OpenCode 自 2026-12-18 的本地提交 `8a30725`（§12.70）起接入，且仅限精确的 `deepseek/deepseek-flash`。Claude attestation reader 与 OpenCode cloud transport adapter 已实现，但在 §12.70 时仅经离线/Fake Herdr/合成 DB 验证。§12.73 新增 Codex 和 OpenCode 真实通过样本，Claude 和正式对照仍 PENDING。见 [`doc/M2-09_WAKE_DISPATCH_STATUS.md`](doc/M2-09_WAKE_DISPATCH_STATUS.md)。

## Report-only 验证与审批

M2 验证器只执行由人工明确批准并持久化到项目中的 argv。参数按独立 argv 元素配置，不接受 shell 命令字符串；对已完成的 scout Attempt 执行：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py verifier-configure \
  --executable python3 --arg=-m --arg pytest --arg=-q \
  --rules-version tests-v1 --actor human --idempotency-key verifier-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py verify \
  --attempt-id ATTEMPT_ID --idempotency-key verify-ATTEMPT_ID-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-status --task-id TASK_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-artifact --verification-id VERIFICATION_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-approval \
  --verification-id VERIFICATION_ID --decision accept \
  --actor human --reason "接受报告" --idempotency-key approve-VERIFICATION_ID
```

执行使用 `shell=False`。有界 stdout/stderr 报告工件及 SHA-256、退出码、argv、规则版本和验证器配置版本以不可变记录保存在 SQLite。项目没有配置验证命令时不会得到 PASS。Brief 和最终 WorkerReport 保留不可变的派发时 Task 版本；Verification 另行记录 `worker_reported_done` 后 Task 的当前版本，以及 Attempt identity、Brief digest、最终 WorkerReport identity/digest。Approval 绑定这组完整证据，并在项目 Leader 事务中复核后才能将 scout Task 置为 DONE。之后 Task、Brief、WorkerReport、报告工件或验证策略发生变化都会使证据过期；已完成 scout 的 Task 证据或验证策略变化会重新打开该任务。同一幂等键的重复决定返回原记录；需要新决定时必须生成新的 Verification。普通 ship 在 M4 Worktree/Commit/Diff 证据完成前保持 VERIFYING/NEEDS_HUMAN，M2 不会把报告当成交付。

## Local-only Commit/Diff 交付（M4-04 — 2026-11-14 独立验收通过）

对于执行策略为 `delivery=local_only` 且已完成的可写 ship Attempt，M4-04 只会在该 Attempt 已登记的 `tc/<task>/<attempt>` Worktree 中创建本地 Commit。Git 副作用前，Core 先持久化带 fencing 的 Command，并复核 Worktree identity 与完整 Ownership Diff Gate。随后形成的 ship evidence 绑定 Task/Attempt/Brief 与最终 WorkerReport 版本、精确 Commit SHA/分支、base-to-Commit 完整 Diff digest 与有界 artifact，以及当前通过的 M4-03 verifier profile/config 证据。Worker 完成、Verifier PASS、ship evidence 与人工接受仍是相互独立的事实。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py commit-create \
  --member DEV_MEMBER --idempotency-key commit-ATTEMPT-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py ship-evidence \
  --member DEV_MEMBER --idempotency-key ship-ATTEMPT-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-status \
  --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-diff \
  --member DEV_MEMBER --ship-evidence-id SHIP_EVIDENCE_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-accept \
  --member DEV_MEMBER --ship-evidence-id SHIP_EVIDENCE_ID \
  --commit-sha COMMIT_SHA --branch ATTEMPT_BRANCH \
  --actor human --reason "接受精确的本地 Commit" \
  --idempotency-key accept-SHIP_EVIDENCE_ID-v1
```

若 Git 已完成而 Commit 回执丢失，`commit-reconcile --member DEV_MEMBER --command-id COMMAND_ID --actor human --reason "按已观察的 Git 事实对账"` 只会在已登记 Worktree、native Session 与持久 Event 事实能精确证明时收养该 Commit，绝不会再创建一个替代 Commit。`delivery-reject` 记录明确拒绝且不完成 Task。Commit/分支、Task 版本、策略、verifier profile/config、Diff 或 Worktree identity 任一漂移，都会使旧 evidence 或 Approval 失效。只有回显并接受证据绑定的精确 Commit 和分支，才可把 `local_only` Task 从 VERIFYING 转为 DONE。

认证 API 通过 `POST /api/v1/attempts/{attempt_id}/delivery/commit`、`POST /api/v1/attempts/{attempt_id}/delivery/ship-evidence`、`POST /api/v1/commands/{command_id}/delivery/reconcile` 与 `POST /api/v1/ship-evidence/{ship_evidence_id}/approval` 暴露同一套 Core 操作；只读视图为 `GET /api/v1/tasks/{task_id}/delivery`、`GET /api/v1/attempts/{attempt_id}/delivery`、`GET /api/v1/ship-evidence/{id}` 与 `GET /api/v1/ship-evidence/{id}/diff`。写入继续遵守 bearer、Origin/CSRF、`Idempotency-Key`、适用的 expected-version 与短 Leader lease 门禁。请求模型只接受 opaque id、预期 Task 版本、精确 Commit/分支回显与有界文本，客户端无法传入 Git argv、路径或 shell 片段。report-only/scout 审批仍使用 `/api/v1/verifications/{id}/approvals`。M4-04 本身不执行 push、merge、部署或 Worktree 删除；受限的 direct-PR 流程见下节。

## GitHub direct-PR 交付（M4-05 — 2026-11-15 独立验收通过）

direct-PR 只由显式、封闭的 Task 策略启用，仓库和 intended base 均无隐式默认值：

```json
{
  "delivery": "direct_pr",
  "direct_pr": {
    "repo": "owner/repository",
    "base": "main",
    "merge_method": "squash"
  }
}
```

Core 在写入任何 Command 或 Event 前探测 `gh` 可执行文件及认证账户；缺少 `gh` 或认证时返回 blocked 结果且不留下持久记录。prepare 随后复核 M4-04 Commit/Verifier 证据，只 push 已登记的 `tc/<task>/<attempt>` 分支，并为精确 head 与 intended base 创建或收养唯一的 open PR。远端存在外来 head 时不会 force-push，`main`、`master` 等受保护 head 分支会被拒绝。

每次观察到的 PR 都以精确 head SHA/head 分支、base ref/SHA、mergeability、check rollup、policy digest、Commit evidence、Task/Attempt/Brief、最终 WorkerReport 和带 fencing 的 Command 持久化。只有 PR 仍 open、可合并且所有检查通过，Task 才从 VERIFYING 进入 READY_TO_MERGE；创建或同步 PR 绝不直接完成 Task。幂等键重放、创建回执丢失和已存在匹配 PR 都收敛到同一份证据，不重复开 PR。

merge approval 是独立的人工决定，绑定精确 PR number、head SHA、base、intended base、check digest、policy、Task version 和 PR evidence digest。带 fencing 的 merge Command 在副作用前再次读取 live facts；head/base/check/policy 漂移、新 PR observation 覆盖旧证据、intended base 错误或 Leader/Task 证据过期都会使 Approval 失效。只有回读证明获批 PR 已合并到配置的 intended base，Task 才记为 DONE；创建或合并回执不明时保留为可按事实对账的状态。direct-PR 路径不会 push 受保护主分支、删除 Worktree 或执行 M4-06 冲突清理。

认证 API 接线使用 `POST /api/v1/attempts/{attempt_id}/delivery/pr` 准备/收养 PR，使用 `POST /api/v1/tasks/{task_id}/delivery/pr/sync` 刷新 live facts，使用 `POST /api/v1/pr-evidence/{pr_evidence_id}/approval` 记录绑定的人工决定，使用 `POST /api/v1/pr-evidence/{pr_evidence_id}/merge` 执行 fenced merge，并以 `POST /api/v1/commands/{command_id}/delivery/pr/reconcile` 对账创建/同步/合并的歧义回执。既有 task/attempt delivery 读视图会包含 PR evidence、Approval、merge evidence 与 freshness，但不暴露本地 Worktree 路径。这些路由继承 bearer、Origin/CSRF、`Idempotency-Key`、有界请求模型和短 Leader lease 门禁。

对应的 runtime adapter 通过六个 `teamctl` 命令暴露：`pr-prepare`、`pr-sync`、`pr-status`（`--offline` 只读持久事实，不做 live GitHub 复核）、`pr-approval`、`pr-merge` 与 `pr-reconcile`。会产生变更的命令先解析已登记 member/Attempt 并取得项目 Leader lease，再调用同一套 Core 函数；调用者无法传入任意 Git 或 `gh` argv。

最终本机定向运行 `python3 -m unittest discover -s tests -p 'test_*_m405.py'`，**83 项 M4-05 测试全部通过**：Core adapter/domain/delivery 67 项，API 7 项、runtime adapter 4 项、CLI 4 项、离线 bundle 1 项。仓库最终全量运行 **988/988 tests、退出码 0**。独立 tester 复核实现与定向安全矩阵后给出 PASS 建议，因此 M4-05 登记为独立验收通过。tester 较早的一轮仓库全量在既有 M4-04 API verifier 测试夹具中出现一次负载诱发的超时，并非 M4-05 断言失败；仅把测试夹具 timeout 从 10 秒放宽到 30 秒，未改生产代码，随后 `test_api_m404.py` 连续两次 27/27 通过，最终全量亦 988/988 通过。该轮不声称真实 GitHub 集成，也不声称 GitHub Actions 结果；当时 GitHub Actions 被记录为未运行，§12.65 以 run `46279978536`（4/4 全绿）为准——它只覆盖离线 unittest/skill 套件与安装/打包检查，因此真实 GitHub 网络/认证集成仍未声称。（当前 CI 基线见 §12.69。）

## Worktree 集成冲突与安全清理（M4-06 — 2026-11-26 独立验收通过）

在 shipped 交付物收尾前，团匠必须先证明记录 base 与 live Worktree 之间不存在 base 漂移或合并冲突，且已完成的 Worktree 只能通过完整、证据门控的清理路径删除。M4-06 增加 Core 集成检查与唯一的受控 Worktree 删除面。它绝不 merge、绝不强制覆盖、绝不部署，并且——与 M4-06 roadmap 一致——**不新增 HTTP API 面（延期至 M6-02）**、无 Schema 变更（全部状态走 append-only 事件流）。

六个 `teamctl` 命令解析已登记 member/Attempt 并调用同一套 Core 函数：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-check --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-ensure --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-status --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup-status --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup-reconcile --member DEV_MEMBER
```

`integration-check` 比较记录 base 与 live HEAD（`detect_base_drift`），并用 `git merge-tree --write-tree` 在纯内存中探测合并冲突，返回 `clean`/`fast_forward`/`ancestor`/`empty`/`conflict`/`unknown`。`integration-ensure` 幂等创建显式 `itg-` 前缀集成 Task，绑定单一 `integration_required` 事实。`integration-status` 读取持久集成状态。`worktree-cleanup-status` 只评估清理资格、无副作用；`worktree-cleanup` 执行带 fencing 的顺序（Leader lease → 资格矩阵 → 证据重推 → 受控删除）；`worktree-cleanup-reconcile` 采纳 crash-after-effect 结果。

安全语义：

- 冲突绝不 merge/覆盖，Worktree 与已记录事实保持原样。
- 脏现场、未交付 commit、外来 Worktree identity、未审批、delivery Task 未 DONE 或已 stale 的 Worktree 一律保留；任何拒绝都保留现场并写 `worktree_cleanup_refused` 审计事实。
- 仅当 Worktree 处于 CLEANABLE、delivery Task 已 DONE 且交付证据（Commit/Verifier/Approval）齐全时才可清理，删除前再次复核精确 Worktree identity、工作区完全干净、无未交付 commit 与 branch tip。
- `finalize_cleaned_worktree` 是唯一删除面：只运行 `git worktree remove`，绝不传 `--force`，branch 与 commit 始终保留。
- 若崩溃时 Worktree 已被删除，`worktree-cleanup-reconcile` 采纳已发生的结果而非重跑。

M4-06 写入的审计事件 kind：`integration_check`、`integration_required`、`worktree_cleanable`（M4-02）、`worktree_cleaned` 与 `worktree_cleanup_refused`。

## 使用其他 Harness

角色和 harness 是独立的。将 `--kind opencode` 换成当前 Herdr 支持的其他类型即可，例如：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester \
  --kind codex \
  --name api_review \
  --read-only \
  --task "运行 API 验收测试并报告失败证据，不修改文件。"
```

`teamctl` 会先检查 Herdr 的 kind 列表和对应可执行文件。OpenCode 会额外加载项目中的 `.opencode/agents/herdr-*.md` 角色配置；其他 harness 通过任务提示接收角色、职责和 ownership。

## 项目结构

```text
.
├── .agents/skills/teamcraft/
│   ├── SKILL.md                 # Skill 规则与操作指南
│   ├── scripts/teamctl.py       # 启动、状态、恢复和归档工具
│   └── tests/test_teamctl.py    # 回归测试
├── .opencode/agents/            # CEO、CTO、研发、设计、测试和自定义角色
├── teamcraft/                    # Python Core 边界（存储、领域、Scheduler、Watcher、验证、Wake）
│   └── api/                    # M3-01 安全壳，挂载 M3-02 Query、M3-03 SSE、M3-04 Command 路由（api/web/ 内置 M3-05 Web 控制台）
├── pyproject.toml                # 包元数据、Python 3.10+ 边界、API 依赖与随包分发的 Web 控制台资产
├── examples/team-demo/          # 实机协作示例
├── scripts/install.sh           # 项目本地安装脚本
├── opencode.example.json        # 可复制的 OpenCode/oMLX 示例配置
└── PROGRESS.md                  # 实现与实机验证记录
```

`.teamcraft/` 是本地运行目录，保存 SQLite 数据库、锁、日志、reset 归档目录以及 API session token，已被 Git 忽略。状态绑定创建它的 Herdr socket 会话，不会自动迁移到新的 Herdr server session。若存在 `.herdr-team/state.json` 或非空 `.teamcraft/state.json`，CLI 会在任何 Herdr 调用或新数据库写入前停止，不会自动迁移、移动或删除旧 JSON。

## 本地 API 安全壳（M3-01 已完成）

`teamcraft/api/` 是 Query（M3-02）、SSE（M3-03）、Command（M3-04）路由共同挂载的 HTTP 安全壳，所有路由继承同一套 guards。服务默认绑定 `127.0.0.1:8765`；除非显式传入 `--allow-non-loopback`，其他绑定一律拒绝：

```bash
pip install -e .
python3 -m teamcraft.api --project-root /path/to/project --print-token
```

首次启动会在 `.teamcraft/api/session-token` 生成随机 session token（目录 `0700`、文件 `0600`）。除公开的健康/静态路径外，所有请求必须携带 `Authorization: Bearer <token>`；写方法还要求 `X-CSRF-Token: <token>`，且 `Origin` 需同源或在可重复传入的 `--origin` 白名单内。`GET /api/v1/health`、`/api/v1/health/live`、`/api/v1/health/ready` 无需 token 即可访问，并区分进程存活与依赖就绪：任一注册依赖为 `down` 或 `unknown` 时 readiness 返回 `503`；聚合状态对 down 使用 `degraded`，只有 unknown 而没有 down 时保留明确的 unknown 状态。`--rotate-token` 会更换当前 token（旧 token 立即失效）；静态资源默认是内置的 M3-05 Web 控制台（可用 `--static-root` 覆盖目录，`--no-web-ui` 关闭控制台），一律被限制在对应目录内（拒绝路径穿越、symlink 越界、隐藏文件与目录浏览）。

读端点不会因单条损坏的账本记录而变成一个不透明的 `500`。某条不再能自证（malformed 或 digest 不符）的 attempt capability 快照（`attempt.capability_snapshot`）或 usage 记录，属于类型化的完整性冲突：统一的查询错误处理器将其映射为 `409 CONFLICT`（`code: "CONFLICT"`），而不是未处理的服务端错误。当单条坏记录本会拖垮整个视图时，控制台选择降级而非失败：`GET /api/v1/attempts/{id}` 返回 `200`，仅该 attempt 的 `capability_snapshot: null` 并附带 `capability_error` 标记；usage 列表端点跳过坏记录并报告 `corrupt_records` 计数——因此单条坏记录不会让控制台界面崩溃。

## Command API 与调度闸门（M3-04 — 已实现，经自动化测试验证）

认证写入面（`teamcraft/api/command.py`，由 `python3 -m teamcraft.api` 挂载）暴露的 Task 生命周期与控制操作全部经既有 Core 服务执行——与 CLI 走完全相同的转换：

- **Applied 操作**（`POST /api/v1/tasks`、`PATCH /api/v1/tasks/{id}`、依赖增删、`POST /api/v1/tasks/{id}/commands` 的 `pause`/`resume`/`cancel`（无占用 Attempt 时）/`retry`、`POST /api/v1/tasks/{id}/policy`、`POST /api/v1/scheduler/pause|resume`、`POST /api/v1/verifications/{id}/approvals`）返回 `200` 且 `execution: "applied"`：持久 Command 与状态转换在同一事务内 `confirmed`，每次写入都能沿 Command/Event 追溯。
- **Recorded 操作**（取消被占用 Attempt、`wait`/`reconcile`、`POST /api/v1/ceo/commands` 手动 CEO Wake 请求）返回 `202`：只落盘带 TTL 的持久 Command 与审计事件，自身绝不发 Prompt、派工或 admit——由带 fencing 的 runtime 消费。排队的 `ceo.wake_request` 事件会在下一次 scheduler tick 被折叠为普通 Wake candidate；API 不可能造成 Wake 风暴。
- **参与 Leader fencing 而非绕过：** retry/approval 档经正常协议取自身短租约（`teamcraft-api`）；当 live runtime Leader 持有 scope 时请求以 `409` 失败并带 `details.reason_code: "LEADER_BUSY"`（或 `"LEADER_STALE"`），且不写任何数据。Task 与 scheduler 的 pause/resume 完全不触碰 `leader_lease`。
- **持久 gate（schema v15）：** `tasks.paused` 使任务离开 `ready_queue` 并被 `create_attempt` 硬拒（`TASK_PAUSED`）；`tasks.execution_policy_json` 持久化封闭策略集（`delivery` ∈ report_only/local_only/direct_pr/ship、`router`、`verifier`、`timeout_seconds` 1–3600、`max_attempts` ≥1，且 `max_attempts` 镜像到 dispatcher 实际执行的列）；`scheduler_controls` 在项目级延迟所有 NEW 派工（`scheduler_paused`），但不窃取租约。Task pause 的 CAS `version` bump 会使绑定旧证据的 PENDING command 自动过期。
- **幂等与统一错误：** 所有写请求要求 `Idempotency-Key`；同 key + 完全相同内容以 `replayed: true` 重放同一 command id，内容不同则 `409` 冲突。错误统一为 `code/message/details/request_id` 结构，覆盖认证、校验、404、版本冲突、环检测、租约竞争与存储记录完整性冲突（`409 CONFLICT`）。

`teamctl` 对同一数据库以相同的幂等、版本、拒绝与无租约语义覆盖同一组操作：`create-task`、`edit-task`、`set-priority`、`add-dependency`、`remove-dependency`、`task-pause`、`task-resume`、`task-policy`、`scheduler-pause`、`scheduler-resume` 与 `wake-request`（recorded 档；多数另有 `task-*`/`dependency-*`/`ceo-*` 别名）。Command 审计事件全程可按项目追溯：项目级命令携带显式 `project_id` 证据戳（M3-04 起为允许的证据键），因此即便尚未存在 Task 绑定，每条 `command.submitted/claimed/confirmed/expired` 事件都能经项目解析（见 `tests/test_teamctl.py` 与 `tests/test_api_m304.py`）。

未声称的部分：delivery/router 策略的*执行*语义属 M4；取消被占用 Attempt 只持久记录、由带 fencing 的 runtime executor 执行；以上全部仅有自动化测试验证，且当时本工作树未做真实浏览器/E2E。GitHub Actions 当时同样被记录为未运行；§12.65 以 run `46279978536`（4/4 全绿）为准，它只覆盖离线 unittest + skill 套件与安装/打包检查——不覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用。（当前 CI 基线见 §12.69。）

## 后台项目运行台

在已安装 TeamCraft 及 API 依赖的环境中，从项目目录启动后台进程：

```sh
python -m teamcraft.supervisor start
python -m teamcraft.supervisor status
```

打开[项目运行台](http://127.0.0.1:8765/static/next/index.html)，在连接面板输入当前项目的本地令牌，令牌保存在 `.teamcraft/api/session-token`。同一服务保留[经典控制台](http://127.0.0.1:8765/static/index.html)及其原有操作入口。已有前台 API 服务也可以同时提供两套页面。如需在原进程旁试用新版后台，可用 `start --port 8766`，在访问地址中使用相同端口。

成员视图分别展示会话观测、任务状态、启动配置模型和用量账本中的模型。里程碑按归属任务的验收状态计算进度，任务依赖来自现有 DAG。项目计划写入 v17 事件表。关闭页面后服务继续运行。`python -m teamcraft.supervisor logs` 查看日志，`python -m teamcraft.supervisor stop` 停止本项目的后台实例。

默认启动模式只观测成员并展示已有通知。要启用自动通知，在已初始化 CEO 的 Herdr 项目中，先停止受管实例，再执行 `python -m teamcraft.supervisor start --dispatch-wakes`。后台使用项目内的 `.agents/skills/teamcraft/scripts/teamctl.py` 核对会话身份，按 Leader 租约投递，CEO 显式确认后才显示为「已确认」。后台投递结果不明确时，可在经典控制台查看 Wake 对账记录。默认观测周期为 5 秒，可用 `--observe-interval` 调整。

启用 `--dispatch-wakes` 后，每轮观测还会通过 `teamctl status --record-worker-activity` 记录持久化 worker 活动证据（可选开启、显式写入；裸 `status` 或未启用投递的观测严格只读）。当一条已确认、版本绑定的 prompt 投递先被观测为 working/blocked、随后同一成员被观测为 idle/done 时，CLI 每条 prompt 投递至多写入一条 `watch.worker_settled` 事件（键来自持久 command binding 的确定性 id）。该通知只表示「观测到本次派工已停止工作——请核实结果」：它不是成功证明、不产生 WorkerReport，也不推进 Task/Attempt 生命周期、ownership、审批或 Wake 准入。settled 事件走既有 Wake 摄取/预算/ack 链（优先级 50、CEO 工作中延迟、每源事件至多投递一次）；新 Attempt 或新 prompt 下的重试可能再次通知。由于观测是轮询，在两轮成功观测之间开始并结束的工作可能完全错过，unknown/missing/身份不匹配样本既不推进也不清除已证实活动——无零漏报保证（零漏报需执行侧回执或可重放的 Herdr 事件源，目前均不存在）。

在真实项目上启用需 CEO 明确确认，且首次启用可能从头扫描历史事件：`wake-status` 为空不代表无事可扫（每轮约扫描 200 条事件、每轮至多一次 pending 投递，积压会分多轮消化）。启用前先复核积压、预算与授权。回滚为 `supervisor stop` 后以原参数（去掉 `--dispatch-wakes`）重新 `start`；事件、游标与对账记录全部保留。投递语义沿用现有 Wake 链：`submitted` ≠ `acknowledged` ≠ `processed`，同一源事件入队一次、至多一次自动发送尝试，外部副作用与本地提交不可原子化——不承诺端到端 exactly-once。结果不明（`unknown`/`blocked`）时停止自动重发，经 `wake-status`、command 证据与 `wake-reconcile` 手工对账。

## 用量计量与严格账本投影

token 用量从 harness 会话账本采集（而非信任 worker 自报），并投影到 M5-04 用量维度，绝不虚构、合并或重复计数。

- **Codex rollout 采集器（Lane A）：** 只读、有界地读取 `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`（或 `$CODEX_HOME/sessions`），不读凭据（拒绝 `auth.json` 与凭据形态内容）。`cached_input_tokens ⊆ input_tokens`、`reasoning_output_tokens ⊆ output_tokens`，`total = input + output` 交叉校验、从不静默修正。
- **终结采集（Lane B/C）：** 终结 Attempt 入队 `usage.collection_requested`，`collect_terminal_usage`/`drain_terminal_usage` 以幂等 `usage.collection_finalized` 标记采集最终账本。Codex worker 在 prompt 提交后对账 native session（`record_worker_native` → `member.native_window`/`member.native_verified`/`member.native_conflict`），共享 native session 会被拒绝。Codex 现默认加 `--no-daemon`，使其 `SessionStart` native-session 上报 hook 在新创建的 pane 内运行；该路径依赖配套的 Herdr Codex integration v10 上报 `agent_session`。
- **OpenCode reader（Lane E）：** `read_opencode_session` 通过 macOS `sandbox-exec` profile 只读读取 OpenCode SQLite 库（纯标准库）。支持 OpenCode 2.4.1 的 `session_v2`/`session_message` 新 schema（按 session id 优先走 v2），并回退到旧 v1 `session`/`message` 表。v2 无逐消息 `tokens.total`：主计量按 assistant 消息五维求和（input、output、reasoning、cache read、cache write），模型取自嵌套的 `model.id`/`providerID`；`session_v2.tokens_*` 为含 title/aux 调用的超集，仅作 `delta >= 0` 交叉校验；error、未完成、缺 tokens、多模型与 fork 等均 fail-closed。`_PRODUCTION_VERIFIED=True` 已在隔离实机验证后开启（OpenCode 2.4.1 + `deepseek/deepseek-flash`，显示为 DeepSeek V4.1 Flash 1214）：2 条 assistant 响应求和为 total 15919（input 15551、output 368、cache 14464），记录为 1 条 exact `harness_session_ledger` 用量记录。边界：该验证只证明隔离 harness 账本一致——无独立 provider 账单对账；手工 `--opencode-model` 启动没有冻结的 route locality，`locality=NULL`（不伪造本地/云端）；无本地记录时不估算 savings；strict/unknown 的 NULL 语义不变；OpenCode 真实云端 transport 等其他未验证项仍未验证。自 `8a30725`（2026-12-18，§12.70）起，`read_opencode_attestation` 在 V2 schema 上提供严格的 `attestable` 投影（V1 永不证明）：仅当双标签精确匹配且响应完整时填 `attested_model="deepseek-flash"` / `attested_response_at`，供 `teamctl providers-probe --attest-opencode-session ID` 的 OpenCode 分支使用，且仅限 `deepseek/deepseek-flash` 对；其他 OpenCode provider 仍为 `unsupported`/`reader_unavailable` 且零 I/O。
- **Claude attestation reader（2026-12-18，`8a30725`，§12.70）：** `default_claude_sessions_root()` 与严格 C1 合成格式的只读解析（`_read_claude_rollout` / `_parse_claude_handle`）以有界单 fd 读取 rollout 文件，拒绝凭据、符号链接、硬链接与越界路径，解析 `attested_model` / `attested_response_at` / digest，供 `teamctl providers-probe --attest-claude-rollout PATH` 使用。边界：C1 是与已观察到的真实 Claude 会话格式不兼容的严格输入假设，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空集合，独立 harness 门仍关闭，真实 Claude 云调用/凭据/账单对账未验证。
- **严格账本投影（Usage API）：** Usage API 经 `usage.strict_task_records` 投影，按 Attempt 解析权威来源。凡有 harness 会话账本的 Attempt，以该账本为权威，同一 Attempt 的 advisory `worker_report` 不计入 strict 总计（`split_strict_advisory`）。仅有未证明 `worker_report` 自报的 Attempt 渲染为 `precision="unavailable"` 且 token 为 NULL，而非自报 exact 值。任务/项目用量、分组与 savings 同源；未知用量为 NULL，绝不当作零。Lane A–E 的实现与验证状态登记于 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` §12.66；Lane E 的隔离验证只证明 harness 账本一致，不证明与供应商账单一致。

**价格、locality 与预估节省更新（2026-12-18，§12.71，界面更新见 §12.83）：** 只读默认目录是 OpenRouter Models API 的 `openrouter-2026-12-18` 快照，币种 USD，费率单位为每百万 token 的 microunits。当前含 35 个 canonical 模型与 81 个名称或别名。`cache` 取 `input_cache_read`，NULL 费率保持 NULL 并阻断估算。目录仅在代码中，不写数据库或事件，按模型合并优先级为内置默认 < `<project_root>/.teamcraft/model_prices.json` < 已注册数据库 `PriceSnapshot`。项目覆盖文件严格校验。文件缺失视为空，坏 JSON、schema、费率、名称或凭据形态内容均以带 reasons 的 `snapshot_error` fail-closed，同时保留 token 事实且不返回 500。仓库根的 `model_prices.example.json` 提供示例。Classic 与 Next 均已提供独立“模型费用”页，可按项目调整费率或重置为内置默认。本轮未改 `openrouter-2026-12-18` 目录版本或默认费率，费用和节省仍为预估，并非供应商账单。

`locality_label` 只会是 `local`、`cloud` 或 `unavailable`。冻结的 route/cloud-reservation 证据与 sealed record 自身 locality 仍然优先。随后 fallback 将 `CLOUD_HARNESSES` 中的全部 harness（`codex`、`claude`）不分 provider 拼写归为 cloud，再检查保留云 harness/provider 对、唯一精确的项目 route，最后检查 `default_cloud_models()`。该显式云端模型集合来自默认目录，现有 77 个名称或别名，排除本地专用的 `Qwen4-35B-A3B` 家族。缺失、歧义、损坏或身份不全保持 unavailable，绝不猜测。

`savings` 保留 local/cloud exact token 的 NULL 语义。只有全部 cloud record token 完整、每条均有有效价格且币种一致时，才会给出 `estimated_cloud_cost_microunits`。`estimated_saved_ratio` 仅在 avoided cost 与 cloud cost 均可用、币种可比且分母为正时为 `round(avoided / (avoided + cloud_cost), 6)` 的 0–1 JSON 小数。其他情形为 NULL 并给出 reasons，API 不提供百分数字符串，也不伪造零。新版“用量与成本”和经典控制台 Usage 页展示可用的本地 tokens、云端 tokens、节省预估费用与比例，再由 UI 格式化比例。token 数值现以紧凑 K/M/B/T 单位展示，API 和 tooltip 保留原始精确值。Usage 行采用服务端分页，每页 200 条并提供上一页/下一页。明细使用绿色 local 与蓝色 cloud 标签。缺失字段不渲染，全部缺失时显示“暂无可用数据”。静态资源使用 `no-store`，新版控制台资源 URL 带 `?v=20261218b`。

## Web 控制台（M3-05 — 已实现，经 API 集成验证）

API 现已通过 `teamcraft/api/web/` 内置一套零依赖的最小 Web 控制台，服务端使用默认静态根时入口为 **`http://127.0.0.1:8765/static/index.html`**（`--static-root` 可覆盖目录，`--no-web-ui` 可关闭）。控制台完全复用既有受限 `/static` 路由——页面本身公开、不含任何数据。

上手方式：用 `python3 -m teamcraft.api --project-root /path/to/project --print-token` 启动服务，打开上述地址，把打印出的 token 粘贴进页面并 Save。token 只保存在该浏览器标签页的 `sessionStorage`——绝不进入 URL、cookie 或页面写下的文件——Forget 只清除标签页本地副本，不影响服务端。

页面只展示来自受守卫路由的真实数据（无任何演示占位数据）：

- **Overview** — 项目快照（Task/Attempt/Session/Wake 计数、durable event seq、Wake 游标、CEO 初始化状态），以及调度闸门状态与 pause/resume 控件（`POST /scheduler/pause|resume`，lease-free 控制行）。
- **Tasks** — 过滤分页列表（`GET /projects/{id}/tasks`）；详情视图分层展示 attempts → Brief/投递状态/sessions/WorkerReports（`GET /tasks/{id}/attempts`、`GET /attempts/{id}`）、验证、审批与恢复记录。创建/编辑表单、优先级调整、依赖增删（环冲突直接展示具体 `cycle` 路径）与执行策略表单——其 delivery 控件是封闭 `<select>`，仅提供 `report_only`/`local_only`/`direct_pr`/`ship`（与 API 强制的 Core `DELIVERY_MODES` 一致，UI 上无法配置非法自由文本）——分别映射到 `POST /tasks`、`PATCH /tasks/{id}`、依赖路由与 `POST /tasks/{id}/policy`。每次写入都携带 `Idempotency-Key`（按 method+path+body 确定性生成，误触发的相同重复提交会被服务端重放而不是二次写入）、CSRF 头与任务 `expected_version`。
- **运行中不可变字段** — identity 字段（id、project、kind、acceptance、ownership、`max_attempts`）明确标注为不可变（创建后没有任何 API 路径能修改它们）；任务处于 running/verifying 时，页面明示 title/description/priority/risk 属关键编辑：会 bump Task version 并使绑定旧证据的 PENDING commands 过期。版本过期写入呈现为 `409 VERSION_CONFLICT`（含 `expected`/`found`），且未写入任何数据。
- **CEO** — 持久初始化记录（state、protocol version/hash、skill hash、`receipt_source`、身份布尔值）与各 Harness 协议可用性；**请求 CEO 处理**（`POST /ceo/commands`）只排队带 TTL 的 `ceo.wake_request`——该页面物理上无法发送 Prompt。
- **Events** — 基于 durable `events.seq` 的 SSE 实时尾随：客户端按 seq 去重、按游标重连、收到 `snapshot_required` 显式回快照重同步；另有 REST 补拉按钮；超大帧到达时带 `payload_truncated` 标记。
- **Wakes / Approvals / Verifications** — Wake 生命周期各阶段保持分离（pending→sending→submitted→acknowledged→processed，`unknown`/`blocked` 标记为需人工对账的故障），Wake 游标与恢复记录，审批决策经 `POST /verifications/{id}/approvals` 在 API 自身短租约下执行（`LEADER_BUSY` 有明确解释），验证运行展示 digest 锚定的 artifact 预览与 verifier 配置版本。

状态诚实性：loading、空（"无记录"）、offline（服务不可达——横幅明确说明服务端工作继续、关闭浏览器不会暂停任何任务）、存储不可用（`503`）、认证/CSRF（`401`/`403`）、冲突、截断标记与 null 用量（"unknown"，绝不显示为零）都是彼此可辨的状态。所有服务端文本——标题、日志、payload、reason——仅通过 DOM 文本节点挂载：脚本不含任何 HTML 解析或动态代码汇，也不引用外部资源，恶意 HTML/Markdown/日志内容均为惰性文本（由 `tests/test_web_m305.py` 钉住）。

已验证（2026-11-10，macOS arm64）：`tests/test_web_m305.py` **35 tests OK**（资产安全扫描；策略表单 delivery 控件钉住封闭集 `report_only`/`local_only`/`direct_pr`/`ship`，钉住值与运行时 `domain.DELIVERY_MODES` 比对，并检查 `pyproject.toml` 的 `package-data` 声明；serve 默认/覆盖/关闭接线；受限 `/static` 语义含穿越与隐藏文件拒绝；真实的空/不可用/未认证状态；以控制台完全一致的请求形态（含 `Idempotency-Key` + CSRF + 同源 `Origin`）跑通 Task 创建/重放/冲突/编辑/依赖环/策略/暂停恢复/调度器/CEO 排队全流程；伪造的封闭集外自由文本 delivery 被 `422 VALIDATION_FAILED` 拒绝且零残留（version 不变、无存活 command 行）；恶意文本以 JSON 原样往返；截断标记；按 durable seq 分页；真实 uvicorn 上 SSE 尾随的 id 与 REST seq 一致；token 从不出现在任何响应体；客户端消失后持久 intent 仍可读）；仓库全量套件 **673 passed / 115 subtests / 退出码 0**（`unittest discover -s tests` 两次 OK，最终 `pytest tests/ -q` OK）；以及本机 loopback HTTP 冒烟（`/static/index.html` 以 `text/html` 提供、公开健康检查、bearer 查询返回真实数据、未认证 `401`、带 Origin+CSRF+key 的写入经 Command 面 applied）。打包（2026-11-10）：`pyproject.toml` 已声明 `[tool.setuptools.package-data]` `teamcraft = ["api/web/index.html", "api/web/app.js", "api/web/style.css"]`；用本机 `setuptools.build_meta`（setuptools 78.1.0）不联网构建 wheel 与 sdist——`teamcraft-0.2.0.dev0-py3-none-any.whl`（SHA-256 `4256c31ccf6ea3f7fc0a3e6451f873f0df09b02bcc9308ff993a0706bd630e7f`，46 个文件，`teamcraft/api/web/` 下三个资产齐全且 RECORD 含各自哈希）与 `teamcraft-0.2.0.dev0.tar.gz`（SHA-256 `cdf44c5c722a55b9547e617d0930a83b8c89fe9e1d9484a5976a4f5f33dc5676`，`teamcraft-0.2.0.dev0/teamcraft/api/web/` 下三个资产齐全）；sdist 还可回灌构建出仍含全部三个资产的 wheel（`0f4f36ffa82e3908642f02349f1235ba8c0bb404d94b76c2117b97e79d8bd62c`）；在仓库外解包 wheel 后，默认 `serve.WEB_ROOT` 解析到随包目录 `teamcraft/api/web`：`/static/index.html|app.js|style.css` 全部返回 `200`，而 `/api/v1` 仍受 bearer 守卫（`401`）。M3-05 登记时未验证：跨浏览器 `sessionStorage` 行为与本工作树的 GitHub Actions（GitHub Actions 此后已在本仓库跑绿——run `46279978536`，见「验证」一节）；真实浏览器渲染/点击 E2E 当时属 M3-06，此后已以 Fake Herdr 场景下的无头 Chromium 落地（见下文浏览器 E2E 一节——真实 Herdr 场景不在其内）。（当前 CI 基线见 §12.69。）

## 浏览器 E2E（M3-06 — 可重复的 Chromium 恢复矩阵，Fake Herdr）

`tests/test_web_m306.py` 用**纯标准库实现的 Chrome DevTools Protocol 客户端**（`socket` + SHA-1 + 帧掩码；不用 Playwright、Selenium、chromedriver，也没有下载任何东西——本机未安装 Playwright/Selenium/chromedriver，安装亦被明确排除在任务之外）驱动 M3-05 控制台运行在**真实无头 Chromium** 中。找不到 Chromium 时整套件以显式理由 skip（可用 `TEAMCRAFT_E2E_CHROME` 覆盖路径）；skip 永远不算证据。每个测试拥有隔离的临时项目根与 SQLite 库（`fresh_start.initialize_project_root`），以子进程运行真实后端（`python3 -B -m teamcraft.api --project-root <tmp> --port <探测端口>`），并用该临时根自己的 session token 登录。点击是真实的 `Input.dispatchMouseEvent`，滚动入屏后经 `elementFromPoint` 命中检测再按下；断言同时读取 SQLite 中的持久事实与页面文本。

覆盖的恢复矩阵（20 项测试）：

- **report-only/scout 全流程** — 浏览器内创建 → worker 上报 → verifier 通过 → Accept；策略表单设置 `report_only`、ship 完成文案指向 M4；相同重发与重复点击绝不双写（确定性 `Idempotency-Key` 重放）。
- **CEO/协议** — 初始化事实、protocol version/hash、Harness 可用性实时渲染；空闲 30s 合并窗内的多事件合并 Wake 在 Wakes 视图可见；`ceo_working` 期间准入被阻塞；手动 CEO 请求仅排队（202）；Wake 失败（`unknown`/`blocked`）呈现为需对账故障。
- **事件/SSE** — 实时尾随、断开→REST 补拉（游标随之推进）、游标超前时的 `snapshot_required` 重同步、三条并发流下的客户端去重（每个 durable seq 恰好渲染一次；一次任务写入产生多个事件，断言一律基于游标/计数）。
- **持久性** — SSE 打开时重启后端并重载页面：DOM seq == REST seq == SQLite 顺序，重启前后 command/Wake/依赖零重复；服务缺席是可辨识的诚实状态（unreachable 徽章、绝不伪造概览），Refresh 后恢复；飞行中关闭标签页对存储零影响。
- **任务管理** — DAG 环拒绝在控制台状态框命名具体闭环（`x -> y -> x`）且零持久化；stale 版本编辑是命名 409 冲突且零写入；调度器/任务暂停恢复徽章；queue/TTL 过期永不执行且过期可见。
- **恶意内容** — 超长输出带 `preview_truncated` 标记；`<img src=x onerror=…>` 只以转义文本渲染（DOM 中 `<img>` 元素为零，原始标记保持转义）。

已验证（2026-11-11，macOS arm64，Google Chrome 157.0.8103.50，Python 3.13.14，修订 `68a77e5` + 本次未提交改动）：`python3 -B -m pytest tests/test_web_m306.py -q` 连续两次全量通过（41.47s 与 41.19s，均 **20 passed、退出码 0**）。套件暴露并修复了 6 个真实控制台缺陷（`teamcraft/api/web/app.js`）：`el()` 对标量/单节点 children 崩溃；`recoveryTable()` 被引用但从未定义；迟到的异步视图提交会覆盖更新后的视图（以渲染代际守卫修复）；Events 视图自动连接未设置 `state.streamActive`，导致除非手工点 Connect 否则 SSE 流从未被读取；REST 补拉不推进 `state.lastSeq`（重连即重复卡片）；`parseSse`/`decisionForms` 的 SSE 字段切分与决策表单数组嵌套错误。`node --check teamcraft/api/web/app.js` 退出码 0。

**边界 — Fake Herdr ≠ 真实 Herdr：** 所有 mock runtime 场景走同一套带 fencing lease 的 Core 原语，且套件断言其 transcript 从未接触真实 Herdr 主机。仍未验证：真实 Herdr 投递/重启恢复/身份漂移、可信宿主回执、以及非 Chromium 引擎（Safari/Firefox）。GitHub Actions 已从该列表移除——本文件属 CI unittest 运行的一部分（在无 Chromium 二进制的 runner 上自行 skip），且 CI 已在 run `46279978536` 上全绿——但此处 CI 只执行这些离线 Fake-Herdr 套件加安装/打包检查，因此**不是**真实 Herdr、真实云端 transport 或真实 oMLX/OpenCode 的证据。（当前 CI 基线见 §12.69。）

## 验证

当前本机记录：2026-12-17，macOS arm64，Python 3.15.2。**CI 近期已记录通过。** GitHub Actions workflow `CI` 在本仓库持续运行（全分支 push、每个 pull request、以及手动 dispatch）。Run [`50017980274`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/50017980274) @ `5d2baf4`（2026-12-17）为 **4/4 jobs 全绿**：`ubuntu-latest / Python 3.10 (M1-07 gate)`（mandatory，6m08s）、`ubuntu-latest / Python 3.13 (baseline)`（5m44s）、`macos-latest / Python 3.13 (baseline)`（10m59s）、`package (ubuntu-latest, Python 3.13)`（12s）。CI 覆盖范围：完整离线 `unittest` 套件（`python -B -m unittest discover -s tests`）、skill contract 套件（`.agents/skills/teamcraft/tests`），以及安装/打包检查（`pip install .[test]`、安装包导入探针、隔离的 `scripts/install.sh` 冒烟、以及断言随包 web 资产与 `LICENSE` 的 sdist/wheel 构建）。三条测试腿各运行 **2147 项核心测试 + 95 项 Skill 测试**，安装烟测各复跑 95 项 Skill 测试。跳过项（7/7/5）不计为证据。CI **不覆盖**：真实 Herdr Harness、真实云端 transport、真实 oMLX/OpenCode 调用——这些仍属本机记录，不是 CI 结果。`package` 只构建和校验 `teamcraft-0.2.1`，不发布。`main` 未配置 branch protection 或 required status checks，mandatory 仅为 workflow 内声明。恢复过程见 M0 评审 §12.69。失败历史一句：run [`46258065509`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/46258065509) 曾在 macOS 3.13 腿因 M3-06 的 `<select>` 竞态变红（`tests/test_web_m306.py`，`AssertionError: '' not found in []`），已在该测试文件中以有界轮询修复。

本 README 较早版本曾记录「M2–M6 无 E 级 CI」「GitHub Actions 未在本工作树运行」；该历史表述与上述事实冲突，首个 4/4 全绿 run `46279978536` 见 §12.65，当前基线 `50017980274` @ `5d2baf4` 见 §12.69。另：§12.63 的云端/混合试点经**本地 OpenCode CLI provider** 调用云端模型，**不是 TeamCraft cloud transport**。

```bash
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -p 'test_*.py'
```

- 全量仓库套件（2026-12-17 本机，Python 3.15.2）：**2150 passed, 4 skipped, 985 subtests passed**（1 warning，568.62s，exit 0；4 个 skip 为既有 M606 live-bridge 环境跳过）。§12.63/§12.64 的 **1845 tests OK（4 skipped）**（pytest 口径 1841 passed / 4 skipped + 724 subtests）为历史与上次 CI 记录，保留不删。
- Lane A–E 定向套件（2026-12-17，19 文件清单见 §12.66）：**399 passed / 413 subtests passed**（1 warning，38.97s，exit 0）。
- Skill 套件：**95 tests OK**（§12.55 历史记录；本轮文档轮未复跑）。
- CI（GitHub Actions）：run [`50017980274`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/50017980274) @ `5d2baf4` (§12.69) — **4/4 jobs 全绿**（ubuntu 3.10 M1-07 gate 6m08s、ubuntu 3.13 5m44s、macOS 3.13 10m59s、package 12s），每条测试腿运行 2147 项核心测试 + 95 项 Skill 测试（skipped=7/7/5）。CI 仅覆盖离线 unittest 套件、skill 套件与安装/打包检查；**不**覆盖真实 Herdr Harness、真实云端 transport 与真实 oMLX/OpenCode 调用。较早有一次 CI 失败（`46258065509`，macOS 3.13 的 M3-06 `<select>` 竞态，已由 `tests/test_web_m306.py` 的有界轮询修复）。
- 关键定向（§12.51–§12.63 历史数字）：providers **25** / router **17** / dispatch_routing **17** / teamctl **34** / templates **50** / diagnostics **53** / web **35 + 21** / wake **32** / escalation **30** / m506_pilot **62**（§12.56；加入 cloud/hybrid 两臂后 §12.63 为 **83**）。
- 较新的命令入口：

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py providers-probe \
  --harness opencode --inference --inference-model <id>
python3 scripts/m506_pilot.py --dry-run
python3 -m teamcraft.templates list
```

`providers-probe --inference` 会向本机 loopback 发起一次真实 chat completion，因此不在常规离线套件内；`m506_pilot.py --dry-run` 不调用模型、只输出试点计划（§12.56 两次运行逐字节一致，计划哈希 `a1504ce0…`；当前输出另含默认关闭的 cloud/hybrid 块）；`teamcraft.templates list` 读取本地模板 store（未配置时报告 "no template config store"）。

### 早期验证记录

以下为早期验收轮次的本机记录，保留作历史；与上方当前数字重叠时，以当前数字为准。

Skill 套件现有 89 项测试（2026-11-08），覆盖状态恢复、并发 ownership 预留、成员操作锁、pane 移动、启动失败恢复、任务发送歧义、会话身份检查、OpenCode 配置合并、CLI 契约、输入错误、旧状态安全拒绝、运行目录 symlink 安全，以及 SQLite 运行时与 CEO bootstrap/对账、wake CLI 等场景。

仓库套件现有 468 项测试（同日），其中安装器 25 项覆盖首次/重复安装、配置保留、冲突、预览模式、含空格路径、符号链接、Git 忽略规则与 `teamcraft` Skill 新入口，包边界 8 项覆盖 ID、UTC Clock、错误、配置加载和无导入副作用，M3-01 API 安全测试 73 项，其余覆盖存储、迁移、领域状态、事件/Command、Leader fencing、Scheduler、Brief/WorkerReport、Watcher、Recovery、Verification/Approval、Wake、CEO 协议/初始化与 Herdr Adapter。上述本地运行使用 Python 3.13.14，全部通过，退出码 0；lint 与本机 loopback HTTP 冒烟也通过。CI 已改为在两条矩阵腿的核心测试前安装 `.[test]`；当时本工作树被记录为尚未运行 GitHub Actions，§12.65 以 run `46279978536`（4/4 全绿，仅覆盖离线 unittest + skill 套件与安装/打包检查）为准。（当前 CI 基线见 §12.69。）

截至 2026-11-11，仓库套件为 693 项测试——在此前 468 项基线之上新增 M3-02 Query API、M3-03 SSE 断线恢复、67 项 M3-04 Command API 定向测试（`tests/test_api_m304.py`）、18 项 teamctl CLI 对等与解析器健壮性测试（`tests/test_teamctl.py`）、35 项 M3-05 Web 控制台集成测试（`tests/test_web_m305.py`）与 20 项 M3-06 Chromium E2E 测试（`tests/test_web_m306.py`，真实无头 Google Chrome 157.0.8103.50，由纯标准库 CDP 客户端驱动；无 Chromium 时该套件以显式理由自跳，无浏览器机器可用 `--ignore=tests/test_web_m306.py` 排除）——本地 `python3 -B -m pytest tests/ -q` 全部通过（2026-11-11 最终运行：693 passed，115 subtests passed，退出码 0；且 `python3 -B -m pytest tests/test_web_m306.py -q` 独立连续两次绿色、各 20 passed，以证可重复性）。teamctl 解析器对 Core 版本容错：`--help` 基于规范 Core 常量构建（对 pre-M3-04 离线包回退到封闭集合），需要 v15 API 的命令会以可操作的 reinstall 提示失败，而非 AttributeError。本工作树更早一次运行曾因沙箱 socket 限制使 M3-03 的 uvicorn 测试无法绑定 `127.0.0.1:0`（`[Errno 1] Operation not permitted`）；这些测试未做任何改动即在 2026-11-10 运行中通过，故记录为环境限制而非代码缺陷。`tests/test_api_m303.py::M303GapFallback::test_live_gap_detected_after_backfill`（SSE 缺口检测时序）存在既有的全量运行负载敏感性：2026-11-10 四次全量 pytest 中该测试 2 次失败（2026-11-11 排除 E2E 文件的一次全量运行亦失败一次），而单独运行（两日累计 6/6）、整文件运行与其余全量运行均通过——记录为既有的 flaky 时序限制，M3-06 未触及该文件（超出其所有权，且 M3-06 唯一的代码改动 `teamcraft/api/web/app.js` 是该文件从不加载的浏览器端 JS）。

M4-04 验证与独立验收（2026-11-14，macOS 本机）：CEO 全量运行 `python3 -B -m pytest tests -q -p no:cacheprovider`，结果为 **905 passed、131 subtests passed、退出码 0**。独立 tester 另行取得 **M4-04 86 tests + 6 subtests**、**M4-01/M4-02/M4-03 119 tests + 10 subtests**、**M2-06 11 tests**及**相邻回归 424 tests + 95 subtests**。审查发现一项非阻塞的 runtime-adapter scope 顺序问题：Commit reconcile 必须先拒绝 foreign member binding，才可调用 Core。把 guard 移到 Core effect 前后，独立复验通过 **25/25 项 adapter/CLI 定向测试**、**2/2 项 `-k reconcile` 测试**，并以直接 refusal probe 覆盖 foreign Attempt/Task/project binding、畸形/list/缺失 evidence key、错误 Command kind 与只读成员；每项拒绝均观察到 `core_called=False`。tester 随后给出最终 PASS，零阻塞。905 项全量与 tester 的较宽矩阵都早于最后这项窄 guard 补丁，因此不表述为补丁后的全量复跑。SSE/Web 测试需要绑定并访问 `127.0.0.1`，须在允许本机回环网络的执行环境中运行；网络受限沙箱无法提供该证据。该轮未声称 GitHub Actions 已通过，且当时被记录为未运行；CI 此后已在 run `46279978536` 跑绿，仅覆盖离线 unittest + skill 套件与安装/打包检查。（当前 CI 基线见 §12.69。）

M4-06 验证与独立验收（2026-11-26，macOS 本机）：定向运行 `python3 -B -m unittest discover -s tests -p 'test_m406_integration_cleanup.py'` 通过 **21 tests OK**；M4 相邻回归 `python3 -B -m unittest discover -s tests -p 'test_*m40*.py'` 通过 **318 tests OK**；全量 `python3 -B -m unittest discover -s tests`（在隔离 venv 中安装 `.[test]` 依赖后）共 **1466 tests 通过、0 失败、0 error、1 skip，退出码 0**。独立 tester（`tester_m406`，OpenCode + DeepSeek V4 Pro，read-only）复跑三条命令并给出 PASS：四个验收点（冲突绝不 merge/覆盖；脏现场保留；仅 CLEANABLE + delivery-DONE + 证据齐全才清理；crash-after-effect reconcile）全部覆盖且通过。真实 Herdr 未运行，维持未验证。GitHub Actions 在该轮被记录为未运行；§12.65 以 run `46279978536`（4/4 全绿，2026-11-29）为准，它只覆盖离线 unittest + skill 套件与安装/打包检查——不覆盖真实 Herdr Harness。（当前 CI 基线见 §12.69。）

项目还做过一次真实 OpenCode 流程验证：CEO 创建研发和只读测试成员，研发生成 [`examples/team-demo/index.html`](examples/team-demo/index.html)，测试完成验收。该次运行中 CEO 的最终轮询未自行收敛，由当前控制 Agent 人工停止轮询并完成归档。详细记录见 [`PROGRESS.md`](PROGRESS.md)。

## 当前边界

- 已实机验证 CEO、Developer 和 Tester；CTO、Designer、Custom 的配置尚未分别实机启动验证。
- CEO 能够拆解任务、创建成员和收集结果，但当前仍需要人监督权限请求、异常恢复、最终集成和发布。
- `idle` 和 `done` 都可能表示已完成且处于稳定状态；不能只等待 `done`。
- `unknown` 表示无法核实实时状态，不应据此推断任务完成。
- ownership 只负责团队协调，不提供安全沙箱。
- **真实 Herdr Wake：** 已由操作者授权复现 runner 级 `submitted`/`delivered`（§12.54）。**CEO 未 ack 该 Wake**（`ceo_acknowledged=false`、`acknowledged_seq=0`），其余 3 个 wake 保持 pending。重启恢复未单列验证；身份漂移仅部分复现（旧 session-id 重放在身份 gate 即被拒，零 prompt、未重发）。auto-start 保持关闭。
- **真实 oMLX 推理：** `teamctl providers-probe --inference` 已实现，单次 chat completion 返回非空内容时可记录 `inference_request=supported`（§12.59）。这只证明一次请求成功，**不证明**推理质量、正确性或稳定性；catalog 快照按 D3 继续为 `inference_request=unknown`，该推理事实尚未被 Router 消费。
- **Router / cloud transport：** 已接入主 dispatch，并以恰好一条不可变的 `route.decided` 事件绑定 Attempt 能力快照（§12.57）；不带 `--route` 的默认 launch 行为不变，仍 fail-closed、本地优先、仅支持 opencode，provider 名称须与快照精确一致。在此之上，Lane B 增加有门控的云路径：provider 只能经 harness 账本 attestation（`providers-probe` → `ledger_attested`，codex/openai 与 claude/anthropic；不读凭据）获准为云端候选；CEO `cloud-decide` 批准（v2）或 `needs-human` 接管，加上精确 catalog 匹配，即可让调度器预留云端 Attempt（`scheduler.cloud_reserved`）并经真实 per-harness transport（`launch --route --scheduled-task-id`）为 Codex 与 Claude 启动。**更新（2026-12-18，本地提交 `8a30725`，§12.70）：** Claude cloud attestation reader（`providers-probe --attest-claude-rollout PATH`；仅严格 C1 合成格式——C1 是与已观察到的真实 Claude 会话格式不兼容的严格输入假设，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空集合、独立 harness 门仍关闭）与 OpenCode cloud scheduled transport adapter（`providers-probe --attest-opencode-session ID`；云 OpenCode 仅接受精确 `deepseek/deepseek-flash`，拒绝任何非空用户 `--agent-arg` 或 `OPENCODE_CONFIG_CONTENT`/`OPENCODE_CONFIG` 覆盖）已实现；其他 OpenCode 目标仍以 `cloud_transport_unavailable` 拒绝。两者在 §12.70 时仅经离线/Fake Herdr/合成 DB 验证。部署 OpenCode adapter 前，需管理员确认无同名 local catalog/provider 命名冲突并确定配置优先级。
- **真实云端样本（2026-12-18，§12.72）** CEO 首次用 Codex CLI 0.178.0（provider `openai`，模型 `gpt-6.3-astra`）通过一次只读云端 transport E2E。真实 rollout 与 `usage.recorded` 一致，input 14255、output 5、total 14260、cache 6272。Usage API 将该条标为 `exact` + `cloud`。预算仅限制输入，零值 seed 仅用于建立基线。
- **云预算基线（§12.73）** 对尚无 Attempt 和用量记录的任务，运行 `teamctl task-usage-baseline --task-id ID --actor ACTOR --reason REASON` 写入精确零值（`budget_baseline`）。事件审计记录 actor 和 reason。重放返回原记录，不新增事件。已有 Attempt 或其他用量时拒绝创建，未知用量仍为 NULL。
- **真实云端 transport 验证（2026-12-18，§12.73）** 同时限制输入、输出和成本后，新增四个通过样本。Codex `gpt-6.3-astra` 重复只读（14258 + 5 = 14263）、可写（28760 + 273 = 29033）、Codex `gpt-6.1-terra`（15125 + 5 = 15130）及 OpenCode `deepseek/deepseek-flash`（7574 + 85 = 7659）的输入、输出和总 token 均与原生账本及 `usage.recorded` 一致，API 返回 `exact` + `cloud`。`gpt-5.6-terra` 未产生真实模型用量记录（仅保留事前 zero baseline）。`usage.collection_finalized` seq 3428 为 `unavailable` / `identity_missing` / `usage_id=null`，不计通过。
- **范围限制** 各新增场景仅一个样本。独立账单对账因缺脱敏账单或 billing API 授权而阻塞，正式 transport 级 cloud-vs-mixed 对照仍 PENDING。§12.82 已使观测到的单根分支 Claude transcript 可用于账本采集，但 `CLAUDE_COMPATIBLE_VERSIONS` 仍为空，门禁保持关闭。A7 样本仍在 `needs_human` 等待人工处理。其 Core、CLI、API 和 Web Console reconcile 路径均已实现，包含 Web 表单。§12.83 新增 Classic 与 Next 隔离临时项目根/数据库上的真实无头浏览器提交 E2E 通过证据。真实样本仍未人工恢复，完整人工接管和真实云 E2E 仍 PENDING。
- **云决策协议：** CEO `cloud-decide` 双分支规则与 v2 批准/人工接管实现（Lane B B4）已落地。Protocol `1.1.0` 已由 `8edaa2b` 准备（协议/manifest 与 install、e2e、verifier 脚本及测试同步到 1.1.0；manifest `sha256=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`），并于 2026-12-17 生效：运行库于 15:01（CST）执行 reset（旧运行库归档在 `.teamcraft/archive-20261217T150155-caaa1d18`），15:03（CST）新 CEO 初始化记录 `state=initialized`、`protocol_version=1.1.0`、`protocol_hash=256baa3f…6451`、`runtime_skill_hash=087f6c8b…c08c`、`snapshot_digest=ba059e4d…7f9c`、`identity_mode=native`（`ses_d7d3000e3ffe0J8e2ObIuH6Stj`、`term_662cefc1344ab53`）；当前 CEO Task/Attempt 已 pin `protocol_version=1.1.0` / `protocol_hash=256baa…6451`（§12.67）。**边界：** 初始化的 `receipt_source=assumed_default`（审计事件 `ceo.initialization.assumed`，`native_session_bound=true`）是临时假设，**不是** host-trusted receipt。单样本无法证明重复运行稳定性，未独立核对 OpenAI 账单。§12.73 新增 Codex 和 OpenCode 真实通过样本，Claude 和正式对照仍 PENDING。
- **Lane A–E 用量/Wake 工作流（2026-12-17，§12.66）：** Lane A–E 已实现并单独于 M2–M6 34/34 里程碑验收登记。Lane A–D 已登记独立只读 tester PASS（§12.68），范围分别为 A 自动化/API/Web、B Fake Herdr/注入账本/离线、C 自动化、D 契约/自动化。C 的 `token_probe3` 29376 tokens 仅为开发记录（NOT VERIFIED），D 仅观察 `codex`。Lane E 有 CTO 只读评审 approve，并完成 OpenCode 2.4.1 + `deepseek/deepseek-flash`（DeepSeek V4.1 Flash 1214）隔离实机验证，2 条 assistant 响应求和 total 15919（input 15551、output 368、cache 14464），仅证明 harness 账本一致。残余：OpenCode 无独立 provider 账单对账；手工 `--opencode-model` 启动 `locality=NULL`；Qwen4/目标模型用量对账未验证；Lane D 轮询可能漏采短任务且需 `--dispatch-wakes` 显式开启；§12.68 的 Lane B 验收仅由 Fake Herdr/注入账本测试覆盖。Protocol 1.1.0 已由 `8edaa2b` 准备，并在 2026-12-17 运行库 reset 后由新 CEO 初始化 pin 住 `1.1.0` / `256baa3f…6451` 并生效（§12.67）；保留 `receipt_source=assumed_default` 边界（非 host-trusted receipt），且未新增真实云端验证。后续更新（2026-12-18，`8a30725`，§12.70）：Claude attestation reader 与 OpenCode cloud transport adapter（含 OpenCode SQLite `attestable` 投影）已实现，但在 §12.70 时仅经离线/Fake Herdr/合成 DB 验证；§12.73 新增 OpenCode 真实账本核对，Claude 和正式对照仍 PENDING；OpenCode 云侧仍仅限 `deepseek/deepseek-flash`。
- **M6-04 模板：** Task Brief 模板已接入 `prepare_attempt_brief` 与 `teamctl launch`，校验 fail-closed，默认 brief 字节不变（§12.55）。**真实 Herdr 验证（2026-12-20）：** 通过 `python -m teamcraft.templates import` 向 `.teamcraft/templates` 导入隔离的 `schema_version=1` 模板配置（`v1`，digest `f1477a0b…d4a6`）后，启动只读 `agy` worker（`m604_tpl_e2e_ro`，`--kind agy --read-only --from-pane w5:p3 --agent-arg=--model --agent-arg=gemini-4-neon-medium --brief-template m604_e2e_readonly --brief-value ...`），落于 `w5:p25`（`term_6630d5dc6e4aa45`，Task `ec000944-e15b-49c6-a41d-486ad9f460a7` v2，Attempt `91c6892c-7156-44ec-a77a-08342d66dc1e`，Prompt command `2954e08f-af17-421f-8f5b-ad1f11414baf`，Brief digest `278686bb2ffa14f1f92c5f840425a90cd8f7efdce53dd9cc06db9b1a9615e489`）。`herdr pane read w5:p25` 确认渲染后的 `brief_text` 已投递且无未解析占位符、`brief_digest` 精确匹配；无模板对照（`dev_m604_template`，digest `3b940b66…8c3f`）不含 `brief_text`；`teamctl resume` 仅检查未重发；forbidden 字段导入（`[FORBIDDEN_PRIVILEGE_FIELD]`）与 5 项 fail-closed 启动拒绝（未知模板、缺值、格式错误、花括号注入、孤立 `--brief-value`）均零副作用；临时 pane `w5:p25` 已 complete 并关闭。**边界：** 仅为本地单次只读 `agy` 样本（N=1），不构成云端 transport 或 Verifier 投递声称，且已写入的 Attempt brief 仍不可变。
- **M6-03 诊断包：** 脱敏诊断包是本地 Python 接口，不是本轮登记的 CLI/HTTP 入口（§12.31/§12.61）。仍有脱敏边界残余（例如凭据本身带引号时，含字面转义引号的凭据尾部可能逃逸；可用 `secrets=` 精确擦除），且它不是安全边界。
- **M5-06 云端/混合试点：** §12.63 经本地 OpenCode CLI provider 发起真实云端模型调用（`cloud` 8/8、`hybrid` 6/8、totals `$0.002832`；N=1）。TeamCraft 未强制预算、云端温度或模型 pin，且这些数字不可与 §12.56 的本地两臂直接比较。此事实**不是** cloud transport 证据，也不构成任何成本收益结论。
- M4-04 已实现 Core、CLI、runtime adapter 与认证 API 的 local-only Commit/Diff evidence 和精确 Commit/分支接受，并在上述 reconcile scope 顺序定向复验后于 2026-11-14 通过独立验收。M4-05 提供受限的 Core direct-PR adapter、evidence/approval/merge 状态机、认证 API 与六个 `teamctl` 表面，并于 2026-11-15 通过独立验收（该轮 83 项定向测试、988/988 全量通过；当前全量记录见上方 1845）。既有 M4-04 API verifier 测试夹具的一次负载超时通过仅放宽测试 timeout（10→30 秒）稳定，随后该文件连续两次 27/27 通过；真实 GitHub 网络/认证仍未声称。GitHub Actions 在该轮被记录为未声称；§12.65 以 run `46279978536`（4/4 全绿）为准，但 CI 只运行离线 unittest + skill 套件与安装/打包检查——它不是真实 GitHub 网络/认证、真实 Herdr、真实云端 transport 或真实 oMLX/OpenCode 的证据。部署不在本切片范围。（当前 CI 基线见 §12.69。）
- M3-01 安全壳、M3-02 Query API、M3-03 SSE 恢复、M3-04 Command API、M3-05 最小 Web 控制台与 M3-06 浏览器 E2E 套件均已实现，且经自动化测试、本机 loopback HTTP 冒烟与可重复的 Fake-Herdr 无头 Chromium E2E 验证（连续两次全量 20 项绿色，§12.62 Events-seq 徽标断言后为 21/21；`teamcraft/api/web/app.js` 修复 6 个真实控制台缺陷）。取消被占用 Attempt 只持久记录、由带 fencing 的 runtime executor 执行；内置控制台随常规 wheel 与 sdist 安装分发（`pyproject.toml` 已声明 `package-data`；两类归档已离线构建并检视，默认安装态 `WEB_ROOT` 已验证可解析并提供三个资产）。Chromium E2E 以真实 Chrome DevTools Protocol 输入驱动控制台，但一切 runtime 场景均为执行同一套 Core 原语的 Fake Herdr：它**不是**真实 Herdr 证据，Safari/Firefox 行为亦未覆盖。
- CEO bootstrap 的可信宿主回执仍未验证。真实 Herdr Wake 投递仅复现到 runner 级 `submitted`；CEO ack 未发生，重启恢复未单列验证，身份漂移仅部分复现。离线/Mock 回归不能替代上述任何一项。
- 完成或释放成员后，新任务应使用新的成员名；历史任务归档和成员复用尚未实现。
- 把 Skill 用到其他项目时，需要一并部署角色配置，并按目标机器调整 provider、模型和权限路径。

## 许可证

团匠采用 [Apache License 2.0](LICENSE)。发布步骤与版本说明见 [`doc/RELEASING.md`](doc/RELEASING.md)，主要变更记录见 [`CHANGELOG.md`](CHANGELOG.md)。
