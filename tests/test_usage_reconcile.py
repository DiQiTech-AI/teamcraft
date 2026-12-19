"""Safe re-collection/reconciliation of finalized-unavailable terminal usage.

Contract pinned here (assignment: usage_reconcile):

* events stay append-only: reconciliation NEVER updates or deletes an
  existing event; the original ``usage.collection_finalized`` marker is
  byte-identical after a successful reconcile;
* the only sanctioned correction is a validated ``usage.collection_reconciled``
  supersession marker, accepted ONLY for an existing finalized-unavailable
  marker of the same terminal Attempt, with deterministic idempotency and
  strict validation; malformed/duplicate/conflicting markers fail closed on
  both strict readers (:func:`teamcraft.usage.strict_task_records` and
  :func:`teamcraft.query._strict_usage_rows` via ``QueryService``);
* success records the REAL ledger UsageRecord and the idempotent session
  binding before appending the marker with exact status/usage/binding/ledger
  digests; a ledger that is still unavailable yields the honest reason and
  writes NOTHING (no zero, no fabricated tokens, no fake success);
* the strict projection shows the reconciled tokens (and the savings panel
  counts them) instead of the synthesized unavailable record;
* the operational CLI (``usage-recollect``) is idempotent on replay and
  emits clean JSON.

The ledger is mocked/injected at the observation seam
(:mod:`teamcraft.harness_usage` ``_identity`` / ``_observe``) so these tests
never depend on a real harness ledger or on the OpenCode reader change.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teamcraft import (domain, events, harness_usage, storage, usage)
from teamcraft.api.query import _project_usage_view, _task_usage_view
from teamcraft.errors import ConflictError, NotFoundError, ValidationError
from teamcraft.query import QueryService

NATIVE = "00000000-0000-0000-0000-000000000123"
LEDGER_DIGEST = "a" * 64
RECORDED_AT = "2026-12-19T08:00:00+00:00"


class _Clock:
    def now(self):
        return datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)


class ReconcileTestCase(unittest.TestCase):
    """Shared fixture: one project, terminal Attempts, finalized markers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-reconcile-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.db = self.root / "teamcraft.db"
        storage.migrate_to_head(self.db)
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.clock = _Clock()
        self.project = domain.create_project(
            self.conn, "reconcile", str(self.root), clock=self.clock)
        self.service = QueryService(self.db)

    # -- fixture builders ---------------------------------------------------

    def terminal_attempt(self, title: str = "work"):
        """A terminal Attempt with its canonical collection request."""
        task = domain.create_task(
            self.conn, self.project.id, title, clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        domain.transition_attempt(
            self.conn, attempt.id, "abandon", clock=self.clock)
        return task, attempt

    def finalize_unavailable(self, attempt_id: str):
        """Seal the Attempt ``unavailable`` (no ledger anywhere nearby)."""
        return harness_usage.collect_terminal_usage(
            self.conn, self.project.id, attempt_id,
            sessions_root=self.root, clock=self.clock)

    def event_rows(self, kind: str, attempt_id: str | None = None):
        sql = ("SELECT seq,event_id,project_id,task_id,attempt_id,"
               "payload_json,occurred_at FROM events WHERE kind=?")
        params: list = [kind]
        if attempt_id is not None:
            sql += " AND attempt_id=?"
            params.append(attempt_id)
        return self.conn.execute(sql + " ORDER BY seq", params).fetchall()

    def event_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    # -- mocked ledger / identity injection ---------------------------------

    def identity(self, locality: str | None = "local"):
        return harness_usage._Identity(
            harness_usage.HARNESS_CODEX, NATIVE, "worker", locality,
            session="session-1", terminal="term", pane="pane")

    def ledger(self):
        return harness_usage.RolloutUsage(
            path=str(self.root / "rollout-reconcile.jsonl"),
            available=True, reason=None, session_id=NATIVE,
            forked_from_id=None, model="astra", provider=None,
            input_tokens=18, output_tokens=7, total_tokens=25,
            cached_input_tokens=4, cache_write_input_tokens=0,
            reasoning_output_tokens=2, response_count=3,
            ledger_digest=LEDGER_DIGEST, bytes_consumed=10,
            recorded_at=RECORDED_AT, thread_token_usage=None,
            token_count_totals=None, cross_check_notes=(),
            attested_model=None, attested_response_at=None)

    @contextlib.contextmanager
    def observed(self, ledger=None, reason=None, locality="local"):
        """Inject the observation seam: identity + ledger availability."""
        identity = self.identity(locality)
        observation = ((ledger, None) if ledger is not None
                       else (None, reason or "ledger_invalid"))
        with mock.patch.object(harness_usage, "_identity",
                               return_value=identity), \
                mock.patch.object(harness_usage, "_observe",
                                  return_value=observation):
            yield

    def reconcile(self, attempt_id: str, **kwargs):
        return harness_usage.reconcile_terminal_usage(
            self.conn, self.project.id, attempt_id,
            sessions_root=self.root,
            actor=kwargs.pop("actor", "operator"),
            reason=kwargs.pop("reason", "ledger repaired"),
            clock=self.clock, **kwargs)


class ReconcileSuccessTests(ReconcileTestCase):
    def test_success_records_real_facts_and_supersedes_without_mutation(self):
        task, attempt = self.terminal_attempt()
        finalized = self.finalize_unavailable(attempt.id)
        finalized_before = self.event_rows(
            "usage.collection_finalized", attempt.id)[0]
        count_before = self.event_count()

        with self.observed(ledger=self.ledger()):
            result = self.reconcile(attempt.id)

        self.assertEqual(result["status"], "reconciled")
        self.assertFalse(result["replayed"])
        self.assertIsNone(result["reason_code"])
        self.assertEqual(result["ledger_digest"], LEDGER_DIGEST)
        self.assertEqual(result["total_tokens"], 25)
        self.assertEqual(result["input_tokens"], 18)
        self.assertEqual(result["output_tokens"], 7)
        self.assertEqual(result["supersedes_event_id"], finalized.event_id)

        # 1. Append-only: the finalized marker is byte-identical, and the
        #    event stream only GREW (nothing was updated or deleted).
        self.assertEqual(self.event_rows(
            "usage.collection_finalized", attempt.id)[0], finalized_before)
        self.assertEqual(len(self.event_rows(
            "usage.collection_finalized", attempt.id)), 1)
        self.assertEqual(self.event_count(), count_before + 3)

        # 2. The real session binding and ledger record are durable.
        bindings = self.event_rows("usage.session_binding", attempt.id)
        self.assertEqual(len(bindings), 1)
        binding = json.loads(bindings[0][5])
        self.assertEqual(binding["ledger_ref"]["digest"], LEDGER_DIGEST)
        self.assertEqual(binding["native_session_id"], NATIVE)
        self.assertEqual(binding["harness"], "codex")
        self.assertEqual(result["binding_event_id"], bindings[0][1])
        record = usage.get_usage(self.conn, self.project.id, result["usage_id"])
        self.assertEqual(record.precision, "exact")
        self.assertEqual(record.source, usage.HARNESS_SESSION_LEDGER_SOURCE)
        self.assertEqual(record.harness, "codex")
        self.assertEqual(record.locality, "local")
        self.assertEqual(record.total_tokens, 25)
        self.assertEqual(record.input_tokens, 18)
        self.assertEqual(record.output_tokens, 7)
        self.assertEqual(record.task_id, task.id)
        self.assertEqual(record.attempt_id, attempt.id)
        self.assertEqual(record.recorded_at, RECORDED_AT)

        # 3. The reconciled marker carries the exact digests + audit.
        markers = self.event_rows("usage.collection_reconciled", attempt.id)
        self.assertEqual(len(markers), 1)
        self.assertEqual(
            markers[0][1],
            "evt-ucr-" + harness_usage._digest(
                {"attempt_id": attempt.id,
                 "ledger_digest": LEDGER_DIGEST})[:40])
        payload = json.loads(markers[0][5])
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["status"], "exact")
        self.assertEqual(payload["supersedes_event_id"], finalized.event_id)
        self.assertEqual(payload["superseded_status"], "unavailable")
        self.assertEqual(payload["binding_event_id"], result["binding_event_id"])
        self.assertEqual(payload["ledger_digest"], LEDGER_DIGEST)
        self.assertEqual(payload["usage_id"], result["usage_id"])
        self.assertEqual(payload["record_digest"], result["record_digest"])
        self.assertEqual(payload["actor"], "operator")
        self.assertEqual(payload["reason"], "ledger repaired")
        self.assertEqual(markers[0][2], self.project.id)
        self.assertEqual(markers[0][3], task.id)
        self.assertEqual(markers[0][4], attempt.id)

    def test_strict_projection_and_savings_show_the_reconciled_tokens(self):
        task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        # Before reconciliation the projection synthesizes an unavailable
        # record with every quantity NULL — never zero.
        before = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual(len(before), 1)
        self.assertEqual(before[0].precision, "unavailable")
        self.assertIsNone(before[0].total_tokens)

        with self.observed(ledger=self.ledger()):
            result = self.reconcile(attempt.id)
        self.assertEqual(result["status"], "reconciled")

        # usage.strict_task_records: the validated reconciled marker is the
        # authority — the real exact record replaces the synthesis.
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual(len(strict), 1)
        self.assertEqual(strict[0].precision, "exact")
        self.assertEqual(strict[0].total_tokens, 25)
        self.assertEqual(strict[0].locality, "local")
        used = usage.task_token_usage(self.conn, self.project.id, task.id)
        self.assertEqual(used.total_tokens, 25)

        # Query surface (same source as the API): items, totals AND the
        # savings panel count the reconciled local tokens.
        task_view = _task_usage_view(
            self.service, task.id, role=None, locality=None, precision=None,
            since=None, until=None)
        self.assertEqual(task_view["record_count"], 1)
        item, = task_view["items"]
        self.assertEqual(item["precision"], "exact")
        self.assertEqual(
            item["quantities"]["total_tokens"]["value"], 25)
        self.assertEqual(
            item["quantities"]["input_tokens"]["value"], 18)
        self.assertEqual(
            item["quantities"]["output_tokens"]["value"], 7)
        savings = task_view["savings"]
        self.assertEqual(savings["local_records"], 1)
        self.assertEqual(savings["locality_unknown_records"], 0)
        self.assertEqual(savings["local_tokens"]["known_sum"], 25)
        self.assertEqual(savings["local_tokens"]["strict_total"], 25)

        # The project surface tells the same story.
        project_view = _project_usage_view(
            self.service, self.project.id, role=None, locality=None,
            precision=None, since=None, until=None, limit=None, offset=None)
        self.assertEqual(project_view["record_count"], 1)
        self.assertEqual(
            project_view["totals"]["dimensions"]["total_tokens"]["known_sum"], 25)
        self.assertEqual(
            project_view["savings"]["local_tokens"]["known_sum"], 25)


