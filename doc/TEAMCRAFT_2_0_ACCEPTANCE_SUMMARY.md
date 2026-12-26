# TeamCraft 2.0 整体验收总结（M2–M6）

- **截至**：2026-12-26
- **证据基准**：`doc/TEAMCRAFT_2_0_M0_REVIEW.md` §9.5/§9.6 与 §12.x；最新登记以 §12.58（M6-05 RFC 复核）、§12.59（真实 oMLX 推理端到端）、§12.61（M3/M4/M5-05/M6-02/M6-03 验收补齐）、§12.62（M2 补齐、M5-03 验收与 M3-05 徽标修复）、§12.63（M5-06 云端/混合臂）、§12.64（M6-05 §6A 对抗评审）、§12.65（GitHub Actions CI 恢复与首个全绿；**基线见 §12.69，后续运行见 §12.71、§12.73、§12.89、§12.91、§12.92、§12.93、§12.95**）、**§12.66（Lane A–E 后 2.0 工作流与 OpenCode 隔离实机验证登记）**、**§12.67（CEO Protocol 1.1.0 实际采纳与文档同步登记）**、**§12.70（Claude attestation reader 与 OpenCode cloud transport adapter 实现登记，`8a30725`）**、**§12.71（用量价格表、标签与节省比例，至 `749409d`）**、**§12.73（A 类任务执行与验收）**、§12.74（M6-07 隔离验证）、§12.75（E7/E8 补跑）、§12.76（2.1.353 直接 CLI E1/E2 最小发现复验）、§12.77（A4 Claude reader 设计评审与 Stage 0 补采）、§12.79（A4 Slice 1 离线验收与只读 smoke）、§12.80（Claude worker Phase-2 终结用量与界面/预算接线）、§12.81（隔离真实 Claude worker 采集与 Classic Web 显示）、§12.82（A7 Web 人工接管表单、主项目真实 Claude worker 采集与交互 DAG 修复）、§12.83（A7 隔离浏览器提交 E2E、Usage 单位/分页与模型费用界面）、**§12.84（CI 回归与成本估算）、§12.85（Slice 2 签字及 D5-A/D5-B）、§12.86（D5-C 精确版本门、CTO 复核与 CI）、§12.87–§12.88（A4 正式成员与云端样本）、§12.89（启动恢复、本地调度与正式 transport 对照）、§12.90（控制台原子重启）、§12.91（Next 运行台 Phase 1–3 与正式 Logo）、§12.92（角色预设启动与工程债清理）、§12.93（成员终态、动态告警与任务收尾）、§12.94（项目里程碑与任务依赖分页）、§12.95（直接工作区结项、Next 成员状态与 CI）、§12.96（抽屉漂移回归修复、Wake 降噪与 CI 恢复）、§12.97（跨机里程碑规划声明式导出与幂等导入）、§12.98（拓扑隐藏祖先穿透连线与 Next 里程碑导入/导出界面）、§12.99（`[OPS-1]` CLI `teamctl` 复用共享 `milestone_sync` 核心）、§12.100（`[OPS-2]` 导入流式 1 MiB 前置拦截与 `[UI-1]` 关系面板穿透/图例）、§12.101（`[UI-2]` 任务依赖页界面内新建任务与前置依赖管理）、§12.102（`[QA-1]` Milestone 80 收官全量回归、CI 4/4 全绿与结项）**为准。Lane A–D 独立只读 tester PASS 的范围见 §12.68。
- **覆盖范围**：M2–M6 共 34 个任务项（M2 9 项、M3 6 项、M4 6 项、M5 6 项、M6 7 项）。M1 不在本表展开，见 §9.1 与 §12.x。Lane A–E 为 M2–M6 之后的独立工作流，登记于 §2.7 与 §12.66，不并入 34/34 统计。
- **口径声明**：本文档是汇总，不产生新结论。结论列只转述 §9.x 行文或 §12.x 登记；与 §12.x 冲突时以 §12.x 为准。本文档位置另见 §12.60。本文件中关于 GitHub Actions / E 级 CI 的表述**转述 §12.65（历史取证）与 §12.69（基线）及 §12.71、§12.73、§12.89、§12.91、§12.92、§12.93、§12.95（后续运行）**，本文档不另行给出 CI 结论。§12.66 登记 Lane A–E 的实现、自动化/实机验证与残余边界，不改变 M2–M6 的 34/34 里程碑验收统计，也不新增独立 tester PASS。§12.67 登记 CEO Protocol 1.1.0 的实际采纳（`8edaa2b` 准备 + 2026-12-17 reset/reinit 后新 CEO 初始化）与本次文档同步，同样不改变 34/34 统计、不新增独立 tester PASS、不关闭任何 PENDING/OPEN 项。§12.68 仅登记 Lane A–D 分范围独立只读 tester PASS，不改变 34/34 或 PENDING/OPEN 项。§12.70 登记 Claude attestation reader 与 OpenCode cloud transport adapter 的实现（`8a30725`，2026-12-18），同样不改变 34/34 统计、不新增独立 tester PASS、不关闭任何 PENDING/OPEN 项。

**状态词说明（仅用于本表，不改变 §9.x/§12.x 原文）**：§9.x 已明确标注的实现状态优先采用（如「实现完成」）；「任务完成」按 `实现完成` 记，延期项留在「残余/边界」列；有「独立验收 PASS」「用户验收通过」「功能验收通过」「完成并关闭」「关闭登记」依据，或经 §12.61/§12.62/§12.63/§12.64 登记为 PASS/Owner 接受的，记为 `验收通过`；写「实现任务完成/登记完成」且同时注明实机未验证、或没有独立验收登记的，记为 `实现完成（未独立验收）`；M5-06 记为 `验收通过（§12.63 模型级试点；§12.89 正式 transport 对照单轮受控隔离通过）`——其**经 TeamCraft transport 的正式云端对照**仍记为 **PENDING**；M6-05 记为 `验收通过（RFC；实施 No change，GAP-7 OPEN）`——其 **RFC 仍是待人类第二方安全评审的 REVIEWED DRAFT**，实施状态为 No change。Lane A–E（§2.7/§12.66）不属于 34 个里程碑，只按实现/验证事实登记，不套用 `验收通过`。关闭、延期与实机验证缺口在「残余/边界」列保留原文事实。**`验收通过` 一律指里程碑交付层面的验收，不代表外部条件已完成——其中「GitHub Actions / E 级 CI」已由 §12.65 登记为「已通过（测试级）」（首个全绿 run `46279978536`，当前基线见 §12.69 的 run `50017980274` @ `5d2baf4`，4/4 jobs；仅覆盖离线 unittest + Skill 套件与打包/安装检查），真实云端 harness E2E/transport 已有范围限定样本，详见 §3。人类第二方评审、真实 Harness E2E、CEO ack 等仍未完成——上述各项全部保留在 §3 清单中。**

## 1. 验证等级图例

| 等级 | 含义 | 当前证据状况 |
|---|---|---|
| **A** | 单元/契约测试（离线） | 各里程碑定向与全量回归；不启动真实外部系统 |
| **B** | 真实本地进程/HTTP/SQLite（loopback、临时项目根） | M3-01/M3-05 loopback HTTP、M4-05/M4-06 本地 Git、M5-01 推理探针、M5-06 本地试点与云端/混合臂的本地腿（§12.56/§12.63） |
| **C** | 真实本地 Harness（Herdr pane、OpenCode/Codex/Claude CLI） | M5-02/M5-03 真实 pane、M6-06/M6-07 真实 local-only leg |
| **D** | 真实浏览器（Chromium） | M3-06 无头 Chrome、M6-01 真实 Chromium |
| **E** | 真实云 / CI | **GitHub Actions / E 级 CI：已通过（测试级）**。2026-12-17 CI 基线（§12.69）为 run `50017980274` @ `5d2baf4`，4/4 jobs 全绿。三条测试腿各运行 2147 项核心测试和 95 项 Skill 测试，跳过项（7/7/5）不计为证据。CI（workflow `CI`，id **`404607146`**，触发 `push`（全分支）+ `pull_request` + `workflow_dispatch`）自 **2026-11-02** 起持续运行（首跑 `41461763132` @ `acfe9c9`，截至 §12.65 累计 126 次运行）；M1 历史 GitHub Actions 证据为 run 41466544296 @ d7fddcd、41779790463 @ 6638341（见 §12.7/§12.9）；**M2–M6 的首个四 job 全绿 run 是 `46279978536` @ `e98e74b`（2026-11-29）**——`ubuntu-latest/Python 3.10 (M1-07 gate)` 5m02s、`ubuntu-latest/Python 3.13 (baseline)` 4m41s、`macos-latest/Python 3.13 (baseline)` 12m26s、`package` 11s，三条 test 腿各 `Ran 1845 tests OK` + Skill 套件 `Ran 95 tests OK`。**边界（必读）**：该 E 级只覆盖**离线 unittest + Skill 套件与打包/安装检查**——M3-06 的浏览器 E2E 在 CI 上仍走 **Fake Herdr**，CI **不发起**任何真实模型请求，**不代表真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用**；`package` job 只构建与断言、**不发布**；`main` 未配置 branch protection / required status checks，"mandatory" 目前只是 workflow 内声明。**此前"M2–M6 无 E 级证据 / GitHub Actions 未在本工作树运行"的表述不准确，已由 §12.65 更正**。**另注**：§12.63 的 M5-06 云端/混合臂确实发起了真实云端模型调用，但走的是本地 **OpenCode CLI provider**（`opencode run`，计费到 OpenCode 账号），**不是 TeamCraft cloud transport**，故**不计入本表 E 级**；Lane B B3 的 Codex/Claude scheduled cloud transport 已实现但仅由自动化/Fake Herdr 验证，真实云端 harness E2E 仍未验证，TeamCraft transport 级真实云证据仍缺（§12.66） **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。**§12.73 更新** Codex 扩样与 OpenCode 样本通过，Claude、独立账单与完整人工接管仍未关闭。 |

> **当前状态注（2026-12-17，见 §12.67）**：CEO Protocol `1.1.0` 已由 `8edaa2b` 准备，并在 2026-12-17 运行库 reset/reinit 后由新 CEO 初始化 pin 住（`state=initialized`、`protocol_version=1.1.0`、`protocol_hash=256baa3f…6451`、`identity_mode=native`）并生效；初始化的 `receipt_source=assumed_default` 是临时假设，**不是** host-trusted receipt。该事实属于运行库初始化/协议版本状态，不构成新的 E 级或真实云验证，不改变本表图例及任何 PENDING/OPEN 项。

## 2. 里程碑验收表

> **读取本表前须知（CI 口径）**：本表 §2.1–§2.5 各行"残余/边界"列中"GitHub Actions 未运行／未验证"的句子是**各自登记时点的原始记录，保留不删**；**基线见 §12.69，后续运行见 §12.71，首个全绿记录见 §12.65**——GitHub Actions（workflow `CI`，id `404607146`）自 2026-11-02 起持续运行，并已于 2026-11-29 取得首个四 job 全绿 run **`46279978536`**，该项状态为**已通过（测试级）**（仅离线 unittest + Skill 套件与打包/安装检查；**不含**真实 Herdr Harness、真实云端 transport 与真实 oMLX/OpenCode 调用）。**本表各里程碑的验收结论不因本更正而改变。**

