# M6-08 — Google Antigravity (`agy`) Harness 适配契约

| 字段 | 值 |
|---|---|
| 文档状态 | Phase 0 已取证，Phase 1/2 已实现，Phase 3 E1–E6 实机验证（E6 使用 teamctl `--delivery` + agy 输出 WorkerReport），Phase 4 DONE-window token reader 已开启并完成 16 个 agy Attempt 的 exact usage 回填；历史无 native identity 记录保持 unavailable |
| 目标 Harness | Google Antigravity CLI `agy` |
| 本机取证版本 | `1.6.0` |
| Herdr `kind` | `agy` |
| 记录日期 | 2026-12-19 |
| 协议基线 | `1.1.0`，SHA-256 `256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451` |

| 阶段 | 证据与验收状态 |
|---|---|
| Phase 0 | E1 已记录版本和 hash |
| Phase 1/2 | 适配和隔离 reader 已实现；生产 usage reader 已开启，DONE-only 窗口采集 exact token |
| Phase 3 | worker direct `teamctl launch --kind agy` + 原生会话身份 + readiness 屏障、E2 Skill 激活与 rules（AGENTS.md/GEMINI.md）实测、E3 agy CEO 初始化、E4 resume inspect、folder-trust/工具权限 `blocked` 映射、修复后的 `--wait`、`--no-server` 双 worker、`--conversation` 同会话恢复、E5 真实 Wake（submitted → acknowledged → processed）、E6 `teamctl launch --delivery local_only` + agy 输出 digest-bound final WorkerReport + Verifier pass + Commit/Ship/local_only done 均已实机验证（Gemini Neon High）；E7/E8 独立复核 PASS（见本文末） |
| Phase 4 | token 语义已由官方 `agy` CLI usage 输出对账确认（input 不含 cache_read，total=input+output）；`_PRODUCTION_VERIFIED=True`，ERROR/RUNNING 窗口继续 fail-closed；`agy 1.6.0` 兼容且 probe healthy/ok、usage_projection supported；公开价格已补入 catalog；16 个 agy Attempt 已回填 exact token，历史缺失 native identity/含 ERROR 记录保持 unavailable |

第 1 节和第 7 节仅描述 Phase 0。第 5 节单列真实试验，未证实的能力保持 `unknown` 或 fail-closed。

## 1. Phase 0 观测结果

### 1.1 CLI 与 Herdr

| 观测项 | 结果 | 契约含义 |
|---|---|---|
| `agy --version` | `1.6.0` | 兼容矩阵只能显式钉住该版本，不能按主版本宽松放行 |
| 二进制 | `/Users/blade/.local/bin/agy` | SHA-256 为 `9889c696113f356c7e76061a569c38a992d375c55b611a27b4081a3f8ca74a4f` |
| `agy --help` | 成功 | 见 2.2 的参数契约 |
| Herdr | client/server `0.9.3`，协议 `22`，endpoint compatible | 本轮只做只读探针 |
| `herdr agent` | `kinds` 包含 `agy` | Herdr 识别这个 kind，不等于启动和 prompt 已实机验证 |
| `herdr integration status` | `antigravity-cli: current (v3)` | 集成已安装且与当前 Herdr 匹配 |
| 当前 live agent | 没有 `agy` | 无法在不创建 pane/agent 的前提下取得真实 `herdr agent get` 样本 |

本轮没有创建 workspace、tab、pane 或 agent，也没有发送 prompt。`agent start --kind agy`、启动后的 prompt readiness、阻塞识别、settled 状态和恢复行为仍未验证。

### 1.2 Herdr Antigravity hook

试验前已通过 `herdr integration install antigravity-cli` 安装集成，写入 `~/.gemini/config/hooks/herdr-agent-state.sh` 和同目录的 `hooks.json`。回滚命令为 `herdr integration uninstall antigravity-cli`。

已安装 hook 位于 `~/.gemini/config/hooks/herdr-agent-state.sh`。`hooks.json` 将它注册在 `herdr.PreInvocation`，以 `session` 参数运行。v3 hook 的已验证行为如下。

- 输入中的 `conversationId` 被作为 `agent_session_id` 上报。
- `source` 固定为 `herdr:antigravity_cli`，`agent` 固定为 `agy`。
- 输入中存在 `transcriptPath` 时，它被作为可选 `agent_session_path` 上报。
- hook 没有校验 `conversationId` 的 UUID 格式。TeamCraft 必须把它作为非空 opaque ID，不能自行假定 UUID。
- hook 只报告会话身份。生命周期状态来自 Herdr screen detection。
- hook 始终向 Antigravity 输出空 JSON 对象，不向会话注入指令。

因此，native-session 的候选 source 已确定为 `herdr:antigravity_cli`，ID 格式仍未知。只有真实 `herdr agent get` 证明服务端确实暴露这组字段后，`agy` 才能加入 TeamCraft 的 native-session 强身份门禁。

### 1.3 Skill 与 rules 发现

本机 `agy 1.6.0` 二进制包含以下静态发现证据。

- Skill registry 包含 `.agents/skills`、`_agents/skills`、`.claude/skills`、`.gemini/skills`、`.cursor/skills`。
- Skill 文件模式为 `skills/*/SKILL.md`。
- Rules 文档描述目录式 `rules/`，并支持独立 `GEMINI.md` 和 `AGENTS.md`。

仓库内存在以下 canonical Skill。

- `.agents/skills/teamcraft/SKILL.md`
- `.agents/skills/teamcraft-ceo/SKILL.md`

架构决定为直接复用 `.agents/skills`，不增加 Antigravity 专用副本，也不把 CEO 协议正文复制进 `GEMINI.md` 或 `AGENTS.md`。本轮静态证据证明发现路径存在，尚未通过真实交互证明两个 Skill 能被列出、激活并读取相对引用。该验证保留为 E2。

## 2. 已冻结的适配契约

### 2.1 能力状态必须分层

`agy` 的探测结果不能用一个布尔值概括。实现至少要区分以下状态。

| 层次 | Phase 0 结论 | 放行规则 |
|---|---|---|
| binary available | 已验证 | 二进制存在且精确版本兼容时可为 true |
| Herdr kind available | 已验证 | `herdr agent` 列出 `agy` 时可为 true |
| integration current | 已验证 | `antigravity-cli` hook 为 current 时可为 true |
| shell/CLI preflight | 已验证 | `--version` 和 `--help` 成功只证明 CLI 可执行 |
| interactive start readiness | Phase 3 worker 已验证（direct launch 观察到 `interactive_ready=true`） | `teamctl` 增加有界 readiness 屏障后才提交 Prompt |
| prompt submission/activity gate | direct launch、修复后的 `--wait`、`--no-server` 双 worker、工具权限 blocked 与 `--conversation` 恢复均已实测 | 保持有界 readiness 与 fail-closed 语义 |
| lifecycle classification | `working → done` 与 `blocked`（folder-trust/工具权限）均已验证 | 仅记录真实观察到的状态，不推断 `blocked` |
| native session exposure | source/value 已由真实 `agent get` 证实；`agent_session_path` 未上报；新 pane `--conversation` 恢复同一 ID | worker native-session 绑定已启用；`agent_session_path` 仍需评估 |
| usage projection | supported（DONE-only 窗口；ERROR/RUNNING 窗口 fail-closed） | 生产 token 采集已开启；缺少 native identity 或含 ERROR/RUNNING 的窗口保持 unavailable |

