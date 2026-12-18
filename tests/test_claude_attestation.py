"""Synthetic, fail-closed fixtures for the Claude C1 ledger reader.

These tests deliberately exercise only files created below a temporary root.
They do not inspect a user's Claude history or credential material.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

from teamcraft import harness_usage
from teamcraft.errors import ValidationError


SESSION = "01234567-89ab-cdef-0123-456789abcdef"
PROJECT = "project_key"
FIRST = "11111111-1111-1111-1111-111111111111"
SECOND = "22222222-2222-2222-2222-222222222222"
THIRD = "33333333-3333-3333-3333-333333333333"


def _entry(kind, entry_id, parent, timestamp, message, **overrides):
    result = {
        "type": kind, "uuid": entry_id, "parentUuid": parent,
        "sessionId": SESSION, "isSidechain": False,
        "forkedFromSessionId": None, "timestamp": timestamp,
        "message": message,
    }
    result.update(overrides)
    return result


def _assistant(message_id, timestamp, *, model="claude-3-7-sonnet", usage=None,
               stop_reason="end_turn", provider="anthropic"):
    return _entry("assistant", message_id, None, timestamp, {
        "id": "msg_" + message_id[:8], "role": "assistant",
        "provider": provider, "model": model, "stop_reason": stop_reason,
        "usage": usage if usage is not None else {
            "input_tokens": 10, "output_tokens": 20},
    })


def _chain(entries):
    previous = None
    result = []
    for entry in entries:
        copy = dict(entry)
        copy["parentUuid"] = previous
        result.append(copy)
        previous = copy["uuid"]
    return result


def _valid_entries():
    first = _assistant(FIRST, "2026-12-01T01:00:00Z")
    second = _assistant(SECOND, "2026-12-01T01:02:00+00:00",
                        usage={"input_tokens": 30, "output_tokens": 40})
    tail = _entry("system", THIRD, None, "2026-12-01T02:02:00Z",
                  {"content": "synthetic tail"})
    return _chain([first, second, tail])


class ClaudeLedgerCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve() / "projects"
        self.directory = self.root / PROJECT
        self.directory.mkdir(parents=True)
        os.chmod(self.root, 0o700)
        os.chmod(self.directory, 0o700)
        self.path = self.directory / (SESSION + ".jsonl")

    def tearDown(self):
        self.temp.cleanup()

    def write(self, entries=None, *, raw=None):
        if raw is None:
            raw = b"".join(
                json.dumps(value, separators=(",", ":")).encode("utf-8") + b"\n"
                for value in (entries if entries is not None else _valid_entries()))
        self.path.write_bytes(raw)
        os.chmod(self.path, 0o600)
        return raw

    def read(self):
        return harness_usage.read_session_ledger(
            "claude", self.path, sessions_root=self.root)


class ClaudeProjectionTests(ClaudeLedgerCase):
    def test_two_complete_responses_project_raw_digest_and_twelve_facts(self):
        raw = self.write()
        result = self.read()
        self.assertTrue(result.available)
        self.assertIsNone(result.reason)
        self.assertEqual(result.session_id, SESSION)
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, "claude-3-7-sonnet")
        self.assertEqual(result.attested_model, result.model)
        self.assertEqual(result.attested_response_at, "2026-12-01T01:02:00+00:00")
        self.assertEqual(result.recorded_at, result.attested_response_at)
        self.assertEqual(result.response_count, 2)
        self.assertEqual(result.input_tokens, 40)
        self.assertEqual(result.output_tokens, 60)
        self.assertEqual(result.total_tokens, 100)
        self.assertEqual(result.bytes_consumed, len(raw))
        self.assertEqual(result.ledger_digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(result.forked_from_id, None)
        self.assertEqual(result.cross_check_notes, ())

    def test_reader_does_not_project_claude_usage_as_a_usage_record(self):
        self.write()
        ledger = self.read()
        self.assertIsNone(ledger.cached_input_tokens)
        self.assertIsNone(ledger.cache_write_input_tokens)
        self.assertIsNone(ledger.reasoning_output_tokens)
        self.assertIsNone(ledger.thread_token_usage)
        self.assertIsNone(ledger.token_count_totals)

    def test_missing_ledger_is_unavailable(self):
        result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_missing")
        self.assertIsNone(result.ledger_digest)


class ClaudeInvalidLedgerTests(ClaudeLedgerCase):
    def assert_unattributed(self, entries):
        self.write(entries)
        result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_unattributed")
        self.assertIsNone(result.attested_model)
        self.assertIsNone(result.attested_response_at)

    def test_contract_mutations_are_unattributed(self):
        for field, value in (
            ("forkedFromSessionId", SESSION), ("isSidechain", True), ("isSidechain", 0),
            ("parentUuid", None), ("uuid", FIRST), ("sessionId", THIRD), ("extra", 1),
            ("timestamp", "2026-12-01T01:00:00"), ("timestamp", "2026-12-01T00:59:59Z"),
            ("timestamp", "2026-12-01T01:02:00.1234567Z"), ("type", "unknown"),
        ):
            with self.subTest(field=field, value=value):
                entries = _valid_entries()
                entries[1][field] = value
                self.assert_unattributed(entries)
        for field, value in (
            ("model", "claude-3-opus"), ("provider", "openai"), ("id", "msg_11111111"),
            ("role", "user"), ("stop_reason", "max_tokens"), ("unexpected", "x"),
            ("usage", {"input_tokens": -1, "output_tokens": 0}),
            ("usage", {"input_tokens": 0, "output_tokens": True}),
            ("usage", {"input_tokens": 2**63 - 31, "output_tokens": 1}),
        ):
            with self.subTest(field=field, value=value):
                entries = _valid_entries()
                entries[1]["message"][field] = value
                self.assert_unattributed(entries)
        for field in ("model", "provider"):
            with self.subTest(missing=field):
                entries = _valid_entries()
                del entries[0]["message"][field]
                self.assert_unattributed(entries)
        self.assert_unattributed(_chain(_valid_entries()[-1:]))

    def test_zone_and_fraction_normalize_before_comparison(self):
        entries = _valid_entries()
        entries[0]["timestamp"] = "2026-12-01T09:01:59.999999+08:00"
        entries[1]["timestamp"] = "2026-12-01T01:02:00.1Z"
        self.write(entries)
        self.assertEqual(self.read().attested_response_at, "2026-12-01T01:02:00.100000+00:00")

    def test_bad_bytes_duplicate_keys_and_partial_line_are_invalid(self):
        bad_json = b'{"type":\n'
        duplicate_key = (b'{"type":"assistant","type":"assistant"}\n')
        invalid_utf8 = b'\xff\n'
        half_line = json.dumps(_valid_entries()[0]).encode("utf-8")
        for raw in (bad_json, duplicate_key, invalid_utf8, half_line, b"\n", b"[]\n",
                    b'{"value":NaN}\n', b'{"value":Infinity}\n', b"[" * 2000 + b"]" * 2000 + b"\n"):
            with self.subTest(raw=raw[:16]):
                self.write(raw=raw)
                result = self.read()
                self.assertFalse(result.available)
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.ledger_digest)

    def test_bounded_reader_limits_are_fail_closed(self):
        with mock.patch.object(harness_usage, "_CLAUDE_MAX_BYTES", 8):
            self.write(raw=b"123456789\n")
            self.assertEqual(self.read().reason, "ledger_invalid")
        with mock.patch.object(harness_usage, "_CLAUDE_MAX_LINE_BYTES", 8):
            self.write(raw=b"123456789\n")
            self.assertEqual(self.read().reason, "ledger_invalid")
        with mock.patch.object(harness_usage, "_CLAUDE_MAX_LINES", 1):
            self.write()
            self.assertEqual(self.read().reason, "ledger_invalid")


class ClaudePathSafetyTests(ClaudeLedgerCase):
    def setUp(self):
        super().setUp()
        # Rejected inputs must fail before handing a file to the buffered reader.
        patcher = mock.patch("os.fdopen", side_effect=AssertionError("unexpected file read"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_root_uses_passwd_home_only(self):
        account = SimpleNamespace(pw_dir="/synthetic-home")
        with mock.patch("pwd.getpwuid", return_value=account):
            with mock.patch("teamcraft.harness_usage.os.getuid", return_value=42):
                self.assertEqual(
                    harness_usage.default_claude_sessions_root(),
                    Path("/synthetic-home/.claude/projects"))

    def test_outside_root_and_credential_paths_are_refused_before_open(self):
        outside = self.root.parent / PROJECT / self.path.name
        for path in (outside, self.root / "AuTh.JsOn" / self.path.name,
                     self.directory / ".." / self.path.name, Path(PROJECT) / self.path.name,
                     self.directory / "subagents" / self.path.name, self.root / "*" / self.path.name,
                     self.root / "x\x00" / self.path.name):
            with self.subTest(path=path):
                with mock.patch("teamcraft.harness_usage.os.open") as opened:
                    with self.assertRaisesRegex(ValidationError, "ledger_refused"):
                        harness_usage.read_session_ledger("claude", path, sessions_root=self.root)
                    opened.assert_not_called()

    def test_parent_and_terminal_symlinks_are_refused(self):
        self.write()
        linked_parent = self.root / "linked"
        linked_parent.symlink_to(self.directory, target_is_directory=True)
        terminal = self.directory / "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa.jsonl"
        terminal.symlink_to(self.path)
        for path in (linked_parent / self.path.name, terminal):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValidationError, "ledger_refused"):
                    harness_usage.read_session_ledger("claude", path, sessions_root=self.root)

    def test_hardlink_is_refused(self):
        self.write()
        hard = self.directory / "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa.jsonl"
        os.link(self.path, hard)
        with self.assertRaisesRegex(ValidationError, "ledger_refused"):
            harness_usage.read_session_ledger("claude", hard, sessions_root=self.root)

    def test_fifo_is_refused_without_blocking(self):
        fifo = self.directory / (SESSION + ".jsonl")
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValidationError, "ledger_refused"):
            harness_usage.read_session_ledger("claude", fifo, sessions_root=self.root)

    def test_group_writable_root_key_and_file_are_refused(self):
        self.write()
        for item in (self.root, self.directory, self.path):
            with self.subTest(item=item):
                os.chmod(item, 0o770 if item != self.path else 0o660)
                with self.assertRaisesRegex(ValidationError, "ledger_refused"):
                    self.read()
                os.chmod(item, 0o700 if item != self.path else 0o600)


class ClaudeDescriptorTests(ClaudeLedgerCase):
    def test_file_reader_does_no_network_or_subprocess_and_uses_one_open(self):
        self.write()
        with (mock.patch("os.open", wraps=os.open) as opened,
              mock.patch("os.fdopen", wraps=os.fdopen) as fdopen,
              mock.patch("os.read", side_effect=AssertionError("read")),
              mock.patch("socket.socket", side_effect=AssertionError("network")),
              mock.patch("subprocess.Popen", side_effect=AssertionError("subprocess"))):
            result = self.read()
        self.assertTrue(result.available)
        self.assertEqual(fdopen.call_count, 1)
        files = [call for call in opened.call_args_list if not call.args[1] & os.O_DIRECTORY]
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].args, (self.path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK))
        self.assertIn("dir_fd", files[0].kwargs)

    def test_file_replaced_during_read_is_reported_as_changed(self):
        self.write()
        original = harness_usage._parse_claude_handle

        def replace_then_parse(stream, path_text, native):
            replacement = self.path.with_suffix(".new")
            replacement.write_bytes(self.path.read_bytes())
            os.chmod(replacement, 0o600)
            os.replace(replacement, self.path)
            return original(stream, path_text, native)

        with mock.patch.object(harness_usage, "_parse_claude_handle", replace_then_parse):
            result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_changed")

