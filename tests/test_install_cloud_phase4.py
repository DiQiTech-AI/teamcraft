from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
INSTALLER = REPOSITORY / "scripts" / "install.sh"
PROTOCOL_SHA256 = "256baa3f4ba374e654fbcb5344b6fada3906304e7f5d9e004a5c5be4760e6451"


class InstalledCloudSurfaceTests(unittest.TestCase):
    """The installer must ship the complete cloud runtime without a checkout."""

    def install(self, target: Path) -> None:
        result = subprocess.run(
            ["bash", str(INSTALLER), "--target", str(target)],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(
            result.returncode, 0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )

    def test_installed_core_exposes_cloud_and_usage_interfaces_offline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.install(target)
            core = target / ".agents/skills/teamcraft/scripts/core"

            # P0.1/P0.3: the generated manifest must pin the cloud surface.
            manifest = json.loads(
                (core / ".manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], "teamcraft-core-manifest/v1")
            for module in ("harness_usage", "opencode_usage", "providers",
                           "scheduler", "usage"):
                self.assertIn(f"teamcraft/{module}.py", manifest["files"])
                self.assertEqual(
                    manifest["files"][f"teamcraft/{module}.py"],
                    hashlib.sha256(
                        (core / "teamcraft" / f"{module}.py").read_bytes()
                    ).hexdigest(), module)

            check = """
from pathlib import Path
import sys

core = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(core))
from teamcraft import harness_usage, opencode_usage, providers, scheduler, usage

required = {
    scheduler: ("CloudTransport", "CloudGate", "_cloud_reservation_gate",
                "get_reserved_cloud_selection", "validate_reserved_cloud",
                "approve_cloud_escalation", "escalate_cloud_to_human",
                "cloud_dispatch_decision", "configure_cloud_budget", "get_cloud_budget"),
    harness_usage: ("collect_terminal_usage", "drain_terminal_usage",
                    "default_sessions_root", "read_session_ledger", "split_strict_advisory"),
    usage: ("strict_task_records",),
    providers: ("probe_attested_provider", "matches_cloud_attestation"),
    opencode_usage: ("read_opencode_attestation",),
}
for module, names in required.items():
    assert Path(module.__file__).resolve().is_relative_to(core), module.__file__
    for name in names:
        assert callable(getattr(module, name)), (module.__name__, name)
"""
            result = subprocess.run(
                [sys.executable, "-I", "-c", check, str(core)],
                cwd=target,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
            )

    def test_installed_teamctl_cloud_commands_and_protocol_pin(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.install(target)
            teamctl = target / ".agents/skills/teamcraft/scripts/teamctl.py"

            probe = subprocess.run(
                [sys.executable, "-I", str(teamctl), "providers-probe", "--help"],
                cwd=target, text=True, capture_output=True,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertIn("--attest-codex-rollout", probe.stdout)
            self.assertIn("--attest-claude-rollout", probe.stdout)
            self.assertIn("--attest-opencode-session", probe.stdout)

            cloud_decide = subprocess.run(
                [sys.executable, "-I", str(teamctl), "cloud-decide", "--help"],
                cwd=target,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(cloud_decide.returncode, 0, cloud_decide.stderr)
            self.assertIn("--task-version", cloud_decide.stdout)
            self.assertIn("--decision", cloud_decide.stdout)

            launch = subprocess.run(
                [sys.executable, "-I", str(teamctl), "launch", "--help"],
                cwd=target,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(launch.returncode, 0, launch.stderr)
            self.assertRegex(launch.stdout, r"--route(?=[\s\]])")
            self.assertIn("--scheduled-task-id", launch.stdout)

            references = target / ".agents/skills/teamcraft-ceo/references"
            manifest = json.loads((references / "protocol.manifest.json").read_text())
            self.assertEqual(manifest["protocol_version"], "1.1.0")
            self.assertEqual(manifest["sha256"], PROTOCOL_SHA256)
            self.assertEqual(
                hashlib.sha256((references / "CEO_PROTOCOL.md").read_bytes()).hexdigest(),
                PROTOCOL_SHA256,
            )

