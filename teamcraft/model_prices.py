"""Default model price catalog + per-project overrides (read-only, no DB).

Why this module exists
----------------------
The savings panel needs a price for a local model before
:func:`teamcraft.usage.estimate_cost_microunits` can produce an ESTIMATE of
the avoided cloud cost.  Projects that never registered a
:class:`teamcraft.usage.PriceSnapshot` had no price at all, so the figure
stayed null.  This module supplies a small, dated DEFAULT catalog (built into
the code — never written to the database) plus an OPTIONAL per-project
override file, so a local model's estimate is available while every number
stays traceable to a versioned price and remains labelled ``estimated``.

Units and semantics
-------------------
All rates are **microunits per million tokens** (``1 USD = 1,000,000
microunits``; e.g. $8/M input = ``8_000_000``).  This matches
:class:`teamcraft.usage.PriceSnapshot` exactly: rates cover ``input`` /
``output`` / ``cache`` and each stays NULL when nobody published it (a NULL
rate blocks the estimate that needs it — it never becomes zero).  ``cache``
carries the ``input_cache_read`` rate; ``cache_write`` has no slot in
``PriceSnapshot`` and is intentionally not represented here.

Default catalog source
----------------------
``https://openrouter.ai/api/v1/models`` (OpenRouter Models API), fetched
2026-12-18 — see :data:`DEFAULT_CATALOG_URL` / :data:`DEFAULT_PRICE_VERSION`.
Every canonical model and every alias listed below gets its own
``PriceSnapshot`` (same rates), because ``PriceSnapshot.model`` must match
``UsageRecord.model`` EXACTLY and usage records carry both bare and
``provider/model`` spellings.  The table lives in this module only: reading
it never touches the database and never writes an event.

Project override file
---------------------
Path: ``<project_root>/.teamcraft/model_prices.json`` (the same ``.teamcraft``
directory that holds the route catalog).  Schema — strictly validated, closed
keys, nothing is partially applied:

.. code-block:: json

    {
      "price_version": "custom-2026-12-18",
      "currency": "USD",
      "source": "project_override",
      "observed_at": "2026-12-18T00:00:00+00:00",
      "models": {
        "Qwen4-35B-A3B": {"input": 60000, "output": 360000, "cache": 3000},
        "gpt-6.3-astra": {"input": 8000000, "output": 40000000, "cache": 400000}
      }
    }

* top level allows ONLY ``price_version`` / ``currency`` / ``source`` /
  ``observed_at`` / ``models``;
* ``models`` may be absent (treated as empty); when present it must be an
  object whose keys are safe model names and whose values contain ONLY the
  ``input`` / ``output`` / ``cache`` keys with non-negative-integer or null
  values (booleans are refused); a rate key that is absent becomes a NULL
  rate (honest unknown — it blocks the estimate, never defaults to zero);
* the four metadata keys are optional; when absent the override falls back to
  :data:`OVERRIDE_PRICE_VERSION` / :data:`DEFAULT_CURRENCY` /
  :data:`OVERRIDE_SOURCE` / :data:`DEFAULT_OBSERVED_AT`;
* ANY problem — missing file is the only soft case (returns ``{}``), while a
  malformed file, bad schema, negative/bool/float rate, unsafe model name, or
  credential-shaped content raises :class:`teamcraft.errors.ValidationError`.
  The file's contents are never printed, logged, or echoed in error text.

Override order
--------------
:func:`effective_price_snapshots` merges, per model (later wins):

1. the built-in DEFAULT catalog (:func:`default_price_snapshots`);
2. the project override file (:func:`load_project_price_overrides`);
3. the project's REGISTERED ``PriceSnapshot`` events (the newest registered
   snapshot per model — a durable registration is the strongest authority).

Defaults that nothing overrides are preserved, so the merged table stays
complete.  A corrupt override file raises instead of silently falling back —
callers (the query API savings panel) treat that as fail-closed: pricing
becomes UNAVAILABLE (``snapshot_error`` + reasons) while token facts keep
serving.  A ready-to-copy example lives at ``model_prices.example.json`` in
the repository root.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Mapping

from .errors import ValidationError
from .usage import (
    PRICE_RATE_KEYS,
    PriceSnapshot,
    _CURRENCY,
    _SAFE_PRICE_VERSION,
    _nullable_int,
    _parse_time,
    _reject_secrets,
    _safe_name,
)

#: Default catalog metadata (OpenRouter Models API, fetched 2026-12-18).
DEFAULT_PRICE_VERSION = "openrouter-2026-12-18"
DEFAULT_PRICE_SOURCE = "openrouter_models_api"
DEFAULT_OBSERVED_AT = "2026-12-18T00:00:00+00:00"
DEFAULT_CURRENCY = "USD"
DEFAULT_CATALOG_URL = "https://openrouter.ai/api/v1/models"

#: Override-file metadata defaults (used when the file omits them).
OVERRIDE_PRICE_VERSION = "project-override"
OVERRIDE_SOURCE = "project_override"

#: File name of the override catalog inside ``<project_root>/.teamcraft``.
OVERRIDE_FILENAME = "model_prices.json"

#: Closed top-level schema of the override file.
_OVERRIDE_TOP_KEYS = frozenset(
    {"price_version", "currency", "source", "observed_at", "models"})

#: Harnesses that are cloud by definition: every token from these harnesses
#: is a cloud token regardless of the provider spelling.
CLOUD_HARNESSES = frozenset({"codex", "claude", "agy"})

#: Local model canonical names deliberately NOT in the default cloud list
#: (their aliases are excluded too).  They stay local only through an
#: explicit project route-catalog local entry, so a missing/broken catalog
#: keeps them unknown instead of assuming cloud.
_LOCAL_MODEL_EXCLUSIONS = frozenset({"Qwen4-35B-A3B"})
#: Closed per-model rate schema (mirrors :data:`usage.PRICE_RATE_KEYS`).
_RATE_KEYS = frozenset({"input", "output", "cache"})

#: Canonical model -> ((input, output, cache) microunits per M tokens,
#: aliases).  Every name below (canonical + aliases) becomes a PriceSnapshot
#: with identical rates; aliases cover the spellings usage records carry.
_DEFAULT_RATES: Mapping[str, tuple[tuple[int, int, int], tuple[str, ...]]] = {
    # -- openai ---------------------------------------------------------
    "gpt-6.3-astra": ((8_000_000, 40_000_000, 400_000),
                      ("openai/gpt-6.3-astra",)),
    "gpt-6-astra": ((10_000_000, 50_000_000, 1_000_000),
                    ("openai/gpt-6-astra",)),
    "gpt-6.2-astra": ((8_000_000, 40_000_000, 400_000),
                      ("openai/gpt-6.2-astra",)),
    "gpt-6.2-sol": ((2_000_000, 10_000_000, 100_000),
                    ("openai/gpt-6.2-sol",)),
    "gpt-6-sol": ((2_000_000, 10_000_000, 200_000),
                  ("openai/gpt-6-sol",)),
    "gpt-6-luna": ((100_000, 500_000, 10_000),
                   ("openai/gpt-6-luna",)),
    "gpt-6.1-terra": ((1_000_000, 5_000_000, 50_000),
                      ("openai/gpt-6.1-terra",)),
    "gpt-6.1-sol": ((2_000_000, 10_000_000, 100_000),
                    ("openai/gpt-6.1-sol",)),
    # -- anthropic ------------------------------------------------------
    "claude-fable-5.2": ((8_000_000, 40_000_000, 200_000),
                         ("anthropic/claude-fable-5.2",)),
    "claude-mythos-5.2": ((8_000_000, 40_000_000, 200_000),
                          ("anthropic/claude-mythos-5.2",)),
    "claude-mythos-5.1": ((10_000_000, 50_000_000, 250_000),
                          ("anthropic/claude-mythos-5.1",)),
    "claude-mythos-5": ((10_000_000, 50_000_000, 1_000_000),
                        ("anthropic/claude-mythos-5",)),
    "claude-haiku-5.5": ((100_000, 500_000, 10_000),
                         ("anthropic/claude-haiku-5.5",
                          "claude-haiku-5-5",
                          "anthropic/claude-haiku-5-5")),
    "claude-sonnet-5.5": ((2_000_000, 10_000_000, 100_000),
                          ("anthropic/claude-sonnet-5.5",
                           "claude-sonnet-5-5",
                           "anthropic/claude-sonnet-5-5")),
    "claude-opus-5.5": ((4_000_000, 20_000_000, 200_000),
                        ("anthropic/claude-opus-5.5",
                         "claude-opus-5-5",
                         "anthropic/claude-opus-5-5")),
    "claude-sonnet-5": ((2_000_000, 10_000_000, 200_000),
                        ("anthropic/claude-sonnet-5",)),
    "claude-opus-5": ((5_000_000, 25_000_000, 500_000),
                      ("anthropic/claude-opus-5",)),
    "claude-haiku-4.5": ((1_000_000, 5_000_000, 100_000),
                         ("anthropic/claude-haiku-4.5",
                          "claude-haiku-4-5",
                          "anthropic/claude-haiku-4-5")),
    # -- deepseek -------------------------------------------------------
    "deepseek-flash": ((34_000, 460_000, 9_000),
                       ("deepseek/deepseek-flash",
                        "deepseek-v4.1-flash-1214",
                        "deepseek/deepseek-v4.1-flash-1214")),
    "deepseek-v4.1-flash": ((50_000, 480_000, 18_000),
                            ("deepseek/deepseek-v4.1-flash",)),
    "deepseek-v4-flash": ((90_000, 180_000, 18_000),
                          ("deepseek/deepseek-v4-flash",)),
    "deepseek-v4-flash-0731": ((60_000, 180_000, 15_000),
                               ("deepseek/deepseek-v4-flash-0731",)),
    "deepseek-v4-pro-0813": ((1_320_000, 3_960_000, 44_000),
                             ("deepseek/deepseek-v4-pro-0813",)),
    # -- qwen -----------------------------------------------------------
    "Qwen4-35B-A3B": ((60_000, 360_000, 3_000),
                      ("Qwen4-35B-A3B-oQ8e-mtp",
                       "qwen4/Qwen4-35B-A3B",
                       "qwen/qwen4-35b-a3b",
                       "qwen4-35b-a3b")),
    "Qwen4-Max": ((1_425_000, 4_275_000, 71_250),
                  ("qwen4-max", "qwen/qwen4-max", "qwen4/Qwen4-Max")),
    "Qwen3.8-Flash": ((150_000, 470_000, 16_000),
                      ("qwen/qwen3.8-flash", "qwen3.8-flash")),
    "Qwen3.8-27B": ((40_000, 1_350_000, 18_000),
                    ("qwen/qwen3.8-27b", "qwen3.8-27b")),
    "Qwen3.8-Max": ((2_000_000, 6_000_000, 250_000),
                    ("qwen/qwen3.8-max-0902", "qwen3.8-max-0902",
                     "Qwen3.8-Max-0902")),
    "Qwen3.8-Omni-Flash": ((150_000, 470_000, 16_000),
                           ("qwen/qwen3.8-omni-flash", "qwen3.8-omni-flash")),
    # -- google ---------------------------------------------------------
    # Gemini 4 / Helium Antigravity pricing retrieved 2026-12-19 via
    # search_web across official Vertex/Gemini/Antigravity/OpenRouter
    # sources; gemini-pro-orchestrator* intentionally left unpriced.
    "gemini-4-neon": ((3_000_000, 15_000_000, 150_000),
                      ("google/gemini-4-neon",
                       "gemini-4-neon-low",
                       "google/gemini-4-neon-low",
                       "gemini-4-neon-medium",
                       "google/gemini-4-neon-medium",
                       "gemini-4-neon-high",
                       "google/gemini-4-neon-high",
                       "gemini-4-neon-xhigh",
                       "google/gemini-4-neon-xhigh")),
    "gemini-helium": ((1_500_000, 7_500_000, 75_000),
                      ("google/gemini-helium",
                       "gemini-helium-low",
                       "google/gemini-helium-low",
                       "gemini-helium-medium",
                       "google/gemini-helium-medium",
                       "gemini-helium-high",
                       "google/gemini-helium-high",
                       "gemini-helium-xhigh",
                       "google/gemini-helium-xhigh")),
    "gemini-4-carbon": ((4_000_000, 20_000_000, 200_000),
                        ("google/gemini-4-carbon",
                         "gemini-4-carbon-low",
                         "google/gemini-4-carbon-low",
                         "gemini-4-carbon-medium",
                         "google/gemini-4-carbon-medium",
                         "gemini-4-carbon-high",
                         "google/gemini-4-carbon-high")),
    "gemini-4-hydrogen": ((1_500_000, 7_500_000, 75_000),
                          ("google/gemini-4-hydrogen",
                           "gemini-4-hydrogen-low",
                           "google/gemini-4-hydrogen-low",
                           "gemini-4-hydrogen-medium",
                           "google/gemini-4-hydrogen-medium",
                           "gemini-4-hydrogen-high",
                           "google/gemini-4-hydrogen-high",
                           "gemini-4-hydrogen-xhigh",
                           "google/gemini-4-hydrogen-xhigh")),
    "gemini-3.8-flash": ((825_000, 4_125_000, 82_500),
                         ("google/gemini-3.8-flash",)),
    "gemini-3.5-flash": ((1_500_000, 9_000_000, 150_000),
                         ("google/gemini-3.5-flash",)),
    # -- xai ------------------------------------------------------------
    "grok-4.7": ((2_000_000, 6_000_000, 500_000),
                 ("x-ai/grok-4.7",)),
    "grok-4.3": ((1_250_000, 2_500_000, 200_000),
                 ("x-ai/grok-4.3",)),
}


def _snapshot(model: str, rates: Mapping[str, int | None], *,
              currency: str, price_version: str, source: str,
              observed_at: str) -> PriceSnapshot:
    """One validated snapshot (PriceSnapshot is the single validator)."""

    return PriceSnapshot(
        model=model, currency=currency, price_version=price_version,
        rates={key: rates.get(key) for key in PRICE_RATE_KEYS},
        source=source, observed_at=observed_at)


def default_price_snapshots() -> dict[str, PriceSnapshot]:
    """The built-in default catalog: every canonical model AND alias.

    Returns a fresh ``{model_name: PriceSnapshot}`` mapping keyed by the exact
    ``UsageRecord.model`` spellings the aliases cover (all rates identical
    per family).  Metadata: :data:`DEFAULT_PRICE_VERSION`,
    :data:`DEFAULT_CURRENCY`, :data:`DEFAULT_PRICE_SOURCE`,
    :data:`DEFAULT_OBSERVED_AT`.  In-memory only — nothing is written to the
    database.
    """

    catalog: dict[str, PriceSnapshot] = {}
    for model, ((inp, out, cache), aliases) in _DEFAULT_RATES.items():
        rates = {"input": inp, "output": out, "cache": cache}
        for name in (model, *aliases):
            catalog[name] = _snapshot(
                name, rates, currency=DEFAULT_CURRENCY,
                price_version=DEFAULT_PRICE_VERSION,
                source=DEFAULT_PRICE_SOURCE, observed_at=DEFAULT_OBSERVED_AT)
    return catalog


def default_price_snapshot(model: str) -> PriceSnapshot | None:
    """Default snapshot for one exact model name, or None (never invented)."""

    if not isinstance(model, str):
        return None
    return default_price_snapshots().get(model)


def default_cloud_models() -> frozenset[str]:
    """The explicit default cloud-model list (canonical names AND aliases).

    Derived from the default price catalog (all entries are cloud-hosted
    OpenRouter models), excluding the local-only model family in
    ``_LOCAL_MODEL_EXCLUSIONS``.  Explicit project route-catalog ``local``
    entries still win over this list (see ``usage._locality_fallback_place``).
    """

    cloud: set[str] = set()
    for model, (_rates, aliases) in _DEFAULT_RATES.items():
        if model in _LOCAL_MODEL_EXCLUSIONS:
            continue
        cloud.add(model)
        cloud.update(aliases)
    return frozenset(cloud)


def is_cloud_model(model: str | None = None, *,
                   harness: str | None = None) -> bool:
    """Whether a usage record is a cloud model.

    True when the harness is a cloud harness (:data:`CLOUD_HARNESSES` — e.g.
    codex/claude) OR the model name is in :func:`default_cloud_models` (the
    explicit cloud model list).  Never guesses from arbitrary prefixes.
    """

    if harness in CLOUD_HARNESSES:
        return True
    if not isinstance(model, str) or not model:
        return False
    return model in default_cloud_models()


def override_path(project_root: str | Path) -> Path:
    """``<project_root>/.teamcraft/model_prices.json`` (the override file)."""

    return Path(str(project_root)) / ".teamcraft" / OVERRIDE_FILENAME


def load_project_price_overrides(
        project_root: str | Path | None) -> dict[str, PriceSnapshot]:
    """Strictly parse the project's override file into PriceSnapshots.

    A missing file (or an unknown/empty project root) returns ``{}`` — there
    is simply no override.  ANY other failure raises
    :class:`teamcraft.errors.ValidationError`: the file's contents are never
    partially applied, printed, logged, or echoed.
    """

    if project_root is None or str(project_root) == "":
        return {}
    path = override_path(project_root)
    try:
        if not path.is_file():
            return {}
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            "the project price override file is not valid UTF-8") from exc
    except OSError as exc:
        raise ValidationError(
            "the project price override file cannot be read") from exc
    try:
        document = json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(
            "the project price override file is not valid JSON") from exc
    if not isinstance(document, Mapping):
        raise ValidationError(
            "the project price override file must be a JSON object")
    # Credential-shaped keys/text anywhere in the document are refused before
    # anything else looks at it (same discipline as the route catalog).
    _reject_secrets(document, "model_prices_override")
    unknown = sorted(set(document) - _OVERRIDE_TOP_KEYS)
    if unknown:
        raise ValidationError(
            "the project price override file has unknown top-level field(s)")
    currency = document.get("currency", DEFAULT_CURRENCY)
    price_version = document.get("price_version", OVERRIDE_PRICE_VERSION)
    source = document.get("source", OVERRIDE_SOURCE)
    observed_at = document.get("observed_at", DEFAULT_OBSERVED_AT)
    if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        raise ValidationError("price override currency must be an ISO-4217"
                              " uppercase code")
    if not isinstance(price_version, str) or not _SAFE_PRICE_VERSION.fullmatch(
            price_version):
        raise ValidationError("price override price_version must be a bounded"
                              " safe identifier")
    _safe_name(source, "price override source")
    if not isinstance(observed_at, str):
        raise ValidationError("price override observed_at must be a string")
    _parse_time(observed_at, "price override observed_at")

    models = document.get("models", {})
    if not isinstance(models, Mapping):
        raise ValidationError("price override models must be a JSON object")
    snapshots: dict[str, PriceSnapshot] = {}
    for key, value in models.items():
        _safe_name(key, "price override model")
        if not isinstance(value, Mapping):
            raise ValidationError(
                "price override model rates must be a JSON object")
        rate_unknown = sorted(set(value) - _RATE_KEYS)
        if rate_unknown:
            raise ValidationError(
                "price override model rates have unknown field(s)")
        rates = {rate: _nullable_int(value.get(rate), "price override rate")
                 for rate in _RATE_KEYS}
        snapshots[key] = _snapshot(
            key, rates, currency=currency, price_version=price_version,
            source=source, observed_at=observed_at)
    return snapshots


def effective_price_snapshots(
    registered: Iterable[PriceSnapshot], *,
    project_root: str | Path | None,
) -> dict[str, PriceSnapshot]:
    """Merged price table: default -> project override -> registered.

    Per model, later authorities win: the built-in default catalog, then the
    project's ``.teamcraft/model_prices.json`` overrides, then the project's
    REGISTERED ``PriceSnapshot`` events (pass the newest registered snapshot
    per model).  Models nothing overrides keep their default price.  A
    corrupt/invalid override file raises :class:`ValidationError` — callers
    must fail closed (no prices at all), never silently fall back.
    """

    effective = default_price_snapshots()
    effective.update(load_project_price_overrides(project_root))
    for snapshot in registered:
        if not isinstance(snapshot, PriceSnapshot):
            raise ValidationError(
                "registered price snapshots must be PriceSnapshot instances")
        effective[snapshot.model] = snapshot
    return effective


__all__ = [
    "CLOUD_HARNESSES",
    "DEFAULT_CATALOG_URL",
    "DEFAULT_CURRENCY",
    "DEFAULT_OBSERVED_AT",
    "DEFAULT_PRICE_SOURCE",
    "DEFAULT_PRICE_VERSION",
    "OVERRIDE_FILENAME",
    "OVERRIDE_PRICE_VERSION",
    "OVERRIDE_SOURCE",
    "default_cloud_models",
    "default_price_snapshot",
    "default_price_snapshots",
    "effective_price_snapshots",
    "is_cloud_model",
    "load_project_price_overrides",
    "override_path",
]