`preflight_kind("agy")` 成功不能被写成 prompt ready。Herdr 通用文档说明成功的 `agent start` 应返回交互就绪，但本轮没有验证 `agy` 是否满足该通用契约。

### 2.2 启动参数和权限策略

`agy 1.6.0` 的 help 已确认这些参数。

- 模型与推理参数包括 `--model` 和 `--effort`。
- 执行模式包括 `--mode accept-edits|auto|plan`、`--sandbox` 和 `--dangerously-skip-permissions`。
- 会话参数包括 `--conversation`、`--resume`、`-r`、`--continue` 和 `-c`。
- 交互参数包括 `--prompt-interactive`、`-i`、`--print`、`-p` 和 `--prompt`。
- 进程参数包括 `--server`、`--no-server`、`--project`、`--new-project`、`--settings`、`--remote-agent` 和 `--remote-control`。

初版 routed launch 采用最小 argv。

```text
--model <selection.model>
```

以下决定为强制契约。

1. TeamCraft 不默认追加 `--dangerously-skip-permissions`。
2. TeamCraft 不默认追加 `--mode auto`、`--mode accept-edits` 或 `--sandbox`。这些参数的交互和管理员策略语义尚未实机验证。
3. 默认权限策略交给 `agy` 自身。若出现权限请求，Herdr 应报告 `blocked`，由既有审批流程处理。
4. routed launch 拒绝非空用户原生参数，防止覆盖模型、恢复旧会话、切换 remote/server/project 或改变权限策略。
5. 初版不单独传 `--effort`。日志中的模型名可能已携带档位后缀。只有路由模型契约明确拆分 model 与 effort 后才能增加该参数。
6. 不使用 `--print` 或 `--prompt-interactive` 注入任务。Herdr 负责启动 TUI，任务通过 `herdr agent prompt` 提交。
7. 不传 `--continue`、`--conversation` 或 `--resume`。恢复必须先完成 native-session 身份核验，不能由用户参数隐式选择历史会话。

**权限风险。** Phase 3 未传 `--mode auto` 或 `--dangerously-skip-permissions`，TUI 仍显示 “Auto mode: edits & safe commands auto-approved”。本机默认策略可能让编辑和安全命令直接执行，Herdr 无机会报告审批阻塞。要求逐项审批的环境应暂停派工，待验证显式模式和管理员策略后再决定默认值。

**启动与投递。** 初版暂不追加 `--no-server`，但显式 `--agent-arg=--no-server` 已受控放行并完成双 worker 验证。需继续对照验证默认 server 与禁用 server 时的恢复与更复杂并发差异。直接派工应在目标 terminal 上等待有界的 `interactive_ready=true`，再提交 Prompt。超时未就绪时不发送，发送结果不明时保留 `unknown` 并核对，禁止盲重发。2026-12-19 的 direct `teamctl launch --kind agy` 已在不使用外部固定延迟的情况下验证 readiness 屏障；修复后 `--wait` 已不再走 Herdr 的阻塞式等待。

### 2.3 Native session 与恢复

目标 identity tuple 如下。

```text
(terminal_id, source="herdr:antigravity_cli", agent_session_id=<opaque conversationId>)
```

可选 `agent_session_path` 只能作为账本定位提示，不能取代 terminal 和 native ID 绑定。实现必须满足以下条件。

- hook 只要求非空。reader 将 opaque ID 限定为完整匹配 `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`，不要求 UUID。
- `read_agy_session` 按已校验 ID 和第 3.1 节固定路径定位，不扫描或猜测其他文件。`read_agy_attestation` 从显式 `transcript_path` 提取 ID。接入时须与绑定 ID 核对，若有 `agent_session_path` 也须指向同一规范路径，冲突则拒绝。
- reader 必须把解析后的路径限制在当前用户的 `~/.gemini/antigravity-cli/brain` 根目录内，并要求结尾为 `.system_generated/logs/transcript.jsonl`。
- 符号链接、硬链接、非普通文件、越界路径、文件变化和超限读取一律 fail-closed。
- 2026-12-19 direct worker 实机验证后，`agy` 已加入 `NATIVE_SESSION_REPORTING_KINDS`，使用 source `herdr:antigravity_cli` 与安全 opaque ID 策略，并要求有界 readiness 屏障。CEO bootstrap 已由 E3 验证；`agent_session_path` 绑定仍未验证；opt-in 恢复路径 `teamctl resume <name> --restart` 已于 2026-12-20 完成真实 Herdr E2E 验收（fail-closed 前置检查、零 Prompt 重发、替换 pane/terminal 持久化、`member.agy_restarted` 事件及原 conversation ID 同会话续接）。

## 3. Transcript 契约

### 3.1 本机只读观测

本机候选路径模式如下。

```text
~/.gemini/antigravity-cli/brain/<conversation-id>/.system_generated/logs/transcript.jsonl
```

本轮只读扫描了 5 个 transcript，共 542 行。所有行均为 JSON object，没有输出正文、thinking、tool call、错误文本、conversation ID 或完整路径。

观测到的顶层字段如下。

| 字段 | 观测类型 | 用途决定 |
|---|---|---|
| `type`、`source`、`status` | string | 选择候选模型响应并判断完整性 |
| `step_index` | integer | 顺序交叉检查，不作为 token |
| `created_at` | string | Attempt 时间窗口和最后响应时间 |
| `model` | string | 模型 attestation |
| `input_tokens` | integer | 原始输入字段，语义待生产核实 |
| `cache_read_tokens` | integer | 原始 cache read 字段，语义待生产核实 |
| `output_tokens` | integer | 原始输出字段，语义待生产核实 |
| `content`、`thinking` | string | reader 禁止持久化或输出 |
| `tool_calls`、`truncated_fields` | list | 只检查结构和截断字段名 |
| `error` | string | 只检查空/非空，禁止持久化正文 |
| `error_code`、`exit_code` | integer | 完整性判断 |

观测到的枚举包括以下值。

- `type` 包括 `PLANNER_RESPONSE`、`GENERIC`、`ERROR_MESSAGE`、`SYSTEM_MESSAGE` 和 `USER_INPUT`。
- `source` 包括 `MODEL`、`SYSTEM` 和 `USER_EXPLICIT`。
- `status` 包括 `DONE`、`ERROR` 和 `RUNNING`。

