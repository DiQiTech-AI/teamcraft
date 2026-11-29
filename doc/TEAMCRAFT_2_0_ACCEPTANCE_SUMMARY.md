# TeamCraft 2.0 整体验收总结（M2–M6）

- **截至**：2026-11-29
- **证据基准**：`doc/TEAMCRAFT_2_0_M0_REVIEW.md` §9.5/§9.6 与 §12.x；最新登记以 §12.58（M6-05 RFC 复核）与 §12.59（真实 oMLX 推理端到端）为准。
- **覆盖范围**：M2–M6 共 34 个任务项（M2 9 项、M3 6 项、M4 6 项、M5 6 项、M6 7 项）。M1 不在本表展开，见 §9.1 与 §12.x。
- **口径声明**：本文档是汇总，不产生新结论。结论列只转述 §9.x 行文或 §12.x 登记；与 §12.x 冲突时以 §12.x 为准。本文档位置另见 §12.60。

**状态词说明（仅用于本表，不改变 §9.x/§12.x 原文）**：§9.x 已明确标注的实现状态优先采用（如「实现完成」）；「任务完成」按 `实现完成` 记，延期项留在「残余/边界」列；有「独立验收 PASS」「用户验收通过」「功能验收通过」「完成并关闭」或「关闭登记」依据的记为 `验收通过`；写「实现任务完成/登记完成」且同时注明实机未验证、或没有独立验收登记的，记为 `实现完成（未独立验收）`；M5-06 的正式对照记为 `PENDING`；M6-05 的 RFC 记为 `proposal-only`。关闭、延期与实机验证缺口在「残余/边界」列保留原文事实。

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
| M2-01 Herdr Adapter 契约 | 实现完成 | §12.10：Fake/离线契约，adapter 6 项、core 287、Skill 59（2026-11-04） | A | 无 Herdr 实机契约证据；该项实机验证为可选，不声称实机兼容 |
| M2-02 Scheduler 与 fenced Leader | 验收通过 | §12.13：CEO 验收关闭；定向 41、端到端 21、core 311、Skill 63 | A | 最后租约检查与 Herdr 调用间有不可原子消除的竞争窗口；不提供 exactly-once |
| M2-03 分层 Prompt/Brief/WorkerReport | 验收通过 | §12.14：CEO 验收关闭；Brief/WorkerReport 与 deadline 定向；core 330、Skill 64 | A | Prompt ack 不可由当前 Herdr 证明；真实 Herdr 时序未覆盖 |
| M2-04 Deterministic Watcher | 验收通过 | §12.14：polling fallback；M2 Watcher/Event 定向 50；进展时钟与幂等事件回归 | A | 无已验证的订阅/可恢复 cursor，不声称与订阅等价 |
| M2-05 Reconcile、超时与有界 Attempt | 验收通过 | §12.15：关闭；Recovery/Schema/Scheduler 19、teamctl 22、core 340、Skill 66 | A | 超时只触发审计与升级，不自动停止或重试；UNKNOWN 保持占位 |
| M2-06 report-only/scout Verification/Approval | 验收通过 | §12.16：关闭；定向 9、teamctl 24、core 349、Skill 68 | A | 非 POSIX 平台不保证终止 verifier 后代；verifier 非沙箱 |
| M2-07 Core/Runtime/Wake 故障矩阵 | 实现完成（未独立验收） | §12.18：2026-11-08 Owner 决定登记实现任务完成；故障注入映射列于该节 | A | 真实 Herdr/Harness 实机列未验证；GitHub 失租窗口仅 Fake 外部调用 |
| M2-08 CEO 初始化 Runtime | 实现完成（未独立验收） | §12.17/§12.18：两阶段身份绑定、live-only 边界已实现并登记 | A | 可信宿主回执、reset 后真实首次启动、Codex/OpenCode 实机初始化未验证 |
| M2-09 Wake Dispatcher | 实现完成（Owner 决定关闭；未独立验收） | §12.17/§12.18；原延期项的真实投递已由 §12.53（session-store 级）与 §12.54（runner 级 submitted）复现 | A、C | 真实投递已由 §12.53/§12.54 复现；仍无 CEO ack；重启恢复未单列；旧 session 漂移重放被拒（§12.54）；auto-start 保持关闭 |

