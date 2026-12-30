<p align="right"><a href="README.zh-CN.md">简体中文</a></p>

<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/TeamCraftLogoHorizontal-dark.png"><img src="assets/TeamCraftLogoHorizontal-transparent.png" alt="TeamCraft 团匠" width="560"></picture></h1>

<p align="center">
  <strong>Specialized AI agents, working as one delivery team.</strong>
</p>

<p align="center">
  <a href="https://nipunaranasinghe.github.io/awesome-ai-agents/#emerging?q=TeamCraft"><img src="https://img.shields.io/badge/Emerging_in-Awesome_AI_Agents-0969da" alt="Emerging in Awesome AI Agents"></a>
</p>

TeamCraft (`teamcraft`) is a local-first, stateful AI software team orchestrator built on <a href="https://github.com/herdrdev/herdr" target="_blank" rel="noopener noreferrer">Herdr</a>. Start with a single CEO agent, then assemble CTO, Developer, Designer, Tester, or custom specialists on demand—each running in its own pane with clear file ownership, live observability, and human-in-the-loop delivery control.

<p align="center">
  <img src="assets/console-overview.png" alt="TeamCraft Operations Console Overview" width="100%">
</p>

## Core Advantages

- **Hybrid Cloud + Local Models to Cut Token Cost** — Combine strong cloud models (for planning, architecture, and complex implementation) with local models such as OpenCode + oMLX (for routine coding and independent read-only testing). Built-in usage ledgers track local vs. cloud tokens, per-model pricing, and estimated cost savings.
- **Real-Time Operations Console** — Monitor the whole team visually instead of digging through scrolling logs:
  - Live member topology (with automatic lineage bridging across hidden/completed intermediate agents).
  - Interactive task dependency graph (DAG) where you can create tasks and add/remove upstream `depends_on` edges directly in the browser.
  - Nine-column member lifecycle & task table, real-time events/wakes, usage & cost analytics, customizable model price catalog, role presets, Dark/Light themes, and full Chinese/English UI.
- **Per-Member Context Isolation** — Every role works in an independent Herdr pane with only its own task context. Context caches stay compact and focused—avoiding overflow, lossy compaction, and cross-task confusion.
- **Collision-Free, Auditable & Safe to Recover** —
  - **On-demand staffing** across heterogeneous harnesses (`opencode`, `codex`, `claude`, `agy`, etc.) decoupled from role responsibilities.
  - **Non-overlapping file ownership** (`--ownership`) prevents concurrent edit conflicts; reviews and QA run with `--read-only`.
  - **Safe recovery** inspects live terminal & native session facts before acting—never blindly resending ambiguous prompts.
  - **Human-gated delivery**: the CEO decomposes, delegates, and reviews evidence; humans confirm final integration and release.

### Hybrid Cost Savings & Task Dependency Graph

<p align="center">
  <img src="assets/console-usage.png" alt="TeamCraft Usage and Estimated Cloud Cost Savings" width="100%">
</p>

<p align="center">
  <img src="assets/console-dependencies.png" alt="TeamCraft Task Dependency Graph and Stage Relations" width="100%">
</p>

## Requirements

- **OS:** macOS or Linux (Windows is not currently supported).
- **Python:** 3.10 or later.
- **Herdr:** Installed and running in a Herdr pane (`HERDR_ENV=1`).
- **Agent Harness:** At least one Herdr-supported CLI agent on `PATH` (e.g., OpenCode, Codex, Claude Code, or Antigravity `agy`).
- **Web Console (optional):** Install the package (`pip install -e .`) for FastAPI + Uvicorn.

## Quick Start

### 1. Install into your project

```bash
git clone https://github.com/DiQiTech-AI/teamcraft.git
cd teamcraft
bash scripts/install.sh --target /path/to/your-project
```

> Use `--dry-run` to preview changes, or `--force` to upgrade TeamCraft-managed files later. The installer syncs `.agents/skills/` and `.claude/skills/` automatically and **never** overwrites an existing `opencode.json` or user-owned `CLAUDE.md`.

### 2. Launch the CEO and assemble specialists

Run commands from your target project root inside a Herdr pane:

```bash
# Start only the CEO first
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role ceo --kind opencode --name ceo \
  --task "Break down the feature, spawn developer and read-only tester members as needed, review evidence, and report before final delivery."
```

Spawn specialists on demand—mix harnesses and models freely while keeping file ownership disjoint:

```bash
# Writable developer (explicit non-overlapping file scope)
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role developer --kind agy --name dev_web \
  --ownership 'src/web/**' --ownership 'tests/test_web.py' \
  --task "Implement the feature and add automated tests."

# Independent read-only tester on a local model (no edit scope)
python3 .agents/skills/teamcraft/scripts/teamctl.py launch \
  --role tester --kind opencode --name qa_local \
  --opencode-model omlx/Qwen4-35B-A3B-oQ8e-mtp \
  --read-only --delivery report_only --task-kind scout \
  --task "Review changes and run regression tests without modifying repository files."
```

> Roles (`ceo`, `cto`, `developer`, `designer`, `tester`, or custom via `--responsibility`) are independent of `--kind`.

### 3. Open the local Web Console

```bash
pip install -e .
python3 -m teamcraft.supervisor start    # or: teamcraft-console start
python3 -m teamcraft.supervisor status
```

Open **`http://127.0.0.1:8765/static/index.html`** and paste the local token from `.teamcraft/api/session-token`.

From the console you can inspect live topology, create tasks and edit `depends_on` dependencies directly on the Dependencies page, review member status and wakes, and track local vs. cloud token costs.

Manage the background console anytime:

```bash
python3 -m teamcraft.supervisor restart
python3 -m teamcraft.supervisor logs
python3 -m teamcraft.supervisor stop
```

## Common Operations

| Action | Command |
| --- | --- |
| Check live team & member status | `python3 .agents/skills/teamcraft/scripts/teamctl.py status` |
| Inspect / safely recover a member | `python3 .agents/skills/teamcraft/scripts/teamctl.py resume <member>` |
| Release ownership after acceptance | `python3 .agents/skills/teamcraft/scripts/teamctl.py complete <member>` |
| Release ownership without completing | `python3 .agents/skills/teamcraft/scripts/teamctl.py release <member>` |
| Reset runtime DB (with automatic backup) | `python3 .agents/skills/teamcraft/scripts/teamctl.py reset --confirm-project /abs/path/to/project` |

## Operational Boundaries

- **Local-only by default:** The API and Web Console bind strictly to `127.0.0.1` and require a local bearer/CSRF session token. Remote/multi-machine exposure is not enabled.
- **Coordination, not an OS sandbox:** `--ownership` prevents overlapping task assignments across members; final diffs should still be reviewed before integration.
- **Human-in-the-loop:** Final merge, release, and exception escalation remain human decisions.

## Further Reading

- [Best Practices](doc/TEAMCRAFT_BEST_PRACTICES.en.md) — CEO prompts, independent verification, shutdown, and recovery
- [Releasing Guide](doc/RELEASING.md) — Versioning and release checklist
- [Project Progress](PROGRESS.md) & [Changelog](CHANGELOG.md) — Detailed delivery history

## Star History

<a href="https://www.star-history.com/#DiQiTech-AI/teamcraft&Date" target="_blank" rel="noopener noreferrer">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date&theme=light" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=diqitech-ai/teamcraft&type=Date" />
  </picture>
</a>

## License

Apache License 2.0 — see [LICENSE](LICENSE).