145 条 `PLANNER_RESPONSE` / `MODEL` 记录均带三个 token 字段，其中 91 条为 `DONE`，54 条为 `ERROR`。137 条的 `cache_read_tokens` 大于零。一个 conversation 内观测到 4 个模型，其余四个各观测到 1 个模型。该事实要求 reader 按 Attempt 时间窗口投影，不能把整个 conversation 无条件合并成单模型账本。

### 3.2 Token 语义和生产门禁

2026-12-19 通过官方 `agy` CLI headless `--output-format json` 与真实 `transcript.jsonl` 对账确认：transcript 的 `input_tokens` **不包含** `cache_read_tokens`，`cache_read_tokens` 是独立的缓存读取维度，`total_tokens = input_tokens + output_tokens`（不含 cache_read）。例如 conversation `102fa111-8afd-44af-92d4-314deef3ba20` 的 CLI aggregate usage 为 `input_tokens=32475, cache_read_tokens=30175, output_tokens=1906, total_tokens=34381`，与 transcript raw 汇总逐项相等；干净会话 `b98204bb` 的 CLI usage `10529/0/28/10557` 亦逐项相等。`ERROR`/`RUNNING` 的计费语义仍无官方文档，继续 fail-closed：包含此类 `PLANNER_RESPONSE` 的窗口返回 `ledger_invalid`。

生产投影已冻结为：

```text
projected.input_tokens          = raw.input_tokens              # 未命中缓存的输入
projected.cached_input_tokens   = raw.cache_read_tokens         # 独立 cache 维度
projected.output_tokens         = raw.output_tokens
projected.total_tokens          = raw.input_tokens + raw.output_tokens
projected.cache_write_tokens    = NULL
projected.reasoning_tokens      = NULL
```

`teamcraft/agy_usage.py` 当前 `_PRODUCTION_VERIFIED = True`（仍保留 kill-switch 语义：patch 为 false 时返回 `reader_unavailable`）。生产 `read_agy_session` 和 attestation 入口按上述投影读取；仅含 DONE 响应、时间窗口、native conversation ID/transcript 路径和单模型 selection 全部匹配的 Attempt 才产出 exact usage；含 ERROR/RUNNING、多模型或身份冲突的窗口保持 unavailable。

当前门禁放行依据：

1. 官方 `agy` CLI headless usage 输出与 transcript raw 字段逐项对账一致（input 不含 cache_read，total=input+output）；公开文档未定义内部 transcript schema，因此以官方 CLI 对账作为权威 harness usage 依据。
2. `ERROR` / `RUNNING` 计费无官方公开依据，窗口级 fail-closed（`ledger_invalid`），不把不确定记录计入 exact usage。
3. 真实 Attempt `cf1210ed...` 与 `a24431bc...` 证明 `created_at` 可稳定绑定到 Attempt 启动/结束窗口。
4. 真实 `agent get` 证明 native ID 和 transcript path 与同一 conversation 一致。
5. 至少一次已知单模型 Attempt 的 reader 结果与 harness usage 或账单对账。

### 3.3 Reader 选择与 fail-closed 规则

reader 只消费 Attempt 时间窗口内的 `PLANNER_RESPONSE` / `MODEL` 记录。初版规则如下。

- 缺少 `created_at`、`model` 或任一 token 字段时 unavailable。
- token 为 bool、float、负数或超出安全整数范围时 unavailable。
- 窗口内存在 `RUNNING`、`ERROR`、非空 `error` 或非零 `error_code` 时 unavailable，直到其计费语义被验证。
- 窗口内出现多个模型时 unavailable。窗口外的其他模型不影响本 Attempt。
- `truncated_fields` 涉及 `model`、`created_at` 或 token 字段时 unavailable。
- 仅 `content`、`thinking` 或 `tool_calls` 被截断时可以继续，reader 仍不得读取这些字段正文进入 TeamCraft DB。
- 没有符合条件的模型响应时 unavailable，不能记为零用量。
- 文件必须有界读取。任何部分读取、文件竞争变化或行解析错误都使整个结果 unavailable。
- digest 覆盖实际消费的完整 ledger bytes。选中记录由 Attempt 时间窗口和 native identity 共同约束。
- attested model 必须与路由 selection 精确相等。未知后缀不能被模糊剥离。

## 4. Locality 与价格

`agy` 是云端 Harness。实现决定为把 `agy` 加入 `model_prices.CLOUD_HARNESSES`，使 usage locality 为 cloud。

本轮 transcript 观测到带 effort 后缀的模型名，也观测到单一 conversation 切换模型。价格匹配必须使用 transcript 的精确模型名和带来源日期的 catalog 或项目 override。

- `gemini-4-neon-*` / `gemini-helium-*` 公开价格已按 2026-12-19 检索来源加入 catalog；orchestrator 无单一价格，保持 NULL。
- 不因为存在基础模型价格就自动剥离未列出的 effort 后缀；使用精确模型名和显式 aliases。
- ledger 未附价格版本/账单时 `cost_microunits` 保持 NULL；query/savings 视图可按有效价格目录计算并标注 estimated。
- 生产 reader 已开启；仅在 DONE-only 窗口产出 exact usage，ERROR/RUNNING 窗口保持 fail-closed。

## 5. 开发交付清单

### Phase 1 — Fail-closed 适配

- `probe_harness("agy")` 使用精确版本 allowlist，报告版本、health、reason 和 discovery 字段：`skill_rules`（CEO Skill）、`project_rules`（GEMINI.md 或 AGENTS.md）、`binary`、`skill`、`rules`、`herdr_kind`/`integration`（离线探测保持 `unknown`）；capabilities 报告 `cli_preflight`、`interactive_ready`、`lifecycle`、`native_session`（离线探测保持 `unknown`）、`usage_projection=unsupported`，以及 `event_stream`/`prompt_ack=unknown`。E7/E8 独立复核 PASS 后 `AGY_COMPATIBLE_VERSIONS` 固定为 `{"1.6.0"}`：本机 `probe_harness("agy",".")` 返回 `version=1.6.0, health=healthy, reason_code=ok`；生产 reader 开启后 `usage_projection` 报告 `supported`（DONE-only 窗口，ERROR/RUNNING 仍 fail-closed）。
- CEO/调度/router allowlist 增加 `agy`，不改变既有 Harness 行为。
- routed args 只生成 `--model <selection.model>`，拒绝非空用户原生参数。
- `agy` 加入 `CLOUD_HARNESSES`，未知价格保持 NULL。
- 初始 Phase 1 的 native-session 强门禁保持关闭；2026-12-19 Phase 3 direct worker 验证后，worker native-session 绑定已开启，CEO bootstrap（E3）、独立验收（E7/E8）与 opt-in `teamctl resume --restart` 恢复（2026-12-20）均已实机完成。

### Phase 2 — 隔离 reader

- 新增独立 `agy_usage.py`，生产门禁固定为 false。
- 以 synthetic fixtures 覆盖路径逃逸、symlink、hardlink、超限、文件变化、坏 JSON、错误状态、多模型、截断关键字段和未知 token。
- parser 不持久化 transcript 正文、thinking、tool call 或错误文本。
- reader 以 native identity、Attempt 窗口和 selection 三者共同约束结果。

