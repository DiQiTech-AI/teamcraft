# M2-07 Core/Runtime/Wake 故障矩阵（离线证据修订版）

> 状态：**离线 / Mock / Fake 证据矩阵**。真实 Herdr、真实 GitHub、真实 Harness 与真实宿主回执**未验证**。
> 日期：2026-11-29
> 范围：`teamcraft` Core、Runtime Adapter、Watcher、Recovery、Wake Dispatcher、Verification/Approval 的 M2 离线故障注入。
> 修订声明：**本文档不替代 §12.18 历史记录；§12.18 的映射以本文档修订为准。** 本文档只修订“场景 → 测试证据”的映射与缺口记录，不改变 2026-11-08 Owner 对 M2-07/08/09 的实现任务登记，也不把任何 Mock/Fake 结果升级为真实外部副作用 exactly-once。

## 1. 证据口径

1. **证据必须真实存在且实跑通过**。下文所有 `tests/...::Class::test` 均在 2026-11-29 本机 Python 3.13.14 / pytest 9.1.1 上实际运行通过；未运行成功的用例不得列入证据。
2. **`NO AUTOMATED EVIDENCE` 不是通过**。对没有直接测试的故障窗口，本文明确标记并解释现有约束或相邻证据，不以相邻用例冒充直接证据。
3. **Mock/真实分栏**。所有用例都在临时 SQLite + 进程内 Fake/桩上运行；没有任何用例向真实 Herdr 或真实 GitHub 发起投递。文中的“无第二次外部副作用”只表示 Core 持久层没有创建第二个 Command/事件/Attempt，不等于 Herdr/GitHub 侧的 exactly-once。
4. **UNKNOWN 不自动重试**。任何“结果未知”的分支都必须由显式 Reconcile 依据外部事实收敛；本文不把 `assumed_default`、Fake transport 返回或 Mock 结果解释为可信宿主回执。
5. **未知 Token 用量维持 NULL**，绝不写成 0；见 F-23。

## 2. 信号分类

每个场景用三类信号描述，必要时补充外部事实列：

| 类别 | 含义 | 典型持久事实 |
| --- | --- | --- |
| **进程 / P** | 进程、Pane、native Session、Leader 身份与租约 | PID、`sessions.state`、`leader_lease.holder/epoch/expires_at` |
| **DB / D** | SQLite 中的受控状态与 CAS/唯一约束 | `tasks`、`attempts`、`commands`、`wakes`、`wake_cursors`、`approvals` |
| **事件 / E** | 可回放、可去重的事件流 | `events.seq`、`command.*`、`watch.*`、`wake.*`、`recovery.*` |
| **外部事实 / H** | Herdr/Git 侧可观察结果（本文均为 Fake） | Fake Pane/Prompt 记录、Fake PR/Commit/Repo 状态 |

## 3. 矩阵总览

证据等级：`DIRECT` 直接断言；`PARTIAL` 只覆盖部分子窗口或仅有相邻约束；`NO AUTOMATED EVIDENCE` 无直接测试；`CORRECTED` 表示 §12.18 原映射不准确，已在本表修订。

| ID | 场景 | 证据等级 | §12.18 映射判定 | 主要证据 |
| --- | --- | --- | --- | --- |
| F-01 | 启动响应丢失 / Prompt 提交结果歧义 | DIRECT | 部分准确（`m105` 是通用原子性，启动路径在 `m107`） | `test_runtime_adapter_m107.py`、`test_events_m105.py` |
| F-02 | 启动失败 / claim 后崩溃 | DIRECT | 准确 | `test_runtime_adapter_m107.py`、`test_events_m105.py` |
| F-03 | Agent 进程退出 / 身份失配 | PARTIAL | 未单列（由 `domain`/`watcher` 佐证） | `test_domain_m104.py`、`test_watcher_m204.py` |
| F-04 | 进程存活但无进展 | DIRECT | 准确 | `test_watcher_m204.py` |
| F-05 | 活动存在但无产物进展 | DIRECT | 准确（`events_m204` 映射不准确） | `test_watcher_m204.py` |
| F-06 | 任务超时 | DIRECT | 准确 | `test_watcher_m204.py` |
| F-07 | 任务超时升级 | DIRECT | 准确 | `test_recovery_m205.py` |
| F-08 | max Attempts 耗尽 | DIRECT | 准确 | `test_recovery_m205.py`、`test_scheduler_m202.py` |
| F-09 | 重复 completed / 完成快照重放 | DIRECT | **CORRECTED**：`m205`/`schema_v7` 不覆盖 | `test_domain_m104.py`、`test_runtime_adapter_m402.py` |
| F-10 | Leader 换届 / epoch fencing | DIRECT | 准确 | `test_leader_m107.py`、`test_scheduler_m202.py` |
| F-11 | 旧 Leader 在 Herdr/Wake/Verifier 调用期间失租 | DIRECT | 准确（Wake 子场景原缺，已补） | `test_runtime_adapter_m107.py`、`test_verification_m206.py`、`test_wake_m209.py` |
| F-12 | 旧 Leader 在 GitHub 调用期间失租 | DIRECT（Fake） | 原只声明 Fake，无测试映射；已修订 | `test_delivery_m405.py` |
| F-13 | Watcher/Dispatcher 重启 | DIRECT | 准确 | `test_wake_m209.py`、`test_events_m105.py` |
| F-14 | CEO working 时多事件合并/延迟 | DIRECT | 准确 | `test_wake_m209.py`、`test_wake_m503.py` |
| F-15 | Wake ingest / pending 阶段崩溃 | DIRECT | 部分准确 | `test_wake_m209.py`、`test_events_m105.py` |
| F-16 | Wake 投递后结果未知（`sending -> unknown`） | DIRECT（新增） | **CORRECTED**：原 `wake_m209` 无此用例 | `tests/test_wake_m209.py::WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent` |
| F-17 | CEO 确认前崩溃 / bootstrap unknown | DIRECT | 准确 | `test_ceo_initialization_m208.py` |
| F-18 | 协议版本不兼容 | DIRECT | 准确 | `test_ceo_protocol_m108.py` |
| F-19 | 初始化身份 / 技能 / 快照漂移 | DIRECT | 准确 | `test_ceo_initialization_m208.py` |
| F-20 | Core 重启 / 事件回放 | DIRECT | 准确 | `test_events_m105.py`、`test_wake_m209.py` |
| F-21 | report Verifier 写入前后崩溃 / 失租 | PARTIAL（失租 DIRECT；进程崩溃 NO） | 准确（仅 Verifier 失租侧） | `test_verification_m206.py` |
| F-22 | Approval 写入前后崩溃 | **NO AUTOMATED EVIDENCE**（直接崩溃注入） | 原映射过宽 | 相邻证据见 `test_verification_m206.py` |
| F-23 | 未知 Token 用量保持 NULL | DIRECT | 未单列；本表补入 | `test_usage_m504.py` |

## 4. 场景明细

### F-01 启动响应丢失 / Prompt 提交结果歧义

- **描述**：Runtime Adapter 已持久化 `running` Command 并发出 Prompt/启动请求，但外部响应丢失，无法确认 Pane、Prompt 或 native Session 是否实际产生。
- **三类信号**：
  - 进程/P：Herdr Pane 与 native Session 是否存在、是否与记录的 identity 一致。
  - DB/D：`commands.state=running→unknown`；没有伪造的成功结果或新的 native 绑定。
  - 事件/E：`command.claimed`、`command.unknown`、后续 `command.reconciled`。
- **阈值/触发**：外部调用异常、超时或提交前/后结果不可判定；`stage_claim` 在 effect 前即提交 `running`，因此不能靠“未提交”推断未发生。
- **证据（实跑通过）**：
  - `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_unknown_then_expired_reconcile`
  - `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_unknown_recording_stays_available_after_lease_loss`
  - `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_claim_is_durable_running_before_effect`
  - `tests/test_events_m105.py::CommandServiceM105Tests::test_unknown_requires_note_and_closes_only_via_reconcile`
