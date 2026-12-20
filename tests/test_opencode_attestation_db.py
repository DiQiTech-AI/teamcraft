"""Synthetic SQLite facts for the OpenCode attestation projection.

These exercises deliberately call the projection below the platform sandbox.
The parent-process tests cover that boundary separately; this file never opens a
user OpenCode store.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teamcraft import opencode_usage as ou
from teamcraft.errors import ValidationError


NATIVE = "ses_ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ROOT = "/synthetic/project"


class ProjectionFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="teamcraft-opencode-att-")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "opencode.db"
        self.conn = sqlite3.connect(self.path)
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT);
        CREATE TABLE session_v2 (
          id TEXT PRIMARY KEY, project_id TEXT, directory TEXT, workspace_id TEXT,
          parent_id TEXT, fork_session_id TEXT, fork_boundary TEXT, revert TEXT,
          time_compacting INTEGER, time_archived INTEGER, time_suspended INTEGER,
          time_created INTEGER, time_updated INTEGER, tokens_input INTEGER,
          tokens_output INTEGER, tokens_reasoning INTEGER, tokens_cache_read INTEGER,
          tokens_cache_write INTEGER, model TEXT);
        CREATE INDEX session_v2_parent_idx ON session_v2(parent_id);
        CREATE TABLE session_message (
          id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER,
          time_created INTEGER, time_updated INTEGER, data TEXT);
        CREATE INDEX session_message_session_time_created_id_idx
          ON session_message(session_id, time_created, id);
        CREATE INDEX session_message_session_seq_idx ON session_message(session_id, seq);
        """)
        self.conn.execute("INSERT INTO project VALUES (?, ?)", ("p", ROOT))

    def _session(self, *, model=None, parent=None, directory=ROOT, tokens=(3, 2, 0, 0, 0)):
        self.conn.execute(
            "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (NATIVE, "p", directory, None, parent, None, None, None, None, None, None,
             1000, 9000, *tokens, model),
        )

    def _assistant(self, mid="m1", *, completed=2000, provider="deepseek",
                   model="deepseek-flash", finish="stop", error=None, retry=None,
                   seq=1, tokens=(3, 2, 0, 0, 0)):
        data = {"time": {"created": 1500, "completed": completed}, "finish": finish,
                "model": {"providerID": provider, "id": model},
                "tokens": {"input": tokens[0], "output": tokens[1],
                           "reasoning": tokens[2], "cache": {"read": tokens[3],
                           "write": tokens[4]}}}
        if error is not None:
            data["error"] = error
        if retry is not None:
            data["retry"] = retry
        self.conn.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                          (mid, NATIVE, "assistant", seq, 1500, completed, json.dumps(data)))

    def _schema(self):
        self.conn.commit()
        self.conn.execute("PRAGMA trusted_schema=OFF")
        self.conn.execute("PRAGMA query_only=ON")
        try:
            return ou._schema(self.conn)
        finally:
            self.conn.execute("PRAGMA query_only=OFF")

    def _project(self):
        return ou._project(self.conn, NATIVE, ROOT, 0, 10000, self._schema())

    def test_v2_deepseek_stop_is_attestable_and_deterministic(self):
        self._session(model=json.dumps({"providerID": "deepseek", "id": "deepseek-flash"}))
        self._assistant()
        first = self._project()
        self.assertEqual(first["digest"],
                         "019c1cb1f6866a97473ae327d118e82e749923c8990d40c59c1ae26cf783d9ac")
        second = self._project()
        self.assertTrue(first["attestable"])
        self.assertEqual(first["digest"], second["digest"])
        self.assertEqual(first["completed"], 2000)
        usage = ou._project_result(self.path, NATIVE, 0, 10000,
                                   {"provider": "deepseek", "model": "deepseek-flash"}, first)
        self.assertEqual(usage.attested_model, "deepseek-flash")
        self.assertEqual(usage.attested_response_at, usage.recorded_at)

    def test_v2_nonattestable_variants_keep_usage_projection(self):
        variants = ({"provider": "other"}, {"model": "other-model"},
                    {"finish": "length"})
        for variant in variants:
            with self.subTest(variant=variant):
                self.conn.execute("DELETE FROM session_message")
                self.conn.execute("DELETE FROM session_v2")
                self._session()
                self._assistant(**variant)
                result = self._project()
                self.assertFalse(result["attestable"])

    def test_error_and_retry_remain_reader_errors(self):
        for variant in ({"error": {"message": "x"}}, {"retry": 1}):
            with self.subTest(variant=variant):
                self.conn.execute("DELETE FROM session_message")
                self.conn.execute("DELETE FROM session_v2")
                self._session()
                self._assistant(**variant)
                with self.assertRaises(ou._Failure):
                    self._project()

    def test_completed_must_not_move_backwards_for_attestation(self):
        self._session(tokens=(6, 4, 0, 0, 0))
        self._assistant("a", completed=4000, seq=1)
        self._assistant("b", completed=3000, seq=2)
        result = self._project()
        self.assertFalse(result["attestable"])
        self.assertEqual(result["completed"], 4000)

    def test_duplicate_session_model_keys_cancel_attestation(self):
        self._session(model='{"providerID":"deepseek","providerID":"deepseek","id":"deepseek-flash"}')
        self._assistant()
        self.assertFalse(self._project()["attestable"])

    def test_project_result_refuses_tampered_attestation_shape(self):
        self._session()
        self._assistant()
        result = self._project()
        selection = {"provider": "deepseek", "model": "deepseek-flash"}
        missing = result.copy()
        del missing["attestable"]
        for bad in (missing, dict(result, extra=True), dict(result, attestable=1),
                    dict(result, attestable="true"), dict(result, native=NATIVE.lower()),
                    dict(result, count=0), dict(result, size=0), dict(result, completed=10001),
                    dict(result, digest="a" * 63), dict(result, model="other")):
            with self.assertRaises(ou._Failure):
                ou._project_result(self.path, NATIVE, 0, 10000, selection, bad)
        for change in ({"provider": "other"}, {"model": "other"}, {"attestable": False}):
            usage = ou._project_result(self.path, NATIVE, 0, 10000, None, result | change)
            self.assertIsNone(usage.attested_model)
            self.assertIsNone(usage.attested_response_at)
            self.assertEqual(usage.recorded_at, "1970-01-01T00:00:02+00:00")

    def test_v1_is_never_attestable(self):
        self.conn.executescript("""
        CREATE TABLE session (
          id TEXT PRIMARY KEY, project_id TEXT, directory TEXT, workspace_id TEXT,
          parent_id TEXT, revert TEXT, time_compacting INTEGER, time_created INTEGER,
          time_updated INTEGER, tokens_input INTEGER, tokens_output INTEGER,
          tokens_reasoning INTEGER, tokens_cache_read INTEGER, tokens_cache_write INTEGER);
        CREATE INDEX session_parent_idx ON session(parent_id);
        CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER,
                              time_updated INTEGER, data TEXT);
        CREATE INDEX message_session_time_created_id_idx ON message(session_id, time_created, id);
        """)
        self.conn.execute("INSERT INTO session VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (NATIVE, "p", ROOT, None, None, None, None, 1000, 3000,
                           3, 2, 0, 0, 0))
        data = {"role": "assistant", "time": {"created": 1500, "completed": 2000},
                "finish": "stop", "providerID": "deepseek", "modelID": "deepseek-flash",
                "tokens": {"input": 3, "output": 2, "reasoning": 0,
                           "cache": {"read": 0, "write": 0}, "total": 5}}
        self.conn.execute("INSERT INTO message VALUES (?,?,?,?,?)",
                          ("m", NATIVE, 1500, 2000, json.dumps(data)))
        result = self._project()
        self.assertFalse(result["attestable"])

    def test_wrong_session_or_project(self):
        self._session()
        self._assistant()
        for native, root in ((NATIVE.lower(), ROOT), (NATIVE, ROOT + "/other")):
            with self.assertRaises(ou._Failure):
                ou._project(self.conn, native, root, 0, 10000, self._schema())
        self.conn.execute("UPDATE project SET worktree='/'")
        with self.assertRaises(ou._Failure):
            self._project()

    def test_parent_and_child(self):
        self._session(parent="parent")
        self._assistant()
        with self.assertRaisesRegex(ou._Failure, "ambiguous_session"):
            self._project()
        self.conn.execute("UPDATE session_v2 SET parent_id=NULL")
        self.conn.execute("INSERT INTO session_v2(id,parent_id) VALUES('child',?)", (NATIVE,))
        with self.assertRaisesRegex(ou._Failure, "ambiguous_session"):
            self._project()

    def test_mixed_labels(self):
        self._session(tokens=(6, 4, 0, 0, 0))
        self._assistant()
        for change in ({"provider": "other"}, {"model": "other"}):
            self._assistant("m2", seq=2, **change)
            with self.assertRaisesRegex(ou._Failure, "ambiguous_session"):
                self._project()
            self.conn.execute("DELETE FROM session_message WHERE id='m2'")

    def test_invalid_assistant_and_size(self):
        self._session()
        self._assistant()
        raw, = self.conn.execute("SELECT data FROM session_message").fetchone()
        for data in (raw.replace(', "completed": 2000', ''),
                     raw.replace('"stop"', '"error"'),
                     raw.replace('"stop"', '"stop", "finish": "stop"'),
                     raw.ljust(ou.MAX_MESSAGE_DATA_BYTES + 1)):
            self.conn.execute("UPDATE session_message SET data=?", (data,))
            with self.assertRaisesRegex(ou._Failure, "ledger_invalid"):
                self._project()

    def test_large_message_within_limit_projects(self):
        # OpenCode 1.18 can attach multi-megabyte payloads to message data;
        # anything within the bounded per-message cap stays readable.
        self._session()
        self._assistant()
        data = {"time": {"created": 1500, "completed": 2000}, "finish": "stop",
                "model": {"providerID": "deepseek", "id": "deepseek-flash"},
                "tokens": {"input": 3, "output": 2, "reasoning": 0,
                           "cache": {"read": 0, "write": 0}},
                "content": [{"type": "text", "text": "z" * (4 * ou._MIB)}]}
        self.conn.execute("UPDATE session_message SET data=?", (json.dumps(data),))
        result = self._project()
        self.assertTrue(result["attestable"])
        self.assertEqual(result["total"], 5)

    @unittest.skipUnless(sys.platform == "darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK),
                         "requires Darwin sandbox-exec")
    def test_sandbox_probe(self):
        root = self.path.parent.resolve()
        self.conn.execute("UPDATE project SET worktree=?", (str(root),))
        self._session(directory=str(root))
        self._assistant()
        self.conn.commit()
        with mock.patch.object(ou, "_default_root", return_value=root):
            usage = ou.read_opencode_attestation(NATIVE, project_root=root, now=ou._EPOCH)
            if usage.reason == "reader_unavailable":
                self.skipTest("sandbox helper unavailable")
            self.assertEqual(usage.attested_response_at, "1970-01-01T00:00:02+00:00")
            self.conn.execute("UPDATE session_message SET data=replace(data,'2000','86400001')")
            self.conn.commit()
            late = ou.read_opencode_attestation(NATIVE, project_root=root, now=ou._EPOCH)
            self.assertEqual(late.reason, "ambiguous_session")


class ProbeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        patch = mock.patch.object(ou, "_default_root", return_value=self.root)
        self.lookup = patch.start()
        self.addCleanup(patch.stop)

    def probe(self):
        return ou.read_opencode_attestation(NATIVE, project_root=self.root, now=ou._EPOCH)

    def test_invalid_arguments_before_store_access(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        for native, root, now in (
            (NATIVE + "\n", self.root, ou._EPOCH),
            (NATIVE, Path("."), ou._EPOCH),
            (NATIVE, self.root / "missing", ou._EPOCH),
            (NATIVE, alias, ou._EPOCH),
            (NATIVE, self.root, datetime.min),
            (NATIVE, self.root, datetime.max.replace(tzinfo=timezone.utc)),
        ):
            with self.assertRaises(ValidationError):
                ou.read_opencode_attestation(native, project_root=root, now=now)
        self.lookup.assert_not_called()

    def test_sandbox_unavailable_never_opens_sqlite(self):
        with mock.patch.object(sys, "platform", "darwin"), \
             mock.patch.object(os, "access", return_value=False), \
             mock.patch.object(ou, "_run", side_effect=AssertionError), \
             mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            self.assertEqual(self.probe().reason, "reader_unavailable")
        self.lookup.assert_not_called()

    def test_wal_change_retries_once(self):
        reply = dict(native=NATIVE, sums=[1, 0, 0, 0, 0], total=1, count=1,
                     provider="deepseek", model="deepseek-flash", size=123,
                     completed=1500, digest="a" * 64, attestable=False)
        for stable in (True, False):
            snapshots = [[1, wal, 3] for wal in (1, 2, 2, 2 if stable else 3)]
            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(os, "access", return_value=True), \
                 mock.patch.object(ou, "_snapshot", side_effect=snapshots), \
                 mock.patch.object(ou, "_run", return_value=reply) as run:
                result = self.probe()
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[2], (NATIVE, str(self.root), 0, 86400000))
            self.assertEqual(run.call_args_list[0].args[3], run.call_args.args[3])
            self.assertEqual(result.reason, None if stable else "ledger_changed")
            self.assertIsNone(result.attested_response_at)
            self.assertIsNone(result.attested_model)

    def test_snapshot_rejects_unsafe_files(self):
        # A world-writable temp ancestor would mask every file-level rejection.
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            db = Path(directory).resolve() / "opencode.db"
            for suffix, size in (("", 1), ("-wal", 32), ("-shm", 32768)):
                path = db.with_name(db.name + suffix)
                path.write_bytes(bytes(size))
                path.chmod(0o600)
            self.assertTrue(ou._snapshot(db))
            other = db.with_name("other")
            other.hardlink_to(db)
            with self.assertRaisesRegex(ou._Failure, "ledger_refused"):
                ou._snapshot(db)
            other.unlink()
            db.chmod(0o622)
            with self.assertRaisesRegex(ou._Failure, "ledger_refused"):
                ou._snapshot(db)
            db.rename(other)
            other.chmod(0o600)
            db.symlink_to(other)
            with self.assertRaisesRegex(ou._Failure, "ledger_refused"):
                ou._snapshot(db)

    def test_snapshot_db_size_guard_uses_configured_limit(self):
        # Sparse files pin st_size at the configured bound without consuming
        # disk: a main database exactly at the limit is accepted, one byte
        # beyond is rejected. The WAL/SHM bounds stay tight and independent.
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            db = Path(directory).resolve() / "opencode.db"
            for suffix, size in (("", ou.MAX_DB_FILE_BYTES), ("-wal", 32),
                                 ("-shm", 32768)):
                path = db.with_name(db.name + suffix)
                with open(path, "wb") as handle:
                    handle.truncate(size)
                path.chmod(0o600)
            self.assertTrue(ou._snapshot(db))
            os.truncate(db, ou.MAX_DB_FILE_BYTES + 1)
            with self.assertRaisesRegex(ou._Failure, "ledger_invalid"):
                ou._snapshot(db)
            os.truncate(db, ou.MAX_DB_FILE_BYTES)
            os.truncate(db.with_name(db.name + "-wal"), ou.MAX_WAL_FILE_BYTES + 1)
            with self.assertRaisesRegex(ou._Failure, "ledger_invalid"):
                ou._snapshot(db)