### 2.1 M2 — Watcher & Safe Recovery

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M2-01 Herdr Adapter 契约 | 验收通过 | §12.10：Fake/离线契约，adapter 6 项、core 287、Skill 59（2026-11-04）；§12.62：FAIL→修复→PASS——`command_failed` 脱敏 + ≤200B 摘要 + lenient 解码、保留 exit code；复验 `test_herdr_adapter.py` 14 tests + 12 项反例（消息 ≤217B、无凭据泄漏、无二次异常）（2026-11-29） | A | 无 Herdr 实机契约证据；该项实机验证为可选，不声称实机兼容 |
| M2-02 Scheduler 与 fenced Leader | 验收通过 | §12.13：CEO 验收关闭；定向 41、端到端 21、core 311、Skill 63 | A | 最后租约检查与 Herdr 调用间有不可原子消除的竞争窗口；不提供 exactly-once |
| M2-03 分层 Prompt/Brief/WorkerReport | 验收通过 | §12.14：CEO 验收关闭；Brief/WorkerReport 与 deadline 定向；core 330、Skill 64 | A | Prompt ack 不可由当前 Herdr 证明；真实 Herdr 时序未覆盖 |
| M2-04 Deterministic Watcher | 验收通过 | §12.14：polling fallback；M2 Watcher/Event 定向 50；进展时钟与幂等事件回归 | A | 无已验证的订阅/可恢复 cursor，不声称与订阅等价 |
| M2-05 Reconcile、超时与有界 Attempt | 验收通过 | §12.15：关闭；Recovery/Schema/Scheduler 19、teamctl 22、core 340、Skill 66 | A | 超时只触发审计与升级，不自动停止或重试；UNKNOWN 保持占位 |
| M2-06 report-only/scout Verification/Approval | 验收通过 | §12.16：关闭；定向 9、teamctl 24、core 349、Skill 68 | A | 非 POSIX 平台不保证终止 verifier 后代；verifier 非沙箱 |
| M2-07 Core/Runtime/Wake 故障矩阵 | 验收通过 | §12.18：2026-11-08 Owner 决定登记实现任务完成；故障注入映射列于该节；§12.62：FAIL→补齐→PASS——六字段矩阵见 `doc/M2_07_FAULT_MATRIX.md`（23 行、75 个 `class::test` 节点全部实跑通过；Approval 写入崩溃与 Verifier 进程崩溃标 `NO AUTOMATED EVIDENCE`，该标记不是通过）+ `test_wake_m209.py` sending→unknown 新用例；复验 12 tests、18 套件（2026-11-29） | A | 真实 Herdr/Harness 实机列未验证；GitHub 失租窗口仅 Fake 外部调用；两个 `NO AUTOMATED EVIDENCE` 窗口未闭合 |
| M2-08 CEO 初始化 Runtime | 验收通过 | §12.17/§12.18：两阶段身份绑定、live-only 边界已实现并登记；§12.62：独立 tester PASS——`test_ceo_initialization_m208.py` 49+5 与 `test_ceo_protocol_m108.py` 9 全绿；Skill/协议缺失/hash/版本阻断并产事件、claim 后不轮换 nonce、submitted 无重发 fenced 对账、空 session 保持 UNKNOWN、有界核对（2026-11-29） | A | 可信宿主回执、reset 后真实首次启动、Codex/OpenCode 实机初始化未验证 |
| M2-09 Wake Dispatcher | 验收通过（本地契约范围） | §12.17/§12.18；原延期项的真实投递已由 §12.53（session-store 级）与 §12.54（runner 级 submitted）复现；§12.62：PASS（本地契约范围）——`test_wake_m209.py` 12；73/73 指定测试 + 54/54 独立反例；合并/游标/幂等/UNKNOWN 不盲重发（2026-11-29） | A、C | **PENDING**：真实重启恢复与 CEO ack（§12.62）；真实投递已由 §12.53/§12.54 复现；仍无 CEO ack；重启恢复未单列；旧 session 漂移重放被拒（§12.54）；auto-start 保持关闭 |

### 2.2 M3 — Web UI 最小控制台

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M3-01 API 安全壳 | 验收通过 | §12.18：CEO 验收；73 定向、core 468、Skill 89、lint 与本机 loopback HTTP 冒烟 | A、B | GitHub Actions 未运行；无 E 级证据 |
| M3-02 Query API 与快照 | 验收通过 | §12.61：独立 tester PASS（`test_api_m302` 40/40、独立探针 21/21）；读请求全库 digest 不变、NULL 不伪造、长日志截断；原证据见 §9.3、§12.19–§12.21 | A | 真实浏览器渲染属 M3-06；真实 Herdr 数据源未参与本轮验收 |
| M3-03 SSE 与断线恢复 | 验收通过 | §12.61：独立 tester PASS（`test_api_m303` 44/44、探针 14/14）；`after`/`Last-Event-ID` 与 DB 一致、缺口回 `snapshot_required`、重复投递去重；原证据见 §12.19、§12.21 | A、D | 全量负载敏感性历史记录见 §12.20/§12.21；代理缓冲未覆盖 |
| M3-04 Task/调度/Wake Command 与 Approval API | 验收通过 | §12.61：独立 tester PASS（`test_api_m304` 67/67、探针 27/27）；幂等冲突 409、无 Key 422、stale 409、DAG 环返回路径、手动 wake 零 prompt、暂停不绕 Leader、运行中变更 `EVIDENCE_STALE`、CLI/API 同转换；原证据见 §12.19 | A | 真实浏览器/E2E 归 M3-05/M3-06；GitHub Actions 未运行 |
| M3-05 最小 Web 页面 | 验收通过 | §12.61：`test_web_m305.py` 35 OK（CEO 复跑）；净化/无 demo/身份不可变/409/一次写入一条 Command；原证据见 §12.20；§12.62：Events seq 徽标修复复验 35/35 + 21/21（真实 Chrome 158，两次）、反例 13/13（2026-11-29） | A、B | Events seq 徽标已修复（§12.62：`app.js` 节点引用 + `refreshSeqBadge`/`refreshStreamSpinner`，随 `state.lastSeq` 更新并清理；原 §12.61 低危发现收口）；GitHub Actions 未运行 |
| M3-06 浏览器 E2E 与恢复 | 验收通过 | §12.61：`test_web_m306.py` 20 OK（真实 Chrome 157，连续两次；CEO 复跑 20 OK）；CLI/Web parity 4/4；原证据见 §12.21 | A、D | 全部 runtime 场景为 Fake Herdr（非真实 Harness E2E）；真实 Herdr、非 Chromium、GitHub Actions 未验证 |

### 2.3 M4 — Workspace & Verification

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M4-01 Workspace 路径与 Diff Gate | 验收通过 | §12.61：`test_workspaces_m401`；90 个独立反例全过；`../`/绝对路径/symlink/大小写/untracked/rename/staged+unstaged 均按标准；原证据见 §12.22、§12.32 | A | 预先存在的 tracked symlink 指向仓库外时，变更集 Diff Gate 不可见（verifier 可经其写出仍 PASS）；submodule/嵌套仓库边界见 §9.4 |
| M4-02 Worktree 生命周期 | 验收通过 | §12.61：`test_worktrees_m402` + `runtime_adapter_m402`；两 worktree 隔离、失败留脏现场、身份篡改拒绝；原证据见 §12.22、§12.32 | A | Worktree 非沙箱；磁盘增长；脏/未合并/身份不明 Worktree 不自动删除 |
| M4-03 Worktree Verifier 增强 | 验收通过 | §12.61：`test_verification_m403` + `runtime_adapter_m403` + `storage_migrations_m403`；非零/超时/崩溃/无命令/越权均不 PASS；并发不污染；日志路径受限；M4 合计 175 passed（+10 subtests）；原证据见 §12.22 | A | verifier 非 OS 沙箱；项目测试副作用与秘密输出边界 |
| M4-04 Commit/Diff 证据与 local-only 接受 | 验收通过 | §12.22：独立 tester PASS；定向 86 + 6 subtests；全量 905（补丁前） | A | 905 全量早于最终 scope-guard 补丁，补丁后仅 25/25 与 2/2 定向；GitHub Actions 未运行 |
| M4-05 GitHub PR Adapter | 验收通过 | §12.23：83 定向、988/988、独立 tester PASS 建议 | A、B | 真实 GitHub 未运行；仅本地 Git + bare origin + Fake GitHub；受保护分支不 push |
| M4-06 集成冲突与安全清理 | 验收通过 | §12.32：21 定向、318 相邻、1466 全量（+1 skip）；独立 tester PASS | A、B | 真实 Herdr/GitHub Actions 未运行；无 HTTP API 面 |

### 2.4 M5 — Model Routing & Cost

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M5-01 Harness/Provider 能力注册与健康检查 | 验收通过 | §12.51：D1–D7 修复后 PASS（providers 25、router 17、全量 1639）；§12.59：两模型真实推理 `supported` | A、B | 单次 chat completion 不证明推理质量/稳定性；仅 omlx；冷启动 90s 预算；catalog 快照仍为 `inference_request=unknown`（D3 未回退）；§12.59 两项非阻断：`supported` 尚未被 Router 消费、CLI 对 unhealthy 快照 exit 0 |
| M5-02 确定性 Router | 验收通过 | §12.51：router 17 PASS；§12.57：接入主 dispatch（17 + teamctl 34、全量 1764）与本机 E2E | A、C | 默认 Router 仍仅本地 `opencode`；provider 名须与快照精确一致；快照 TTL 竞态；云端候选仅经 Lane B attestation/scheduled transport 门禁路径（§12.66） |
| M5-03 有界失败升级、CEO Wake 与预算 | 验收通过（本地范围） | §12.52：25/29；§12.53：32/30、全量 1647；§12.54：runner 级 `submitted`；§12.62：PASS（本地范围）——`test_wake_m503.py` + `test_escalation_m503.py`；预算/升级/UNKNOWN/NULL 语义（2026-11-29）；Lane B B3（§12.66）实现 Codex/Claude scheduled transport 与云预留，仅自动化/Fake Herdr 验证 | A、C | **真实云端 harness E2E 仍 PENDING**（路径已实现：Lane B B3，Codex/Claude；OpenCode 无 cloud transport adapter——后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 已由 `8a30725` 实现，仅 `deepseek/deepseek-flash`、仅离线/Fake Herdr/合成 DB 验证，本项仍 PENDING）；CEO ack 未发生；升级粒度为 Wake 级；其余 3 个 wake 保持 pending **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。**§12.73 更新** Codex 扩样与 OpenCode 样本通过，Claude、独立账单与完整人工接管仍未关闭。 |
| M5-04 Usage 数据与价格来源 | 验收通过 | §12.28：用户验收；90 定向与回归通过 | A | 逐次 Wake 用量账本待后续；缺失 Token/费用/耗时保持 NULL |
| M5-05 用量/成本 UI | 验收通过 | §12.61：Owner 接受（§12.50 复核 + 本轮无回归）：API 8/8 + web 12/12；原始 DB 非空和 360 = API 360（含 1 NULL），NULL 不显示 0；失败尝试计入；`event_id` 可追；wake 2=2；范围仍限静态源码核验 | A | 真实 Herdr 未运行；图表精度与大量明细查询边界未实测 |
| M5-06 对照实验 | 验收通过（§12.63 模型级试点；§12.89 正式 transport 对照单轮受控隔离通过） | §12.29：工具验收 90 + 8 subtests；§12.56：本地试点两臂各 6/8（single wall 422.754s、mixed 530.958s）；§12.63：新增 `cloud`/`hybrid` 臂，最终实跑 `/tmp/m506_cloud_20261129T102200Z`——**cloud 8/8、wall 23.627s、tokens 1566/840/2631、cloud_calls 8、$0.002482**；**hybrid 6/8、wall 468.948s、tokens 1351/24045/23710、cloud_calls 2、$0.000350、截断 2（本地 4bit）**；totals **local 6 / cloud 10、$0.002832**（对账误差 9e-08 < 1e-6，known=10/missing=0）；`test_m506_pilot.py` **83 OK**、全量 **Ran 1845 OK（skipped=4）**；独立 tester **PASS**（2026-11-29） | A、B（云端腿经 OpenCode CLI，不计 E 级） | **云端经 OpenCode provider，不是 TeamCraft cloud transport，且不可与 §12.56 本地臂直接比较**（协议/温度/prompt 上下文不同，无百分比收益宣称）；TeamCraft 未强制预算（provider 自报值，账单权威在 OpenCode）；云端温度未强制；模型版本未 pin（`deepseek/deepseek-flash`）；§12.66 时正式 cloud-vs-mixed 对照仍 **PENDING**，后续结果见 §12.89（Lane B B3 已实现 Codex/Claude scheduled transport，但仅自动化/Fake Herdr 验证，真实云端 E2E 仍 PENDING；§12.66）；默认本地 Router 仍仅本地 `opencode`；Lane B B1/B3 已将云候选经 attestation + catalog + `cloud-decide` 门禁接入 scheduler 主 dispatch（仅自动化/Fake Herdr 验证）；N=1、单机、无统计显著性；本地 mixed 臂更慢 +108.2s；「50%」仅目标非承诺；verifier 非安全边界；代码登记时未提交 |

