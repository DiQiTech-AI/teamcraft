# Project Milestones 操作指南 / Operational Guide

本指南介绍 TeamCraft 项目里程碑（Project Milestones）的规划模板、CEO 持久化与委派流程、`teamctl` CLI 命令以及任务状态统计口径。

> **治理与安全提示**：本文件是独立操作指南，不替代 CEO 协议。以下四个文件处于哈希固定保护状态，运行中会话禁止修改：
> - `.agents/skills/teamcraft-ceo/SKILL.md`
> - `.agents/skills/teamcraft-ceo/references/CEO_PROTOCOL.md`
> - `.agents/skills/teamcraft-ceo/references/protocol.manifest.json`
> - `.agents/skills/teamcraft/SKILL.md`

---

## 一、核心概念区分

| 概念 | 权威来源 | 含义 |
|---|---|---|
| **Project Milestone** | `project.milestone.*` 事件流 | 项目交付阶段、排序与任务归属 |
| **Task Status** | `tasks.status` | 任务真实生命周期状态 |
| **WorkerReport `milestone_id`** | Attempt Frozen Brief | 当前执行汇报检查点（如 `final`），不可与 Project Milestone ID 混用 |

成员 `completed`、Herdr `idle` 或 WorkerReport `completed` 均不等于 Task `done`；只有经过验收的 `tasks.status == "done"` 计入已完成。

---

## 二、CTO 里程碑规划模板

CTO 在架构与规划阶段输出结构化阶段方案，由 CEO 审核后持久化为真实的 Milestone 与 Task：

```yaml
milestones:
  - position: 10
    title: "Foundation"
    description: "交付核心数据模型与查询契约。\nExit criteria: 所有投影与兼容性测试通过。"
    proposed_status: "planned" # planned | active | blocked | completed
    exit_criteria:
      - "核心事件投影单测全部通过"
      - "旧 task_counts 契约保持向后兼容"
    tasks:
      - planning_key: "T-CORE-01"
        title: "Implement milestone query projection"
        description: "实现 task_breakdown、summary 与 unassigned_tasks 投影。"
        kind: "ship" # ship | scout
        acceptance:
          - "保留原有 task_counts 四个键与语义"
          - "cancelled 任务不计入 effective_total"
        ownership:
          - "teamcraft/milestones.py"
          - "teamcraft/query.py"
        depends_on: []
        risk: "normal"
```

- `position` 建议使用 `10, 20, 30`，便于后续在阶段间插入新阶段。
- `planning_key` 仅用于设计文档引用；CEO 按依赖拓扑顺序创建 Task 后，将其解析为真实 Task UUID。
- 阶段退出条件（`exit_criteria`）可直接写入里程碑 `description`。

---

## 三、CEO 持久化与委派流程

1. **创建里程碑**：使用 `milestone-create` 逐一落库阶段，并携带唯一 `--idempotency-key`。
2. **登记计划任务**：按拓扑顺序使用 `task-create --milestone-id <MID> --depends-on <UPSTREAM_ID>` 原子写入 Task、依赖和归属（此时不创建 Member、Attempt 或 Herdr pane）。
3. **推进可调度状态**：依赖满足后，显式执行 `task-ready` 将 `pending` 任务推进为 `ready`。
4. **启动执行**：
   - 已有计划任务：复用 `launch --route --scheduled-task-id <TASK_ID>`。
   - 临时新任务并绑定阶段：使用 `launch --milestone <MID>`，在预留事务内原子绑定里程碑（验证失败时不分裂任何 Herdr pane）。
5. **动态调整与验收**：根据进展执行 `milestone-update`、`milestone-assign` / `milestone-unassign`；阶段内关键任务验收为 `done` 后，将里程碑更新为 `completed`。

---

## 四、`teamctl` CLI 命令参考

所有写命令均在 Project Leader Lease 事务与 `Idempotency-Key` 保护下执行；`milestone-list` 严格只读（不创建数据库，不调用 Herdr）。

### 1. 查询里程碑 (`milestone-list`)

```bash
# JSON 输出（默认）
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-list \
  --cwd /path/to/project

# 人工阅读表格 + 筛选未完成且隐藏已取消
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-list \
  --cwd /path/to/project \
  --format table \
  --filter not-done \
  --hide-cancelled
```

参数：`--project-id`（可选）、`--format {json,table}`、`--filter {all,not-done,done,unassigned}`、`--hide-cancelled`。

