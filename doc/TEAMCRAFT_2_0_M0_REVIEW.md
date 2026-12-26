# TeamCraft 2.0 M0 架构审计与实施审查报告

> 状态：ADR-001 与 M0 退出门禁已获**原则接受**；M1-01 至 M1-07 已验收；M1-08 的协议、Codex/OpenCode 入口及安装契约已实施，离线门禁通过（证据见第 12.11 节）。M1-02 原有的 Python 3.10/Linux/CI 条件已关闭（证据见第 12.7、12.9 节）。Owner 于 2026-11-02 决定采用 SQLite-only Fresh Start，最终 Runtime 于 2026-11-04 通过 GitHub Actions run 41779790463 @ `6638341`（第 12.9 节）。OpenCode 实际模型调用因 `provider.no-route` 未能验证 Skill 加载；记录为限制，不以 Mock 代替。项目不提供生产 JSON→SQLite 迁移或 JSON 回滚。M2-01 至 M2-06 已完成并关闭（第 12.10–12.16 节）。2026-11-08 Owner 决定将 M2-07、M2-08、M2-09 登记为**实现任务完成**（第 12.18 节）：这不改变验证事实——M2-08/M2-09 的真实 Herdr 投递、响应丢失/重启恢复、身份漂移与可信宿主回执验证仍为**未验证（不是通过）**（第 12.17 节）。M3-01 API 安全壳已完成实现并通过 CEO 验收：73 项定向测试、468 项 core 回归、89 项 Skill 回归、lint 与本机 loopback HTTP 冒烟均通过；本工作树尚未运行 GitHub Actions（验收记录见第 12.18 节）。M3-04 Command API、持久调度闸门（schema v15）与 teamctl CLI 对等已完成实现并通过本机自动化回归（67 项定向 + 18 项 CLI 对等/解析器 + core 全量 638 项；tester 首轮两项阻塞缺陷与 CLI --help 启动缺陷均已修复；证据见第 12.19 节）；M3-05 最小 Web 控制台已完成实现并通过本机自动化回归与 loopback HTTP 冒烟（35 项定向 + core 全量 673 项；其 wheel/sdist 打包缺口已关闭，wheel、sdist 与安装态 WEB_ROOT 的资产证据见第 12.20 节），真实浏览器/E2E 属 M3-06，GitHub Actions 未在本工作树运行，均维持**未验证**。M3-06 Chromium 浏览器 E2E 套件已完成实现并经本机可重复验证（2026-11-11）：`tests/test_web_m306.py` 以纯标准库 CDP 客户端驱动真实无头 Google Chrome 157.0.8103.50，覆盖 M3-06 恢复矩阵，连续两次全量 **20 passed、退出码 0**，core 全量 **693 passed / 115 subtests / 退出码 0**，并据此修复 `teamcraft/api/web/app.js` 六处真实控制台缺陷（证据见第 12.21 节）。该套件的一切 runtime 场景均为 Fake Herdr 走同一套 Core 原语，**不构成真实 Herdr 证据**——真实 Herdr 投递/重启恢复/身份漂移、可信宿主回执、GitHub Actions 与非 Chromium 引擎维持**未验证**。M4-06 集成冲突与安全清理已完成实现并经独立 tester 验收 PASS（2026-11-26）：base 漂移检测与 `git merge-tree --write-tree` 纯内存冲突探测、显式 `itg-` 前缀集成 Task、证据门控的受控 Worktree 清理（唯一删除面 `git worktree remove` 永不带 `--force`、branch/commit 全部保留）与 crash 后 reconcile 均落地；M4-06 定向 21 tests OK、M4 相邻回归 318 tests OK、全量 1466 tests 通过 + 1 skip、0 失败、0 error（在隔离 venv 安装 `.[test]` 依赖后），独立 tester 复核给出 PASS；无 Schema 变更、无 HTTP API 面（延期至 M6-02）；真实 Herdr 与 GitHub Actions 未运行，维持**未验证**（证据见第 12.32 节）。
>
> 报告版本：v2.9（M4-06 集成冲突与安全清理独立验收 PASS 登记，第 12.32 节）
>
> 后续状态索引（2026-12-17）：M2–M6 整体验收、CI 更正与全绿记录见 §12.60–§12.65；Lane A–E 后 2.0 工作流、云端正向派发路径更正与 OpenCode 隔离实机验证见 §12.66。CI 恢复与当前全绿基线见 §12.69。
>
> 审计日期：2026-10-21；ADR-001 设计修订：2026-10-22；M1-01 门禁与规划一致性修订：2026-10-23；M1-02 实施记录：2026-10-23；M1-02 有条件验收登记：2026-10-24；运行目录统一及 CEO Protocol 规划复核：2026-10-27；M1-05 验收与旧 M1-06 授权：2026-11-01；SQLite-only Fresh Start 决策与 M1-06 验收：2026-11-02；M1-07 授权及运行环境门禁：2026-11-02；M1-07 最终验收关闭：2026-11-04；M1-08 CEO Protocol 接受及实施：2026-11-04；M2-02–M2-06 验收关闭：2026-11-04 至 2026-11-05；M2-08 首次启动修正与 M2-09 状态登记：2026-11-07；M2-07–M2-09 实现完成登记与 M3-01 验收关闭：2026-11-08；M3-04 实现完成登记：2026-11-10；M3-05 Web 控制台实现完成登记：2026-11-10；M3-05 package-data 打包缺口关闭登记：2026-11-10；M3-06 Chromium 浏览器 E2E 实现完成登记：2026-11-11；M4-06 集成冲突与安全清理独立验收 PASS 登记：2026-11-26
>
> 产品需求与里程碑目标：[TEAMCRAFT_2_0_PLAN.md](TEAMCRAFT_2_0_PLAN.md)；本文第 9 节是 M1–M6 任务 ID、依赖和逐项验收的唯一权威来源
>
> 仓库基线：原始审计 `main` / `d9d95a6`；M1-02 开工基线 `docs/teamcraft-2-0-planning` / `e9111c8`；本轮规划修订前运行目录更新提交 `924dfad`
>
> M0 审计轮范围（历史）：架构审计、差距分析、ADR 候选和 M1–M6 实施拆解；当时未修改产品代码。该会话另有用户授权的 DIQI 创建、命名和 Pane 布局操作；启动 DIQI 前，主 Agent 因原 `state.json` 绑定另一 Herdr Session，手动且可逆地将其移动为归档文件。这些是编排运行变更，不属于产品实现或本报告的验证动作。当前 M1-02 只修改获授权的包、Skill、安装器、文档和离线测试，未操作 Herdr 会话

## 1. 审查结论

当前 TeamCraft 是一个可工作的 Herdr 团队管理 Skill，而不是 PRD 所描述的完整编排服务。真实核心只有一条同步调用链：Skill/用户调用 `teamctl.py`，脚本在 `.teamcraft/state.json` 中预留成员和 Ownership，再直接调用 Herdr CLI 创建 Pane、启动 Harness、提交 Prompt，并通过 Herdr 实时查询完成状态检查和保守恢复。项目还包含六个 OpenCode 角色配置、一个安全安装器和两组回归测试。

现有实现已经形成必须保留的兼容基线：

- 角色与 Harness 分离，支持 CEO、CTO、Developer、Designer、Tester 和 Custom；
- 写入成员必须声明非重叠 Ownership，只读成员不能占用 Ownership；
- `status` 将持久化阶段与 Herdr 实时信号分开，无法核实时返回 `unknown`；
- `resume` 核验 Pane、terminal、Harness、成员名和原生 Agent Session，歧义时默认检查而不重发；
- JSON 状态使用原子替换、全局状态锁和成员生命周期锁；
- `complete`/`release` 不终止进程，`working`、`blocked`、`unknown` 默认不能释放；
- OpenCode 角色通过 Pane 局部配置选择，不覆盖用户已有的全局/项目配置；
- 安装器先做完整预检，拒绝符号链接目标，保留已有 `opencode.json`，支持幂等和 dry-run。

M0 审计时点（2026-10-21）PRD 中的 SQLite、Task DAG、Attempt、Event/Command、Scheduler、Watcher、Web/API/SSE、Approval、Worktree、Verifier、GitHub PR 和成本路由均未实现（2026-11-08 状态更新：SQLite Core、Task/Attempt/DAG、Event/Command、Scheduler/Leader、Watcher 与 report-only Verification/Approval 已随 M1-03 至 M2-06 落地并验收；M3-01 API 安全壳已验收关闭；Worktree、GitHub PR、SSE、业务 Query/Command API 与成本路由仍未实现；以第 9、12 节为准）。M1 不应先启动 Web 或 Worktree；应先把上述现有语义写成兼容契约，然后引入 SQLite Core，并在一次有冻结、代际栅栏和回滚条件的切换中将旧 JSON 从写入真源迁移为只读兼容视图。M2 再把直接 Herdr 调用收口为 Adapter，并增加确定性调度、观察和恢复。由于 FR-011 Verifier 和 FR-012 Approval 都是 P0，M2 还必须在 M3 Web 验收前提供面向 report-only/scout 的最小程序化验证和持久审批门禁；M4 负责 Worktree、Diff、Commit、local-only 和 direct-PR 的完整证据链。在 M4 之前，共享工作树上的验证不能证明普通 ship 产物与某个隔离执行一一对应，因此普通 ship 必须保持未交付状态，不能宣称已满足完整 P0 闭环。

截至 2026-11-08，仓库已有独立薄 `teamcraft-ceo` Skill、唯一 CEO_PROTOCOL.md、detached version/hash manifest 和 OpenCode 薄 CEO Agent；M2-08 的两阶段身份绑定初始化 Runtime（`teamcraft/ceo_initialization.py`，Schema v13/v14）与 M2-09 持久 Wake Dispatcher（`teamcraft/wake.py`，Schema v12 及 `wake-*` CLI 入口）已落地代码，Claude Code 入口仍延至 M6-06。但初始化与 Wake 的可信宿主回执、reset 后真实首次启动、真实 Herdr 投递/重启恢复/身份漂移仍为未验证（第 12.17、12.18 节），`assumed_default` 只是显式临时假设，不构成宿主证明。`teamctl.prompt_member()` 已保留“提交前记录可能已投递、结果歧义不自动重发”的安全语义，可作为后续持久 Command/Reconcile 的兼容基础；Prompt 投递（submitted）、Agent 接收（acknowledged）、执行结束（execution_finished）与 Task 完成在 M2-03 后已分别建模、不再混同。以下新增设计是 ADR-001 的待人工审查扩展，不改写或自动扩大 2026-10-23 的原则接受范围。

规划与审计文档的规范目录是 `doc/`：PRD 位于 `doc/TEAMCRAFT_2_0_PLAN.md`，本报告位于 `doc/TEAMCRAFT_2_0_M0_REVIEW.md`。早期草案中的 `docs/` 写法已修正，不再作为当前路径说明；目标目录树中的其他文档仍只是未来建议。

## 2. 审计范围与证据

M0-01 原始审计覆盖（下列 Skill 路径是当时基线；M1-02 实现已迁移到 `.agents/skills/teamcraft/`）：

- 产品与使用说明：`README.md`、`README.zh-CN.md`、`PROGRESS.md`；
- Skill 契约：`.agents/skills/herdr-team/SKILL.md`；
- 运行实现：`.agents/skills/herdr-team/scripts/teamctl.py`；
- Harness 配置：`.opencode/agents/herdr-*.md`、`opencode.example.json`；
- 安装：`scripts/install.sh`；
- 测试：`.agents/skills/herdr-team/tests/test_teamctl.py`、`tests/test_install.py`；
- 目标基准：`doc/TEAMCRAFT_2_0_PLAN.md`。

M0-01 原始基线没有 `pyproject.toml`、Python 包目录、前端工程、CI 工作流或数据库迁移目录。M1-02 实现仅新增 `pyproject.toml` 与无副作用的最小 `teamcraft` Python 包边界；前端、CI 和数据库迁移仍不存在。当前 `.teamcraft/`、为保护本仓库既有本地数据而保留的 `.herdr-team/` 忽略项，以及本地 `opencode.json` 由 `.gitignore` 排除；新安装项目只写入 `/.teamcraft/` 与 `/opencode.json`。基线测试使用临时目录，没有读取或改写项目的实际 `state.json`；但 M0 会话在审计之外曾按用户授权创建、命名和移动 DIQI Pane。启动前，主 Agent 发现原 `state.json` 绑定另一 Herdr Session，遂手动且可逆地把它移动到归档文件名，再启动 DIQI；这不是 Herdr 自动归档。因此不能笼统声称该次运行状态或布局完全未变。架构结论只依据受跟踪实现、PRD、测试和版本探测，不把那次编排操作当作产品能力验收。本次运行目录统一没有读取、移动或改写真实 `.herdr-team/`，也未操作 Herdr 会话。

## 3. 当前真实架构

**后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。

### 3.1 组件与边界

```mermaid
flowchart LR
    U[用户或 CEO] --> S[teamcraft SKILL.md]
    S --> CLI[teamctl.py CLI]
    CLI --> V[输入/Harness/路径预检]
    CLI --> JS[(.teamcraft/state.json)]
    CLI --> FL[state.lock + member.NAME.lock]
    CLI --> H[Herdr CLI JSON 接口]
    H --> P[Herdr Pane]
    H --> A[Codex / OpenCode Harness]
    OC[.opencode/agents/herdr-*.md] --> A
    CFG[OPENCODE_CONFIG_CONTENT] --> A
    A --> W[同一项目工作目录]
    H --> CLI
```

边界结论：

1. `teamctl.py` 同时承担 CLI、领域校验、状态存储、Herdr Adapter、Pane 布局、成员恢复和输出序列化，尚无独立 Core 或服务层。
2. `.teamcraft/state.json` 是成员编排记录，但并非完整历史数据库。Task 是成员记录中的文本字段，Member、Task、Attempt、Session 尚未独立建模（`teamctl.py:648-658`）。
3. Herdr 是运行态观测源。`status` 在锁内取得 JSON 快照，随后逐成员查询 Herdr；查询失败时输出 `unknown` 和 `inspection_error`，不会展示缓存状态冒充实时状态（`teamctl.py:824-863`）。
4. Worker 共享同一项目目录。Ownership 只做派工冲突协调，Skill 明确声明它不是文件系统权限隔离（`SKILL.md:31-33`；`README.md:168-174`）。
5. OpenCode 模型选择是静态配置。六个角色配置均指向同一 oMLX 模型；`opencode.example.json:1-18` 给出本地 Provider 示例，尚无运行时 Router、预算或故障升级策略。
6. 安装器把 Skill、测试、脚本、角色配置和配置模板复制到目标项目；它不是包管理器，也不安装依赖（`scripts/install.sh:50-78`；`README.md:93-101`）。

### 3.2 启动调用路径

`teamctl launch` 的实际顺序如下：

1. 要求在 Herdr 环境中运行，并要求 `HERDR_SOCKET_PATH`（`teamctl.py:102-118`）。
2. 校验成员名、超时、项目根、任务文本、角色责任和 Ownership；非 CEO 写入成员没有 Ownership 会被拒绝（`teamctl.py:618-635`）。
3. 从已安装 Herdr 的 kind 列表确认 Harness，并确认可执行文件在 `PATH`（`teamctl.py:335-351`）。
4. 查询同名实时 Agent、解析调用 Pane、计算当前 Herdr Session 身份（`teamctl.py:364-384`、`:109-118`）。
5. 在状态锁中检查 Session、成员名和 Ownership 重叠，先把 `reserved` 成员写入 JSON（`teamctl.py:310-332`）。这保证外部布局改变之前先记录意图。
6. 读取 Pane 几何并选择安全拆分方向；调用 `herdr pane split --no-focus`。OpenCode 额外注入仅覆盖 `default_agent` 的 Pane 局部 JSON（`teamctl.py:401-416`、`:475-496`、`:499-534`）。
7. 将阶段记为 `start_requested`，调用 `herdr agent start`，再用 `agent get` 记录 Pane、terminal 和原生 Session（`teamctl.py:537-565`）。
8. 在提交 Prompt 前先设置 `prompt_may_have_been_delivered=true`，再调用 `herdr agent prompt`。超时或失败统一视为结果歧义，禁止自动重发（`teamctl.py:568-601`）。
9. 输出成员摘要，包括持久化阶段、实时状态、只读标志和 Ownership（`teamctl.py:604-615`）。

### 3.3 状态、锁与恢复路径

- `StateStore` 使用 `fcntl.flock` 串行化 JSON 读写，以同目录临时文件、`fsync` 和 `os.replace` 原子替换状态文件（`teamctl.py:125-169`）。因此当前原生平台是 macOS/Linux，README 声明 Python 3.10+ 且不支持原生 Windows（`README.md:53-59`）。
- 每个成员另有非阻塞生命周期锁，避免同名成员同时 `launch`、`resume`、`complete` 或 `release`（`teamctl.py:171-189`、`:889-910`）。
- Session 身份由 Herdr socket 的解析路径、设备号和 inode 组成；状态属于其他 Herdr Session 时拒绝自动接管（`teamctl.py:109-118`、`:203-207`）。
- `resume` 先验证记录 Pane 的 terminal、成员名、Harness 和原生 Session；Pane 移动后可以用唯一成员名重新定位，但仍需验证身份（`teamctl.py:688-755`）。
- 对 `split_requested/split_ambiguous`，默认返回检查指令，只有显式 `--split-action retry` 才重试；对可能已经提交的 Prompt，默认 `inspect`，只有显式 `send`/`skip` 才推进（`teamctl.py:758-821`）。
- `status` 支持 `blocked/working/idle/done/unknown/missing`。Skill 规定 `idle` 和 `done` 都可表示 Agent 已稳定下来，但它们都不应自动推导新的 2.0 Task 已验收完成（`SKILL.md:79-87`）。
- `complete` 和 `release` 只修改记录并清空 Ownership，不关闭 Pane；实时状态为 `working`、`blocked`、`unknown` 时必须显式 `--force`（`teamctl.py:866-886`）。

### 3.4 安装和角色配置路径

安装器先构造受管文件清单并拒绝源或目标路径中的符号链接（`scripts/install.sh:50-78`、`:81-97`），在任何写入前预检全部冲突（`:170-221`），随后以原子复制/写入执行（`:113-148`、`:223-240`）。已有 `opencode.json` 无论 `--force` 与否都保留（`:204-211`）。

六个 OpenCode Profile 是角色提示和权限模板，不是独立运行服务。Developer 等角色将编辑和 shell 设置为 `ask`，拒绝外部目录、网络搜索和子任务；CEO Profile 可以编辑项目文件，但同样拒绝外部目录和子任务。`teamctl` 在 Pane 层选择 `herdr-<role>`，同时保留既有 `OPENCODE_CONFIG_CONTENT` 其他字段（`teamctl.py:471-496`）。

## 4. 兼容性矩阵

| 兼容面 | 当前真实行为 | 2.0 约束 | M1/M2 兼容验收 |
|---|---|---|---|
| Skill 入口 | `.agents/skills/teamcraft/SKILL.md` 指导原 `teamctl.py`；M0-01 基线路径为 `.agents/skills/herdr-team/` | M1-02 直接改名目录与 frontmatter 并同步 installer/README/测试；旧入口未对外部署，故不保留旧目录、窗口或别名 | 新路径承接相同命令语义；参数/默认值/stdout JSON/退出码不变；既有 59 项回归迁移通过并增加新入口发现/安装契约；最终状态以 M1-02 验收为准 |
| CLI 命令 | `launch/status/resume/complete/release`（`teamctl.py:917-966`） | 旧命令至少一个可见版本稳定 | 参数、默认值、stdout JSON 关键字段、错误退出码建立 golden/contract 测试 |
| 角色/Harness | 六类角色；`--kind` 独立选择 Harness | Core 不直接推理，仍经 Herdr | Adapter 接受现有 role/kind/agent args；未支持 kind 保持预检失败 |
| Ownership | 精确路径或尾部 `/**`；父子范围冲突；终态释放（`:264-332`） | 保留重叠检测并加入 Task/Attempt | 同一组合法/非法输入与并发预留结果一致；新增 Diff Gate 不削弱原规则 |
| read-only | 不能带 Ownership；Prompt 明令不编辑（`:264-266`、`:436-458`） | Scout/审计不获得写权限 | 数据库保存 read-only；Scheduler 不分配写租约；现有 CLI 拒绝组合保持一致 |
| 持久化路径 | `.teamcraft/state.json`，version 1；发现旧 `.herdr-team/state.json` 时 fail closed | SQLite 成为新真源，旧 JSON 不原地覆盖 | 迁移前备份+摘要；切换前 Reconcile；旧 JSON 只读导出或归档，不双主写；目录改名不自动迁移 |
| 原子性/锁 | `state.lock` + `member.<name>.lock`；原子替换 | SQLite 事务、条件更新、Leader Lease | 并发 Ownership 和同成员生命周期测试继续通过；跨进程派工最多一次获得租约 |
| Session 身份 | socket path/device/inode + Pane/terminal/native session | Task/Attempt/Session 分离 | 不允许只凭名字接管；所有恢复仍验证已有身份并保留无法核实时的 UNKNOWN |
| 状态显示 | 阶段与 `agent_state` 分开；检查失败为 `unknown` | Task/Attempt/Session 三层状态 | 不把 `idle`、`done`、Pane 存活直接映射成 Task DONE；兼容输出继续提供旧字段 |
| 保守恢复 | split/start/prompt 歧义先记录，默认 inspect | Watcher 只观察；未知结果不盲重试 | 默认恢复不产生第二 Pane/Prompt/外部副作用；新 Attempt 前必须有确定证据或人审 |
| 完成/释放 | 不关 Pane；危险实时状态需 `--force` | 高风险动作走审批和审计 | 旧命令仍不终止 Agent；新的 cancel/stop 是独立显式 Command |
| OpenCode 配置 | Pane 局部覆盖 `default_agent`，要求角色文件存在 | Router 可选 Harness/Model | 不覆盖用户 Provider；静态 Profile 仍可运行；Router 决策另行记录 |
| 安装器 | 项目内复制，预检后写入，保留配置，拒绝 symlink | 需部署 Core/API/Web 资产和迁移工具 | 旧安装场景 10 项测试全过；新增文件仍遵守预检、幂等、dry-run 和配置保留 |
| 人工权限 | 最终集成/发布由人确认（`README.md:7-9`） | merge/deploy/delete worktree 默认审批 | 未经批准不自动 merge、部署、清理脏 Worktree 或重复高风险命令 |

## 5. 目标能力差距

状态定义：**已有**表示当前实现满足目标的核心语义；**部分**表示可复用但缺少目标领域模型或闭环；**缺失**表示仓库中没有实现证据。本表随里程碑验收更新：状态列反映本报告 v2.3（2026-11-08）时点；行内注明"实机/真实宿主未验证"的项目不是通过，只是尚未验证；验收细节以第 9、12 节为准。

| FR | 状态 | 当前证据与差距 |
|---|---|---|
| FR-001 项目注册 | 部分 | `resolve_project_root` 可验证现有目录；首次 CLI/Scheduler 操作幂等建立带 ID 的 Project 行并以 `project:<project_id>` 租约约束（M2-02，第 12.13 节）；仓库/权限检查与项目级配置集仍未实现 |
| FR-002 Task CRUD | 部分 | Core 已有带 version 的 Task/acceptance 持久模型与命令（M1-04/M2-03 Brief、WorkerReport 绑定 Task/Attempt 版本）；成员 launch 任务文本仍在 members 兼容记录中；面向操作的 CRUD API 属 M3-02/M3-04 |
| FR-003 Task DAG | 部分 | M1-04 实现依赖表、循环路径检测（返回具体路径）、READY 推导与优先级排序；M2-02 Scheduler 按 READY/配额/Ownership 原子领取（第 12.13 节）。DAG 的 CRUD API 与 Web 图属 M3/M6 |
| FR-004 Attempt/Session 独立 | 部分 | M1-04 起 Task/Attempt/Session 在 Core 中独立建模并可分层查询，Prompt 投递、执行结束与 Task 完成在 M2-03 后分别记录；`members` 表保留运行时兼容视图（pane/terminal/native session 与阶段），legacy Member 混合形态仅存于兼容层 |
| FR-005 SQLite/事件 | 部分 | M1-03 实现 SQLite Storage、Schema migration、WAL/外键、在线备份与版本过新拒写；M1-05 实现 append-only Event、单调 `seq`、Command 幂等键/evidence version/CAS（`teamcraft/storage.py`、`teamcraft/events.py`、`teamcraft/commands.py`）；M1-07 后 Runtime 以 SQLite 为唯一权威源（第 12.6–12.9 节）。尚无独立 Outbox 机制，Domain Event 实体审计关联留待后续集成（第 9.1 节 M1-05 后续门禁） |
| FR-006 Herdr Adapter | 部分（离线契约完成） | M2-01 落地 `teamcraft/herdr_adapter.py`：统一超时、JSON 形状、稳定错误码与 capability/pane/agent start/get/prompt/read/stop 接口；`teamctl` 生产路径经 typed Adapter 且保持 claim-before-effect（第 12.10、12.12 节）；Fake 契约测试离线可跑。Herdr 0.9.3 之外的可选实机契约未运行 |
| FR-007 Watcher/恢复 | 部分 | `status/resume` 人工保守恢复之外，M2-04 已实现 caller-driven 低频 Watcher：liveness/activity/progress 三类信号、`seq`+dedupe key 幂等事件、无进展/deadline 阈值与退避；M2-05 提供 wait/cancel/reconcile 持久 Command、UNKNOWN 结算与核验后取消（第 12.14、12.15 节）。无常驻后台进程；订阅式事件源未验证，自动 Reconcile 仍由 CLI/Scheduler tick 触发 |
| FR-008 Ownership | 已有（协调级） | 路径规范化、重叠拒绝、只读语义和并发测试已存在；没有 OS 沙箱和 Diff Gate |
| FR-009 Web UI | 部分（M3-01 已验收；M3-02–M3-06 实现完成） | HTTP 面已有通过 CEO 验收的 M3-01 安全壳 `teamcraft/api/`（loopback 默认、token/Origin/CSRF、request ID、统一错误、静态边界、健康分层；证据见第 12.18 节），并已挂载 M3-02 Query、M3-03 SSE 与 M3-04 Command 业务路由；内置零依赖最小控制台 `teamcraft/api/web/`（经 `http://127.0.0.1:8765/static/index.html` 提供，仅展示真实 API 数据，M3-05 登记见第 12.20 节）。真实浏览器/E2E 的 Fake-Herdr 场景已由 M3-06 无头 Chromium 套件覆盖（第 12.21 节），真实 Herdr 场景与非 Chromium 引擎仍未验证。`examples/team-demo/index.html` 是实机协作产物示例，不是 TeamCraft 控制台 |
| FR-010 CLI/Web 共享命令服务 | 部分 | CLI 运行状态读写已经由 SQLite Core 与带 fencing 的 Command 边界承接（M1-07，第 12.8–12.9 节），不再直写 JSON；Web 侧的 Query/Command API（M3-02/M3-04）与 CLI 走同一 Core 转换与同一数据库（第 12.19 节），Web 控制台（M3-05）仅消费这些路由（第 12.20 节） |
| FR-011 Verifier | 部分 | M2-06 落地 report-only/scout 最小验证：仅执行项目持久化、人工批准的 argv（`shell=False`），有界输出 artifact+SHA-256、退出码与 verifier/config version 绑定，并按同一 evidence version 做 Approval（第 12.16 节）；无验证命令不 PASS。Worktree/Commit/Diff 的完整 Verifier 与 ship 验证留待 M4 |
| FR-012 用户审批 | 部分 | M2-06 已有持久化 Approval 实体：绑定 verification 与完整 evidence version，accept/reject 可审计、同幂等键幂等，证据变化使旧批准失效（第 12.16 节）；merge、部署、脏 Worktree 清理等高风险动作的统一审批门禁属 M4 |
| FR-013 Worktree | 缺失 | 当前所有 Pane 使用同一 `cwd`（`teamctl.py:507-510`） |
| FR-014 SSE | 缺失 | 没有 Event 序号、流和断线补拉 |
| FR-015 Model Router | 部分 | 用户可选 `--kind`，OpenCode Profile 静态指定 oMLX；没有策略、风险、健康、预算或决策原因 |
| FR-016 GitHub PR | 缺失 | 没有 `gh` 探测、PR 状态或发布门禁 |
| FR-017 Workflow DAG 图 | 缺失 | 无 DAG 数据和 Web |
| FR-018 Token/成本 | 缺失 | 没有 usage 数据；不得把缺失值解释为 0 |
| FR-019 重试/失败升级 | 部分 | M2-05 已实现 `max_attempts`（默认 3，建 Attempt 时事务内强制）、无进展/任务超时升级 NEEDS_HUMAN、UNKNOWN 占位与需审批的有界 retry（第 12.15 节），并保持"歧义不自动重试"；失败分类、预算与云端升级流程留待 M5-03 |
| FR-020 项目策略 | 部分 | 已有分散的项目级策略：Scheduler 并发配额与优先级（M2-02）、项目级 verifier argv 配置（M2-06）、`max_attempts`（M2-05）与 Brief 时钟默认值并绑定 digest（第 10 节第 18 条）；尚无统一的并发/Verifier/审批/路由项目策略模型与 API |
| FR-021 Review 专家 | 部分 | Tester/Custom/CTO 可按需启动；没有基于 Task 的交叉审查策略 |
| FR-022 远程访问 | 缺失/P2 | 当前仅本地 Herdr；已验收的 M3-01 安全壳默认只绑 loopback，非 loopback 绑定需显式 ack（第 12.18 节）；TLS、VPN/SSH 入口无设计实现 |
| FR-023 多机 Worker | 缺失/P2 | 单机实现，符合当前非目标 |
| FR-024 CEO Protocol/跨 Harness | 部分 | M1-08 建立单一协议、Codex/OpenCode 薄入口与安装契约并通过 Codex 0.166.0 实机发现；OpenCode v2.0.29 入口实机调用因模型 `provider.no-route` 未完成；Claude 延至 M6-06；M2-08 两阶段初始化握手与 Session/nonce 绑定已实现（实现任务按 2026-11-08 Owner 决定登记完成），可信宿主回执与实机初始化仍未验证（第 12.17、12.18 节） |
| FR-025 CEO 初始化/Wake | 部分（实机未验证） | M2-08 已实现初始化握手：Prompt 前绑定 server/team、Session、pane/terminal、Attempt 与协议 pin/nonce，两阶段身份绑定与 dispatch gate，live-only 非可移植身份显式且受完整进程/socket 指纹核验；M2-09 已实现持久 Wake 队列、dedupe/优先级窗口合并、ack/处理游标与 `wake-*` 手动入口（第 12.17、12.18 节）。auto-start 默认关闭；真实 Herdr 投递、重启恢复、身份漂移与可信宿主回执未验证 |

除 FR 清单外，当前已有而目标必须继续支持的能力是项目内安全安装、配置保留、角色模板、Pane 自动布局和焦点保持。这些能力不应在引入 Python 包或服务进程时丢失。

## 6. 可复用组件与改造边界

| 组件 | 复用判断 | 建议动作 |
|---|---|---|
| `SKILL.md` | 直接保留，作为外部操作契约 | M1-02 实现（已条件验收）已将目录与 frontmatter 改为 `teamcraft` 并同步 installer、README 与命令路径引用；不设双入口；2026-10-27 后续修订将状态目录统一为 `.teamcraft/` 并对旧状态 fail closed；后续只在对应能力实现后补充 2.0 命令 |
| `teamctl` 参数与 JSON 输出 | 外部兼容面，可复用 | 保留脚本为薄入口；内部逐步转调共享 Command Service/Herdr Adapter |
| `run_process/run_herdr` 与响应解析 | 可提取 | 移到 `adapters/herdr.py`，定义超时、错误归一化、能力探测、Fake Adapter 契约 |
| `StateStore` | 仅用于迁移和兼容 | 冻结 version 1 读取器；SQLite 切换后不得与 DB 双主写；保留原文件快照和只读导出 |
| Ownership 规范化/重叠算法 | 高价值复用 | 移到 Core ownership 模块并保持输入语义；增加大小写策略、symlink/实际 Diff 检查，不改变现有 CLI 合法集合 |
| Prompt/Brief 构造 | 部分复用 | 保留现有角色、责任、Ownership 和只读要求；由 M2-03 分层注入 Task/Attempt、任务文件版本、验收和禁止操作，并在 Herdr prompt 前持久化 Command；不复制完整 CEO Protocol |
| `teamcraft` 运行 Skill | 直接保留 | 继续负责 Herdr 会话和 Agent 运行；新增 `teamcraft-ceo` 只作协议加载入口，不回退到旧 `herdr-team` 名称，也不复制 Core/Herdr CLI |
| Pane 拆分方向和 `--no-focus` | 直接复用 | 留在 Herdr Adapter/Workspace 调用层；契约测试固定 Pane 参数 |
| Session/occupant 核验 | 高价值复用 | 作为 Reconcile 核心；禁止简化成仅按成员名或 Pane ID 恢复 |
| 保守恢复状态 | 高价值复用 | 映射为 Command `unknown`、Attempt `UNKNOWN` 和需人工处理事件；默认仍不重发 |
| OpenCode Profile | 可继续使用 | 保持静态回退；Router 只选择/记录，不在迁移时覆写用户 Provider/Model |
| 安装器 | 可扩展 | 保留全量预检、原子写、symlink 拒绝、配置保留和幂等；新增依赖安装需单独设计，不能暗中联网 |
| 现有单元测试 | 必须保留 | 提升为 compatibility suite；Fake Herdr 继续离线运行，另加当前 Herdr 版本的可选实机 contract suite |
| `teamctl.py` 单文件结构 | 需要拆分 | 只做渐进提取；每次提取都先保持旧入口和回归测试，不整文件重写 |
| Member 混合模型 | 需要替换内部模型 | 对外提供兼容视图；内部拆为 Task、Attempt、Agent、Session，保留原始 legacy payload 供审计 |
| 状态阶段 | 需要分层 | 现有 launch phase 保留为 Attempt/Session 兼容字段，不能和 Task 状态或实时 Agent 信号混为一列 |

## 7. 测试与环境基线

以下是 M0-01 原始测试基线；当时 README 的回归入口位于 `README.md:254-265`，并在未修改仓库和 Herdr 运行状态的情况下执行：

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python3 -B -m unittest discover -s .agents/skills/herdr-team/tests -v` | 0 | 20/20 通过，0.024s |
| `python3 -B -m unittest discover -s tests -v` | 0 | 10/10 通过，0.490s |

合计 30/30 通过。Herdr 测试使用临时目录、模拟 socket 和 Mock Herdr（`test_teamctl.py:52-68`），覆盖状态恢复、Ownership 并发、生命周期锁、Pane 移动、Session 身份、歧义恢复、实时状态和 OpenCode 配置。安装器测试通过临时目标调用真实 `scripts/install.sh`（`tests/test_install.py:10-29`），覆盖首次/重复安装、冲突、配置保留、dry-run、空格路径、符号链接和 Git ignore。

环境探测：

| 工具 | 版本/结果 | 说明 |
|---|---|---|
| Python | 3.13.14 | 当前 README 最低要求为 3.10+，PRD 建议 3.11+；最终最低版本尚未用 CI 矩阵验证 |
| Herdr | 0.9.3 | 版本命令成功；现有单元测试使用 Mock，尚无自动化实机契约套件 |
| OpenCode | 2.0.25 | 默认 `opencode --version` 因沙箱不能写用户日志目录而退出 1；将 XDG data/cache/config 指向 `/private/tmp` 后退出 0 |
| Codex CLI | 0.163.0 | 版本命令退出 0；沙箱下出现不能创建 PATH alias 的非致命警告 |
| Bash | 3.2.57 | 安装器当前可运行 |
| Git | 2.54.0 (Apple Git-157) | Worktree/PR 能力尚未测试 |

环境问题不能被误写成产品兼容结论：当前只能证明上述本机版本通过现有离线测试。最低 Herdr/OpenCode/Codex 版本、Linux 行为、真实 oMLX 健康检查和当前 Herdr 命令响应兼容性仍需 M1/M2 建立矩阵。

## 8. ADR-001（修订）：存储、状态、交付与进程模型

### 8.1 状态

**原则接受（2026-10-23）；持久化路线于 2026-11-02 更新**。本节的状态机、事务、Command/Event、并发与恢复原则仍是设计基线；其中 legacy 导入、旧 writer fencing、JSON rollback 和生产 cutover 方案被 2026-11-02 的 Owner 决策明确取代，不再是 TeamCraft 2.0 的实施路径。原则接受不等于任务开工授权或任务完成验收；决策状态见第 12 节。M1-01 的原验收记录不变。

PRD 的建议 DDL 在实施前必须修正两点：

- PRD 要求“同一 Task 同时至多一个活动 Attempt”（`:352-355`），但 `attempts` 表只有 `(task_id, attempt_no)` 唯一约束（`:249-263`），没有数据库级活动唯一约束。M1 应通过可被 SQLite 执行的部分唯一索引、活动槽表或等价事务约束落地，并用双连接竞争测试证明。
- `verifications.commit_sha` 在建议 DDL 中为 `NOT NULL`（`:303-311`），但 `report-only`/`scout` 可以交付报告而不产生 Git Commit（`:350`、`:429-431`）。M1/M2 的最终 Schema 应允许可空 Commit，并要求另一种受控 artifact/report hash；不同交付类型通过 CHECK 或领域校验保证至少有一种可验证证据。

里程碑也有一处优先级错位：FR-011/FR-012 被列为 P0（`:115-116`），完整 Verifier 却排到 M4（`:733-744`）。本报告将“批准的验证命令、退出码/日志证据、report artifact、持久 Approval”作为 M2 的最小 P0 门禁，并仅验收 report-only/scout。M2 不再设计 local-only 只读快照：它既要冻结整个共享项目写入，又仍无法排除系统外进程，复杂度和证明强度不匹配。Worktree、Diff Gate、Commit 失效、local-only、direct-PR 和安全清理统一在 M4 验收；完整 P0 ship 产品闭环实际要等 M4 证据链完成。

### 8.2 决策

1. **持久化真源**：新 Core 使用 `.teamcraft/teamcraft.db`，SQLite 开启 foreign keys、WAL 和 busy timeout。所有领域写入只经 Repository/Command Service，状态变更与 append-only Event 在同一事务提交。数据库只支持单机、本地磁盘；网络文件系统、同步盘和多机共享 DB 不在 2.0 支持边界内。
2. **旧版迁移约束（历史基线，2026-11-02 已 superseded）**：此前方案要求旧 `teamctl` JSON 唯一写入、部署旧入口写阻断、冻结与静止性证明后导入，再切换 DB 权威；其会话身份和 UNKNOWN 约束仅作为旧方案的审计记录保留。当前路线不读取或导入历史 JSON，不支持 JSON 回滚或双写；新 Core 以 SQLite-only Fresh Start 初始化，发现非空旧状态时拒绝并要求人工处置。
3. **领域分层**：Task 表示用户目标和验收；Attempt 表示一次执行；Session 表示 Herdr/Harness 运行实例；Agent 表示能力配置。此前“导入旧 Member 并保存原 JSON payload”的内容属于已 supersede 的 Legacy 迁移设计，不是当前功能或 M1-06 验收范围。
4. **三层状态与交付状态**：Task 状态、Attempt 状态和 Session/Herdr live signal 独立。`idle/done` 只是实时信号；Worker 完成表示 Attempt 已停止执行并提交结构化结果，Verifier 通过表示绑定证据满足验证规则，PR 创建只表示远端候选已存在，PR 合并才是 direct-PR 的交付事实。这些事件都不单独等于 Task DONE。交付就绪使用策略中立的 `READY_FOR_ACCEPTANCE`；只有 direct-PR 在 PR 已创建、检查通过且等待 merge 决定时使用 `READY_TO_MERGE`。若实现继续沿用 PRD 的 Task 主状态枚举，则把前者建模为独立 `delivery_status`，不得把报告或本地 Commit 描述成“待合并”。这是目标状态设计，不是现有 CLI 已实现能力。现有 launch phase 作为兼容字段/事件保留。
5. **交付策略的 DONE 条件**：`report-only`/scout 必须有受控 report artifact、摘要匹配、Verifier PASS 和明确的人类接受；`local-only` 必须从 M4 的隔离 Worktree 产生 Commit，完整 Diff 通过 Ownership Gate，Verifier PASS，并由人明确接受指定本地 Commit/分支；`direct-PR` 必须绑定预期 base/head，必需检查和 Approval 通过，且 PR 已合并到预期 base。Worker FINISHED、Verifier PASS、Approval 记录或 PR created 都是独立状态，不可折叠为 DONE；PR created 最多进入 READY_TO_MERGE。
6. **Approval 证据绑定**：Approval 至少绑定 `task_id/task_version`、`attempt_id/attempt_no`、artifact digest 或 `commit_sha + diff_digest`、Verifier 结果与配置版本、proposed action；direct-PR 还绑定 repository、PR、head SHA 和 base branch/base SHA。任一绑定字段、策略或验证配置变化都使旧 Approval 失效，将 Task 重新打开到 VERIFYING/NEEDS_HUMAN；执行副作用前 Command 必须以 compare-and-swap 再核对 evidence version，不能复用过期批准。
7. **并发不变量**：同一 Task 最多一个活动 Attempt；不能照搬当前建议 DDL，而要以数据库可执行的唯一活动约束配合事务条件更新。所有 Herdr、Git/GitHub、进程停止等外部副作用只能由持久 Command 驱动，并由持有带 fencing token 的唯一 Leader 执行；每次执行前在事务内核验 Command 版本、租约 epoch 和证据版本。Lease 到期不等于进程已死，接管前必须核验 Herdr、Git 和外部副作用。边界补充：Leader fencing 只保证受控状态提交（CAS/epoch 校验）和执行准入，不改变 Herdr、GitHub 等外部接口本身不具备 exactly-once 的事实；失租瞬间可能已发出的外部调用仍须按第 11 条经 Reconcile 判定，不得把“已被 fence”误当成“副作用未发生”。
8. **职责边界**：CLI 是输入/输出适配器，可离线打开只读连接查询快照；Web 只通过 API 查询或提交命令；Command Service 负责验证、授权、版本检查、幂等、领域转换并原子写 State/Event/Command；Scheduler 仅由 Leader 运行，领取 READY Task、执行持久 Command、续租并协调 Watcher。CLI/Web 不直写表，也不直接调用 Herdr、GitHub 或其他外部副作用。
9. **后台服务缺席**：只读 CLI 仍可工作；需要外部副作用的命令默认返回 `SERVICE_UNAVAILABLE`，不静默留下未来会突然执行的请求。若调用者显式使用 queue 模式，可写入带 TTL、提交者、evidence version 和前置条件的 `PENDING_SERVICE` Command，并明确显示“尚未执行”；Leader 恢复后必须重新验证前置条件，过期、版本变化或身份不明则转 EXPIRED/NEEDS_HUMAN。为保留旧 CLI 可用性，可由旧入口显式启动一次性 Command Service，但它必须先取得同一 fenced Leader Lease，且只处理本次命令；崩溃后仍按持久 Command Reconcile，不能绕过 Leader 直接调用 Herdr。
10. **Herdr/Watcher 边界**：所有 Herdr 命令经 Adapter；Adapter 复用现有 terminal/native-session 核验和错误语义。Watcher 分别记录进程存活、Agent 活跃和实际任务进展；Pane/进程存在或日志仍滚动都不能证明验收进展。实际进展只由版本化规则认可的产物、状态里程碑、Commit/report digest 或验证结果推进。Watcher 只做确定性观察、Reconcile 和事件产生，空闲时不调用 LLM。
11. **外部副作用与恢复**：Command 采用 `pending/running/confirmed/unknown`，通过 idempotency key 去重。系统承诺 at-least-once 检查和幂等处理，不承诺外部操作 exactly-once。重启先 Reconcile `running/unknown/PENDING_SERVICE`，确认旧副作用事实后才继续；`unknown` 不自动产生新 Attempt。
12. **安全默认**：保留 Ownership/read-only；M4 叠加 Worktree 和 Diff Gate。merge、deploy、删除脏 Worktree、强制释放和不确定重试均进入 Approval/显式人审。
13. **SQLite 运维**：备份必须使用 SQLite Online Backup API、`VACUUM INTO`（满足适用条件时）或在受控 checkpoint/停写后的等价一致性流程，并连同 schema version、应用版本与校验摘要写 manifest；generation 若出现，仅表示备份 lineage 元数据，不代表 legacy writer fencing。禁止在 WAL 活跃时只复制主 `.db` 文件。启动时发现数据库 schema 高于当前二进制支持版本必须只读失败并拒绝服务写入，不得自动降级。事件、命令、日志和 artifact 的保留期按项目策略执行；恢复必需证据不能被无证明清除。恢复到备份后先做完整性检查和 DB/Herdr/Git Reconcile，再恢复派工。
14. **恢复政策**：保留 SQLite 数据库快照恢复和 Schema 前向升级；不支持生产状态回滚至 JSON。数据库恢复后必须完成完整性检查和 DB/Herdr/Git Reconcile，未知 Attempt/外部副作用仍按 UNKNOWN 人工核对。

### 8.3 SQLite cutover 协议与崩溃恢复（历史设计，已于 2026-11-02 superseded）

当前实现的 `STATE_VERSION = 1` 只校验 JSON 格式代际（`teamctl.py:22`、`:140-151`）；`StateStore` 的 `fcntl` 锁只协调仍使用同一 `state.lock` 的 JSON 操作（`:125-169`），而 `reserve_member` 在锁内直接覆写 JSON（`:310-332`）。它没有 cutover generation、旧入口写阻断或跨 JSON/SQLite 的共同事务。即使替换了磁盘上的脚本，已经载入旧 Python 代码的进程仍能在导入后取得旧锁并覆盖 `state.json`。因此“持有 state.lock 后导入”不足以证明安全。

切换顺序必须固定如下：

1. **准备代际**：生成不可复用的 `cutover_generation`，在 DB migration record、冻结记录和兼容入口中使用同一值；记录旧 JSON 路径、inode、字节数、mtime 和 SHA-256。generation 不是 JSON 的现有 `version=1`，两者不可混用。
2. **先部署写阻断**：所有已知旧入口在任何 `launch/resume/complete/release` 写入前检查 freeze/cutover marker；新 guard 必须在持有 legacy `state.lock` 时、紧邻每次 JSON mutation 前核对 marker/generation，避免“锁外检查通过、随后冻结、再取得锁写入”的竞态。marker 含 generation 和新入口位置，检测到后 fail closed。`status` 可只读，但不得生成兼容写。入口守卫及其错误语义先于正式 cutover 发布并验证。
3. **冻结与静止性证明**：暂停 Scheduler/新派工，取得迁移锁和旧 `state.lock`，枚举可识别的 legacy writer/lifecycle lock，等待在途操作结束；随后释放/重新获取旧锁并在规定静止窗口前后比较 inode/mtime/size/hash，同时 Reconcile Herdr Session、Pane、terminal 和 native session。活动或未知 Session 不被假定结束。
4. **条件导入**：只从已摘要的不可变快照导入；导入事务内保存 source hash、generation、legacy payload 和映射结果。最终阶段取得 legacy `state.lock` 后再次核对当前 JSON hash、freeze marker 和 DB generation；任一变化均回滚导入。
5. **原子切换**：迁移器从上述最终 JSON hash 检查开始持续持有同一个 legacy `state.lock`，在 DB 事务写入 `DB_AUTHORITATIVE` generation 和事件，并等待 DB transaction/cutover marker 的结果持久化后才释放该锁。兼容入口只有观察到精确 generation 后才可转到 Command Service。保留原 JSON 字节快照，不原地改写为新格式。这个顺序可以约束已部署 guard 的新入口，但仍不能 fence 已载入且不认识 marker 的旧代码，因此第 3 步的 quiescence 证明和无法证明时取消 cutover 仍是硬门禁。
6. **切后监视**：记录 cutover 时 JSON 指纹。其后任何非受控兼容导出导致的 JSON 指纹变化都视为 stale writer 证据：立即暂停 dispatch，将相关 Command/Attempt 置 UNKNOWN/NEEDS_HUMAN，保存双方证据并要求人工 reconciliation；不得把变化自动合并进 DB，也不得回到双主。

无法可靠枚举、停止或以共同 generation 栅栏约束旧进程时，旧方案的安全结论是取消 cutover。**2026-11-02 Owner 路线决策（当前基线）**：Owner 确认 TeamCraft 2.0 没有需要保留或迁移的生产旧系统及历史状态，因此取消生产 Legacy JSON→SQLite 迁移、生产 JSON 回滚、JSON/SQLite 双真源与旧 writer freeze/compat 服务。旧 cutover 细节保留为历史审计，不再是活动实施门禁。M1-06 改为 SQLite Fresh Start Validation：全程仅临时目录与合成数据；非空 legacy `state.json` 必须 fail closed，原文件不自动导入、移动或删除。M1-07 改为 SQLite Runtime Integration，仍需 Owner 单独授权。SQLite Schema 版本升级、数据库备份/恢复、事务/事件原子性与 Runtime Leader fencing 不随该路线取消。

### 8.4 交付状态判定表

| 事实/策略 | report-only / scout | local-only | direct-PR |
|---|---|---|---|
| Worker FINISHED | 仅表示结果已提交 | 仅表示执行已停止 | 仅表示执行已停止 |
| Verifier PASS | 报告 artifact/hash 与规则匹配 | M4 Worktree、Commit、完整 Diff/Ownership 与验证匹配 | local-only 全部证据加远端检查匹配 |
| 人工 Approval | 接受绑定版本的报告 | 接受绑定 Commit/分支和 Diff | 接受绑定 PR head/base、检查和 proposed merge action |
| 交付就绪 | Verifier PASS 后为 READY_FOR_ACCEPTANCE | M4 证据 PASS 后为 READY_FOR_ACCEPTANCE | PR created + 必需检查通过后为 READY_TO_MERGE |
| DONE | 人已接受相同 artifact version | 人已接受指定本地 Commit/分支 | 经有效 Approval 后已合并到绑定的 intended base |

### 8.5 不采用的方案

- **长期 JSON/SQLite 双写**：两处原子边界不同，崩溃后无法证明一致，会破坏保守恢复。
- **Web 服务单独写库、CLI 直接改表**：会绕过统一状态机、幂等和审计。
- **在后台缺席时由 CLI 直接调用 Herdr**：绕过 Leader fencing 和 Command 恢复，无法证明副作用只执行一次。
- **M2 local-only 共享树快照**：需要冻结系统内外全部写入仍不能形成隔离执行证据，推迟到 M4 Worktree/Commit/Diff 链更可验收。
- **Lease 到期即重派**：可能在原 Worker 或外部副作用仍运行时重复执行。
- **将 Herdr idle/done 直接映射 Task DONE**：没有验证和交付证据，会产生虚假完成。
- **M1 直接重写 `teamctl.py`**：缺少兼容夹具和实机契约，回归风险过高。

### 8.6 主要后果

SQLite Core 仍增加 Schema、Leader 和服务生命周期复杂度，但本路线避免了没有生产迁移对象支撑的 JSON 字段映射、双真源和旧 writer cutover 服务。M1-06 风险聚焦初始化原子性、Schema 完整性、权限、既有数据保护和并发恢复；M1-07 Runtime Integration 风险则聚焦 CLI/Skill 接线、Command Service 边界和外部副作用 Reconcile。Schema 迁移与数据库备份恢复仍是运行期能力，不等同于 Legacy JSON 迁移。

### 8.7 ADR-001 扩展：CEO Protocol、Harness 入口与 Wake（分项接受）

**状态：分项接受（2026-11-04、2026-11-05）。** Owner 接受并授权 M1-08：本节第 1 项的协议唯一来源/version/hash，以及第 2 项中 Codex/OpenCode 的薄入口和安全安装契约。2026-11-05 Owner 进一步授权并行实施 M2-03（第 4 项 Prompt/Brief/报告）与 M2-04（第 5 项确定性 Watcher/进展时钟），按下方边界执行；当前 Herdr 无已验证事件订阅接口，M2-04 使用低频 polling fallback，不宣称订阅/轮询等价。协议使用 `1.0.0`；外置 `protocol.manifest.json` 保存正文原始 UTF-8 字节 SHA-256，避免自引用；安装器不写 `AGENTS.md`/`CLAUDE.md`，用户自有 CEO Agent 冲突即使 `--force` 也保留并拒绝安装。第 2 项 Claude Code 入口，以及第 3、6–8 项 CEO 初始化握手、Wake 和观测仍为 Proposed，未接受或授权实现。已接受的 8.1–8.6 与 ADR-001 原则边界不变。

1. **协议唯一来源**：未来以 `.agents/skills/teamcraft-ceo/references/CEO_PROTOCOL.md` 维护唯一 CEO 业务协议，内容覆盖 Discovery、Requirements、Architecture、Planning、Implementation、Verification、Delivery、Recovery 八阶段、责任边界和审批门禁。协议有显式 `protocol_version` 与稳定内容 hash；Attempt 创建时固定版本/hash，运行中不自动切换；旧协议无法恢复时进入 NEEDS_HUMAN，不兼容升级须重新初始化并留下审计记录。相邻 `teamcraft-ceo/SKILL.md` 是薄加载器，不复制协议正文。现有 `.agents/skills/teamcraft/` 继续负责 Herdr/Agent 运行，不更名、不复制 Core 或 Herdr CLI。
2. **跨 Harness 薄入口**：Codex/OpenCode 共用 `.agents/skills/teamcraft-ceo/`；`AGENTS.md` 只写必要加载规则，OpenCode 可由 `.opencode/agents/` 的薄 CEO 配置适配。Claude Code 通过 `.claude/skills/` 安装受管副本或经目标版本验证的 symlink，并由精简 `CLAUDE.md` 引导；两种方式都必须指向或验证同一协议 version/hash。安装器先探测目标 Harness/版本和冲突，支持 dry-run/no-op，绝不覆盖已有 `AGENTS.md`、`CLAUDE.md` 或 Agent 配置。不兼容时明确降级/fail closed，不维护不同 CEO 业务协议。
3. **初始化握手**：CEO 启动 Prompt 只声明身份、协议位置/期望版本、`teamcraft` 运行 Skill 和读取当前项目/任务状态的要求。初始化记录区分 Skill discovered、Protocol read、CEO initialized；Core 从实际协议文件独立计算 hash 并校验文件声明的版本；Protocol read 需要绑定 nonce、Session ID、protocol version/hash 的结构化回执，Core 对照本地文件计算结果和当前 Session 验证，不能从 Skill 可见或 Prompt 已投递推断。Agent 自述只能作为回执证据，不能证明实际遵循协议，也不能代替 Core 的派工、Ownership、审批和 evidence version 安全门禁。只有协议 version/hash、运行 Skill 可用性、Harness/Session 身份都确认并持久化后才能派工。缺失、读取失败、无法确认或不兼容产生事件并阻断派工。
4. **Prompt 分层与投递事实**：M2-03 统一 CEO/CTO/Developer/Tester/custom Prompt：稳定角色规则 + 版本化 Task Brief/任务文件引用 + Ownership/read-only + 验收/交付。Core 在调用既有 Herdr `agent prompt` 前持久化 Command/Attempt/Session/evidence version，投递状态至少区分 pending、sending、submitted、acknowledged；Attempt 另记 executing、execution_finished。`acknowledged` 需要目标会话的可关联回执；不具此能力时保持未确认并 Reconcile，不伪造 ack。Worker 报告、Herdr idle/done 和 execution_finished 均不能直接完成 Task。投递结果 unknown 时按现有 inspect-first 语义 Reconcile，不盲目重发。
5. **确定性观察**：Watcher 先探测 Herdr 的可靠事件订阅能力；仅在版本化契约验证通过时订阅，否则低频查询。无论来源，统一以 SQLite `events.seq`、稳定 dedupe key 和事务写入为权威；分别维护 process liveness、Agent activity、Task progress。Watcher 不调用 LLM 做日常巡检。
6. **Wake Dispatcher 边界**：Wake Dispatcher 是唯一 Scheduler Leader 进程内组件，不新增后台服务或消息中间件。它从 SQLite 读取事件，按 key/seq/优先级/合并窗口生成持久 Wake，状态为 `pending/sending/submitted/acknowledged/processed`，另记结果不明或阻塞原因；Prompt 只是信号，SQLite 事件是待办真源。`submitted` 仅表示 Herdr 接受投递；`acknowledged` 需要 CEO 对绑定事件序号的显式确认；`processed` 需要对应决策和处理游标持久化，不能从 `idle/done` 推断。CEO working 时普通 Wake 延后；idle/done 且 Session 身份有效时可发送；unknown/missing 进入隔离/Reconcile，不能盲启新会话。事件在 CEO 明确确认前保留；确认游标单调递增。相同事件对同一目标和动作重复产生 CEO Command 时由 Core 幂等处理，同一 Task/Attempt 的重复派工不得产生额外执行；重放事件仍须检查 Approval 与 evidence version，不得绕过门禁。Dormant 模式允许 CEO 不常驻；自动启动 opt-in 且默认关闭；云端预算不足或未知时保守阻塞/升级。
7. **外部副作用边界不变**：SQLite 幂等键和 fencing 只保证受控执行准入、状态提交及重复状态处理，不能保证 Herdr/GitHub exactly-once。Leader 在 sending/外部调用期间失租时，旧 Leader 不再提交确认；新 Leader必须从 Herdr/Git/远端事实对账后决定 submitted/unknown，禁止自动再发。
8. **可观测性**：M3 通过 Query/Command Service 展示 CEO Harness、协议版本、初始化阶段、Agent Session、Task/Attempt、三类进展信号、Event/Wake 状态、Verification、审批、恢复和用量。手动请求 CEO、暂停/恢复调度只创建 Command；Web 不直接发送 Prompt 或改表。

**官方发现依据（2026-10-27 规划复核）**：Codex 项目 Skills 为 [`$REPO_ROOT/.agents/skills`](https://learn.chatgpt.com/docs/build-skills)，项目规则见 [AGENTS.md 文档](https://learn.chatgpt.com/docs/agent-configuration/agents-md)；OpenCode v2 支持 [`.agents/skills` 和按需 skill tool](https://dev.opencode.ai/v2/docs/skills/) 及 [AGENTS.md 指令](https://dev.opencode.ai/v2/docs/instructions/)；Claude Code 项目 Skills 见 [`.claude/skills`](https://code.claude.com/docs/en/skills)，项目规则见 [memory 文档](https://code.claude.com/docs/en/memory)。当前 Claude 文档只对 v2.1.277+ 且项目没有 `CLAUDE.md` 时说明 `AGENTS.md` fallback，不能外推到所有版本。本机探测只有 Codex CLI 0.163.0、OpenCode 2.0.25、Herdr 0.9.3；`claude` 不可用。这些是版本/文档证据，不是 Skill 发现端到端测试。

## 9. M1–M6 可执行任务图

```mermaid
flowchart LR
    M0[M0 审批] --> M1A[M1 兼容契约与存储]
    M1A --> M1B[M1 领域/事件/迁移/CLI]
    M1B --> M2A[M2 Herdr Adapter + Scheduler]
    M2A --> M2B[M2 Watcher + Recovery]
    M1B --> M3A[M3 API 安全与查询]
    M2B --> M3B[M3 Command/SSE/Web]
    M2B --> M4A[M4 Workspace + Verifier]
    M3B --> M4B[M4 Approval/PR 交付]
    M2A --> M5A[M5 能力与 Router]
    M3B --> M5B[M5 用量 UI]
    M4B --> M6[M6 体验与后续 RFC]
    M5B --> M6
    M1A --> P[M1 CEO Protocol 契约]
    P --> I[M2 CEO 初始化]
    M2B --> W[M2 Wake Dispatcher]
    I --> W
    W --> M3B
    W --> M6
```

本节是 M1–M6 任务编号、名称、依赖、实施步骤、逐项验收和阶段退出门禁的唯一权威来源，也承担 Milestone TODO 清单；仓库目前没有独立 TODO 文件，PLAN 第 12 节只保留产品阶段目标与退出原则。任务 ID 保持原有编号，执行顺序由依赖决定，因此新增 M2-08/M2-09 验收后才执行 M2-07 故障矩阵；该顺序条件已于本轮满足——2026-11-08 Owner 决定将 M2-07 故障矩阵登记为实现任务完成（真实外部结果分栏不变，见第 12.18 节）。以下任务以小而可评审的变更为交付单位；同一里程碑内强相关、需共同验收的任务可合并为一个 PR，不机械地一任务一 PR，也不跨里程碑打包。每项必须保留原有 30 项回归，并在 M1-01 后保留全部新增契约测试，按 PRD Definition of Done 提供命令、退出码、失败路径和回滚说明。

### 9.1 M1 — Durable Core

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M1-01 兼容契约夹具（已验收）**；依赖 M0 审查/ADR-001 原则接受及单独开工授权 | 记录五个 CLI 命令的 parser/default、JSON 关键字段、错误码和 Herdr argv；把现有 30 项测试标为 compatibility；增加典型 stdout/error golden 或结构断言；为 JSON writer、锁、`version=1`、无 generation fence 的现状建立只读 fixture/威胁用例清单，不在本任务实现迁移 | 不改产品行为；现有 30 项全过；夹具能检测默认 inspect、`--no-focus`、OpenCode 局部配置、complete/release 不关 Pane；明确证明当前旧入口在载入后可继续写 JSON，不能误标成已有 fence；交付与测试证据见第 12 节 | 过度锁死非公开文本；威胁 fixture 被误当 cutover 实现 |
| **M1-02 包骨架、配置边界与 Skill 命名迁移**；依赖 M1-01 | 建立 `teamcraft` 包和 `pyproject.toml`；定义 ID、UTC 时间、错误类型、配置加载边界；旧脚本仍是入口；用户已确认旧 Skill 入口从未对外部署，故直接改名 `.agents/skills/herdr-team/` → `.agents/skills/teamcraft/`，frontmatter `name` 改 `teamcraft`，不引入双入口、兼容窗口或别名；同步更新 installer、README、中英命令路径与测试引用；`teamcraft/` Python 包与 `.agents/skills/teamcraft/` Skill 目录明确区分。原验收在 2026-10-24 保留 `.herdr-team/` 运行目录；2026-10-27 后续指示将当前目录统一为 `.teamcraft/`，发现旧 `.herdr-team/state.json` 或不可信运行目录 symlink 时在外部副作用和新写入前 fail closed，不自动迁移 | Python 最低版本在 CI/本地矩阵明确；import 不产生状态写入；安装器预检/幂等/dry-run/配置保留覆盖新路径；以 M1-01 为行为基线，既有回归迁移后全部通过，并覆盖五个 CLI 的旧状态拒绝与 symlink 安全边界；另验收新入口发现/安装契约与最小 Core 边界；Herdr/Ownership/read-only/Session 身份/保守恢复语义不变 | 打包方式改变项目内 Skill 的可移植性；依赖版本过早膨胀；未显式处置旧状态的项目将被安全拒绝——以仓库内 grep 审计、中英文说明和无副作用 fail-closed 提示缓解 |
| **M1-03 SQLite Repository/Migration v1**；依赖 M1-02 | 实现连接、WAL/外键、migration 表、事务 API、busy timeout；先建 Project/Task/Agent/Attempt/Session 基础表；修正 PRD DDL 的活动 Attempt 与可空 Commit/report 证据模型；实现 Online Backup API/等价一致性备份、manifest、保留策略入口和恢复检查 | 空库初始化、重复 migrate、并发写、事务中断、损坏、磁盘路径不支持和 schema 版本过新均有测试；版本过新拒绝写；WAL 活跃备份可恢复且通过 integrity check；禁止只复制主 DB；ship/scout Schema 样例均可表达 | WAL/锁在不同文件系统语义差异；误放网络盘；保留策略删掉审计证据；降级不可逆 |
| **M1-04 领域状态与 DAG**；依赖 M1-03 | 实现 Task/Attempt/Session 状态机、数据库级单活动 Attempt 约束、DAG 循环路径检测、READY 推导、优先级排序和 optimistic version | 合法/非法转换均测试；循环返回具体路径；Session 消失不改变 Task ID；两个独立 DB 连接竞争时只有一个活动 Attempt | 状态枚举与现有 phase/live_state 混淆；SQLite 部分唯一索引兼容 |
| **M1-05 Event/Command 原子性（已验收，2026-11-01）**；依赖 M1-04 | 实现 append-only Event、单调 seq、Command idempotency key、载荷/evidence version、TTL、同键载荷冲突和 pending/running/confirmed/unknown/expired；定义 Command Service API 和 CAS。**TTL 纳入归一化请求身份**：TTL 取 `None` 或校验后的整数秒（1..30 天），其持久表示直接复用 v3 已有的不可变 `requested_at`/`expires_at` 列对，由该原始时间对派生并校验出原请求 TTL，**因此不需升 v4** | 状态+事件+Command 同事务；故障注入后不存在只有状态无事件；相同请求复用结果，不同载荷同键冲突；证据变化使待执行命令失效。**TTL 身份语义**：仅 kind/payload/evidence/TTL 四要素全同才复用原结果（含已确认命令的 `result_json`）；任何 TTL 差异（含 `None`↔显式两个方向）均以 `IdempotencyConflictError` 拒绝且零副作用；比较**只用相对秒**（自存储行的原始时间对派生），绝不比较重试按自身时钟新算的绝对 `expires_at`；已过期行仍仲裁其幂等键——同 TTL 重放复用该过期行且不新增任何事件，不同 TTL 重放仍冲突；并发同 TTL 收敛为单行单事件，并发不同 TTL 恰好一胜一冲突且失败方无额外事件；派生结果不合法（不可解析/naive/非整秒/越界）时 fail closed 抛 `StorageError`，不得猜测相等或不等 | 外部副作用误宣称 exactly-once；payload 可能泄密或无限增长；TTL 若误比绝对期限会把每次重试误判为冲突，若忽略 TTL 则会使不同期限的副作用承诺被静默复用 |
| **M1-06 SQLite Fresh Start Validation（已获开工授权，2026-11-02）**；依赖 M1-03、M1-04、M1-05 | 在合成数据与临时项目根验证首次 SQLite 初始化、完整 Schema/索引/约束、Schema 版本、重复初始化、现有有效库保留、损坏/过新库拒绝、不可写目录与初始化崩溃恢复、并发首次初始化；对非空 `.teamcraft/state.json` / `.herdr-team/state.json` fail closed，不读取、导入、移动或删除；移除已确认无运行时调用的 Legacy JSON 导入/cutover 专用代码。本任务不接入现有 CLI Runtime，也不改 Herdr | 所有验证只用临时目录；重复初始化幂等且不覆盖状态；Schema 不完整时不得显示 ready，失败后可安全拒绝或重试收敛；损坏/不兼容库和旧状态冲突均保留原字节并明确拒绝；双进程初始化只得到一个完整可验证 DB；M1-03/04/05、CLI/Skill 回归通过；不得执行正式 Cutover | 初始化事务异常后的 schema-zero 残留须保持不可用；文件系统权限语义随平台变化；错误处理不能把权限错误当作状态缺失 |
| **M1-07 SQLite Runtime Integration（已完成并关闭，2026-11-04；证据见 §12.9）**；依赖 M1-06 完成并独立验收 | 门禁已通过（见第 12.7 节）；将 CLI/Skill 状态读写接入 SQLite Core 与唯一 Command Service；运行入口不得以 JSON 为权威源；状态变更与 Event 同事务；保留 Command 幂等性、UNKNOWN/Reconcile、Task version、Attempt、Session 身份、Ownership、Herdr Adapter 协议、Runtime Leader fencing、重复派发防护与崩溃恢复；安装器提供可导入 Python Core 模块。不得实现 Legacy 导入、JSON 回滚或双写 | 门禁要求（**已满足，2026-11-02**）：Python 3.10 全量及 Skill/安装回归通过；GitHub Actions Ubuntu/Python 3.10 全绿——run **41466544296** @ `d7fddcd`（ubuntu-26.04/3.10：core unittest 249 OK、Skill 42 OK、包安装/导入探针 OK、installer 冒烟 OK；macOS/3.13 基线腿同步通过；首跑 41461763132 @ `acfe9c9` 的失败与根因修复为历史记录，见第 12.7 节）。Runtime 验收：CLI/Skill 读写仅走 Core Command Service；服务未运行/结果未知时 fail closed 或持久化排队并受控 Reconcile，不盲目重发外部副作用；多进程 fencing/CAS 及 CLI/安装回归通过；不启动真实 Agent、不自动恢复旧状态 | CLI 与 Core 接线可能改变既有兼容语义；SQLite fencing 不能使 Herdr/GitHub exactly-once，需外部对账；服务缺席处理不得静默丢命令 |
| **M1-08 CEO Protocol 元数据、Codex/OpenCode 发现与安装契约（已授权并实施；验收证据见 12.11）**；依赖 M1-05、M1-02 | 建立薄 CEO Skill、唯一协议正文和 OpenCode 薄入口；正文 frontmatter 声明 `1.0.0`，detached manifest 记录正文原始字节 SHA-256；Attempt pin 为不可变精确 version/hash，缺失/漂移/pin 不匹配即拒绝；恢复不到原 bytes 时由后续 Runtime 转 `NEEDS_HUMAN`，升级使用新 Attempt；Codex/OpenCode 共用 `.agents/skills/`。安装器支持 dry-run/预检，不生成或改写 `AGENTS.md`、`CLAUDE.md`；用户自有 CEO Agent 冲突即使 `--force` 也 fail-before-write，带 TeamCraft 管理标记的文件才可显式升级；保留现有 `teamcraft` Runtime Skill，Claude 延至 M6-06 | Codex/OpenCode mock discovery 返回相同版本/hash；缺失/不可读/坏 manifest/正文漂移/version/hash pin 不匹配均拒绝；Attempt pin 不能被静默替换；安装器首次安装、dry-run、幂等、用户规则保留、冲突零部分写入、受管文件显式升级均有测试；实机冒烟和 Mock 分栏，Mock 不代替实测 | Harness 官方发现规则变化；旧协议 bytes 需要精确恢复；管理标记可能被误复制；Claude 暂未适配 |

> **M1-05 后续集成门禁（本轮未实现，留给后续集成任务）**：上行的 TTL 与幂等验收只覆盖 Event/Command 持久核心自身。以下两项是 M1-05 边界内已定义但**尚未接线**的集成门禁，不得以本行验收为准宣称其已完成：
>
> 1. **Attempt/Digest 证据的实际校验**——`evidence_json` 中的 `attempt_id`/`attempt_no`/`digest` 当前只做形状与配对校验并原样往返，尚未与真实 Attempt 行及 digest 事实做存在性/一致性比对；真实校验随 M2-05/M2-06 的 Verification/Approval Gate 接入，证据变化使待执行命令失效的规则届时须按实际 digest 复验。
> 2. **Domain Event 审计条目**——命令状态迁移目前写入 `events` 流（`command.submitted`/`claimed`/`confirmed`/`unknown`/`reconciled`/`expired`），但尚未产出面向领域实体的 Domain Event 审计条目，也未与 Task/Attempt 状态变化建立双向绑定与可追溯链；该审计条目随 M2 的 Watcher/Reconcile 集成补齐。
>
> 两项均需各自独立的开工授权与验收证据；M1-05 不为此扩张模块或预埋功能代码。

**M1 退出门禁（SQLite-only Fresh Start 路线，2026-11-02）**：ADR-001 的事务、状态、Command/Event、Schema、备份恢复和 Runtime Leader 安全原则继续有效；生产 Legacy JSON 迁移、JSON rollback、双真源和旧 writer freeze/cutover 门禁不再适用。新 Core 可在无 Web 情况下管理持久 Task、DAG、Attempt、Session、Event 和 Command；SQLite 可从全新项目根安全初始化，Schema 前向版本保护、事务/备份恢复和单机本地磁盘边界通过；CEO Protocol 单一来源/version/hash 与 Harness 契约通过；M1-06 Fresh Start 及 M1-03/04/05 回归验收通过。M1-07 已获 Owner 授权，但 Runtime 接线先决门禁必须先满足 Python 3.10、Linux、CI 全绿；之后再验收 CLI/Skill 到 Core Command Service 的集成。正式 JSON→SQLite cutover 不属于本产品路线。

### 9.2 M2 — Watcher & Safe Recovery

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M2-01 Herdr Adapter 契约（实现完成，验收证据见 12.10；验收通过，2026-11-29；见 §12.62）**；依赖 M1-07 | 从 teamctl 提取 capability/list/pane split/start/get/prompt/read/stop；统一超时、JSON shape、错误码；提供 Fake 和当前 Herdr 可选实机契约 | 现有 launch/status/resume argv 与身份核验不变；缺字段、非 UTF-8、超时、命令失败均归一化；无 Herdr 可跑离线测试 | Herdr 0.9.3 响应不是稳定协议；stop/read 在版本间差异 |
| **M2-02 Scheduler 与 fenced Leader（已完成，CEO 验收见 12.13）**；依赖 M1-07、M2-01 | 复用 M1-07 的 durable Command executor、lease schema、epoch/fencing token，将一次性排他执行扩展为长期 Scheduler Leader、续租、READY Task 领取和受配额的并行 dispatch；应用优先级、创建顺序、Ownership/read-only；仍只有当前 Leader 可执行持久外部副作用 Command | 一次性 CLI executor 与长期 Scheduler 竞争时只有一个有效 lease；两 Scheduler 竞争只派发/执行一次；旧 Leader 失租后不能提交状态或继续新副作用；两个非重叠任务可并行；冲突任务保持 READY/BLOCKED 并解释原因；读查询不触发派工 | Lease 时钟漂移；已经发出的不可撤销副作用；长事务；跨项目公平性不足 |
| **M2-03 分层角色 Prompt、版本化 Brief 与完成报告**；依赖 M1-04、M1-05、M2-01 | 统一 CEO/CTO/Developer/Tester/custom Prompt 层：稳定角色规则、Task/Attempt、带 digest/version 的任务文件、Ownership/read-only、依赖、验收、命令白名单和预算；不复制 CEO Protocol；投递前持久化 Command/Attempt/Session/evidence version，并记录 pending/sending/submitted/acknowledged/executing/execution_finished/unknown；定义 Worker result schema 并保留纯文本兼容 | Codex/OpenCode 均收到既有角色/责任/只读限制；Herdr argv 与 API 不被替代；提交、接收、执行结束和 Task 完成可区分；崩溃/回执丢失进入 Reconcile 且不盲重发；缺失/非法结果不会直接完成 Task；报告绑定 Attempt 和任务版本 | 本地模型结构化输出不稳定；Prompt 过长；旧 Harness 只支持文本；ack 信号可能不可得 |
| **M2-04 Deterministic Watcher 与进展时钟**；依赖 M1-05、M2-01 | 先探测 Herdr 是否存在可验证、可恢复的事件订阅；契约不满足时低频查询；分别观察 process liveness、Agent activity、progress evidence；仅认可版本化里程碑/artifact/report digest/verification 为实际进展；维护 `last_observed_at`、`last_activity_at`、`last_progress_at`、task deadline、可配置无进展阈值和退避；事件以 SQLite seq 和 dedupe key 持久化；未知 Token 保持 NULL | 订阅与 polling 产生相同领域事件语义；进程活着但无进展达到阈值时进入 STALLED/NEEDS_HUMAN；日志滚动不重置进展时钟；任务超时产生可审计事件；相同观察不重复事件；重启后不重复派工；未知用量不显示为 0、免费或低成本；空闲不调用 LLM | Herdr 事件能力可能不存在或版本不稳；阈值误报；日志噪声；Token 数据缺失使预算决策更保守 |
| **M2-05 Reconcile、超时与有界 Attempt**；依赖 M2-02、M2-04 | 复用 terminal/native-session 核验；交叉检查 DB、Herdr、结果；为等待、取消、人工处理、经批准的新 Attempt 定义 Command；配置 max Attempts 和异常升级路径 | Prompt 回执丢失不重发；Pane 移动可验证恢复；身份不符拒绝接管；达到无进展/任务超时或 max Attempts 时升级，不无限重试；UNKNOWN 不自动重试且未审批不能产生新 Attempt | 证据不足时用户负担；阈值和最大次数设置不当；把活跃误判成进展 |
| **M2-06 report-only/scout Verification/Approval Gate（已完成，CEO 验收见 12.16）**；依赖 M1-05、M2-03、M2-05 | 建立 Verification/Approval 服务；仅运行项目批准的 argv 验证命令；记录受控报告 artifact/hash、规则/config version 和人类接受；Approval 按 8.2 绑定 evidence version。普通 ship 保留 `VERIFYING` 或转 `NEEDS_HUMAN`，原因标记为等待 M4 Worktree/Commit/Diff evidence；不实现 local-only 快照 | Worker FINISHED 不能直接 DONE；无验证命令不默认 PASS；report-only/scout 仅在 artifact 验证和相同证据版本的人类接受后 DONE；证据变化使 Approval 失效；local-only/direct-PR 在 M4 前不能 DONE；批准/拒绝可审计且重复决定幂等 | artifact 可信边界；审批 TOCTOU；把 M2 报告门禁误用于代码交付 |
| **M2-07 Core/Runtime/Wake 故障注入（实现任务完成，2026-11-08 Owner 决定；证据汇总见 12.18；真实 Herdr/Harness 实机列仍未验证；验收通过，2026-11-29；见 §12.62）**；依赖 M2-03、M2-05、M2-06、M2-08、M2-09 | 覆盖启动响应丢失、Agent 进程退出、进程存活但无进展、活动无产物进展、任务超时、max Attempts、重复 completed、Leader 换届、旧 Leader 在外部 Herdr/GitHub 调用执行期间失租、Watcher/Dispatcher 重启、CEO working 时多事件、Wake 各投递阶段崩溃、CEO 确认前崩溃、协议版本不兼容、Core 重启/事件回放、report Verifier/Approval 写入前后崩溃；Worktree/Git 留给 M4、浏览器一致性留给 M3 | 每场景记录三类信号、阈值、证据、安全动作、人工升级和幂等边界；事件/Wake 可回放且未确认事件保留；受控状态不重复提交，歧义期间不盲目再次创建 Pane、投递 Prompt 或派发 Attempt；未知 Token 维持 NULL；UNKNOWN 不自动重试；外部调用期间失租必须转入 Reconcile，以 Herdr/Git 事实判定且禁止盲目重发或自动确认，不能把 Mock 结果解释成外部副作用 exactly-once；Mock 与真实 Herdr/Harness 结果分栏 | Mock 与实机偏差；故障窗口难稳定复现；阈值需要真实工作负载校准 |
| **M2-08 CEO 初始化 Runtime（首次启动 P1 修正已实现；实现任务按 2026-11-08 Owner 决定登记完成；可信宿主回执、reset 后真实首次启动与 Codex/OpenCode 实机初始化仍未验证——未验证，不是通过，见 12.17、12.18；验收通过，2026-11-29；见 §12.62）**；依赖 M1-08、M2-01、M2-03 | Runtime Adapter 启动/恢复 CEO，发送最短 bootstrap Prompt；由 Core 独立计算协议文件 hash 并验证文件版本。首次 Prompt 前以 Herdr server/team、TeamCraft Session、pane/terminal、Attempt 与协议 pin 绑定 durable Command/nonce，不要求尚未出现的 native Harness Session；Herdr 返回投递成功后，在同一 Leader-fenced 事务中记录 delivery=`submitted`、确认 Prompt Command 并把 Member 记为 `prompt_submitted`。随后在有界窗口内只读重查同一目标：Herdr 官方集成已上报 native Session 时，在另一 Core 事务中一次性绑定 Member、TeamCraft Session 与初始化记录；仍无 native ID 时保持 UNKNOWN，只有显式人工 Reconcile 才可按 live-only 规则建立非可移植身份；初始化完成前保持 dispatch gate | Skill 缺失、协议不可读/hash 不符/版本不兼容均阻断派工并产事件；Prompt Command 尚未 claim 时，本地发现失败或遗留的 discovered challenge 可审计地重试/换 nonce；已有 durable Prompt Command 后不得轮换 nonce，必须 Reconcile；已持久化的 `submitted` 可通过显式、无重发的 fenced 对账确认旧 Prompt Command，但不得改变 CEO 初始化状态；Codex/OpenCode 的空 Session 表示受支持的集成尚未/未能上报，不能误判为 Harness 不支持；有界核对超时、能力未经验证、Prompt 结果不明或身份漂移均保持初始化 UNKNOWN/阻断且不得盲重发；pane/terminal/PID 不得冒充 native Session；无 native ID 时仅允许显式非可移植 live-only（`live_process`）模式，须记录 actor/reason，并在 CEO 当前 pane 内以同一进程指纹（PID+`ps` 启动时间+进程名/argv/cwd）与同一 Herdr socket 身份（path/device/inode）核验通过方可建立与续接，Core Scheduler 与 Wake 一律拒绝 live-only；Agent 自述不能绕过 Core 安全门禁；Codex/OpenCode 以 Mock + 可用版本实机分别验收。可信宿主回执和本次首次启动实机证据仍未通过，不得由 Mock 替代。 | Harness 集成回调遗漏或延迟；Harness 无可靠加载确认；Prompt 注入攻击；恢复时协议升级 |
| **M2-09 Wake Dispatcher（实现已完成并按 Owner 决定关闭；真实投递/重启恢复/身份漂移实机验证延期——未验证，不是通过，见 12.17、12.18；验收通过（本地契约范围），2026-11-29；见 §12.62；真实重启恢复与 CEO ack 仍 PENDING）**；依赖 M2-08、M2-02、M2-04、M2-05 | 在 Scheduler Leader 内读取 SQLite Events，按 dedupe key、seq、优先级和窗口合并 Wake；持久化 pending/sending/submitted/acknowledged/processed/unknown/blocked；CEO working 延后普通 Wake，idle/done 且身份有效时用 Herdr prompt 唤醒，unknown/missing 隔离；CEO 明确确认前保留事件；auto-start 默认关闭；对提示事件负载设有界预算，未知 Token 用量保持 NULL | 多事件合并且不丢优先级；持久化队列、Command、游标和 CLI 投递/对账入口已实现；UNKNOWN/重启恢复不盲重发；CEO working 不注入普通 Wake；身份核验失败不启动新会话；重复 Command 幂等、确认游标单调递增。真实 Herdr 投递、响应丢失、重启恢复和身份漂移的实机验证延期至后续测试；Dormant CEO auto-start 保持关闭，不声称已完成自动启动路径。 | 合并延迟紧急事件；CEO ack 语义不统一；外部 Prompt 不具 exactly-once；预算未知导致保守阻塞 |

**M2 退出门禁**：所有外部副作用由单一 fenced Leader 执行持久 Command；CEO 只有在协议和运行 Skill 初始化确认后才能派工；Watcher 日常观察不消耗 LLM Token；Wake 可合并、去重、确认、重启恢复，Dormant CEO 不要求常驻且 auto-start 默认关闭。进程存活、Agent 活跃和实际进展可分别查询；无进展阈值、任务超时、max Attempts 和升级路径通过故障测试；未知 Token 保持 NULL 且不作为低成本依据；Herdr 失联、UNKNOWN 或投递歧义不会盲重派/重发。最小 Verification/Approval 已可在 CLI 验收 report-only/scout，Worker 自述不能完成 Task；local-only、direct-PR 和普通 ship 明确停在等待 M4 证据的非终态。浏览器生命周期由 M3-06 验收，脏 Worktree、Commit 回执丢失和 Worktree Verifier 崩溃由 M4 验收。M2-08 首次启动修正与 M2-09 延期实机验证按第 12.17 节记录；2026-11-08 Owner 决定将 M2-07、M2-08、M2-09 登记为实现任务完成（第 12.18 节），实现任务完成不等于实机门禁通过，本门禁涉及的真实 Herdr/宿主验证项仍为未验证。

**当前实施记录**：M2-08 原关闭记录因空状态首次启动在 Prompt 前错误强制 native Session 而重新进入修正验收；Schema v13 允许 challenge 初始 native Session 为 NULL，并只允许在已 admission 的 UNKNOWN bootstrap 成功提交后一次性绑定非空 native Session；Schema v14 另增加与 native 模式互斥的 `live_process` 身份。Herdr Prompt 投递成功与 CEO 身份初始化现为两个独立事实：前者以 delivery=`submitted`、confirmed Command 和 Member=`prompt_submitted` 表示，后者在 native Session 缺失时仍为 UNKNOWN 并保持派工阻断；旧的 submitted/unknown 组合只能通过显式 `prompt-reconcile-submitted` 对账确认，绝不重发。Herdr 只有在官方 Harness 集成报告原生会话引用后才暴露 `agent_session`；因此 Codex/OpenCode 返回空值只表示报告尚未到达或回调失败。Runtime 在提交后执行短时、有界、只读核对，超时仍进入 UNKNOWN/Reconcile；pane、terminal 或 PID 绝不冒充 native Session。若操作者显式选择 live-only Reconcile，Core 只在已确认 Prompt、协议 pin、当前进程指纹及 Herdr socket 身份全部匹配时写入非可移植 `assumed_default`，并将 Scheduler/Wake/跨进程恢复继续关在门禁外。临时 `assumed_default` 无论使用 native 或 live-only 身份都只表示受控的临时初始化策略，不得表述为可信宿主回执。可信宿主回执、Codex/OpenCode 实机初始化及本次首次启动修正的实机证据仍待补。M2-09 的既有关闭状态不因本次修正改变；其真实 Herdr 投递、响应丢失、重启恢复与身份漂移验证仍暂缓。详见 [M2-09 Wake Dispatcher 状态记录](M2-09_WAKE_DISPATCH_STATUS.md) 及第 12.17 节。

M2-07 的 GitHub 失租窗口只使用可控 Fake 外部调用验证 Leader/Reconcile 边界；在该里程碑登记时真实 GitHub Adapter 尚未出现，后续须在 M4-05 另行验证，不把 M2 Mock 记作真实 GitHub 集成证据。

### 9.3 M3 — Web UI 最小控制台

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M3-01 API 安全壳（实现完成并经 CEO 验收，2026-11-08；证据见 12.18）**；依赖 M1-07、M2-06 | FastAPI/Uvicorn 默认绑定 `127.0.0.1`；本地随机 Session Token、Origin/CSRF、request ID、统一错误模型；静态资源边界 | 未授权/错误 Origin/CSRF 写请求拒绝；服务默认不对外网；日志不打印 Token；健康接口区分进程与依赖健康。73 项定向测试、468 项 core、89 项 Skill、lint 和本机 HTTP 冒烟均通过；CI 已在 core 前安装 `.[test]`，但本工作树尚未运行 GitHub Actions | localhost 被误当完全可信；Token 保存/轮换体验 |
| **M3-02 Query API 与快照（验收通过，2026-11-29；见 §12.61）**；依赖 M3-01、M2-04、M2-09 | 实现 Projects、Tasks、Attempts、Agents、CEO 初始化/协议、Events、Wakes、Approvals、恢复记录和 Verification 查询 DTO；只经 Query Service；分页、过滤、日志截断/脱敏 | API 数据与 CLI 同源；读请求不改变状态、唤醒或派工；能区分 Session、Attempt、Task、三类进展和 Wake 状态；unknown/缺失用量不伪造；长日志受限 | N+1 查询；内部 Schema 泄漏；日志路径越界 |
| **M3-03 SSE 与断线恢复（验收通过，2026-11-29；见 §12.61）**；依赖 M1-05、M3-01 | `after`/`Last-Event-ID`、心跳、批量补拉、序号缺口回快照；限制连接和 payload；顺序权威为 SQLite 持久 `events.seq`（进程内广播不得作为顺序真源），断线后按 seq 补拉缺口，客户端按 seq 去重 | 断线后无丢失/重复副作用；客户端检测缺口并重拉且重复投递不产生重复渲染或重复命令；SSE 只读；事件序号严格递增且与 DB 查询结果一致 | 慢客户端占资源；代理缓冲；敏感 payload |
| **M3-04 Task/调度/Wake 受控 Command 与 Approval API（验收通过，2026-11-29；见 §12.61）**（实现完成并经自动化验证，2026-11-10；证据见 12.19；Web/E2E 属 M3-05，未验证）；依赖 M3-01、M1-04、M1-05、M2-05、M2-06、M2-09 | 通过 Core Command Service 暴露 Task create/edit/query、依赖增删、优先级调整、执行策略配置，以及 pause/resume/cancel/retry-request/Approval、手动请求 CEO 处理和调度 pause/resume；所有写请求要求 Idempotency-Key、Task/evidence version，外部动作异步返回 command ID | Web 能管理 DAG、priority 和 delivery/router/verifier/timeout/max-attempt policy；手动 Wake 只创建持久 Command，不直接发 Prompt；暂停/恢复不绕过 Leader；循环依赖拒绝并返回路径；版本冲突 409；运行中关键变更拒绝或生成新版本并使旧证据失效；CLI/API 同转换；所有写入可追到 Command/Event。自动化证据（第 12.19 节）：67 项 Command API 定向测试与 18 项 teamctl CLI 对等/解析器测试通过（tester 报出的 PARITY-CLI-SURFACE、EV-LINK-PROJ 与 CLI --help 启动缺陷均已修复并加回归）；真实浏览器/E2E 与 GitHub Actions 未运行，不作声称 | 运行中编辑破坏 Brief/证据；循环竞态；手动 Wake 风暴；策略变更绕过审批 |
| **M3-05 最小 Web 页面（验收通过，2026-11-29；见 §12.61；Events seq 徽标已修复，见 §12.62）**（实现完成并经自动化验证，2026-11-10；证据见 12.20；真实浏览器/E2E 属 M3-06，未验证）；依赖 M3-02、M3-03、M3-04 | Overview、Task list/detail/create/edit、依赖/priority/policy、Agents、CEO/Protocol、Events、Wakes、Approvals、Verification；真实 API；支持查看 Wake 失败、有效进展和恢复记录，手动请求 CEO、暂停/恢复调度；离线/空/错误/截断状态；HTML/Markdown 净化 | 页面覆盖 M3-04；显示 CEO Harness、protocol version/hash、初始化阶段、Task/Attempt/Session、三类进展、Wake 历史和实际证据；运行中不可编辑项和版本冲突明确；关闭浏览器任务继续；无 Demo 数据；恶意日志不执行。自动化证据（第 12.20 节）：35 项定向测试 + core 全量 673 项 + 本机 loopback HTTP 冒烟 + wheel/sdist 随包资产检视（安装态 `WEB_ROOT` 解析通过）均通过；真实浏览器/E2E 与 GitHub Actions 未运行，不作声称 | 前端缓存冒充真源；复杂策略表单错误默认；敏感 Prompt/Event 展示；依赖/bundle 膨胀 |
| **M3-06 浏览器 E2E 与恢复（验收通过，2026-11-29；见 §12.61）**（实现完成并经本机可重复验证，2026-11-11；证据见 12.21；真实 Herdr 场景、GitHub Actions 与非 Chromium 引擎未运行，不作声称）；依赖 M3-05、M2-07 | 临时 DB+Fake Herdr；以 report-only/scout 测试完整管理与验收；另测协议信息、CEO working 多事件、空闲合并唤醒、Wake 失败/手动请求、DAG cycle、stale version、普通 ship 等待 M4；覆盖 SSE 断线补拉/客户端去重、后端重启、服务缺席、显式 queue/TTL、重复点击、长日志和恶意 HTML | Chromium E2E 可重复；CLI/Web 同转换；所有写入经 Command Service；浏览器断开不影响任务；重启后快照/SSE 按 SQLite seq 收敛，不重复命令/Wake；过期 queue 不执行；普通 ship 不被误报完成；Fake 证据不标成真实 Harness E2E。自动化证据（第 12.21 节）：20 项 E2E 连续两次全量通过（退出码 0）、core 全量 693 passed / 115 subtests（退出码 0）、期间修复 `teamcraft/api/web/app.js` 六处真实缺陷；矩阵全部以 Fake Herdr 走同一 Core 原语达成 | E2E 脆弱；测试未覆盖真实 Herdr 时序；复杂状态组合遗漏 |

**M3 退出门禁**：Web 可通过 Core Command Service 完成 Task 管理、手动请求 CEO 和调度 pause/resume；展示真实 CEO/协议/Session/Attempt/Task、进展、Event/Wake、Verification、审批、恢复与用量。API/CLI 共用状态转换；report-only/scout 的验证/审批闭环一致；local-only/direct-PR/普通 ship 清楚显示等待 M4 且不能 DONE。Web 关闭不影响后台；SSE 按 SQLite seq 续传、补拉和客户端去重；后台缺席不会静默延迟执行；所有写命令幂等和可审计；安全与浏览器恢复场景通过。

### 9.4 M4 — Workspace & Verification

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M4-01 Workspace 路径与 Diff Gate（验收通过，2026-11-29；见 §12.61）**；依赖 M2-02 | 统一真实路径、仓库根、大小写和 symlink 检查；以 NUL 分隔的 Git plumbing/status 组合收集 staged、unstaged、untracked、deleted 和 renamed 的全部路径及 rename 源/目标，不能只用会漏掉 untracked 的 `git diff --name-only -z`；将规范化后的完整变更集与 Ownership 比较并记录 base SHA | `../`、绝对路径、symlink、大小写变体和越权文件均拒绝；新增未跟踪文件、暂存/未暂存修改、删除、rename 源/目标都进入边界检查；现有合法 Ownership 保持通过 | macOS 大小写不敏感与 Linux 不同；Git porcelain/plumbing 版本差异；rename、submodule 和嵌套仓库解析 |
| **M4-02 Worktree 生命周期（验收通过，2026-11-29；见 §12.61）**；依赖 M4-01 | 为写 Attempt 创建 `tc/<task>/<attempt>` 分支和独立目录；记录 ALLOCATED→CLEANABLE；资源命名空间；只读策略；注入“任务失败但 Worktree 有未提交改动”场景 | 两 Worker 不共享未提交代码；重启可发现/认领已记录 Worktree；失败状态不掩盖脏现场；脏、未合并、身份不明 Worktree 不自动删除 | Worktree 不是沙箱；磁盘增长；分支名碰撞 |
| **M4-03 Worktree Verifier 增强（验收通过，2026-11-29；见 §12.61）**；依赖 M4-02、M2-06 | 在已登记并核验身份的 Attempt Worktree 内独立运行 P0 Verifier，固定 cwd/env/timeout，扩展 lint/test/typecheck/secret scan 和 PASS/FAIL/ERROR/SKIPPED；记录真实 argv、退出码、日志 digest；验证前后做完整 Diff Gate；保留 report artifact；注入 Worker 表示完成但测试失败及 Verifier 崩溃 | Worker/execution_finished 只触发验证；非零码、超时、ERROR、无命令或越权变更均不能 PASS/DONE；修复创建新有界 Attempt；并发验证不污染；恢复不丢失或重复接受结果；日志路径限制在工件根 | 项目测试有副作用；秘密出现在输出；平台差异；身份记录与 Git 漂移 |
| **M4-04 Commit/Diff 证据与 local-only 接受（实现完成并于 2026-11-14 独立验收通过；证据见 12.22）**；依赖 M4-02、M4-03、M3-04 | ship Verification 绑定 Task/Attempt/Brief version、Commit SHA、完整 Diff 摘要、artifact 和 verifier/config version；Approval 固定 evidence version 和 proposed action；代码、任务、配置或策略变化使旧 PASS/Approval 失效；实现 local-only 明确接受；注入 Commit 已存在但完成回执丢失 | 回执丢失时以 Git+Session+Event Reconcile 且不重复提交；任一绑定证据改变后不能沿用 PASS/Approval；越权 Diff 或失败测试不能交付；Worker finished、Verifier pass 和 Approval 保持独立；local-only 只有指定 Commit/分支被人接受后 DONE | amend/rebase 改 SHA；大 Diff 存储成本；接受错误分支/base；任务版本漂移 |
| **M4-05 GitHub PR Adapter（实现完成并于 2026-11-15 独立验收通过；证据见 12.23）**；依赖 M4-04 | 探测 `gh` 和认证；显式启用 direct-PR；幂等创建/收养/同步 PR；持久化 head/base、检查和 merge 事实；merge Command 永远绑定人工 Approval 并由 fenced Leader 执行 | 无 `gh`/未认证时零写入返回 blocked；重试不重复开 PR；创建 PR 只到 READY_TO_MERGE；head/base/check/policy 漂移使 Approval 失效；仅合并到绑定 intended base 后 direct-PR DONE；不 push 受保护主分支。Core/API/runtime/CLI/bundle 定向 83 项与 CEO 全量 988/988 本机通过；独立 tester 建议 PASS | 网络/认证失败；重复 PR；远端分支权限；批准后 head/base 漂移 |
| **M4-06 集成冲突与安全清理（实现完成并经独立 tester 验收 PASS；证据见 12.32）**；依赖 M4-02、M4-05 | 检测 base 漂移和冲突；创建显式 integration task；清理前核验脏文件、未交付 commit、审批、交付事实和路径；审计所有动作 | 冲突不强制覆盖；脏现场保留；仅 CLEANABLE 且对应交付策略已 DONE、证据齐全才可清理；失败可定位恢复 | 自动合并掩盖语义冲突；误删调查证据 |

**M4 退出门禁**：并行写任务使用独立 Worktree；完整 Diff Gate 能拒绝越权；Verifier、Approval 和 Command CAS 绑定同一 evidence version；local-only 只有隔离 Worktree/Commit/Diff 验证通过并明确接受后 DONE；direct-PR 创建只到 READY_TO_MERGE，只有有效批准后合并到 intended base 才 DONE。失败不进入交付成功；不自动 merge，不删除脏或未交付 Worktree；至此普通 ship 才首次具备可独立验收的 workspace/commit/diff 交付证据，完整 P0 ship 闭环才可宣称成立。M4-06 集成冲突与安全清理已完成并经独立 tester 验收 PASS（证据见第 12.32 节），集成检查与证据门控清理已纳入闭环，完整 P0 ship 闭环可宣称成立；但真实 Herdr 与 GitHub Actions 均未运行，维持未验证。

### 9.5 M5 — Model Routing & Cost

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M5-01 Harness/Provider 能力注册与健康检查（实现及当前版本本机核验完成，验收通过（2026-11-28；证据见 §12.51）；原证据见 12.25；真实 oMLX 推理端到端已实测（§12.59））**；依赖 M2-01、M1-08 | 记录 Harness/Provider/Model 版本、Skill/规则发现、事件/ack 能力、来源和探测时间；Codex/OpenCode 仅执行隔离的版本探测，oMLX 仅查询 loopback 模型目录，Claude 标为待适配；不读取/存储明文密钥 | 本地服务断开被识别；过期/未知健康不视为 healthy；不支持的发现/ack 安全降级；实际选择与能力快照记录到 Attempt。2026-11-20 当前版本本机结果：Codex/OpenCode/oMLX 有界探测 healthy，定向测试 9/9 通过，待独立 tester 验收（该独立验收已于 2026-11-28 复验通过，见 §12.51） | 探测结果不证明推理可用；版本/模型名不稳定；文档能力与实机不同 |
| **M5-02 确定性 Router（实现完成，验收通过（2026-11-28；证据见 §12.51）；Router 已接入主 dispatch 并绑定 Attempt 能力快照（见 §12.57）；原证据见 12.26）**；依赖 M5-01、M2-02 | 纯决策层配置 local-first、任务风险、能力要求、人工覆盖；消费 M5-01 快照并输出选择、稳定 reason code 与决策 digest；高风险规则优先 | 相同输入/配置得到相同结果；认证/密钥/部署任务不会仅因便宜走弱模型；unknown/unhealthy/stale、能力不足和无效覆盖 fail closed；用户覆盖有显式审计 | 风险分类错误；策略过度复杂 |
| **M5-03 有界失败升级、CEO Wake 与预算（任务完成，两项验证延期；见 12.27；验收通过（本地范围），2026-11-29；见 §12.62；云端正向派发路径已实现（Lane B B3，Codex/Claude scheduled transport；OpenCode 无 adapter），真实云端 harness E2E 仍 PENDING（§12.66；后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 已由 `8a30725` 实现，仅 `deepseek/deepseek-flash`、仅离线/Fake Herdr 验证））**；依赖 M5-02、M2-05、M2-09 | 复用 max Attempts/超时/失败分类，增加云端 Token/Wake 预算和升级 Approval；local unavailable 时 BLOCKED/NEEDS_HUMAN 或获批升级；未知 Token 以 NULL 和保守策略处理 | 不无限重试；UNKNOWN 不计作可自动重试失败；合并 Wake 遵守预算且紧急项可升级；未知用量不当作 0、免费或完整预算；预算不足不调用云端 | Provider 用量不可比；未知导致保守阻塞；Wake 预算延误事件（两项延期验证结果见 §12.52；升级链路已闭环、真实投递已复现，runner 级 submitted 见 §12.53/§12.54；Lane B B3 已实现 scheduled transport，真实云端 E2E 仍 PENDING） **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。 |
| **M5-04 Usage 数据与价格来源（用户验收通过；见 12.28）**；依赖 M1-03、M5-01 | 分别记录 CEO、Worker、Verifier 的 Harness/model、source、exact/estimated、input/output/cache tokens、响应/Wake 次数、时长、币种、价格版本；未知保持 NULL | 缺失显示 unavailable；估算与实数可区分；本地/云端和 CEO/Worker 可筛分；价格可追溯 | Harness 不暴露用量；订阅额度无法折算 |
| **M5-05 用量/成本 UI（实现完成，2026-11-28；证据见 §12.50；验收通过，2026-11-29；见 §12.61）**；依赖 M3-05、M5-04 | 任务级及 CEO/Wake 明细、趋势和筛选；本地模型/云端标记；精度标签；失败尝试也计入；不默认宣称节省率 | 任一数字可追到 Attempt/Wake/来源；NULL 不错误求和；权限和脱敏一致 | 图表虚假精确；大量明细查询慢 |
| **M5-06 对照实验（对照实验完成：本地试点 + 云端/混合模型级对照（见 §12.56/§12.63）；云端经 OpenCode provider；Lane B B3 已实现 Codex/Claude scheduled transport 但仅 Fake Herdr 验证；经 TeamCraft transport 的正式对照仍 PENDING（§12.66））**；依赖 M5-03、M5-04 | 固定版本、同一任务集和验收；运行纯云端与混合策略；记录成功率、耗时、人工介入、恢复和用量 | 实验可复现；失败任务保留；结果标注样本和限制；“50%”只作为目标而非承诺 | 样本偏差；模型更新导致结果漂移；真实费用 |

**M5 退出门禁**：本地 Worker 完成至少一个真实小任务；oMLX 不可用时有界阻塞或按审批升级；Router 决策可解释；成本数据区分真实、估算、缺失；对照实验可复现且不虚报收益。

### 9.6 M6 — UX Polish / Optional

| ID / 依赖 | 实施步骤 | 独立验收标准 | 主要风险 |
|---|---|---|---|
| **M6-01 只读 DAG 可视化（功能验收通过；见 12.30）**；依赖 M3-05、M1-04 | React Flow 展示依赖、状态、角色和阻塞原因；大图筛选/定位；不开放拖拽编辑 | UI 与后端依赖一致；循环不可能由 UI 制造；阻塞路径可解释 | 大图性能；视觉状态与事件延迟 |
| **M6-02 Diff/验证/时间线页面（实现完成，2026-11-28；证据见 §12.50；验收通过，2026-11-29；见 §12.61）**；依赖 M4-04、M3-05 | 安全渲染 Diff、Verification、Attempt/Session/Event 时间线；截断和下载受控 | 内容转义；大日志/二进制有明确提示；Commit 与证据关联清楚 | XSS；超大工件；敏感内容 |
| **M6-03 脱敏诊断包（本地 Python 接口；见 12.31；验收通过，2026-11-29；见 §12.61）**；依赖 M2-07、M3-02 | 选择性导出版本、Schema、事件摘要、健康和日志；密钥/env/路径策略脱敏；生成 manifest | 默认不含凭证和原始敏感日志；用户预览导出清单；包可用于复现已覆盖故障 | 脱敏遗漏；包仍暴露源码/路径 |
| **M6-04 模板与个人偏好（实现完成，2026-11-28；证据见 §12.50；运行时接线与独立验收 PASS 见 §12.55）**；依赖 M3-05、M5-02 | Task Brief 模板、Verifier/路由显示偏好、项目覆盖；配置版本和导入校验 | 模板不能绕过 Ownership、命令白名单或审批；配置错误可回退 | 模板成为隐蔽命令注入载体 |
| **M6-05 远程/多机独立 RFC（复核完成 2026-11-29：RFC + §6A 模型辅助红队；结论 No change / No public listener；GAP-7 仍 OPEN，实施前需人类第二方评审；见 §12.58/§12.64）**；依赖 M4-06、M5-06 退出验收与实际运行数据 | 基于实际瓶颈评估 SSH/VPN、授权、TLS、Worker 身份、文件/DB 一致性；不直接实现 | RFC 有威胁模型、协议、失败场景、迁移和“不做”选项；未批准不开放公网监听 | 范围失控；多机一致性和凭证面显著扩大 |
| **M6-06 Claude 适配与跨 Harness 真实 E2E**（**路径 B 关闭，2026-11-27**；OpenCode + Codex 真实 local-only leg 通过，Codex 编辑方式 caveat 已接受；Claude 延期 M6-07（已关闭，2026-11-28）；**M6-07 已登记**，见 §12.46）；依赖 M1-08、M2-09、M3-06、M4-04、M5-03；direct-PR 场景另依赖 M4-05 | 按目标 Claude Code 版本验证 `.claude/skills/` 与规则发现，决定受管副本或验证 symlink；生成精简 `CLAUDE.md` 且不覆盖用户文件；用同一 protocol version/hash 分别跑 Codex、OpenCode、Claude 的初始化→派工→Wake→验证→交付场景；记录版本/能力矩阵和降级 | Codex/OpenCode 基础契约已在 M1/M2，不等到 M6 才实现；三 Harness 的真实测试与 Mock 分栏；Claude 不可用时保持 pending，不能宣称通过；协议无复制漂移；report/local-only E2E 绑定证据，direct-PR 若纳入则满足 M4-05 | Claude 版本/许可/安装不可得；规则冲突；跨平台 symlink；真实调用成本 |

**M6 退出门禁**：P2 项逐项独立发布；跨 Harness E2E 按实际版本和真实运行证据验收，未安装 Claude 时明确未验证；任何远程或多机能力先有单独 RFC；新增界面只展示真实 Core 数据，不引入第二状态真源或第二份 CEO 协议。

### 9.7 CEO Protocol / Wake 跨任务测试索引

| 场景 | 负责任务 | 最低证据 |
|---|---|---|
| Codex/OpenCode 发现同一 CEO Skill/协议 | M1-08、M2-08 | Mock 契约 + 各自已安装版本真实冒烟，version/hash 一致 |
| Claude 项目入口与发现 | M6-06→M6-07（已登记，§12.46） | 目标版本真实测试；本机不可用期间标记 `pending:PG-1` |
| Skill/协议缺失、读取失败、版本不兼容 | M1-08、M2-08 | 离线失败路径；初始化不通过且零派工 |
| Worker Prompt 成功/失败、投递后崩溃 | M2-03、M2-07 | Fake Adapter 故障注入；可用 Herdr 实机契约另列 |
| CEO working 多事件、idle 合并 Wake | M2-09、M2-07 | 持久 DB 状态、单次发送、事件未丢失 |
| Watcher/Dispatcher 重启及 Event/Wake 去重 | M2-04、M2-09、M2-07 | SQLite seq/dedupe 恢复，不重复派工/发送 |
| CEO 收到 Wake 但处理前崩溃 | M2-09、M2-07 | submitted/acknowledged 保留，重启先 Reconcile |
| Herdr unknown/missing | M2-05、M2-09 | 隔离/升级，不新建 CEO 或重派 Worker |
| Worker 自报完成但测试失败 | M2-06、M4-03 | Attempt execution_finished 与 Verification FAIL 分离，Task 非 DONE |
| 日志持续输出但无有效进展 | M2-04、M2-07 | `last_activity_at` 变化而 `last_progress_at` 不变，达到阈值升级 |
| 外部调用中 Leader 失租 | M2-02、M2-07 | epoch 阻止旧 Leader 提交，外部事实对账，不宣称 exactly-once |
| Web 断线事件补拉/客户端去重 | M3-03、M3-06 | SQLite seq 为权威，重复 frame 不产生重复 Command/Wake |
| Ownership/Resume/Launch/Complete/Release 不回退 | 全阶段兼容门禁，重点 M2-01/M2-03 | M1-01 契约与后续全部回归持续通过 |

Mock/Fake 只能证明领域与 Adapter 契约，不能替代真实 Harness/Herdr 的发现、Prompt、Session 和时序验证。每次报告须列出二进制版本、平台、是否真实调用及退出码；未运行的真实测试保持“未验证”。

## 10. 全阶段强制门禁

每个阶段除自身退出条件外，还需同时满足：

1. 30 项现有测试保持通过；涉及旧 CLI/Skill 的改动必须增加兼容测试。
2. 合法与非法状态转换、重复请求、崩溃窗口和回滚路径均有证据。
3. 未知结果停在 UNKNOWN/NEEDS_HUMAN，不自动重发 Prompt、创建新 Attempt 或执行外部副作用。
4. Ownership、read-only、锁、Session 身份和保守恢复语义不得以“后续补齐”为由暂时删除。
5. 数据迁移不得覆盖用户旧 JSON；失败必须可继续使用旧版本或从快照恢复。
6. Web/CLI 不直写数据库；所有写操作经统一 Command Service、幂等键、evidence version 和审计；外部副作用只能由唯一 fenced Leader 执行持久 Command。
7. 不把 Herdr `idle/done`、Agent 自述、PR 已创建或测试命令缺失当成 Task DONE。
8. 不自动 merge、部署、删除脏 Worktree、push 受保护主分支或批准高风险升级。
9. 文档只描述已验证能力；性能、兼容性、成本节省和成功率必须附实测条件。
10. 每个 PR 小而可回滚，附变更文件、Schema/迁移、测试命令与退出码、失败场景、回滚和未完成项。
11. **历史方案，已 superseded**：此前 JSON→SQLite 切换要求先部署旧入口 guard；当前 SQLite-only Fresh Start 不做此切换。Runtime Leader fencing 仍用于将来 SQLite 外部副作用执行，不因 Legacy cutover 取消。
12. SQLite 只运行在单机本地磁盘；WAL 活跃备份不得只复制主 DB；schema 版本过新必须拒绝写入；恢复后先 Reconcile 再派工。

13. Approval 绑定 evidence version；artifact、Commit/Diff、Verifier/config 或 PR head/base 变化必须失效并重新审批。
14. 未知 Token 保持 NULL，不作为零成本、低成本或仍有完整预算的依据。
15. CEO Protocol 只维护一份权威正文；Harness 入口只适配发现/加载，必须记录 version/hash，初始化未确认不得派工。
16. Wake Prompt 只是通知；SQLite Event/Wake 是权威待办。unknown/missing 或投递结果不明先 Reconcile，不自动新建会话或重发。
17. Mock/Fake 与真实 Harness/Herdr 证据分开报告，不得以模拟通过宣称跨 Harness 端到端兼容。
18. **M2-03/M2-04 时钟默认策略（2026-11-05）**：Attempt Brief 默认 `poll_interval_seconds=60`、`no_progress_timeout_seconds=3600`；两者均在 Brief digest 中绑定，并可由显式 Brief API 参数覆盖。`deadline_at` 默认空（无截止阈值），仅接受带时区 ISO-8601 值；不得从本地时间或未知预算推断 deadline。Runtime Brief 从 acceptance 生成稳定 `acceptance-<n>` milestones；无 acceptance 时仅允许 final/final 报告，不能用任意 progress 刷新进展时钟。

## 11. M0 新增风险与决策清单

以下解决策略均为设计要求，当前仓库尚未实现。

### 11.1 风险登记

| 风险 | 等级 | 真实代码/测试证据 | 解决策略与验收阶段 |
|---|---|---|---|
| Legacy JSON writer 与 SQLite 并存（旧方案历史风险，当前路线不执行 cutover） | **历史 Critical / 当前不适用** | 旧 `teamctl.py` 仍以 JSON 为运行状态，但 SQLite-only Fresh Start 不接管该入口、不导入旧状态；当前实现不存在并行权威源 | 不提供生产迁移、双写或 freeze/compat 服务；M1-07 若未来获授权，单独验证唯一 Command Service 与 Runtime Leader，不把历史 cutover matrix 当作已实现能力 |
| CLI、服务或旧 Leader 重复执行 Herdr/GitHub 副作用 | **Critical** | 当前 `teamctl.py` 直接调用 Herdr（`:89-99`、`:499-601`），仓库无 Command Service/Leader 测试 | M1-05 持久 Command/CAS；M1-07 服务缺席规则；M2-02 epoch fencing；M2-07 换届与回执丢失故障注入 |
| Approval 对象在批准后改变仍被执行 | **High** | 当前无 Approval 实体（差距表 FR-012）；PRD UI 只提出展示 Commit/Verifier（PRD `:517`） | 绑定 task/attempt/artifact 或 Commit/Diff/verifier-config/PR head-base；变化即失效；副作用前 CAS；M2-06/M4-04/M4-05 验收 |
| Worker、Verifier、PR created 被错误折叠成 DONE | **High** | 现有 `complete` 是人工归档成员且不终止 Agent（`teamctl.py:866-886`）；PRD 明言 PR 创建不等于已合并（`:350`） | 按 8.4 区分状态；M2 仅 report-only/scout DONE；M4 验收 local-only/direct-PR |
| Pane/进程活着或日志变化被误判为任务进展，导致无限等待/重试 | **High** | 当前 live state 只有 `blocked/working/idle/done/unknown`（`teamctl.py:25-26`、`:429-433`）；测试只验证 blocked/unknown 展示（`test_teamctl.py:303-339`） | M2-04 三类信号和进展时钟；M2-05 timeout/max Attempts/升级；UNKNOWN 不自动重试 |
| 未知 Token 被当作零成本，错误放行预算或路由 | **High** | 当前完全没有 usage 数据；PRD 要求缺失不写零（`:325`、`:472`） | NULL 贯穿 Watcher/Router/UI；未知值采用保守预算决策；M2-04、M5-03/M5-04 验收 |
| WAL 活跃时朴素复制导致不一致备份，或旧二进制写入新 Schema | **High**（备份风险仍适用；旧二进制共存部分为历史 cutover 风险） | M1-03 已实现 SQLite Storage、Schema 版本保护与在线备份；旧 JSON CLI 未接入 SQLite Runtime | WAL 活跃时必须使用 SQLite 一致性备份；恢复后做 integrity check 和 Reconcile；不把历史 JSON writer 风险当作运行中双真源 |
| Web Task 写入绕过 Core 或运行中编辑使 Brief/证据失效 | **High** | 当前无 Web/API；`teamctl.py` 单文件直接写 StateStore（`:125-169`、`:310-332`） | M3-04 全部 Task CRUD/依赖/优先级/策略经 Command Service；optimistic version、DAG cycle、运行中策略和证据失效测试 |
| M2 local-only 快照扩大范围仍不能排除系统外写入 | **Medium** | 当前共享同一 `cwd`（`teamctl.py:507-510`），Ownership 明确不是文件系统隔离（`README.md:168-174`） | 取消 M2 快照；M2/M3 只闭环 report-only/scout；M4 用 Worktree/Commit/完整 Diff 证据 |
| 迁移或 Core 改造削弱 Ownership、Session 身份和保守恢复 | **High** | 现有 normalize/overlap、session identity、默认 inspect 已有代码和测试（`teamctl.py:109-118`、`:264-332`、`:688-821`；`test_teamctl.py:83-132`、`:218-301`） | 30 项回归保持；M1-01 契约固定语义；各阶段强制门禁 3–4 |
| CEO Protocol 在 Harness 入口复制或版本漂移 | **High** | 当前没有独立协议或版本字段；CEO 规则散在 Skill、Profile 和 `build_prompt()` | M1-08 单一 `CEO_PROTOCOL.md` + version/hash；入口只加载；M2-08 初始化握手；M6-06 跨 Harness 校验 |
| Skill 被发现但协议未读取/初始化却开始派工 | **High** | CTO 接线后 active CEO Attempt 的 version/hash 会在每次 runtime 同步和派发 claim 前独立复验；M2-08 已实现状态与 Session/nonce 绑定，但当前 `assumed_default` 不证明宿主真实读取 | 后续实测可信宿主回执来源；M2-07 验证缺失/不兼容故障隔离 |
| Wake 投递结果不明导致重复 CEO 决策或重复派工 | **Critical** | 当前 prompt 歧义只存 JSON phase，无持久 Event/Wake/Command 对账 | M1-05/M2-03 持久 Command；M2-09 Wake 状态/合并/ack；M2-07 sending/失租/崩溃测试；禁止盲重发 |
| Harness 官方发现规则或版本变化 | **High** | 本机只有 Codex 0.163.0、OpenCode 2.0.25；Claude 不可用，官方文档不能替代实测 | M1-08/M5-01 能力矩阵；每版本真实冒烟；Claude 延至 M6-06，未测不宣称支持 |
| CEO 唤醒过频消耗云端 Token | **High** | 当前无 Wake 合并、预算或用量数据 | M2-09 working 延后、合并窗口、优先级、Dormant；M5-03/04 预算和统计；未知用量保守处理 |

### 11.2 已接受的设计决策

“已接受”仅表示设计原则已获认可，不表示功能已实现、后续任务获准开工或正式数据迁移获批；各项决策状态见第 12 节。

- 保留现有 Herdr/Skill 行为语义、Ownership/read-only、锁、Session 身份和 inspect-first 恢复语义（M1-02 Skill 目录改名不保留旧路径，但承接相同语义）。
- SQLite Core 目标是单机本地磁盘上的状态真源；当前 Fresh Start 不迁移、不接管旧 CLI JSON 状态。
- M1-06 仅验证 SQLite 从零初始化；M1-07 是需单独授权的 Runtime Integration，不执行 JSON cutover。
- Skill 命名迁移 `herdr-team` → `teamcraft`（2026-10-23 确认）：用户确认旧 Skill 入口从未对外部署，无需双版本迁移或别名；M1-02 实现（已条件验收）已直接改名目录与 frontmatter `name`，同步 installer、README、中英命令路径与测试引用，只安装一个入口。M1-02 当时保留 `.herdr-team/` 运行目录的决定已被 2026-10-27 后续指示取代，当前目录为 `.teamcraft/`；旧状态存在时安全拒绝且不自动迁移。SQLite 的 Schema 迁移、备份恢复与 Runtime Leader 安全门禁继续适用；Legacy JSON cutover 不适用。
- Python Core 最低版本保持 3.10，与现有 CLI 支持范围一致；`pyproject.toml` 固定该边界，M1-02 本地回归记录实际解释器版本。Linux CI 验证仍是未完成证据，不据此宣称跨平台通过。
- CLI/Web 只作适配器；所有写入经 Command Service，所有外部副作用经持久 Command 和唯一 fenced Leader。
- report-only/scout 在 M2/M3 完整验收；local-only 与 direct-PR 的 Worktree/Commit/Diff/PR 交付集中到 M4，不建设 M2 共享树快照。
- DONE、Verifier、Approval、PR created 和 PR merged 分开；Approval 绑定 evidence version，变化后失效。
- M3 MVP 包含 Task 创建、编辑、查询、依赖、优先级和执行策略管理。
- Watcher 区分 process liveness、Agent activity 和 task progress；未知 Token 永不解释为零。

### 11.2.1 已接受的 M1-08 与仍待审设计

- M1-08 的协议唯一来源、Codex/OpenCode 薄入口与安装契约已于 2026-11-04 接受并授权实施；验收结果见第 12.11 节。
- 第 8.7 节的初始化握手、Prompt 分层、Watcher、Wake 与观测，以及 M2-08、M2-09、M6-06，仍为 Proposed，未由 M1-08 接受一并授权。
- Codex/OpenCode 真实 Harness 冒烟单独登记；本次离线 Mock 契约不等于实机发现证据。Claude Code 入口仍推迟到 M6-06。

### 11.3 未解决决策（按最晚决策点）

1. **旧状态人工处置**：若遇到旧 `state.json`，由 Owner 在 TeamCraft 外人工决定归档或删除；产品不提供导入、自动恢复或 JSON rollback。
2. **稳定 ID（M1-03/04 前）**：在 UUIDv7/ULID/UUID4 中选择并固定排序/序列化；M1-02 仅定义 opaque ID 与注入式生成边界，不提前选择格式；Event 继续以 SQLite seq 排序。
3. **运维默认值（对应实现任务前）**：Command queue TTL、Watcher 周期/无进展阈值/任务超时/max Attempts、备份和日志/artifact 保留期必须以测试和项目策略定值，不能照抄 PRD 示例。
4. **一次性 CLI Leader 默认策略（M1-07 前）**：决定默认允许即时启动，还是要求显式参数；两者都不得静默排队或绕过 fencing。
5. **Core 模块在已安装项目中的可用性（旧 CLI 或入口脚本依赖 Python Core 前，最晚 M1-07）**：一旦 `teamcraft/` Python Core 成为 CLI 的运行时依赖，安装器必须让目标项目获得可导入模块——例如在目标环境执行打包安装（`pip install`）、将包随 Skill 分发并由入口脚本显式注入模块路径，或提供其他可回滚的离线安装方式；不得依赖源码仓库根目录的隐式 PYTHONPATH（当前 `teamctl.py` 尚未导入 `teamcraft`，故 M1-02 无此问题，但引入依赖即触发本决策）。
6. **CEO Protocol 首版与升级规则（M1-08 已解决）**：首版 `1.0.0`；协议文件原始 UTF-8 字节由外置 manifest 的 SHA-256 固定；Attempt 精确 pin 版本/hash，不静默切换；不可恢复 pin 时 NEEDS_HUMAN，不兼容升级用新 Attempt。
7. **Harness 入口安装策略（M1-08 部分解决）**：Codex/OpenCode 共用 `.agents/skills/`，OpenCode 使用薄 Agent 文件；不创建/修改 `AGENTS.md`、`CLAUDE.md`，用户配置冲突 fail-before-write。Claude 方式仍由 M6-06 决定。
8. **Wake 默认策略（M2-09 前）**：合并窗口、优先级、ack 超时、事件保留期与云端预算需用真实负载校准；CEO auto-start 继续默认关闭，开启方式须显式且可审计。

### 11.4 推迟解决的决策

- FastAPI/React/Vite 的具体版本锁定和前端包管理器；仓库当前没有依赖管理基线。
- 本地 Session Token 的存储/轮换、浏览器引导和 CSRF 细节。
- Worktree 根目录、分支命名冲突和磁盘保留期限。
- Provider 用量能否可靠获取；未知值必须保持未知。
- `gh` 的认证/远端选择和 fork 场景。
- M5 的具体模型能力/价格源和成本对照实验方法。
- M6 远程与多机能力；在单机 SQLite/Leader 数据稳定前只写 RFC。
- Claude Code 的真实发现、Prompt/Session 能力和最低支持版本；本机没有 `claude`，在 M6-06 实测前保持未验证。

### 11.5 尚无证据，不应宣称

- Herdr 0.9.3 之外版本的命令/JSON 兼容性；
- Linux 上的 Worktree 行为与大小写路径语义（installer、`fcntl` 与 SQLite WAL 已有 Ubuntu CI 腿通过记录，见第 12.7、12.9 节；Worktree 属 M4，尚未实现）；
- CTO、Designer、Custom Profile 的实机运行；当前记录只验证 CEO、Developer、Tester（`PROGRESS.md:42-49`、`:77-83`）；
- oMLX 服务在故障、并发、长任务和结构化输出上的稳定性；
- Codex/OpenCode 的精确 Token 数据来源和成本；
- 任一成本节省比例、恢复成功率或并发 SLA；
- GitHub PR、浏览器安全和远程访问能力。
- OpenCode 模型驱动的 `teamcraft-ceo` Skill 加载（本轮 `provider.no-route` 限制，待模型路由恢复后复验）；可信宿主回执、reset 后真实首次启动与 native/显式 live-only 身份绑定的实机结果、真实 Herdr Wake 投递/响应丢失/重启恢复/身份漂移（M2-08/M2-09 延期项）；跨 Harness 真实 E2E 与 Claude 入口（M6-06）。M3-01 本地 API 安全壳已完成本机验收，但本工作树尚未运行 GitHub Actions。注意：`teamcraft-ceo` Skill、`CEO_PROTOCOL.md`、Codex 协议发现、CEO 初始化 Runtime 与 Wake Dispatcher 的代码已存在（不再是"仅是规划"），但上述对应实机证据仍缺失，二者不可混淆。

## 12. M0/M1/M2/M3 证据与决策登记

### 12.1 M0-01 架构审计交付

`M0-01` 的工作是审计已有入口、脚本、Skill 与测试并绘制实际调用路径；它不是 `M1-01` 的兼容契约测试。前者形成对现状的审查证据，后者把既有行为固定为可执行断言。

| 项目 | 状态 | 可核对证据 | 对应 Commit |
|---|---|---|---|
| M0-01 真实架构、组件边界和 launch/status/resume 路径 | **已交付；随 M0 第二轮审查获原则接受** | 本报告第 2 节审计文件清单、第 3 节调用图与逐步路径，原始审计对照 `.agents/skills/herdr-team/scripts/teamctl.py`、`.agents/skills/herdr-team/SKILL.md`、`scripts/install.sh` 和现有测试 | `f841d5bbf32a62eb5b2750f71736021a9d73402a`（首次交付）；`86cec5fd3be7ba02c0e73c25775eb051b4dff566`（设计修订） |
| M0-01 代码运行语义或真实 Herdr 实机兼容的完整证明 | **未宣称完成** | 第 7 节的 30 项原始离线回归只支持本机/Mock 基线；第 11.5 节列出未验证范围 | 无 |
| M0-02–M0-05 的逐项独立完成验收 | **未登记为完成** | 本报告含兼容矩阵、30 项测试摘要、环境探测与 ADR，但不以此替代各项独立交付记录；最低 Herdr/OpenCode/Codex 版本及 Linux 行为仍未证实 | 无逐项验收 Commit |

M0-01 的审计结论是文档证据，不等于产品功能实现。`M1-01` 在提交 `2087a00c1ee4db77cf199c3212669807c6180e8e` 中由当时的 `.agents/skills/herdr-team/tests/test_compat_contract.py` 与 `tests/test_install_compat_contract.py` 固定 CLI、Herdr、Ownership、恢复和安装器契约，给出 40/40 teamctl、19/19 installer 离线测试通过；M1-02 仅把前者迁移到 `.agents/skills/teamcraft/tests/`，不改变其断言语义。两项任务不可互换编号或交付证据。

M1-02 实现工作树在 Python 3.13.14 上执行 `.agents/skills/teamcraft/tests` 得到 40/40，通过根目录 `tests` 得到 28/28（21 项安装器与 7 项最小 Core 边界），合计 68/68、退出码均为 0。该结果包含 59 项既有契约、2 项新 Skill 发现/安装契约和 7 项新 Core 边界测试；主 Agent 已核对该证据，据此在 12.2 给予 M1-02 有条件验收通过。

### 12.2 M1-02 实施交付与验收证据（2026-10-24 登记；主 Agent 已**有条件验收通过**）

**权威实施 Commit**：`952b39ef1f4e5d794910f10939ccdd8224a34fb6`（"feat: establish TeamCraft skill and core boundaries"，2026-10-23，分支 `docs/teamcraft-2-0-planning`，父提交 `e9111c8` 为文档一致性修订）。主 Agent 已核对下列冒烟与回归证据并决定 M1-02 **有条件验收通过**；条件即本节残余 1（Python 3.10/Linux 与 CI 未关闭）。本收尾登记的文档提交 SHA 不在本文档内自引用补记，由主 Agent 在最终回复中提供。

**交付文件**（原提交共 20 个）：Skill 目录整体改名 `.agents/skills/{herdr-team → teamcraft}/`，其中 `scripts/teamctl.py`、`tests/test_teamctl.py`、`tests/test_compat_contract.py` 逐字节未变（blob hash 与原路径一致），`SKILL.md` 更新 frontmatter `name: teamcraft` 及全部命令路径；新增 `pyproject.toml` 与最小包 `teamcraft/{__init__,clock,config,errors,ids}.py`；新增 `tests/test_core_contract.py`（7 项边界测试）；更新 `scripts/install.sh`（源根单点改为 `teamcraft`）、`tests/test_install.py`、`tests/test_install_compat_contract.py`（含新入口发现/安装断言与旧目录负断言）、`.opencode/agents/herdr-ceo.md`、`README.md`、`README.zh-CN.md`、`PROGRESS.md` 及两份规划文档。

**安装冒烟**（2026-10-24，`mktemp` 干净目录，验证后已自动清理，全程未连接 Herdr）：`bash scripts/install.sh --target <tmp>/proj` 退出码 0，输出 13 creates / 0 already current；目标仅含 `.agents/skills/teamcraft/`（无 `herdr-team`）；SKILL.md frontmatter `name: teamcraft`、description 非空；目标 `.gitignore` 含 `/.herdr-team/` 与 `/opencode.json`；已安装 `teamctl.py --help` 退出码 0。

**离线回归**（Python 3.13.14，macOS 27.0.1，arm64）：`python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -v` 40/40 OK，退出码 0；`python3 -B -m unittest discover -s tests -v` 28/28 OK，退出码 0（21 安装器 + 7 最小 Core 边界）；合计 68/68，覆盖 M1-01 的 59 项行为基线（自 `2087a00` 起断言语义不变，仅迁移测试位置与路径引用）并新增新入口发现/安装契约与包边界测试。

**运行目录统一复核**（2026-10-27，Python 3.13.14，Darwin 27.0.0 arm64）：用户后续指示将当前运行目录从 `.herdr-team/` 统一为 `.teamcraft/`。`python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -v` 42/42 OK、退出码 0；`python3 -B -m unittest discover -s tests -v` 28/28 OK、退出码 0；合计 70/70。新增两项 Skill 契约验证 `launch/status/resume/complete/release` 在旧 `.herdr-team/state.json` 存在时均于 Herdr 调用和新状态写入前失败，以及新旧运行目录 symlink 的保守拒绝。干净临时目录安装输出 13 creates / 0 already current，退出码 0；已安装 CLI `--help` 退出码 0；目标 `.gitignore` 含 `/.teamcraft/` 与 `/opencode.json`，不含旧规则。复核未读取、移动或改写仓库中的真实 `.herdr-team/`，未连接 Herdr，也未执行 SQLite 迁移。

**独立复核残余（验收评审时裁决）**：
1. **【未关闭验收限制】Python ≥3.10 下限与 Linux**：仅为 `pyproject.toml` 声明；本机仅 Python 3.13.14 有运行证据，CI 工作流尚不存在，Linux 未验证，未声称 3.10/Linux 已通过。在后续 Python Core 成为 CLI 运行时依赖前，必须补齐对应环境（3.10、Linux）的可执行验证，并确保安装器提供可导入模块（见 11.3 第 5 条）。
2. `PROGRESS.md` 记录外部 `quick_validate.py` 校验通过；该工具位于仓库外，本报告无法复现，属弱证据。
3. `.opencode/agents/herdr-*.md` 保留 `herdr-` 前缀（与 teamctl 内部 role→profile 映射绑定），属已识别命名债而非改名遗漏，建议 M2 Adapter 阶段收口。
4. frontmatter 契约当前断言 `name`，未锁 `description` 漂移，列为改进项。

### 12.3 分层决策记录

| 决策类型 | 当前状态 | 证据与边界 |
|---|---|---|
| 设计原则接受 | **已接受（2026-10-23）** | 用户原则接受修订后的 ADR-001 与 M0 退出门禁；约束设计，不证明功能已实现 |
| CEO Protocol / 跨 Harness / Wake 提议扩展 | **M1-08 部分接受（2026-11-04）；其余仍 Proposed** | 第 8.7 节第 1 项和 Codex/OpenCode 第 2 项子集已接受；初始化/Wake/Claude 等未接受，也未授权 |
| 任务开工授权 | **M1-01–M1-08 均已获授权；M1-08 于 2026-11-04 完成；M2-03、M2-04 于 2026-11-05 获并行授权并完成验收** | 2026-11-01 的 M1-06 Legacy 导入排练授权为历史记录，已由 Owner 2026-11-02 SQLite-only Fresh Start 决策取代。M1-07 的 Python 3.10/Linux/CI 门禁于 2026-11-02 通过（run 41466544296 @ `d7fddcd`，见第 12.7 节）；Runtime 接线随后按 Owner 授权实施，并于 run 41779790463 @ `6638341` 全绿后关闭（见第 12.9 节）。 |
| 任务完成验收 | **M1-01–M1-07、M2-02–M2-06 已验收关闭；M2-07、M2-08、M2-09 实现任务按 2026-11-08 Owner 决定登记完成（其真实 Herdr/宿主实机验证仍未验证，见 12.17、12.18）；M1-08 实施/离线验收完成，OpenCode Skill 实机调用待模型路由恢复后复验** | M1-01 证据为上述 `2087a00c1ee4db77cf199c3212669807c6180e8e` 与 59 项离线测试；M1-02 权威实施 SHA 为 `952b39ef1f4e5d794910f10939ccdd8224a34fb6`，证据为 12.2 的冒烟、68 项回归和独立复核记录；其 Python 3.10/Linux/CI 限制由 run 41466544296 与 41779790463 满足。M1-03、M1-04 的此前独立验收记录保持不变。M1-05 证据登记见第 12.5 节，提交为 `f607b55139ef10dcfd9b2d04a5b49e46bd42b645`；M1-06 实施提交为 `959e1a2b92baf66cee470a4f9b46e26c13057138`，新 Fresh Start 测试及回归证据见第 12.6 节；M1-07 实施及最终门禁证据见第 12.8–12.9 节；M1-08 见第 12.11 节；M2-02 见第 12.13 节；M2-03/M2-04 见第 12.14 节；M2-05 见第 12.15 节；M2-06 见第 12.16 节；M2-08/M2-09 状态与延期项见第 12.17 节；M2-07 完成登记与本轮一致性修正见第 12.18 节。 |
| 正式数据迁移 / cutover 审批 | **不适用 / 已从路线取消（2026-11-02）** | Owner 确认无生产旧系统及历史状态；TeamCraft 2.0 不提供生产 JSON→SQLite 迁移、旧 writer 共存或 JSON rollback。遇到旧文件由 Fresh Start 明确拒绝并提示人工处置，不自动读取、修改或删除。该决策不取消 SQLite Schema 升级、数据库备份恢复或 Runtime Leader fencing。 |

### 12.4 下一任务边界

M1-05、M1-06、M1-07、M1-08、M2-02、M2-03、M2-04、M2-05、M2-06 和 M2-09 已分别完成并关闭（证据见第 12.5–12.17 节）。按 2026-11-08 Owner 决定，M2-07 故障矩阵与 M2-08 首次启动/live-only 身份修正的实现任务登记完成（第 12.18 节）；该决定不改变验证事实：M2-08 的可信宿主回执、reset 后真实首次启动、native Session/显式 live-only 绑定的实机验证，以及 M2-09 的真实 Herdr 投递/响应丢失/重启恢复/身份漂移验证均为**未验证（不是通过）**，仍需分别补证，延期不代表验证通过。M1-08 Codex/OpenCode 入口与协议契约已落地；OpenCode 模型不可用导致当轮实机调用未通过，作为历史未验证限制记录。生产 JSON→SQLite 迁移已从产品路线取消。M3-01 API 安全壳已实现并通过 CEO 验收；M3-02/M3-03/M3-04 可按依赖继续推进（验收记录见第 12.18 节）。

### 12.5 M1-05 完成交付与 M1-06 开工记录（2026-11-01）

**M1-05：Completed / 验收通过。** 实施提交 `f607b55139ef10dcfd9b2d04a5b49e46bd42b645`（分支 `docs/teamcraft-2-0-planning`，远端分支 SHA 已核对相同）。交付文件：`teamcraft/commands.py`、`tests/test_events_m105.py`、本报告。TTL 纳入幂等身份并以相对秒比较；损坏的持久 TTL 时间对 fail closed；未升级 Schema v3。

运行证据（Python 3.13.14，macOS 27.0.1 arm64；临时测试数据在仓库内临时目录）：`python3 -B -m pytest tests/test_events_m105.py -q` 退出码 0，38 passed、4 subtests passed；`python3 -B -m pytest tests/test_storage_m103.py -q` 退出码 0，108 passed、95 subtests passed；`python3 -B -m pytest tests/test_domain_m104.py -q` 退出码 0，36 passed；`python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -v` 退出码 0，42 tests；`python3 -B -m pytest -q` 退出码 0，211 passed、99 subtests passed；`git diff --check` 退出码 0。全量回归涵盖 Schema v2→v3 迁移、事务/事件原子性、CLI/Skill 兼容性。CI 没有与本提交对应的可用流水线结果。

未解决集成门禁保持待后续阶段处理：`evidence_json` 的 Attempt/Digest 只验证结构，尚未与真实 Attempt 事实校验；Domain Event 目前仅为 Command Event 流，尚未建立领域实体双向审计关联。详见第 9.1 节 M1-05 后续集成门禁，不影响本次 Event/Command 持久核心的验收结论。

**M1-06：旧开工授权（2026-11-01，已被 2026-11-02 路线决策取代）。** 当时授权范围为只读 Legacy 导入排练、generation/freeze 模拟与双进程故障矩阵；该范围是历史记录，不得当作本次 Fresh Start 验收证据。当前授权和验收状态另记于第 12.6 节。

### 12.6 SQLite-only Fresh Start 路线决策、M1-06 验收与 M1-07 门禁（2026-11-02）

**Owner 决策与授权**：Owner 确认 TeamCraft 2.0 无需保留或迁移的生产旧系统及历史状态，采用 SQLite-only Fresh Start；正式 JSON→SQLite 生产迁移、JSON rollback、双真源、旧 writer freeze/compat 服务从产品路线移除。该决策不削弱 SQLite Schema 升级、事务/Event 原子性、数据库备份恢复、Runtime Leader fencing 或外部副作用 Reconcile。Owner 授权按此新范围执行 M1-06（已验收），并于 2026-11-02 授权 M1-07 SQLite Runtime Integration；在 Python 3.10/Linux/CI 先决门禁全部通过前，Runtime 接线仍被阻断。

**M1-06：Completed / CEO 验收通过（2026-11-02）**：实施提交 `959e1a2b92baf66cee470a4f9b46e26c13057138`（分支 `docs/teamcraft-2-0-planning`）；交付 `teamcraft/fresh_start.py`、`tests/test_fresh_start_m106.py`、删除仅服务于 Legacy Import/Cutover 的 `teamcraft/migration.py` 与 `tests/test_migration_m106.py`、`teamcraft/__init__.py`、PLAN/M0 Review 及 CTO 安全只读 shell allowlist。M1-06 不接入 CLI Runtime。CEO 在 Python 3.13.14、macOS 27.0.1、Darwin arm64 独立复跑，所有 Fresh Start 测试仅用临时项目根与合成数据：`env TMPDIR=/Users/blade/GitHub/teamcraft/.tmp-m106 python3 -B -m pytest tests/test_fresh_start_m106.py -q` 退出码 0（27 passed、2 subtests passed）；`env TMPDIR=/Users/blade/GitHub/teamcraft/.tmp-m106 python3 -B -m pytest tests/test_storage_m103.py -q` 退出码 0（108 passed、95 subtests passed）；`env TMPDIR=/Users/blade/GitHub/teamcraft/.tmp-m106 python3 -B -m pytest tests/test_domain_m104.py -q` 退出码 0（36 passed）；`env TMPDIR=/Users/blade/GitHub/teamcraft/.tmp-m106 python3 -B -m pytest tests/test_events_m105.py -q` 退出码 0（38 passed、4 subtests passed）；`python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -v` 退出码 0（42 tests）；`env TMPDIR=/Users/blade/GitHub/teamcraft/.tmp-m106 python3 -B -m pytest tests/ -q` 退出码 0（238 passed、101 subtests passed）；`python3 -m ruff check teamcraft/fresh_start.py teamcraft/__init__.py tests/test_fresh_start_m106.py` 与 `git diff --check` 均退出码 0。旧 M1-06 migration-only 测试撤销是因为其只覆盖已取消的生产 Legacy 导入/cutover 设计；新 Fresh Start 与 M1-03/04/05、全量和 Skill 回归均实际执行通过，并未保留或改写旧测试的历史结果。

本轮未执行正式迁移；未读取或修改真实 `.teamcraft/state.json`，未改变现有 CLI/Herdr 运行状态。M1-07 已获授权；其 Python/Linux/CI 前置门禁的建立、首跑失败与修复复跑经过登记于第 12.7 节。

### 12.7 M1-07 前置门禁全绿记录（2026-11-02）

**门禁失败与修复（历史证据，保留）**：门禁 CI（`.github/workflows/ci.yml`，两条 leg：ubuntu-latest + Python 3.10 为 M1-07 强制腿，macos-latest + Python 3.13 为基线腿）首跑 **Actions run 41461763132 @ `acfe9c9`** 中，macOS/3.13 腿通过，ubuntu/3.10 强制腿失败（core unittest 238 例中 8 failures + 181 errors）。根因：`storage._classify_mount` 只识别 macOS 的 `dev on POINT (opts)` 布局，util-linux `mount` 实际输出 `dev on POINT type FSTYPE (opts)`，mount point 捕获被 `type ext4` 污染，Linux mount 表无法覆盖任何临时目录，写侧位置支持判定全部 fail-closed。修复提交 **`d7fddcd`**：在 macOS 分支之前新增 util-linux 解析分支（mount point 取第二段、fstype 取显式 `type` 段），不放宽 local/remote/unknown 语义、不使用 `allow_unverified_location`、不 skip 测试、强制腿不变，并新增合成 mount 表回归 `tests/test_mount_parsing_m107gate.py`（util-linux local/最深覆盖、nfs+cifs 保持 remote、tmpfs 不判 local、proc/macOS 形式保持、无覆盖保持 unknown、列格式 fail-closed）。

**门禁通过证据（CEO 确认，2026-11-02）**：**Actions run 41466544296 @ `d7fddcd1783f0b724829179db1f8e7a0af318446`** 成功完成——ubuntu-26.04/Python 3.10（强制腿）：core unittest **249 OK**、Skill 契约 **42 OK**、包安装/导入探针 OK、installer 冒烟 OK；macOS/Python 3.13 基线腿全部步骤通过。**Python 3.10 / Linux / CI 三项先决门禁就此满足，M1-07 Runtime 接线阻断解除。**

**边界声明**：门禁全绿不等于 M1-07 完成。Runtime 集成（CLI/Skill → SQLite Core Command Service、JSON 退出权威源）仍为独立实施阶段，实施切片、文件所有权与验收由 CEO 在只读架构审计后分解下达；本阶段未改任何产品运行代码，未读取或修改真实 `.teamcraft/state.json`，未启动或控制 Herdr 会话。

### 12.8 M1-07 SQLite Runtime Integration 实施证据（2026-11-03，本地完成，待 CEO 独立评审）

**实施范围（按 CEO 批准的 A–E 门禁与后续两项评审修正）**：

* **单一权威（A）**：运行时状态仅存 `.teamcraft/teamcraft.db`（schema v4：`leader_lease`、`runtime_meta`、`members`、`idx_members_phase`，前向演进，无 JSON 导入/双写/cutover/回滚）。`.herdr-team/state.json` 或非空 `.teamcraft/state.json` 出现即 fail-closed（字节保留、零创建、读侧同样冻结，人工移除后恢复）；StateStore 构造保持纯检查 fail-fast，数据库 provisioning 延迟到首次操作，被拒根目录可证明零新文件。
* **五命令兼容（B）**：launch/status/resume/complete/release 的 argv、默认值、退出码、JSON 输出键集冻结不变；status 仅读 SQLite + 实时 Herdr overlay；所有权/只读/会话校验强制；每次 mutation 经单一 Core 边界在同一事务写 state+event+command。
* **持久 Command（C）**：split/start/prompt 三段副作用均为 effect 之前 claim 并提交的事务性 Command（测试以 effect 时刻独立连接证实 `running` 已落盘）；事务不跨 Herdr 调用；丢失响应/租约丧失 → UNKNOWN + resume 事实对账；无 pane 事实时仅给 `--split-action retry` 显式指引，绝不盲发（prompt 永不自动重发，保持 `prompt_may_have_been_delivered` 冻结语义）。
* **Leader 租约/fencing（D）**：`member:<name>` 粒度租约、单调 epoch；**CEO 评审修正 1**：`release` 不再删行，保留 `state='released'` 行使 epoch 永不复位（含幂等 release、外部 release 拒绝、5 轮 release/acquire 单调回归）；**CEO 评审修正 2**：leader 与 adapter 原语经 `_tx` 复用具名事务（外层 `storage.transaction` 打开时 join，不再嵌套 BEGIN）；stale leader 的 success 提交被拒并记 UNKNOWN，command 待对账。
* **离线安装（E）**：安装器将 `teamcraft/*.py` 捆绑至 `<target>/.agents/skills/teamcraft/scripts/core/teamcraft/`（与 `teamctl._bootstrap_core` 搜索路径一致，修正了安装/搜索路径不一致缺陷），忽略规则同步；新增隔离冒烟在剥离 PYTHONPATH 的清洁环境中真实执行已安装 `teamctl.py --help` 并断言导入解析到捆绑副本（非文件存在性声称）。

**CEO 所有权批准**：`test_compat_contract.py` 中 8 处 JSON 钉死断言于 2026-11-03 获批迁移为 SQLite 等价（recorded-read→团队视图 dict、bytes 快照→跨操作视图等价、`temp_reset`→删 `.teamcraft` 整目录、v1 artifacts 内容→视图断言且 0700/state.lock 原样保留）；`cutover.json` 威胁夹具更新为 SQLite 语义（标记惰性、写入落 SQLite、JSON 永不复写）。存储/域测试的字面量表与降级夹具因 schema v4 机械同步（EXPECTED_TABLES、applied、missing_head_tables、honest v1/v2 降级夹具 shed v4 工件）。

**本地测试证据（2026-11-03，macOS aarch64）**：`TMPDIR=$PWD/.tmp-m107 python3 -m pytest tests/ .agents/skills/teamcraft/tests/` → **332 passed + 136 subtests，exit 0**；`python3.10 -m unittest discover -s tests` → **279 OK**（基线 249 + `test_leader_m107.py` 13 + `test_runtime_adapter_m107.py` 16 + install 隔离冒烟 1）；`python3.10 -m unittest discover -s .agents/skills/teamcraft/tests` → **53 OK**（基线 42 + `test_runtime_sqlite_m107.py` 11）；`git diff --check` 干净。3.10 解释器为门禁缓存的 cpython-3.10-macos-aarch64。

**边界与当时状态**：截至 2026-11-03，本阶段未读取/修改真实 `.teamcraft/state.json`，未运行改动后的 teamctl 于本仓库根，未启动 Herdr，也未 push。其后的评审修正、回归测试、Linux/3.10 CI 复跑及验收关闭记录见第 12.9 节。

### 12.9 M1-07 最终评审修正、回归与验收关闭（2026-11-04）

**评审修正**：提交 `ec0970a` 将 split/start/prompt 的 Command 确认与成员状态/事件更新合并到同一受租约 fencing 保护的 SQLite 事务；确认事务失去租约时将 Command 记录为 `UNKNOWN`。提交 `6638341` 进一步绑定成员映射键、成员记录 `name` 与 `member:<name>` 租约 scope，并在 Core `sync_state` 边界拒绝键名与成员身份不匹配的数据。新增回归覆盖确认与状态写入原子回滚、CLI 成员身份/scope 校验和 Core 成员身份校验。

**本地验证**：Python 3.10 核心回归 `python3.10 -m unittest discover -s tests -v` → **281 tests，exit 0**；Skill 回归 `python3.10 -m unittest discover -s .agents/skills/teamcraft/tests -v` → **59 tests，exit 0**。另在临时 venv 完成 `pip install .` 及仓库外 import/Schema API 探针；隔离目标 `install.sh --dry-run`、实际安装和安装后 **59 项 Skill 测试**均通过；`git diff --check` 干净。

**GitHub Actions 门禁**：Actions run [41779790463](https://github.com/DiQiTech-AI/teamcraft/actions/runs/41779790463)，head `6638341fdf81359aa15281d14bc42b559b50010e`，结论 **success**。`ubuntu-latest / Python 3.10 (M1-07 gate)` 与 `macos-latest / Python 3.13 (baseline)` 两条 job 的核心 unittest、Skill 契约、包安装/导入检查、隔离安装器冒烟全部通过。

**验收结论：M1-07 SQLite Runtime Integration 于 2026-11-04 完成并关闭。** 代码提交 `ec0970a` 与 `6638341` 已推送至 `docs/teamcraft-2-0-planning`；最终 CI 通过。未读取或修改真实 `.teamcraft/state.json`，未启动或控制真实 Herdr 会话。M1-08 已于 2026-11-04 按第 12.11 节验收；后续 M2 仍按依赖和单独授权推进。

### 12.10 M2-01 Herdr Adapter 契约实现与离线验收（2026-11-04）

新增 `teamcraft/herdr_adapter.py`，抽出 Herdr subprocess/JSON 边界、稳定错误码、agent/pane/list 形状解析及 capability、pane、agent start/get/prompt/read/stop 接口。`teamctl.py` 保留原有命令参数构造、身份核验和持久副作用前 Command claim 顺序；`run_herdr` 与 kind 探测经 Adapter transport，既有 launch/status/resume argv 合同不变。Fake 测试不依赖 Herdr，覆盖 list/pane 缺字段、JSON/shape/UTF-8/timeout/命令错误分类，以及 split/start/prompt/read/stop argv 和 timeout。

**本地验证**：Python 3.10.20 下 `python3.10 -m unittest tests.test_herdr_adapter -v`（6 tests）、`python3.10 -m unittest discover -s tests -v`（287 tests）及 `python3.10 -m unittest discover -s .agents/skills/teamcraft/tests -v`（59 tests）均通过；`git diff --check` 通过。没有 Herdr 实机契约运行证据；该项为可选验证，故不声称实机兼容已验证。M1-08 随后的实施和验收见第 12.11 节。

### 12.11 M1-08 CEO Protocol 与 Codex/OpenCode 入口实施（2026-11-04）

**Owner 接受与开工授权**：Owner 接受 M1-08 的 CEO Protocol 元数据、Codex/OpenCode 发现与安装契约并授权实施。8.7 第 1 项与第 2 项中的 Codex/OpenCode 子集接受；Claude、CEO 初始化握手、Prompt、Watcher、Wake 与可观测性仍 Proposed，未随本次接受扩大。

**实现**：新增 `.agents/skills/teamcraft-ceo/` 薄 Skill、唯一 `references/CEO_PROTOCOL.md`（`1.0.0`，Discovery→Recovery 八阶段）和 detached `protocol.manifest.json`。Manifest 的 SHA-256 覆盖协议 Markdown 原始 UTF-8 字节；校验器拒绝 symlink、非 UTF-8、缺失、格式错误、版本/hash 漂移和 Attempt pin 不匹配，不可恢复旧 pin 时要求人工处理。Schema v5 为 Attempt 增加成对的 `protocol_version`/`protocol_hash` 字段；创建时可原子设置，DB trigger 禁止其后任何改变（包括从未 pin 改成有 pin）；v4 升级为前向迁移，历史 Attempt 保持 null。CEO 的真实 Attempt 创建、runtime 同步和每个 durable dispatch claim 均已接入协议发现/pin 复验；历史活跃 CEO Attempt 缺 pin 时 fail closed。新 `teamctl` 派发 Prompt 明确加载 CEO Skill 与 Herdr runtime Skill。Agent 初始化状态及 nonce/Session 绑定在 M2-08 实现；可信宿主回执实测延期见 12.17。新增 `.opencode/agents/teamcraft-ceo.md` 作为无重复协议正文的薄入口。安装器将 CEO Skill/入口纳入全量预检、dry-run、幂等安装；从不写 `AGENTS.md`/`CLAUDE.md`；用户自有同名 CEO Agent 冲突即使 `--force` 也在写入前失败，带管理标记的受管入口才可显式更新。README 中英同步说明。

**离线验证**：Python 3.10.20 下 CEO protocol/discovery、Attempt pin/升级保持、v4→v5 数据保留、pin 不可改、manifest/hash 与 symlink 路径保护由测试覆盖。完整 `python3.10 -m unittest discover -s tests -q` **298 tests OK**；Skill 回归 **59 tests OK**；`git diff --check` 通过。安装器隔离冒烟实际执行安装后的 `teamcraft.ceo_protocol`，验证已安装副本能读取协议 manifest。

**Harness 实机证据与限制**：Codex CLI **0.166.0** 的只读实机调用发现并加载 `teamcraft-ceo` Skill，返回 `1.0.0`、manifest 一致的 SHA-256 `c5c358bf5e1654bc902579972acda4b29984ffde171a547559d289b20ef0a742` 和八阶段。OpenCode **v2.0.29** 的 `opencode debug agents` 实机发现 `teamcraft-ceo` Agent 配置；进一步运行该 Agent 的只读 Skill smoke 失败，返回 `provider.no-route: Model unavailable: omlx/Qwen3.8-Flash-Next-oQ4e-mtp`，因此 OpenCode 的模型驱动 Skill 加载本次未验证，须在模型路由恢复后复验。Claude Code 本机版本为 2.1.284，但其入口按 M6-06 推迟，本次未安装或测试。Mock/离线结果未代替上述实机状态。

**结论**：M1-08 代码、安装和离线契约已完成；Codex 实机通过，OpenCode 实机发现 Agent 配置通过但模型调用未验证。该限制已显式登记，不影响已通过的 Python 3.10/Linux 兼容测试设计，但 OpenCode 真实 Skill 加载仍需后续补验。本次未提交或推送。

### 12.12 CTO follow-up：协议 Attempt 接线与 Herdr typed adapter（2026-11-04）

此前只读复核发现 M1-08 的协议字段仅由 domain API 接受、正常 runtime Attempt 创建未传入 pin；同时 `teamctl` 仍用通用 Herdr argv 路径执行生命周期操作。本次将 CEO `discover_protocol` 接入实际 Attempt 创建，并在同步/恢复推进及 `stage_claim` 前按 Attempt 固定版本/hash复验；失配时返回 `NEEDS_HUMAN`，不创建新的副作用命令。旧活跃 CEO Attempt 若无 pin 也 fail closed，不尝试追认当前文件。完整 Agent 读取/初始化证明仍属于 M2-08，没有以静态校验冒充 Agent 证明。

`teamctl` 的 pane split、agent start、prompt、get/list/current/layout/process-info 等生产操作现调用 typed `HerdrAdapter` 方法。Stage payload 中的历史 argv 保持不变，split/start/prompt 仍先持久 claim 再产生副作用；CLI 将 adapter 的解析错误映射回既有 `TeamctlError`，确保歧义结果仍进入 UNKNOWN 并要求 resume 检查。回归测试覆盖 runtime pin 创建、变更协议对同步和 dispatch 的拒绝、v4→v5 历史 Attempt 保持、adapter argv/timeout 以及生产 start 路径的 claim-before-effect 顺序。

**验证**：Python 3.10.20 下定向协议/Adapter/Runtime/Schema 回归 **142 tests**、完整 Core `python3.10 -m unittest discover -s tests -q` **301 tests**、Skill `python3.10 -m unittest discover -s .agents/skills/teamcraft/tests -q` **59 tests**均通过；`git diff --check` 和相关模块 `py_compile` 通过。真实 Herdr 会话未用于本次离线验证；OpenCode Skill 实机模型路由限制仍见第 12.11 节。未提交或推送。

### 12.13 M2-02 Scheduler 与 fenced Leader 验收关闭（2026-11-04）

**实现范围**：新增 SQLite Scheduler Core 的确定性只读计划、项目级 Leader acquire/renew/release 与 epoch fencing、基于优先级/创建顺序/配额的 READY Task 原子预留，以及 Ownership 冲突和 read-only 规则。Scheduler 与 one-shot `teamctl` 共用 `project:<project_id>` 租约；首次 CLI 操作幂等建立 Project 行。Runtime Command claim、confirm、reconcile 均校验成员/Task 所属 Project 的租约，UNKNOWN 仍可在失租后记录。生命周期 helper 支持调用方注入 Scheduler 租约；新增 `launch_reserved()` 将 Scheduler 产生的 Task/Attempt 带入成员 reservation、pane split、agent start、prompt 与确认，不再次创建 Task/Attempt，也不在内部 acquire/release Scheduler 租约。

持久 Command claim 后、每次 Herdr split/start/prompt 调用前都重新校验项目租约；校验失败时不调用 Herdr，将 Command 置为 UNKNOWN 以便事实对账。Herdr 调用仍在 SQLite 事务之外。

**验证证据**：DIQI CTO 最终只读复评无可执行代码发现并建议关闭。Python 3.10.20：定向 Leader/Runtime/Scheduler **41 tests**、SQLite 生命周期与 Scheduler 端到端 **21 tests**、Core 全量 **311 tests**、Skill 全量 **63 tests**均通过；修改模块 `py_compile` 与 `git diff --check` 通过。覆盖包括 CLI/Scheduler 两种竞争顺序、两 Scheduler 竞争/续租/epoch、项目隔离、失租后拒绝确认及阻止新的 Herdr 调用、reserved Attempt 完整生命周期确认、Ownership/read-only/配额与只读计划。

**CEO 验收结论：M2-02 完成并关闭。** 已发出的外部 Herdr 调用不能被租约撤销；最后一次租约检查与 Herdr 实际调用之间仍存在极短、无法原子消除的竞争窗口。该边界不提供 exactly-once 保证，歧义结果必须保持 UNKNOWN 并 reconcile。启用 Scheduler dispatch 前须排空仍持有旧 `member:<name>` 租约语义的 M1-07 `teamctl` 进程。Scheduler 提供 caller-driven handoff，不负责 Harness/角色选择策略。后续 M2-03 与 M2-04 可按依赖推进。

### 12.14 M2-03 分层 Prompt/Brief/WorkerReport 与 M2-04 Watcher 验收关闭（2026-11-05）

**实现**：Schema v6 增加不可变 Attempt Brief、append-only WorkerReport 和独立 Prompt delivery 记录。Prompt 包含角色层规则、Task/Attempt/Session、Ownership/read-only、验收条件、允许命令、预算规则和版本化 Brief 正文；最终发送给 Herdr 的 prompt bytes、持久 Brief 正文及 Command 中的两个 SHA-256 绑定一致。Prompt 副作用前重查 Task/Brief/evidence 版本、投递状态和正文摘要；claim 后 Task 漂移会阻止 Herdr 调用并将 Command/delivery 留为 UNKNOWN。Herdr 当前无可验证的目标会话 Prompt receipt，因此状态只记录为 submitted/unknown，不将 idle/done 推断为 acknowledged。WorkerReport 严格校验类型、Task/Attempt/版本/digest 和 Brief milestone；新报告只允许活动 Attempt，重复报告幂等，final 只结束 Attempt 并写 `attempt.execution_finished`，不直接完成 Task。空 acceptance Task 仅可提交 final/final，不允许合成 milestone 被 progress 报告刷新时钟。

Watcher 使用 caller-driven 低频 polling；校验 pane、terminal、native session 和 Agent 身份，分别记录 liveness、activity 和基于有效报告的 progress。默认轮询间隔 60 秒、无进展阈值 3600 秒，均在 Brief digest 中固定且 API 可覆盖；deadline 可空，若配置必须带时区。状态/阈值事件通过稳定 key 幂等持久化，重复状态循环可生成新的 activity 事件；阈值触发只产生审计事件和 `stalled` 派生结果，Task 转 NEEDS_HUMAN、重试、取消和 reconcile 留给 M2-05。Token 用量未知时保持 NULL。

**独立评审与验证**：DIQI CTO 对初版及修正后工作树进行只读技术评审；Prompt/Brief 漂移、真实 Herdr `agent_status` 映射、循环 activity 去重、空 acceptance synthetic milestone 等发现均已修复并加入回归，最终复评无剩余阻塞问题。Python 3.10.20 下 Core 全量 **330 tests OK**、Skill 全量 **64 tests OK**；还通过 M2 Watcher/Event 定向 **50 tests**、runtime SQLite **22 tests**、teamctl **20 tests**、Brief/WorkerReport 及 deadline 定向测试、`py_compile` 与 `git diff --check`。最终独立 Core/Skill 复跑结果一致。

**CEO 验收结论：M2-03 与 M2-04 完成并关闭。** M2-04 使用 polling fallback；目前不具备已验证的订阅或可恢复事件 cursor，也不声称与订阅等价。默认 deadline 不设值；需由项目策略提供。Prompt acknowledgement 不可由当前 Herdr 证明。阈值升级/Task 状态转换、超时恢复、bounded retry 属 M2-05；Task Verification/Approval 属 M2-06。当前修改仅在本地工作树，未提交或推送。

### 12.15 M2-05 Reconcile、超时与有界 Attempt（已完成并关闭）

**当前实现**：Schema v7 为 Task 持久化 `max_attempts`（默认 3），创建 Attempt 时事务内强制上限；Scheduler 对上限耗尽且已无占位 Attempt 的 Task 写审计事件并升级 NEEDS_HUMAN。新增 Recovery API 与 `teamctl recovery-*` 命令，支持超时评估、Watcher 事件升级、wait/cancel/reconcile 持久 Command、核验后的取消、UNKNOWN 恢复/结算以及有界 retry 审批。超时不会自动停止或重试；UNKNOWN 始终占位；取消需要租约、命令 claim、停止前后 terminal/native-session 身份核验及原子结算。schema 完整性门禁检查 `max_attempts` 类型、NOT NULL、默认值与 CHECK 约束。Runtime 同步已移除按成员 phase 自动把 UNKNOWN 结算为 finished 的旧路径。

**独立评审与验证**：DIQI CTO 多轮只读复核发现并协助定位取消 UNKNOWN 结算、并发重复 stop、未核验 Command 即 claim、Brief 固定版本与 Task 升级冲突，以及不同幂等键并发创建取消命令等问题；均已修复。最终 stop admission 重新校验 Command kind/state、payload/evidence 中 task_id/attempt_id/attempt_no/task_version 的一致性、当前 Task 版本及项目归属、Attempt 占位状态和项目租约；`project_id` 从 evidence.task_id 关联 Tasks 推导。确定未调用 stop 的准入拒绝会记录无副作用结果，不误标 UNKNOWN。DIQI 最终只读复审结论：无阻塞。Python 3.13.11 下定向 Recovery/Schema/Scheduler **19 tests OK**、teamctl **22 tests OK**、Core 全量 **340 tests OK**、Skill 全量 **66 tests OK**；`compileall` 与 `git diff --check` 通过。

**CEO 验收结论：M2-05 完成并关闭。** Timeout 只触发审计与升级，不会自动停止或重试；UNKNOWN Attempt 保持占位，只有经核验、审批的 retry 才能创建新 Attempt。取消在副作用前再次校验 Command、任务版本、Attempt 占位和项目租约，只有确认 stop 及原子结算成功后才结束 Attempt。本次验收未提交或推送。

### 12.16 M2-06 report-only/scout Verification/Approval Gate（已完成并关闭）

**实现**：Schema v8 增加项目级、追加式 verifier 配置，追加式 Verification 记录和受控 artifact，以及按相同 evidence version 绑定的 Approval 决策。项目 verifier 仅接受显式 argv 配置并以 `shell=False` 执行；stdout/stderr 通过非阻塞管道采集，合计最多保留 256 KiB，超限终止进程组并在 4 秒硬期限内排空和回收；超时、超限或回收失败均记录为 error，不能通过审批。Verification 区分不可变 Brief 的派发 Task version 与验证时 Task version，并绑定 Attempt、Brief digest、最新 final WorkerReport 行/摘要和 verifier config。执行前后受项目 lease 与 evidence fencing 约束；Task、Brief、WorkerReport、配置或最新 Verification 改变都会使旧 Verification/Approval 失效。只读 `verification-status` 在关闭数据库连接前计算 current。Worker FINISHED 不直接完成 Task；只有 PASS 且人工接受的 scout 报告可转 DONE；普通 ship 及 M4 delivery 在 M2 明确阻断。

**独立评审与验证**：DIQI CTO 三轮只读复审，修复状态查询关闭连接后访问 SQLite、verifier 输出未有界采集、以及终止清理存在无界进程等待等发现；最终结论无 P0/P1 阻塞。Python 3.13.11 下 M2-06 Verification 定向 **9 tests OK**、teamctl **24 tests OK**、Core 全量 **349 tests OK**、Skill 全量 **68 tests OK**；另外 `compileall` 和 `git diff --check` 通过。覆盖包括 v7→v8 升级、证据版本绑定、lease 丢失、scout 人工接受、ship/M4 阻断、超限输出终止子进程组、有限进程回收和 verification-status 连接生命周期。

**CEO 验收结论：M2-06 完成并关闭。** 非 POSIX 平台目前只终止直接 verifier 子进程，不保证终止其后代；verifier argv 以当前用户权限执行，并不构成沙箱；外部进程启动后租约过期无法撤回已发生的副作用，结果提交仍受 fencing 保护。M2-06 本次实现、测试及验收记录现可提交。

### 12.17 M2-08 CEO 初始化 Runtime 与 M2-09 Wake Dispatcher 状态记录（更新至 2026-11-08）

**M2-08 实施与边界（首次启动修正）**：原实现要求 `agent start` 后、首次 Prompt 前已经存在 native Harness Session ID；Codex 实机表明该字段此时可为空，导致初始化在 durable Prompt Command 前即永久失败。修正采用两阶段身份绑定：Prompt 前持久化 server/team、TeamCraft Session、pane/terminal、Attempt、协议 pin 与 nonce；Prompt transport 成功后先以单一 fenced 事务提交 delivery、Command 和 Member 状态，再在固定短窗口内只读检查同一 live target。Herdr 官方集成已上报非空 native Session ID 时，在另一 Core 事务中绑定 Member、TeamCraft Session 与初始化记录并进入显式 `assumed_default`；仍为空时保持 UNKNOWN，之后只能由操作者以 actor/reason 发起显式 live-only Reconcile，Core 不会自动降级。因此“Prompt 已提交”不会被后续身份绑定失败降级为“投递不明”，也不会单独打开 dispatch gate。Codex/OpenCode 是明确支持会话报告的 Harness；空值表示报告未到达或集成回调失败，不表示能力不支持。能力未经验证的其他 Harness 同样不得以 pane、terminal、PID 或 Agent 自述冒充 native Session，也不得跳过 live-only 的完整身份核验。Prompt transport 结果不明时 Command/delivery 保持 UNKNOWN；transport 已提交但有界等待后仍缺 ID 或身份漂移时只有初始化保持 UNKNOWN 并阻断派工。尚未 claim 外部副作用的 discovery 失败只写审计事件，未关联任何 durable Prompt Command 的 discovered challenge 可轮换一次性 nonce 后安全重试，已有 Command 则强制 Reconcile。Agent 自述仍仅作 unverified audit material。该修正已完成 Fake/临时数据库测试，独立审查与 reset 后真实首次启动验收尚待执行；可信宿主回执和 Codex/OpenCode 完整实机验证仍不计作已通过。

**live-only 身份能力边界与已定设计（2026-11-07 定稿）**：逐项核实 Herdr 能力边界——process-info schema 无进程实例 ID 或启动时间，仅有 PID、进程名、命令行与 cwd，进程实例防复用指纹由本机 `ps -p <pid> -o lstart=` 读取启动时间补足；Herdr session API 无 server generation 字段，Herdr server/会话更换以 socket path + device + inode 识别。设计边界据此定稿：native Session ID 可用时优先绑定 native；无 native ID 时仅允许显式非可移植的 live-only（Schema v14 `identity_mode='live_process'`）模式，其建立与续接必须同时满足——CEO 当前 pane 与 terminal 未漂移、同一进程指纹（PID+启动时间+进程名/argv/cwd 全部一致）、同一 Herdr socket 身份（path/device/inode 哈希一致），且进程启动时间严格早于已确认提交的 bootstrap Prompt 以拒绝追溯收养替换进程。Core Scheduler 派工与 Wake 准入/投递/对账一律要求 native Session ID，`require_initialized` 默认拒绝 live-only；live-only 仅窗内 CLI 显式放行且每次外部效果前即时重验。进程退出、PID 复用指纹变化或 Herdr socket 更换均阻断续接并升级 NEEDS_HUMAN。验收映射：非可移植性与 Scheduler 阻断、追溯替换拒绝见 `test_ceo_initialization_m208.py`；socket/进程元数据漂移与观察绑定见 `test_teamctl.py`；Wake 准入拒绝见本目录测试；DB 层 native/live-only 互斥与不可静默切换由 Schema v14 触发器强制。以上为 Mock/本机 OS 证据；`ps` 指纹在跨机恢复下不成立正是 live-only 非可移植的原因，真实 Herdr 环境验收仍待执行。

**M2-09 实施与边界**：Schema v12 持久化事件聚合、Wake 队列、Command 绑定、事件关联和确认/处理游标。`wake-dispatch`、`wake-status`、`wake-ack`、`wake-process` 与 `wake-reconcile` 提供手动投递和显式对账入口；歧义及重启中断转为 UNKNOWN，不自动重发；明确未投递的对账会阻断该 Wake。auto-start 保持关闭；Dormant CEO 自动启动路径与 Token 用量预算决策不属于本次实际交付。按负责人决定关闭 M2-09 实现任务；真实 Herdr 投递、响应丢失/重启恢复、身份漂移和 CEO 确认流程的实机验证留待后续实际测试。

**原关闭轮次本地验证**：Python 3.13 相关定向测试 **37 tests OK**，覆盖 Wake、CEO initialization 和 verification migration；`compileall`、CLI `wake-dispatch --help` 及 `git diff --check` 通过。首次启动修正的新增证据应单独登记，不改写该历史结果。未发送真实 Herdr Prompt；因此上述实机验证仍为待测。

**CEO 验收结论**：M2-09 的既有关闭决定保留。M2-08 因首次启动 P1 重新进入修正验收；在独立审查及 reset 后真实首次启动、native Session 或显式 live-only 绑定、相应派工门禁验证完成前，不重新声明关闭。本节不将临时回执假设或模拟测试表述为真实宿主/Herdr 验证结果。

**2026-11-08 Owner 决定补充登记**：Owner 决定将 M2-08 的实现任务（含首次启动两阶段身份修正与 live-only 边界）与 M2-09 的实现任务一并登记为完成。该决定改变的仅是任务登记状态：本节所列可信宿主回执、真实首次启动、真实 Herdr 投递/响应丢失/重启恢复与身份漂移等实机验证项仍为**未验证，不是通过**，仍须在后续实际测试中补证；在完成前不得据此打开任何实机门禁表述。见第 12.18 节的完整登记口径。

### 12.18 M2-07 实现完成登记、M2-08/M2-09 状态对齐与 M3-01 验收记录（2026-11-08）

**Owner 决定（实现任务完成登记）**：按 2026-11-08 Owner 决定，M2-07、M2-08、M2-09 的实现任务登记为完成。登记口径固定如下，任何章节不得扩写：

1. 完成的是实现任务（代码、CLI 入口与离线回归），不是实机验收。M2-08/M2-09 的可信宿主回执、reset 后真实首次启动、真实 Herdr 投递、响应丢失/重启恢复、身份漂移与显式 CEO 确认流程的验证状态保持**未验证（unverified）——不是通过（not passed）**，留待后续实际测试补证（第 12.17 节）。
2. Mock/Fake 与真实 Harness/Herdr 结果继续分栏（第 10 节第 17 条）；M2-07 的 GitHub 失租窗口仍以可控 Fake 验证 Leader/Reconcile 边界，真实 GitHub Adapter 的实现与验收归属 M4-05；浏览器一致性属 M3；Dormant CEO auto-start 保持关闭。
3. 实现完成登记不豁免后续发现：若后续离线/实机测试暴露缺陷，按既有流程登记并修复，不因本决定拒斥回归。

**M2-07 故障矩阵证据映射（离线/Mock 列）**：M2-07 场景由既有套件中的故障注入用例覆盖，映射为——启动响应丢失与提交后歧义：`tests/test_events_m105.py`（故障注入不留下半状态）、`tests/test_runtime_adapter_m107.py`；Leader 换届/失租/epoch fencing：`tests/test_leader_m107.py`、`tests/test_scheduler_m202.py`（两 Scheduler 竞争、过期租约接管 epoch 单调、stale leader 拒绝提交）；进程存活但无进展/活动无产物进展/任务超时：`tests/test_watcher_m204.py`、`tests/test_events_m204.py`（阈值边界幂等、deadline、activity 刷新不推进进展时钟）；任务超时升级、max Attempts、重复 completed、UNKNOWN 占位：`tests/test_recovery_m205.py`、`tests/test_schema_v7_m205.py`；Wake 各投递阶段崩溃、CEO 确认前崩溃、重启/事件回放：`tests/test_wake_m209.py`（sending 中断下一次 dispatch 转 unknown、游标单调、重放不重复 Wake/命令链接）；Verifier/Approval 写入前后崩溃与 lease 丢失：`tests/test_verification_m206.py`；协议版本不兼容与初始化漂移：`tests/test_ceo_protocol_m108.py`、`tests/test_ceo_initialization_m208.py`。M2-07 完成登记时的历史快照（2026-11-08，Python 3.13.14，macOS arm64）为 core **456 OK**、Skill **89 OK**，退出码均 0；当时 M3-01 定向套件仅有 **61 tests OK**，仍在扩充。该中间计数只用于说明 M2-07 登记时点，已由下方 M3-01 最终验收的 **73 focused / 468 core / 89 Skill** 取代，不是当前总数。工作树同时包含 peer 未提交的 M2-08 身份对账测试增强（`tests/test_ceo_initialization_m208.py`、`.agents/skills/teamcraft/tests/test_teamctl.py`），其内容归属 peer，本节不代其申报验收。以上 M2-07 场景仍属于 Mock/离线证据；真实 Herdr/Harness 对应场景仍未验证。

**M3-01 API 安全壳验收记录（dev_m301 实现，2026-11-08 CEO 接受并关闭）**：M3-01 代码位于 `teamcraft/api/`，`pyproject.toml` 增加 `fastapi>=0.111`、`uvicorn>=0.30` 依赖、`test` extras（`pytest>=8`、`httpx>=0.27`）与 `teamcraft-api` console script。经代码审查与下述本地验证，行为边界为：

- **绑定**：默认 `127.0.0.1:8765`（`api/config.py`）；`localhost` 与环回 IP 判定为 loopback；非 loopback 绑定必须显式 `--allow-non-loopback` 或 `TEAMCRAFT_API_ALLOW_NON_LOOPBACK`，否则 `ConfigurationError` 拒绝。环境变量 `TEAMCRAFT_API_HOST`/`TEAMCRAFT_API_PORT` 可覆盖，优先级为参数 > 环境 > 默认。
- **认证**：除公开路径外所有请求要求 `Authorization: Bearer <token>`，本地地址本身不构成信任。Token 为 256 位 CSPRNG URL-safe 值；持久化于 `<项目根>/.teamcraft/api/session-token`（目录 0700、文件 0600，temp+fsync+`os.replace` 原子写）；校验用 `hmac.compare_digest` 常数时间比较；`rotate()` 后旧 token 立即失效；磁盘上缺失/空/畸形文件被替换而非信任。公开路径仅 `/api/v1/health`、`/api/v1/health/live`、`/api/v1/health/ready` 与 `/static/` 前缀。
- **CSRF/Origin**：非 GET/HEAD/OPTIONS 方法（TRACE 刻意不豁免）还要求请求 `Origin` 为同源或 `--origin` 显式白名单，且 `X-CSRF-Token` 与 session token 一致；违反分别返回 403 `FORBIDDEN_ORIGIN` / `CSRF_CHECK_FAILED`。
- **相关性与错误模型**：每个响应携带 `X-Request-Id`（入站 id 仅接受安全不透明字符且 ≤128，否则服务端新生成）；所有失败统一为 `{code, message, details, request_id}`，带 `Cache-Control: no-store`；5xx 不回显异常文本，仅记录脱敏日志。
- **日志脱敏**：`SecretRedactingFilter` 挂到 API logger 与 root handlers（覆盖传播的 uvicorn 日志），session token 注册为受保护 secret，任何日志行不得打印 token。
- **健康**：`GET /api/v1/health` 分开 `process`（含 pid）与 `dependencies`；有 `down` 时顶层为 `degraded`，没有 `down` 但存在 `unknown` 时保留明确的 unknown 聚合状态；`/health/live` 只报进程存活，不受依赖抖动影响；`/health/ready` 在任一依赖 `down` 或 `unknown` 时返回 503 `SERVICE_UNAVAILABLE` 并列出未就绪依赖；无探针或探针无法下结论的依赖绝不伪造 `up`。
- **静态资源**：`--static-root` 挂载 `GET /static/{path}`，拒绝 NUL、绝对路径、盘符、反斜杠、原始或百分号解码后的 `..`、任何点前缀段（`.git`/`.env`/`.teamcraft` 不可达）、resolve 后越出 root 的 symlink，以及目录浏览；只允许常规文件。
- **脚手架路由**：当前仅有 `GET /api/v1/ping`（需认证）与 `POST /api/v1/_probe`（验证 Origin/CSRF 写路径，无状态变更）；docs/redoc/openapi 端点关闭。M3-02 Query 与 M3-04 Command 路由必须挂载到同一 `create_app` 实例以继承 guards，验收时须核查无旁路挂载。

**验收证据（2026-11-08，Python 3.13.14，fastapi 0.141.1 / uvicorn 0.52.1）**：M3-01 定向套件 `tests/test_api_m301.py` **73 tests OK**；core 全量 **468 tests OK**；Skill 全量 **89 tests OK**；lint 与 `git diff --check` 通过。内存 TestClient 覆盖未授权、Origin/CSRF、token rotation、统一错误、静态路径越界、日志脱敏，以及 DOWN/UNKNOWN 健康状态；本机 loopback HTTP 冒烟实际启动服务并验证公开 health、受保护 ping、鉴权失败和写路径，随后正常停止。首轮发现的 `python3 -m teamcraft.api --help` 退出码 2 缺陷已修复并复验为 0。`.github/workflows/ci.yml` 已在两条矩阵腿的 core 测试前增加 `python -m pip install '.[test]'`，防止 API 契约在缺少 Web 依赖时跳过；**GitHub Actions 尚未在本工作树运行**，因此本节不声称远端 CI 已通过。安装器仍保持不联网、不代装依赖的契约，API 使用者通过项目包依赖安装所需组件。

**操作者指引（M3-01，2026-11-08 验收版本）**：

1. 依赖：`pip install -e .`（或 `pip install 'fastapi>=0.111' 'uvicorn>=0.30'`）。
2. 启动：`python3 -m teamcraft.api` 或 `teamcraft-api`（默认 127.0.0.1:8765，无需 Herdr）；`--project-root` 指定 `.teamcraft` 归属项目根；`--access-log` 仅在需要时开启（headers/token 永不入日志）。
3. Token：首次启动自动在 `<项目根>/.teamcraft/api/session-token` 生成（0700/0600）；`--print-token` 在 stdout 打印一次交操作者（注意勿留存于 shell 历史/截图）；`--rotate-token` 签发新 token 并使旧 token 立即失效。
4. 调用：读请求带 `Authorization: Bearer <token>`；写请求另带 `X-CSRF-Token: <同一 token>`，且浏览器来源需同源或经 `--origin http(s)://<authority>`（可重复）加白。例：`curl -H "Authorization: Bearer $(cat .teamcraft/api/session-token)" http://127.0.0.1:8765/api/v1/ping`。
5. 健康：公开 `GET /api/v1/health|/health/live|/health/ready`；依赖为 down 或 unknown 时 readiness 返回 503，均不得解读为通过；聚合接口区分 degraded 与 unknown。
6. 边界：当前无业务路由（仅 ping/_probe scaffold）；业务工作流等待 M3-02/M3-04；除非明确接受暴露风险，不要使用 `--allow-non-loopback`。

**README 同步**：README.md / README.zh-CN.md 已补充真实存在的用法——recovery/`reset` 运维命令、Wake 队列手动入口、CEO bootstrap 身份对账命令、SQLite 事务+租约的并发描述，以及已验收的 M3-01 安全壳与其无业务路由边界；未加入 M3-02/M3-04 能力。

**后续更新（2026-11-29）**：M2-07 六字段矩阵与映射修订见 `doc/M2_07_FAULT_MATRIX.md` 与 §12.62；原映射以新文档为准。

### 12.19 M3-04 Command API、持久调度闸门与 CLI 对等实现记录（2026-11-10，本地自动化验证）

**登记口径**：M3-04 登记为**实现完成并经自动化测试验证**。本节只声称离线 pytest 证据；真实浏览器/E2E、GitHub Actions 在本工作树均未运行，状态为**未验证**；Web UI 属 M3-05。

**实现范围**：

1. **Schema v15**（`teamcraft/storage.py`）：`tasks.paused`、`tasks.execution_policy_json`、`scheduler_controls` 表；升级阶梯追加 v15。同时收紧升级门禁：新增 `_COLUMNS_BY_VERSION` 单一来源，`user_version` 落后但后续步骤的附加列已存在时按既有" stray table 拒绝"同款语义拒绝升级（`later-step columns already present`），并新增回归 `test_upgrade_refuses_preexisting_v15_columns_under_older_claim`。
2. **域级 gate（单一执行点，`teamcraft/domain.py`）**：`ready_queue` 排除 paused 任务；`create_attempt` 以 `TASK_PAUSED` 硬拒；`pause_task`/`resume_task` CAS bump version（使绑定旧证据的 PENDING command 经 sweep 自动过期）并发 `task.paused`/`task.resumed` 事件；resume 依据依赖事实重导出 pending/ready，不复活过期 READY；`set_execution_policy` 以封闭键集（delivery/router/verifier/timeout_seconds/max_attempts）与取值范围校验持久化 `execution_policy_json`，`max_attempts` 镜像到 dispatcher 实际执行的列，发 `task.policy_updated`。
3. **调度控制面（`teamcraft/scheduler.py`）**：`pause_schedule`/`resume_schedule` 在一个事务内写 Command（`scheduler.pause/resume`，confirmed）+ 控制行 + `scheduler.paused/resumed` 事件；`_plan_snapshot` 每轮读取控制行，paused 时以显式 `scheduler_paused` 推迟全部 READY 任务（可观测、非静默）；全程不触碰 `leader_lease`；`Scheduler.tick` 顺序为 stale-command sweep → wake ingest → dispatch。
4. **手动 CEO Wake（`teamcraft/wake.py`）**：`request_ceo_attention` 只记录一条带 24h TTL 的 `ceo.wake_request` Command 与一条 `ceo.wake_requested` 事件；该事件不在忽略名单，下一次 fenced tick 将其折叠为普通 Wake candidate（同 dedupe/window 规则），API 本身绝不 admit/发 Prompt；未消费的请求由 sweep 以 `TTL_EXPIRED` 落终态。
5. **API 路由（`teamcraft/api/command.py`，挂载于同一 `create_app`，无旁路）**：
   - **Applied 档（200，`execution:"applied"`）**：任务 create/edit、依赖增删、pause/resume、无占用 Attempt 的 cancel、policy、scheduler pause/resume、retry、Approval——Command 与转换同事务 confirmed。
   - **Recorded 档（202）**：占用 Attempt 的 cancel、wait/reconcile、`ceo.wake_request`——仅持久化，由 fenced runtime 消费。
   - **Fencing 参与**：retry/approval 档经 `leader.acquire_or_renew` 取自身短租约（holder `teamcraft-api`，10s，用完即释放）；live 他方持有 → 409 `LEADER_BUSY`（details 含 scope/holder/epoch/expires_at），stale → 409 `LEADER_STALE`，均零写入；绝不窃取 live lease。
   - **幂等**：所有写要求 `Idempotency-Key`；同 key 同内容重放（`replayed:true`、同 command id、无副作用）；不同内容 409（reason_code CONFLICT/IDEMPOTENCY_KEY_REUSED，按 Core 语义）。
   - **统一错误**：`{code,message,details,request_id}` 覆盖认证/校验/404/版本冲突/环路径/租约竞争/503；响应经脱敏。
6. **CLI 对等（`.agents/skills/teamcraft/scripts/teamctl.py`）**：新增 `create-task`、`edit-task`、`set-priority`、`add-dependency`、`remove-dependency`、`task-pause`、`task-resume`、`task-policy`、`scheduler-pause`、`scheduler-resume`、`wake-request`（多数含 `task-*`/`dependency-*`/`ceo-*` 别名），逐一路由到与 API 相同的 Core 转换（`domain.create_task/update_task/pause_task/resume_task/set_execution_policy/add_dependency/remove_dependency`、`scheduler.pause_schedule/resume_schedule`、`wake.request_ceo_attention`），同一 Command kind、同一事务、同一幂等/版本/拒绝语义，错误输出带 Core `reason_code`；`--delivery` argparse choices 与 `DELIVERY_MODES` 封闭集一致；创建时 `--depends-on` 与 API 一样原子落边。
7. **事件项目可追溯性（tester EV-LINK-PROJ 修复）**：证据键契约扩展封闭集允许 `project_id`（`commands._EVIDENCE_ALLOWED_KEYS` + 非空字符串校验）；`commands._associate` 优先采用显式项目戳、回退 Task 解析；`api create_task`、`scheduler._set_paused`、`wake.request_ceo_attention` 与 `ceo.wake` 派工 Command 均落 `project_id` 戳，使 `command.submitted/claimed/confirmed/expired` 不再出现 NULL-project 孤儿，项目事件查询返回完整审计链。

**tester 首轮验收缺陷与整改（2026-11-10）**：tester 对本树验收报出两项阻塞——PARITY-CLI-SURFACE（CLI 缺 create/edit/依赖/优先级/手动 Wake 对等命令）与 EV-LINK-PROJ（16 条 command 事件中 10 条 project_id 为 NULL，项目查询只见 15）。整改见上文第 6、7 条，并新增回归：API 侧 `EventProjectTraceabilityTests`（31+ 条 command 事件全量比对项目查询、零 NULL），CLI 侧 create/edit/priority/依赖/别名/链式版本/自环拒绝/Wake 排队重放与 CLI 全量 command 事件项目追溯断言。

**自动化证据（2026-11-10 最终复跑，macOS arm64，本机）**：`tests/test_api_m304.py` **67 tests OK**（守卫继承、幂等重放/冲突、版本 CAS、依赖 DAG 与环路径、pause/resume/cancel/retry/policy/approval 语义、真实 `Scheduler.tick` 下的 dispatch gate（`scheduler_paused` defer/恢复后放行）、Wake 折叠与 TTL、leader 竞争零写入、外部效应全炸弹探针、CLI/API 同源）；`tests/test_teamctl.py` **18 tests OK**（CLI 与 Core 同一事实面：create/edit/priority/依赖增删/自环拒绝/Wake 排队重放/applied/replay/拒绝无残留/policy 镜像/调度闸门 lease-free/交叉面单一真源/CLI command 事件零孤儿；另有解析器健壮性 6 项：build_parser 构造、进程内与真实子进程 `--help` 退出码 0、全部新子命令与别名解析并路由到正确 handler、--delivery choices 跟随规范 `DELIVERY_MODES`（旧包回退封闭集合）、stale-core 能力守卫输出 reinstall 提示而非 AttributeError——直接脚本调用的 `_bootstrap_core` 在 `teamcraft` 未安装时回落到 gitignore 的 `scripts/core` 离线包，该包为 installer 生成的快照，不手工双源；旧包下 `--help` 照常可用，v15 命令给出 `bash scripts/install.sh`/`pip install -e .` 提示）；core 全量 `python3 -m pytest tests/ -q` **638 passed、115 subtests passed、退出码 0**；Skill 套件 **89 OK**。环境注记：本工作树更早一次运行中 `tests/test_api_m303.py` 的 uvicorn 测试因沙箱 socket 限制无法绑定 `127.0.0.1:0`（`[Errno 1] Operation not permitted`）；2026-11-10 复跑未改动即全部通过，记录为环境限制而非代码缺陷。

**明确未声称/延期**：delivery/router 策略的**执行**语义（路由、ship、worktree、PR）属 M4，本节仅持久化与校验配置；占用 Attempt 的取消由带 fencing 的 runtime executor 执行，API/CLI 只落持久意图；Approval 的自动领取方（API 自取短租约）已按上述边界实现，但真实 runtime 共存下的长时竞争行为待 M3-06 联调；Web 页面属 M3-05；真实浏览器/E2E 与 GitHub Actions 未运行，均**未验证**。**GitHub Actions 未在本工作树运行，本节不声称远端 CI 已通过。**

**README 同步**：README.md / README.zh-CN.md 已新增 M3-04 Command API 与 CLI 对等的真实用法与边界（含 638 测试计数与环境注记），并将"尚无业务路由"的过期表述更正为 M3-02/M3-03/M3-04 现状。

### 12.20 M3-05 最小 Web 控制台实现记录（2026-11-10，本地自动化验证）

**登记口径**：M3-05 登记为**实现完成并经自动化测试与本机 loopback HTTP 冒烟验证**。本节只声称离线 pytest/unittest 与本机 HTTP 冒烟证据；真实浏览器渲染/点击 E2E、跨浏览器 `sessionStorage` 行为、GitHub Actions 在本工作树均未运行，状态为**未验证**（真实浏览器 E2E 属 M3-06）。

**实现范围**：

1. **零依赖控制台壳**（`teamcraft/api/web/`：`index.html`、`app.js`、`style.css`，无框架、无 CDN、无构建步骤）：由既有受限静态路由 `GET /static/{path}` 提供，入口 `http://127.0.0.1:8765/static/index.html`。壳本身公开（公开前缀 `/static/`，无秘密、无状态变更）、不含任何数据；页面上每一个值都来自认证的 `/api/v1` 响应。`serve.py` 默认将 `static_root` 指向该目录（`--static-root` 覆盖、`--no-web-ui` 关闭），`app.py` 记录该接线；不新增任何路由、旁路或守卫变更。
2. **真实数据面板**（仅使用 M3-02/M3-03/M3-04 既有路由，无任何演示/占位行）：Overview（`/projects/{id}/snapshot` + `/scheduler/state`：Task/Attempt/Session/Wake 状态计数、durable `event_seq`、Wake 游标、CEO 初始化状态、调度闸门）；Tasks（过滤/分页列表、详情分层 Task→Attempts→Brief/投递/sessions/WorkerReports、验证/审批/恢复记录、create/edit/priority、依赖增删与环路径展示、执行策略表单（delivery 为封闭下拉，仅提供 report_only/local_only/direct_pr/ship））；Agents/Members（与 `teamctl status` 同一事实面）；CEO（初始化记录含 protocol version/hash、`receipt_source`、identity 布尔值与各 Harness 可用性 + 手动请求 CEO 处理）；Events（SSE 实时尾随 + REST 补拉）；Wakes（生命周期分离，`unknown`/`blocked` 标注为故障，含游标与恢复记录）；Approvals/Verifications（决策表单 + digest 锚定 artifact 预览与配置版本）。
3. **写入语义与守卫继承**：写请求携带 `Authorization: Bearer`、`X-CSRF-Token`、`Idempotency-Key`（按 method+path+body 确定性派生，误触发的相同重复提交在服务端被重放为同一 Command 而非第二次写入）与 Task `expected_version`；未认证写沿用 Origin/CSRF 拒绝。409 `VERSION_CONFLICT` 呈现为"视图过期（expected/found），未写入，先重载再重试"；`LEADER_BUSY`/`DEPENDENCY_CYCLE`（含 `cycle` 路径）等 reason_code 均有解释文案。手动 CEO 请求仅排队 `ceo.wake_request`（页面物理上无 Prompt/dispatch 路径，静态扫描钉住路径字面量不含 prompt/dispatch/admit/_probe）。
4. **运行中不可变字段显式化**：identity 字段（id、project、kind、acceptance、ownership、`max_attempts`）标注"创建后无 API 修改路径"；任务处于 running/verifying/ready_to_merge 时展示关键编辑警告（title/description/priority/risk 会 bump version 并使绑定旧证据的 PENDING commands 过期）；依赖编辑仅在 pending/ready/blocked 开放（与 Core `DEPENDENCY_EDITABLE_STATUSES` 一致，按钮禁用并说明）。
5. **状态诚实与净化渲染**：loading/空/offline（横幅明示服务端工作继续、关闭浏览器不暂停任何任务）/503 存储不可用/401/403/409/429 与截断（`*_truncated`、`payload_truncated` 徽章 + REST 恢复提示）与 null 用量（"unknown"，绝不显示为零，FR-018）都是可辨状态；所有服务端文本仅经 `textContent`/`value` 进入 DOM，脚本不含 HTML 解析或动态代码汇（测试以字面量扫描钉住）、无外部资源、token 只存 `sessionStorage`（Forget 仅清本地，不影响服务端）。
6. **SSE 客户端**：以 `fetch` + 手动帧解析实现（EventSource 无法携带 Authorization 头），`after`/`Last-Event-ID` 游标续传、客户端按 durable seq 去重、`snapshot_required` 显式回快照重同步、游标超前（服务重启 seq 复位）时重置后再连、连接到期自动续连；页脚明示断线/关页不影响服务端。

**自动化证据（2026-11-10，macOS arm64，本机）**：`tests/test_web_m305.py` **35 tests OK**（资产存在与安全扫描：无 HTML 解析/动态代码汇、无内联脚本/handler、无外部 URL、无 localStorage/cookie/URL token；策略表单 delivery 钉住封闭集 report_only/local_only/direct_pr/ship——钉住值与运行时 `domain.DELIVERY_MODES` 比对，另钉 `pyproject.toml` 的 `package-data` 声明；serve 接线：默认静态根=内置目录、`--static-root` 覆盖、`--no-web-ui` 关闭后 404；受限 `/static` 语义：公开壳、穿越/隐藏文件拒绝、目录不可浏览；空/不可用/未认证诚实状态；以控制台请求形态跑通真实流程：create→同 key 重放（`X-Idempotent-Replay`）→同 key 异内容 409→stale 版本 409 VERSION_CONFLICT→priority/标题编辑 bump、依赖查询/添加/环路径/移除、policy 持久化与 `max_attempts` 镜像、封闭集外伪造自由文本 delivery 被 422 拒绝且零残留（version 不变、无存活 command 行，作为 UI 封闭下拉的服务端兜底）、task pause/resume、scheduler pause/resume 且 `leader_lease` 零行、CEO 请求仅 queued（wakes/attempts/prompt_deliveries 零行 + `ceo.wake_requested` 事件）、恶意 HTML/脚本文本以 JSON 原样往返、存储超长文本的 `description_truncated`、事件按 durable seq 分页、真实 uvicorn SSE 尾随 id 与 REST seq 一致且严格递增、token 不出现在任何响应体、客户端消失后持久 command 仍可读）。全量 `python3 -m pytest tests/ -q` **673 passed、115 subtests passed、退出码 0**（在此前 638 基线上新增本文件 35 项；`unittest discover -s tests` 当日两次运行亦 673 OK）。本机 loopback HTTP 冒烟：真实 `python3 -m teamcraft.api` 进程上 `/static/index.html` 返回 200 `text/html`、公开健康 `alive`、bearer 查询返回真实项目行、未认证 401、Origin+CSRF+Idempotency-Key 写经 Command 面 applied（返回 confirmed command id）。环境注记：`tests/test_api_m303.py::M303GapFallback::test_live_gap_detected_after_backfill`（SSE 缺口检测时序）存在既有的全量运行负载敏感性——2026-11-10 四次全量 pytest 中失败 2 次，而单独运行 3/3、整文件与其余全量运行均通过，`unittest discover` 两次均 OK；记录为既有 flaky 时序限制，该文件超出 M3-05 打包修复所有权、未做任何改动。

**打包缺口关闭与随包资产证据（2026-11-10，本机、离线，本次整改）**：CEO 复核指出的 wheel/sdist 缺资产问题已关闭——`pyproject.toml` 新增 `[tool.setuptools.package-data]`（`teamcraft = ["api/web/index.html", "api/web/app.js", "api/web/style.css"]`）。用本机 `setuptools.build_meta`（setuptools 78.1.0）不联网构建并检视两类归档：`teamcraft-0.2.0.dev0-py3-none-any.whl`（SHA-256 `4256c31ccf6ea3f7fc0a3e6451f873f0df09b02bcc9308ff993a0706bd630e7f`，共 46 文件）在 `teamcraft/api/web/` 下包含全部三个资产（index.html 2595B、app.js 73555B、style.css 5423B）且 RECORD 记录各自哈希；`teamcraft-0.2.0.dev0.tar.gz`（SHA-256 `cdf44c5c722a55b9547e617d0930a83b8c89fe9e1d9484a5976a4f5f33dc5676`）在 `teamcraft-0.2.0.dev0/teamcraft/api/web/` 下同样包含三个资产并列入 SOURCES.txt；该 sdist 回灌构建出的 wheel（SHA-256 `0f4f36ffa82e3908642f02349f1235ba8c0bb404d94b76c2117b97e79d8bd62c`）仍含全部三个资产。将 wheel 在仓库外解包（模拟常规安装，非 editable）后，默认 `serve.WEB_ROOT` 解析到随包目录 `site-packages 解包根/teamcraft/api/web`（is_dir=True，恰含三个资产），`make_server` 默认接线的 `static_root` 与之相等，`/static/index.html|app.js|style.css` 全部返回 200（text/html、text/javascript、text/css），`/api/v1/projects` 未认证仍为 401。`tests/test_web_m305.py` 新增 `package-data` 声明断言与 delivery 封闭集断言，防止两处静默回退。

**明确未声称/延期**：真实浏览器渲染、点击流与跨浏览器行为（`sessionStorage` 持久性、SSE `fetch` 流式兼容性）未做 E2E 验证，属 M3-06；Approval 决策 UI 的可交互路径依赖运行时存在 Verification 行，本节仅覆盖空态与既有 M3-04 的决策语义，真实 runtime 共存竞争同 12.19 延期口径；"关闭浏览器任务继续"在本节以"客户端从不持有执行权威 + 持久意图在客户端消失后可读"作为可自动化代理证据，浏览器实机断连属 M3-06；为静态壳增设 CSP 响应头需改 `teamcraft/api/static.py`（非本里程碑所有权），当前以"脚本零 HTML 注入汇 + API 恒为 JSON"作为缓解。**GitHub Actions 未在本工作树运行，本节不声称远端 CI 已通过。**（原先登记的 "`pyproject.toml` 尚无 `[tool.setuptools.package-data]`、wheel 需补配置" 后续小项已于同日关闭，wheel/sdist 与安装态 WEB_ROOT 证据见上节，不再列为限制。）

**README 同步**：README.md / README.zh-CN.md 已新增 M3-05 Web 控制台入口（`http://127.0.0.1:8765/static/index.html`）、token 上手流程（`--print-token` → 页面粘贴，仅存 `sessionStorage`）、面板与写入语义清单、已验证/未验证分栏，并将"尚无 Web UI（M3-05）"的过期表述更正为现状。打包整改后的同步：两份 README 已移除 wheel 排除 caveat，改记 `[tool.setuptools.package-data]` 声明与 wheel/sdist 归档检视、sdist 回灌、安装态 `WEB_ROOT` 解析的资产证据（含 SHA-256），策略表单条目改述为 delivery 封闭下拉，测试计数更新为 35 定向 / 673 全量，并记录 M3-03 既有 flake 的环境限制。

### 12.21 M3-06 Chromium 浏览器 E2E 实现记录（2026-11-11，本机自动化验证）

**登记口径**：M3-06 登记为**实现完成并经本机可重复的 Chromium E2E 验证**。工具前置调查：本机装有 Google Chrome 157.0.8103.50，但 Playwright、Selenium、chromedriver 均不存在；任务明令禁止下载/安装，故未安装任何包或浏览器——套件改以**纯标准库实现的 Chrome DevTools Protocol 客户端**（`socket` + SHA-1 握手 + 帧掩码，`--headless=new --remote-debugging-port`）直接驱动本机 Chrome；找不到 Chromium 二进制时整套件以显式理由 skip（`TEAMCRAFT_E2E_CHROME` 可覆盖路径），**skip 不计为证据**。本节只声称：真实无头 Chromium + Fake Herdr + 隔离临时 DB/项目根的 E2E 证据；真实 Herdr 投递/重启恢复/身份漂移、可信宿主回执、GitHub Actions、非 Chromium 引擎（Safari/Firefox）全部**未验证**，Fake 证据一律不冒充真实 Harness E2E。

**实现范围（`tests/test_web_m306.py`，20 项测试 / 11 个测试类，约 2600 行）**：

1. **隔离与真实接线**：每个测试独立临时项目根（`fresh_start.initialize_project_root`）+ 独立 SQLite + 独立 session token（`<root>/.teamcraft/api/session-token`）；后端是真实子进程 `python3 -B -m teamcraft.api --project-root <tmp> --port <探测端口>`；共享一个 Chrome，每测试新标签页 + `/json/activate`；点击为真实 `Input.dispatchMouseEvent`，先 `scrollIntoView` 重测坐标并经 `elementFromPoint` 命中检测后单次按下；断言同时读页面文本与 SQLite 持久事实。FakeHerdrRuntime 复用真实 Core 原语（wake/scheduler/verification/leader lease，短 lease 与 API 面一致），且 transcript 钉住"从未接触真实 Herdr 主机"。
2. **矩阵覆盖**：① Chromium 预检（真实浏览器渲染真实控制台壳与守卫）；② 认证态与服务缺席（Forget 清本地、真实离线 = unreachable 徽章 + "API unreachable"横幅 + 不伪造概览，Refresh 恢复后项目重载）；③ report-only/scout 全流程（浏览器创建→Fake worker 上报→verifier 通过→Accept；同 key 重复提交与双击不双写；`report_only` 策略与 ship 等 M4 文案）；④ 任务管理（DAG 环拒绝在状态框命名闭环路径且零持久化、stale 版本 409 命名冲突零写入、调度器/任务暂停恢复徽章）；⑤ 普通 ship 等待 M4（verification 被 `M4_EVIDENCE_REQUIRED` 拒绝、verifications/approvals 零行、任务行绝不显示 done）；⑥ SSE（实时尾随、断开→REST 补拉且游标推进、游标超前触发 snapshot_required 重同步、三条并发流客户端去重：每个 durable seq 恰好一次——一次任务写入≈3 个持久事件，断言全部游标/计数语义）；⑦ 后端重启（SSE 打开时杀进程、宕机期间 Fake 直写事件、同端口重启+重载页面后 DOM seq == REST seq == SQLite 顺序，command/wake/依赖计数跨重启不变）；⑧ 显式 queue/TTL（手动 CEO 请求仅排队 202，1s TTL 过期被扫描置 EXPIRED、永不执行且过期在页面可见）；⑨ Fake-Herdr CEO/Wake 生命周期实时渲染（协议 version/hash、`assumed_default` 回执如实标注、空闲 30s 合并窗 4 事件折叠为单 Wake、`ceo_working` 准入阻塞、wake 失败渲染）；⑩ 长/恶意 HTML 与浏览器断开持久性（`preview_truncated`/`*_truncated` 标记、`<img onerror>` 仅转义文本渲染且 `#main` 内 img 元素为零、关标签页后持久 intent 仍可读、写入经 Command Service 可追）。
3. **修复的六处真实控制台缺陷（`teamcraft/api/web/app.js`，均属 M3-05 既有缺陷、为 M3-06 通过所必需）**：`el()` 对非可迭代/标量 children 抛错（徽章/按钮表格整体渲染失败）；`recoveryTable()` 被引用但从未定义；迟到的异步视图提交覆盖新导航（引入 `renderSeq` 代际守卫，8 个会在 `await` 后提交内容的异步视图与 `loadProjects` 迟到提交均受检）；Events 视图自动连接未置 `state.streamActive`（读流循环即刻退出——除非手点 Connect，SSE 永远没有卡片）；REST 补拉不推进 `state.lastSeq`（随后的 SSE 重连会把补拉事件二次渲染）；`parseSse` 改为规范 field/value 切分并修复 `decisionForms(pending)` 数组嵌套（此前渲染 `[object HTMLDivElement]`、Accept 按钮缺失）。

**自动化证据（2026-11-11，macOS arm64，Python 3.13.14，Chrome 157.0.8103.50，修订 `68a77e5027d6cfdde5875b33348a435d464b506b` + 本次未提交工作树）**：`python3 -B -m py_compile tests/test_web_m306.py` 退出码 0；`node --check teamcraft/api/web/app.js` 退出码 0；`python3 -B -m pytest tests/test_web_m306.py -q` **连续两次全量通过（20 passed，41.47s / 41.19s，退出码均 0）**证明可重复；`python3 -B -m pytest tests/ -q`（含 E2E 全量）**693 passed、115 subtests passed、101.32s、退出码 0**。既有 flake 注记：`tests/test_api_m303.py::M303GapFallback::test_live_gap_detected_after_backfill` 在一次排除 E2E 的全量运行中再次偶发失败，单独运行两日累计 6/6 通过，维持第 12.20 节既有记录；该文件超出 M3-06 所有权未做任何改动，且 M3-06 唯一代码改动 `app.js` 是其从不加载的浏览器端 JS。

**明确未声称/延期**：真实 Herdr 时序（投递歧义、重启恢复、身份漂移、宿主回执）不在本套件内——Fake Herdr 走同一 Core 原语只证明 API/存储/渲染的一致性，不证明宿主行为；GitHub Actions 未在本工作树运行；Safari/Firefox 的 `fetch`-SSE 与 `sessionStorage` 行为未覆盖；错误对话框与真实网络断连（拔线级）以进程杀除与标签页关闭代理。M4（delivery/router 执行、commit 回执、Worktree Verifier）与 M5 各项不受本节影响。

**README 同步**：README.md / README.zh-CN.md 新增"浏览器 E2E（M3-06）"一节（方法、矩阵、命令与退出码、Fake≠真实边界），验证节计数更新为 693 全量 / 20 定向 / 连续两次绿色，当前边界条目改述"控制台已经真实无头 Chromium 演练（Fake Herdr），真实 Herdr 与 GitHub Actions 仍未验证"。OpenCode 角色档案（`.opencode/agents/herdr-developer.md`、`herdr-tester.md`）同步收紧：预授权仅限只读检视（pwd/ls/cat/head/tail/wc/grep/rg/git status|diff|log|show|rev-parse）、语法检查（node --check、python3 -B -m py_compile、python3 --version）、摘要（shasum -a 256）与项目测试命令（python3 -B -m pytest|unittest 系列）；`"*": ask`、`external_directory: deny`、webfetch/websearch/task deny 保留，tester `edit: ask` 保留；并显式 deny pip/pip3/npm/npx/curl/wget/git push|commit|checkout|reset/sudo/rm。

### 12.22 M4-04 Commit/Diff 证据与 local-only 接受实现记录（2026-11-14，本地自动化验证）

**登记口径**：M4-04 登记为**实现完成，并于 2026-11-14 通过独立 tester 验收**。该结论只接受本节所列本地证据，不声称 GitHub Actions 已运行。`report_only`/scout 继续沿用 M2 Verification Approval，不受本里程碑改变；`direct_pr` 仍由 M4-05 门禁，M4-04 不执行 push、merge、部署或 Worktree 删除。

**实现范围**：

1. **不可变证据链（`teamcraft/delivery.py`）**：沿用 schema v17 的 append-only `events`，以确定性 event id 保存每个 Attempt 唯一的 `delivery_commit_evidence`、`delivery_ship_evidence` 与每份 ship evidence 唯一的 `delivery_approval`，不增加 schema step；严格加载校验并重算 evidence digest。ship evidence 绑定 Task/Attempt/Brief、最终 WorkerReport、Worktree allocation/base、精确 Commit SHA 与 `tc/<task>/<attempt>` 分支、完整 base-to-Commit Diff digest/artifact，以及 M4-03 必需 verifier profile/config/PASS。完整二进制 Diff 上限为 8 MiB，超限会 fail closed，不以截断摘要冒充完整证据。
2. **先 Command、后本地 Git；可恢复且不重复提交**：`create_local_commit` 在任何 Git 副作用前持久化并领取 `delivery.local_commit` Command，再次核验登记的 Worktree identity 与 M4-01 完整 Ownership Diff Gate，之后才执行限定的本地 add/commit/plumbing。Commit 已产生而回执丢失时，`reconcile_commit_receipt` 只会依据登记 Worktree、Attempt/native Session、Event 与精确 Git 拓扑收养唯一已有 Commit；歧义、错误 parent、脏现场或无未决 Command 均拒绝，不创建替代 Commit。
3. **local-only 显式接受门禁**：Worker `execution_finished`、M4-03 verifier PASS、ship evidence 与人工 Approval 是四个独立事实。接受请求必须回显 evidence 绑定的精确 Commit SHA 和分支；Task/策略版本、verifier profile/config、Commit/分支、Diff、Worktree identity 或 cleanliness 任一漂移都会使旧 evidence/Approval 不再 current。只有 still-current 的 `accept` 才能经域级 `local_delivery_accepted` 门禁把 `local_only` ship 从 VERIFYING 原子转为 DONE；`reject` 留在 VERIFYING，修复需新有界 Attempt 与新证据。
4. **CLI/runtime adapter**：`.agents/skills/teamcraft/scripts/teamctl.py` 暴露 `commit-create`（别名 `delivery-commit`）、`commit-reconcile`（`delivery-commit-reconcile`）、`ship-evidence`（`delivery-ship-evidence`）、`delivery-status`、`delivery-diff`、`delivery-accept`（`accept-local-delivery`）与 `delivery-reject`（`reject-local-delivery`）；全部落到 `teamcraft/runtime_adapter.py` 的同一 Core 原语，不另造状态面。
5. **认证 API**：写面为 `POST /api/v1/attempts/{attempt_id}/delivery/commit`、`POST /api/v1/attempts/{attempt_id}/delivery/ship-evidence`、`POST /api/v1/commands/{command_id}/delivery/reconcile`、`POST /api/v1/ship-evidence/{ship_evidence_id}/approval`；读面为 `GET /api/v1/tasks/{task_id}/delivery`、`GET /api/v1/attempts/{attempt_id}/delivery`、`GET /api/v1/ship-evidence/{ship_evidence_id}` 与 `GET /api/v1/ship-evidence/{ship_evidence_id}/diff`。写请求继续受 bearer、Origin/CSRF、`Idempotency-Key`、expected Task version 与短 Leader lease 约束；模型只接受 opaque id、版本/摘要回显和有界审计文本，不接受客户端 Git argv、路径或 shell 片段。report-only/scout 的既有决策入口仍为 `/api/v1/verifications/{verification_id}/approvals`。

**自动化与独立验收证据（2026-11-14，macOS 本机）**：CEO 运行 `python3 -B -m pytest tests -q -p no:cacheprovider`，结果为 **905 passed、131 subtests passed、退出码 0**。独立 tester 分层复核取得：M4-04 定向 **86 tests + 6 subtests**；M4-01/M4-02/M4-03 回归 **119 tests + 10 subtests**；M2-06 **11 tests**；相邻回归 **424 tests + 95 subtests**。初次审查的一项非阻塞 finding 指出 `reconcile_member_commit` 的 member-scope 验证必须发生在 Core reconcile effect 之前；修复将 scope guard 前置。修复后的独立复验为 adapter/CLI 定向 **25/25 passed**、`-k reconcile` **2/2 passed**，并用直接 probe 覆盖 foreign Attempt/Task/project binding、畸形/list/缺失 evidence key、错误 Command kind和只读成员，所有拒绝路径均证明 `core_called=False`。tester 最终结论为 **PASS、零阻塞**。905 项全量与 tester 的较宽矩阵发生在最后这项窄 scope-guard 补丁之前，故不冒充补丁后的全量复跑；补丁后证据仅为上述 25、2 与直接 probe。SSE/Web 用例需绑定并访问 `127.0.0.1`，网络受限沙箱的端口绑定失败属于执行环境限制。**本工作树未运行 GitHub Actions。**

**明确未声称/延期**：M4-04 不建立或更新 PR，不 push/fetch/pull/merge/rebase，不清理 Worktree，不绕过受保护分支，也不实现 M6-02 丰富 Diff UI；GitHub PR Adapter 属 M4-05，集成冲突与安全清理属 M4-06。独立验收已完成，但 GitHub Actions 状态仍为未验证。

**README 同步**：README.md / README.zh-CN.md 已新增 local-only Commit/Diff CLI 流程、API 路径、对账与漂移失效语义、report-only/direct-PR/no-push 边界，并区分登记补丁前全量/分层回归与 scope-guard 修复后的独立定向复验。

### 12.23 M4-05 GitHub PR Adapter 实现与独立验收记录（2026-11-15）

**登记口径**：M4-05 的 Core adapter、持久证据链、域状态门禁、认证 API、runtime adapter、`teamctl` 命令与离线 bundle 同步验证已经实现；83 项定向测试与最终 988/988 全量均通过，独立 tester 复核后给出 PASS 建议，因此 M4-05 登记为**实现完成并通过独立验收**。tester 较早的一轮全量在既有 M4-04 API verifier 测试夹具中出现一次负载诱发的 timeout；仅把测试夹具 timeout 从 10 秒放宽到 30 秒后，该文件连续两次 27/27 通过，最终仓库全量亦通过，且未修改生产代码。本节不声称真实 GitHub 或 GitHub Actions 结果。

**已实现范围**：

1. **显式配置与零写入探测**：`delivery=direct_pr` 只有在 Task 同时持久化封闭的 `direct_pr {repo, base, merge_method}` 子策略后才可执行；repo 必须是 `owner/name`，base 为安全分支名，merge method 限 `merge|squash|rebase`。`teamcraft/github_adapter.py` 只允许 `gh auth` 与受限的 `gh pr list/create/view/merge` argv，以 `shell=False`、硬超时和可注入 runner 执行；`gh` 缺失或未认证会在 Command/Event 写入前返回 blocked，零持久残留。
2. **幂等 PR 创建/收养/同步**：`prepare_direct_pr` 先复核登记 Worktree、M4-04 Commit evidence、当前 PASS verifier、Task/Attempt/Brief/最终 WorkerReport 与 Leader lease，再持久化 `delivery.pr_prepare` Command；副作用仅允许把登记的 `tc/<task>/<attempt>` 分支 push 到 origin，绝不 force-push 外来 remote head，并拒绝 `main`/`master` 等受保护 head。创建前按精确 head→base 查找现有 open PR；同 key 重放、PR 已存在或创建回执丢失均收敛到唯一 PR/evidence，不重复开单。`sync_direct_pr` 只刷新同一 PR 的 live facts。
3. **READY_TO_MERGE 证据门禁**：append-only `delivery_pr_evidence` 绑定 repo/PR number/URL、head branch/SHA、base ref/SHA、mergeability/check rollup 与 digest，以及 policy、Commit、Worktree、Task/Attempt/Brief/WorkerReport 和 Command。只有 live PR open、MERGEABLE 且所有 check conclusion 属 `SUCCESS|NEUTRAL|SKIPPED`，域级 `direct_pr_ready` 才允许 VERIFYING→READY_TO_MERGE；prepare/sync 不会把 Task 直接置为 DONE。
4. **人工 Approval 与 fenced merge**：`approve_direct_pr_merge` 的决定绑定精确 PR evidence digest、PR number、head SHA、base/intended base、check digest、policy 与 Task version；`merge_direct_pr` 必须在当前 fenced Leader 下再次探测认证、复核 live head/base/check/mergeability 与 still-current Approval，之后才运行配置的 merge method。head/base/check/policy/Task/Commit 漂移、较新的 PR observation、错误 intended base 或失效 lease 均 fail closed。只有 merge 后回读确认同一 PR 已进入 MERGED 且 base 等于 intended base，`delivery_pr_merge_evidence` 才可驱动 READY_TO_MERGE→DONE。
5. **歧义恢复与范围边界**：`reconcile_pr_receipt` 与 `reconcile_pr_merge` 只按已持久 Command、Git/PR live facts和精确绑定收养已发生的唯一结果；不明结果不会盲目重试外部副作用。M4-05 不部署、不删除 Worktree、不解决 base 冲突，也不实现 M4-06 清理。
6. **认证 API 接线**：prepare/adopt、sync、Approval、merge 与 reconcile 写面依次为 `POST /api/v1/attempts/{attempt_id}/delivery/pr`、`POST /api/v1/tasks/{task_id}/delivery/pr/sync`、`POST /api/v1/pr-evidence/{pr_evidence_id}/approval`、`POST /api/v1/pr-evidence/{pr_evidence_id}/merge` 与 `POST /api/v1/commands/{command_id}/delivery/pr/reconcile`。既有 Task/Attempt delivery 读视图扩展为返回 PR evidence、Approval、merge evidence 与 freshness，且不暴露本地 Worktree 路径。写面继承 bearer、Origin/CSRF、`Idempotency-Key`、有界 payload 与短 Leader lease。
7. **runtime/CLI 接线**：`teamcraft/runtime_adapter.py` 以 member scope 暴露 prepare、sync、status、Approval、merge 与 effect reconcile；`.agents/skills/teamcraft/scripts/teamctl.py` 的对应命令为 `pr-prepare`、`pr-sync`、`pr-status`（可用 `--offline` 关闭 live GitHub 复核）、`pr-approval`、`pr-merge` 与 `pr-reconcile`。有副作用的命令取得项目 Leader lease 后调用同一 Core 原语，参数只接受 member/evidence/Command id、幂等键和有界审批文本，不接受 Git/`gh` argv。

**自动化与独立验收证据（2026-11-15，macOS 本机）**：`python3 -m unittest discover -s tests -p 'test_*_m405.py'` 最终结果为 **83 tests、退出码 0**：Core adapter/domain/delivery **67**，API **7**，runtime adapter **4**，teamctl CLI **4**，离线 bundle **1**。覆盖 adapter argv allowlist/解析、域 transition/fail-closed gate、真实本地 Git + bare origin + Fake GitHub 的 create/adopt/retry/sync/approval/drift/merge/reconcile、API/CLI 参数与 scope 转换，以及安装器生成离线 Core 后逐字节/导入一致性。此前 `delivery_pr_evidence.branch` 未写入导致 20 个 delivery 用例报错，修复 payload 字段后同一模式全部通过；adapter 另收紧为仅允许 `gh auth status` 与 `gh pr list|create|view|merge`。独立 `tester_m405_accept` 复核 M4-05 实现、边界与定向矩阵后给出 **PASS 建议**。其较早的一轮完整仓库运行仅在既有 `tests/test_api_m404.py` verifier fixture 中出现一次负载诱发 timeout，并非 M4-05 失败；测试专用 timeout 从 10 秒放宽到 30 秒后，该文件独立连续两次 **27/27 tests、退出码 0**，未修改生产代码。CEO 随后运行完整仓库套件，最终结果为 **988/988 tests、退出码 0**。真实 GitHub 与 GitHub Actions 当前均未运行。

**README 同步**：README.md / README.zh-CN.md 已新增 direct-PR 显式策略、零写入 probe、唯一 PR 收敛、READY_TO_MERGE、人工 Approval、漂移失效、intended-base DONE 门禁和受保护分支边界，并登记五个认证 API 写路由、六个 `teamctl` 命令、83 项定向测试、最终 988/988 全量与独立 tester PASS 建议；同时保留真实 GitHub/GitHub Actions 未验证边界，并说明 M4-04 测试夹具 10→30 秒的纯测试稳定化及其两次 27/27 复验。

### 12.24 旧版缺失 WorkerReport 的有界恢复路径（已验证）

早期在项目根目录执行的 ship Attempt 可能已是 `finished`，而 Task 停在
`VERIFYING`，但运行时没有最终 WorkerReport、Worktree/Commit/Diff、Verifier
或 Approval 证据。该历史状态不能补造成功报告，也不能绕过 M4 门禁直接
DONE。新增的 owner 操作为认证 Task Command `legacy_incomplete`（CLI：
`recovery-legacy-incomplete`）：在 expected-version、项目 Leader lease、最新
Attempt 身份和幂等键约束下，只有确认上述全部证据均不存在时，才写入
`recovery.legacy_missing_report` Command 与 append-only disposition Event，并将
Task 从 `VERIFYING` 转为 `NEEDS_HUMAN`；原 finished Attempt 保持不变。

随后仍须通过独立 `recovery-retry` 审批。Core 只认与当前 Task version、同一
Attempt 精确绑定的 disposition Event，并在审批时重新核对最终报告和所有 M4
证据仍不存在、Attempt 上限未耗尽且没有 occupying Attempt，之后才允许
`NEEDS_HUMAN → READY`。新 Attempt 仍由正常调度创建，依赖 DONE 门禁保持不变。
若还需调整执行策略，顺序必须是 disposition → 独立 retry approval → policy
update → fresh dispatch；policy 更新引起的 Task version bump 会按设计使旧恢复
证据失效。
任何已有报告/交付/验证/审批事实、绑定 Attempt 的未结算 Verification/Delivery
Command、非最新或非 finished Attempt、陈旧版本或
失效 Leader 均在事务内 fail closed，不留下部分 Command/Event。

**验证证据（2026-11-15）**：恢复契约定向套件 **10/10**、安装器离线 Core
bundle 套件 **1/1** 均通过；bundle 门禁逐字节核对 `domain.py`、`recovery.py`
等 canonical Core，并从隔离安装目录成功导入
`disposition_legacy_missing_report`。既有 Recovery、API 与 CLI 回归分别
**7/7**、**67/67**、**4/4** 通过，独立 tester 复核后给出 PASS。本节的通过
只确认有界恢复能力本身，不改变 M4-02/M4-05 的历史交付结论；两项旧 Task
仍须经 disposition、独立 retry approval、fresh Attempt 和正常 M4 证据门禁。

### 12.25 M5-01 Harness/Provider 能力注册与健康检查（更新于 2026-11-20）

新增 `teamcraft/providers.py`，以既有 append-only Event 流作为能力注册表和
Attempt 能力快照账本，不增加第二状态真源。Codex/OpenCode 探测只在临时
`HOME` 和 `XDG_CONFIG_HOME`/`XDG_DATA_HOME`/`XDG_CACHE_HOME`、固定最小 PATH
组成的隔离环境中执行 `--version`；输出有大小上限，诊断行不会被误记为版本。
探测同时记录 CEO Skill 与项目规则发现，但不会读取用户配置、日志、缓存、代理
或凭证。Claude 明确返回 `unsupported/adapter_pending`。oMLX 探测只允许不含
用户信息、query 或 fragment 的 loopback HTTP `/v1/models`，并显式禁用环境代理；
它只检查服务连通性和模型目录，不发起推理请求。断连、HTTP 错误和非法响应均为
非 healthy。因此版本探测 healthy 或模型目录可读均不构成 live inference 证据。

每个快照包含版本、模型目录、发现和事件/ack 能力、来源、探测时间、有效期与
稳定 reason code。`unknown`、`unhealthy`、`unsupported` 以及超过有效期的
`stale` 均不会投影为 healthy。持久化前递归拒绝 credential-shaped 字段或文本。
实际 Harness/Provider/Model 选择连同两个完整能力快照和 SHA-256 digest 以唯一
不可变事件绑定到 Attempt；绑定只接受已在同一 Project 持久注册、当前仍 healthy
且模型目录包含所选模型的快照，重复相同绑定幂等，不同绑定 fail closed。读取
Attempt 快照时会重新投影两个快照的当前 effective health，使其过期后明确显示
`stale/healthy:false`。M5-01 只提供显式绑定入口，不决定选择；确定性路由、风险
规则和覆盖审计属于 M5-02。
Query Service 与 `/api/v1/projects/{project_id}/capabilities` 暴露最新能力投影，
Attempt 详情同时返回其能力快照。

**当前版本本机观察（2026-11-20 11:00 UTC）**：Codex `0.170.0` 的版本探测为
`healthy/ok`；OpenCode `2.2.6` 的版本探测为 `healthy/ok`；oMLX loopback
`/v1/models` 返回 `healthy/ok`，模型目录含 2 个模型。Claude 仍为
`unsupported/adapter_pending`。这些结果只证明上述有界探测在该时刻的返回值；
本节未执行任何模型推理请求，不能据此声称 oMLX 或任何 provider 的 live
inference 可用。

**定向自动化验证**：`tests/test_providers_m501.py` 覆盖隔离的最小子进程环境、
诊断行过滤与输出上限、进程失败分类、版本和规则发现、Claude pending、oMLX
模型发现和断连、环境代理禁用、非 loopback/含凭证 URL 拒绝、unknown/stale 非
healthy、未注册/unsupported/unhealthy 绑定拒绝、注册与 Attempt 绑定幂等/不可变、
Query 投影和密钥形状拒绝；通过项目 test extra 运行时，真实 FastAPI 路由投影也会
执行。本工作树运行以下命令取得 **9/9 passed（≈0.5s，0.435–0.555s）**。
可复现命令采用 `python3 -B -m unittest discover -s tests -p
test_providers_m501.py`，避免第三方同名 `tests` package 遮蔽本项目模块。
安装器离线 bundle 与相邻 API 回归由独立验收补跑后再关闭 Task。本节不声称已
验证 live inference 或 GitHub Actions。

### 12.26 M5-02 确定性 Router 实现记录（2026-11-18）

新增 `teamcraft/router.py` 作为无 I/O 的纯决策层。调用方必须提供显式、带时区
的 `now`、M5-01 `CapabilitySnapshot` 候选、任务风险/标签、能力要求和策略；
Router 不探测服务、不读取环境或凭证、不写数据库，也不调用模型。候选先按
Harness/Provider 当前 effective health 与模型目录过滤，再按显式能力要求和风险
保证等级过滤。`unknown`、`unhealthy`、`unsupported`、`stale`、模型缺失、能力
未知或不足都不能进入排序。

普通任务按 local-first、相对 cost rank、保证等级和规范候选 ID 的稳定顺序选择；
关闭 local-first 时才把 cost rank 提到普通任务的首要偏好。`auth`、`secrets`、
`keys`、`deploy`、`deployment` 等标签自动提升为 high risk；high/critical 任务先
按保证等级降序，再考虑 locality 与 cost，因此不会仅因便宜选择较弱模型。
Router 不把未知价格当成 0：每个候选的相对 `cost_rank` 必须由调用方明确给出，
真实价格与用量来源仍属 M5-04。

人工覆盖包含目标 Harness/Provider/Model、actor 和 reason。覆盖目标仍须通过同一
健康、模型、能力和风险门禁；目标不存在或不合格时 fail closed，不静默回退到
另一候选。决策返回覆盖是否应用、稳定 reason code、effective risk、能力要求、
以规范 JSON 三元组编码的 considered 列表和 SHA-256 decision digest。JSON 三元组
保留 Harness/Provider/Model 的字段边界，含 `/` 的合法 M5-01 标识符不会相互碰撞。
actor/reason 有长度边界，
credential-shaped 文本在进入审计结果前被拒绝。

**本地实现验证**：`tests/test_router_m502.py` **12/12** 通过，覆盖候选输入排列的
选择与 digest 确定性、local-first 开关、普通任务价格偏好、高风险强模型优先、
认证/密钥/部署标签升级、能力不满足、unknown/unhealthy/stale/模型缺失拒绝、
人工覆盖的应用/审计/风险绕过拒绝、目标不存在、credential-shaped reason、
含 `/` 的不同选择保持唯一且覆盖匹配无歧义、重复候选和无时区 `now`。
`py_compile` 与 `git diff --check` 通过。M5-01 相邻回归
与独立 tester 验收由交付门禁补跑后再关闭 Task；本节不声称真实模型调用、全量
仓库回归或 GitHub Actions 已验证。


### 12.27 M5-03 验收与关闭记录（2026-11-21）

按用户决定，接受当前已验证范围并关闭本轮任务。定向测试 54/54、Wake 回归
11/11、调度回归 10/10 通过，`git diff --check` 通过。复核覆盖调度预留的
有界重试与云端审批／预算检查，以及 Wake CLI 的预算配置和紧急派发。

延期验证：

- 云端正向派发。当前无云端传输，实际 Token 用量未知时拒绝派发。
- 紧急 Wake 超预算。当前已记录持久化升级事件，后续补齐事件转
  `NEEDS_HUMAN` 或人工通知的端到端验证。

本轮 M5-03 已按用户批准的范围完成。TeamCraft 任务 `ae8ca9d6-0b4d-4896-b45c-bee3b58f578b`
尚无正式 Attempt 或 `local_only` 交付证据，按用户指示使用取消状态关闭追踪项。


### 12.28 M5-04 用户验收记录（2026-11-21）

用户确认验收通过。独立复跑 90 项定向与回归测试全部通过，差异检查通过。
WorkerReport、Verifier 和调度预算已接入用量记录，CEO Wake 次数可从持久化账本查询，
缺失的 Token、费用和耗时保留为 NULL。逐次 Wake 写入用量账本留待后续。
本次记录用户验收决策，正式 local_only 交付证据另行记录。


### 12.29 M5-06 对照实验工具验收

提交 `470d5c3` 已推送主线。90 项测试和 8 个子测试通过。用户接受工具范围并关闭追踪项。当前条件不足，纯云端与混合模式的真实对照实验延期，未记录实际收益。

**后续更新（2026-11-28）**：本地试点已完成并登记于 §12.56；云端对照仍 PENDING。

**后续更新（2026-11-29，见 §12.63）**：harness 已新增 `cloud`/`hybrid` 两条臂并完成**模型级**云端对照（cloud 8/8、hybrid 6/8、totals local 6/cloud 10、$0.002832），登记于 §12.63；该云端调用经**本地 OpenCode CLI provider**，**不是 TeamCraft cloud transport**，且与 §12.56 本地两臂**不可直接比较**。本节原文的"当前条件不足、未记录实际收益"结论在其时点成立、保留不改：**仍不作任何收益宣称**，经 TeamCraft transport 的正式云端对照仍 PENDING。


### 12.30 M6-01 只读 DAG 验收

验收通过。26 项 DAG 定向测试与 20 项相邻回归通过，JavaScript 语法检查通过。实际 Chromium 验证了登录后打开 DAG 页面、显示两个任务与一条未满足的依赖边，并且无页面错误。采用现有前端的原生 SVG 实现只读图，React Flow 未引入。


### 12.31 M6-03 脱敏诊断包验收

本地 Python 调用方可用 `diagnostics.build_preview(conn)` 检查 `preview.manifest`，再用
`diagnostics.export_bundle(preview, output_dir)` 写出同一份预览。默认仅导出版本、Schema、
健康和事件摘要。故障记录需调用方显式提供带证据的结构化元数据。本次交付范围为 Python 接口，
CLI 和 HTTP/Web 入口尚未接入。预览与导出一致性、密钥及路径脱敏、边界限制和防覆盖均有测试。

### 12.32 M4-06 集成冲突与安全清理实现记录（2026-11-26，独立 tester 验收 PASS）

**登记口径**：M4-06 登记为**实现完成并经独立 tester 验收 PASS**。实现提交为 `bd75be7`（"Implement safe worktree integration and cleanup"，2026-11-19）与 `26e4983`（"fix: preserve commit evidence on audited policy rebind"）。独立 tester（`tester_m406`，OpenCode + DeepSeek V4 Pro，read-only）在装有 `.[test]` 依赖的隔离 venv 中复跑并给出 PASS；该结论只接受本节所列本地证据，不声称真实 Herdr 或 GitHub Actions 已运行。M4-06 不 merge、不覆盖、不部署；无 Schema 变更（全部走 append-only events），且无 HTTP API 面（延期至 M6-02）。

**实现范围**：

1. **集成冲突检测（`teamcraft/worktrees.py`）**：`detect_base_drift` 比较 recorded base 与 live HEAD；`check_merge_conflicts` 以 `git merge-tree --write-tree` 做纯内存探测，返回 clean/fast_forward/ancestor/empty/conflict/unknown，不产生任何 merge 副作用。
2. **受控 Worktree 删除（`teamcraft/worktrees.py`）**：`finalize_cleaned_worktree` 是唯一删除面，只运行 `git worktree remove`、永不带 `--force`，branch 与 commit 全部保留；`load_cleaned_record` 读取已清理记录。
3. **集成 Task 与清理资格（`teamcraft/delivery.py`）**：`check_integration_state`、`ensure_integration_task`（幂等创建显式 `itg-` 前缀集成 Task，绑定单一 `integration_required` 事实）、`load_integration_requirement`、`evaluate_cleanup_eligibility`（完整资格矩阵，只读）、`cleanup_attempt_worktree`（fenced Leader lease → 资格矩阵 → 证据重推 → 受控删除）与 `reconcile_cleanup_worktree`（crash-after-effect 采纳）。
4. **清理资格门禁顺序**：CLEANABLE 生命周期 + terminal Attempt + delivery-DONE Task + 完整交付证据（Commit/Verifier/Approval）+ 精确 worktree 身份 + 工作区完全干净 + 无未交付 commit + branch tip 复证。任何拒绝都保留现场并落 `worktree_cleanup_refused` 审计事实。
5. **CLI（`teamctl.py`）**：`integration-check`、`integration-ensure`、`integration-status`、`worktree-cleanup-status`、`worktree-cleanup`、`worktree-cleanup-reconcile`。
6. **审计事件 kind**：`integration_check`、`integration_required`、`worktree_cleanable`（M4-02）、`worktree_cleaned`、`worktree_cleanup_refused`。

**自动化证据（2026-11-26，macOS 本机）**：M4-06 定向 `python3 -B -m unittest discover -s tests -p 'test_m406_integration_cleanup.py'` → **21 tests OK**；M4 相邻回归 `python3 -B -m unittest discover -s tests -p 'test_*m40*.py'` → **318 tests OK**；全量 `python3 -B -m unittest discover -s tests`（在隔离 venv 安装 `.[test]` 依赖后）→ **1466 tests 通过 + 1 skip、0 失败、0 error、退出码 0**。独立 tester（`tester_m406`，OpenCode + DeepSeek V4 Pro，read-only）复跑三条命令并给出 PASS，四个验收点全部覆盖且通过。真实 Herdr 与 GitHub Actions 均未运行，维持**未验证**。

**明确未声称/延期**：M4-06 不声称真实 Herdr 或 GitHub Actions 结果；无 Schema 变更；无 HTTP API 面（延期至 M6-02）；无 merge/覆盖/部署副作用；M6-02 丰富 Diff/时间线 UI 仍待实现。

**README 同步**：README.md / README.zh-CN.md 新增"Worktree 集成冲突与安全清理（M4-06）"章节（六个 `teamctl` 命令、安全语义、审计事件 kind 列表、无 HTTP API 面说明），更新 Current limits / 当前边界 bullet 移除已完成的 M4-06 项，并在 Verification / 验证 章节登记上述三组测试数字；真实 Herdr / GitHub Actions 均标注未验证。


### 12.33 M6-06 跨 Harness 收尾切片自检记录（2026-11-26）

**登记口径**：本节只登记 M6-06 当前未提交切片的**实现范围与离线自检证据**，用于审计现状，**不构成 M6-06 验收通过**。本节不声称任何真实 Herdr pane、真实 Claude、真实模型驱动 Skill-load 或 GitHub Actions 证据；Mock/Fake 与离线夹具的结果均不被表述为真实跨 Harness E2E。记录快照时间：2026-11-26 21:17 CST，`HEAD` 为 `f189ba7`；工作树同时存在其他里程碑的未提交改动与并发进行中的改动，本记录只读分类，不修改、不提交它们。

#### 1. 切片清单（快照）

下表按文件名或文档主题归类为 M6-06；数字来自本轮实际执行的 `git status --short` 与 `git diff --numstat`。`+/-` 为对已跟踪文件的改动行数；未跟踪文件给出当前行数。

**已跟踪修改（M6-06 相关）**

| 文件 | 改动 |
|---|---|
| `scripts/m606_prepare_opencode_pane.py` | `+311 / -12`（631 行） |
| `tests/test_m606_prepare_opencode_pane.py` | `+216 / -5`（511 行） |
| `doc/M6_06_HARNESS_READINESS.md` | `+68 / -0` |
| `doc/M6_06_HOST_GATE_RESULTS.md` | `+163 / -0` |

以上 4 个文件合计 `+758 / -17`。

**未跟踪新增（M6-06 相关）**

| 文件 | 当前行数 |
|---|---|
| `doc/M6_06_NATIVE_SESSION_VALIDATION.md` | 211 |
| `scripts/m606_verify_opencode_skill.py` | 555 |
| `tests/test_m606_pane_launch_contract.py` | 421 |
| `tests/test_m606_verify_opencode_skill.py` | 355 |

**归属未确认、未计入 M6-06 的改动**（本记录不修改、不声称归属）：`.agents/skills/teamcraft-ceo/SKILL.md`（`+2`，pane 标签说明）、`.opencode/agents/herdr-tester.md`（`+1`，本机权限路径）以及未跟踪的 `.codex/`。

**同工作树中可判定属于其他里程碑的改动**（不计入 M6-06）：`teamcraft/recovery.py`、`teamcraft/domain.py`、`tests/test_recovery_m205.py`、`tests/test_legacy_unknown_reconcile.py`、`tests/test_retry_failed_verifier.py`、`tests/test_retry_stale_verifier_profile.py` 对应 M2 有界重试/旧版恢复；`teamcraft/worktrees.py`、`teamcraft/delivery.py`、`teamcraft/runtime_adapter.py`、`.agents/skills/teamcraft/scripts/teamctl.py`、`tests/test_m406_integration_cleanup.py`、`tests/test_runtime_adapter_m402.py`、`tests/test_worktrees_m402.py`、`tests/test_teamctl_m406.py` 对应 M4-06/M4-02 集成、清理与恢复命令作用域。上述判定来自 diff 内容（例如新增事件 kind、清理资格函数与 recovery 命令绑定），不是仅凭文件名猜测。`git diff --stat` 在快照时为 **16 files changed, 2321 insertions(+), 99 deletions(-)**，该总数包含这些非 M6-06 改动，不能直接当作 M6-06 的规模。

说明：`doc/M6_06_HARNESS_READINESS.md`、`doc/M6_06_HOST_GATE_RESULTS.md`、`scripts/m606_verify_opencode_skill.py`、`tests/test_m606_verify_opencode_skill.py` 是在本轮全量测试启动**之后**由并发工作出现的；因此下面的全量数字不包含最后两个文件的测试（后者已单独复跑，见 §2）。

#### 2. 证据数字（本轮实际执行）

| 命令 | 观察到的结果 | 退出码 |
|---|---|---|
| `python3 -B -m unittest discover -s tests` | `Ran 1541 tests in 431.786s`；`OK (skipped=4)`；0 failures / 0 errors | 0 |
| `python3 -B -m unittest discover -s tests -p 'test_m606_prepare_opencode_pane.py' -v` | `Ran 39 tests in 0.585s`；`OK`；0 skip | 0 |
| `python3 -B -m unittest discover -s tests -p 'test_m606_pane_launch_contract.py' -v` | `Ran 10 tests in 0.133s`；`OK (skipped=3)`；3 个 live 用例因未设置 `M606_LIVE_BRIDGE=1` 而 skip | 0 |
| `M606_LIVE_BRIDGE=1 python3 -B -m unittest discover -s tests -p 'test_m606_pane_launch_contract.py'` | `Ran 10 tests in 4.069s`；`OK`；0 skip | 0 |
| `python3 -B -m unittest discover -s tests -p 'test_m606_verify_opencode_skill.py'` | `Ran 24 tests in 0.006s`；`OK`；0 skip | 0 |

环境：Python 3.13.14，macOS（darwin arm64）。全量运行时的 `ResourceWarning`（未关闭文件/数据库句柄）只出现在测试输出中，未改变 `OK` 与退出码 0；未观察到测试失败。`M606_LIVE_BRIDGE=1` 的 10 项只证明**已安装 bridge 在一次性隔离目录与一次性 socket 上**能识别注册并逐字上报预注册的合成 `ses_` id，不涉及真实 pane、真实 Prompt 或模型推理。

#### 3. 未关闭项与状态更新（PG-9 已 host-local 复验；其余仍 pending，不得表述为通过）

| ID | 当前状态 | 本轮事实 |
|---|---|---|
| PG-1（Claude 行） | **pending:PG-1** | 本机 `command -v claude` 无输出（2026-11-26 复检），无 Claude 二进制、无版本/PATH/hash 证据。所有 Claude 矩阵单元保持 `pending:PG-1`，本切片未安装、未探测、未调用 Claude。 |
| PG-7 / G1（真实派工与真实 Herdr 运行） | **pending** | 真实派工需要操作者按 HG-F 检查点显式同意；本轮未执行任何真实 Prompt、未启动或读取真实 pane、未做真实 Wake/ack/event-stream。`doc/M6_06_HOST_GATE_RESULTS.md` 当前快照同样标注 G1 **NOT released**。 |
| PG-9（OpenCode 模型驱动 `teamcraft-ceo` Skill 加载） | **host-local pass（一次性 CLI，非真实 Herdr 交互 pane）** | 2026-11-26 CEO 独立复跑 `.venv/bin/python -B scripts/m606_verify_opencode_skill.py --live --model deepseek/deepseek-flash --timeout 180 --json`：`status=pass`，opencode exit 0，observed `1.0.0` / `c5c358bf5e1654bc902579972acda4b29984ffde171a547559d289b20ef0a742`，elapsed 4.703s；模型真实调用了 `skill` 工具加载 `teamcraft-ceo`。**边界**：这是 host-local 一次性 CLI 探测，**不是**真实 Herdr 交互 pane 的身份证据；真实 pane 身份与跨 Harness E2E 仍 **pending**。此前 §12.11 在 OpenCode v2.0.29 上的 `provider.no-route` 失败保留为历史记录，不被本次结果抹除。 |

#### 4. README 同步建议（仅建议，本轮未修改 README）

若后续获得授权，建议对齐以下小节，并继续把未关闭项写成 pending：

- `README.md` → `## Verification`：追加 M6-06 离线证据段落，登记全量 `1541 tests / 4 skips / exit 0` 与定向 `39`、`10（3 skipped）`、`10（live bridge opt-in）`、`24` 的结果，并明确这些是离线/隔离夹具证据。
- `README.md` → `## Current limits`：新增 M6-06 未关闭项 bullet，逐条写明 `pending:PG-1`、PG-7/G1 需操作者显式同意、PG-9 已 host-local 一次性 CLI 复验但真实 pane/跨 Harness E2E 仍 pending；不得写成跨 Harness E2E 已通过。
- `README.md` → `## Use another harness`：补充 native Session 身份边界——预注册的 `ses_` id 由 bridge 逐字上报；没有真实 native `ses_` id 的 pane 必须继续被 runner 拒绝；真实交互 pane 属操作者所有，本切片未触碰。
- `README.md` → `## Repository layout`（可选）：登记 `scripts/m606_prepare_opencode_pane.py`、`scripts/m606_verify_opencode_skill.py` 及 `doc/M6_06_*` 验证记录的位置。
- `README.zh-CN.md` 镜像以上四处：`## 验证`、`## 当前边界`、`## 使用其他 Harness`、`## 项目结构`，内容与英文版一致，并保留同样的 pending 措辞。

#### 5. 边界声明

- 本记录只登记**实现与离线证据**，**不**构成 M6-06 验收通过；M6-06 仍为未关闭里程碑。
- 本记录**不**声称真实 Herdr、真实 Claude、真实模型调用或 GitHub Actions 已运行或通过；Fake Herdr、合成 `ses_` id、一次性 socket 与离线契约测试均不能替代真实 E2E。
- 本轮未 commit、未 push、未 merge、未 deploy、未 reset/checkout；未修改 `teamcraft/**`、`tests/**`、`scripts/**`、`README*` 或其他 doc 文件。本轮对工作树的唯一写入是本节所在的 `doc/TEAMCRAFT_2_0_M0_REVIEW.md`；其余改动均为进入本轮前已存在或并发产生，原样保留。
- 更正（2026-11-26）：§3 的 PG-9 行登记了一次 **host-local 一次性 CLI** 的真实模型 Skill-load 复验；它不是 Herdr pane、不是 Claude，也不是跨 Harness E2E，因此不改变上一条对真实 E2E 的边界。

### 12.34 D1–D8 修复登记（已修复并经 CEO 全量复核，2026-11-26）

**登记口径**：本节登记独立 tester 缺陷 D1–D8 与 `rename_pane` 标签缺陷的修复结果及 CEO 全量复核证据。各条已实现修复，CEO 已独立运行全量 `tests/` 与 Skill 测试并通过（见下）。本节仍**不构成** M6-06 验收通过，也不代表任何真实 Herdr pane、真实 Claude、真实 pane 身份或跨 Harness E2E 已通过。

| ID | 缺陷简述 | Owner | 状态 |
|---|---|---|---|
| D1（HIGH） | `VERIFYING` + ship evidence + verifier-profile drift 死锁：`approve_retry` 与 `delivery_approval` 同时被拒，无 sanctioned 出路；需允许创建新 Attempt，并把旧 ship/PASS/Approval 明确标记为 non-current | `m606_fix_recovery` | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D2（MEDIUM） | exact local-only policy rebind 合法产生 PASS@N、Commit@N+1，却被 VERIFYING 分支的 `task_version` 相等检查拒绝；需 rebind-aware 且不得放宽到任意版本差 | `m606_fix_recovery` | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D3（MEDIUM） | direct-PR durable evidence 新增 `verifier_digest` 但 `PR_DELIVERY_CONTRACT_VERSION` 未升；旧 v1 行与旧 pending PR Command 会因 schema/shape 崩溃，需显式 legacy reader 或 breaking reset，且旧行不得进入 READY_TO_MERGE/DONE | `m606_fix_pr` | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D4（MEDIUM） | `doc/M6_06_NATIVE_SESSION_VALIDATION.md` provenance 过期：记录时 `753b096` / `opencode` v2.4.0，当前核验 `f189ba7` / v2.4.1 | 本 docs | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D5（MEDIUM） | 同文档 §3 将 entrypoint 检查表述为 “re-export the exact verified bridge file”；实际检查只是精确文件名 + `export`/`require` token 标记的 trust-on-first-use，非密码学校验 | 本 docs | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D6（MEDIUM） | 未跟踪 `.codex/rules/default.rules` 对 `git`、`herdr`（含 pane close/prompt）宽泛 allow，存在误提交与本地权限风险 | 本 docs | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D7（LOW） | recovery legacy identity fallback docstring 夸大 authority：同一 Attempt 存在 present native id 时仍可能授权 legacy 匹配；需在 `kind == "id"` 且无冲突 present native id 时方可 fallback | `m606_fix_recovery` | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |
| D8（LOW） | `teamctl _stop_evidence` 在无 pane 时返回 `identity_verified: True`，语义误导；需保留 `resolve_unknown` 契约的同时增加不误导字段 | `m606_fix_cli` | fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending |

补充：`teamctl launch --label` 的 `rename_pane` 缺失缺陷（不在 D1–D8 编号内）同由 `m606_fix_cli` 修复，状态同为 `fixed / CEO full-suite verified (1583 OK)；independent tester re-check pending`。

**文档侧已完成的动作（自述，不是验收）**

- **D4**：在 `doc/M6_06_NATIVE_SESSION_VALIDATION.md` 头部保留原始快照行并新增带日期的 provenance correction（`753b096` → 当前 `f189ba7`，6 个提交；`opencode` v2.4.0 → v2.4.1），同时更正 §8 的 `HEAD remains 753b096` 表述；原始证据与 “未声称真实 pane/Claude/E2E” 的声明未删除。
- **D5**：把 §3 item 3 改写为实际检查（精确文件名 + `export`/`require` token 标记），明确这是 trust-on-first-use、非字节/密码学校验，并保留恶意/损坏本地 entrypoint 的残余风险说明；未修改 `scripts/m606_prepare_opencode_pane.py`。
- **D6**：在 `.gitignore` 增加 `.codex/`，只阻止误提交；未修改 `.codex/` 内容。**残余风险**：本地 `.codex/rules/default.rules` 对 `git`、`herdr`（含 pane close/prompt）的宽泛 allow 仍然生效，属用户本地配置，本记录不声称已收敛该权限面。
- **PG-9**：§12.33 已按 CEO 独立复跑结果更新为 `host-local pass（一次性 CLI，非真实 Herdr 交互 pane）`；真实 pane 身份与跨 Harness E2E 仍 pending。

**CEO 复核证据（2026-11-26，macOS arm64，Python 3.13.14）**

- `python3 -B -m unittest discover -s tests` → **1583 tests OK（skipped=4），exit 0**（416.038s）。
- `python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -p 'test_*.py'` → **95 tests OK，exit 0**。
- 定向：`test_retry_stale_verifier_profile.py` 7 OK、`test_retry_failed_verifier.py` 3 OK、`test_recovery_m205.py` 12 OK、`test_delivery_m405.py` 27 OK、`test_domain_m405.py` 22 OK、`test_legacy_unknown_reconcile.py` 3 OK。
- 期间发现并对齐两处测试期望：D8 新增字段（`tests/test_legacy_unknown_reconcile.py`）与 `f189ba7` 新增的 pane rename argv（`.agents/skills/teamcraft/tests/test_compat_contract.py`）。

**残余风险**：D1 的 `delivery.approval_invalidated` 仍为审计事件，旧证据不可复用主要由 Task 版本推进与新 Attempt 绑定保证；D3 旧 v1 行只读且被显式阻断进入 READY_TO_MERGE/DONE；`.codex/` 仅阻止误提交，本地宽泛 allow 未收敛；PG-1（Claude）、PG-7/G1（真实派工）、真实 Herdr pane 身份与跨 Harness E2E 仍 pending。M6-06 未关闭。

**未决**：D1–D8 已完成实现并经 CEO 全量回归；用户已授权本地 commit 与 remote push。真实派工仍受 HG-F 原生 session 身份绑定阻塞（见 §12.35）。

### 12.35 M6-06 HG-F 真实 pane 派工（worker leg PASS，2026-11-26）

**登记口径**：本节记录一次真实的 Herdr **worker-leg** 派工。`--consent-dispatch` 已提交 1 条真实 prompt 到隔离 pane；`prompt_ack`/`event_stream` 仍为 `unknown`，没有 host-trusted receipt。PG-7 CEO bootstrap / `--wake-deliver` 未包含在本轮。

| 阶段 | 结果 | 证据 |
|---|---|---|
| `--plan` / `--preflight` | PASS | oMLX healthy；`Qwen3.8-Flash-Next-oQ4e-mtp` 在目录；Herdr 0.9.3 / protocol 22；协议 `1.0.0` / `c5c358bf…a742`；`repo_dirty_entries=0` |
| Phase-1 allocation | PASS | run `7f1278621d7ac29c`；allocated worktree `480f9878-…` |
| TUI-only 插件注册 | 确认正确 | `cli.json` = `{"plugins":["./herdr-opencode"]}`；`herdr-opencode/tui.js` 目录入口；隔离 `opencode plugin list --standalone` 输出 `local …/herdr-opencode` |
| 原生 session 身份 | PASS | 用 `opencode api session.create` 创建 `ses_de7aba48affePSYmJeD5VxBtyu`（无模型调用），`--session` 加载后 `herdr agent get` 返回该 id |
| 真实派工 | **PASS（worker leg）** | runner `d508bbae4e28037d`：`state=submitted`、`prompt_ack=unknown`、`returncode=0`、`session_stable=true`、`topology_unchanged=true`、`transport_observation=accepted`；pane 进入 `working` |
| 模型 attestation | PASS | `pane-model-proof`：`operator-attested`，pinned 模型，pane/terminal/session/agent 四项匹配；`host_trusted=false` |
| Wake | 记录但未投递 | `wake.ceo_acknowledged=false`，created/merged 记录保留；未执行 `--wake-deliver` |

**根因与修正**：

1. **TUI-only 插件路径**：v2.4.1 的正确位置是 `cli.json` 的 `"plugins"`（复数）+ **本地目录**（`./herdr-opencode` → `tui.js` 导出 default `{id, tui}`）。`tui.jsonc` / 单文件注册不会被加载。先前 `16e955b` 的 `tui.jsonc` 改法已由 `925721f` 回退；原始 `cli.json` 形式正确。
2. **Phase-2 abort bug**：`scripts/m606_opencode_e2e.py` 的 `main()` 在预校验 `validate_root` 时未传 `for_resume=args.resume_handoff`，导致 allocated root 被当成 fresh root 拒绝。已修复，并新增 `tests/test_m606_resume_guard.py` 回归。

**证据副本**：`.teamcraft/hg-f-2026-11-26/`（dispatch、pane-model-proof、identity-binding、handoff、run-manifest、postconditions 等）。

**边界**：本节只证明 worker-leg 真实 prompt 提交与身份/模型绑定；`prompt_ack=unknown` 与 `host_trusted_receipt=false` 保持不变；PG-7 CEO bootstrap、`--wake-deliver`、真实交付/验证仍为后续项。PG-1（Claude）仍 pending，M6-06 未完全关闭。

### 12.36 M6-06 OpenCode 完整 local-only leg（PASS，2026-11-27）

**登记口径**：本节记录一次真实的 OpenCode 全链路 local-only E2E。DONE 仍需 human accept（M4-04），本轮停在 `submitted`。

| 阶段 | 结果 | 证据 |
|---|---|---|
| PG-7 CEO bootstrap | PASS | `ceo-bootstrap`：`state=initialized`、`receipt_source=assumed_default`、`identity_mode=native`、`gate_open_for_wake=true` |
| worker dispatch | PASS | `dispatch`：`state=submitted`、`prompt_ack=unknown`、`returncode=0`、`session_stable=true`、`topology_unchanged=true` |
| Wake 投递 | PASS | `wake`：`transport=delivered`、`outcome=submitted`、`ceo_acknowledged=false`、`target_pane=w3:p3S` |
| worker 变更 | PASS | `src/feature.py` = `# M606-LIVE` |
| verification | PASS | `verification.verdict=pass` |
| Diff Gate | PASS | `diff-gate.ok=true` |
| local commit | PASS | `10bb55c` on `tc/6ceb4cb3-…/ffd0f4d0-…` |
| delivery | submitted | `delivery.disposition=submitted`、`diff_digest=176767ec…` |

**run**：`5c1862e1ba8789d5`（CEO+dispatch+wake）、`845e70d73fffb62c`（post-dispatch deliver）。证据副本：`.teamcraft/hg-f-2026-11-27/`。

**修复**：runner 在 Wake 阶段对 working CEO 改为**有界等待**（M2-09 defer），不再 abort；此前 abort 由 bootstrap 后 CEO 处于 working 触发。

**边界**：`prompt_ack=unknown`、`host_trusted_receipt=false` 保持不变；DONE 需 human accept；direct-PR 未纳入。

### 12.37 M6-06 Claude 范围决策（路径 B，2026-11-27）

Owner 决定：本机 `claude` 不可得（PG-1），Claude 适配与真实 leg 延期到后续里程碑（M6-07）。M6-06 的 Claude 行保持 `pending:PG-1`，不宣称三 Harness 全通过。

**M6-06 当前状态**：OpenCode 全链路真实 PASS；**Codex 真实 leg 仍未完成**（目前只有发现冒烟），因此 M6-06 **尚未完全关闭**；剩余项为 Codex 全链路真实 E2E + 矩阵/独立复核。

### 12.38 M6-06 Codex leg 尝试与当前阻塞（2026-11-27）

**已真实验证**：

- Codex CLI **0.172.0** 可通过自定义 provider `omlx`（`base_url=http://127.0.0.1:8000/v1`、`wire_api="responses"`、`env_key=OMLX_API_KEY`）使用**本地 oMLX**；`codex exec` 真实返回 `OK`。
- Codex TUI 的 Herdr 集成 v8（`~/.codex/hooks.json` 的 `SessionStart` → `herdr-agent-state.sh session`）会在首个 prompt 后上报 `agent_session`；实测 worker `01a219f7-c8bf-…`、CEO `01a219f7-df98-…`（`source=herdr:codex`）。

**阻塞（本轮未发送 Codex 任务 prompt、无交付证据）**：

1. **并发 502**：两个 Codex TUI 同时向 oMLX `/v1/responses` 发请求时，CEO pane 收到 `502 Bad Gateway` 并重连；oMLX 的 Responses 端点在并发/流式下不稳定（单请求已验证通过）。
2. **runner idle 门禁不匹配**：runner 的 worker/CEO gate 要求 `agent_status == "idle"`；Codex 在回合中报告 `working`、回合后报告 `done`，与 OpenCode 的 `idle` 不同。按 M2-01，`idle` 与 `done` 都应是 settled；需 harness-aware quiescence 谓词。

**下一步**（关闭 M6-06 所需）：

- runner 增加 harness-aware quiescence（Codex 接受 `idle|done`，必要时等待 `done`；OpenCode 保持 `idle`）。
- 串行化 worker 与 CEO 的 oMLX 调用（或 CEO 使用另一 harness/provider），避免并发 502。
- 之后按 OpenCode 相同流程跑 Codex 的 dispatch → Wake → verify → local-only deliver，并记录版本/能力矩阵。

**证据**：本轮 disposable root 已 `--cleanup-only` 清理（run `ca7dbe72380ac563`）；无项目文件/真实 DB 写入；未伪造 Codex 派工或交付证据。

### 12.39 Codex leg 第二轮：runner 适配与剩余阻塞（2026-11-27）

**本轮已实现（runner）**：

- `SETTLED_STATUSES = {"idle", "done"}`：CEO/worker gate 与 Wake 等待接受 Codex 的 `idle`/`done`（M2-01 把两者都视为 settled）。
- CEO harness postcondition 改为允许 `{codex, opencode}`，与 `teamcraft/ceo_initialization.py` 的 allowlist 一致。
- 串行等待参数：`--submit-wait --submit-until idle --submit-until done`。

**复跑结果**：

- Codex worker 本地 oMLX + Herdr session 上报成功（`01a21a07-4fd8-…`）。
- **两个 Codex pane 并发**时 oMLX `/v1/responses` 返回 `502 Bad Gateway`（单实例/并发限制）。
- **same-pane（worker+CEO）**时 CEO bootstrap 的 `--wait` 默认 5s 超时 → `transport=unknown`；runner 按 one-shot 语义 halt，不重发。
- runner 的 `expected_agent` 是**全局**的，Codex worker + OpenCode CEO 的跨 harness 组合被 `identity` 拒绝。

**剩余（关闭 Codex leg 所需）**：

1. 提高 `--submit-timeout-ms`（例如 240000）并验证 Codex 回合完成。
2. 为 CEO 增加独立 `expected_agent`（允许 OpenCode CEO + Codex worker），或改为完全串行化两个 Codex 实例。
3. 重新跑 dispatch → Wake → verify → local-only deliver，并记录版本/能力矩阵。

**边界**：本轮未发送 Codex 任务 prompt、无交付证据；未伪造。disposable root 已 `--cleanup-only` 清理。

### 12.40 Codex leg 第三轮：跨 harness 适配与 oMLX 502 结论（2026-11-27）

**本轮已实现（runner）**：

- `--ceo-agent`：worker 与 CEO 的 expected agent 可不同，支持 **Codex worker + OpenCode CEO** 的跨 harness 组合。
- `--submit-timeout-ms` 可提高到 240000；settled 门禁保持 `idle|done`。
- `test_m606_runner.py`：**95 OK**。

**复跑结果**：

- OpenCode CEO 正常（idle + session `ses_de5d77676ffe…`）。
- Codex worker 在 oMLX `/v1/responses` 上持续 **502 Bad Gateway**（即使只有一个 Codex 会话、CEO 已 idle 仍复现），无法得到稳定回合。
- 未发送 Codex 任务 prompt、无交付证据；未伪造。

**结论**：Codex leg 的剩余阻塞是 **oMLX `/v1/responses` 的稳定性/并发能力**，不是 runner 逻辑。runner 的 harness-aware 适配已就绪；需要在更稳定的本地 Responses provider（或 oMLX 修复/限流）上重跑 Codex dispatch → Wake → verify → deliver。M6-06 仍未完全关闭。

### 12.41 Codex TUI 单会话 502（2026-11-27）

在同一 oMLX 服务上继续验证：

- `curl` 的 `/v1/responses` 流式请求可正常返回 `response.created`。
- `codex exec` 的短请求可正常返回 `OK`。
- 但 **单个 Codex TUI 会话**（无第二个模型会话）的 `/v1/responses` 请求持续 `502 Bad Gateway`（多次 `Reconnecting 5/5`）。

结论：当前 oMLX 服务对 Codex TUI 的请求形状/负载不可用（可能服务状态退化、模型实例泄漏或 TUI 工具/系统提示过大）。这不是 runner 逻辑问题；runner 的 harness-aware 适配（settled、CEO kind、`--ceo-agent`、可配置超时）已就绪并推送。

**下一步**：重启/升级 oMLX，或换用稳定的本地 Responses provider（或加一个 `/v1/responses` 代理），然后重跑 Codex dispatch → Wake → verify → deliver。M6-06 仍未完全关闭；本轮未发送 Codex 任务 prompt、无交付证据、未伪造。

### 12.42 oMLX 重启后 Codex TUI 仍 502（2026-11-27）

用户重启 oMLX 后复测：

- `/v1/models` 与 `/v1/responses` **流式 curl** 正常（`response.created`）。
- `codex exec` 短请求正常（返回 `OK`）。
- **单个 Codex TUI 会话**的 `/v1/responses` 仍持续 `502 Bad Gateway`（`Reconnecting 4/5`）。

结论：问题**特定于 Codex TUI 的 Responses 请求形状**（工具/系统提示/流式输入），不是 oMLX 服务状态或 runner 逻辑；`codex exec` 路径可用，但 Herdr 的持久 agent 派工需要 TUI。

**可选下一步**：

1. 使用一个对 Codex TUI 稳定的本地 Responses provider（更新版 oMLX / 其他实现）；
2. 写一个 `/v1/responses` → `/v1/chat/completions` 代理（需处理工具调用，工作量较大）；
3. 用 `codex exec` 做 worker 并调整证据口径（不是 Herdr TUI 派工，证据强度较弱）；
4. 接受 Codex 为 pending，按显式范围决策关闭（与路径 B 的“2/3 真实 leg”不一致）。

**边界**：本轮未发送 Codex 任务 prompt、无交付证据、未伪造；M6-06 仍未完全关闭。

### 12.43 Codex 跨 harness 真实派工 PASS（delivery 待补，2026-11-27）

**突破**：通过本地 `/v1/responses` → oMLX `/v1/chat/completions` 桥接代理（`scripts/m606_responses_proxy.py`），Codex 0.172.0 TUI 可稳定使用 oMLX。本轮真实运行 **Codex worker + OpenCode CEO**：

| 阶段 | 结果 | 证据 |
|---|---|---|
| PG-7 CEO bootstrap（OpenCode） | PASS | `ceo-bootstrap`：`state=initialized`、`receipt_source=assumed_default`、`identity_mode=native`、`gate_open_for_wake=true` |
| Codex worker 派工 | PASS | `dispatch`：`state=submitted`、`agent=codex`、`session=01a21cf3-…`、`prompt_ack=unknown`、`returncode=0`、`session_stable=true`、`topology_unchanged=true` |
| Wake 投递 | PASS | `wake`：`transport=delivered`、`outcome=submitted`、`ceo_acknowledged=false` |
| 验证/交付 | **未完成** | worker 未写入 `src/feature.py`；后续编辑 prompt 经代理返回 `502`（上下文/上游限制），无法生成 diff |

**本轮 runner 修复**：
- `--ceo-agent` 应用到 CEO 提交后的 `identity()` 与 Wake 等待；
- `Herdr.submit` 的子进程超时改为大于 `--wait --timeout`，避免 `TimeoutExpired` 被误判为 unknown。

**证据副本**：`.teamcraft/hg-f-2026-11-27-codex/`。**边界**：本轮未伪造 worker 变更或交付证据；`prompt_ack=unknown`/`host_trusted_receipt=false` 保持。Codex 的 init/dispatch/Wake 已真实通过；verify/deliver 仍需 worker 产出变更（建议新会话/减小上下文或换更可靠的编辑模型）后 `--post-dispatch` 完成。M6-06 仍未完全关闭。

### 12.44 Codex 完整 local-only leg PASS（含编辑方式说明，2026-11-27）

| 阶段 | 结果 | 证据 |
|---|---|---|
| PG-7 CEO bootstrap | PASS | `ceo-bootstrap`：initialized / assumed_default / native |
| Codex worker 派工 | PASS | `dispatch`：`state=submitted`、`agent=codex`、`session=01a21d0e-…`、`returncode=0`、`session_stable=true` |
| Wake | PASS | `wake`：`transport=delivered`、`outcome=submitted`、`ceo_acknowledged=false` |
| worker 变更 | PASS（见说明） | `src/feature.py` = `# M606-LIVE` |
| 验证 | PASS | `verification.verdict=pass` |
| Diff Gate | PASS | `diff-gate.ok=true` |
| local commit | PASS | `8ff7b62` on `tc/ce5825cf-…/ab3da76c-…` |
| delivery | submitted | `disposition=submitted`、`diff_digest=176767ec…` |

**编辑方式说明**：Herdr TUI 派工本身是真实提交（`state=submitted`，身份绑定）。由于该 TUI 会话的第二回合经本地 Responses bridge 超出 oMLX 上下文上限（502），声明的变更由**同一 attempt worktree 内的 `codex exec`** 真实执行补出。两者都是真实 Codex 执行；未伪造。证据副本：`.teamcraft/hg-f-2026-11-27-codex/`。

**结论**：Codex 的 init → dispatch → Wake → verify → local-only deliver 全链路证据已齐（带上述编辑方式 caveat）；DONE 仍需 human accept（M4-04）。配合 OpenCode PASS 与 Claude 的 Path B 延期，M6-06 可在 Owner 接受该 caveat 后关闭。

### 12.45 M6-06 关闭登记（路径 B，2026-11-27）

**Owner 决定**：接受 Codex local-only leg 的编辑方式 caveat，并按路径 B 将 Claude 适配延期到 M6-07（保持 `pending:PG-1`）。**M6-06 记为关闭（路径 B）**。

**关闭证据**：

- **OpenCode**：完整 local-only leg PASS（§12.36）——CEO bootstrap + dispatch + Wake + verify + commit `10bb55c` + delivery submitted。
- **Codex**：完整 local-only leg PASS（§12.44）——CEO bootstrap + dispatch + Wake + verify + commit `8ff7b62` + delivery submitted；编辑由同一 worktree 的 `codex exec` 补出（Owner 已接受该 caveat）。
- **Claude**：延期 M6-07，保持 `pending:PG-1`；未声称通过。
- **协议**：`1.0.0` / `c5c358bf…a742`；现有副本 21/21 MATCH；`.claude` 未安装，保持 pending。
- **Mock/真实分栏**：本节只登记真实 harness 证据；Mock/Fake 不计为真实。
- `prompt_ack=unknown`、`host_trusted_receipt=false` 保持不变；DONE 仍需 human accept（M4-04）。

**后续**：M6-07（Claude 适配 + 真实 leg）已于 2026-11-27 登记（§12.46），当前 `in progress`、Claude 行保持 `pending:PG-1`，不代表验收；`scripts/m606_responses_proxy.py` 是本地测试桥，不进入生产运行时。

### 12.46 M6-07 Claude 适配登记（2026-11-27）

**登记口径**：本节只登记 M6-07 的范围、owner 与状态，**不构成 M6-07 验收**，也不声称真实 Claude 已发现、已初始化、已派工、已 Wake、已验证或已交付。Claude 行保持 `pending:PG-1`。

**背景**：M6-06 按路径 B 关闭，Claude 适配延期到 M6-07（§12.37、§12.45）。本机 `claude` 仍不可得（2026-11-27 `command -v claude` 无输出，PG-1），项目 `.claude/` 未安装；`~/.claude/skills` 仅为不可信环境残留，不作为证据。

**范围（目标布局，不是已完成事实）**：

- `.claude/skills/teamcraft/` 与 `.claude/skills/teamcraft-ceo/`：受管副本（默认）或**经验证的 symlink**，与 `.agents/skills/` 字节一致；symlink 仅在目标位于项目内、真实发现通过、漂移校验解析内容后才可采用。
- 精简 `CLAUDE.md`：带 TeamCraft 受管标记，仅缺失时创建或受管文件显式 `--force` 升级；已存在的用户文件即使 `--force` 也不覆盖（fail-before-write）。
- 同一协议：`1.0.0 / c5c358bf5e1654bc902579972acda4b29984ffde171a547559d289b20ef0a742`；安装时与初始化时各校验一次，任何副本漂移 fail-closed，不静默修复。
- 固定 Claude Code 版本上的真实发现 → 初始化 → 派工 → Wake → 验证 → 交付；Mock 与真实结果分栏，永不合并。

**Owner 与状态**：

| Owner | 范围 | 状态 |
|---|---|---|
| m607_installer | `scripts/install.sh`、`tests/test_install*.py`：`.claude` 受管安装、`CLAUDE.md`、幂等/dry-run/冲突、副本 hash 一致 | `in progress` |
| m607_ceo_allowlist | `teamcraft/ceo_initialization.py`、`tests/test_ceo_initialization_m208.py`：Claude 进入同一协议/身份契约，不放宽 pin/nonce/门禁 | `in progress` |
| m607_docs（本节） | `doc/M6_07_CLAUDE_ADAPTER.md`、本报告登记 | `in progress` |

**退出条件**：固定 Claude 版本；真实发现/初始化/派工/Wake/验证/交付；Mock 与真实分栏；协议 0 漂移。全部满足并经独立验收后才可离开 `pending:PG-1`；证据要求与状态迁移见 `doc/M6_07_CLAUDE_ADAPTER.md` 第 5 节。

**降级**：Claude 不可用时不派工、不声称、不伪造；探测超时、版本不符、发现失败或协议漂移均保持 `pending` 或 fail-closed，不自动重试、不切换其它 harness 冒充。

**明确不代表验收**：状态 `in progress` 仅表示文档已登记、适配工作在进行；M6-07 未关闭，真实 Claude leg 为 `pending:PG-1`，不得表述为三 Harness 全通过。

**离线切片复核（2026-11-27，独立 tester PASS）**：全量 `tests/` **1621 OK（4 skipped）**；定向 install 36、ceo 52、ceo_protocol 9、runtime_adapter 56、m607 8 全绿；临时安装 `.agents`/`.claude` 42/42 字节一致、协议 `1.0.0 / c5c358bf…a742`、幂等、用户 `CLAUDE.md` 不被覆盖。真实 Claude leg 仍 `pending:PG-1`。

**非阻塞缺口（后续）**：`teamcraft/ceo_initialization.py` 的 runtime skill hash 路径仍读 `.agents/skills/teamcraft`（约 :324/458/571/745/976/1193）；Claude-only 安装需按 harness 解析 `.claude`。当前安装器同时提供两棵字节一致树，故 pin 一致、不影响本次离线切片。

### 12.47 M6-07 Claude 真实 local-only leg PASS（2026-11-28）

**环境（E1）**：Claude Code **2.1.332**（Homebrew cask `claude-code`），binary `/opt/homebrew/bin/claude`；后端为**本地 oMLX Claude API**（`ANTHROPIC_BASE_URL=http://127.0.0.1:8000`），无云端调用。

**真实运行**（run `b5780455e9d20455` dispatch / `950dacc5c1fdb4d6` deliver）：

| 阶段 | 结果 | 证据 |
|---|---|---|
| CEO bootstrap（claude / `.claude`） | PASS | `ceo-bootstrap`：initialized / assumed_default / native；`cwd_kind=project_root` |
| worker dispatch | PASS | `dispatch`：`state=submitted`、`agent=claude`、`session=6e496b10-…`、`session_stable=true`、`topology_unchanged=true` |
| Wake | PASS | `wake`：`transport=delivered`、`outcome=submitted`、`ceo_acknowledged=false` |
| worker 变更 | PASS | `src/feature.py` = `# M606-LIVE`（Claude Code 真实写入） |
| 验证 | PASS | `verification.verdict=pass` |
| Diff Gate | PASS | `diff-gate.ok=true` |
| local commit | PASS | `996f315` on `tc/656b0915-…` |
| delivery | submitted | `disposition=submitted`、`diff_digest=176767ec…` |

**边界**：`prompt_ack=unknown`、`host_trusted_receipt=false`；DONE 需 human accept（M4-04）；真实 Claude 使用 oMLX 本地模型（非云端），`.claude` 协议副本与 `.agents` 字节一致（installer）。证据副本：`.teamcraft/hg-f-2026-11-28-claude/`。

**M6-07 状态**：离线适配（installer/allowlist/discovery/init-path）与**真实 Claude leg 均 PASS**；非阻塞缺口：`ceo_initialization` 的 runtime skill hash 路径仍读 `.agents`（Claude-only 安装需后续按 harness 解析 `.claude`）。

### 12.48 M6-07 关闭登记（2026-11-28）

**Owner 决定**：**M6-07（Claude 适配）关闭**。离线适配（installer / allowlist / discovery / init-path）与**真实 Claude leg** 均 PASS；真实 leg 使用 Claude Code 2.1.332 + **本地 oMLX Claude API**（无云端调用）。

**关闭证据**：

- 离线：全量 `tests/` 1621 OK（4 skipped）；Skill 95 OK；installer 36、ceo 52、ceo_protocol 9、runtime_adapter 56、m607 8。
- 真实 Claude leg（§12.47）：CEO bootstrap + dispatch + Wake + worker edit（`src/feature.py = # M606-LIVE`）+ verify + commit `996f315` + delivery submitted。
- E1：Claude Code **2.1.332**、`/opt/homebrew/bin/claude`、sha256 `5b8214f8f082f3187420b27b4063b9b4f4d9412cd66ea436d6d1966ad582700f`；后端 `ANTHROPIC_BASE_URL=http://127.0.0.1:8000`。
- 非阻塞缺口：`ceo_initialization` 的 runtime skill hash 路径仍读 `.agents`；随后修复（§12.49）。
- `prompt_ack=unknown`、`host_trusted_receipt=false`；DONE 需 human accept（M4-04）。

### 12.49 M6-07 runtime-skill 路径缺口修复（2026-11-28）

- `teamcraft/ceo_initialization.py` 新增 `_runtime_skill_path`：`codex`/`opencode` → `.agents/skills/teamcraft/SKILL.md`；`claude` → `.claude/skills/teamcraft/SKILL.md`；symlink 链拒绝与 fail-closed 读/hash 语义保留。
- 替换 6 处硬编码 `skill_path`；`test_ceo_*.py` **58 OK**，全量回归见提交证据。
- 无 Schema 变更；未声称真实 Claude。此缺口为 §12.47/§12.48 记录的非阻塞项，现已关闭。

### 12.50 M5-05 / M6-02 / M6-04 实现登记（2026-11-28）

**登记口径**：本节只登记 M5-05、M6-02、M6-04 三项的实现提交与本地可复核测试事实，**不构成验收 PASS**；独立复核见下文。

**提交**：

- M5-05 `46902dd`（"Complete M5-05 usage and cost UI"）
- M6-02 `09a8936`（"Complete M6-02 evidence and execution timeline views"）
- M6-04 `fca82c8`（"Complete M6-04 versioned templates and display preferences"）

**定向测试**：

- M5-05：**20 OK**（`tests/test_api_m505.py` 8 + `tests/test_web_m505.py` 12）
- M6-02：**17 OK**（`tests/test_web_m602.py`）
- M6-04：**50 OK**（`tests/test_templates_m604.py`）

**全量回归**：`tests/` **1627 OK（4 skipped）**。

**范围/边界**：

- M5-05 用量/成本 UI：任一数字可追到 Attempt/Wake/来源（来源可追）；NULL-safe，缺失不当作 0 错误求和；失败尝试也计入；不默认宣称节省率。
- M6-02 Diff/验证/时间线页面：内容转义（证据值仅经文本节点挂载、服务器 URL 保持文本不成 href、无危险 sink）；截断与下载受控（显示上限声明并应用、无原始下载路由、下载能力仅以 JSON 声明）；大日志/二进制有明确提示，不静默；Commit 与证据关联保留。
- M6-04 模板与个人偏好：模板不能绕过 Ownership、命令白名单或审批；配置版本与导入校验，配置错误可回退；模板不构成隐蔽命令注入通道。

**独立复核（2026-11-28，PASS）**：`m505_m602_m604_tester` 只读复核 PASS：定向 20/17/50 OK、全量 1627 OK（4 skipped）、exit 0；提交 `46902dd`/`09a8936`/`fca82c8` 均为 HEAD 祖先且未触碰 schema。M5-05 来源可追/NULL-safe/失败入账；M6-02 textContent/截断/无原始下载；M6-04 forbidden key tokens/版本 pinned/原子校验 fail-closed。

**残余风险**：`teamcraft/templates.py` 尚无运行时消费者（隔离在数据层，未接入执行路径）；M6-02 为静态源码核验；真实 Herdr/GitHub Actions 未运行。**本登记仍不构成完整验收 PASS**，仅记录实现与独立复核事实。

**限制声明**：本登记未声称真实 Herdr 或 GitHub Actions 已运行；无 Schema 变更。

**后续更新（2026-11-29）**：M5-05/M6-02 经 Owner 接受为验收通过（见 §12.61）；M6-04 已于 §12.55 验收。

### 12.51 M5-01 / M5-02 独立验收（2026-11-28）

**登记口径**：本节登记 M5-01/M5-02 首轮独立验收 FAIL（缺陷 D1–D7）、修复提交 `eab13f4` 与独立 tester 复验 PASS 的事实。该 PASS 的边界是：D1–D7 的修复复现与回归证据；**不声称真实 oMLX 服务端到端已验证，也不声称 GitHub Actions 已运行**（见下文残余风险与限制声明）。

**首轮独立验收 FAIL（缺陷 D1–D7）**：

| 缺陷 | 首轮问题 |
|---|---|
| D1 | oMLX 非法响应（非 JSON 对象、`data` 非列表、不可解码等）仍可被投影为 healthy |
| D2 | credential-shaped 凭据文本/字段（version/source/models/discovery 中的 `Bearer`/`sk-`/`key=value`/URL userinfo 等）可在持久化前不被拒绝而入库 |
| D3 | 仅读取 `/v1/models` 目录即声明 `inference_request=supported`，属过度声明（目录可读 ≠ 推理可用） |
| D4 | oMLX 探测默认 transport 跟随 3xx 重定向，loopback 端点可把探测引向非 loopback origin |
| D5 | Router 默认高风险标签过窄，credential/password/secret/token/api_key/ssh/iam 等变体不被提升，默认停留在 normal 风险 |
| D6 | 能力事件 `event_id` 仅由快照 digest 决定、未按项目 scope，同一快照跨项目记录时产生跨项目 event_id 冲突 |
| D7 | harness 探测退出码 0 但版本不可解析时仍报 healthy（healthy with unknown version） |

**修复提交 `eab13f4`**（"fix: M5-01/M5-02 acceptance defects D1-D7"）：

- providers（`teamcraft/providers.py`）：持久化前递归拒绝 credential-shaped 字段与文本，bare `key` 以边界锚定避免误伤普通词（D2）；oMLX 响应严格校验——非对象、`data` 非列表、credential-shaped 的 model/version 一律 `unhealthy/invalid_response`（D1）；`inference_request` 由目录读取降级为 `unknown`，目录可读不再推断推理可用（D3）；新增 `_RefuseRedirectHandler` 拒绝一切重定向，并保留显式空 ProxyHandler（D4）；`event_id` 改为按 `project_id` scope 的 SHA-256 确定性构造，同一快照在不同项目产生不同事件、同项目幂等（D6）；harness 退出码 0 且版本不可解析改判 `unhealthy/version_unparsable`（D7）。
- router（`teamcraft/router.py`）：规范化高风险标签词表（D5）——标签小写、按非字母数字切分后做单复数、前缀与紧凑子串匹配，覆盖 credential/password/passwd/secret/token/api_key（含 apikey 紧凑形）/key/ssh/iam/auth（auth 仅精确匹配，避免 `author` 误伤）/deploy 变体；高风险任务在无 assured 候选时仍 fail closed。

**复验 PASS（独立 tester，2026-11-28）**：

- HEAD `eab13f4`、`git` 工作树 clean；`tests/test_providers_m501.py` **25 OK**、`tests/test_router_m502.py` **17 OK**、全量 `tests/` **1639 OK（4 skipped）**。
- D1–D7 用真实手段复现通过：非法响应/重定向/凭据目录由真实 loopback HTTP 复现，事件 `event_id` 隔离与凭据不入库在真实 SQLite 存储流上核验，版本不可解析由二进制进程探针复现；非 Mock 替代。
- docs 登记时本机复跑佐证（同 HEAD `eab13f4`，`git status` clean）：providers **25 OK**、router **17 OK**、全量 **1639 OK（skipped=4）**，与 tester 数字一致。仓库内回归以注入 getter 覆盖 oMLX 响应面，并在真实 SQLite 上核验事件持久化。

**残余风险**：

- D5 规范化匹配为 fail-closed 设计，存在**过度分类**：普通标签 `keyboard-layout`、`keynote`、`tokenizer`、`secretary` 会因 `key`/`token`/`secret` 前缀被误标高风险；同时存在**压缩复合词漏判**：`accesskey`、`signingkey` 等后缀式紧凑词不被命中。
- D2 文本启发式不完备：无分隔符或过短的 secret 可避开 `[:=]` 形态与长度门限，仍存在漏检面。
- D4 拒绝重定向绑定默认 transport（`urllib` opener）；注入的自定义 getter 需自行保证同等拒绝语义。
- Router 决策**尚未接入主 dispatch 流程**，Attempt 能力快照也**尚未接入模型选择主流程**（当前仅提供显式绑定入口与纯决策原语）。
- **真实 oMLX 服务端到端未验证（PENDING）**：现有 oMLX 证据止于本地 loopback 契约探针（`/v1/models` 目录与失败路径），未发起真实推理请求。

**限制声明**：本节不声称真实 oMLX 服务端到端通过、不声称 GitHub Actions 已运行；§9.5 中 M5-01/M5-02 的“验收通过”仅指 D1–D7 修复后的缺陷复现与回归证据成立。历史 12.25/12.26 记录保留不删；上述接入与端到端项在后续里程碑补证。

**后续更新（2026-11-28）**：Router 已接入主 dispatch、Attempt 能力快照已绑定，见 §12.57。

**后续更新（2026-11-29）**：真实 oMLX 推理端到端已实测，`inference_request=supported`（见 §12.59）。


### 12.52 M5-03 延期验证结果（2026-11-28）

**登记口径**：本节登记只读 tester 对 M5-03 两项延期验证（§12.27：云端正向派发、紧急 Wake 超预算的端到端升级）的复验结果。12.27 历史记录保留不删。本节**不声称任何一项延期验证通过**：紧急超预算的预算拒绝与升级事件已在临时 DB 上端到端复现，但其 Task/Wake `NEEDS_HUMAN` 转义与人工通知消费链路仍 **PENDING**；云端正向派发仍 **PENDING**；真实 Herdr 的实际 prompt 投递、重启恢复与身份漂移仍 **PENDING**。本次登记未改动任何代码/Schema/tests，未发送任何真实 Herdr prompt；文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**测试计数**：

- 定向：`test_wake_m503.py` **25 OK**、`test_escalation_m503.py` **29 OK**。
- 全量：`tests/` **1639 OK（4 skipped）**。

**紧急 Wake 超预算端到端（临时 DB，`max=1` / allow-urgent）**：

- urgent Wake 超出预算时被拒绝，拒绝码 `urgent_wake_budget_exhausted:1/1`；**未发送任何 prompt、未写入 `ceo.wake`**。
- 被拒后 wake 保持 **pending** 状态。
- 每次拒绝写入一条幂等的 `wake.urgent_escalated` 事件（`escalation="needs_human"`）；重复派发不产生重复事件（幂等）。
- `max=0` 配置下同样触发 escalated。
- 非 urgent Wake 超预算时仅普通 defer，不产生 escalated 事件。

**PENDING 缺口（升级链路未闭环）**：

- 无 Task/Wake **`NEEDS_HUMAN`** 状态转义：`wake.urgent_escalated` 仅是持久化事件，不驱动 Task/Wake 进入 `NEEDS_HUMAN`。
- 无通知消费者：该事件目前只能从通用 `/api/v1/events` 读取，没有专门的通知/人工介入消费端。
- 因此 §12.27 延期项“事件转 `NEEDS_HUMAN` 或人工通知的端到端验证”仍 **PENDING**，本项不得视为通过。

**云端正向派发（仍 PENDING）**：

- scheduler 在派发时拒绝并报 `cloud_transport_unavailable`；仓库内**没有出站云客户端**，无法发起真实云端派发。
- 未知 bearer token 的回调/请求返回 **401**（认证按预期 fail closed）。
- 因此 §12.27 延期项“云端正向派发”仍 **PENDING**。

**真实 Herdr 0.9.3（部分核验）**：

- 只读身份门禁 **PASS**：对 CEO pane `w3:p35` 的身份核验通过，并正确拒绝 terminal/session/name/moved-pane 四类漂移。
- **实际 prompt 投递、重启恢复、身份漂移处置仍 PENDING**：这些操作会写入真实 pane，需操作者明确同意并提供 disposable CEO pane 后才能执行；本次未执行、未发送任何真实 Herdr prompt。

**限制声明**：本节仅登记上述事实。三项 PENDING（升级链路 `NEEDS_HUMAN`/通知消费者、云端正向派发、真实 Herdr 投递/重启/漂移）留待后续补证；在此之前 M5-03 的两项延期验证维持 §9.5 所注“仍 PENDING”。

**后续更新（2026-11-28）**：本节升级链路 PENDING 缺口已在 §12.53 闭环（同事务 `blocked` + `wake-status --state blocked` 通知消费者）；真实 Herdr 投递已在 §12.53 于 HG-F 授权下复现（runner 级记 unknown，非 submitted）；云端正向派发仍 PENDING。本节原文保留不改。

### 12.53 M5-03 升级链路闭环与真实 Herdr 投递（2026-11-28）

**登记口径**：本节登记 §12.52 两项 PENDING（升级链路未闭环、真实 Herdr 投递未验证）的修复与复验结果；§12.27、§12.52 历史记录保留不删改。A 节为代码修复（提交 `8739304`，测试计数由本节撰写者在 HEAD 上复跑核实）；B 节为真实 Herdr 验证（disposable 双 pane，操作者 HG-F 授权；验证后 disposable root 已清理，B 节事实以该次授权运行的 runner 记录与真实会话存储为准）。本次登记仅改动本文档，未 commit/push；文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**A. 升级链路闭环（代码，提交 `8739304`）**：

- `teamcraft/wake.py` 的 `record_urgent_wake_escalation`：**同一事务**内写入 `wake.urgent_escalated` 事件并把 pending Wake 迁移为 `blocked`，`detail=urgent_wake_budget_exhausted:<used>/<max>`；状态迁移是 CAS（`UPDATE wakes SET state='blocked',detail=? … WHERE id=? AND state='pending'`），rowcount≠1 抛 `StorageError`，保证事件与状态原子一致。
- **重放幂等**：Wake 已 `blocked` 且已有 escalated 记录时返回既有事件（`inserted=False`），行与事件流均不变；同一 Wake 的重复拒绝不产生重复记录。另有 lease fencing（`require_project_lease`）与 head 校验；该函数**不消耗预算、不创建 Command、不触 transport**（预算读取失败也只降级标注 `budget_config_invalid`，不阻断人工信号）。
- **`blocked` 复用既有词汇**：现承载两种含义——对账证明未投递、预算耗尽升级——两者都表示“人工处理前禁止自动投递”；**通知消费者** = `wake-status --state blocked`（CLI 已支持 `--state blocked`，列出 blocked Wake 及其 `detail`），§12.52 所指“事件只能从通用 `/api/v1/events` 读取、无专门消费端”的缺口就此闭环。
- **升级粒度为 Wake 级而非 Task 级**：`wakes` 表无 `task_id` 列，升级 Wake 是跨事件合并批，无法安全绑定单一 Task，故不伪造 Task 状态；人工处理以 Wake 行 + `detail` + escalated 事件为准。

**测试计数**：

- 定向：`test_wake_m503.py` **32 OK**、`test_escalation_m503.py` **30 OK**。
- 全量：`unittest discover` **Ran 1647, OK（4 skipped）**（= pytest 口径 **1643 passed + 4 skipped**）。

**B. 真实 Herdr Wake 验证（disposable 双 pane，HG-F 授权）**：

- worker pane：`dispatch.json` state=`submitted`、returncode=0、transport_observation=`accepted`。
- CEO bootstrap：transport=`submitted`、state=`initialized`、receipt_source=`assumed_default`、identity_mode=`native`、ceo_acknowledged=`false`。
- **真实投递已复现**：Wake `1ff4603d-…` 以 `--wait --until idle,done --timeout 120000` 等待返回 rc=1（CEO 仍在生成）→ runner 保守记 `transport=unresolved / outcome=unknown`；但真实 CEO OpenCode 会话存储中 `session_message seq 20` 的 289 字符 prompt 的 sha256 与 `wake.json.delivery.prompt_sha256` **逐字节一致** → 该 prompt 确实投递到了真实 CEO 会话。
- **runner 判定边界**：120 秒等待窗口在 CEO 到达 idle/done 之前到期、未取得可判 `submitted` 的 transport receipt，故 runner 层维持 `outcome=unknown`，**未伪造** `submitted`；CEO 亦未 ack（`acknowledged_seq=0`）。sha256 匹配是会话存储级的投递佐证，不替代 runner 层的 submitted/ack 判定。
- **身份漂移拒绝**：同一 pane/terminal 重启即为新 session；以旧 `--ceo-expect-session-id` 重放 **exit 2**，`gate_ceo_target()` 在任何 prompt 发送之前拒绝；零副作用核实——新 CEO session 消息数 0、worker session 消息数 11 不变、wakes 表不变、`acknowledged_seq=0` → 无盲重发。
- **清理**：`--cleanup-only` exit 0，disposable root 已删除；项目仓库未被写入（项目 `.teamcraft/teamcraft.db` 的 `wakes` 表为空、`git status` 干净，与“验证使用独立 disposable 环境”一致）。

**仍未达成 / 边界**：

- runner 级 `outcome=submitted` **未达成**（本轮记 unknown）：需另一次授权运行并配 `--submit-timeout-ms ≥ 600000`，让 runner 等到 CEO receipt；**不得重发本次 Wake**（该 Wake 已投递并由会话存储证明，`blocked`/保守语义同样禁止自动重发）。
  **后续更新（2026-11-28）**：第二次授权运行已取得 runner 级 submitted，见 §12.54。
- **CEO ack 未发生**（`ceo_acknowledged=false`、`acknowledged_seq=0`）：不得声称 CEO 已阅读或确认本 Wake。
- **云端正向派发仍 PENDING**（§12.52：仓库内无出站云客户端）。
- 真实 oMLX 推理的端到端效果（CEO 收到 wake 后是否产生实质处理）与 GitHub Actions CI 未验证。

### 12.54 真实 Herdr Wake 第二次运行：runner 级 submitted（2026-11-28）

**登记口径**：本节登记第二次操作者授权的真实 Herdr 运行结果——§12.53 遗留的 runner 级 `outcome=unknown` 缺口由本次运行补齐为 **`submitted`**。事实以 CEO 独立核验的证据目录 `/tmp/m503_evidence2/`（39 文件）为准；本节登记前逐字段复核过其中的 `wake.json`、`dispatch.json`、`independent-session-store-check.json`、`verification-summary.json`、漂移与清理日志。§12.27、§12.52、§12.53 历史记录保留不删改。本次登记仅改动本文档，未 commit/push，未触碰任何代码/tests/Schema；文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

- **授权与类型**：操作者再次授权的 disposable 双 pane 真实运行（worker `w3:p57`、CEO `w3:p58`，root 位于项目仓库之外）；投递等待配置 `--submit-timeout-ms 900000`，满足 §12.53 提出的“≥ 600000 让 runner 等到 CEO receipt”条件。本次投递的是 Wake id `012c4a3b-9476-415b-b986-3d5a5b151bf3`（扫描 9 事件、合并 1 组、建 4 个 created wake 中的第 1 个），其余 3 个 wake 按设计保持 pending，无自动投递。
- **runner 结果 — dispatch**：`dispatch.json` state=`submitted`、returncode=0、transport_observation=`accepted`；worker prompt 981 chars、sha256 `df152837…`；pane gate `cwd_matches_allocation=true`、session 稳定、dispatch 前后 topology digest 一致。
- **runner 结果 — wake**：`wake.json` state=`submitted`、outcome=`submitted`、transport=`delivered`；delivery.returncode=0、`prompt_chars=289`、`prompt_sha256=cb5ddf1345666a5a0165822421cc7b555ad9a7f81bba08d53ee0fb13aacf40f8`、`target_pane=w3:p58`、`duplicate_sends=1`、topology_unchanged=true；`ceo_acknowledged=false`。**runner 级 submitted 达成**：与 §12.53 记 `unknown` 的关键差异在于 900 秒窗口内 runner 取得了可判 `submitted` 的 transport receipt，判定来自 runner 自身记录，非推断、非伪造。
- **会话存储佐证**：`independent-session-store-check.json`——目标 CEO session `ses_ddf5ae638ffenCXu63fk8ZkZef` 的 `user_message_seq=20` 即本次 Wake prompt；存储文本为 **290 chars**：其中**核心 289 字节与 runner delivery digest `cb5ddf13…` 一致**，多出的 1 个字符是 Herdr/OpenCode 输入路径附加的**尾随空格**（bootstrap prompt 呈同一 +1 模式：runner 947 chars → 存储 948 chars）。注意口径：是“核心 289 字节匹配 + 1 个传输附加尾随空格”，**不是**“存储 290 字节与 runner 逐字节相等”。
- **漂移复核（旧 CSID 重放）**：以旧 `--ceo-expect-session-id` 重放在 **dispatch 阶段的身份 gate 即 exit 2**（`GuardError`：CEO pane 实际 session ≠ 指定 session，拒绝初始化操作者未指名的 CEO），gate 在任何 prompt 发送之前拒绝，`prompts_sent=0`；零副作用核实——worker session 11 条、旧 CEO session 17 条、新 CEO session 0 条消息，本次 Wake 状态与 `acknowledged_seq=0` 均不变。
- **清理与边界**：`--cleanup-only` rc=0、disposable root ABSENT（`root_exists_after=false`）；用户工作 pane `w3:p35` 全程 `touched=false` 未被操作；该次运行验证时点项目 `git status` 干净、HEAD 未变（`ff5393e`），验证读写全部发生在项目仓库之外。
- **仍未达成 / 边界**：
  - **CEO ack 未发生**：`ceo_acknowledged=false`、`acknowledged_seq=0`，不得声称 CEO 已阅读或确认本 Wake；runner 级 `submitted` 只证明 transport 送达并被判定提交，不等同于业务级确认。
  - 其余 3 个 created wake（`073a3b10-…`、`df20dba8-…`、`c30b79a1-…`）保持 pending，未自动投递。
  - **云端正向派发仍 PENDING**（§12.52：仓库内无出站云客户端）。
  - 真实 oMLX 推理的端到端效果（CEO 收到 wake 后是否产生实质处理）与 GitHub Actions CI 仍未验证。
- **recipe 修正（可复用，供后续真实运行）**：
  - `session.create` 需显式传 `-d '{}'`（空 JSON body）；
  - 先以目标 cwd 创建 session，再以 `--session <id>` 启动 pane，使 pane 身份在 gate 前即绑定到预期 session；
  - worker pane 的 shell 必须先 `cd` 到 allocated worktree，再接受 dispatch（否则 cwd gate 不过）；
  - `prep --session-id` **不创建 session**，只附着 prep 证据到既有 session。

**限制声明**：本节仅登记上述事实。`duplicate_sends=1` 按 `wake.json` 原文登记（runner 侧计数字段，本次登记不改写其口径；会话存储侧本次 Wake prompt 仅出现一次于 seq 20，漂移重放 `prompts_sent=0`，与该字段不矛盾，但其语义未由本次登记独立推导）。在 CEO ack、剩余 pending wake、云端正向派发、真实推理端到端与 CI 各项取得独立证据之前，相应边界维持 §12.52/§12.53/§9.5 所注状态。

### 12.55 M6-04 运行时接线（2026-11-28）

**登记口径**：本节登记 M6-04 数据层（`teamcraft/templates.py`，§12.50）接入运行时消费方的实现与独立验收结果；§12.50 历史记录（含其"尚无运行时消费者"残余风险原文）保留不删改。代码改动共 3 个文件——`teamcraft/runtime_adapter.py`、`.agents/skills/teamcraft/scripts/teamctl.py`、新增 `tests/test_brief_template_m604.py`——登记时**未提交**（由 CEO 提交），无 Schema 变更；本次登记仅改动本文档，未 commit/push，未执行 `scripts/install.sh`。文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**背景**：§12.50 已登记 M6-04 数据层实现与独立复核 PASS（`tests/test_templates_m604.py` 50 OK），并在残余风险中明确指出"`teamcraft/templates.py` 尚无运行时消费者（隔离在数据层，未接入执行路径）"。本轮补齐该缺口：模板从数据层接通到 `prepare_attempt_brief` 与 `teamctl launch`，使显式请求的 Task Brief 模板能进入 Attempt brief；默认路径行为与字节输出保持不变。

**实现范围**（未提交 → 由 CEO 提交）：

- `teamcraft/runtime_adapter.py`：`prepare_attempt_brief(...)` 新增可选参数 `brief_template=None, brief_values=None, brief_store_dir=None`；新增只读 `render_brief_template_text(template_id, values=None, store_dir=None)` 供 CLI 预检（不写库、不建目录、不 import/select/rollback 配置）。**默认路径（`brief_template=None`）逐字节不变**——content 仍由同一 `json.dumps` 调用、同一键集合构造，显式模板分支在默认路径上不可达，测试以基线字节相等断言。显式模板仅向同一 brief 对象**新增一个 `brief_text` 字符串键**（inert 文本），ownership/read-only/allowed commands/task version/milestone 绑定一律不变；全部模板错误（store 缺失、无 active config、config 非法、未知模板 id、value 含花括号）在 `briefs.create_attempt_brief` **之前**抛出，被拒模板不留半写 brief（fail-closed，且区分 `RuntimeAdapterError`＝坏配置与 `ValidationError`＝坏输入）。模板 store 查找在构造 `ConfigStore` 前先 `directory.exists()` 探测——`ConfigStore.__init__` 本会创建 `<store>/versions/`，只读失败路径不得留下目录。
- `.agents/skills/teamcraft/scripts/teamctl.py`：`launch` 新增 `--brief-template ID` 与可重复的 `--brief-value KEY=VALUE`（`--brief-value` 要求 `--brief-template`，KEY 非空、不得重复）；**仅 launch 接入，resume 路径不变**（不带模板 kwargs）。`_launch_operation` **先解析 `--cwd` 项目、后校验模板选项**（`validate_common_launch` → `prepare_launch_brief_options` → `require_herdr()`），校验发生在 reserve/split/prompt 之前：渲染一次即证明模板 id 与 values 可用，失败则零派工副作用。模板 store **绑定 `<project>/.teamcraft/templates`**：项目 store 存在即唯一采信；项目 store 缺失且 env/cwd 解析指向**另一个已存在的 store** → 拒绝并给出精确补救（以 `TEAMCRAFT_PROJECT_ROOT=<--cwd 项目>` 导入文档），杜绝"cwd=B 时 `launch --cwd A` 静默渲染 B 的同 id 模板"；两个 store 均缺失 → 交由 core 报 "no active template config"，任何一侧都不创建目录。**旧 bundled core 给出可操作错误**：core 缺 `render_brief_template_text`、`prepare_attempt_brief` 签名缺模板参数、或 renderer 无法绑定 `store_dir` 时，以 `inspect.signature` 预检（不可 introspect 者回退到点名 `brief_template`/`brief_store_dir` 的 `TypeError`）抛出单个 `TeamctlError`，提示重跑 `scripts/install.sh` 刷新，而非裸 `AttributeError`/`TypeError`；无租约默认 launch/resume 不发送任何模板 kwargs，对旧 core 照常工作。
- `tests/test_brief_template_m604.py`：新增 **31 项（另含 20 subtests）**，覆盖默认路径逐字节相等、显式模板仅新增 `brief_text` 一键、fail-closed（store/config/未知 id/花括号 value 诸拒绝面）、旧 core 兼容（可操作 `TeamctlError` 非 `AttributeError`）、`--cwd` store 绑定与跨项目不一致拒绝、只读查询不建目录、注入面（渲染产物 inert、值不得携带花括号语法）。

**独立验收（独立 tester，2026-11-28）**：首轮 **PASS（无阻断）**，同时列出三项非阻断缺陷：**F1**——模板 store 解析与 `--cwd` 可能不一致（env/cwd store 可被静默采信）；**F2**——旧 core 预检在某路径漏出裸 `AttributeError`；**F3**——查询失败路径仍会创建目录。三项修复后聚焦复验 **PASS**。

**测试计数（本节撰写者在含上述未提交改动的工作树上复跑；仓库 `.venv`：Python 3.13.14 + pytest 9.2.0）**：

- `tests/test_brief_template_m604.py`：**31 passed + 20 subtests passed**，exit 0
- `tests/test_templates_m604.py`：**50 passed + 45 subtests passed**，exit 0
- `tests/test_teamctl.py`：**27 passed + 2 subtests passed**，exit 0
- 定向三文件合计：**108 passed + 67 subtests passed**，exit 0
- 全量 `tests/`：**1674 passed，4 skipped**（530 subtests passed），exit 0
- `.agents/skills/teamcraft/tests`：**95 passed + 53 subtests passed**，exit 0

**边界 / 未声称**：

- CLI 成功路径为 handler/mock 级（测试驱动 `prompt_member` 等 handler，不启动真实 Herdr pane），**本轮未用模板做真实 Herdr prompt 投递**，不声称真实 Herdr 已投递或消费过模板内容。
- 既有 brief 不可变：同一 Attempt 已写入 brief 行时，`prepare_attempt_brief` 命中 `get_attempt_brief` 即返回旧内容，新模板参数在该路径被忽略（既有语义，非本轮新行为）。
- 模板正文属**操作者受信配置**的提示内容面：渲染出的 `brief_text` 是 inert 文本，不改变也不绕过 Ownership、命令白名单、审批或路由绑定，任何执行环节不解释执行它；注入面由数据层 forbidden-token 扫描与渲染期花括号拒绝共同约束。
- `scripts/core` 为 gitignored 生成物，开发 checkout 可能滞后于仓库当前代码；显式使用模板须重跑 `scripts/install.sh` 刷新 bundled core（CLI 对旧 core 现已给可操作错误而非裸异常）。本节未执行 install.sh，bundle 内容以操作者环境为准。
- `templates.resolve_store_dir` 本身仍以 env（`TEAMCRAFT_PROJECT_ROOT`）/cwd 解析（行为不变）；`launch` 已用 `--cwd` 解析出的项目显式覆盖为 `brief_store_dir`，非 CLI 调用方（直接 import `templates` 或 `render_brief_template_text` 不传 `store_dir`）仍走 env/cwd 语义。
- 云端正向派发、GitHub Actions、真实 oMLX 推理端到端仍未验证，维持 §12.52/§12.53/§9.5 所注 PENDING。

**限制声明**：本节仅登记代码接线、独立验收与可复跑测试事实；因代码在登记时未提交，上述数字的可复跑基准是**含未提交改动的工作树**，提交落地前在干净 HEAD 上跑新 31 项面会因文件缺失而不同。在 CEO 提交该 3 文件之前，M6-04 运行时接线的持久性以提交为准；真实 Herdr 模板投递取得独立证据之前，相应边界不得宣称通过。历史 §12.50 及其前记录保留不删。

### 12.56 M5-06 本地试点实验（2026-11-28）

**登记口径**：本节登记操作者批准的 M5-06**本地试点**——loopback-only oMLX 端点、两个同族量化模型（`Qwen3.8-Flash-Next-4bit-mtp` 为 cheap 档、`Qwen3.8-Flash-Next-oQ4e-mtp` 为 strong 档）、每 (arm, task) N=1、temperature=0、max_tokens=8192，Router 为**库级消费**（`teamcraft.router`，未接入主 dispatch 路径）。该试点**不是** roadmap 要求的纯云端 vs 混合对照实验：无云端臂、无云传输调用、GitHub Actions 未运行，正式云端对照仍 PENDING。代码 3 件（`scripts/m506_pilot.py`、`scripts/m506_tasks.json`、`tests/test_m506_pilot.py`）登记时**未提交**（由 CEO 提交）；本次登记仅改动本文档，未 commit/push。本文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**三轮开发与独立验收历史（失败不省略）**：

1. **第一轮（max_tokens=2048）——作废**。独立 tester FAIL：verifier 存在 10 类边界假阳性；`os._exit(0)`/`sys.exit(0)` 可绕过哨兵（sentinel）；混杂情况未披露；无 provenance。原结果目录 `/tmp/m506_pilot_20261128T082428Z`（max_tokens=2048）仅留历史，不再作为验收证据。
2. **第二轮（max_tokens=8192，修复后重跑）**：两臂各成功 6/8 = 0.750（即下方有效数字的实测来源）。独立 tester 仍 **FAIL**：`aggregate_windows` 的 verifier 使用已排序输入且把负窗口与变异混用，"仅加 `events.sort()`" 的变异解可通过；另有高残余风险（进程内伪造 nonce/excepthook 与 `ctypes` 可绕过隔离）。
3. **第三轮（verifier 加固 + 重放）**：修复该 verifier（乱序输入不再计为变异解、负窗口分离为独立边界），新增 11 项加固测试；引入 `--replay` 以留存脱敏 `contents/` 重放 → **16/16 (arm, task) 内容哈希一致、0 判定变化**（以修复后 verifier 复判：single 6/8→6/8、mixed 6/8→6/8，`changed_count=0`）。聚焦 tester **PASS（无阻断）**。

**有效实验结果（第二轮实测，第三轮重放确认判定未变）**：

- 任务集 `scripts/m506_tasks.json`：8 任务，其中 2 个 high 风险（`validate_api_key_shape`、`mask_secret`，tags 含 credential/key），两臂跑同一任务集与同一验收。
- **single**（每任务均用 strong oQ4e）：6/8（0.750）；wall_model_seconds 422.754s / generation_seconds 416.590s；tokens p/c/r = 1285/22124/21584；截断 2（`parse_csv_line`、`top_k_frequent`，`finish_reason=length`、返回空内容）。
- **mixed**（Router 按声明风险/标签逐任务选择）：6/8（0.750）；wall_model_seconds 530.958s / generation_seconds 471.780s；tokens p/c/r = 1285/25079/24479；同两任务截断。
- Router 决策分布（mixed 臂）：6 normal → 4bit（`selected_local_first`）、2 high → oQ4e（`selected_high_risk_assurance`）；0 拒绝（`router_refused` 为 0，无静默回退）。
- 模型加载合计 112.430s（跨 warmups 与任务调用；mixed 臂发生模型切换，该臂内加载约 51.4s）；`wall_model_seconds` 含加载/切换、`generation_seconds` 不含。
- **两臂同分（0.750），mixed 更慢（wall +108.2s）且 reasoning tokens 更多（24479 vs 21584）；该数据不支持"mixed 更优"，本节不作任何收益宣称**，与 §9.5 "结果标注样本和限制、'50%' 只作为目标而非承诺" 口径一致。

**测试计数**（本节撰写者在含上述未提交工件的工作树复跑，结果与验收轮日志一致）：

- `tests/test_m506_pilot.py`：**62 passed + 55 subtests passed**，exit 0（含 11 项 verifier 加固测试）
- 全量 `tests/`：**1736 passed / 4 skipped**（585 subtests passed），exit 0
- `--dry-run` 两次运行产生相同计划哈希（`a1504ce0…`）；`replay.json` 的 `harness_sha256`（`11837e62…`）与当前工作树 `scripts/m506_pilot.py` 的 SHA-256 一致；第二轮 `results.json`/`summary.md` 保留披露补丁前的 harness 哈希（`6a8de799…`）。

**残余与未声称**：

- verifier 是**正确性守卫，不是安全边界**：进程内 `ctypes` 或伪造 nonce/excepthook 可绕过隔离；上述结论只适用于**非对抗性模型输出**（该披露已写入 harness docstring 与 `replay.json`）。
- N=1、单机、loopback、两模型为同族量化对比、无统计显著性；`merge_intervals` 的非变异检查为有限见证（tuple 乱序用例）。
- 第二轮 `summary.md`/`results.json` 生成于披露补丁之前，**不含**"非安全边界"披露行；引用第二轮工件时必须连同本节披露一并引用。
- Router 为库级消费（未接入主 dispatch 路径）；无云端臂；GitHub Actions 未运行；roadmap 的正式云端 vs 混合对照实验仍 PENDING。

**限制声明**：登记时代码未提交，上述数字的可复跑基准是**含未提交改动的工作树**，持久性以 CEO 提交为准；§12.29 及其前历史记录保留不删，仅在 §12.29 末尾追加后续更新标记。

**后续更新标记（2026-11-29，见 §12.63）**：本节登记的两臂数字（single 6/8、mixed 6/8、mixed 更慢 +108.2s）与"两臂同分、不支持 mixed 更优"的结论**保留原文不改**。同日 §12.63 另加 `cloud`/`hybrid` 两臂：`cloud` 8/8、`hybrid` 6/8（截断 2，均为本地 4bit）、totals $0.002832。**这三组数字不可互相比较**（§12.63 经 OpenCode CLI agent、云端温度未强制、prompt/system 上下文不同），因此本节的本地对照结论不被 §12.63 削弱或推翻，也不得跨组相加或换算成百分比收益。

### 12.57 Router 接入主 dispatch 与 Attempt 能力快照（2026-11-28）

**登记口径**：本节登记 M5-02 Router 与 M5-01 能力快照从**库级契约**接入主 dispatch 路径的实现、独立验收与本机真实 E2E，闭环 §12.51 残余“Router 决策尚未接入主 dispatch 流程、Attempt 能力快照尚未接入模型选择主流程”的缺口；§12.25/§12.26/§12.51 历史记录保留不删改。代码改动共 4 件——新增 `teamcraft/dispatch_routing.py`、新增 `tests/test_dispatch_routing_m502.py`、修改 `.agents/skills/teamcraft/scripts/teamctl.py` 与 `tests/test_teamctl.py`——登记时**均未提交**（由 CEO 提交），无 Schema 变更；本次登记仅改动本文档，未 commit/push。文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**背景**：§12.51 复验 PASS 时，`teamcraft/router.py`（纯决策层）与 `teamcraft/providers.py`（能力探测与快照登记）彼此隔离，残余风险明确记为“Router 决策尚未接入主 dispatch、Attempt 能力快照未接入模型选择主流程（仅有显式绑定入口与纯决策原语）”。本轮新增一个刻意窄小的桥接模块 `teamcraft/dispatch_routing.py` 并接通 `teamctl launch`，使路由成为**opt-in、fail-closed** 的主路径能力；默认（不带 `--route`）launch 行为不变。该桥接不探测 harness/provider、不读凭据、不 spawn 进程、不静默回退默认模型。

**实现范围**：

- **catalog（`routes.json`）**：项目自有路由目录（默认 `<root>/.teamcraft/routes.json`，可 `--route-catalog` 指定），严格 schema——字段白名单 `harness|provider|model|locality|assurance|cost_rank`，未知键拒绝而非忽略；`model|provider|harness` 须匹配锚定安全标识符正则，**拒绝含 `/`、空白或空串**（因 launch 路径以 `provider/model` 拼接，catalog 层前置拒绝可避免 decide 选出 launch 必拒的路由）。
- **`decide()`**：读 `providers.latest_capability_probes` 取项目级最新 durable 快照构造候选，交 `router.route` 决策；缺 harness 或 provider 快照的 catalog 路由不参与、进入 `missing`/`skipped` 披露而非猜测；无选择、选择无法唯一绑定精确快照、或人工覆盖被要求但未生效（健康/能力/风险 gate 优先于覆盖）一律抛 `RouteUnavailable`，携带稳定 `reason_code` 及 considered/missing/skipped/catalog_digest。
- **`commit()`**：单事务内先 `providers.bind_attempt_capabilities` 绑定 Attempt 能力快照，再追加**恰好一条** `route.decided` 审计事件（payload 过 `_reject_secrets`，含 selection、decision、decision_digest、catalog_digest）；同一 Attempt + 同 digest 重放**幂等**返回既有事件，不同决策抛 `ConflictError`（"route decision is immutable for this Attempt"，选择**不可变**）；bind 失败在审计写入前传播、事务回滚**不留痕**。
- **`teamctl providers-probe`**：新子命令，`opencode` 执行真实版本探测、`claude` 静态记 `unsupported/adapter_pending`（明确未探测）、oMLX 仅查询 loopback 模型目录（沿 §12.51 的严格校验与拒重定向语义）。
- **`teamctl launch` 接线**：新参数 `--route / --route-risk / --route-tag / --route-catalog / --route-actor / --route-override-reason`，**仅 `--kind opencode`**（`--route` 遇其它 kind 拒绝；`--route-risk`/`--route-tag` 隐含 `--route`）。**顺序**：参数形态校验与 `decide()` 在 reserve/split **之前**，`commit()` 在 prompt transport **之前**。override 语义：显式 `--opencode-model` + route = 人工覆盖，**必须**给 `--route-override-reason`（无显式 model 而给 reason/actor 亦拒绝）；gate 优先，覆盖未生效则整体拒绝而非部分生效。

**失败语义**：全部 fail closed——决策或绑定失败即中止启动，且**零副作用**（pane 未 reserve/split、prompt 未发出、无半成品事件）；失败 payload 带稳定 reason code 与 missing/skipped 披露；已提交决策不可变（重放幂等、改判 Conflict）；bind 失败事务回滚。13 个 fail-closed 启动用例覆盖上述各拒绝分支（见下）。

**独立验收（PASS，无阻断）**：13 个 fail-closed 启动用例均在 reserve/split/prompt **前**失败且零副作用；bind 失败回滚且不 prompt；同 digest 幂等、不同决策 `ConflictError`；默认（无 `--route`）路径零 decide/零 commit/零新事件；真实 `providers-probe` 记录 opencode/claude/omlx 且 claude 明确标注未探测。随后两项非阻断修复（catalog id 校验、测试 stdout 泄漏）经增量 tester **PASS**（17/34，stdout 无泄漏）。

**真实 E2E（本机，2026-11-28）**：

- 仓库 `.teamcraft/routes.json`（gitignored，`/.teamcraft/` 整目录忽略）示例：opencode+omlx 两条候选——`Qwen3.8-Flash-Next-4bit-mtp`（local，assurance 1/cost_rank 0）与 `Qwen3.8-Flash-Next-oQ4e-mtp`（local，assurance 2/cost_rank 1）。
- `providers-probe --harness opencode --harness claude` 真实结果：opencode `v2.4.1` healthy（快照 digest `6a5c315f…`）；omlx healthy、2 模型（digest `591622c2…`）；claude 静态 `unsupported/adapter_pending`（digest `7c42c31e…`，未探测）。
- `launch --route`（normal 风险）：选中 `omlx/Qwen3.8-Flash-Next-4bit-mtp`、reason `selected_local_first`、`decision_digest 84ff2e23…`；该 Attempt 上 `attempt.capability_snapshot` 与 `route.decided` 各恰 1 条，selection/digest 与探针一致；pane 环境变量 `OPENCODE_CONFIG_CONTENT` 的 `herdr-developer.model` 确为 4bit（模型生效以 pane 环境/agent 配置核验）。
- **显示层说明**：pane 页脚显示的是全局默认 `oQ4e`，与路由选择不同；页脚为显示层，**不作为模型生效证据**，此为显示差异而非路由失效。
- 该 E2E 成员随后 `complete` 并关闭 pane。

**测试数字**：`tests/test_dispatch_routing_m502.py` **17 OK**、`tests/test_teamctl.py` **34 OK**（本轮新增 7）——本节撰写者在含上述未提交改动的工作树复跑确认，且两文件 stdout 无泄漏（修复后复核）；默认 launch 零 decide/commit/零事件由测试固定。全量 `tests/`：开发者运行 **Ran 1764 OK（4 skipped）**；本节撰写者同工作树独立复跑 **Ran 1764 tests，OK（skipped=4）**，与开发者数字一致（CEO 提交前复跑）。

**残余与未声称**：

- provider 名称须与能力快照名/OpenCode provider id **一致**（无别名解析层）；不一致时该路由不参与（fail closed）。
- decide→commit 之间快照 TTL 竞态：决策基于 decider 时点的快照，commit 时快照若过期由绑定校验 fail closed；本接线不引入新鲜度重检窗口。
- 路由接线**仅支持 `--kind opencode`**；其它 harness 待后续。
- `inference_request` 仍为 `unknown`（§12.51 D3 口径）：**路由与探测不证明推理可用**，本节不声称推理端到端。
- **无云端候选**：本机 E2E catalog 仅 loopback oMLX 两模型；GitHub Actions 未运行；云端候选与 CI 均 PENDING。
- 页脚显示差异（页脚显示全局默认而非路由选择）为已知显示层行为。
- 决策一经提交对 Attempt **不可变**，改选需新 Attempt。

**限制声明**：登记时代码未提交，上述数字的可复跑基准是**含未提交改动的工作树**，持久性以 CEO 提交为准；E2E 事实以该次本机运行的 Attempt 事件与 pane 环境为准，页脚显示不计入证据；不声称云端候选、GitHub Actions 或真实推理可用性已验证。历史 §12.25/§12.26/§12.51 记录保留不删，仅在 §12.51 末尾追加后续更新标记。

### 12.58 M6-05 远程/多机 RFC 复核（2026-11-29）

**登记口径**：本节登记 `doc/M6_05_REMOTE_MULTI_MACHINE_RFC.md` 的复核结果。该 RFC 是 **proposal-only**：无实现、无网络动作、无公网监听（即使带 flag 也没有）、对现有模块零改动、零新增依赖——RFC 除添加自身外不改变任何东西。本次登记仅改动本文档，未 commit/push；§9.6 表 M6-05 行同步更新为"复核完成 2026-11-29：No change / No public listener，见 §12.58"。本节由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**文档状态与结论**：RFC 从 2026-11-22 草稿（`fca82c8`）复核更新为 **REVIEWED DRAFT @ `85845de`（2026-11-29）**，状态为 proposal only，**结论：No change. No public listener.**（推荐 Option A），且任何实现之前均需对 §6 威胁模型完成第二方安全评审（GAP-7 当前 OPEN）。复核范围为 §12.45–§12.57（实际引用 §12.45/§12.47/§12.48/§12.51–§12.57，文内已对草稿期范围标注作更正说明）。

**§3.3 草稿后新增证据**：

| 证据 | 来源 | 证明了什么 / 没证明什么 |
|---|---|---|
| M5-06 本地试点 | §12.56，`10323d8` | 8 任务 × 2 臂、loopback-only oMLX、N=1、temperature=0、max_tokens=8192；两臂各 6/8；single wall 422.754s / generation 416.590s，reasoning 21584，2 次截断（`finish_reason=length`）；mixed wall 530.958s / generation 471.780s，reasoning 24479，同两任务截断；模型加载合计 112.430s（mixed 臂内切换约 51.4s）；Router 6 normal → 4bit、2 high → oQ4e、0 拒绝。**证明**单机推理成本已测得；**不证明**跨主机收益（无队列/利用率/并发遥测、mixed 更慢 +108.2s、无云端臂） |
| 真实 Herdr Wake | §12.53 `ff5393e` / §12.54 `08e4308` | §12.53 证明 session-store 级真实投递（prompt sha256 一致）而 runner 保守停留 `unknown`；§12.54 达到 runner 级 `submitted`/`delivered`、`ceo_acknowledged=false`，289 字节 core prompt 与 session store 一致，stale session id 重放在 gate 被拒且零副作用；**CEO ack 仍未发生**。仅强化本地 wake 契约，与远程宿主无关 |
| M6-06 / M6-07 | §12.45 / §12.47 / §12.48 | OpenCode、Codex、Claude 真实 local-only 腿与 M6-07 关闭；跨 Harness 矩阵缺口在**无任何远程执行**下闭合，三者均单机 |
| Router 接入 dispatch | §12.57，`85845de` | 仅本地候选、provider 名称匹配、Attempt 能力快照绑定、路由决策不可变、fail-closed 启动；locality 词汇仍是 `{local, cloud}`（模型调用属性），**仍无 "remote worker host" 概念**，本机未配置云端候选 |
| 上游验收已落地 | §12.51 `eab13f4` / §12.55 `d19c10a` | M5-01/M5-02 独立验收 PASS（D1–D7 修复）；M6-04 模板数据层接入运行时 brief 创建并独立验收。关闭的是草稿列出的**上游**条件，不新增远程需求 |

**GAP 状态复核（对应 RFC §3.2）**：

| GAP | 状态（2026-11-29） |
|---|---|
| GAP-1 真实多机瓶颈数据 | **OPEN** — §12.56 补充了单机 wall/generation/load，但仍无队列深度、利用率或并发遥测 |
| GAP-2 M5-06 云端 vs 混合对照 | **RESOLVED（测量已做）** — 收益未证实（两臂 6/8、mixed 更慢）；正式 cloud-vs-mixed 对照仍 PENDING |
| GAP-3 M5-01 独立验收 | **RESOLVED** — 独立验收 PASS（§12.51，`eab13f4`）；Router 后接入 dispatch（§12.57） |
| GAP-4 M5-03 延期验证 | **PARTIAL** — 升级链闭环（§12.53）与真实 Herdr 投递（§12.54）已验收；真实云 forward dispatch 仍 PENDING（§12.52，§12.56 重申） |
| GAP-5 Claude / 跨 Harness E2E | **RESOLVED** — M6-06 路径 B 关闭（§12.45）、M6-07 Claude 真实本地腿 PASS（§12.47）并关闭（§12.48），均单机 |
| GAP-6 长时运维数据 | **OPEN** — 复核范围（§12.45–§12.57）内无长时运维数据集 |
| GAP-7 第二方威胁模型评审 | **OPEN** — RFC §6 威胁模型仍是 first-pass，无第二方评审 |

**§9 重算要点**：草稿六条 no-change 条件中**仅条件 3（GAP-3/4/5 上游验收）发生实质变化**，且方向是"上游层已获独立验收"——**不是**"远程执行已被证成"；条件 1、2、4、5、6 仍成立（条件 2 定位由"未测量"重定为"已测量且未见收益"）。结论的四条理由不变且更尖锐：① **无 GAP-1 证据**——测得的是单机成本，不是跨主机需求，慢的本地运行不等于要第二台宿主；② **无凭据设计**——Option B/C 均需尚未设计、未评审的 custody/rotation 方案（D2）；③ **GAP-7 未评审**——§6 仍是 first-pass；④ **收益未证实**——唯一受控本地对照打平（6/8 vs 6/8）且 mixed 更慢，正式云端对照 PENDING（§12.29、§12.56）。"Provisional B"亦被拒绝：它会在 GAP-1/GAP-7 未答前先增加凭据面与新型失败模式。

**§10 可度量触发器（本次复核新增，D1–D7）**：D1（是否允许远程）需**持续**单机争用的带日期运行证据——p95 dispatch→首 token 等待 ≥ 120s 跨 ≥ 20 次 Attempt、连续 ≥ 7 天，**或** 14 天窗口内 CPU/GPU 利用率 ≥ 90% 的时间占比 ≥ 30%——**并**附"远程臂 ≥ 单机基线"的书面对比；书面的已批准云 worker 预算（named owner、cap、expiry）仅是**有界对照的资金启用项**，**不能**替代 GAP-7 第二方评审，也不能替代 §12 四条件清单。D2 需第二方评审通过的 custody 设计 + 一次留痕撤销演练（fence → 在途 Attempt 转 UNKNOWN/quarantine、零遗留凭据、历史 append-only）。D3 的上游验收已满足，触发器变为书面 host-routing 设计评审（证明宿主偏好不能削弱路由 enforcement）+ 明确 `locality` 保持 model-call-only。D4（远程验证计入 M4 门禁）默认 NO：需 pinned image 试验 ≥ 20 任务本地复验 **100%** 判定一致、**0** 未解释漂移。D5 默认维持"`leader.py` 无跨主机 epoch"，除非有带日期的跨主机时钟漂移测量且 TTL 裕度超评审系数。D6（C-lite 流式）需 B canary ≥ 30 天或 ≥ 20 任务且成功率不低于基线、人工干预不高于基线，并由 GAP-1 遥测证明流式是限制因素。D7（Option C）需 D1–D6 全绿 + 独立 TLS/token PKI 评审 + firewall/overlay 审计，**即便满足，公网监听仍被禁止**。以上阈值均为 proposal 级评审触发器，非承诺。

**§12 结论与四条件重开清单**：**No change. No public listener.** 重开决策需**全部四条**：① **GAP-1 证据**——满足 D1 数值触发器的、带日期的持续单机争用运行证据工件（单次 wall-clock 数字不合格）；② **第二方威胁模型评审**——对 §6 的独立评审留痕并处置发现（当前 GAP-7 OPEN）；③ **凭据设计**——经评审的 custody/rotation 设计 + 一次留痕撤销演练（D2）；④ **预算批准**——有界试点（云 worker 或等价物）的书面已批准预算，含 named owner、cap、expiry。GAP-4 的真实云派发与 GAP-6 的长时运维数据被定位为**试点期内收集的 pre-implementation/pilot 证据**，不是重开决策的前置条件。

**独立验收**：独立 tester **PASS**——数字/commit 对账（本节后述全部数字与 §12.56/§12.53/§12.54/§12.57 及 RFC §3.3 一致）、GAP 状态一致性、合规边界（proposal-only）、结构与范围均通过；另记录 **5 项非阻断措辞观察**，已由 RFC 的后续修补处理。

**边界与未声称**：GAP-1/GAP-6/GAP-7 仍 **OPEN**；GAP-4 真实云派发 **PENDING**；正式 cloud-vs-mixed 对照 **PENDING**；GitHub Actions 未运行；无实现代码、依赖、Schema 迁移、配置键或监听新增；本节不声称"已批准实施"——RFC 状态仍是待第二方安全评审的 REVIEWED DRAFT。RFC 的复核更新与本报告数字的核对基准是当前工作树（HEAD `85845de`），RFC 改动的持久性以 CEO 提交为准；历史 §12.x 记录保留不删。

**后续更新标记（2026-11-29，见 §12.63/§12.64）**：本节登记时点的两项事实**在其时点成立且保留原文不改**——① 当时 `scripts/m506_pilot.py` 只有 single/mixed 两臂（"无云端臂"）；② GAP-2 的 cloud-vs-mixed 与 GAP-7 的第二方评审状态。同日稍后的 §12.63 为 harness 增加 `cloud`/`hybrid` 两条臂并完成**模型级**云端对照（cloud 8/8、hybrid 6/8、totals $0.002832），但其云端调用经**本地 OpenCode CLI provider**、**不是 TeamCraft cloud transport**，且与 §12.56 本地两臂**不可直接比较**；§12.64 的 RFC §6A 为**模型辅助**红队（17 项发现），**不是人类第二方安全评审**。因此本节的 GAP-2（transport 级正式对照）、GAP-4（真实云派发）与 **GAP-7（OPEN）**状态**均未改变**，§9 条件与 §12 verdict 亦不变。

**后续更新（2026-11-29）**：关于 CI 的“无 E 级证据”表述已由 §12.65 更正（green run 46279978536）。

### 12.59 真实 oMLX 推理端到端（2026-11-29）

**登记口径**：本节登记本地 loopback oMLX 上**首次真实推理请求端到端**的实现、修正历史、三组独立复跑与任务级 E2E，闭环 §12.51 残余风险中"真实 oMLX 服务端到端未验证（PENDING）"里**推理请求**这一项。代码改动三件——`teamcraft/providers.py`（新增 `probe_omlx_inference` 与探针常量）、`.agents/skills/teamcraft/scripts/teamctl.py`（新增 `--inference`/`--inference-model`）、新增 `tests/test_providers_inference.py`——登记时**均未提交**（由 CEO 提交），无 Schema 变更；本次登记仅改动本文档，未 commit/push。§12.25/§12.51 历史记录保留不删改。文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**背景**：M5-01 的 oMLX 探测只能读取 `/v1/models` 目录；按缺陷 D3 的修复口径，目录可读 ≠ 推理可用，`inference_request` 已降级为 `unknown`（§12.51）。要把该事实升级为有证据的判定，需要真实推理探针：实际发起 `chat/completions` 请求，仅在拿到非空补全时判 `supported`。

**实现**：

- `teamcraft/providers.py` 新增 `probe_omlx_inference`：loopback-only、显式空代理、拒绝一切 3xx 重定向（延续 D2/D4 约束）；常量 `INFERENCE_PROBE_MAX_TOKENS = 512`、`INFERENCE_PROBE_TIMEOUT_SECONDS = 90.0`；请求 `temperature=0`。
- 判定：仅 HTTP 200 **且** `message.content` 非空 → `inference_request=supported`；HTTP 200 但 content 为空（含仅 reasoning 的情形）→ `empty_content`、快照 `unhealthy`。
- CLI：`teamctl providers-probe --inference --inference-model ID`，两标志必须成对使用，且 model 必须存在于 catalog 快照中。
- 快照命名：推理结果写入独立的 `omlx-inference` 快照，不污染 catalog 快照 `omlx`。
- 测试：新增 `tests/test_providers_inference.py` 共 20 项。

**首版失败与修正（诚实记录）**：首版探针取 `max_tokens=16`，对真实 reasoning 模型发起请求得到 HTTP 200、`finish_reason=length`、`content=null`（模型仍在 reasoning 阶段，content 未产出）——探针如实报 `unhealthy/empty_content`、`inference_request=unknown`。该判定本身正确（未误报 supported），但预算不满足探针目的；修正为 token 预算 512、超时 90s。

**修复后真实结果（本机 loopback oMLX，两模型）**：

- 开发者首跑：oQ4e 与 4bit 两模型均 HTTP 200、`finish_reason=stop`、`content="OK"`、`inference_request=supported`；oQ4e 快照 digest `f7dd6989…`、4bit `da3126a7…`；4bit 模型加载 31.5s（总 33.1s）。
- CEO 复跑（刷新 bundle 后走 CLI）：oQ4e `e9cca326b038`、4bit `ef62bed5dd7e`（observed_at 不同 → digest 不同，属预期）。
- 独立 tester 复跑：oQ4e `ce3b1656…`（21s）、4bit `b1e3f973…`（23s）；另以 direct POST 独立佐证 HTTP 200 / `stop` / `OK`。
- DB 事件（`provider.capability_probe`）：catalog 快照 `omlx` 的 `inference_request` 仍为 **unknown**（D3 结论未回退，目录事实与推理事实分离）；`omlx-inference` 快照 supported/healthy/ok。

**任务级 E2E（真实推理）**：`python3 scripts/m506_pilot.py --run --task merge_intervals --output /tmp/m506_infer_e2e` → single 臂 1/1（wall 8.792s / generation 8.000s）、mixed 臂 1/1（wall 110.866s / generation 77.810s），truncated 0。

**测试与独立验收**：

- `tests/test_providers_inference.py` **20 OK**；`tests/test_providers_m501.py` **25 OK**；全量 `unittest` **Ran 1784, OK（4 skipped）**。
- 独立 tester **PASS**。非阻断观察：响应凭据扫描仅覆盖 `message.content`（探针不持久化响应文本）；`inference_request=supported` 事实尚未被 Router 消费；CLI 对 unhealthy 推理快照仍 exit 0；冷启动/reasoning 预算是长期风险；探针仅覆盖 omlx provider。

**边界与未声称**：本节不证明推理质量、正确性或稳定性——探针只断言"单次请求拿到非空补全"；冷启动模型加载可能超过 90s 超时，届时探针报 unhealthy/timeout，与 unsupported 的区分仍需运行观察；仅覆盖本地 loopback oMLX，不推广到 Codex/OpenCode/Claude 或任何云端端点；`inference_request=supported` 尚未被 Router 消费；CLI 对 unhealthy 推理快照 exit 0 是探针命令的设计选择；GitHub Actions 未运行；代码在登记时未提交，持久性以 CEO 提交为准；历史 §12.x 记录保留不删。

### 12.60 整体验收总结（2026-11-29）

TeamCraft 2.0 的整体验收总结登记于新文档 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`（与本节同批创建，随本次提交入库），口径为**只汇总既有登记、不新增结论**，如与本文 §12.x 正文冲突以 §12.x 为准；本节不复制其内容，仅登记其位置与口径。

### 12.61 验收补齐：M3/M4/M5-05/M6-02/M6-03（2026-11-29）

**登记口径**：本节只登记本轮由只读 tester 独立给出的验收/复核结论、Owner 接受，以及 CEO 对关键套件的复跑结果；**不改变既有范围**，不放宽 §9.x 的验收标准，也不替代 §12.19–§12.55 的历史记录。除本节、相应 §9.x 行注与 §12.50 末尾一行外，本次不新增验收结论。M3-06 仍为 **Fake Herdr** 口径，真实 Harness E2E 不在本轮声称范围内。

**本轮结论**：

| 里程碑 | 结论 | 证据（tester） |
|---|---|---|
| M3-02 | **PASS** | `test_api_m302` 40/40；独立探针 21/21；读请求全库 digest 不变、NULL 不伪造、长日志截断 |
| M3-03 | **PASS** | `test_api_m303` 44/44；探针 14/14；`after`/`Last-Event-ID` 与 DB 一致、缺口回 `snapshot_required`、重复投递去重 |
| M3-04 | **PASS** | `test_api_m304` 67/67；探针 27/27；幂等冲突 409、无 Key 422、stale 409、DAG 环返回路径、手动 wake 零 prompt、暂停不绕 Leader、运行中变更 `EVIDENCE_STALE`、CLI/API 同转换 |
| M3-05 | **PASS** | `test_web_m305.py` **35 OK**（CEO 复跑）；净化/无 demo/身份不可变/409/一次写入一条 Command；**低危**：Events 视图 seq 徽标停滞（`app.js:1832/1932/1999`），不影响功能收敛 |
| M3-06 | **PASS** | `test_web_m306.py` **20 OK**（真实 Chrome 157，连续两次；CEO 复跑 20 OK）；CLI/Web parity 4/4；Fake Herdr 口径保留 |
| M4-01 | **PASS** | `test_workspaces_m401`；90 个独立反例全过；`../`/绝对路径/symlink/大小写/untracked/rename/staged+unstaged 均按标准 |
| M4-02 | **PASS** | `test_worktrees_m402` + `runtime_adapter_m402`；两 worktree 隔离、失败留脏现场、身份篡改拒绝 |
| M4-03 | **PASS** | `test_verification_m403` + `runtime_adapter_m403` + `storage_migrations_m403`；非零/超时/崩溃/无命令/越权均不 PASS；并发不污染；日志路径受限。M4 合计 **175 passed（+10 subtests）** |
| M5-05 | **Owner 接受** | 轻复核无回归：M5-05 API 8/8 + web 12/12；原始 DB 非空和 360 = API 360（含 1 NULL），NULL 不显示 0；失败尝试计入；`event_id` 可追；wake 2=2。范围仍限静态源码核验（§12.50） |
| M6-02 | **Owner 接受** | `test_web_m602` 17/17；仅 `textContent`、无危险 sink、无原始下载路由、大日志/二进制有提示、commit/evidence 关联在 |
| M6-03 | **PASS（两轮修复后）** | 首轮 FAIL（半包、Bearer 未脱敏）→ 修复 → 复验 FAIL（引号凭据）→ 再修 → 复验 **PASS**；`test_diagnostics_m603.py` **53 OK**（CEO 复跑）；全量 **1816 passed / 4 skipped**；失败注入零残留、并发导出单包 |

**M6-03 两轮修复历史**：首轮独立验收 **FAIL**——导出包为半包（缺清单/完整性收口），且 `Bearer` 凭据未脱敏；修复后复验再次 **FAIL**——带引号的凭据仍可逃逸脱敏规则；再次修复后复验 **PASS**（本轮 `53 OK`，全量 1816 passed / 4 skipped）。本节只登记该历史与最终 PASS，不改变 §12.31 的原始接口记录。

**M6-03 残余（如实登记）**：含字面转义引号的凭据尾部可能逃逸（需凭据本身带引号；可用 `secrets=` 精确擦除）；未闭合短引号原样保留；未加引号且 <8 字符的凭据不脱敏（既定行为）；`token: Bearer "abc"` 输出有孤立引号/双 marker（观感问题，不影响脱敏目标）；进程崩溃可能留 staging 残渣；rename 后无目录 fsync；并发导出时失败方报错而非合并。

**M4 残余**：预先存在的 tracked symlink 指向仓库外时，变更集 Diff Gate 不可见（verifier 可经其写出仍 PASS）；verifier 非 OS 沙箱。

**M5-05 / M6-02 的 Owner 接受依据**：两项均先经 §12.50 的独立复核 PASS（该节当时明确“不构成验收 PASS”），本轮再做无回归轻复核并以 Owner 接受转为验收通过——M5-05 为 API 8/8 + web 12/12，M6-02 为 `test_web_m602` 17/17；**范围仍限于静态源码核验**，未新增真实浏览器交互或真实 Harness 证据。

**M1-07 行**：§9.1 该行此前已改为“已完成并关闭，2026-11-04；证据见 §12.9”；本轮不新增 M1-07 的验收结论。

**低危发现**：M3-05 的 Events 视图 seq 徽标在 `app.js:1832/1932/1999` 处停止刷新（展示层）；tester 判定不影响功能收敛，登记为低危残余，未在本轮修复。

**明确未声称**：真实 Herdr Harness E2E（M3-06 全部 runtime 场景仍走 Fake Herdr；本轮“真实 Chrome 157”仅指浏览器，不是真实 Harness）；GitHub Actions / E 级 CI 未运行；云端派发与云端对照实验未发生；M5-05/M6-02 的结论不超出静态源码核验。

**本次文档变更**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 两个文件（§9.3/§9.4/§9.5/§9.6 行注、§12.50 末尾一行、本节、总结表与状态统计）；未改代码或测试，未 commit/push，历史记录不删改。

### 12.62 M2 补齐、M5-03 验收与 M3-05 徽标修复（2026-11-29）

**登记口径**：本节登记本轮由只读 tester 独立给出的验收结论与 FAIL→修复→PASS 复验历史：M2-01、M2-07、M2-08、M2-09 的本地契约范围补齐，M5-03 的本地范围验收，以及 M3-05 Events seq 徽标修复的收口登记。§9.2/§9.3/§9.5 行注只追加、不删改；历史记录（§12.10、§12.17、§12.18、§12.27、§12.52–§12.54、§12.61）全部保留原文，不放宽既有范围，也不把任何 PENDING 项写成通过。除本节、相应 §9.x 行注、§12.18 末尾后续更新行与总结表外，本次不新增验收结论。`teamcraft/api/web/app.js` 徽标修复、`teamcraft/herdr_adapter.py` 脱敏修复、`tests/test_wake_m209.py`/`tests/test_web_m306.py` 新用例与 `doc/M2_07_FAULT_MATRIX.md` 均为 peer 交付物，本节仅引用登记、不代改；未 commit/push。

**本轮结论**（只读 tester 独立验收，2026-11-29）：

| 项 | 结论 | 证据 |
|---|---|---|
| M2-08 | **PASS** | `test_ceo_initialization_m208.py` 49+5 与 `test_ceo_protocol_m108.py` 9 全绿；Skill/协议缺失/hash/版本阻断并产事件、claim 后不轮换 nonce、submitted 无重发 fenced 对账、空 session 保持 UNKNOWN、有界核对 |
| M2-09 | **PASS（本地契约范围）** | `test_wake_m209.py` 12；73/73 指定测试 + 54/54 独立反例；合并/游标/幂等/UNKNOWN 不盲重发；真实重启恢复与 CEO ack 仍 **PENDING** |
| M5-03 | **PASS（本地范围）** | `test_wake_m503.py` + `test_escalation_m503.py`；预算/升级/UNKNOWN/NULL 语义；**云端正向派发仍 PENDING** |
| M2-01 | **FAIL → 修复 → PASS** | 首轮 `command_failed` 回显原始 stderr；修复：脱敏 + ≤200B 摘要 + lenient 解码、保留 exit code；复验 14 tests、12 项反例（消息 ≤217B、无凭据泄漏、无二次异常） |
| M2-07 | **FAIL → 补齐 → PASS** | 首轮缺六字段矩阵、映射不实、缺 sending→unknown；交付 `doc/M2_07_FAULT_MATRIX.md`（23 行六字段、75 个 `class::test` 节点全部实跑通过，纠正 events_m204/重复 completed/Wake 命令链，Approval 写入崩溃与 Verifier 进程崩溃标 `NO AUTOMATED EVIDENCE`）+ `test_wake_m209.py` 新用例（sending→unknown：不自动重发、admission 拒绝、单 Command/单事件、重复 recovery no-op、显式对账一次结清）；复验 PASS（12 tests、18 套件） |
| M3-05 徽标 | **低危 → 修复 → PASS** | `app.js` 改为节点引用 + `refreshSeqBadge`/`refreshStreamSpinner`，随 `state.lastSeq` 更新并清理；`test_web_m306.py` 新增真实 Chrome 断言；复验 35/35 + 21/21（Chrome 158，两次），13/13 反例（徽标==SQLite 游标、推高游标、断开移除、无 JS 错误） |

**M2-01 FAIL→修复→PASS 历史**：首轮独立验收 **FAIL**——`command_failed` 回显原始 stderr，存在凭据/敏感输出外泄风险。修复为对 stderr 做脱敏 + ≤200B 摘要 + lenient 解码，并保持 exit code 语义不变。复验 `tests/test_herdr_adapter.py` **14 tests OK**、12 项独立反例全过（失败消息 ≤217B、无凭据泄漏、无二次异常）。§12.10 历史契约记录保留原文不变。

**M2-07 FAIL→补齐→PASS 历史**：首轮独立验收 **FAIL**——缺六字段矩阵、§12.18 部分“场景→证据”映射不实、缺 sending→unknown 场景。本轮交付 **`doc/M2_07_FAULT_MATRIX.md`**（离线证据矩阵修订版：**23 行六字段**；**75 个 `class::test` 证据节点**全部在本机 Python 3.13.14 / pytest 9.1.1 实跑通过，未跑通的用例不得列入；纠正 `events_m204`、重复 completed 与 Wake 命令链的原映射；**“Approval 写入崩溃”与“Verifier 进程崩溃”两个窗口标 `NO AUTOMATED EVIDENCE`——该标记不是通过**，只是如实登记无直接自动化证据及现有相邻约束）。同时在 `tests/test_wake_m209.py` 新增 **sending→unknown** 用例（中断后不自动重发、admission 拒绝重复投递、单 Command/单事件、重复 recovery no-op、显式对账一次结清）。复验 **PASS**：`tests/test_wake_m209.py` **12 tests OK**、相关 **18 套件**全绿。§12.18 原文与历史快照保留不改；其故障注入映射以 `doc/M2_07_FAULT_MATRIX.md` 修订为准（见 §12.18 末尾后续更新行）。

**M3-05 Events seq 徽标修复历史**：§12.61 曾登记低危发现——Events 视图 seq 徽标在 `app.js:1832/1932/1999` 处停滞（展示层，不影响功能收敛）。本轮修复：`teamcraft/api/web/app.js` 改为 DOM 节点引用 + `refreshSeqBadge`/`refreshStreamSpinner`，徽标与流式行随 `state.lastSeq` 实时刷新、视图切换时清理引用；`tests/test_web_m306.py` 新增真实 Chrome 断言覆盖徽标行为。复验 `test_web_m305.py` **35/35** + `test_web_m306.py` **21/21**（真实 Chrome 158，连续两次），**13/13** 独立反例全过（徽标 == SQLite `events.seq` 游标、游标推高时徽标前进、断开后徽标移除、无 JS 错误）。§12.61 的低危登记保留原文；该项自低危残余收口为“徽标已修复”。

**M2-08/M2-09/M5-03 登记说明**：M2-08 与 M2-09 的 PASS 覆盖本地契约范围——Skill/协议缺失、hash 不符、版本不兼容均阻断派工并产事件；claim 后不轮换 nonce；`submitted` 只能经显式、无重发的 fenced 对账确认旧 Prompt Command；空 Session 保持 UNKNOWN；核对有界；Wake 合并/游标/幂等/UNKNOWN 不盲重发。M2-09 的**真实重启恢复与 CEO ack 仍 PENDING**（§12.17/§12.54 原文不改，`ceo_acknowledged=false`）；auto-start 保持关闭。M5-03 的 PASS 覆盖本地范围——预算拒绝、升级事件、UNKNOWN 与 NULL 语义（`test_wake_m503.py` + `test_escalation_m503.py`）；**云端正向派发仍 PENDING**（§12.27/§12.52 原文不改）；CEO ack 未发生。M2-07 的六字段矩阵仍属离线/Mock/Fake 证据，其两个 `NO AUTOMATED EVIDENCE` 窗口未闭合。

**本地定点复跑（本轮文档侧，2026-11-29）**：`test_herdr_adapter.py` 14 OK、`test_wake_m209.py` 12 OK、`test_ceo_initialization_m208.py` 49 OK、`test_ceo_protocol_m108.py` 9 OK、`test_wake_m503.py` 32 OK、`test_escalation_m503.py` 30 OK（`python3 -B -m unittest`，退出码均 0），与上表 tester 数字一致；Chrome 套件（`test_web_m305.py`/`test_web_m306.py`）文档侧未复跑，35/35 + 21/21 与 13/13 反例以只读 tester 记录为准。

**范围声明**：M2-09 实机重启恢复与 CEO ack 仍 **PENDING**；M5-03 云端正向派发仍 **PENDING**；M3-06 仍为 **Fake Herdr**（非真实 Harness E2E）；可信宿主回执、reset 后真实首次启动、Codex/OpenCode 实机初始化维持 §12.17/§12.18 的**未验证**口径。

**明确未声称**：本轮不声称**真实 Herdr Harness E2E**、**GitHub Actions / E 级 CI**、**云端**能力成立；Mock/Fake 与真实外部副作用继续分栏（第 10 节第 17 条）；未知 Token 用量维持 NULL，不写 0。

**本次文档变更**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 两个文件（§9.2/§9.3/§9.5 行注、§12.18 末尾后续更新行、本节、总结表与状态统计 27/34→**32/34**）；未改代码、测试或矩阵文档，未 commit/push，历史记录不删改。

### 12.63 M5-06 云端/混合臂（2026-11-29）

**登记口径**：本节登记 `scripts/m506_pilot.py` 新增的两条云端相关臂 `cloud` 与 `hybrid`、其最终实跑与只读 tester 的独立验收。代码 3 件（`scripts/m506_pilot.py`、`scripts/m506_tasks.json`、`tests/test_m506_pilot.py`）在登记时**未提交**（由 CEO 提交）；本次登记仅改动 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`，未 commit/push，未改任何代码、测试或 RFC。§12.29/§12.56 历史记录保留不删改。本文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**先声明的口径（不可省略）**：本节的"云端"是**经本地 OpenCode CLI provider**（`opencode run --format json`，计费到 OpenCode 账号）调用 `deepseek/deepseek-flash`，**不是 TeamCraft cloud transport**——仓库内仍无出站云客户端，scheduler 的 `cloud_transport_unavailable` 与 §12.52/§12.56 的"云端正向派发 PENDING"均未因此改变；TeamCraft **未强制**该云预算（`budget_enforced_by_teamcraft=false`）；本组数字**不可**与 §12.56 本地两臂直接比较。M5-06 完成的是**模型级**对照（不同模型在同一任务集/同一验收上的成功率、耗时与成本），不是 transport 级对照。

**实现**：

- **新臂**：在既有 `ARMS = ("single","mixed")` 之外新增 `CLOUD_ARMS = ("cloud","hybrid")`，`VALID_ARMS` 为四臂；CLI `--arms` 接受 `single,mixed,cloud,hybrid`，**默认仍是 `single,mixed`**（默认行为不变），`--cloud-model` 指定云端模型 id（默认 `deepseek/deepseek-flash`）。
- **cloud 臂**：8 个任务全部走云端模型；**hybrid 臂**：`teamcraft.router`（库级消费，`high_risk_min_assurance=2`）逐任务按声明风险/标签选择——normal → 本地 `Qwen3.8-Flash-Next-4bit-mtp`，high → 云端。
- **CLI 路径**：`opencode run --format json`，二进制经 `PATH` 或 `OPENCODE_BIN` 解析；调用在**全新空临时目录**（`m506-cloud-*`）内执行、**不带 `--auto`**、harness 不写仓库文件；仅保留 text 部分作为候选答案（脱敏 + 大小上限 `MAX_CLOUD_DETAIL=800`/`MAX_CONTENT_BYTES`），JSONL 解析取最终 `step_finish` 事件的 token 与 cost。
- **云端 provider 快照**：harness 构造目录项 `provider=opencode-cloud`、`harness=opencode-cloud-cli`、`locality=cloud`、`assurance=3`、`cost_rank=2`、`source=pilot_catalog`（**非探针**，`snapshot_is_probe=false`）——与 §12.51/§12.57 的真实探针快照分栏，不冒充探测结果。
- **结果字段（新增）**：任务级 `provenance`（`opencode_provider` / `local_endpoint`）、`locality`、`snapshot_source`、`cloud_cost_usd`、`reason_code`、`decision_digest`、`content_sha256`/`content_bytes`/`content_truncated`；arm/totals 层新增 `cloud_calls`、`local_calls`、`cloud_cost_usd`、`cloud_cost_known`/`cloud_cost_missing`。`results.json` 的 `cloud` 块固定记录 `teamcraft_cloud_transport=false`、`budget_enforced_by_teamcraft=false`、`temperature_enforced=false`、`model_version_pinned=false`。云端 `generation_seconds` 为 `n/a`（JSONL 契约不上报分段生成时长），`wall_seconds` 为端到端 CLI 调用时间。
- **成本**：`cloud_cost_usd` 为 provider 自报的 per-step USD 成本；provider 未上报时计 `cloud_cost_missing` 而非补 0；OpenCode/provider 账单仍是权威（TeamCraft 不复核、不强制）。
- **失败任务保留**：`--run` 对任务级失败仍退出 0（加 `--strict` 才返回 3，基础设施失败恒非零），失败行连同 `finish_reason`、`error`、`content_empty` 留在 `results.json`/`summary.md`；Router 拒绝记为 `router_refused`，不做静默回退。

**最终实跑**（`/tmp/m506_cloud_20261129T102200Z`，`generated_at 2026-11-29T10:22:00Z`，`harness_sha256=38b949b992328437b63978843e07c9e5cd2e4fa8d44f1d51bede0061913af3e4`，`tasks_sha256=c677b60c…`，max_tokens=8192、每 (arm, task) N=1、本地 temperature=0.0、云端 temperature 未强制）：

| 臂 | 成功 | wall_model_s | generation_s | tokens p/c/r | local/cloud calls | cloud_cost_usd | 截断 |
|---|---|---|---|---|---|---|---|
| **cloud** | **8/8**（1.000） | **23.627** | n/a（契约不上报） | **1566 / 840 / 2631** | 0 / **8** | **$0.002482** | 0 |
| **hybrid** | **6/8**（0.750） | **468.948** | 461.230 | **1351 / 24045 / 23710** | 6 / **2** | **$0.000350** | **2**（本地 4bit：`parse_csv_line`、`top_k_frequent`，`finish_reason=length` 且内容为空） |

- **Totals**：local_calls **6** / cloud_calls **10**，`cloud_cost_usd` **$0.002832**（`cloud_cost_known=10`、`cloud_cost_missing=0`）。
- **对账**：arm 级 $0.002482 + $0.000350 = $0.002832 与 totals 字段一致；按原始 per-step 值求和为 **0.002832090**，与四舍五入到 6 位的字段差 **9e-08 < 1e-6**；`local_calls + cloud_calls = 16 = totals.executed`。
- **Router 决策分布**：cloud 臂 8 次全部选中云端（6× `selected_deterministic_best` normal + 2× `selected_high_risk_assurance` high）；hybrid 臂 6× normal → 本地 4bit（`selected_local_first`）、2× high → 云端（`selected_high_risk_assurance`）；两臂 `router_refused` 均为 0。
- **同日早期一轮（留历史，不作验收证据）**：`/tmp/m506_cloud_20261129T100531Z`（`harness_sha256=f806a039…`）cloud 8/8、wall 25.462s、tokens 5994/1040/1733、$0.002720；hybrid 6/8、wall 464.476s、$0.000357；totals $0.003077。该轮与最终轮 harness sha 不同、云端 prompt token 记账口径不同（最终轮 totals 另带 `known/missing` 计数），本轮未做逐项差分，故仅作历史保留，引用 M5-06 云端数字必须用最终轮。

**限制（六条，引用上述数字时必须一并引用；harness `CLOUD_LIMITATIONS` 已内嵌于 `summary.md`/`results.json`）**：

1. 云端调用经**本地 OpenCode CLI provider**，**不是 TeamCraft cloud transport**：不经 TeamCraft 的 transport、重试或能力路径，不计为 TeamCraft 的云端 E 级证据。
2. **TeamCraft 未强制预算**：`cloud_cost_usd` 只是 provider 自报值，可能缺失（此时计入 `cloud_cost_missing`）；权威以 OpenCode/provider 账单为准。
3. **云端 temperature 未强制**：harness 不向 `opencode run` 传温度参数，由 provider/config 默认决定；本地臂为 temperature=0.0，两种协议不同构。
4. **模型版本未 pin**：记录的 `model` 是请求用的 `deepseek/deepseek-flash` id，provider 可解析到不同底层快照（`model_version_pinned=false`）；模型更新可致结果漂移。
5. **与 §12.56 本地两臂不可直接比较**：harness/协议不同（OpenCode CLI agent vs 裸 Chat Completions）、云端温度未强制、prompt/system 上下文不同；只能作为独立的诊断对照臂，不得写成百分比收益。
6. **N=1、无统计显著性**：每 (arm, task) 单次运行，单机、本地臂 loopback-only；失败任务保留（hybrid 2 例失败）说明的是本地 4bit 截断，不构成任何显著性结论。

**测试数字与独立验收**：

- `tests/test_m506_pilot.py`：本节撰写者在含上述未提交工件的工作树复跑 `python3 -B -m unittest` → **Ran 83 tests, OK**（exit 0，1.563s）；只读 tester 的 pytest 记录 **83 passed + 57 subtests**。
- 全量 `tests/`：开发者报告 **1845 tests**；只读 tester pytest **1841 passed / 4 skipped（+724 subtests，合计 1845）**；本节撰写者两次独立复跑 `python3 -B -m unittest discover -s tests` → **Ran 1845 tests, OK (skipped=4)**，exit 0（482.252s 与 445.034s），三处口径一致。
- harness 完整性：最终一轮 `harness_sha256` 与登记时工作树 `scripts/m506_pilot.py` 的 SHA-256 逐字节一致（`38b949b9…`），`scripts/m506_tasks.json` 与 `tasks_sha256`（`c677b60c…`）一致。
- 只读独立 tester **PASS**（数字/成本对账、限制披露与"非 transport"口径均通过）。

**边界与未声称**：本节**不**声称 TeamCraft 具备云端 transport；**不**声称存在预算强制、温度强制或模型 pin；**不**声称任何成本或成功率收益（"50%"仍只是目标非承诺）；**不**以此关闭 M5-03 的"云端正向派发 PENDING"（§12.27/§12.52 原文不改，云端正向派发指经 TeamCraft 派发路径，本轮未经该路径）；Router 仍是**库级消费**（§12.57 的主 dispatch 接线不含云端候选）；verifier 仍是**正确性守卫而非安全边界**（进程内 `ctypes`/伪造 nonce/excepthook 可绕过，结论仅适用于非对抗性模型输出）；GitHub Actions 未运行；cloud/hybrid 的 provider 快照为 `pilot_catalog` 构造而非探针；登记时代码未提交，上述数字的可复跑基准是**含未提交改动的工作树**，持久性以 CEO 提交为准；§12.29/§12.56 记录保留不删改。

**后续更新（2026-11-29）**：关于 CI 的“无 E 级证据”表述已由 §12.65 更正（green run 46279978536）。

### 12.64 M6-05 §6A 对抗评审（2026-11-29）

**登记口径**：本节登记 `doc/M6_05_REMOTE_MULTI_MACHINE_RFC.md` 新增 **§6A 独立模型辅助对抗评审**及其已采纳的文本修订。RFC 仍是 **proposal-only**：零实现、零网络动作、零公网监听（即使带 flag 也没有）、零新增依赖、对现有模块零改动。RFC 改动在登记时**未提交**（由 CEO 提交）；本次登记仅改动本文件与验收总结文档，未 commit/push。§12.58（同轮 RFC 复核）记录保留不删改。本节由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**Reviewer 身份与性质声明（必须先读）**：reviewer = **`deepseek-flash`**（DeepSeek；与起草/修订本 RFC 的模型**不同厂商**），经 **OpenCode** 在独立会话中执行，输入仅为该 RFC 文档本身。这是一次 **model-assisted 对抗评审，不是人类第二方安全评审**（NOT a human second-party security review）；它用于削减 first-pass 盲点，**不解除任何 gate**：RFC §6A、§3.2 与 §12 三处一致记录 **`GAP-7 remains OPEN`**，§12 重开清单第 2 项（要求**人类/组织**层面的独立评审留痕）**仍未满足**。任何地方不得把 §6A 引用为"第二方安全评审已完成"。

**方法与局限**：逐章红队 §4（选项）、§5（身份与信任边界）、§6（威胁模型）、§7（数据权威）、§8（失败/恢复/迁移），§9–§10 只用于核对条件与触发器是否真的覆盖前文声称。判定标准：*Sufficient* = 点名 enforcement point；*Partial* = 点名机制但未点名施加位置；*Missing* = 文本沉默。局限：**仅文档**——不查代码、不跑系统、无网络动作、无利用尝试、除该文件外无工件访问；severity **以 Option B 或 C 按现文本被实现为条件**，在所选 Option A 下均为潜在项。

**17 项发现的分布与类别**：**9 High / 6 Medium / 2 Low**；按满足度 **11 Partial / 6 Missing**（无 Sufficient）。类别覆盖：SSH 凭据面（F01/F02）、伪造证据与验证完整性/遥测（F03/F04）、git ingest（F05）、时钟与顺序（F06）、DoS（F07）、approval provenance / confused deputy（F08）、Wake 与 dispatch 重放（F09）、路由与 host 偏好 enforcement（F10）、诊断泄漏（F11）、供应链（F12）、身份伪造（F13）、治理范围蔓延（F14）、brief 机密性（F15）、撤销竞态（F16）、denial of wallet（F17）。High 项聚在四个根因：① CEO 侧凭据是唯一实际控制却只被写成 custody 政策而非受限的 per-host forced-command 凭据（F01/F02）；② "远端只返回提案"预设该提案不能改写判定它的规则（F03/F05）；③ 权威边界在路由中**没有 host 维度**、在 ingest 时无 enforcement（F10/F16）；④ 人工审批是最后一道控制但其输入 provenance 未定（F08），且其时序假设只在本地被证明（F09）。

**已采纳的文本修订（写入 RFC）**：

1. **§11 新增 7 条禁令**（各点名来源 finding）：(a) 禁止 SSH agent forwarding、禁止共享 broker key、dispatch 凭据不得能写 protected base 或 tag，每宿主一把独立 forced-command key（F01/F02）；(b) 验证输入不得来自返回分支——tests、verifier 代码、harness 配置与 lockfile 一律读 pinned CEO base，触及它们的 diff 属高风险且需人工评审（F03）；(c) 禁止对 ingest 的 ref 做递归 submodule fetch、禁止 hook 执行、禁止无界 object/ref 尺寸（F05）；(d) 任何 host preference、路由覆盖或操作者便利**不得推翻 router 决策**，且在 D3 的 host-locality enforcement 经评审前，带高风险标签的任务不得远程派发（F10）；(e) 远程提供的 prose 或图片不得渲染为 approval 内容，审批面只显示本地计算的 commit/diff digest（F08）；(f) 禁止远程触发 Wake，且缺本地 mint 幂等元组（attempt id + task version + brief digest + leader epoch）的 dispatch 不得存在（F09）；(g) 禁止未 pin 的远程安装与 pipe-to-shell bootstrap，enrolled 工具链须以 image digest + hash-locked 依赖证明（F12）。
2. **§10 D2 强化**：密钥须 per-host、forced-command、不能写 protected base/tag、禁用 agent forwarding（F01/F02），验收仍需第二方评审过的 custody 设计 + 一次留痕撤销演练。
3. 其余 gate 扩展：**D4** 增加"工具链由 pinned image digest + hash-locked 依赖 + 认证 bootstrap 证明"（F12）；**新增 D8** 收集不属于 D2/D4 的远程 **ingest 完整性**演练（重放 dispatch 被拒、fence 后 ingest 被拒、验证输入 pinning 演示、脱敏覆盖 host 标识符与远程路径、per-host attempt/cost 台账、并发与 SSH 超时有界；F05/F07/F09/F11/F16/F17）；**D7** 增加单次使用 enrolment 与克隆身份测试（F13），且满足全部条件仍禁止公网监听。
4. **§7 规则 3–4**：brief digest 只证明**完整性不证明机密性**（F15），brief 内容须保持无密钥；远程 logs/usage 是**不可信注记而非证据**（F04）；ingest 顺序采用 **CEO-local 单调序列**，远程时间戳永不参与排序（F06）。
5. **§8/§9 的指针与登记面**：§6A 每条发现均带 RFC 章节指针（指向 §4/§5/§6/§7/§8/§10 的具体条款，例如 F16→§8 的失败与恢复、F08→§9 condition 5），§6 头部新增指向 §6A 的说明块（明确 **T1–T9 不被替换**，§6A 是扩展而非改写），头部 Status/Review log、§3.2 GAP-7 行与 §12 同步登记本次评审。本轮**未改写 §8/§9 的条件本身**（§9 六条件的重算属同轮 §12.58 复核，判定不变）。
6. **未采纳为新文本者**：F07/F11/F17 记为 D8 演练（演练只有做与没做）；F13 写入 D7；**F14 不新增任何文本**——为一个已被拒绝的选项再加成本上限，会误导其接近批准。

**GAP-7 与结论不变**：§3.2、§6A、§12 三处一致记录 **`GAP-7 remains OPEN`**（"模型不是第二方人类评审者"）；§12 verdict 仍为 **No change. No public listener.**，推荐仍是 **Option A**。§6A 使 B/C 比 §4 原述更贵（F01–F03、F16 描述的是首次派发前必须**建成并测过**的控制，不是 runbook 句子），但没有使 Option A 变差，因此强化了而非改变了原推荐。

**独立验收**：只读 tester **PASS**（发现计数与分布、§11 七条禁令与 D2/D4/D7/D8 落地位置、GAP-7 口径、proposal-only 合规边界均通过），另给出 **5 项非阻断**观察。其中一项是章节对位问题：**F08 的定位列引用"§9 condition 5"，而 §9 条件 5 讲的是"无已批准凭据方案"，approval 内容 provenance 实际对应条件 4（GAP-7）语境**——属引用对位偏差，不改变该发现的实质与安全结论；其余 4 项同为措辞/引用层面观察，以 tester 记录为准，本节不代其复述细节，亦未在本轮修改 RFC。

**边界与未声称**：本节不声称实施任何远程/多机能力，不声称存在公网监听、凭据、依赖或代码改动（本轮 RFC 文本之外零改动）；**不**声称 §6 威胁模型已通过第二方安全评审——GAP-7 OPEN，任何实现之前仍需**人类**第二方评审留痕并处置发现；不声称 §11 新禁令已被实现或已被测试——它们是 RFC 层面的文本约束，其 enforcement 仍待 D2/D3/D4/D7/D8 证据；severity 为条件性判定（B/C 若被实现），Option A 下均为潜在；§6A 为文档级红队（无代码检查、无运行系统、无利用尝试）；GAP-1/GAP-6 仍 OPEN、GAP-4 云端正向派发仍 PENDING、GitHub Actions 未运行；RFC 改动的持久性以 CEO 提交为准；§12.58 及更早记录保留不删改。

**本次文档变更（M5-06 云端臂与 §6A 登记轮，2026-11-29）**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 两个文件（§9.5 M5-06 行注、§9.6 M6-05 行注、新增 §12.63 与 §12.64、验收总结表的 M5-06/M6-05 行、图例与状态统计 32/34→**34/34（含范围限定）**、§3 PENDING 清单的口径补注）；**§3 的 PENDING/OPEN 条目一条未删除**；未改代码、测试或 RFC，未 commit/push，历史记录不删改。**统计口径**：34/34 指**里程碑交付验收**（每项都有独立 tester PASS、Owner 接受或 RFC/proposal-only 范围的复核结论），**不代表**外部条件已完成——TeamCraft 云端 transport、GitHub Actions / E 级 CI、人类第二方威胁评审（GAP-7）、真实 Herdr Harness E2E、CEO ack、真实重启恢复等仍未完成，全部保留在 §3 清单中。

**后续更新（2026-11-29）**：关于 CI 的“无 E 级证据”表述已由 §12.65 更正（green run 46279978536）。

### 12.65 GitHub Actions CI 恢复与首个全绿（2026-11-29）

**登记口径**：本节登记本仓库 GitHub Actions CI 的**既有事实**、M3-06 浏览器用例在 CI 上的竞态失败与其修复、CI 覆盖在"本轮误改"之后的恢复与扩展，以及**首个 4/4 全绿 run `46279978536`**。证据来源：`gh` CLI 对 GitHub API 的**只读**查询（`gh run list`/`gh run view`、`actions/workflows/404607146/runs`、`--log`/`--log-failed`、`branches/main/protection`），以及本地工作树对 `.github/workflows/ci.yml`、`tests/test_web_m306.py` 与 `git log` 的检视。本节**未复跑**本地全量或浏览器套件；**仅改动 `doc/TEAMCRAFT_2_0_M0_REVIEW.md` 与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md` 两个文件，未 commit/push**；历史 §12.x 记录与各里程碑验收结论一条不删。本文档由本地 oMLX `Qwen3.8-Flash-Next-oQ4e-mtp` 撰写。

**更正声明（本节首要目的；关于 CI 的事实以本节为准）**：此前 §12.58/§12.63/§12.64 以及验收总结文档 §1 图例 E 行与 §3 清单中"M2–M6 无 E 级证据""GitHub Actions 未运行／未在本工作树运行"的表述**不准确**。事实是：本仓库**一直有 CI**——workflow **`CI`（id `404607146`，状态 active）**，触发为 `push`（`branches: ["**"]`，即全分支）+ `pull_request` + `workflow_dispatch`，自 **2026-11-02** 起持续运行：该 workflow 的**首个 run 是 `41461763132` @ `acfe9c9`（2026-11-02T14:25:10Z，failure）**，即 §12.7 已登记的 M1-07 门禁首跑；截至本节登记累计 **126 次运行（success 66 / failure 59 / cancelled 1）**。因此准确的说法是：**M2–M6 的里程碑验收是在本地证据基础上做出、当时未把 CI 结果纳入验收证据链**，而**不是**"仓库没有 CI"或"CI 未运行"。历史行文中"GitHub Actions 未在本工作树运行"一类句子按各自登记时点**原文保留、不删除**，但**统一以本节的更正为准**；此后引用 CI 时不得再写"无 E 级 CI"。同时必须保留另一侧边界：CI 全绿**只是测试级证据**，不构成真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用的证据（见下文"E 级范围与未覆盖项"）。

**历史运行（workflow `CI` / `404607146`，均为 `push` 事件、`main` 分支；时间 UTC）**：

| Run | head | 起 | 结论 | 关键事实 |
|---|---|---|---|---|
| `41461763132` | `acfe9c9` | 2026-11-02 14:25:10 | **failure** | 该 workflow 首跑（引入 M1-07 的 Python 3.10/Linux 门禁）；失败与根因修复为历史记录，见 §12.7 |
| `46108778804` | `1904ed6` | 2026-11-28 04:42:21 | failure | §12.52 登记轮（"docs: record M5-03 deferred verification results"）——同一时段 CI 仍在使用 |
| `46110864888`、`46113975546`、`46121850508`、`46151715834`、`46161304424` | `ff5393e`、`08e4308`、`d19c10a`、`10323d8`、`85845de` | 2026-11-28 05:10–15:42 | success | §12.53–§12.57 登记轮的对应提交**全部经过 CI 并通过**；这些节当时写"GitHub Actions 未运行"，属失实表述，由本节更正 |
| `46208547145` | `065091a` | 2026-11-29 00:53:18 | **failure** | macOS 3.13 腿失败：`test_web_m306.M306BackendRestartTests.test_restart_converges_without_duplicate_commands_or_wakes` → `AssertionError: 'ok' != 'no-option:08c45da1-…'`（选项尚未填充即执行选择）；`Ran 1764 tests`、`FAILED (failures=1, skipped=5)`；ubuntu 3.10 腿 success |
| `46224223842` | `5283671` | 2026-11-29 04:18:31 | success | 11m50s（§12.59 真实 oMLX 推理探针 + 验收总结轮） |
| `46237693306` | `a1e29b2` | 2026-11-29 07:22:24 | success | 11m28s（§12.61 轮：M6-03 原子导出与脱敏 + 验收补齐） |
| `46247767303` | `cfc8d39` | 2026-11-29 09:30:49 | success | 12m15s（§12.62 轮：M2-01/M2-07/M2-08/M2-09/M5-03 补齐与 M3-05 徽标修复） |
| `46258065509` | `9dfad6f` | 2026-11-29 11:36:16 | **failure** | macOS 3.13 腿失败：`test_web_m306.M306AuthAndServerAbsenceTests.test_server_absence_is_a_distinct_state_and_recovers`（`tests/test_web_m306.py:1573`）→ `AssertionError: '' not found in []`；`Ran 1845 tests in 609.959s`、`FAILED (failures=1, skipped=5)`；ubuntu 3.10（M1-07 gate）腿 success |
| `46278136935` | `fe33801` | 2026-11-29 15:23:20（15:24:49 终止） | **cancelled** | 本轮误改后的 run：job 名回退为 `test (ubuntu-latest, Python 3.10)`（无 M1-07 gate 标注）、`test (macos-14, Python 3.13)`、`test (ubuntu-latest, Python 3.13)`，三条 test 腿全部 cancelled，仅 `package` success |
| `46279978536` | `e98e74b` | 2026-11-29 15:43:09（15:55:41 完成） | **success** | **首个 4/4 全绿**，明细见下节 |

**失败根因（`46258065509`，及同族的 `46208547145`）**：`M306AuthAndServerAbsenceTests` 的 `project_id` 是**空串**（该用例本身验证"无项目／服务缺席"的诚实空态），而等待条件写成对 `optionValues()` 求 `indexOf("")`——空串在**任何**数组（含空数组 `[]`）中都能命中，条件恒真、等待立刻返回；此时 `loadProjects()` 正在清空 `<select>`，于是最终断言 `assertIn(self.project_id, json.loads(self.page.rpc("optionValues")))` 恰好读到清空后的瞬时 `[]`，在 macOS runner 上稳定失败（`'' not found in []`）。同一族竞态在 `46208547145` 表现为选项尚未填充就执行选择：`'ok' != 'no-option:<uuid>'`。两者均为**测试等待条件的缺陷**，不是产品行为回归（同期 ubuntu 3.10 腿均通过）。

**修复内容（peer 交付物，本节仅登记引用，未代改）**：`tests/test_web_m306.py` 引入**有界轮询**辅助——`_wait_option_value(expected, *, timeout=25.0, …)`（该文件 1439 行，用于 1390/1568/1623）与 `_wait_banner(fragment, *, …)`（1462 行，用于 1601/2099/2192），把等待条件改为"选项里真的出现目标值 / 目标横幅真的出现"，取代恒真的 `indexOf("")`；空串场景由此获得真实等待上界而非立即通过。修复随提交 **`e98e74b`**（"fix: stabilize M3-06 select race; restore full CI coverage"）入库。修复轮报告的本地 E2E 为 `tests/test_web_m306.py` **21/21**（与 §12.62 的 21 项口径一致）——**该数字为修复轮口径，本节未复跑浏览器套件**；CI 侧的真实执行情况见下节。

**CI 覆盖的恢复与扩展（`fe33801` 误改 → `e98e74b` 恢复并保留扩展）**：

- **`fe33801` 的误改项，已由 `e98e74b` 恢复**：`on.push.branches` 由 `["**"]`（全分支）收窄为 `[main]`；ubuntu 3.10 腿的 `required: mandatory` 与 job 名中的 `(M1-07 gate)` 标注被删除（job 名回退为 `test (<os>, Python <x.y>)`）；`macos-latest` 被写成 `macos-14`；`Package install check` 与 `Installer smoke (isolated target)` 两步被删除；core/skill 套件从 `python -B -m unittest discover … -v` 退化为非 `-B`、非 verbose，安装由 `pip install '.[test]'` 改为 `pip install -e ".[test]"`。
- **恢复后的三条 test 腿**：**ubuntu-latest + Python 3.10 = mandatory（M1-07 gate）**、**macos-latest + Python 3.13 = baseline**、**ubuntu-latest + Python 3.13 = baseline**（第三条为本轮新增，误改前的基线只有 Linux/3.10 mandatory 与 macOS/3.13 baseline）。
- **保留并新增的打包面**：**`package` job**（ubuntu-latest / Python 3.13）——`python -m build` 产出 sdist + wheel，断言 wheel 内含 `teamcraft/api/web/index.html`、`teamcraft/api/web/app.js`、`teamcraft/api/web/style.css` 与 LICENSE，并跑 `test_bundle_m405.py` 离线 bundle 测试；`permissions: contents: read` 与 `concurrency`（`cancel-in-progress: true`）亦为 `fe33801` 引入、`e98e74b` 保留。
- **每条 test 腿的步骤序列**：`pip install '.[test]'` → 全量 unittest（`tests/`）→ Skill 契约套件（`.agents/skills/teamcraft/tests`）→ Package install check（干净目录导入安装态包并断言 `SCHEMA_VERSION`）→ 隔离目标 Installer smoke（`--dry-run` + 真实安装 + `teamctl.py`/`SKILL.md` 存在 + 安装后 skill 套件复跑）→ `python -m compileall -q teamcraft` → `git diff --check`。

**Green run `46279978536`（首个 4/4 全绿）**：workflow `CI`（`404607146`）、event `push`、branch `main`、head `e98e74b`；`2026-11-29T15:43:09Z` 起、`15:55:41Z` 完成（整 run 12m32s），结论 **success**；<https://github.com/DiQiTech-AI/teamcraft/actions/runs/46279978536>

| Job | 结论 | 耗时 | 日志内记录 |
|---|---|---|---|
| `ubuntu-latest / Python 3.10 (M1-07 gate)` | success | **5m02s** | 全量 `Ran 1845 tests in 264.207s` → **`OK (skipped=7)`**；Skill 套件 `Ran 95 tests` → `OK`（Skill contract 步骤与 Installer smoke 内各一次）；`test_web_m306.py` **21 项全部启动、0 失败、0 skip** |
| `ubuntu-latest / Python 3.13 (baseline)` | success | **4m41s** | 全量 `Ran 1845 tests in 248.884s` → **`OK (skipped=7)`**；Skill `Ran 95 tests OK` ×2；`test_web_m306.py` **21 项启动、0 失败** |
| `macos-latest / Python 3.13 (baseline)` | success | **12m26s** | 全量 `Ran 1845 tests in 688.696s` → **`OK (skipped=5)`**；Skill `Ran 95 tests OK` ×2；`test_web_m306.py` **21 项全部启动、0 失败、0 skip** |
| `package (ubuntu-latest, Python 3.13)` | success | **11s** | sdist + wheel 构建、web 资产与 LICENSE 断言通过、`test_bundle_m405.py` → `OK` |

合计 **4/4 jobs success**；单 job 耗时按 API `startedAt`→`completedAt` 相减。此前 `46224223842`/`46237693306`/`46247767303` 三次成功 run 是**两腿**矩阵时代（Linux/3.10 mandatory + macOS/3.13 baseline）的全绿；`46279978536` 是**三条 test 腿 + package** 四 job 结构下的首个全绿。

**E 级范围与未覆盖项（必须与"全绿"一并引用）**：

- **CI 证明什么**：完整 unittest（**1845 项**）+ Skill 契约套件（**95 项**）在 **3 个 GitHub-hosted runner**（ubuntu 3.10、ubuntu 3.13、macOS 3.13）上通过；包与安装在干净环境可安装、可导入、可用；M3-06 的 Chromium E2E 套件在**三条腿上均实际执行**（各 21 项、0 失败）。这构成**测试级 E 级证据**——"在远端 CI 环境上自动化复现完整离线套件与打包检查"。
- **CI 不证明什么（以下逐项不得由"全绿"推出）**：
  1. **真实 Herdr Harness**——CI 内 M3-06 的全部 runtime 场景仍是 **Fake Herdr**（§12.21/§12.61 口径不变）；真实 Herdr 投递、重启恢复、身份漂移与可信宿主回执仍未验证。
  2. **真实云端 transport**——仓库内仍无出站云客户端，云端正向派发仍 **PENDING**（§12.27/§12.52），transport 级正式 cloud-vs-mixed 对照仍 **PENDING**（§12.56/§12.63）。
  3. **真实 oMLX / OpenCode / Codex / Claude 调用**——CI **不发起任何真实模型请求**：`tests/test_providers_inference.py` 在 CI 上由 loopback 模拟服务器覆盖；§12.59 的真实推理与 §12.63 的云端/混合臂只发生在操作者本机。
  4. **发布**——`package` job **只构建与断言，不发布**：不推 PyPI、不打 tag、不创建 GitHub Release；`doc/RELEASING.md` 规定发布为**人工**动作（Agent/CI 不得 `git tag`、`git push`、`twine upload`、`gh release create`），其 §3 发布门禁不因本节点 CI 全绿而自动满足。
  5. **非 Chromium 引擎（Safari/Firefox）、真实拔线级网络断连、长时运维与多机瓶颈数据（GAP-1/GAP-6）**——维持既有未验证／OPEN 口径。
  6. **门禁强制力**——`main` **未配置 branch protection / required status checks**（GitHub API 对 `branches/main/protection` 返回 `Branch not protected`）。因此 "mandatory" 目前**只是 workflow 内声明**（matrix `required: mandatory` + job 名 `(M1-07 gate)`），**不是 GitHub 侧的强制状态检查**；M1-07 门禁的实际强制力仍依赖流程与人工，属已知残余。
- **全绿 ≠ 零跳过**：CI 上 ubuntu 两条腿 `skipped=7`、macOS 腿 `skipped=5`（例如 live runtime DB 缺席、live bridge／原生会话注册、大小写不敏感卷等场景）；这些 skip **不计为证据**。
- **CI 存在 ≠ CI 一直全绿**：该 workflow 累计 126 次运行中有 **59 次 failure**，失败分散在 2026-11-02 至 11-29 的多个日期；本节的"全绿"仅指 run `46279978536`（及其之前三次两腿全绿）。

**不确定项（如实登记）**：① `46278136935` 被**取消的原因**在 API 中不可见（只有 `conclusion=cancelled`，15:23:20Z 起、15:24:49Z 止）；该时刻之前同一 concurrency group（`CI` × `refs/heads/main`）没有更新的 run（`e98e74b` 的 run 15:43:09Z 才开始），故**可排除 `cancel-in-progress` 并发取代**，最可能是人工取消，但无法由现有证据确证。② "本地 E2E 21/21"为修复轮（peer）报告口径，本节未复跑浏览器套件；CI 侧已逐条核对 ubuntu 3.10 与 macOS 3.13 两腿的 m306 明细（各 21 项启动、0 失败、0 skip），ubuntu 3.13 腿同样核对到 21 项启动、0 失败，但未比对其与另两腿的用例名差异（Python 3.10 的 verbose 输出不含方法全名）。③ CI 上的 skip 计数（7/5）与本地登记的 `skipped=4` 不一致，本节未逐项核对差异原因，不据此得出新结论。④ 本节全部 CI 数字来自 GitHub API 的只读查询，属**外部系统的当时状态**；若 run 记录被删除或仓库迁移，需重新取证。

**本次文档变更**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md`（新增本节，并在 §12.58、§12.63、§12.64 各追加一行后续更新标记）与 `doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`（§1 图例 E 行、§2.6 统计备注、§3 的"GitHub Actions / E 级 CI"行、§4 新增 CI 取证命令行与 §5 的范围限定改述）；**未改代码、测试、README 或 `.github/workflows/`**；未 commit/push；历史 §12.x 记录与各里程碑验收结论一条未删改。

**后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。

### 12.66 Lane A–E 后 2.0 工作流实现与验证登记（2026-12-17）

**登记口径**：本节登记 2026-12-11 至 2026-12-16 已合入并推送的 Lane A–E 后 2.0 工作流（Codex/OpenCode 用量计量、终结采集、云预留与 scheduled transport、CEO 云决策代码、worker 停稳 Wake、Usage API strict 投影）的实现、提交与验证状态。证据基准为当前 `main` HEAD `3648f3c`（工作树干净，`main == origin/main`）的代码、测试与提交记录，`.teamcraft/laneE_review.md`、`.teamcraft/laneE_real_validation.md`、`.teamcraft/laneE_v2_schema_spec.md`、`.teamcraft/laneC_usage_spec.md`、`.teamcraft/laneD_wake_spec.md`、`.teamcraft/laneB_spec.md`，以及本轮文档轮复跑的测试结果（见下）。**Lane A–E 不并入 M2–M6 的 34/34 里程碑验收统计**；本节是它们的正式后 2.0 登记，不改变 §9.x、§12.1–§12.65 的历史记录与既有里程碑结论。**本次只改文档（本文件、验收总结、README/CHANGELOG 与 M2-09 状态文档），不改代码、测试、Schema、协议、配置或运行数据库，未发起真实模型调用或真实 Herdr prompt。**

**必须先声明的边界（不可省略）**：

1. **云端正向派发路径已实现，但真实云端 harness E2E 仍未验证。** Lane B B3（`93f857f`）把 `cloud_transport_unavailable` 从正常 runtime 的硬编码拒绝改为带门禁的 `CloudTransport`：Codex/Claude 可经 `scheduler.cloud_reserved` 与 `launch --route --scheduled-task-id` 启动；无 adapter 的离线 scheduler 仍明确 defer，**OpenCode 尚无 cloud transport adapter**、仍以 `cloud_transport_unavailable` 拒绝。B3/B4 路径仅由自动化测试 + Fake Herdr + 注入账本覆盖；真实云端 harness 端到端运行、真实云端模型 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照均仍未验证。此前 §12.27/§12.52/§12.53/§12.54/§12.56/§12.58/§12.62/§12.63/§12.65 中“仓库内无出站云客户端 / 云端正向派发仍 PENDING”的表述，按各自登记时点保留为历史；**自本节起，准确表述是：Codex/Claude scheduled cloud transport 已实现并仅经 Fake Herdr 测试，真实云端 E2E 与正式 transport 级对照仍 PENDING**。§12.63 经本地 OpenCode CLI provider 的云端调用仍不是 TeamCraft transport 证据。**后续更新（2026-12-18，见 §12.70）**：OpenCode cloud transport adapter 已由 `8a30725` 实现（首期仅 `deepseek/deepseek-flash`，仅离线/Fake Herdr/合成 DB 验证）；Claude cloud attestation reader 亦已由该提交实现（C1 为待核实的严格输入假设，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空）；真实云端 harness E2E、真实云端 token 对账与正式 transport 级 cloud-vs-mixed 对照仍 PENDING。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
2. **CEO Protocol 仍为 1.0.0。** Lane B B4（`7db42a2`）的 `approve_cloud_escalation` v2、`escalate_cloud_to_human`、`teamctl cloud-decide` 与双分支规则代码保留，但协议/manifest 已由 `67372ff` 保持在 1.0.0；1.1.0 采纳等待授权后的 CEO reset/reinit。不得把 B4 代码存在写成协议 1.1.0 已生效或已有真实云升级 E2E。**后续更新（2026-12-17，见 §12.67）**：Protocol 1.1.0 已由 `8edaa2b` 准备，并在 2026-12-17 运行库 reset/reinit 后由新 CEO 初始化 pin 住 `1.1.0` / `256baa3f…6451` 并生效；`receipt_source=assumed_default` 是临时假设、非 host-trusted receipt；真实云升级 E2E 仍未运行。
3. **OpenCode 实机验证仅证明 harness 账本一致。** `_PRODUCTION_VERIFIED=True`（`550bebf`）已开启，但依据仅为隔离项目/独立 TeamCraft SQLite 上的一次真实 OpenCode 2.4.1 + `deepseek/deepseek-flash`（显示为 DeepSeek V4.1 Flash 1214）验证；**没有独立 provider 账单对账，不能宣称与供应商计费逐 token 一致**。手工 `--opencode-model` 启动没有冻结 `route.decided` locality，`locality=NULL`（不伪造本地/云端），无本地记录时不估算 savings；真实 Qwen4/atower 目标模型用量对账未验证（atower/`127.0.0.1:8001` 在上一会话不可达）。
4. **Lane A–D 未登记独立 tester PASS。** Lane A–D 的验证依据是自动化/Fake Herdr 测试与开发/修复记录；Lane E 有 CTO 独立只读评审 `approve`（`.teamcraft/laneE_review.md`，基线 `26ff2eb`）及隔离实机 harness 账本验证，但该 `approve` 不等同于 M2–M6 的独立 tester PASS 里程碑验收。需要“独立验收 PASS”时须另行安排只读 tester；本节不把自动化验证写成独立验收。**后续更新（2026-12-17，见 §12.68）**：Lane A–D 已分范围登记独立只读 tester PASS。
5. **其余既有未验证项不变**：GAP-7 人类第二方威胁模型评审仍 OPEN；真实 Herdr 重启恢复与 CEO ack 未完成；GitHub Actions 最近已记录全绿仍是 §12.65 的 run `46279978536` @ `e98e74b`（1845 tests，2026-11-29），不代表后续 Lane A–E 提交已取得新的 CI 证据。 **后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。

**Lane 交付与提交**：

| Lane | 交付范围 | 提交 |
|---|---|---|
| Lane A | Codex rollout 会话账本采集器、`usage.session_binding`、`split_strict_advisory`、Web 用量按 harness/model 分组与 estimated savings 面板 | `17dd5d1` |
| Lane B | 终结采集与 final marker、harness 参数化、严格预算/实验投影、Codex/Claude 云 provider attestation、按 harness 路由 launch argv、scheduler 云预留与 scheduled transport、CEO `cloud-decide`/人工接管（B4 代码保留，协议仍 1.0.0）、云 e2e/安装目录离线回归（后续更新 2026-12-17，见 §12.67：协议 1.1.0 已由 `8edaa2b` 准备并经运行库 reset/reinit 后由新 CEO 初始化启用） | `73ededc`、`364ce62`、`8276663`、`cbc71f6`、`ea51baa`、`7db42a2`、`67372ff`、`93f857f`、`f716b47` |
| Lane C | Codex worker 提交后 native session 对账与终结采集、`member.native_window`/`verified`/`conflict`、Codex 默认 `--no-daemon`、Wake 忽略 `usage.*`、`stage_reconcile` 保留 evidence | `930ce22`、`beea156` |
| Lane D | `--dispatch-wakes` 下的 worker 停稳观察（`wake.worker_active` → `watch.worker_settled`，priority 50、dedupe per prompt delivery） | `84688b3` |
| Lane E | OpenCode SQLite 只读 reader（macOS `sandbox-exec`）、共享 worker 身份策略、Usage API 与 strict 账本投影对齐、自报降级 unavailable、OpenCode 2.4.1 `session_v2`/`session_message` 支持、生产 exact 门禁开启 | `26ff2eb`、`dd5c937`、`d9fbb7d`、`628348a`、`550bebf` |
| 文档同步 | Lane A–E 文档/CHANGELOG 初次同步与 OpenCode 2.4.1 门禁启用的文档更新 | `d722e52`、`3648f3c`；本轮登记为文档增量 |

**逐 Lane 验证与边界**：

- **Lane A（Codex 计量）**：`harness_usage.py` 解析真实 rollout 形状（`session_meta` 取首个、`token_usage_record` 求和、`token_count` 仅交叉校验、cached⊆input、reasoning⊆output、`total=input+output`，失败→`unavailable`/NULL，不读 `auth.json`/凭据）；`api/query.py` 的 savings 仅用注册 `PriceSnapshot` 产生 estimated 值，无硬编码百分比；Web 无 `innerHTML`。测试文件 `tests/test_harness_usage.py`、`tests/test_usage_view.py` 在本轮定向命令中通过。**残余/边界**：无独立 tester PASS；真实 Codex 账本采集的后续修复见 Lane C；无供应商账单对账。**后续更新（2026-12-17，见 §12.68）**：独立只读 tester PASS 仅限自动化/API/Web 范围。
- **Lane B（终结采集、云门禁与云决策）**：`tests/test_collector_p1.py`、`tests/test_providers_attested.py`、`tests/test_b3_cloud_transport.py`、`tests/test_b4_approval.py`、`tests/test_strict_budget_p3.py`、`tests/test_cloud_e2e_phase4.py`、`tests/test_install_cloud_phase4.py`、`tests/test_dispatch_routing_m502.py`、`tests/test_providers_m501.py`、`tests/test_router_m502.py`、`tests/test_teamctl.py` 在本轮 19 文件定向命令中通过（合计 399 passed / 413 subtests）。B3 测试使用真实形状 probe + 注入账本 + Fake Herdr，验证云候选经 attestation + catalog + `cloud-decide` 门禁接入 scheduler 主 dispatch 的预留、计划只读、事务回滚、恢复幂等与预算门禁；B4 测试使用真实初始化 fixture 与 Fake Herdr，验证 v2 批准、伪造/过期拒绝、needs_human 与 Wake 去重；Phase4 验证 `providers-probe → CEO approve → launch --route --scheduled-task-id → terminal → drain → strict 投影` 的 Fake Herdr 端到端与安装目录离线接口加载。**残余/边界**：真实云端 harness 端到端、真实云端 token 对账、正式 transport 级 cloud-vs-mixed 对照均未验证；OpenCode 无云 transport adapter；真实云升级未运行；协议仍 1.0.0；无独立 tester PASS。**后续更新（2026-12-17，见 §12.67）**：Protocol 1.1.0 已由 `8edaa2b` 准备，并在 2026-12-17 运行库 reset/reinit 后由新 CEO 初始化 pin 住 `1.1.0` / `256baa3f…6451` 并生效（`receipt_source=assumed_default` 非 host-trusted receipt）；真实云端 E2E/token 对账/正式 transport 级 cloud-vs-mixed 对照仍 PENDING，无独立 tester PASS 与 OpenCode 无云 transport adapter 不变。**后续更新（2026-12-17，见 §12.68）**：独立只读 tester PASS 仅限 Fake Herdr/注入账本/离线范围。**后续更新（2026-12-18，见 §12.70）**：Claude attestation reader 与 OpenCode cloud transport adapter 已由 `8a30725` 实现（仅离线/合成/Fake Herdr 验证；OpenCode 仅 `deepseek/deepseek-flash`）；真实云端 E2E/token 对账/正式 transport 级对照仍 PENDING。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
- **Lane C（Codex worker 提交后对账）**：`runtime_adapter.record_worker_native`/`member.native_window`/`verified`/`conflict` 将提交后 native 证据写入唯一终态事务，终结采集按同一 ledger 封存；`beea156` 将 Codex 默认启动改为 `--no-daemon`（使 `SessionStart` hook 在新 pane 正确上报）、Wake 忽略全部 `usage.*` 内部事件、`stage_reconcile` 保留 `pane_id`/`terminal_id`/`agent_session` evidence。`tests/test_collector_p1.py`、`tests/test_teamctl.py`、`tests/test_live_codex_usage_fixes.py`、`tests/test_b3_cloud_transport.py`、`tests/test_cloud_e2e_phase4.py`、`tests/test_wake_m209.py` 在本轮定向命令中通过。**实机记录**：修复轮开发任务记录称真实 Codex probe（`token_probe3`）在升级 Herdr Codex integration v10 + `--no-daemon` 后自动采集到 29376 total tokens；该记录未形成与 Lane E 同等级的独立隔离验证文档，仅作修复记录引用。**残余/边界**：无独立 tester PASS；真实 Herdr 重启恢复/CEO ack 仍未完成。**后续更新（2026-12-17，见 §12.68）**：独立只读 tester PASS 仅限自动化范围。
- **Lane D（worker 停稳 Wake）**：仅 `--dispatch-wakes` 的 console 观察循环通过 `teamctl status --record-worker-activity` 写活动证据；两步状态机（`wake.worker_active` → `watch.worker_settled`，priority 50、dedupe key 来自 durable command binding）由 `tests/test_worker_settled_wake.py` 覆盖，本轮与 `test_wake_m209.py` 等一起通过。**残余/边界**：轮询观察在两轮之间开始/结束的短任务可能完全漏采（无零漏报保证）；首次启用可能扫描历史事件，需先审查积压/预算/授权；`submitted` ≠ `acknowledged` ≠ `processed`；未产生 WorkerReport 或推进 Task/Attempt；当前项目 supervisor 配置为 `dispatch_wakes: true`（运行事实，不当作验证结果）；无独立 tester PASS。**后续更新（2026-12-17，见 §12.68）**：独立只读 tester PASS 仅限契约/自动化范围。
- **Lane E（OpenCode reader 与实机验证）**：CTO 独立只读评审 `.teamcraft/laneE_review.md` 结论 **approve**（无阻塞；2 项非阻塞后续：严格投影损坏证据边界测试与 CHANGELOG 自报降级说明，随后由 `d9fbb7d` 落实）。`26ff2eb` 实现 SQLite 只读 reader（`sandbox-exec`、WAL 零写/路径/资源/fail-closed 限制）、OpenCode `ses_...` 共享身份策略与 native 窗口/采集接入；`dd5c937` 对齐 Usage API 与 `usage.strict_task_records`（权威 ledger 不被 advisory `worker_report` 叠加，任务/项目 API、分组、savings 同源）；`d9fbb7d` 增补严格投影损坏证据边界测试并写入 CHANGELOG 自报降级说明；`628348a` 增加 OpenCode 2.4.1 `session_v2`/`session_message` 支持（按 id 优先 v2、旧 v1 fallback；v2 assistant 无 `tokens.total` 时按五维求和，nested model，`session_v2.tokens_*` 仅作 `delta>=0` 超集交叉校验；error/未完成/缺 tokens/多模型/fork fail-closed）；`550bebf` 开启 `_PRODUCTION_VERIFIED=True` 并补门禁测试。`tests/test_opencode_usage.py`（含 v1 回归、v2 合成库与门禁测试）及 `tests/test_teamctl.py`、`tests/test_collector_p1.py`、`tests/test_harness_usage.py`、`tests/test_usage_view.py`、`tests/test_usage_query_strict.py` 在本轮 19 文件定向命令中通过（`test_api_m505.py` 的回归见 `.teamcraft/laneE_review.md` 记录）。
  **隔离实机验证（`.teamcraft/laneE_real_validation.md`，2026-12-16；未在本轮重跑）**：隔离临时项目 + 独立 TeamCraft SQLite + probe CEO + OpenCode 2.4.1 worker `usage_probe_gate`（`deepseek/deepseek-flash` / DeepSeek V4.1 Flash 1214，native `ses_d81d07118ffelY4UF55RY1dJ6u`）。第一次验证发现旧 v1 reader 无法读取 v2 表（实际 worker `usage_probe_e2`），据此产出 `.teamcraft/laneE_v2_schema_spec.md` 并实现 v2 reader；门禁开启后的第二次验证完成真实模型 2 条 assistant 响应，自动事件链恰好各一次：`member.native_window → prompt submitted → member.native_verified → usage.collection_requested → usage.session_binding → usage.recorded → usage.collection_finalized(status=exact, reason_code=collected)`。真实 OpenCode DB v2 assistant 五项求和 input=1087、output=306、reasoning=62、cache_read=14464、cache_write=0；`session_v2.tokens_*` 为含 title/aux 的超集（input=2050、output=312、cache_read=14720，`delta>=0`）不计入；方向映射 input=1087+14464=**15551**、output=306+62=**368**、total=**15919**、cache=**14464**、`response_count=2`。`usage.recorded` 的 `recorded_at=2026-12-16T09:29:37.674000+00:00` 与上述一致；重复 `teamctl status` 后事件/prompt/usage_id 计数稳定且无重复采集。隔离 HTTP API 任务 `usage` 为 `record_count=1, totals.total_tokens={known_sum:15919, complete:true, strict_total:15919}`；项目 `usage` 含该 exact 记录与另一无账本 attempt 的 `unavailable` 占位（NULL，不伪造 0），故项目 totals 为 partial/unknown、`known_sum=15919`。清理：两个隔离 probe pane 已关闭/完成，临时隔离项目留在系统 T 目录备查；未修改当前项目运行库/用户 OpenCode DB 内容。
- **Usage API strict 投影（Lane E 收尾）**：`tests/test_usage_query_strict.py`（含 `d9fbb7d` 增补的损坏证据 409/unavailable 占位边界）与 `test_usage_view.py` 在本轮 19 文件定向命令中通过；`test_api_m505.py`/`test_corrupt_ledger_records.py` 的回归见 `.teamcraft/laneE_review.md` 与 `d9fbb7d` 记录。同一 Attempt 仅有 `worker_report` 自报而无权威证据时，任务/项目 Usage API 渲染 `precision="unavailable"`、token=NULL，不再回退自报 exact（行为变更已写入 CHANGELOG）。**已知非阻塞分歧**：封存记录 corrupt 时 query 降级 unavailable、budget 路径抛 `ConflictError`，二者都不返回错误数字；可选排序一致性（missing 占位位置）未改。

**本轮复跑（2026-12-17，macOS 本机，`.teamcraft/venv/bin/python`）**：

- 19 文件 Lane A–E / 严格投影定向套件（`test_harness_usage.py`、`test_usage_view.py`、`test_usage_query_strict.py`、`test_collector_p1.py`、`test_providers_attested.py`、`test_b3_cloud_transport.py`、`test_b4_approval.py`、`test_cloud_e2e_phase4.py`、`test_strict_budget_p3.py`、`test_install_cloud_phase4.py`、`test_teamctl.py`、`test_live_codex_usage_fixes.py`、`test_worker_settled_wake.py`、`test_wake_m209.py`、`test_opencode_usage.py`、`test_usage_m504.py`、`test_dispatch_routing_m502.py`、`test_providers_m501.py`、`test_router_m502.py`）：**399 passed, 413 subtests passed**（1 warning，38.97s，exit 0）。
- 全量仓库套件 `python -m pytest -q -rs`：**2150 passed, 4 skipped, 985 subtests passed**（1 warning，568.62s，exit 0；4 个 skip 均为既有 M606 live-bridge 环境跳过，不计为证据；本轮未发起真实模型请求，未访问真实 OpenCode DB 读取用户数据）。
- 实机验证数字来自 `.teamcraft/laneE_real_validation.md` 的 2026-12-16 隔离记录，**本轮未重跑**（会再次调用真实模型、打开隔离 Herdr pane 并写入隔离项目库，需另行授权）。

**明确未声称 / 残余汇总**：

- 未声称 OpenCode 与供应商账单逐 token 一致；未声称 Qwen4/atower 或真实目标模型用量已验证。
- 未声称真实云端 harness E2E、真实云端模型 token 对账或经 TeamCraft transport 的正式 cloud-vs-mixed 对照成立；B3/B4 仅有 Fake Herdr/注入账本自动化证据，OpenCode 无云 transport adapter。**后续更新（2026-12-18，见 §12.70）**：OpenCode cloud transport adapter 已由 `8a30725` 实现（仅 `deepseek/deepseek-flash`，仅离线/Fake Herdr/合成 DB 验证）；上述未声称事项全部维持不变。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
- 未声称 Protocol 1.1.0 已启用；未声称真实云升级/真人接管 E2E；未声称 GAP-7 已通过人类第二方评审（仍 OPEN）。**后续更新（2026-12-17，见 §12.67）**：Protocol 1.1.0 已于 2026-12-17 经运行库 reset/reinit 后由新 CEO 初始化并 pin 住生效（`receipt_source=assumed_default` 是临时假设、非 host-trusted receipt）；仍未声称真实云升级/真人接管 E2E，GAP-7 仍 OPEN。
- 未声称 Lane A–D 有独立 tester PASS；Lane E 的 CTO `approve` 为只读代码评审，实机验证为隔离 harness 账本一致性，均不等同于独立 provider 对账或里程碑独立 tester 验收。**后续更新（2026-12-17，见 §12.68）**：Lane A–D 已分范围登记独立只读 tester PASS。
- 未声称后续 Lane A–E 提交已取得新的 GitHub Actions 全绿证据；§12.65 的 `46279978536` @ `e98e74b` 仍是已记录的最新全绿基线。 **后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。
- 未进行发布/版本号变更；`[Unreleased]` 仍待后续发布整理。

**本次文档变更**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md`（新增本节；在 §9.5 M5-03/M5-06 行注追加当前状态更正）、`doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`（新增 §2.7、更新 §1/§2.4/§2.5/§2.6/§3/§4/§5 的当前状态与 PENDING 表述）、`README.md`、`README.zh-CN.md`、`CHANGELOG.md`、`doc/M2-09_WAKE_DISPATCH_STATUS.md`（追加后 2.0 更新注记）；未改代码、测试、Schema、协议、配置、CI workflow 或运行库；本次文档变更随主 Agent 提交入库；历史记录与 34/34 里程碑验收结论不删改。

### 12.67 TeamCraft CEO Protocol 1.1.0 实际采纳登记与文档同步（2026-12-17）

**登记口径**：本节登记 CEO Protocol `1.1.0` 的实际采纳事实与本次文档同步。**本次只做文档同步**（仅改所有权内文档：`doc/TEAMCRAFT_2_0_M0_REVIEW.md`、`doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`、`README.md`、`README.zh-CN.md`、`CHANGELOG.md`）；未改代码、测试、`.agents/`、`.opencode/`、配置、CI workflow 或运行库，未 commit/push/tag，未调用 Herdr 写操作或发起真实模型调用。历史记录（§9.x、§12.1–§12.66 与 M2–M6 34/34 里程碑验收结论）保留原文不删改，仅在 §12.66 相关当前态句后追加后续更新指引。

**准备提交（`8edaa2b`）**：当前 `main` @ `8edaa2ba04161c81c82fc3bf89990345eb033e9d`（`feat: prepare CEO Protocol 1.1.0 adoption`，提交时间 2026-12-17 11:25:05 +0800）。该提交把：

- `.agents/skills/teamcraft-ceo/references/CEO_PROTOCOL.md` 版本改为 `1.1.0`；
- `.agents/skills/teamcraft-ceo/references/protocol.manifest.json` 更新为 `protocol_version=1.1.0`、`sha256=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`；
- `scripts/install.sh`、`scripts/m606_opencode_e2e.py`、`scripts/m606_verify_opencode_skill.py` 及相关测试同步到 1.1.0。

**运行库重置与新 CEO 初始化**：

- 2026-12-17 15:01（CST）运行库已执行重置；旧运行库归档在 `.teamcraft/archive-20261217T150155-caaa1d18`。
- 2026-12-17 15:03（CST；UTC `2026-12-17T07:03:18Z` 创建、`07:03:19Z` 更新）新 CEO 在重置后的运行库中初始化成功（`.teamcraft/teamcraft.db` 的 `ceo_initializations` 记录）：
  - `state=initialized`；`protocol_version=1.1.0`；`protocol_hash=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`；
  - `runtime_skill_hash=087f6c8b0ed3e09e85dedadc76c1d3f0648caa04e6fab720b412be953cdec08c`；
  - `snapshot_digest=ba059e4dcb027aff6dea0a817b52840327f6b3500826c4d521e3094617bb7f9c`；
  - `receipt_source=assumed_default`；`identity_mode=native`；`native_session_id=ses_d7d3000e3ffe0J8e2ObIuH6Stj`；`terminal_id=term_662cefc1344ab53`；
  - `detail="bootstrap transport succeeded; trusted host receipt assumed by temporary default"`；
  - 审计事件 `ceo.initialization.assumed`（`native_session_bound=true`、`receipt_source=assumed_default`）。
- 当前 CEO Task `b108185a-3e3f-4ea2-b721-98a6b64a95a3`、Attempt `d260e51e-60ea-4050-ad62-9830e8a4b4b4` 已 pin `protocol_version=1.1.0` / `protocol_hash=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`。

**必须保留的边界（不可省略）**：

1. **`assumed_default` 是临时假设，不是 host-trusted receipt。** 初始化 `receipt_source=assumed_default`、审计事件 `ceo.initialization.assumed` 与 `detail="bootstrap transport succeeded; trusted host receipt assumed by temporary default"` 只表示 bootstrap transport 成功、临时以默认值假设可信宿主回执；**不得写成“可信宿主回执已验证”**，可信宿主回执仍未验证（与 §12.17/§12.18/§12.62 口径一致）。
2. **协议 1.1.0 已实际启用仅指运行库初始化与当前 CEO Task/Attempt pin。** 不据此声称真实云端 harness E2E、真实云端升级或真人接管 E2E 已运行/通过。
3. **未验证/未关闭项不变**：真实云端 harness E2E、真实云端模型 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 **PENDING**；GAP-7 仍 **OPEN**；OpenCode 无 cloud transport adapter；Lane B 云路径仍仅由自动化/Fake Herdr/注入账本覆盖；Lane A–D 未登记独立 tester PASS；真实 Herdr 重启恢复与 CEO ack 仍未完成；最新已记录 CI 全绿基线仍为 §12.65 的 run `46279978536` @ `e98e74b`。**后续更新（2026-12-17，见 §12.68）**：Lane A–D 已分范围登记独立只读 tester PASS。 **后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。 **后续更新（2026-12-18，见 §12.70）**：OpenCode cloud transport adapter 与 Claude 文件 attestation reader 已由 `8a30725` 实现（仅离线/合成/Fake Herdr 验证；OpenCode 仅 `deepseek/deepseek-flash`）；本条其余未验证/未关闭项维持不变。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
4. 本节不改变 M2–M6 的 34/34 里程碑验收统计与既有历史结论。

**本轮实际复跑的验证命令与结果（2026-12-17，本机）**：

- `PYTHONPATH=.agents/skills/teamcraft/scripts/core python3 -m teamcraft.ceo_protocol .agents/skills/teamcraft-ceo/references` → exit 0，输出 `{"protocol_version": "1.1.0", "sha256": "256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451"}`。
- `python3 -B -m unittest tests.test_ceo_protocol_m108 tests.test_ceo_initialization_m208` → `Ran 58 tests`，`OK`。
- `python3 -B -m unittest tests.test_install tests.test_install_cloud_phase4 tests.test_install_compat_contract` → `Ran 38 tests`，`OK`。
- `git diff --check` → 无输出（exit 0）。
- 文档 grep 检查：确认所有权文档中不再把“Protocol 1.0.0 / 1.1.0 未启用 / 待授权 reset/reinit”写成当前状态（历史记录段落均已带 `后续更新（2026-12-17，见 §12.67）` 标记，原文保留）。
- `git status --short` 与 `git diff --stat` → 仅所有权内文档被修改（见本次交付报告）；无越权改动。

**明确未声称**：本节未声称可信宿主回执已验证；未声称真实云端 harness E2E、真实云端 token 对账、正式 transport 级 cloud-vs-mixed 对照或真实云升级/真人接管 E2E 已通过；未声称 GAP-7 已通过人类第二方评审（仍 OPEN）；未声称本次改动了代码、测试、协议、配置、CI 或运行库（本次仅为文档同步）。

### 12.68 Lane A–D 独立只读 tester 验收登记（2026-12-17）

协调记录见 `.teamcraft/tester_lanes_acceptance.md`。CEO 依据 `tester_lanes` 的最终 WorkerReport 与随后独立复跑的结果登记。2026-12-17，`tester_lanes`（OpenCode，role=tester）在 `8edaa2b` 上只读复跑 Lane A–D 实现，未占用编辑所有权，未修改任何仓库文件。登记基线为 `main` @ `117e7ff`，该提交仅同步 Protocol 1.1.0 文档，代码基线不变。

| Lane | 独立只读判定与范围 | tester 报告结果与限制 |
|---|---|---|
| A | **PASS**（自动化/API/Web） | 未报告单独计数，无 provider 账单对账 |
| B | **PASS**（Fake Herdr/注入账本/离线） | 153 tests OK（exit 0）。据 tester 报告，Claude 无 attestation reader，OpenCode 无 cloud transport adapter（§12.68 登记时点的历史表述）。**后续更新（2026-12-18，见 §12.70）**：Claude attestation reader 与 OpenCode cloud transport adapter 已由 `8a30725` 实现，仅离线/合成/Fake Herdr 验证；真实云端 E2E/token 对账/正式对照仍 PENDING **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。 |
| C | **PASS**（自动化） | 107 unittest tests OK（exit 0），另有 10 pytest-only live-codex regression tests passed。实机 `token_probe3` 的 29376 tokens 仅为开发记录，**NOT VERIFIED** |
| D | **PASS**（契约/自动化） | 38 tests OK（exit 0）。仅 `codex` 符合 watch 条件，须显式开启 `--dispatch-wakes`，轮询可能漏采短任务 |

**CEO 独立复跑**

- Lane A–E / strict 定向套件（19 文件，`.teamcraft/venv/bin/python -m pytest -q ...`）取得 **399 passed, 413 subtests passed, 1 warning, 38.84s, exit 0**。
- 协议与安装 unittest（`tests.test_ceo_protocol_m108`、`tests.test_ceo_initialization_m208`、`tests.test_install`、`tests.test_install_cloud_phase4`、`tests.test_install_compat_contract`）共 **96 tests OK**。`git diff --check` 退出码为 0。

**未验证与未声称事项**

- PASS 仅限表中范围，不涵盖生产、真实云端、真实 Herdr 或其他真实 harness 实机验证。真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 **PENDING**。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
- GAP-7 人类第二方安全评审仍 **OPEN**。真实 Herdr 重启恢复与 CEO ack 未完成。可信宿主回执仍未验证，`receipt_source=assumed_default` 仅为临时假设，非 host-trusted receipt。
- Lane E 不在本次 tester 验收范围内，沿用 §12.66 的 CTO 只读评审 approve 与隔离实机 harness 账本验证。M2–M6 里程碑统计仍为 **34/34**。
- 最新已记录 CI 全绿基线仍为 §12.65 的 run `46279978536` @ `e98e74b`。本轮未查询 CI，不声称新结果。 **后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。

### 12.69 CI 恢复与当前 4/4 全绿基线（run 50017980274 @ 5d2baf4，2026-12-17）

**恢复过程**（时间均为 UTC）

1. Run `49999545996` @ `dfd5507`（2026-12-17T07:18:38Z 创建）两条 Ubuntu 腿失败，随后因并发 push 取消。Python 3.10–3.14 下，测试加载器未注册 `sys.modules[spec.name]`，导致 `@dataclass HarnessLaunchArgs` 触发 `AttributeError: 'NoneType' object has no attribute '__dict__'`（22 errors）。`cbde2a3` 更新了 14 个测试加载器和 3 个 Skill 契约测试文件，未削弱断言。
2. Run `50001830394` @ `cbde2a3`（2026-12-17T07:33:51Z 创建）的 `package` 和 Ubuntu Python 3.10、3.13 均成功。macOS Python 3.13 报告 `Ran 2145 tests` → `FAILED (failures=100, skipped=5)`，100 项失败均为 OpenCode reader 测试返回 `reader_unavailable`。针对 sandbox-exec helper 的兼容问题，`5d2baf4` 在 `teamcraft/opencode_usage.py` 对 framework Python 祖先目录仅授予 metadata-only 权限，适配 Python 3.10 SQLite limit，并在 `tests/test_opencode_usage.py` 增加回归测试。保留 `(deny default)` 与写拒绝检查，无 unsandboxed fallback。
3. Run `50017980274` @ `5d2baf4` 恢复 **4/4 jobs success**。workflow `CI`（id `404607146`），event `push`，branch `main`，head `5d2baf49518e569486d19c99d1a60d811397a09b`，`createdAt=2026-12-17T09:12:35Z`。§12.65 的 `46279978536` @ `e98e74b` 保留为首个 4/4 全绿历史记录。

| Job | 结果与起止时间（UTC） | 耗时 | CPython | 核心 unittest | Skill | 安装烟测中的 Skill |
|---|---|---|---|---|---|---|
| package (ubuntu-latest, Python 3.13) | success 09:12:38→09:12:50 | 12s | 3.13 | 见下文 | — | — |
| ubuntu-latest / Python 3.10 (M1-07 gate) | success 09:12:38→09:18:46 | 6m08s | 3.10.22 | 2147 / 325.429s，OK (skipped=7) | 95 / 8.780s，OK | 95 / 8.474s，OK |
| ubuntu-latest / Python 3.13 (baseline) | success 09:12:39→09:18:23 | 5m44s | 3.13.18 | 2147 / 305.291s，OK (skipped=7) | 95 / 7.898s，OK | 95 / 7.943s，OK |
| macos-latest / Python 3.13 (baseline) | success 09:17:40→09:28:39 | 10m59s | 3.13.17 | 2147 / 613.530s，OK (skipped=5) | 95 / 12.157s，OK | 95 / 11.817s，OK |

`package` 构建 `teamcraft-0.2.1.tar.gz` 和 `teamcraft-0.2.1-py3-none-any.whl`，wheel 资产与 LICENSE 校验通过，离线 bundle 测试 `test_bundle_m405.py` 结果为 OK。已核实记录提供 job 结论和测试结果，未列出逐命令数字退出码。

**证据范围**：本次全绿仅为测试级证据，跳过项（7/7/5）不计为证据。仅覆盖离线 unittest、Skill 套件与安装/打包检查，不覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用。`package` 只构建与断言，**不发布**。`main` 未配置 branch protection 或 required status checks，"mandatory" 仅为 workflow 内声明。

本轮仅作文档登记，不改变 M2–M6 **34/34** 统计、Lane A–E 状态或任何 PENDING/OPEN 项。真实云端 harness E2E、token 对账及正式 transport 级 cloud-vs-mixed 对照仍 PENDING，GAP-7 仍 OPEN。真实 Herdr 重启恢复与 CEO ack、可信宿主回执仍未验证。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。

### 12.70 Claude attestation reader 与 OpenCode cloud transport adapter 实现登记（`8a30725`，2026-12-18）

**登记口径**：本节登记本地提交 `8a30725 feat: add Claude attestation reader and OpenCode cloud transport adapter`（15 files changed, 2008 insertions(+), 87 deletions(-)）的实现、验证证据与范围限定；该提交为本地 `main` HEAD（领先 `origin/main` 1 个本地提交，本轮开始时工作树干净），其前一提交 `7ac1254` 的 CI run `50218134697` 已 4/4 全绿。CTO 规格为 `.teamcraft/claude_opencode_gap_spec.md`（基线 `7ac1254`）。**本次只做文档同步**（仅改所有权内文档：`doc/TEAMCRAFT_2_0_M0_REVIEW.md`、`doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`、`README.md`、`README.zh-CN.md`、`CHANGELOG.md`）；未改代码、测试、配置、协议、CI workflow 或 `.teamcraft/` 运行库，未 commit/push/tag（由 CEO 复核后统一 push），未发起真实模型调用或 Herdr 写操作。历史记录（§9.x、§12.1–§12.69、Lane A–D 分范围 tester PASS 与 CI §12.69）保留原文不删改，仅在其相关当前态句后追加后续更新标记。

**实现范围一：Claude cloud attestation reader（`claude/anthropic`）**

- `teamcraft/harness_usage.py` 新增 `default_claude_sessions_root()` 与严格 C1 合成格式的只读解析（`_read_claude_rollout` / `_parse_claude_handle`）：有界单 fd，拒绝凭据、符号链接、硬链接与越界路径，解析 `attested_model` / `attested_response_at` / digest。
- `teamcraft/providers.py` 开放 `has_attestation_reader("claude","anthropic")=True`；`probe_attested_provider` 支持 Claude 文件 attestation 的新参数组合校验；`matches_cloud_attestation` 泛化为 `harness_ledger/<harness>/<hex64>` 形态并保持 codex/claude 模型范围；`dispatch_routing.py` 时区检查改为 `utcoffset()`。
- `teamctl providers-probe` 新增 `--attest-claude-rollout PATH`（保留 codex/opencode 既有选项；互斥、重复与组合拒绝；错误去敏）。
- **边界**：C1 是**待核实的严格输入假设**——未读取/验证真实私有 Claude 原生会话格式；`CLAUDE_COMPATIBLE_VERSIONS` 保持**空集合**，独立 harness 门仍关闭；真实 Claude 云调用、凭据与账单对账未验证。

**实现范围二：OpenCode SQLite attestation（`opencode/deepseek`，仅 `deepseek/deepseek-flash`）**

- `teamcraft/opencode_usage.py` 新增 `read_opencode_attestation`：V2 `attestable` 严格投影（V1 永不证明），仅当双标签精确且响应完整时填 `attested_model="deepseek-flash"` / `attested_response_at`；保持原 `read_opencode_session` 行为、digest、usage/final 事件与 sandbox/写拒绝/期限约束不变。
- `teamcraft/providers.py` 保留对/reader 开放 `("opencode","deepseek")`；`probe_attested_provider` 支持 OpenCode 分支（要求 native_session_id + project_root，ledger_path/sessions_root 必须为 None；其他 OpenCode provider 仍 unsupported/reader_unavailable 且零 I/O）；`_attested_model_allowed` 约束 OpenCode 仅 `deepseek-flash`。
- `teamctl providers-probe` 新增 `--attest-opencode-session ID`（固定 provider `deepseek`、canonical 项目根、传入 native session id）。

**实现范围三：OpenCode cloud scheduled transport adapter**

- `teamcraft/scheduler.py` 的 `CloudTransport` 允许 `opencode`；`teamcraft/providers.py` / `teamcraft/scheduler.py` / `teamctl.py` 保持预算、审批、lease、stage、catalog、risk、tag 与恢复不变量。
- `teamctl.build_routed_launch_args(..., cloud=False)`：云 OpenCode 仅接受精确 `deepseek/deepseek-flash`，生成 argv `("--auto","--standalone")` 与单 pane-local `OPENCODE_CONFIG_CONTENT` JSON：`{"default_agent": P, "model": "deepseek/deepseek-flash", "agents": {P: {"model": "deepseek/deepseek-flash"}}}`（`P` = `opencode_profile(role)`）；要求 profile 文件存在；拒绝任何非空用户 `--agent-arg`、非空环境 `OPENCODE_CONFIG_CONTENT` / `OPENCODE_CONFIG` 覆盖、member 私带 model/config/env/selection/agent_session 等；其他目标返回 `cloud_route_unavailable`。
- `_scheduled_launch_operation`、`launch_reserved`、`_check_cloud_stage` 三处显式 `cloud=True`，保留恢复/reconcile/不盲重发语义；`--attest-opencode-session` CLI 已启用。
- **边界**：首期仅 `deepseek/deepseek-flash` 保留命名；部署前需管理员确认无同名 local catalog/provider 命名冲突与配置优先级；全部仅离线/Fake Herdr/合成 DB 验证，无真实 OpenCode 云调用/账单对账。

**本地验证证据（CEO 复核，2026-12-18）**

- `.teamcraft/venv/bin/python -m pytest -q tests/test_opencode_cloud.py tests/test_harness_usage.py tests/test_providers_attested.py tests/test_claude_attestation.py tests/test_dispatch_routing_m502.py tests/test_router_m502.py tests/test_opencode_attestation_db.py tests/test_opencode_usage.py` → **183 passed, 374 subtests passed**（15.70s，exit 0）。
- `.teamcraft/venv/bin/python -m pytest -q tests/test_b3_cloud_transport.py tests/test_b4_approval.py tests/test_cloud_e2e_phase4.py tests/test_install_cloud_phase4.py tests/test_teamctl.py tests/test_strict_budget_p3.py tests/test_collector_p1.py tests/test_providers_m501.py` → **195 passed, 162 subtests passed**（23.11s，exit 0）。
- Python 3.10：`PYTHONPATH=tests:. python3.10 -B -m unittest tests.test_providers_attested tests.test_claude_attestation tests.test_b3_cloud_transport tests.test_teamctl tests.test_harness_usage tests.test_opencode_usage` → **232 tests OK**（26.338s）。
- `git diff --check` exit 0；新增测试 `tests/test_claude_attestation.py`、`tests/test_opencode_attestation_db.py`、`tests/test_opencode_cloud.py`。

**必须保留的边界与未声称事项**

1. 全部实现**仅离线/合成/Fake Herdr 验证**；未进行真实 Claude/OpenCode 云端调用、真实云端 token 对账或经 TeamCraft transport 的正式 cloud-vs-mixed 对照（仍 **PENDING**）。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。
2. C1 未证实（严格输入假设，未读取/验证真实私有 Claude 原生会话格式）；`CLAUDE_COMPATIBLE_VERSIONS` 仍为空集合，独立 harness 门仍关闭。
3. OpenCode 侧仅 `deepseek/deepseek-flash`；部署前需管理员确认无同名 local catalog/provider 命名冲突与配置优先级。
4. GAP-7 仍 **OPEN**；真实 Herdr 重启恢复/CEO ack、可信宿主回执等既有未验证项不变。
5. 本节不改变 M2–M6 **34/34** 里程碑验收统计、Lane A–D 分范围 tester PASS 与真实 Herdr 残余、任何 PENDING/OPEN 项；不新增独立 tester PASS（本轮为文档登记轮，无新 tester 验收）。
6. CI 当前基线仍为 §12.69 的 run `50017980274` @ `5d2baf4`（4/4 全绿，仅限测试级证据）；`8a30725` 之前 `7ac1254` 的 docs-only run `50218134697` 也 4/4 success（历史记录保留，不改变基线口径）。`8a30725` 本身尚未取得 CI 证据。

**本次文档变更**：仅改 `doc/TEAMCRAFT_2_0_M0_REVIEW.md`（新增本节；在 §9.5 M5-03 行注与 §12.66/§12.67/§12.68 相关历史句后追加后续更新标记）、`doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md`（更新引言/当前口径、§2.7 Lane B 行残余并追加后续更新说明）、`README.md`、`README.zh-CN.md`、`CHANGELOG.md`；未改代码、测试、配置、协议、CI workflow 或运行库；未 commit/push/tag；历史记录与 34/34 里程碑验收结论不删改。

### 12.71 用量价格表 / local-cloud 标签 / 节省比例与控制台同步（2026-12-18）

接续 §12.70（实现 `8a30725`、文档 `bcf055d`）。登记时本地 `main` 与 `origin/main` 同指 `749409d`。下表统计各提交自身的文件数及增删行数。

| 提交 | 文件数 | 增 / 删 | 变更 |
|---|---:|---:|---|
| `7a9bc44` | 1 | +2 / −1 | `teamctl.py` 的 `_launch_operation` 用 `getattr(args, "kind", None)` 检查手动 OpenCode 云任务，最小参数缺失 kind 时避免 AttributeError，保留 `cloud_task_required` 拒绝语义。 |
| `0a81870` | 6 | +440 / −11 | 用量与严格查询在缺少冻结路由或云证据时增加显式本地分类回退，API 和新版面板引入 `estimated_saved_tokens`，补查询与视图测试。 |
| `6459c4a` | 1 | +28 / −20 | 新版面板隐藏不可用字段和行。 |
| `972829d` | 9 | +1302 / −112 | 新增 `teamcraft/model_prices.py`、`tests/test_model_prices.py` 和 `model_prices.example.json`，接入价格、标签、查询与视图测试。 |
| `75107f8` | 5 | +245 / −145 | API 增加云费用与节省比例，精简新版面板并更新样式和测试。 |
| `d971ff3` | 4 | +42 / −2 | 经典控制台同步比例和标签，静态路由禁用缓存，更新 `test_api_m301.py`。 |
| `749409d` | 1 | +4 / −4 | `teamcraft/api/web/next/index.html` 的 JS/CSS URL 加 `?v=20261218b`。 |

#### 价格来源与覆盖

[OpenRouter Models API](https://openrouter.ai/api/v1/models) 的 2026-12-18 快照仅内置于代码，不写 DB 或事件。`DEFAULT_PRICE_VERSION=openrouter-2026-12-18`、`DEFAULT_PRICE_SOURCE=openrouter_models_api`、`DEFAULT_OBSERVED_AT=2026-12-18T00:00:00+00:00`、`DEFAULT_CURRENCY=USD`。`default_price_snapshots()` 覆盖 35 个规范模型，共 81 个名称及别名。

下表摘录每百万 tokens 的价格（microunits）。1 USD = 1,000,000 microunits，故每百万输入 tokens 8 USD 记为 8,000,000。cache 取 `input_cache_read`，所需费率为 NULL 时阻断估算，不补零。

| 模型 | input | output | cache |
|---|---:|---:|---:|
| `Qwen4-35B-A3B` | 60,000 | 360,000 | 3,000 |
| `deepseek-flash` | 34,000 | 460,000 | 9,000 |
| `gpt-6.3-astra` | 8,000,000 | 40,000,000 | 400,000 |
| `claude-sonnet-5.5` | 2,000,000 | 10,000,000 | 100,000 |
| `gemini-3.8-flash` | 825,000 | 4,125,000 | 82,500 |
| `grok-4.7` | 2,000,000 | 6,000,000 | 500,000 |

按模型依次合并内置默认、`<project_root>/.teamcraft/model_prices.json` 和 DB 已注册的 `PriceSnapshot`，后者优先，其余默认项保留。项目文件缺失返回 `{}`，元数据缺省值依次为版本 `project-override`、来源 `project_override`、币种 `USD`、时间 `DEFAULT_OBSERVED_AT`。格式见仓库根目录的 [示例](../model_prices.example.json)。未知键、非法 JSON 或 schema、负数、布尔费率、不安全名称及疑似凭据均触发 `ValidationError`，不打印或记录文件内容。API 返回 `snapshot_error` 与 `reasons`，停用价格估算，仍返回 token 事实，不报 500。

#### 用量归类与展示

冻结的 `route.decided`、`scheduler.cloud_reserved` 证据与 sealed record 自身 locality 优先。`usage._locality_fallback_place` 与 `query._strict_usage_rows` 采用相同的回退顺序。

1. `CLOUD_HARNESSES = frozenset({"codex", "claude"})` 中的 harness 一律归 cloud，不受 provider 拼写影响。
2. `providers.is_reserved_pair` 命中的保留云组合归 cloud，包括 `codex/openai`、`claude/anthropic`、`opencode/deepseek`。
3. 按 `.teamcraft/routes.json` 唯一精确匹配的 `(harness, provider, model)` 取 local 或 cloud。显式 local 优先于模型列表，本项目的 `opencode/qwen4/Qwen4-35B-A3B` 即为 local。
4. `default_cloud_models()` 列出的 77 个名称及别名归 cloud。`_LOCAL_MODEL_EXCLUSIONS` 排除 Qwen4-35B-A3B 及其别名 `qwen4/Qwen4-35B-A3B`、`qwen/qwen4-35b-a3b`、`qwen4-35b-a3b`。`is_cloud_model(model, harness=...)` 不猜前缀。
5. 无法判定（无匹配、多匹配、坏目录或身份不全）保持 NULL，坏路由配置静默降级，不报 500。`locality_label` 取 `local`、`cloud` 或 `unavailable`。

`savings.local_tokens` 与 `cloud_tokens` 只汇总精确上报值，NULL 不补零。本地数据完整才返回本地精确总量 `estimated_saved_tokens`。API 保留 `coverage`、`price_version`、`price_versions`、`currency`、`reasons` 和 `estimated`。全部云记录 token 完整、逐条有有效快照且币种一致，才返回整数和 `estimated_cloud_cost_microunits`，否则为 null。

令 avoided 为本地的 `avoided_cloud_cost_microunits`，cloud_cost 为上述云费用。两者非空、同币种且和大于零时，`estimated_saved_ratio = round(avoided / (avoided + cloud_cost), 6)`。否则返回 null 并在 `reasons` 说明原因。比例为 [0, 1] 小数，JSON 无 `%` 字面量或 `percent` / `pct` 键，只有该字段名含 ratio。

新版「用量与成本」和经典 `Usage` 的「节省面板（estimated）」仅显示本地 tokens、云端 tokens、节省预估费用和预估节省比例。UI 用 `savings-ratio` 彩色大字显示百分比，隐藏缺项、价格版本和覆盖度，全部缺失显示「暂无可用数据」。明细中 local 绿色、cloud 蓝色，新版用 `.tag.locality-local` / `.tag.locality-cloud`，经典用 `.badge.b-locality-local` / `.badge.b-locality-cloud`。`teamcraft/api/static.py` 返回 `Cache-Control: no-store`，配合新版资源版本参数刷新缓存。

#### 2026-12-18 只读快照与验证范围

CEO 重启 supervisor 后通过 HTTP API 只读查询项目 `558a2f45-bdb4-4e04-a1c8-8fcbd0ea1b52`，未写 DB。该次结果随新增用量变化，不作为固定基准。

| 字段 | 当次结果 |
|---|---|
| `local_records` / `cloud_records` / `locality_unknown_records` | 3 / 12 / 1 |
| `local_tokens.known_sum` / `cloud_tokens.known_sum` | 32,194,916 / 15,422,985 |
| `avoided_cloud_cost_microunits` / `estimated_cloud_cost_microunits` | 2,000,182 / 109,514,458 |
| `estimated_saved_ratio` | 0.017936（UI 显示 1.8%） |
| `estimated` / `currency` / `price_version` | true / USD / `openrouter-2026-12-18` |

据 `.teamcraft/qwen4_token_validation.md`，本地 Qwen4 会话 `ses_d780ea35fffe9MIlqD3DzO7WVD` 的 67 条 assistant 记录合计 input 6,850,622、output 51,300、total 6,901,922、cache 0，与 `usage.recorded` 一致。`session_v2.tokens_*` 为超集，不计入。仅证明该样本的 harness 账本一致，未做独立供应商账单对账。

**CEO 定向 pytest 记录**（各组有重叠，文件均位于 `tests/`，不累加）：

| 测试文件 | 结果 |
|---|---|
| `test_model_prices.py test_usage_query_strict.py test_usage_view.py test_api_m505.py` | 66 passed, 32 subtests passed |
| `test_model_prices.py test_usage_view.py test_usage_query_strict.py test_api_m505.py test_usage_m504.py test_harness_usage.py test_opencode_usage.py test_teamctl.py test_opencode_cloud.py test_b3_cloud_transport.py` | 290 passed, 320 subtests passed |
| `test_usage_view.py test_usage_query_strict.py test_api_m505.py test_usage_m504.py test_model_prices.py test_harness_usage.py test_opencode_usage.py` | 189 passed, 251 subtests passed |
| `test_api_m301.py test_usage_view.py test_api_m505.py` | 102 passed |
| `test_usage_view.py test_api_m301.py test_web_m305.py` | 129 passed |

CEO 记录的 `node --check teamcraft/api/web/app.js`、`node --check teamcraft/api/web/next/app.js` 和 `git diff --check` 均通过。CI run `50265981760` @ `75107f8` 为 4/4 success（仅测试级）。文档任务创建时 run `50274366711` @ `749409d` 的 package 已 success，三条测试腿仍 in_progress，未登记全绿。

**边界**：本轮仅同步文档。价格快照与面板比例不证明实际收益或达成 50% 目标。真实云端 E2E、云端 token 对账及经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 **PENDING**，GAP-7 仍 **OPEN**。保留 §12.70 全部限制，M2–M6 **34/34**、Lane A–E 状态及所有 PENDING/OPEN 项不变，不新增独立 tester PASS。 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。

### 12.72 真实 Codex 云端链路端到端验证（2026-12-18，Codex/gpt-6.3-astra）

CEO 执行的首个真实 Codex/OpenAI 云端 transport 只读样本通过。前置 rollout 用于 provider attestation，调度后的 worker 使用另一会话。审批、预留、派发和终结采集均能追溯到该任务，Usage API 返回 `exact` + `cloud`。以下命令以片段记录。

#### 环境与前置

- 仓库 base `main` / `origin/main` @ `76c2d62`（运行库 `.teamcraft/teamcraft.db` 项目 `558a2f45-bdb4-4e04-a1c8-8fcbd0ea1b52`，未改仓库代码/测试）。
- 本机 Codex：`codex-cli 0.178.0`；OpenCode v2.4.1；Claude 2.1.348（本轮未调用 Claude/OpenCode 云）。
- 先执行真实 `codex exec --skip-git-repo-check -m gpt-6.3-astra ... "Reply with exactly the word OK..."`（临时工作目录 `/private/var/.../T/tc-codex-exec-fxminu8u`）生成真实 rollout：
  - session `01a288b0-7f22-70e1-98c8-eb7f1d96ef58`
  - `rollout-2026-12-18T18-26-38-01a288b0-7f22-70e1-98c8-eb7f1d96ef58.jsonl`
  - 1 response；input 12321 / output 5 / total 12326；attested_model `gpt-6.3-astra`；digest `0f3750ab186116aee3ed5aabc696e1da0aa1e1714b650c8460d1de29d8e0f3af`。
- `.teamcraft/routes.json` 增加（保留原 qwen4 local 条目）：
  `{"harness":"codex","provider":"openai","model":"gpt-6.3-astra","locality":"cloud","assurance":3,"cost_rank":1}`。
- `teamctl providers-probe --harness codex`：harness snapshot healthy，version `codex-cli 0.178.0`，digest `ea1af541b620131d45efd7aab49a895c0275dba69d7bdee37a97a49c686e38f4`。
- `teamctl providers-probe --attest-codex-rollout <fresh rollout>`：provider snapshot healthy，reason `ledger_attested`，models `["gpt-6.3-astra"]`，digest `52db54cdee7257ed76f62c3ffa13e1005efdfe908df273c0d79c7b89ae5e8ced`。
- 项目 cloud budget 通过核心 API 配置为 `max_input_tokens=100000, max_output_tokens=None, max_cost_microunits=None, require_approval=True, enabled=True`（actor `ceo-cloud-e2e`）；先前 all-three-caps 配置因无任务历史成本基线被保守拒绝（`budget_unknown_conservative_denied`），最终沿用 Phase4 测试同类输入上限语义（input-only cap）。另：`create-task` 产生的 `ready` 任务先写入了一条显式 exact zero usage seed（`source=billing`, role=worker, input/output/total/cache=0, 无 attempt，usage_id `usage-f9545de0d92057a30e7c1860c4d21f4619308a66`，event seq 1727）；该条仅为严格预算提供已知基线，**不计作模型真实用量**。

#### 真实云任务

- Task：`2aa289be-2d0e-43dd-9040-b4feef18292b`，title `cloud e2e real codex gpt-6.3-astra`，kind scout，risk normal，ownership `[]`（只读），最终 status `verifying` version 3。
- 任务文本：`Read-only real cloud transport verification task. Reply with exactly OK. Do not modify any files and do not run commands.`
- CEO `cloud-decide approve`（真实初始化 CEO pane）：
  - task version 1，decision approve，selection `codex/openai/gpt-6.3-astra`
  - projected input 50000；idempotency key `cloud-e2e-codex-20261218-approve-2`
  - command `c3a6aaa1-1ddc-4338-80f3-1a0bbf3f672e`，state `confirmed`，actor `ceo:04e6ebb8-80ad-47f3-88f7-d0712120daea`
  - `escalation.cloud_approved` seq 1732，binding_digest `04cb23641312b7b02073a1faadb4381829c90f66789e630111ebbc0b1bd830a8`，catalog_digest `edbf0e310b76f61aece0821f7abc5d5b2980a988b570bd98e8a23e0d141d0585`
- scheduled launch：`teamctl launch --role developer --name cloud_e2e --kind codex --route --scheduled-task-id 2aa289be-2d0e-43dd-9040-b4feef18292b --concurrency-limit 2 --label ...`
  - 初次 `--concurrency-limit 1` 被 `concurrency_quota` 拒绝（CEO 任务占用 1 slot）；改为 2 后成功。
  - Attempt `d917a52f-7012-4383-a7b7-e3fdf2b5672c`；member `cloud_e2e` pane `w9:p35` terminal `term_662e5f5bf2c1065`；prompt submitted，workdir 项目根。
  - `attempt.capability_snapshot` seq 1734；`route.decided` seq 1735（locality `cloud`，decision_digest `59f20ab37d153375fbdfbbeeb8ff9ac39b881286af8c37b0dcea35cd04e620a5`）；`escalation.cloud_decision` seq 1736 reason `cloud_escalation_authorized` effect `reserved`；`scheduler.cloud_reserved` seq 1737 transport `teamctl.launch_reserved`，decision_digest `cd739effeb09bc4810ebab61151a53082c48bc4da83021c756a55a77d91571b2`，harness/provider digests 同上。
  - 真实 Codex 在 pane 内 3s 内回复 `OK`，agent idle；Herdr native agent_session `01a288b1-b050-7250-bfe6-9ed7f17f4020`；TeamCraft session id `3c15d1e3-cdc0-49f1-ad07-449a3c6c23e3`。
- `teamctl complete cloud_e2e` 后：Attempt status `finished`；Task `verifying` v3；`usage.collection_requested` seq 1902；`usage.session_binding` seq 1904；`usage.recorded` seq 1905；`usage.collection_finalized` seq 1906 status `exact` reason_code `collected`。

#### 终结采集与 Usage API 核对

- 原始 Codex rollout：`~/.codex/sessions/2026/12/18/rollout-2026-12-18T18-27-56-01a288b1-b050-7250-bfe6-9ed7f17f4020.jsonl`
- raw parse：available true, provider openai, model gpt-6.3-astra, response_count 1, input 14255, output 5, total 14260, cached_input 6272, reasoning_output 0, digest `1a3da0408dda8a607fd7309617202d6c34b220140602b6cf42edf908ef9f5ffa`, attested_model `gpt-6.3-astra`, attested_response_at `2026-12-18T10:28:01.196000+00:00`。
- TeamCraft `usage.recorded`（usage_id `usage-14a76656842884ffd182d3af785d00c73574dac8`，record_digest `14a76656842884ffd182d3af785d00c73574dac8fcffd596932dc8aa18c60aaa`）：role worker, source `harness_session_ledger`, precision `exact`, harness `codex`, provider `openai`, model `gpt-6.3-astra`, locality `cloud`, input 14255, output 5, total 14260, cache 6272, response_count 1, attempt `d917a52f-7012-4383-a7b7-e3fdf2b5672c`, recorded_at `2026-12-18T10:28:01.274000+00:00`。与 raw rollout 完全一致。
- `usage.session_binding` ledger_ref path 指向该 rollout，digest 相同 `1a3da040...`，native_session_id `01a288b1...`。

| worker 用量来源 | input | output | total | cache | response_count |
|---|---:|---:|---:|---:|---:|
| 原始 rollout | 14255 | 5 | 14260 | 6272 | 1 |
| `usage.recorded` | 14255 | 5 | 14260 | 6272 | 1 |
| Task Usage API 真实记录 | 14255 | 5 | 14260 | 6272 | 1 |

- Task Usage API（HTTP `GET /api/v1/tasks/2aa289be-2d0e-43dd-9040-b4feef18292b/usage`）：
  - record_count 2（seed + real）
  - real item：locality `cloud` / locality_label `cloud`, precision `exact`, source `harness_session_ledger`, quantities input 14255 / output 5 / total 14260 / cache 6272 / response_count 1；cost unavailable（未注册价格时单独成本不可用）
  - task savings：cloud_records 1, locality_unknown_records 1, estimated_cloud_cost_microunits 116749（默认价格表按实现公式估算）, estimated_saved_ratio null / reasons `no local usage records in scope — savings ratio unavailable`。
- Project Usage API after test（只读快照，随新用量变化）：record_count 19；local_records 3, cloud_records 14, locality_unknown_records 2；local_tokens known_sum 32194916；cloud_tokens known_sum 15422985；estimated_cloud_cost_microunits 112486971；avoided_cloud_cost_microunits 2000182；estimated_saved_ratio 0.017471（UI 约 1.7%）；estimated true, currency USD, price_version `openrouter-2026-12-18`。
- Strict budget usage after test：`usage.task_token_usage` = input 14255, output 5, total 14260, cost_microunits None；配置 cap input 100000 未超。

#### 证据边界

仅覆盖一个 provider、一个模型、一次只读调度，无法推断其他模型或多次运行的稳定性。独立 OpenAI 账单对账、正式 transport 级 cloud-vs-mixed 对照、Claude 和 OpenCode 真实云端 transport 调用仍 **PENDING**。Claude 原生格式未核实。成本和节省比例均为估算。

GAP-7 仍 **OPEN**。M2–M6 **34/34** 与 Lane A–E 状态不变，无新增独立 tester PASS。原验证期间变更了运行库 `.teamcraft/teamcraft.db` 和 `.teamcraft/routes.json`。本轮仅登记文档，未改运行库、代码、测试、协议或 CI。

**后续更新（2026-12-18，见 §12.73）** 新增 Codex 重复只读、可写、第二模型及 OpenCode 真实通过样本。Claude、独立账单对账、完整人工接管和正式 transport 对照仍 PENDING。 **后续更新（2026-12-21，见 §12.74）** 隔离项目已完成 Claude CLI 发现与正式成员验证，TeamCraft 云端验证仍 PENDING。

### 12.73 A 类任务执行登记（2026-12-18）

以下按预算基线、真实执行、未闭环事项及验收顺序登记。样本仅验证对应调用与原生账本，成本为估算。M2–M6 **34/34**、Lane A–E 和 GAP-7 **OPEN** 不变。本次文档同步未改运行库、代码、测试、协议或 CI。

#### A8 零用量基线产品流程（提交 `0dd7f07`）

- 新增 `teamcraft/usage.py::record_zero_baseline` 与 `.agents/skills/teamcraft/scripts/teamctl.py` 命令 `teamctl task-usage-baseline --task-id ID --actor ACTOR --reason REASON`；新增 `tests/test_task_usage_baseline.py`（231 行）；`teamcraft/usage.py` +70，`teamctl.py` +33。合计 3 个文件新增 334 行，无 schema 或 migration 变更。
- 行为：仅允许无 Attempt 且无其他 usage 的任务；写 `source=budget_baseline`, `precision=exact`, input/output/total/cache 均为 0，`attempt_id=null`, `cost_microunits=0`, `currency=USD`, `price_version=zero-baseline-v1`, `role=worker`；审计 actor/reason 存入 usage 事件 `payload["audit"]`；同任务重放幂等返回原记录（replayed=true，无新事件）；已有 Attempt 或非基线 usage 时拒绝且零写入；不弱化通用 unknown=NULL 语义。
- 验证命令（CEO 复跑）：`.teamcraft/venv/bin/python -m pytest -q tests/test_task_usage_baseline.py tests/test_teamctl.py tests/test_usage_m504.py tests/test_strict_budget_p3.py tests/test_b3_cloud_transport.py tests/test_b4_approval.py tests/test_cloud_e2e_phase4.py` → **173 passed, 105 subtests passed** (21.55s)；`git diff --check` 通过。
- 真实验证：后续 OpenCode/Codex E2E 均用 `task-usage-baseline` + all-three-caps cloud budget（input 100000 / output 20000 / cost 500000）审批成功，证明不再需要手工 seed/input-only 绕行。

#### A3 真实 OpenCode 云端 transport E2E（通过）

- 真实 OpenCode v2.4.1 `deepseek/deepseek-flash`（DeepSeek V4.1 Flash 1214）；前置真实 `opencode run --format json --model deepseek/deepseek-flash ...` 生成 attestation 用会话 `ses_d77420be6ffe9dLrsHt2YL0TD3`（cost 0.000104274；input 439/output 2/reasoning 23/cache read 7808）。
- `.teamcraft/routes.json` 运行时增加 `opencode/deepseek/deepseek-flash` cloud 条目（保留 qwen4 local、codex 条目；运行库文件未入库）。
- `providers-probe --harness opencode`：harness healthy opencode v2.4.1，digest `b206bcea2000e5df61dc95b7570ae0fb9221491ff9dfc54f732b99955200ac50`；`--attest-opencode-session ses_d77420be6ffe9dLrsHt2YL0TD3`：provider deepseek healthy ledger_attested，models `["deepseek-flash"]`，digest `fc1461d98d390b7e8fc27359eb3fe5171dfd1208ef6c7e1311a92993a51ab45e`。
- Task `8f183ee1-298a-473c-aa8b-def7550f4ee0`（read-only，kind scout）；`task-usage-baseline` usage_id `usage-3582aefa15c8b7123abef8d670655dad88fe9d1d`；`cloud-decide approve` command `1d514e6f-a2e6-4dfb-a02e-a3b78be6fd38`（binding_digest `ef0bd44a5cab1a7dce19f298ae0ed8303dec9730c1f3468d00669b4dce4611fb`）；`escalation.cloud_approved` seq 2329；`route.decided` seq 2332；`escalation.cloud_decision` seq 2333 authorized/reserved；`scheduler.cloud_reserved` seq 2334 transport `teamctl.launch_reserved`。
- 首次 launch 因 shell 环境继承 `OPENCODE_CONFIG_CONTENT` 被安全拒绝 `cloud OpenCode config override refused`；清除 `OPENCODE_CONFIG_CONTENT/OPENCODE_CONFIG` 后成功（预期安全边界）。
- Attempt `9568ab62-94a9-45c8-8a88-e96259a32405`，member `cloud_e2e_oc` pane `w9:p38`，真实 native session `ses_d7741be44ffe29Oas0JSxWneh2`，真实回复 `OK`（约 1.2s）；`teamctl complete cloud_e2e_oc` 后 Attempt finished、Task verifying v3。
- 事件：`usage.collection_requested` seq 2521；`usage.session_binding` seq 2523；`usage.recorded` seq 2524 usage_id `usage-7bf101f6fb65679a7b542804377707516138d371`；`usage.collection_finalized` seq 2525 status exact reason collected，ledger_digest `b342c672c3e7e7800584e2a89364e30a644cf15b733d0afd7e7e71c2d55d38a7`。
- 对账 raw OpenCode session（`read_opencode_session`）：available true，provider deepseek，model deepseek-flash，attested_model deepseek-flash，response_count 1，input 7574，output 85，total 7659，cached_input 2944，reasoning 83，digest `b342c672...`；与 `usage.recorded` 完全一致；Task Usage API 真实 item exact + cloud，savings cloud_records 1 / unknown 1（baseline），estimated_cloud_cost_microunits 324。

#### A6 真实 Codex 扩大样本（重复 + 可写 + 第二模型）

##### A6a `gpt-6.3-astra` 重复只读样本（通过）

- 新真实 attestation rollout session `01a288be-a196-7bb0-9681-a684cbcf7312`（用于 provider attestation，非 worker 用量记录）；provider openai digest `278063bc7f1b4b727061909089c8d0fdabd4662e00109e86e2fedeb97eb78b6e`，harness codex digest `c2cf43d2a5dd3c16477a5d4dfc4221b68bf3d66de6ac59d5c0985803d870f854`。
- Task `9e03886a-2db6-4ee8-8da7-c86436ad9dca`，baseline `usage-81295b4e876a1e88c4f19ef836a6b262390f0eb0`，attempt `f8a8d761-e639-4f18-841e-ba02a6fc8ff0`，native `01a288be-f726-73e3-80a0-aa2ec25e9d8c`，回复 OK；usage_id `usage-8a3a383c4ed3480f91dc7ed8c6e55e364f16a5d6`，input 14258 / output 5 / total 14263 / cache 6272 / rsp 1，digest `d09d6a70e161d7688463464b65f90bf1d9937309abbb3b3d7614963ef37d4d91`；与原始 rollout 完全一致，usage events seq 2743/2745/2746/2747，final status exact。
- Usage API：真实 item exact + cloud；savings cloud_records 1、unknown 1（baseline）、estimated_cloud_cost 116773。

##### A6b `gpt-6.3-astra` 可写任务（通过）

- Task `55493483-fd52-4580-8c82-f0b9716d18f9` ownership `.teamcraft/e2e_artifacts/**`（非只读）；baseline `usage-56110114eb978fa957cb9e159eca4cd6d44e33cc`；attempt `7e27fda3-b6e1-4cee-b709-2916716e7145`；native `01a288bf-38bf-7940-8e47-4c94321dce2e`；真实写入 `.teamcraft/e2e_artifacts/codex_nonreadonly.txt` 内容 `OK\n` 并回复 DONE；usage_id `usage-327101bc888e7042990fe831949ae022480f5518`，input 28760 / output 273 / total 29033 / cache 20566 / rsp 2，digest `21727e582194146db728dbcad653538e57c89fd51875d11f58705eaa78203475`；与原始 rollout 完全一致；events seq 2955/2957/2958/2959，final exact。
- Usage API：真实 item exact + cloud；savings cloud_records 1、unknown 1（baseline）、estimated_cloud_cost 249227。

##### A6c 第二模型 gpt-6.1-terra（通过）

- `codex exec -m gpt-6.1-terra` 真实 rollout session `01a288c0-8059-7213-abcf-aca30e2ea623`，attested_model gpt-6.1-terra，digest `bb3f95f85dfa60a9f66330ecd450853396a23972ebaf5ba8f3b0dbaa27903455`；provider openai snapshot digest `8187e2c104e2d3da56a75dfb7c7539c7e907396f799c1203aed36f0a19b53eb5`；harness codex digest `5b6f4038d1c4797fef1ac306e1e5718a689ed05b23116b820b0cf3d7b225ebbe`。
- Task `6fdac1c3-2325-4887-b2ad-b2be83485835`；baseline `usage-ec8cd11f0970ca67424a872f407feb176eb58cab`；attempt `ca60a82d-e584-4929-8f0d-ffc852a3f11c`；native `01a288c0-c2c2-7463-8ebb-cad1c0730559`；回复 OK；usage_id `usage-1916fbb2bd97d2dbcd4b21285d4d7dc4b3cd12a3`，input 15125/output 5/total 15130/cache 6400/rsp 1，digest `78ac0ede719980a7eb5eddbaf44514272cd44230cff8cfe23434a48446902624`；raw rollout 完全一致；events seq 3426/3429/3430/3431，final exact；Usage API exact + cloud，estimated_cloud_cost 15470。

##### A6d 失败负样本：另一次 `gpt-5.6-terra` 调度

- Task `ac917fd4-0cef-4fdd-8963-8d485437ae4f`，attempt `ba0b1cad-a84b-47d8-8d62-4c4ce65e92d9`；pane 显示 CLI 将模型改为 `gpt-6.1-terra low`，native identity missing，未产生真实模型用量记录（仅保留事前 zero baseline）；`usage.collection_requested` seq 3191，最终 `usage.collection_finalized` seq 3428 `status=unavailable, reason_code=identity_missing, usage_id=null`（未伪造 0/未封存错误记录）。不作为通过样本，仅记录模型名称、交互 CLI 行为及 native 身份缺失，不归因于 reader。

#### A4 Claude 真实格式核查（只读，sanitized）

- Claude CLI `2.1.348`；`~/.claude/projects` 8 project dirs / 44 jsonl；当前项目目录 3 文件。经授权只统计结构，不读取或输出消息正文、工具参数或凭据。详细 sanitized 报告 `.teamcraft/claude_real_format_report.md`。
- 真实 assistant 行带大量额外字段（cwd/version/requestId/...）且无 `message.provider`；message keys/usage keys 远超 C1；`stop_reason` 为 tool_use/end_turn；sessionId 与 stem 有 mismatch；parentUuid 非严格线性链。
- 当前 `read_session_ledger('claude', real_file, sessions_root=...)` 返回 `ledger_unattributed`；`probe_attested_provider('claude','anthropic',...)` 返回 unknown/ledger_unattributed、models=()。
- 决定：不启用 CLAUDE_COMPATIBLE_VERSIONS / Claude harness gate；真实 Claude 云端 attestation/E2E 仍 PENDING（需要单独真实格式 reader 规格、usage/cache 语义与安全评审）。未改代码/测试/协议/CI，未输出消息正文/凭据。 **后续更新（2026-12-21，见 §12.74）** 隔离项目已完成 Claude CLI 发现与正式成员验证，TeamCraft 云端验证仍 PENDING。

#### A5 独立供应商账单对账（DEFERRED / ACCEPTED LIMITATION，未完成）

- 本轮没有 OpenAI/DeepSeek/Anthropic 官方账单导出或 billing API 授权；禁止读取凭据文件。未伪造账单对账结果。
- 2026-12-20 用户确认该项暂不做，登记为 **DEFERRED / ACCEPTED LIMITATION**；当前仅完成 harness 账本 ↔ TeamCraft `usage.recorded` 对账（Codex/OpenCode，Claude 仅核查格式），成本只标注 estimated，不宣称与供应商账单逐 token 一致。恢复条件：用户提供脱敏账单或授权 billing API 访问。 **后续更新（2026-12-21，见 §12.74）** CLI 返回的 cost 未经独立账单核对。

#### A7 真实云端 needs-human / 人工接管（部分）

- Task `3f1748c0-05b0-4413-bf03-d4b8b70332fe`，`cloud-decide --decision needs-human` command `a0ae3210-1afd-49a9-8006-7fbc5bdbd94c` kind `cloud.review_requested` confirmed；Task status `needs_human` version 2；事件 `escalation.cloud_needs_human` seq 2965 reason_code `ceo_uncertain`、actor `ceo:04e6ebb8-80ad-47f3-88f7-d0712120daea`、dedupe_key `cloud-review:3f1748c0-05b0-4413-bf03-d4b8b70332fe`；Wake `dcdd5489-5553-4881-98ec-f240537589cb` state `pending`, priority 100, target ceo。
- 生产代码在 `teamcraft/api/command.py:1265` 调用 `approve_retry`，可通过 `human_reconciled` 将任务恢复到 `ready`（`teamcraft/recovery.py:1031`），但要求已有 Attempt（同文件第 960–962 行）。A7 样本在首次云审批前尚无 Attempt，缺少适用的恢复路径和产品 CLI 表单化入口。任务保持 `needs_human` 等待人工处理，完整人工接管 E2E 仅部分通过。

**后续更新（2026-12-21，见 §12.78）** 无 Attempt 的 needs_human 人工接管恢复入口（Core/CLI/API）已补齐并离线测试通过；真实 A7 样本仍保持 needs_human 等待人工，完整人工接管 E2E 未宣称通过。

#### A1 CI

- CI run `50276702095` @ `6725ecd` 已 **4/4 success**（测试级，package、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。更早的 `50265981760` @ `75107f8` 4/4 success。
- 本地提交 `0dd7f07` 尚未推送，推送后将触发新 CI，结果待定。

#### A2 独立只读 tester

- Task `d3a3d9dd-c46b-4d6b-80f6-53d497b65fc9`（`tester_a_tasks`，attempt `2989e4e4-cb98-4d8a-8f86-48e8fb9bc1e1`）判定 **PASS（离线只读验收）**。
- 独立复跑指定 7 个文件的测试，**173 passed, 105 subtests passed**（20.50s）。`git diff --check`、工作树检查和 6 个 Task 的运行库证据核对均通过。
- tester 仅做离线测试和只读证据复核，未重新执行真实云调用，未修改文件或运行库。本轮文档已修正两项低严重度措辞观察，分别涉及 A6d 的事前零基线和 A7 的恢复条件。

### 12.74 M6-07 正式成员 E3–E6 真实验证（2026-12-21，Claude CEO + agy CTO/Dev）

2026-12-20 因 `no_credential` 登记的 **DEFERRED** 已由本次运行更新。Claude CEO 完成初始化并处理 Wake，Dev 的第二个 Task 经验证和审批后达到 `done`。初始化采用 `assumed_default`，无 host-trusted receipt。

本地证据为 `.teamcraft/claude_m607_discovery_validation.md` 和 `.teamcraft/m607_e3_e6_evidence.md`，均由 Git 忽略。

#### 正式成员测试环境与隔离

- 隔离测试项目：`/private/var/folders/bs/5n8mn8f15_5bvg28xlsw65b00000gp/T/tc-m607-formal.jKDO4e`
- 隔离项目 ID：`cd643f66-064a-407f-928d-9b7a47726a34`
- 仓库基线：`main == origin/main @ c97f4ad`；主项目 `.teamcraft/teamcraft.db` 未写入，主仓库未修改。
- 真实运行中全部临时 pane 已关闭（主仓库工作树干净）。

#### E1/E2 直接 Claude CLI 最小测试（2026-12-21，见 `.teamcraft/claude_m607_discovery_validation.md`）
- Claude Code：`2.1.348`；binary `/Users/baiyu10/.local/bin/claude` → `/Users/baiyu10/.local/share/claude/versions/2.1.348`；sha256 `a95db1e78c6bc8c8554f5b88f3db8876b0990f60947bfc394bfd6aab237dedfc`；auth `loggedIn=true`、`oauth_token`、`firstParty`。
- 临时项目安装 117 changes；`.claude/skills/teamcraft`、`.claude/skills/teamcraft-ceo` 与 canonical 字节一致；protocol `1.1.0 / 256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`。
- 真实 `claude -p --output-format json --tools Read,Skill --allowedTools=Read,Skill -- ...`：rc 0，模型 `claude-opus-5-5`，session `cba3321d-d363-45a7-add8-794321729e21`，cost `$0.0655034`，返回 `{"loaded": true, "protocol_version": "1.1.0", "sha256": "256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451"}`；session JSONL `skill_listing` 含 `teamcraft`、`teamcraft-ceo`，`instructions` 含项目 `CLAUDE.md`；`~/.claude/skills` 无 teamcraft 干扰。
- 边界：仅直接 CLI 测试，未作为 TeamCraft 正式成员；不构成 M6-07 E3–E6 完整链路。

#### E3–E6 正式成员真实运行（Claude CEO + agy CTO/Dev，2026-12-21）
- 角色/模型：
  - CEO：Claude Code `2.1.348`（oauth_token/firstParty，Opus 5.5），仅本次隔离测试的正式 CEO；使用 `--dangerously-skip-permissions`（临时隔离项目）。
  - CTO：`agy 1.6.1` + `gemini-4-neon-medium`（agy neon），只读设计检查；输出 `CTO_PLAN_OK`（Task `456c21de-cdfd-4255-912a-70b882725001`，attempt `984dcf35-cf0f-4826-8794-375540542025` 后因初始未安装 Herdr agy integration 被 cancelled；`herdr integration install antigravity-cli` v4 安装后 Dev 正常）。不把该 CTO attempt 计为完整成员验收。
  - Dev：`agy 1.6.1` + `gemini-4-neon-medium`，可写 worktree 成员 `dev_e6_agy2`。
- 安装/首次启动：`teamctl launch --role ceo --kind claude --name claude_ceo_m607 ...` 首次被 Claude folder trust 与 bypass-permissions 二次确认阻塞；通过 `herdr agent send-keys` 确认后进入 Claude Code v2.1.348，native session `53e231a5-9db6-43ce-830f-964fe421207b`（source `herdr:claude`，pane `w9:p3G`，terminal `term_6631c1055d18f70`）。

##### E3 初始化

`teamctl resume claude_ceo_m607 --prompt-action send` 提交 CEO bootstrap prompt（command `27f6b69c-0d08-4a67-9f2d-69f8d06c9676`，prompt_sha256 `b84462929ce6d7acb3a89c5a78b870d182c6998d15c906bd60aebe7d1f1ab405`，transport submitted）；`ceo_initializations`：`state=initialized`、`receipt_source=assumed_default`、`identity_mode=native`、native_session_id `53e231a5-...`、teamcraft_session_id `78c40f35-6860-4e1f-a18d-2b4212018fc0`、protocol 1.1.0/256baa3f...6451、runtime_skill_hash `087f6c8b...c08c`、snapshot_digest `48f8d31e...094e3`；事件 `ceo.initialization.discovered` seq14 → `unknown` seq18 → `assumed` seq21。Claude 真实读取协议/Skill 并返回一致 challenge JSON（protocol_version/hash/nonce/native_session_id/teamcraft_session_id/snapshot_digest 等）。

##### E4 派工/Prompt

Claude pane 真实收到 bootstrap prompt 并处理（command confirmed/submitted，身份/pane/terminal/session 绑定已核验）；Dev agy `dev_e6_agy2` 使用 `teamctl launch --role developer --kind agy --name dev_e6_agy2 --delivery local_only --ownership src/feature.py --agent-arg=--model --agent-arg=gemini-4-neon-medium` 启动，Attempt `b3e9f929-76f4-4085-828e-cbc531f84985`，native session `41f07ecf-f66c-4847-adfd-4bd17270aa37`（source `herdr:antigravity_cli`），prompt 成功提交；Task `6228e80f-0828-431c-ac83-ad94ef26ab19`；follow-up worktree prompt 后 agy 完成修改/测试/输出 final WorkerReport。

##### E5 Wake

`wake-request --target-ceo-name claude_ceo_m607`（`ceo.wake_requested` seq217）→ `wake-dispatch` 返回 status submitted、wake `f638d78e-d063-4964-bb1e-85eef36220f8`、target_session_id `53e231a5-...`；事件 `wake.sending` seq220、`wake.submitted` seq222；Wake 状态 `processed`，submitted_at `2026-12-21T03:07:22.644334+00:00`、acknowledged_at `2026-12-21T03:07:34.621040+00:00`、processed_at `2026-12-21T03:07:38.396552+00:00`，ack/processed cursor seq 107；Claude pane 实际读取/响应 Wake 并在协议内处理（未越权重派/审批）。

##### E6 验证与交付

- Dev Task `6228e80f-0828-431c-ac83-ad94ef26ab19`（execution_policy `{"delivery":"local_only"}`，ownership `src/feature.py`），Attempt `b3e9f929-76f4-4085-828e-cbc531f84985`，worktree allocation `wta-d30d372a0f11df052db067569480ce59`，branch `tc/6228e80f-0828-431c-ac83-ad94ef26ab19/b3e9f929-76f4-4085-828e-cbc531f84985`，base `9934c1331a9521749b4987bb0351835e2981fb3b`；Worktree `/private/var/.../T/tc-m607-formal.jKDO4e/.teamcraft/worktrees/b3e9f929-76f4-4085-828e-cbc531f84985`。
- agy 真实编辑 `src/feature.py`：`FLAG = "BASE"` → `FLAG = "M607_E6_OK"`；运行 `python3 -B -m unittest discover -s tests -v` 通过；输出 final WorkerReport JSON；persisted report digest `f44fd708d3e196d49cc065b155750b56650305a1f8e88902887bf4ff8c45bd3b`。
- verifier profile `test` v2 config_digest `3d9ffa5b47831bc82e37b0f1536adbc420642aef5c895ce2a520938725111bbd`（argv `python -B -m unittest discover -s tests -v`）；`worktree-verify-suite` verdict `pass`，verification `f4c182a1-248f-468f-8450-ab818ce181eb`；Task version 4 → final `done` v5；Attempt `finished`。
- Commit `8057b174f5eeae8c6db4157fa74f6b168f9159a2`（diff_digest `c8673ad9509770e885c4f5d34d636fe89a2f78e969cf3adb0e3973bd598d7659`，file_count 1）；Ship evidence `evt-dse-9eec89156b17e7faa4200aa5f7771ced3dbef159`（delivery_mode local_only，verifier digest `69cd9fa57da0e0b4a77db17fdce74a99a9cae94a159ef953019fe63abced32cf`）；Approval `evt-dap-26412e44c7d5d51fe1f26badebd089d802ca50ce` decision accept、actor ceo、task_status_after done；未 push origin。

#### 负样本与验证边界

- 首次 Dev 运行（Task `9f14b45a-1f4d-46cc-921b-3245944f90da`）的 verifier 因未加 `-B` 在 worktree 产生 `src/__pycache__`、`tests/__pycache__`，后置 Diff Gate 以 unowned 变更拒绝，verdict `error`，Task 进入 `needs_human`；未用于通过证据。第二次用新 Task/Attempt（上述 6228...）+ `-B` verifier 复跑得到 pass。
- agy 初始 Herdr integration not installed（`herdr integration status` 显示 antigravity-cli not installed）已执行 `herdr integration install antigravity-cli`（v4）后 Dev native session 正常上报；`claude` integration 状态显示 outdated v10 < v11（未升级，但本次 E3/E4/E5 native/Wake 成功）。
- 本机 agy 为 `1.6.1`，代码 `AGY_COMPATIBLE_VERSIONS` 仍为 `{"1.6.0"}`；本次为 direct launch 实操，未扩大 router/probe 版本契约。
- 这次正式运行是在隔离项目中使用 Claude CLI 的云端 OAuth 模型（FirstParty / Opus 5.5），未经过 TeamCraft cloud transport/attestation 路径。仍未做真实 Claude cloud attestation reader / contract E2E / 账单对账 / 正式 cloud-vs-mixed 对照（这些仍是 PENDING）。
- 未重跑 M6-07 的 E7/E8（历史 2026-11-28 关闭证据保留；本次只完成 E1/E2 直接测试 + E3–E6 正式成员链路）。

**后续更新（2026-12-21，见 §12.75）** E7/E8 已补跑通过；E1–E6 结论与环境注不变。

### 12.75 M6-07 E7/E8 补跑（2026-12-21，real/mock 分栏与协议 0 漂移）

- 复核时间（UTC）：CEO 2026-12-21T03:21–03:22Z；独立只读 tester `tester_m607_e7e8` 2026-12-21T03:23–03:24:35Z
- 仓库 HEAD：`e55363507c3d98b16b8a6761de15fb4baa0823f6`；复核前后 `git status` 干净
- Python：3.15.2（项目 venv）
- 隔离项目：`tc-m607-formal.jKDO4e`（项目 ID `cd643f66-064a-407f-928d-9b7a47726a34`）
- 真实运行基线：2026-12-21 E3–E6（Claude Code 2.1.348 CEO + agy 1.6.1 `gemini-4-neon-medium` CTO/Dev），见 §12.74
- 复核为只读 + 离线测试；真实模型调用 0；未修改任何文件/运行库

#### E7 — real/mock 分栏（PASS）

| 维度 | real（复核 §12.74 既有记录） | mock（离线补跑） |
|---|---|---|
| harness/version | Claude Code 2.1.348 CEO + agy 1.6.1 CTO/Dev（`gemini-4-neon-medium`） | Python 3.15.2 unittest、Fake Herdr、脚本化本地 E2E，无真实 Claude 或模型调用 |
| hash | Claude `a95db1e7...dedfc`，协议 `1.1.0 / 256baa3f...6451` | 主仓库 HEAD `e553635`（完整值见上） |
| timestamp（2026-12-21 UTC） | 03:00–03:08Z | tester 03:23–03:24Z |
| origin | 隔离项目真实运行及临时 DB | 主仓库本地 `tests/` |
| 发现 | CLI 加载项目技能 | `test_m607_claude_discovery` |
| 初始化与协议 pin | native CEO，`assumed_default` | `test_ceo_initialization_m208`、`test_ceo_protocol_m108` |
| 安装与副本 | E8 全量清点 | `test_install` |
| Wake | processed | `test_wake_m209` |
| 验证与交付 | 本地提交通过验证和审批 | `test_local_e2e_m606`（脚本化） |

**real 证据链**

- 发现（E1/E2）：真实 `claude -p` session `cba3321d-d363-45a7-add8-794321729e21`，`claude-opus-5-5`，cost `$0.0655034`，返回 `{"loaded": true, "protocol_version": "1.1.0", "sha256": "256baa3f..."}`；`skill_listing` 含 `teamcraft`/`teamcraft-ceo`，`instructions` 含项目 `CLAUDE.md`。
- 初始化（E3）：CEO `claude_ceo_m607`；`ceo_initializations` state=`initialized`、receipt_source=`assumed_default`、identity_mode=`native`、native_session_id `53e231a5-9db6-43ce-830f-964fe421207b`、protocol 1.1.0/256baa3f...、runtime_skill_hash `087f6c8b...c08c`、snapshot_digest `48f8d31e...094e3`；事件 seq14 discovered → seq18 unknown → seq21 assumed。
- 派工/Prompt（E4）：bootstrap command `27f6b69c-0d08-4a67-9f2d-69f8d06c9676`、prompt_sha256 `b84462929ce6d7acb3a89c5a78b870d182c6998d15c906bd60aebe7d1f1ab405`、transport submitted；Dev `dev_e6_agy2` native session `41f07ecf-f66c-4847-adfd-4bd17270aa37`，prompt submitted。
- Wake（E5）：wake `f638d78e-d063-4964-bb1e-85eef36220f8` state=`processed`；submitted_at `2026-12-21T03:07:22.644334+00:00`、acknowledged_at `03:07:34.621040`、processed_at `03:07:38.396552`。
- 验证/交付（E6）：Task `6228e80f-0828-431c-ac83-ad94ef26ab19` status=`done` v5；Attempt `b3e9f929-76f4-4085-828e-cbc531f84985` finished；verification `f4c182a1-248f-468f-8450-ab818ce181eb` status=`pass` exit 0；commit `8057b174f5eeae8c6db4157fa74f6b168f9159a2`；ship `evt-dse-9eec89156b17e7faa4200aa5f7771ced3dbef159`；approval `evt-dap-26412e44c7d5d51fe1f26badebd089d802ca50ce` decision=accept。负样本 Task `9f14b45a-1f4d-46cc-921b-3245944f90da` 保持 `needs_human`（`__pycache__` 越界，不计通过）。
- 协议漂移（E8）：见下文，7/7 MATCH、0 DRIFT。

**mock 命令与结果**

`PYTHONDONTWRITEBYTECODE=1 /Users/baiyu10/Agent/CodeX/teamcraft/.teamcraft/venv/bin/python -B -m unittest tests.test_m607_claude_discovery tests.test_ceo_protocol_m108 tests.test_ceo_initialization_m208 tests.test_install tests.test_wake_m209 tests.test_local_e2e_m606`

- 总结果：**130 tests OK**，34.889s（tester 2026-12-21T03:23:52Z；单文件后段 03:24:31Z）；CEO 同命令复跑 130 tests OK 34.012s（03:21:12Z）
- 单文件：`test_m607_claude_discovery` 8 OK (0.022s)；`test_ceo_protocol_m108` 9 OK (0.104s)；`test_ceo_initialization_m208` 50 OK (1.934s)；`test_install` 23 OK (3.330s)；`test_wake_m209` 13 OK (0.335s)；`test_local_e2e_m606` 27 OK (32.348s)

- 分栏结论：real 与 mock 分列记录，永不合并，各自带 harness/version/hash/timestamp/origin；Mock/Fake 结果不替代真实结果；`prompt_ack`/`event_stream` 保持 `unknown`，无 host-trusted receipt。

#### E8 — 协议 0 漂移清点（PASS，0 DRIFT）

协议正文 canonical：`.agents/skills/teamcraft-ceo/references/CEO_PROTOCOL.md`
- version：`1.1.0`；sha256：`256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`
- detached manifest sha256：`b83b35a4753a717d1eeed09eb832079311af4067926fb6741ff4e170d85b5846`（内容 `{"protocol_version":"1.1.0","sha256":"256baa3f..."}`）

##### 7 组已存在副本（全部 MATCH）
1. 主仓库 canonical：`.agents/skills/teamcraft-ceo/references/`（`.agents` 副本，主仓库无 `.claude/`，不计为 MATCH）
2. 隔离项目 `<tmp>/.agents/skills/teamcraft-ceo/references/`
3. 隔离项目 `<tmp>/.claude/skills/teamcraft-ceo/references/`（Claude 加载路径）
4. worktree `95f7b521-39da-4c5e-980b-465ed034204b` 的 `.agents/skills/teamcraft-ceo/references/`
5. worktree `95f7b521-39da-4c5e-980b-465ed034204b` 的 `.claude/skills/teamcraft-ceo/references/`
6. worktree `b3e9f929-76f4-4085-828e-cbc531f84985` 的 `.agents/skills/teamcraft-ceo/references/`
7. worktree `b3e9f929-76f4-4085-828e-cbc531f84985` 的 `.claude/skills/teamcraft-ceo/references/`

- 协议副本：7/7 MATCH，0 DRIFT，0 MISSING（所有副本 sha256 与 canonical 一致）
- manifest 副本：7/7 MATCH（所有副本 sha256 均为 `b83b35a4...b5846`）
- `~/.claude/skills/teamcraft*`：不存在（无全局团队技能干扰）
- 主仓库 `.claude/`：不存在（absent 未计为 MATCH；`discover_protocol(main, "claude")` 按预期拒绝 missing）

##### 加载路径 `teamcraft.ceo_protocol.discover_protocol` / `verify_protocol` 复核
- 主仓库 canonical（codex）：`1.1.0 / 256baa3f...6451`
- 隔离项目 `.agents`（codex）：`1.1.0 / 256baa3f...6451`
- 隔离项目 `.claude`（claude）：`1.1.0 / 256baa3f...6451`
- worktree 95f7 `.claude`（claude）：`1.1.0 / 256baa3f...6451`
- worktree b3e9 `.claude`（claude）：`1.1.0 / 256baa3f...6451`
- 结论：0 DRIFT，load path 全部匹配 pinned 协议。

##### Runtime skill hash
- `<tmp>/.claude/skills/teamcraft/SKILL.md` sha256：`087f6c8b0ed3e09e85dedadc76c1d3f0648caa04e6fab720b412be953cdec08c`
- `<tmp>/.agents/skills/teamcraft/SKILL.md` sha256：同一值
- 与临时 DB `ceo_initializations.runtime_skill_hash` 记录一致。

##### 环境版本注（重要边界）
- E3–E6 运行固定/记录为 Claude Code `2.1.348`（binary sha256 `a95db1e78c6bc8c8554f5b88f3db8876b0990f60947bfc394bfd6aab237dedfc`；保留版本文件仍存在且哈希一致）。
- 复核时 `which claude` 已指向 `~/.local/share/claude/versions/2.1.353`（`claude --version` = `2.1.353 (Claude Code)`，binary sha256 `c4b5965ddbc5a048f030e4a4ffc7afe572c85de113ecaf26f1ed1dbe2b125de5`）。本次 E7/E8 未在 2.1.353 上重跑 E1/E2 发现或真实调用；不宣称 2.1.353 已验证。

**后续更新（2026-12-21，见 §12.76）** 2.1.353 已完成直接 CLI E1/E2 最小发现复验（未作为正式成员；E3–E6 仍绑定 2.1.348），门禁/云侧 PENDING 不变。

#### 复核结论与边界

- E7：PASS（同一场景 real/mock 分栏成立，不合并）
- E8：PASS（7/7 协议副本与 7/7 manifest 副本 MATCH；load path 全部 MATCH；0 DRIFT；runtime skill hash 一致）
- 本次补跑不改变：`CLAUDE_COMPATIBLE_VERSIONS` 仍为空、运行时门禁仍关闭；TeamCraft Claude cloud transport、真实 attestation reader/contract E2E、独立账单对账、正式 cloud-vs-mixed 对照仍 PENDING；GAP-7 OPEN；34/34 里程碑统计不变。
- 环境观察：当前默认 `claude` 已为 2.1.353（未验证）；E3–E6 证据绑定 2.1.348（保留二进制哈希一致）。
- 独立只读 tester `tester_m607_e7e8`（Codex `gpt-6.3-astra`）除上述默认版本升级外，未发现与既有证据不一致项。

### 12.76 M6-07 Claude Code 2.1.353 E1/E2 最小发现复验（2026-12-21，CTO/Dev agy neon + CEO 宿主机复核）

CTO `cto_claude353` 与 Dev `dev_claude353` 按用户要求均使用 agy `gemini-4-neon-medium`。本地记录见 `.teamcraft/claude_m607_353_validation.md`。Dev 完成 E2 静态核对，标准沙箱禁止访问 `~/.local/share/claude`、`~/.claude` 及出网，真实调用在启动时即被阻断（BLOCKED，rc 127，未产生会话）。Dev 未绕过沙箱，未写仓库 tracked 文件。CEO 在授权宿主机 shell（agy 沙箱外）补跑一次真实 CLI 并复核 JSONL，临时目录保留供复核。

#### E1（CTO 只读确认，CEO 宿主机复核，通过）
- `/Users/baiyu10/.local/bin/claude` → `/Users/baiyu10/.local/share/claude/versions/2.1.353`
- `claude --version`：`2.1.353 (Claude Code)`
- binary sha256：`c4b5965ddbc5a048f030e4a4ffc7afe572c85de113ecaf26f1ed1dbe2b125de5`
- `claude auth status`（仅白名单字段）：`{"loggedIn": true, "authMethod": "oauth_token", "apiProvider": "firstParty"}`

#### E2（Dev 安装 + 字节/协议静态核对，通过；CEO 复核临时目录存在）
- 临时项目：`/var/folders/bs/5n8mn8f15_5bvg28xlsw65b00000gp/T/tc-claude-m607-353.N5kYOm`（canonical `/private/var/...` 同路径）
- `scripts/install.sh --target`：rc 0，117 changes；`.claude/skills/{teamcraft,teamcraft-ceo}` 与 `.agents/skills/...` `diff -rq` rc 0；无 symlink；`CLAUDE.md` 第 1 行为 `<!-- teamcraft-managed: claude-instructions v1 -->`
- `discover_protocol(tmp, "claude")` = `1.1.0 / 256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`，与 manifest 一致

#### CEO 宿主机真实 `claude -p` 最小发现（2026-12-21T05:09:35–05:09:47Z，单次，通过）
- 命令：在临时项目 cwd 运行
  `/Users/baiyu10/.local/bin/claude -p --output-format json --tools Read,Skill --allowedTools=Read,Skill -- 'Load the project teamcraft-ceo skill, read its pinned CEO_PROTOCOL.md / protocol.manifest.json, and return ONLY compact JSON: {"loaded": true, "protocol_version": "<ver>", "sha256": "<hex>"}. Do not modify any files.'`
- 结果：rc 0；`is_error=false`；`subtype=success`；`stop_reason=end_turn`；`num_turns=5`；`duration_ms=9439`；`duration_api_ms=8594`；`permission_denials=[]`
- `session_id`：`3ad264dd-41c8-46a8-a36e-6ab826567241`
- 模型：`claude-opus-5-5`（provider `firstParty`，costBasis `list`）
- `total_cost_usd`：`0.0665888`
- usage：`input_tokens=8`、`cache_creation_input_tokens=9831`、`cache_read_input_tokens=19509`、`output_tokens=675`（其中 thinking 275）
- `result`：`{"loaded":true,"protocol_version":"1.1.0","sha256":"256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451","hash_verified":false}`
  - 观察：模型在要求的 3 个字段外额外返回 `"hash_verified":false`；`loaded/protocol_version/sha256` 与 canonical/manifest 精确一致，实际工具调用已 Read manifest 与 protocol，未修改文件。不据此把 `hash_verified` 当作受信回执。

#### 会话 JSONL 与全局技能核对（通过）
- 会话文件：`/Users/baiyu10/.claude/projects/-private-var-folders-bs-5n8mn8f15-5bvg28xlsw65b00000gp-T-tc-claude-m607-353-N5kYOm/3ad264dd-41c8-46a8-a36e-6ab826567241.jsonl`（127,006 bytes）
- attachment `skill_listing`：`skillCount=20`，`names` 包含 `teamcraft` 与 `teamcraft-ceo`
- attachment `instructions`：`files` 含 `<tmp>/CLAUDE.md`（`type=Project`），内容为受管薄指针
- 工具调用：仅 `Skill(teamcraft-ceo)` ×2 与 `Read(protocol.manifest.json)` ×2、`Read(CEO_PROTOCOL.md)` ×2；无 Write/Edit；`permission_denials=[]`
- `~/.claude/skills` 仅 `oneskill-recommend-search`、`oneskill-version-manager`、`skill-recommender`，无 teamcraft 干扰

#### 结论与边界
- **2.1.353 E1/E2 最小发现复验 PASS**（直接 CLI、隔离临时项目；E1 固定版本证据 + E2 安装/协议/Skill/CLAUDE.md 发现 + 单次真实 CLI 闭环）。
- 仅直接 CLI 测试，未作为正式 TeamCraft 成员（未创建 Claude pane/CEO/worker，未写 TeamCraft 运行库）；不宣称 2.1.353 已完成 E3–E6、E7/E8 或 cloud/transport/attestation 验证。
- 未修改 `CLAUDE_COMPATIBLE_VERSIONS`（仍为空）、未放宽门禁、未修改全局配置或仓库 tracked 文件。
- 2.1.348 历史 E1–E6 证据及 2.1.353 未跑正式成员的旧结论按历史保留；本补充仅更新 2.1.353 直接 CLI E1/E2 最小复验事实。
- 2.1.348 的 E1/E2 见 §12.74 与 `.teamcraft/claude_m607_discovery_validation.md`，正式成员 E3–E6 仍绑定 2.1.348。§12.75 的 E7/E8 补跑单独登记。
- TeamCraft Claude cloud transport、真实 attestation reader / contract E2E、独立账单对账和正式 cloud-vs-mixed 对照仍 PENDING。GAP-7 OPEN，34/34 不变。

**后续更新（2026-12-21，见 §12.77）** A4 设计评审完成，状态仍为 PENDING。实施前需决定 D1–D4，门禁、云 E2E 与账单对账状态不变。

### 12.77 A4 Claude 云路径 attestation reader 设计评审（2026-12-21，CTO agy neon）

**A4 仍为 PENDING。** CTO `cto_a4_review`（agy `gemini-4-neon-medium`）给出 **Conditional GO for Offline Design & Phase-1 Probe Reader；NO-GO for Production Gate Opening / Cloud E2E**。本轮仅做设计与安全评审，未调用真实 Claude 或网络，未改代码、测试、协议、运行库或门禁。

**证据与 C1 判定**

本地只读证据（Git 忽略）包括 CTO 评审 `.teamcraft/a4_claude_cloud_design_review.md`、CEO 脱敏补采 `.teamcraft/claude_a4_stage0_facts.json`、格式清单 `.teamcraft/claude_2_1_353_format_inventory.json` 与 `.teamcraft/claude_real_format_report.md`。

C1 严格输入假设不适用于真实 Claude 会话。2.1.348/2.1.353 JSONL 有 15+ 种行类型，顶层、`message` 和 `usage` 字段远超 C1，缺少 `message.provider`，`parentUuid` 跨图节点类型，同一 assistant 消息可拆成多块。2.1.353 样本共 127,006 bytes、52 行，6 行 assistant 的 `stop_reason` 中有 4 条 `tool_use`、2 条 `end_turn`。

**Stage 0 只读补采**

| 观察项 | 2.1.353 | 2.1.348 |
|---|---|---|
| `api-request-route.provider` | 5/5 为 `"anthropic"` | 7/7 为 `"anthropic"` |
| assistant 按 `message.id` 分组 | 6 行 → 3 个唯一 ID，组大小 1/2/3，`apiBlockIndex` 为 0..n-1 | 16 行 → 9 个唯一 ID，组大小 1/2 |
| `sessionId` 不匹配 | 0 | 0，另有 4 行缺失，4/4 均为 `file-history-snapshot` |
| 图节点符合单根严格线性链 | 21/21 | 47/47 |

route 行键集为 `credential, provider, sessionId, type`，未读取或输出 `credential` 值。两样本的图节点（`user`、`attachment`、`assistant`、`system`）均无分叉或悬空，`isSidechain=false` 且 `sessionId` 匹配。两样本均未出现 `isApiErrorMessage`。

两样本同一 ID 组内的 usage 一致。2.1.348 的 `cost-state.modelUsage` 另含辅助模型 `claude-haiku-5-5`。2.1.353 逐行累加会重复计数，按消息去重后四项与 CLI 精确一致。

| 2.1.353 用量口径 | input | output | cache_creation | cache_read |
|---|---:|---:|---:|---:|
| JSONL 直接求和 | 18 | 1607 | 14820 | 44813 |
| 按 `message.id` 去重 | 8 | 675 | 9831 | 19509 |
| CLI `result.usage` | 8 | 675 | 9831 | 19509 |

**离线探针设计与待决事项**

建议按 A 类图节点、B 类 `api-request-route`、C 类已知可跳过元数据分层处理，未知类型 fail-closed。assistant 按允许列表校验，要求单模型一致，`stop_reason` 仅允许 `tool_use` 和 `end_turn`，至少一条为 `end_turn`。这些本地记录不构成 host-trusted receipt。

以下事项待人类操作者与独立安全评审决定，**D1–D4 阻塞 Slice 1**。

| 决定点 | 建议或当前边界 |
|---|---|
| D1 provider 归属证据标准 | 建议方案 A，强制 `api-request-route.provider == "anthropic"`，绝不读取 `credential` 值 |
| D2 Usage/Cache 口径 | CTO 强烈建议 Phase-1 的 `RolloutUsage` token 字段保持 NULL，仅按唯一 `message.id` 统计 `response_count` |
| D3 未知行与缺失 `sessionId` | 建议拒绝未知行，需决定哪些元数据允许缺失，区分缺失与不匹配 |
| D4 `parentUuid` 链 | 建议仅接受单根严格线性图链 |
| D5 版本与独立 harness gate | `CLAUDE_COMPATIBLE_VERSIONS` 仍为空，门禁关闭，开放需独立审批 |
| D6 真实 Cloud E2E 预算与账单对账范围 | 云 E2E 为 NO-GO，独立对账 PENDING |
| D7 Claude 终结用量 | A4 阶段不纳入 `_WORKER_POLICIES` |

**实施切片建议**

- Slice 0 已完成脱敏事实补采。
- Slice 1 待设计通过且 D1–D4 决定后，再实施 `harness_usage.py` 及测试 `test_claude_attestation.py`、`test_providers_attested.py`。
- Slice 2 进行独立安全复审与本地只读 smoke。
- Slice 3 独立审批 harness 版本契约。
- Slice 4 须取得用户预算授权后才能进行受控云 E2E 与账单对账。

**验收边界不变。** TeamCraft 真实 Claude cloud transport、真实 attestation reader / contract E2E、独立账单对账及正式 cloud-vs-mixed 对照仍 PENDING。GAP-7 OPEN，34/34 不变。

**后续更新（2026-12-21，见 §12.79）** Slice 1 Phase-1 reader 已实现并离线测试/本地只读 smoke 通过；A4 仍为 PENDING，Slice 2 人类安全签字、Slice 3 门禁、Slice 4 云 E2E/账单对账未做。

### 12.78 A7 needs_human 人工接管恢复路径实现（2026-12-21，CTO/Dev agy neon）

§12.73 的 `scout` Task `3f1748c0-05b0-4413-bf03-d4b8b70332fe` 在首次云审批前因 `cloud.review_requested` 进入 `needs_human`（v2，0 Attempt）。原有 `recovery.approve_retry` 要求已有 Attempt，无法处理该样本。CTO `cto_a7_design` 完成只读设计（`.teamcraft/cto_a7_design.md`，Git 忽略），Dev `dev_a7_recovery` 实现，两者均使用 agy `gemini-4-neon-medium`。

#### Core 与状态约束

`teamcraft/recovery.py` 新增 `reconcile_needs_human(conn, task_id, *, resolution, expected_version, actor, reason, idempotency_key, lease, clock=None)`。`NEEDS_HUMAN_RECONCILE_COMMAND` 与 `NEEDS_HUMAN_RECONCILE_EVENT` 均为 `recovery.needs_human_reconciled`，`NEEDS_HUMAN_RESOLUTIONS = frozenset({"ready","blocked","failed"})`。

- 校验 resolution、actor、reason、expected_version 和项目 Leader lease，处理幂等键重放与冲突。应用新决定要求 Task 处于 `needs_human`、版本匹配且无占用中的 Attempt。
- `ready` 仅允许 0 Attempt 且全部依赖为 DONE。已有 Attempt 须走 `approve_retry`（`PRIOR_ATTEMPT_USE_APPROVE_RETRY`），依赖未完成时返回 `DEPENDENCIES_NOT_SATISFIED`。`blocked` 和 `failed` 允许已有终结的 Attempt。
- 同一事务写入 durable Command、目标为 resolution 的 Task 事件 `human_reconciled` 和审计事件，再将 Command 标为 confirmed。不创建 Attempt、不派工、不调用外部服务，不改 domain transition 或 Schema。Git 忽略的 bundled core `.agents/skills/teamcraft/scripts/core/teamcraft/recovery.py` 已同步。

#### CLI 与 API

- `.agents/skills/teamcraft/scripts/teamctl.py` 新增 `recovery-reconcile-needs-human --task-id TASK_ID --expected-version VERSION --resolution {ready,blocked,failed} --actor ACTOR --reason REASON --idempotency-key KEY [--cwd DIR]`。成功输出 JSON 字段 `command_id`、`replayed`、`resolution`、`task_id`、`task_status`、`task_version`。错误去敏，退出码为 1 或 2。不依赖 Herdr，不启停 Agent，不触发网络。
- `teamcraft/api/command.py` 的 `TASK_COMMAND_ACTIONS` 新增 `human_reconcile`。`TaskCommandRequest.resolution` 为可选字段，仅此 action 必填且限上述三值，禁止传 `attempt_id`。其他 action 携带 resolution 返回 422。成功返回 200，包含 `task`、`resolution`、`execution: "applied"`、`command`、`replayed`，沿用版本、幂等、短租约及错误映射。

#### 本机离线验收（2026-12-21，临时 DB）

- `tests/test_recovery_needs_human.py` **18 tests OK**（3.044s）。覆盖三种决定、已有终结 Attempt 时的 blocked/failed、幂等重放零写入、过期版本、错误状态、非法参数、占用中 Attempt、已有 Attempt 请求 ready、依赖未完成、键冲突、过期或跨项目租约、CLI 成功与退出码、API 200/422/409、重放及其他 action 非回归。
- `PYTHONPATH=tests` 下回归 `tests.test_recovery_m205`、`tests.test_recovery_legacy_missing_report`、`tests.test_b4_approval`、`tests.test_api_m304`、`tests.test_teamctl` 共 **202 tests OK**（23.081s）。`tests.test_install` **23 OK**（3.410s）。未访问外部网络或调用真实模型。

**A7 部分通过。** 未改动真实 Task 或 DB，样本仍为 `needs_human` v2、0 Attempt，等待人工执行恢复。当时 Web Console 尚无表单。后续更新（见 §12.82）Classic 与 Next 已对接 `human_reconcile`。审计事件 `recovery.needs_human_reconciled` 未加入 wake 忽略列表，后续 tick 可能产生 1 条去重 CEO Wake。完整人工接管和真实云端 E2E 仍 PENDING。A4 PENDING、A5 BLOCKED、GAP-7 OPEN、34/34 及其他 PENDING/OPEN 均不变。

### 12.79 A4 Slice 1 Claude 真实格式 Phase-1 attestation reader 实现（2026-12-21，CTO/Dev agy neon + 独立只读审查）

按用户指定顺序 3（A7）→ 1（CI）→ 2（A4 Slice 1）实施，采用 CTO 设计评审 `.teamcraft/a4_claude_cloud_design_review.md` 的 D1–D4 推荐方案 A。CTO/Dev 均使用 agy `gemini-4-neon-medium`。本地证据见 `.teamcraft/a4_slice1_evidence.md`（Git 忽略）。

**离线探针。** `teamcraft/harness_usage.py` 按以下三类处理真实 JSONL，未知行类型返回 `ledger_unattributed`。原路径与文件安全层及 Codex/OpenCode/Agy 行为不变。已同步 Git 忽略的 `.agents/skills/teamcraft/scripts/core/teamcraft/harness_usage.py`。

- A 类图节点包括 `user`、`attachment`、`assistant`、`system`。当时仅接受单根严格线性链（后续更新见 §12.82，已支持单根分支），要求 uuid 唯一、`isSidechain=false`、时间有效且带时区，拒绝非空 `forkedFromSessionId`。
- B 类 `api-request-route` 至少一条，每条须满足 `provider="anthropic"` 且 `sessionId==native`。不读取、输出或持久化 `credential` 值。
- C 类元数据白名单为 `mode`、`permission-mode`、`file-history-snapshot`、`atis-latch`、`last-prompt`、`api-request-shape`、`api-request-blob`、`api-request`、`session-owner`、`ai-title`、`tools-used`、`queue-operation`、`call-started`、`cost-state`。仅 `file-history-snapshot` 可缺 `sessionId`，其余缺失或任何不匹配均拒绝。

**响应归属。** assistant 顶层白名单兼容 2.1.348 的 `session_id` 和 `serverClassifierRequest`。前者若存在须为与 native 相同的字符串，后者仅允许键名，不读取、校验或输出其值。`message` 必填 id、role、model、stop_reason、usage，并允许真实格式附加键。provider 若存在须为 anthropic。全程单模型，assistant 时间非递减，stop_reason 仅接受 `tool_use` 和 `end_turn`，至少一次 `end_turn`。

同一 `message.id` 必须连续成组，组内 model、stop_reason、usage 一致。每条 assistant 必填 `apiBlockIndex`，须为非 bool 的整数，范围 0 至 2^63−1，组内严格按 0..n−1 排列。`response_count` 按唯一 `message.id` 计数。Phase-1 的 input/output/total/cached/cache_write/reasoning token 全 NULL。`attested_response_at` 与 `recorded_at` 均取最后一条 assistant 的 UTC 时间，`provider="anthropic"`、`model=attested_model`，`ledger_digest` 取原始字节的 SHA-256。

**独立只读安全审查。** `tester_a4_slice1`（Codex `gpt-6.3-astra`）初审 **FAIL**。`dev_a4_slice1_fix3`（agy neon）完成下列修复。

| 项目 | 初版问题 | 修复 |
|---|---|---|
| R1 中风险 | 整组缺少 `apiBlockIndex` 仍返回 `available=True` | 逐条必填，拒绝缺失、跳号、重复、非整数及 bool |
| R2 中风险 | Python 将 `1e999`、`-1e999` 解析为正负无穷，绕过检查 | JSON 解码时用 `parse_float` 检查有限性，非有限浮点返回 `ledger_invalid` |
| R3 低风险 | 类型检查访问了 `serverClassifierRequest` 值 | 移除值检查，仅允许键名 |

CEO 复核确认 `no_indices` 和 `different_usage` 均返回 `ledger_unattributed`，`overflow` 返回 `ledger_invalid`，`opaque_credential` 返回 `available=True` 且结果不含敏感标记。

**离线验收。** `tests/test_claude_attestation.py` 按 2.1.348/2.1.353 真实形状合成 fixture，覆盖正例、负例和安全边界，不读取真实 `~/.claude`。`tests/test_providers_attested.py` 同步更新 Claude fixture，`tests/test_harness_usage.py` 未改。CEO 复跑 **174 tests OK**（12.811s）。

```sh
PYTHONPATH=tests PYTHONDONTWRITEBYTECODE=1 .teamcraft/venv/bin/python -B -m unittest tests.test_claude_attestation tests.test_providers_attested tests.test_harness_usage tests.test_dispatch_routing_m502 tests.test_b3_cloud_transport tests.test_cloud_e2e_phase4
```

**真实样本只读 smoke。** CEO 在本机宿主环境仅读脱敏字段，无正文输出。两份样本均为 `available=True`、`provider=anthropic`、`model=claude-opus-5-5`，token 全 NULL。

| 版本 | 样本 | bytes | SHA-256（截短） | 响应数 | attested_response_at |
|---|---|---:|---|---|---|
| 2.1.353 | `3ad264dd-...jsonl` | 127,006 | `7a57eee7...95f` | `response_count=3` | `2026-12-21T05:09:45.865000+00:00` |
| 2.1.348 | `b1ed3378-...jsonl` | 285,755 | `60e3fa8a...d3f` | `response_count=9` | `2026-12-14T03:03:20.895000+00:00` |

**A4 仍为 PENDING。** Slice 1 仅提供离线探针。`CLAUDE_COMPATIBLE_VERSIONS` 仍为空，独立 harness gate 关闭，未注册 `_WORKER_POLICIES` 或接入终结采集。本次无真实云或 Claude 调用、无账单对账、无 host-trusted receipt。未改真实 A7/A4 样本、运行库或 Schema。

- Slice 2 待完整独立人类安全复审与签字。
- Slice 3 版本契约与兼容门开放须单独评审并取得用户批准。
- Slice 4 真实 Claude cloud transport E2E 和独立账单对账须用户明确授权预算，目前 NO-GO/PENDING。真实云端 attestation contract E2E 和正式 cloud-vs-mixed 对照仍 PENDING。

A7 部分通过、A5 BLOCKED、GAP-7 OPEN、34/34 及其他既有边界不变。

**后续更新（2026-12-21，见 §12.80）** Phase-2 终结用量采集与界面/预算接线已离线完成；A4 仍 PENDING，门禁关闭/真实云 E2E/账单对账/真实 worker smoke 未做。

### 12.80 Claude 终结用量采集 Phase-2 + 界面/预算接线（2026-12-21，CTO/Dev agy neon + 独立审查）

**范围**　Phase-2 Slice 1–4 离线完成，仅覆盖 Claude worker。Claude CEO 保持 wake 投影，不参与 Attempt 终结采集。CTO/Dev 使用 agy `gemini-4-neon-medium`。本地设计见 `.teamcraft/cto_claude_phase2_design.md`，证据见 `.teamcraft/claude_phase2_evidence.md`（Git 忽略）。

**用量口径（D1/P2-D1）**　按 `message.id` 去重后，样例 `response_count=3`。排除 `cost-state` 辅助模型 `claude-haiku-5-5` 和 `costUSD`。Phase-1 probe 的 token 仍全为 NULL。

| 字段 | 样例 | 口径 |
|---|---:|---|
| `input_tokens` | 8 | 非缓存输入 |
| `output_tokens` | 675 | 输出 |
| `total_tokens` | 683 | input + output |
| `cache_tokens` | 19509 | `cache_read_input_tokens` |
| `cache_creation_input_tokens` | 9831 | 仅保留在 `RolloutUsage.cache_write_input_tokens`，schema v1 无对应槽位，不写 UsageRecord |

缺失的缓存值保持 None，显式零值保留，溢出时 fail-closed。`cost_microunits`、`currency`、`price_version` 均为 None。

**采集与展示**

- `harness_usage.py` 的 `_WORKER_POLICIES[HARNESS_CLAUDE]` 使用 UUID 和 `herdr:claude`。`_discover_claude_rollout` 忽略 Codex 的 `sessions_root`，在 `default_claude_sessions_root()` 下仅做有界一层安全扫描。`_worker_binding` 与 `_identity` 支持 worker 的 worktree 或 project root，排除 CEO。
- `_claude_model_from_args` 只接受 `[]` 或单个 `--model` 选项，拒绝 resume、continue、session-id、fork、print、未知或重复参数及非 Claude 模型。`_POST_SUBMIT_NATIVE_HARNESSES` 纳入 claude，供 runtime_adapter 的 `record_worker_native` 使用。
- `teamctl.py` 在 `NATIVE_SESSION_REPORTING_KINDS` 中加入 claude，并在 `_worker_core` 预检。`_managed_settled_worker` 已覆盖 Claude 补采。
- `model_prices.py` 新增 `claude-opus-5-5`、`claude-sonnet-5-5`、`claude-haiku-5-5`、`claude-haiku-4-5` 及各自的 `anthropic/` 前缀别名，费率和版本不变。`query.py` 的成员 provider 从 claude 回退到 anthropic。Classic/Next 通过既有 API 数据显示用量、节省和估算，无需改 JS。

**离线验收与独立审查**

- API 验证 Claude exact 的 `items`、`breakdown.by_harness['claude']`、`by_model['claude-opus-5-5']`、`by_harness_model['claude / claude-opus-5-5']`、`savings`、`data_quality` 和 unavailable 记录。`exact_cloud_cost=17434` microunits（estimated，USD，openrouter-2026-12-18）为不含缓存写入的保守估算，不能作为 Anthropic 账单。`cost_microunits=NULL`。预算测试验证输入输出扣减及成本未知时保守拒绝（`budget_unknown_conservative_denied`）。
- `tester_claude_p2`（Codex `gpt-6.3-astra`）独立只读审查有条件 PASS，274 tests OK。M1（中）已修复 settled worker 跳过 Claude 的问题。L1（低）已补齐补采与全链路测试。L2 为本地 Git 忽略的 core manifest 警告，未涉及受版本控制的构建产物。
- M2（中）留待人工安全评审。ledger 的 cwd 和时间窗尚未与 worktree 路径和 Attempt 时间窗交叉校验，归属仅依赖可信 Herdr UUID 和独占证据。

CEO 复跑共 418 tests OK，`git diff --check` 干净。

| 测试模块 | 结果 |
|---|---|
| `tests.test_worker_settled_wake tests.test_claude_usage tests.test_usage_api_claude tests.test_teamctl tests.test_harness_usage` | 215 tests OK（18.303s） |
| `tests.test_claude_attestation tests.test_providers_attested tests.test_model_prices tests.test_strict_budget_p3 tests.test_agy_usage tests.test_opencode_usage tests.test_usage_m504 tests.test_api_m302` | 203 tests OK（20.044s） |

**A4 仍 PENDING**。`CLAUDE_COMPATIBLE_VERSIONS` 仍为空，独立 harness 与 cloud route 门禁均关闭。人类安全评审、真实 cloud transport E2E、独立账单对账与正式 cloud-vs-mixed 对照仍 PENDING。独立临时项目的真实 Claude worker smoke 尚未执行，须用户明确授权预算。当时主 Web 尚无 Claude worker 终结采集记录。后续更新（见 §12.82）主项目已补采真实用量并显示。无 Schema 变更，未修改真实 A7/A4 样本或运行库。GAP-7 OPEN，34/34 不变。

**后续更新（2026-12-21，见 §12.81）** 用户授权后在隔离项目完成真实 Claude worker smoke，采集→Classic Web 显示全链路已验证；主库/主 Web 数据未改，A4 仍 PENDING，门禁/云 E2E/账单对账不变。

**后续更新（见 §12.83）** 双端 Usage 已支持分页和 token 缩写，项目可单独调整估算费率。Claude Phase-2 采集口径和 A4 门禁不变。

### 12.81 Claude Phase-2 隔离真实 worker smoke（2026-12-21，采集→Web 全链路）

- 用户授权：在隔离项目跑一次最小 Claude worker，并验证采集→Web 显示全链路。
- 隔离项目：`/private/var/folders/bs/5n8mn8f15_5bvg28xlsw65b00000gp/T/tc-claude-p2-smoke.YRnPsb`（git initial `8df3454`；由当前仓库 `scripts/install.sh` 安装 117 changes，含 Phase-2 代码）
- 项目 ID：`d5ef5752-494e-4650-8a64-3fffdd6d1c32`
- 主项目 `.teamcraft/teamcraft.db` 未写入；清理后主 Herdr workspace 仅余原 CEO pane。

#### 环境与角色
- CEO：`smoke_ceo`（Codex，`gpt-6.3-astra`，native session `01a2976e-b3f2-7672-ac82-6acb11180043`，protocol 1.1.0/256baa3f…6451，initialized/assumed_default）；仅用于满足 TeamCraft CEO 初始化门（未调用 Claude 作为 CEO）。
- Claude worker：`claude_worker_smoke2`（Claude Code `2.1.353`，Opus 5.5，实际交互 TUI worker；native session `3b441292-de3b-4715-b6a3-41741f2042ef`，source `herdr:claude`，pane `w9:p4D`，terminal `term_6631f89b0f6f58d`）
  - Task `f6cc10b3-476d-4ff2-be12-10537fb73873`，Attempt `b654eb01-9143-4970-873e-350e0af2d90c`（read-only developer，report_only）
  - 提示：最小只读 smoke，回复 `CLAUDE_WORKER_SMOKE_OK` 且不修改文件；实际 pane 输出 `CLAUDE_WORKER_SMOKE_OK`
  - `member.native_window` seq64 → `member.native_verified` seq69（harness=claude/source=herdr:claude）→ `prompt_submitted`
  - Attempt started `2026-12-21T07:09:59.402556+00:00`，finished `2026-12-21T07:10:17.597644+00:00`（通过 `teamctl complete claude_worker_smoke2 --force`，非手工改库）

#### 采集结果（自动终结采集）
- `usage.collection_requested` seq75 → `member.completed` seq76 → `usage.session_binding` seq77 → `usage.recorded` seq78 → `usage.collection_finalized` seq79
- 会话文件：`~/.claude/projects/-private-var-folders-bs-5n8mn8f15-5bvg28xlsw65b00000gp-T-tc-claude-p2-smoke-YRnPsb/3b441292-de3b-4715-b6a3-41741f2042ef.jsonl`
- ledger digest：`fb0645cb1b1a89162d02362e42873efef88aa24cf89471c90c2ef4b8ca328a3d`
- `usage.recorded`（exact）：`role=worker`, `source=harness_session_ledger`, `harness=claude`, `provider=anthropic`, `model=claude-opus-5-5`, `input_tokens=2`, `output_tokens=207`, `total_tokens=209`, `cache_tokens=13244`, `response_count=1`, `cost_microunits=null`, `currency=null`, `price_version=null`, `locality` 存储 null（读取投影按 `claude` cloud harness 归类 `cloud`）
- `usage.collection_finalized`：`status=exact`, `reason_code=collected`, `usage_id=usage-94ae2cd72d96ee0c0aaacd4cbb60f1c695f1eb82`
- 任务 Task 状态最终 `verifying`（worker_reported_done；未做 verifier/commit/local accept，符合 read-only smoke 范围）

#### Web/API 显示验证
- 启动隔离 API（`teamcraft.api --project-root <smoke> --host 127.0.0.1 --port 8766`，仅 local loopback）并用 HEADLESS Chrome（通过 CDP 驱动真实 Classic console，登录后选择隔离项目）验证：
  - 登录后 Usage 页显示 `claude / claude-opus-5-5`、`cloud` 标签、`worker`、`exact`、`harness_session_ledger`、`input=2 output=207 total=209 cache=13244`、`usage-94ae2cd7…`
  - Savings panel（estimated）显示 `Cloud tokens 209`、`Estimated cloud cost (estimated) 6797 microunits (~$0.0068 USD)`、exact-only estimated note
  - `/api/v1/projects/{pid}/usage` 返回 `record_count=1`、item locality=cloud/precision=exact/provider=anthropic/model=claude-opus-5-5；`breakdown.by_harness["claude"].record_count=1`；`estimates.exact_cloud_cost.cost_microunits=6797`（estimated, USD, openrouter-2026-12-18）；`data_quality.counts.exact=1`
  - `/api/v1/tasks/{tid}/usage` 返回 totals input=2/output=207/total=209/cache=13244；estimated exact_cloud 6797 microunits
- 清理：停止隔离 API（PID 已终止）、关闭 Claude worker pane `w9:p4D` 与 smoke CEO pane `w9:p4C`；保留隔离项目目录与脱敏 JSON 响应供复核。

#### 边界
- 仅隔离项目与本地 Claude Code 交互 TUI smoke；未改主 DB/主项目 Web 数据；未打开 `CLAUDE_COMPATIBLE_VERSIONS`/cloud route gate；未做真实 TeamCraft cloud transport E2E/账单对账；`cost_microunits` 保持 NULL，Web 费用为不含 cache_creation 的 estimated 保守下界；隔离验证时主 Web 尚无 Claude 行。**A4 仍 PENDING**，独立人类安全评审与签字、真实云 E2E 和独立账单对账均待完成，GAP-7 OPEN，34/34 不变。

**后续更新（见 §12.82）** 用户单次授权 Claude Code 在主项目开发 A7 表单，修复交互分支解析后已补采真实 worker 用量，主项目 Classic Web 已可见。

### 12.82 A7 Web 人工接管表单、主项目真实 Claude worker 用量与交互 DAG 修复（2026-12-21）

#### 主项目执行与表单（`46cfadc`）

用户仅本次授权 Claude Code 担任 Dev。主仓库成员 `claude_dev_a7web` 使用 Claude Code 2.1.353 / Opus 5.5（`kind=claude`，来源 `herdr:claude`，pane `w9:p4F`，native session `0228f6e8-71c7-47ae-b9fc-6314c12bc9d0`）实现两套表单。Task `e1c7a2bd-5c8f-4271-a905-de5a75b4fc5e` 的 Attempt `2cdd6a49-a6ff-4773-b4aa-abbfeaab741e` 从 `2026-12-21T07:16:07.443063+00:00` 运行至 `2026-12-21T07:21:39.394716+00:00`，经 `teamctl complete --force` 收尾。

两端均向 `POST /tasks/{id}/commands` 提交 `{action:"human_reconcile", expected_version, actor, reason, resolution}`，**不含 `attempt_id`**。actor 和 reason 必填。API 最终裁定前置条件，`ready` 要求 0 Attempt 且依赖全部 DONE，`blocked` 和 `failed` 允许已终结 Attempt。

- Classic 的 `viewTaskDetail` 在 `taskCommands(task)` 后挂载 `humanReconcileForm(task)`。仅 `needs_human` 启用，其他状态禁用并说明原因。actor 默认 `web-console`，版本取 `task.version`。现有 guarded `api()` 自动加入 Authorization、Content-Type、X-CSRF-Token 和 Idempotency-Key。成功调用 `reportWrite` 和 `renderView()`，失败调用 `reportFailure` 和 `failInto`。未增加危险 DOM 写入或外链。
- Next 的 `taskDetails(task)` 仅为 `needs_human` 追加 `reconcileForm(task)`。先 GET `/tasks/{id}` 获取最新版本，加载期间禁用提交，读取失败不发送命令。校验 actor、reason、resolution，显式设置 Content-Type、X-CSRF-Token 和 Idempotency-Key，相同请求体复用键。成功关闭弹窗并 `refresh()`，失败显示错误并恢复按钮。中英文各新增 9 个 `task.reconcile.*` 键。

主项目 Classic 经 headless Chrome/CDP 只读检查，真实任务 `3f1748c0-05b0-4413-bf03-d4b8b70332fe` 的 `ready/blocked/failed` 选择框与 `Submit human reconcile` 按钮均启用。**未提交表单，样本保持 `needs_human` v2、0 Attempt。**

#### 首次采集失败与交互 DAG 修复（`b41359e`）

自动终结事件 `usage.collection_finalized` seq15094 记录 `status=unavailable`、`reason_code=ledger_invalid`。真实 TUI 会话有一个根、两个各带两个子节点的父节点，还包含无 sessionId 的 `file-history-delta` 和 assistant 顶层键 `wireIngestContext`，超出旧线性链与字段约束。

`dev_claude_p2_dagfix`（agy，`gemini-4-neon-medium`）按 CTO D4 方案 B 修改 `teamcraft/harness_usage.py`，并同步 Git 忽略的 bundled core 副本。

- 单根无环树/DAG 的首个图节点要求 `parentUuid=None`，后续父引用必须是已出现的图节点 uuid 字符串。允许共享父节点。uuid 唯一，时间有效，`sessionId==native`、`isSidechain is False`、`forkedFromSessionId is None`。拒绝多根、悬空父、前向引用、自环、重复 uuid、sidechain、fork 与跨会话数据。
- `_CLAUDE_METADATA_TYPES` 增加 `file-history-delta`。`_CLAUDE_METADATA_OPTIONAL_SESSION_ID` 仅允许 `file-history-snapshot` 与 `file-history-delta` 省略 sessionId，若提供仍须匹配 native。assistant 仅允许 `wireIngestContext` 键存在，不读取、不校验、不投影其值。

#### CEO 补采与持久账本

```sh
teamctl usage-recollect --actor ceo --reason "M6 Phase-2 real Claude worker interactive session collection after DAG/legacy metadata fix" 2cdd6a49-a6ff-4773-b4aa-abbfeaab741e
```

| 序号 | 事件 | 核对字段 |
|---|---|---|
| 15621 | `usage.session_binding` | `evt-session-binding-3b064cc4054571562dc0a4c64a81fb644e0240ab`，digest `c6062bdd11e0cdc3f954ee0575f5b0514abadb51834825f47e94fdd6a22acc39` |
| 15622 | `usage.recorded` | `usage_id=usage-2772cbaf303061f49669f33e9b029100d5b8a257`，`record_digest=2772cbaf303061f49669f33e9b029100d5b8a257e2b2ed39153d2e8af4565f32` |
| 15623 | `usage.collection_reconciled` | `actor=ceo`，`status=exact`，引用上一行同一 usage_id，`superseded_status=unavailable`，`superseded_reason_code=ledger_invalid`，`supersedes_event_id=evt-ucf-bb56864b3d8342df9788830b51601bcf9e06c6ed` |

seq15622 的 `recorded_at=2026-12-21T07:20:25.840000+00:00`，`role=worker`、`source=harness_session_ledger`、`harness=claude`、`provider=anthropic`、`model=claude-opus-5-5`、`precision=exact`。共 `response_count=25`，`input_tokens=50`、`output_tokens=15551`、`total_tokens=15601`，另计 `cache_tokens=1312472`。存储的 `locality`、`cost_microunits`、`currency`、`price_version` 均为 NULL。API 按 Claude harness 将 locality 投影为 `cloud`。

#### API 与 Classic Usage（`b8be109`）

- 主项目 62 条记录时，`/api/v1/projects/558a2f45-bdb4-4e04-a1c8-8fcbd0ea1b52/usage?limit=200` 返回上述 exact 记录，`by_harness.claude.record_count=1`，与 `/tasks/{tid}/usage` 一致。项目级 `estimates.exact_cloud_cost.cost_microunits=171671713` 为 USD 估算（`openrouter-2026-12-18`），覆盖 52 条 exact cloud，排除 1 条 unavailable cloud，不能作为 Claude 单条账单。
- API 从旧到新排序，Claude 位于第 58 行（index 57）。Classic `viewUsage` 将 limit 从 50 提至 200，与 Next 一致，同步 `tests/test_web_m505.py` 静态断言，未增加过滤、危险 DOM 写入或外链。headless Chrome/CDP 确认 `showing 62 of 62 rows in scope`，可见 `worker claude / claude-opus-5-5 cloud exact exact harness_session_ledger input=50 output=15551 total=15601 cache=1312472 unavailable [unavailable] unknown usage-2772cbaf303061f496...`。Classic 仍无 offset 或分页控件，超过 200 行时最新记录可能落在窗口外。

**后续更新（见 §12.83）** Classic 与 Next 已支持 offset 分页，单页上限仍为 200 条。

#### 验证证据

- 新增 `tests/test_web_a7_reconcile_form.py`（254 行），覆盖双端静态接线、`node --check` 和 FastAPI 契约。三个合法 resolution 各返回 200，携带 attempt_id 或非法 resolution 返回 422，旧版本返回 409。
- `tests/test_claude_attestation.py` 和 `tests/test_claude_usage.py` 合成 2.1.353 交互树，覆盖上述元数据与分支、Phase-1 token 全 NULL、Phase-2 正确求和、unread dict 断言和全部图负例（含外部会话 delta）。
- CEO 以 `PYTHONPATH=tests PYTHONDONTWRITEBYTECODE=1 .teamcraft/venv/bin/python -B -m unittest` 复跑以下模块（省略 `tests.` 前缀）。各组有重叠，分别计数。

| 模块 | 结果 |
|---|---|
| test_web_a7_reconcile_form、test_web_m305、test_web_m505、test_claude_attestation、test_claude_usage、test_providers_attested、test_harness_usage、test_recovery_needs_human | 216 tests OK（12.297s） |
| test_web_m306 | 21 tests OK（48.749s） |
| test_claude_attestation、test_claude_usage、test_providers_attested、test_harness_usage、test_usage_api_claude、test_model_prices、test_strict_budget_p3 | 176 tests OK（2.998s） |

独立 tester `tester_a7_dag_q4b` 使用用户指定的 atower 本地 `qwen4/Qwen4-35B-A3B`（opencode，report_only，session `ses_d687b3359ffeIcYY8WzfXpSFN6`）只读复验 **PASS**。强制套件 216/216，verbose 确认新增用例执行且无跳过。独立合成复现 11/11，含分支接受、上述八类拒绝及 wireIngestContext 不读取、不投影。无 Critical/High/Medium/Low 缺陷。验证时工作树及 index 干净，领先 origin/main 三个提交，未写字节码。四项 INFO 为确定性幂等键重放、Next 读取版本失败时阻止提交、按设计计入已放弃分支的 tokens、Usage 无 offset 控件。

#### 验收边界

- **A7 部分通过**。Core/CLI/API 恢复路径与双 Web Console 表单均已补齐，已有离线测试与 Classic 真浏览器只读证据。真实样本尚未人工恢复，完整人工接管及真实云侧 E2E 仍 PENDING。
- **A4 PENDING**。`CLAUDE_COMPATIBLE_VERSIONS` 为空，独立 harness 与 cloud route 门禁关闭。Slice 2 独立人类安全评审与签字（含 M2 残余评审）、Slice 3 版本契约与开门、Slice 4 真实 Claude cloud transport E2E 与独立账单对账均未完成。正式 cloud-vs-mixed 对照仍 PENDING。
- 无 schema 变更，未手工灌库或伪造用量、账单，无 host-trusted receipt。Web 费用仍为 estimated。A5 BLOCKED、M5-06 正式本地对照 DEFERRED、GAP-7 OPEN、**34/34 不变**。登记时三个提交尚未推送，无新 CI 结论。

**后续更新（见 §12.83）** A7 双端已通过隔离真浏览器提交测试。主项目仍仅做只读核验，真实样本未恢复。

### 12.83 A7 隔离浏览器提交 E2E、Usage 单位与分页、模型默认费用与项目调整（2026-12-21）

基于 `822333f`，依用户要求依次登记 `1978e3a`、`a74facf`、`35d8417`。模型费用设计由 CTO（Codex astra）只读完成，Dev（agy neon）实现，Tester（OpenCode `qwen4/Qwen4-35B-A3B`）独立只读审查，Doc（Codex astra）登记。

#### A7 表单提交（`1978e3a`）

`tests/test_web_a7_reconcile_e2e.py` 复用 M3-06 的 headless Chrome/CDP，真实后端使用临时项目、SQLite 和空闲回环端口。测试不访问主库、8765、真实任务、外网或 Claude。两端实际点击提交 `human_reconcile`，核对请求不含 `attempt_id`。

| 界面 | 成功路径 | 版本过期与不适用任务 |
|---|---|---|
| Classic | 分别提交 `blocked`、`ready`，检查重渲染、状态变化、版本递增、confirmed 命令及审计事件 | 409 显错并恢复按钮，Task 不变，无未捕获浏览器异常。非 `needs_human` 禁用表单 |
| Next | 弹窗 `reconcileForm` 提交 `blocked`，关闭并刷新，经 API 和 SQLite 验证持久化 | 409 保留弹窗、提示错误并恢复按钮。非 `needs_human` 不显示表单 |

CEO 复跑提交测试 **5/5（7.115s）**，另跑 `test_web_a7_reconcile_form`、`test_web_m305`、`test_web_m505`、`test_recovery_needs_human` 合计 **79 项通过（6.090s）**。Next 仅实测提交 blocked，与 Classic 共用后端处理逻辑。

#### Usage & Cost（`a74facf`）

- 双端 `formatTokenCount` 按绝对值显示。千以下保留整数，千、百万、十亿、万亿分别用 K/M/B/T。缩放后 ≥100、≥10 且 <100、<10 分别保留 0、1、2 位小数，去尾零、保留负号，非数显示 unavailable。覆盖汇总、分组、明细、本地与云节省面板和数据质量中的 exact-only tokens。API 保留精确值，部分界面可通过 title 查看。响应数、唤醒数、耗时、费用和 exact/estimated/unavailable/partial 语义不变。
- 双端按 `/usage?limit=200&offset=…` 请求，显示中英文范围和总数，在首末页禁用相应按钮。Classic 更换过滤器、项目或视图时清零 `usageOffset`，越界回退末页或 0。Next 重置或切项目时归零，越界重新请求，用 ticket 防止旧响应覆盖。卡片仍依次为节省、明细、数据质量。
- 新增 `test_web_usage_units_pagination`，检查双端接线、Node formatter/helpers、语法及 API 分页契约。CEO 连同 A7 提交与表单、Web M5-05/M3-05、API M5-05 和 `test_usage_view` 共复跑 **112 项通过**。主项目 Classic Chrome 只读观察到 Claude 行 `input=50 output=15.6K total=15.6K cache=1.31M`，本地 34.7M、云端 23.6M，`Showing 1–67 of 67 rows`，两端翻页按钮均禁用。
- `tester_usage_ui_q4` **有条件通过**，112/112（14.6s），另复跑 A7 5/5，无 Critical/High/Medium。三项 LOW 分别为 Classic 在非首页总数降为 0 时只清零、不立即重发，短暂抖动可自愈且无循环；Node 分页测试复刻算法，实际 JS 表达式仅由静态断言约束；E2E 未关闭 stderr 管道引发 ResourceWarning。

#### 模型费用与项目覆盖（`35d8417`）

`teamcraft/model_prices.py` 的 **`openrouter-2026-12-18` 默认费率和版本均未修改**，覆盖当前角色、已用模型和别名。下表单位为 USD/百万 tokens。

| 模型 | 输入 | 输出 | 缓存 |
|---|---:|---:|---:|
| `gpt-6.3-astra` | 8 | 40 | 0.4 |
| `gemini-4-neon-medium` | 3 | 15 | 0.15 |
| `Qwen4-35B-A3B` | 0.06 | 0.36 | 0.003 |
| `gpt-6.1-terra` | 1 | 5 | 0.05 |
| `claude-opus-5-5` | 4 | 20 | 0.2 |
| `deepseek-flash` | 0.034 | 0.46 | 0.009 |

据 CTO 当日两次只读查询 OpenRouter API，Qwen 为 0.02/0.15/无缓存价，DeepSeek 为 0.034/0.60/0.0165。两组差异均留待人工确认，未应用。Qwen 缓存价缺失会影响估算完整性。

**调整流程**。Classic 的 `viewModelPrices` 与 Next 的 `modelPricesView` 均提供独立「模型费用 / Model prices」导航，Next 按需加载。按规范名展示别名、使用标记、输入/输出/缓存价、来源、版本和只读原因。编辑预填有效价，最多 6 位小数，空白为 null（不可用），0 表示免费。拒绝负数、科学计数和超限值，字符串与 BigInt 精确换算为微美元。保存或重置后重载，409 时保留草稿、恢复按钮并提示重载。界面使用 DOM/textContent，无外链。Next 的 `price_version` 静态限制收窄至 `usageSavingsPanel`，独立价格页可显示版本。

**来源与落盘**。优先级从低到高为默认目录、项目覆盖、registered PriceSnapshot。保存或重置同时处理内置规范名及全部已知别名。QueryService 每次查询重读覆盖文件，立即重算 Usage 与节省估算，原始 token 和供应商 exact cost 不变。任一别名有注册快照则整组只读。独立审查发现的 MEDIUM 已修复并补测，注册别名费率或版本冲突时不再展示首个别名的价格，返回 `rates_effective=null` 和 `registered_alias_rates_differ`，估算仍按具体模型名匹配。

路径仅由项目库决定，为 `<projects.repo_path>/.teamcraft/model_prices.json`，API 不接受路径。无新增 SQLite schema 或事件。文件上限 1 MiB，校验结构、重复键、非有限数、模型名长度、费率和秘密。拒绝符号链接、异常目录或非普通目标文件，读取使用 `O_NOFOLLOW`。写入同目录 0600 临时文件，fsync 后 `os.replace`，失败清理。

**接口**。`teamcraft/api/model_prices.py` 由 `create_app` 挂载到 `/api/v1/projects/{project_id}/model-prices`。

- GET 支持 `?limit=200&offset=0&q=`，返回 USD、`microunits_per_million_tokens`、`USD per 1M tokens`、`estimated=true`、定价状态和分组信息（名称、别名、使用情况、默认/覆盖/有效价、来源、版本、观测时间、编辑与重置权限及原因）。revision 取决于项目、默认版本、覆盖和注册摘要，不随 token 变化。响应 `Cache-Control: no-store`，读取不创建文件。
- POST 沿用 Bearer/Origin/CSRF，要求 `Idempotency-Key`，缺失、空、超过 200 字符或含秘密返回 422。请求体上限 8 KiB，仅接受 action、model、expected_revision 及 set 所需的 rates。input/output/cache 为 0 至 10¹² 的整数微美元或 null，至少一项非空，拒绝布尔、浮点、未知字段和秘密。`reset_default` 与 `clear_adjustment` 均移除覆盖。
- 同进程同键同请求重放返回 `X-Idempotent-Replay: true`，异请求返回 409 `IDEMPOTENCY_CONFLICT`。重启后旧版本仍受 409 `PRICE_REVISION_CONFLICT` 保护。注册组写入返回 409 `PRICE_REGISTERED_OVERRIDE`。文件损坏时 GET 返回 `pricing_status=unavailable`，POST 返回 409 `PRICE_SOURCE_INVALID`。ApiError 使用固定文案，响应脱敏，不回显输入、路径或秘密。

#### 费用验证与验收边界

- Dev 初跑 144 项通过（6.934s）。`tester_prices_ui_q4` 修复前**有条件通过**，144/144，独立合成检查 38/38，覆盖别名、单位边界、并发版本、重放与冲突、注册只读、损坏文件、精确记录保留、估算 96k→192k→96k、临时文件清理与 GET 无副作用。幂等缓存仅在进程内有效，used 探测需扫描 ledger。
- 修复后补齐双端隔离 Chrome E2E，临时项目、数据库和回环后端验证 Qwen4 编辑保存、Usage 重算、重置恢复及注册分歧只读。CEO 复跑 10 模块 **148 项通过（11.190s）**，另跑 `tests.test_web_m306` **21 项通过（46.714s）**，两份 bundle 的 `node --check` 和 `git diff --check` 通过。以上套件有重叠，本轮三个提交及文档的 CI 尚未全部验证。
- 为加载路由，本地 supervisor API 曾重启，登记时 `127.0.0.1:8765`（PID 7097）健康检查 alive。主项目 Classic Chrome 只读确认单位、已用模型、别名与费率。未保存或重置，主项目 `.teamcraft/model_prices.json` 仍不存在，未手工改主库。
- **A7 部分通过**。真实样本仍为 `needs_human` v2、0 Attempt，未提交、未恢复。完整人工接管和真实云侧 E2E 仍 PENDING。
- **A4 PENDING**。`CLAUDE_COMPATIBLE_VERSIONS` 仍为空，独立 harness 与 cloud route 门禁关闭，未改权限。Slice 2 人类安全评审和签字、Slice 3 版本契约与开门、Slice 4 真实 Claude cloud transport E2E 和独立账单对账均待完成。费用仍为 estimated，无 host-trusted receipt，未核对真实供应商账单。正式 cloud-vs-mixed 对照 PENDING，A5 BLOCKED、M5-06 真实本地 2-bit 对照 DEFERRED、GAP-7 OPEN、**34/34 不变**。

### 12.84 CI 回归修复与双控制台用量成本估算（2026-12-21）

#### 模型费用路由与时间线测试（`1ece374`）

GitHub Actions run `50763904351` @ `6067359`（含 `35d8417`）的 package 通过，三个测试腿各运行 2525 项，均有以下两项失败。

- `test_api_m302.RouteSurfaceTests.test_query_routes_are_get_only` 发现只读 Query 应用暴露 `POST /api/v1/projects/{project_id}/model-prices`。修复后 GET 与 POST 路由共享同一 `ModelPricesService`，GET 要求 query 服务，POST 同时要求 query 和 command 服务。夹具注入真实 `CommandService`，覆盖无服务、仅 command、仅 query、双服务四种组合。
- `test_web_m602.DiffConsoleM602Tests.test_timeline_view_calls_only_guarded_read_routes` 的 `timeline_block(js)` 原截到 `q("token-save")`，误含 `viewModelPrices`。现截到 `viewTimeline` 后的 Model prices 分节标记，新增边界完整性断言，保留 `WRITE_MARKERS` 与 M3-02 原测试。

`cto_ci_fix` 只读定案，`dev_ci_fix2` 提交 4 文件（+115/-8）。独立只读 `tester_ci_regress` 判定回归修复 **PASS**。本地 Python 3.10.20 的 `unittest discover -s tests` 共 2526 项，2521 通过、0 失败、4 项 `M606_LIVE_BRIDGE` 跳过、**1 项导入错误**（既有环境缺少 `pytest`，未改动 `tests/test_live_codex_usage_fixes.py`）。无头 Chrome 实跑 `test_web_m306` 21/21、`test_web_model_prices` 6/6，Skill 和隔离安装器 smoke 各 145/145 通过。

#### 用量页「成本（按币种）」（`a2ca346`）

真实 harness 账本仅上报 token，账单成本为 `NULL`，`cost_by_currency == {}`，明细 `quantities.cost_microunits` 不可用。双控制台原先只读取上报成本，整列显示 `unavailable`。

- `query.py` 复用有效价格表与 `usage.estimate_cost_microunits`，为 `totals`、六个 `breakdown` 维度、`trend[].totals`、任务 `per_attempt.*` 增加 `estimated_cost_by_currency` 和 `estimated_cost_coverage`，明细另设 `items[].estimated_cost`。覆盖度分为 `complete`、`partial`、`unavailable`，满足 `priced_count + unknown_count + excluded_count == record_count`。不同币种不合并，未知不补零，汇总不随翻页变化。改价或重置后重算，配置损坏时停用估算，严格用量仍可读。
- 估算不改写 `cost_by_currency`、`dimensions.cost_microunits`、`items[].quantities.cost_microunits`、`items[].price_version`、`savings`、`estimates.exact_cloud_cost` 或 `estimates.exact_savings`。SQLite schema、`scripts/install.sh` 与 bundled core 未变。
- Classic 与 Next 优先显示上报成本，部分上报时提示覆盖度，不与估算相加。无上报时按币种标注「预估 / estimated」或「部分预估 / partial estimate」，均无则显示 `unavailable`。USD 显示 `~$x.xxxx`，极小正额保留六位小数，非 USD 不加美元符号。保留 microunits 和价格版本提示，Classic 的 `usageCostText` 兼容旧 DTO 与 Node 独立提取。

`cto_usage_cost` 只读定案，`dev_usage_cost` 提交 7 文件（+1204/-24）。独立只读 `tester_usage_cost` 判定 **PASS**，18 个模块 **266/266**，0 失败、0 跳过。含 `test_web_m306` 21/21、`test_usage_api_claude` 4/4、`test_web_model_prices` 6/6，双端隔离 Chrome 验证改价重算、重置恢复且 `cost_by_currency == {}`。两轮本地 `node --check` ×3、`compileall`、`git diff --check` 均通过。

#### GitHub Actions 核验

| run @ 提交 | 结果 | Ubuntu 3.10（跳过 8） | Ubuntu 3.13（跳过 8） | macOS 3.13（跳过 5） | package |
| --- | --- | --- | --- | --- | --- |
| `50787269398` @ `1ece374` | **4/4** | 2526 OK（8m4s） | 2526 OK（7m1s） | 2526 OK（16m15s） | OK（15s） |
| `50932548715` @ `a2ca346` | **4/4** | 2531 OK（6m1s） | 2531 OK（7m47s） | 2531 OK（17m7s） | OK（17s） |

表内核心计数含跳过项。两轮三个测试腿均另通过 Skill 145 项、隔离安装器 smoke 145 项，实际执行并通过 `test_web_model_prices` 双端隔离 Chrome E2E。Ubuntu 3.10 的 M1-07 门禁另通过 `ruff check .` 和 `node --check`。Ubuntu 3.13 package 通过 sdist/wheel 构建、内容校验与离线 bundle 测试。CI 绿灯仅为测试级证据，不含真实 Harness、真实云端 transport 或真实模型调用。

**验收边界不变**。A4 PENDING，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空，独立 harness 与云路由门禁仍关闭。A7 部分通过，真实样本仍为 `needs_human` v2 / 0 Attempt。A5 BLOCKED，M5-06 真实本地 2-bit 对照 DEFERRED，独立供应商账单对账 DEFERRED，GAP-7 OPEN。所有模型估算仍为 estimated，上述样本严格账单成本仍为 `NULL` / `{}`。M2–M6 统计维持 34/34，本节不新增验收结论。

### 12.85 A4 Slice 2 人类签字、D5-A/D5-B 离线准备（门禁保持关闭）与 A7 方式 1 隔离实操（2026-12-22）

#### A4 Slice 2 人类安全签字（2026-12-22 15:29 CST）

- 评审输入：CTO `cto_a4_slice23`（Codex `gpt-6.3-astra`）完成 A4 Slice 2 安全审查与 Slice 3（D5）门禁路线评审（本地评审稿 `.teamcraft/cto_a4_slice23_review.md`，git-ignored），给出 Slice 2 **Conditional GO**、发现项拆为 D5-A（M1/M2/M4/M5）与 D5-B（H1/H2/M3/M6），并建议保留 D5-C（版本门开放）独立决策。
- 2026-12-22 15:29（CST），用户明确签署 **A4 Slice 2 人类安全签字**，并批准「先做 D5-B 暂不开门，再执行 A7 方式 1」。
- 人类签字明确接受的边界：
  1. 本机 `~/.claude/projects/.../*.jsonl` 为本地弱信任边界，无服务端签名，无 host-trusted receipt；
  2. 交互会话遵循 §12.82 单根分支 DAG 解析边界；
  3. 费用仅作 estimated 估算，严格账单成本维持 `NULL`，独立供应商账单对账维持 DEFERRED；
  4. 本次签字**不包含**打开 D5 版本门（`CLAUDE_COMPATIBLE_VERSIONS`），也**不包含**授权 D6 真实 Claude 云端预算/调用。

#### A4 D5-A 安全加固（`fa73ff2`，7 文件 +648/-39）

- `dev_a4_d5a`（agy `gemini-4-neon-medium`）实施、同步 bundled core：
  - **M1（绝对路径脱敏）**：`teamcraft/harness_usage.py` 将 Claude binding ref 改为逻辑引用 `claude-session://<encoded-project>/<session-id>`；`teamcraft/query.py` 在读路径对历史遗留的本机绝对路径执行读时脱敏，防止通过 Usage/Query API 泄露本机目录路径；
  - **M2（Claude worker 归属校验）**：初始采集与 `usage-recollect` 均对 Claude worker 施加 `cwd`/worktree 路径校验及 `[started_at - 60s, finished_at + 60s]` 时间窗约束；
  - **M4（有界迭代摘要）**：`_claude_usage_digest` 改为有界迭代实现，消除深层嵌套结构递归风险；
  - **M5（错误去敏）**：`.agents/skills/teamcraft/scripts/teamctl.py` 移除了云端参数校验错误中对用户输入参数的回显；
  - **DAG 边界加固**：补充多块连续父链路校验。
- 验证：独立只读 `tester_a4_d5a` 判定 **PASS**（核心 442/442 + Skill 145/145 = **587/587**）；GitHub Actions run `50999823543` @ `fa73ff2` **4/4 全绿**（Ubuntu 3.10 / Ubuntu 3.13 各 2540 项 OK 跳过 8，macOS 3.13 2540 项 OK 跳过 5；各腿另通过 Skill 145、隔离安装器 smoke 145、ruff；package OK）。

#### A4 D5-B 离线门禁与受控探测准备（`0b6dc10` + `9ddcc57`，生产门禁保持关闭）

- `dev_a4_d5b`（agy `gemini-4-neon-medium`）在 `0b6dc10`（9 文件 +778/-115，并同步 bundled `providers.py`）实现：
  - **H2（受控 `probe_harness("claude")`）**：接入受控 version/help/skill 探针，`_claude_skill_valid` 复用 `ceo_protocol.discover_protocol` 并拒绝符号链接逃逸，`teamctl providers-probe` 如实输出探测状态；
  - **H1 / M6（Claude 云端环境守卫）**：在 `build_routed_launch_args` 与 `launch_reserved` 的 `recheck()` 两处强制执行 `_check_claude_cloud_environment`，拒绝 14 个高危/重定向环境变量（不回显变量值）、强制 `anthropic` provider 与 `claude-*` 模型、禁止 `--auto` 与 `--dangerously-skip-permissions`；
  - **M3（Scheduled Transport 离线矩阵测试）**：在 `tests/test_b3_cloud_transport.py` 新增 `ClaudeScheduledCloudLaunchTests`，并更新 6 个相关测试模块；
  - **门禁保持关闭**：`CLAUDE_COMPATIBLE_VERSIONS` 保持 `frozenset()`，独立 Claude harness 与云路由门禁保持关闭，未改动 `tests/test_m606_runner.py` 既有 `pending:PG-1` 断言。
- `9ddcc57`（1 文件 +1/-1）：修复 CI run `51018332762` @ `0b6dc10` 报出的 1 处 `ruff F821`（`.agents/skills/teamcraft/scripts/teamctl.py:2379` 补导入 `Mapping`），修复后本地复跑 `tests.test_teamctl` 97/97 OK。
- 验证：
  - 独立只读 `tester_d5b_glm3`（OpenCode `atower-glm/GLM-5.3-Flash`）判定 **PASS**（13 个核心模块 450/450 + Skill 145/145 = **595/595**）；
  - GitHub Actions run `51019329793` @ `9ddcc57` **4/4 全绿**：Ubuntu 3.10 2547 OK（跳过 8，6m26s）、Ubuntu 3.13 2547 OK（跳过 8，6m40s）、macOS 3.13 2547 OK（跳过 5，17m2s）、package OK（15s）；三测试腿均另通过 Skill 145、隔离安装器 smoke 145、ruff 与 node --check。

#### A7 方式 1 隔离项目全链路人工接管实操（2026-12-22）

- 未改动主运行库 `.teamcraft/teamcraft.db`、未改动本地服务 `127.0.0.1:8765`、未改动预重置归档库（历史样本 `3f1748c0-05b0-4413-bf03-d4b8b70332fe` 仍封存于只读归档 `.teamcraft/archive-20261221T170212-f8dd940b/teamcraft.pre-reset.db`，未解冻或变更）。
- 既有 A7 套件2026-12-22 复跑：`tests.test_recovery_needs_human`（18）+ `tests.test_web_a7_reconcile_form`（14）+ `tests.test_web_a7_reconcile_e2e`（5，含双端真实 headless Chrome E2E）= **37/37 OK**（31.2s）。
- 隔离临时项目实操（`project_id=eceaabf6-2bd9-46e0-b677-9ca66f327d91`，证据文件 `.teamcraft/a7_method1_evidence.json`，git-ignored）：
  1. 在隔离临时项目初始化 M2-08 CEO（`native-a7-method1-ceo`），创建 3 条 `scout` 任务（0 Attempt），经 `dependencies_satisfied` → `cloud_review_requested` 全部升级至 `needs_human` v2（0 Attempt）；
  2. 启动独立临时回环 `teamcraft.api` 进程（随机空闲端口），对任务 1（`8b9d588d-61a8-48cd-9012-fbab71ffbd42`）经真实 HTTP `POST /api/v1/tasks/{id}/commands`（`action=human_reconcile`，无 `attempt_id`）验证：旧版本 `expected_version=1` 返回 **409** → 合法 `expected_version=2` 迁移至 `ready` v3（Command `3640f662-0531-4ee4-b59a-a507d7693c6f` `confirmed`）→ 同 `Idempotency-Key` 幂等重放（`replayed=true`，**0 新增事件**）；
  3. 对任务 2（`756b96b4-e925-4bd6-9b8b-be2d3d557b8b`）经真实 CLI `teamctl.py recovery-reconcile-needs-human` 迁移至 `blocked` v3（Command `01b78301-fdc2-4c64-a780-5ffecb29f1d5`）并验证同键幂等重放（`replayed=true`，**0 新增事件**）；
  4. 对任务 3（`095f70ec-d696-4a70-8154-fc58794b38fa`）经真实 CLI 迁移至 `failed` v3（Command `4a5ae98f-1151-4944-9b1d-0eda2277069f`）；
  5. 完整驱动 3 条 `recovery.needs_human_reconciled` 审计事件对应的 3 条持久 CEO Wake（`seq 25..25`、`29..29`、`33..33`）：严格顺序执行 `ingest → admit → submitted → 真实 CLI teamctl.py wake-ack → 真实 CLI teamctl.py wake-process`（同时实测确认单 CEO 同时仅允许 1 条在途 Wake 的串行约束），最终游标收敛至 `scanned_seq=acknowledged_seq=processed_seq=34`，且 `scout_tasks=3`、`scout_task_attempts=0`（零多余任务/Attempt）。
- 边界说明：本次 A7 方式 1 在隔离临时项目实证了首次 Attempt 前 `needs_human` 的完整 HTTP/CLI/Wake 人工接管闭环，结合双控制台隔离 Chrome E2E；但仍为隔离临时项目样本，未改动主运行库/历史归档样本，真实云端触发到人工接管的端到端（含真实云端调用）仍 PENDING。

#### 治理与验收边界

- **A4 仍为 PENDING**：Slice 1、Slice 2 人类签字、D5-A/D5-B 离线准备已完成；**D5-C（版本门开放，`CLAUDE_COMPATIBLE_VERSIONS` 仍为 `frozenset()`）与 D6（真实 Claude cloud transport E2E，须独立授权云预算）仍未执行**。
- **A5 BLOCKED**，**M5-06 真实本地 2-bit 对照 DEFERRED**，**独立供应商账单对账 DEFERRED / ACCEPTED LIMITATION**，**GAP-7 OPEN**，**M2–M6 34/34 里程碑统计不变**；CI 绿灯仅为测试级证据，不含真实 Harness、真实云端 transport 或真实模型调用。

### 12.86 A4 D5-C 精确版本门、独立 CTO 复核与台账同步（2026-12-22）

#### D5-C 版本门实现与复核跟随修复

- 提交 `1410941`（`feat: pin Claude Code 2.1.348 and 2.1.353 exact contract versions (A4 D5-C)`，8 文件 +376/-260）将 `CLAUDE_COMPATIBLE_VERSIONS` 从 `frozenset()` 精确 pin 为 `{"2.1.348 (Claude Code)", "2.1.353 (Claude Code)"}`。`CLAUDE_CONTRACT_REQUIRES_SKILL = True` 持续强制，并要求 7 个受管组件均通过防符号链接、无 `.agents/` 回退校验。`event_stream` 与 `prompt_ack` 保持 `unknown`。云端环境守卫、scheduled transport 门禁不变，`tests/test_m606_runner.py` 保留 `pending:PG-1`。
- 本轮跟随修复落实 CTO 的 M1 与 L1。`teamcraft/providers.py` 注释现已区分两个版本的验证深度，`tests/test_providers_m501.py` 补齐前缀 `2.1.35`、通配符 `2.1.*` 与额外后缀 `2.1.353 (Claude Code) extra` 的 fail-closed 拒绝用例，并断言两项未测能力保持 `unknown`。

#### 独立开门决策与双版本证据边界

- D5-C 是独立决策。§12.85 的 Slice 2 人类安全签字不包含 D5-C 开门，也不包含 D6 云端调用授权。
- `2.1.348 (Claude Code)` 已完成 E1–E8 完整契约实测，含 real/mock 分栏，见 §12.74/§12.75。
- `2.1.353 (Claude Code)` 已完成直接 CLI E1/E2 最小发现复验（§12.76），以及隔离和主项目真实 worker smoke / Phase-2 exact 用量采集（§12.81/§12.82）。该版本尚未复跑完整正式成员 E3–E8。
- 未列入精确集合的版本，包括裸数字 `2.1.348` / `2.1.353`、未来版本、前缀、通配符与额外后缀，均 fail-closed 为 `unsupported`。

#### 独立只读 CTO 复核

- `cto_d5c_astra`（Codex `gpt-6.3-astra`，session `01a29e29-b0a7-7733-aaca-523d8a33398d`）对 `1410941` 的全部 8 个文件完成独立只读复核，结论为 **CONDITIONAL PASS**（0 Critical、0 High、1 Medium M1、1 Low L1）。9 项安全不变量全部 PASS，Ruff 8 文件 PASS，注入 runner 独立探测 8/8 PASS。完整 unittest 受只读沙箱与测试包遮蔽阻断，该限制已明确标注。
- M1 与 L1 已由本轮 `dev_d5c_astra`（Codex `gpt-6.3-astra`，session `01a29e36-0b0e-7512-9f9d-ece15b1c9bf8`）落实，Dev 沙箱自检通过 Ruff、83 项定向测试与 `git diff --check`。
- CEO 合并复核补跑完整离线回归：`tests.test_providers_m501`、`tests.test_providers_attested`、`tests.test_m607_claude_discovery`、`tests.test_claude_attestation`、`tests.test_claude_usage`、`tests.test_b3_cloud_transport`、`tests.test_ceo_initialization_m208`、`tests.test_m606_runner`、`tests.test_teamctl` 共 **383/383 OK**（95.7s），Skill 契约套件 **145/145 OK**（33.2s），合计 **528/528 OK**；`ruff check` 与 `git diff --check` 均通过。CTO 所列转 PASS 条件（修正源码注释、完成文档登记、取得完整离线定向回归通过证据）已全部满足。

#### CI 证据（测试级）

- GitHub Actions run `51048654225` @ `1410941` **4/4 全绿**。
  - `ubuntu-latest / Python 3.10 (M1-07 gate)` 核心 `2548` OK（skipped=8，321.3s），Skill `145/145` OK，隔离安装器 smoke `145/145` OK，总耗时 7m05s。
  - `ubuntu-latest / Python 3.13 (baseline)` 核心 `2548` OK（skipped=8，301.4s），Skill `145/145` OK，隔离安装器 smoke `145/145` OK，总耗时 6m29s。
  - `macos-latest / Python 3.13 (baseline)` 核心 `2548` OK（skipped=5，745.0s），Skill `145/145` OK，隔离安装器 smoke `145/145` OK，总耗时 14m22s。
  - `package (ubuntu-latest, Python 3.13)` OK（14s）。
  - 三个测试腿均另通过 Ruff 与 `node --check`。
- 本轮 M1/L1 补强与文档提交尚未推送至 CI，推送后须关注新 CI 结果。上述 CI 仅为测试级证据，不含真实 Harness、真实云端 transport 或真实模型调用。

#### 治理与未声称边界

- **A4 整体仍 PENDING**。**D6 真实 Claude cloud transport E2E PENDING**，须独立授权云预算与调用。**真实云端 attestation contract E2E PENDING**。
- `event_stream` 与 `prompt_ack` 保持 `unknown`，无 host-trusted receipt。
- 本地 JSONL 仍属弱信任证据，费用为 `estimated`，严格账单成本为 `NULL`。
- **A5 BLOCKED**，**M5-06 真实本地 2-bit 对照 DEFERRED**，**独立供应商账单对账 DEFERRED / ACCEPTED LIMITATION**，**GAP-7 OPEN**，**M2–M6 34/34 里程碑统计不变**。

### 12.87 Claude Code 2.1.353 隔离 E1–E8 正式成员等价验证与三态实测探针补记（2026-12-22 / 2026-12-23 同步）

#### 一、远端基线 `ca45280` 衔接说明
- `ca45280`（`docs(a4): record §12.86 D5-C review and harden Claude version scope/tests`）登记了 `1410941` 的独立只读 CTO 复核（`cto_d5c_astra` CONDITIONAL PASS）及 M1/L1 补强（`tests/test_providers_m501.py` 补齐 `2.1.35`、`2.1.*`、`2.1.353 (Claude Code) extra` 拒绝测试）；其 CI run `51093281901` 中 `package`、`ubuntu-latest / Python 3.10`、`ubuntu-latest / Python 3.13` 均 `success`，`macos-latest / Python 3.13` 为 runner `cancelled`（非测试失败）。
- `§12.86` 原文作为该时点记录完整保留；本节 `§12.87` 补记同一天（2026-12-22）本机完成但尚未合入的 `2.1.353 (Claude Code)` 隔离 E1–E8 正式成员证据、本机三态实测探针结果。配套变更仅同步 `teamcraft/providers.py` 注释及 bundled core 副本（无运行逻辑变更）。

#### 二、Claude Code `2.1.353 (Claude Code)` 隔离项目 E1–E8 正式成员等价验证（2026-12-22，证据 `.teamcraft/m607_353_e3_e8_evidence.json`，git-ignored）
- 经用户明确授权消耗少量 Claude OAuth/云调用，在系统临时隔离项目 `/private/var/folders/bs/5n8mn8f15_5bvg28xlsw65b00000gp/T/tc-m607-353-formal.mpesjazl`（`project_id=cb9c7946-03ac-45a8-a5fb-1f3f905ea767`，基线提交 `9228ee1f0645fcd8ce3c932b139e39c0a1eeb7c5`）完成与 `2.1.348`（§12.74/§12.75）等价的正式成员闭环；主库 `.teamcraft/teamcraft.db`、主服务 `127.0.0.1:8765` 与主仓库零改动，全部临时窗格已关闭。

- **E1**：`/Users/baiyu10/.local/bin/claude` → `/Users/baiyu10/.local/share/claude/versions/2.1.353`，`claude --version` = `2.1.353 (Claude Code)`，`sha256=c4b5965ddbc5a048f030e4a4ffc7afe572c85de113ecaf26f1ed1dbe2b125de5`，`claude auth status` 白名单字段 `loggedIn=true` / `authMethod=oauth_token` / `apiProvider=firstParty`。
- **E2**：`scripts/install.sh --target <tmp>` 117 changes，`.claude/skills/{teamcraft,teamcraft-ceo}` 与 `.agents/skills/...` `diff -rq` 均 rc 0，0 symlink，`discover_protocol(<tmp>, "claude")` 精确匹配 `1.1.0 / 256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`。
- **E3（初始化）**：正式 CEO `claude_ceo_353`（pane `wA:pM`，terminal `term_66336dd22b7d9b1`，首次 folder trust 确认后启动，临时隔离项目使用 `--dangerously-skip-permissions`），`teamctl resume --prompt-action send` 完成初始化：`ceo_initializations.state=initialized`、`receipt_source=assumed_default`、`identity_mode=native`、`native_session_id=c3368d41-eed8-44f5-a194-1fb350bdc19f`、`teamcraft_session_id=6de04137-de6e-4108-9276-371c4137e32b`、`runtime_skill_hash=087f6c8b...c08c`、`snapshot_digest=a9bdac77...5efb`；事件 `seq 14 discovered → seq 18 unknown → seq 21 assumed`；Claude `2.1.353` 实测校验协议/Skill 哈希一致并返回完整匹配的 challenge JSON。
- **E4（派工/Prompt）**：bootstrap prompt 投递并确认；Dev `dev_e6_353`（Antigravity CLI 1.6.2，`gemini-4-neon-medium`，pane `wA:pN`，Task `4b179743-52eb-4196-a6a2-ccd943c9d121`，Attempt `0ff48678-d526-407c-b085-a4b527553132`）完成 worktree `wta-3acfd520c58f6d2fa823358c23e8e775`（分支 `tc/4b179743-.../0ff48678-...`）编辑 `src/feature.py`（`FLAG = "BASE"` → `"M607_353_OK"`）、`python3 -B -m unittest` 通过并输出 final `WorkerReport`（`report_digest=52ea1735...81bb2`）。
- **E5（真实 Wake）**：`wake-request` + `wake-dispatch` 向 `claude_ceo_353` 投递持久 Wake `1bb073ef-211a-4a31-a7a2-a2b1055ba330`（`command 61c047dc-...`），`claude_ceo_353` 在窗格中真实接收并按协议完成 `wake-ack` 与 `wake-process`（`submitted 11:05:01Z → acknowledged 11:05:05Z → processed 11:05:09Z`，游标 `acknowledged_seq=processed_seq=48`，无多余任务/Attempt，工作树干净）。
- **E6（验证与本地交付）**：配置 `test` 验证器 profile（`-B`，`config_digest=627b4e5e...971`），`worktree-verify-suite` 返回 **verdict pass**（`verification 7fc48fa6-f0ec-4fda-a440-5d1fc78eb163`，exit 0）；`commit-create` 生成本地提交 `a12a9b4c7984e2d9ae4767fa05372de996d79e1b`（`diff_digest=180caed5...537e`，1 文件）；`ship-evidence`（`evt-dse-b568965de2a3e0d95342e99e0b2e7924f0cbf126`，`delivery_mode=local_only`）；`delivery-accept`（`evt-dap-111484bdc8b4dae01bc87aead327a641674b325e`，`actor=claude_ceo_353`，`decision=accept`，`task_status_after=done`，未 push origin）。
- **E7（real/mock 分栏）**：real 证据绑定 `2.1.353` 隔离运行；离线 mock 套件（`test_m607_claude_discovery`、`test_ceo_protocol_m108`、`test_ceo_initialization_m208`、`test_install`、`test_wake_m209`、`test_local_e2e_m606`）**130/130 OK**（34.670s）。
- **E8（协议 0 漂移）**：canonical + 隔离项目 `.agents`/`.claude` + worktree `.agents`/`.claude` 共 **5/5 副本 MATCH、0 DRIFT**（`manifest_sha256=b83b35a4...b5846`），`discover_protocol` 在临时项目与 worktree 均通过，`~/.claude/skills` 无 teamcraft 干扰。

#### 三、D5-C 独立只读 Tester 复核与本机三态实测探针（2026-12-22）
- 独立只读 `tester_a4_d5c`（OpenCode `atower-glm/GLM-5.3-Flash`，12m2s）对 `1410941` 判定 **PASS**：13 核心模块 **360/360 OK**、Skill 合同（含 `test_vendored_core_staleness.py`）**145/145 OK**、未修改的 `tests/test_m606_runner.py`（`pending:PG-1` 第 1627 行完好）**95/95 OK**，合计 **600/600 OK**。
- 本机真实探针三态实测（0 云调用）：
  1. 冻结二进制 `2.1.353 (Claude Code)` + 已安装 `.claude/skills` 隔离目录 → `health=healthy`（`reason_code=ok`，`event_stream/prompt_ack=unknown`）；
  2. 冻结 `2.1.353` + 主仓库（无 `.claude/skills`）→ `health=unsupported`；
  3. 默认 symlink（E3–E6 运行期间被 Claude Code 后台自动更新为未验证的 **`2.1.355 (Claude Code)`**）+ 已安装 `.claude/skills` 隔离目录 → **`health=unsupported`（`adapter_pending_version_seen`）**，精确版本门禁在实际自动升级场景下 fail-closed 生效。

#### 四、保持不变的治理与验收边界
- **A4 整体仍 PENDING**：Slice 1、Slice 2 人类签字、Slice 3（D5-A/D5-B/D5-C 及双版本 E1–E8 证据）均已完成并验证；**Slice 4（D6 真实 Claude scheduled cloud transport E2E）与真实云端 attestation contract E2E 仍未执行，须独立授权云预算与执行范围**。
- 自动升级后的 `2.1.355 (Claude Code)` 未经验证、不在白名单内，生产探针严格拒绝；无服务端签名、无 host-trusted receipt、`event_stream`/`prompt_ack` 保持 `unknown`；本地 JSONL 仍属弱信任，费用为 `estimated`，严格账单成本为 `NULL`。
- **A7 部分通过**（真实云端触发至人工接管 E2E 仍 PENDING）、**A5 BLOCKED**、**M5-06 真实本地 2-bit 对照 DEFERRED**、**独立供应商账单对账 DEFERRED / ACCEPTED LIMITATION**、**GAP-7 OPEN**、**M2–M6 34/34 里程碑统计不变**；CI 绿灯仅为测试级证据。

### 12.88 A4 Slice 4（D6）单次隔离真实 Claude Scheduled Cloud Transport E2E 与独立验收（2026-12-23）

**A4 单样本受控隔离通过（范围限定）**。基线 `f211d6e` 首次取得真实 scheduled cloud transport E2E 成功样本，独立只读 `tester_a4_d6_razer` 判定 **PASS**。结论仅覆盖冻结版 `2.1.353 (Claude Code)`、`claude / anthropic / claude-opus-5-5` 与本次隔离只读 scout。运行证据保存在 Git 忽略的 `.teamcraft/a4_d6_cloud_e2e_evidence.json`。独立验收、实测瑕疵及 CI 结果据 D6 任务书另行登记。

#### 一、授权与隔离

- 用户于 2026-12-23 单独授权临时将 `~/.local/bin/claude` 回指盘上已验证的 `2.1.353`（SHA-256 `c4b5965ddbc5a048f030e4a4ffc7afe572c85de113ecaf26f1ed1dbe2b125de5`），确保探针与 Herdr worker 使用同一二进制。结束后立即恢复至 `2.1.355 (Claude Code)`，临时窗格 `wA:pY` 已关闭。
- 系统临时项目 `tc-a4-d6-final._6r5vsw8`（`project_id=67c650c3-8c41-4916-b85d-cefb60ea6ea8`）仅执行一次只读 scout，`risk=normal`、`ownership=[]`、`max_attempts=1`、0 自动重试。授权总估算上限 $0.50（`max_input_tokens=50000`、`max_output_tokens=4000`），用户接受 estimated 口径及无服务端硬费用封顶。实跑未改动主仓库、主库 `.teamcraft/teamcraft.db` 或主服务 `127.0.0.1:8765`。

#### 二、双探针与真实派发

1. `teamctl providers-probe --harness claude` 返回 `health=healthy`、`version="2.1.353 (Claude Code)"`、`reason=ok`，`snapshot_digest=f717de143e3721a7e4e84a44543955e92d20c47cc4fc05eb5efbb15a2de69cd0`。前置最小单轮 `claude -p --model claude-opus-5-5` 返回 `ATTEST_OK` 并生成真实会话 JSONL。随后 `teamctl providers-probe --attest-claude-rollout` 返回 `health=healthy`、`provider=anthropic`、`models=["claude-opus-5-5"]`、`reason=ledger_attested`，`snapshot_digest=7aba62efb952eccda6d8d71fb4f2d0a3a252a624e584038f9864ee5e456acf12`。Phase-1 token 全为 NULL。
2. Task `2414e33a-30e8-440d-a318-e1fd0314d536` 配置云预算与零基线（`usage-c084f652…`），依次记录 `escalation.cloud_approved → route.decided → scheduler.cloud_reserved`，绑定 Attempt `010f9b75-2230-4806-be8f-f6685a0ee1dc`。
3. `teamctl launch --role developer --name claude_d6_scout --kind claude --route --scheduled-task-id 2414e33a-30e8-440d-a318-e1fd0314d536` 启动精确命令 `claude --model claude-opus-5-5`，无 `--auto`、无 `--dangerously-skip-permissions`，违禁环境变量为 0。folder trust 弹窗触发 `start_ambiguous`（seq 32/34）。人工确认后，`teamctl resume claude_d6_scout --prompt-action send` 复用原 Attempt（seq 35 `command.reconciled`），绑定原生 UUID `cb1f721b-f5e5-4a04-b04c-1ba4ebf48ebb`（`source=herdr:claude`，seq 44 `member.native_verified`），投递冻结 brief（`brief_digest=f5824da2…4746a`、`prompt_sha256=946523a1…4e3e`）。
4. worker 在 3 秒内返回精确标记 `CLAUDE_CLOUD_SCOUT_OK`，隔离仓库工作树干净。重复执行同一 scheduled launch 返回 `prompt_action=inspect`，未重投，该任务仅 1 条 Attempt。

#### 三、收口瑕疵、Phase-2 与隐私

**恢复后的状态推进待修**。投递成功后 Attempt 仍停在 `starting`，直接调用 `teamctl complete` 触发 `IllegalTransitionError`。本次按标准状态机 `starting → active → finished` 完成收口并触发终结采集。smoke scout 未持久化 `worker_reports` 行，隔离库中合成 CEO Attempt `9c1de23e` 仍为 `starting`。

- `collect_terminal_usage` 通过 D5-A M2 的 `cwd` 与时间窗校验，写入 `usage-00469b745cabc63478d9acdb39e4616a96512f78` 和 `usage.collection_finalized`（`status=exact`、`reason_code=collected`）。`claude / anthropic / claude-opus-5-5` 的 `locality=cloud`、`precision=exact`、`response_count=1`，`input_tokens=2`、`output_tokens=120`、`total_tokens=122`、`cache_tokens=13244`，`cache_write_input_tokens=9312` 仅留 RolloutUsage。账本摘要 `ledger_digest=dccadc00e9e1f9a4a2db44b6676dc65d97fa50fa4649206bce6ce9da6222b575`，重复采集新增 0 条 `usage.recorded`。
- D5-A M1 将 `usage.session_binding.ledger_ref.path` 记录为 `claude-session://cb1f721b-f5e5-4a04-b04c-1ba4ebf48ebb`。独立回环 HTTP 检查 `/api/v1/projects/{pid}/usage`、`/api/v1/tasks/{tid}/usage` 与 `/api/v1/projects/{pid}/events`，均为 `home_path_leak_in_api=false`。
- Usage API 按 `openrouter-2026-12-18` 返回 `estimated_cost=5057` microunits（USD $0.005057，`status=estimated`），严格账单字段 `cost_microunits=NULL`。

#### 四、独立只读验收与 CI

`tester_a4_d6_razer`（OpenCode `razer/qwen4-35b-a3b`，经 SSH 隧道连接 razer vLLM，耗时 4m9s）给出 **PASS**。

- 主仓库前后 `git status -s` 均为空，HEAD 同为 `f211d6e`，宿主链接已恢复至 `2.1.355`。主运行库对 9 项 D6 标识符均为 0 命中。
- 以 `mode=ro` 核验隔离库 seq 1..52 连续事件链，重算 SHA-256 `record_digest` 与 `usage_id` 均一致。仅 1 条 scout 任务及其 1 条 Attempt。证据 JSON 与库内对应 payload 逐字节一致，全量扫描未发现用户主目录绝对路径泄露。
- 离线复跑 `test_b3_cloud_transport`、`test_claude_attestation`、`test_claude_usage`、`test_usage_api_claude`、`test_providers_m501`、`test_providers_attested`，**138/138 OK**（9.688s）。

基线 `f211d6e` 的 CI run `51209229030` 中，`package`、`ubuntu-latest / Python 3.10`、`ubuntu-latest / Python 3.13` 均为 `success`，`macos-latest / Python 3.13` runner 为 `cancelled`，未报告测试失败。

#### 五、验收边界

- 不外推到其他 Claude Code 版本或 Anthropic 模型。宿主自动更新的 `2.1.355` 与盘上 `2.1.357` 均未验证，生产探针继续 fail-closed 拒绝。JSONL 仍属本地弱信任证据，`assumed_default` 未取得 host-trusted receipt，`event_stream` 与 `prompt_ack` 均为 `unknown`。
- **A5 BLOCKED**，独立供应商账单对账 **DEFERRED / ACCEPTED LIMITATION**。正式 `cloud-vs-mixed` transport 对照 **PENDING**。**A7 部分通过**，真实云端触发至人工接管 E2E 仍 PENDING。**M5-06 真实本地 2-bit DEFERRED**、**GAP-7 OPEN**、**M2–M6 34/34 里程碑统计不变**。

### 12.89 Task 1 恢复修复与 Task 2 正式 TeamCraft transport 级 cloud-vs-mixed 对照（2026-12-23）

**方案 A 单轮受控隔离通过（范围限定）**。两臂各通过 8/8 题，16 个 Attempt 的用量均为 `exact`，与原生账本偏差为 0。混合臂云端估算支出降低 **87.17%**，答题耗时合计增加 **15.389 秒**。本节将正式 transport 对照从 PENDING 更新为上述限定结论。§12.63 的模型级 pilot 保留原口径，未纳入本轮计算。

#### 一、已验收并推送的三项交付

1. **Task 1（`b7705f6`）**。§12.88 D6 恢复投递后 Attempt 停在 `starting`。`_resume_operation` 从 `start_requested` 或 `start_ambiguous` 恢复时，对 managed native worker 核验 `current_session_identity` 和 `_worker_target`，清洗 `_worker_session` 并记录 `_worker_layout`，身份不符即拒绝。确认 `STAGE_START` 后统一推进至 `phase="agent_started"` 并清空 `error`。`runtime_adapter._maintain_lineage` 将 Attempt 从 `starting` 推进到 `active` 并写入 `attempts.started_at`，避免后续 `teamctl complete` 因此触发 `IllegalTransitionError`。恢复路径不会回退 `prompt_ambiguous` 或静默激活 `unknown` Attempt。
2. **Task 2 前置（`c1eefbe`）**。`teamcraft/providers.py` 与 `teamctl providers-probe` 支持 `--provider-name`，默认探针名仍为 `omlx` / `omlx-inference`，拒绝云端或 harness 保留名和凭证形态串。`teamcraft/scheduler.py` 新增 `get_reserved_local_selection()`。显式启用 `dispatch_ready(..., route_local=True, local_tags=())` 且无有效云 grant 时，可在创建 Attempt 的同一事务写入 `route.decided`（`locality="local"`），不写 `scheduler.cloud_reserved`。高风险、敏感标签、探针过期及已有 grant 但云预算禁用时均拒绝本地派发。`teamctl.py` 的 `_scheduled_launch_operation` 和 `launch_reserved()` 支持冻结的本地 selection，bundled core 与 `.manifest.json` 已同步。
3. **OpenCode v2 隔离（`53c7311`）**。首对准入时，OpenCode v2.6.6 连接共享后台 `opencode service`，忽略 pane 内的 `OPENCODE_CONFIG_CONTENT`。原定在 `razer/qwen4-35b-a3b` 执行的任务实际调用了 `deepseek/deepseek-flash`，`opencode_usage.py` 以 `ambiguous_session` 拒绝归账。修复后，路由及调度启动按探针主版本选择参数，v2 及以上使用 `--auto --standalone`，v1.x（1.18.29）保留 `--auto`。`tests/test_opencode_cloud.py` 更新了 2.4.1 探针断言，另增版本回归测试。准入排障调用不计入正式两臂。

| 提交 | 回归与独立只读验收 | GitHub Actions run | package、Ubuntu 3.13 / 3.10 | macos-latest 3.13 |
| --- | --- | --- | --- | --- |
| `b7705f6` | `tester_resume_active` PASS，6 个核心模块 224/224、Skill 契约 145/145，合计 369/369 | `51274723794` | 全部 success | 排队 15m2s 后取消 |
| `c1eefbe` | `tester_local_sched` PASS，核心 337、Skill 契约 145、`STRICT_CORE_OK`、独立 SQLite 边界探针 13/13 | `51281658092` | 全部 success | success（合计 4/4） |
| `53c7311` | 核心 196/196、Skill 契约 145/145 | `51292405971` | 全部 success | 排队 15m2s 后取消 |

两次取消均为排队取消，测试失败数为 0。本机 Python 3.15 缺少 `fastapi`，Task 1 的 `test_usage_api_claude.py` 由 CI 覆盖。上述两位 Tester 与下文审计员均使用 `razer/qwen4-35b-a3b`。

#### 二、冻结条件与执行路径

- 本地证据 `.teamcraft/task2_cloud_vs_mixed_evidence.json` 记录冻结版本 `53c7311`。`scripts/m506_tasks.json` 共 6 道 `normal`、2 道 `high`，SHA-256 复核一致（`c677b60cbacf055889b0db595c1abaf8cef8253b5402cded5a9053631f0f8454`）。
- 临时根目录 `/private/var/folders/bs/5n8mn8f15_5bvg28xlsw65b00000gp/T/tc-task2-cvm-ishubzp7` 下的 `arm_cloud` 和 `arm_mixed` 各有独立 Git 根提交、SQLite 库和真实 CEO 初始化。两臂均为 `receipt_source=assumed_default`，无 host-trusted receipt。
- 用户授权方案 A。两臂统一使用 OpenCode v2.6.6、`--auto --standalone`、`herdr-tester` 和 `temperature=0.1`。全云臂 8 题均用 `deepseek/deepseek-flash`。混合臂 6 道普通题经 SSH 隧道 `127.0.0.1:18000` 使用本地 `razer/qwen4-35b-a3b`，均无 `scheduler.cloud_reserved` 事件，仅 2 道高风险题经云审批和预留使用同一云模型。
- 16 个正式 Attempt 均经 `teamctl launch --route --scheduled-task-id`、`teamctl complete`、`harness_usage.collect_terminal_usage`，由 `python3 -I -B` 独立执行 verifier。混合臂 `slugify` 因 standalone 退出时 WAL checkpoint 竞态，经 `teamctl usage-recollect` 补采一次后精确归账。

#### 三、结果与计费边界

| 实验臂（云 / 本地） | verifier PASS | exact 零偏差 | 输入 | 输出 | 总 token | 其中缓存 | 答题耗时合计 | 云端估算（USD） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `arm_cloud`（8 / 0） | 8/8（100%） | 8/8 | 54,332 | 10,543 | 64,875 | 45,056 | 142.608s | $0.007108 |
| `arm_mixed`（2 / 6） | 8/8（100%） | 8/8 | 55,514 | 9,693 | 65,207 | 11,264 | 157.997s | $0.000912 |

按 `openrouter-2026-12-18` 费率，以 USD microunits 计算，`S_cloud = 1 − 912 / 7,108 ≈ 0.871694`。本轮 8 题的云端估算支出降低 **87.17%**。6 次本地调用参考估算为 5,735 microunits，未计入云端支出。正式轮另有 2 次 attestation，合计估算 $0.000440。含前期排障的累计云端估算为 $0.01916，低于授权上限 $0.10。

**独立只读审计**。`tester_task2_audit` PASS。两臂隔离库事件链和 `QueryService` 严格汇总核对通过，16/16 自然路由 digest 重建匹配，16/16 原生 `opencode.db` 与 `usage.recorded` 零偏差，独立复跑 verifier（`-I -B`）16/16 PASS。主库 `.teamcraft/teamcraft.db` 与 `127.0.0.1:8765` 均无实验污染。

**范围限定**。N=1，仅覆盖上述 8 题和 OpenCode v2.6.6 + DeepSeek Flash / Razer Qwen4-35B-A3B，无统计显著性或普遍生产质量保证。估算不含本地电费、GPU 折旧与 SSH 运维成本，不能代表总成本节省或真实供应商账单。两臂严格账单均为 `cost_microunits=NULL`，独立供应商账单对账仍 **DEFERRED / ACCEPTED LIMITATION**。**A5 BLOCKED**，**A7 部分通过**（真实云端触发至人工接管 E2E PENDING），**M5-06 真实本地 2-bit 对照 DEFERRED**，**GAP-7 OPEN**，**M2–M6 34/34 里程碑统计不变**。

### 12.90 控制台 `supervisor.restart` 原子重启与本机 `post-merge` 联动（2026-12-23）

#### 一、背景与交付范围

- 本地控制台前端静态资源每次从磁盘直读，而常驻 `127.0.0.1:8765` 的 Python 后端进程不会自动重载；旧进程跨代码更新运行会导致新增后端路由（如 `35d8417` 引入的 `/api/v1/projects/{project_id}/model-prices`）返回 `404`。
- **`teamcraft/supervisor.py`**（由 `dev_sup_restart_astra`，Codex `gpt-6.3-astra` `medium` 实现）：
  - 在单次 `_lifecycle_lock` 内抽取并实现原子 `restart()` 及 CLI `teamcraft-console restart` 子命令（支持 `--if-running`、`--host`、`--port`、`--dispatch-wakes`/`--no-dispatch-wakes`、`--observe-interval`、`--teamctl`、`--timeout`）。
  - `start()` 持久化 `observe_interval` 与 `teamctl`，`restart()` 缺省继承上次有效配置并向后兼容不含新字段的旧版 `console-supervisor.json`。
  - **停前 fail-closed 预检**：在向健康运行中的旧进程发送 `SIGTERM` 前完成回环主机/端口、`observe_interval`、`timeout`、`dispatch_wakes` 依赖 `teamctl` 及只读 SQLite URI（`PRAGMA user_version <= SCHEMA_VERSION`）校验；不传 `--rotate-token`，重启保留既有 `session-token`；启动失败清理子进程。
  - `--if-running` 在服务未运行时返回 `None` / CLI 输出 `{"restarted": false, "running": false}`（退出码 `0`），不额外拉起服务。
- **`tests/test_supervisor_restart.py`**（新建，17 项测试）：覆盖单锁停前预检 fail-closed、配置继承与旧状态兼容、显式参数覆盖、`--if-running` 语义，以及临时目录与随机回环端口上的真实 `start → restart → health/token 保持 → stop` 集成测试。
- **本机可选联动（不纳入版本控制）**：本机工作区配置 `.git/hooks/post-merge`（`0755`），在 `git pull` 合并完成后自动调用 `teamcraft.supervisor --project-root <repo> restart --if-running`，未运行则静默跳过，异常仅告警且恒以 `0` 退出，不阻断 `git pull`。

#### 二、独立只读验收与本机实机验证

- **独立只读 Tester 验收**：`tester_sup_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，session `ses_d5c917278ffej9hxlZYzXHzorf`）判定 **PASS**（0 Critical、0 High；1 项非阻断 Medium 提示旧状态非回环 `host` 继承会安全收窄至 `127.0.0.1`，7 项 Low 观察）；在非沙箱环境复跑 4 模块（`test_supervisor_restart`、`test_ops_hardening`、`test_console_worker`、`test_console_merge`）两轮均为 **44/44 OK**（0 跳过、0 失败，含真实回环集成测试）。
- **CEO 合并复核**：`ruff check teamcraft/supervisor.py tests/test_supervisor_restart.py` PASS，`git diff --check` PASS，4 模块离线与回环回归 **44/44 OK**（2.873s）。
- **本机 `127.0.0.1:8765` 实机验证**：直接执行 `.git/hooks/post-merge`，既有控制台服务由 `PID 84348` 平滑重启至 `PID 15035`（`restarted=true`、`running=true`、`observer_enabled=true`），使用原 `session-token` 请求 `GET /api/v1/projects/43bb78a6-fc24-4d5a-89cc-8c36a467800d/model-prices` 返回 **`HTTP 200`**（`pricing_status=available`，`total=37`）。

#### 三、边界说明

- 本轮仅增强本地控制台守护生命周期运维能力，推送后将触发新一轮 GitHub Actions CI；不改变 **M2–M6 34/34** 里程碑统计及既有未闭环项（**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**）。

### 12.91 Next 项目运行台 Phase 1–3 与正式品牌 Logo（2026-12-24）

#### 一、方案与运行台交互

`e035041` 定稿 [Web 运行台优化方案](WEB_CONSOLE_OPTIMIZATION_PLAN.md)。方案针对 `teamcraft/api/web/next/`，分三阶段统一后台交互、展示推理强度（`reasoning_effort`），并为 `.teamcraft/routes.json` 和 `.teamcraft/role_presets.json` 提供可视化配置。六个规范角色短标识为 `ceo / cto / dev / design / test / doc`。

- **Phase 1（`12b2b12`）** 由 `design_web_p1` 定稿、`dev_web_p1` 实施。`index.html`、`style.css`、`relationships.css` 和 `app.js` 引入可折叠分组侧栏、顶部工具栏、右侧详情抽屉、成员多维筛选及统一角色和推理强度徽标。深浅主题选择保存在 `sessionStorage`。复拍期间发现并修复了 `fields()` 将 DOM Node 字符串化的回归。新增 `tests/test_web_next_phase1.py`（11 项）。
- **Phase 2（`ed2d811`）** 由 `dev_web_p2` 实施。Overview 顶部展示 4 张 KPI 卡，下方按 70/30 排列实时成员关系拓扑和活动流。`topology.js` 与 `topology.css` 通过 `createElementNS` 和 `textContent` 渲染内联 SVG，无外链，遍历遇环可终止，支持缩放、拖拽和点击节点查看详情。`teamcraft/query.py` 与 Git 忽略的 bundled core 同步为 `project_roster` 增加 `role_key` 和 `effort_source`，区分 `explicit_arg`、`model_suffix` 和 `unconfigured`，未知强度不推断。同步更新 `.github/workflows/ci.yml` 的 wheel 资产清单，新增 `tests/test_web_next_phase2.py`（9 项）。

#### 二、Phase 3 配置与安全边界

`cto_web_p3_sec` 冻结安全与架构规格，`dev_web_p3` 实施（`b613da9`）。

- **配置中心** 由 `config.js` 提供三个页签。第一项对照成员当前配置与预设，显示三态结果。第二项支持可选模型增删改查、本地健康服务原子导入与六角色预设编辑。第三项整合模型费用，保留 `data-view="prices"` 与 `#main` 下 3 个输入框的 E2E 契约。`project_roster` 增加 `configured_model_source` 和取自冻结事件的 `locality`，不推测历史位置。
- **配置存储** 新增纯标准库模块 `teamcraft/role_presets.py`，同步至 bundled core 与 44 文件的 `.manifest.json`。角色预设 schema v1 将六角色内置推荐与稀疏覆盖分开。配置文件通过目录 fd、`O_NOFOLLOW`、`fstat` 校验并以 `0600` 权限原子落盘，路由目录经 `load_catalog` 回读校验。
- **读写接口** 新增 `teamcraft/api/model_catalog.py`，由 `teamcraft/api/app.py` 在 `/api/v1/projects/{project_id}/` 下为 `model-catalog` 和 `role-presets` 分别提供 GET、POST。仅 Query 与 Command 同时启用时注册两个 POST，只读应用无写路由。GET 模型目录仅关联持久化的 `latest_capability_probes` 计算只读探针状态和脱敏本地导入候选，不发起网络请求，不暴露 URL 或路径。`teamcraft/api/model_prices.py` 仅新增 `writable`。
- **写入保护** POST 强制 Bearer、显式 Origin、CSRF、`Content-Type: application/json`、流式大小上限、严格 JSON、`Idempotency-Key` 与 `expected_revision`，版本冲突返回 409。删除最后一条候选返回 `409 CATALOG_LAST_ENTRY`。响应脱敏并设置 `Cache-Control: no-store`。新增 `tests/test_model_catalog_api.py` 和 `tests/test_web_next_phase3.py`。
- **角色兼容** `.agents/skills/teamcraft/scripts/teamctl.py` 接受 10 个 `--role` 输入值，`dev/design/test` 规范化为历史持久化值，新增 `doc` 内置文档职责并复用 `herdr-custom`。新增 `.agents/skills/teamcraft/tests/test_role_aliases.py`（7 项）。
- **品牌与回归修复** `0b752e1` 从 `assets/TeamCraftLogoHorizontal-transparent.png` 裁剪出 128×128 透明 `teamcraft/api/web/next/logo.png`，用于侧栏与 favicon。`pyproject.toml` 纳入 `api/web/next/*.png`，CI 增加 wheel 检查。`ab48e9e` 兼容缺少 `role` 的测试 `SimpleNamespace`，`854eaea` 修复 `style.css` 中 `@keyframes drawer-in` 横向位移导致的慢速 CI 点击目标漂移。

#### 三、独立只读核验与 GitHub Actions

三阶段核验均使用 `razer/qwen4-35b-a3b`。Headless Chrome 深浅双主题复拍均无异常。

| 范围 | 独立核验证据 | GitHub Actions run |
| --- | --- | --- |
| 方案定稿 | 文档提交 `e035041` | `51493387910` success |
| Phase 1 | `tester_web_p1` PASS，Web 与 Chrome E2E 154/154，Skill 145/145 | `51501896036` success |
| Phase 2 | `tester_web_p2b` PASS，主测试集 163/163，Skill 145/145，经典 `test_m606_runner` 95/95，`TEAMCRAFT_STRICT_CORE=1` 通过 | `51545224961` 4/4 success |
| Phase 3 与 Logo | `tester_web_p3` 核验 15 个后端、Web 和实机 Chrome E2E 模块 187/187 OK（0 skipped），Skill 152/152 OK | `51571156600` @ `854eaea` 4/4 success |

Phase 2、3 的四项作业覆盖 Ubuntu Python 3.10（M1-07 gate）、Ubuntu 和 macOS Python 3.13（baseline）及 Ubuntu Python 3.13 的 package。Phase 3 检查的 8 个 Next 资产均无危险 sink 或外链，manifest 44/44 一致，`TEAMCRAFT_STRICT_CORE=1 teamctl --help` 退出码为 0。配置中心三个页签与正式 Logo 复拍正常，`hasObjBug=false`。下轮清理两项预存问题，即 `test_vendored_core_staleness.py` 告警路径的环境变量隔离缺陷与 `relationships.js` 的 8 处中文。

#### 四、交付边界

经典控制台（`teamcraft/api/web/{index.html,app.js,style.css}`）未改动，保持向后兼容。角色预设本期仅提供配置与运行态对照，自动接入 `teamctl launch` 参数合成已排入下一项实施。

**M2–M6 34/34** 不变。**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**、独立 provider 账单对账 **DEFERRED**。

### 12.92 显式启用角色预设、FIFO 防阻塞与三项工程债清理（2026-12-25）

#### 一、评审与实施

只读 CTO `cto_preset_wiring3`（Codex `gpt-6.3-astra medium`）评审并冻结规格，识别出五个内置默认预设属于保留云端组合，以及打开 FIFO 可能在文件类型检查前阻塞的风险。开发成员 `dev_preset_cleanup`（`agy gemini-4-neon-medium`，实测 `--role dev` 归一化为 `developer`）在 `aae2a9d` 修改 10 个跟踪文件，另同步 Git 忽略的 bundled core 副本与 `.manifest.json` 两个文件。

#### 二、启动参数与安全边界

- **显式启用** `.agents/skills/teamcraft/scripts/teamctl.py` 为 `launch` 增加 `--use-role-preset`（`store_true`），要求完整拼写。默认关闭，未启用时不读取 `.teamcraft/role_presets.json`。缺少该属性的测试 `SimpleNamespace` 也按关闭处理。
- **前置校验** 在获取成员锁、访问 DB、申请租约或调用 Herdr 前校验预设。开关与所有 `--route*` 参数及 `--scheduled-task-id` 互斥。九项错误使用固定正文，通过 `from None` 隐藏底层异常，避免泄露配置内容。
- **云端门禁** 两次调用 `providers.is_reserved_pair()` 检查保留组合，并阻断原生 harness 伪造 provider。内置 `ceo/cto/dev/design/doc` 的默认组合经普通预设入口启动时返回 `cloud_task_required: approve a Task and pass --scheduled-task-id`。启动这些组合仍须审批 Task，再走既有 `--scheduled-task-id` 调度链路，不能同时传入预设开关。
- **参数与回读** 四种 harness 的合成参数可由 `teamcraft/query.py` 反解析。`tests/test_teamctl.py` 与 `.agents/skills/teamcraft/tests/test_role_aliases.py` 覆盖 CTO 测试矩阵 P01–P13。
- **文件读取** `teamcraft/role_presets.py` 只读打开时增加 `O_NONBLOCK`，保留目录 fd、`O_NOFOLLOW`、`fstat` 与 64 KiB 上限。`tests/test_model_catalog_api.py` 增加限时拒绝 FIFO 的测试。

#### 三、三项工程债清理

1. `.agents/skills/teamcraft/tests/test_vendored_core_staleness.py` 的 `run_verify` 与严格模式用例隔离父进程的 `TEAMCRAFT_STRICT_CORE` 和 `TEAMCRAFT_DISABLE_CORE_CHECK`，使告警路径可在严格模式套件内独立复验。
2. `teamcraft/api/web/next/app.js` 将翻译回调 `t` 直接传给 `relationships.js` 的 `teamRelationships(members, graph, translate)`，移除按中文反查 DOM 的 `localizeRelationshipsPanel()`。`tests/test_web_next_phase3.py` 扩展静态、双语与成员切换测试。8 个 Next 资产检查未发现危险 sink、外链、运行时硬编码中文或 `t` 遮蔽。
3. `tests/test_web_m306.py` 将 `_Backend` 未使用的 stdout 重定向至 `subprocess.DEVNULL`。统一的 `_cleanup_proc()` 在正常停止、强制停止、早退和端口重试时关闭全部管道并等待读线程结束。新增 `BackendSubprocessCleanupTests`，保留 `ResourceWarning` 告警。

#### 四、实机自举与独立只读核验

CEO 用 `teamctl launch --role test --use-role-preset --read-only ...` 启动 `tester_preset_cleanup`，未传 `--kind` 或 `--opencode-model`，实机解析为 `opencode / razer/qwen4-35b-a3b`。该独立只读测试成员判定 **PASS**。

| 核验范围 | 结果 |
| --- | --- |
| JavaScript 与 Python 静态检查 | 全部 JS 通过 `node --check`，自校准 AST F821/F822 检查器扫描 197 个跟踪的 Python 文件，0 问题 |
| Skill 与环境隔离 | `TEAMCRAFT_STRICT_CORE=1` 下 Skill 153/153 OK，`test_vendored_core_staleness.py` 29/29 OK |
| `-W always::ResourceWarning` 下 15 个 Core/CLI/Web/Chrome E2E 模块 | 313/313 OK，0 skipped，0 `ResourceWarning` |
| 同一告警设置下的 `tests/test_web_m306.py` | 23/23 OK，0 `ResourceWarning` |
| bundled core | manifest 44/44 一致，`TEAMCRAFT_STRICT_CORE=1 teamctl --help` 退出码 0 |

#### 五、GitHub Actions 与交付边界

§12.91 文档提交 `12362d9` 的 run `51694029842` 为 `success`。`aae2a9d` 的 run `51710234330` 登记时 Linux **3/3 success**，包括 `package (ubuntu-latest, Python 3.13)`、`ubuntu-latest / Python 3.10 (M1-07 gate)` 和 `ubuntu-latest / Python 3.13 (baseline)`。`macos-latest / Python 3.13 (baseline)` 当时为 `queued`。

经典控制台未改动，云端授权范围与 **M2–M6 34/34** 统计不变。**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**、独立 provider 账单对账 **DEFERRED**。

### 12.93 成员终态判定、首页动态告警、CLI 收尾与历史任务清理（2026-12-25）

只读 CTO `cto_member_lifecycle`（Codex `gpt-6.3-astra medium`）完成架构与安全评审，确定终态排除规则、CLI 收尾条件和历史任务清理规程。开发成员 `dev_member_lifecycle` 与 `dev_member_alert_ux`（`agy gemini-4-neon-medium`）实施变更。提交 `b19b079` 涉及 11 个跟踪文件，另同步 2 个由 Git 忽略的 bundled core 文件。

#### 一、Next 成员活跃判定与告警

`app.js` 与 `topology.js` 统一使用 `TERMINAL_MEMBER_PHASES`（`completed`、`released`）。`isMemberActive` 和 `memberLiveBucket` 优先排除终态成员。即使历史 `task_status` 仍为 `verifying` 或 `running`，这些成员也不会计入首页活跃 KPI、默认拓扑或活跃筛选。缺少 `phase` 的旧夹具沿用原回退逻辑。`latestState` 优先显示双语终态标签（已完成、已释放），`memberDetails` 分列生命周期 `phase`、会话观测、任务状态和 Attempt 状态。

| 非终态成员状态 | 中文提示 |
| --- | --- |
| `needs_human` | 待确认 |
| `blocked` | 已阻塞 |
| `verifying` | 待验收确认 |
| `failed` / `error` | 执行失败 |

拓扑卡片用 `.topo-pulse-ring` 和高对比度双语提示条（`.topo-alert-pill`、`.topo-alert-text`）标明告警。呼吸边框只改变描边与透明度，不用 `transform` 移动点击区域。列表使用 `.topo-list-alert`，首页成员表使用 `.tag.attention-pulse` 和 `.member-alert-hint`。终态成员始终不脉冲。含 `config.js`、`topology.css` 和 `style.css` 在内的 8 个 Next 资产检查未发现危险 sink、外链、运行时硬编码中文或 `t` 遮蔽，双语键 428/428 对称。

#### 二、CLI 收尾条件

`teamcraft/runtime_adapter.py` 与 `.agents/skills/teamcraft/scripts/teamctl.py` 同步更新，保留 M4-04 完整交付门禁和 `UNKNOWN` 正式恢复门禁。

- `teamctl launch --task-kind {ship,scout}` 默认为 `ship`。选择 `scout` 必须显式传入 `--read-only --delivery report_only`。调度启动拒绝覆盖任务类型。
- `teamctl complete MEMBER --accept-report --verification-id ... --actor ... --reason ... --idempotency-key ...` 禁止与 `--force` 同用。成员须为 `completed`，任务须为处于 `verifying` 的 `scout`，最新 Attempt 须为 `finished`。通过检查后仅由 `verification.decide_approval(..., decision="accept")` 执行审批。
- `teamctl task-cancel` 仅依赖标准库。存在 `created`、`starting`、`active` 或 `unknown` 的占用 Attempt 时拒绝取消。在 Leader lease 下处理幂等重放与冲突，在同一事务内记录 `task.cancel.applied` Command、以 CAS 执行 `user_cancel` 并写入 `task.cancelled` 审计事件。

新增 `tests/test_member_lifecycle_close.py`（12 项），扩展 `tests/test_web_next_phase1.py`、`tests/test_web_next_phase2.py` 和 `tests/test_web_next_phase3.py`。

#### 三、独立核验与实机证据

CEO 以 `teamctl launch --role test --use-role-preset --read-only --task-kind scout --delivery report_only ...` 实机启动独立只读成员 `tester_lifecycle_alert`（`razer/qwen4-35b-a3b`），核验结论为 **PASS**。

| 核验范围 | 结果 |
| --- | --- |
| 静态检查 | `node --check` 全通过，自校准 AST F821 检查器检查 6 个修改的 Python 文件，0 问题 |
| Skill 与 bundled core | `TEAMCRAFT_STRICT_CORE=1` 下 153/153 OK，manifest 44/44 逐字节一致 |
| 9 模块联合测试，含实机 Chrome 52 成员场景与动态告警卡片 E2E | 210/210 OK，0 skipped，0 `ResourceWarning` |
| Headless Chrome 深浅双主题实拍 | 默认活跃拓扑排除 `old_worker`（`completed`）。`needs_human`、`blocked`、`verifying`、`failed` 卡片脉冲环、呼吸边框与双语提示条无重叠，0 JS 异常，`hasObjBug=false` |

#### 四、本项目历史任务清理

经用户明确授权，清理前对 `.teamcraft/teamcraft.db` 执行 SQLite 在线备份，生成 `.teamcraft/teamcraft.db.bak.20261225-precleanup`（8.6 MB，`PRAGMA integrity_check = ok`）。冻结的白名单含 55 条独立历史任务，全程无裸 SQL 写入。

- **取消 53 条**。46 条 `completed/verifying` 和 7 条 `released` 均无占用 Attempt。通过正式 `teamctl task-cancel` 转为 `cancelled`，记录原因及 `task.cancelled` 事件。清理后项目 `verifying` 计数为 0。
- **保留 2 条**。`dev_task2_local_sched` 和 `cto_preset_wiring` 均为 `released`，Attempt 为 `unknown`。经 `recovery-request` 和 `recovery-reconcile` 核验，因终端或原生会话身份信息不完整，协议拒绝恢复。两条记录保持原状，Next 按 `phase="released"` 将其排除在活跃视图之外。
- **排除 CEO 任务**。`67ea6b90-9c7f-43b6-bd0f-7efd1d67fb5b`（`wA:p2`）未列入白名单，核验仍为 `v2 / running / active`，无变更。

#### 五、GitHub Actions 与范围

§12.92 文档提交 `d06659f` 的 run `51712770667` 为 `success`。`b19b079` 的 run `51731411175` 登记时 Linux **3/3 success**，包括 `package`、`ubuntu-latest / Python 3.10 (M1-07 gate)` 和 `ubuntu-latest / Python 3.13 (baseline)`。`macos-latest / Python 3.13 (baseline)` 当时为 `in_progress`。

经典控制台未改动，**M2–M6 34/34** 不变。**A5 BLOCKED**、**A7** 真实云端触发至 `needs_human` E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**，独立 provider 账单对账 **DEFERRED**。

### 12.94 项目里程碑 CLI/API 工作流与 Next 里程碑、任务依赖分页（2026-12-25）

提交 `90b1aa6`（`feat: add project milestones CLI/API workflow and split Next milestones & dependencies pages`）已推送至 `origin/main`，前一提交为 §12.93 文档同步 `3ee5098`。

#### 一、任务归属与查询投影

- `teamcraft/milestones.py` 新增 `project.milestone.task_unassigned` 事件折叠、`current_task_milestone()` 和 `unassign_task()`。未归属时解绑、向同一里程碑重复执行 `assign_task()` 均不写新事件。任务已改派时，按旧里程碑解绑抛出 `ConflictError`。
- `teamcraft/query.py` 保留经典控制台和 `tests/test_milestones_console.py` 依赖的 `task_counts` 四键（`total`、`done`、`open`、`blocked`）。新增项目级 `summary`（`milestone_counts`、`task_breakdown`、`unassigned_count`、`unassigned_active_count`）及 `unassigned_tasks`。任务按确定顺序返回，同一事务内批量加载 `assignees`。
- `_task_breakdown()` 将 10 种 `TASK_STATUSES` 分为待处理（`pending`、`ready`）、进行中（`running`、`verifying`、`ready_to_merge`）、已完成（`done`）、需关注（`blocked`、`needs_human`、`failed`）和已取消（`cancelled`）。有效总数为 `effective_total = total - cancelled`，剩余数为 `remaining = effective_total - done`。

#### 二、Command API 与 CLI

- `teamcraft/api/command.py` 新增 `KIND_MILESTONE_UNASSIGN = "project.milestone.unassign"` 和 `CommandService.unassign_milestone_task()`。接口 `DELETE /api/v1/projects/{project_id}/milestones/{milestone_id}/tasks/{task_id}` 校验 Origin/CSRF 与 `Idempotency-Key`，覆盖 409、422、404 错误路径。
- 纯标准库 `teamctl.py` 的 `milestone-list` 严格只读打开数据库，支持 `--format json|table`、`--filter all|not-done|done|unassigned` 和 `--hide-cancelled`。`milestone-create`、`milestone-update`、`milestone-assign`、`milestone-unassign`、`task-ready` 在项目 Leader Lease 下按幂等键执行写事务。
- `create-task`（别名 `task-create`）通过 `--milestone-id` 原子写入任务、依赖和归属。普通 `launch --milestone` 在 reserve 事务中完成校验和绑定，先于 `split_for_member`，与 `--scheduled-task-id` 互斥。[操作指南](milestones.md)列出 CTO 规划模板、CEO 落库与委派流程、CLI 示例和状态统计口径。

#### 三、Next 运行台

`teamcraft/api/web/next/` 下的 `index.html`、`app.js` 和 `style.css` 将侧栏入口拆为两页。

- **里程碑（`milestones`）** 顶部展示项目汇总，支持阶段与任务筛选及 `hideCancelled` 开关。`section.stage` 卡片展示五组计数和 `done / effective_total` 进度，可展开 `<details>` 查看并解绑任务。未归属任务单列。编辑弹窗支持标题、多行描述、状态和排序位置，分配任务弹窗同步增强。
- **任务依赖（`dependencies`）** 提供依赖汇总条，用 `createElementNS` 绘制内联 SVG 分层 DAG，点击节点打开 `taskDetails`。全部任务与依赖表支持搜索、隐藏已取消任务及 `all / notDone / done / depBlocked / unassigned` 筛选。
- **概览** 保留原有四张 KPI 卡，在 `.metrics` 下方增加紧凑的项目里程碑进度条。

#### 四、独立核验与范围

独立只读 scout `tester_milestones`（OpenCode `razer/qwen4-35b-a3b`）核验结论为 **PASS**。三组 unittest 共 **364 项通过**，0 失败、0 错误、0 跳过、0 `ResourceWarning`。

| 核验范围 | 结果 |
| --- | --- |
| `test_milestones_console`、`test_milestones_projection`、`test_api_milestones`、`test_teamctl_milestones`、`test_vendored_core_manifest`、`test_teamctl`、`test_member_lifecycle_close` | 151/151 OK |
| bundled core 严格模式 Skill（`TEAMCRAFT_STRICT_CORE=1`） | 153/153 OK |
| Web 与真实无头 Chrome E2E（`test_web_next_phase1` 至 `test_web_next_phase3`、`test_console_parallel`、`test_web_next_milestones`、`test_web_m306`） | 60/60 OK，另通过 `node --check app.js` |
| 临时目录离线安装 `scripts/install.sh` | 121 个文件，bundled core 与 `.manifest.json` 44/44 一致。未初始化时 `milestone-list` 拒绝执行（`rc=1`） |
| 递归 symtable/AST F821 检查 | 4 个修改的 Python 实现文件，0 未定义名称 |
| 隔离临时项目实机 CLI 冒烟 | 12/12 步通过 |

`CEO_PROTOCOL.md`（SHA-256 前缀 `256baa3f`）、`protocol.manifest.json`、`.agents/skills/teamcraft-ceo/SKILL.md`、`.agents/skills/teamcraft/SKILL.md`、经典控制台及 `tests/test_milestones_console.py` 均未修改。M2–M6 **34/34** 与既有未闭环项不变，本节不新增 GitHub Actions 结论。

### 12.95 直接工作区受控结项、Next 成员状态与拓扑脉冲修复（2026-12-25）

#### 一、Next 控制台与 CI

`9370eae` 包含五项界面调整。

1. `formatUsdAmount` 将 USD 金额四舍五入至两位小数，例如 `$30.2159` 显示为 `$30.22`。模型单价与底层 microunits 不变。
2. 侧栏对调「用量与成本」与「事件与通知」。
3. 实时拓扑仅在首页「总览」展示，「成员」页保留明细表与关系面板。
4. Next 移除「经典控制台」跳转入口，经典控制台源码不变。
5. 配置中心「成员与模型配置」仅展示和配置 `ceo/cto/dev/design/test/doc` 六个默认角色，过滤带下划线后缀的具体成员，并移除第二个页签的重复角色表。

同一提交修复 `test_teamctl_milestones.py` 的 `sys.modules` 预注册、`app.js` 静态 `t()` 调用和 `taskDetails` 的 `needs_human` 对账行。

`66f9847`、`527df03` 收窄 `teamcraft/api/web/next/style.css` 中 `@media (prefers-reduced-motion: reduce)` 下对 `*` 禁用动画的规则，恢复 macOS Reduce Motion 下工作与告警状态的 `.topo-pulse-ring` 脉冲。另为 `tests/test_teamctl_milestones.py` 补齐 `HERDR_SOCKET_PATH` mock，使测试可在未配置 Herdr 的 CI 环境运行。

#### 二、直接工作区结项与成员状态（`1e24ef3`）

`teamcraft/direct_acceptance.py` 仅依赖 Python 标准库，无需数据库 schema 迁移。该路径适用于 `workspace_mode=project_root` 的 `ship` 与 `scout` 任务，与 M4 worktree/PR/merge 通道严格互斥。

| 命令 | 职责与约束 |
|---|---|
| `teamctl direct-status` | 只读预检结项条件 |
| `teamctl worker-report-submit` | 提交 WorkerReport，复核与验收另行执行 |
| `teamctl direct-review` | 独立复核，禁止自验，绑定 Git commit 并校验报告来源（`recorded`、`historical`、`reverified`） |
| `teamctl direct-accept` | 在租约保护下通过幂等 CAS 将任务从 `verifying` 推进到 `done` |

同步 45 个离线核心文件至 `.agents/skills/teamcraft/scripts/core/teamcraft/`，更新确定性清单 `.manifest.json`。

`teamcraft/query.py` 的 `project_roster` 批量补充 `task_cancel_context`，未引入 N+1 查询。Next「成员」页扩为九列，独立的「成员状态」列显示生命周期阶段（lifecycle phase）。任务列保留真实终态，按 `historical_archive`、`abandoned` 分别显示弱化的「历史归档」「放弃执行」副标签，`None` 时不加标签。

#### 三、独立核验与项目库实测

| 范围 | 验证结果 |
|---|---|
| `9370eae` · `tester_ui_polish` | PASS 124/124，另通过 15 条真实 Chrome E2E |
| `66f9847`、`527df03` · `tester_ci_pulse` | PASS 76/76。GitHub Actions run `51756452058` **4/4 全绿**（`package`、`ubuntu-latest 3.13`、`ubuntu-latest 3.10`、`macos-latest 3.13`） |
| `1e24ef3` · `tester_direct_done` | PASS **648/648**（Core/M2/M4/CLI 353、STRICT_CORE 153、Web/E2E 142），0 跳过、0 `ResourceWarning`。`test_vendored_core_manifest.py` 8/8 通过 |

本项目已将 5 个里程碑（pos 10/20/30/40/50）及待办依赖写入 `.teamcraft/teamcraft.db`。经 `direct-review` 与 `direct-accept`，19 个已验收任务转为 `done`。其中里程碑 30「项目里程碑工作流与控制台打磨（§12.94）」达到 **14/14（100%）**，里程碑 40 有 5 项 `done`。另有 55 条历史取消记录，47 条标注「历史归档」，8 条标注「放弃执行」，均保留取消终态。

### 12.96 Next 详情抽屉漂移回归修复、Wake 自回声抑制与本机任务结项（2026-12-25）

#### 一、详情抽屉交互与 CI 漂移回归修复（`c176279` → `2dea4e7`）

- `c176279` 为 Next 详情抽屉（`<dialog id="detail" class="drawer">`）新增遮罩点击外部关闭（含从抽屉内拖选到外部不误关的 `pointerdown` 守卫）、统一 `closeModal()` 及开关动画，但重新在 `@keyframes drawer-in`（`translateX(100%)`）与 `@keyframes drawer-in-reduced`（`translateX(28px)`）引入水平位移，覆盖了 `854eaea` 确立的防点击目标漂移不变量。
- 上述回归导致 GitHub Actions run `51773221281`（`c176279`）与 `51777037708`（`6669b27`）上 5 项 Chrome E2E（`test_web_a7_reconcile_e2e`、`test_web_next_drawer`、`test_web_next_member_lifecycle`、`test_web_next_milestones`、`test_web_next_phase3`）因抽屉打开瞬间点击 `#close` 或提交按钮发生水平漂移落空而触发 15s 超时（页面 0 JS 异常）。
- `2dea4e7`（由 `dev_drawer_fix_astra`，Codex `gpt-6.3-astra` `medium` 实现）将 `drawer-in`（160ms）与 `drawer-in-reduced`（120ms）恢复为零位移纯渐入，保留 `drawer-out` 滑出（关闭态 `pointer-events: none`）、`drawer-out-reduced` 纯渐出与遮罩渐入渐出动画；`index.html` 缓存版本升至 `style.css?v=20261225d`；`tests/test_web_next_drawer.py` 新增禁止入场位移动画的防回归静态契约，并补充在 `prefers-reduced-motion: no-preference` 下打开抽屉后立即真实坐标点击 `#close` 的 E2E 断言。

#### 二、Wake 自回声抑制与 `teamctl wake-dismiss`（`6669b27`）

- `6669b27` 在 `teamcraft/wake.py` 实现 CEO 自回声 Wake 噪音抑制，并在 `teamctl.py` 新增经审计的 `wake-dismiss` 命令，附带 `tests/test_wake_noise_dismiss.py`（807 行回归测试）。

#### 三、独立只读验收、CI 与本机结项

- **独立只读验收**：`tester_drawer_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--standalone`，session `ses_d52d27c7fffeJPgfcc9iy84RKp`）判定 **PASS**（0 Critical、0 High、0 Medium）。7 个 Web/Next Chrome E2E 模块（`test_web_a7_reconcile_e2e`、`test_web_next_drawer`、`test_web_next_member_lifecycle`、`test_web_next_milestones`、`test_web_next_phase1`–`phase3`）共 **50/50 OK**（0 跳过、0 失败，33.0s）；独立 Chrome 159 A/B 实测确认旧版 `c176279` 入场期间 `#close` 水平漂移 **560.0px** 且点击落空，修复后 21 次采样漂移 **0.0px** 且点击稳定命中。CEO 独立复跑 5 个此前 CI 失败的 E2E 模块 **28/28 OK**（30.8s），`ruff check`、`node --check` 与 `git diff --check` 均通过。
- **CI（`2dea4e7`，run `51786878706`）**：Linux **3/3 success**（`package` 10s、`ubuntu-latest / Python 3.10 (M1-07 gate)` 6m44s、`ubuntu-latest / Python 3.13 (baseline)` 7m39s，此前 5 项失败的 Chrome E2E 全部转绿）；`macos-latest / Python 3.13` 首跑排队 15m2s 未启动被 runner 取消（0 步骤，非测试失败），已触发 `--failed` 重跑待确认。仅为测试级证据，不含真实 Harness 或真实云端 transport。
- **本机运行库同步与结项**：通过 `bash scripts/install.sh --force` 刷新离线核心副本（`teamctl status` 零陈旧警告）；通过 `teamctl milestone-create` / `milestone-assign` 补齐本机 9 个里程碑阶段；经 `direct-review` / `direct-accept` 将 3 条已交付可写 Dev 任务（`dev_d5c_astra` @ `ca45280`、`dev_sup_restart_astra` @ `383bca6`、`dev_drawer_fix_astra` @ `2dea4e7`）正式验收为 `done`，并将 3 条历史 `--read-only` 复核/测试任务关联为 `verifier_task_id` 后按 `historical_archive` 归档，本机 `verifying` 计数归零。

#### 四、范围与边界

- 经典控制台与协议固定文件未改动；**M2–M6 34/34** 统计不变；**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**、独立供应商账单对账 **DEFERRED** 均保持不变。

### 12.97 跨机里程碑规划声明式导出与幂等导入（`milestone-export` / `milestone-import`，2026-12-25）

#### 一、背景与架构设计（CTO v1）

- `.teamcraft/teamcraft.db` 为本地 Git 忽略运行库，跨设备切换或新机器初始化后项目里程碑为空或与另一台设备不一致。
- 独立只读 CTO `cto_ms_sync_astra`（Codex `gpt-6.3-astra` `medium`，`--read-only --delivery report_only`）提出零 Schema 迁移、零 `teamcraft/milestones.py` 及离线 bundled core 改动的声明式同步方案：
  - **严格格式（`schema_version: 1`）**：顶层严格仅含 `{"schema_version", "milestones"}`，每项严格仅含 `{"title", "description", "status", "position"}`，UTF-8（无 BOM）、LF、单尾换行、按 `(position, title)` 确定性排序，输出 `plan_sha256`；不携带本机 UUID、任务、任务状态或归属。
  - **匹配与合并**：NFC 精确大小写 `title` 匹配；文件内重复、本地规范化重复或非 NFC 碰撞整批 fail-closed（`DUPLICATE_TITLE` / `AMBIGUOUS_TITLE`）；改名按新增阶段处理并保留旧阶段；默认仅合并 `description` 与 `position` 而**保留本地 `status`**，显式 `--sync-status` 才覆盖阶段状态且绝不改动任务状态或归属；绝不删除本地独有阶段或解绑任务；空数组为合法空操作。
  - **路径与内容安全**：`--file` 仅接受项目根下已存在目录中的显式相对 `.json` 路径，拒绝绝对路径、穿越、NUL 及大小写不敏感的 `.teamcraft`/`.herdr-team`/`.git` 组件；基于 `dir_fd` / `O_NOFOLLOW` / `O_DIRECTORY` / `fstat` 拒绝符号链接、目录、硬链接（`st_nlink > 1`）、FIFO/设备/socket；1 MiB 上限；导入与导出两端均拦截凭据/私钥/带认证 URL/绝对路径/运行态字段且 stderr 仅返回固定错误码与位置、不回显原文；导出默认拒绝覆盖（`FILE_EXISTS`），`--force` 同目录独占临时文件 `fsync` 后原子替换，失败零残留。
  - **严格只读与单事务幂等**：`milestone-export` 与 `milestone-import --dry-run` 严格只读（不建库、不取租约、不碰 Herdr、不在 `.teamcraft/` 产生 `-wal`/`-shm` 辅助文件；未初始化机器 `--dry-run` 零建库预览全新增）；正式导入在 `acquire_lease("milestone-import", 60)` 下经单 `storage.transaction` 执行 `project.milestone.import` 命令（payload 绑定 `project_id`、`schema_version`、`plan_sha256`、`sync_status`），同键重放返回 `replayed=true` 且零新增阶段事件，内容/策略/项目变化报 `IDEMPOTENCY_CONFLICT`，非 `confirmed` 报 `COMMAND_NOT_CONFIRMED`，故障整批回滚。

#### 二、实现与 CEO 复核加固

- `dev_ms_sync_astra`（Codex `gpt-6.3-astra` `medium`）实现 `.agents/skills/teamcraft/scripts/teamctl.py`（`milestone-export`、`milestone-import`）、`doc/milestones.md` 同步操作章节及 `tests/test_milestone_sync.py` 全部 18 项验收矩阵（**T01–T18**）。
- CEO 集成复核拦截并修复 Python 3.10 兼容性与长周期 WAL 边界：将只读快照由 Python 3.11+ 专用的 `sqlite3.Connection.deserialize()` 及手写 WAL 解析替换为私有 `TemporaryDirectory`（`0700`）隔离快照并由原生 SQLite 引擎执行 WAL 恢复与 `PRAGMA query_only=ON`，既确保 `.teamcraft/` 零写入（仅 `O_RDONLY | O_NOFOLLOW | O_NONBLOCK` 读且前后比对 inode/size/mtime 身份），又全面兼容 Python 3.10+ 且正确处理 `PRAGMA wal_checkpoint(PASSIVE)` 后残留旧 salt 尾帧，同时在 T11 补齐该回归断言。

#### 三、独立只读验收与 CI 基线确认

- **独立只读 Tester 验收**：`tester_ms_sync_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--standalone`，`--read-only --delivery report_only`，session `ses_d527d63a0ffes2EtkgAzpKz3ew`）判定 **PASS**（0 Critical、0 High、0 Medium；4 项 Low/信息观察）：
  - `tests.test_milestone_sync` + `tests.test_teamctl_milestones`：**25/25 OK**；
  - 回归套件（`test_milestones_projection`、`test_api_milestones`、`test_milestones_console`、`test_teamctl`，清除父 OpenCode 环境变量后）：**124/124 OK**；
  - `TEAMCRAFT_STRICT_CORE=1` Skill 契约套件（`.agents/skills/teamcraft/tests`）：**153/153 OK**；
  - 本机真实 **CPython 3.10.22** 复跑 T01–T18：**18/18 OK**（含 T11 活动 WAL/旧 salt 尾帧与 T18 离线 bundled core `-I`）及 `ast` `feature_version=(3,10)` 核验；
  - 额外独立探针：双隔离项目真实子进程 CLI 端到端 **59/59** 通过、活动 WAL 导出零写入通过、导出端非 NFC 标题 `AMBIGUOUS_TITLE` fail-closed 通过；`ruff check`（0.16.4）与 `git diff --check` 均通过。
- **CEO 独立复核**：6 个里程碑/CLI 模块（`test_milestone_sync`、`test_teamctl_milestones`、`test_milestones_projection`、`test_api_milestones`、`test_milestones_console`、`test_teamctl`）**149/149 OK**（20.005s），`TEAMCRAFT_STRICT_CORE=1` Skill 套件 **153/153 OK**（32.093s），`ruff check` 与 `git diff --check` 均通过。
- **前序 CI 基线补记**：§12.96 文档提交 `6c2b56a`（含 `2dea4e7` 抽屉修复）的 GitHub Actions run `51790680894` 已 **4/4 `success`**（`package`、`ubuntu-latest 3.10`、`ubuntu-latest 3.13`、`macos-latest 3.13` 全部通过）。本轮 `milestone-export`/`milestone-import` 提交推送后将触发新一轮 CI。

#### 四、范围与边界

- 零数据库 Schema 迁移（仍为 v17），4 个协议固定文件、经典控制台与 `teamcraft/` 核心包均未修改；**M2–M6 34/34** 统计不变；**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**、独立供应商账单对账 **DEFERRED** 均保持不变。

### 12.98 总览页拓扑隐藏祖先穿透连线与 Next 里程碑导入/导出界面（2026-12-26）

#### 一、前序 CI 基线补记

- §12.97 提交 `201a13f`（跨机里程碑规划 CLI 导出与幂等导入）的 GitHub Actions run `51798929766` 已 **4/4 `success`**（`package`、`ubuntu-latest / Python 3.10 (M1-07 gate)`、`ubuntu-latest / Python 3.13 (baseline)`、`macos-latest / Python 3.13 (baseline)` 全部通过）。

#### 二、交付范围与核心改动

1. **总览页拓扑隐藏祖先穿透连线（`teamcraft/api/web/next/topology.js`、`topology.css`）**：
   - 在 `computeLayout()` 中基于全量 `allMembers` 建立 `allByPane` 映射（优先保留可见成员）；当默认「仅活跃」（`activeOnly: true`）模式隐藏已完成或已释放的中间成员（例如 `ceo → dev (completed) → tester (active)`）时，沿 `from_pane_id` 带环路防护向上追溯至最近可见祖先并绘制有向穿透边（`data-bridged="true"`、`.topo-edge-spawn-bridged`、`marker-end="url(#topo-arrow-spawn)"`），支持多跳穿透且同边共存时直接边优先。
   - 切换「包含历史」（`activeOnly: false`）后中间成员恢复可见，自动恢复直接边 `ceo → dev → tester` 且不产生多余捷径；深浅双主题样式清晰可见。
2. **里程碑规划导出/导入 API 与纯标准库引擎（`teamcraft/milestone_sync.py`、`teamcraft/query.py`、`teamcraft/api/query.py`、`teamcraft/api/command.py`）**：
   - 抽取纯标准库核心模块 `teamcraft/milestone_sync.py`（兼容 Python 3.10+、零 Schema 迁移、与 `teamctl.py` 的 `schema_version: 1` 契约完全一致），并经 `bash scripts/install.sh --force` 同步至离线 bundled core 与 `.manifest.json`。
   - `GET /api/v1/projects/{project_id}/milestones/export`：严格只读（只读控制台与读写控制台均可用），返回 `plan_sha256`、`count`、`plan` 与逐字节确定性 `canonical_json`；敏感内容、重复标题、非 NFC 标题报 422 且绝不回显原文，超 1 MiB 报 413。
   - `POST /api/v1/projects/{project_id}/milestones/import/preview` 与 `POST /api/v1/projects/{project_id}/milestones/import`：仅在读写模式下挂载（只读模式拒绝暴露）；预览接口经只读连接零写入返回变更统计与逐项字段差异；正式导入受 Bearer + Origin + CSRF + `Idempotency-Key` 保护，在项目 Leader 租约下单事务执行 `project.milestone.import` 命令，同键重放返回 `replayed=true` 与 `X-Idempotent-Replay: true`（零新增阶段事件），同键改内容或改 `sync_status` 返回 409 `IDEMPOTENCY_CONFLICT`。
3. **Next「里程碑」页导入/导出界面（`teamcraft/api/web/next/app.js`、`style.css`、`index.html`）**：
   - 在项目里程碑总览卡片头部新增「导出规划」（下载规范 `milestones-plan.json` 并提示导出数量）与「导入规划」按钮；导入弹窗支持文件选择（≤ 1 MiB）或直接粘贴 JSON、可选「同步阶段状态（覆盖本地 status）」复选框（默认不勾选）、强制「预览变更 → 确认导入」两步流程（编辑内容或切换同步开关立即清空预览并重新禁用确认按钮），错误内联脱敏展示；`zh`/`en` 双语字典 537/537 100% 对称，零 `innerHTML` 等危险 DOM sink；静态资源缓存版本升至 `?v=20261225e`。
   - 同步更新 `tests/test_web_next_drawer.py` 第 59–60 行缓存版本静态断言为通用版本格式校验，避免后续缓存升级引发误报。

#### 三、独立只读验收与 CEO 复核

- **实现**：`dev_topo_ms_ui_neon`（`agy` `gemini-4-neon-medium`）完成全部 9 个生产实现文件；CEO 集成补齐 `tests/test_api_milestone_sync.py` 与 `tests/test_web_next_milestone_sync_and_topology.py` 并同步离线 core。
- **独立只读 Tester 验收**：`tester_topo_ms_ui_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout --read-only --delivery report_only --standalone`，session `ses_d4fd3c928ffeK0vybLe7VfPnvM`）给出 **CONDITIONAL PASS**（0 Critical、0 Medium、1 High 回归 **H-1**：`tests/test_web_next_drawer.py:59-60` 仍硬编码旧版本 `?v=20261225d` / `?v=20261225b`）：
  - 独立 Node 拓扑穿透探针 **9/9** 通过、独立 API 安全探针 **25/25** 通过、`zh`/`en` 字典 **537/537** 对称、strict-core Skill 契约 **153/153 OK**、主回归 61/62（唯一失败为 H-1）。
- **H-1 修复后 CEO 全量复核**：
  - `node --check`（`topology.js`、`app.js`）：PASS；
  - `ruff check`（全部 7 个变更 Python 文件）：All checks passed；`git diff --check`：PASS；
  - 9 模块（`test_api_milestone_sync`、`test_web_next_milestone_sync_and_topology`、`test_api_milestones`、`test_web_next_milestones`、`test_web_next_phase2`、`test_web_next_phase3`、`test_web_next_drawer`、`test_web_next_member_lifecycle`、`test_milestone_sync`）：**62/62 OK**（30.416s，0 失败、0 跳过，含真实无头 Chrome E2E）；
  - `TEAMCRAFT_STRICT_CORE=1` Skill 契约套件：**153/153 OK**（31.393s，0 失败、0 跳过）。

#### 四、范围与边界

- 零数据库 Schema 迁移（仍为 v17），4 个协议固定文件与经典控制台未修改；**M2–M6 34/34** 统计不变；**A5 BLOCKED**、**A7** 真实云端触发至人工接管 E2E **PENDING**、**M5-06** 真实本地 2-bit 对照 **DEFERRED**、**GAP-7 OPEN**、独立供应商账单对账 **DEFERRED** 均保持不变；GitHub Actions run `51885235289` @ `a1f7aee` 已 **4/4 `success`**。

### 12.99 `[OPS-1]` CLI `teamctl` 复用共享核心 `teamcraft/milestone_sync.py`（2026-12-26）

#### 一、交付范围与核心改动

- **单源重构（`.agents/skills/teamcraft/scripts/teamctl.py`）**：由 `dev_ops1_neon`（`agy` `gemini-4-neon-medium`）通过可选 `try/except ImportError` 安全导入 `teamcraft.milestone_sync`（`_milestone_sync`）并新增 `_require_milestone_sync()`（陈旧预 §12.98 bundled core 下 fail-closed 返回 `RUNTIME_REFUSED` 脱敏 JSON），净删减 384 行重复代码（移除重复的 JSON 深度/重复键/代理字符检查、敏感内容正则、schema v1 校验、规范 JSON 序列化、NFC 索引、diff 计算与单事务导入循环及不再使用的 `unicodedata` 导入），统一委托至纯标准库共享模块 `teamcraft/milestone_sync.py`。
- 保留 CLI 专属的本地文件系统安全路径检查（`dir_fd`/`O_NOFOLLOW`/`fstat`/`st_nlink==1`/原子发布）与私有临时只读 SQLite 快照逻辑；`_map_milestone_sync_exception` 同时识别核心与 CLI `MilestoneSyncError` 并维持脱敏 stderr JSON 契约。
- **契约测试（`tests/test_milestone_sync.py`）**：在保留全部 T01–T18 基础上新增 2 项测试，验证（1）CLI 与共享核心导出字节及 `plan_sha256` 逐字节一致且跨通道共享 `project.milestone.import` 幂等键与冲突语义；（2）陈旧 bundled core（`_milestone_sync=None`）在导出与预览路径均 fail-closed 返回 `RUNTIME_REFUSED` 且零写入。

#### 二、独立只读验收与 CEO 复核

- **独立只读 Tester 验收**：`tester_ops1_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout --read-only --delivery report_only --standalone`，session `ses_d4f7b499cffe1x6ZQBiE4PYaKh`）判定 **PASS**（0 Critical、0 High、0 Medium；3 项 Low/信息观察）：
  - `ruff check`（0.16.4）与 `git diff --check` 全绿；
  - 4 模块（`test_milestone_sync` 20 + `test_teamctl_milestones` 7 + `test_api_milestone_sync` 5 + `test_teamctl` 115，清除父 OpenCode 环境变量后）：**147/147 OK**（0 跳过）；
  - `TEAMCRAFT_STRICT_CORE=1` Skill 契约套件：**153/153 OK**（0 跳过）；
  - 本机真实 **CPython 3.10.22** 复跑 `tests.test_milestone_sync`：**20/20 OK**；
  - 隔离探针验证敏感文本/非法 JSON 脱敏无回显，以及真实预 §12.98 陈旧 bundle 在导出/预览/正式导入路径均返回 `RUNTIME_REFUSED` 且零写入。
- **CEO 独立复核**：`ruff check` 与 `git diff --check` 通过；4 模块 **147/147 OK**（21.787s），`TEAMCRAFT_STRICT_CORE=1` Skill 契约套件 **153/153 OK**（33.776s）。

#### 三、范围与边界

- 零数据库 Schema 迁移（仍为 v17），4 个协议固定文件、经典控制台与 `teamcraft/` 核心包均未修改；**M2–M6 34/34** 与 §3 既定未闭环边界均保持不变；推送后将触发新一轮 GitHub Actions CI。

### 12.100 `[OPS-2]` 与 `[UI-1]` 并行交付：导入流式 1 MiB 前置拦截、成员关系面板穿透与表格字号调优（2026-12-26）

#### 一、前序提交与 CI 说明

- `962f866`（§12.99 `[OPS-1]`）CI run `51896130741` 中 Linux 3/3（`package`、`ubuntu-latest 3.10`、`ubuntu-latest 3.13`）均为 `success`，`macos-latest` 因 `f508650` 推送触发 `cancel-in-progress` 取消，0 测试失败。
- `f508650` 调大 Next 控制台所有页面表格文字、表头、表格内代码/胶囊/依赖徽标及副文案字号（`style.css` + `index.html?v=20261226a`，本地 7 模块 49/49 OK）；CI run `51901407565` 中 Linux 3/3 均为 `success`，`macos-latest` 出现 1 项与样式无关的既有子进程竞态失败（`test_verification_bounded_drain.py:223`，2745/2746）。

#### 二、并行交付范围（互斥文件归属，零冲突）

1. **`[OPS-2]` Web API 里程碑导入流式 1 MiB 请求体积前置拦截（由 `dev_ops2_neon`，`agy` `gemini-4-neon-medium` 实现）**：
   - `teamcraft/api/command.py`：新增 `_MAX_MILESTONE_IMPORT_BODY_BYTES = 2_200_000`（保证合法 1 MiB `raw_json` 经外层 JSON 转义封装永不误杀，同时解码后仍由 `milestone_sync.parse_milestone_plan_text` 严格执行精确 `1_048_576` 字节上限）与异步流式有界读取 `_read_bounded_milestone_import_request(request)`：`Content-Length` 超限在不读取任何分块前立即返回 `413 PAYLOAD_TOO_LARGE`（`details.sync_code="FILE_TOO_LARGE"`）；无 `Content-Length` 或 chunked 传输在累计字节超限时立即中断 `request.stream()`，绝不将超大体全量缓冲进内存；外层非法 UTF-8 / 非法 JSON / 非对象 / 未知字段统一返回脱敏 `422 VALIDATION_FAILED`（零敏感串回显）。同步收口 §12.98 L-1：`CommandService._write`/`_read`/`_read_only` 统一采用 `is_file()` 校验，且 `_read_only` 使用 `resolve().as_uri() + "?mode=ro"`。
   - `tests/test_api_milestone_sync.py`：新增 4 组测试，覆盖 `Content-Length` 零分块前置拦截、24×256 KiB 无 `Content-Length` 异步流第 9 块截断不耗尽流、近 1 MiB 含转义合法 `raw_json` 正常通过及外层非法/未知字段脱敏 422。
2. **`[UI-1]` 成员关系面板隐藏祖先穿透与总览拓扑穿透图例（由 `dev_ui1_neon`，`agy` `gemini-4-neon-medium` 实现）**：
   - `teamcraft/api/web/next/relationships.js` & `relationships.css`：对齐 `topology.js` 终态口径（`TERMINAL_PHASES = {"completed", "released"}`），抽取 `resolveLineage(members, focus)`，在保留直接 `from_pane_id` 边的基础上，支持非终态成员跨越 1 跳/多跳终态中间祖先（带环路防护与去重）追溯并渲染 `data-bridged="true"` 穿透关系行（`.relation-direction-bridged` 虚线徽标，evidence 展示经过的中间成员）；聚焦终态中间成员时仍只展示直接父子边。
   - `teamcraft/api/web/next/topology.js` & `topology.css`：在总览拓扑图例中紧随「创建谱系」补充「穿透谱系」（`.swatch-spawn-bridged`，深浅双主题虚线样式）。
   - `teamcraft/api/web/next/app.js` & `index.html`：`I18N.zh` / `I18N.en` 对称新增 `relations.bridgedPane` 与 `topo.legend.spawnBridged`（总计 **539/539** 对称，零中文泄漏、零 `t` 遮蔽、零危险 DOM sink），静态资源缓存版本升至 `?v=20261226b`。
   - `tests/test_web_next_milestone_sync_and_topology.py`：新增 `relationships.js` 静态契约、Node 单元测试（1 跳/多跳穿透、终态聚焦、去重、环路安全）及真实无头 Chrome E2E（总览 `.swatch-spawn-bridged` 图例 + 成员页切换 `ceo` / `tester_live` / `dev_done` 校验穿透与直接关系行）。

#### 三、独立只读联合验收与 CEO 复核

- **独立只读 Tester 验收**：`tester_ops2_ui1_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout --read-only --delivery report_only --standalone`，session `ses_d4ef61734ffeBlywX7z2MXkjFf`）判定 **PASS**（0 Critical、0 High、0 Medium；4 项非阻断 Low/信息观察）：
  - `node --check`（`relationships.js`、`topology.js`、`app.js`）：PASS；
  - `ruff check`（`command.py`、`test_api_milestone_sync.py`、`test_web_next_milestone_sync_and_topology.py`）：All checks passed；
  - 9 模块（`test_api_milestone_sync`、`test_api_milestones`、`test_web_next_milestone_sync_and_topology`、`test_web_next_phase1`–`phase3`、`test_web_next_milestones`、`test_web_next_member_lifecycle`、`test_web_next_drawer`）：**61/61 OK**（30.6s，0 跳过，全部真实 Chrome E2E 实跑通过）；`git diff --check` clean；双语 539/539 对称、Classic 零改动。
- **CEO 独立复核**：9 模块复跑 **61/61 OK**（29.377s），`node --check`、`ruff check` 与 `git diff --check` 全绿。

#### 四、范围与边界

- 零数据库 Schema 迁移（仍为 v17），4 个协议固定文件与经典控制台未修改；**M2–M6 34/34** 与 §3 既定未闭环边界保持不变；本轮提交推送后将触发新一轮 GitHub Actions CI。

### 12.101 `[UI-2]` 任务依赖页界面内新建任务与前置依赖管理（2026-12-26）

#### 一、前序 CI 确认

- `32e95b1`（§12.100 `[OPS-2]` + `[UI-1]`）GitHub Actions run `51910625903` **4/4 全部 `success`**（`package`、`ubuntu-latest 3.10`、`ubuntu-latest 3.13`、`macos-latest 3.13`）。

#### 二、实现范围（零后端改动，严格限于 4 个文件）

由 `dev_ui2_neon`（`agy` `gemini-4-neon-medium`）复用既有后端契约（`POST /api/v1/tasks`、`POST /api/v1/projects/{project_id}/milestones/{stage_id}/tasks`、`GET /api/v1/tasks/{task_id}`、`POST /api/v1/tasks/{task_id}/dependencies`、`DELETE /api/v1/tasks/{task_id}/dependencies/{depends_on_id}?expected_version={v}`）完成：

- `teamcraft/api/web/next/app.js`：
  - `api()` 透传 `problem.details` 至 `err.details`，新增 `deleteApi(path, key)` 携带 `X-CSRF-Token` 与唯一 `Idempotency-Key`。
  - 「任务依赖」页卡片右上角新增「新建任务」按钮（`[data-action="dep-new-task"]`），任务依赖表右侧新增「操作」列「管理依赖」按钮（`[data-action="dep-manage"]`），并在 `taskDetails(task)` 抽屉（非终态任务）同步提供「管理依赖」入口（与 `needs_human` 的 `reconcileForm` 兼容共存）。
  - 新增 `openCreateTaskModal()`：安全 DOM 表单（标题必填、描述、类型 `ship`/`scout`、风险 `normal`/`high`/`critical`、整数优先级默认 `50`、可选归属里程碑、非 `cancelled` 前置任务多选列表）、内联 `role="alert"` 报错、按 `JSON.stringify(payload)` 稳定复用 `Idempotency-Key` 防重提交；创建成功但里程碑绑定失败时走局部失败提示并刷新，防止重复建任务。
  - 新增 `openManageDependenciesModal(task)`：打开即调用 `GET /api/v1/tasks/{task_id}` 拉取实时 `version`/`status`/`depends_on`，严格对齐后端 `DEPENDENCY_EDITABLE_STATUSES`（`pending`/`ready`/`blocked`）与终态只读提示；支持携带实时 `expected_version` 与唯一 `Idempotency-Key` 增删前置依赖；409 `DEPENDENCY_CYCLE` 内联报错不关闭弹窗，409 `VERSION_CONFLICT` 内联提示并自动重拉最新状态；变更后立即 `refresh()` 联动更新表格与 SVG DAG。
  - `I18N.zh` / `I18N.en` 新增 41 组键 **634/634 完全对称**（占位符一致，英文区与运行时零中文、零 `t` 遮蔽、零动态拼接、零危险 DOM sink）。
- `teamcraft/api/web/next/style.css`：新增 `.task-detail-actions`、`.task-create-form`、`.task-create-grid`、`.dep-picker-list`、`.form-inline-error`、`.dep-manage-modal`、`.dep-manage-list`、`.dep-manage-row`、`.dep-manage-add` 等兼容深浅双主题的紧凑样式。
- `teamcraft/api/web/next/index.html`：将变更资产 `style.css` 与 `app.js` 缓存版本升至 `?v=20261226c`。
- `tests/test_web_next_task_dependencies_ui.py`（新建）：覆盖静态契约（零危险 sink、零外部 URL、正则缓存版本校验、双语 634/634 对称、关键选择器与 `node --check`）及真实无头 Chrome E2E（新建任务+前置依赖+里程碑绑定、添加前置依赖与 SVG 边联动、409 环路冲突内联报错、移除前置依赖与 SQLite 状态校验）。

#### 三、独立只读验收与 CEO 复核

- **独立只读 Tester 验收**：`tester_ui2_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout --read-only --delivery report_only --standalone`，session `ses_d4ec1f2e9ffetjo3HuHyUvg13c`）判定 **PASS WITH LOW NOTES**（0 Critical、0 High、0 Medium；3 项非阻断 Low 备注）：
  - `node --check`、`ruff check`、`git diff --check` 全绿；vm 沙箱实测 I18N **634/634** 对称；
  - 7 个必检 Next 模块 **44/44 OK** + 附加 `test_web_next_phase1`（12/12）与 `test_web_a7_reconcile_form`（14/14），合计 **70/70 OK**（0 跳过、全部真实无头 Chrome E2E 实跑通过）。
  - CEO 随手收口其 Low #1：将 `test_index_html_cache_versions` 改为正则断言 `r'href="style\.css\?v=\d{8}[a-z]?"'` / `r'src="app\.js\?v=\d{8}[a-z]?"'`，避免未来升版脆弱耦合。
- **CEO 最终复核**：收口后复跑 `node --check`、`ruff check`、`git diff --check` 与 7 个 Next 测试模块 **44/44 OK**。

#### 四、范围与边界

- 零后端代码改动、零数据库 Schema 迁移（仍为 v17），4 个协议固定文件与经典控制台未修改；**M2–M6 34/34** 与 §3 既定未闭环边界保持不变；本轮提交推送后将触发新一轮 GitHub Actions CI，并解锁里程碑 80 最后一项待办 `[QA-1]`。

### 12.102 `[QA-1]` Milestone 80 收官全量独立回归验收、CI 全绿与里程碑 80 结项（2026-12-26）

#### 一、`8d1e935` CI 缺口修复与 `ecd98e3` 4/4 全绿

- `8d1e935`（§12.101 `[UI-2]`）在 GitHub Actions run `51916462078` 的 `tests/test_usage_view.py::test_next_i18n_dictionary_parity_english_no_chinese_and_all_views` 中暴露 1 处真实缺口：新建任务弹窗取消按钮引用的 `t("common.cancel")` 未在 `I18N.zh` / `I18N.en` 中登记（2756/2757 通过，仅此 1 处）。
- 提交 `ecd98e3` 补齐 `I18N.zh`/`I18N.en` 的 `"common.cancel"`（`"取消"` / `"Cancel"`），在 `tests/test_web_next_task_dependencies_ui.py` 增加 `used_keys - all_zh_keys == set()` 防回归悬挂键断言，并将 `index.html` 升至 `app.js?v=20261226d`（本地 `test_usage_view` + `test_web_next_task_dependencies_ui` 38/38 OK）。
- GitHub Actions run `51919826566` @ `ecd98e3` **4/4 全部 `success`**（`package` 15s、`ubuntu-latest / Python 3.10` 9m9s、`ubuntu-latest / Python 3.13` 6m24s、`macos-latest / Python 3.13` 16m47s）。

#### 二、`[QA-1]` Milestone 80 独立只读全量验收（`tester_qa1_qwen4`）

由独立只读测试成员 `tester_qa1_qwen4`（OpenCode 本地 `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout --read-only --delivery report_only --standalone`，session `ses_d4e81d101ffefWcOKboB3P5L1T`）覆盖 Milestone 80 全部交付物（§12.97–§12.101 及 `ecd98e3`），判定 **PASS WITH LOW NOTES**（0 Critical、0 High、0 Medium；3 项 Low 均属任务书措辞/环境工具差异，**交付物零缺陷**）：

- **仓库、静态与安全契约**：`git status -sb` 与 `git diff --check` 干净；`node --check` 覆盖 Next 全部 4 个 JS 文件（`app.js`/`config.js`/`relationships.js`/`topology.js`）4/4 通过；`ruff check` 覆盖 7 个关键 Python 文件 `All checks passed`；运行时 bundled 副本 `.agents/skills/teamcraft/scripts/core/teamcraft/milestone_sync.py` 与源 `teamcraft/milestone_sync.py` SHA-256（`1021cd16…020f3`）字节一致且吻合 `.manifest.json`；4 个 hash-pinned 协议/技能文件完好（里程碑区间 `6c2b56a..HEAD` 0 改动）；Classic 控制台 0 diff；`SCHEMA_VERSION = 17`；`I18N.zh` / `I18N.en` 全量对称且 `used_keys - all_zh_keys == set()` 零悬挂键。
- **全量测试矩阵（合计 451 通过 / 0 失败 / 0 跳过）**：
  - 里程碑与同步链路（`test_milestone_sync`、`test_api_milestone_sync`、`test_api_milestones`、`test_milestones_console`、`test_milestones_projection`、`test_install`）：**61/61 OK**；
  - Next 控制台 Phase 1–3：**31/31 OK**；
  - Next 真实无头 Chrome E2E（`drawer`、`member_lifecycle`、`milestones`）：**14/14 OK**；
  - Next 真实无头 Chrome E2E 与契约（`milestone_sync_and_topology`、`task_dependencies_ui`、`usage_view`、`a7_reconcile_form`）：**57/57 OK**；
  - `test_teamctl`（净化 `OPENCODE_CONFIG*` 环境）：**115/115 OK**；
  - `TEAMCRAFT_STRICT_CORE=1` Skill 契约套件：**153/153 OK**；
  - 本机真实 **CPython 3.10.22** `test_milestone_sync`：**20/20 OK**。
- **运行中控制台只读探针（`127.0.0.1:8765`，PID `98665`）**：`GET /static/next/index.html` 与 `GET /static/next/app.js?v=20261226d` 均返回 HTTP 200、`Cache-Control: no-store`，返回体 SHA-256 与工作树字节一致，`common.cancel`、`openCreateTaskModal`、`openManageDependenciesModal`、`expected_version` 均在线生效。

#### 三、Milestone 80 结项与边界声明

- `tester_qa1_qwen4`（`b74ade01`）已通过审计结项转为 `done`；`[GATE-6]`（`8841c803`）上游已重连至 `b74ade01`，原 `[QA-1]` 占位任务（`0cb2c8c0`）归档；Milestone 80（`Web Console Next & Ops Hardening`，`299930b6`）正式标记为 **`completed`**。
- **范围与边界不变**：零数据库 Schema 迁移（仍为 v17），4 个协议固定文件与经典控制台未修改；**M2–M6 34/34** 与 §3 既定外部未闭环项（Milestone 90：`[GATE-1]`–`[GATE-6]`）全部保持不变。
