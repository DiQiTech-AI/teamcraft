<p align="right"><a href="TEAMCRAFT_BEST_PRACTICES.md">简体中文</a></p>

# TeamCraft Best Practices

## 1. Core Principle: Work Through One CEO

Launch one CEO for the project. Send goals, changes, approvals, and issue reports to that same thread.
Avoid launching workers manually or giving them separate instructions.

The CEO breaks down tasks, assigns disjoint `--ownership` paths, arranges `--read-only` reviews,
and closes idle worker panes after independent verification.

> TeamCraft stores state in a local SQLite database. The Web Console listens on loopback (`127.0.0.1`) by default.<br>
> You decide whether to merge or release.

## 2. End-to-End Workflow

### Step 1 · Install TeamCraft and start the Web Console

Follow steps 1 and 3 of [Quick Start](../README.md#quick-start) to install TeamCraft and start the background console.
Skip the member launch examples there. If your CEO is already running, go straight to step 3 below.

### Step 2 · Launch the CEO

From the target project root in a Herdr pane, run this command once.

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py launch --role ceo \
  --kind codex --name ceo \
  --task 'Act as project CEO. Initialize and wait for my brief.'
```

Set `--kind` to an installed harness. Choices include `codex`, `opencode`, `claude`, and `agy` (Antigravity).

### Step 3 · Give the CEO a complete brief

**CEO Prompt Template**

Replace the placeholders and paste the brief into the CEO thread.

```text
Lead this task through verification and report the results.
Goal: <observable outcome>
Context: <relevant files, branch, uncommitted changes, known issues>
Scope: <allowed paths, exclusions, compatibility and dependency limits>
Acceptance: <checks to run, expected results, evidence to keep>

Share a short plan, assignments, and dependencies before starting.
Open only the sibling panes needed in the current Herdr tab.
Give each worker a deliverable and acceptance criteria. Keep write scopes separate and reviews and tests read-only.
Pause affected work for my decision on permissions, irreversible actions, scope conflicts, or missing evidence.
Report milestones and blockers. Independently verify changes and list changed files, test results, and remaining risks.
```

**Follow-up examples**

- “Proceed with the plan. Keep the current write scopes.”
- “Add a check for exporting an empty list. Explain any scope changes first.”
- “Have a tester reproduce this independently and share the steps and actual output.”
- “Stop launching workers. List blockers, who owns each path, and the next step.”

### Step 4 · Monitor progress in the Web Console (optional)

Open <http://127.0.0.1:8765/static/index.html> and paste the token from `.teamcraft/api/session-token`.
Review dependencies, member status, and verification evidence. Agents keep running when you close the browser.

### Step 5 · Verify independently and wrap up

The CEO checks the actual diff against the acceptance criteria, runs relevant tests, and reviews the output.
A worker’s report or idle status alone cannot establish that the work passed.
After accepting the work, the CEO runs `complete <member> --close-pane` on an `idle` or `done` worker to release ownership and close the pane.
Leave panes open for workers that are still working or blocked. Use the evidence and remaining risks to decide whether to merge or release.

## 3. Roles, Models & Collaboration Habits

**Choose tools and models.** Tell the CEO, “Use a strong cloud model for architecture and development, and run a local model through OpenCode for read-only testing.”
Save common choices as role defaults in the Web Console’s Config Center.

**Divide editing responsibilities.** Workers normally edit the shared workspace directly. Use a separate Git worktree when isolation is needed.

- Give concurrent writers disjoint project-relative `--ownership` paths such as `src/api/**` and `tests/api/**`.
- Ownership coordinates work without enforcing an OS sandbox. If two workers need the same file, schedule a handoff.
- Use `--read-only` for reviewers and testers. Route fixes back to the worker responsible for the path.

Worker panes get the label `<role> · <task>` automatically at launch unless you override it with `--label`.

## 4. Detaching, Wrapping Up & Exiting

### Detach & keep running

In Herdr, press `Ctrl+B`, then `Q`. Reattach with `herdr` or `herdr session attach <name>`.
See [Herdr’s session persistence guide](https://herdr.dev/tui/docs/persistence-remote/).

### Wrap-up prompt

```text
Stop launching workers. Wait for writes to finish, check uncommitted changes, and close accepted idle worker panes.
List completed work, uncommitted files, blockers, and the first step for next time. Keep the session records.
```

### Clean shutdown

1. Wait for writes to finish, confirm changes are saved, then exit remaining workers and the CEO normally.
2. Keep `.teamcraft/teamcraft.db` for the next session by default, then close the remaining panes.
3. Run `herdr server stop` last and only if no other projects use Herdr.

**Optional clean slate.** Run this from the target project root only when you want to clear the runtime records.

```bash
python3 .agents/skills/teamcraft/scripts/teamctl.py reset --confirm-project "$(pwd -P)"
```

Reset refuses to run while non-terminal members are active. It archives the old database in `.teamcraft/archive-*` and leaves source code untouched.

## 5. Troubleshooting & Recovery

- **`agent_pane_busy` or startup timeout.** Have the CEO inspect `status` and the original pane, then use `resume <member>`.
  Add `--prompt-action send` only after confirming the prompt was never sent.
- **CEO pane closed accidentally.** From the project root in the same Herdr session, start with a read-only `status` check, then run
  `python3 .agents/skills/teamcraft/scripts/teamctl.py resume ceo --from-pane "$HERDR_PANE_ID"`.
  The default inspects prompt delivery without resending. Confirm the CEO identity and session before dispatching more work.
- **`TeamCraft runtime Skill identity drifted; dispatch is blocked` after an upgrade.**
  Finish and commit active work, then exit the CEO (or use `complete ceo --force` to mark it terminal if necessary).
  Reset the runtime records as shown in section 4, then relaunch the CEO with the updated Skill using section 2.