### 2. 创建里程碑 (`milestone-create`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-create \
  --cwd /path/to/project \
  --title "Foundation" \
  --description "Deliver core model and query projection." \
  --status planned \
  --position 10 \
  --idempotency-key ms-create-foundation-v1
```

### 3. 更新里程碑 (`milestone-update`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-update \
  --cwd /path/to/project \
  --milestone-id <MILESTONE_ID> \
  --status active \
  --position 20 \
  --idempotency-key ms-update-foundation-v1
```

支持 `--title`、`--description`（允许 `""` 清空）、`--status`、`--position`（允许 `0`）的任意非空组合。

### 4. 归属与改派 (`milestone-assign`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-assign \
  --cwd /path/to/project \
  --milestone-id <MILESTONE_ID> \
  --task-id <TASK_ID> \
  --idempotency-key ms-assign-t1-v1
```

从阶段 A 改派至阶段 B 时直接调用即可，无需先解除归属；若任务已归属于同一里程碑，返回 `changed: false` 且不追加重复事件。

### 5. 解除归属 (`milestone-unassign`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-unassign \
  --cwd /path/to/project \
  --milestone-id <MILESTONE_ID> \
  --task-id <TASK_ID> \
  --idempotency-key ms-unassign-t1-v1
```

- 仅当任务当前归属于指定里程碑时追加 `project.milestone.task_unassigned` 事件并返回 `changed: true`。
- 任务已未归属时幂等返回 `changed: false`。
- 任务当前归属于其他里程碑时拒绝陈旧解除请求（防止误删新归属）。

### 6. 创建计划任务并绑定里程碑 (`task-create` / `create-task`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py task-create \
  --cwd /path/to/project \
  --title "Implement query projection" \
  --kind ship \
  --ownership teamcraft/query.py \
  --acceptance "Legacy task_counts preserved" \
  --milestone-id <MILESTONE_ID> \
  --depends-on <UPSTREAM_TASK_ID> \
  --idempotency-key task-create-query-v1
```

里程碑校验、任务创建、依赖写入与归属在同一事务内原子提交；任意校验失败全部回滚。

### 7. 显式推进任务就绪 (`task-ready`)

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py task-ready \
  --cwd /path/to/project \
  --task-id <TASK_ID> \
  --expected-version 0 \
  --idempotency-key task-ready-t1-v1
```

检查项目归属、版本和所有上游硬依赖是否均已 `done`，通过后将 `pending` 推进为 `ready`。若已为 `ready` 且依赖满足则返回 `changed: false`。

### 8. 启动执行 (`launch`)

```bash
# 方式 A：启动已登记计划任务（不可与 --milestone 同时使用）
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --cwd /path/to/project \
  --role developer \
  --name milestone_dev \
  --route \
  --scheduled-task-id <TASK_ID>

# 方式 B：普通 launch 直接创建任务并原子绑定里程碑
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --cwd /path/to/project \
  --role developer \
  --kind codex \
  --name milestone_dev \
  --ownership teamcraft/query.py \
  --milestone <MILESTONE_ID> \
  --task "Implement milestone dashboard"
```

---

## 跨机里程碑规划同步（`milestone-export` / `milestone-import`）

这两个命令用于在彼此独立的 TeamCraft 项目之间传递里程碑规划。同步文件只包含标题、描述、状态和排序位置。里程碑 UUID、任务、任务状态与任务归属不会写入文件，也不会跨机复制。

### 文件格式

同步文件采用 `schema_version: 1`，保存为 UTF-8 JSON。条目按 `position`、`title` 升序排列，因此相同规划在不同机器上导出的字节和 `plan_sha256` 一致。

```json
{
  "schema_version": 1,
  "milestones": [
    {
      "title": "Foundation",
      "description": "交付核心数据模型与查询契约。",
      "status": "planned",
      "position": 10
    }
  ]
}
```

`title` 是跨机匹配身份，采用区分大小写的 NFC 精确匹配。文件不携带本机 UUID。导入创建的阶段会获得目标项目自己的 UUID。

文件最多包含 500 个阶段。`title` 必须是 NFC 字符串，长度为 1 到 200 个 Unicode 码点，不能带首尾空白、换行或控制字符。`description` 最长 8192 个 Unicode 码点，允许换行和制表符。`status` 只能为 `planned`、`active`、`blocked`、`completed`。`position` 必须是 `0` 到 `2147483647` 的 JSON 整数，布尔值、浮点数和字符串均无效。顶层与条目字段必须精确匹配上述结构。

### 跨机操作步骤

