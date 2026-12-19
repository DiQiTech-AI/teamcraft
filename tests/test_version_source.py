"""P1.5 single-version-source-of-truth contract tests.

Pins that exactly one version value is reported everywhere:

* ``pyproject.toml`` ``[project].version`` is the canonical source in a
  source checkout (the module must not edit pyproject — it reads it);
* ``teamcraft._version.APP_VERSION`` resolves from it (installed wheels use
  ``importlib.metadata`` with an offline fallback constant);
* ``teamcraft.storage.APP_VERSION`` and ``teamcraft.APP_VERSION`` are that
  same resolved object — not merely equal strings;
* ``create_app().version`` (FastAPI) is that same value;
* ``teamcraft/_version.py`` is standalone: pure stdlib, zero imports from the
  rest of the package (no import cycle), no side effects at import time, and
  its resolution branches stay offline and never crash.

All databases/paths touched here are temporary; the repository's real files
are only read, never written.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import teamcraft
import teamcraft._version as version_module
import teamcraft.storage as storage_module

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"


def _pyproject_version() -> str:
    """Independently extract ``[project].version`` from ``pyproject.toml``.

    Deliberately does NOT reuse ``teamcraft._version``: the test must prove
    the module agrees with the canonical file, not with itself.
    """

    try:
        import tomllib

        with PYPROJECT_PATH.open("rb") as handle:
            data = tomllib.load(handle)
        return str(data["project"]["version"])
    except ModuleNotFoundError:
        pass  # Python 3.10 has no tomllib; fall back to a line scan.

    in_project = False
    for line in PYPROJECT_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_project = stripped == "[project]"
            continue
        if in_project:
            match = re.match(r'version\s*=\s*"([^"]+)"', stripped)
            if match:
                return match.group(1)
    raise AssertionError("pyproject.toml has no [project].version")


class VersionSourceOfTruthTests(unittest.TestCase):
    """The canonical pyproject value is what the whole package reports."""

    def test_pyproject_version_equals_every_reported_version(self) -> None:
        canonical = _pyproject_version()
        self.assertEqual(version_module.APP_VERSION, canonical)
        self.assertEqual(storage_module.APP_VERSION, canonical)
        self.assertEqual(teamcraft.APP_VERSION, canonical)
        # One resolved constant, not three hand-mirrored literals.
        self.assertIs(storage_module.APP_VERSION, version_module.APP_VERSION)
        self.assertIs(teamcraft.APP_VERSION, version_module.APP_VERSION)

    def test_fastapi_app_version_matches_single_source(self) -> None:
        try:
            from teamcraft.api.app import create_app
        except Exception as exc:  # noqa: BLE001 — any import failure here
            # means the API extra is unavailable; skip rather than fail.
            self.skipTest(f"FastAPI unavailable: {exc}")
        app = create_app()
        self.assertEqual(app.version, version_module.APP_VERSION)
        self.assertIs(app.version, version_module.APP_VERSION)

    def test_resolve_version_is_deterministic(self) -> None:
        # Re-resolution reads the same canonical source and must agree.
        self.assertEqual(version_module.resolve_version(), version_module.APP_VERSION)
        self.assertEqual(version_module.resolve_version(), version_module.APP_VERSION)

    def test_package_docstring_drops_stale_m1_wording(self) -> None:
        doc = teamcraft.__doc__ or ""
        self.assertNotIn("no production cutover", doc)
        self.assertNotIn("state.json", doc)
        self.assertNotIn("teamctl.py", doc)


class ResolutionBranchTests(unittest.TestCase):
    """Each resolver branch behaves offline, in priority order."""

    def test_pyproject_text_plain_and_robust_variants(self) -> None:
        self.assertEqual(
            version_module._version_from_pyproject_text(
                '[project]\nname = "teamcraft"\nversion = "1.2.3"\n'
            ),
            "1.2.3",
        )
        # Single quotes, extra whitespace, inline comment, decoy keys that
        # merely contain the word "version", and later tables carrying a
        # forbidden version key that must never win.
        text = (
            "# leading comment\n"
            "[build-system]\nrequires = [\"setuptools>=68\"]\n\n"
            "[project]\n"
            "name = \"teamcraft\"  # inline comment\n"
            "requires-python = \">=3.10\"\n"
            "dynamic = [\"version\"]\n"
            "version    =   '9.8.7'   # canonical\n"
            "[project.optional-dependencies]\ntest = [\"pytest>=8\"]\n"
            "[tool.setuptools]\nversion = \"0.0.0-forbidden\"\n"
        )
        self.assertEqual(version_module._version_from_pyproject_text(text), "9.8.7")

    def test_pyproject_text_rejects_missing_table_or_key(self) -> None:
        with self.assertRaises(ValueError):
            version_module._version_from_pyproject_text("[tool.x]\nfoo = 1\n")
        with self.assertRaises(ValueError):
            version_module._version_from_pyproject_text(
                '[project]\nname = "teamcraft"\nrequires-python = ">=3.10"\n'
            )
        with self.assertRaises(ValueError):
            version_module._version_from_pyproject_text(
                '[project]\nversion = ["not", "a", "string"]\n'
            )

    def test_source_checkout_branch_reads_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            (fake_root / "pyproject.toml").write_text(
                '[project]\nname = "teamcraft"\nversion = "4.5.6"\n',
                encoding="utf-8",
            )
            with mock.patch.object(
                version_module, "_package_root", return_value=fake_root
            ):
                self.assertEqual(version_module.resolve_version(), "4.5.6")

    def test_installed_distribution_branch_uses_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)  # no pyproject.toml -> wheel-like layout
            with mock.patch.object(
                version_module, "_package_root", return_value=fake_root
            ), mock.patch.object(
                version_module, "_version_from_metadata", return_value="7.7.7"
            ):
                self.assertEqual(version_module.resolve_version(), "7.7.7")

    def test_offline_fallback_when_nothing_resolves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            with mock.patch.object(
                version_module, "_package_root", return_value=fake_root
            ), mock.patch.object(
                version_module, "_version_from_metadata", return_value=None
            ):
                self.assertEqual(
                    version_module.resolve_version(), version_module.FALLBACK_VERSION
                )
                self.assertEqual(version_module.FALLBACK_VERSION, "0.2.1")

    def test_broken_pyproject_falls_through_instead_of_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            (fake_root / "pyproject.toml").write_text(
                "totally not toml [[[ \n", encoding="utf-8"
            )
            with mock.patch.object(
                version_module, "_package_root", return_value=fake_root
            ), mock.patch.object(
                version_module, "_version_from_metadata", return_value=None
            ):
                self.assertEqual(
                    version_module.resolve_version(), version_module.FALLBACK_VERSION
                )

    def test_metadata_lookup_is_offline_safe(self) -> None:
        from importlib import metadata

        with mock.patch.object(
            metadata,
            "version",
            side_effect=metadata.PackageNotFoundError("teamcraft"),
        ):
            self.assertIsNone(version_module._version_from_metadata("teamcraft"))
        with mock.patch.object(metadata, "version", return_value="  3.2.1  "):
            self.assertEqual(
                version_module._version_from_metadata("teamcraft"), "3.2.1"
            )
        with mock.patch.object(metadata, "version", return_value=""):
            self.assertIsNone(version_module._version_from_metadata("teamcraft"))


class StandaloneModuleTests(unittest.TestCase):
    """``_version.py`` stays standalone: no cycle, no import side effects."""

    def test_module_file_loads_without_any_teamcraft_imports_or_writes(self) -> None:
        # Fresh interpreter with an empty temp CWD: executing the module file
        # standalone must pull in zero teamcraft modules (no cycle possible),
        # write nothing, print nothing but the resolved version, and resolve
        # the canonical pyproject value.
        script = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location("
            f"'_version_probe', {str(Path(version_module.__file__).resolve())!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "before = set(sys.modules)\n"
            "spec.loader.exec_module(mod)\n"
            "leaked = sorted(\n"
            "    name for name in set(sys.modules) - before\n"
            "    if name == 'teamcraft' or name.startswith('teamcraft.')\n"
            ")\n"
            "assert not leaked, leaked\n"
            "assert mod.resolve_version() == mod.APP_VERSION\n"
            "print(mod.APP_VERSION)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), version_module.APP_VERSION)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_real_import_chain_is_cycle_free(self) -> None:
        # A fresh interpreter importing the real package chain must succeed
        # (no circular import) and report the canonical version.
        script = (
            "import teamcraft._version as v\n"
            "import teamcraft.storage as s\n"
            "import teamcraft as t\n"
            "assert v.APP_VERSION is s.APP_VERSION is t.APP_VERSION\n"
            "print(v.APP_VERSION)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), version_module.APP_VERSION)

    def test_module_uses_only_stdlib_imports(self) -> None:
        # Guard the "pure stdlib, no package imports" contract at the source
        # level so future edits cannot silently reintroduce a cycle.
        source = Path(version_module.__file__).read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                self.assertFalse(
                    stripped.startswith(("from .", "from teamcraft", "import teamcraft")),
                    f"_version.py must not import from the package: {stripped!r}",
                )


if __name__ == "__main__":
    unittest.main()
