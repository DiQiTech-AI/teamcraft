<p align="right"><a href="TEAMCRAFT_BEST_PRACTICES.en.md">English</a></p>

# TeamCraft 最佳实践

## 1. 核心原则：只通过同一个 CEO 对话工作

在项目里启动一次 CEO。把目标、需求变更、审批决定和问题反馈都发到这个对话。
不要手动启动成员或绕过 CEO 单独派工。

CEO 负责拆解任务、划分互不重叠的 `--ownership`、安排 `--read-only` 复核，
并在独立验收后关闭空闲成员的窗格。

> TeamCraft 用本地 SQLite 保存状态，Web 运行台默认只监听回环地址 `127.0.0.1`。<br>
> 最终合并和发布由你确认。

## 2. 端到端工作流（从启动到交付）

### 第 1 步 · 安装并启动 Web 运行台

按[快速上手](../README.zh-CN.md#快速上手)的第 1、3 步安装 TeamCraft 并启动后台运行台。
跳过其中的成员启动示例。如果已经启动了 CEO，直接进入下方第 3 步。

### 第 2 步 · 启动 CEO

在 Herdr 窗格中进入目标项目根目录，运行一次以下命令。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch --role ceo \
  --kind codex --name ceo \
  --task '担任项目 CEO。初始化后等待我的任务说明。'
```

按已安装的工具选择 `--kind`，可用值包括 `codex`、`opencode`、`claude` 和 `agy`（Antigravity）。

### 第 3 步 · 一次说清任务

**CEO 提示词模板**

替换尖括号里的内容，粘贴到 CEO 对话中。

```text
请负责以下任务，从拆解到验收并汇报结果。
目标：<用户能看到或验证的结果>
背景：<相关文件、当前分支、未提交改动、已知问题>
范围：<允许改动的路径、禁改项、兼容性和依赖限制>
验收：<检查命令或操作、预期结果、需保留的证据>

先列出简短计划、分工和依赖，再执行。只在当前 Herdr 标签页按需开同级窗格。
为每名成员写明交付物和验收条件，写入范围互不重叠，复核和测试只读。
遇到权限请求、不可逆操作、范围冲突或证据不足时，暂停相关操作并等我决定。
汇报里程碑和阻塞。独立核验改动后，列出改动文件、测试结果和剩余风险。
```

**追加指令示例**

- “按计划继续，保持现有写入范围。”
- “新增验收项：空列表也能导出。先说明对范围的影响。”
- “请测试人员独立复现这个问题，附上步骤和实际输出。”
- “暂停扩员，列出当前阻塞、各成员负责的路径和下一步。”

### 第 4 步 · 在 Web 运行台查看进度（可选）

打开 <http://127.0.0.1:8765/static/index.html>，粘贴 `.teamcraft/api/session-token` 中的令牌。
查看任务依赖、成员状态和验证证据。关闭浏览器后，成员仍会继续运行。

### 第 5 步 · 独立验收并收尾

CEO 对照验收标准检查实际 diff、运行相关测试并核对输出。成员自述或状态变为空闲都不足以证明验收通过。
验收通过且成员处于 `idle` 或 `done` 时，CEO 用 `complete <member> --close-pane` 释放写入范围并关闭窗格。
保留仍在工作或受阻的窗格。你根据证据和剩余风险决定是否合并或发布。

## 3. 角色、模型与协作习惯

**指定工具和模型。** 可以直接告诉 CEO “架构和开发用能力强的云端模型，只读测试用 OpenCode 跑本地模型”。
常用组合可在 Web 运行台的配置中心设为角色默认值。

**划分写入范围。** 日常默认在同一个工作区直接修改文件，按需才用独立的 Git worktree。

- 并行写入者用 `--ownership` 分别声明项目相对路径，如 `src/api/**` 和 `tests/api/**`。
- 这项约定用于协调分工，无法提供操作系统级隔离。若两人都要改同一文件，先后交接。
- 复核和测试使用 `--read-only`。需要修复时，交回负责该路径的成员。

成员启动时自动设置窗格标签 `<角色> · <任务名>`，可用 `--label` 覆盖。

## 4. 暂离、收工与退出

### 暂离保持运行

在 Herdr 中先按 `Ctrl+B`，再按 `Q`。返回时运行 `herdr` 或 `herdr session attach <name>`。
详见 [Herdr 会话持久化指南](https://herdr.dev/tui/docs/persistence-remote/)。

### 收工提示词

```text
请停止新增成员，等当前写入结束，检查未提交改动，关闭已验收且空闲的成员窗格。
列出已完成项、未提交文件、阻塞和下次继续的第一步。保留会话记录。
```

### 有序退出

1. 等待写入结束，确认改动已保存，再正常退出其余成员和 CEO。
2. 默认保留 `.teamcraft/teamcraft.db` 供下次续接，然后关闭剩余窗格。
3. 只有确认其他项目都不再使用 Herdr 时，才在最后运行 `herdr server stop`。

**可选：清空运行记录。** 仅在需要从头开始时，在目标项目根目录运行以下命令。

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py reset --confirm-project "$(pwd -P)"
```

仍有活跃的非终态成员时，命令会拒绝执行。重置会将旧数据库自动归档到 `.teamcraft/archive-*`，不会修改源码。

## 5. 常见异常恢复

- **`agent_pane_busy` 或启动超时。** 让 CEO 先查 `status` 和原窗格，再用 `resume <member>` 恢复。
  只有确认提示词尚未发出时，才加 `--prompt-action send`。
- **误关 CEO 窗格。** 在同一 Herdr 会话的项目根目录先只读检查 `status`，再运行
  `python3 .agents/skills/teamcraft/scripts/teamctl.py resume ceo --from-pane "$HERDR_PANE_ID"`。
  默认只检查提示词投递情况，不会自动重发。核对 CEO 身份和会话后再派工。
- **升级后出现 `TeamCraft runtime Skill identity drifted; dispatch is blocked`。**
  先完成并提交在手工作，退出 CEO（必要时用 `complete ceo --force` 将其标记为终态）。
  按第 4 节重置运行记录，再按第 2 节用新版 Skill 启动 CEO。
