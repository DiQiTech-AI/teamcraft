"""Tests for host-side automatic recollection of ledger_refused usage in console_worker."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from teamcraft import console_worker, domain, events, harness_usage, storage


def _seed_attempt(
    root: Path,
    *,
    reason_code: str = "ledger_refused",
    status: str = "unavailable",
    already_reconciled: bool = False,
) -> tuple[Path, str, str]:
    db_path = root / ".teamcraft" / "teamcraft.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    storage.migrate_to_head(db_path)
    conn = storage.connect(db_path)
    try:
        proj = domain.create_project(conn, "ReconcileProj", str(root))
        created = domain.create_task(conn, proj.id, "Work item")
        domain.recompute_ready(conn, proj.id)
        task = domain.get_task(conn, created.id)
        attempt = domain.create_attempt(conn, task.id, expected_version=task.version)
        attempt = domain.transition_attempt(conn, attempt.id, "start")
        attempt = domain.transition_attempt(conn, attempt.id, "activated")
        attempt = domain.transition_attempt(conn, attempt.id, "finish")
        with storage.transaction(conn):
            events.append_event(
                conn,
                "usage.collection_finalized",
                project_id=proj.id,
                task_id=task.id,
                attempt_id=attempt.id,
                payload_json=json.dumps({
                    "schema_version": 1,
                    "attempt_id": attempt.id,
                    "harness": "agy",
                    "native_session_id": "conv-1",
                    "status": status,
                    "reason_code": reason_code,
                    "binding_event_id": None,
                    "ledger_digest": None,
                    "usage_id": None,
                }),
            )
            if already_reconciled:
                events.append_event(
                    conn,
                    harness_usage.COLLECTION_RECONCILED_EVENT,
                    project_id=proj.id,
                    task_id=task.id,
                    attempt_id=attempt.id,
                    payload_json=json.dumps({
                        "schema_version": 1,
                        "attempt_id": attempt.id,
                        "status": "exact",
                    }),
                )
        return db_path, proj.id, attempt.id
    finally:
        conn.close()


class ConsoleWorkerReconcileRefusedTests(unittest.TestCase):
    def setUp(self) -> None:
        console_worker.clear_reconcile_cooldown()

    def tearDown(self) -> None:
        console_worker.clear_reconcile_cooldown()

    def test_reconciles_ledger_refused_attempt_and_skips_non_refused_reasons(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-cw-rec-") as tmp:
            root = Path(tmp).resolve()
            _, proj_id, attempt_id = _seed_attempt(root, reason_code="ledger_refused")
            fake_outcome = {
                "attempt_id": attempt_id,
                "status": "reconciled",
                "total_tokens": 12345,
            }
            with mock.patch(
                "teamcraft.console_worker.harness_usage.reconcile_terminal_usage",
                return_value=fake_outcome,
            ) as rec_mock:
                results = console_worker.reconcile_refused_usage(root)
            self.assertEqual(results, [fake_outcome])
            rec_mock.assert_called_once()
            args, kwargs = rec_mock.call_args
            self.assertEqual(args[1], proj_id)
            self.assertEqual(args[2], attempt_id)
            self.assertEqual(kwargs["actor"], "console-worker")

        # Non-ledger_refused reasons (e.g., ambiguous_session) must NOT be auto-reconciled.
        with tempfile.TemporaryDirectory(prefix="tc-cw-skip-") as tmp:
            root = Path(tmp).resolve()
            _seed_attempt(root, reason_code="ambiguous_session")
            with mock.patch(
                "teamcraft.console_worker.harness_usage.reconcile_terminal_usage",
            ) as rec_mock:
                results = console_worker.reconcile_refused_usage(root)
            self.assertEqual(results, [])
            rec_mock.assert_not_called()

        # Already-reconciled attempts must be skipped on the read-only fast path.
        with tempfile.TemporaryDirectory(prefix="tc-cw-done-") as tmp:
            root = Path(tmp).resolve()
            _seed_attempt(root, reason_code="ledger_refused", already_reconciled=True)
            with mock.patch("teamcraft.console_worker.storage.connect") as conn_mock:
                results = console_worker.reconcile_refused_usage(root)
            self.assertEqual(results, [])
            conn_mock.assert_not_called()

    def test_cooldown_prevents_tight_retry_when_reconcile_still_unavailable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-cw-cool-") as tmp:
            root = Path(tmp).resolve()
            _, _, attempt_id = _seed_attempt(root, reason_code="ledger_refused")
            unavail = {"attempt_id": attempt_id, "status": "unavailable", "reason_code": "ledger_refused"}
            with mock.patch(
                "teamcraft.console_worker.harness_usage.reconcile_terminal_usage",
                return_value=unavail,
            ) as rec_mock:
                first = console_worker.reconcile_refused_usage(root, now_monotonic=100.0)
                second = console_worker.reconcile_refused_usage(root, now_monotonic=120.0)
                third = console_worker.reconcile_refused_usage(
                    root,
                    now_monotonic=100.0 + console_worker.RECONCILE_REFUSED_COOLDOWN_SECONDS + 1.0,
                )
            self.assertEqual(len(first), 1)
            self.assertEqual(second, [])
            self.assertEqual(len(third), 1)
            self.assertEqual(rec_mock.call_count, 2)

    def test_loop_calls_reconcile_refused_usage_and_survives_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc-cw-loop-") as tmp:
            root = Path(tmp).resolve()
            (root / ".teamcraft").mkdir()
            stop = threading.Event()
            ready_calls = {"n": 0}

            def ready():
                ready_calls["n"] += 1
                return ready_calls["n"] <= 2

            with (
                mock.patch("teamcraft.console_worker.observe", return_value={"session_match": False, "error_kind": None}),
                mock.patch("teamcraft.console_worker.reconcile_refused_usage", side_effect=RuntimeError("boom")) as rec_mock,
            ):
                console_worker.loop(Path("teamctl.py"), root, 0.01, False, stop, ready)
            rec_mock.assert_called_once_with(root)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