### 2.5 M6 — UX Polish / Optional

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M6-01 只读 DAG 可视化 | 验收通过 | §12.30：26 DAG 定向 + 20 相邻；真实 Chromium 验证 | A、D | 未引入 React Flow（原生 SVG）；大图性能未实测 |
| M6-02 Diff/验证/时间线页面 | 验收通过 | §12.61：Owner 接受（§12.50 复核 + 本轮无回归）：`test_web_m602` 17/17；仅 `textContent`、无危险 sink、无原始下载路由、大日志/二进制有提示、commit/evidence 关联在；范围仍限静态源码核验 | A | 静态源码核验；无真实 Herdr；未做真实浏览器交互复验 |
| M6-03 脱敏诊断包 | 验收通过 | §12.61：两轮修复后 PASS；`test_diagnostics_m603.py` 53 OK（CEO 复跑）；全量 1816 passed / 4 skipped；失败注入零残留、并发导出单包；原证据见 §12.31 | A | 含字面转义引号的凭据尾部可能逃逸（需凭据本身带引号；可用 `secrets=` 精确擦除）；未闭合短引号原样；未加引号 <8 字符不脱敏（既定）；`token: Bearer "abc"` 输出孤立引号/双 marker（观感）；进程崩溃可能留 staging 残渣；rename 后无目录 fsync；并发导出失败方报错而非合并；CLI/HTTP 入口接入未在本轮登记 |
| M6-04 模板与个人偏好 | 验收通过 | §12.50：50 定向；§12.55：运行时接线 31 + 20 subtests、全量 1674、Skill 95；独立 tester PASS | A | 真实 Herdr 模板投递未验证；bundle 需 `scripts/install.sh` 刷新；既有 brief 不可变 |
| M6-05 远程/多机独立 RFC | 验收通过（RFC；实施 No change，GAP-7 OPEN） | §12.58：REVIEWED DRAFT（复核基线 `85845de`，随 CEO 提交入库）——§3.3 新增证据、§3.2 GAP 状态重算、§9 六条件重算、§10 D1–D7 可度量触发器，结论 **No change / No public listener**（推荐 Option A）；§12.64：**§6A 模型辅助对抗评审**（reviewer `deepseek-flash`，与起草模型不同厂商，经 OpenCode 独立会话）——**17 项发现：9 High / 6 Medium / 2 Low；11 Partial / 6 Missing**，已采纳 **§11 新增 7 条禁令**（agent forwarding／共享 broker key／可写 protected ref、递归 submodule 与 hook、host preference 不得覆盖 router、远程 prose 不作 approval、禁止远程触发 Wake、禁止未 pin 安装等）、**§10 D2 强化**（并扩展 D4/D7、新增 D8 ingest 完整性门）、§7 规则 3–4 与 §6/§12 指针登记；只读 tester **PASS**（5 项非阻断，含 F08 引用 §9 condition 5 的章节对位问题） | —（文档） | **§6A 是模型辅助评审，不是人类第二方安全评审**；**GAP-7 仍 OPEN**，任何实施之前需人类第二方威胁模型评审留痕并处置发现；GAP-1/GAP-6 OPEN、GAP-4 真实云端 E2E 仍 PENDING（Lane B B3 已实现 Codex/Claude scheduled transport 但仅自动化/Fake Herdr 验证；OpenCode 无 adapter；§12.66——后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 已由 `8a30725` 实现，仅 `deepseek/deepseek-flash`、仅离线/Fake Herdr 验证，本项仍 PENDING）；§11 新禁令是 RFC 文本约束，其 enforcement 无证据（待 D2/D3/D4/D7/D8）；零实现代码、零依赖、零公网监听（带 flag 也没有） |
| M6-06 Claude 适配与跨 Harness 真实 E2E | 验收通过 | §12.36：OpenCode leg PASS；§12.44：Codex leg PASS；§12.45：路径 B 关闭；对应提交为本地任务分支提交，不在本仓库对象库（§12.45） | C | Codex 编辑方式 caveat 已由 Owner 接受；`prompt_ack=unknown`；`host_trusted_receipt=false`；DONE 需 human accept；direct-PR 未纳入 |
| M6-07 Claude 适配（由 M6-06 延期） | 验收通过 | §12.47：真实 Claude leg PASS；§12.48：关闭；§12.49：runtime-skill 路径缺口修复。§12.74/§12.75 记录 `2.1.348 (Claude Code)` 的 E1–E8 契约验证，含 real/mock 分栏、协议 7/7 MATCH 与 0 DRIFT。`2.1.353 (Claude Code)` 已完成直接 CLI E1/E2 最小发现复验（§12.76），以及隔离/主项目真实 worker smoke 和 Phase-2 exact 用量采集（§12.81/§12.82），尚未在该版本复跑完整正式成员 E3–E8。§12.86 的 D5-C（`1410941` + M1/L1 补强）精确 pin 两个完整版本字符串，强制 Skill/协议校验并 fail-closed 拒绝未列版本。`cto_d5c_astra` 独立只读复核结论为 CONDITIONAL PASS，M1/L1 已落实。CI run `51048654225` @ `1410941` 4/4 全绿，每个测试腿运行 2548 项核心测试（含跳过项），Skill 145 项与隔离安装器 smoke 145 项均通过。 | C、D、E（CI 测试级） | A4 整体仍 PENDING，D6 真实 Claude cloud transport E2E 与真实云端 attestation contract E2E 仍 PENDING，须独立授权云预算与调用。`event_stream=unknown`、`prompt_ack=unknown`，无 host-trusted receipt。本地 JSONL 为弱信任证据，费用为 estimated，严格账单成本为 NULL。A5 BLOCKED、GAP-7 OPEN、34/34 不变。 |

### 2.6 状态统计（2026-11-29）

| 状态 | 数量 | 项 |
|---|---|---|
| 验收通过（含范围限定） | **34/34** | M2-01、M2-02、M2-03、M2-04、M2-05、M2-06、M2-07、M2-08、M2-09；M3-01、M3-02、M3-03、M3-04、M3-05、M3-06；M4-01、M4-02、M4-03、M4-04、M4-05、M4-06；M5-01、M5-02、M5-03、M5-04、M5-05、M5-06；M6-01、M6-02、M6-03、M6-04、M6-05、M6-06、M6-07 |
| 实现完成 / 未独立验收 | 0 | —（原 M2-01、M2-07、M2-08、M2-09、M5-03 已于 §12.62 登记为验收通过；M2-09/M5-03 的实机与云端残余仍 PENDING，见各行残余列与 §3） |
| PENDING（里程碑层面） | 0 | M5-06 已按 §12.63 模型级试点验收。§12.89 单轮正式 transport 对照不新增里程碑，范围与外部条件见 §3。 |
| proposal-only（里程碑层面） | 0 | —（原 `M6-05` 已按 §12.64 登记为「验收通过（RFC；实施 No change，GAP-7 OPEN）」；RFC **仍是待人类第二方安全评审的 REVIEWED DRAFT**，实施状态为 No change，见 §3） |

合计 34 项。§12.61 轮新增 11 项验收通过（M3-02…M3-06、M4-01…M4-03、M5-05、M6-02、M6-03），此前为 16/34；§12.62 轮再增 5 项（M2-01、M2-07、M2-08、M2-09、M5-03）→ **32/34**；本轮（§12.63/§12.64）再增 2 项（M5-06、M6-05）→ **34/34 已完成验收（含范围限定）**。

**34/34 的确切含义（必读）**：**34/34 指里程碑交付验收**——每一项都有独立 tester PASS、Owner 接受，或在该项自身范围内（M6-05 = proposal-only RFC）的复核结论加 tester PASS；**不代表外部条件已完成**。真实云端 harness E2E/transport（Lane B B3 已实现 scheduled transport 但仅自动化/Fake Herdr 验证）、GitHub Actions / E 级 CI、人类第二方威胁模型评审（GAP-7）、真实 Herdr Harness E2E、CEO ack、真实重启恢复、多机瓶颈与长时运维数据、凭据 custody 设计等**全部仍未完成**，逐条保留在 §3 且一条未删除。历史统计（16/34 → 32/34）保留不删，只做追加；各项状态词与 §12.63/§12.64 及 §9.5/§9.6 行注一致，本表不新增任何范围之外的结论。

**CI 状态更正（2026-11-29，见 §12.65）**：**此前"M2–M6 无 E 级证据"的表述已由 §12.65 更正**——本仓库的 GitHub Actions workflow `CI`（id **`404607146`**，push 全分支 + PR + dispatch）自 **2026-11-02** 起持续运行（首跑 `41461763132` @ `acfe9c9`），并已于 2026-11-29 在 M2–M6 的提交上取得首个四 job 全绿 run **`46279978536`** @ `e98e74b`（`ubuntu-latest/Python 3.10 (M1-07 gate)` **5m02s**、`ubuntu-latest/Python 3.13 (baseline)` **4m41s**、`macos-latest/Python 3.13 (baseline)` **12m26s**、`package` **11s**）。因此本文件 §1 图例 E 行、§3 清单以及 §2.1–§2.5 各行"残余/边界"列中"GitHub Actions 未运行／未验证"的句子，均属各自登记时点的原始记录：**保留不删，但关于 CI 的事实统一以 §12.65 为准**，该项状态记为**已通过（测试级）**——仅覆盖离线 unittest + Skill 套件与打包/安装检查，**不含**真实 Herdr Harness、真实云端 transport 与真实 oMLX/OpenCode 调用，`package` job 亦不发布。**本更正不改变任何里程碑的验收结论**：34/34 的口径与其"仅指里程碑交付验收"的限定不变，其余外部条件仍逐条保留在 §3，一条未删除。**后续说明（2026-12-17，§12.66）**：`46279978536` 仍是已记录的最新 CI 全绿基线（@ `e98e74b`，1845 tests）；它不自动覆盖此后 Lane A–E 提交，本轮未重新查询 CI。

**后续更新（2026-12-17，见 §12.69）**：当前 CI 基线（§12.69）为 run `50017980274` @ `5d2baf4`，4/4 jobs 全绿。三条测试腿各运行 2147 项核心测试和 95 项 Skill 测试，跳过项（7/7/5）不计为证据。仅覆盖离线 unittest、Skill 套件与安装/打包检查，不覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用。`package` 只构建与断言，**不发布**。`main` 未配置 branch protection 或 required status checks，"mandatory" 仅为 workflow 内声明。

**当前状态注（2026-12-17，见 §12.67）**：CEO Protocol 1.1.0 的实际采纳（准备提交 `8edaa2b`；2026-12-17 15:01 CST 运行库 reset、旧库归档 `.teamcraft/archive-20261217T150155-caaa1d18`；15:03 CST 新 CEO 以 `protocol_version=1.1.0` / `protocol_hash=256baa3f…6451` 初始化成功，`receipt_source=assumed_default` 为临时假设、非 host-trusted receipt）不改变 34/34 里程碑验收统计与上表全部状态；真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 PENDING，GAP-7 仍 OPEN，§3 清单一项未删。

## 2.7 Lane A–E 后 2.0 工作流（2026-12-17，见 §12.66、§12.68）

> **口径**：Lane A–E 是 M2–M6 之后的工作流，不属于 34 个里程碑任务，因此不改变 34/34 统计。Lane A–D 已登记独立只读 tester PASS（§12.68），范围分别为 A 自动化/API/Web、B Fake Herdr/注入账本/离线、C 自动化、D 契约/自动化；Lane E 有 CTO 独立只读评审 approve 与隔离实机 harness 账本验证，但不等同于独立 provider 对账或里程碑独立 tester PASS。

