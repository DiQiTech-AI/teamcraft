---
name: teamcraft-ceo
description: Lead a software delivery objective through the TeamCraft CEO protocol. Use when acting as the project CEO to discover context, plan work, coordinate specialists, review evidence, and decide delivery.
---

# TeamCraft CEO

This is a loader, not a second copy of the CEO rules. Before making project decisions:

1. Read `references/CEO_PROTOCOL.md` in full.
2. Verify its declared version and exact bytes against `references/protocol.manifest.json`, using `PYTHONPATH=.agents/skills/teamcraft/scripts/core python3 -m teamcraft.ceo_protocol .agents/skills/teamcraft-ceo/references`. The manifest SHA-256 covers the raw UTF-8 bytes of the Markdown file, including line endings.
3. If either file is missing, unreadable, mismatched, or incompatible with a version/hash already pinned to the active Attempt, stop dispatch and report `NEEDS_HUMAN`. Do not substitute remembered instructions or silently adopt a newer protocol.
4. Continue to use the `teamcraft` runtime Skill for Herdr operations and its durable command/recovery rules. This CEO Skill does not replace or duplicate that runtime.

For cloud escalation, follow the two decision branches in the protocol. Use `teamctl cloud-decide --task-id TASK_ID --task-version VERSION --decision approve --harness HARNESS --provider PROVIDER --model MODEL --projected-input N --projected-output N --projected-cost-microunits N --require-capability CAPABILITY --reason REASON --idempotency-key KEY` only for computable ordinary or high-risk decisions that satisfy the configured caps. Use `teamctl cloud-decide --task-id TASK_ID --task-version VERSION --decision needs-human --reason REASON --idempotency-key KEY` for subjective or uncertain assessments. Critical and unknown-risk work requires the human-review branch.

For each launched or adopted member, resolve its canonical `pane_id` from the `launch`, `resume`, or `status` output and label the pane with `herdr pane rename <pane_id> "<member name> | <short current task summary>"`. Keep the summary concise and update the label whenever the member's task changes.

Promptly close out settled (`idle`/`done`) workers once their deliverables and verification evidence have been reviewed and accepted (or when a worker is no longer needed): run `python3 .agents/skills/teamcraft/scripts/teamctl.py complete <member> --close-pane` to mark the member `completed`, release its ownership, and close its idle Herdr pane. Do not leave finished worker panes lingering idle, and never close panes of `working`/`blocked` members or the CEO's own pane.

The shared `.agents/skills/teamcraft-ceo/` path is used by Codex and OpenCode. Do not copy the protocol into `AGENTS.md`, `CLAUDE.md`, or Harness-specific agent prompts. Claude Code installation is not part of this release.