- **安全动作**：记录带 note 的 UNKNOWN；不确认成功；不盲目重发；只有显式 Reconcile 可依据外部事实收敛为 confirmed/expired。
- **人工升级**：操作者检查 Herdr Pane/Prompt 历史，通过 CLI/Reconcile 入口提交 actor、note 与 evidence。
- **幂等/CAS 边界**：UNKNOWN 是普通路径之外的终止态；同一 Command 不能再 claim/confirm/expire，只能 Reconcile 一次；同一 idempotency key 重放不产生第二行。
- **Mock/真实**：SQLite + 进程内桩；**真实 Herdr 未验证**。§12.18 把“启动响应丢失”一并归到 `test_events_m105.py` 不准确：`m105` 只证明通用事务原子性与 UNKNOWN 状态机，启动路径的直接证据在 `test_runtime_adapter_m107.py`。

### F-02 启动失败 / claim 后崩溃（半状态）

- **描述**：启动过程中存在两个必须区分的窗口：(a) 复合写入在提交前崩溃 → 状态、事件、Command 全部回滚；(b) durable claim 已提交后崩溃 → `running` Command 保留且不被静默删除，Pane 绑定不写入，后续必须按事实 Reconcile。
- **三类信号**：
  - 进程/P：调用方进程中断；Pane 可能尚未创建。
  - DB/D：未提交事务无残留；已提交 claim 的 `commands.state` 仍为 `running`；`members.pane_id` 不被伪造。
  - 事件/E：不得出现“有状态无事件”或“有事件无状态”；已提交 claim 的审计保留。
- **阈值/触发**：事务内任意一步抛出 `RuntimeError`；或 claim 已提交、effect 前崩溃。
- **证据（实跑通过）**：
  - `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_launch_failure_rollback_after_claim_keeps_audit`（claim 已提交后崩溃：Command 仍 `running`，`pane_id` 仍为 None，不静默删除）
  - `tests/test_events_m105.py::EventStoreM105Tests::test_fault_injection_never_leaves_state_without_event`
  - `tests/test_events_m105.py::CommandServiceM105Tests::test_fault_injection_no_command_or_event_without_state`
- **安全动作**：未提交事务整体回滚；已提交 claim 保留为 `running` 并转 UNKNOWN/Reconcile；不删除审计、不盲目重试、不因本地回滚推断外部 effect 未发生。
- **人工升级**：若外部 effect 可能已经发生，按 F-01 转 UNKNOWN/Reconcile；不得按“本地回滚”结论宣称外部未发生。
- **幂等/CAS 边界**：未提交事务不产生第二份状态；已提交 claim 只有同一条 Command，重放不新增行；UNKNOWN 未收敛前不能再次 claim。
- **Mock/真实**：崩溃注入在本地 SQLite 事务内；**真实 Herdr/Pane 崩溃未验证**。

### F-03 Agent 进程退出 / Session 消失 / 身份失配

- **描述**：Agent 进程退出、Pane 消失或 probe 的 pane/native identity 不匹配；Session 信号不得直接推进 Task/Attempt。
- **三类信号**：
  - 进程/P：`process_alive=false/unknown`，`sessions.state=exited|missing|unknown`，pane/native id 不匹配。
  - DB/D：`sessions.state` 更新；`tasks` 与 `attempts` 的 status/version 不被 Session 信号直接改写。
  - 事件/E：`watch.agent_activity` 等观察事件；不得凭空产生 Task 完成事件。
- **阈值/触发**：Session 观察为 `exited`/`missing`；identity 校验失败；终态后再来的 working 快照。
- **证据（实跑通过）**：
  - `tests/test_domain_m104.py::DomainM104Tests::test_session_signals_never_touch_task_or_attempt_rows`
  - `tests/test_domain_m104.py::DomainM104Tests::test_session_machine_requires_reprobe_before_revival`
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_identity_mismatch_fails_closed_to_unknown`
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_late_working_poll_cannot_follow_execution_finished`
- **安全动作**：fail closed 到 UNKNOWN；不自动复活 Session、不创建替代 Pane、不把“进程退出”当作 Task 完成；Attempt 由显式 recovery 收敛。
- **人工升级**：检查 pane/host 事实后走 Recovery；Attempt UNKNOWN 的 slot 在 Reconcile 前保持占用。
- **幂等/CAS 边界**：Session 复活必须先 reprobe 到 unknown；重复观察不重复事件；UNKNOWN Attempt 阻止第二次 `create_attempt`。
- **Mock/真实**：以 Session 状态与 probe 桩模拟退出，**没有真实 SIGKILL/Pane 消失注入**；真实 Herdr 未验证。§12.18 未单列该场景，本表以 domain/watcher 的相邻直接断言补齐，未把它写成“真实进程退出已验证”。

### F-04 进程存活但无进展

- **描述**：进程/Pane 仍存活，但超过 `no_progress_timeout_seconds` 没有产物进展。
- **三类信号**：
  - 进程/P：Session 仍为 working/idle，identity 校验通过。
  - DB/D：`last_progress_at` 保持 NULL/旧值；Attempt 仍 active。
  - 事件/E：`watch.no_progress_threshold` 至多一次。
- **阈值/触发**：`now >= baseline + no_progress_timeout_seconds`；默认 `3600s`（`briefs.DEFAULT_NO_PROGRESS_TIMEOUT_SECONDS`），测试用 20s 边界。baseline 取最后进度记录、Attempt 开始或 Session 创建时间，绝不因“活动”推进。
- **证据（实跑通过）**：
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_no_progress_and_deadline_thresholds_are_boundary_idempotent`
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_repeat_does_not_turn_logless_poll_into_activity_or_progress`
- **安全动作**：只发阈值事件；不自动 kill、不自动派新 Attempt、不消耗 LLM Token 轮询。
- **人工升级**：由 Recovery 以 `watch.no_progress_threshold` 为 trigger 升级到 `needs_human`（F-07）。
- **幂等/CAS 边界**：同一触发事件只插入一次；重复 tick 不追加第二份；任务版本不被观察事件改写。
- **Mock/真实**：时钟与 Session 观察为桩；真实工作负载阈值校准未验证。

### F-05 活动存在但无产物进展

- **描述**：Agent 有 working/活动心跳，但没有 WorkerReport、artifact 或可验证产物进展。
- **三类信号**：
  - 进程/P：Session working，`watch.agent_activity` 有更新。
  - DB/D：`last_progress_at` 仍为 NULL；没有新的 durable progress record。
  - 事件/E：`watch.agent_activity` 与 `watch.task_progress` 分离。
