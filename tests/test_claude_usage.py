"""Offline tests for Claude Phase-2 usage collection (Slice 1 + Slice 2).

All tests use temporary directories and synthetic SQLite databases only.
They never inspect ``~/.claude``, invoke real Claude, or touch the network.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_claude_attestation as claude_fixtures
from teamcraft import (
    domain,
    escalation,
    events,
    harness_usage,
    leader,
    model_prices,
    providers,
    query,
    runtime_adapter,
    storage,
    usage,
)
from teamcraft.errors import ConflictError, ValidationError

SESSION = claude_fixtures.SESSION
OTHER_SESSION = claude_fixtures.OTHER_SESSION
PROJECT = claude_fixtures.PROJECT


def _align_entries(
    entries: list[dict],
    *,
    cwd: str | None = None,
    base_time: datetime | None = None,
) -> list[dict]:
    """Return a deep-copied fixture list aligned to a test cwd and/or clock."""
    copied = json.loads(json.dumps(entries))
    for idx, row in enumerate(copied):
        if cwd is not None and row.get("type") in ("assistant", "user"):
            if row.get("type") == "assistant" or "cwd" in row:
                row["cwd"] = cwd
        if base_time is not None and "timestamp" in row:
            row["timestamp"] = (
                base_time + timedelta(seconds=10 + idx)
            ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return copied


def _write_jsonl(path: Path, entries: list[dict]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = b"".join(
        json.dumps(item, separators=(",", ":")).encode("utf-8") + b"\n"
        for item in entries
    )
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    return raw


class ClaudePhase2ReaderTests(unittest.TestCase):
    """Phase-1 non-regression and Phase-2 token projection / discovery."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-claude-p2-reader-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "projects"
        self.project_dir = self.root / PROJECT
        self.project_dir.mkdir(parents=True)
        os.chmod(self.root, 0o700)
        os.chmod(self.project_dir, 0o700)
        self.path = self.project_dir / f"{SESSION}.jsonl"

    def _identity(
        self,
        *,
        native: str = SESSION,
        selection=None,
        project_root: str | None = "/synthetic/repo",
        started_at: str | None = "2026-12-21T05:00:00+00:00",
        finished_at: str | None = "2026-12-21T05:15:00+00:00",
        worktree_path: str | None = None,
    ):
        return harness_usage._Identity(
            harness=harness_usage.HARNESS_CLAUDE,
            native=native,
            role="worker",
            locality="cloud",
            project_root=project_root,
            started_at=started_at,
            finished_at=finished_at,
            selection=selection,
            worktree_path=worktree_path,
        )

    def test_phase1_probe_keeps_tokens_null_while_phase2_projects_21353_exact(self) -> None:
        _write_jsonl(self.path, claude_fixtures._session_21353())

        # Phase-1 probe remains 100% unchanged: all token fields stay None.
        phase1 = harness_usage.read_session_ledger(
            "claude", self.path, sessions_root=self.root)
        self.assertTrue(phase1.available)
        self.assertEqual(phase1.response_count, 3)
        self.assertIsNone(phase1.input_tokens)
        self.assertIsNone(phase1.output_tokens)
        self.assertIsNone(phase1.total_tokens)
        self.assertIsNone(phase1.cached_input_tokens)
        self.assertIsNone(phase1.cache_write_input_tokens)

        # Phase-2 worker reader ignores the passed Codex sessions_root and
        # uses default_claude_sessions_root() dynamically.
        bogus_codex_root = Path(self.tmp.name).resolve() / "codex-unused"
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            phase2 = harness_usage._claude_worker_ledger(
                self._identity(), bogus_codex_root)

        self.assertTrue(phase2.available, phase2.reason)
        self.assertEqual(phase2.path, f"claude-session://{SESSION}")
        self.assertNotIn(str(self.root), phase2.path)
        self.assertEqual(phase2.session_id, SESSION)
        self.assertEqual(phase2.provider, "anthropic")
        self.assertEqual(phase2.model, "claude-opus-5-5")
        self.assertEqual(phase2.input_tokens, 8)
        self.assertEqual(phase2.output_tokens, 675)
        self.assertEqual(phase2.total_tokens, 683)
        self.assertEqual(phase2.cached_input_tokens, 19509)
        self.assertEqual(phase2.cache_write_input_tokens, 9831)
        self.assertIsNone(phase2.reasoning_output_tokens)
        self.assertEqual(phase2.response_count, 3)
        # cost-state auxiliary model (claude-haiku-5-5) & totalCostUSD are excluded.
        self.assertNotIn("claude-haiku-5-5", repr(phase2))

        record = phase2.to_record(
            role="worker", task_id="t-1", attempt_id="a-1", harness="claude")
        self.assertEqual(record.precision, "exact")
        self.assertEqual(record.harness, "claude")
        self.assertEqual(record.provider, "anthropic")
        self.assertEqual(record.model, "claude-opus-5-5")
        self.assertEqual(record.input_tokens, 8)
        self.assertEqual(record.output_tokens, 675)
        self.assertEqual(record.total_tokens, 683)
        self.assertEqual(record.cache_tokens, 19509)
        self.assertEqual(record.response_count, 3)
        self.assertIsNone(record.cost_microunits)
        self.assertIsNone(record.currency)
        self.assertIsNone(record.price_version)

        # Price catalog lookup + conservative estimate (ceil((8*4M + 675*20M + 19509*200k)/1M) = 17434).
        snap = model_prices.default_price_snapshot("claude-opus-5-5")
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(
            usage.estimate_cost_microunits(record, snap), 17_434)

    def test_phase2_21348_shape_deduplicates_two_blocks_to_one_response(self) -> None:
        _write_jsonl(self.path, claude_fixtures._session_21348())
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            result = harness_usage._claude_worker_ledger(
                self._identity(
                    started_at="2026-12-14T03:00:00+00:00",
                    finished_at="2026-12-14T03:10:00+00:00",
                ),
                self.root,
            )
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, "claude-opus-5-5")
        self.assertEqual(result.input_tokens, 2)
        self.assertEqual(result.output_tokens, 167)
        self.assertEqual(result.total_tokens, 169)
        self.assertEqual(result.cached_input_tokens, 13224)
        self.assertEqual(result.cache_write_input_tokens, 6997)
        self.assertEqual(result.response_count, 1)

    def test_phase2_interactive_dag_delta_and_wire_ingest_context(self) -> None:
        _write_jsonl(self.path, claude_fixtures._session_21353_interactive())
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            result = harness_usage._claude_worker_ledger(
                self._identity(
                    started_at="2026-12-21T05:59:00+00:00",
                    finished_at="2026-12-21T06:10:00+00:00",
                ),
                self.root,
            )
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.session_id, SESSION)
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, "claude-opus-5-5")
        self.assertEqual(result.input_tokens, 30)
        self.assertEqual(result.output_tokens, 300)
        self.assertEqual(result.total_tokens, 330)
        self.assertEqual(result.cached_input_tokens, 5000)
        self.assertEqual(result.cache_write_input_tokens, 1500)
        self.assertEqual(result.response_count, 2)
        self.assertNotIn("SYNTHETIC_WIRE_INGEST_SECRET", repr(result))

    def test_missing_cache_fields_stay_none_and_zero_is_preserved(self) -> None:
        minimal_id = self._identity(
            started_at="2026-12-01T00:55:00+00:00",
            finished_at="2026-12-01T01:10:00+00:00",
        )
        # Missing cache_read / cache_creation in all groups -> None (never 0).
        _write_jsonl(self.path, claude_fixtures._minimal_valid())
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            missing_all = harness_usage._claude_worker_ledger(
                minimal_id, self.root)
        self.assertTrue(missing_all.available)
        self.assertEqual(missing_all.input_tokens, 40)
        self.assertEqual(missing_all.output_tokens, 60)
        self.assertEqual(missing_all.total_tokens, 100)
        self.assertIsNone(missing_all.cached_input_tokens)
        self.assertIsNone(missing_all.cache_write_input_tokens)
        rec = missing_all.to_record(harness="claude")
        self.assertIsNone(rec.cache_tokens)
        snap = model_prices.default_price_snapshot("claude-opus-5-5")
        assert snap is not None
        self.assertIsNone(usage.estimate_cost_microunits(rec, snap))

        # Present in group 1, absent in group 2 -> cached stays None.
        partial = claude_fixtures._minimal_valid()
        partial[2]["message"]["usage"]["cache_read_input_tokens"] = 100
        partial[2]["message"]["usage"]["cache_creation_input_tokens"] = 50
        _write_jsonl(self.path, partial)
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            missing_one = harness_usage._claude_worker_ledger(
                minimal_id, self.root)
        self.assertTrue(missing_one.available)
        self.assertIsNone(missing_one.cached_input_tokens)
        self.assertIsNone(missing_one.cache_write_input_tokens)

        # Explicit integer zeros are preserved as 0 (not None).
        zeros = claude_fixtures._minimal_valid()
        for idx in (2, 3):
            zeros[idx]["message"]["usage"] = {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            }
        _write_jsonl(self.path, zeros)
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.root,
        ):
            zero_res = harness_usage._claude_worker_ledger(
                minimal_id, self.root)
        self.assertTrue(zero_res.available)
        self.assertEqual(zero_res.input_tokens, 0)
        self.assertEqual(zero_res.output_tokens, 0)
        self.assertEqual(zero_res.total_tokens, 0)
        self.assertEqual(zero_res.cached_input_tokens, 0)
        self.assertEqual(zero_res.cache_write_input_tokens, 0)

    def test_overflow_and_invalid_values_fail_closed(self) -> None:
        max_int = harness_usage._CLAUDE_MAX_INT
        bad_cases = [
            # Sum of input + output overflows 2**63 - 1 across two groups.
            (
                {"input_tokens": max_int, "output_tokens": 0},
                {"input_tokens": 0, "output_tokens": 1},
            ),
            # Sum of cache_read_input_tokens overflows 2**63 - 1.
            (
                {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": max_int},
                {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 1},
            ),
            # Sum of cache_creation_input_tokens overflows 2**63 - 1.
            (
                {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": max_int},
                {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 1},
            ),
            # Boolean or negative rejected.
            (
                {"input_tokens": True, "output_tokens": 1},
                {"input_tokens": 1, "output_tokens": 1},
            ),
            (
                {"input_tokens": -1, "output_tokens": 1},
                {"input_tokens": 1, "output_tokens": 1},
            ),
        ]
        for u1, u2 in bad_cases:
            with self.subTest(u1=u1, u2=u2):
                entries = claude_fixtures._minimal_valid()
                entries[2]["message"]["usage"] = u1
                entries[3]["message"]["usage"] = u2
                _write_jsonl(self.path, entries)
                with mock.patch.object(
                    harness_usage, "default_claude_sessions_root",
                    return_value=self.root,
                ):
                    result = harness_usage._claude_worker_ledger(
                        self._identity(), self.root)
                self.assertFalse(result.available)
                self.assertEqual(result.reason, "ledger_unattributed")
                self.assertIsNone(result.input_tokens)
                self.assertIsNone(result.total_tokens)

    def test_discover_claude_rollout_unique_missing_ambiguous_and_safety(self) -> None:
        # Missing file -> FileNotFoundError.
        with self.assertRaises(FileNotFoundError):
            harness_usage._discover_claude_rollout(self.root, SESSION)

        # Illegal directory name and subagents subdirectory are ignored.
        bad_dir = self.root / "bad dir!"
        bad_dir.mkdir()
        os.chmod(bad_dir, 0o700)
        _write_jsonl(bad_dir / f"{SESSION}.jsonl", claude_fixtures._minimal_valid())
        subagents = self.project_dir / "subagents"
        subagents.mkdir()
        os.chmod(subagents, 0o700)
        _write_jsonl(subagents / f"{SESSION}.jsonl", claude_fixtures._minimal_valid())
        with self.assertRaises(FileNotFoundError):
            harness_usage._discover_claude_rollout(self.root, SESSION)

        # Unique match under valid project-key directory.
        _write_jsonl(self.path, claude_fixtures._minimal_valid())
        found = harness_usage._discover_claude_rollout(self.root, SESSION)
        self.assertEqual(found, self.path)

        # Duplicate UUID in a second project-key directory -> ambiguous_session.
        other_proj = self.root / "-Users-synthetic-workspace-other"
        other_proj.mkdir()
        os.chmod(other_proj, 0o700)
        dup_path = other_proj / f"{SESSION}.jsonl"
        _write_jsonl(dup_path, claude_fixtures._minimal_valid())
        with self.assertRaises(ValidationError) as ctx:
            harness_usage._discover_claude_rollout(self.root, SESSION)
        self.assertEqual(str(ctx.exception), "ambiguous_session")
        dup_path.unlink()

        # Scan cap exceeded -> ledger_refused.
        with self.assertRaises(ValidationError) as ctx:
            harness_usage._discover_claude_rollout(
                self.root, SESSION, max_entries=1)
        self.assertEqual(str(ctx.exception), "ledger_refused")

        # Symlinked project directory -> ledger_refused.
        sym_dir = self.root / "-Users-synthetic-symlink"
        sym_dir.symlink_to(other_proj)
        with self.assertRaises(ValidationError) as ctx:
            harness_usage._discover_claude_rollout(self.root, SESSION)
        self.assertEqual(str(ctx.exception), "ledger_refused")
        sym_dir.unlink()

        # Group-writable project directory -> ledger_refused.
        os.chmod(other_proj, 0o770)
        with self.assertRaises(ValidationError) as ctx:
            harness_usage._discover_claude_rollout(self.root, SESSION)
        self.assertEqual(str(ctx.exception), "ledger_refused")
        os.chmod(other_proj, 0o700)

        # Symlinked target rollout file -> ledger_refused.
        outside = Path(self.tmp.name).resolve() / "outside.jsonl"
        _write_jsonl(outside, claude_fixtures._minimal_valid())
        self.path.unlink()
        self.path.symlink_to(outside)
        with self.assertRaises(ValidationError) as ctx:
            harness_usage._discover_claude_rollout(self.root, SESSION)
        self.assertEqual(str(ctx.exception), "ledger_refused")


class ClaudeWorkerCollectorTests(unittest.TestCase):
    """End-to-end offline collector, binding, isolation, budget, and query tests."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-claude-p2-coll-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.claude_root = self.root / "claude_projects"
        self.project_dir = self.claude_root / PROJECT
        self.project_dir.mkdir(parents=True)
        os.chmod(self.claude_root, 0o700)
        os.chmod(self.project_dir, 0o700)
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)

        class _StepClock:
            def __init__(self, current: datetime) -> None:
                self.current = current

            def now(self) -> datetime:
                return self.current

            def advance(self, seconds: int) -> None:
                self.current = self.current + timedelta(seconds=seconds)

        self.clock = _StepClock(datetime(2026, 12, 21, 5, 0, 0, tzinfo=timezone.utc))
        self.project = domain.create_project(
            self.conn, "claude-proj", str(self.root), clock=self.clock)
        task = domain.create_task(
            self.conn, self.project.id, "claude usage", clock=self.clock)
        self.task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        self.attempt = domain.create_attempt(
            self.conn, self.task.id, expected_version=self.task.version,
            clock=self.clock)

    def _managed_terminal(
        self,
        *,
        agent_args: list[str],
        route_selection: dict[str, str] | None = None,
        include_argv: bool = True,
        native: str = SESSION,
        source: str = "herdr:claude",
        role: str = "developer",
        worktree_path: str | None = None,
    ):
        if worktree_path is not None:
            with storage.transaction(self.conn):
                self.conn.execute(
                    "UPDATE attempts SET worktree_path=? WHERE id=?",
                    (worktree_path, self.attempt.id),
                )
        state = {
            "team_id": "team-claude",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude"},
            "created_at": 1,
            "members": {
                "dev": {
                    "name": "dev", "role": role,
                    "responsibility": "usage", "kind": "claude",
                    "task": "claude usage", "ownership": [],
                    "read_only": True, "cwd": worktree_path or self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term", "agent_session": None,
                    "agent_args": list(agent_args), "phase": "start_requested",
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id),
            "claude-test", ttl_seconds=600, clock=self.clock)
        claim = dict(
            team_id="team-claude", member="dev", task_id=self.task.id,
            attempt_id=self.attempt.id, lease=lease, clock=self.clock)
        start_payload: dict[str, object] = {}
        if include_argv:
            argv = ["agent", "start", "dev", "--kind", "claude", "--pane", "pane"]
            if agent_args:
                argv.extend(["--", *agent_args])
            start_payload["argv"] = argv
        start = runtime_adapter.stage_claim(
            self.conn, stage="agent.start", payload=start_payload, **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(
            self.conn, start.id, lease=lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        if route_selection is not None:
            decision = {"selection": route_selection}
            events.append_event(
                self.conn, "route.decided", project_id=self.project.id,
                task_id=self.task.id, attempt_id=self.attempt.id,
                event_id="claude-route-" + self.attempt.id,
                payload_json=json.dumps({
                    "attempt_id": self.attempt.id,
                    "selection": route_selection,
                    "decision": decision,
                    "decision_digest": harness_usage._digest(decision),
                    "catalog_digest": "c" * 64,
                    "locality": "cloud",
                }), clock=self.clock)
        prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt",
            payload={"wait": False, "timeout_ms": 30000}, **claim)
        runtime_adapter.record_prompt_delivery(
            self.conn, prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(
            self.conn, prompt.id, lease=lease,
            evidence={**coords, "transport": "submitted", "agent_session": None},
            clock=self.clock)
        outcome = runtime_adapter.record_worker_native(
            self.conn, self.project.id, attempt_id=self.attempt.id,
            command_id=prompt.id,
            agent={
                **coords, "name": "dev", "agent": "claude",
                "agent_session": {
                    "agent": "claude", "kind": "id",
                    "value": native,
                    "source": source,
                },
            },
            outcome="verified", lease=lease, clock=self.clock)
        self.assertEqual(outcome, "verified")
        self.clock.advance(600)
        domain.transition_attempt(
            self.conn, self.attempt.id, "finish", clock=self.clock)
        return domain.get_attempt(self.conn, self.attempt.id)

    def test_collect_terminal_usage_exact_and_replay_idempotent(self) -> None:
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        rollout_path = self.project_dir / f"{SESSION}.jsonl"
        _write_jsonl(
            rollout_path,
            _align_entries(claude_fixtures._session_21353(), cwd=self.project.repo_path),
        )

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)
            replayed = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)

        self.assertEqual(final.event_id, replayed.event_id)
        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "exact")
        self.assertEqual(payload["reason_code"], "collected")
        self.assertEqual(payload["harness"], "claude")
        self.assertEqual(payload["native_session_id"], SESSION)
        self.assertIsNotNone(payload["binding_event_id"])
        self.assertIsNotNone(payload["usage_id"])

        # Verify usage.recorded exact fields.
        records = usage.list_usage(self.conn, self.project.id)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.harness, "claude")
        self.assertEqual(rec.provider, "anthropic")
        self.assertEqual(rec.model, "claude-opus-5-5")
        self.assertEqual(rec.precision, "exact")
        self.assertEqual(rec.source, usage.HARNESS_SESSION_LEDGER_SOURCE)
        self.assertEqual(rec.input_tokens, 8)
        self.assertEqual(rec.output_tokens, 675)
        self.assertEqual(rec.total_tokens, 683)
        self.assertEqual(rec.cache_tokens, 19509)
        self.assertEqual(rec.response_count, 3)
        self.assertIsNone(rec.cost_microunits)
        self.assertIsNone(rec.currency)
        self.assertIsNone(rec.price_version)

        # Verify strict budget consumption & conservative NULL cost refusal.
        used = usage.task_token_usage(self.conn, self.project.id, self.task.id)
        self.assertEqual(used.input_tokens, 8)
        self.assertEqual(used.output_tokens, 675)
        self.assertEqual(used.total_tokens, 683)
        self.assertIsNone(used.cost_microunits)
        self.assertEqual(
            escalation.evaluate_budget(
                escalation.BudgetLimits(max_input_tokens=10, max_output_tokens=700),
                used,
            ).aggregate,
            "within",
        )
        self.assertEqual(
            escalation.evaluate_budget(
                escalation.BudgetLimits(max_output_tokens=500), used
            ).aggregate,
            "exceeded",
        )
        self.assertEqual(
            escalation.evaluate_budget(
                escalation.BudgetLimits(max_cost_microunits=1_000_000), used
            ).aggregate,
            "unknown",
        )

    def test_collect_terminal_usage_interactive_dag_session_exact(self) -> None:
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        rollout_path = self.project_dir / f"{SESSION}.jsonl"
        _write_jsonl(
            rollout_path,
            _align_entries(
                claude_fixtures._session_21353_interactive(),
                cwd=self.project.repo_path,
                base_time=datetime(2026, 12, 21, 5, 1, 0, tzinfo=timezone.utc),
            ),
        )

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)

        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "exact")
        self.assertEqual(payload["reason_code"], "collected")
        self.assertEqual(payload["harness"], "claude")
        records = usage.list_usage(self.conn, self.project.id)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.precision, "exact")
        self.assertEqual(rec.input_tokens, 30)
        self.assertEqual(rec.output_tokens, 300)
        self.assertEqual(rec.total_tokens, 330)
        self.assertEqual(rec.cache_tokens, 5000)
        self.assertEqual(rec.response_count, 2)

    def test_worktree_backed_and_empty_args_claude_worker_collects(self) -> None:
        wt = str(self.root / "worktrees" / "dev-1")
        attempt = self._managed_terminal(agent_args=[], worktree_path=wt)
        _write_jsonl(
            self.project_dir / f"{SESSION}.jsonl",
            _align_entries(claude_fixtures._session_21353(), cwd=wt),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root, clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "exact")
        self.assertEqual(payload["reason_code"], "collected")

    def test_launch_args_and_model_mismatch_and_forbidden_flags_rejected(self) -> None:
        attempt = self._managed_terminal(
            agent_args=["--model=claude-opus-5-5"], include_argv=False)

        # Model mismatch between expected --model and rollout model -> ambiguous_session.
        mismatched = claude_fixtures._minimal_valid()  # model = claude-3-7-sonnet
        _write_jsonl(self.project_dir / f"{SESSION}.jsonl", mismatched)
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            identity = harness_usage._identity(
                self.conn, self.project.id, attempt, clock=self.clock)
            self.assertIsNone(identity.reason)
            ledger = harness_usage._claude_worker_ledger(identity, self.root)
            self.assertFalse(ledger.available)
            self.assertEqual(ledger.reason, "ambiguous_session")

        # Forbidden, unknown, duplicate, or invalid launch args fail closed.
        bad_args = [
            ["--resume", SESSION],
            ["-r", SESSION],
            ["--continue"],
            ["-c"],
            ["--session-id", SESSION],
            ["--fork-session"],
            ["--print"],
            ["-p", "hi"],
            ["--model", "claude-opus-5-5", "--resume", SESSION],
            ["--model", "claude-opus-5-5", "--model", "claude-sonnet-5-5"],
            ["--model=claude-opus-5-5", "--model=claude-sonnet-5-5"],
            ["--model", "gpt-6.3-astra"],
            ["--model"],
            ["--model="],
            ["--unknown-flag"],
        ]
        for args in bad_args:
            with self.subTest(args=args):
                with storage.transaction(self.conn):
                    self.conn.execute(
                        "UPDATE members SET agent_args_json=? WHERE name='dev'",
                        (json.dumps(args),))
                with self.assertRaises(ValueError):
                    harness_usage._worker_binding(
                        self.conn, self.project.id, attempt)
                self.assertEqual(
                    harness_usage._identity(
                        self.conn, self.project.id, attempt,
                        clock=self.clock).reason,
                    "ambiguous_session")

    def test_routed_claude_rejects_mismatched_args(self) -> None:
        routed = {
            "harness": "claude",
            "provider": "anthropic",
            "model": "claude-opus-5-5",
        }
        attempt = self._managed_terminal(
            agent_args=["--model", "claude-opus-5-5"],
            route_selection=routed, include_argv=False)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertIsNone(identity.reason)
        self.assertEqual(identity.selection, routed)
        self.assertEqual(identity.locality, "cloud")

        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET agent_args_json=? WHERE name='dev'",
                (json.dumps(["--model", "claude-sonnet-5-5"]),))
        with self.assertRaises(ValueError):
            harness_usage._worker_binding(self.conn, self.project.id, attempt)
        self.assertEqual(
            harness_usage._identity(
                self.conn, self.project.id, attempt, clock=self.clock).reason,
            "ambiguous_session")

    def test_shared_native_across_attempts_is_rejected(self) -> None:
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        # Another task/attempt already bound the same native UUID.
        task2 = domain.create_task(
            self.conn, self.project.id, "other task", clock=self.clock)
        task2 = domain.apply_task_event(
            self.conn, task2.id, "dependencies_satisfied",
            expected_version=task2.version, clock=self.clock)
        attempt2 = domain.create_attempt(
            self.conn, task2.id, expected_version=task2.version,
            clock=self.clock)
        harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=attempt2.id,
            native_session_id=SESSION, ledger_path="/fixture/other.jsonl",
            ledger_digest="b" * 64, harness="claude", clock=self.clock)
        self.assertEqual(
            harness_usage._identity(
                self.conn, self.project.id, attempt, clock=self.clock).reason,
            "ambiguous_session")

    def test_ceo_role_excluded_as_reader_unavailable(self) -> None:
        state = {
            "team_id": "team-claude-ceo",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude"},
            "created_at": 1,
            "members": {
                "ceo": {
                    "name": "ceo", "role": "developer",
                    "responsibility": "lead", "kind": "claude",
                    "task": "claude usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term", "agent_session": None,
                    "agent_args": [], "phase": "start_requested",
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        with storage.transaction(self.conn):
            self.conn.execute("UPDATE members SET role='ceo' WHERE name='ceo'")
        domain.transition_attempt(
            self.conn, self.attempt.id, "activated", clock=self.clock)
        domain.transition_attempt(
            self.conn, self.attempt.id, "finish", clock=self.clock)
        attempt = domain.get_attempt(self.conn, self.attempt.id)
        identity = harness_usage._identity(
            self.conn, self.project.id, attempt, clock=self.clock)
        self.assertEqual(identity.reason, "reader_unavailable")
        self.assertFalse(identity.applicable)

    def test_claude_production_gate_is_exact_pinned_versions(self) -> None:
        self.assertEqual(
            providers.CLAUDE_COMPATIBLE_VERSIONS,
            frozenset({"2.1.348 (Claude Code)", "2.1.353 (Claude Code)"}),
        )

    def test_query_project_roster_claude_provider_fallback(self) -> None:
        state = {
            "team_id": "team-claude-q",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude"},
            "created_at": 1,
            "members": {
                "dev_plain": {
                    "name": "dev_plain", "role": "developer",
                    "responsibility": "code", "kind": "claude",
                    "task": "claude usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane-1",
                    "terminal_id": "term-1", "agent_session": None,
                    "agent_args": ["--model", "claude-opus-5-5"],
                    "phase": "start_requested", "live_state": None,
                    "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        svc = query.QueryService(self.db)
        page = svc.project_roster(self.project.id)
        self.assertEqual(len(page["items"]), 1)
        member = page["items"][0]
        self.assertEqual(member["kind"], "claude")
        self.assertEqual(member["configured_model"], "claude-opus-5-5")
        self.assertEqual(member["provider"], "anthropic")

        # Empty args still falls back to "anthropic" for claude.
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET agent_args_json='[]' WHERE name='dev_plain'")
        member_empty = svc.project_roster(self.project.id)["items"][0]
        self.assertIsNone(member_empty["configured_model"])
        self.assertEqual(member_empty["provider"], "anthropic")

        # Non-anthropic prefixed model does not force "anthropic".
        with storage.transaction(self.conn):
            self.conn.execute(
                "UPDATE members SET agent_args_json=? WHERE name='dev_plain'",
                (json.dumps(["--model", "bedrock/claude-opus-5-5"]),))
        member_other = svc.project_roster(self.project.id)["items"][0]
        self.assertIsNone(member_other["provider"])

    def test_unverified_claude_worker_collects_unavailable_identity_missing(self) -> None:
        # Unverified Claude worker (member.native_window opened and expired,
        # never verified) -> unavailable / identity_missing, never fake exact.
        _write_jsonl(
            self.project_dir / f"{SESSION}.jsonl",
            claude_fixtures._session_21353(),
        )
        state = {
            "team_id": "team-claude",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude"},
            "created_at": 1,
            "members": {
                "dev": {
                    "name": "dev", "role": "developer",
                    "responsibility": "usage", "kind": "claude",
                    "task": "claude usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term", "agent_session": None,
                    "agent_args": ["--model", "claude-opus-5-5"],
                    "phase": "start_requested",
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id),
            "claude-unverified", ttl_seconds=600, clock=self.clock)
        claim = dict(
            team_id="team-claude", member="dev",
            task_id=self.task.id, attempt_id=self.attempt.id,
            lease=lease, clock=self.clock)
        start = runtime_adapter.stage_claim(
            self.conn, stage="agent.start",
            payload={"argv": ["agent", "start", "dev", "--kind", "claude",
                              "--pane", "pane", "--", "--model",
                              "claude-opus-5-5"]},
            **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(
            self.conn, start.id, lease=lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt",
            payload={"wait": False, "timeout_ms": 30000}, **claim)
        runtime_adapter.record_prompt_delivery(
            self.conn, prompt.id, "submitted", clock=self.clock)
        runtime_adapter.stage_confirm(
            self.conn, prompt.id, lease=lease,
            evidence={**coords, "transport": "submitted", "agent_session": None},
            clock=self.clock)
        # Advance past native window expiry without recording member.native_verified.
        self.clock.advance(600)
        domain.transition_attempt(
            self.conn, self.attempt.id, "finish", clock=self.clock)
        unverified_attempt = domain.get_attempt(self.conn, self.attempt.id)

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, unverified_attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)

        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["reason_code"], "identity_missing")
        self.assertIsNone(payload["usage_id"])
        self.assertIsNone(payload["binding_event_id"])
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

    def test_missing_native_window_claude_worker_collects_unavailable_ambiguous(self) -> None:
        # Missing member.native_window (a member.native_verified event exists
        # without a prior member.native_window) -> fails closed as
        # unavailable / ambiguous_session (never fake exact).
        _write_jsonl(
            self.project_dir / f"{SESSION}.jsonl",
            claude_fixtures._session_21353(),
        )
        state = {
            "team_id": "team-claude",
            "project_root": self.project.repo_path,
            "herdr_session": {"id": "herdr-claude"},
            "created_at": 1,
            "members": {
                "dev": {
                    "name": "dev", "role": "developer",
                    "responsibility": "usage", "kind": "claude",
                    "task": "claude usage", "ownership": [],
                    "read_only": True, "cwd": self.project.repo_path,
                    "from_pane_id": "from", "pane_id": "pane",
                    "terminal_id": "term",
                    "agent_session": {
                        "agent": "claude", "kind": "id",
                        "value": SESSION, "source": "herdr:claude",
                    },
                    "agent_args": ["--model", "claude-opus-5-5"],
                    "phase": "start_requested",
                    "live_state": None, "task_id": self.attempt.task_id,
                    "attempt_id": self.attempt.id, "session_id": None,
                },
            },
        }
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        lease = leader.acquire_or_renew(
            self.conn, leader.project_scope(self.project.id),
            "claude-missing-window", ttl_seconds=600, clock=self.clock)
        claim = dict(
            team_id="team-claude", member="dev",
            task_id=self.task.id, attempt_id=self.attempt.id,
            lease=lease, clock=self.clock)
        start = runtime_adapter.stage_claim(
            self.conn, stage="agent.start",
            payload={"argv": ["agent", "start", "dev", "--kind", "claude",
                              "--pane", "pane", "--", "--model",
                              "claude-opus-5-5"]},
            **claim)
        coords = {"pane_id": "pane", "terminal_id": "term"}
        runtime_adapter.stage_confirm(
            self.conn, start.id, lease=lease, evidence=coords, clock=self.clock)
        state["members"]["dev"]["phase"] = "agent_started"
        runtime_adapter.sync_state(self.conn, state, clock=self.clock)
        runtime_adapter.prepare_attempt_brief(self.conn, "dev", clock=self.clock)
        prompt = runtime_adapter.stage_claim(
            self.conn, stage="agent.prompt",
            payload={"wait": False, "timeout_ms": 30000}, **claim)
        # Deliberately omit record_prompt_delivery (no member.native_window),
        # and append an unwindowed member.native_verified event.
        events.append_event(
            self.conn, "member.native_verified",
            project_id=self.project.id, task_id=self.task.id,
            attempt_id=self.attempt.id,
            event_id="evt-wnr-missing-window-" + self.attempt.id,
            payload_json=json.dumps({
                "attempt_id": self.attempt.id,
                "command_id": prompt.id,
                "harness": "claude",
                "native_session_id": SESSION,
                "source": "herdr:claude",
            }),
            clock=self.clock,
        )
        self.clock.advance(600)
        domain.transition_attempt(
            self.conn, self.attempt.id, "finish", clock=self.clock)
        attempt = domain.get_attempt(self.conn, self.attempt.id)

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            missing_win_final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)

        mw_payload = json.loads(missing_win_final.payload_json)
        self.assertEqual(mw_payload["status"], "unavailable")
        self.assertEqual(mw_payload["reason_code"], "ambiguous_session")
        self.assertIsNone(mw_payload["usage_id"])
        self.assertIsNone(mw_payload["binding_event_id"])
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

    def test_ledger_missing_then_reconcile_terminal_usage_appends_exact(self) -> None:
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        rollout_path = self.project_dir / f"{SESSION}.jsonl"
        self.assertFalse(rollout_path.exists())

        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            finalized = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)

        fin_payload = json.loads(finalized.payload_json)
        self.assertEqual(fin_payload["status"], "unavailable")
        self.assertEqual(fin_payload["reason_code"], "ledger_missing")
        self.assertIsNone(fin_payload["usage_id"])
        self.assertIsNone(fin_payload["binding_event_id"])
        self.assertEqual(usage.list_usage(self.conn, self.project.id), ())

        finalized_row_before = self.conn.execute(
            "SELECT seq, event_id, project_id, task_id, attempt_id, payload_json, occurred_at"
            " FROM events WHERE kind='usage.collection_finalized' AND attempt_id=?",
            (attempt.id,),
        ).fetchall()
        self.assertEqual(len(finalized_row_before), 1)

        # Ledger arrives later -> reconcile_terminal_usage appends reconciled marker
        # without mutating the original finalized row.
        _write_jsonl(
            rollout_path,
            _align_entries(claude_fixtures._session_21353(), cwd=self.project.repo_path),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            reconciled = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="claude ledger arrived late",
                clock=self.clock)
            replayed = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="claude ledger arrived late",
                clock=self.clock)

        self.assertEqual(reconciled["status"], "reconciled")
        self.assertFalse(reconciled["replayed"])
        self.assertIsNone(reconciled["reason_code"])
        self.assertEqual(reconciled["harness"], "claude")
        self.assertEqual(reconciled["native_session_id"], SESSION)
        self.assertEqual(reconciled["input_tokens"], 8)
        self.assertEqual(reconciled["output_tokens"], 675)
        self.assertEqual(reconciled["total_tokens"], 683)
        self.assertEqual(reconciled["supersedes_event_id"], finalized.event_id)

        self.assertTrue(replayed["replayed"])
        self.assertEqual(replayed["event_id"], reconciled["event_id"])

        # Original finalized event is byte-identical.
        finalized_row_after = self.conn.execute(
            "SELECT seq, event_id, project_id, task_id, attempt_id, payload_json, occurred_at"
            " FROM events WHERE kind='usage.collection_finalized' AND attempt_id=?",
            (attempt.id,),
        ).fetchall()
        self.assertEqual(finalized_row_after, finalized_row_before)

        # Reconciled marker is appended with exact status and audit fields.
        rec_markers = self.conn.execute(
            "SELECT event_id, payload_json FROM events"
            " WHERE kind='usage.collection_reconciled' AND attempt_id=?",
            (attempt.id,),
        ).fetchall()
        self.assertEqual(len(rec_markers), 1)
        rec_marker_payload = json.loads(rec_markers[0][1])
        self.assertEqual(rec_marker_payload["status"], "exact")
        self.assertEqual(
            rec_marker_payload["supersedes_event_id"], finalized.event_id)
        self.assertEqual(rec_marker_payload["actor"], "operator")
        self.assertEqual(
            rec_marker_payload["reason"], "claude ledger arrived late")
        self.assertEqual(rec_marker_payload["usage_id"], reconciled["usage_id"])

        # usage.recorded now contains the exact Claude record.
        records = usage.list_usage(self.conn, self.project.id)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.usage_id, reconciled["usage_id"])
        self.assertEqual(rec.harness, "claude")
        self.assertEqual(rec.provider, "anthropic")
        self.assertEqual(rec.model, "claude-opus-5-5")
        self.assertEqual(rec.precision, "exact")
        self.assertEqual(rec.input_tokens, 8)
        self.assertEqual(rec.output_tokens, 675)
        self.assertEqual(rec.total_tokens, 683)
        self.assertEqual(rec.cache_tokens, 19509)
        self.assertEqual(rec.response_count, 3)
        self.assertIsNone(rec.cost_microunits)

        # M1: Reconcile session binding must persist logical reference, never raw path.
        binding_event = events.get_event(self.conn, reconciled["binding_event_id"])
        binding_payload = json.loads(binding_event.payload_json)
        self.assertEqual(
            binding_payload["ledger_ref"]["path"], f"claude-session://{SESSION}")
        self.assertNotIn(str(self.root), binding_event.payload_json)
        self.assertNotIn(str(rollout_path), binding_event.payload_json)

    def test_m1_initial_binding_uses_logical_ref_and_legacy_replay_is_idempotent(self) -> None:
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        rollout_path = self.project_dir / f"{SESSION}.jsonl"
        _write_jsonl(
            rollout_path,
            _align_entries(claude_fixtures._session_21353(), cwd=self.project.repo_path),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)
        fin_payload = json.loads(final.payload_json)
        self.assertEqual(fin_payload["status"], "exact")
        binding_event = events.get_event(self.conn, fin_payload["binding_event_id"])
        binding_payload = json.loads(binding_event.payload_json)
        self.assertEqual(
            binding_payload["ledger_ref"]["path"], f"claude-session://{SESSION}")
        self.assertNotIn(str(self.root), binding_event.payload_json)

        # Legacy append-only binding with raw absolute path replays cleanly under
        # the new logical reference without mutating the stored event.
        task2 = domain.create_task(
            self.conn, self.project.id, "legacy binding task", clock=self.clock)
        task2 = domain.apply_task_event(
            self.conn, task2.id, "dependencies_satisfied",
            expected_version=task2.version, clock=self.clock)
        attempt2 = domain.create_attempt(
            self.conn, task2.id, expected_version=task2.version, clock=self.clock)
        legacy_path = f"/Users/alice/.claude/projects/{PROJECT}/{OTHER_SESSION}.jsonl"
        digest = "d" * 64
        legacy_evt = harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=attempt2.id,
            native_session_id=OTHER_SESSION, ledger_path=legacy_path,
            ledger_digest=digest, harness="claude", clock=self.clock)
        replayed = harness_usage.emit_session_binding(
            self.conn, self.project.id, attempt_id=attempt2.id,
            native_session_id=OTHER_SESSION,
            ledger_path=f"claude-session://{OTHER_SESSION}",
            ledger_digest=digest, harness="claude", clock=self.clock)
        self.assertEqual(replayed.event_id, legacy_evt.event_id)
        # Underlying append-only row is untouched.
        raw_stored = self.conn.execute(
            "SELECT payload_json FROM events WHERE event_id=?",
            (legacy_evt.event_id,),
        ).fetchone()[0]
        self.assertEqual(json.loads(raw_stored)["ledger_ref"]["path"], legacy_path)

        # Conflicting replay with a different raw path still raises ConflictError.
        with self.assertRaises(ConflictError):
            harness_usage.emit_session_binding(
                self.conn, self.project.id, attempt_id=attempt2.id,
                native_session_id=OTHER_SESSION,
                ledger_path="/Users/bob/.claude/projects/other/file.jsonl",
                ledger_digest=digest, harness="claude", clock=self.clock)

    def test_m2_cwd_and_attempt_window_cross_checks_initial_and_reconcile(self) -> None:
        # 1. Cross-project cwd fails closed to ambiguous_session on initial collection.
        attempt = self._managed_terminal(agent_args=["--model", "claude-opus-5-5"])
        rollout_path = self.project_dir / f"{SESSION}.jsonl"
        _write_jsonl(
            rollout_path,
            _align_entries(claude_fixtures._session_21353(), cwd="/other/unrelated/project"),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            final = harness_usage.collect_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused", clock=self.clock)
        payload = json.loads(final.payload_json)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["reason_code"], "ambiguous_session")

        # 2. Reconcile enforces the same M2 policy: out-of-window timestamps fail closed.
        # Earlier than started_at - 60s.
        _write_jsonl(
            rollout_path,
            _align_entries(
                claude_fixtures._session_21353(),
                cwd=self.project.repo_path,
                base_time=datetime(2026, 12, 21, 4, 50, 0, tzinfo=timezone.utc),
            ),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            early = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="test early window", clock=self.clock)
        self.assertEqual(early["status"], "unavailable")
        self.assertEqual(early["reason_code"], "ambiguous_session")

        # Later than finished_at + 60s (future response).
        _write_jsonl(
            rollout_path,
            _align_entries(
                claude_fixtures._session_21353(),
                cwd=self.project.repo_path,
                base_time=datetime(2026, 12, 21, 5, 20, 0, tzinfo=timezone.utc),
            ),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            late = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="test late window", clock=self.clock)
        self.assertEqual(late["status"], "unavailable")
        self.assertEqual(late["reason_code"], "ambiguous_session")

        # Missing cwd on an assistant row fails closed.
        missing_cwd = _align_entries(
            claude_fixtures._session_21353(), cwd=self.project.repo_path)
        for row in missing_cwd:
            if row.get("type") == "assistant":
                row.pop("cwd", None)
                break
        _write_jsonl(rollout_path, missing_cwd)
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            no_cwd = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="test missing cwd", clock=self.clock)
        self.assertEqual(no_cwd["status"], "unavailable")
        self.assertEqual(no_cwd["reason_code"], "ambiguous_session")

        # Subdirectory within project_root and within Attempt window succeeds on reconcile.
        subdir = str(Path(self.project.repo_path) / "subdir")
        _write_jsonl(
            rollout_path,
            _align_entries(
                claude_fixtures._session_21353(),
                cwd=subdir,
                base_time=datetime(2026, 12, 21, 5, 2, 0, tzinfo=timezone.utc),
            ),
        )
        with mock.patch.object(
            harness_usage, "default_claude_sessions_root",
            return_value=self.claude_root,
        ):
            ok = harness_usage.reconcile_terminal_usage(
                self.conn, self.project.id, attempt.id,
                sessions_root=self.root / "codex-unused",
                actor="operator", reason="valid subdir and window", clock=self.clock)
        self.assertEqual(ok["status"], "reconciled")
        self.assertEqual(ok["total_tokens"], 683)


if __name__ == "__main__":
    unittest.main()