| Lane | 登记状态 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| Lane A — Codex 用量计量 | 实现完成，独立只读 tester PASS（仅限自动化/API/Web，§12.68） | `17dd5d1`；`test_harness_usage.py`、`test_usage_view.py`；本轮 19 文件定向 399 passed / 413 subtests 覆盖 | A | Codex rollout 采集器、`usage.session_binding`、`split_strict_advisory`、按 harness/model 分组与 estimated savings（仅 `PriceSnapshot`，无硬编码百分比）；无 provider 账单对账 |
| Lane B — 终结采集、云门禁与决策 | 实现完成，独立只读 tester PASS（§12.68，§12.82 对本轮范围另有独立 PASS） | `73ededc`、`364ce62`、`8276663`、`cbc71f6`、`ea51baa`、`7db42a2`、`67372ff`、`93f857f`、`f716b47`、`b41359e`；§12.82 复跑 176 tests OK，独立 tester 复跑 216/216 OK 并完成 11/11 合成 DAG 复现 | A、B、C、D | 终结采集/final marker、harness 参数化、严格预算/实验、Codex/Claude 云 attestation、路由 argv、scheduler 云预留与 scheduled transport、`cloud-decide`/needs-human（代码保留）。**§12.82 后续更新**：主项目真实 Claude worker 采集在 `b41359e` 的单根分支 DAG/遗留元数据兼容修复后得到 1 条 `exact` 记录，Classic Web 可见。`CLAUDE_COMPATIBLE_VERSIONS` 仍为空、独立 harness 门与 cloud route 门禁关闭。真实云 E2E/token 对账/正式 transport 级对照仍 PENDING；协议 1.1.0 初始化 `receipt_source=assumed_default`，非 host-trusted receipt。 |
| Lane C — Codex 提交后 native 对账 | 实现完成，独立只读 tester PASS（仅限自动化，§12.68） | `930ce22`、`beea156`；`test_collector_p1`、`test_teamctl`、`test_live_codex_usage_fixes`、`test_wake_m209` 等通过；修复轮任务记录称真实 `token_probe3` 采集 29376 total tokens（仅开发记录，NOT VERIFIED，未形成独立隔离验证文档） | A、C（开发记录） | 提交后 `record_worker_native`、`member.native_window/verified/conflict`、Codex 默认 `--no-daemon`、Wake 忽略 `usage.*`、`stage_reconcile` 保留 evidence；真实 Herdr 重启恢复/CEO ack 未完成 |
| Lane D — worker 停稳 Wake | 实现完成，独立只读 tester PASS（仅限契约/自动化，§12.68） | `84688b3`；`test_worker_settled_wake.py`、`test_wake_m209.py` 等通过 | A | 仅 `codex` 符合 watch 条件，仅 `--dispatch-wakes` 的 opt-in 观察循环写 `wake.worker_active` → `watch.worker_settled`（priority 50、每 prompt 投递至多一次）；轮询可能在两轮间漏采短任务，无零漏报保证；首次启用可能扫历史；不产生 WorkerReport/不推进 Task；当前 supervisor `dispatch_wakes: true` 为运行配置事实，不是独立验收；`submitted` ≠ `acknowledged` |
| Lane E — OpenCode reader + 实机验证 + Usage API strict | 实现完成（CTO 独立只读评审 approve + 隔离实机 harness 账本验证；非里程碑独立 tester PASS） | `26ff2eb`、`dd5c937`、`d9fbb7d`、`628348a`、`550bebf`、`d722e52`、`3648f3c`；`.teamcraft/laneE_review.md`（approve）；`.teamcraft/laneE_real_validation.md`（OpenCode 2.4.1 + `deepseek/deepseek-flash`/DeepSeek V4.1 Flash 1214；native `ses_d81d07118ffelY4UF55RY1dJ6u`；2 条 assistant；total 15919 / input 15551 / output 368 / cache 14464；事件链各 1；任务 API exact 15919）；本轮定向套件通过 | A、C（隔离真实 OpenCode；非 E 级） | v1/v2 SQLite 只读 reader（macOS `sandbox-exec`、WAL 零写/资源/路径/fail-closed）、`session_v2`/`session_message`（assistant 五维求和、superset `delta>=0`）、`_PRODUCTION_VERIFIED=True` 已启用；Usage API 与 strict 投影同源，仅有 `worker_report` 自报时降级 `unavailable`/NULL。**残余**：无独立 provider 账单对账（仅 harness 账本一致）；手工 `--opencode-model` 启动 `locality=NULL`；无本地记录不估算 savings；Qwen4/atower/目标模型对账未验证；真实云端 transport 未验证；封存记录 corrupt 时 query unavailable vs budget ConflictError 的 fail-safe 分歧已知（均不返回错误数字） |

**§12.68 验收证据**：见 `.teamcraft/tester_lanes_acceptance.md`。tester PASS 不涵盖生产、真实云端或真实 Herdr 实机验证。CEO 随后独立复跑 19 文件定向套件（399 passed / 413 subtests passed，1 warning，38.84s，exit 0），协议与安装 unittest 96 tests OK。

**§12.66 轮复跑与实机验证引用**：19 文件 Lane A–E / strict 定向套件 **399 passed / 413 subtests passed**（2026-12-17，1 warning，38.97s，exit 0）；全量 `pytest -q -rs` 结果 **2150 passed, 4 skipped, 985 subtests passed**（1 warning，568.62s，exit 0；4 skip 为既有 M606 live-bridge 环境跳过）。Lane E 隔离实机验证数字来自 `.teamcraft/laneE_real_validation.md` 的 2026-12-16 记录，本轮未重跑（未访问当前项目运行库/用户 OpenCode DB、未发起真实模型调用）。

**后续更新（2026-12-18，见 §12.70）**：本地提交 `8a30725 feat: add Claude attestation reader and OpenCode cloud transport adapter` 已实现 **Claude cloud attestation reader（`claude/anthropic`）**、**OpenCode SQLite attestation（`opencode/deepseek`，仅 `deepseek/deepseek-flash`）** 与 **OpenCode cloud scheduled transport adapter**（含 `teamctl providers-probe --attest-claude-rollout PATH` / `--attest-opencode-session ID` CLI）。本地验证证据（CEO 复核）：8 文件定向套件 **183 passed, 374 subtests passed**（15.70s，exit 0）、8 文件 Lane B/transport 定向套件 **195 passed, 162 subtests passed**（23.11s，exit 0）、Python 3.10 unittest **232 tests OK**（26.338s）；新增 `tests/test_claude_attestation.py`、`tests/test_opencode_attestation_db.py`、`tests/test_opencode_cloud.py`。**边界（必读）**：全部仅离线/合成/Fake Herdr/合成 DB 验证，无真实 Claude/OpenCode 云调用、无真实云端 token 对账、无经 TeamCraft transport 的正式 cloud-vs-mixed 对照（仍 **PENDING**）；C1 是待核实的严格输入假设（未读取/验证真实私有 Claude 原生会话格式），`CLAUDE_COMPATIBLE_VERSIONS` 仍为空集合、独立 harness 门仍关闭；OpenCode 仅 `deepseek/deepseek-flash`，部署前需管理员确认无同名 local catalog/provider 命名冲突与配置优先级。本更新不改变 34/34 统计、Lane A–E 状态与任何 PENDING/OPEN 项。

**当前用量与成本范围（2026-12-18，见 §12.71）**

- 按模型合并 OpenRouter 默认快照 `openrouter-2026-12-18`（35 个模型、81 个名称及别名）、项目 `.teamcraft/model_prices.json`、DB 已注册 `PriceSnapshot`，后者优先。覆盖文件损坏时保留 token 事实，停用价格估算并返回 `snapshot_error`。未知用量或费率不补零。
- 冻结证据与 sealed record 自身 locality 优先。回退时 `CLOUD_HARNESSES` 中 codex、claude 一律 cloud，再依次检查保留云组合、项目唯一精确路由、`default_cloud_models()` 的 77 个名称及别名（排除 Qwen4-35B-A3B 家族）。未判定保留 NULL，标签为 `unavailable`。
- 新版与经典控制台均以绿色标 local、蓝色标 cloud。节省面板仅展示可用的本地和云端 tokens、预估节省费用与比例。云端 token 和价格完整且币种一致才估算云费用。避免的云费用与云费用均可用、同币种且合计为正，才返回 `estimated_saved_ratio`（前者占合计的比例），否则返回 null 和原因。
- CEO 当日只读 HTTP 查询得到 0.017936（UI 1.8%），随用量变化。Qwen4 单会话 6,901,922 tokens 仅核对了 harness 账本，未做供应商账单对账，不据此宣称实际收益。真实云端 E2E、云端 token 对账、transport 正式对照仍 **PENDING**，GAP-7 仍 **OPEN**。34/34、Lane A–E 与全部既有边界不变。
- 五组定向测试见 §12.71。CI `50265981760` @ `75107f8` 为 4/4 success（测试级）。任务创建时 `50274366711` @ `749409d` 仅 package success，三条测试腿仍 in_progress。
- **§12.83 后续更新（2026-12-21）**：Classic 与 Next 均提供独立「模型费用」页面，按 canonical 模型组展示默认、项目覆盖与 effective 费率，单位为 USD/1M tokens，并可在项目 `.teamcraft/model_prices.json` 中保存或重置调整，随即重新估算 Usage。默认 `openrouter-2026-12-18` 价格目录与版本本轮未修改。费用仍是 estimated，未做供应商账单对账，主项目覆盖文件不存在且未改。该实现及隔离 E2E 不改变 34/34 或任何 PENDING/OPEN 项。

**首次真实云端验证范围（2026-12-18，见 §12.72）**

- CEO 首次用 `codex/openai/gpt-6.3-astra` 走通真实 rollout attestation、审批、云端预留、scheduled transport、pane 回复和终结采集。Attempt 为 `finished`，Task 为 `verifying` v3。
- 严格预算仅限 input 100000。Task Usage API 两条记录中，显式 zero usage seed 仅提供预算基线。唯一真实记录为 `exact` + `cloud`，input 14255、output 5、total 14260、cache 6272，与 rollout 和 `usage.recorded` 一致。
- 单次只读样本无法证明跨模型、跨 provider 或重复运行稳定性。独立 OpenAI 账单对账、Claude/OpenCode 真实云端 transport 调用及正式 transport 级 cloud-vs-mixed 对照仍 PENDING。GAP-7 仍 OPEN，M2–M6 **34/34** 和 Lane A–E 状态不变，无新增独立 tester PASS。

### A 类任务执行范围（2026-12-18，见 §12.73）

- **A8** 本地提交 `0dd7f07` 新增 `teamctl task-usage-baseline`。仅无 Attempt、无 usage 的任务可首次建立可审计的 `budget_baseline`，重放幂等，未知仍为 NULL。CEO 复跑 173 passed、105 subtests passed。以下样本同时设置输入、输出和成本上限并获批。
- **A3 / A6** OpenCode `deepseek/deepseek-flash`（7659 tokens）、Codex `gpt-6.3-astra` 重复只读（14263）和可写（29033）、`gpt-6.1-terra`（15130）均与原生账本一致，API 返回 `exact` + `cloud`。`gpt-5.6-terra` 未产生真实模型用量记录（仅保留事前 zero baseline）。`usage.collection_finalized` seq 3428 为 `unavailable` / `identity_missing` / `usage_id=null`，不计通过。
- **A1** CI run `50276702095` @ `6725ecd` 已 **4/4 success**（测试级，package、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。本地提交 `0dd7f07` 尚未推送，推送后将触发新 CI，结果待定。
- **A2** `tester_a_tasks` 独立验收 **PASS（离线只读验收）**。复跑 7 个文件的测试（173 passed, 105 subtests passed），核对 6 个 Task 的运行库证据，未重跑真实云调用。A4 PENDING、A5 BLOCKED、A7 部分通过。M2–M6 **34/34**、Lane A–E 和 GAP-7 **OPEN** 不变。

**§12.89 更新（2026-12-23）**

