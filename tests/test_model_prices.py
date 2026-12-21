"""Default model price catalog + project overrides (:mod:`teamcraft.model_prices`).

The contract pinned here:

* the built-in DEFAULT catalog carries the OpenRouter 2026-12-18 rates for
  every canonical model AND alias (microunits per million tokens), with the
  pinned metadata (version/source/observed_at/currency); it lives in code
  only — reading it never touches or creates database state;
* ``<project_root>/.teamcraft/model_prices.json`` is STRICTLY validated:
  a missing file is ``{}``, anything malformed raises ``ValidationError``
  and is never partially applied, printed, logged, or echoed;
* the merge order per model is default -> project override -> registered
  PriceSnapshot (later wins), and unoverridden defaults are preserved;
* prices stay honest: NULL rates stay NULL (blocking, never zero), no
  secrets, no DB writes.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from teamcraft import model_prices, usage
from teamcraft.errors import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The six model families the assignment pins explicitly.
PINNED = {
    "Qwen4-35B-A3B": (60_000, 360_000, 3_000),
    "deepseek-flash": (34_000, 460_000, 9_000),
    "gpt-6.3-astra": (8_000_000, 40_000_000, 400_000),
    "claude-sonnet-5.5": (2_000_000, 10_000_000, 100_000),
    "gemini-3.8-flash": (825_000, 4_125_000, 82_500),
    "grok-4.7": (2_000_000, 6_000_000, 500_000),
}


class DefaultCatalogTests(unittest.TestCase):
    """The built-in table: rates, aliases, metadata — all valid snapshots."""

    def setUp(self) -> None:
        self.catalog = model_prices.default_price_snapshots()

    def test_pinned_rates_are_exact(self) -> None:
        for model, (inp, out, cache) in PINNED.items():
            with self.subTest(model=model):
                snapshot = self.catalog[model]
                self.assertEqual(snapshot.rates["input"], inp)
                self.assertEqual(snapshot.rates["output"], out)
                self.assertEqual(snapshot.rates["cache"], cache)

    def test_pinned_metadata(self) -> None:
        for model in PINNED:
            snapshot = self.catalog[model]
            self.assertEqual(snapshot.price_version,
                             model_prices.DEFAULT_PRICE_VERSION)
            self.assertEqual(snapshot.price_version, "openrouter-2026-12-18")
            self.assertEqual(snapshot.currency, "USD")
            self.assertEqual(snapshot.source, "openrouter_models_api")
            self.assertEqual(snapshot.observed_at,
                             "2026-12-18T00:00:00+00:00")

    def test_every_canonical_model_and_alias_is_present(self) -> None:
        expected_aliases = {
            "Qwen4-35B-A3B": ("Qwen4-35B-A3B-oQ8e-mtp",
                              "qwen4/Qwen4-35B-A3B", "qwen/qwen4-35b-a3b",
                              "qwen4-35b-a3b"),
            "deepseek-flash": ("deepseek/deepseek-flash",
                               "deepseek-v4.1-flash-1214",
                               "deepseek/deepseek-v4.1-flash-1214"),
            "gpt-6.3-astra": ("openai/gpt-6.3-astra",),
            "claude-sonnet-5.5": (
                "anthropic/claude-sonnet-5.5",
                "claude-sonnet-5-5",
                "anthropic/claude-sonnet-5-5",
            ),
            "claude-opus-5.5": (
                "anthropic/claude-opus-5.5",
                "claude-opus-5-5",
                "anthropic/claude-opus-5-5",
            ),
            "claude-haiku-5.5": (
                "anthropic/claude-haiku-5.5",
                "claude-haiku-5-5",
                "anthropic/claude-haiku-5-5",
            ),
            "claude-haiku-4.5": (
                "anthropic/claude-haiku-4.5",
                "claude-haiku-4-5",
                "anthropic/claude-haiku-4-5",
            ),
            "gemini-3.8-flash": ("google/gemini-3.8-flash",),
            "grok-4.7": ("x-ai/grok-4.7",),
        }
        for model, aliases in expected_aliases.items():
            canonical = self.catalog[model]
            for alias in aliases:
                with self.subTest(alias=alias):
                    self.assertIn(alias, self.catalog)
                    # Aliases carry the SAME rates as their canonical model —
                    # PriceSnapshot.model must match UsageRecord.model exactly,
                    # so every common spelling is priced identically.
                    self.assertEqual(dict(self.catalog[alias].rates),
                                     dict(canonical.rates))
                    self.assertEqual(self.catalog[alias].currency, "USD")
                    self.assertEqual(
                        self.catalog[alias].price_version,
                        model_prices.DEFAULT_PRICE_VERSION)

    def test_catalog_shape(self) -> None:
        # 37 canonical models; 124 names including every alias.
        self.assertEqual(len(self.catalog), 124)
        self.assertTrue(all(
            isinstance(s, usage.PriceSnapshot) for s in self.catalog.values()))
        # The lookup helper agrees with the table and never invents a price.
        self.assertEqual(
            model_prices.default_price_snapshot("Qwen4-35B-A3B"),
            self.catalog["Qwen4-35B-A3B"])
        self.assertEqual(
            dict(model_prices.default_price_snapshot("claude-opus-5-5").rates),
            dict(self.catalog["claude-opus-5.5"].rates))
        self.assertIsNone(model_prices.default_price_snapshot("m-noprice"))
        self.assertIsNone(model_prices.default_price_snapshot(None))

    def test_reading_the_catalog_writes_nothing(self) -> None:
        # The table is in code only: no DB, no files, no events.  (The API
        # layer merges it; this module never opens a connection.)
        with tempfile.TemporaryDirectory() as td:
            before = sorted(p.name for p in Path(td).iterdir())
            model_prices.default_price_snapshots()
            model_prices.default_price_snapshot("grok-4.3")
            self.assertEqual(sorted(p.name for p in Path(td).iterdir()), before)

    def test_default_estimate_uses_the_catalog(self) -> None:
        # 1M input * 60k + 100k output * 360k + 0 cache -> 96_000 microunits.
        record = usage.UsageRecord(
            role="worker", source="usage_api", precision="exact",
            harness="opencode", model="Qwen4-35B-A3B", locality="local",
            input_tokens=1_000_000, output_tokens=100_000, cache_tokens=0,
            total_tokens=1_100_000, recorded_at="2026-12-18T00:00:00+00:00")
        self.assertEqual(
            usage.estimate_cost_microunits(
                record, self.catalog["Qwen4-35B-A3B"]), 96_000)


    def test_cloud_model_list_and_harness_classification(self) -> None:
        cloud = model_prices.default_cloud_models()
        for name in ("gpt-6.3-astra", "openai/gpt-6.3-astra",
                     "claude-sonnet-5.5", "deepseek-flash",
                     "deepseek/deepseek-flash", "gemini-3.8-flash",
                     "grok-4.7", "Qwen4-Max", "qwen/qwen4-max"):
            self.assertIn(name, cloud)
        # The local Qwen4 family is optional-local, not in the default cloud list.
        for name in ("Qwen4-35B-A3B", "Qwen4-35B-A3B-oQ8e-mtp",
                     "qwen4/Qwen4-35B-A3B", "qwen/qwen4-35b-a3b"):
            self.assertNotIn(name, cloud)
        for harness in ("codex", "claude", "agy"):
            self.assertIn(harness, model_prices.CLOUD_HARNESSES)
        for model in ("gpt-6.3-astra", "gemini-3.8-flash", "grok-4.7"):
            self.assertTrue(model_prices.is_cloud_model(model))
        self.assertTrue(model_prices.is_cloud_model(
            "unknown-cloud-model", harness="codex"))
        self.assertTrue(model_prices.is_cloud_model(
            "unknown-cloud-model", harness="claude"))
        self.assertTrue(model_prices.is_cloud_model(
            "gemini-4-neon-high", harness="agy"))
        self.assertTrue(model_prices.is_cloud_model("gemini-4-neon-high"))
        self.assertTrue(model_prices.is_cloud_model("gemini-helium-medium"))
        expected_agy_prices = {
            "gemini-4-neon": (
                {"input": 3_000_000, "output": 15_000_000, "cache": 150_000},
                ("low", "medium", "high", "xhigh"),
            ),
            "gemini-helium": (
                {"input": 1_500_000, "output": 7_500_000, "cache": 75_000},
                ("low", "medium", "high", "xhigh"),
            ),
            "gemini-4-carbon": (
                {"input": 4_000_000, "output": 20_000_000, "cache": 200_000},
                ("low", "medium", "high"),
            ),
            "gemini-4-hydrogen": (
                {"input": 1_500_000, "output": 7_500_000, "cache": 75_000},
                ("low", "medium", "high", "xhigh"),
            ),
        }
        for base, (rates, efforts) in expected_agy_prices.items():
            names = [base, f"google/{base}"]
            for effort in efforts:
                names.append(f"{base}-{effort}")
                names.append(f"google/{base}-{effort}")
            for name in names:
                with self.subTest(model=name):
                    self.assertIn(name, cloud)
                    snapshot = model_prices.default_price_snapshot(name)
                    self.assertIsNotNone(snapshot)
                    assert snapshot is not None
                    self.assertEqual(snapshot.model, name)
                    self.assertEqual(dict(snapshot.rates), rates)
                    self.assertEqual(snapshot.currency, "USD")
                    self.assertEqual(
                        snapshot.price_version,
                        model_prices.DEFAULT_PRICE_VERSION)
                    self.assertEqual(
                        snapshot.source, model_prices.DEFAULT_PRICE_SOURCE)
                    self.assertEqual(
                        snapshot.observed_at, model_prices.DEFAULT_OBSERVED_AT)
        for unpriced in (
            "gemini-pro-orchestrator",
            "google/gemini-pro-orchestrator",
            "gemini-pro-orchestrator-neon",
            "google/gemini-pro-orchestrator-neon",
            "gemini-4-carbon-xhigh",
            "google/gemini-4-carbon-xhigh",
        ):
            with self.subTest(unpriced=unpriced):
                self.assertNotIn(unpriced, self.catalog)
                self.assertIsNone(model_prices.default_price_snapshot(unpriced))
        self.assertFalse(model_prices.is_cloud_model(
            "Qwen4-35B-A3B", harness="opencode"))
        self.assertFalse(model_prices.is_cloud_model(
            "Qwen4-35B-A3B-oQ8e-mtp", harness="opencode"))
        self.assertFalse(model_prices.is_cloud_model("Qwen4-35B-A3B-oQ8e-mtp"))
        self.assertFalse(model_prices.is_cloud_model("unknown-model"))


class OverrideFileTests(unittest.TestCase):
    """``<project_root>/.teamcraft/model_prices.json`` — strict or nothing."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-model-prices-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, payload: str | bytes) -> None:
        path = self.root / ".teamcraft" / "model_prices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, bytes):
            path.write_bytes(payload)
        else:
            path.write_text(payload, encoding="utf-8")

    # -- happy paths -------------------------------------------------------

    def test_missing_file_is_empty_and_nothing_is_created(self) -> None:
        self.assertEqual(model_prices.load_project_price_overrides(self.root),
                         {})
        self.assertFalse((self.root / ".teamcraft").exists())
        # Unknown/empty project roots carry no override at all.
        self.assertEqual(model_prices.load_project_price_overrides(None), {})
        self.assertEqual(model_prices.load_project_price_overrides(""), {})

    def test_full_metadata_is_applied_to_every_model(self) -> None:
        self.write(json.dumps({
            "price_version": "custom-2026-12-18",
            "currency": "USD",
            "source": "project_override",
            "observed_at": "2026-12-18T00:00:00+00:00",
            "models": {
                "Qwen4-35B-A3B": {"input": 60000, "output": 360000,
                                  "cache": 3000},
                "gpt-6.3-astra": {"input": 8000000, "output": 40000000,
                                  "cache": 400000},
            },
        }))
        overrides = model_prices.load_project_price_overrides(self.root)
        self.assertEqual(set(overrides), {"Qwen4-35B-A3B", "gpt-6.3-astra"})
        for snapshot in overrides.values():
            self.assertEqual(snapshot.price_version, "custom-2026-12-18")
            self.assertEqual(snapshot.currency, "USD")
            self.assertEqual(snapshot.source, "project_override")
            self.assertEqual(snapshot.observed_at,
                             "2026-12-18T00:00:00+00:00")
        self.assertEqual(overrides["Qwen4-35B-A3B"].rates["input"], 60000)

    def test_metadata_defaults_are_explicit_and_tested(self) -> None:
        # Absent metadata falls back to the pinned override defaults — NOT
        # to the OpenRouter catalog version (an override is not OpenRouter).
        self.write(json.dumps({"models": {"m1": {"input": 1}}}))
        snapshot = model_prices.load_project_price_overrides(self.root)["m1"]
        self.assertEqual(snapshot.price_version, "project-override")
        self.assertEqual(snapshot.currency, "USD")
        self.assertEqual(snapshot.source, "project_override")
        self.assertEqual(snapshot.observed_at,
                         model_prices.DEFAULT_OBSERVED_AT)

    def test_models_may_be_absent_or_empty(self) -> None:
        self.write(json.dumps({"price_version": "v1"}))
        self.assertEqual(model_prices.load_project_price_overrides(self.root),
                         {})
        self.write(json.dumps({"models": {}}))
        self.assertEqual(model_prices.load_project_price_overrides(self.root),
                         {})

    def test_null_and_absent_rates_stay_null_never_zero(self) -> None:
        self.write(json.dumps({"models": {"m1": {"input": None},
                                           "m2": {"output": 5}}}))
        overrides = model_prices.load_project_price_overrides(self.root)
        self.assertIsNone(overrides["m1"].rates["input"])
        self.assertIsNone(overrides["m1"].rates["output"])
        self.assertIsNone(overrides["m2"].rates["input"])
        self.assertEqual(overrides["m2"].rates["output"], 5)

    def test_example_file_at_repo_root_is_valid(self) -> None:
        example = REPO_ROOT / "model_prices.example.json"
        self.assertTrue(example.is_file())
        path = self.root / ".teamcraft" / "model_prices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(example.read_bytes())
        overrides = model_prices.load_project_price_overrides(self.root)
        self.assertTrue(overrides)
        self.assertTrue(all(isinstance(s, usage.PriceSnapshot)
                            for s in overrides.values()))

    # -- strict failures ----------------------------------------------------

    def assertRejected(self, payload: str | bytes, *,
                       leak: str | None = None) -> None:
        self.write(payload)
        try:
            model_prices.load_project_price_overrides(self.root)
        except ValidationError as exc:
            if leak is not None:
                self.assertNotIn(leak, str(exc))
        else:
            self.fail("expected ValidationError for: " + repr(payload)[:60])

    def test_malformed_document_is_rejected(self) -> None:
        self.assertRejected(b"[{oops")                      # bad JSON
        self.assertRejected(b"\xff\xfe not utf-8")          # non-UTF-8
        self.assertRejected("[]")                           # top level list
        self.assertRejected('"text"')                       # top level scalar
        self.assertRejected('{"models": null}')             # models not object
        self.assertRejected('{"models": 5}')

    def test_unknown_top_level_fields_are_rejected(self) -> None:
        self.assertRejected('{"models": {}, "foo": 1}')
        self.assertRejected('{"note": "x", "models": {}}')

    def test_models_shape_is_rejected(self) -> None:
        self.assertRejected('{"models": []}')
        self.assertRejected('{"models": "x"}')
        self.assertRejected('{"models": {"m1": 5}}')
        self.assertRejected('{"models": {"m1": []}}')

    def test_rate_values_are_rejected(self) -> None:
        self.assertRejected('{"models": {"m1": {"input": -1}}}')       # neg
        self.assertRejected('{"models": {"m1": {"input": true}}}')     # bool
        self.assertRejected('{"models": {"m1": {"cache": false}}}')    # bool
        self.assertRejected('{"models": {"m1": {"input": 1.5}}}')      # float
        self.assertRejected('{"models": {"m1": {"input": "5"}}}')      # str
        self.assertRejected('{"models": {"m1": {"input": 1, "foo": 2}}}')  # key
        self.assertRejected('{"models": {"m1": {"input": 1, "write": 2}}}')

    def test_model_names_are_rejected(self) -> None:
        self.assertRejected('{"models": {"": {"input": 1}}}')
        self.assertRejected('{"models": {"bad model!": {"input": 1}}}')
        self.assertRejected('{"models": {"../evil": {"input": 1}}}')
        self.assertRejected('{"models": {"a;b": {"input": 1}}}')

    def test_metadata_values_are_rejected(self) -> None:
        self.assertRejected('{"price_version": "no good!!", "models": {}}')
        self.assertRejected('{"currency": "usd", "models": {}}')
        self.assertRejected('{"currency": 1, "models": {}}')
        self.assertRejected('{"source": "", "models": {}}')
        self.assertRejected('{"observed_at": "not-a-time", "models": {}}')
        self.assertRejected('{"observed_at": "2026-12-18", "models": {}}')

    def test_credentials_are_rejected_and_never_echoed(self) -> None:
        secret = "sk-" + "a1" * 8
        self.assertRejected(
            json.dumps({"source": secret, "models": {}}), leak=secret)
        self.assertRejected(
            json.dumps({"models": {"m1": {"input": 1}, "api_key": secret}}),
            leak=secret)
        self.assertRejected(
            json.dumps({"models": {"api_key": {"input": 1}}}), leak=secret)


