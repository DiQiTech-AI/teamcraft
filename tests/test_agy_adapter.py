from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from teamcraft import (
    agy_usage, ceo_initialization, ceo_protocol, harness_usage, model_prices,
    providers, router, scheduler,
)
from teamcraft.errors import ValidationError


SCRIPT = (Path(__file__).resolve().parents[1]
          / ".agents/skills/teamcraft/scripts/teamctl.py")


def load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_agy_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TEAMCTL = load_teamctl()


class Clock:
    def now(self):
        return datetime(2026, 12, 19, tzinfo=timezone.utc)


class AgyAdapterTests(unittest.TestCase):
    def test_provider_probe_reports_healthy_for_pinned_version_with_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / ".agents/skills/teamcraft-ceo/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("skill", encoding="utf-8")
            (root / "AGENTS.md").write_text("rules", encoding="utf-8")
            calls = []

            def runner(argv, cwd, timeout):
                calls.append((tuple(argv), cwd, timeout))
                return 0, "1.6.0\n"

            result = providers.probe_harness(
                "agy", root, runner=runner, clock=Clock())
        self.assertEqual(calls[0][0], ("agy", "--version"))
        self.assertEqual(result.version, "1.6.0")
        self.assertEqual(result.health, "healthy")
        self.assertEqual(result.reason_code, "ok")
        self.assertEqual(
            result.effective_health(now=Clock().now()),
            {"status": "healthy", "healthy": True, "reason_code": "ok"})
        self.assertEqual(result.discovery["skill_rules"], "supported")
        self.assertEqual(result.discovery["project_rules"], "supported")
        self.assertEqual(result.discovery["binary"], "supported")
        self.assertEqual(result.discovery["skill"], "supported")
        self.assertEqual(result.discovery["rules"], "supported")
        self.assertEqual(result.discovery["integration"], "unknown")
        self.assertEqual(result.discovery["herdr_kind"], "unknown")
        self.assertEqual(result.capabilities["cli_preflight"], "supported")
        self.assertEqual(result.capabilities["interactive_ready"], "unknown")
        self.assertEqual(result.capabilities["lifecycle"], "unknown")
        self.assertEqual(result.capabilities["native_session"], "unknown")
        self.assertEqual(result.capabilities["usage_projection"], "supported")
        self.assertEqual(result.capabilities["event_stream"], "unknown")
        self.assertEqual(result.capabilities["prompt_ack"], "unknown")
        self.assertEqual(providers.AGY_COMPATIBLE_VERSIONS, frozenset({"1.6.0"}))
        self.assertTrue(providers.AGY_CONTRACT_REQUIRES_SKILL)
        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)

    def test_provider_probe_keeps_unknown_version_unsupported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / ".agents/skills/teamcraft-ceo/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("skill", encoding="utf-8")
            (root / "AGENTS.md").write_text("rules", encoding="utf-8")
            for raw in ("1.6.1\n", "2.0.0\n", "agy 1.6.0\n"):
                with self.subTest(version=raw.strip()):
                    result = providers.probe_harness(
                        "agy", root,
                        runner=lambda *args, out=raw: (0, out),
                        clock=Clock())
                    self.assertEqual(result.version, raw.strip())
                    self.assertEqual(result.health, "unsupported")
                    self.assertEqual(
                        result.reason_code, "adapter_pending_version_seen")
                    self.assertFalse(
                        result.effective_health(now=Clock().now())["healthy"])
                    self.assertEqual(result.discovery["binary"], "supported")
                    self.assertEqual(result.discovery["skill"], "supported")
                    self.assertEqual(
                        result.capabilities["cli_preflight"], "supported")
                    self.assertEqual(
                        result.capabilities["interactive_ready"], "unknown")
                    self.assertEqual(
                        result.capabilities["lifecycle"], "unknown")
                    self.assertEqual(
                        result.capabilities["native_session"], "unknown")
                    self.assertEqual(
                        result.capabilities["usage_projection"], "supported")
                    self.assertEqual(
                        result.capabilities["event_stream"], "unknown")
                    self.assertEqual(
                        result.capabilities["prompt_ack"], "unknown")

    def test_default_probe_resolves_agy_with_which_before_sanitized_run(self):
        calls = []

        def runner(argv, cwd, timeout):
            calls.append((tuple(argv), cwd, timeout))
            return 0, "1.6.0\n"

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(providers.shutil, "which", return_value="/safe/bin/agy"), \
                mock.patch.object(providers, "_default_process_runner", side_effect=runner):
            result = providers.probe_harness("agy", tmp, clock=Clock())
        self.assertEqual(calls[0][0], ("/safe/bin/agy", "--version"))
        self.assertEqual(result.version, "1.6.0")
        self.assertEqual(result.discovery["binary"], "supported")
        self.assertEqual(result.health, "unsupported")
        self.assertEqual(result.reason_code, "adapter_pending_version_seen")

    def test_pinned_version_still_requires_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = providers.probe_harness(
                "agy", root, runner=lambda *args: (0, "1.6.0\n"),
                clock=Clock())
        self.assertEqual(result.version, "1.6.0")
        self.assertEqual(result.health, "unsupported")
        self.assertEqual(result.reason_code, "adapter_pending_version_seen")
        self.assertFalse(result.effective_health(now=Clock().now())["healthy"])
        self.assertEqual(result.discovery["binary"], "supported")
        self.assertEqual(result.discovery["skill"], "unsupported")
        self.assertEqual(result.discovery["skill_rules"], "unsupported")
        self.assertEqual(result.capabilities["usage_projection"], "supported")

    def test_provider_probe_usage_projection_tracks_production_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / ".agents/skills/teamcraft-ceo/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("skill", encoding="utf-8")
            with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
                closed = providers.probe_harness(
                    "agy", root, runner=lambda *args: (0, "1.6.0\n"),
                    clock=Clock())
        self.assertEqual(closed.health, "healthy")
        self.assertEqual(closed.reason_code, "ok")
        self.assertEqual(closed.capabilities["usage_projection"], "unsupported")
        self.assertEqual(closed.capabilities["event_stream"], "unknown")
        self.assertEqual(closed.capabilities["prompt_ack"], "unknown")
        self.assertEqual(closed.capabilities["interactive_ready"], "unknown")
        self.assertEqual(closed.capabilities["lifecycle"], "unknown")
        self.assertEqual(closed.capabilities["native_session"], "unknown")
        self.assertEqual(closed.discovery["herdr_kind"], "unknown")
        self.assertEqual(closed.discovery["integration"], "unknown")

    def test_protocol_and_runtime_skill_use_canonical_agents_tree(self):
        self.assertEqual(
            ceo_protocol.SKILL_ROOTS["agy"],
            (".agents", "skills", "teamcraft-ceo"))
        self.assertEqual(
            ceo_initialization._RUNTIME_SKILL_DIRS["agy"],
            (".agents", "skills", "teamcraft"))
        self.assertIn("agy", ceo_initialization.SUPPORTED_CEO_HARNESSES)

    def test_cloud_registration_has_native_identity_but_no_usage_or_price(self):
        self.assertIn("agy", model_prices.CLOUD_HARNESSES)
        self.assertIn("agy", harness_usage.SUPPORTED_HARNESSES)
        self.assertIn("agy", harness_usage._WORKER_POLICIES)
        self.assertEqual(
            harness_usage._WORKER_POLICIES["agy"].sources,
            ("herdr:antigravity_cli",))
        self.assertTrue(harness_usage.valid_native(
            "agy", "41367d5e-ca33-4ff8-9a3f-acb1110748db"))
        self.assertTrue(harness_usage.valid_native("agy", "safe.opaque_id-1"))
        self.assertIsNone(harness_usage.read_session_ledger(
            "agy", "/unread/path", sessions_root=Path("/unread")))
        self.assertIn("agy", TEAMCTL.NATIVE_SESSION_REPORTING_KINDS)
        neon = model_prices.default_price_snapshot("gemini-4-neon-high")
        self.assertIsNotNone(neon)
        assert neon is not None
        self.assertEqual(
            dict(neon.rates),
            {"input": 3_000_000, "output": 15_000_000, "cache": 150_000})
        helium = model_prices.default_price_snapshot("gemini-helium-medium")
        self.assertIsNotNone(helium)
        assert helium is not None
        self.assertEqual(
            dict(helium.rates),
            {"input": 1_500_000, "output": 7_500_000, "cache": 75_000})
        self.assertIsNone(
            model_prices.default_price_snapshot("gemini-pro-orchestrator"))
        self.assertIsNone(
            model_prices.default_price_snapshot("gemini-pro-orchestrator-neon"))
        self.assertEqual(scheduler.CloudTransport("agy").harness, "agy")
        with self.assertRaises(ValidationError):
            scheduler.CloudTransport("gemini")

    def test_routed_argv_is_atomic_conservative_and_rejects_user_args(self):
        selection = router.RouteSelection("agy", "google", "gemini-4-neon-high")
        launch = TEAMCTL.build_routed_launch_args(
            Path.cwd(), role="developer", kind="agy", user_args=(),
            selection=selection)
        self.assertEqual(launch.agent_args,
                         ("--model", "gemini-4-neon-high"))
        self.assertNotIn("--mode", launch.agent_args)
        self.assertNotIn("--dangerously-skip-permissions", launch.agent_args)
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "--agent-arg"):
            TEAMCTL.build_routed_launch_args(
                Path.cwd(), role="developer", kind="agy",
                user_args=("--model", "other"), selection=selection)

    def test_provider_cli_exposes_mutually_exclusive_agy_attestation(self):
        parser = TEAMCTL.build_parser()
        args = parser.parse_args(["providers-probe", "--harness", "agy"])
        self.assertEqual(args.harness, ["agy"])
        args = parser.parse_args([
            "providers-probe", "--attest-agy-transcript", "/private/path",
            "--attest-agy-selection", "gemini-helium-medium",
            "--attest-agy-started-at", "2026-12-19T03:00:00Z",
            "--attest-agy-finished-at", "2026-12-19T03:10:00Z"])
        self.assertEqual(args.attest_agy_transcript, "/private/path")
        self.assertEqual(args.attest_agy_selection, "gemini-helium-medium")
        with self.assertRaises(SystemExit):
            parser.parse_args([
                "providers-probe", "--attest-agy-transcript", "/x",
                "--attest-codex-rollout", "/y"])

    def test_agy_probe_handles_gemini_md_and_missing_or_unparsable_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "GEMINI.md").write_text("rules", encoding="utf-8")
            missing = providers.probe_harness(
                "agy", root, runner=lambda *args: (127, ""), clock=Clock())
            unparsable = providers.probe_harness(
                "agy", root, runner=lambda *args: (0, "warning: bad\n"),
                clock=Clock())
            failed = providers.probe_harness(
                "agy", root, runner=lambda *args: (1, "boom"), clock=Clock())
        self.assertEqual(missing.reason_code, "executable_missing")
        self.assertEqual(missing.discovery["binary"], "unsupported")
        self.assertEqual(missing.discovery["rules"], "supported")
        self.assertEqual(missing.discovery["project_rules"], "supported")
        self.assertEqual(missing.capabilities["cli_preflight"], "unsupported")
        self.assertEqual(unparsable.reason_code, "version_unparsable")
        self.assertEqual(unparsable.discovery["binary"], "unsupported")
        self.assertEqual(unparsable.capabilities["cli_preflight"], "unsupported")
        self.assertEqual(failed.reason_code, "version_probe_failed")

    def test_agy_worker_session_fields_enforce_verified_source_and_opaque_id(self):
        good = {
            "agent": "agy", "kind": "id", "source": "herdr:antigravity_cli",
            "value": "conv_opaque.123-abc",
        }
        self.assertEqual(
            harness_usage._worker_session_fields(good, kind="agy"), good)
        for bad in (
            {**good, "source": None},
            {**good, "source": "herdr:codex"},
            {**good, "source": "herdr:opencode"},
            {**good, "kind": "native"},
            {**good, "agent": "codex"},
            {**good, "value": ""},
            {**good, "value": "../escape"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                harness_usage._worker_session_fields(bad, kind="agy")

    def test_agy_attestation_cli_requires_complete_context(self):
        parser = TEAMCTL.build_parser()
        missing = parser.parse_args([
            "providers-probe", "--attest-agy-transcript", "/private/path"])
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "requires"):
            TEAMCTL.providers_probe(missing)
        blank = parser.parse_args([
            "providers-probe", "--attest-agy-transcript", "/private/path",
            "--attest-agy-selection", "   ",
            "--attest-agy-started-at", "2026-12-19T03:00:00Z",
            "--attest-agy-finished-at", "2026-12-19T03:10:00Z"])
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "requires"):
            TEAMCTL.providers_probe(blank)
        orphaned = parser.parse_args([
            "providers-probe", "--attest-agy-selection", "gemini-helium-medium"])
        with self.assertRaisesRegex(TEAMCTL.TeamctlError, "requires"):
            TEAMCTL.providers_probe(orphaned)

    def test_agy_attestation_cli_forwards_selection_and_window(self):
        parser = TEAMCTL.build_parser()
        transcript = "/private/brain/conversation/.system_generated/logs/transcript.jsonl"
        args = parser.parse_args([
            "providers-probe", "--attest-agy-transcript", transcript,
            "--attest-agy-selection", "gemini-helium-medium",
            "--attest-agy-started-at", "2026-12-19T03:00:00Z",
            "--attest-agy-finished-at", "2026-12-19T03:10:00Z"])
        snapshot = SimpleNamespace(
            entity_type="provider", name="google", health="unsupported",
            reason_code="reader_unavailable", models=(),
            snapshot_digest="d" * 64,
        )
        store = mock.Mock()
        store.ensure_project.return_value = "project-1"
        with mock.patch.object(TEAMCTL, "StateStore", return_value=store), \
                mock.patch.object(
                    TEAMCTL._providers, "probe_attested_provider",
                    return_value=snapshot) as probe, \
                mock.patch.object(TEAMCTL._providers, "record_capability_probe"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(TEAMCTL.providers_probe(args), 0)
        self.assertEqual(probe.call_args.args, ("agy", "google"))
        self.assertEqual(probe.call_args.kwargs, {
            "ledger_path": Path(transcript), "sessions_root": None,
            "selection": "gemini-helium-medium",
            "started_at": "2026-12-19T03:00:00Z",
            "finished_at": "2026-12-19T03:10:00Z",
        })

    def test_reserved_pair_and_attestation_reader_gate(self):
        self.assertTrue(providers.is_reserved_pair("agy", "google"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            transcript = (root / "00000000-0000-4000-8000-000000000001"
                          / ".system_generated/logs/transcript.jsonl")
            missing = providers.probe_attested_provider(
                "agy", "google", ledger_path=transcript,
                sessions_root=root, clock=Clock(),
                selection="gemini-helium-medium",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z")
            with mock.patch.object(agy_usage, "_PRODUCTION_VERIFIED", False):
                closed = providers.probe_attested_provider(
                    "agy", "google", ledger_path=transcript,
                    sessions_root=root, clock=Clock(),
                    selection="gemini-helium-medium",
                    started_at="2026-12-19T03:00:00Z",
                    finished_at="2026-12-19T03:10:00Z")
        self.assertEqual(missing.health, "unknown")
        self.assertEqual(missing.reason_code, "ledger_unavailable")
        self.assertEqual(missing.discovery["session_ledger"], "supported")
        self.assertEqual(closed.health, "unsupported")
        self.assertEqual(closed.reason_code, "reader_unavailable")
        self.assertEqual(closed.discovery["session_ledger"], "unsupported")

    def test_agy_provider_forwards_attempt_context_and_refuses_bad_path(self):
        usage = mock.Mock(reason="reader_unavailable")
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
                "teamcraft.agy_usage.read_agy_attestation", return_value=usage) as reader:
            root = Path(tmp)
            transcript = (root / "conversation-safe"
                          / ".system_generated/logs/transcript.jsonl")
            providers.probe_attested_provider(
                "agy", "google", ledger_path=transcript,
                sessions_root=root, selection="gemini-helium-medium",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z", clock=Clock())
        reader.assert_called_once_with(
            transcript, brain_root=root, selection="gemini-helium-medium",
            started_at="2026-12-19T03:00:00Z",
            finished_at="2026-12-19T03:10:00Z")

        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(
                ValidationError, "ledger_refused"):
            root = Path(tmp)
            providers.probe_attested_provider(
                "agy", "google", ledger_path=root / "transcript.jsonl",
                sessions_root=root, selection="gemini-helium-medium",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z", clock=Clock())

    def test_agy_provider_requires_attempt_window_and_rejects_on_other_harnesses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            transcript = (root / "conv_opaque-1"
                          / ".system_generated/logs/transcript.jsonl")
            with self.assertRaisesRegex(ValidationError, "selection"):
                providers.probe_attested_provider(
                    "agy", "google", ledger_path=transcript,
                    sessions_root=root, clock=Clock())
            with self.assertRaisesRegex(ValidationError, "Antigravity"):
                providers.probe_attested_provider(
                    "codex", "openai", ledger_path=transcript,
                    sessions_root=root, selection="gpt-5", clock=Clock())

    def test_agy_provider_synthetic_attestation_and_session_id_crosscheck(self):
        class LateClock:
            def now(self):
                return datetime(2026, 12, 19, 3, 5, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            conv = "conv_opaque-99"
            transcript = root / conv / ".system_generated/logs/transcript.jsonl"
            transcript.parent.mkdir(parents=True)
            transcript.write_text(json.dumps({
                "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "created_at": "2026-12-19T03:01:00Z",
                "model": "gemini-helium-medium",
                "input_tokens": 12, "cache_read_tokens": 3, "output_tokens": 5,
            }) + "\n", encoding="utf-8")
            healthy = providers.probe_attested_provider(
                "agy", "google", ledger_path=transcript,
                sessions_root=root, selection="gemini-helium-medium",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z", clock=LateClock())
            future = providers.probe_attested_provider(
                "agy", "google", ledger_path=transcript,
                sessions_root=root, selection="gemini-helium-medium",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z", clock=Clock())
            mismatch = providers.probe_attested_provider(
                "agy", "google", ledger_path=transcript,
                sessions_root=root, selection="gemini-4-neon-high",
                started_at="2026-12-19T03:00:00Z",
                finished_at="2026-12-19T03:10:00Z", clock=LateClock())
        self.assertEqual(healthy.health, "healthy")
        self.assertEqual(healthy.reason_code, "ledger_attested")
        self.assertEqual(healthy.models, ("gemini-helium-medium",))
        self.assertTrue(providers.matches_cloud_attestation(
            healthy, harness="agy", provider="google",
            model="gemini-helium-medium"))
        self.assertEqual(future.health, "unknown")
        self.assertEqual(future.reason_code, "ledger_future")
        self.assertEqual(mismatch.health, "unknown")
        self.assertEqual(mismatch.reason_code, "ledger_unattributed")
        self.assertTrue(agy_usage._PRODUCTION_VERIFIED)


if __name__ == "__main__":
    unittest.main()
