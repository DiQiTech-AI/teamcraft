# TeamCraft 2.0 整体验收总结（M2–M6）

- **截至**：2026-11-29
- **证据基准**：`doc/TEAMCRAFT_2_0_M0_REVIEW.md` §9.5/§9.6 与 §12.x；最新登记以 §12.58（M6-05 RFC 复核）、§12.59（真实 oMLX 推理端到端）、§12.61（M3/M4/M5-05/M6-02/M6-03 验收补齐）与 §12.62（M2 补齐、M5-03 验收与 M3-05 徽标修复）为准。
- **覆盖范围**：M2–M6 共 34 个任务项（M2 9 项、M3 6 项、M4 6 项、M5 6 项、M6 7 项）。M1 不在本表展开，见 §9.1 与 §12.x。
- **口径声明**：本文档是汇总，不产生新结论。结论列只转述 §9.x 行文或 §12.x 登记；与 §12.x 冲突时以 §12.x 为准。本文档位置另见 §12.60。

**状态词说明（仅用于本表，不改变 §9.x/§12.x 原文）**：§9.x 已明确标注的实现状态优先采用（如「实现完成」）；「任务完成」按 `实现完成` 记，延期项留在「残余/边界」列；有「独立验收 PASS」「用户验收通过」「功能验收通过」「完成并关闭」「关闭登记」依据，或经 §12.61/§12.62 登记为 PASS/Owner 接受的，记为 `验收通过`；写「实现任务完成/登记完成」且同时注明实机未验证、或没有独立验收登记的，记为 `实现完成（未独立验收）`；M5-06 的正式对照记为 `PENDING`；M6-05 的 RFC 记为 `proposal-only`。关闭、延期与实机验证缺口在「残余/边界」列保留原文事实。

## 1. 验证等级图例

| 等级 | 含义 | 当前证据状况 |
|---|---|---|
| **A** | 单元/契约测试（离线） | 各里程碑定向与全量回归；不启动真实外部系统 |
| **B** | 真实本地进程/HTTP/SQLite（loopback、临时项目根） | M3-01/M3-05 loopback HTTP、M4-05/M4-06 本地 Git、M5-01 推理探针、M5-06 本地试点 |
| **C** | 真实本地 Harness（Herdr pane、OpenCode/Codex/Claude CLI） | M5-02/M5-03 真实 pane、M6-06/M6-07 真实 local-only leg |
| **D** | 真实浏览器（Chromium） | M3-06 无头 Chrome、M6-01 真实 Chromium |
| **E** | 真实云 / CI | M1 历史 GitHub Actions 有 E 级证据（run 41466544296 @ d7fddcd、41779790463 @ 6638341，见 §12.7/§12.9）；M2–M6 本轮验收无 E 级证据（仓库无出站云客户端，GitHub Actions 未在本工作树运行） |

## 2. 里程碑验收表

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
| M5-02 确定性 Router | 验收通过 | §12.51：router 17 PASS；§12.57：接入主 dispatch（17 + teamctl 34、全量 1764）与本机 E2E | A、C | 仅 `--kind opencode`；provider 名须与快照精确一致；快照 TTL 竞态；无云端候选 |
| M5-03 有界失败升级、CEO Wake 与预算 | 验收通过（本地范围） | §12.52：25/29；§12.53：32/30、全量 1647；§12.54：runner 级 `submitted`；§12.62：PASS（本地范围）——`test_wake_m503.py` + `test_escalation_m503.py`；预算/升级/UNKNOWN/NULL 语义（2026-11-29） | A、C | **PENDING**：云端正向派发（§12.62）；CEO ack 未发生；升级粒度为 Wake 级；其余 3 个 wake 保持 pending |
| M5-04 Usage 数据与价格来源 | 验收通过 | §12.28：用户验收；90 定向与回归通过 | A | 逐次 Wake 用量账本待后续；缺失 Token/费用/耗时保持 NULL |
| M5-05 用量/成本 UI | 验收通过 | §12.61：Owner 接受（§12.50 复核 + 本轮无回归）：API 8/8 + web 12/12；原始 DB 非空和 360 = API 360（含 1 NULL），NULL 不显示 0；失败尝试计入；`event_id` 可追；wake 2=2；范围仍限静态源码核验 | A | 真实 Herdr 未运行；图表精度与大量明细查询边界未实测 |
| M5-06 对照实验 | PENDING | §12.29：工具验收 90 + 8 subtests；§12.56：本地试点两臂各 6/8 | A、B | 正式 cloud-vs-mixed 对照 PENDING；无云端臂、N=1、单机；mixed 更慢 +108.2s；「50%」仅目标非承诺 |

