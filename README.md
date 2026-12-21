<p align="right"><a href="README.zh-CN.md">简体中文</a></p>

<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/TeamCraftLogoHorizontal-dark.png"><img src="assets/TeamCraftLogoHorizontal-transparent.png" alt="TeamCraft 团匠" width="560"></picture></h1>

<p align="center">
  <strong>Specialized AI agents, working as one delivery team.</strong>
</p>

TeamCraft is a stateful software team orchestration skill built on Herdr. It starts with a chief engineer acting as CEO. The CEO can then assemble CTO, developer, designer, tester, or custom specialists as the task requires. Each member runs in an independent pane and works toward delivery with an explicit role, file scope, and acceptance evidence.

The skill's technical name is `teamcraft`. It provides executable tools for managing a team's lifecycle rather than an unsupervised, fully autonomous delivery system. The CEO handles decomposition, delegation, and review; a human should still confirm final integration and release decisions.

## What it solves

Multi-agent development can easily lead to duplicate assignments, overlapping edits, repeated starts after failures, and uncertainty over whether a task was submitted. TeamCraft addresses these issues with:

- **On-demand staffing:** Only the CEO starts by default. The CEO decides whether the task needs a CTO, developer, designer, tester, or another specialist.
- **Separate harness and role choices:** The role defines responsibility, while `--kind` selects a Herdr-supported harness such as Codex or OpenCode.
- **Ownership coordination:** Every editing task must declare project-relative file or directory scopes. Overlapping scopes among active members are rejected.
- **Read-only members:** Reviews, research, and acceptance checks can use `--read-only` without reserving an edit scope.
- **Persistent state:** Members, pane identities, ownership scopes, and execution phases are stored in `.teamcraft/teamcraft.db` (SQLite).
- **Safe recovery:** `resume` checks the terminal and native agent session. When the outcome is ambiguous, it inspects by default instead of submitting a task again.
- **Live status checks:** `status` reports `blocked`, `working`, `idle`, `done`, `unknown`, or `missing` rather than treating cached state as live state.
- **Concurrency protection:** Runtime state changes commit in SQLite transactions under a project-level leader lease with epoch fencing, while per-member lifecycle operations additionally take flock guards to reduce conflicts during concurrent launches or recovery.

## What sets it apart

TeamCraft is not a generic multi-agent runner; it is shaped by a few deliberate design choices:

- **Hybrid cloud + local models to control cost:** TeamCraft combines cloud and local models so the stronger cloud model does the design work while local models handle coding, testing, and other execution work, aiming to reduce token cost without giving up design quality.
- **Observable workflow:** A local web console reports each member's live progress, errors, and the items that need human attention, so the orchestration state stays visible instead of being buried in scrolling logs.
- **Per-member context isolation:** Work is split per member so each member's context cache stays small and is not lost to lossy compression, and each member's context holds only its own task material to avoid cross-task confusion.

## Team structure

```mermaid
flowchart TD
    U[User goal] --> T[teamctl starts CEO]
    T --> C[CEO: plan, delegate, review, integrate]
    C --> A[CTO: architecture and technical risk]
    C --> D[Developer: implementation and verification]
    C --> G[Designer: product flow and visual design]
    C --> Q[Tester: acceptance and evidence]
    C --> X[Custom: project-specific responsibility]
    A --> R[Changes, tests, and risk evidence]
    D --> R
    G --> R
    Q --> R
    X --> R
    R --> C
    C --> H[Human confirms final delivery]
```

| Role | Primary responsibility |
| --- | --- |
| CEO | Understand requirements, plan, staff the team, delegate, review evidence, integrate, and assess delivery |
| CTO | Architecture, interfaces, technical tradeoffs, and risk |
| Developer | Implement and verify changes within an assigned scope |
| Designer | Product flow, interaction, visual rules, and design assets |
| Tester | Acceptance coverage, issue reproduction, and verification evidence |
| Custom | Define another responsibility, such as deployment, documentation, or security, with `--responsibility` |

## Requirements

- macOS or Linux. The current implementation uses Python's `fcntl` file locking and does not support native Windows.
- Python 3.10 or later.
- Herdr CLI installed and commands run from a Herdr pane, with `HERDR_ENV=1` and `HERDR_SOCKET_PATH` available.
- At least one Herdr-supported agent harness with its executable on `PATH`.
- OpenCode and a working model provider when using the bundled OpenCode role profiles.
- Optional: `fastapi` and `uvicorn` only if you want to run the local API (`teamcraft/api/` — the M3-01 security shell with the implemented M3-02 query, M3-03 SSE, M3-04 command routes, and the bundled M3-05 web console).

The example configuration in this repository uses a local oMLX service:

```text
provider: omlx
baseURL: http://127.0.0.1:8000/v1
model: omlx/Qwen3.8-Flash-Next-oQ4e-mtp
```

This is an example from the development environment, not a fixed TeamCraft dependency.

## Install into a project

Clone TeamCraft, then run the installer from the cloned repository:

```bash
git clone https://github.com/DiQiTech-AI/teamcraft.git
cd teamcraft
bash scripts/install.sh --target /path/to/project
```

If `--target` is omitted, the installer uses the current working directory:

```bash
bash scripts/install.sh
```

Preview the changes without writing files:

```bash
bash scripts/install.sh --target /path/to/project --dry-run
```

The installer copies the `teamcraft` runtime skill, the shared `teamcraft-ceo` protocol skill, six OpenCode role profiles, a thin OpenCode CEO entry, and the example model configuration. It also installs byte-identical managed copies of both skill trees under `.claude/skills/` so Claude Code loads the same protocol, and creates a thin managed `CLAUDE.md` that points at those skills; the managed `CLAUDE.md` carries a TeamCraft marker and is upgraded only with `--force`. It creates `opencode.json` only when that file is missing. An existing `opencode.json` is always preserved. It also adds runtime ignore rules to the target project's `.gitignore` while retaining existing content. It never creates or edits `AGENTS.md`, and it never replaces a user-owned `CLAUDE.md` or `opencode.json`: an unmarked, non-identical `CLAUDE.md` fails the preflight even with `--force`.

By default, an existing managed file with different content causes an error and is not overwritten. A conflicting user-owned `.opencode/agents/teamcraft-ceo.md` is always preserved and causes a preflight error, including with `--force`. Use `--force` only when you intend to replace TeamCraft-managed skill, role, or template files; the CEO entry is replaceable only when it carries the TeamCraft managed marker:

```bash
bash scripts/install.sh --target /path/to/project --force
```

`--force` never overwrites an existing `opencode.json`, a user-owned CEO entry, or a user-owned `CLAUDE.md`. Reinstalling identical content is safe and idempotent. The installer does not install dependencies, access the network, install or probe the Claude Code binary, or modify global configuration.

The `teamcraft-ceo` Skill is shared by Codex, OpenCode, and Claude Code. Codex and OpenCode discover it under `.agents/skills/`; Claude Code discovers the installer-managed byte-identical copy under `.claude/skills/teamcraft-ceo/`. Its single protocol is versioned in `references/CEO_PROTOCOL.md`; `references/protocol.manifest.json` pins the exact UTF-8 bytes by SHA-256, and the installer fail-closes on any protocol version or hash drift before writing. If the protocol cannot be verified against an active Attempt's pin, stop and request human recovery.

M6-07 closed on 2026-11-28 after Claude Code 2.1.332 passed the local-only run against a local model backend (`prompt_ack=unknown`, no host-trusted receipt). On 2026-12-21, isolated tests covered direct CLI discovery (E1/E2) and real TeamCraft member validation (E3–E6). Claude Code 2.1.348 served as CEO. The CTO and developer used agy 1.6.1 with `gemini-4-neon-medium`. The CTO attempt was cancelled after a read-only check. The developer completed `local_only` delivery. The same-day E7/E8 rerun passed (§12.75). Real and mock evidence stayed separate. All seven protocol copies matched (0 DRIFT). E3–E6 used 2.1.348. Version 2.1.353 passed the minimal E1/E2 discovery recheck (§12.76) and, with user authorization, later served as a real main-project Claude worker. Its single-root branching transcript was accepted after the §12.82 DAG and legacy-metadata fix, and its exact harness-ledger record is visible in the main Web console. TeamCraft Claude cloud transport, cloud attestation contract E2E, independent billing reconciliation and a formal cloud-vs-mixed comparison remain PENDING. The runtime gate stays closed (`CLAUDE_COMPATIBLE_VERSIONS` is empty). GAP-7 OPEN. [M6-07](doc/M6_07_CLAUDE_ADAPTER.md) · [§12.47/§12.48, §12.74–§12.76, §12.82](doc/TEAMCRAFT_2_0_M0_REVIEW.md)

Following the [A4 reader design review (§12.77)](doc/TEAMCRAFT_2_0_M0_REVIEW.md), the team chose option A for D1–D4. The Slice 1 Phase-1 reader passed offline tests and local read-only smoke checks on real Claude Code 2.1.348 and 2.1.353 logs (§12.79). Phase-2 (§12.80) passed offline checks for collecting usage when a Claude worker Attempt ends, displaying it in Classic and Next, and deducting input and output tokens from budgets. Claude CEO usage still follows the wake path. §12.81 records the earlier isolated smoke. §12.82 records the user-authorized main-project Claude Code 2.1.353 worker, whose exact `harness_session_ledger` usage was recollected after the branching-DAG fix and is visible in the Classic Web console. §12.83 adds isolated browser submission evidence for the separate A7 reconcile form plus Usage token-unit/pagination and model-price UI work; it does not open either Claude gate. **A4 remains PENDING**. Both the harness and cloud route gates remain closed. Independent human security review and sign-off are pending. Cloud E2E and billing reconciliation remain pending and require explicit budget approval from the user.

After installation:

1. If the installer created `opencode.json`, edit its provider, `baseURL`, and model for the target machine. If the project already had this file, review it manually; the installer leaves it untouched.
2. If you use another model, update `model` in the installed `.opencode/agents/herdr-*.md` profiles as well.
3. From the target project root, confirm that OpenCode can load the configuration:

```bash
opencode
```

Exit the trial run, open the target project root in Herdr, and check the current environment and local Herdr semantics:

```bash
test "$HERDR_ENV" = "1"
herdr --skill
```

### OpenCode V2 model and help

