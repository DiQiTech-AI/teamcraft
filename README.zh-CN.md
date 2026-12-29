<p align="right"><a href="README.md">English</a></p>

<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/TeamCraftLogoHorizontal-dark.png"><img src="assets/TeamCraftLogoHorizontal-transparent.png" alt="团匠 TeamCraft" width="560"></picture></h1>

<p align="center">
  <strong>让 AI 各司其职，协作交付。</strong>
</p>

团匠（TeamCraft，`teamcraft`）是一个本地优先、有状态的 AI 软件研发团队编排工具，运行在 <a href="https://github.com/herdrdev/herdr" target="_blank" rel="noopener noreferrer">Herdr</a> 之上。默认只启动一名 CEO 总工，再由 CEO 按需组建 CTO、研发、设计、测试或自定义专家——每名成员在独立 pane 中工作，拥有清晰的文件归属、实时可视化监控与人工把关的交付流程。

<p align="center">
  <img src="assets/console-overview-zh.png" alt="团匠运行台首页总览" width="100%">
</p>

## 核心优势

- **云端 + 本地模型混合协作，显著降低 Token 成本** — 让推理能力强的云端模型（如 Codex、Claude、Antigravity）负责方案规划与核心研发，本地模型（如 OpenCode + oMLX）承担常规编码与独立只读验收；内置用量账本自动区分本地 / 云端消耗、支持自定义模型单价与节省成本估算。
- **全流程可视化的本地运行台** — 无需翻滚终端日志，一屏掌控整个团队：
  - **实时协作拓扑图**：动态呈现成员关系与状态，隐藏已完成中间节点时自动以虚线穿透连接可见上下游。
  - **交互式任务依赖图（DAG）**：支持在界面内直接新建任务，并实时增删前置依赖（`depends_on`）与环路校验。
  - **全套运维视图**：9 列成员生命周期与任务状态表、事件与唤醒队列、用量与成本、模型费用配置、角色预设中心、暗色/亮色双主题与中英双语切换。
- **按成员隔离上下文，拒绝溢出与串味** — 每名成员在独立 pane 中运行，只保留与自己任务相关的精简上下文，避免超长对话触发有损压缩失忆或跨任务理解混乱。
- **防撞车、可审计、可安全恢复** —
  - **按需组队、角色与 Harness 解耦**：按任务动态启用所需角色，自由组合 `opencode`、`codex`、`claude`、`agy` 等多种 CLI Agent。
  - **非重叠文件所有权**：写任务必须声明互不重叠的 `--ownership` 范围，杜绝并发覆盖；评审与验收使用 `--read-only`，零写风险。
  - **安全恢复与人工把关**：恢复中断成员时先核对真实终端与会话事实，绝不盲目重发；CEO 负责拆解与复核，最终集成与发布由人确认。

### 模型用量节省与任务依赖关系视图

<p align="center">
  <img src="assets/console-usage-zh.png" alt="团匠运行台模型用量与成本节省面板" width="100%">
</p>

<p align="center">
  <img src="assets/console-dependencies-zh.png" alt="团匠运行台任务依赖与阶段关联关系图" width="100%">
</p>

## 环境要求

- **操作系统**：macOS 或 Linux（暂不支持原生 Windows）。
- **Python**：3.10 及以上。
- **Herdr**：已安装且在 Herdr pane 内执行命令（`HERDR_ENV=1`）。
- **Agent Harness**：`PATH` 中至少有一个 Herdr 支持的 CLI Agent（如 OpenCode、Codex、Claude Code、Antigravity `agy`）。
- **Web 运行台（可选）**：执行 `pip install -e .` 安装 FastAPI / Uvicorn 依赖即可启用。

## 快速上手

### 1. 安装到目标项目

```bash
git clone https://github.com/DiQiTech-AI/teamcraft.git
cd teamcraft
bash scripts/install.sh --target /path/to/your-project
```