**接口修复。** attestation CLI/provider 已支持 `--attest-agy-selection`、`--attest-agy-started-at`、`--attest-agy-finished-at`，并透传 `selection`/`started_at`/`finished_at` 到 reader；生产门禁仍为 false，需在 Phase 4 证据齐备后再开启并复验。已验证：默认生产门禁下 `read_agy_attestation(real_transcript)` 返回 `available=False, reason=reader_unavailable, tokens=None`；仅在测试内存中临时打开 gate 时，真实 E6 transcript 的 attestation 与 session reader 结果一致。

### Phase 3 — 真实 Herdr 取证

**2026-12-19 真实试验（E4 部分验证）。** `herdr agent start --kind agy` 成功。临时外部 wrapper 将 `herdr agent prompt` 延迟 4 秒。开发者将 `AGY_TRIAL_OK` 写入 `.teamcraft/agy-trial/result.txt`，并执行 `teamctl complete`。这次试验没有验证无延迟、无就绪屏障的直接 teamctl 启动。

`herdr agent get agy_trial` 显示 `interactive_ready=true`，`agent_status` 从 `working` 转为 `done`，并返回以下 `agent_session`。

```json
{"agent":"agy","kind":"id","source":"herdr:antigravity_cli","value":"41367d5e-ca33-4ff8-9a3f-acb1110748db"}
```

本机确认 `~/.gemini/antigravity-cli/brain/41367d5e-ca33-4ff8-9a3f-acb1110748db/.system_generated/logs/transcript.jsonl` 存在。共 8 行，其中 4 条 `PLANNER_RESPONSE` / `MODEL` 均为 `DONE`，含 token 字段，模型为 `gemini-helium-medium`。该名称与早期 `gemini-4-neon-*` 样本不同，不能共用模型身份或推算价格。文件存在不能证明 Herdr 上报了 path 或 token 已对账。

**2026-12-19 direct `teamctl launch --kind agy` 实机验证（无外部 wrapper，E4 worker 路径）。** 使用 `teamctl launch --role developer --kind agy --name dev_agy_neon2 --agent-arg=--model --agent-arg=gemini-4-neon-high` 启动成功，Attempt `a28817f8-d290-4ab2-80b8-0e8454ff076e`（started `2026-12-19T09:37:35Z`，finished `2026-12-19T09:50:51Z`）。`herdr agent get` 返回 `agent_session.source=herdr:antigravity_cli`、opaque `value=266bdd9d-8097-42c8-af5a-6f38b988aefa`、`interactive_ready=true`，状态从 `working` 转为 `done`。新的 readiness 屏障在不使用外部延迟 wrapper 的情况下完成 Prompt 提交；`agy` developer 完成现有改动审计、编辑、定向测试与最终报告后，`teamctl complete` 成功。该验证未证明 `agent_session_path` 上报、`agent prompt --wait`、权限阻塞或会话恢复。

**2026-12-19 E2 Skill 激活验证。** 只读 tester `agy_e2_tester` 确认 `agy` 会话 skills registry 自动发现 `.agents/skills/teamcraft` 与 `.agents/skills/teamcraft-ceo`；`CEO_PROTOCOL.md` 版本 `1.1.0`、SHA-256 `256baa3f…6451` 与 manifest 一致且 loader 退出 0；Skill 内相对引用全部解析成功；`agy` 暴露 `.agents/skills/*/SKILL.md` registry、`.agents/skills.json` 配置与 slash-command skill expansion（`--disable-slash-commands`），但没有独立 `agy skills` CLI 子命令。

**2026-12-19 E2 rules 入口验证。** 在 `.teamcraft/e2-rules` 创建 `.agents/rules/e2-rules.md`、`AGENTS.md`、`GEMINI.md` 各带唯一 marker 后，以 agy 1.6.0 启动并询问已加载的 workspace rules：agy 自动列出 `AGENTS.md`（`E2_AGENTS_MD_OK`）与 `GEMINI.md`（`E2_GEMINI_MD_OK`）；`.agents/rules/e2-rules.md` **未自动加载**（需显式读取时才能看到 `E2_RULES_DIR_OK`）。因此实际 rules 入口记录为 workspace 根 `AGENTS.md` / `GEMINI.md`；`.agents/rules/*.md` 仅作为显式文件路径，不作为本项目自动加载入口。

**2026-12-19 E3 agy CEO 初始化验证。** 在隔离临时项目 `.teamcraft/agy-ceo-e3` 中启动 agy CEO。首次启动被 folder-trust 提示阻塞，Herdr 返回 `agent_status=blocked`（Antigravity CLI requires permission to read, edit, and execute files here / Yes, I trust this folder）；确认信任后执行 `teamctl resume agy_ceo_e3 --prompt-action send` 成功。初始化记录为 `state=initialized`、协议 `1.1.0`、native session `f1802ffd-7c7b-4115-aa68-7fc41fa75240`、`receipt_source=assumed_default`、`identity_mode=native`。该验证同时证明了 folder-trust 类 `blocked` 的 Herdr 映射；工具权限请求的 blocked 映射已在后续 E4 `--mode accept-edits` 验证。

直接启动复验状态：

- `agent start` 与 interactive readiness：worker 与 CEO 路径均已验证（`dev_agy_neon2`、`agy_ceo_e3`）。
- `agent get` 的 `agent_session.source` / opaque value / `interactive_ready`：已验证；可选 `agent_session_path` 未上报/未验证。
- Prompt 活动与 settled 状态：worker direct launch 已验证 `working → done`；修复后 `--wait` 不再产生 `agent_prompt_stalled`/`prompt_ambiguous`。
- 权限请求 blocked 映射：folder-trust 与工具权限请求均已实测为 `blocked`；本机默认 Auto mode 仍会自动批准编辑与安全命令。
- 恢复后保持同一 conversation identity：`teamctl resume` inspect、原始 `agy --conversation` 与 opt-in `teamctl resume <name> --restart` 均已实机验证（零 Prompt 重发，原 conversation ID 持久化与续接）。
- E6 真实链路已完成：`teamctl launch --delivery local_only` 在 Attempt/Brief 创建前设置 policy；agy 自己输出 digest-bound final WorkerReport；verifier、commit、ship、local_only accept、Task done 均完成。

**2026-12-19 E4 `--wait` 修复验证。** 修复前 `teamctl launch --wait` 因 Herdr `agent_prompt_stalled` 将成员记为 `prompt_ambiguous`（Prompt 实际已送达并完成）。修复后 `teamctl` 对 agy 只通过 readiness 屏障后以 `wait=False` 提交 Prompt 并使用既有 post-submit native reconcile；重新执行 `teamctl launch --role tester --kind agy --wait --timeout-ms 30000` 返回 `prompt_submitted`（非 ambiguous），agent 完成并返回 OK，`teamctl complete` 成功。