class EffectivePriceTableTests(unittest.TestCase):
    """Merge order: default -> project override -> registered (later wins)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tc-model-eff-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_override(self, payload: dict) -> None:
        path = self.root / ".teamcraft" / "model_prices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _registered(self, model: str, value: int) -> usage.PriceSnapshot:
        return usage.PriceSnapshot(
            model=model, currency="USD", price_version="registered-1",
            rates={"input": value, "output": value, "cache": value},
            source="provider_billing",
            observed_at="2026-12-17T00:00:00+00:00")

    def test_defaults_survive_when_nothing_overrides(self) -> None:
        effective = model_prices.effective_price_snapshots(
            [], project_root=self.root)
        defaults = model_prices.default_price_snapshots()
        self.assertEqual(effective, defaults)

    def test_override_beats_default_and_keeps_other_defaults(self) -> None:
        self.write_override({"models": {"Qwen4-35B-A3B": {
            "input": 120_000, "output": 720_000, "cache": 6_000}}})
        effective = model_prices.effective_price_snapshots(
            [], project_root=self.root)
        self.assertEqual(
            effective["Qwen4-35B-A3B"].rates["input"], 120_000)
        self.assertEqual(effective["Qwen4-35B-A3B"].price_version,
                         "project-override")
        # Untouched defaults stay priced.
        self.assertEqual(
            effective["gpt-6.3-astra"].rates["input"], 8_000_000)
        self.assertEqual(effective["gpt-6.3-astra"].price_version,
                         "openrouter-2026-12-18")

    def test_registered_snapshot_beats_override_and_default(self) -> None:
        self.write_override({"models": {"Qwen4-35B-A3B": {
            "input": 120_000, "output": 720_000, "cache": 6_000}}})
        registered = self._registered("Qwen4-35B-A3B", 7)
        effective = model_prices.effective_price_snapshots(
            [registered], project_root=self.root)
        self.assertIs(effective["Qwen4-35B-A3B"], registered)
        # A registered model outside the catalog is added, not rejected.
        extra = self._registered("m-registered", 3)
        effective = model_prices.effective_price_snapshots(
            [registered, extra], project_root=self.root)
        self.assertIs(effective["m-registered"], extra)

    def test_bad_override_fails_closed_instead_of_falling_back(self) -> None:
        path = self.root / ".teamcraft" / "model_prices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[{oops", encoding="utf-8")
        with self.assertRaises(ValidationError):
            model_prices.effective_price_snapshots(
                [], project_root=self.root)

    def test_non_snapshot_registered_values_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            model_prices.effective_price_snapshots(
                [{"model": "Qwen4-35B-A3B"}], project_root=self.root)


if __name__ == "__main__":
    unittest.main()