### 2.5 M6 — UX Polish / Optional

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M6-01 只读 DAG 可视化 | 验收通过 | §12.30：26 DAG 定向 + 20 相邻；真实 Chromium 验证 | A、D | 未引入 React Flow（原生 SVG）；大图性能未实测 |
| M6-02 Diff/验证/时间线页面 | 验收通过 | §12.61：Owner 接受（§12.50 复核 + 本轮无回归）：`test_web_m602` 17/17；仅 `textContent`、无危险 sink、无原始下载路由、大日志/二进制有提示、commit/evidence 关联在；范围仍限静态源码核验 | A | 静态源码核验；无真实 Herdr；未做真实浏览器交互复验 |
| M6-03 脱敏诊断包 | 验收通过 | §12.61：两轮修复后 PASS；`test_diagnostics_m603.py` 53 OK（CEO 复跑）；全量 1816 passed / 4 skipped；失败注入零残留、并发导出单包；原证据见 §12.31 | A | 含字面转义引号的凭据尾部可能逃逸（需凭据本身带引号；可用 `secrets=` 精确擦除）；未闭合短引号原样；未加引号 <8 字符不脱敏（既定）；`token: Bearer "abc"` 输出孤立引号/双 marker（观感）；进程崩溃可能留 staging 残渣；rename 后无目录 fsync；并发导出失败方报错而非合并；CLI/HTTP 入口接入未在本轮登记 |
| M6-04 模板与个人偏好 | 验收通过 | §12.50：50 定向；§12.55：运行时接线 31 + 20 subtests、全量 1674、Skill 95；独立 tester PASS | A | 真实 Herdr 模板投递未验证；bundle 需 `scripts/install.sh` 刷新；既有 brief 不可变 |
| M6-05 远程/多机独立 RFC | proposal-only | RFC 更新见 §12.58（随本次提交入库；复核基线 `85845de`）；REVIEWED DRAFT；**No change / No public listener** | —（文档） | GAP-1/GAP-6/GAP-7 OPEN；GAP-4 云派发 PENDING；第二方评审前不实施，零代码/零监听 |
| M6-06 Claude 适配与跨 Harness 真实 E2E | 验收通过 | §12.36：OpenCode leg PASS；§12.44：Codex leg PASS；§12.45：路径 B 关闭；对应提交为本地任务分支提交，不在本仓库对象库（§12.45） | C | Codex 编辑方式 caveat 已由 Owner 接受；`prompt_ack=unknown`；`host_trusted_receipt=false`；DONE 需 human accept；direct-PR 未纳入 |
| M6-07 Claude 适配（由 M6-06 延期） | 验收通过 | §12.47：真实 Claude leg PASS（本地任务分支提交，不在本仓库对象库，§12.45）；§12.48：关闭；§12.49：runtime-skill 路径缺口修复 | C | Claude Code 2.1.332 + 本地 oMLX Claude API（非云端）；`prompt_ack=unknown`；`host_trusted_receipt=false` |

### 2.6 状态统计（2026-11-29）