- **阈值/触发**：活动事件不等于进度；进度只来自持久报告/证据。
- **证据（实跑通过）**：
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_repeat_does_not_turn_logless_poll_into_activity_or_progress`
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_idle_to_working_cycle_records_new_activity_with_predecessor`
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_verified_working_emits_executing_once`
- **安全动作**：不把活动换算成进度；不以活动刷新增进度时钟；不触发完成。
- **人工升级**：超过阈值按 F-04/F-07 处理。
- **幂等/CAS 边界**：活动事件按确定 key 去重；working 只产生一次 `attempt.executing`；重复 poll 不追加活动。
- **Mock/真实**：无真实 Harness 活动流；真实 Token/产物观测未验证。§12.18 指向 `test_events_m204.py` 不准确——该文件只有模块 smoke 用例，阈值/活动证据实际在 `test_watcher_m204.py`。

### F-06 任务超时（deadline）

- **描述**：Brief 的 `deadline_at` 到期，任务仍处于执行中。
- **三类信号**：
  - 进程/P：Session 可为 working/idle。
  - DB/D：Attempt 未完成，Task 版本/状态未被观察直接改写。
  - 事件/E：`watch.deadline_exceeded` 至多一次。
- **阈值/触发**：`now >= deadline_at`；测试用 `now + 20s`，并在边界与重复 tick 上验证幂等。
- **证据（实跑通过）**：
  - `tests/test_watcher_m204.py::WatcherM204Tests::test_no_progress_and_deadline_thresholds_are_boundary_idempotent`
- **安全动作**：只记录 deadline 事件；不自动取消、不自动重派；升级由 F-07 的 fenced Recovery 执行。
- **人工升级**：`deadline_exceeded` 作为 trigger 进入 Recovery/NEEDS_HUMAN。
- **幂等/CAS 边界**：重复 tick 不产生第二个 `watch.deadline_exceeded`；同一 Attempt 的触发事件唯一。
- **Mock/真实**：时钟为测试 Clock；真实长任务 deadline 未验证。

### F-07 任务超时升级

- **描述**：将合法的 Watcher 超时/无进展 trigger 以持久、fenced 的方式升级为 `needs_human`。
- **三类信号**：
  - 进程/P：当前 Leader lease 必须有效。
  - DB/D：Task 状态 `running→needs_human`；Attempt 保留；无第二次 Attempt。
  - 事件/E：`recovery.escalated`（idempotent event id 绑定 trigger）。
- **阈值/触发**：trigger 事件必须属于同一 project/task/attempt 且 reason 与事件 kind 匹配（`deadline_exceeded` 不能配 `no_progress_threshold`）。
- **证据（实跑通过）**：
  - `tests/test_recovery_m205.py::RecoveryM205Tests::test_escalation_event_is_bound_to_exact_timeout_reason_and_lease`
- **安全动作**：错误 reason/事件被拒绝且不写状态；合法升级只到 `needs_human`，不自动重试、不自动派工。
- **人工升级**：`needs_human` 队列；操作者决定 retry/cancel。
- **幂等/CAS 边界**：同一 trigger 的 `recovery.escalated` 使用稳定 event id；任务已是 `needs_human` 时重放返回同一任务；Task CAS 版本不重复 bump。
- **Mock/真实**：本地 SQLite + 测试时钟；真实 Watcher 负载未验证。

### F-08 max Attempts 耗尽

- **描述**：Task 已达到 `max_attempts`，禁止再创建 Attempt；需显式 retry approval 或升级。
- **三类信号**：
  - 进程/P：无 occupying Attempt 时才允许升级；UNKNOWN slot 仍占用。
  - DB/D：`attempts` 计数达到 `tasks.max_attempts`；`create_attempt` 硬拒；`recovery.retry_approved` 才可回到 READY。
  - 事件/E：`recovery.attempts_exhausted`、`command.*`。
- **阈值/触发**：`max_attempts` 默认 3、最小 1；`COUNT(attempts) >= max_attempts` 即拒绝；测试用 1 验证拒绝、用 2 验证一次批准后仍不创建第二行（新 Attempt 由后续正常流程创建）。
- **证据（实跑通过）**：
  - `tests/test_recovery_m205.py::RecoveryM205Tests::test_create_bounds_and_max_attempts_default`
  - `tests/test_recovery_m205.py::RecoveryM205Tests::test_retry_approval_cap_and_previous_outcome`
  - `tests/test_recovery_m205.py::RecoveryM205Tests::test_retry_approval_success_and_same_key_exact_replay`
  - `tests/test_scheduler_m202.py::SchedulerTests::test_dispatch_enforces_attempt_cap_and_escalates_ready_and_running`
- **安全动作**：不静默创建“第 N+1 次”；达到上限转 NEEDS_HUMAN/等待显式批准；不把 UNKNOWN 当作空闲。
- **人工升级**：人类提交 `recovery.retry_approved`（带 actor/reason/idempotency key）并具备新 Attempt 预算。
- **幂等/CAS 边界**：同 key retry approval 重放返回同一 Command/状态，不新增 Attempt/事件；UNKNOWN Attempt 的 slot 通过 CAS 保持占用。
- **Mock/真实**：本地调度/恢复；真实负载下的上限校准未验证。

### F-09 重复 completed / 完成快照重放

- **描述**：同一 Attempt 的 `finish` 被重复提交，或 Runtime 快照反复携带旧成员的 `phase=completed`；旧完成不得作用于新 Attempt，也不得重复推进 Task。
- **三类信号**：
  - 进程/P：成员 `phase=completed`、`live_state=done`；旧/新 member 绑定不同 Attempt。
  - DB/D：旧 Attempt `finished`；新 Attempt 仍 `created`；Task 不因旧快照完成。
  - 事件/E：`attempt.finished`/Runtime 观察事件不重复；重复 transition 被拒。
- **阈值/触发**：Attempt 已 `finished` 后再次 `finish`；同一 completed 快照被 sync 两次；旧 completed member 出现在新 Attempt 的 sync 列表中。
- **证据（实跑通过）**：
  - `tests/test_domain_m104.py::DomainM104Tests::test_attempt_machine_happy_and_illegal_edges`（`finished` 后重复 `finish` 抛 `IllegalTransitionError`）
  - `tests/test_runtime_adapter_m402.py::AdapterRoutingTests::test_completed_historical_member_cannot_complete_fresh_retry`（旧 completed member 在 retry 前被访问；重复 sync 幂等；新 Attempt 仍 `created`，Task 仍 `running`）
- **安全动作**：完成只对“精确绑定的 Attempt + 当前 Task 版本”生效；重复完成拒绝/无操作；旧快照不能跨 Attempt 传播完成。
- **人工升级**：若出现无法归属的完成快照，保持 Task/Attempt 事实并转人工检查，不伪造完成。
- **幂等/CAS 边界**：Attempt 状态机终态冻结；Runtime sync 使用 phase transition（`entered_completed`）而非“当前 phase 是 completed”重复推进；重复快照无新增状态变更。
- **Mock/真实**：Runtime 快照为进程内状态；**真实 Codex/OpenCode/Claude 完成回执未验证**。§12.18 把“重复 completed”映射到 `test_recovery_m205.py`/`test_schema_v7_m205.py` **不准确**：前者覆盖 cancel/retry，后者只覆盖 schema v7 约束，均不断言重复完成；本表修订为上述两个用例。

### F-10 Leader 换届 / 失租 / epoch fencing

- **描述**：Leader 租约过期、被接管或主动释放；旧 Leader 的写必须被 fence，epoch 单调递增。
- **三类信号**：
  - 进程/P：`leader_lease.holder`、`epoch`、`expires_at`。
  - DB/D：过期租约可被接管并 bump epoch；stale epoch 的提交被拒；release 保留行。
  - 事件/E：接管/释放相关事件；不产生旧 epoch 的成功事件。
- **阈值/触发**：租约 TTL 到期；其他 holder 竞争；已释放/过期/被接管的 lease 再使用。
- **证据（实跑通过）**：
  - `tests/test_leader_m107.py::LeaderLeaseTests::test_expired_foreign_lease_taken_over_with_epoch_bump`
  - `tests/test_leader_m107.py::LeaderLeaseTests::test_require_lease_rejects_released_taken_over_and_expired`
  - `tests/test_leader_m107.py::LeaderLeaseTests::test_stale_epoch_from_previous_era_fenced_forever`
  - `tests/test_leader_m107.py::LeaderLeaseTests::test_release_is_idempotent_and_never_touches_foreign_leases`
  - `tests/test_leader_m107.py::LeaderLeaseTests::test_many_release_acquire_cycles_keep_monotonic_epochs`
  - `tests/test_scheduler_m202.py::SchedulerTests::test_lease_competition_renewal_and_expired_epoch_fencing`
  - `tests/test_scheduler_m202.py::SchedulerTests::test_dispatch_reserves_with_fence_and_read_only_plan_does_not_mutate`
- **安全动作**：所有外部副作用前重新校验 lease；stale 拒绝且零写入；接管后必须先处理上一轮的 sending/unknown。
- **人工升级**：租约异常/长期竞争由操作者检查持有者与进程；不手工伪造 epoch。
- **幂等/CAS 边界**：epoch 只增不减；release 幂等且不触碰他人 lease；重复 acquire 不重启 epoch。
- **Mock/真实**：单机 SQLite + 测试时钟模拟多 holder；**真实多进程/多机竞争未验证**。

### F-11 旧 Leader 在 Herdr / Wake / Verifier 外部调用期间失租

- **描述**：旧 Leader 已发出外部调用（Herdr 启动/Prompt、Wake 投递、Verifier 执行），返回前失去租约；结果可能已发生。
- **三类信号**：
  - 进程/P：旧 lease 过期/被接管；新 Leader epoch 更高。
  - DB/D：Command 仍 `running`；不得写入成功；Wake 可为 `sending`。
  - 事件/E：新 Leader 记录 `command.unknown`/`wake.unknown`；不产生第二次投递。
- **阈值/触发**：外部调用返回时 `require_project_lease` 失败；或接管后发现 `sending/running` 残留。
- **证据（实跑通过）**：
  - `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_stale_leader_can_never_commit_success`（成功后写被拒；旧 leader 连 confirm/expire 都不能做；由当前 leader 依据事实 reconcile）
  - `tests/test_verification_m206.py::VerificationM206Tests::test_lost_lease_records_unknown_and_prevents_verifier_reexecution`
  - `tests/test_wake_m209.py::WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent`
  - `tests/test_wake_m209.py::WakeM209Tests::test_stale_leader_rolls_back_new_wakes_and_scan_cursor`
- **安全动作**：只记录 UNKNOWN；不重发 Prompt、不重建 Pane、不重跑 Verifier、不自动派新 Attempt；由新 Leader 依据外部事实 Reconcile。
- **人工升级**：检查 Herdr Pane/Prompt 历史或 Verifier 输出，提交 actor/note/evidence 的 Reconcile。
- **幂等/CAS 边界**：同一 Command/Wake 行保持唯一；UNKNOWN 后不能直接 confirm；Reconcile 只从 UNKNOWN 做一次 CAS。
- **Mock/真实**：外部调用为桩/进程内返回；**真实 Herdr 失租窗口未验证**。Wake 的 `sending -> unknown` 在修订前没有直接测试，见 F-16。

### F-12 旧 Leader 在 GitHub 调用期间失租（Fake 外部）

- **描述**：旧 Leader 在 PR create/merge 外部调用期间失租或响应丢失；GitHub 侧可能已发生，Core 不能盲目再创建 PR/Commit。
- **三类信号**：
  - 进程/P：旧 lease 过期/被接管。
  - DB/D：`commands` 为 running/unknown；`pr_evidence`/`approvals` 不重复；不出现第二个 PR/Commit 证据。
  - 事件/E：`command.unknown`、`delivery_pr_reconciled` 等；成功后只收敛一次。
- **阈值/触发**：create/merge 返回丢失；stale lease 下 approve/merge。
- **证据（实跑通过）**：
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_stale_leader_cannot_approve_or_merge`
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_lost_create_response_reconciles_to_adoption_not_duplicate`
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_lost_merge_response_reconciles_to_done_once`
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_unknown_sync_command_requires_reconcile`
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_idempotent_replay_same_key_and_settled_convergence`
  - `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_open_pr_adoption_never_duplicates`