class ReconcileIdempotencyTests(ReconcileTestCase):
    def test_replay_is_idempotent_even_with_different_audit(self):
        _task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        with self.observed(ledger=self.ledger()):
            first = self.reconcile(attempt.id, actor="operator",
                                   reason="first pass")
            self.assertEqual(first["status"], "reconciled")
            self.assertFalse(first["replayed"])
            count_after_first = self.event_count()

            # Same Attempt, same ledger, DIFFERENT audit: still a replay of
            # the very same marker — no second append, no conflict.
            second = self.reconcile(attempt.id, actor="someone-else",
                                    reason="a later operator")
            self.assertTrue(second["replayed"])
            self.assertEqual(second["event_id"], first["event_id"])
            self.assertEqual(second["usage_id"], first["usage_id"])
            self.assertEqual(second["record_digest"], first["record_digest"])
            self.assertEqual(second["total_tokens"], 25)
        self.assertEqual(self.event_count(), count_after_first)
        self.assertEqual(len(self.event_rows(
            "usage.collection_reconciled", attempt.id)), 1)
        self.assertEqual(len(self.event_rows(
            "usage.session_binding", attempt.id)), 1)
        stored = [row for row in usage.list_usage(self.conn, self.project.id)
                  if row.attempt_id == attempt.id]
        self.assertEqual(len(stored), 1)

    def test_project_driver_reconciles_everything_and_replays_empty(self):
        tasks = [self.terminal_attempt(f"work-{index}") for index in range(2)]
        for _task, attempt in tasks:
            self.finalize_unavailable(attempt.id)
        with self.observed(ledger=self.ledger()):
            results = harness_usage.reconcile_unavailable_attempts(
                self.conn, self.project.id, sessions_root=self.root,
                actor="operator", reason="batch repair", clock=self.clock)
            self.assertEqual(len(results), 2)
            self.assertTrue(all(row["status"] == "reconciled"
                                for row in results))
            self.assertEqual(
                sorted(row["attempt_id"] for row in results),
                sorted(attempt.id for _task, attempt in tasks))
            # Idempotent: already-reconciled Attempts are not candidates.
            again = harness_usage.reconcile_unavailable_attempts(
                self.conn, self.project.id, sessions_root=self.root,
                actor="operator", reason="batch repair", clock=self.clock)
        self.assertEqual(again, ())
        self.assertEqual(len(self.event_rows("usage.collection_reconciled")), 2)