| 状态 | 数量 | 项 |
|---|---|---|
| 验收通过 | **32/34** | M2-01、M2-02、M2-03、M2-04、M2-05、M2-06、M2-07、M2-08、M2-09；M3-01、M3-02、M3-03、M3-04、M3-05、M3-06；M4-01、M4-02、M4-03、M4-04、M4-05、M4-06；M5-01、M5-02、M5-03、M5-04、M5-05；M6-01、M6-02、M6-03、M6-04、M6-06、M6-07 |
| 实现完成 / 未独立验收 | 0 | —（原 M2-01、M2-07、M2-08、M2-09、M5-03 已于 §12.62 登记为验收通过；M2-09/M5-03 的实机与云端残余仍 PENDING，见下表各行残余列与 §3） |
| PENDING | 1 | M5-06 |
| proposal-only | 1 | M6-05 |

合计 34 项。本轮新增 11 项验收通过（M3-02…M3-06、M4-01…M4-03、M5-05、M6-02、M6-03），此前为 16/34；各项状态词与 §12.61 及 §9.x 行注一致，本表不新增结论。§12.62 轮再增 5 项验收通过（M2-01、M2-07、M2-08、M2-09、M5-03），现为 **32/34**；剩余 `M5-06`（PENDING）与 `M6-05`（proposal-only），各项状态词与 §12.62 及 §9.x 行注一致，本表不新增结论。

## 3. 全局 PENDING / 未声称清单

| 项 | 状态 | 依据 | 说明 |
|---|---|---|---|
| 云端正向派发 | PENDING | §12.27、§12.52、§12.56、§12.58、§12.62 | 仓库内无出站云客户端；scheduler 报 `cloud_transport_unavailable` |
| 正式 cloud-vs-mixed 对照 | PENDING | §12.29、§12.56、§12.58 | 仅有本地试点（两臂各 6/8），无云端臂；不得据此宣称收益 |
| GitHub Actions / E 级 CI | M2–M6 无 E 级证据 | §12.7、§12.9、§12.18、§12.21、§12.58、§12.59 | M1 历史 GitHub Actions 有 E 级证据（run 41466544296 @ d7fddcd、41779790463 @ 6638341，见 §12.7/§12.9）；M2–M6 本轮验收无 E 级证据 |
| 第二方威胁评审（GAP-7） | OPEN | §12.58 | RFC §6 威胁模型仍为 first-pass；实施前必须完成 |
| 远程/多机能力 | No change（proposal-only） | §12.58 | 无实现、无网络动作、无公网监听；无满足 D1 重开阈值的持续争用证据，公网监听仍被禁止 |
| 非 Chromium 浏览器 | 未验证 | §12.21 | Safari/Firefox 的 `fetch`-SSE 与 `sessionStorage` 未覆盖 |
| CEO ack | 未发生 | §12.54、§12.62 | `ceo_acknowledged=false`、`acknowledged_seq=0`；runner 级 submitted 不等同业务确认 |
| 推理质量 / 端到端任务质量 | 仅本地实测 | §12.59 | 探针只证明单次请求拿到非空补全；§12.56 试点为 8 任务 × 2 臂、N=1；§12.59 另有单任务（merge_intervals）复验；不构成质量或正确性指标 |
| 真实 Herdr 重启恢复 / 身份漂移 | 部分复现 | §12.53、§12.54、§12.62 | 旧 session 漂移重放在 gate 被拒且零副作用；重启恢复未单列；ack 未发生；M2-09 实机重启恢复/CEO ack 仍 PENDING（§12.62） |
| 真实 GitHub PR | 未运行 | §12.23 | 仅 Fake GitHub + 本地 bare origin；无真实网络/认证证据 |
| 模板真实 Herdr 投递 | 未验证 | §12.55 | CLI 成功路径为 handler/mock 级，未用模板做真实 Herdr prompt 投递 |
| 长时运维数据（GAP-6） | OPEN | §12.58 | RFC 复核范围内无长时数据集 |
| 多机瓶颈数据（GAP-1） | OPEN | §12.58 | 仅有单机 wall/generation/load，无队列深度、利用率或并发遥测 |
| 凭据 custody/rotation（D2） | 未设计 | §12.58 | 远程方案所需 custody 设计未评审，撤销演练未做 |
| 「50%」成本目标 | 目标非承诺 | §9.5、§12.56 | 本地试点两臂同分且 mixed 更慢；不作收益宣称 |