在来源项目导出规划。目标路径必须是项目根下已经存在的目录中的相对 `.json` 路径。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-export \
  --cwd /path/to/source-project \
  --file transfer/milestones.json
```

将 `transfer/milestones.json` 复制到目标机器的项目根下。先执行严格只读预览。预览不会创建 `.teamcraft`、数据库、命令、事件或租约。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-import \
  --cwd /path/to/target-project \
  --file transfer/milestones.json \
  --dry-run
```

确认预览结果后正式导入。每次正式请求都需要稳定且唯一的幂等键。相同键和相同规划重试时会返回原确认结果。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-import \
  --cwd /path/to/target-project \
  --file transfer/milestones.json \
  --idempotency-key milestone-plan-2026-12-25-v1
```

幂等键同时绑定目标项目、规范规划摘要和状态同步策略。复用同一个键时，如果文件内容、目标项目或 `--sync-status` 模式发生变化，命令会报告 `IDEMPOTENCY_CONFLICT`，不会写入部分结果。发生计划变更时应检查预览并使用新的幂等键。

导入是增量合并。文件中新增的标题会创建阶段。匹配标题默认只同步 `description` 与 `position`，本地 `status` 保持不变。文件中没有出现的本地阶段会完整保留，绑定任务也不会被删除、修改或解绑。空的 `milestones` 数组是合法的空操作。

需要让文件中的状态覆盖本地状态时，在预览和正式导入中都显式使用 `--sync-status`。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py milestone-import \
  --cwd /path/to/target-project \
  --file transfer/milestones.json \
  --sync-status \
  --idempotency-key milestone-plan-2026-12-25-with-status-v1
```

### 重复标题与改名

- 文件内重复标题会使整批导入失败。
- 目标项目内存在重复的规范化标题时，整批导入失败。
- 本地非 NFC 标题在规范化后与文件标题碰撞时，系统报告歧义并拒绝整批操作。
- 标题改名没有隐式身份迁移。文件中的新标题会创建新阶段，原本地阶段继续保留。若要调整身份，应先在单机上用 `milestone-update` 明确改名，再重新导出并检查预览。

导出也执行相同的标题和内容校验。数据库里已有的非规范或重复标题不会被静默清理，也不会生成无法安全导入的文件。

### 文件与内容安全边界

- `--file` 只接受项目根下的显式相对 `.json` 路径。绝对路径、空组件、`.`、`..` 和符号链接路径均被拒绝。
- 路径中的 `.teamcraft`、`.herdr-team` 与 `.git` 组件按大小写不敏感拒绝。父目录必须已经存在。
- 输入和规范输出的上限均为 1 MiB。符号链接、硬链接、FIFO、目录、设备和 socket 不能作为同步文件。
- 导出默认不覆盖已有文件。确认替换安全普通文件时使用 `--force`。发布采用同目录原子写入，失败时保留原文件。
- 标题和描述不得包含凭据、Authorization、私钥、常见 API Token、带认证信息的 URL、本机绝对路径或运行态标识。
- 运行错误只输出固定错误码及字段位置，不回显敏感原文。参数语法错误仍使用 argparse 的退出码 `2`。

需要固定项目作用域时，可为两条命令传入 `--project-id`。该值必须与 `--cwd` 解析出的当前项目一致。未初始化机器允许不带 `--project-id` 预览全部新增，正式导入会初始化当前 v17 数据库。

---

## 五、任务状态统计与 `effective_total` 语义

TeamCraft 真实任务状态共 10 种（`teamcraft/domain.py`），`task_breakdown` 按以下互斥桶归类：

| 分类 (`task_breakdown`) | 包含的真实任务状态 | 说明 |
|---|---|---|
| `done` | `done` | 已验收完成 |
| `in_progress` | `running`, `verifying`, `ready_to_merge` | 执行中 / 验收中 / 待合并 |
| `pending` | `pending`, `ready`（兼容 `draft`） | 待开始 |
| `attention` | `blocked`, `failed`, `needs_human`（及未知非终态） | 需处理 / 异常 |
| `cancelled` | `cancelled` | 已取消 |

派生指标不变量：

- `total = done + in_progress + pending + attention + cancelled`
- `effective_total = total - cancelled`
- `remaining = effective_total - done == in_progress + pending + attention`
- `unassigned_active_count`：未归属里程碑且 `status not in {"done", "cancelled"}` 的任务数。
- 旧字段 `task_counts`（`total` / `done` / `open` / `blocked`）保持原语义不变，以确保 Classic Console 与既有测试完全向后兼容。
