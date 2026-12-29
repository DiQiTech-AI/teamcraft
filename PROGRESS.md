# 团匠 TeamCraft 实施记录

> 让 AI 各司其职，协作交付。

更新日期：2026-12-29

本文件是项目当前状态快照（M6 及之后），只转述仓库已登记事实，不产生新的验收结论。逐项证据与历史见 [CHANGELOG.md](CHANGELOG.md)、[doc/TEAMCRAFT_2_0_M0_REVIEW.md](doc/TEAMCRAFT_2_0_M0_REVIEW.md)（§12.x 登记）与 [doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md](doc/TEAMCRAFT_2_0_ACCEPTANCE_SUMMARY.md)；使用方式见 [README.zh-CN.md](README.zh-CN.md) / [README.md](README.md)。

## 当前状态

- **版本**：`0.3.0`（2026-12-29，GitHub Release `v0.3.0`，尚未上传公共包索引）；此前正式版本 `0.2.0`（2026-11-30）与 `0.2.1`（2026-12-06）。发布流程见 [doc/RELEASING.md](doc/RELEASING.md)。
- **里程碑**：M2–M6 共 34 项全部登记「验收通过（含范围限定）」（2026-11-29 统计，验收摘要 §2.6）。「验收通过」仅指里程碑交付层面；外部条件（真实云端 E2E、GAP-7 人类第二方评审、CEO ack 等）仍逐条保留在验收摘要 §3。
- **后 2.0 工作流**：Lane A–E（用量计量、云门禁与云决策、Codex native 对账、worker 停稳 Wake、OpenCode 只读 reader 与隔离实机验证）已实现并分范围登记（验收摘要 §2.7）；Lane A–D 已登记独立只读 tester PASS（§12.68），Lane E 有 CTO 只读评审 approve 与隔离实机 harness 账本验证。
- **CEO Protocol 1.1.0**：由 `8edaa2b` 准备，2026-12-17 运行库 reset/reinit 后由新 CEO 初始化 pin 住并生效（§12.67）；`receipt_source=assumed_default` 是临时假设，不是 host-trusted receipt。
- **CI**：GitHub Actions run `51048654225` @ `1410941` **4/4 全绿**（§12.86），三个测试腿各运行 2548 项核心测试、145 项 Skill 测试和 145 项隔离安装器 smoke，package 通过。仅为测试级证据，不含真实 Harness、真实云端 transport 或真实模型调用。
- **§12.87 基线 CI** `ca45280` 已含 M1/L1 补强。run `51093281901` 的 package 和 Ubuntu Python 3.10、3.13 通过，macOS Python 3.13 runner 取消，未报告测试失败。
- **Next 运行台（§12.91）** [三阶段方案](doc/WEB_CONSOLE_OPTIMIZATION_PLAN.md)已落地。双主题与成员筛选、实时 SVG 拓扑和活动流、三页签配置中心及正式 Logo 已合入。配置中心可编辑可选模型和六角色预设，对照成员运行态与推理强度。经典控制台未改动，保持向后兼容。
- **Phase 3 CI（2026-12-24）** GitHub Actions run `51571156600` @ `854eaea` **4/4 success**。Phase 3 独立核验覆盖后端、Web 与实机 Chrome E2E 187/187（0 跳过）、Skill 152/152，详见验收摘要 §2.8。
- **角色预设与工程债（§12.92）** `teamctl launch --use-role-preset` 显式读取项目预设，默认关闭。CEO 用 `--role test` 实机启动只读测试成员，自动选用 `opencode / razer/qwen4-35b-a3b`。五个保留云端默认组合仍须审批调度。同期修复 FIFO 阻塞风险、严格模式测试环境干扰、Next 关系面板翻译及测试子进程资源回收问题。
- **§12.92 CI（2026-12-25）** `aae2a9d` 的 run `51710234330` 登记时 Linux 3/3 success，macOS 3.13 queued。独立只读核验 Skill 153/153、Core/CLI/Web/Chrome E2E 313/313（0 跳过、0 `ResourceWarning`），详见验收摘要 §2.9。
- **成员状态与收尾（§12.93）** Next 将 `completed`、`released` 成员排除在活跃统计和默认拓扑外。非终态成员待确认、阻塞、待验收或失败时，首页显示动态告警与双语提示。CLI 新增 `launch --task-kind scout`、`complete --accept-report` 和 `task-cancel`，保留 M4-04 与 `UNKNOWN` 门禁。
- **本项目历史清理** 授权备份后，白名单 55 条中取消 53 条，清理时 `verifying` 归零。另 2 条 `released` 成员的 Attempt 为 `unknown`，因身份信息不足原样保留。CEO 任务未变。
- **§12.93 CI（2026-12-25）** `d06659f` 的 run `51712770667` 成功。`b19b079` 的 run `51731411175` 登记时 Linux 3/3 success，macOS 3.13 为 `in_progress`。独立只读核验 PASS，Skill 153/153、9 模块 210/210（0 跳过、0 `ResourceWarning`），详见验收摘要 §2.10。
- **项目里程碑（§12.94）** `90b1aa6` 已推送至 `origin/main`。[操作指南](doc/milestones.md)覆盖里程碑规划、建任务时绑定、启动、改派与解绑。Next 将「里程碑」与「任务依赖」分为两页，首页四张 KPI 卡下方新增进度条，进度分母剔除已取消任务。
- **独立只读核验（§12.94）** Core/API/CLI 等 151/151、严格模式 Skill 153/153、Web 与真实无头 Chrome E2E 60/60，共 364 项通过。隔离项目 CLI 冒烟 12/12 通过，详见验收摘要 §2.11。
- **Next 与 CI（§12.95，2026-12-25）** `9370eae` 统一 USD 金额显示、调整导航、精简成员页与角色配置并移除经典控制台入口，独立核验 124/124，另通过 15 条真实 Chrome E2E。`66f9847`、`527df03` 修复拓扑脉冲与 CI 环境问题，独立核验 76/76，GitHub Actions run `51756452058` **4/4 全绿**。
- **直接工作区结项（§12.95）** `1e24ef3` 支持 `project_root` 任务经独立复核后从 `verifying` 转为 `done`，同步 45 个离线核心文件，独立核验 **648/648**。Next 成员页分列显示成员状态和任务状态，55 条取消记录中 47 条为「历史归档」、8 条为「放弃执行」。
- **本项目进度（§12.95）** 已登记 5 个里程碑及待办依赖。19 个已验收任务经 `direct-review` 和 `direct-accept` 转为 `done`，其中里程碑 30 达到 **14/14（100%）**，里程碑 40 有 5 项完成。详见验收摘要 §2.12。
- **抽屉修复与 Wake 降噪（§12.96，2026-12-25）** `c176279` 新增抽屉外部点击关闭与动画，`6669b27` 新增 CEO 自回声 Wake 抑制与审计命令 `teamctl wake-dismiss`。`2dea4e7` 修复 `c176279` 引入的抽屉入场水平点击目标漂移回归（恢复零位移纯渐入并补齐防回归契约与 Chrome E2E），独立只读 `tester_drawer_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`）PASS **50/50**（含 A/B 实测 560px → 0.0px 漂移消除）。GitHub Actions run `51790680894` @ `6c2b56a`（含 `2dea4e7`）已 **4/4 全绿**，详见验收摘要 §2.13。
- **跨机里程碑规划同步（§12.97，2026-12-25）** 新增 `teamctl milestone-export` 与 `teamctl milestone-import`（零 Schema 迁移，v1 确定性 JSON 契约，NFC 精确标题匹配，默认保留本地状态、显式 `--sync-status` 覆盖，不删本地阶段、不解绑任务，路径/符号链接/硬链接/FIFO/敏感内容双端 fail-closed，导出与 `--dry-run` 严格只读且通过私有隔离快照兼容 Python 3.10+ 及活动 WAL，正式导入单事务幂等）。独立只读 `tester_ms_sync_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`）PASS：**25/25** 里程碑同步、**124/124** 回归、**153/153** strict-core Skill、真实 **CPython 3.10.22 18/18** 及 **59/59** 独立子进程 CLI 探针全绿。GitHub Actions run `51798929766` @ `201a13f` **4/4 全绿**，详见验收摘要 §2.14。
- **拓扑穿透连线与里程碑导入/导出界面（§12.98，2026-12-26）** Next 总览页拓扑图在默认「仅活跃」模式隐藏已完成/已释放中间成员时沿 `from_pane_id` 向上穿透连接最近可见祖先（切换「包含历史」恢复直接边）；新增纯标准库 `teamcraft/milestone_sync.py`、只读导出与预览/幂等导入 API 及 Next「里程碑」页导出下载与「预览 → 确认」双语导入弹窗（`zh`/`en` 537/537 对称，零危险 sink）。独立只读 `tester_topo_ms_ui_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）复核全部 11 文件功能/安全/契约通过（独立拓扑探针 9/9、独立 API 安全探针 25/25）并捕获 H-1（`tests/test_web_next_drawer.py` 旧缓存版本号硬编码断言）；修复后 CEO 复跑 9 模块（含真实 Chrome E2E）**62/62 OK**、strict-core Skill **153/153 OK**，GitHub Actions run `51885235289` @ `a1f7aee` **4/4 全绿**，详见验收摘要 §2.15。
- **`[OPS-1]` CLI `teamctl` 复用共享核心（§12.99，2026-12-26）** `.agents/skills/teamcraft/scripts/teamctl.py` 委托里程碑校验、敏感拦截、NFC diff 与单事务幂等导入至纯标准库 `teamcraft/milestone_sync.py`（净删 384 行重复代码，陈旧预 §12.98 bundle 返回 `RUNTIME_REFUSED` 零写入）。独立只读 `tester_ops1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）**PASS**：4 模块 **147/147 OK**、strict-core Skill **153/153 OK**、真实 **CPython 3.10.22 20/20 OK**，`962f866` CI Linux 3/3 `success`，详见验收摘要 §2.16。
- **`[OPS-2]` 与 `[UI-1]` 并行交付与表格字号调优（§12.100，2026-12-26）** `f508650` 适度放大 Next 控制台表格正文与表头字号（本地 49/49 OK）。`[OPS-2]` 为 Web API 里程碑导入/预览新增流式有界体读取（`Content-Length` 零分块前置拦截与 chunked 中断返回 413，合法近 1 MiB 转义 `raw_json` 通过，同步对齐 `is_file()` / `resolve().as_uri()`）；`[UI-1]` 为成员页 `relationships.js` 补齐终态中间祖先穿透（`resolveLineage`）、在总览拓扑图例新增 `.swatch-spawn-bridged` 穿透谱系项并同步双语 **539/539** 对称。独立只读 `tester_ops2_ui1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）**PASS**：9 模块（含真实 Chrome E2E）**61/61 OK**，`node --check` / `ruff check` / `git diff --check` 全绿；GitHub Actions run `51910625903` @ `32e95b1` **4/4 全绿**，详见验收摘要 §2.17。
- **`[UI-2]` 任务依赖页新建任务与前置依赖管理（§12.101，2026-12-26）** 零后端改动，复用既有任务/里程碑/依赖 API 在 Next 控制台「任务依赖」页及任务抽屉新增界面内「新建任务」（含前置依赖多选、可选里程碑归属、内容级稳定 `Idempotency-Key` 防重及局部失败安全提示）与「管理前置依赖」（打开实时 `GET /api/v1/tasks/{id}` 取权威 `version`/`status`、对齐后端可编辑状态与终态只读、携带 `expected_version` 增删并实时联动 SVG DAG、409 环路与版本冲突内联报错与自动刷新）；双语 **634/634** 对称、零危险 DOM sink。独立只读 `tester_ui2_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）**PASS WITH LOW NOTES**（0 Critical/High/Medium）：7 必检 + 2 附加模块 **70/70 OK**（含真实无头 Chrome E2E）；CEO 收口缓存版本正则断言后复跑 7 模块 **44/44 OK**，详见验收摘要 §2.18。
- **`[QA-1]` Milestone 80 收官全量回归、CI 4/4 全绿与结项（§12.102，2026-12-26）** 提交 `ecd98e3` 补齐 `8d1e935` 在 `test_usage_view` 中暴露的 `common.cancel` i18n 缺口并补充悬挂键门禁断言，GitHub Actions run `51919826566` @ `ecd98e3` **4/4 全绿**（`package`、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。独立只读 `tester_qa1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）完成 Milestone 80（§12.97–§12.101 + `ecd98e3`）全量收官回归，判定 **PASS WITH LOW NOTES**（交付物零缺陷）：里程碑/同步 61、Next Phase 1–3 31、Next Chrome E2E 与契约 71、`test_teamctl` 115、strict-core Skill 153、真实 CPython 3.10.22 20，合计 **451/451 OK（0 失败、0 跳过）**，并确认运行时 bundled 副本字节一致、4 个 hash-pinned 文件与 Classic 零破坏、线上 `127.0.0.1:8765` 静态资产 SHA-256 一致生效；Milestone 80 正式结项（`completed`），详见验收摘要 §2.19。

### 主线更新（2026-12-26 至 2026-12-28，`2c7a410` 至 `6d9cc23`）

- **统一控制台**（`3dd8677`、`202851b`、`62cb6d7`）移除经典控制台，统一从 `/static/index.html` 进入执行概览。顶部项目里程碑以分段进度条展示各阶段，下方汇总成本节省、实时拓扑与告警。角色配色固定，Test 改用粉色以区分 CEO（`5137b60`、`f22729f`）。Toast 不再阻挡操作，macOS E2E 视图切换更稳定（`66b7ebf`）。双语 README 与控制台截图同步更新（`2c7a410`、`8c79c11`、`6990e23`、`2f7d8f7`）。
- **会话与窗格**（`7be9f4a`、`8a3021d`、`62fc7c8`）新增 `teamcraft/session_probe.py`，实时探测会话模型并据此推导推理强度。拓扑卡片展示多行 Prompt 概览与 CEO 实时阶段摘要。`teamctl complete` 和 `release` 可用 `--close-pane` 关闭空闲窗格。
- **用量与 CI**（`bdcff96`、`d2960fd`、`6d9cc23`）宿主机后台 `console_worker` 自动补采沙箱拒绝读取的用量账本。修复本地 OpenCode provider 识别和缓存重复计费，重构成本节省面板。CI 跳过纯文档变更，macOS 基线检查拆为独立工作流。

### §12.103 审批绑定的云端调度启动（2026-12-28，`6fcd5de`，里程碑 80 · `4c66dff5`）

- **审批与预留**。`teamctl cloud-decide` 仅在 `approve` 时接受一次 `--reasoning-effort`，重复指定或用于 `needs-human` 均拒绝。`teamcraft/scheduler.py` 新增 `ReservedCloudLaunch`，将显式强度绑定至 Approval v3（`cloud-escalation-approval-v3`）与 Reservation v2。重放时校验版本配对和冻结值，兼容历史 Approval v1/v2 与 Reservation v1，无需数据库迁移。
- **型号限制**。`validate_cloud_reasoning_effort()` 按版本控制下的型号支持表校验。Codex/OpenAI 支持 `low/medium/high/xhigh`，Agy/Google 要求强度与型号后缀精确匹配，Claude/Anthropic 仅支持 `low/medium/high`，拒绝 `xhigh`。OpenCode/DeepSeek 拒绝任何显式强度。
- **启动与用量核验**。`teamctl.py` 的 `build_routed_launch_args` 为四种 Harness 生成参数，`launch_reserved` 拒绝成员覆盖 `reasoning_effort` 或 `effort`，`_check_cloud_stage` 在 `SPLIT` 和 `START` 两阶段逐项核对 `argv`。`teamcraft/harness_usage.py` 新增 `_claude_args_from_launch` 解析 Claude `--effort`，由 `_worker_binding` 和 `_identity` 核对预留值，拒绝向 v1 预留注入强度或修改 v2 强度。离线核心 47 个文件及 `.manifest.json` 已同步。
- **回归与文档**。`tests/test_scheduled_reasoning_effort.py` 新增 25 项测试，覆盖审批绑定、四种 Harness 参数、预留防篡改、启动及阶段校验、历史兼容和 `query.py` 回环。`tests/test_teamctl_direct_acceptance.py` 在 `setUp` 隔离宿主的 `HERDR_ENV`、`HERDR_SOCKET_PATH`、`HERDR_PANE_ID` 并新增回归用例。双语 README 更新了 [Herdr](https://github.com/herdrdev/herdr) 链接。
- **独立只读审计**。`tester_sched_effort`（OpenCode `razer/qwen4-35b-a3b`）判定 **PASS，649/649 OK**，失败、错误、跳过均为 0。活跃 Herdr 会话下直接结项 6/6，清除审计宿主 `OPENCODE_CONFIG*` 后云调度与推理强度 9 模块 235/235，Claude 与 Harness Usage 10 模块 255/255，`TEAMCRAFT_STRICT_CORE=1` Skill 契约 153/153。47 个核心文件的 SHA-256 均与清单一致，`git diff --check` 无告警。

## 代码与测试规模（本机可复核）

- 实现代码约 74k 行 Python（Python ≥ 3.10）：`teamcraft/` 核心包约 55.6k 行（含 `api/`），`teamctl` CLI 约 10.9k 行，`scripts/` 约 7.4k 行；不含测试与 Git 忽略的运行时 vendored 副本（`.agents/skills/teamcraft/scripts/core/`）。
- 测试：纳入版本控制的 `tests/test*.py` 共 143 个文件、93,366 行，`.agents/skills/teamcraft/tests/` 下有 5 个 Skill 测试文件。
- 持久化：SQLite，schema v17（`teamcraft/storage.py` `SCHEMA_VERSION = 17`），默认库 `.teamcraft/teamcraft.db`；高于支持版本的库拒绝写入。
- 历史全量回归（§12.86）：CI 每个测试腿核心 2548 项 OK（Ubuntu Python 3.10 / 3.13 各跳过 8 项，macOS Python 3.13 跳过 5 项），Skill 145/145、隔离安装器 smoke 145/145 均通过。此前本地 pytest 结果见 §12.66。此前快照时点（干净的 HEAD 工作区）复跑 `tests/test_install.py` 为 22/22 通过，覆盖受管 `CLAUDE.md`、`.claude/skills/` 字节一致副本、用户文件冲突、幂等与 dry-run 边界。

## 主要能力

- **`teamctl` CLI**：`launch`/`resume`/`status`/`release`/`complete`，任务生命周期与策略（`create-task`/`edit-task`/`task-pause`/`task-resume`/`task-policy`），Wake（`wake-request`/`wake-dispatch`/`wake-ack` 等），验证与 Worktree（`verify`/`worktree-verify`/`integration-*`），以及 `providers-probe`、`cloud-decide`、`task-usage-baseline`。ownership 是协调约束，不是操作系统级文件隔离。
- **本地 API 与控制台**：`python3 -m teamcraft.api` 默认绑定 `127.0.0.1:8765`（session token + CSRF + 同源校验），提供 Query/SSE/Command 路由；统一控制台入口为 `/static/index.html`，沿用 v17 数据库；`teamcraft-console`（`python3 -m teamcraft.supervisor`）支持 `start`/`restart`/`status`/`stop`/`logs`，其中 `restart`（含 `--if-running`）在单锁内完成停前校验与平滑停启并保持既有 `session-token`（§12.90）。
- **调度与交付**：fenced Leader、Scheduler、确定性 Watcher、Wake Dispatcher（不盲重发）、Verifier/Diff Gate、Worktree 生命周期、local-only 提交与证据、GitHub PR adapter（仅 Fake GitHub 验证）。
- **用量与成本**：harness 账本严格采集（Codex rollout、OpenCode SQLite、Claude C1 合成格式 reader）；`locality_label` 为 local/cloud/unavailable；内置 OpenRouter `openrouter-2026-12-18` 价格目录（35 个 canonical 模型、81 个名称/别名），项目可用 `.teamcraft/model_prices.json` 覆盖（仓库根提供 `model_prices.example.json`），DB `PriceSnapshot` 优先；节省比例仅在本地 avoided cost、云端估算与币种完整一致时给出，未知不补零。
- **安装器**（`scripts/install.sh`）：复制 Skill/角色/模板，仅在缺失时创建 `opencode.json`，向 `.gitignore` 补充运行目录规则并保留原有内容；同时在 `.claude/skills/` 安装两棵 Skill 树的字节一致受管副本并生成带标记的精简受管 `CLAUDE.md`（标记 + `--force` 升级）；从不创建/编辑 `AGENTS.md`，从不覆盖用户自有 `CLAUDE.md` 或 `opencode.json`；支持 `--dry-run`/`--force`，预检 fail-before-write，不联网、不安装依赖、不安装或探测 Claude Code 二进制。

## Claude 适配（M6-07）状态

- install/协议层面已登记：`.claude/skills/` 受管副本 + 薄受管 `CLAUDE.md`；范围与验收边界登记于 [doc/M6_07_CLAUDE_ADAPTER.md](doc/M6_07_CLAUDE_ADAPTER.md)。
- 真实 local-only 腿登记为通过（M0 评审 §12.47/§12.48，2026-11-28）：Claude Code 2.1.332 + 本地 oMLX Claude API（非云端）；边界：`prompt_ack=unknown`、无 host-trusted receipt、DONE 需 human accept。
- D5-C（`1410941` + 本轮 M1/L1 补强）已将 `CLAUDE_COMPATIBLE_VERSIONS` 精确 pin 为 `"2.1.348 (Claude Code)"` 与 `"2.1.353 (Claude Code)"`，继续强制 Skill/协议校验并 fail-closed 拒绝未列版本。2.1.348 已完成 E1–E8 契约实测。2.1.353 已完成直接 CLI E1/E2、隔离与主项目真实 worker smoke 及 Phase-2 exact 用量采集。正式成员 E3–E8 后续已通过（§12.87）。独立只读 `cto_d5c_astra` 对 `1410941` 给出 CONDITIONAL PASS，M1/L1 已落实。`event_stream` 与 `prompt_ack` 仍为 `unknown`，A4 云侧于 §12.88 单样本受控隔离通过（范围限定）。
- **§12.80 Phase-2** 已离线完成 Claude worker 终结用量采集、Classic/Next 显示与输入输出预算扣减。CEO 复跑 418 tests OK（215+203）。API 样例 `exact_cloud_cost=17434` microunits（USD，estimated，不含缓存写入），账单成本仍为 NULL。
- **§12.81 隔离真实 worker smoke（2026-12-21）** 用户授权后，Claude Code 2.1.353 在隔离项目完成真实 worker smoke（§12.81），用量采集到 Classic Web 显示全链路通过。该次验证未改主库或主 Web 数据。隔离项目采集到 `exact` 用量 `input=2 output=207 total=209 cache=13244`。Classic Web 显示 `claude`、`cloud` 和估算费用 6797 microunits（estimated，不含缓存写入），账单成本仍为 NULL。
- **§12.82 主项目真实 Claude worker（2026-12-21）** Claude Code 2.1.353 实现 A7 双控制台表单。修复单根分支 DAG 解析后，经 usage-recollect 补采得到 25 次响应的 `exact` 用量 `input=50 output=15551 total=15601 cache=1312472`。项目与任务 API 一致，Classic Web 读取上限从 50 提至 200 后可见第 58 行（共 62 行）。费用仍为 estimated，账单成本 NULL。超过 200 行仍可能截断。后续更新见 §12.83。
- **§12.83 Web/Usage/模型费用更新（2026-12-21）** A7 的 Classic 与 Next `human_reconcile` 表单均已在隔离临时项目、SQLite、loopback 后端和真实 headless Chrome 中完成提交 E2E，Classic 提交 `blocked` 和 `ready`，Next 提交 `blocked`，双端覆盖 stale 409 与非 `needs_human` 边界。主项目真实样本仍为 `needs_human` v2、0 Attempt，未提交或恢复。Classic 与 Next 的 Usage & Cost 已完成 token 紧凑单位和 `limit=200&offset=` 服务端分页。独立「模型费用」界面与项目级覆盖已实现，显示 USD/1M、默认/有效来源与已用模型，保存或重置后重新估算 Usage。默认 `openrouter-2026-12-18` 费率及版本本轮未改，所有费用仍为 estimated，未做供应商账单对账，也未写入主项目 `.teamcraft/model_prices.json`。相关隔离 E2E 与定向回归的已登记结果分别为 112 tests OK、148 tests OK 与 `test_web_m306` 21 tests OK，新增提交尚未全部取得 CI 验证。
- **§12.84 CI 与 Web/Usage（2026-12-21）** 修复只读应用暴露模型费用写路由和时间线测试切片越界后，Classic 与 Next 用量页「成本（按币种）」列在缺少上报成本时展示独立标注的估算，严格账单字段不变，两轮 CI 均 4/4 全绿。
- **§12.85 A4（2026-12-22）** 15:29 CST 用户签署 Slice 2，接受本机 JSONL 弱信任、§12.82 单根分支 DAG 和 estimated 费用边界。无服务端签名或 host-trusted receipt，严格账单成本仍为 `NULL`。D5-A 完成路径脱敏与 worker 归属加固，D5-B 完成环境守卫和调度离线测试。独立只读复核分别通过 587/587、595/595。
- **§12.86 D5-C（2026-12-22）** 精确双版本门已开放，未列版本继续 fail-closed。CI run `51048654225` @ `1410941` 4/4 全绿。该 CI 是测试级证据。本轮补强尚未推送，D6 未执行且须独立授权云预算与调用，A4 整体仍 PENDING。
- **§12.87（2026-12-23 同步）** 12 月 22 日，`2.1.353 (Claude Code)` 在隔离项目完成与 `2.1.348` 等价的 E1–E8 正式成员验证。Claude CEO 完成初始化、派工、真实 Wake 处理和 `local_only` 交付验收。本机三态探针未调用云端。冻结 `2.1.353` 在已安装 Skill 的隔离目录返回 `healthy`，在缺少 `.claude/skills` 的主仓库返回 `unsupported`。默认链接自动升级至白名单外的 `2.1.355 (Claude Code)` 后，即使已安装 Skill 也返回 `unsupported`（`adapter_pending_version_seen`）。
- **§12.88 A4 Slice 4（D6，2026-12-23）单样本受控隔离通过（范围限定）**。用户单独授权冻结版 `2.1.353 (Claude Code)` × `anthropic / claude-opus-5-5` × 隔离只读 scout。真实双探针通过，人工确认 folder trust 后复用原 Attempt，收到 `CLAUDE_CLOUD_SCOUT_OK`。恢复投递后 Attempt 仍为 `starting`，直接 complete 报 `IllegalTransitionError`，本次按 `starting → active → finished` 收口，Task 1（`b7705f6`）已修复恢复后自动推进问题（§12.89）。宿主链接已恢复至 `2.1.355`，该版与 `2.1.357` 均未验证，生产探针继续拒绝。
- **历史验证（§12.74–§12.76）** 2026-12-21 在隔离项目完成 E1/E2 直接 CLI 发现测试和 E3–E6 正式成员验证。Claude Code 2.1.348 担任 CEO，CTO/Dev 使用 agy 1.6.1（`gemini-4-neon-medium`）。CTO 只读检查后取消，Dev 完成 `local_only` 交付。同日 E7/E8 补跑通过（§12.75），real/mock 分栏，协议 7/7 MATCH、0 DRIFT。GAP-7 OPEN，34/34 不变。E3–E8 证据绑定 2.1.348。2.1.353 在隔离临时项目通过直接 CLI E1/E2 最小发现复验（§12.76），并有 §12.81/§12.82 的真实 worker smoke 与用量证据，尚未在该版本复跑完整正式成员 E3–E8。Claude CLI 通过 OAuth 调用 Opus 5.5。TeamCraft 的 Claude cloud transport、真实云端 attestation contract E2E、独立账单对账及正式 cloud-vs-mixed 对照仍 PENDING。
- **历史记录（2026-12-20）：DEFERRED** — 本机 Claude Code 无登录凭据（`no_credential` / `Not logged in · Please run /login`），真实 E2–E6 暂缓；安装/协议准备与 `runtime_adapter` session lineage 修复已保留，待登录后重启。

## 云端与真实样本

- 真实云端 transport：Codex `gpt-6.3-astra` 与 OpenCode `deepseek/deepseek-flash` 已有登记的真实通过样本，与原生账本一致（§12.72/§12.73）；Claude 首次经 TeamCraft scheduled cloud transport 完成隔离只读 scout（§12.88），仅覆盖 `2.1.353` 与 `anthropic / claude-opus-5-5`。
- **A4 PENDING（§12.77、§12.79–§12.86）** 2026-12-21 设计评审后采用 D1–D4 方案 A。Slice 1 Phase-1 reader、Phase-2 离线接线、隔离 smoke、主项目真实 worker 用量验证、Slice 2 人类安全签字、D5-A/D5-B 和 D5-C 已完成。`1410941` 与本轮 M1/L1 补强精确 pin 2.1.348 和 2.1.353，两个版本的实测深度按 §12.86 分别登记。D6 真实 Claude cloud transport E2E 未执行，须另行授权云预算与调用。真实 attestation contract E2E 仍 PENDING，`event_stream` / `prompt_ack` 保持 `unknown`，无 host-trusted receipt。
- §12.87 补记两个白名单版本均已完成隔离 E1–E8 正式成员验证。本机探针拒绝自动升级后的 `2.1.355`（`adapter_pending_version_seen`）。Slice 1–3 已完成，**A4 仍 PENDING**。Slice 4（D6 真实 Claude scheduled cloud transport E2E）与真实云端 attestation contract E2E 均未执行，须独立授权云预算与执行范围。
- **A4 §12.88 单样本受控隔离通过（范围限定）**。真实 CLI 取得 `ledger_attested`，一次预留、一个 scout Attempt，重复启动未重投。Phase-2 exact 用量为输入 2、输出 120、合计 122、缓存 13244，估算 5057 microunits（USD），`cost_microunits=NULL`。独立只读 `tester_a4_d6_razer` **PASS**，离线回归 138/138。仍为 `assumed_default`，无 host-trusted receipt，`event_stream` / `prompt_ack` 均为 `unknown`。A5 BLOCKED，A7 部分通过（真实云端触发至人工接管 E2E PENDING），GAP-7 OPEN，M2–M6 34/34 不变。
- 独立供应商账单对账：**DEFERRED / ACCEPTED LIMITATION**（2026-12-20 确认暂不做；无脱敏账单或 billing API 授权，仅保留 harness 账本 ↔ TeamCraft `usage.recorded` 对账；成本只标注 estimated）。
- M5-06 真实本地 2-bit vs 云端实验：**DEFERRED（未授权未执行）** — reducer 与离线测试完成；本机缺少 `mlx-community/DeepSeek-V4.1-Flash-1017-oQ2e-mtp`（oMLX 仅有 Qwen 模型），无测量结果，不宣称结论。
- **Task 2 前置（§12.89）**。`c1eefbe` 支持 `providers-probe --provider-name` 和显式启用的本地 scheduled transport，冻结本地选择且不写 `scheduler.cloud_reserved`。`53c7311` 为探针确认的 OpenCode v2+ 路由及调度启动加入 `--standalone`，避免共享后台忽略 pane 内配置导致本地任务误走云端，v1.x 保持原参数。
- **经 TeamCraft transport 的正式 cloud-vs-mixed 对照**已**单轮受控隔离通过（范围限定：§12.89，N=1、8 题、OpenCode v2.6.6 + DeepSeek Flash / Razer Qwen4-35B-A3B）**。全云臂（8 云）与混合臂（2 云、6 本地）各 8/8 PASS，16/16 `exact` 零偏差。答题耗时合计分别为 142.608s 和 157.997s。按 `openrouter-2026-12-18` 费率，云端估算支出从 $0.007108 降至 $0.000912（降低 87.17%）。该比例不含本地电费、GPU 折旧与 SSH 运维成本，严格账单 `cost_microunits=NULL`。单轮结果无统计显著性，不保证普遍生产质量。独立只读 `tester_task2_audit` PASS，两臂均为 `assumed_default`，无 host-trusted receipt。
- M6-04 Brief 模板真实 Herdr 投递（2026-12-20）：在 `.teamcraft/templates` 导入隔离 `schema_version=1` 配置（`v1`，digest `f1477a0b…d4a6`）后，经 `teamctl launch --kind agy --read-only --from-pane w5:p3 --agent-arg=--model --agent-arg=gemini-4-neon-medium --brief-template m604_e2e_readonly --brief-value ...` 启动只读 `agy` worker `m604_tpl_e2e_ro`（`w5:p25` / `term_6630d5dc6e4aa45`，Task `ec000944-e15b-49c6-a41d-486ad9f460a7` v2，Attempt `91c6892c-7156-44ec-a77a-08342d66dc1e`，Prompt command `2954e08f-af17-421f-8f5b-ad1f11414baf`，Brief digest `278686bb2ffa14f1f92c5f840425a90cd8f7efdce53dd9cc06db9b1a9615e489`）。实测 pane 包含完整渲染 `brief_text`、无未解析占位符且 digest 精确一致；无模板对照（`dev_m604_template`）不含 `brief_text`；`teamctl resume` 未重复投递；forbidden 字段导入与 5 项 fail-closed 启动拒绝均零副作用；临时 pane `w5:p25` 已清理。边界：单次本地只读 `agy` 样本（N=1），不声称云端或 Verifier 投递，已写入的 Attempt brief 保持不可变。

## 尚未验证及边界（PENDING 摘要）

- **A7 部分通过（§12.78、§12.82、§12.83、§12.85）** Core/CLI/API 已补齐首次 Attempt 前的人工接管恢复路径并通过离线验收。Classic 与 Next 的 `human_reconcile` 表单已完成隔离真实浏览器提交 E2E，包括状态提交与 stale 409 边界。方式 1 在隔离临时项目验证了 HTTP 转 ready、CLI 转 blocked/failed 和三条 CEO Wake 串行处理，三个游标均收敛至 34，3 条 scout 任务共 0 Attempt。既有套件复跑 37/37 OK。主库与本地服务未改动，历史 `needs_human` v2 样本仍封存于只读归档。真实云端调用触发至人工接管 E2E 仍 PENDING。A5 BLOCKED，34/34 不变。
- GAP-7（M6-05 远程/多机 RFC 的人类第二方安全评审）OPEN；实施状态 No change。
- 已明确延后/接受限制：M5-06 真实本地 2-bit 对照（等指定模型与授权）、独立 provider 账单对账（等脱敏账单/API 授权）。
- CEO ack 未发生；auto-start 保持关闭；M6-04 模板真实 Herdr 投递与 agy `resume --restart` 真实恢复已登记。
- 真实 GitHub PR、非 Chromium 浏览器、长时运维数据等维持既有未验证状态，逐条见验收摘要 §3。
- ownership 是协调约束，不是文件访问隔离；`--force` 只释放记录中的责任范围，不会停止 Agent。

## 使用示例

在 Herdr 内进入本项目根目录后执行：

```bash
# 创建 CEO；具体交付目标替换为实际任务
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role ceo --kind opencode --name ceo \
  --task "分析项目任务，拆分职责并按需创建研发、设计和测试成员。"

# 查看团队与成员实时状态
python3 .agents/skills/teamcraft/scripts/teamctl.py status

# 验收完成后释放责任范围，不关闭成员 pane
python3 .agents/skills/teamcraft/scripts/teamctl.py complete api_dev
```

`api_dev` 为示例名称，需替换为实际记录的成员。研发等编辑任务需提供 `--ownership 'src/api/**'` 之类的范围；纯审阅可使用 `--read-only`。