## 4. 复验命令（含最近数字）

| 命令 | 最近记录于 | §12.x 数字 | 本次复跑 / 备注 |
|---|---|---|---|
| `python3 -B -m unittest discover -s tests` | §12.59 | **Ran 1784, OK（4 skipped）** | 本次复跑 **Ran 1784, OK（skipped=4），exit 0，504.207s**；与 §12.59 一致 |
| `python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -p 'test_*.py'` | §12.55、§12.34、§12.48 | 95 passed（+53 subtests） | 本次复跑 **95 OK，exit 0，10.561s** |
| `python3 -B -m unittest discover -s tests -p 'test_dispatch_routing_m502.py'` | §12.57 | 17 | 本次复跑 **17 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_teamctl.py'` | §12.57 | 34 | 本次复跑 **34 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_providers_m501.py'` | §12.51 | 25 | 本次复跑 **25 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_router_m502.py'` | §12.51 | 17 | 本次复跑 **17 OK** |
| `python3 -B -m unittest discover -s tests -p 'test_providers_inference.py'` | §12.59 | 20 | 本次复跑 **20 OK** |
| `python3 scripts/m506_pilot.py --dry-run` | §12.56 | 计划哈希 `a1504ce0…`；两次一致 | 本次两次运行输出逐字节相同，SHA-256 `a1504ce0d9c8964aa627cf8d369b8dee177cf9ff1d2666a05bfed3d710d88dff` |
| `teamctl providers-probe --harness opencode --inference --inference-model <id>` | §12.59 | HTTP 200 / `finish_reason=stop` / `content="OK"`；CEO 复跑 digest `e9cca326b038`（oQ4e）、`ef62bed5dd7e`（4bit） | 本次未复跑（会发起真实推理请求）；不覆盖 §12.59 |
| `python3 -m teamcraft.templates list` | §12.55（模板接线） | 该命令本身无 §12.x 数字 | 本次复跑 exit 0：`no template config store ... nothing stored`（当前工作树无模板 store） |

**数字口径说明**：

- 全量测试数以 §12.61 正文登记的 **1816 passed / 4 skipped** 为准（M6-03 两轮修复后的最新登记）；上表 1784 为 §12.59 同期的历史复跑记录，两者是不同时点的登记，不互相覆盖。
- 复跑数字与 §12.x 不同时，只能写「本次复跑 X（见上表）」并说明差异，不覆盖 §12.x。
- 本次未发起真实 oMLX 推理请求；`test_providers_inference.py` 以本地 loopback 模拟服务器覆盖探针契约，不能替代 §12.59 的真实推理复跑。

## 5. 未验证 / 不适用声明

本摘要不替代 §12.x 的完整限制声明。它只把 §9.5/§9.6 行与 §12.x 登记整理为表格，**不新增验收判断，也不改变任何 PENDING 状态**。所有标为 `PENDING`、`proposal-only`、`未验证`、`OPEN` 或「未发生」的项，在取得新的、可复核的 §12.x 证据之前，不得被表述为通过、可用或已批准实施。特别是：本文不声称云端派发、正式 cloud-vs-mixed 对照、M2–M6 的 GitHub Actions、远程/多机能力、第二方威胁评审或推理质量指标已经成立；M6-05 的 RFC 仍是待第二方安全评审的 REVIEWED DRAFT，任何实现之前均需重新履行 §12.58 的四条件重开清单。