- **安全动作**：以 GitHub 事实（已有 PR/merge 状态）adopt/reconcile；不创建第二个 PR/Commit；UNKNOWN 未收敛前禁止再次 prepare/merge。
- **人工升级**：检查 PR/commit 事实后显式 Reconcile；真实 GitHub 权限/网络错误转人工。
- **幂等/CAS 边界**：同 key 重放复用同一 Command；已 settled 的证据不再变更；合并只完成一次 Task。
- **Mock/真实**：`FakeGitHub` + 本地 git；**真实 GitHub 未验证**，GitHub Adapter 的真实验收归属 M4-05。原 §12.18 只说“可控 Fake 验证 Leader/Reconcile 边界”而未给出测试映射，本表补齐并明确 Fake 身份。

### F-13 Watcher / Dispatcher 重启

- **描述**：进程重启后，Wake 扫描游标、事件 seq 与未确认事件必须从持久事实恢复，不重复创建 Wake/链接/命令。
- **三类信号**：
  - 进程/P：进程重启/新连接。
  - DB/D：`wake_cursors.scanned_seq/acknowledged_seq/processed_seq` 持久；`wakes`/`wake_events` 唯一约束。
  - 事件/E：`events.seq` 持久单调；重放不重复插入。
- **阈值/触发**：进程退出后重开同一 SQLite；新 tick 从 cursor 继续。
- **证据（实跑通过）**：
  - `tests/test_wake_m209.py::WakeM209Tests::test_replay_and_restart_do_not_duplicate_wakes_or_event_links`
  - `tests/test_wake_m209.py::WakeM209Tests::test_page_limit_persists_cursor_and_next_tick_finishes_remaining_events`
  - `tests/test_wake_m209.py::WakeM209Tests::test_cursor_schema_rejects_regression_and_out_of_order_ack_processing`
  - `tests/test_events_m105.py::EventStoreM105Tests::test_seq_is_monotonic_and_persisted_across_reconnect`
  - `tests/test_events_m105.py::EventStoreM105Tests::test_rolled_back_events_are_invisible_and_committed_seq_keeps_increasing`
- **安全动作**：按 cursor 续扫；不重置已确认游标；不重复创建 Wake/事件链接；未确认事件保留。
- **人工升级**：游标异常/阻塞由操作者检查 `wake-cursor`/`wake-status`，不手工跳号。
- **幂等/CAS 边界**：`wake_events` 唯一约束；cursor 触发器拒绝回退/乱序 ack；重复 ingest 扫描 0 条新事件。
- **Mock/真实**：SQLite 重开模拟重启；**真实 Herdr Dispatcher 重启未验证**。

### F-14 CEO working 时多事件合并 / 延迟

- **描述**：CEO 处于 working，多个事件在同一窗口到达；普通 Wake 应合并/延迟，紧急策略另行处理，不能并发投递多条 Prompt。
- **三类信号**：
  - 进程/P：CEO Session `state=working`。
  - DB/D：同 dedupe key/window 合并为一个 Wake；priority 取最高；cursor 记录扫描位置。
  - 事件/E：`wake.pending`/`wake.sending` 不重复；working 时返回 `ceo_working`。
- **阈值/触发**：默认 30s 合并窗口、每页 200 条；`session.state` 非 idle 时隔离/延迟。
- **证据（实跑通过）**：
  - `tests/test_wake_m209.py::WakeM209Tests::test_ingest_merges_same_dedupe_window_and_keeps_highest_priority`
  - `tests/test_wake_m503.py::WakeBudgetM503Tests::test_working_ceo_defers_identically_without_budget`
  - `tests/test_wake_m503.py::WakeBudgetCliM503Tests::test_non_urgent_while_working_keeps_legacy_deferral`
- **安全动作**：working 时普通 Wake 保持 pending/延迟（测试断言 `deferred_reason=ceo_working`）；不打断 CEO；合并不丢最高优先级。
- **人工升级**：M5-03 的显式 urgent bypass/预算策略可另行升级；默认关闭，本文不把其当作 M2-07 已验收能力。
- **幂等/CAS 边界**：同窗口同 dedupe key 只建一个 Wake；`wake_events` 链按 seq 唯一；重复 tick 不重复创建。
- **Mock/真实**：Fake Herdr/本地 Session 状态；**真实 CEO 并发/真实 Prompt 未验证**。`test_wake_m503.py` 属 M5-03 套件，此处只作为 working 延迟语义的现有证据，不扩写 M5-03 验收。

### F-15 Wake ingest / pending 阶段崩溃

- **描述**：Wake 在读取事件、创建 Wake、绑定 event links 或推进 cursor 时崩溃；不得留下半创建的 Wake/游标。
- **三类信号**：
  - 进程/P：Leader 崩溃/被接管。
  - DB/D：`wakes`、`wake_events`、`wake_cursors` 在同一事务；stale leader 写入全部回滚。
  - 事件/E：不得出现“cursor 前进了但 Wake 没建”或反向半状态。