### 2.2 M3 — Web UI 最小控制台

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M3-01 API 安全壳 | 验收通过 | §12.18：CEO 验收；73 定向、core 468、Skill 89、lint 与本机 loopback HTTP 冒烟 | A、B | GitHub Actions 未运行；无 E 级证据 |
| M3-02 Query API 与快照 | 实现完成（未独立验收） | §9.3 行；§12.19–§12.21：查询面被 M3-04/05/06 消费；FR-009 记 M3-02–M3-06 实现完成 | A | 无单独验收记录；真实浏览器渲染属 M3-06 |
| M3-03 SSE 与断线恢复 | 实现完成（未独立验收） | §12.19：事件 seq；§12.21：断线补拉、游标与客户端去重 | A、D | 已知 `test_api_m303` 全量负载敏感性（§12.20/§12.21）；代理缓冲未覆盖 |
| M3-04 Task/调度/Wake Command 与 Approval API | 实现完成 | §12.19：67 定向、18 teamctl、core 638；两项 tester 阻塞已修复 | A | 真实浏览器/E2E 与 GitHub Actions 未运行；Web 属 M3-05 |
| M3-05 最小 Web 页面 | 实现完成 | §12.20：35 定向、core 673、loopback HTTP 冒烟、wheel/sdist 资产检视 | A、B | 真实浏览器渲染/点击未验证，由 M3-06 覆盖 |
| M3-06 浏览器 E2E 与恢复 | 实现完成 | §12.21：20 项 Chromium E2E 连续两次通过；core 693；Chrome 157.0.8103.50 | A、D | 全部 runtime 场景为 Fake Herdr；真实 Herdr、非 Chromium、GitHub Actions 未验证 |

### 2.3 M4 — Workspace & Verification

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M4-01 Workspace 路径与 Diff Gate | 实现完成（未独立验收） | §12.22：M4-01/02/03 回归 119 tests + 10 subtests；§12.32：M4 相邻 318 | A | 无单独验收记录；rename、submodule、大小写与嵌套仓库边界 |
| M4-02 Worktree 生命周期 | 实现完成（未独立验收） | §12.22：同上；§12.32：清理只走 `git worktree remove` 且不带 `--force` | A | Worktree 非沙箱；磁盘增长；脏/未合并/身份不明 Worktree 不自动删除 |
| M4-03 Worktree Verifier 增强 | 实现完成（未独立验收） | §12.22：同上；验证前后完整 Diff Gate | A | verifier 非沙箱；项目测试副作用、秘密输出与平台差异 |
| M4-04 Commit/Diff 证据与 local-only 接受 | 验收通过 | §12.22：独立 tester PASS；定向 86 + 6 subtests；全量 905（补丁前） | A | 905 全量早于最终 scope-guard 补丁，补丁后仅 25/25 与 2/2 定向；GitHub Actions 未运行 |
| M4-05 GitHub PR Adapter | 验收通过 | §12.23：83 定向、988/988、独立 tester PASS 建议 | A、B | 真实 GitHub 未运行；仅本地 Git + bare origin + Fake GitHub；受保护分支不 push |
| M4-06 集成冲突与安全清理 | 验收通过 | §12.32：21 定向、318 相邻、1466 全量（+1 skip）；独立 tester PASS | A、B | 真实 Herdr/GitHub Actions 未运行；无 HTTP API 面 |

### 2.4 M5 — Model Routing & Cost

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M5-01 Harness/Provider 能力注册与健康检查 | 验收通过 | §12.51：D1–D7 修复后 PASS（providers 25、router 17、全量 1639）；§12.59：两模型真实推理 `supported` | A、B | 单次 chat completion 不证明推理质量/稳定性；仅 omlx；冷启动 90s 预算；catalog 快照仍为 `inference_request=unknown`（D3 未回退）；§12.59 两项非阻断：`supported` 尚未被 Router 消费、CLI 对 unhealthy 快照 exit 0 |
| M5-02 确定性 Router | 验收通过 | §12.51：router 17 PASS；§12.57：接入主 dispatch（17 + teamctl 34、全量 1764）与本机 E2E | A、C | 仅 `--kind opencode`；provider 名须与快照精确一致；快照 TTL 竞态；无云端候选 |
| M5-03 有界失败升级、CEO Wake 与预算 | 实现完成 | §12.52：25/29；§12.53：32/30、全量 1647；§12.54：runner 级 `submitted` | A、C | 云端正向派发 PENDING；CEO ack 未发生；升级粒度为 Wake 级；其余 3 个 wake 保持 pending |
| M5-04 Usage 数据与价格来源 | 验收通过 | §12.28：用户验收；90 定向与回归通过 | A | 逐次 Wake 用量账本待后续；缺失 Token/费用/耗时保持 NULL |
| M5-05 用量/成本 UI | 实现完成 | §12.50：20 定向、全量 1627；独立复核 PASS（该节明确不构成验收 PASS） | A | 无真实 Herdr；图表精度与大量明细查询边界未实测 |
| M5-06 对照实验 | PENDING | §12.29：工具验收 90 + 8 subtests；§12.56：本地试点两臂各 6/8 | A、B | 正式 cloud-vs-mixed 对照 PENDING；无云端臂、N=1、单机；mixed 更慢 +108.2s；「50%」仅目标非承诺 |

### 2.5 M6 — UX Polish / Optional

