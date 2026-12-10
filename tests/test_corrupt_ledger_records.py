"""Regression tests: corrupt single ledger records must not 500 queries.

Follow-up to the console-merge M1 roster fix (that one degraded the
ledger-derived fields of the affected member on the ROSTER endpoint).
These tests pin the SINGLE-ENTITY and AGGREGATE query surface:

* ``teamcraft/api/query.py::_run`` maps ANY uncaught ``ConflictError``
  (a stored record that no longer re-proves itself: malformed payload or
  digest mismatch) to a clean, typed 409 ``CONFLICT`` — never a 500.
  Proven end-to-end through a corrupted capability-probe ledger row.
* ``teamcraft/query.py::get_attempt`` degrades a corrupt capability
  snapshot to ``capability_snapshot: null`` plus an explicit
  ``capability_error`` code (``malformed`` / ``digest_mismatch``) while
  the attempt detail itself stays 200 with every other fact intact.
* The usage projections (project / task / CEO) SKIP corrupt ledger rows
  and report them via ``corrupt_records`` instead of failing; healthy
  records keep flowing.  ``usage.list_usage`` stays strict (fail-closed
  for budget/aggregation callers) and ``usage.get_usage`` skips corrupt
  rows during its scan instead of hiding intact records behind them.

Real FastAPI app + real bearer token + real seeded database (same
pattern as tests/test_console_merge.py and tests/test_api_m302.py).
Corruption seeds mirror the M1 roster seeds: structurally broken
payloads, digest-mismatched records, and raw broken-JSON rows.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from typing import Any

from teamcraft import domain, events, fresh_start, providers, storage, usage
from teamcraft.errors import ConflictError, NotFoundError
from teamcraft.query import QueryService

try:  # the API needs the web stack; core tests must stay runnable without it
    from fastapi.testclient import TestClient

    from teamcraft.api import create_app
    from teamcraft.api.errors import CONFLICT

    _WEB_STACK_OK = True
except ImportError:  # pragma: no cover - depends on CI install order
    _WEB_STACK_OK = False

requires_web = unittest.skipUnless(_WEB_STACK_OK, "web dependencies unavailable")

#: Uniform API error body keys (M3-01 contract).
ERROR_KEYS = {"code", "message", "details", "request_id"}

#: One corrupt usage row of each kind is seeded per project.
SEEDED_CORRUPT_USAGE_ROWS = 3


def _snapshot(entity_type: str, name: str, *, models: tuple[str, ...] = (),
              observed: datetime | None = None) -> providers.CapabilitySnapshot:
    """A structurally valid capability snapshot anchored at ``now``.

    Anchored at the real current time so validity-window checks (which use
    the wall clock) never age the fixture mid-suite.
    """

    now = observed or datetime.now(timezone.utc)
    return providers.CapabilitySnapshot(
        entity_type, name, None, None, tuple(models),
        {"skill_rules": "unsupported"}, {"event_stream": "unknown"},
        "healthy", "ok", "test_seed",
        now.isoformat(), (now + timedelta(hours=1)).isoformat(),
    )


def _healthy_usage_record(task_id: str, attempt_id: str) -> usage.UsageRecord:
    return usage.UsageRecord(
        role="worker", source="test_harness", precision="exact",
        harness="codex", provider="omlx", model="model-a", locality="local",
        input_tokens=10, output_tokens=5, total_tokens=15,
        task_id=task_id, attempt_id=attempt_id,
        recorded_at="2026-12-10T11:00:00+00:00",
    )


class CorruptLedgerFixture(unittest.TestCase):
    """Initialized root + one task/attempt per corruption variant.

    Each attempt carries its own corrupt ``attempt.capability_snapshot``
    row (structurally malformed / digest-mismatched / raw broken JSON);
    ``clean`` carries none and ``healthy`` gets a validly bound snapshot
    inside its own test.  The project ledger carries ONE healthy usage
    record plus :data:`SEEDED_CORRUPT_USAGE_ROWS` corrupt usage rows
    (malformed structure, digest mismatch, raw broken JSON) seeded
    BEFORE the healthy one, so every reader must skip past corruption.
    """

    #: Set by the class exercising the ``_run`` 409 mapping: a corrupt
    #: ``provider.capability_probe`` row makes the capabilities route
    #: raise ConflictError at the service layer (no projection there
    #: degrades yet — the uniform 409 is the safety net).
    corrupt_probe = False

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="tc-corrupt-ledger-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        fresh_start.initialize_project_root(self.root)
        self.db_path = os.path.join(self.root, ".teamcraft", "teamcraft.db")
        self.service = QueryService(self.db_path)
        self._seed()
        if _WEB_STACK_OK:
            self.app = create_app(query_service=self.service)
            self.client = TestClient(self.app)
            self.token = self.app.state.token_store.ensure()

    # -- helpers -------------------------------------------------------------

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    # -- seeding ---------------------------------------------------------------

    def _seed(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            project = domain.create_project(conn, "alpha", self.root)
            self.project_id = project.id
            # One task per attempt variant: the single-occupying-attempt
            # constraint allows only one occupying attempt per Task.
            self.variants: dict[str, tuple[Any, Any]] = {}
            for name in ("malformed", "digest", "badjson", "clean", "healthy"):
                task = domain.create_task(conn, self.project_id, f"work {name}")
                domain.recompute_ready(conn, self.project_id)
                task = domain.get_task(conn, task.id)
                attempt = domain.create_attempt(
                    conn, task.id, expected_version=task.version)
                domain.transition_attempt(conn, attempt.id, "start")
                domain.transition_attempt(conn, attempt.id, "activated")
                self.variants[name] = (task, attempt)
            clean_task, clean_attempt = self.variants["clean"]

            with storage.transaction(conn):
                # Corrupt usage rows FIRST (lower seq): readers must skip
                # past them to reach the healthy record behind.
                # 1) structurally broken record payload (valid JSON shell).
                events.append_event(
                    conn, usage.USAGE_EVENT, project_id=project.id,
                    task_id=clean_task.id, attempt_id=clean_attempt.id,
                    payload_json=json.dumps(
                        {"record": {"role": "worker"},
                         "record_digest": "0" * 64}))
                # 2) digest mismatch: valid record facts, tampered digest.
                mismatched = usage.UsageRecord(
                    role="worker", source="test_harness", precision="exact",
                    input_tokens=20, output_tokens=20, total_tokens=40,
                    task_id=clean_task.id, attempt_id=clean_attempt.id,
                    recorded_at="2026-12-10T10:30:00+00:00",
                )
                self.corrupt_target_usage_id = mismatched.usage_id
                events.append_event(
                    conn, usage.USAGE_EVENT, project_id=project.id,
                    task_id=clean_task.id, attempt_id=clean_attempt.id,
                    payload_json=json.dumps({
                        "schema_version": 1,
                        "usage_id": mismatched.usage_id,
                        "record": mismatched.payload(),
                        "record_digest": "e" * 64,  # wrong on purpose
                    }))
                # 3) raw broken JSON text: events.append_event validates
                # JSON, so the honest corruption seed is a direct insert
                # inside the same fenced transaction.
                conn.execute(
                    "INSERT INTO events (event_id, kind, project_id, task_id,"
                    " attempt_id, payload_json, occurred_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("event-corrupt-usage-badjson", usage.USAGE_EVENT,
                     project.id, clean_task.id, clean_attempt.id,
                     "{not valid JSON",
                     "2026-12-10T10:00:00+00:00"))
                # ONE healthy usage record, seeded after the corruption.
                healthy = _healthy_usage_record(clean_task.id, clean_attempt.id)
                usage.record_usage(conn, self.project_id, healthy)
                self.healthy_record = healthy

                # Corrupt capability rows, one per attempt variant.
                # 1) structurally broken snapshot payloads.
                events.append_event(
                    conn, providers.ATTEMPT_CAPABILITY_EVENT,
                    project_id=project.id,
                    task_id=self.variants["malformed"][0].id,
                    attempt_id=self.variants["malformed"][1].id,
                    payload_json=json.dumps(
                        {"harness_snapshot": {"broken": True},
                         "provider_snapshot": {}}))
                # 2) digest mismatch: valid snapshots, tampered digest field.
                harness = _snapshot("harness", "codex")
                provider = _snapshot("provider", "omlx")
                events.append_event(
                    conn, providers.ATTEMPT_CAPABILITY_EVENT,
                    project_id=project.id,
                    task_id=self.variants["digest"][0].id,
                    attempt_id=self.variants["digest"][1].id,
                    payload_json=json.dumps({
                        "schema_version": 1,
                        "attempt_id": self.variants["digest"][1].id,
                        "selection": {"harness": harness.name,
                                      "provider": provider.name,
                                      "model": "model-a"},
                        "harness_snapshot": harness.payload(),
                        "provider_snapshot": provider.payload(),
                        "harness_digest": "f" * 64,  # wrong on purpose
                        "provider_digest": provider.snapshot_digest,
                    }))
                # 3) raw broken JSON text (direct insert, see above).
                conn.execute(
                    "INSERT INTO events (event_id, kind, project_id, task_id,"
                    " attempt_id, payload_json, occurred_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("event-corrupt-capability-badjson",
                     providers.ATTEMPT_CAPABILITY_EVENT, project.id,
                     self.variants["badjson"][0].id,
                     self.variants["badjson"][1].id,
                     "{not valid JSON",
                     "2026-12-10T10:00:00+00:00"))
                # Optional corrupt probe row (only for the 409 mapping class).
                if self.corrupt_probe:
                    events.append_event(
                        conn, providers.CAPABILITY_PROBE_EVENT,
                        project_id=project.id,
                        payload_json=json.dumps(
                            {"snapshot": {"broken": True}}))
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# get_attempt: single-entity degradation (service level)
# ---------------------------------------------------------------------------


class AttemptCapabilityDegradeServiceTests(CorruptLedgerFixture):
    """``QueryService.get_attempt`` degrades only the capability field."""

    def test_malformed_capability_record_degrades_field(self) -> None:
        dto = self.service.get_attempt(self.variants["malformed"][1].id)
        self.assertIsNone(dto["capability_snapshot"])
        self.assertEqual(dto["capability_error"], "malformed")
        # Every other attempt fact stays intact.
        self.assertEqual(dto["status"], "active")
        self.assertEqual(dto["task_id"], self.variants["malformed"][0].id)

    def test_digest_mismatch_capability_record_degrades_field(self) -> None:
        dto = self.service.get_attempt(self.variants["digest"][1].id)
        self.assertIsNone(dto["capability_snapshot"])
        self.assertEqual(dto["capability_error"], "digest_mismatch")
        self.assertEqual(dto["status"], "active")

    def test_broken_json_capability_record_degrades_field(self) -> None:
        dto = self.service.get_attempt(self.variants["badjson"][1].id)
        self.assertIsNone(dto["capability_snapshot"])
        self.assertEqual(dto["capability_error"], "malformed")
        self.assertEqual(dto["status"], "active")

    def test_clean_attempt_reports_no_capability_error(self) -> None:
        dto = self.service.get_attempt(self.variants["clean"][1].id)
        self.assertIsNone(dto["capability_snapshot"])
        self.assertIsNone(dto["capability_error"])


# ---------------------------------------------------------------------------
# get_attempt over HTTP: real app + real token
# ---------------------------------------------------------------------------


@requires_web
class AttemptDetailHttpDegradationTests(CorruptLedgerFixture):
    """``GET /attempts/{id}`` stays 200 with a degraded capability field."""

    def attempt_body(self, attempt_id: str) -> dict:
        response = self.client.get(
            f"/api/v1/attempts/{attempt_id}", headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_malformed_capability_record_keeps_attempt_detail_200(self) -> None:
        body = self.attempt_body(self.variants["malformed"][1].id)
        self.assertIsNone(body["capability_snapshot"])
        self.assertEqual(body["capability_error"], "malformed")
        self.assertEqual(body["status"], "active")

    def test_digest_mismatch_capability_record_keeps_attempt_detail_200(self) -> None:
        body = self.attempt_body(self.variants["digest"][1].id)
        self.assertIsNone(body["capability_snapshot"])
        self.assertEqual(body["capability_error"], "digest_mismatch")
        self.assertEqual(body["status"], "active")

    def test_broken_json_capability_record_keeps_attempt_detail_200(self) -> None:
        body = self.attempt_body(self.variants["badjson"][1].id)
        self.assertIsNone(body["capability_snapshot"])
        self.assertEqual(body["capability_error"], "malformed")
        self.assertEqual(body["status"], "active")

    def test_clean_attempt_keeps_null_capability_error(self) -> None:
        body = self.attempt_body(self.variants["clean"][1].id)
        self.assertIsNone(body["capability_snapshot"])
        self.assertIsNone(body["capability_error"])

    def test_healthy_capability_snapshot_still_served(self) -> None:
        # No regression: a validly bound snapshot flows exactly as before,
        # with no error code.
        conn = storage.connect(self.db_path)
        try:
            task, attempt = self.variants["healthy"]
            harness = _snapshot("harness", "codex")
            provider = _snapshot("provider", "omlx", models=("model-a",))
            providers.record_capability_probe(conn, self.project_id, harness)
            providers.record_capability_probe(conn, self.project_id, provider)
            providers.bind_attempt_capabilities(
                conn, attempt.id, harness=harness, provider=provider,
                model="model-a")
        finally:
            conn.close()
        body = self.attempt_body(attempt.id)
        self.assertIsNotNone(body["capability_snapshot"])
        self.assertIsNone(body["capability_error"])
        self.assertEqual(
            body["capability_snapshot"]["selection"],
            {"harness": "codex", "provider": "omlx", "model": "model-a"})


# ---------------------------------------------------------------------------
# usage projections: skip + count (service and HTTP levels)
# ---------------------------------------------------------------------------


class UsageProjectionDegradationServiceTests(CorruptLedgerFixture):
    """``list_usage_lenient`` / ``get_usage`` degrade corrupt rows."""

    def test_lenient_listing_skips_and_counts_corrupt_rows(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            records, corrupt = usage.list_usage_lenient(conn, self.project_id)
        finally:
            conn.close()
        self.assertEqual(corrupt, SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual([r.usage_id for r in records],
                         [self.healthy_record.usage_id])

    def test_lenient_counts_corrupt_rows_regardless_of_filters(self) -> None:
        # A corrupt row cannot be trusted with ANY field (including the
        # filter fields), so the count is honest about the whole scan.
        conn = storage.connect(self.db_path)
        try:
            worker, worker_corrupt = usage.list_usage_lenient(
                conn, self.project_id, role="worker")
            ceo, ceo_corrupt = usage.list_usage_lenient(
                conn, self.project_id, role="ceo")
        finally:
            conn.close()
        self.assertEqual(worker_corrupt, SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual(len(worker), 1)
        self.assertEqual(ceo_corrupt, SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual(list(ceo), [])

    def test_strict_list_usage_still_fails_closed(self) -> None:
        # Budget/aggregation callers keep the fail-closed ConflictError.
        conn = storage.connect(self.db_path)
        try:
            with self.assertRaises(ConflictError):
                usage.list_usage(conn, self.project_id)
        finally:
            conn.close()

    def test_get_usage_finds_healthy_record_behind_corrupt_rows(self) -> None:
        conn = storage.connect(self.db_path)
        try:
            record = usage.get_usage(
                conn, self.project_id, self.healthy_record.usage_id)
        finally:
            conn.close()
        self.assertEqual(record.usage_id, self.healthy_record.usage_id)

    def test_get_usage_never_serves_a_corrupt_record(self) -> None:
        # The digest-mismatched row's id is unreachable: its facts cannot
        # be trusted, so it surfaces as not-found, never as a record.
        conn = storage.connect(self.db_path)
        try:
            with self.assertRaises(NotFoundError):
                usage.get_usage(conn, self.project_id,
                                self.corrupt_target_usage_id)
            with self.assertRaises(NotFoundError):
                usage.get_usage(conn, self.project_id, "usage-ghost")
        finally:
            conn.close()


@requires_web
class UsageProjectionHttpDegradationTests(CorruptLedgerFixture):
    """Project/task/CEO usage endpoints stay 200 and report the skips."""

    def test_project_usage_skips_corrupt_records_and_keeps_healthy(self) -> None:
        response = self.client.get(
            f"/api/v1/projects/{self.project_id}/usage", headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["corrupt_records"], SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual(body["record_count"], 1)
        self.assertEqual([item["usage_id"] for item in body["items"]],
                         [self.healthy_record.usage_id])

    def test_task_usage_skips_corrupt_records(self) -> None:
        task_id = self.variants["clean"][0].id
        response = self.client.get(
            f"/api/v1/tasks/{task_id}/usage", headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["corrupt_records"], SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual(body["record_count"], 1)
        self.assertEqual([item["usage_id"] for item in body["items"]],
                         [self.healthy_record.usage_id])

    def test_ceo_usage_skips_corrupt_records(self) -> None:
        response = self.client.get(
            f"/api/v1/projects/{self.project_id}/ceo/usage",
            headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["corrupt_records"], SEEDED_CORRUPT_USAGE_ROWS)
        self.assertEqual(body["ledger_items"], [])

    def test_clean_project_usage_reports_zero_corrupt_records(self) -> None:
        # Baseline: no corruption anywhere, the field is present and zero.
        root2 = tempfile.mkdtemp(prefix="tc-corrupt-ledger-clean-")
        self.addCleanup(shutil.rmtree, root2, ignore_errors=True)
        fresh_start.initialize_project_root(root2)
        db2 = os.path.join(root2, ".teamcraft", "teamcraft.db")
        service2 = QueryService(db2)
        conn2 = storage.connect(db2)
        try:
            project2 = domain.create_project(conn2, "beta", root2)
        finally:
            conn2.close()
        app2 = create_app(query_service=service2)
        client2 = TestClient(app2)
        token2 = app2.state.token_store.ensure()
        response = client2.get(
            f"/api/v1/projects/{project2.id}/usage",
            headers={"Authorization": f"Bearer {token2}"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["corrupt_records"], 0)
        self.assertEqual(body["record_count"], 0)


# ---------------------------------------------------------------------------
# _run: any uncaught ConflictError is a clean typed 409 — never a 500
# ---------------------------------------------------------------------------


class RunConflictMappingFixture(CorruptLedgerFixture):
    corrupt_probe = True


@requires_web
class RunConflictMappingTests(RunConflictMappingFixture):
    """The uniform 409 safety net behind every query route."""

    def test_corrupt_capability_probe_maps_to_409_not_500(self) -> None:
        # Root cause is real: the service layer itself raises ConflictError
        # over the corrupt probe row (no projection degrades there yet).
        with self.assertRaises(ConflictError):
            self.service.get_project_capabilities(self.project_id)
        response = self.client.get(
            f"/api/v1/projects/{self.project_id}/capabilities",
            headers=self.auth())
        # The mapping under test: clean typed 409, never a 500.
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotEqual(response.status_code, 500)
        body = response.json()
        self.assertEqual(set(body.keys()), ERROR_KEYS)
        self.assertEqual(body["code"], CONFLICT)
        self.assertTrue(body["request_id"])
        # Uniform message: no echo of the Core's internal failure text.
        self.assertNotIn("malformed", body["message"])
        self.assertNotIn("capability probe", body["message"])
        self.assertNotIn("provider.capability_probe", response.text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()