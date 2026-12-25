"""P0.3 stale vendored-core trap contract for ``teamctl._bootstrap_core``.

The trap freezes three behaviours:

1. In a *source checkout* (canonical ``./teamcraft`` present next to the
   vendored ``scripts/core/teamcraft`` bundle), drift between the canonical
   pure-stdlib tree, the vendored bundle and ``scripts/core/.manifest.json``
   emits a clear ``WARNING`` on **stderr only** — stdout (and therefore CLI
   JSON output) is never polluted — naming the refresh command, and the CLI
   continues by default.  ``TEAMCRAFT_STRICT_CORE=1`` fails closed instead;
   ``TEAMCRAFT_DISABLE_CORE_CHECK=1`` silences the check.
2. *Installed projects* have no source tree, so the guard stays silent no
   matter what the bundle looks like.
3. The comparison itself mirrors the installer's P0.1 packaging rules:
   recursive ``*.py``, ``api/`` (FastAPI) excluded, ``__pycache__``/
   ``.pyc``/``.pyo``/``.DS_Store`` skipped, symlinks rejected.

The suite runs in both a source checkout and an installed target (CI runs
the skill suite inside a temporary install), so every fixture is built
self-contained from this skill's own scripts directory; nothing depends on
the surrounding checkout being fresh.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "teamctl.py"
SPEC = importlib.util.spec_from_file_location("teamctl_staleness_test", SCRIPT)
assert SPEC and SPEC.loader
teamctl = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = teamctl
SPEC.loader.exec_module(teamctl)

MANIFEST_NAME = teamctl.CORE_MANIFEST_NAME
MANIFEST_SCHEMA = teamctl.CORE_MANIFEST_SCHEMA
REFRESH_COMMAND = teamctl.CORE_REFRESH_COMMAND


def digest_map(package_dir: Path) -> dict[str, str]:
    """Independent SHA-256 map of the pure-stdlib tree (test-side oracle)."""

    digests: dict[str, str] = {}
    for path in sorted(package_dir.rglob("*.py")):
        relative = path.relative_to(package_dir)
        if ("__pycache__" in relative.parts or "api" in relative.parts
                or path.suffix in {".pyc", ".pyo"}):
            continue
        digests[relative.as_posix()] = hashlib.sha256(
            path.read_bytes()).hexdigest()
    return digests


def write_manifest(core_dir: Path, digests: dict[str, str]) -> Path:
    """Write a schema-valid manifest whose keys carry the ``teamcraft/`` prefix."""

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "algorithm": "sha256",
        "files": {f"teamcraft/{rel}": digest
                  for rel, digest in sorted(digests.items())},
    }
    path = core_dir / MANIFEST_NAME
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


class CoreTreeDigestsTests(unittest.TestCase):
    """The comparison oracle follows the installer's P0.1 packaging rules."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def build_package(self) -> Path:
        package = self.root / "pkg"
        package.mkdir()
        (package / "__init__.py").write_text("INIT\n", encoding="utf-8")
        (package / "clock.py").write_text("CLOCK\n", encoding="utf-8")
        (package / "api").mkdir()
        (package / "api" / "__init__.py").write_text("API\n", encoding="utf-8")
        (package / "api" / "app.py").write_text("APP\n", encoding="utf-8")
        (package / "sub").mkdir()
        (package / "sub" / "__init__.py").write_text("SUB\n", encoding="utf-8")
        (package / "sub" / "deep.py").write_text("DEEP\n", encoding="utf-8")
        (package / "__pycache__").mkdir()
        (package / "__pycache__" / "clock.cpython-313.pyc").write_bytes(b"\x00")
        (package / "stale.pyc").write_bytes(b"\x00")
        (package / ".DS_Store").write_bytes(b"junk")
        (package / "data.txt").write_text("not python\n", encoding="utf-8")
        return package

    def test_recursive_pure_stdlib_rules(self):
        package = self.build_package()
        digests = teamctl._core_tree_digests(package)
        self.assertEqual(sorted(digests), sorted([
            "__init__.py", "clock.py", "sub/__init__.py", "sub/deep.py",
        ]))
        self.assertEqual(
            digests["sub/deep.py"], hashlib.sha256(b"DEEP\n").hexdigest())

    def test_symlink_is_rejected(self):
        package = self.build_package()
        outside = self.root / "outside.py"
        outside.write_text("EVIL\n", encoding="utf-8")
        (package / "evil.py").symlink_to(outside)
        self.assertIsNone(teamctl._core_tree_digests(package))

    def test_missing_directory_yields_empty_map(self):
        self.assertEqual(
            teamctl._core_tree_digests(self.root / "does-not-exist"), {})