Use TeamCraft's `--opencode-model PROVIDER/MODEL` to select a model for a new OpenCode V2 member. TeamCraft applies a pane-local model/role configuration before the task is submitted. No extra launch flag is needed: current OpenCode no longer supports `--standalone`.

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer --kind opencode --name developer --direction right \
  --opencode-model deepseek/deepseek-flash --read-only \
  --task "Confirm the role and model, then wait for an assignment."
```

When `opencode --help` fails to open its log inside a filesystem sandbox, run the help command with a temporary data directory. The override applies only to this command.

```bash
probe_dir="$(mktemp -d)"
XDG_DATA_HOME="$probe_dir" opencode --help
```

## Quick start: create an OpenCode team

This example asks the CEO to deliver a plain HTML to-do page. No extra flag is needed: current OpenCode no longer supports `--standalone`, and `teamctl` launches OpenCode with `--auto` itself:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role ceo \
  --kind opencode \
  --name ceo \
  --task "Deliver a plain HTML to-do page. Create developer and read-only tester members as needed, define acceptance criteria for every assignment, and report after reviewing their results."
```

`teamctl` creates a sibling pane in the current Herdr tab, loads the `herdr-ceo` OpenCode profile, and submits the task. The CEO can then use the same `teamcraft` skill to create the workers it needs.

For example, the CEO can create a developer with:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer \
  --kind opencode \
  --name web_dev \
  --ownership 'examples/todo/**' \
  --task "Implement a dependency-free to-do page. Acceptance: users can add, complete, and delete items."
```

Then create a tester instructed not to modify files:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester \
  --kind opencode \
  --name acceptance \
  --read-only \
  --task "Verify the to-do page against the requirements and report evidence without changing project files."
```

## Ownership and read-only tasks

Every non-CEO member that edits files must declare at least one `--ownership` scope:

```bash
--ownership 'src/api/**'
--ownership 'tests/api/test_users.py'
```

- Paths must be relative to the project root.
- Exact files and directory scopes ending in `/**` are supported.
- Other wildcards, absolute paths, and `..` traversal are rejected.
- Equal, parent, or child scopes cannot overlap among active editing members.
- A `--read-only` member cannot also declare `--ownership`.

Ownership is coordination metadata that prevents conflicting assignments. It is not operating-system-level file isolation. The CEO and final reviewer should still inspect each member's actual changes.

## Inspect, recover, and archive

Inspect the team and each member's live state:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py status
```

Resume an incomplete launch. The default action only inspects state and does not resubmit the task:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev
```

After confirming the task never ran or must be sent again, choose that action explicitly:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --prompt-action send
```

If the task was already delivered, skip resubmission:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --prompt-action skip
```

When the result of a pane split is ambiguous, inspect the current layout first. Retry only after confirming that no pane was created:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py resume web_dev --split-action retry
```

Archive a task and release its ownership after acceptance:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py complete web_dev
```

Release the ownership without marking the task complete:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py release web_dev
```

Neither `complete` nor `release` closes the pane or terminates the agent. They reject members in `working`, `blocked`, or `unknown` state. Use `--force` only after a human confirms that the member will not make further conflicting changes.

## Recovery, bounded attempts, and safe reset

Record explicit operator decisions on a stalled or ambiguous Task without resending anything:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-request \
  --task-id TASK_ID --action wait --actor human --reason "waiting for worker" \
  --idempotency-key wait-TASK_ID-1
```

`--action` accepts `wait`, `cancel`, and `reconcile`. Escalate a no-progress or deadline event recorded by the watcher:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-timeout \
  --attempt-id ATTEMPT_ID --trigger-event-id EVENT_ID
```

Request a verified cancel, settle an ambiguous command after inspecting Herdr facts, or request an approved bounded retry:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-cancel web_dev \
  --actor human --reason "operator cancel" --idempotency-key cancel-web_dev-1
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-reconcile web_dev \
  --command-id COMMAND_ID --resolution finished \
  --actor human --reason "verified pane facts"
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-retry \
  --task-id TASK_ID --actor human --reason "approved retry" \
  --idempotency-key retry-TASK_ID-1
```

Timeouts never stop or restart agents by themselves. `UNKNOWN` attempts keep their slot, and a new attempt requires an approved retry within the Task's `max_attempts` (default 3).

For a `needs_human` task, use the command below or API action `human_reconcile` without `attempt_id`. No Attempt may be occupying the task. Choosing `ready` requires zero Attempts and all dependencies DONE. With prior Attempts, use `recovery-retry` to retry. Both `blocked` and `failed` allow finished Attempts.

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-reconcile-needs-human \
  --task-id TASK_ID --expected-version TASK_VERSION --resolution ready \
  --actor human --reason "review complete" --idempotency-key reconcile-TASK_ID-1
```

For a legacy ship Task already stuck in `VERIFYING` because its latest
finished Attempt predates durable WorkerReport and M4 evidence, record the
missing result before requesting the separate retry approval:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py recovery-legacy-incomplete \
  --task-id TASK_ID --attempt-id ATTEMPT_ID --expected-version TASK_VERSION \
  --actor human --reason "legacy attempt has no report or delivery evidence" \
  --idempotency-key legacy-incomplete-ATTEMPT_ID-1
```

This fenced operation applies only when the latest finished ship Attempt has
no final WorkerReport, Worktree Verification, Verification, Approval,
worktree-allocation, or delivery evidence, and no unresolved Attempt-bound
Verification or delivery Command. It preserves that Attempt, writes
an audit Command/Event, and moves only `VERIFYING` to `NEEDS_HUMAN`. A later
`recovery-retry` rechecks the same absence facts before moving to `READY`; it
does not create an Attempt or claim successful delivery. The sequence is
disposition, separate retry approval, any required Task policy update, then
normal fresh dispatch. A policy version bump intentionally invalidates stale
reconciliation evidence.

To start from a clean runtime, `reset` archives the current database with an online SQLite backup into `.teamcraft/archive-*` and creates an empty database. It requires the exact resolved project root and never imports, moves, or deletes legacy JSON state:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py reset \
  --confirm-project /absolute/path/to/project
```

## CEO bootstrap identity reconciliation

If the harness has not reported the CEO's native session within the bounded check after the bootstrap prompt, initialization stays `UNKNOWN` and dispatch stays blocked. Inspect first, then choose explicitly; nothing is resent automatically:

```bash
# confirm a Prompt whose durable delivery record already shows submitted
python3 .agents/skills/teamcraft/scripts/teamctl.py prompt-reconcile-submitted ceo \
  --command-id COMMAND_ID --actor human --reason "inspected delivery evidence"

# bind a native session that the harness reported late
python3 .agents/skills/teamcraft/scripts/teamctl.py ceo-reconcile-native-session ceo \
  --actor human --reason "native session now visible"

# last-resort, explicitly non-portable live-process binding: same pane/terminal,
# same PID start-time fingerprint, same Herdr socket; Scheduler and Wake stay blocked
python3 .agents/skills/teamcraft/scripts/teamctl.py ceo-reconcile-live-process ceo \
  --actor human --reason "operator verified live process in pane"
```

## Wake queue (manual operation)

Events are stored durably in SQLite and merged into Wake records; the prompt is only a signal. These commands operate the queue manually, and automatic CEO start is off by default:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-status --state pending
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-dispatch
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-ack \
  --wake-id WAKE_ID --through-seq SEQ --session-id NATIVE_SESSION_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-process --wake-id WAKE_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py wake-reconcile --wake-id WAKE_ID \
  --resolution submitted --actor human --note "inspected pane transcript" \
  --evidence-json '{"observed": "..."}'
```

Ambiguous deliveries become `unknown` and are never resent automatically; `--resolution not-submitted` blocks the Wake instead of triggering a resend; acknowledgement requires the native CEO session id printed in the Wake prompt and moves the acknowledgement cursor forward monotonically. Real-Herdr delivery has since been reproduced at runner level (`submitted`/`delivered`, §12.54), but **the CEO did not ack it** (`ceo_acknowledged=false`, `acknowledged_seq=0`); restart recovery was not separately demonstrated, and identity drift is only partially reproduced (a stale session-id replay was rejected at the identity gate with zero prompts sent). Auto-start remains off. Cloud-forward dispatch is implemented through the gated scheduled transport: Codex/Claude via Lane B B3 (§12.66), and — since the local commit `8a30725` (2026-12-18, §12.70) — OpenCode as well, restricted to the exact `deepseek/deepseek-flash`. The Claude attestation reader and the OpenCode cloud transport adapter are implemented but verified at §12.70 only offline / against Fake Herdr / against synthetic DBs. §12.73 adds live Codex and OpenCode samples. Claude and the formal comparison remain PENDING. See [`doc/M2-09_WAKE_DISPATCH_STATUS.md`](doc/M2-09_WAKE_DISPATCH_STATUS.md).

## Report-only verification and approval

M2 Verification runs only a project-persisted argv explicitly approved by a human. Configure the argv as separate arguments (never as a shell command string), then run it against a finished scout Attempt:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py verifier-configure \
  --executable python3 --arg=-m --arg pytest --arg=-q \
  --rules-version tests-v1 --actor human --idempotency-key verifier-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py verify \
  --attempt-id ATTEMPT_ID --idempotency-key verify-ATTEMPT_ID-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-status --task-id TASK_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-artifact --verification-id VERIFICATION_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py verification-approval \
  --verification-id VERIFICATION_ID --decision accept \
  --actor human --reason "Report accepted" --idempotency-key approve-VERIFICATION_ID