- Task 1（`b7705f6`）已修复恢复后自动推进问题（§12.89）。独立只读 `tester_resume_active` PASS（369/369）。
- `c1eefbe` 支持 `providers-probe --provider-name` 和显式启用的本地 scheduled transport，冻结本地选择且不写 `scheduler.cloud_reserved`。独立只读 `tester_local_sched` PASS。`53c7311` 为探针确认的 OpenCode v2+ 路由及调度启动加入 `--standalone`，避免共享后台忽略 pane 内配置导致本地任务误走云端，v1.x 保持原参数。
- 方案 A 两臂均为 `assumed_default`，无 host-trusted receipt。独立供应商账单对账仍 DEFERRED / ACCEPTED LIMITATION，A5 BLOCKED，A7 部分通过（真实云端触发至人工接管 E2E PENDING），M5-06 真实本地 2-bit 对照 DEFERRED，GAP-7 OPEN，M2–M6 34/34 不变。

## 2.8 Next 运行台 Phase 1–3 与正式 Logo（2026-12-24，见 §12.91）

- **独立只读核验** Phase 1 双主题、抽屉与筛选通过 Web 和 Chrome E2E 154/154、Skill 145/145。Phase 2 实时 SVG 拓扑与活动流通过主测试集 163/163、Skill 145/145、经典 `test_m606_runner` 95/95。
- **Phase 3** 模型目录与角色预设 API、配置中心和角色别名相关核验覆盖后端、Web 与实机 Chrome E2E 187/187（0 跳过）、Skill 152/152。manifest 44/44 一致，严格核心检查通过。深浅主题复拍覆盖全部三个页签与正式 Logo，均无异常。预存的告警路径环境隔离问题与 `relationships.js` 8 处中文已在 §12.92 清理。
- **CI** [方案](WEB_CONSOLE_OPTIMIZATION_PLAN.md)与 Phase 1 的 run `51493387910`、`51501896036` 均为 success。Phase 2 的 `51545224961` 和 Phase 3 的 `51571156600` @ `854eaea` 均为 4/4 success，覆盖 Ubuntu 3.10/3.13、macOS 3.13 与 package。
- **范围** 经典控制台未改动，保持向后兼容。Phase 3 提供预设配置与运行态对照，后续显式启动入口见 §2.9。M2–M6 34/34 不变。A5 BLOCKED，A7 真实云端触发至人工接管 E2E PENDING，M5-06 真实本地 2-bit 对照 DEFERRED，GAP-7 OPEN，独立 provider 账单对账 DEFERRED。

## 2.9 显式角色预设与三项工程债清理（2026-12-25，见 §12.92）

- **实机自举** CEO 以 `teamctl launch --role test --use-role-preset --read-only ...` 启动 `tester_preset_cleanup`，未手动指定 harness 或模型，解析为 `opencode / razer/qwen4-35b-a3b`。预设默认关闭，FIFO 限时拒绝已有回归测试。
- **独立只读核验 PASS** 严格模式 Skill 153/153，环境隔离 29/29。开启 `-W always::ResourceWarning` 后，15 个 Core/CLI/Web/Chrome E2E 模块 313/313（0 跳过），`test_web_m306.py` 23/23，两次均为 0 `ResourceWarning`。Next 关系面板覆盖双语与成员切换。全部 JS 语法检查通过，197 个跟踪 Python 文件 F821/F822 零问题，manifest 44/44 一致。
- **CI** §12.91 文档提交 `12362d9` 的 run `51694029842` 为 success。`aae2a9d` 的 run `51710234330` 登记时 Ubuntu 3.13 package、3.10 M1-07 gate 和 3.13 baseline 均为 success，macOS 3.13 baseline 为 queued。
- **范围** `ceo/cto/dev/design/doc` 的保留云端默认组合仍须审批 Task 并经 `--scheduled-task-id` 调度。经典控制台未改动，M2–M6 34/34 不变。A5 BLOCKED，A7 真实云端触发至人工接管 E2E PENDING，M5-06 真实本地 2-bit 对照 DEFERRED，GAP-7 OPEN，独立 provider 账单对账 DEFERRED。

## 2.10 成员终态、首页动态告警与任务收尾（2026-12-25，见 §12.93）

- **独立只读核验 PASS** CEO 通过角色预设和 `--read-only --task-kind scout --delivery report_only` 实机启动 `tester_lifecycle_alert`。严格模式 Skill 153/153，9 模块联合测试 210/210（含 Chrome 52 成员及动态告警卡片 E2E，0 跳过、0 `ResourceWarning`）。JS 语法检查通过，6 个 Python 文件 F821 零问题，manifest 44/44 一致。
- **Next 实拍** 深浅双主题均排除已完成的 `old_worker`。待确认、阻塞、待验收和失败卡片的脉冲环、呼吸边框与双语提示条无重叠、无 JS 异常。终态成员不脉冲，双语键 428/428 对称。
- **CLI 与清理** `complete --accept-report` 仅委托正式 scout 审批。用户授权并完成在线备份后，55 条白名单任务中 53 条经 `task-cancel` 取消，项目 `verifying` 当时归零。2 条 `released` 成员的 `unknown` Attempt 因身份信息不足未通过恢复核验，原样保留。CEO 任务未变。
- **CI** `d06659f` 的 run `51712770667` 为 success。`b19b079` 的 run `51731411175` 登记时 Linux 3/3 success（package、Ubuntu 3.10 M1-07 gate 和 3.13 baseline），macOS 3.13 baseline 为 `in_progress`。
- **范围** 经典控制台未改动，M4-04 完整交付与 `UNKNOWN` 恢复门禁保持不变。M2–M6 仍为 34/34。A5 BLOCKED，A7 真实云端触发至 `needs_human` E2E PENDING，M5-06 真实本地 2-bit 对照 DEFERRED，GAP-7 OPEN，独立 provider 账单对账 DEFERRED。

## 2.11 项目里程碑工作流与 Next 分页（2026-12-25，见 §12.94）

- **CLI 与 API** `90b1aa6` 已推送至 `origin/main`。支持只读查询、创建和更新里程碑、分配与解绑任务及显式推进就绪。建任务时可原子写入依赖和里程碑归属，普通启动在分屏前完成绑定。解绑请求若指向旧里程碑且任务已改派，返回 409。
- **Next** 「里程碑」页按五组展示十种任务状态，按 `done / (total - cancelled)` 显示进度。「任务依赖」页提供可点击的 SVG 分层图及可筛选任务表。首页保留四张 KPI 卡并增加进度条。
- **独立只读核验 PASS** `tester_milestones` 核验 Core/投影/API/CLI/清单 151/151、严格模式 Skill 153/153、Web 与真实无头 Chrome E2E 60/60。共 364 项，0 失败、0 错误、0 跳过、0 `ResourceWarning`。离线安装清单 44/44 一致，隔离项目 CLI 冒烟 12/12 通过。
- **范围** 经典控制台与协议固定文件未改动。M2–M6 仍为 34/34，既有未闭环项见 §3，本节不新增 CI 结论。

## 2.12 直接工作区结项与 Next 控制台（2026-12-25，见 §12.95）

- **界面与 CI 修复** `9370eae` 调整 USD 显示、导航、拓扑位置、经典控制台入口与六角色配置，修复三项 CI 问题。`tester_ui_polish` PASS 124/124，另通过 15 条真实 Chrome E2E。
- **拓扑与 CI 环境** `66f9847`、`527df03` 恢复 macOS Reduce Motion 下的状态脉冲，补齐 Herdr socket mock。`tester_ci_pulse` PASS 76/76，GitHub Actions run `51756452058` **4/4 全绿**。
- **直接结项** `1e24ef3` 为 `project_root` 的 `ship/scout` 提供只读预检、报告提交、独立复核与租约保护下的幂等验收（`verifying → done`），与 M4 通道互斥。同步 45 个离线核心文件，清单测试 8/8。`tester_direct_done` PASS **648/648**（Core/M2/M4/CLI 353、STRICT_CORE 153、Web/E2E 142），0 跳过、0 `ResourceWarning`。
- **项目实测** 5 个里程碑及待办依赖已入库。经 `direct-review` 和 `direct-accept`，19 个任务转为 `done`，里程碑 30 达到 **14/14（100%）**，里程碑 40 完成 5 项。Next 九列成员表分列展示生命周期与任务状态，55 条取消记录保留终态并区分 47 条「历史归档」和 8 条「放弃执行」。本轮不改变 M2–M6 的 34/34 统计与 §3 边界。

## 2.13 抽屉漂移回归修复与 Wake 降噪（2026-12-25，见 §12.96）

- **抽屉回归修复** `c176279` 新增抽屉遮罩点击关闭与动画，但在入场动画重新引入 `translateX`，导致 CI 5 项 Chrome E2E 超时。`2dea4e7` 将 `drawer-in` / `drawer-in-reduced` 恢复为零位移纯渐入，保留关闭滑出与遮罩动画，补充防回归契约与即时点击 E2E。`tester_drawer_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`）PASS **50/50**（0 跳过），独立 Chrome 159 A/B 实测入场漂移由 560.0px 降至 0.0px。
- **Wake 降噪** `6669b27` 抑制 CEO 自回声 Wake 并新增经审计的 `teamctl wake-dismiss` 命令（`tests/test_wake_noise_dismiss.py`）。
- **CI 与本机结项** GitHub Actions run `51790680894` @ `6c2b56a`（含 `2dea4e7`）已 **4/4 全绿**（`package`、`ubuntu-latest 3.10`、`ubuntu-latest 3.13`、`macos-latest 3.13` 全部 `success`）。本机 3 条可写 Dev 任务经 `direct-review` / `direct-accept` 结项为 `done`，3 条历史只读复核/测试任务关联为 `verifier_task_id` 并按 `historical_archive` 归档。M2–M6 34/34 与 §3 边界不变。

## 2.14 跨机里程碑规划同步（2026-12-25，见 §12.97）

- **CLI 与安全边界** 新增 `teamctl milestone-export` 与 `teamctl milestone-import`，零 Schema 迁移（v17 不变）。采用 `schema_version: 1` 确定性 JSON（仅含 `title/description/status/position`，不含 UUID/任务），NFC 精确大小写匹配，默认保留本地 `status`、`--sync-status` 显式覆盖阶段状态不改任务，不删本地阶段、不解绑任务。`--file` 经 `dir_fd`/`O_NOFOLLOW`/`fstat` 拒绝绝对路径、穿越、`.teamcraft`/`.herdr-team`/`.git`、符号链接、硬链接与 FIFO；导入导出双端拦截敏感文本且 stderr 不回显原文；导出与 `--dry-run` 通过私有隔离快照实现 `.teamcraft/` 零写入（兼容 Python 3.10+ 及活动/checkpoint WAL）；正式导入在 `acquire_lease("milestone-import", 60)` 下单事务幂等执行 `project.milestone.import`。
- **独立只读核验 PASS** `tester_ms_sync_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--standalone`）核验 **0 Critical/High/Medium**：`test_milestone_sync` + `test_teamctl_milestones` **25/25**、回归套件 **124/124**、strict-core Skill **153/153**、本机真实 **CPython 3.10.22** T01–T18 **18/18**、独立子进程 CLI 探针 **59/59**、活动 WAL 零写导出与导出端非 NFC 拒绝探针全过，`ruff check` 与 `git diff --check` 通过。CEO 独立复跑 6 模块 **149/149** + strict-core Skill **153/153** 全绿。
- **范围** 4 个协议固定文件、经典控制台与 `teamcraft/` 核心包未改动；M2–M6 仍为 34/34，§3 边界不变；GitHub Actions run `51798929766` @ `201a13f` 已 **4/4 全绿**（含 `ubuntu-latest / Python 3.10 (M1-07 gate)`）。

## 2.15 拓扑隐藏祖先穿透连线与 Next 里程碑导入/导出界面（2026-12-26，见 §12.98）