class FreshnessReportTests(unittest.TestCase):
    """The three-way comparison: canonical tree vs vendored bundle vs manifest."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        # Source-checkout shaped fixture: <root>/teamcraft + <root>/core/...
        self.source_root = self.root / "checkout"
        canonical = self.source_root / "teamcraft"
        canonical.mkdir(parents=True)
        (canonical / "__init__.py").write_text("INIT\n", encoding="utf-8")
        (canonical / "clock.py").write_text("CLOCK\n", encoding="utf-8")
        (canonical / "sub").mkdir()
        (canonical / "sub" / "__init__.py").write_text("SUB\n", encoding="utf-8")
        (canonical / "api").mkdir()
        (canonical / "api" / "app.py").write_text("APP\n", encoding="utf-8")
        self.core_dir = self.root / "core"
        self.refresh_fixtures()

    def refresh_fixtures(self):
        """Materialize a consistent vendored bundle + manifest."""

        if self.core_dir.exists():
            shutil.rmtree(self.core_dir)
        vendored = self.core_dir / "teamcraft"
        shutil.copytree(self.source_root / "teamcraft", vendored,
                        ignore=shutil.ignore_patterns(
                            "__pycache__", "api", "*.pyc", ".DS_Store"))
        write_manifest(self.core_dir, digest_map(vendored))

    def test_consistent_triple_is_fresh(self):
        self.assertIsNone(
            teamctl._core_freshness_report(self.core_dir, self.source_root))

    def test_drifted_canonical_file_is_reported(self):
        (self.source_root / "teamcraft" / "clock.py").write_text(
            "CLOCK DRIFT\n", encoding="utf-8")
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn("does not match ./teamcraft", report)
        self.assertIn("1 differing", report)

    def test_new_canonical_module_is_reported_as_missing(self):
        (self.source_root / "teamcraft" / "_version.py").write_text(
            "VERSION\n", encoding="utf-8")
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn("1 missing", report)

    def test_tampered_vendored_file_is_reported(self):
        vendored = self.core_dir / "teamcraft" / "clock.py"
        vendored.write_text("TAMPERED\n", encoding="utf-8")
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn("1 differing", report)

    def test_missing_manifest_is_reported(self):
        (self.core_dir / MANIFEST_NAME).unlink()
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn(MANIFEST_NAME, report)

    def test_malformed_manifest_is_reported(self):
        (self.core_dir / MANIFEST_NAME).write_text(
            json.dumps({"schema": "wrong", "algorithm": "sha256",
                        "files": {}}),
            encoding="utf-8")
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn(MANIFEST_NAME, report)

    def test_manifest_digest_drift_is_reported(self):
        manifest_path = self.core_dir / MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"]["teamcraft/clock.py"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn(MANIFEST_NAME, report)

    def test_symlinked_canonical_tree_is_reported(self):
        outside = self.root / "outside.py"
        outside.write_text("EVIL\n", encoding="utf-8")
        (self.source_root / "teamcraft" / "evil.py").symlink_to(outside)
        report = teamctl._core_freshness_report(self.core_dir, self.source_root)
        self.assertIsNotNone(report)
        self.assertIn("symbolic links", report)

    def test_api_subpackage_never_enters_the_comparison(self):
        # api/ exists in the canonical tree but is excluded everywhere, so a
        # consistent triple stays fresh even though the bundle has no api/.
        (self.source_root / "teamcraft" / "api" / "extra.py").write_text(
            "import fastapi\n", encoding="utf-8")
        self.assertIsNone(
            teamctl._core_freshness_report(self.core_dir, self.source_root))


class VerifyBundledCoreTests(unittest.TestCase):
    """Warning routing (stderr only), strict mode and the disable switch."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.source_root = self.root / "checkout"
        canonical = self.source_root / "teamcraft"
        canonical.mkdir(parents=True)
        (canonical / "__init__.py").write_text("INIT\n", encoding="utf-8")
        self.core_dir = self.root / "core"
        vendored = self.core_dir / "teamcraft"
        vendored.mkdir(parents=True)
        shutil.copyfile(canonical / "__init__.py", vendored / "__init__.py")
        write_manifest(self.core_dir, digest_map(vendored))
        self.checkout_patch = mock.patch.object(
            teamctl, "_source_checkout_root", return_value=self.source_root)
        self.checkout_patch.start()
        self.addCleanup(self.checkout_patch.stop)

    def make_stale(self):
        (self.source_root / "teamcraft" / "__init__.py").write_text(
            "INIT DRIFT\n", encoding="utf-8")

    def _isolated_env(self, extra_env=None):
        env = os.environ.copy()
        env.pop("TEAMCRAFT_STRICT_CORE", None)
        env.pop("TEAMCRAFT_DISABLE_CORE_CHECK", None)
        env.update(extra_env or {})
        return env

    def run_verify(self, extra_env=None):
        out, err = io.StringIO(), io.StringIO()
        env = self._isolated_env(extra_env)
        with mock.patch.dict(os.environ, env, clear=True), \
                redirect_stdout(out), redirect_stderr(err):
            teamctl._verify_bundled_core(self.core_dir)
        return out.getvalue(), err.getvalue()

    def test_fresh_core_is_silent(self):
        out, err = self.run_verify()
        self.assertEqual((out, err), ("", ""))

    def test_stale_core_warns_on_stderr_only_and_names_refresh(self):
        self.make_stale()
        out, err = self.run_verify()
        self.assertEqual(out, "", "warning must never touch stdout")
        self.assertIn("WARNING", err)
        self.assertIn(REFRESH_COMMAND, err)
        self.assertIn("stale", err)

    def test_missing_manifest_warns(self):
        (self.core_dir / MANIFEST_NAME).unlink()
        out, err = self.run_verify()
        self.assertEqual(out, "")
        self.assertIn("WARNING", err)
        self.assertIn(MANIFEST_NAME, err)

    def test_strict_mode_fails_closed(self):
        self.make_stale()
        out, err = io.StringIO(), io.StringIO()
        env = self._isolated_env({"TEAMCRAFT_STRICT_CORE": "1"})
        with mock.patch.dict(os.environ, env, clear=True), \
                redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                teamctl._verify_bundled_core(self.core_dir)
        self.assertEqual(out.getvalue(), "")
        # The refusal message rides on the SystemExit itself; the interpreter
        # surfaces it on stderr for subprocess runs (asserted e2e below).
        self.assertIn("ERROR", str(caught.exception))
        self.assertIn(REFRESH_COMMAND, str(caught.exception))

    def test_strict_mode_zero_does_not_fail(self):
        self.make_stale()
        out, err = self.run_verify({"TEAMCRAFT_STRICT_CORE": "0"})
        self.assertEqual(out, "")
        self.assertIn("WARNING", err)

    def test_disable_switch_silences_the_check(self):
        self.make_stale()
        out, err = self.run_verify({"TEAMCRAFT_DISABLE_CORE_CHECK": "1"})
        self.assertEqual((out, err), ("", ""))

    def test_disable_switch_beats_strict_mode(self):
        self.make_stale()
        out, err = self.run_verify({
            "TEAMCRAFT_DISABLE_CORE_CHECK": "1",
            "TEAMCRAFT_STRICT_CORE": "1",
        })
        self.assertEqual((out, err), ("", ""))

    def test_guard_never_breaks_bootstrap_on_internal_error(self):
        # An internal failure of the freshness check must degrade to a
        # stderr warning (or strict-mode refusal), never an unexpected
        # exception escaping _verify_bundled_core in default mode.
        with mock.patch.object(teamctl, "_core_freshness_report",
                               side_effect=OSError("boom")):
            out, err = self.run_verify()
        self.assertEqual(out, "")
        self.assertIn("WARNING", err)
        self.assertIn("could not be completed", err)

    def test_internal_error_fails_closed_under_strict_mode(self):
        with mock.patch.object(teamctl, "_core_freshness_report",
                               side_effect=OSError("boom")):
            out, err = io.StringIO(), io.StringIO()
            env = self._isolated_env({"TEAMCRAFT_STRICT_CORE": "1"})
            with mock.patch.dict(os.environ, env, clear=True), \
                    redirect_stdout(out), redirect_stderr(err):
                with self.assertRaises(SystemExit) as caught:
                    teamctl._verify_bundled_core(self.core_dir)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("ERROR", str(caught.exception))

    def test_env_flag_semantics(self):
        for value, expected in ((None, False), ("", False), ("0", False),
                                ("1", True), ("yes", True)):
            env = {} if value is None else {"FLAG": value}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(teamctl._core_env_enabled("FLAG"), expected)