- **阈值/触发**：ingest 事务内失败；或旧 epoch ingest。
- **证据（实跑通过）**：
  - `tests/test_wake_m209.py::WakeM209Tests::test_stale_leader_rolls_back_new_wakes_and_scan_cursor`
  - `tests/test_wake_m209.py::WakeM209Tests::test_page_limit_persists_cursor_and_next_tick_finishes_remaining_events`
  - `tests/test_events_m105.py::EventStoreM105Tests::test_fault_injection_never_leaves_state_without_event`
- **安全动作**：整事务回滚；stale leader 不写 cursor/Wake；下次由当前 leader 从旧 cursor 续扫。
- **人工升级**：若外部事实不明，按 F-01/F-16 转 UNKNOWN；不手工改 cursor。
- **幂等/CAS 边界**：stale 回滚后 `get_cursor` 仍为 None/旧值；重复 ingest 不重复 links；分页 cursor 单调。
- **Mock/真实**：本地 SQLite；**真实 Dispatcher 崩溃/重启未验证**。

### F-16 Wake 投递后结果未知（`sending -> unknown`）【本次新增】

- **描述**：旧 Leader 已把 Wake 置为 `sending` 并绑定 `running` Command，但在外部 Prompt 投递结果确认前崩溃/失租；新 Leader 接管后只能记录“可能已投递”的 UNKNOWN，不得自动重试或盲目重发。
- **三类信号**：
  - 进程/P：旧 lease 过期，新 Leader epoch 更高；Herdr 侧是否收到 Prompt 不可由 Core 单方面证明。
  - DB/D：`wakes.state='sending'→'unknown'`；`commands.state='running'→'unknown'`；`command_id` 不变；cursor 的 acknowledged/processed 不前进。
  - 事件/E：一条 `wake.unknown`（带 `recovered_after_leader_takeover=true`）；不得出现第二条 `wake.sending` 或新 Command。
- **阈值/触发**：新 Leader 接管后调用 `wake.recover_interrupted_submissions`；处理所有 `state='sending'` 且绑定 `running` Command 的 Wake。测试中旧 lease TTL=60s，推进 61s 后由新 holder 接管。
- **证据（实跑通过，本次新增）**：
  - `tests/test_wake_m209.py::WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent`
  - 相邻既有证据：`tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_unknown_wake_submission_is_not_automatically_retried`
  - 相邻既有证据：`tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_unknown_wake_reconciliation_submitted_never_resends`
  - 相邻既有证据：`tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_unknown_wake_reconciled_not_delivered_is_blocked_not_requeued`
- **安全动作**：
  1. 记录 UNKNOWN 与 Command UNKNOWN，保留 detail（“inspect Herdr before resolving”）；
  2. 不自动重试/不盲目重发：Wake 不再是 pending，`admit_pending_wake` 在创建任何新 Command 前拒绝；
  3. 只有显式 `reconcile_wake_delivery`（actor/note/evidence）可收敛为 `submitted` 或 `blocked`；不创建替代 Command。
- **人工升级**：操作者检查 Herdr Pane/Prompt 历史；`delivered=true` → submitted，`delivered=false` → blocked（“automatic resend prohibited”），再由人类决定后续。
- **幂等/CAS 边界**：重复调用 recover 返回空元组，不新增 `wake.unknown` 事件、不新增 Command；`record_submission_result` 在非 `sending` 状态被拒；`reconcile_wake_delivery` 只接受一次 UNKNOWN→submitted/blocked，第二次被拒；命令总数始终 1，`wake.sending` 事件始终 1。
- **Mock/真实**：测试使用临时 SQLite + 内存状态，**没有真实 Herdr**。这里的“无第二次外部副作用”仅指 Core 未创建第二个 Command/事件，**不构成真实 Herdr exactly-once 证据**。§12.18 原称 `test_wake_m209.py` 覆盖“sending 中断下一次 dispatch 转 unknown”，但修订前该文件没有此用例，`recover_interrupted_submissions` 也无直接测试；本次新增用例纠正该映射。

### F-17 CEO 确认前崩溃 / bootstrap unknown

- **描述**：CEO bootstrap Prompt 已可能投递，但在 CEO 明确确认/宿主回执前崩溃；初始化必须保持 UNKNOWN 或 gate closed，不能自动重发。
- **三类信号**：
  - 进程/P：CEO Session/Pane/native Session 是否存在、是否漂移。
  - DB/D：`ceo_initializations.state`、`nonce_consumed_at`、`native_session_id`；不出现第二个 CEO 或第二次 bootstrap。
  - 事件/E：`ceo.initialization.*`；`assumed_default` 仅代表临时假设。
- **阈值/触发**：bootstrap Prompt 结果不明；nonce 过期/已消费；初始化未 initialized 时任何 scheduler/wake 派工。
- **证据（实跑通过）**：
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_crash_before_prompt_confirmation_remains_unknown`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_bootstrap_is_single_initial_path_and_unknown_is_not_resent_without_receipt`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_valid_agent_claim_stays_unverified_until_transport_assumption_is_recorded`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_successful_bootstrap_transport_uses_explicit_default_assumption`
- **安全动作**：gate closed；不重发 bootstrap、不轮换 nonce、不建立第二个 CEO；`assumed_default` 不当作可信宿主回执。
- **人工升级**：显式 Reconcile/重新发现必须遵循 live-only 规则；真实宿主回执缺失时保持未验证。
- **幂等/CAS 边界**：nonce 一次性；已消费 nonce 重放被拒；初始化状态 CAS 只允许一次绑定；重复调用不新增事件/Command。
- **Mock/真实**：本地 Skill/协议副本 + 内存状态；**真实 Codex/OpenCode/Claude 首次启动与可信宿主回执未验证**。

### F-18 协议版本不兼容

- **描述**：CEO Protocol 的 version/hash 与 Attempt pin 或 detached manifest 不一致；必须阻断派工。
- **三类信号**：
  - 进程/P：无有效协议绑定，不启动 CEO。
  - DB/D：`attempts.protocol_version/protocol_hash` 不可变；不伪造新 pin。
  - 事件/E：协议失败/阻断事件。
- **阈值/触发**：manifest version/hash 不匹配；artifact 缺失/改变；Attempt pin 不匹配；协议升级后旧 Attempt。
- **证据（实跑通过）**：
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_committed_protocol_matches_detached_manifest`
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_missing_or_changed_artifact_fails_closed`
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_manifest_version_and_attempt_pin_must_match`
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_attempt_persists_and_cannot_change_protocol_pin`
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_runtime_pins_ceo_attempt_and_blocks_changed_protocol_before_dispatch`
  - `tests/test_ceo_protocol_m108.py::CEOProtocolTests::test_missing_protocol_is_not_reconstructed`
- **安全动作**：fail closed；不重建协议、不改写 pin、不派工。
- **人工升级**：操作者更新协议/Attempt 或显式恢复；不得由 Agent 自述绕过。
- **幂等/CAS 边界**：pin 不可变；重复校验结果稳定；失败不产生新 pin/事件重复。
- **Mock/真实**：本地 manifest/文件；**真实 Harness 协议加载未验证**。

### F-19 初始化身份 / 技能 / 快照漂移

- **描述**：初始化的 Session、terminal、runtime Skill、协议或 task snapshot 在 bootstrap 前后漂移；必须 fail closed。
- **三类信号**：
  - 进程/P：CEO member/session/terminal/native identity。
  - DB/D：初始化绑定字段、`runtime_skill_hash`、`snapshot_digest`。
  - 事件/E：初始化失败/阻断事件；不产生 initialized。
- **阈值/触发**：Skill 字节/hash 改变、symlink、协议改变、task snapshot 改变、nonce 重放/过期、身份漂移。
- **证据（实跑通过）**：
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_nonce_is_one_use_expiry_replay_and_binding_drift_fail_closed`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_protocol_and_terminal_session_drift_fail_closed`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_runtime_skill_drift_before_admitted_bootstrap_fails_closed`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_task_snapshot_drift_before_admitted_bootstrap_fails_closed`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_late_native_session_reconciliation_rejects_identity_drift`
  - `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_live_process_identity_blocks_wake_admission_without_side_effects`