class ReconcileRefusalTests(ReconcileTestCase):
    def test_non_terminal_attempt_is_refused(self):
        task = domain.create_task(
            self.conn, self.project.id, "live", clock=self.clock)
        task = domain.apply_task_event(
            self.conn, task.id, "dependencies_satisfied",
            expected_version=task.version, clock=self.clock)
        attempt = domain.create_attempt(
            self.conn, task.id, expected_version=task.version, clock=self.clock)
        domain.transition_attempt(
            self.conn, attempt.id, "start", clock=self.clock)
        count_before = self.event_count()
        with self.assertRaises(ValidationError):
            self.reconcile(attempt.id)
        self.assertEqual(self.event_count(), count_before)

    def test_missing_finalized_marker_is_refused(self):
        _task, attempt = self.terminal_attempt()
        with self.assertRaises(NotFoundError):
            self.reconcile(attempt.id)
        self.assertFalse(self.event_rows("usage.collection_reconciled",
                                         attempt.id))

    def test_exact_and_not_applicable_markers_are_never_superseded(self):
        for status in ("exact", "not_applicable"):
            with self.subTest(status=status):
                _task, attempt = self.terminal_attempt(f"sealed-{status}")
                events.append_event(
                    self.conn, "usage.collection_finalized",
                    project_id=self.project.id, task_id=attempt.task_id,
                    attempt_id=attempt.id, event_id="final-" + attempt.id,
                    payload_json=json.dumps({
                        "schema_version": 1, "attempt_id": attempt.id,
                        "status": status}),
                    clock=self.clock)
                with self.assertRaises(ConflictError):
                    self.reconcile(attempt.id)
                self.assertFalse(self.event_rows("usage.collection_reconciled",
                                                 attempt.id))

    def test_unknown_attempt_is_not_found(self):
        with self.assertRaises(NotFoundError):
            self.reconcile("attempt-00000000-0000-0000-0000-000000000000")

    def test_reconciled_marker_with_forged_record_digest_fails_closed(self):
        # A reconciled marker whose record_digest does NOT match the sealed
        # usage record it points at (via usage_id) is a conflict, never a
        # seal — both strict readers must refuse it.
        task, attempt = self.terminal_attempt()
        finalized = self.finalize_unavailable(attempt.id)
        stamp = self.clock.now().isoformat()
        record = usage.UsageRecord(
            role="worker", source=usage.HARNESS_SESSION_LEDGER_SOURCE,
            precision="exact", harness="codex", model="astra", locality="local",
            input_tokens=18, output_tokens=7, total_tokens=25,
            task_id=task.id, attempt_id=attempt.id, recorded_at=stamp)
        usage.record_usage(self.conn, self.project.id, record)
        binding_id = "binding-" + attempt.id
        events.append_event(
            self.conn, "usage.session_binding", project_id=self.project.id,
            task_id=task.id, attempt_id=attempt.id, event_id=binding_id,
            payload_json=json.dumps({
                "schema_version": 1, "attempt_id": attempt.id,
                "harness": "codex", "native_session_id": NATIVE,
                "ledger_ref": {"path": "/ledger.jsonl",
                               "digest": LEDGER_DIGEST}}),
            clock=self.clock)
        self._append_reconciled(
            attempt, task, "evt-ucr-forged",
            self._reconciled_payload(
                attempt, finalized.event_id,
                binding_event_id=binding_id, usage_id=record.usage_id,
                ledger_digest=LEDGER_DIGEST,
                record_digest="f" * 64))  # forged: != record.record_digest
        with self.assertRaises(ConflictError):
            self.reconcile(attempt.id)  # the core replay path refuses too
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)

    def _append_reconciled(self, attempt, task, event_id, payload,
                           raw: str | None = None):
        if raw is not None:
            # The event API validates JSON on append; a CORRUPT stored
            # marker can therefore only exist as hostile legacy damage —
            # inserted directly, exactly like the storage-level corruption
            # the strict readers must fail closed on.
            with storage.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO events (event_id, kind, project_id, task_id,"
                    " attempt_id, payload_json, occurred_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (event_id, "usage.collection_reconciled", self.project.id,
                     task.id, attempt.id, raw, self.clock.now().isoformat()))
            return
        events.append_event(
            self.conn, "usage.collection_reconciled",
            project_id=self.project.id, task_id=task.id, attempt_id=attempt.id,
            event_id=event_id, payload_json=json.dumps(payload),
            clock=self.clock)

    def _reconciled_payload(self, attempt, finalized_event_id, **overrides):
        payload = {
            "schema_version": 1, "attempt_id": attempt.id,
            "supersedes_event_id": finalized_event_id,
            "superseded_status": "unavailable",
            "superseded_reason_code": "ledger_invalid",
            "status": "exact", "harness": "codex",
            "native_session_id": NATIVE, "binding_event_id": "binding-x",
            "ledger_digest": LEDGER_DIGEST, "usage_id": "usage-x",
            "record_digest": "b" * 64, "actor": "operator",
            "reason": "repair", "reconciled_at": RECORDED_AT,
        }
        payload.update(overrides)
        return payload

    def test_duplicate_reconciled_markers_fail_closed_everywhere(self):
        task, attempt = self.terminal_attempt()
        finalized = self.finalize_unavailable(attempt.id)
        self._append_reconciled(
            attempt, task, "evt-ucr-one",
            self._reconciled_payload(attempt, finalized.event_id))
        self._append_reconciled(
            attempt, task, "evt-ucr-two",
            self._reconciled_payload(attempt, finalized.event_id))
        with self.assertRaises(ConflictError):
            self.reconcile(attempt.id)
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)

    def test_conflicting_supersedes_reference_fails_closed(self):
        task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        self._append_reconciled(
            attempt, task, "evt-ucr-bad",
            self._reconciled_payload(attempt, "evt-ucr-somebody-else"))
        with self.assertRaises(ConflictError):
            self.reconcile(attempt.id)
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)

    def test_reconciled_over_an_exact_finalized_marker_fails_closed(self):
        task, attempt = self.terminal_attempt()
        events.append_event(
            self.conn, "usage.collection_finalized",
            project_id=self.project.id, task_id=task.id, attempt_id=attempt.id,
            event_id="final-" + attempt.id,
            payload_json=json.dumps({
                "schema_version": 1, "attempt_id": attempt.id,
                "status": "exact"}),
            clock=self.clock)
        self._append_reconciled(
            attempt, task, "evt-ucr-x",
            self._reconciled_payload(attempt, "final-" + attempt.id))
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)

    def test_malformed_reconciled_marker_fails_closed(self):
        task, attempt = self.terminal_attempt()
        finalized = self.finalize_unavailable(attempt.id)
        self._append_reconciled(
            attempt, task, "evt-ucr-corrupt", None, raw="not json")
        with self.assertRaises(ConflictError):
            self.reconcile(attempt.id)
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)
        # The corrupted fact never touched the finalized marker itself.
        self.assertEqual(len(self.event_rows(
            "usage.collection_finalized", attempt.id)), 1)
        self.assertEqual(
            json.loads(self.event_rows(
                "usage.collection_finalized", attempt.id)[0][5])["status"],
            "unavailable")
        self.assertEqual(finalized.kind, "usage.collection_finalized")

    def test_reconciled_marker_without_finalized_marker_fails_closed(self):
        task, attempt = self.terminal_attempt()
        self._append_reconciled(
            attempt, task, "evt-ucr-orphan",
            self._reconciled_payload(attempt, "evt-ucf-missing"))
        with self.assertRaises(ConflictError):
            usage.strict_task_records(self.conn, self.project.id, task.id)
        with self.assertRaises(ConflictError):
            self.service.get_task_usage(task.id)