- **拓扑穿透连线** `topology.js` / `topology.css` 在默认「仅活跃」模式隐藏已完成/已释放中间成员时，沿 `from_pane_id` 带环路防护向上追溯至最近可见祖先并绘制穿透有向边（`data-bridged="true"`、`.topo-edge-spawn-bridged`、`marker-end="url(#topo-arrow-spawn)"`）；切换「包含历史」后自动恢复直接边且不产生多余捷径。
- **里程碑导入/导出 API 与 UI** 抽取纯标准库 `teamcraft/milestone_sync.py` 并同步离线 bundled core；新增只读 `GET .../milestones/export`、只读预览 `POST .../milestones/import/preview` 与租约保护下单事务幂等 `POST .../milestones/import`（只读控制台不挂载导入路由）；Next「里程碑」页新增「导出规划」与「导入规划（预览变更 → 确认导入，默认保留本地 status）」双语弹窗，`zh`/`en` 537/537 键对称，零危险 DOM sink。
- **独立只读核验与 H-1 修复** `tester_topo_ms_ui_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）核验全部 11 文件功能/安全/契约通过（独立 Node 拓扑探针 9/9、独立 API 安全探针 25/25、strict-core Skill 153/153），并发现 H-1（`tests/test_web_next_drawer.py:59-60` 旧缓存版本号硬编码断言）。修复为通用缓存版本格式校验后，CEO 复跑 9 模块（含真实无头 Chrome E2E）**62/62 OK**、strict-core Skill **153/153 OK**、`ruff check` / `node --check` / `git diff --check` 全绿。
- **范围** 零 Schema 迁移（v17），4 个协议固定文件与经典控制台未改动；M2–M6 34/34 与 §3 边界不变；GitHub Actions run `51885235289` @ `a1f7aee` 已 **4/4 全绿**。

## 2.16 `[OPS-1]` CLI `teamctl` 复用共享 `milestone_sync` 核心（2026-12-26，见 §12.99）

- **单源重构** `.agents/skills/teamcraft/scripts/teamctl.py` 经可选安全导入委托里程碑规划校验、敏感文本拦截、NFC 差异与单事务幂等导入至纯标准库 `teamcraft/milestone_sync.py`（净删 384 行重复代码）；陈旧预 §12.98 bundled core 下 fail-closed 返回 `RUNTIME_REFUSED` 且零写入；保留 CLI 本地安全路径与私有只读快照逻辑。
- **独立只读核验 PASS** `tester_ops1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）判定 **PASS**（0 Critical/High/Medium）：4 模块 **147/147 OK**、strict-core Skill **153/153 OK**、本机真实 **CPython 3.10.22** `test_milestone_sync` **20/20 OK**、陈旧预 §12.98 bundle 零写入探针通过，`ruff check` 与 `git diff --check` 通过。CEO 独立复跑 147/147 + 153/153 全绿。
- **范围** 零 Schema 迁移（v17），4 个协议固定文件、经典控制台与 `teamcraft/` 核心包未改动；M2–M6 34/34 与 §3 边界不变；`962f866` CI run `51896130741` Linux 3/3 `success`（`macos-latest` 因后续推送 `cancel-in-progress` 取消，0 失败）。

## 2.17 `[OPS-2]` 导入流式拦截与 `[UI-1]` 关系面板穿透/图例（2026-12-26，见 §12.100）

- **`[OPS-2]` 流式前置拦截** `teamcraft/api/command.py` 新增 `_read_bounded_milestone_import_request`（`_MAX_MILESTONE_IMPORT_BODY_BYTES = 2_200_000`），`Content-Length` 超限零分块返回 413、chunked 超限流式中断返回 413，近 1 MiB 合法转义 `raw_json` 正常通过，外层非法/未知字段脱敏 422，并对齐 `CommandService` 的 `is_file()` / `resolve().as_uri()`。
- **`[UI-1]` 关系面板与图例** `relationships.js` 新增 `resolveLineage` 支持 1 跳/多跳终态中间祖先穿透与环路防护（终态聚焦保留直接边）；`topology.js` / `topology.css` 补充 `.swatch-spawn-bridged` 穿透谱系图例；`app.js` 双语 539/539 对称；另 `f508650` 放大 Next 表格文字字号（49/49 OK）。
- **独立只读联合核验 PASS** `tester_ops2_ui1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）判定 **PASS**（0 Critical/High/Medium）：9 模块（含全部真实无头 Chrome E2E）**61/61 OK**（30.6s，0 跳过），`node --check` / `ruff check` / `git diff --check` 全绿。CEO 独立复跑 61/61 OK（29.38s）。
- **范围** 零 Schema 迁移（v17），4 个协议固定文件与经典控制台未改动；M2–M6 34/34 与 §3 边界不变；`32e95b1` CI run `51910625903` **4/4 `success`**。

## 2.18 `[UI-2]` 任务依赖页界面内新建任务与前置依赖管理（2026-12-26，见 §12.101）

- **界面内新建与依赖管理** 零后端改动，`teamcraft/api/web/next/app.js` / `style.css` / `index.html`（`?v=20261226c`）在「任务依赖」页及任务抽屉新增 `openCreateTaskModal()`（安全 DOM、内容级稳定 `Idempotency-Key`、可选里程碑归属及局部失败安全提示）与 `openManageDependenciesModal()`（打开实时 `GET /api/v1/tasks/{id}` 取权威版本与状态、对齐 `DEPENDENCY_EDITABLE_STATUSES` 与终态只读、携带 `expected_version` 增删前置依赖并实时刷新 SVG DAG、409 环路与版本冲突内联提示）；双语 **634/634** 对称、零危险 DOM sink。
- **独立只读核验 PASS WITH LOW NOTES** `tester_ui2_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）判定 **PASS WITH LOW NOTES**（0 Critical/High/Medium）：7 必检 + 2 附加模块（含新增 `tests/test_web_next_task_dependencies_ui.py` 真实无头 Chrome E2E）**70/70 OK**，`node --check` / `ruff check` / `git diff --check` 全绿；CEO 收口测试缓存版本正则断言后复跑 7 模块 **44/44 OK**。
- **范围** 零后端改动、零 Schema 迁移（v17），4 个协议固定文件与经典控制台未改动；M2–M6 34/34 与 §3 边界不变；本轮提交推送后将触发新一轮 CI 并解锁 `[QA-1]`。

## 2.19 `[QA-1]` Milestone 80 收官全量独立回归、CI 4/4 全绿与结项（2026-12-26，见 §12.102）

- **`common.cancel` 修复与 CI 全绿** 提交 `ecd98e3` 补齐 `8d1e935` 缺失的 `common.cancel` 双语键与悬挂键防回归断言，GitHub Actions run `51919826566` @ `ecd98e3` **4/4 全部 `success`**（`package`、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。
- **独立只读全量核验 PASS WITH LOW NOTES（交付物零缺陷）** `tester_qa1_qwen4`（OpenCode `omlx/Qwen4-35B-A3B-oQ8e-mtp`，`--task-kind scout`）覆盖 Milestone 80 全部交付物（§12.97–§12.101 + `ecd98e3`）：里程碑/同步链路 **61/61**、Next Phase 1–3 **31/31**、Next Chrome E2E 与契约 **71/71**、`test_teamctl` **115/115**、strict-core Skill **153/153**、本机真实 CPython 3.10.22 **20/20**，合计 **451/451 OK（0 失败、0 跳过）**；静态/安全/运行时 bundled 副本 SHA-256/4 个 hash-pinned 文件/Classic 零改动/线上 `127.0.0.1:8765` 只读探针全部通过。
- **Milestone 80 结项与边界** Milestone 80（`Web Console Next & Ops Hardening`）正式标记为 `completed`；零 Schema 迁移（v17），**M2–M6 34/34** 与 §3 外部未闭环门禁（Milestone 90）全部保持不变。

## 3. 全局 PENDING / 未声称清单