- **安全动作**：gate closed；不 fallback 到 live-only 绕过 Scheduler/Wake；不建立第二个 CEO；不因漂移自动重发。
- **人工升级**：按 live-only 规则人工 Reconcile，记录 actor/reason/identity 证据；真实宿主回执未取得时保持 UNKNOWN。
- **幂等/CAS 边界**：nonce 单次消费；challenge 只能在 Prompt Command claim 前刷新；重复漂移检查不写 initialized。
- **Mock/真实**：本地文件/进程指纹桩；**真实 Harness 安装树与宿主回执未验证**。

### F-20 Core 重启 / 事件回放

- **描述**：Core 进程重启后从 SQLite 恢复事件 seq，重放不得重复可见事件、不得跳过未确认事件。
- **三类信号**：
  - 进程/P：新进程/新连接。
  - DB/D：`events.seq` 持久；rollback 事件不可见；`wake_cursors` 保留。
  - 事件/E：重连后 seq 单调、无重复。
- **阈值/触发**：进程重启/重连；事务回滚；cursor 重放。
- **证据（实跑通过）**：
  - `tests/test_events_m105.py::EventStoreM105Tests::test_seq_is_monotonic_and_persisted_across_reconnect`
  - `tests/test_events_m105.py::EventStoreM105Tests::test_rolled_back_events_are_invisible_and_committed_seq_keeps_increasing`
  - `tests/test_wake_m209.py::WakeM209Tests::test_replay_and_restart_do_not_duplicate_wakes_or_event_links`
- **安全动作**：从 durable seq 恢复；未提交事件不可见；未确认事件保留；不重复生成 Wake。
- **人工升级**：若 seq/游标异常，停投并人工检查 SQLite 事实，不手工“补齐”事件。
- **幂等/CAS 边界**：seq 单调；rollback 不占可见 seq；重放无重复链接。
- **Mock/真实**：SQLite 重开；**真实 Core 进程重启与真实事件源未验证**。

### F-21 report Verifier 写入前后崩溃 / 失租

- **描述**：Verifier 外部进程已返回，但结果写入前 Leader 失租或进程崩溃；不得重跑外部 Verifier 或伪造结果。
- **三类信号**：
  - 进程/P：Leader lease 失效；Verifier 子进程已结束。
  - DB/D：Verification Command `unknown`；`verifications` 不产生行；不确认成功。
  - 事件/E：`command.unknown`；无伪造 pass 事件。
- **阈值/触发**：Verifier 返回后 `require_project_lease` 失败；verifier timeout/输出溢出等边界。
- **证据**：
  - **直接进程崩溃注入：`NO AUTOMATED EVIDENCE`**；现有直接用例注入的是外部返回后的 Leader 失租（等价于成功提交被 fence）。
  - `tests/test_verification_m206.py::VerificationM206Tests::test_lost_lease_records_unknown_and_prevents_verifier_reexecution`
  - `tests/test_verification_m206.py::VerificationM206Tests::test_cleanup_waits_are_bounded_and_timeout_returns_unknown_exit_code`
  - `tests/test_verification_m206.py::VerificationM206Tests::test_only_passing_scout_verification_and_acceptance_can_finish_task`
  - `tests/test_verification_m206.py::VerificationM206Tests::test_verification_rejects_stale_task_brief_report_binding`
- **安全动作**：记录 UNKNOWN；不重跑 Verifier；不写 verification 行；由当前 Leader 依据外部输出/证据 Reconcile。
- **人工升级**：操作者检查 Verifier 输出/artifact 后显式 Reconcile。
- **幂等/CAS 边界**：同 key 不重跑；UNKNOWN 阻止再次 `run_verification`；验证结果只落一次。
- **Mock/真实**：外部 verifier 以 mock `_run_bounded` 模拟失租，其余为真实本地子进程边界；**真实 CI/Verifier 服务未验证**。不把失租用例写成“进程崩溃已直接验证”。

### F-22 Approval 写入前后崩溃

- **描述**：Approval 的 Command 已确认/决策已写入之间发生崩溃，审批与 Task 完成必须原子收敛，不能重复完成。
- **三类信号**：
  - 进程/P：审批进程崩溃/失租。
  - DB/D：`approvals` 行、`commands` 状态、Task 版本。
  - 事件/E：`command.*`/审批事件不重复。
- **阈值/触发**：审批 Command 确认与 `approvals` 写入之间的崩溃窗口。
- **证据**：
  - **直接崩溃注入：`NO AUTOMATED EVIDENCE`**。现有套件没有在“Approval Command confirmed”与“approvals 行写入”之间注入进程崩溃的用例。
  - 相邻证据（实跑通过）：`tests/test_verification_m206.py::VerificationM206Tests::test_only_passing_scout_verification_and_acceptance_can_finish_task`（同 key 重放返回同一 approval，Task 只完成一次，`approvals` 仅一行）。
  - 事务原子性依据（实跑通过）：`tests/test_events_m105.py::EventStoreM105Tests::test_fault_injection_never_leaves_state_without_event`、`tests/test_events_m105.py::CommandServiceM105Tests::test_fault_injection_no_command_or_event_without_state`。
- **安全动作**：Approval 决策与 Command 在同一 SQLite 事务；崩溃则整体回滚；同 key 重放收敛。
- **人工升级**：若出现 UNKNOWN/不一致，人工检查审批事实并 Reconcile，不重复 accept。
- **幂等/CAS 边界**：同 key 同内容重放同 approval；不同决策冲突；Task 版本只 bump 一次。
- **Mock/真实**：本地事务 + 同 key 重放；**没有真实崩溃注入**，因此不得声称 Approval 写入前后崩溃已被直接验证。

### F-23 未知 Token 用量保持 NULL

- **描述**：外部未提供 Token 用量时，Core 必须记录 NULL，不得写成 0 或估算值。
- **三类信号**：
  - 进程/P：Provider/Harness 未返回 usage。
  - DB/D：`usage` 相关列 NULL；聚合区分 unknown/unavailable。
  - 事件/E：带 `total_tokens=null` 的持久记录；不伪造成本。
- **阈值/触发**：usage 缺失/字段不一致；scheduler 读取任务用量。
- **证据（实跑通过）**：
  - `tests/test_usage_m504.py::UsageM504Tests::test_nulls_are_preserved_never_zeroed`
  - `tests/test_usage_m504.py::UsageM504Tests::test_empty_totals_are_unavailable_not_zero`
  - `tests/test_usage_m504.py::UsageM504Tests::test_task_token_usage_is_null_aware_for_the_scheduler_seam`
  - 幂等记录：`tests/test_usage_m504.py::UsageM504Tests::test_records_are_durable_idempotent_and_role_separable`
- **安全动作**：NULL 原样保留；聚合不把 NULL 当 0；调度器对 unknown 采用保守策略；不编造成本。
- **人工升级**：账单/配额对账由人工完成，不把 unknown 当低成本依据。
- **幂等/CAS 边界**：报告记录按 digest 幂等；重放不追加第二行；聚合不重复计数。
- **Mock/真实**：本地 usage ledger；**真实 Provider 账单未验证**。该场景属 M5-04 套件，本表只补 M2-07 的“未知 Token 保持 NULL”边界，不扩写 M5-04 验收。

## 5. §12.18 映射审计

### 5.1 准确的映射