**2026-12-19 E4 `--no-server` 验证。** 通过原始 Herdr 及修复后的 `teamctl` 非 routed agy 参数白名单：
`teamctl launch --role tester --kind agy --agent-arg=--model --agent-arg=gemini-4-neon-high --agent-arg=--no-server ...`
成功启动并完成 Prompt；随后并发启动两个 `--no-server` agy tester（`agy_ns_teamctl` / `agy_ns_teamctl2`），两者均 `working`/完成并返回 OK，Herdr `agent_session` 分别为 `25ab21fa-78df-4b8e-a9a3-fc8e013da6fe` 与 `cc066fc8-a3f2-4795-9cc1-fcb6129eb022`（source 均为 `herdr:antigravity_cli`，conversation 相互独立），均正常 `teamctl complete`。`--no-server` 已支持显式 `--model <safe>` 与 `--no-server` 组合，重复/冲突/未知参数仍 fail-closed。

**2026-12-19 E5 真实 Wake 验证。** 隔离项目 `.teamcraft/agy-wake-e5c` 中初始化 agy CEO `agy_ceo_wake`（native session `0e6a4522-51f7-4f18-8c7a-b85e17732b6f`）。通过新增的 `--target-ceo-name agy_ceo_wake`：
- `wake-request --target-ceo-name agy_ceo_wake` 创建 `ceo.wake_requested`（event seq 24）；
- 将 durable CEO session state 同步为 `idle` 后，`wake-dispatch --target-ceo-name agy_ceo_wake` 返回 `status=submitted`、`wake_id=456bfe98-ba52-4daa-966a-9ccc66141123`、`target_session_id=0e6a4522-51f7-4f18-8c7a-b85e17732b6f`；
- agy CEO pane 实际收到 Wake Prompt；`wake-status --target-ceo-name agy_ceo_wake` 状态转为 `acknowledged`（11:39:16Z），随后 `processed`（11:39:25Z），cursor `scanned_seq=24`；
- 随后释放成员并关闭临时 pane。真实 Wake 投递、ack 与 process 均完成。

**2026-12-19 E4 工具权限 blocked 验证。** 以原始 Herdr 启动 agy `--mode accept-edits` 并请求执行 shell 重定向命令；agy 显示 `Requesting permission for: echo hi > .teamcraft/perm_trial.txt` 且 Herdr `agent_status=blocked`，命令在拒绝/关闭 pane 前未执行。证明工具权限审批可映射为 `blocked`；默认 `auto` 模式仍会自动批准安全命令与编辑。

**2026-12-19 E4 conversation 恢复验证。** 在 worktree 新 pane 启动 `herdr agent start agy_recover_trial --kind agy -- --model gemini-4-neon-high --conversation 852d8037-e0cf-4ea0-9504-4f1a978a86da`；Prompt 后 Herdr `agent_session.value` 仍为 `852d8037-e0cf-4ea0-9504-4f1a978a86da`（source `herdr:antigravity_cli`），并成功响应 `RECOVERED`。`agent_session_path` 仍未上报/未作为稳定 API 验证。

**2026-12-19 E4 原始证据摘要（持久记录）。** 工具权限测试使用 `herdr agent start agy_perm_trial --kind agy --pane w5:p17 -- --model gemini-4-neon-high --mode accept-edits`，Prompt 后 `agent get` 返回 `agent_status=blocked`；pane 显示 `Requesting permission for: echo hi > .teamcraft/perm_trial.txt`，关闭 pane 后目标文件不存在。恢复测试使用 `herdr agent start agy_recover_trial --kind agy --pane w5:p18 -- --model gemini-4-neon-high --conversation 852d8037-e0cf-4ea0-9504-4f1a978a86da`，Prompt 后 `agent_session.source=herdr:antigravity_cli`、`value=852d8037-e0cf-4ea0-9504-4f1a978a86da`，pane 输出 `RECOVERED`。这些均为原始 Herdr 实时观察，未写入单独 API 事件。

**2026-12-20 `teamctl resume <name> --restart` 真实 Herdr E2E 验收与缺陷修复。** 在当前项目（全程保持 CEO `w5:p3` / `term_662f3f7a03c0c3` 不变）中完成 opt-in agy 恢复端到端实测：

- **首轮实测与真机缺陷定位（`m604_restart_ro`）：**
  - 启动命令：`python3 .agents/skills/teamcraft/scripts/teamctl.py launch --role tester --kind agy --name m604_restart_ro --read-only --from-pane w5:p26 --agent-arg=--model --agent-arg=gemini-4-neon-medium --task "Read-only E2E verification for agy restart. Do not modify any files or run any commands. Reply with the exact token M604_RESTART_E2E_TOKEN_20261220 and stop."`
  - 基线记录：pane `w5:p27` / terminal `term_6630dca5bb46247`，native conversation ID `f8346813-2a09-4cbc-97f4-320fe082981a`（`herdr:antigravity_cli`），Task `932c8b84-743e-4f31-8f87-47a26e100401`（v2），Attempt `264adba4-4f2a-4855-81bd-4bf114d3d487`，Session `c56f8957-cc5f-47ed-b211-3c84dddf482c`，Brief v1 digest `384fd16dd704d78962313cabd3b1befa259ea4a122dac0a019eb38daa0c0a8b3`，prompt command `99871dba-961c-4d1c-ba8b-f036862fe8ef`（`confirmed` / delivery `submitted`，`prompt_sha256=5e2d164f8a58f0f8f754a3a4f95c7a85e5b9d2a918e48599c2e2e97d2885904a`）；worker 输出 `M604_RESTART_E2E_TOKEN_20261220` 并进入 `idle`。
  - **Fail-closed 门禁实测：**
    - 在原 pane 仍存活时执行 `teamctl resume m604_restart_ro --restart` → 退出 1：`original agy pane w5:p27 is still present; --restart only recovers an absent/closed pane/agent`；
    - 对已提交 prompt 执行 `teamctl resume m604_restart_ro --restart --prompt-action send` → 退出 1：`prompt was already submitted for m604_restart_ro; refusing --restart with --prompt-action send (use --prompt-action inspect)`；
    - 对非 agy CEO 执行 `teamctl resume ceo --restart` → 退出 1：`--restart is only supported for agy members (got 'opencode')`（未触碰 `w5:p3`）；
    - 对终态 agy 成员执行 `teamctl resume m604_tpl_e2e_ro --restart` → 退出 1：`member 'm604_tpl_e2e_ro' is already completed; refusing --restart`。
  - **默认 `resume` 行为不变实测：** 通过 `herdr pane close w5:p27` 关闭 pane（不完成成员），确认 `pane_not_found` / `agent_not_found` 后运行默认 `teamctl resume m604_restart_ro` → 退出 0，`prompt_action="inspect"`、`prompt_command_id="99871dba-961c-4d1c-ba8b-f036862fe8ef"`、`next_action_required="submitted prompt inspected without resending"`，未重建 pane、未重发 Prompt。
  - **发现并修复的真机缺陷：** 首轮执行 `teamctl resume m604_restart_ro --restart` 成功在 `w5:p28` 启动 `agy --conversation f8346813-2a09-4cbc-97f4-320fe082981a --model gemini-4-neon-medium` 并加载原会话历史，但因 Herdr Antigravity CLI v3 hook 仅注册于 `herdr.PreInvocation`（空闲启动且不重发 Prompt 时不触发 hook），`herdr agent get` 不返回 `agent_session`，导致 `_verify_restarted_agy_agent` 超时失败。随后在 `.agents/skills/teamcraft/scripts/teamctl.py` 补充最小 fail-closed 验证：仍优先严格核验 Herdr 上报的 `agent_session`/`pane.agent_session`（冲突即拒）；若 `interactive_ready=true` 且经过短暂宽限期后仍未触发 `PreInvocation`，则通过 `herdr pane process-info` 严格核验唯一前台 `agy` 进程、精确 `cwd` 及完整 `argv[1:] == restart_args`（含 `--conversation <expected-id>`），记录 `identity_verification="process_argv_pre_invocation"`，任一不匹配仍 fail-closed。清理首轮 `w5:p28` 并 `teamctl release m604_restart_ro`。