| 项 | 结论 | 证据 | 等级 | 残余/边界 |
|---|---|---|---|---|
| M6-01 只读 DAG 可视化 | 验收通过 | §12.30：26 DAG 定向 + 20 相邻；真实 Chromium 验证 | A、D | 未引入 React Flow（原生 SVG）；大图性能未实测 |
| M6-02 Diff/验证/时间线页面 | 实现完成 | §12.50：17 定向、全量 1627；独立复核 PASS（该节明确不构成验收 PASS） | A | 静态源码核验；无真实 Herdr |
| M6-03 脱敏诊断包 | 实现完成（未独立验收） | §12.31：本地 Python 接口，脱敏/边界测试 | A | §12.31 为本地 Python 接口记录，无独立验收登记；CLI/HTTP 入口未接入 |
| M6-04 模板与个人偏好 | 验收通过 | §12.50：50 定向；§12.55：运行时接线 31 + 20 subtests、全量 1674、Skill 95；独立 tester PASS | A | 真实 Herdr 模板投递未验证；bundle 需 `scripts/install.sh` 刷新；既有 brief 不可变 |
| M6-05 远程/多机独立 RFC | proposal-only | RFC 更新见 §12.58（随本次提交入库；复核基线 `85845de`）；REVIEWED DRAFT；**No change / No public listener** | —（文档） | GAP-1/GAP-6/GAP-7 OPEN；GAP-4 云派发 PENDING；第二方评审前不实施，零代码/零监听 |
| M6-06 Claude 适配与跨 Harness 真实 E2E | 验收通过 | §12.36：OpenCode leg PASS；§12.44：Codex leg PASS；§12.45：路径 B 关闭；对应提交为本地任务分支提交，不在本仓库对象库（§12.45） | C | Codex 编辑方式 caveat 已由 Owner 接受；`prompt_ack=unknown`；`host_trusted_receipt=false`；DONE 需 human accept；direct-PR 未纳入 |
| M6-07 Claude 适配（由 M6-06 延期） | 验收通过 | §12.47：真实 Claude leg PASS（本地任务分支提交，不在本仓库对象库，§12.45）；§12.48：关闭；§12.49：runtime-skill 路径缺口修复 | C | Claude Code 2.1.332 + 本地 oMLX Claude API（非云端）；`prompt_ack=unknown`；`host_trusted_receipt=false` |

## 3. 全局 PENDING / 未声称清单

| 项 | 状态 | 依据 | 说明 |
|---|---|---|---|
| 云端正向派发 | PENDING | §12.27、§12.52、§12.56、§12.58 | 仓库内无出站云客户端；scheduler 报 `cloud_transport_unavailable` |
| 正式 cloud-vs-mixed 对照 | PENDING | §12.29、§12.56、§12.58 | 仅有本地试点（两臂各 6/8），无云端臂；不得据此宣称收益 |
| GitHub Actions / E 级 CI | M2–M6 无 E 级证据 | §12.7、§12.9、§12.18、§12.21、§12.58、§12.59 | M1 历史 GitHub Actions 有 E 级证据（run 41466544296 @ d7fddcd、41779790463 @ 6638341，见 §12.7/§12.9）；M2–M6 本轮验收无 E 级证据 |
| 第二方威胁评审（GAP-7） | OPEN | §12.58 | RFC §6 威胁模型仍为 first-pass；实施前必须完成 |
| 远程/多机能力 | No change（proposal-only） | §12.58 | 无实现、无网络动作、无公网监听；无满足 D1 重开阈值的持续争用证据，公网监听仍被禁止 |
| 非 Chromium 浏览器 | 未验证 | §12.21 | Safari/Firefox 的 `fetch`-SSE 与 `sessionStorage` 未覆盖 |
| CEO ack | 未发生 | §12.54 | `ceo_acknowledged=false`、`acknowledged_seq=0`；runner 级 submitted 不等同业务确认 |
| 推理质量 / 端到端任务质量 | 仅本地实测 | §12.59 | 探针只证明单次请求拿到非空补全；§12.56 试点为 8 任务 × 2 臂、N=1；§12.59 另有单任务（merge_intervals）复验；不构成质量或正确性指标 |
| 真实 Herdr 重启恢复 / 身份漂移 | 部分复现 | §12.53、§12.54 | 旧 session 漂移重放在 gate 被拒且零副作用；重启恢复未单列；ack 未发生 |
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

- 全量测试数以 §12.59 正文登记的 **1784 passed / 4 skipped** 为准；本次独立复跑亦为 1784。
- 复跑数字与 §12.x 不同时，只能写「本次复跑 X（见上表）」并说明差异，不覆盖 §12.x。
- 本次未发起真实 oMLX 推理请求；`test_providers_inference.py` 以本地 loopback 模拟服务器覆盖探针契约，不能替代 §12.59 的真实推理复跑。

## 5. 未验证 / 不适用声明

本摘要不替代 §12.x 的完整限制声明。它只把 §9.5/§9.6 行与 §12.x 登记整理为表格，**不新增验收判断，也不改变任何 PENDING 状态**。所有标为 `PENDING`、`proposal-only`、`未验证`、`OPEN` 或「未发生」的项，在取得新的、可复核的 §12.x 证据之前，不得被表述为通过、可用或已批准实施。特别是：本文不声称云端派发、正式 cloud-vs-mixed 对照、M2–M6 的 GitHub Actions、远程/多机能力、第二方威胁评审或推理质量指标已经成立；M6-05 的 RFC 仍是待第二方安全评审的 REVIEWED DRAFT，任何实现之前均需重新履行 §12.58 的四条件重开清单。