| §12.18 原映射 | 审计结论 | 实际测试 |
| --- | --- | --- |
| Leader 换届/失租/epoch fencing → `test_leader_m107.py`、`test_scheduler_m202.py` | 准确 | `tests/test_leader_m107.py::LeaderLeaseTests` 的 epoch/接管/释放；`tests/test_scheduler_m202.py::SchedulerTests::test_lease_competition_renewal_and_expired_epoch_fencing`、`tests/test_scheduler_m202.py::SchedulerTests::test_dispatch_reserves_with_fence_and_read_only_plan_does_not_mutate` |
| 进程存活但无进展 / 任务超时 → `test_watcher_m204.py` | 准确 | `tests/test_watcher_m204.py::WatcherM204Tests::test_no_progress_and_deadline_thresholds_are_boundary_idempotent`、`tests/test_watcher_m204.py::WatcherM204Tests::test_repeat_does_not_turn_logless_poll_into_activity_or_progress` |
| 任务超时升级、max Attempts → `test_recovery_m205.py` | 准确 | `tests/test_recovery_m205.py::RecoveryM205Tests::test_escalation_event_is_bound_to_exact_timeout_reason_and_lease`、`tests/test_recovery_m205.py::RecoveryM205Tests::test_create_bounds_and_max_attempts_default`、`tests/test_recovery_m205.py::RecoveryM205Tests::test_retry_approval_cap_and_previous_outcome` |
| 启动/提交歧义 → `test_runtime_adapter_m107.py` | 准确 | `tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_unknown_then_expired_reconcile`、`tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_unknown_recording_stays_available_after_lease_loss`、`tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_stale_leader_can_never_commit_success` |
| Verifier 写入前后崩溃与 lease 丢失 → `test_verification_m206.py` | Verifier 侧准确 | `tests/test_verification_m206.py::VerificationM206Tests::test_lost_lease_records_unknown_and_prevents_verifier_reexecution`；Approval 侧不完整，见 5.2 |
| 协议版本不兼容 → `test_ceo_protocol_m108.py` | 准确 | `tests/test_ceo_protocol_m108.py::CEOProtocolTests` 的 manifest/version/pin/artifact 用例 |
| 初始化漂移 → `test_ceo_initialization_m208.py` | 准确 | `tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests` 的 nonce/skill/snapshot/identity drift 用例 |
| Wake 游标单调 → `test_wake_m209.py` | 准确 | `tests/test_wake_m209.py::WakeM209Tests::test_cursor_schema_rejects_regression_and_out_of_order_ack_processing`、`tests/test_wake_m209.py::WakeM209Tests::test_stale_leader_rolls_back_new_wakes_and_scan_cursor` |

### 5.2 不准确 / 需要修订的映射

| §12.18 原映射 | 问题 | 修订后的证据 |
| --- | --- | --- |
| `test_events_m204.py` 覆盖“阈值边界幂等、deadline、activity 刷新不推进进展时钟” | **不准确**：该文件只有 `EventM204ModuleSmoke.test_module_loads`，是模块发现占位，没有任何阈值/事件逻辑。 | `tests/test_watcher_m204.py::WatcherM204Tests::test_no_progress_and_deadline_thresholds_are_boundary_idempotent`、`test_repeat_does_not_turn_logless_poll_into_activity_or_progress`、`test_idle_to_working_cycle_records_new_activity_with_predecessor` |
| “重复 completed” → `test_recovery_m205.py`、`test_schema_v7_m205.py` | **不准确**：`recovery_m205` 覆盖 cancel/retry/UNKNOWN，`schema_v7` 只覆盖 schema 约束，均无重复完成断言。 | `tests/test_domain_m104.py::DomainM104Tests::test_attempt_machine_happy_and_illegal_edges`（重复 `finish` 被拒）；`tests/test_runtime_adapter_m402.py::AdapterRoutingTests::test_completed_historical_member_cannot_complete_fresh_retry`（旧完成快照不作用于新 Attempt，重复 sync 幂等） |
| Wake “sending 中断下一次 dispatch 转 unknown” → `test_wake_m209.py` | **不准确/缺失**：修订前 `test_wake_m209.py` 没有该用例；`recover_interrupted_submissions` 无直接测试。 | 本次新增 `tests/test_wake_m209.py::WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent`；既有 `test_ceo_initialization_m208.py` 的 UNKNOWN submission/reconcile 用例作为相邻证据 |
| Wake “重放不重复 Wake/命令链接” → `test_wake_m209.py` | **部分准确**：`test_replay_and_restart_do_not_duplicate_wakes_or_event_links` 证明重复 Wake/`wake_events` 不重复、且该 fixture 不创建 Command；它没有直接覆盖“已有 Command 链接的 Wake 被重放”这一形态。 | 重复 Wake/链接：`test_replay_and_restart_do_not_duplicate_wakes_or_event_links`；Command 链接/UNKNOWN：F-16 新用例 + `test_ceo_initialization_m208.py` 的 UNKNOWN 用例 |
| 启动响应丢失 → `test_events_m105.py`（“故障注入不留下半状态”） | **部分准确**：`m105` 证明通用事务原子性与 UNKNOWN 状态机，不是启动路径本身。 | 启动路径：`test_runtime_adapter_m107.py` 对应用例；`m105` 保留为原子性/UNKNOWN 支撑证据 |
| Verifier/Approval 写入前后崩溃 → `test_verification_m206.py` | **过宽**：Verifier 失租有直接用例；Approval 的“Command confirmed 与 approvals 行之间崩溃”没有直接崩溃注入。 | Verifier：`test_lost_lease_records_unknown_and_prevents_verifier_reexecution`；Approval：标 `NO AUTOMATED EVIDENCE`，仅同 key 重放/事务原子性相邻证据 |
| GitHub 失租窗口“可控 Fake 验证”但无测试引用 | **映射缺失**：§12.18 只声明 Fake，未列测试。 | `tests/test_delivery_m405.py::DirectPrDeliveryTests::test_stale_leader_cannot_approve_or_merge`、`test_lost_create_response_reconciles_to_adoption_not_duplicate`、`test_lost_merge_response_reconciles_to_done_once`、`test_unknown_sync_command_requires_reconcile`（FakeGitHub） |
| `test_schema_v7_m205.py` 被归入“UNKNOWN 占位” | **不准确**：该文件只验证 v7 列默认值/约束，不覆盖 UNKNOWN 生命周期。 | UNKNOWN：`tests/test_events_m105.py::CommandServiceM105Tests::test_unknown_requires_note_and_closes_only_via_reconcile`、`tests/test_recovery_m205.py::RecoveryM205Tests::test_cancel_unknown_reconciles_no_stop_or_confirmed_stop`、`tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests` 的 UNKNOWN Wake 用例 |

### 5.3 修订前无对应测试、现已补测或明确标记的场景

| 场景 | 修订前 | 处置 |
| --- | --- | --- |
| Wake `sending -> unknown`（旧 Leader 中断） | **无直接测试** | 已新增 F-16 用例；测试断言 UNKNOWN、禁止自动重发、重复 recover 不产生第二次 Command/事件、显式 Reconcile 才收敛 |
| 重复 completed | 原映射指向的文件不覆盖 | 已修订为 `tests/test_domain_m104.py::DomainM104Tests::test_attempt_machine_happy_and_illegal_edges` + `tests/test_runtime_adapter_m402.py::AdapterRoutingTests::test_completed_historical_member_cannot_complete_fresh_retry` |
| `events_m204` 阈值/deadline/activity | 文件仅 smoke，无实际覆盖 | 已修订为 `test_watcher_m204.py`；`events_m204` 不再作为故障证据 |
| Approval 写入中途崩溃 | 无直接崩溃注入 | 明确标 `NO AUTOMATED EVIDENCE`，仅列同 key 重放与事务原子性相邻证据，不伪造 |
| Verifier 外部返回后的进程崩溃 | 无直接进程崩溃注入（失租已直接覆盖） | F-21 明确把“进程崩溃”标 `NO AUTOMATED EVIDENCE`；不把失租用例写成崩溃用例 |
| `submitted -> acknowledged` 精确崩溃点 | 无直接崩溃注入 | 仅由持久生命周期/游标约束佐证，标为部分证据；不声称已验证该精确窗口 |
| 真实 Agent 进程 SIGKILL / Pane 消失 | 无真实进程注入 | 以 Session 状态/身份失配模拟；标为 PARTIAL，真实 Herdr 未验证 |
| 真实 Herdr/GitHub/Harness 外部 exactly-once | 从未有真实外部验证 | 全文按 Mock/Fake 分栏；不把 Core 无第二次写当作外部 exactly-once |