- **修复后全链路实机通过（`m604_restart_ro2`）：**
  - 启动命令：`python3 .agents/skills/teamcraft/scripts/teamctl.py launch --role tester --kind agy --name m604_restart_ro2 --read-only --from-pane w5:p26 --agent-arg=--model --agent-arg=gemini-4-neon-medium --task "Read-only E2E verification #2 for agy restart. Do not modify any files or run any commands. Reply with the exact token M604_RESTART_E2E_V2_20261220 and stop."`
  - 基线记录：pane `w5:p29` / terminal `term_6630dfd7a737449`，native conversation ID `4c19ad3f-a93c-466c-a139-e8774966bd8f`（`herdr:antigravity_cli`），Task `9cccbfd2-23d5-4c49-8bee-603bbfce0b7e`（v2），Attempt `e67e4d8f-3015-46c4-b41c-d6a46edc3726`，Session `0e8e77b3-4190-4d85-ae39-195462ee2ffa`，Brief v1 digest `d69f60573e0abf6ee9f9dac38d510b0b400424cafbbf9c395bb34c6f05afe835`，prompt command `88d47b82-c688-4bee-94a9-e75b6964a0ef`（`confirmed` / delivery `submitted`）；worker 回复 `M604_RESTART_E2E_V2_20261220` 并进入 `idle`。
  - 执行 `herdr pane close w5:p29` 后运行 `python3 .agents/skills/teamcraft/scripts/teamctl.py resume m604_restart_ro2 --restart` → 退出 0：
    - 替换 pane/terminal：`w5:p2A` / `term_6630e03940be54a`（split command `94c147d0-50a6-4670-86cd-d6dce133c4cc`，start command `8f7c258d-1fb6-4b84-8b22-a8257ae1633a`，均 `confirmed`）；
    - `herdr pane process-info --pane w5:p2A` 确认前台进程 `pid=7835`，`argv=["agy","--conversation","4c19ad3f-a93c-466c-a139-e8774966bd8f","--model","gemini-4-neon-medium"]`、`cwd="/Users/blade/GitHub/teamcraft"`；
    - 输出 `restarted=true`、`prompt_replayed=false`、`identity_verification="process_argv_pre_invocation"`、`native_session_id="4c19ad3f-a93c-466c-a139-e8774966bd8f"`；
    - DB 持久化核对：`members.pane_id="w5:p2A"`、`members.terminal_id="term_6630e03940be54a"`、`sessions.pane_id="w5:p2A"`、`sessions.native_session_id="4c19ad3f-a93c-466c-a139-e8774966bd8f"`、`events` 写入 `member.agy_restarted`（`seq=18730`，`prompt_replayed=false`）；`agent.prompt` command 与 `prompt_deliveries` 始终保持 1 条（无重复提交、无盲重发）；
    - 触发后续只读 turn `herdr agent prompt m604_restart_ro2 "Reply with RESTART_FOLLOWUP_OK and stop."` 后，`PreInvocation` 上报 `herdr agent get m604_restart_ro2` 的 live `agent_session.value="4c19ad3f-a93c-466c-a139-e8774966bd8f"`（与原 conversation ID 完全一致，source `herdr:antigravity_cli`），pane 输出 `RESTART_FOLLOWUP_OK` 且保留首轮历史；
    - 清理：`teamctl release m604_restart_ro2` + `herdr pane close w5:p2A`；`herdr agent list` 确认 CEO `w5:p3` 全程完好。

**2026-12-19 E6 真实验证与交付（已关闭）。** 通过 `teamctl launch --delivery local_only` 在 `reserve_member` 之后、Attempt/Brief 创建之前设置 Task policy，避免 Brief 过期：
- Task `46df474a-d0d0-44aa-961a-f919d229421f`，policy `delivery=local_only`，Task version 3；
- Attempt `cf1210ed-caf5-47aa-b79e-c36c0efbd381`，worktree `cf1210ed-caf5-47aa-b79e-c36c0efbd381`，branch `tc/46df474a-d0d0-44aa-961a-f919d229421f/cf1210ed-caf5-47aa-b79e-c36c0efbd381`；
- Brief digest `b31c12a640532466964c67b046c850b2af77b476458cbc2c2153c5605ad9f36e`；
- teamctl 启动真实 agy developer；worktree 分配后通过 Herdr follow-up 告知 worktree path，agy 在 worktree 创建 `src/feature.py`（`E6_REAL_AGY_OK`）；
- **agy 实际输出 final WorkerReport JSON**（字段含 task_id/attempt_id/task_version/brief_digest/outcome），runner 从 Herdr pane 读取该 JSON 并原样持久化，未脚本合成字段；recorded report digest `9b959a5e7056a982d5fbb44b4bd5cd4f68c81c57d66c82291e25212fabf9b419`；
- verifier lint/test suite：`pass`；commit `667e6bc8aef8316acb6d0d52fa2b095a288d3b8c`；ship evidence `evt-dse-a81d079b2c507197dfdc5643bab81c987f331867`；approval `evt-dap-fa9dd8b82915fc917d04b0cb235a54679f3ca64d`；Task 最终 `done`，Attempt `finished`，未 push origin；
- 备注：worktree path 通过 follow-up Herdr Prompt 告知（因为 worktree 在 launch Attempt 创建后才分配）；WorkerReport 本身由 agy 输出。

### Phase 4 — Token 和价格验证

