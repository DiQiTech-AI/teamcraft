"""Contract tests for Phase 3 CLI role aliases and ``doc`` role in teamctl.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
TEAMCTL_PATH = SKILL_ROOT / "scripts" / "teamctl.py"
REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_p3_alias_test", TEAMCTL_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TeamctlRoleAliasesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.teamctl = _load_teamctl()

    def test_cli_roles_accept_all_ten_values_and_normalize_canonically(self) -> None:
        parser = self.teamctl.build_parser()
        expected = {
            "ceo": "ceo",
            "cto": "cto",
            "dev": "developer",
            "developer": "developer",
            "design": "designer",
            "designer": "designer",
            "test": "tester",
            "tester": "tester",
            "doc": "doc",
            "custom": "custom",
        }
        self.assertEqual(set(self.teamctl.CLI_ROLES), set(expected.keys()))
        for cli_role, canonical in expected.items():
            args = parser.parse_args([
                "launch",
                "--role", cli_role,
                "--kind", "codex",
                "--name", "w1",
                "--task", "test task",
            ])
            self.assertEqual(args.role, cli_role)
            self.assertEqual(self.teamctl.normalize_role(args.role), canonical)

    def test_invalid_role_rejected_by_parser(self) -> None:
        parser = self.teamctl.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args([
                "launch", "--role", "architect", "--kind", "codex",
                "--name", "w1", "--task", "t",
            ])

    def test_responsibilities_and_opencode_profiles_for_aliases_and_doc(self) -> None:
        tc = self.teamctl
        self.assertEqual(
            tc.role_responsibility("dev", None),
            tc.role_responsibility("developer", None),
        )
        self.assertEqual(
            tc.role_responsibility("design", None),
            tc.role_responsibility("designer", None),
        )
        self.assertEqual(
            tc.role_responsibility("test", None),
            tc.role_responsibility("tester", None),
        )
        self.assertIn("documentation", tc.role_responsibility("doc", None).lower())

        # OpenCode profiles
        self.assertEqual(tc.opencode_profile("ceo"), "herdr-ceo")
        self.assertEqual(tc.opencode_profile("cto"), "herdr-cto")
        self.assertEqual(tc.opencode_profile("dev"), "herdr-developer")
        self.assertEqual(tc.opencode_profile("developer"), "herdr-developer")
        self.assertEqual(tc.opencode_profile("design"), "herdr-designer")
        self.assertEqual(tc.opencode_profile("designer"), "herdr-designer")
        self.assertEqual(tc.opencode_profile("test"), "herdr-tester")
        self.assertEqual(tc.opencode_profile("tester"), "herdr-tester")
        self.assertEqual(tc.opencode_profile("doc"), "herdr-custom")
        self.assertEqual(tc.opencode_profile("custom"), "herdr-custom")

    def test_custom_requires_responsibility_and_non_custom_rejects_it(self) -> None:
        tc = self.teamctl
        with self.assertRaises(tc.TeamctlError):
            tc.role_responsibility("custom", None)
        with self.assertRaises(tc.TeamctlError):
            tc.role_responsibility("custom", "   ")
        self.assertEqual(tc.role_responsibility("custom", "Own security"), "Own security")

        for non_custom in ("ceo", "cto", "dev", "developer", "design", "designer", "test", "tester", "doc"):
            with self.assertRaises(tc.TeamctlError):
                tc.role_responsibility(non_custom, "override")

    def test_pane_label_and_ceo_exclusivity_preserved(self) -> None:
        tc = self.teamctl
        self.assertEqual(tc.role_display_name("ceo"), "CEO")
        self.assertEqual(tc.role_display_name("cto"), "CTO")
        self.assertEqual(tc.role_display_name("developer"), "developer")
        self.assertEqual(tc.role_display_name("doc"), "doc")

        # Only ceo triggers codex_ceo_agent_args socket requirement
        for non_ceo in ("cto", "developer", "designer", "tester", "doc", "custom"):
            self.assertEqual(tc.codex_ceo_agent_args(non_ceo, "codex", ["--model", "m"]), ["--model", "m"])

    def test_normal_and_scheduled_launch_normalize_role_before_branching(self) -> None:
        tc = self.teamctl
        parser = tc.build_parser()

        # Scheduled launch path receives normalized role
        sched_args = parser.parse_args([
            "launch", "--role", "dev", "--name", "worker1",
            "--scheduled-task-id", "task-123", "--route",
        ])
        captured: dict[str, str] = {}

        def _fake_sched(args):
            captured["role"] = args.role
            return 0

        with mock.patch.object(tc, "_scheduled_launch_operation", side_effect=_fake_sched):
            rc = tc._launch_operation(sched_args)
        self.assertEqual(rc, 0)
        self.assertEqual(captured["role"], "developer")

        # Normal launch validation normalizes short alias
        with tempfile.TemporaryDirectory() as tmp:
            norm_args = parser.parse_args([
                "launch", "--role", "test", "--kind", "codex",
                "--name", "qa1", "--task", "run tests", "--read-only",
                "--cwd", tmp,
            ])
            _, _, resp, _ = tc.validate_common_launch(norm_args)
            self.assertEqual(norm_args.role, "tester")
            self.assertEqual(resp, tc.ROLE_RESPONSIBILITIES["tester"])

    def test_query_role_key_mapping_unchanged(self) -> None:
        from teamcraft import query as query_core

        self.assertEqual(query_core._normalize_role_key("developer"), "dev")
        self.assertEqual(query_core._normalize_role_key("dev"), "dev")
        self.assertEqual(query_core._normalize_role_key("designer"), "design")
        self.assertEqual(query_core._normalize_role_key("tester"), "test")
        self.assertEqual(query_core._normalize_role_key("doc"), "doc")

    def test_role_preset_key_mapping_and_exact_flag_spelling(self) -> None:
        tc = self.teamctl
        expected_keys = {
            "ceo": "ceo",
            "cto": "cto",
            "dev": "dev",
            "developer": "dev",
            "design": "design",
            "designer": "design",
            "test": "test",
            "tester": "test",
            "doc": "doc",
        }
        for cli_role, preset_key in expected_keys.items():
            self.assertEqual(tc._role_preset_key(cli_role), preset_key)
        with self.assertRaises(tc.TeamctlError) as ctx:
            tc._role_preset_key("custom")
        self.assertEqual(str(ctx.exception), tc.ROLE_PRESET_ERR_UNSUPPORTED_ROLE)

        parser = tc.build_parser()
        parsed = parser.parse_args([
            "launch", "--role", "test", "--use-role-preset",
            "--name", "qa1", "--task", "check", "--read-only",
        ])
        self.assertTrue(parsed.use_role_preset)
        self.assertIsNone(parsed.kind)

        with self.assertRaises(SystemExit) as abbrev_ctx:
            parser.parse_args([
                "launch", "--role", "test", "--use-role",
                "--name", "qa1", "--task", "check", "--read-only",
            ])
        self.assertEqual(abbrev_ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