## 6. 跨场景安全性质（受控状态不重复提交）

| 安全性质 | 证据 |
| --- | --- |
| 歧义期间不盲目重发 Prompt / 不重建 Pane | F-01、F-11、F-16、F-17；`tests/test_runtime_adapter_m107.py::RuntimeAdapterTests::test_unknown_then_expired_reconcile`、`tests/test_wake_m209.py::WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent`、`tests/test_ceo_initialization_m208.py::CEOInitializationM208Tests::test_crash_before_prompt_confirmation_remains_unknown` |
| 歧义期间不自动派发新 Attempt | F-08、F-11、F-16；`tests/test_domain_m104.py::DomainM104Tests::test_unknown_attempt_occupies_slot_and_rolls_back_the_cas`、`tests/test_recovery_m205.py::RecoveryM205Tests::test_retry_approval_cap_and_previous_outcome`、`tests/test_scheduler_m202.py::SchedulerTests::test_dispatch_enforces_attempt_cap_and_escalates_ready_and_running` |
| UNKNOWN 不自动重试 | F-01、F-11、F-16、F-21；`tests/test_events_m105.py::CommandServiceM105Tests::test_unknown_requires_note_and_closes_only_via_reconcile`、`tests/test_verification_m206.py::VerificationM206Tests::test_lost_lease_records_unknown_and_prevents_verifier_reexecution`、F-16 新用例 |
| 事件/Wake 可回放且未确认事件保留 | F-13、F-20；`tests/test_wake_m209.py::WakeM209Tests::test_replay_and_restart_do_not_duplicate_wakes_or_event_links`、`tests/test_events_m105.py::EventStoreM105Tests::test_seq_is_monotonic_and_persisted_across_reconnect` |
| 受控状态不重复提交 | F-02、F-09、F-16、F-22；事务回滚、Attempt 终态冻结、同 key 重放、Approval same-key replay |
| 未知 Token 保持 NULL | F-23；`tests/test_usage_m504.py::UsageM504Tests::test_nulls_are_preserved_never_zeroed`、`tests/test_usage_m504.py::UsageM504Tests::test_empty_totals_are_unavailable_not_zero` |
| 外部调用期间失租转 Reconcile | F-11、F-12、F-21；stale leader 零成功写入，当前 leader 依事实 Reconcile |

## 7. 复跑命令与证据记录

### 7.1 环境

- Python 3.13.14（macOS arm64）
- pytest 9.1.1
- 临时 SQLite / 进程内 Fake；无网络、无真实 Herdr/GitHub 调用

### 7.2 复跑命令

```bash
# 映射中引用的定向用例（逐 node id）
python3 -m pytest -q <本文档列出的 tests/...::Class::test ...>

# 相关套件
python3 -m pytest -q \
  tests/test_wake_m209.py \
  tests/test_events_m105.py \
  tests/test_events_m204.py \
  tests/test_runtime_adapter_m107.py \
  tests/test_leader_m107.py \
  tests/test_scheduler_m202.py \
  tests/test_watcher_m204.py \
  tests/test_recovery_m205.py \
  tests/test_schema_v7_m205.py \
  tests/test_verification_m206.py \
  tests/test_ceo_protocol_m108.py \
  tests/test_ceo_initialization_m208.py \
  tests/test_runtime_adapter_m402.py \
  tests/test_domain_m104.py \
  tests/test_wake_m503.py \
  tests/test_delivery_m405.py \
  tests/test_usage_m504.py

# 全量回归
python3 -m pytest tests/ -q
```

### 7.3 本次实跑计数（2026-11-29）

| 套件 | 结果 |
| --- | --- |
| `tests/test_wake_m209.py`（含新增用例） | **12 passed** |
| `tests/test_events_m105.py` | 38 passed, 4 subtests passed |
| `tests/test_events_m204.py` | 1 passed（仅模块 smoke，不作为故障证据） |
| `tests/test_runtime_adapter_m107.py` | 20 passed |
| `tests/test_leader_m107.py` | 13 passed, 3 subtests passed |
| `tests/test_scheduler_m202.py` | 10 passed |
| `tests/test_watcher_m204.py` | 11 passed |
| `tests/test_recovery_m205.py` | 12 passed, 4 subtests passed |
| `tests/test_schema_v7_m205.py` | 2 passed（schema 约束，不作为生命周期证据） |
| `tests/test_verification_m206.py` | 9 passed |
| `tests/test_ceo_protocol_m108.py` | 9 passed |
| `tests/test_ceo_initialization_m208.py` | 49 passed, 5 subtests passed |
| `tests/test_runtime_adapter_m402.py` | 16 passed |
| `tests/test_domain_m104.py` | 36 passed |
| `tests/test_wake_m503.py` | 32 passed（M5-03 套件，仅作 F-14 相邻证据） |
| `tests/test_delivery_m405.py` + `tests/test_github_adapter_m405.py` | 52 passed, 38 subtests passed |
| `tests/test_usage_m504.py` | 25 passed, 5 subtests passed |
| **本文档引用的定向 node id 集合** | **85 passed, 7 subtests passed**，退出码 0 |
| **全量 `tests/`** | **1820 passed, 4 skipped, 722 subtests passed**，退出码 0 |

> 全量计数说明：本尝试开始时（peer 并发改动落地前）基线为 **1818 passed, 4 skipped**；本尝试新增 1 个 Wake 用例，当前工作树同时包含 peer 对 `tests/test_herdr_adapter.py`、`tests/test_web_m306.py` 等的并发改动。1820 是当前整树计数，不把 peer 新增用例算作本尝试证据；本尝试自有文件 `tests/test_wake_m209.py` 为 12 passed。

### 7.4 未验证清单（不得解读为通过）

1. **真实 Herdr**：Prompt 投递、Pane 创建/消失、native Session 绑定、真实重启恢复、身份漂移、宿主回执。
2. **真实 GitHub**：PR create/merge、失租/响应丢失、真实 API 幂等；本文只有 FakeGitHub。
3. **真实 Harness**：Codex/OpenCode/Claude 的首次初始化、完成回执、协议/技能加载。
4. **真实进程崩溃**：SIGKILL、Pane 消失、断电/磁盘故障；本文用事务回滚/Session 状态模拟。
5. **Approval 写入中途崩溃 / Verifier 外部返回后的进程崩溃**：无直接崩溃注入；Verifier 失租有直接用例，Approval 标 `NO AUTOMATED EVIDENCE`。
6. **`submitted -> acknowledged` 精确崩溃点**：无直接崩溃注入，只有持久生命周期/游标约束佐证。
7. **外部副作用 exactly-once**：本文所有“无第二次外部副作用”仅指 Core 持久层无第二个 Command/事件/Attempt，不构成 Herdr/GitHub 的 exactly-once 证据。

## 8. 变更记录

- **2026-11-29**：新增本矩阵文档；审计并修订 §12.18 的故障映射（`events_m204`、重复 completed、Wake `sending -> unknown`、Wake 命令链接、Verification/Approval 宽度、GitHub Fake 映射）。
- **2026-11-29**：`tests/test_wake_m209.py` 新增 `WakeInterruptedSubmissionM209Tests::test_interrupted_sending_becomes_unknown_and_is_never_auto_resent`，覆盖旧 Leader 中断后 `sending -> unknown`、禁止自动重发、重复 recover 不产生第二次 Command/事件、显式 Reconcile 才收敛。
- 本文档不修改 `teamcraft/**`、其它 docs/tests、既有测试断言；不 commit/push。
