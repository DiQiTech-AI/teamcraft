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
