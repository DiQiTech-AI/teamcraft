"""Acceptance matrix for declarative, cross-machine milestone plan sync.

Every test uses a private temporary project.  In particular, this module must
never point ``StateStore`` at the repository checkout that contains the tests.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
import unittest
from unittest import mock

from teamcraft import commands, domain, leader, milestone_sync, milestones, storage
from teamcraft.errors import IdempotencyConflictError


REPO_ROOT = Path(__file__).resolve().parent.parent
TEAMCTL_PATH = REPO_ROOT / ".agents" / "skills" / "teamcraft" / "scripts" / "teamctl.py"
MILESTONE_EVENT_KINDS = (
    "project.milestone.created",
    "project.milestone.updated",
)


def _load_teamctl():
    spec = importlib.util.spec_from_file_location("teamctl_milestone_sync_under_test", TEAMCTL_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class MilestoneSyncTests(unittest.TestCase):
    """CTO acceptance cases T01 through T18."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.teamctl = _load_teamctl()

    def setUp(self) -> None:
        self.tempdir = TemporaryDirectory()
        self.base = Path(self.tempdir.name)
        self.root = self._root("project")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _root(self, name: str) -> Path:
        root = self.base / name
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _db(self, root: Path | None = None) -> Path:
        return (root or self.root) / ".teamcraft" / "teamcraft.db"

    def _run(self, *argv: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = self.teamctl.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code) if isinstance(exc.code, int) else 1
        return code, stdout.getvalue(), stderr.getvalue()

    def _ok(self, *argv: str) -> dict:
        code, out, err = self._run(*argv)
        self.assertEqual(code, 0, f"rc={code}; stdout={out!r}; stderr={err!r}")
        self.assertTrue(out.endswith("\n"))
        return json.loads(out)

    def _error(self, expected: str, *argv: str) -> dict:
        code, out, err = self._run(*argv)
        self.assertEqual(code, 1, f"stdout={out!r}; stderr={err!r}")
        self.assertEqual(out, "")
        payload = json.loads(err)["error"]
        self.assertEqual(payload["code"], expected, payload)
        self.assertEqual(set(payload), {"code", "message", "index", "field"})
        return payload

    @staticmethod
    def _plan(*items: dict) -> dict:
        return {"schema_version": 1, "milestones": list(items)}

    @staticmethod
    def _item(
        title: str,
        description: str = "",
        status: str = "planned",
        position: int = 0,
    ) -> dict:
        return {
            "title": title,
            "description": description,
            "status": status,
            "position": position,
        }

    def _write_plan(self, root: Path, name: str = "plan.json", *items: dict) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            (
                json.dumps(
                    self._plan(*items),
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
                + "\n"
            ).encode("utf-8")
        )
        return path

    def _init(self, root: Path | None = None) -> str:
        return self.teamctl.StateStore(root or self.root).ensure_project()

    def _seed(self, root: Path, *items: dict) -> tuple[str, list[milestones.ProjectMilestone]]:
        project_id = self._init(root)
        conn = storage.connect(self._db(root))
        try:
            created = [
                milestones.create_milestone(
                    conn,
                    project_id,
                    item["title"],
                    description=item.get("description", ""),
                    status=item.get("status", "planned"),
                    position=item.get("position", 0),
                )
                for item in items
            ]
        finally:
            conn.close()
        return project_id, created

    def _rows(self, root: Path, project_id: str) -> list[milestones.ProjectMilestone]:
        conn = storage.connect(self._db(root))
        try:
            return milestones.project_milestones(conn, project_id)
        finally:
            conn.close()

    def _count_events(self, root: Path, kinds: tuple[str, ...] = MILESTONE_EVENT_KINDS) -> int:
        conn = storage.connect(self._db(root))
        try:
            placeholders = ",".join("?" for _ in kinds)
            return int(
                conn.execute(
                    f"SELECT COUNT(*) FROM events WHERE kind IN ({placeholders})", kinds
                ).fetchone()[0]
            )
        finally:
            conn.close()

    @staticmethod
    def _four_fields(rows: list[milestones.ProjectMilestone]) -> list[tuple]:
        return sorted(
            (row.title, row.description, row.status, row.position) for row in rows
        )

    def test_t01_independent_projects_round_trip(self) -> None:
        root_a, root_b = self._root("machine-a"), self._root("machine-b")
        wanted = (
            self._item("Foundation", "核心模型", "active", 10),
            self._item("Delivery", "交付", "blocked", 20),
        )
        project_a, rows_a = self._seed(root_a, *wanted)
        task = self._ok(
            "task-create", "--cwd", str(root_a), "--title", "A-only task",
            "--milestone-id", rows_a[0].id, "--idempotency-key", "t01-task",
        )["task"]
        self._ok("milestone-export", "--cwd", str(root_a), "--file", "plan.json")
        shutil.copyfile(root_a / "plan.json", root_b / "plan.json")
        imported = self._ok(
            "milestone-import", "--cwd", str(root_b), "--file", "plan.json",
            "--sync-status", "--idempotency-key", "t01-import",
        )
        self.assertEqual(imported["counts"]["create"], 2)
        project_b = self.teamctl.StateStore(root_b).ensure_project()
        rows_b = self._rows(root_b, project_b)
        self.assertEqual(self._four_fields(rows_b), self._four_fields(rows_a))
        self.assertTrue({row.id for row in rows_a}.isdisjoint(row.id for row in rows_b))
        conn = storage.connect(self._db(root_b))
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
        finally:
            conn.close()
        self.assertIsNotNone(task["task_id"])
        self.assertNotEqual(project_a, project_b)

    def test_t02_missing_database_preview_then_initializes_v17(self) -> None:
        self._write_plan(self.root, "plan.json", self._item("New", position=10))
        preview = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json", "--dry-run",
        )
        self.assertEqual(preview["counts"], {
            "create": 1, "update": 0, "unchanged": 0, "local_only": 0,
        })
        self.assertFalse((self.root / ".teamcraft").exists())
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t02-import",
        )
        self.assertEqual(result["state"], "confirmed")
        conn = sqlite3.connect(self._db())
        try:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 17)
        finally:
            conn.close()

    def test_t03_deterministic_export_ignores_identity_and_insertion_order(self) -> None:
        root_a, root_b = self._root("order-a"), self._root("order-b")
        first = self._item("Later", "二", "blocked", 20)
        second = self._item("Earlier", "一", "active", 10)
        self._seed(root_a, first, second)
        self._seed(root_b, second, first)
        self._ok("milestone-export", "--cwd", str(root_a), "--file", "one.json")
        self._ok("milestone-export", "--cwd", str(root_a), "--file", "two.json")
        self._ok("milestone-export", "--cwd", str(root_b), "--file", "other.json")
        a = (root_a / "one.json").read_bytes()
        self.assertEqual(a, (root_a / "two.json").read_bytes())
        self.assertEqual(a, (root_b / "other.json").read_bytes())
        self.assertFalse(a.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(a.endswith(b"\n") and not a.endswith(b"\n\n"))

    def test_t04_same_key_replay_has_no_milestone_events(self) -> None:
        self._write_plan(self.root, "plan.json", self._item("Stage"))
        first = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t04-key",
        )
        before = self._count_events(self.root)
        replay = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t04-key",
        )
        self.assertEqual(replay["command_id"], first["command_id"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(self._count_events(self.root), before)

    def test_t05_new_key_is_unchanged_and_adds_no_milestone_events(self) -> None:
        self._write_plan(self.root, "plan.json", self._item("Stage"))
        self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t05-first",
        )
        before = self._count_events(self.root)
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t05-second",
        )
        self.assertEqual(result["counts"]["unchanged"], 1)
        self.assertEqual(result["changes"], [])
        self.assertEqual(self._count_events(self.root), before)

    def test_t06_idempotency_conflicts_on_plan_or_policy(self) -> None:
        path = self._write_plan(self.root, "plan.json", self._item("Stage", "v1"))
        self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t06-key",
        )
        path.write_text(
            json.dumps(self._plan(self._item("Stage", "v2")), indent=2) + "\n",
            encoding="utf-8",
        )
        self._error(
            "IDEMPOTENCY_CONFLICT", "milestone-import", "--cwd", str(self.root),
            "--file", "plan.json", "--idempotency-key", "t06-key",
        )
        path.write_text(
            json.dumps(self._plan(self._item("Stage", "v1")), indent=2) + "\n",
            encoding="utf-8",
        )
        self._error(
            "IDEMPOTENCY_CONFLICT", "milestone-import", "--cwd", str(self.root),
            "--file", "plan.json", "--sync-status", "--idempotency-key", "t06-key",
        )
        preview = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json", "--dry-run",
        )
        conn = storage.connect(self._db())
        try:
            foreign = domain.create_project(conn, "foreign", str(self.root / "foreign"))
            foreign_payload = json.dumps({
                "project_id": foreign.id,
                "schema_version": 1,
                "plan_sha256": preview["plan_sha256"],
                "sync_status": False,
            }, sort_keys=True, separators=(",", ":"))
            foreign_evidence = json.dumps(
                {"project_id": foreign.id}, sort_keys=True, separators=(",", ":")
            )
            commands.submit_command(
                conn,
                idempotency_key="t06-project",
                kind="project.milestone.import",
                payload_json=foreign_payload,
                evidence_json=foreign_evidence,
                ttl_seconds=60,
            )
        finally:
            conn.close()
        self._error(
            "IDEMPOTENCY_CONFLICT", "milestone-import", "--cwd", str(self.root),
            "--file", "plan.json", "--idempotency-key", "t06-project",
        )

    def test_t07_default_merge_clears_fields_and_preserves_status(self) -> None:
        project_id, _ = self._seed(
            self.root, self._item("Stage", "old", "active", 10)
        )
        self._write_plan(
            self.root, "plan.json", self._item("Stage", "", "completed", 0)
        )
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t07-key",
        )
        self.assertEqual(result["changes"], [{
            "title": "Stage", "action": "update", "fields": ["description", "position"],
        }])
        row = self._rows(self.root, project_id)[0]
        self.assertEqual((row.description, row.position, row.status), ("", 0, "active"))

    def test_t08_sync_status_does_not_change_task_state_or_assignment(self) -> None:
        project_id, rows = self._seed(
            self.root, self._item("Stage", status="active", position=10)
        )
        task = self._ok(
            "task-create", "--cwd", str(self.root), "--title", "Bound",
            "--milestone-id", rows[0].id, "--idempotency-key", "t08-task",
        )["task"]
        self._write_plan(
            self.root, "plan.json", self._item("Stage", status="completed", position=10)
        )
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--sync-status", "--idempotency-key", "t08-key",
        )
        self.assertEqual(result["changes"][0]["fields"], ["status"])
        conn = storage.connect(self._db())
        try:
            row = conn.execute("SELECT status FROM tasks WHERE id=?", (task["task_id"],)).fetchone()
            self.assertEqual(str(row[0]), task["status"])
            self.assertEqual(
                milestones.current_task_milestone(conn, project_id, task["task_id"]), rows[0].id
            )
        finally:
            conn.close()

    def test_t09_local_only_and_empty_plan_never_delete_or_unbind(self) -> None:
        project_id, rows = self._seed(self.root, self._item("Local only", position=10))
        task_id = self._ok(
            "task-create", "--cwd", str(self.root), "--title", "Protected task",
            "--milestone-id", rows[0].id, "--idempotency-key", "t09-task",
        )["task"]["task_id"]
        self._write_plan(self.root, "empty.json")
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "empty.json",
            "--idempotency-key", "t09-key",
        )
        self.assertEqual(result["counts"]["local_only"], 1)
        conn = storage.connect(self._db())
        try:
            self.assertEqual(len(milestones.project_milestones(conn, project_id)), 1)
            self.assertEqual(
                milestones.current_task_milestone(conn, project_id, task_id), rows[0].id
            )
        finally:
            conn.close()

    def test_t10_duplicates_ambiguity_and_rename(self) -> None:
        duplicate = self._item("Same")
        self._write_plan(self.root, "duplicate.json", duplicate, duplicate)
        self._error(
            "DUPLICATE_TITLE", "milestone-import", "--cwd", str(self.root),
            "--file", "duplicate.json", "--dry-run",
        )

        local = self._root("local-duplicates")
        self._seed(local, self._item("Same"), self._item("Same", position=1))
        self._write_plan(local, "plan.json", self._item("Same"))
        self._error(
            "DUPLICATE_TITLE", "milestone-import", "--cwd", str(local),
            "--file", "plan.json", "--dry-run",
        )

        ambiguous = self._root("ambiguous")
        project_id = self._init(ambiguous)
        decomposed = "Cafe\u0301"
        normalized = unicodedata.normalize("NFC", decomposed)
        conn = storage.connect(self._db(ambiguous))
        try:
            events = self.teamctl._events
            events.append_event(
                conn,
                "project.milestone.created",
                project_id=project_id,
                payload_json=json.dumps({
                    "milestone_id": "milestone-t10-ambiguous",
                    "title": decomposed,
                    "description": "",
                    "status": "planned",
                    "position": 0,
                }),
            )
        finally:
            conn.close()
        self._write_plan(ambiguous, "plan.json", self._item(normalized))
        self._error(
            "AMBIGUOUS_TITLE", "milestone-import", "--cwd", str(ambiguous),
            "--file", "plan.json", "--dry-run",
        )

        renamed = self._root("renamed")
        rename_pid, _ = self._seed(renamed, self._item("Old title"))
        self._write_plan(renamed, "plan.json", self._item("New title"))
        self._ok(
            "milestone-import", "--cwd", str(renamed), "--file", "plan.json",
            "--idempotency-key", "t10-rename",
        )
        self.assertEqual(
            {row.title for row in self._rows(renamed, rename_pid)},
            {"Old title", "New title"},
        )

    def test_t11_dry_run_is_byte_for_byte_read_only(self) -> None:
        self._seed(self.root, self._item("Stage", "old", position=10))
        self._write_plan(self.root, "plan.json", self._item("Stage", "new", position=20))
        runtime = self.root / ".teamcraft"
        checkpoint = sqlite3.connect(self._db())
        try:
            checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            checkpoint.close()
        Path(f"{self._db()}-wal").unlink(missing_ok=True)
        Path(f"{self._db()}-shm").unlink(missing_ok=True)
        self.assertEqual(
            sorted(path.name for path in runtime.iterdir()), ["teamcraft.db"]
        )
        db_before = self._db().read_bytes()
        tree_before = sorted(
            (path.relative_to(self.root).as_posix(), path.stat().st_size)
            for path in self.root.rglob("*") if path.is_file()
        )
        preview = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json", "--dry-run",
        )
        self.assertEqual(self._db().read_bytes(), db_before)
        self.assertEqual(sorted(
            (path.relative_to(self.root).as_posix(), path.stat().st_size)
            for path in self.root.rglob("*") if path.is_file()
        ), tree_before)
        result = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json",
            "--idempotency-key", "t11-key",
        )
        self.assertEqual(preview["counts"], result["counts"])
        self.assertEqual(preview["changes"], result["changes"])

        live = self._root("live-wal")
        live_project = self._init(live)
        self._write_plan(live, "plan.json", self._item("WAL committed", position=30))
        writer = storage.connect(self._db(live))
        try:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            milestones.create_milestone(
                writer, live_project, "WAL committed", position=30
            )
            wal_path = Path(f"{self._db(live)}-wal")
            self.assertTrue(wal_path.is_file())
            live_before = {
                path.name: path.read_bytes()
                for path in (live / ".teamcraft").iterdir()
                if path.is_file()
            }
            live_preview = self._ok(
                "milestone-import", "--cwd", str(live), "--file", "plan.json", "--dry-run",
            )
            self.assertEqual(live_preview["counts"]["unchanged"], 1)
            self.assertEqual(live_preview["counts"]["create"], 0)
            live_after = {
                path.name: path.read_bytes()
                for path in (live / ".teamcraft").iterdir()
                if path.is_file()
            }
            self.assertEqual(set(live_after), set(live_before))
            self.assertEqual(live_after["teamcraft.db"], live_before["teamcraft.db"])
            self.assertEqual(live_after["teamcraft.db-wal"], live_before["teamcraft.db-wal"])
            # Checkpoint without truncating the WAL, then commit a smaller write
            # so stale tail frames from the prior WAL salt remain on disk.
            ckpt_conn = sqlite3.connect(self._db(live))
            try:
                ckpt_conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            finally:
                ckpt_conn.close()
            milestones.create_milestone(
                writer, live_project, "WAL post-checkpoint", position=40
            )
            self._write_plan(
                live,
                "plan.json",
                self._item("WAL committed", position=30),
                self._item("WAL post-checkpoint", position=40),
            )
            post_before = {
                path.name: path.read_bytes()
                for path in (live / ".teamcraft").iterdir()
                if path.is_file()
            }
            post_preview = self._ok(
                "milestone-import", "--cwd", str(live), "--file", "plan.json", "--dry-run",
            )
            self.assertEqual(post_preview["counts"]["unchanged"], 2)
            self.assertEqual(post_preview["counts"]["create"], 0)
            post_after = {
                path.name: path.read_bytes()
                for path in (live / ".teamcraft").iterdir()
                if path.is_file()
            }
            self.assertEqual(set(post_after), set(post_before))
            self.assertEqual(post_after["teamcraft.db"], post_before["teamcraft.db"])
            self.assertEqual(post_after["teamcraft.db-wal"], post_before["teamcraft.db-wal"])
        finally:
            writer.close()

    def test_t12_strict_json_rejections(self) -> None:
        cases = {
            "unknown.json": (b'{"schema_version":1,"milestones":[],"extra":1}', "INVALID_PLAN"),
            "missing.json": (b'{"schema_version":1}', "INVALID_PLAN"),
            "duplicate-key.json": (
                b'{"schema_version":1,"schema_version":1,"milestones":[]}', "INVALID_JSON"
            ),
            "bad-utf8.json": (
                b'{"schema_version":1,"milestones":[]}' + b"\xff", "INVALID_UTF8"
            ),
            "bom.json": (
                b'\xef\xbb\xbf{"schema_version":1,"milestones":[]}', "INVALID_UTF8"
            ),
            "nan.json": (
                b'{"schema_version":1,"milestones":[{"title":"X","description":"",'
                b'"status":"planned","position":NaN}]}', "INVALID_JSON"
            ),
            "surrogate.json": (
                b'{"schema_version":1,"milestones":[{"title":"\\ud800","description":"",'
                b'"status":"planned","position":0}]}', "INVALID_JSON"
            ),
            "null.json": (b'{"schema_version":1,"milestones":null}', "INVALID_PLAN"),
            "schema-bool.json": (b'{"schema_version":true,"milestones":[]}', "UNSUPPORTED_SCHEMA"),
            "schema-two.json": (b'{"schema_version":2,"milestones":[]}', "UNSUPPORTED_SCHEMA"),
            "bool-position.json": (
                json.dumps(self._plan(self._item("X", position=True))).encode(), "INVALID_PLAN"
            ),
            "range.json": (
                json.dumps(self._plan(self._item("X", position=2147483648))).encode(),
                "INVALID_PLAN",
            ),
            "non-nfc.json": (
                json.dumps(self._plan(self._item("Cafe\u0301"))).encode(), "INVALID_PLAN"
            ),
            "title-control.json": (
                json.dumps(self._plan(self._item("line\nfeed"))).encode(), "INVALID_PLAN"
            ),
            "description-control.json": (
                json.dumps(self._plan(self._item("X", "line\rreturn"))).encode(), "INVALID_PLAN"
            ),
            "deep.json": (
                b'{"schema_version":1,"milestones":[],"x":[[[[[[[[[0]]]]]]]]]}', "INVALID_JSON"
            ),
        }
        for name, (raw, expected) in cases.items():
            with self.subTest(name=name):
                (self.root / name).write_bytes(raw)
                self._error(
                    expected, "milestone-import", "--cwd", str(self.root),
                    "--file", name, "--dry-run",
                )
        (self.root / "too-large.json").write_bytes(b" " * (1048576 + 1))
        self._error(
            "FILE_TOO_LARGE", "milestone-import", "--cwd", str(self.root),
            "--file", "too-large.json", "--dry-run",
        )

    def test_t13_path_attacks_are_rejected(self) -> None:
        self._write_plan(self.root, "safe.json")
        unsafe = [
            str(self.root / "safe.json"), "../safe.json", "./safe.json", "a//safe.json",
            ".teamcraft/x.json", ".HERDR-TEAM/x.json", ".Git/x.json", "safe.txt",
        ]
        for value in unsafe:
            with self.subTest(path=value):
                self._error(
                    "UNSAFE_PATH", "milestone-import", "--cwd", str(self.root),
                    "--file", value, "--dry-run",
                )
        outside = self._root("outside")
        self._write_plan(outside, "target.json")
        if hasattr(os, "symlink"):
            os.symlink(outside, self.root / "linked-dir")
            os.symlink(outside / "target.json", self.root / "linked-file.json")
            for value in ("linked-dir/target.json", "linked-file.json"):
                with self.subTest(path=value):
                    self._error(
                        "UNSAFE_PATH", "milestone-import", "--cwd", str(self.root),
                        "--file", value, "--dry-run",
                    )
        os.link(self.root / "safe.json", self.root / "hard.json")
        self._error(
            "UNSAFE_PATH", "milestone-import", "--cwd", str(self.root),
            "--file", "hard.json", "--dry-run",
        )
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe.json")
            self._error(
                "UNSAFE_PATH", "milestone-import", "--cwd", str(self.root),
                "--file", "pipe.json", "--dry-run",
            )

    def test_t14_sensitive_content_is_rejected_without_echo(self) -> None:
        samples = (
            "password=hunter2", "Authorization: Bearer abc", "-----BEGIN PRIVATE KEY-----",
            "sk-secretvalue", "https://user:pass@example.invalid", "/Users/alice/secret",
            r"C:\Users\alice\secret", r"\\server\share", "attempt_id=private-id",
        )
        for index, secret in enumerate(samples):
            name = f"secret-{index}.json"
            self._write_plan(self.root, name, self._item("Stage", secret))
            code, out, err = self._run(
                "milestone-import", "--cwd", str(self.root), "--file", name, "--dry-run",
            )
            self.assertEqual((code, out), (1, ""))
            self.assertEqual(json.loads(err)["error"]["code"], "SENSITIVE_CONTENT")
            self.assertNotIn(secret, err)
            export_root = self._root(f"sensitive-export-{index}")
            item = self._item(secret) if index % 2 else self._item("Stage", secret)
            self._seed(export_root, item)
            code, out, err = self._run(
                "milestone-export", "--cwd", str(export_root), "--file", "out.json",
            )
            self.assertEqual((code, out), (1, ""))
            self.assertEqual(json.loads(err)["error"]["code"], "SENSITIVE_CONTENT")
            self.assertNotIn(secret, err)

    def test_t15_faults_roll_back_the_whole_import(self) -> None:
        self._write_plan(
            self.root, "plan.json", self._item("One"), self._item("Two", position=10)
        )
        original_create = self.teamctl._milestones.create_milestone
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("injected create failure")
            return original_create(*args, **kwargs)

        with mock.patch.object(self.teamctl._milestones, "create_milestone", side_effect=fail_second):
            self._error(
                "IMPORT_FAILED", "milestone-import", "--cwd", str(self.root),
                "--file", "plan.json", "--idempotency-key", "t15-create",
            )
        self.assertEqual(self._count_events(self.root), 0)

        with mock.patch.object(
            self.teamctl._commands, "confirm_command", side_effect=RuntimeError("confirm failed")
        ):
            self._error(
                "IMPORT_FAILED", "milestone-import", "--cwd", str(self.root),
                "--file", "plan.json", "--idempotency-key", "t15-confirm",
            )
        self.assertEqual(self._count_events(self.root), 0)

        original_require = self.teamctl._leader.require_project_lease
        lease_checks = 0

        def lose_final(*args, **kwargs):
            nonlocal lease_checks
            lease_checks += 1
            if lease_checks >= 2:
                raise self.teamctl._leader.StaleLeaderError(
                    "injected lease loss", scope="project:t15", epoch=1
                )
            return original_require(*args, **kwargs)

        with mock.patch.object(
            self.teamctl._leader, "require_project_lease", side_effect=lose_final
        ):
            self._error(
                "LEASE_LOST", "milestone-import", "--cwd", str(self.root),
                "--file", "plan.json", "--idempotency-key", "t15-lease",
            )
        self.assertEqual(self._count_events(self.root), 0)

    def test_t16_concurrency_scope_pending_command_and_bad_databases(self) -> None:
        project_id = self._init()
        self._write_plan(self.root, "plan.json", self._item("Stage"))
        conn = storage.connect(self._db())
        try:
            busy = leader.acquire_or_renew(
                conn, leader.project_scope(project_id), "foreign-holder", ttl_seconds=120
            )
        finally:
            conn.close()
        self._error(
            "LEASE_BUSY", "milestone-import", "--cwd", str(self.root),
            "--file", "plan.json", "--idempotency-key", "t16-busy",
        )
        conn = storage.connect(self._db())
        try:
            leader.release(conn, busy.scope, busy.holder_id, epoch=busy.epoch)
        finally:
            conn.close()
        self._error(
            "PROJECT_SCOPE_MISMATCH", "milestone-import", "--cwd", str(self.root),
            "--project-id", "project-wrong", "--file", "plan.json", "--dry-run",
        )

        preview = self._ok(
            "milestone-import", "--cwd", str(self.root), "--file", "plan.json", "--dry-run",
        )
        payload = json.dumps({
            "project_id": project_id,
            "schema_version": 1,
            "plan_sha256": preview["plan_sha256"],
            "sync_status": False,
        }, sort_keys=True, separators=(",", ":"))
        evidence = json.dumps({"project_id": project_id}, sort_keys=True, separators=(",", ":"))
        conn = storage.connect(self._db())
        try:
            commands.submit_command(
                conn,
                idempotency_key="t16-pending",
                kind="project.milestone.import",
                payload_json=payload,
                evidence_json=evidence,
            )
        finally:
            conn.close()
        self._error(
            "COMMAND_NOT_CONFIRMED", "milestone-import", "--cwd", str(self.root),
            "--file", "plan.json", "--idempotency-key", "t16-pending",
        )

        old = self._root("old-db")
        (old / ".teamcraft").mkdir()
        conn = sqlite3.connect(self._db(old))
        conn.execute("PRAGMA user_version=16")
        conn.close()
        self._write_plan(old, "plan.json")
        self._error(
            "INCOMPATIBLE_DATABASE", "milestone-import", "--cwd", str(old),
            "--file", "plan.json", "--dry-run",
        )
        corrupt = self._root("corrupt-db")
        (corrupt / ".teamcraft").mkdir()
        self._db(corrupt).write_bytes(b"not sqlite")
        self._write_plan(corrupt, "plan.json")
        self._error(
            "RUNTIME_REFUSED", "milestone-import", "--cwd", str(corrupt),
            "--file", "plan.json", "--dry-run",
        )

    def test_t17_export_overwrite_and_atomic_failure_cleanup(self) -> None:
        self._seed(self.root, self._item("Stage"))
        destination = self.root / "plan.json"
        destination.write_text("keep", encoding="utf-8")
        self._error(
            "FILE_EXISTS", "milestone-export", "--cwd", str(self.root), "--file", "plan.json",
        )
        self.assertEqual(destination.read_text(encoding="utf-8"), "keep")
        self._ok(
            "milestone-export", "--cwd", str(self.root), "--file", "plan.json", "--force",
        )
        self.assertEqual(json.loads(destination.read_text())["schema_version"], 1)
        before = destination.read_bytes()
        entries_before = sorted(path.name for path in self.root.iterdir())
        with mock.patch.object(self.teamctl.os, "replace", side_effect=OSError("injected")):
            self._error(
                "FILE_IO", "milestone-export", "--cwd", str(self.root),
                "--file", "plan.json", "--force",
            )
        self.assertEqual(destination.read_bytes(), before)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), entries_before)

    def test_t18_existing_milestones_and_bundled_core_remain_compatible(self) -> None:
        project_id = self._init()
        conn = storage.connect(self._db())
        try:
            milestone = milestones.create_milestone(conn, project_id, "Classic", position=10)
            milestones.update_milestone(
                conn, project_id, milestone.id, description="still works", status="active"
            )
            task = domain.create_task(conn, project_id, "Classic task")
            milestones.assign_task(conn, project_id, milestone.id, task.id)
            self.assertEqual(
                milestones.current_task_milestone(conn, project_id, task.id), milestone.id
            )
        finally:
            conn.close()
        self.assertTrue(callable(self.teamctl._milestones.project_milestones))
        offline = self._root("offline")
        offline_scripts = offline / "scripts"
        shutil.copytree(TEAMCTL_PATH.parent, offline_scripts)
        offline_project = self._root("offline-project")
        self._write_plan(offline_project, "plan.json", self._item("Offline"))
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                str(offline_scripts / "teamctl.py"),
                "milestone-import",
                "--cwd",
                str(offline_project),
                "--file",
                "plan.json",
                "--dry-run",
            ],
            cwd=offline,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout)["counts"]["create"], 1)
        self.assertFalse((offline_project / ".teamcraft").exists())

    def test_cli_and_shared_core_single_source_export_and_idempotency(self) -> None:
        source_root = self._root("single-source-export")
        target_root = self._root("single-source-import")
        source_pid, _ = self._seed(
            source_root,
            self._item("Beta", "第二阶段", "blocked", 20),
            self._item("Alpha", "第一阶段", "active", 10),
        )
        cli_exported = self._ok(
            "milestone-export", "--cwd", str(source_root), "--file", "plan.json"
        )
        exported_bytes = (source_root / "plan.json").read_bytes()
        conn = storage.connect(self._db(source_root))
        try:
            core_exported = milestone_sync.export_project_milestones_plan(
                conn, source_pid
            )
        finally:
            conn.close()
        self.assertEqual(
            exported_bytes, core_exported["canonical_json"].encode("utf-8")
        )
        self.assertEqual(cli_exported["plan_sha256"], core_exported["plan_sha256"])
        self.assertEqual(cli_exported["count"], core_exported["count"])

        shutil.copyfile(source_root / "plan.json", target_root / "plan.json")
        cli_imported = self._ok(
            "milestone-import",
            "--cwd",
            str(target_root),
            "--file",
            "plan.json",
            "--idempotency-key",
            "shared-cli-first",
        )
        self.assertFalse(cli_imported["replayed"])
        target_pid = self.teamctl.StateStore(target_root).ensure_project()
        plan, _raw, digest = milestone_sync.parse_milestone_plan_bytes(exported_bytes)
        conn = storage.connect(self._db(target_root))
        try:
            lease = leader.acquire_or_renew(
                conn, leader.project_scope(target_pid), "core-replay-holder", ttl_seconds=60
            )
            try:
                core_replay = milestone_sync.execute_milestone_import(
                    conn,
                    lease,
                    target_pid,
                    plan,
                    digest,
                    sync_status=False,
                    idempotency_key="shared-cli-first",
                )
                self.assertTrue(core_replay["replayed"])
                self.assertEqual(core_replay["command"].id, cli_imported["command_id"])
                self.assertEqual(core_replay["counts"], cli_imported["counts"])
                self.assertEqual(core_replay["changes"], cli_imported["changes"])

                with self.assertRaises(IdempotencyConflictError):
                    milestone_sync.execute_milestone_import(
                        conn,
                        lease,
                        target_pid,
                        plan,
                        digest,
                        sync_status=True,
                        idempotency_key="shared-cli-first",
                    )

                core_first = milestone_sync.execute_milestone_import(
                    conn,
                    lease,
                    target_pid,
                    plan,
                    digest,
                    sync_status=False,
                    idempotency_key="shared-core-first",
                )
                self.assertFalse(core_first["replayed"])
            finally:
                leader.release(conn, lease.scope, lease.holder_id, epoch=lease.epoch)
        finally:
            conn.close()

        cli_replay = self._ok(
            "milestone-import",
            "--cwd",
            str(target_root),
            "--file",
            "plan.json",
            "--idempotency-key",
            "shared-core-first",
        )
        self.assertTrue(cli_replay["replayed"])
        self.assertEqual(cli_replay["command_id"], core_first["command"].id)
        self._error(
            "IDEMPOTENCY_CONFLICT",
            "milestone-import",
            "--cwd",
            str(target_root),
            "--file",
            "plan.json",
            "--sync-status",
            "--idempotency-key",
            "shared-core-first",
        )

    def test_stale_bundled_core_fails_closed_without_writing_files(self) -> None:
        export_root = self._root("stale-export")
        self._seed(export_root, self._item("Stage", "desc", "active", 10))
        import_root = self._root("stale-import")
        self._write_plan(import_root, "plan.json", self._item("Stage", position=10))
        with mock.patch.object(self.teamctl, "_milestone_sync", None):
            self._error(
                "RUNTIME_REFUSED",
                "milestone-export",
                "--cwd",
                str(export_root),
                "--file",
                "exported.json",
            )
            self._error(
                "RUNTIME_REFUSED",
                "milestone-import",
                "--cwd",
                str(import_root),
                "--file",
                "plan.json",
                "--dry-run",
            )
        self.assertFalse((export_root / "exported.json").exists())
        self.assertFalse((import_root / ".teamcraft").exists())


if __name__ == "__main__":
    unittest.main()