> 可先用 `--dry-run` 预览变更；后续升级受管文件使用 `--force`。安装脚本会自动同步 `.agents/skills/` 与 `.claude/skills/`，并**严格保留**你已有的 `opencode.json` 与自建 `CLAUDE.md`。

### 2. 启动 CEO 并按需组队

在目标项目根目录的 Herdr pane 中执行：

```bash
# 默认先启动 CEO
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role ceo --kind opencode --name ceo \
  --task "拆解需求，按需创建研发与只读测试成员，明确验收标准，复核证据后向我汇报。"
```

按需派发多模型、多 Harness 成员（示例：强模型研发 + 本地模型独立只读验收）：

```bash
# 研发成员（声明非重叠文件所有权）
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer --kind agy --name dev_web \
  --ownership 'src/web/**' --ownership 'tests/test_web.py' \
  --task "完成功能实现并补充自动化测试。"

# 独立只读测试成员（指定本地模型，不占用编辑范围）
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester --kind opencode --name qa_local \
  --opencode-model omlx/Qwen4-35B-A3B-oQ8e-mtp \
  --read-only --delivery report_only --task-kind scout \
  --task "不修改仓库文件，独立审查改动并执行回归测试，输出验收报告。"
```

> 角色（`ceo` / `cto` / `developer` / `designer` / `tester`，或通过 `--responsibility` 自定义）与 `--kind` 相互独立，可自由搭配。

### 3. 启动本地 Web 运行台

```bash
pip install -e .
python3 -m teamcraft.supervisor start    # 或：teamcraft-console start
python3 -m teamcraft.supervisor status
```

浏览器打开 **`http://127.0.0.1:8765/static/index.html`**，粘贴 `.teamcraft/api/session-token` 中的本地令牌即可登录。

在运行台中可直接查看实时协作拓扑、在「任务依赖」页新建任务与管理前置依赖、处理异常接管以及查看本地/云端 Token 费用与节省估算。

常用后台管理命令：

```bash
python3 -m teamcraft.supervisor restart
python3 -m teamcraft.supervisor logs
python3 -m teamcraft.supervisor stop
```

## 常用操作

| 操作 | 命令 |
| --- | --- |
| 查看团队与成员实时状态 | `python3 .agents/skills/teamcraft/scripts/teamctl.py status` |
| 检查并安全恢复中断成员 | `python3 .agents/skills/teamcraft/scripts/teamctl.py resume <成员名>` |
| 验收完成后归档并释放文件范围 | `python3 .agents/skills/teamcraft/scripts/teamctl.py complete <成员名>` |
| 仅释放文件范围（不标记完成） | `python3 .agents/skills/teamcraft/scripts/teamctl.py release <成员名>` |
| 安全重置本地运行态（自动备份） | `python3 .agents/skills/teamcraft/scripts/teamctl.py reset --confirm-project /项目绝对路径` |

## 使用边界

- **默认仅限本机**：本地 API 与 Web 运行台默认仅绑定 `127.0.0.1` 并受本地 Bearer/CSRF 令牌保护，未启用远程或公网暴露。
- **团队协调而非系统沙箱**：`--ownership` 用于避免成员间任务冲突，最终改动仍应经复核后再集成。
- **人工把关交付**：最终合并、发布与异常升级决策始终由人确认。

## 延伸阅读

- [最佳实践指南](doc/TEAMCRAFT_BEST_PRACTICES.md) — CEO 提示词、独立验收、收工与异常恢复
- [发布流程](doc/RELEASING.md) — 版本策略与发布检查清单
- [项目进展](PROGRESS.md) 与 [变更日志](CHANGELOG.md) — 详细演进与交付记录

## Star History

<a href="https://www.star-history.com/#DiQiTech-AI/teamcraft&Date" target="_blank" rel="noopener noreferrer">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date&theme=light" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date" />
  </picture>
</a>

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。
