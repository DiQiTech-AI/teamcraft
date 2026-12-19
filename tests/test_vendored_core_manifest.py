"""P0.1/P0.3 vendored-core packaging and manifest contract tests.

``scripts/install.sh`` must bundle the pure-stdlib ``teamcraft`` package
recursively (every ``*.py`` below ``teamcraft/``, ``api/`` excluded,
``__pycache__``/``.pyc``/``.pyo``/``.DS_Store`` skipped, symlinks rejected)
into ``<target>/.agents/skills/teamcraft/scripts/core/teamcraft`` and pin the
exact bundled bytes with a deterministic ``scripts/core/.manifest.json``
(schema ``teamcraft-core-manifest/v1``).  The manifest is installed beside
``core/teamcraft``, copied byte-identically into the ``.claude`` skill tree,
and regenerated idempotently on every install.

Everything runs against temporary targets and a fake source root; the
installer is never pointed at the repository itself.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
INSTALLER = REPOSITORY / "scripts" / "install.sh"
CANONICAL = REPOSITORY / "teamcraft"
MANIFEST_RELATIVE = Path(".agents") / "skills" / "teamcraft" / "scripts" / "core" / ".manifest.json"
MANIFEST_SCHEMA = "teamcraft-core-manifest/v1"


def expected_core_digests(package: Path) -> dict[str, str]:
    """Independent recomputation of the pure-stdlib digest map.

    Deliberately re-derived here (not imported from the installer) so the
    test pins the contract: recursive ``*.py`` below the package, ``api/``
    excluded, ``__pycache__``/``.pyc``/``.pyo``/``.DS_Store`` skipped, keys
    are ``teamcraft/<posix-rel-path>`` and values are SHA-256 of the bytes.
    """

    digests: dict[str, str] = {}
    for path in sorted(package.rglob("*")):
        relative = path.relative_to(package)
        if ("__pycache__" in relative.parts or path.suffix in {".pyc", ".pyo"}
                or path.name == ".DS_Store" or "api" in relative.parts):
            continue
        if path.is_file() and path.suffix == ".py":
            digests[f"teamcraft/{relative.as_posix()}"] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return digests


class VendoredCoreManifestTests(unittest.TestCase):
    def run_installer(self, target: Path, *arguments: str,
                      installer: Path = INSTALLER, expected_code: int = 0,
                      ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            ["bash", str(installer), "--target", str(target), *arguments],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(
            result.returncode, expected_code,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        return result

    def installed_manifest(self, target: Path) -> dict:
        path = target / MANIFEST_RELATIVE
        self.assertTrue(path.is_file(), f"core manifest missing: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    # -- real installation from the repository source ----------------------

    def test_manifest_pins_canonical_bytes_and_excludes_api(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.run_installer(target)

            manifest = self.installed_manifest(target)
            self.assertEqual(manifest["schema"], MANIFEST_SCHEMA)
            self.assertEqual(manifest["algorithm"], "sha256")
            files = manifest["files"]
            self.assertIsInstance(files, dict)
            self.assertTrue(files, "manifest must not be empty")

            # Digests must equal an independent recomputation from the
            # canonical package AND the bytes actually installed.
            self.assertEqual(files, expected_core_digests(CANONICAL))
            core = target / ".agents/skills/teamcraft/scripts/core"
            for relative, digest in files.items():
                installed = core / relative
                self.assertTrue(installed.is_file(), relative)
                self.assertEqual(
                    hashlib.sha256(installed.read_bytes()).hexdigest(),
                    digest, relative)

            # api/ depends on FastAPI and must never be bundled or pinned.
            self.assertFalse([key for key in files if "api" in key.split("/")])
            self.assertFalse((core / "teamcraft" / "api").exists())
            self.assertTrue((CANONICAL / "api" / "__init__.py").is_file(),
                            "fixture sanity: canonical api/ must exist")

            # The manifest is not self-referential.
            self.assertNotIn(".manifest.json", files)

    def test_manifest_is_copied_byte_identically_into_claude_tree(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.run_installer(target)

            agents = (target / MANIFEST_RELATIVE).read_bytes()
            claude = (target / ".claude/skills/teamcraft/scripts/core"
                      / ".manifest.json").read_bytes()
            self.assertEqual(agents, claude)

    def test_manifest_is_deterministic_and_install_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            first = Path(temporary) / "first"
            second = Path(temporary) / "second"
            self.run_installer(first)
            self.run_installer(second)
            self.assertEqual(
                (first / MANIFEST_RELATIVE).read_bytes(),
                (second / MANIFEST_RELATIVE).read_bytes(),
            )

            # Re-running over the same target changes nothing, including the
            # manifest (byte-identical, so preflight counts it unchanged).
            manifest_before = (first / MANIFEST_RELATIVE).read_bytes()
            result = self.run_installer(first)
            self.assertIn("0 change(s)", result.stdout)
            self.assertEqual(
                (first / MANIFEST_RELATIVE).read_bytes(), manifest_before)

    def test_tampered_manifest_fails_preflight_and_force_refreshes(self) -> None:
        """The refresh path: --force regenerates a drifted manifest."""

        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.run_installer(target)
            canonical_manifest = (target / MANIFEST_RELATIVE).read_bytes()

            (target / MANIFEST_RELATIVE).write_bytes(b'{"schema": "tampered"}\n')
            self.run_installer(target, expected_code=1)
            self.assertEqual(
                (target / MANIFEST_RELATIVE).read_bytes(),
                b'{"schema": "tampered"}\n')

            self.run_installer(target, "--force")
            self.assertEqual(
                (target / MANIFEST_RELATIVE).read_bytes(), canonical_manifest)

    def test_installed_cli_runs_clean_without_source_tree(self) -> None:
        """An installed project has no ./teamcraft, so the P0.3 guard must
        stay silent: the installed CLI help runs with empty stderr."""

        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            self.run_installer(target)

            teamctl = (target / ".agents/skills/teamcraft/scripts/teamctl.py")
            env = {
                "PATH": "/usr/bin:/bin",
                "HOME": str(Path(temporary) / "fake-home"),
            }
            result = subprocess.run(
                [sys.executable, str(teamctl), "--help"],
                cwd=str(target), env=env, text=True, capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0,
                             f"stdout:\n{result.stdout}\n"
                             f"stderr:\n{result.stderr}")
            self.assertIn("usage", result.stdout.lower())
            self.assertEqual(result.stderr, "")

    # -- fake source root: recursive packaging rules ------------------------

    def build_fake_source_root(self, base: Path) -> Path:
        """Minimal TeamCraft-shaped source tree with a structured core."""

        root = base / "fakeroot"
        skill = root / ".agents" / "skills" / "teamcraft"
        ceo_skill = root / ".agents" / "skills" / "teamcraft-ceo"
        (skill / "scripts").mkdir(parents=True)
        (ceo_skill / "references").mkdir(parents=True)
        (root / ".opencode" / "agents").mkdir(parents=True)
        (root / "scripts").mkdir(parents=True)
        shutil.copyfile(INSTALLER, root / "scripts" / "install.sh")
        (skill / "SKILL.md").write_text("# fake skill\n", encoding="utf-8")
        (ceo_skill / "SKILL.md").write_text("# fake CEO skill\n", encoding="utf-8")
        protocol_bytes = b"# fake protocol\n"
        (ceo_skill / "references" / "CEO_PROTOCOL.md").write_bytes(protocol_bytes)
        (ceo_skill / "references" / "protocol.manifest.json").write_text(
            json.dumps({
                "protocol_version": "1.1.0",
                "sha256": hashlib.sha256(protocol_bytes).hexdigest(),
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        (skill / "scripts" / "teamctl.py").write_text("print('fake')\n",
                                                      encoding="utf-8")
        (root / ".opencode" / "agents" / "herdr-ceo.md").write_text(
            "---\nmode: primary\n---\nCEO\n", encoding="utf-8")
        (root / "opencode.example.json").write_text('{"fake": true}\n',
                                                    encoding="utf-8")

        # Structured fake core: nested subpackage, FastAPI-shaped api/,
        # junk and non-.py files that must never be bundled.
        core = root / "teamcraft"
        core.mkdir(parents=True)
        (core / "__init__.py").write_text('"""fake core"""\n', encoding="utf-8")
        (core / "clock.py").write_text("CLOCK = 1\n", encoding="utf-8")
        sub = core / "sub"
        sub.mkdir()
        (sub / "__init__.py").write_text('"""fake sub"""\n', encoding="utf-8")
        (sub / "deep.py").write_text("DEEP = 2\n", encoding="utf-8")
        api = core / "api"
        api.mkdir()
        (api / "__init__.py").write_text("import fastapi  # not pure stdlib\n",
                                         encoding="utf-8")
        (api / "app.py").write_text("APP = 3\n", encoding="utf-8")
        pycache = core / "__pycache__"
        pycache.mkdir()
        (pycache / "clock.cpython-313.pyc").write_bytes(b"\x00")
        (core / "stale.pyc").write_bytes(b"\x00")
        (core / ".DS_Store").write_bytes(b"junk")
        (core / "data.txt").write_text("not python\n", encoding="utf-8")
        return root

    def test_recursive_packaging_includes_nested_py_and_excludes_api(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = self.build_fake_source_root(base)
            target = base / "project"
            self.run_installer(target, installer=root / "scripts" / "install.sh")

            core = target / ".agents/skills/teamcraft/scripts/core"
            bundled = core / "teamcraft"
            self.assertTrue((bundled / "__init__.py").is_file())
            self.assertTrue((bundled / "clock.py").is_file())
            # P0.1: recursive packaging carries nested pure-stdlib modules.
            self.assertTrue((bundled / "sub" / "__init__.py").is_file())
            self.assertTrue((bundled / "sub" / "deep.py").is_file())
            # api/ (FastAPI), junk and non-.py files are never bundled.
            self.assertFalse((bundled / "api").exists())
            self.assertFalse((bundled / "__pycache__").exists())
            self.assertFalse((bundled / "stale.pyc").exists())
            self.assertFalse((bundled / ".DS_Store").exists())
            self.assertFalse((bundled / "data.txt").exists())

            manifest = json.loads(
                (core / ".manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], MANIFEST_SCHEMA)
            self.assertEqual(sorted(manifest["files"]), sorted([
                "teamcraft/__init__.py",
                "teamcraft/clock.py",
                "teamcraft/sub/__init__.py",
                "teamcraft/sub/deep.py",
            ]))
            self.assertEqual(
                manifest["files"]["teamcraft/sub/deep.py"],
                hashlib.sha256(b"DEEP = 2\n").hexdigest())
            for relative, digest in manifest["files"].items():
                self.assertEqual(
                    hashlib.sha256((core / relative).read_bytes()).hexdigest(),
                    digest, relative)

    def test_symlink_inside_core_package_is_rejected_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = self.build_fake_source_root(base)
            outside = base / "outside.py"
            outside.write_text("EVIL = 1\n", encoding="utf-8")
            (root / "teamcraft" / "evil.py").symlink_to(outside)

            target = base / "project"
            result = self.run_installer(
                target, installer=root / "scripts" / "install.sh",
                expected_code=1)
            self.assertIn("core package must not contain symlinks",
                          result.stderr)
            self.assertFalse(target.joinpath(".agents").exists())
            self.assertFalse(target.joinpath(".claude").exists())
            self.assertFalse(target.joinpath("opencode.json").exists())

    def test_core_package_without_init_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = self.build_fake_source_root(base)
            (root / "teamcraft" / "__init__.py").unlink()

            target = base / "project"
            result = self.run_installer(
                target, installer=root / "scripts" / "install.sh",
                expected_code=1)
            self.assertIn("core package lacks __init__.py", result.stderr)
            self.assertFalse(target.joinpath(".agents").exists())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()