- 完成 3.2 的五项生产证据后才能把 `_PRODUCTION_VERIFIED` 改为 true。
- 价格必须附来源、抓取日期和精确模型名。
- 真机、mock 和 synthetic 证据分栏记录。
- 2026-12-19 价格取证：通过云端模型内置 `search_web`（检索时间 `2026-12-19T15:00:39Z`）交叉核对 `cloud.google.com/vertex-ai/generative-ai/pricing`、`ai.google.dev/gemini-api/docs/pricing`、`antigravity.google/docs/models.md` 与 `openrouter.ai/api/v1/models`；沙箱内 curl 被阻断，因此属于 grounded summary 而非 raw HTTP 抓取，来源与日期记录于此。标准 Global Paid Tier、USD/1M tokens（microunits）：
  - `gemini-4-neon` 及 `-low/-medium/-high/-xhigh` / `google/` aliases：input `3_000_000`，output `15_000_000`，cache `150_000`
  - `gemini-helium` 及 `-low/-medium/-high/-xhigh` / `google/` aliases：input `1_500_000`，output `7_500_000`，cache `75_000`
  - `gemini-4-carbon` 及 `-low/-medium/-high` / `google/` aliases：input `4_000_000`，output `20_000_000`，cache `200_000`（无 xhigh）
  - `gemini-4-hydrogen` 及 `-low/-medium/-high/-xhigh` / `google/` aliases：input `1_500_000`，output `7_500_000`，cache `75_000`
  - `gemini-pro-orchestrator` / `gemini-pro-orchestrator-neon` 无单一价格，保持 `None`
  - effort/thinking 后缀不改变单位价格；regional endpoint 加价未纳入默认目录。
- 本机 Antigravity builtin `plans-and-billing.md` 仍只说明按 API pricing/配额计费，无数字；`agy usage --json` 只返回账户配额与剩余百分比，不提供单 Attempt token 对账。
- 2026-12-19 官方 CLI usage 对账与生产门禁开启：`_PRODUCTION_VERIFIED=True`。官方 `agy` headless `--output-format json` 对干净会话 `b98204bb-aafe-4eef-adea-7ae1d355b834` 返回 `usage={input:10529, cache_read:0, output:28, total:10557}`，与其 transcript 单行完全一致；对 `--conversation 102fa111-8afd-44af-92d4-314deef3ba20` 返回 aggregate `input:32475, cache_read:30175, output:1906, total:34381`，与 transcript raw 汇总逐项一致，确认 `input_tokens` 不含 `cache_read_tokens` 且 `total_tokens=input+output`。因此投影改为 `input=raw input, cache=raw cache_read, output=raw output, total=input+output`（cache 作为独立成本维度）。
- 2026-12-19 真实 E6 Attempt `cf1210ed-caf5-47aa-b79e-c36c0efbd381`（conversation `102fa111...`，窗口 `14:17:06.581Z–14:19:44.716Z`）窗口内 4 条 DONE 的 raw 汇总为 `input=18501, cache=30175, output=1873`，修正后 reader 产出 `input=18501, cache=30175, output=1873, total=20374`，ledger digest `023fcc8583abc072663dc8c3fe68ae7b865e2ba4ce3328e92b59305e0a52070a`；`read_agy_attestation` 与 session reader 一致。该 Attempt 原被 worktree 身份检查误判为 `ambiguous_session`，已修复为对 `agy` 接受绝对 `worktree_path`（opencode 仍保持 project_root 严格相等）。
- ERROR/RUNNING 实测：扫描本机 transcript 发现 54 条 `PLANNER_RESPONSE/MODEL/ERROR` 行携带非零 token（示例 `input_tokens=2070, cache_read_tokens=91008, output_tokens=204, error_code=2`），24 条 `GENERIC/MODEL/RUNNING` 无 token 字段；未取得计费凭证，reader 继续对窗口内 ERROR/RUNNING 记录 fail-closed（`ledger_invalid`）。
- 2026-12-19 公开文档调研（agy `search_web`，检索时间 `2026-12-19T23:08:23+08:00`）：Antigravity `transcript.jsonl` 的 `input_tokens` / `cache_read_tokens` 关系、`PLANNER_RESPONSE` 的 ERROR/RUNNING 终态计费均**未在官方公开文档中定义**；官方 Antigravity SDK `UsageMetadata` 与 Gemini API `promptTokenCount` 是 inclusive 语义，不能直接外推到内部 transcript schema；官方未提供消费者/Workspace 的逐 conversation 美元账单导出 API（`agy usage --json` 只有配额；CLI headless/SDK 提供 token 计数；GCP PAYG/Enterprise 才有 Cloud Billing/Logging 导出）。因此第 1/2/5 条仍需真实可复核账单或官方 schema 文档，当前只能保持 fail-closed。
- 生产回填结果：运行 `teamctl usage-recollect --all-unavailable --actor ceo`，30 个目标中 16 个 reconciled（全部为 `agy` / `gemini-4-neon-high`，含 E6 `cf1210ed...`），14 个保持 unavailable（`identity_missing` 10、`ambiguous_session` 3、`ledger_invalid` 1）。之后新完成的 agy Attempt `252ff827...` 也自动采集 exact。当前项目 usage 视图共 41 条记录：25 exact（17 agy + 8 opencode），16 unavailable（6 codex 旧记录、3 agy 旧记录、5 opencode、2 verifier 本地命令）。旧 codex/agy 记录缺少 native session identity 或历史冲突无法安全回填；含 ERROR/RUNNING 的窗口（如 `cb40465b...`）保持 fail-closed。
- Query/API 验证：`by_model.gemini-4-neon-high` 包含 20 条记录（17 exact + 3 旧 unavailable），17 个 agy Attempt 已显示真实 input/cache/output/total token；按 `locality=cloud&precision=exact` 过滤时 `savings.estimated_cloud_cost_microunits=11964976`（estimated，使用 2026-12-19 价格目录）。未过滤视图的 savings/estimated cost 仍为 NULL，原因包含旧 cloud 记录 missing tokens 与本地模型缺价格/缺失 token；这是 strict 视图的诚实结果。Web console 已用新代码重启（监听 `127.0.0.1:8765`）。
- 门禁结论：DONE-only 窗口的生产 reader 已放行；`ERROR`/`RUNNING` 无官方计费依据仍保持 `ledger_invalid`；catalog 价格已加入，但 ledger 的 `cost_microunits` 仍为 NULL（未附价格版本/账单），成本估算由 query/savings 视图按有效价格目录计算并标注 estimated。`AGY_COMPATIBLE_VERSIONS={"1.6.0"}` 与 `probe_harness("agy")` 的 `healthy/ok` 且 `usage_projection=supported` 仅描述适配契约与生产 reader 现状。

## 6. 未决风险