```

The verifier is launched with `shell=False`; its bounded stdout/stderr artifact and SHA-256 digest, exit status, argv, rules version, and verifier config version are stored immutably in SQLite. No configured verifier means no PASS. Brief and final WorkerReport retain their immutable dispatch-time Task version; Verification separately records the Task version after `worker_reported_done`, plus the Attempt identity, Brief digest, and final WorkerReport identity/digest. An Approval is bound to that complete evidence and is rechecked under the project Leader transaction before the scout Task can become DONE. Later Task, Brief, WorkerReport, artifact, or verifier-policy changes make the evidence stale; an already completed scout is reopened if its Task evidence or verifier policy changes. Repeated decisions with the same idempotency key return the recorded decision; a different decision requires a new Verification. Ship Tasks remain in VERIFYING/NEEDS_HUMAN until M4 Worktree/Commit/Diff evidence exists; M2 does not accept a report as ship delivery.

## Local-only Commit/Diff delivery (M4-04 — independently accepted 2026-11-14)

For a finished writable ship Attempt whose policy is `delivery=local_only`, M4-04 creates a local Commit only in that Attempt's registered `tc/<task>/<attempt>` worktree. Before the Git effect, Core persists a fenced Command and rechecks the worktree identity plus the complete ownership Diff Gate. Ship evidence then binds the Task/Attempt/Brief and final WorkerReport versions, exact Commit SHA and branch, base-to-Commit diff digest and bounded artifact, and the current passing M4-03 verifier profile/config evidence. Worker completion, verifier PASS, ship evidence, and human acceptance remain separate facts.

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py commit-create \
  --member DEV_MEMBER --idempotency-key commit-ATTEMPT-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py ship-evidence \
  --member DEV_MEMBER --idempotency-key ship-ATTEMPT-v1
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-status \
  --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-diff \
  --member DEV_MEMBER --ship-evidence-id SHIP_EVIDENCE_ID
python3 .agents/skills/teamcraft/scripts/teamctl.py delivery-accept \
  --member DEV_MEMBER --ship-evidence-id SHIP_EVIDENCE_ID \
  --commit-sha COMMIT_SHA --branch ATTEMPT_BRANCH \
  --actor human --reason "Accept exact local Commit" \
  --idempotency-key accept-SHIP_EVIDENCE_ID-v1
```

If Git completed but the Commit receipt was lost, `commit-reconcile --member DEV_MEMBER --command-id COMMAND_ID --actor human --reason "Reconcile observed Git facts"` adopts only an exact, unambiguous Commit proved by the registered worktree, native Session, and durable Event facts; it never creates a replacement Commit. `delivery-reject` records an explicit rejection without completing the Task. Any Commit/branch, Task version, policy, verifier profile/config, diff, or worktree identity drift makes prior evidence or Approval non-current. Only acceptance that echoes the exact bound Commit and branch can move a `local_only` Task from VERIFYING to DONE.

The authenticated API exposes the same Core operations at `POST /api/v1/attempts/{attempt_id}/delivery/commit`, `POST /api/v1/attempts/{attempt_id}/delivery/ship-evidence`, `POST /api/v1/commands/{command_id}/delivery/reconcile`, and `POST /api/v1/ship-evidence/{ship_evidence_id}/approval`; read views are `GET /api/v1/tasks/{task_id}/delivery`, `GET /api/v1/attempts/{attempt_id}/delivery`, `GET /api/v1/ship-evidence/{id}`, and `GET /api/v1/ship-evidence/{id}/diff`. Writes retain the existing bearer, Origin/CSRF, `Idempotency-Key`, applicable expected-version, and short Leader-lease gates. Request models accept only opaque ids, expected Task versions, exact Commit/branch echoes, and bounded text; clients cannot supply Git argv, paths, or shell fragments. Report-only/scout approval remains on `/api/v1/verifications/{id}/approvals`. M4-04 itself performs no push, merge, deployment, or worktree deletion; the bounded direct-PR flow is described below.

## GitHub direct-PR delivery (M4-05 — independently accepted 2026-11-15)

Direct-PR is enabled only by an explicit, closed Task policy. The repository and intended base have no implicit defaults:

```json
{
  "delivery": "direct_pr",
  "direct_pr": {
    "repo": "owner/repository",
    "base": "main",
    "merge_method": "squash"
  }
}
```

The Core probes for the `gh` executable and an authenticated account before it writes a Command or Event. Missing `gh` or authentication returns a blocked result with zero durable residue. A prepare run then rechecks the M4-04 Commit/Verifier evidence, pushes only the registered `tc/<task>/<attempt>` branch, and creates or adopts the one open PR for that exact head and intended base. It never force-pushes a foreign remote head and refuses protected head branches such as `main` and `master`.

Every observed PR is persisted with its exact head SHA, head branch, base ref/SHA, mergeability, check rollup, policy digest, Commit evidence, Task/Attempt/Brief, final WorkerReport, and fenced Command. An open PR moves VERIFYING to READY_TO_MERGE only when it is mergeable and all checks are passing; creating or syncing a PR never completes the Task. Idempotency-key replay, lost create receipts, and an already existing matching PR converge on the same evidence instead of creating a duplicate.

Merge approval is a separate human decision bound to the exact PR number, head SHA, base, intended base, check digest, policy, Task version, and PR evidence digest. The fenced merge command re-reads live facts immediately before the effect. Head/base/check/policy drift, a superseding PR observation, wrong intended base, or stale Leader/Task evidence invalidates the approval. DONE is recorded only after read-back proves that the approved PR merged into the configured intended base; ambiguous create or merge receipts stay recoverable through fact-based reconciliation. No direct-PR path pushes a protected main branch, deletes a worktree, or performs M4-06 conflict cleanup.

The authenticated API wiring uses `POST /api/v1/attempts/{attempt_id}/delivery/pr` to prepare/adopt a PR, `POST /api/v1/tasks/{task_id}/delivery/pr/sync` to refresh live facts, `POST /api/v1/pr-evidence/{pr_evidence_id}/approval` for the bound human decision, `POST /api/v1/pr-evidence/{pr_evidence_id}/merge` for the fenced merge, and `POST /api/v1/commands/{command_id}/delivery/pr/reconcile` for ambiguous create/sync/merge receipts. The existing task/attempt delivery read views include PR evidence, Approval, merge evidence, and freshness without exposing the local worktree path. These routes inherit bearer, Origin/CSRF, `Idempotency-Key`, bounded request models, and short Leader-lease guards.

The matching runtime adapter is exposed through six `teamctl` commands: `pr-prepare`, `pr-sync`, `pr-status` (`--offline` reads durable facts without a live GitHub check), `pr-approval`, `pr-merge`, and `pr-reconcile`. Mutating commands resolve the recorded member/Attempt and acquire a project Leader lease before calling the same Core functions; callers cannot provide arbitrary Git or `gh` argv.

The final focused local run, `python3 -m unittest discover -s tests -p 'test_*_m405.py'`, passes all **83 M4-05 tests**: 67 Core adapter/domain/delivery tests plus 7 API, 4 runtime-adapter, 4 CLI, and 1 offline-bundle test. The full repository suite passes **988/988 tests, exit code 0**. An independent tester reviewed the implementation and focused safety matrix and returned a PASS recommendation, so M4-05 is recorded as independently accepted. The tester's earlier whole-repository replay hit one load-induced timeout in the pre-existing M4-04 API verifier fixture rather than an M4-05 assertion. The test-only fixture timeout was raised from 10 to 30 seconds, with no production-code change; `test_api_m404.py` then passed twice at 27/27 and the final full suite passed 988/988. That round claimed no real GitHub integration and no GitHub Actions result; GitHub Actions was recorded as not run at the time, and run `46279978536` (green 4/4) was the CI baseline on 2026-11-29 — it covers only the offline unittest/skill suites and install/packaging checks, so real GitHub network/authentication integration remains unclaimed. See §12.69 for the current CI baseline.

## Worktree integration conflict & safe cleanup (M4-06 — independently accepted 2026-11-26)

Before a shipped deliverable finishes, TeamCraft must prove there is no base drift or merge conflict between the recorded base and the live worktree, and that a completed worktree is removed only through a complete, evidence-gated cleanup path. M4-06 adds the Core integration checks and the single controlled worktree-removal surface. It never merges, never force-overwrites, never deploys, and — like the M4-06 roadmap — it adds **no HTTP API surface (deferred to M6-02)** and no schema change (all state flows through the append-only event log).

The six `teamctl` commands resolve a recorded member/Attempt and call the same Core functions:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-check --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-ensure --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py integration-status --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup-status --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup --member DEV_MEMBER
python3 .agents/skills/teamcraft/scripts/teamctl.py worktree-cleanup-reconcile --member DEV_MEMBER
```

`integration-check` compares the recorded base against the live HEAD (`detect_base_drift`) and probes for merge conflicts with `git merge-tree --write-tree` purely in memory, reporting `clean`/`fast_forward`/`ancestor`/`empty`/`conflict`/`unknown`. `integration-ensure` idempotently creates an explicit `itg-`-prefixed integration Task bound to a single `integration_required` fact. `integration-status` reads the durable integration state. `worktree-cleanup-status` evaluates cleanup eligibility with no effect; `worktree-cleanup` runs the fenced sequence (Leader lease → eligibility matrix → evidence re-push → controlled removal); `worktree-cleanup-reconcile` adopts a crash-after-effect outcome.

Safety semantics:

- Conflicts are never merged or overwritten; the worktree and recorded facts stay untouched.
- A dirty workspace, undelivered commits, a foreign worktree identity, a missing approval, a not-DONE delivery Task, or an already-stale worktree are all preserved. Any refusal keeps the scene and writes a `worktree_cleanup_refused` audit fact.
- Only a CLEANABLE worktree whose delivery Task is DONE and whose delivery evidence (Commit/Verifier/Approval) is complete is eligible, and removal re-verifies exact worktree identity, a fully clean workspace, no undelivered commits, and the branch tip.
- `finalize_cleaned_worktree` is the only removal surface: it runs `git worktree remove` and never passes `--force`, so branches and commits are always preserved.
- After a crash that already removed the worktree, `worktree-cleanup-reconcile` adopts the already-applied effect instead of re-running it.

Audit event kinds written by M4-06: `integration_check`, `integration_required`, `worktree_cleanable` (M4-02), `worktree_cleaned`, and `worktree_cleanup_refused`.

## Use another harness

Roles and harnesses are independent. Replace `--kind opencode` with another type supported by the active Herdr installation. For example:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester \
  --kind codex \
  --name api_review \
  --read-only \
  --task "Run the API acceptance tests and report failure evidence without changing files."
```

`teamctl` first checks Herdr's supported kind list and the corresponding executable. OpenCode additionally loads the `.opencode/agents/herdr-*.md` profiles in the target project. Other harnesses receive their role, responsibility, and ownership through the task prompt.

## Repository layout