| 项 | 状态 | 依据 | 说明 |
|---|---|---|---|
| 云端正向派发（真实云端 harness E2E） | **§12.88 Claude 单样本受控隔离通过（范围限定）**。历史状态为 §12.73 Codex 与 OpenCode 样本通过，Claude PENDING。§12.72 时 Codex 单样本通过，其余 PENDING。历史状态为 PENDING（路径已实现，仅自动化/Fake Herdr 验证） | §12.27、§12.52、§12.56、§12.58、§12.62、§12.63、**§12.66**、§12.88 | Lane B B3（`93f857f`）已实现 Codex/Claude 的门禁 scheduled transport（`scheduler.cloud_reserved` + `launch --route --scheduled-task-id`）与预算/审批门禁，**取代**旧表述"仓库内无出站云客户端"；但 B3/B4 仅由自动化 + Fake Herdr + 注入账本覆盖，**真实云端 harness E2E 与真实云端 token 对账仍未验证**。OpenCode 无 cloud transport adapter，仍以 `cloud_transport_unavailable` 拒绝（本句为 §12.66 登记时点记录）。**后续更新（2026-12-18，见 §12.70）**：OpenCode cloud transport adapter 已由 `8a30725` 实现（首期仅 `deepseek/deepseek-flash`，仅离线/Fake Herdr/合成 DB 验证）；Claude cloud attestation reader 亦已由该提交实现（C1 为待核实的严格输入假设，`CLAUDE_COMPATIBLE_VERSIONS` 仍为空）；本项状态仍 PENDING。**§12.63 的云端调用不构成该项闭环**：那是经本地 OpenCode CLI provider 直接调云端模型，未经 TeamCraft 派发/transport 路径 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。**§12.73 更新** Codex 扩样与 OpenCode 样本通过，Claude、独立账单与完整人工接管仍未关闭。 **§12.88 更新（2026-12-23）** 首次取得 Claude 真实 scheduled cloud transport 样本，冻结版 `2.1.353` × `anthropic / claude-opus-5-5` × 隔离只读 scout，独立只读 Tester PASS。正式 cloud-vs-mixed 对照后续见 §12.89。A7 真实云端触发至人工接管 E2E 仍 PENDING。 |
| A4 Claude 云端 | **§12.88 Claude 单样本受控隔离通过（范围限定）**。历史状态为 PENDING | §12.73–§12.77、§12.79–§12.87、§12.88 | 旧 C1 对真实格式返回 `ledger_unattributed`。§12.79–§12.82 已完成真实格式 reader、Phase-2 接线与 2.1.353 真实 worker exact 用量采集。§12.85 的 Slice 2 人类安全签字不包含 D5-C 开门或 D6 授权。§12.86 的 D5-C（`1410941` + M1/L1 补强）已精确 pin `2.1.348 (Claude Code)` 与 `2.1.353 (Claude Code)`。前者完成 E1–E8 契约实测，后者完成直接 CLI E1/E2、隔离/主项目真实 worker smoke 与 Phase-2 exact 用量采集，尚未复跑完整正式成员 E3–E8。CTO 独立只读复核为 CONDITIONAL PASS，CI run `51048654225` @ `1410941` 4/4 全绿且每个测试腿运行 2548 项核心测试（含跳过项）。**A4 仍 PENDING**。D6 真实 Claude cloud transport E2E 与真实云端 attestation contract E2E 仍未执行，须独立授权云预算与调用。`event_stream` / `prompt_ack` 为 `unknown`，无 host-trusted receipt。本地 JSONL 为弱信任证据，费用为 estimated，严格账单成本为 NULL。A5 BLOCKED、M5-06 真实本地 2-bit 对照 DEFERRED、独立供应商账单对账 DEFERRED / ACCEPTED LIMITATION、GAP-7 OPEN、34/34 不变。 §12.87 补记两个白名单版本均已完成隔离 E1–E8 正式成员验证。本机探针拒绝自动升级后的 `2.1.355`（`adapter_pending_version_seen`）。Slice 1–3 已完成，**A4 仍 PENDING**。Slice 4（D6 真实 Claude scheduled cloud transport E2E）与真实云端 attestation contract E2E 均未执行，须独立授权云预算与执行范围。 **§12.88 更新（2026-12-23）** 用户单独授权 Slice 4（D6）。仅 `2.1.353 (Claude Code)` × `anthropic / claude-opus-5-5` × 隔离只读 scout 通过。真实探针取得 `ledger_attested`，Phase-2 exact 输入 2、输出 120、合计 122、缓存 13244。独立只读 `tester_a4_d6_razer` PASS，离线 138/138 OK。恢复投递后仍停在 `starting`，本次按状态机推进至 `active` 后完成，Task 1（`b7705f6`）已修复恢复后自动推进问题（§12.89）。`2.1.355` 与 `2.1.357` 仍拒绝，无 host-trusted receipt。费用 $0.005057 仅 estimated，`cost_microunits=NULL`，A5 BLOCKED、独立账单对账 DEFERRED / ACCEPTED LIMITATION、M5-06 真实本地 2-bit DEFERRED、GAP-7 OPEN、M2–M6 34/34 不变。 |
| A5 独立账单 | BLOCKED | §12.73 | 待脱敏账单或 billing API 授权，原生账本核对仅覆盖 Codex/OpenCode |
| A7 人工接管 | 部分通过（恢复路径与 Web Console 表单已补齐） | §12.73、§12.78、§12.82、§12.83 | Core/CLI/API/Web 已实现。Classic 与 Next 表单只在 `needs_human` 启用，以 fresh/当前版本提交 `human_reconcile`，不发送 `attempt_id`。§12.83 的隔离临时项目、SQLite、loopback 后端与真实 headless Chrome 提交 E2E 已通过，覆盖 Classic `blocked`/`ready`、Next `blocked`、stale 409 和非 `needs_human` 边界。真实样本仍为 `needs_human` v2、0 Attempt，未提交或人工恢复。完整人工接管 E2E 和真实云侧 E2E 仍 PENDING。 |
| 正式 cloud-vs-mixed 对照 | TeamCraft transport 级**单轮受控隔离通过（范围限定：§12.89，N=1、8 题、OpenCode v2.6.6 + DeepSeek Flash / Razer Qwen4-35B-A3B）** | §12.29、§12.56、§12.58、§12.63、§12.66、**§12.89** | §12.63 模型级 pilot（cloud 8/8、hybrid 6/8）单独保留。§12.89 由 `tester_task2_audit` 独立只读审计 PASS。全云臂（8 云）与混合臂（2 云、6 本地）各 8/8 PASS，16/16 `exact` 零偏差。答题耗时合计分别为 142.608s 和 157.997s。按 `openrouter-2026-12-18` 费率，云端估算支出从 $0.007108 降至 $0.000912（降低 87.17%）。该比例不含本地电费、GPU 折旧与 SSH 运维成本，严格账单 `cost_microunits=NULL`。单轮结果无统计显著性，不保证普遍生产质量。 |
| Lane A–D 独立 tester 验收 | 分范围 PASS | §12.66、§12.68 | 仅限 §2.7 各行所列范围，真实云端与真实 Herdr 验证仍未完成；Lane E 有 CTO 独立只读评审 approve + 隔离实机 harness 账本验证，但不等同于独立 tester PASS；Lane E 不在本次 tester 验收范围内 |
| OpenCode 独立 provider 账单对账 | 未验证 | §12.66 | Lane E 隔离实机只证明 OpenCode DB/reader/TeamCraft 记录/API 的 harness 账本一致（total 15919 等），**没有独立供应商账单对账**，不得宣称与供应商计费逐 token 一致 |
| 手工 `--opencode-model` locality / Qwen4 对账 | 未验证/限制 | §12.66 | 手工 `--opencode-model` 启动没有冻结 `route.decided` locality，`locality=NULL`（不伪造本地/云端）；无本地记录时 savings 不估价；Qwen4/atower/目标模型真实用量对账未验证 |
| GitHub Actions / E 级 CI | **已通过（测试级）**（2026-12-17；此前"M2–M6 无 E 级证据"的表述已由 §12.65 更正） | §12.69；**§12.65（取证节）**；历史行 §12.7、§12.9、§12.18、§12.21、§12.58、§12.59、§12.63 | 2026-12-17 CI 基线（§12.69）为 run `50017980274` @ `5d2baf4`，4/4 jobs 全绿。三条测试腿各运行 2147 项核心测试和 95 项 Skill 测试，跳过项（7/7/5）不计为证据。CI（workflow `CI`，id **`404607146`**，push 全分支 + PR + dispatch）自 **2026-11-02** 起持续运行（首跑 `41461763132` @ `acfe9c9`）；首个四 job 全绿 run **`46279978536`** @ `e98e74b`：`ubuntu-latest/Python 3.10 (M1-07 gate)` **5m02s**、`ubuntu-latest/Python 3.13 (baseline)` **4m41s**、`macos-latest/Python 3.13 (baseline)` **12m26s**、`package` **11s**；三条 test 腿各 `Ran 1845 tests OK` + Skill 套件 `Ran 95 tests OK`。**范围限定（不得超出）**：仅覆盖**离线 unittest + Skill 套件与打包/安装检查**——M3-06 浏览器 E2E 在 CI 上仍走 **Fake Herdr**，CI **不发起**真实模型请求，故**不代表**真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用；`package` job 只构建与断言、**不发布**；`main` 未配置 branch protection / required status checks（"mandatory" 只是 workflow 内声明）；CI 仍存在 skip（ubuntu 两条腿 7、macOS 腿 5），skip 不计证据。§12.63 的真实云端调用经 OpenCode CLI provider，**不计为 TeamCraft 的 E 级证据**（该口径不变） |
| 第二方威胁评审（GAP-7） | OPEN | §12.58、§12.64 | RFC §6 威胁模型仍为 first-pass；§12.64 的 §6A 是**模型辅助**（`deepseek-flash`，经 OpenCode）对抗评审，**明确不是人类第二方评审**，不解除该 gate；实施前必须完成并处置发现 |
| 远程/多机能力 | No change（proposal-only） | §12.58、§12.64 | 无实现、无网络动作、无公网监听；无满足 D1 重开阈值的持续争用证据，公网监听仍被禁止；§6A 的 17 项发现（9 High/6 Medium/2 Low）只形成 RFC 文本禁令与 D2/D4/D7/D8 gate，**无任何 enforcement 实现或测试证据** |
| 非 Chromium 浏览器 | 未验证 | §12.21 | Safari/Firefox 的 `fetch`-SSE 与 `sessionStorage` 未覆盖 |
| CEO ack | 未发生 | §12.54、§12.62 | `ceo_acknowledged=false`、`acknowledged_seq=0`；runner 级 submitted 不等同业务确认 |
| 推理质量 / 端到端任务质量 | 仅本地实测 | §12.59、§12.56、§12.63 | 探针只证明单次请求拿到非空补全；§12.56 试点为 8 任务 × 2 臂、N=1；§12.59 另有单任务（merge_intervals）复验；§12.63 的 cloud 8/8 与 hybrid 6/8 同为 N=1 且经 OpenCode CLI agent，不构成质量或正确性指标 |
| 真实 Herdr 重启恢复 / 身份漂移 | 部分复现 | §12.53、§12.54、§12.62 | 旧 session 漂移重放在 gate 被拒且零副作用；重启恢复未单列；ack 未发生；M2-09 实机重启恢复/CEO ack 仍 PENDING（§12.62） |
| 真实 GitHub PR | 未运行 | §12.23 | 仅 Fake GitHub + 本地 bare origin；无真实网络/认证证据 |
| 模板真实 Herdr 投递 | 未验证 | §12.55 | CLI 成功路径为 handler/mock 级，未用模板做真实 Herdr prompt 投递 |
| 长时运维数据（GAP-6） | OPEN | §12.58 | RFC 复核范围内无长时数据集 |
| 多机瓶颈数据（GAP-1） | OPEN | §12.58 | 仅有单机 wall/generation/load，无队列深度、利用率或并发遥测 |
| 凭据 custody/rotation（D2） | 未设计 | §12.58 | 远程方案所需 custody 设计未评审，撤销演练未做 |
| 「50%」成本目标 | 目标非承诺 | §9.5、§12.56、§12.63 | 本地试点两臂同分且 mixed 更慢；§12.63 记录的 $0.002832 / 10 次云调用是 provider 自报的**实测支出**，与本地臂协议不同构、不可折算成节省率；仍不作任何收益宣称 |
| 云端预算 / 温度 / 模型 pin 强制 | 未强制 | §12.63 | TeamCraft 未强制云预算（`budget_enforced_by_teamcraft=false`，权威账单在 OpenCode/provider）；云端 temperature 未强制（由 provider/config 默认决定，本地臂为 0.0）；模型版本未 pin（`model_version_pinned=false`，`deepseek/deepseek-flash` 可被 provider 解析到不同底层快照） |
| 云端候选接入主 dispatch | **§12.88 Claude 单样本受控隔离通过（范围限定）**。历史状态为 §12.73 Codex 与 OpenCode 样本通过，Claude PENDING。§12.72 时 Codex 单样本通过，其余 PENDING。历史状态为 已接入云门禁路径（仅自动化/Fake Herdr 验证） | §12.57、§12.63、**§12.66**、§12.88 | 默认本地 Router 仍仅本地 `opencode`；Lane B B1/B3 经 `providers-probe`/`ledger_attested`、catalog 匹配与 `cloud-decide` 审批将 Codex/Claude 云候选接入 scheduler 的 `scheduler.cloud_reserved`/scheduled transport 路径（OpenCode 无 adapter——后续更新 2026-12-18，见 §12.70：OpenCode cloud transport adapter 已由 `8a30725` 实现，仅 `deepseek/deepseek-flash`、仅离线/Fake Herdr/合成 DB 验证）；真实云端 E2E 未验证；§12.63 的 pilot 云端 provider 快照为 `pilot_catalog` 构造（`snapshot_is_probe=false`），不是能力探针结果 **后续更新（2026-12-18，见 §12.72）**：仅 `codex/openai/gpt-6.3-astra` 单样本通过真实云端 transport E2E 与 rollout 账本核对，其余云端验证仍 PENDING。**§12.73 更新** Codex 扩样与 OpenCode 样本通过，Claude、独立账单与完整人工接管仍未关闭。 **§12.88 更新（2026-12-23）** Claude `2.1.353` 与 `anthropic / claude-opus-5-5` 经审批、路由、预留后启动隔离只读 scout。人工确认 folder trust 后复用原 Attempt，收到 `CLAUDE_CLOUD_SCOUT_OK`，重复 launch 仅 inspect，独立只读 Tester 确认无重复派发。默认本地 Router 不变。 |

## 4. 复验命令（含最近数字）