| 风险 | 当前状态 | 默认处理 |
|---|---|---|
| `herdr agent get` 对 `agy` 的真实 source/value/path | source/value 已实机验证；`--conversation` 同 ID 恢复已验证；`agent_session_path` 仍未上报 | worker/CEO native-session 已启用；`agent_session_path` 继续 fail-closed，不猜测路径 |
| 启动后 prompt readiness 和活动 gate | direct teamctl launch + `--wait` 修复 + `--no-server` 双 worker + 工具权限 blocked + `--conversation` 恢复均已实测 | 保持有界等待/不清除 `agent_session_path` 未上报风险 |
| 权限 prompt 的 blocked 检测 | folder-trust 与 `--mode accept-edits` 工具权限请求均已验证为 blocked；默认 `auto` 仍会自动批准编辑与安全命令 | 严格审批环境使用显式非 auto 模式并暂停自动派工 |
| E5 真实 Wake 投递 | 已在隔离项目用 `--target-ceo-name agy_ceo_wake` 完成 submitted → acknowledged → processed | 保留默认 target `ceo` 兼容并提供非默认 CEO 名称支持 |
| 完整会话恢复 | opt-in `teamctl resume <name> --restart` 已于 2026-12-20 实机验收（含 `PreInvocation` 前 `process_argv_pre_invocation` 核验与后续 turn `agent_session.value` 一致性）；`agent_session_path` 未上报 | 恢复路径显式 opt-in、fail-closed、零 Prompt 重发；继续不猜测 `agent_session_path` |
| `input_tokens` 与 cache 的包含关系 | 已由官方 `agy` CLI usage 对账确认：input 不含 cache_read，total=input+output；reader 已按此投影并回填 16 个 agy Attempt | DONE-only 窗口采集 exact；保持官方 CLI 对账测试 |
| ERROR/RUNNING token 是否计费 | 实测 ERROR 行携带 token（54 条）、RUNNING GENERIC 无 token；无官方计费依据 | 含 ERROR/RUNNING PLANNER_RESPONSE 的窗口保持 unavailable（`ledger_invalid`） |
| conversation 内多模型 | 已观测 | Attempt 窗口内多模型 fail-closed |
| transcript schema 随版本变化 | 高风险 | 精确版本 allowlist，字段严格校验 |
| `gemini-helium-*` / `gemini-4-neon-*` 等价格 | 已按 2026-12-19 公开检索来源加入默认价格 catalog（含 effort/google aliases）；orchestrator 保持无价格 | catalog 可用于后续成本估算；生产 gate 关闭期间 cost 仍 NULL |
| Skill/rules 的真实激活 | E2 已验证 `.agents/skills` registry 与协议引用；rules 入口 `AGENTS.md` / `GEMINI.md` 自动加载已实测；`.agents/rules/*.md` 在 1.6.0 未自动加载 | 新项目使用 `AGENTS.md`/`GEMINI.md`，不把 `.agents/rules` 当自动入口 |

## 7. Phase 0 证据索引

本轮执行的只读命令包括以下项目。

- `agy --version`
- `agy --help`
- `shasum -a 256 /Users/blade/.local/bin/agy`
- `herdr --skill`
- `herdr --help`
- `herdr status`
- `herdr agent`
- `herdr agent list`
- `herdr integration`
- `herdr integration status`
- 对 hook、脱敏后的 hooks 结构、二进制静态发现字符串和 transcript schema 的只读检查

没有执行 `herdr agent start`、`agent prompt`、pane/tab/workspace 创建、integration 安装或卸载，也没有修改任何 Antigravity 或 Herdr 配置。

## 8. 退出条件 E1–E8

| ID | 退出条件 | 必需证据 |
|---|---|---|
| E1 | 固定 `agy` 版本 | `agy --version` 精确字符串、二进制路径和 SHA-256。验证期间不得升级或替换二进制 |
| E2 | 真实 Skill/rules 发现 | 在 E1 二进制上证明 `.agents/skills/teamcraft/SKILL.md` 和 `teamcraft-ceo/SKILL.md` 可被列出或激活，且相对引用可读。记录实际使用的 rules 入口 |
| E3 | 真实 CEO 初始化 | 完成 `discovered → initialized`，绑定真实 terminal 和 conversation identity，并如实记录 receipt source |
| E4 | 真实派工 | 完成一次 `launch` 和 `prompt`，记录 `pending → sending → submitted\|unknown`、活动 gate、settled 状态及身份核验 |
| E5 | 真实 Wake | 完成一次 `ceo.wake` 投递。有确认通道时保存确认，没有时保持 `unknown` |
| E6 | 真实验证与交付 | 已保存 agy 输出 WorkerReport、verifier pass、commit/diff 与 local_only 交付证据 |
| E7 | Real 与 Mock 分栏 | 已补 Real / Mock / Synthetic 分栏表；独立 tester `agy_e7_final` 最终复核 verdict **PASS**（report digest `969c71bf10cb3f52a3e110d770be8d877f8c3c7fa2cca79bc9ab27126e8ae924`） |
| E8 | 协议零漂移 | `1.1.0 / 256baa3f…6451` 在 canonical、运行时加载路径、vendored core 与受管副本中全部 `MATCH`；独立复核 PASS |

E1–E8 已完成独立复核：`agy_e7_final` 给出 **PASS**，并确认 E6 真实 agy WorkerReport/verifier/commit/local-only done、E2 rules、E4 blocked/recovery、E5 Wake、E7 分栏表与 E8 全副本协议 MATCH；仓库根与 `.teamcraft` 均无 `.claude` 协议副本。

### E7 Real / Mock / Synthetic 分栏登记

| 场景 | Real | Mock / Synthetic | 证据位置 |
|---|---|---|---|
| E1 版本/hash | `agy 1.6.0`, `9889c696…a74a4f` | — | 本文 Phase 0 |
| E2 Skill/rules | `.agents/skills` registry、协议引用、`AGENTS.md`/`GEMINI.md` 自动加载实测；`.agents/rules` 未自动加载 | 单元/离线测试 | 本文 E2 + `.teamcraft/e2-rules` |
| E3 CEO 初始化 | agy CEO `agy_ceo_e3` 初始化 native session | — | 本文 E3 |
| E4 teamctl launch/`--wait`/`--no-server`/blocked/recovery | DB/agent 记录、双 worker、原始 Herdr blocked 与 `--conversation`、2026-12-20 `teamctl resume <name> --restart` 全链路 E2E（`m604_restart_ro` / `m604_restart_ro2`） | 单元测试 mock（含 `process_argv_pre_invocation` 正反例） | 本文 E4 + `.teamcraft/teamcraft.db` |
| E5 Wake | `agy_ceo_wake` submitted → acknowledged → processed | mock wake tests | `.teamcraft/agy-wake-e5c` + 本文 E5 |
| E6 verify/deliver | `teamctl launch --delivery local_only`；真实 agy worktree 编辑；agy 输出 final WorkerReport；teamctl verifier/commit/ship/accept | 早期 `.teamcraft/agy-e6-live2` 的 Hybrid 尝试作为历史脚本证据保留，不作为真实 E6 验收 | 当前 DB + 本文 E6 |
| E7/E8 | E8 canonical/vendored/受管副本协议 hash 全部 MATCH；E7 证据与 E6 真实链路复核通过 | 独立 tester `agy_e7_final` 最终报告 **PASS**（此前 ISSUES 项已修复） | 本文 + tester report |