class ReconcileStillUnavailableTests(ReconcileTestCase):
    def test_still_unavailable_ledger_reports_reason_and_writes_nothing(self):
        task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        finalized_before = self.event_rows(
            "usage.collection_finalized", attempt.id)[0]
        count_before = self.event_count()
        with self.observed(reason="ledger_invalid"):
            result = self.reconcile(attempt.id)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason_code"], "ledger_invalid")
        self.assertFalse(result["replayed"])
        self.assertIsNone(result["event_id"])
        self.assertIsNone(result["usage_id"])
        self.assertIsNone(result["total_tokens"])
        # Nothing appended: no marker, no binding, no usage record, and the
        # original finalized marker is byte-identical.
        self.assertEqual(self.event_count(), count_before)
        self.assertFalse(self.event_rows("usage.collection_reconciled",
                                         attempt.id))
        self.assertFalse(self.event_rows("usage.session_binding", attempt.id))
        self.assertEqual(self.event_rows(
            "usage.collection_finalized", attempt.id)[0], finalized_before)
        # The projection still shows the honest unavailable synthesis.
        self.assertFalse([row for row in usage.list_usage(
            self.conn, self.project.id) if row.attempt_id == attempt.id])
        strict = usage.strict_task_records(self.conn, self.project.id, task.id)
        self.assertEqual(strict[0].precision, "unavailable")
        self.assertIsNone(strict[0].total_tokens)

    def test_identity_missing_still_yields_honest_reason(self):
        _task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        count_before = self.event_count()
        with self.observed(reason="identity_missing"):
            result = self.reconcile(attempt.id)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason_code"], "identity_missing")
        self.assertEqual(self.event_count(), count_before)

    def test_bad_actor_or_reason_is_refused_before_any_write(self):
        _task, attempt = self.terminal_attempt()
        self.finalize_unavailable(attempt.id)
        count_before = self.event_count()
        for actor, reason in (("", "r"), ("a", ""), ("a", "x" * 2000),
                              (None, "r"), ("a", None)):
            with self.subTest(actor=actor, reason=reason):
                with self.assertRaises(ValidationError):
                    self.reconcile(attempt.id, actor=actor, reason=reason)
        self.assertEqual(self.event_count(), count_before)