```text
.
├── .agents/skills/teamcraft/
│   ├── SKILL.md                 # Skill rules and operating guide
│   ├── scripts/teamctl.py       # Launch, status, recovery, and archival tool
│   └── tests/test_teamctl.py    # Regression tests
├── .opencode/agents/            # CEO, CTO, developer, designer, tester, and custom profiles
├── teamcraft/                    # Python core boundaries (storage, domain, scheduler, watcher, verification, wake)
│   └── api/                    # M3-01 security shell with M3-02 query, M3-03 SSE, and M3-04 command routes (+ bundled M3-05 web console in api/web/)
├── pyproject.toml                # Package metadata; Python 3.10+ boundary; API dependencies; packaged web-console assets
├── examples/team-demo/          # Live collaboration example
├── scripts/install.sh           # Project-local installer
├── opencode.example.json        # OpenCode/oMLX example configuration
└── PROGRESS.md                  # Implementation and live verification notes
```

`.teamcraft/` is a local runtime directory containing the SQLite database, locks, journals, reset archives, and the API session token. It is ignored by Git. Its state is bound to the Herdr socket session that created it and does not migrate automatically to another Herdr server session. If `.herdr-team/state.json` or a non-empty `.teamcraft/state.json` is present, the CLI stops before any Herdr call or new database write; it never migrates, moves, or deletes legacy JSON automatically.

## Local API security shell (M3-01 complete)

`teamcraft/api/` is the HTTP surface that the Query (M3-02), SSE (M3-03), and Command (M3-04) routers mount on, so every route inherits the same guards. The server binds `127.0.0.1:8765` by default and refuses any other bind unless you pass `--allow-non-loopback`:

```bash
pip install -e .
python3 -m teamcraft.api --project-root /path/to/project --print-token
```

On first start it writes a random session token to `.teamcraft/api/session-token` (directory `0700`, file `0600`). Requests outside the public health/static paths require `Authorization: Bearer <token>`, and write methods additionally require `X-CSRF-Token: <token>` plus a same-origin `Origin` (or one listed via repeatable `--origin`). `GET /api/v1/health`, `/api/v1/health/live`, and `/api/v1/health/ready` answer without a token, distinguishing process liveness from dependency readiness. Readiness returns `503` when any registered dependency is `down` or `unknown`; the aggregate reports `degraded` for down dependencies and preserves an explicit unknown state when no dependency is down but at least one remains unknown. `--rotate-token` replaces the active token (old tokens stop verifying immediately), and static assets — by default the bundled M3-05 console, or any directory you pass via `--static-root`; `--no-web-ui` disables the console — are confined to that directory (traversal, symlink escape, hidden files, and directory browsing are rejected).

Read endpoints do not turn a single damaged ledger record into an opaque `500`. A stored record that no longer re-proves itself — a malformed or digest-mismatched attempt capability snapshot (`attempt.capability_snapshot`) or usage record — is a typed integrity conflict: the shared query error handler maps it to `409 CONFLICT` (`code: "CONFLICT"`) instead of an unhandled server error. Where one corrupt record would otherwise block a whole view, the console degrades instead of failing: `GET /api/v1/attempts/{id}` returns `200` with `capability_snapshot: null` and a `capability_error` marker for just that attempt, and the usage list endpoints skip the corrupt rows and report a `corrupt_records` count, so a single bad row cannot crash the console surface.

## Command API and dispatch gates (M3-04 — implemented, automated-verified)

The authenticated write surface (`teamcraft/api/command.py`, mounted by `python3 -m teamcraft.api`) exposes Task lifecycle and control operations that execute exclusively through the existing Core services — the same transitions the CLI runs:

- **Applied operations** (`POST /api/v1/tasks`, `PATCH /api/v1/tasks/{id}`, dependency add/remove, `POST /api/v1/tasks/{id}/commands` with `pause`/`resume`/`cancel`(no live attempt)/`retry`, `POST /api/v1/tasks/{id}/policy`, `POST /api/v1/scheduler/pause|resume`, `POST /api/v1/verifications/{id}/approvals`) return `200` with `execution: "applied"`: the durable Command is `confirmed` in the same transaction that ran the transition, and every write is traceable through Command/Event rows.
- **Recorded operations** (`cancel` of an occupied attempt, `wait`/`reconcile`, and `POST /api/v1/ceo/commands` manual CEO wake requests) return `202`: they persist a durable, TTL-bounded Command plus its audit event and never prompt, dispatch, or admit anything themselves — a fenced runtime consumes them. A queued `ceo.wake_request` event is folded into an ordinary Wake candidate by the next scheduler tick; the API can never fan out a Wake storm.
- **Leader participation, not bypass:** the retry/approval tier acquires its own short lease (`teamcraft-api`) through the normal fencing protocol; while a live runtime Leader holds the scope the request fails `409` with `details.reason_code: "LEADER_BUSY"` (or `"LEADER_STALE"`) and writes nothing. Task pause/resume and scheduler pause/resume never touch `leader_lease` at all.
- **Durable gating (schema v15):** `tasks.paused` hides a task from `ready_queue` and hard-refuses `create_attempt` (`TASK_PAUSED`); `tasks.execution_policy_json` persists the closed policy set (`delivery` ∈ report_only/local_only/direct_pr/ship, `router`, `verifier`, `timeout_seconds` 1–3600, `max_attempts` ≥1, with `max_attempts` mirrored onto the enforced column); `scheduler_controls` defers all NEW dispatch project-wide (`scheduler_paused`) without stealing leases. A task pause CAS-bumps `version`, which auto-expires PENDING commands bound to stale evidence.
- **Idempotency and uniform errors:** every write requires `Idempotency-Key`; same key + identical content replays with `replayed: true` and the same command id, different content conflicts `409`. Errors share one body shape (`code/message/details/request_id`) across auth, validation, 404, version conflicts, cycles, lease contention, and stored-record integrity conflicts (`409 CONFLICT`).

`teamctl` covers the same operations against the same database with the same idempotency, version, refusal, and lease-free semantics: `create-task`, `edit-task`, `set-priority`, `add-dependency`, `remove-dependency`, `task-pause`, `task-resume`, `task-policy`, `scheduler-pause`, `scheduler-resume`, and `wake-request` (recorded tier; several have `task-*`/`dependency-*`/`ceo-*` aliases). Command audit events are project-traceable end to end: project-scoped commands carry an explicit `project_id` evidence stamp (an allowed evidence key since M3-04), so every `command.submitted/claimed/confirmed/expired` event resolves through the project even before a Task binding exists (see `tests/test_teamctl.py` and `tests/test_api_m304.py`).

Not claimed: delivery/router policy *execution* semantics belong to M4; occupied-attempt cancellation is recorded but performed by the fenced runtime executor; everything above is verified by automated tests only, and live browser/E2E against this tree was not performed at that time. GitHub Actions was likewise recorded as not run then; run `46279978536` (green 4/4) was the CI baseline on 2026-11-29, and it covers only the offline unittest + skill suites and install/packaging checks — not the real Herdr Harness, real cloud transport, or real oMLX/OpenCode calls. See §12.69 for the current CI baseline.

## Background project console

From an initialized project with TeamCraft and its API dependencies installed, run:

```sh
python -m teamcraft.supervisor start
python -m teamcraft.supervisor status
```