class InstalledCheckoutSubprocessTests(unittest.TestCase):
    """End-to-end trap behaviour through a real ``teamctl.py --help`` run.

    The fixture copies THIS skill's own scripts directory into a fake source
    checkout, so the suite behaves identically in a repository checkout and
    inside an installed target (CI runs it there).  The fake checkout is
    internally consistent by construction; each test then introduces one
    specific kind of drift.
    """

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="tc-stale-e2e-")
        cls.base = Path(cls.temp.name)
        cls.addClassCleanup(cls.temp.cleanup)

        cls.checkout = cls.base / "checkout"
        scripts_src = SCRIPT.parent
        scripts_dst = cls.checkout / ".agents" / "skills" / "teamcraft" / "scripts"
        scripts_dst.mkdir(parents=True)
        shutil.copyfile(scripts_src / "teamctl.py", scripts_dst / "teamctl.py")
        vendored_src = scripts_src / "core" / "teamcraft"
        vendored_dst = scripts_dst / "core" / "teamcraft"
        if vendored_src.exists():
            shutil.copytree(vendored_src, vendored_dst,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            canonical_src = SCRIPT.parents[4] / "teamcraft"
            for path in sorted(canonical_src.rglob("*.py")):
                relative = path.relative_to(canonical_src)
                if ("__pycache__" in relative.parts or "api" in relative.parts
                        or path.suffix in {".pyc", ".pyo"}):
                    continue
                target = vendored_dst / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)

        # Canonical tree == vendored tree == manifest: a consistent checkout.
        cls.canonical = cls.checkout / "teamcraft"
        shutil.copytree(vendored_dst, cls.canonical,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.core_dir = scripts_dst / "core"
        write_manifest(cls.core_dir, digest_map(vendored_dst))
        # Source-checkout detection markers.
        (cls.checkout / "scripts").mkdir()
        (cls.checkout / "scripts" / "install.sh").write_text(
            "#!/usr/bin/env bash\n# fixture marker\n", encoding="utf-8")

        cls.cli = scripts_dst / "teamctl.py"
        cls.canonical_probe = cls.canonical / "clock.py"
        cls.manifest_path = cls.core_dir / MANIFEST_NAME

    def run_cli(self, extra_env=None):
        env = {"PATH": os.defpath, "HOME": str(self.base)}
        env.update(extra_env or {})
        return subprocess.run(
            [sys.executable, str(self.cli), "--help"],
            cwd=str(self.checkout), env=env, text=True,
            capture_output=True, check=False, timeout=120,
        )

    def test_consistent_checkout_is_silent(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage", result.stdout.lower())
        self.assertNotIn("WARNING", result.stderr)
        self.assertNotIn("WARNING", result.stdout)

    def test_drifted_canonical_tree_warns_and_continues(self):
        original = self.canonical_probe.read_bytes()
        self.addCleanup(self.canonical_probe.write_bytes, original)
        self.canonical_probe.write_bytes(original + b"\n# local drift\n")

        result = self.run_cli()
        self.assertEqual(result.returncode, 0,
                         f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        self.assertIn("usage", result.stdout.lower())
        self.assertIn("WARNING", result.stderr)
        self.assertIn(REFRESH_COMMAND, result.stderr)
        self.assertNotIn("WARNING", result.stdout,
                         "stdout (CLI output surface) must stay clean")

    def test_new_canonical_module_warns_as_missing_from_bundle(self):
        # A module added to ./teamcraft without refreshing the bundle shows
        # up as "missing" from the vendored copy; the CLI still runs because
        # the existing bundle stays importable.  The probe name is chosen so
        # it can never collide with a bundled module (this suite runs both in
        # a source checkout and inside an installed target).
        extra = self.canonical / "_p03_drift_probe.py"
        extra.write_text("DRIFT_PROBE = True\n", encoding="utf-8")
        self.addCleanup(extra.unlink)

        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING", result.stderr)
        self.assertIn("1 missing", result.stderr)
        self.assertIn(REFRESH_COMMAND, result.stderr)

    def test_missing_manifest_warns(self):
        backup = self.base / "manifest.backup"
        shutil.move(str(self.manifest_path), str(backup))
        self.addCleanup(shutil.move, str(backup), str(self.manifest_path))

        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING", result.stderr)
        self.assertIn(MANIFEST_NAME, result.stderr)

    def test_strict_mode_refuses_to_start(self):
        original = self.canonical_probe.read_bytes()
        self.addCleanup(self.canonical_probe.write_bytes, original)
        self.canonical_probe.write_bytes(original + b"\n# local drift\n")

        result = self.run_cli({"TEAMCRAFT_STRICT_CORE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("ERROR", result.stderr)
        self.assertIn(REFRESH_COMMAND, result.stderr)

    def test_disable_switch_restores_silence(self):
        original = self.canonical_probe.read_bytes()
        self.addCleanup(self.canonical_probe.write_bytes, original)
        self.canonical_probe.write_bytes(original + b"\n# local drift\n")

        result = self.run_cli({"TEAMCRAFT_DISABLE_CORE_CHECK": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_installed_project_without_source_tree_is_unaffected(self):
        # Simulate an installed project: no ./teamcraft source tree (the
        # bundle is stale at the same time), so the guard must stay silent.
        original = self.canonical_probe.read_bytes()
        self.addCleanup(self.canonical_probe.write_bytes, original)
        self.canonical_probe.write_bytes(original + b"\n# local drift\n")
        hidden = self.base / "teamcraft.hidden"
        shutil.move(str(self.canonical), str(hidden))
        self.addCleanup(shutil.move, str(hidden), str(self.canonical))

        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "",
                         "installed projects must never see the guard")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()