class ReconcileCliTests(ReconcileTestCase):
    """The operational CLI: clean JSON, idempotent replay, honest refusals."""

    def setUp(self):
        super().setUp()
        try:  # CI runs `unittest discover -s tests` (flat sys.path)…
            from test_teamctl import TEAMCTL
        except ModuleNotFoundError:  # …module-style runs need the package path
            from tests.test_teamctl import TEAMCTL
        self.teamctl = TEAMCTL
        from teamcraft import fresh_start, runtime_adapter
        self.cli_root = (self.root / "cli-project").resolve()
        self.cli_root.mkdir()
        fresh_start.initialize_project_root(str(self.cli_root))
        conn = storage.connect(self.cli_root / ".teamcraft" / "teamcraft.db")
        try:
            self.cli_project_id = runtime_adapter.ensure_project(
                conn, str(self.cli_root))
            task = domain.create_task(
                conn, self.cli_project_id, "cli work", clock=self.clock)
            task = domain.apply_task_event(
                conn, task.id, "dependencies_satisfied",
                expected_version=task.version, clock=self.clock)
            attempt = domain.create_attempt(
                conn, task.id, expected_version=task.version, clock=self.clock)
            domain.transition_attempt(
                conn, attempt.id, "abandon", clock=self.clock)
            harness_usage.collect_terminal_usage(
                conn, self.cli_project_id, attempt.id,
                sessions_root=self.cli_root, clock=self.clock)
        finally:
            conn.close()
        self.cli_attempt_id = attempt.id

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.teamctl.main([
                *argv, "--cwd", str(self.cli_root),
                "--actor", "operator", "--reason", "ledger repaired",
            ])
        return code, out.getvalue().strip(), err.getvalue()

    def test_cli_reconciles_then_replays_idempotently(self):
        with self.observed(ledger=self.ledger()):
            code, raw, _err = self.run_cli("usage-recollect", self.cli_attempt_id)
            self.assertEqual(code, 0)
            payload = json.loads(raw)  # clean JSON on stdout
            self.assertEqual(payload["mode"], "attempt")
            result = payload["result"]
            self.assertEqual(result["status"], "reconciled")
            self.assertEqual(result["total_tokens"], 25)
            self.assertFalse(result["replayed"])

            code, raw, _err = self.run_cli("usage-recollect", self.cli_attempt_id)
            self.assertEqual(code, 0)
            replay = json.loads(raw)["result"]
            self.assertEqual(replay["status"], "reconciled")
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["event_id"], result["event_id"])

    def test_cli_project_mode_reports_every_attempt(self):
        with self.observed(ledger=self.ledger()):
            code, raw, _err = self.run_cli("usage-recollect", "--all-unavailable")
        self.assertEqual(code, 0)
        payload = json.loads(raw)
        self.assertEqual(payload["mode"], "all_unavailable")
        self.assertEqual(len(payload["results"]), 1)
        self.assertEqual(payload["results"][0]["status"], "reconciled")
        # Replay: the candidate set is now empty — idempotent by omission.
        code, raw, _err = self.run_cli("usage-recollect", "--all-unavailable")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["results"], [])

    def test_cli_requires_exactly_one_target(self):
        code, raw, err = self.run_cli("usage-recollect")
        self.assertEqual(code, 1)
        self.assertEqual(raw, "")
        self.assertIn("exactly one target", err)
        code, raw, err = self.run_cli(
            "usage-recollect", self.cli_attempt_id, "--all-unavailable")
        self.assertEqual(code, 1)
        self.assertEqual(raw, "")

    def test_cli_missing_attempt_fails_cleanly(self):
        code, raw, err = self.run_cli(
            "usage-recollect", "attempt-00000000-0000-0000-0000-000000000000")
        self.assertEqual(code, 1)
        self.assertEqual(raw, "")
        self.assertIn("cannot recollect usage", err)


if __name__ == "__main__":
    unittest.main()