Open the [project console](http://127.0.0.1:8765/static/next/index.html) and enter the local token from `.teamcraft/api/session-token`. The [classic console](http://127.0.0.1:8765/static/index.html) continues to serve its existing workflows on the same API. To run alongside an existing server, pass `start --port 8766` and open that port. Use `python -m teamcraft.supervisor logs` to inspect logs and `python -m teamcraft.supervisor stop` to stop the managed process. Both interfaces use the existing v17 database.

Member observation runs every five seconds when the project has its TeamCraft skill installed. To enable automatic delivery to an initialized CEO, stop the managed instance and start it again with `python -m teamcraft.supervisor start --dispatch-wakes`. The dispatcher delegates delivery and identity checks to the project's `teamctl.py`; acknowledgement is recorded separately from submission.

With `--dispatch-wakes`, each observation round additionally records durable worker activity evidence via `teamctl status --record-worker-activity` (opt-in, write-disclosing; a bare `status` or a dispatch-disabled observer stays strictly read-only). When a confirmed, version-bound prompt delivery is observed working or blocked and a later round observes the same verified member idle or done, the CLI writes at most one `watch.worker_settled` event per prompt delivery, keyed by a deterministic id derived from the durable command binding. The notification means "this delegation was observed to stop working — verify the result": it is not proof of success, produces no WorkerReport, and never advances Task/Attempt lifecycle, ownership, approvals, or wake admission itself. Settled events flow through the existing Wake ingest, budget, and ack chain (priority 50, deferred while the CEO is working, delivered at most once per source event); a retry under a new Attempt or new prompt may notify again. Because observation is polling, work that starts and finishes between two successful rounds can be missed entirely, and unknown, missing, or identity-mismatched samples neither advance nor erase proven activity — there is no zero-miss guarantee; zero misses would require an execution-side receipt or a replayable Herdr event source, which do not exist today.

Enabling this on a live project requires explicit CEO confirmation, and the first enablement can scan historical events from the beginning: an empty `wake-status` output does not mean there is nothing to scan (the scan admits ~200 events per round and attempts at most one pending delivery per round, so backlog drains over multiple rounds). Review backlog, budget, and authorization before enabling. Keep the same port and startup options otherwise:

```sh
python -m teamcraft.supervisor status
python -m teamcraft.supervisor stop
python -m teamcraft.supervisor start --dispatch-wakes
python -m teamcraft.supervisor status
python .agents/skills/teamcraft/scripts/teamctl.py wake-status
```

Rollback is `supervisor stop` followed by `start` with the original options minus `--dispatch-wakes`; all events, cursors, and reconciliation records are preserved. Delivery semantics stay those of the existing Wake chain: `submitted` is not `acknowledged` and not `processed`, the same source event is enqueued once with at most one automatic send attempt, and external effects plus local commit cannot be atomic — end-to-end exactly-once arrival is not promised. Uncertain outcomes (`unknown`/`blocked`) stop automatic resending and are reconciled manually via `wake-status`, command evidence, and `wake-reconcile`.

## Usage metering and strict ledger projection

Token usage is collected from harness session ledgers rather than trusted worker self-reports, and projected onto the M5-04 usage dimensions without inventing, merging, or double-counting a quantity.

- **Codex rollout collector (Lane A):** reads the Codex rollout ledger at `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (or `$CODEX_HOME/sessions`) read-only and bounded; no credentials are read (`auth.json` and credential-shaped content are refused). `cached_input_tokens ⊆ input_tokens` and `reasoning_output_tokens ⊆ output_tokens`; `total = input + output` is cross-checked and never silently corrected.
- **Terminal collection (Lane B/C):** a terminal Attempt enqueues `usage.collection_requested`, and `collect_terminal_usage`/`drain_terminal_usage` collect the final ledger with an idempotent `usage.collection_finalized` marker. Codex workers reconcile their native session after prompt submission (`record_worker_native` → `member.native_window`/`member.native_verified`/`member.native_conflict`); a shared native session is refused. Codex now launches with `--no-daemon` by default so its `SessionStart` native-session reporting hook runs in the newly created pane; this path relies on the paired Herdr Codex integration v10 to report `agent_session`.
- **OpenCode reader (Lane E):** `read_opencode_session` reads the OpenCode SQLite store read-only via a macOS `sandbox-exec` profile (stdlib only). It supports the OpenCode 2.4.1 `session_v2`/`session_message` schema (preferring v2 by session id) with fallback to the legacy v1 `session`/`message` tables. In v2 there is no per-message `tokens.total`: the reader sums the five assistant-message dimensions (input, output, reasoning, cache read, cache write), takes the model from nested `model.id`/`providerID`, and cross-checks `session_v2.tokens_*` only as a superset (it includes title/aux calls) requiring `delta >= 0`; errors, incomplete messages, missing tokens, multiple models, and forks fail closed. `_PRODUCTION_VERIFIED=True` is enabled after an isolated real-machine validation (OpenCode 2.4.1 with `deepseek/deepseek-flash`, displayed as DeepSeek V4.1 Flash 1214): two assistant responses summed to total 15919 (input 15551, output 368, cache 14464) and were recorded as one exact `harness_session_ledger` usage record. Boundaries: that validation confirms only isolated harness-ledger consistency — there is no independent provider billing reconciliation; a manual `--opencode-model` launch has no frozen route locality, so `locality=NULL` (never fabricated as local or cloud); savings are not estimated without local records; strict/unknown NULL semantics are unchanged; and real OpenCode cloud transport and other previously unverified items remain unverified. Since `8a30725` (2026-12-18, §12.70), `read_opencode_attestation` adds a strict `attestable` projection over the V2 schema (V1 never attests): it fills `attested_model="deepseek-flash"` / `attested_response_at` only when the two labels match exactly and the response is complete, feeds the OpenCode branch of `teamctl providers-probe --attest-opencode-session ID`, and is limited to the `deepseek/deepseek-flash` pair; all other OpenCode providers stay `unsupported`/`reader_unavailable` with zero I/O.
- **Claude attestation reader (2026-12-18, `8a30725`, §12.70):** `default_claude_sessions_root()` plus a strict read-only parser for the C1 synthetic rollout format (`_read_claude_rollout` / `_parse_claude_handle`) reads bounded single-fd files, refuses credentials, symlinks, hard links, and out-of-bounds paths, and parses `attested_model` / `attested_response_at` / digest for `teamctl providers-probe --attest-claude-rollout PATH`. Boundaries: C1 is a strict input assumption not yet verified against the real private Claude session format, `CLAUDE_COMPATIBLE_VERSIONS` remains an empty set, the independent harness gate stays closed, and real Claude cloud calls, credentials, and billing reconciliation are unverified.
- **Strict ledger projection (Usage API):** the Usage API projects through `usage.strict_task_records`, resolving authority per Attempt. Where a harness session ledger exists, that ledger is authoritative and an advisory `worker_report` for the same Attempt is not summed into strict totals (`split_strict_advisory`). An Attempt with only an unverified `worker_report` renders as `precision="unavailable"` with NULL tokens rather than a self-reported exact value. Task/project usage, grouping, and savings read from the same strict projection; unknown usage is NULL, never zero. Lane A–E implementation and verification status is registered in §12.66 of `doc/TEAMCRAFT_2_0_M0_REVIEW.md`; Lane E's isolated validation proves harness-ledger consistency only, not provider billing parity.

**Pricing, locality, and estimated savings update (2026-12-18, §12.71; UI update §12.83):** the read-only default catalog is the OpenRouter Models API snapshot `openrouter-2026-12-18`, with USD rates in microunits per million tokens. It contains 35 canonical models and 81 names or aliases. `cache` uses `input_cache_read`; a NULL rate stays NULL and prevents an estimate. The catalog lives in code, writes neither the database nor events, and merges per model as built-in default < `<project_root>/.teamcraft/model_prices.json` < registered database `PriceSnapshot`. The project override is strictly validated. A missing file is empty, while invalid JSON, schema, rate, name, or credential-shaped content fails closed as `snapshot_error` with reasons, preserving token facts and avoiding a 500. `model_prices.example.json` is the repository example. Classic and Next now have a separate Model prices view with per-project adjustments and reset to the built-in default. The 2026-12-18 catalog version and default rates were not changed in this update. Prices and savings remain estimated, not supplier billing.

`locality_label` is `local`, `cloud`, or `unavailable`. Frozen route or cloud-reservation evidence and sealed-record locality remain authoritative. The fallback then treats every harness in `CLOUD_HARNESSES` (`codex`, `claude`) as cloud regardless of provider spelling, accepts reserved cloud harness/provider pairs, consults one exact project route, and finally checks `default_cloud_models()`. That explicit cloud-model set has 77 names or aliases from the default catalog and excludes the local-only `Qwen4-35B-A3B` family. Missing, ambiguous, malformed, or incomplete identity stays unavailable rather than being guessed.

The savings object keeps exact local and cloud token fields with NULL semantics. It can supply `estimated_cloud_cost_microunits` only when every cloud record has complete tokens, a valid price, and a common currency. `estimated_saved_ratio` is `round(avoided / (avoided + cloud_cost), 6)` as a 0–1 JSON number only when both sides are available, comparable, and have a positive denominator. Otherwise it is NULL with reasons; the API supplies no percent string and never fabricates zero. Both the newer Usage and classic console render the available local tokens, cloud tokens, avoided cost, and ratio, formatting the ratio for display. Token quantities now use compact K/M/B/T units while retaining the exact source value for API and tooltip use. Usage rows are server-paginated at 200 rows with previous/next controls. Their detail rows show green local and blue cloud labels. Unavailable values are omitted, and an entirely unavailable panel says that no data is available. Static assets are served `no-store`, and the newer console assets use `?v=20261218b` after the update.

## Web console (M3-05 — implemented, API-integration verified)

The API now serves a dependency-free minimal console from the bundle at `teamcraft/api/web/`, reachable at **`http://127.0.0.1:8765/static/index.html`** when the server runs with the default static root (no extra flags; `--static-root` overrides, `--no-web-ui` disables). It is served through the exact same confined `/static` route as every other asset — the shell itself is public and contains no data.

Bootstrap: start the server with `python3 -m teamcraft.api --project-root /path/to/project --print-token`, open the console URL, paste the printed token into the page, and press Save. The token is kept only in that browser tab's `sessionStorage` — never in a URL, cookie, or file written by the page — and **Forget** clears the tab-local copy without touching the server.

The console shows only real data from the guarded routes (no seeded placeholders):

- **Overview** — project snapshot (task/attempt/session/wake counts, durable event seq, wake cursor, CEO init state) plus the scheduler gate with pause/resume controls (`POST /scheduler/pause|resume`, lease-free control row).
- **Tasks** — filtered/paginated list (`GET /projects/{id}/tasks`), detail view with layered attempts → brief/prompt-delivery/sessions/WorkerReports (`GET /tasks/{id}/attempts`, `GET /attempts/{id}`), verifications, approvals, and recovery records. Create/edit forms, priority edits, dependency add/remove (cycles surface the concrete `cycle` path), and the execution-policy form — whose delivery control is a closed `<select>` offering only `report_only`/`local_only`/`direct_pr`/`ship` (mirroring the Core `DELIVERY_MODES` the API enforces, so invalid free text cannot be configured from the UI) — map onto `POST /tasks`, `PATCH /tasks/{id}`, the dependency routes, and `POST /tasks/{id}/policy`. Every write carries `Idempotency-Key` (deterministic per method+path+body, so an accidental identical double-submit replays instead of double-writing), the CSRF header, and the task `expected_version`.
- **Immutable during an active run** — identity fields (id, project, kind, acceptance, ownership, `max_attempts`) are labelled immutable (no API path mutates them after creation); while a task is running/verifying, the console states that title/description/priority/risk edits are critical: they bump the Task version and expire PENDING commands bound to older evidence. Stale-version writes surface as `409 VERSION_CONFLICT` with `expected`/`found`, and nothing was written.
- **CEO** — durable initialization record (state, protocol version/hash, skill hash, `receipt_source`, identity booleans) and harness protocol availability, plus **Ask the CEO** (`POST /ceo/commands`) which only queues a TTL-bounded `ceo.wake_request` — the page physically cannot send a prompt.
- **Events** — live SSE tail over the durable `events.seq` with client-side seq dedupe, reconnect-from-cursor, and explicit `snapshot_required` resync; REST backfill button; oversized frames arrive flagged `payload_truncated`.
- **Wakes / Approvals / Verifications** — wake lifecycle kept separate (pending→sending→submitted→acknowledged→processed, with `unknown`/`blocked` flagged as failures needing reconciliation), wake cursors and recovery records, approval decisions via `POST /verifications/{id}/approvals` under the API's short lease (`LEADER_BUSY` explained), verification runs with digest-anchored artifact previews, and verifier config versions.

Visible-state honesty: loading, empty ("no records"), offline (server unreachable — the banner states that server-side work continues and closing the browser pauses nothing), unavailable store (`503`), auth/CSRF (`401`/`403`), conflicts, truncation flags, and null usage ("unknown", never zero) are distinct states. All server text — titles, logs, payloads, reasons — is attached via DOM text nodes only: the script contains no HTML-parsing or dynamic-code sinks and no external resources, so hostile HTML/Markdown/log content is inert (pinned by `tests/test_web_m305.py`).

Verified (2026-11-10, macOS arm64): `tests/test_web_m305.py` **35 tests OK** (asset safety scan; the policy form's delivery control pinned to the closed set `report_only`/`local_only`/`direct_pr`/`ship` with the pinned values compared against the live `domain.DELIVERY_MODES`, plus a pyproject `package-data` declaration check; serve default/override/disable wiring; confined `/static` semantics incl. traversal and dotfile refusal; honest empty/unavailable/auth states; full task create/replay/conflict/edit/dependency-cycle/policy/pause-resume/scheduler/CEO-queue flows in the console's exact request shape incl. `Idempotency-Key` + CSRF + same-origin `Origin`; forged free-text deliveries outside the closed set refused `422 VALIDATION_FAILED` with nothing persisted — version untouched, no surviving command row; hostile text round-tripping as JSON; truncation flags; durable-seq paging; a real-uvicorn SSE tail whose ids match the REST seqs; token never appearing in served bodies; durable intents readable after the client disappears), plus the full repository suite at **673 passed / 115 subtests / exit 0** (`unittest discover -s tests` twice OK and `pytest tests/ -q` OK on the final run) and a live loopback smoke (`/static/index.html` served `text/html`, public health, bearer-gated queries showing real rows, unauth `401`, and an Origin+CSRF+key write applied through the Command surface). Packaging (2026-11-10): `pyproject.toml` declares `[tool.setuptools.package-data]` `teamcraft = ["api/web/index.html", "api/web/app.js", "api/web/style.css"]`; wheel and sdist built locally without network via `setuptools.build_meta` (setuptools 78.1.0) — `teamcraft-0.2.0.dev0-py3-none-any.whl` (SHA-256 `4256c31ccf6ea3f7fc0a3e6451f873f0df09b02bcc9308ff993a0706bd630e7f`, 46 files, all three assets present under `teamcraft/api/web/` incl. RECORD hashes) and `teamcraft-0.2.0.dev0.tar.gz` (SHA-256 `cdf44c5c722a55b9547e617d0930a83b8c89fe9e1d9484a5976a4f5f33dc5676`, all three assets under `teamcraft-0.2.0.dev0/teamcraft/api/web/`) — the sdist additionally round-trips to a wheel (`0f4f36ffa82e3908642f02349f1235ba8c0bb404d94b76c2117b97e79d8bd62c`) that still carries all three assets, and unpacking the wheel outside the repository resolves the default `serve.WEB_ROOT` to the packaged `teamcraft/api/web` directory: `/static/index.html|app.js|style.css` all serve `200` while `/api/v1` stays bearer-gated (`401`). Not verified at M3-05 registration time: cross-browser `sessionStorage` behavior and GitHub Actions against this tree (GitHub Actions has since run green against this repository — run `46279978536`, see Verification); real-browser rendering/click-through E2E was M3-06 territory and has since been implemented with headless Chromium against Fake Herdr (see the Browser E2E section below — real-Herdr scenarios remain outside it). See §12.69 for the current CI baseline.

## Browser E2E (M3-06 — repeatable Chromium recovery matrix with Fake Herdr)

`tests/test_web_m306.py` drives the M3-05 console in **real headless Chromium** through a **pure-stdlib Chrome DevTools Protocol client** (`socket` + SHA-1 + frame masking; no Playwright, no Selenium, no chromedriver, and nothing downloaded — Playwright/Selenium/chromedriver are not installed on this machine, and installing them was explicitly out of scope). If no Chromium binary is found the suite skips with an explicit reason (override with `TEAMCRAFT_E2E_CHROME`); a skip is never counted as evidence. Each test gets an isolated temporary project root and SQLite DB (`fresh_start.initialize_project_root`), runs the real backend as a subprocess (`python3 -B -m teamcraft.api --project-root <tmp> --port <probed>`), and authenticates with that root's own session token. Clicks are real `Input.dispatchMouseEvent` presses, hit-tested via `elementFromPoint` after scroll-into-view; assertions read durable facts from SQLite as well as DOM text.

The recovery matrix it exercises (20 tests):

- **report-only/scout flow end-to-end** — create → worker report → verifier pass → Accept in the browser; policy form sets `report_only` and the ship-completion text names M4; identical resubmit and double-clicks never double-write (deterministic `Idempotency-Key` replay).
- **CEO/protocol** — initialization facts, protocol version/hash, harness availability rendered live; merged multi-event wake (idle 30s window) visible in the Wakes view; wake admission blocked while `ceo_working`; manual CEO request queues (202) only; wake failure (`unknown`/`blocked`) rendered as failure needing reconciliation.
- **Events/SSE** — live tail, disconnect→REST backfill (cursor advances), snapshot_required resync when the cursor is ahead, client dedup across three concurrent streams (each durable seq rendered exactly once; one task write = several events, all assertions cursor/count-based).
- **Durability** — backend restart with the SSE stream open, then tab reload: DOM seq == REST seq == SQLite order, no duplicate commands/wakes/deps across the restart; server absence is a distinct honest state (unreachable chip, no fabricated overview) and recovers on Refresh; closing the tab mid-flight never affects the store.
- **Task management** — DAG cycle refusal names the concrete closed path (`x -> y -> x`) in the console's state box and persists nothing; stale-version edit is a named 409 conflict that writes nothing; scheduler/task pause-resume badges; queue/TTL expiry never executes and the expiry is visible.
- **Hostile content** — long output arrives `preview_truncated`-flagged; `<img src=x onerror=…>` payloads render as escaped text only (zero `<img>` elements in the DOM, raw markup stays escaped).

Verified (2026-11-11, macOS arm64, Google Chrome 157.0.8103.50, Python 3.13.14, revision `68a77e5` + this uncommitted work): `python3 -B -m pytest tests/test_web_m306.py -q` → **20 passed, exit 0** on two consecutive full runs (41.47s and 41.19s). The suite surfaced six real console defects, fixed in `teamcraft/api/web/app.js`: `el()` crashed on scalar/Node children; `recoveryTable()` was referenced but never defined; stale async view commits could overwrite a newer view (fixed with a render-generation guard); the Events view auto-connect never set `state.streamActive`, so the SSE stream was never read unless Connect was clicked by hand; REST backfill did not advance `state.lastSeq` (reconnect then duplicated cards); and `parseSse`/`decisionForms` mis-framed SSE fields and nested the decision-form array. `node --check teamcraft/api/web/app.js` exits 0.

**Limits — Fake Herdr ≠ real Herdr:** every mocked runtime scenario runs through the same Core primitives under a fenced lease, and the suite asserts its transcript never contacts a real Herdr host. What remains unverified: real-Herdr delivery/restart/identity-drift, trusted-host receipts, and non-Chromium engines (Safari/Firefox). GitHub Actions has dropped off that list — this file is part of the CI unittest run (self-skipping where no Chromium binary exists), and CI was green on run `46279978536` — but CI here only executes these offline Fake-Herdr suites plus install/packaging checks, so it is **not** real-Herdr, cloud-transport, or oMLX/OpenCode evidence. See §12.69 for the current CI baseline.

## Verification

Current local record: 2026-12-17, macOS arm64, Python 3.15.2. **CI exists and passes on its last recorded run.** GitHub Actions workflow `CI` runs on this repository (every branch push, every pull request, and on demand). Run [`50017980274`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/50017980274) @ `5d2baf4` (2026-12-17) is green **4/4 jobs**: `ubuntu-latest / Python 3.10 (M1-07 gate)` (mandatory, 6m08s), `ubuntu-latest / Python 3.13 (baseline)` (5m44s), `macos-latest / Python 3.13 (baseline)` (10m59s), and `package (ubuntu-latest, Python 3.13)` (12s). What CI covers: the full offline `unittest` suite (`python -B -m unittest discover -s tests`), the skill contract suite (`.agents/skills/teamcraft/tests`), and install/packaging checks (`pip install .[test]`, an installed-package import probe, an isolated `scripts/install.sh` smoke, and an sdist/wheel build asserting the bundled web assets plus `LICENSE`). Each leg ran **2147 core tests and 95 Skill tests** and repeated the 95 Skill tests during the install smoke check. Skips (7/7/5) do not count as evidence. What CI does **not** cover: the real Herdr Harness, real cloud transport, and real oMLX/OpenCode calls — those stay machine-local records, not CI results. `package` only builds and checks `teamcraft-0.2.1` and does not publish it. `main` has no branch protection or required status checks. “Mandatory” applies only within the workflow. See M0 review §12.69 for the recovery history. CI failure history in one line: run [`46258065509`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/46258065509) once went red on the macOS 3.13 leg from an M3-06 `<select>` race (`tests/test_web_m306.py`, `AssertionError: '' not found in []`), since fixed with bounded polling in that test file.

Earlier revisions of this README recorded "M2–M6 have no E-grade CI" and "GitHub Actions has not run against this working tree"; that history conflicts with the facts above, so §12.65 records the first 4/4 run (`46279978536`) and §12.69 records the current baseline (`50017980274` @ `5d2baf4`). Separately, the §12.63 cloud/hybrid pilot called a cloud model through the **local OpenCode CLI provider**, not TeamCraft cloud transport.

```bash
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s .agents/skills/teamcraft/tests -p 'test_*.py'
```

- Full repository suite (2026-12-17 local run, Python 3.15.2): **2150 passed, 4 skipped, 985 subtests passed** (1 warning, 568.62s, exit 0; the 4 skips are the existing M606 live-bridge environment skips). The earlier §12.63/§12.64 record of **1845 tests OK (4 skipped)** (pytest reading 1841 passed / 4 skipped + 724 subtests) is historical and retained above as the last CI-recorded count.
- Lane A–E focused suite (2026-12-17, 19 files listed in §12.66): **399 passed / 413 subtests passed** (1 warning, 38.97s, exit 0).
- Skill suite: **95 tests OK** (historical §12.55 record; not rerun in this docs round).
- CI (GitHub Actions): run [`50017980274`](https://github.com/DiQiTech-AI/teamcraft/actions/runs/50017980274) @ `5d2baf4` (§12.69) — **4/4 jobs green** (ubuntu 3.10 M1-07 gate 6m08s, ubuntu 3.13 5m44s, macOS 3.13 10m59s, package 12s), 2147 core + 95 Skill tests per leg (skipped=7/7/5). CI covers the offline unittest suite, the skill suite, and install/packaging checks only; it does **not** cover the real Herdr Harness, real cloud transport, or real oMLX/OpenCode calls. One earlier CI run failed (`46258065509`, macOS 3.13 M3-06 `<select>` race, fixed by bounded polling in `tests/test_web_m306.py`).
- Focused suites (historical §12.51–§12.63 counts): providers **25**, router **17**, dispatch_routing **17**, teamctl **34**, templates **50**, diagnostics **53**, web **35 + 21**, wake **32**, escalation **30**, and m506_pilot **62** at §12.56 — **83** after the cloud/hybrid arms were added in §12.63.
- Newer command surfaces:

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py providers-probe \
  --harness opencode --inference --inference-model <id>
python3 scripts/m506_pilot.py --dry-run
python3 -m teamcraft.templates list
```

`providers-probe --inference` issues one real loopback chat-completion request and is therefore not part of the normal offline suite; `m506_pilot.py --dry-run` prints the pilot plan without model calls (the §12.56 two-run record was byte-identical at plan hash `a1504ce0…`; the current output also carries the disabled cloud/hybrid block); `teamcraft.templates list` reads the local template store (it reports "no template config store" when none is configured).

### Earlier verification records

The dated records below are preserved from earlier acceptance rounds; where they overlap with the current numbers above, the current numbers win.

The Skill suite (89 tests on 2026-11-08) covers state recovery, concurrent ownership reservations, member operation locking, moved panes, recovery from start failures, ambiguous task submission, session identity checks, OpenCode configuration merging, CLI contracts, invalid input, legacy-state refusal, runtime symlink safety, and the SQLite runtime plus CEO bootstrap/reconcile and wake CLI surfaces.

The repository suite (468 tests on the same date) covers the installer — 25 tests for first/repeat installs, configuration preservation, conflicts, dry runs, paths with spaces, symbolic links, Git ignore rules, and the `teamcraft` Skill entry — 8 tests for the Python package's ID, UTC clock, error, configuration, and side-effect-free import boundaries, 73 focused M3-01 API security tests, and the remaining core tests for storage, migrations, domain state, events/commands, leader fencing, the scheduler, briefs/WorkerReports, the watcher, recovery, verification/approval, the wake dispatcher, CEO protocol/initialization, and the Herdr adapter. The recorded local run used Python 3.13.14 and passed with exit code 0; lint checks and a live loopback HTTP smoke also passed. CI now installs `.[test]` before running the core suite on both matrix legs; GitHub Actions was recorded as not yet run against this working tree at that time, and run `46279978536` (green 4/4, offline unittest + skill suites + install/packaging checks) was the CI baseline on 2026-11-29. See §12.69 for the current CI baseline.

As of 2026-11-11 the repository suite is 693 tests — added since the earlier 468-test baseline are the M3-02 query API, M3-03 SSE reconnect-recovery, 67 focused M3-04 command-API tests (`tests/test_api_m304.py`), 18 teamctl CLI parity and parser-robustness tests (`tests/test_teamctl.py`), 35 M3-05 web-console integration tests (`tests/test_web_m305.py`), and 20 M3-06 Chromium E2E tests (`tests/test_web_m306.py`, real headless Google Chrome 157.0.8103.50 driven by a pure-stdlib CDP client; the suite self-skips with an explicit reason when no Chromium binary exists, and may be excluded with `--ignore=tests/test_web_m306.py` on machines without a browser) — and `python3 -B -m pytest tests/ -q` passes locally (693 passed, 115 subtests passed, exit code 0 on the 2026-11-11 final run; `python3 -B -m pytest tests/test_web_m306.py -q` separately green twice in a row, 20 passed each, for repeatability). The teamctl parser is core-version-tolerant: `--help` builds against canonical Core constants (or a closed fallback for pre-M3-04 offline bundles), and commands requiring v15 APIs fail with an actionable reinstall hint rather than an AttributeError. One earlier run of this tree hit sandbox socket restrictions that made the M3-03 uvicorn tests fail to bind `127.0.0.1:0` (`[Errno 1] Operation not permitted`); those tests passed unchanged in the 2026-11-10 run, so they are recorded as an environment limitation, not a code failure. A pre-existing load-sensitivity remains in `tests/test_api_m303.py::M303GapFallback::test_live_gap_detected_after_backfill` (SSE gap-detection timing): under full-suite load it failed in 2 of 4 full pytest runs on 2026-11-10 (and once again in the 2026-11-11 run that excluded the E2E file) while passing solo (6/6 across both days), in its full file, and in the other full runs — recorded as an existing flaky-timing limitation, untouched by M3-06 (that file is outside its ownership, and the only code change M3-06 made, `teamcraft/api/web/app.js`, is browser-side JavaScript that file never loads).

M4-04 verification and independent acceptance (2026-11-14, local macOS runs): the CEO's full-suite run, `python3 -B -m pytest tests -q -p no:cacheprovider`, completed with **905 passed, 131 subtests passed, exit code 0**. The independent tester additionally recorded **86 M4-04 tests + 6 subtests**, **119 M4-01/M4-02/M4-03 tests + 10 subtests**, **11 M2-06 tests**, and **424 adjacent regression tests + 95 subtests**. That review found one non-blocking runtime-adapter scope-order issue: Commit reconciliation had to reject a foreign member binding before invoking Core. After the guard was moved ahead of the Core effect, the independent recheck passed **25/25 focused adapter/CLI tests**, **2/2 `-k reconcile` tests**, and a direct refusal probe covering foreign Attempt/Task/project bindings, malformed/list/missing evidence keys, wrong Command kind, and read-only members; every refusal observed `core_called=False`. The tester then returned final PASS with no blockers. The 905-test full run and the broader tester matrices preceded this final narrow guard patch; they are not represented as post-fix full-suite runs. Loopback-capable execution is required because SSE/Web tests bind and call `127.0.0.1`; a network-restricted sandbox cannot supply that evidence. GitHub Actions were not claimed in that round and were recorded as not run; CI has since gone green on run `46279978536`, which covers only the offline unittest + skill suites and install/packaging checks. See §12.69 for the current CI baseline.

M4-06 verification and independent acceptance (2026-11-26, local macOS): the focused run `python3 -B -m unittest discover -s tests -p 'test_m406_integration_cleanup.py'` passes **21 tests OK**; the M4-adjacent regression `python3 -B -m unittest discover -s tests -p 'test_*m40*.py'` passes **318 tests OK**; and the full suite `python3 -B -m unittest discover -s tests`, with the `.[test]` dependencies installed in an isolated venv, runs **1466 tests with 0 failures, 0 errors, and 1 skip**, exit code 0. An independent tester (`tester_m406`, OpenCode + DeepSeek V4 Pro, read-only) re-ran all three commands and returned PASS: all four M4-06 acceptance points (conflicts never merged/overwritten; dirty scenes preserved; only CLEANABLE + delivery-DONE + complete-evidence workspaces cleaned; crash-after-effect reconcile) are covered and green. Real Herdr has not been run and remains unverified. GitHub Actions was recorded as not run in that round; run `46279978536` (green 4/4) was the CI baseline on 2026-11-29, and it covers only the offline unittest + skill suites and install/packaging checks — not the real Herdr Harness. See §12.69 for the current CI baseline.

The project has also completed one live OpenCode workflow: the CEO created a developer and a read-only tester, the developer generated [`examples/team-demo/index.html`](examples/team-demo/index.html), and the tester completed acceptance. During that run, the CEO's final polling loop did not converge on its own; the controlling agent stopped the loop manually and completed archival. See [`PROGRESS.md`](PROGRESS.md) for the detailed record.

## Current limits

- CEO, Developer, and Tester have been exercised in a live workflow. CTO, Designer, and Custom have not yet been started and verified individually.
- The CEO can decompose work, create members, and collect results, but a human still needs to supervise permission requests, exception recovery, final integration, and release.
- Both `idle` and `done` can indicate a completed, settled task; do not wait only for `done`.
- `unknown` means the live state could not be verified and must not be treated as completion.
- Ownership provides team coordination, not a security sandbox.
- **Real Herdr Wake:** runner-level `submitted`/`delivered` has been reproduced under operator authorization (§12.54). **The CEO did not ack the Wake** (`ceo_acknowledged=false`, `acknowledged_seq=0`), and the other three wakes stayed pending. Restart recovery was not separately demonstrated; identity drift is only partially reproduced (a stale session-id replay was rejected at the identity gate with zero prompts, and no Wake was resent). Auto-start remains off.
- **Real oMLX inference:** `teamctl providers-probe --inference` is implemented and can record `inference_request=supported` when a single chat completion returns non-empty content (§12.59). That proves one request succeeded — **not** inference quality, correctness, or stability. The catalog snapshot intentionally stays `inference_request=unknown`, and the inference result is not yet consumed by the Router.
- **Router / cloud transport:** routing is wired into main dispatch and binds the Attempt capability snapshot with exactly one immutable `route.decided` event (§12.57); default launch without `--route` is unchanged and stays fail-closed, local-first, opencode-only, with provider names matched against snapshots exactly. On top of that, Lane B adds a gated cloud path: providers are admitted as cloud candidates only through harness-ledger attestation (`providers-probe` → `ledger_attested`, codex/openai and claude/anthropic; no credentials are read), and a CEO `cloud-decide` approval (v2) or `needs-human` takeover plus an exact catalog match lets the scheduler reserve a cloud attempt (`scheduler.cloud_reserved`) and launch it through a real per-harness transport (`launch --route --scheduled-task-id`) for Codex and Claude. **Update (2026-12-18, local commit `8a30725`, §12.70):** the Claude cloud attestation reader (`providers-probe --attest-claude-rollout PATH`; strict C1 synthetic format only — C1 is a strict input assumption incompatible with the observed Claude session format, and `CLAUDE_COMPATIBLE_VERSIONS` remains an empty set with the independent harness gate closed) and the OpenCode cloud scheduled transport adapter (`providers-probe --attest-opencode-session ID`; cloud OpenCode accepts only the exact `deepseek/deepseek-flash`, refusing any non-empty user `--agent-arg` or `OPENCODE_CONFIG_CONTENT`/`OPENCODE_CONFIG` overrides) are now implemented; other OpenCode targets still refuse with `cloud_transport_unavailable`. Both are verified at §12.70 only offline / against Fake Herdr / against synthetic DBs. Before deploying the OpenCode adapter, an administrator must confirm there is no same-name local catalog/provider collision and settle config precedence.
- **Live cloud sample (2026-12-18, §12.72)** The CEO ran the first successful read-only cloud transport E2E with Codex CLI 0.178.0 (provider `openai`, model `gpt-6.3-astra`). The rollout and `usage.recorded` matched on input 14255, output 5, total 14260 and cache 6272. The Usage API marked the worker record `exact` + `cloud`. The budget capped input only. A zero usage seed supplied the budget baseline.
- **Cloud budget baseline (§12.73)** Run `teamctl task-usage-baseline --task-id ID --actor ACTOR --reason REASON` before the first Attempt on a task with no usage. It records an exact zero (`budget_baseline`) and audits actor and reason in the event. Replay returns the same record without another event. An existing Attempt or other usage prevents creation. Unknown usage stays NULL.
- **Live transport checks (2026-12-18, §12.73)** With input, output and cost caps enabled, four more samples passed. Input + output tokens matched the native ledger and `usage.recorded` for Codex `gpt-6.3-astra` repeat read-only (14258 + 5 = 14263) and writable (28760 + 273 = 29033), Codex `gpt-6.1-terra` (15125 + 5 = 15130) and OpenCode `deepseek/deepseek-flash` (7574 + 85 = 7659). The API reported `exact` + `cloud`. The `gpt-5.6-terra` sample retained only the pre-run zero baseline and recorded no actual model usage. Event `usage.collection_finalized` (seq 3428) reported `unavailable` / `identity_missing` / `usage_id=null`, so the sample did not pass.
- **Limits** Each new scenario has one sample. Independent billing reconciliation is blocked pending redacted statements or billing API access. The formal transport-level cloud-vs-mixed comparison remains PENDING. §12.82 accepts the observed single-root branching Claude transcript for ledger collection, while `CLAUDE_COMPATIBLE_VERSIONS` remains empty and the gate stays closed. The A7 task remains in `needs_human` pending human review. Its Core, CLI, API, and Web-console reconcile path is implemented, including the Web form. §12.83 adds passing isolated, real-headless-browser submission E2E for Classic and Next, using temporary project roots and databases. The real sample remains unrecovered, and complete human-takeover and real-cloud E2E remain PENDING.
- **Cloud decision protocol:** the CEO `cloud-decide` two-branch rule and the v2 approval/human-takeover implementation (Lane B B4) are in place. Protocol `1.1.0` was prepared by `8edaa2b` (protocol/manifest plus install, e2e, verifier scripts and tests updated; manifest `sha256=256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451`) and became active on 2026-12-17: the runtime was reset at 15:01 CST (old runtime archived at `.teamcraft/archive-20261217T150155-caaa1d18`) and the new CEO initialization at 15:03 CST recorded `state=initialized`, `protocol_version=1.1.0`, `protocol_hash=256baa3f…6451`, `runtime_skill_hash=087f6c8b…c08c`, `snapshot_digest=ba059e4d…7f9c`, `identity_mode=native` (`ses_d7d3000e3ffe0J8e2ObIuH6Stj`, `term_662cefc1344ab53`); the current CEO Task/Attempt pin `protocol_version=1.1.0` / `protocol_hash=256baa…6451` (§12.67). **Boundary:** initialization used `receipt_source=assumed_default` (audit event `ceo.initialization.assumed`, `native_session_bound=true`) — a temporary assumption, **not** a host-trusted receipt. One sample cannot establish repeatability. OpenAI billing was not independently reconciled. §12.73 adds live Codex and OpenCode samples. Claude and the formal comparison remain PENDING.
- **Lane A–E usage/Wake workstreams (2026-12-17, §12.66):** Lane A–E are implemented and registered separately from the M2–M6 34/34 milestone acceptance. An independent read-only tester recorded PASS for Lane A (automation/API/Web), B (Fake Herdr/injected ledgers/offline), C (automation) and D (contracts/automation) in §12.68. The 29376-token `token_probe3` development record remains NOT VERIFIED. Only `codex` is eligible for the Lane D watch. Lane E has a CTO read-only review approval plus isolated real-machine validation on OpenCode 2.4.1 with `deepseek/deepseek-flash` (DeepSeek V4.1 Flash 1214) showing harness-ledger consistency for 2 assistant responses (total 15919; input 15551, output 368, cache 14464). Residuals: no independent provider billing reconciliation for OpenCode; manual `--opencode-model` launches have `locality=NULL`; Qwen4/target-model usage reconciliation is unverified; Lane D polling can miss short tasks and is opt-in via `--dispatch-wakes`; §12.68 tested Lane B cloud transport only with Fake Herdr/injected ledgers. Protocol 1.1.0 was prepared in `8edaa2b` and became active after the 2026-12-17 runtime reset and new-CEO initialization pinning `1.1.0` / `256baa3f…6451` (§12.67), with the `assumed_default` receipt-source boundary (not a host-trusted receipt) and no new real-cloud validation. Follow-up update (2026-12-18, `8a30725`, §12.70): the Claude attestation reader and the OpenCode cloud transport adapter (including the OpenCode SQLite `attestable` projection) are implemented but verified at §12.70 only offline / against Fake Herdr / against synthetic DBs; §12.73 adds live OpenCode ledger checks, with Claude and the formal comparison still PENDING; OpenCode cloud remains limited to `deepseek/deepseek-flash`.
- **M6-04 templates:** Task Brief templates are wired into `prepare_attempt_brief` and `teamctl launch` with fail-closed validation, and the default brief bytes are unchanged (§12.55). **Real-Herdr verification (2026-12-20):** after importing an isolated `schema_version=1` template into `.teamcraft/templates` (`v1`, digest `f1477a0b…d4a6`), a live read-only `agy` worker (`m604_tpl_e2e_ro`, `--kind agy --read-only --from-pane w5:p3 --agent-arg=--model --agent-arg=gemini-4-neon-medium --brief-template m604_e2e_readonly --brief-value ...`) launched on `w5:p25` (`term_6630d5dc6e4aa45`, Task `ec000944-e15b-49c6-a41d-486ad9f460a7` v2, Attempt `91c6892c-7156-44ec-a77a-08342d66dc1e`, Prompt command `2954e08f-af17-421f-8f5b-ad1f11414baf`, Brief digest `278686bb2ffa14f1f92c5f840425a90cd8f7efdce53dd9cc06db9b1a9615e489`). `herdr pane read w5:p25` confirmed rendered `brief_text` with zero unresolved placeholders and exact `brief_digest` binding; the no-template control (`dev_m604_template`, digest `3b940b66…8c3f`) had no `brief_text`; `teamctl resume` inspected without resending; forbidden-field import (`[FORBIDDEN_PRIVILEGE_FIELD]`) and 5 fail-closed launch checks (unknown template, missing/malformed/brace/orphan `--brief-value`) left zero side effects; `w5:p25` was completed and closed. **Boundaries:** single local read-only `agy` sample (N=1), no claim of cloud transport or Verifier delivery beyond this scope, and an already-written Attempt brief remains immutable.
- **M6-03 diagnostics:** the redacted bundle is a local Python interface, not a CLI/HTTP entry registered in this round (§12.31/§12.61). Residual redaction boundaries remain (for example, a credential tail containing literal escaped quotes can escape when the credential itself carries quotes; `secrets=` can erase it exactly), and the bundle is not a security boundary.
- **M5-06 cloud/hybrid pilot:** §12.63 ran real cloud model calls through the local OpenCode CLI provider (`cloud` 8/8, `hybrid` 6/8, totals `$0.002832`; N=1). TeamCraft did not enforce the budget, cloud temperature, or model pin, and those numbers are not comparable with the §12.56 local arms. This is **not** cloud transport evidence, and no cost-benefit claim follows from it.
- M4-04 implements local-only Commit/Diff evidence and exact Commit/branch acceptance across Core, CLI, runtime adapter, and authenticated API, and was independently accepted on 2026-11-14 after the focused reconciliation scope-order recheck described above. M4-05 supplies the bounded Core direct-PR adapter and evidence/approval/merge state machine, plus the authenticated API and six `teamctl` surfaces, and was independently accepted on 2026-11-15 (83 focused tests and a 988/988 full run at that round; the current full-suite record is 1845 above). One load-induced timeout in the pre-existing M4-04 API verifier fixture was stabilized by raising only its test timeout from 10 to 30 seconds; the file then passed twice at 27/27. Real GitHub network/authentication remains unclaimed. GitHub Actions was recorded as not claimed in that round; run `46279978536` (green 4/4) was the CI baseline on 2026-11-29, but CI only runs the offline unittest + skill suites and install/packaging checks — it is not real GitHub network/authentication, real Herdr, cloud transport, or oMLX/OpenCode evidence. Deployment is not part of this slice. See §12.69 for the current CI baseline.
- The M3-01 security shell, M3-02 query API, M3-03 SSE resume, M3-04 command API, M3-05 minimal web console, and the M3-06 browser E2E suite are implemented and verified by automated tests, a local loopback HTTP smoke, and repeatable headless-Chromium E2E against Fake Herdr (20 tests green twice consecutively, and 21/21 after the §12.62 Events-seq badge assertion; six real console defects were fixed in `teamcraft/api/web/app.js`). Occupied-attempt cancellation is recorded durably but carried out by the fenced runtime executor; the bundled console ships inside normal wheel and sdist installs (declared as `package-data` in `pyproject.toml`; both archives inspected offline and the default installed `WEB_ROOT` verified to resolve and serve the three assets). The Chromium E2E drives the console through real Chrome DevTools Protocol input, but every runtime scenario is Fake Herdr executing the same Core primitives: it is explicitly **not** real-Herdr evidence, and Safari/Firefox behaviour is not covered.
- Trusted-host receipts for CEO bootstrap remain unverified. Real-Herdr wake delivery is reproduced only to runner-level `submitted`; CEO ack did not happen, restart recovery was not separately demonstrated, and identity drift is only partially reproduced. Offline/mock regressions do not substitute for any of these.
- Use a new member name for a new task after completing or releasing a member. Historical task archival and member reuse are not implemented.
- Installing the skill into another project also requires the role profiles, with provider, model, and permission paths adjusted for the target machine.

## License

TeamCraft is licensed under the [Apache License 2.0](LICENSE). Release steps and versioning are documented in [`doc/RELEASING.md`](doc/RELEASING.md), and notable changes are tracked in [`CHANGELOG.md`](CHANGELOG.md).