| 命令 | 最近记录于 | §12.x 数字 | 本次复跑 / 备注 |
|---|---|---|---|
| `.teamcraft/venv/bin/python -m pytest <19 个 Lane A–E/strict 测试文件> -q` | §12.66 | 19 文件定向套件 **399 passed / 413 subtests** | 2026-12-17 本次复跑 **399 passed, 413 subtests passed**（1 warning，38.97s，exit 0）；文件清单见 §12.66 |
| `.teamcraft/venv/bin/python -m pytest -q -rs` | §12.66 | **2150 passed / 4 skipped / 985 subtests passed** | 2026-12-17 本次复跑：**2150 passed, 4 skipped, 985 subtests passed**（1 warning，568.62s，exit 0）；4 skip 均为既有 M606 live-bridge 环境跳过；不发起真实模型请求，未读取用户 OpenCode 真实 DB |
| `python3 -B -m unittest discover -s tests` | §12.59 | **Ran 1784, OK（4 skipped）** | 本次复跑 **Ran 1784, OK（skipped=4），exit 0，504.207s**；与 §12.59 一致 |
| `python3 -B -m unittest discover -s tests`（§12.63 口径） | §12.63 | 开发者报告 **1845 tests**；tester pytest **1841 passed / 4 skipped（+724 subtests）** | 本节撰写者两次独立复跑 **Ran 1845, OK（skipped=4）**，exit 0（**482.252s**、**445.034s**）；与 §12.63 一致（1841+4=1845，两种 runner 口径同一集合） |
| `python3 -B -m unittest discover -s tests -p 'test_m506_pilot.py'` | §12.63 | 83 | 本次复跑 **83 OK，exit 0，1.563s**（tester pytest 记录 83 passed + 57 subtests，同集合） |
| `python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -p 'test_*.py'` | §12.55、§12.34、§12.48 | 95 passed（+53 subtests） | 本次复跑 **95 OK，exit 0，10.561s** |
| `python3 -B -m unittest discover -s tests -p 'test_dispatch_routing_m502.py'` | §12.57 | 17 | 本次复跑 **17 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_teamctl.py'` | §12.57 | 34 | 本次复跑 **34 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_providers_m501.py'` | §12.51 | 25 | 本次复跑 **25 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_router_m502.py'` | §12.51 | 17 | 本次复跑 **17 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_providers_inference.py'` | §12.59 | 20 | 本次复跑 **20 OK** |
| `python3 scripts/m506_pilot.py --dry-run` | §12.56 | 计划哈希 `a1504ce0…`；两次一致 | 本次两次运行输出逐字节相同，SHA-256 `a1504ce0d9c8964aa627cf8d369b8dee177cf9ff1d2666a05bfed3d710d88dff` |
| `python3 scripts/m506_pilot.py --run --arms cloud,hybrid --output <dir>` | §12.63 | cloud **8/8 / wall 23.627s / $0.002482**；hybrid **6/8 / wall 468.948s / $0.000350 / 截断 2**；totals **local 6 / cloud 10 / $0.002832** | 本次**未复跑**：会经本地 OpenCode CLI 向云端发起真实调用并产生真实费用，而 TeamCraft **未强制预算**（`budget_enforced_by_teamcraft=false`），复跑须操作者明确批准。替代核验：最终轮 `harness_sha256=38b949b992328437b63978843e07c9e5cd2e4fa8d44f1d51bede0061913af3e4` 与工作树 `scripts/m506_pilot.py` 逐字节一致、`tasks_sha256=c677b60c…` 与 `scripts/m506_tasks.json` 一致；arm 级成本相加 $0.002482+$0.000350=$0.002832 与 totals 一致（原始 per-step 求和 0.002832090，差 9e-08 < 1e-6） |
| `teamctl providers-probe --harness opencode --inference --inference-model <id>` | §12.59 | HTTP 200 / `finish_reason=stop` / `content="OK"`；CEO 复跑 digest `e9cca326b038`（oQ4e）、`ef62bed5dd7e`（4bit） | 本次未复跑（会发起真实推理请求）；不覆盖 §12.59 |
| `python3 -m teamcraft.templates list` | §12.55（模板接线） | 该命令本身无 §12.x 数字 | 本次复跑 exit 0：`no template config store ... nothing stored`（当前工作树无模板 store） |
| `gh run view 46279978536`（及配套只读 API 查询） | §12.65 | 4/4 jobs success——`ubuntu-latest/Python 3.10 (M1-07 gate)` **5m02s**、`ubuntu-latest/Python 3.13 (baseline)` **4m41s**、`macos-latest/Python 3.13 (baseline)` **12m26s**、`package (ubuntu-latest, Python 3.13)` **11s**；三条 test 腿 `Ran 1845 tests OK`（skipped=7/7/5）+ Skill `Ran 95 tests OK` | 本次 CI 取证方式（只读，未改 workflow）：`gh run list --workflow=CI`、`gh run view <run> --json jobs,conclusion,…`、`gh run view <run> --log` / `--log-failed`、`gh api repos/<owner>/<repo>/actions/workflows/404607146/runs`（累计 126 次运行，首跑 `41461763132`）、`gh api …/branches/main/protection`（返回 `Branch not protected`）。数字取自 GitHub API 的**当时状态**，属外部系统证据；本轮**未**为此复跑本地套件 |
| GitHub Actions run `50017980274` @ `5d2baf4` | §12.69 | 4/4 jobs success，三条测试腿各 2147 项核心测试（skipped=7/7/5）及 95 项 Skill 测试，安装烟测各复跑 95 项 Skill 测试 | 仅登记已核实结果，跳过项不计证据。`package` 构建 teamcraft-0.2.1，未发布 |

**数字口径说明**：

- 全量测试数最新口径见 §12.66 轮（**2150 passed, 4 skipped, 985 subtests passed**，1 warning，568.62s，exit 0）；§12.63 轮的 **1845 tests**（开发者报告 1845；tester pytest 1841 passed / 4 skipped + 724 subtests；本节撰写者两次复跑 Ran 1845, OK (skipped=4)）是更早时点的登记，保留不删、不互相覆盖；§12.61 的 **1816 passed / 4 skipped** 与 §12.59 的 **1784** 同理。
- 复跑数字与 §12.x 不同时，只能写「本次复跑 X（见上表）」并说明差异，不覆盖 §12.x。
- 本次未发起真实 oMLX 推理请求；`test_providers_inference.py` 以本地 loopback 模拟服务器覆盖探针契约，不能替代 §12.59 的真实推理复跑。本次亦未复跑 §12.63 的云端臂（会产生真实费用且无 TeamCraft 预算强制），未重跑 §12.66 的隔离 OpenCode 实机验证（需另行授权、会调用真实模型并写入隔离项目库）。
- **§12.63 的云端/混合数字必须连同其六条限制一并引用**（经本地 OpenCode CLI provider 而非 TeamCraft transport、TeamCraft 未强制预算、云端温度未强制、模型版本未 pin、N=1 无统计显著性、与 §12.56 不同构），且**不得**与 §12.56 本地两臂数字相减、比倍率或换算节省率；同日凌晨的早期轮 `T100531Z`（harness `f806a039…`）已被最终轮取代，只作历史。

## 5. 未验证 / 不适用声明

本摘要不替代 §12.x 的完整限制声明。它只把 §9.5/§9.6 行与 §12.x 登记整理为表格，**不新增验收判断，也不改变任何 PENDING 状态**。所有标为 `PENDING`、`proposal-only`、`未验证`、`OPEN` 或「未发生」的项，在取得新的、可复核的 §12.x 证据之前，不得被表述为通过、可用或已批准实施。真实云端 harness E2E 仅限 §12.72、§12.73、§12.88、§12.89 所列样本，正式 cloud-vs-mixed 对照仅限 §12.89 单轮。本文不声称远程/多机能力、第二方威胁评审或推理质量指标已经成立；**GitHub Actions / E 级 CI 已由 §12.65 更正并登记为「已通过（测试级）」**（首个全绿 run `46279978536` @ `e98e74b`），但本文**仍不声称** CI 覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用，也不声称已发布制品；M6-05 的 RFC 仍是待第二方安全评审的 REVIEWED DRAFT，任何实现之前均需重新履行 §12.58 的四条件重开清单。

2026-12-17 CI 基线（§12.69）为 run `50017980274` @ `5d2baf4`，4/4 jobs 全绿。三条测试腿各运行 2147 项核心测试和 95 项 Skill 测试，跳过项（7/7/5）不计为证据。仅覆盖离线 unittest、Skill 套件与安装/打包检查，不覆盖真实 Herdr Harness、真实云端 transport 或真实 oMLX/OpenCode 调用。`package` 只构建与断言，**不发布**。`main` 未配置 branch protection 或 required status checks，"mandatory" 仅为 workflow 内声明。

**§12.73 A1 更新（2026-12-18）** CI run `50276702095` @ `6725ecd` 已 **4/4 success**（测试级，package、Ubuntu 3.10、Ubuntu 3.13、macOS 3.13）。本地提交 `0dd7f07` 尚未推送，推送后将触发新 CI，结果待定。

**§12.66 轮的范围限定（2026-12-17）**：Lane A–E 是后 2.0 工作流，不并入 M2–M6 34/34 统计。Lane B B3 已实现 Codex/Claude 的门禁 scheduled cloud transport，但仅有自动化/Fake Herdr/注入账本证据，**真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 PENDING**；OpenCode 无 cloud transport adapter。Lane E 的隔离实机（OpenCode 2.4.1 + DeepSeek V4.1 Flash 1214，2 条 assistant，total 15919 / input 15551 / output 368 / cache 14464）只证明 **harness 账本一致**，**没有独立 provider 账单对账**；手工 `--opencode-model` 启动 `locality=NULL`；Qwen4/atower/目标模型对账未验证。Protocol 1.1.0 仍待授权后的 CEO reset/reinit；GAP-7 仍 OPEN；Lane A–D 未登记独立 tester PASS；后续 Lane A–E 提交未取得新的 CI 全绿记录（最新已记录仍是 §12.65 的 run `46279978536` @ `e98e74b`）。**后续更新（2026-12-17，见 §12.67）**：Protocol 1.1.0 已由 `8edaa2b` 准备，并在 2026-12-17 15:01（CST）运行库 reset（旧库归档 `.teamcraft/archive-20261217T150155-caaa1d18`）后，于 15:03（CST）由新 CEO 初始化成功（`state=initialized`、`protocol_version=1.1.0`、`protocol_hash=256baa3f…6451`、`runtime_skill_hash=087f6c8b…c08c`、`snapshot_digest=ba059e4d…7f9c`、`identity_mode=native`）并 pin 住生效；初始化的 `receipt_source=assumed_default` 是临时假设、**不是** host-trusted receipt。原 §12.66 轮“仍待授权后的 CEO reset/reinit”为其时点记录、保留不改；真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 PENDING，GAP-7 仍 OPEN，其余 PENDING/OPEN 项不变。**后续更新（2026-12-17，见 §12.68）**：Lane A–D 已按 §2.7 所列范围登记独立只读 tester PASS。**后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。**后续更新（2026-12-18，见 §12.70）**：Claude attestation reader 与 OpenCode cloud transport adapter 已由 `8a30725` 实现（仅离线/合成/Fake Herdr 验证；OpenCode 仅 `deepseek/deepseek-flash`；C1 未证实、`CLAUDE_COMPATIBLE_VERSIONS` 仍为空）；原句“OpenCode 无 cloud transport adapter”为 §12.66 登记时点记录，保留不改；真实云端 harness E2E、真实云端 token 对账、经 TeamCraft transport 的正式 cloud-vs-mixed 对照仍 PENDING，GAP-7 仍 OPEN，其余 PENDING/OPEN 项不变。

**§12.63/§12.64 轮的范围限定**：本节两项登记只记录已发生的事实——M5-06 新增 `cloud`/`hybrid` 臂并**经本地 OpenCode CLI provider** 完成真实云端模型级对照（不是 TeamCraft 云端 transport、TeamCraft 未强制预算、云端温度未强制、模型版本未 pin、与 §12.56 本地臂不可直接比较、N=1），以及 M6-05 §6A 的**模型辅助**对抗评审（reviewer `deepseek-flash`，**不是人类第二方安全评审**，**GAP-7 仍 OPEN**，结论仍为 **No change / No public listener**）。二者均不改变任何 PENDING/OPEN 状态，也不新增实现、监听、依赖或凭据。**「34/34 已完成验收（含范围限定）」指里程碑交付验收**——每项在其自身范围内取得独立 tester PASS 或 Owner 接受；**不代表外部条件已完成**：真实云端 harness E2E/transport（Lane B B3 已实现 Codex/Claude scheduled transport 但仅自动化/Fake Herdr 验证，OpenCode 无 adapter）、经 transport 的正式 cloud-vs-mixed 对照、GitHub Actions / E 级 CI、人类第二方威胁模型评审（GAP-7）、真实 Herdr Harness E2E、CEO ack、真实重启恢复、多机瓶颈与长时运维数据、凭据 custody 设计与撤销演练等仍未完成，逐条保留于 §3，一条未删除。清单中的 **GitHub Actions / E 级 CI 一项已由 §12.65 更正为「已通过（测试级）」**（green run `46279978536` @ `e98e74b`，4/4 jobs）——引用该项时必须连同其范围限定一并引用：仅覆盖离线 unittest + Skill 套件与打包/安装检查，**不含**真实 Herdr Harness、真实云端 transport 与真实 oMLX/OpenCode 调用，`package` job 不发布，且 `main` 未配置 required status checks。**后续更新（2026-12-17，见 §12.69）**：run `50017980274` @ `5d2baf4` 已取得 4/4 全绿，仅限测试级证据。**后续更新（2026-12-18，见 §12.70）**：OpenCode cloud transport adapter 已由 `8a30725` 实现（仅 `deepseek/deepseek-flash`、仅离线/Fake Herdr 验证），上文“OpenCode 无 adapter”为登记时点记录、保留不改；真实云端 harness E2E/transport 与经 transport 的正式对照仍 PENDING，其余状态不变。
