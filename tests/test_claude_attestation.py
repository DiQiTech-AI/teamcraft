"""Synthetic, fail-closed fixtures for the Claude A4 Phase-1 ledger reader.

These tests exercise only synthetic files created below a temporary root,
modeled after the sanitized Claude Code 2.1.348 / 2.1.353 session shapes.
They never inspect a user's ``~/.claude`` history or credential material.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from teamcraft import harness_usage, providers
from teamcraft.errors import ValidationError


SESSION = "01234567-89ab-cdef-0123-456789abcdef"
OTHER_SESSION = "fedcba98-7654-3210-fedc-ba9876543210"
PROJECT = "-Users-synthetic-workspace-teamcraft"


def _uid(n: int) -> str:
    return f"{n:08x}-1111-4111-8111-111111111111"


def _usage_21353(inp=2, out=56, cache_create=5795, cache_read=2322, **overrides):
    data = {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": cache_create,
        "cache_read_input_tokens": cache_read,
        "cache_creation": {
            "ephemeral_5m_input_tokens": cache_create,
            "ephemeral_1h_input_tokens": 0,
        },
        "output_tokens_details": {"reasoning_tokens": 0},
        "server_tool_use": {"web_search_requests": 0},
        "service_tier": "standard",
        "inference_geo": "us",
        "iterations": 1,
        "speed": "standard",
        "fallback_credit": None,
    }
    data.update(overrides)
    return data


def _message_21353(mid, *, model="claude-opus-5-5", stop_reason="end_turn",
                   usage=None, content=None, **overrides):
    data = {
        "id": mid,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content if content is not None else [{"type": "text", "text": "synthetic"}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "stop_details": None,
        "container": None,
        "context_management": None,
        "diagnostics": None,
        "input_transformations": None,
        "usage": dict(usage) if usage is not None else _usage_21353(),
    }
    data.update(overrides)
    return data


def _assistant_21353(uid, parent, timestamp, mid, *, block_index=0,
                     model="claude-opus-5-5", stop_reason="end_turn",
                     usage=None, message_overrides=None, **overrides):
    msg = _message_21353(mid, model=model, stop_reason=stop_reason,
                         usage=usage, **(message_overrides or {}))
    row = {
        "type": "assistant",
        "uuid": uid,
        "parentUuid": parent,
        "sessionId": SESSION,
        "isSidechain": False,
        "timestamp": timestamp,
        "message": msg,
        "apiBlockIndex": block_index,
        "attributionSkill": "teamcraft",
        "cwd": "/synthetic/repo",
        "effort": "medium",
        "entrypoint": "cli",
        "gitBranch": "main",
        "madeBy": "claude-code",
        "perTurnEffort": "medium",
        "promptCacheRequested": "5m",
        "requestId": "req_" + mid,
        "requestRef": "ref_" + mid,
        "requestedModel": model,
        "thinkingDisplay": "summarized",
        "thinkingDurationMs": 120,
        "toolInputStreamMs": 15,
        "userType": "external",
        "version": "2.1.353",
        "wireToolInputs": {},
    }
    row.update(overrides)
    return row


def _route(provider="anthropic", *, session_id=SESSION, include_credential=True, **overrides):
    row = {
        "type": "api-request-route",
        "sessionId": session_id,
        "provider": provider,
    }
    if include_credential:
        row["credential"] = "SYNTHETIC_CREDENTIAL_MARKER_DO_NOT_LEAK"
    row.update(overrides)
    return row


def _graph_node(kind, uid, parent, timestamp, **extra):
    row = {
        "type": kind,
        "uuid": uid,
        "parentUuid": parent,
        "sessionId": SESSION,
        "isSidechain": False,
        "timestamp": timestamp,
    }
    row.update(extra)
    return row


def _session_21353():
    """Realistic 2.1.353 shape: all 15 row types, 6 assistant rows -> 3 unique messages."""
    u1, u2, u3, u4, u5, u6, u7, u8, u9, u10 = (_uid(i) for i in range(1, 11))
    usage_1 = _usage_21353(inp=2, out=56, cache_create=5795, cache_read=2322)
    usage_2 = _usage_21353(inp=4, out=313, cache_create=953, cache_read=8117)
    usage_3 = _usage_21353(inp=2, out=306, cache_create=3083, cache_read=9070)
    return [
        _route("anthropic"),
        {"type": "queue-operation", "operation": "enqueue", "sessionId": SESSION,
         "timestamp": "2026-12-21T05:09:30.000Z", "content": "synthetic"},
        _graph_node("user", u1, None, "2026-12-21T05:09:31.000Z",
                    cwd="/synthetic/repo", promptId="p1",
                    message={"role": "user", "content": "SYNTHETIC_USER_BODY_SECRET"}),
        _graph_node("attachment", u2, u1, "2026-12-21T05:09:32.000Z",
                    attachment={"type": "environment", "body": "SYNTHETIC_ATTACH_SECRET"},
                    rendered=[], renderedRole="user"),
        {"type": "atis-latch", "atis": "on", "sessionId": SESSION},
        {"type": "last-prompt", "lastPrompt": "SYNTHETIC_LAST_PROMPT_SECRET",
         "leafUuid": u2, "sessionId": SESSION},
        {"type": "api-request-shape", "sessionId": SESSION, "shapeHash": "abc",
         "timestamp": "2026-12-21T05:09:33.000Z", "version": "2.1.353", "shape": {}},
        {"type": "api-request-blob", "sessionId": SESSION, "hash": "def",
         "message": {"content": "SYNTHETIC_BLOB_SECRET"}},
        {"type": "api-request", "sessionId": SESSION, "id": "ar1",
         "timestamp": "2026-12-21T05:09:34.000Z", "version": "2.1.353"},
        {"type": "session-owner", "sessionId": SESSION,
         "accountUuid": "SYNTHETIC_ACCOUNT_UUID_SECRET"},
        {"type": "tools-used", "sessionId": SESSION, "tools": ["Read"]},
        # Response 1: single block, tool_use
        _assistant_21353(u3, u2, "2026-12-21T05:09:38.300Z", "msg_resp_1",
                         block_index=0, stop_reason="tool_use", usage=usage_1),
        {"type": "call-started", "sessionId": SESSION, "name": "Read",
         "timestamp": "2026-12-21T05:09:38.400Z", "input": {"path": "/secret"}},
        _graph_node("user", u4, u3, "2026-12-21T05:09:39.000Z",
                    toolUseResult={"stdout": "SYNTHETIC_TOOL_RESULT_SECRET"}),
        _route("anthropic"),
        # Response 2: 3 blocks with same message.id, apiBlockIndex 0, 1, 2
        _assistant_21353(u5, u4, "2026-12-21T05:09:40.041Z", "msg_resp_2",
                         block_index=0, stop_reason="tool_use", usage=usage_2),
        _assistant_21353(u6, u5, "2026-12-21T05:09:40.843Z", "msg_resp_2",
                         block_index=1, stop_reason="tool_use", usage=usage_2),
        {"type": "tools-used", "sessionId": SESSION, "tools": ["Read"]},
        _assistant_21353(u7, u6, "2026-12-21T05:09:41.773Z", "msg_resp_2",
                         block_index=2, stop_reason="tool_use", usage=usage_2),
        _route("anthropic"),
        # Response 3: 2 blocks with same message.id, apiBlockIndex 0, 1, end_turn
        _assistant_21353(u8, u7, "2026-12-21T05:09:45.864Z", "msg_resp_3",
                         block_index=0, stop_reason="end_turn", usage=usage_3),
        _assistant_21353(u9, u8, "2026-12-21T05:09:45.865Z", "msg_resp_3",
                         block_index=1, stop_reason="end_turn", usage=usage_3),
        # Tail system & cost-state rows with later timestamps must NOT shift attested_response_at
        _graph_node("system", u10, u9, "2026-12-21T06:09:45.865Z",
                    subtype="stop_hook_summary", hookCount=1, hookInfos=[]),
        {"type": "cost-state", "sessionId": SESSION, "totalCostUSD": 0.05,
         "modelUsage": {"claude-opus-5-5": {"inputTokens": 8},
                        "claude-haiku-5-5": {"inputTokens": 50}}},
    ]


def _session_21348():
    """Realistic 2.1.348 shape: mode, permission-mode, file-history-snapshot (no sessionId), ai-title."""
    u1, u2, u3, u4 = (_uid(i) for i in range(21, 25))
    usage_1 = _usage_21353(inp=2, out=167, cache_create=6997, cache_read=13224)
    return [
        {"type": "mode", "mode": "default", "sessionId": SESSION},
        {"type": "permission-mode", "permissionMode": "default", "sessionId": SESSION},
        {"type": "file-history-snapshot", "messageId": u1, "snapshot": {}},
        _route("anthropic"),
        _graph_node("user", u1, None, "2026-12-14T03:00:10.000Z",
                    message={"role": "user", "content": "hi"}),
        # 2.1.348 assistant omits 2.1.353 keys (attributionSkill, madeBy, wireToolInputs, etc.)
        # and carries legacy top-level metadata keys session_id and serverClassifierRequest.
        {
            "type": "assistant",
            "uuid": u2,
            "parentUuid": u1,
            "sessionId": SESSION,
            "session_id": SESSION,
            "serverClassifierRequest": "SYNTHETIC_CLASSIFIER_REQUEST_SECRET",
            "isSidechain": False,
            "timestamp": "2026-12-14T03:00:19.221Z",
            "apiBlockIndex": 0,
            "cwd": "/synthetic/repo",
            "effort": "medium",
            "entrypoint": "cli",
            "gitBranch": "main",
            "perTurnEffort": "medium",
            "requestId": "req_348_1",
            "userType": "external",
            "version": "2.1.348",
            "message": _message_21353("msg_348_1", stop_reason="end_turn", usage=usage_1),
        },
        {
            "type": "assistant",
            "uuid": u3,
            "parentUuid": u2,
            "sessionId": SESSION,
            "session_id": SESSION,
            "serverClassifierRequest": "SYNTHETIC_CLASSIFIER_REQUEST_SECRET",
            "isSidechain": False,
            "timestamp": "2026-12-14T03:00:20.070Z",
            "apiBlockIndex": 1,
            "cwd": "/synthetic/repo",
            "effort": "medium",
            "entrypoint": "cli",
            "gitBranch": "main",
            "perTurnEffort": "medium",
            "requestId": "req_348_1",
            "userType": "external",
            "version": "2.1.348",
            "message": _message_21353("msg_348_1", stop_reason="end_turn", usage=usage_1),
        },
        {"type": "ai-title", "aiTitle": "Synthetic Session", "sessionId": SESSION},
        _graph_node("system", u4, u3, "2026-12-14T04:00:00.000Z", subtype="turn_duration"),
    ]


def _session_21353_interactive():
    """Realistic 2.1.353 interactive worker shape: single-root branching tree/DAG
    (one parent with two children), file-history-delta without sessionId, and
    assistant wireIngestContext key."""
    u1, u2, u3, u4, u5, u6, u7 = (_uid(i) for i in range(41, 48))
    usage_1 = _usage_21353(inp=10, out=100, cache_create=1000, cache_read=2000)
    usage_2 = _usage_21353(inp=20, out=200, cache_create=500, cache_read=3000)
    return [
        {"type": "file-history-snapshot", "messageId": u1, "snapshot": {}},
        _route("anthropic"),
        _graph_node("user", u1, None, "2026-12-21T06:00:00.000Z",
                    cwd="/synthetic/repo", message={"role": "user", "content": "hi"}),
        # Parent u1 has two children (u2 attachment + u3 assistant) -> single-root tree/DAG.
        _graph_node("attachment", u2, u1, "2026-12-21T06:00:01.000Z",
                    attachment={"type": "environment", "body": "SYNTHETIC_ATTACH_SECRET"}),
        _assistant_21353(
            u3, u1, "2026-12-21T06:00:02.000Z", "msg_int_1",
            block_index=0, stop_reason="tool_use", usage=usage_1,
            wireIngestContext={"secret": "SYNTHETIC_WIRE_INGEST_SECRET"},
        ),
        {"type": "file-history-delta", "messageId": u3, "delta": {"files": []}},
        # Parent u3 also has two children (u4, u5 parallel tool results).
        _graph_node("user", u4, u3, "2026-12-21T06:00:03.000Z",
                    toolUseResult={"stdout": "SYNTHETIC_TOOL_RESULT_SECRET"}),
        _graph_node("user", u5, u3, "2026-12-21T06:00:03.500Z",
                    toolUseResult={"stdout": "SYNTHETIC_TOOL_RESULT_SECRET"}),
        _route("anthropic"),
        _assistant_21353(
            u6, u5, "2026-12-21T06:00:05.000Z", "msg_int_2",
            block_index=0, stop_reason="end_turn", usage=usage_2,
            wireIngestContext={"nested": ["SYNTHETIC_WIRE_INGEST_SECRET"]},
        ),
        {"type": "file-history-delta", "messageId": u6, "delta": {"files": []}},
        _graph_node("system", u7, u6, "2026-12-21T06:05:00.000Z",
                    subtype="stop_hook_summary"),
    ]


def _minimal_valid():
    """Smallest valid real-shape session for targeted mutation tests."""
    u1, u2, u3, u4 = (_uid(i) for i in range(1, 5))
    return [
        _route("anthropic"),
        _graph_node("user", u1, None, "2026-12-01T00:59:00Z", message={"content": "hello"}),
        _assistant_21353(u2, u1, "2026-12-01T01:00:00Z", "msg_1",
                         block_index=0, model="claude-3-7-sonnet",
                         stop_reason="tool_use",
                         usage={"input_tokens": 10, "output_tokens": 20}),
        _assistant_21353(u3, u2, "2026-12-01T01:02:00+00:00", "msg_2",
                         block_index=0, model="claude-3-7-sonnet",
                         stop_reason="end_turn",
                         usage={"input_tokens": 30, "output_tokens": 40}),
        _graph_node("system", u4, u3, "2026-12-01T02:02:00Z", subtype="stop_hook_summary"),
    ]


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
                for value in (entries if entries is not None else _minimal_valid()))
        self.path.write_bytes(raw)
        os.chmod(self.path, 0o600)
        return raw

    def read(self):
        return harness_usage.read_session_ledger(
            "claude", self.path, sessions_root=self.root)


class ClaudeProjectionTests(ClaudeLedgerCase):
    def test_2_1_353_real_shape_deduplicates_groups_and_keeps_phase1_tokens_null(self):
        raw = self.write(_session_21353())
        result = self.read()
        self.assertTrue(result.available)
        self.assertIsNone(result.reason)
        self.assertEqual(result.session_id, SESSION)
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, "claude-opus-5-5")
        self.assertEqual(result.attested_model, "claude-opus-5-5")
        self.assertEqual(result.attested_response_at, "2026-12-21T05:09:45.865000+00:00")
        self.assertEqual(result.recorded_at, result.attested_response_at)
        # 6 assistant rows across 3 unique message.ids -> response_count == 3.
        self.assertEqual(result.response_count, 3)
        # Phase-1 projection: all token quantities remain NULL (unknown is never zero).
        self.assertIsNone(result.input_tokens)
        self.assertIsNone(result.output_tokens)
        self.assertIsNone(result.total_tokens)
        self.assertIsNone(result.cached_input_tokens)
        self.assertIsNone(result.cache_write_input_tokens)
        self.assertIsNone(result.reasoning_output_tokens)
        self.assertIsNone(result.thread_token_usage)
        self.assertIsNone(result.token_count_totals)
        self.assertEqual(result.bytes_consumed, len(raw))
        self.assertEqual(result.ledger_digest, hashlib.sha256(raw).hexdigest())
        self.assertIsNone(result.forked_from_id)
        self.assertEqual(result.cross_check_notes, ())

    def test_2_1_348_real_shape_with_metadata_and_snapshot_without_session_id(self):
        raw = self.write(_session_21348())
        result = self.read()
        self.assertTrue(result.available)
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, "claude-opus-5-5")
        self.assertEqual(result.response_count, 1)
        self.assertEqual(result.attested_response_at, "2026-12-14T03:00:20.070000+00:00")
        self.assertIsNone(result.input_tokens)
        self.assertIsNone(result.output_tokens)
        self.assertIsNone(result.total_tokens)
        self.assertEqual(result.ledger_digest, hashlib.sha256(raw).hexdigest())
        self.assertNotIn("SYNTHETIC_CLASSIFIER_REQUEST_SECRET", repr(result))

    def test_optional_allowed_fields_and_finite_floats_accepted(self):
        entries = _minimal_valid()
        # file-history-snapshot and file-history-delta with matching sessionId are allowed.
        entries.insert(0, {"type": "file-history-snapshot", "sessionId": SESSION})
        entries.insert(1, {"type": "file-history-delta", "sessionId": SESSION})
        # route without credential key is allowed.
        entries[2] = _route("anthropic", include_credential=False)
        # assistant with explicit message.provider="anthropic", forkedFromSessionId=None,
        # isApiErrorMessage=False, wireIngestContext, and finite float in optional usage metadata.
        entries[4]["forkedFromSessionId"] = None
        entries[4]["isApiErrorMessage"] = False
        entries[4]["wireIngestContext"] = {"ignored": True}
        entries[4]["message"]["provider"] = "anthropic"
        entries[4]["message"]["usage"]["iterations"] = [1.5]
        self.write(entries)
        result = self.read()
        self.assertTrue(result.available)
        self.assertEqual(result.response_count, 2)

    def test_interactive_single_root_branch_delta_and_wire_ingest_context_phase1_and_phase2(self):
        raw = self.write(_session_21353_interactive())
        # Phase-1 probe: available=True, response_count=2, tokens stay NULL.
        phase1 = self.read()
        self.assertTrue(phase1.available)
        self.assertIsNone(phase1.reason)
        self.assertEqual(phase1.session_id, SESSION)
        self.assertEqual(phase1.provider, "anthropic")
        self.assertEqual(phase1.model, "claude-opus-5-5")
        self.assertEqual(phase1.attested_model, "claude-opus-5-5")
        self.assertEqual(phase1.attested_response_at, "2026-12-21T06:00:05+00:00")
        self.assertEqual(phase1.response_count, 2)
        self.assertIsNone(phase1.input_tokens)
        self.assertIsNone(phase1.output_tokens)
        self.assertIsNone(phase1.total_tokens)
        self.assertIsNone(phase1.cached_input_tokens)
        self.assertIsNone(phase1.cache_write_input_tokens)
        self.assertEqual(phase1.ledger_digest, hashlib.sha256(raw).hexdigest())
        self.assertNotIn("SYNTHETIC_WIRE_INGEST_SECRET", repr(phase1))

        # Phase-2 projection: available=True with exact summed token counts.
        phase2 = harness_usage._read_claude_rollout(
            self.path, sessions_root=self.root, include_usage=True)
        self.assertTrue(phase2.available)
        self.assertEqual(phase2.response_count, 2)
        self.assertEqual(phase2.input_tokens, 30)
        self.assertEqual(phase2.output_tokens, 300)
        self.assertEqual(phase2.total_tokens, 330)
        self.assertEqual(phase2.cached_input_tokens, 5000)
        self.assertEqual(phase2.cache_write_input_tokens, 1500)
        self.assertNotIn("SYNTHETIC_WIRE_INGEST_SECRET", repr(phase2))

    def test_single_root_branching_shared_parent_uuid_is_accepted(self):
        # Two graph nodes sharing the same previously-seen parentUuid (single-root tree/DAG).
        entries = _minimal_valid()
        entries[3]["parentUuid"] = entries[1]["uuid"]
        self.write(entries)
        phase1 = self.read()
        self.assertTrue(phase1.available)
        self.assertEqual(phase1.response_count, 2)
        self.assertIsNone(phase1.input_tokens)
        phase2 = harness_usage._read_claude_rollout(
            self.path, sessions_root=self.root, include_usage=True)
        self.assertTrue(phase2.available)
        self.assertEqual(phase2.input_tokens, 40)
        self.assertEqual(phase2.output_tokens, 60)
        self.assertEqual(phase2.total_tokens, 100)

    def test_wire_ingest_context_is_allowed_unread_and_unprojected(self):
        for value in (
            None,
            123,
            True,
            "SYNTHETIC_WIRE_INGEST_STR",
            {"nested": "SYNTHETIC_WIRE_INGEST_OBJ"},
            ["SYNTHETIC_WIRE_INGEST_LIST"],
        ):
            with self.subTest(wireIngestContext=value):
                entries = _minimal_valid()
                entries[2]["wireIngestContext"] = value
                self.write(entries)
                result = self.read()
                self.assertTrue(result.available)
                self.assertEqual(result.response_count, 2)
                self.assertNotIn("SYNTHETIC_WIRE_INGEST_", repr(result))

        class _UnreadWireDict(dict):
            def __getitem__(self, key):
                if key == "wireIngestContext":
                    raise AssertionError("wireIngestContext value must not be read")
                return super().__getitem__(key)

            def get(self, key, default=None):
                if key == "wireIngestContext":
                    raise AssertionError("wireIngestContext value must not be read")
                return super().get(key, default)

        def _hook(pairs):
            obj = _UnreadWireDict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate JSON key")
            return obj

        entries = _minimal_valid()
        entries[2]["wireIngestContext"] = {"secret": "SYNTHETIC_WIRE_INGEST_UNREAD"}
        self.write(entries)
        with mock.patch.object(harness_usage, "_unique_object", _hook):
            result = self.read()
        self.assertTrue(result.available)
        self.assertNotIn("SYNTHETIC_WIRE_INGEST_UNREAD", repr(result))

    def test_server_classifier_request_is_allowed_unread_and_unprojected(self):
        for value in (
            None,
            123,
            True,
            "SYNTHETIC_CLASSIFIER_STR_SECRET",
            {"nested": "SYNTHETIC_CLASSIFIER_OBJ_SECRET"},
            ["SYNTHETIC_CLASSIFIER_LIST_SECRET"],
        ):
            with self.subTest(serverClassifierRequest=value):
                entries = _minimal_valid()
                entries[2]["serverClassifierRequest"] = value
                self.write(entries)
                result = self.read()
                self.assertTrue(result.available)
                self.assertEqual(result.response_count, 2)
                serialized = repr(result)
                self.assertNotIn("SYNTHETIC_CLASSIFIER_", serialized)

        # Prove the reader never even accesses the serverClassifierRequest value.
        class _UnreadKeyDict(dict):
            def __getitem__(self, key):
                if key == "serverClassifierRequest":
                    raise AssertionError("serverClassifierRequest value must not be read")
                return super().__getitem__(key)

            def get(self, key, default=None):
                if key == "serverClassifierRequest":
                    raise AssertionError("serverClassifierRequest value must not be read")
                return super().get(key, default)

        def _hook(pairs):
            obj = _UnreadKeyDict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate JSON key")
            return obj

        entries = _minimal_valid()
        entries[2]["serverClassifierRequest"] = {"secret": "SYNTHETIC_CLASSIFIER_UNREAD"}
        self.write(entries)
        with mock.patch.object(harness_usage, "_unique_object", _hook):
            result = self.read()
        self.assertTrue(result.available)
        self.assertNotIn("SYNTHETIC_CLASSIFIER_UNREAD", repr(result))

    def test_privacy_sensitive_values_are_never_projected(self):
        self.write(_session_21353())
        result = self.read()
        serialized = repr(result)
        for marker in (
            "SYNTHETIC_CREDENTIAL_MARKER_DO_NOT_LEAK",
            "SYNTHETIC_USER_BODY_SECRET",
            "SYNTHETIC_ATTACH_SECRET",
            "SYNTHETIC_LAST_PROMPT_SECRET",
            "SYNTHETIC_BLOB_SECRET",
            "SYNTHETIC_ACCOUNT_UUID_SECRET",
            "SYNTHETIC_TOOL_RESULT_SECRET",
        ):
            self.assertNotIn(marker, serialized)

    def test_claude_production_gate_is_exact_pinned_versions(self):
        self.assertEqual(
            providers.CLAUDE_COMPATIBLE_VERSIONS,
            frozenset({"2.1.348 (Claude Code)", "2.1.353 (Claude Code)"}),
        )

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
        self.assertIsNone(result.ledger_digest)

    def test_row_type_and_metadata_session_id_mutations_are_unattributed(self):
        # Unknown top-level type
        for bad_type in ("unknown-event", "", 123, None, ["assistant"]):
            with self.subTest(bad_type=bad_type):
                entries = _minimal_valid()
                entries.append({"type": bad_type, "sessionId": SESSION})
                self.assert_unattributed(entries)
        # Non-exempt metadata row missing sessionId
        for meta_type in ("mode", "permission-mode", "atis-latch", "last-prompt",
                          "api-request-shape", "api-request-blob", "api-request",
                          "session-owner", "ai-title", "tools-used",
                          "queue-operation", "call-started", "cost-state"):
            with self.subTest(missing_sid=meta_type):
                entries = _minimal_valid()
                entries.append({"type": meta_type})
                self.assert_unattributed(entries)
        # Metadata row with mismatched sessionId (including file-history-snapshot / delta)
        for meta_type in ("file-history-snapshot", "file-history-delta", "cost-state", "last-prompt"):
            with self.subTest(wrong_sid=meta_type):
                entries = _minimal_valid()
                entries.append({"type": meta_type, "sessionId": OTHER_SESSION})
                self.assert_unattributed(entries)

    def test_route_provider_mutations_are_unattributed(self):
        # Missing api-request-route entirely
        entries = [row for row in _minimal_valid() if row["type"] != "api-request-route"]
        self.assert_unattributed(entries)
        # Non-anthropic provider
        for bad_provider in ("bedrock", "vertex", "foundry", "openai", "", None, 123):
            with self.subTest(provider=bad_provider):
                entries = _minimal_valid()
                entries[0] = _route(bad_provider)
                self.assert_unattributed(entries)
        # Mixed routes (anthropic + bedrock)
        entries = _minimal_valid()
        entries.append(_route("bedrock"))
        self.assert_unattributed(entries)
        # Route with wrong sessionId or unexpected key
        for overrides in ({"sessionId": OTHER_SESSION}, {"extra": "x"}):
            with self.subTest(route_override=overrides):
                entries = _minimal_valid()
                entries[0] = _route("anthropic", **overrides)
                self.assert_unattributed(entries)

    def test_graph_topology_sidechain_and_fork_mutations_are_unattributed(self):
        # isSidechain True / 0 on user or assistant
        for idx in (1, 2):
            for bad in (True, 0, None, "false"):
                with self.subTest(idx=idx, isSidechain=bad):
                    entries = _minimal_valid()
                    entries[idx]["isSidechain"] = bad
                    self.assert_unattributed(entries)
        # Non-null forkedFromSessionId
        for idx in (1, 2, 4):
            with self.subTest(fork_idx=idx):
                entries = _minimal_valid()
                entries[idx]["forkedFromSessionId"] = OTHER_SESSION
                self.assert_unattributed(entries)
        # First graph node parentUuid != None
        entries = _minimal_valid()
        entries[1]["parentUuid"] = _uid(99)
        self.assert_unattributed(entries)
        # Multi-root (second graph node has parentUuid=None)
        entries = _minimal_valid()
        entries[2]["parentUuid"] = None
        self.assert_unattributed(entries)
        # Dangling parentUuid
        entries = _minimal_valid()
        entries[3]["parentUuid"] = _uid(99)
        self.assert_unattributed(entries)
        # Self-loop (parentUuid == own uuid)
        entries = _minimal_valid()
        entries[3]["parentUuid"] = entries[3]["uuid"]
        self.assert_unattributed(entries)
        # Forward reference (parentUuid points to a later graph node)
        entries = _minimal_valid()
        entries[2]["parentUuid"] = entries[3]["uuid"]
        self.assert_unattributed(entries)
        # Duplicate uuid
        entries = _minimal_valid()
        entries[3]["uuid"] = entries[2]["uuid"]
        self.assert_unattributed(entries)
        # Invalid uuid format (uppercase / non-uuid)
        for bad_uid in ("11111111-1111-4111-8111-11111111111A", "not-a-uuid", 42):
            with self.subTest(bad_uid=bad_uid):
                entries = _minimal_valid()
                entries[4]["uuid"] = bad_uid
                self.assert_unattributed(entries)
        # Mismatched sessionId on graph node
        entries = _minimal_valid()
        entries[1]["sessionId"] = OTHER_SESSION
        self.assert_unattributed(entries)
        # Missing required graph field
        entries = _minimal_valid()
        del entries[1]["timestamp"]
        self.assert_unattributed(entries)

    def test_assistant_message_model_and_stop_reason_mutations_are_unattributed(self):
        # Unknown top-level key on assistant
        entries = _minimal_valid()
        entries[2]["unexpectedTopKey"] = 1
        self.assert_unattributed(entries)
        # 2.1.348 legacy session_id must match native when present
        for bad_sid in (OTHER_SESSION, "", None, 123, [SESSION]):
            with self.subTest(legacy_session_id=bad_sid):
                entries = _minimal_valid()
                entries[2]["session_id"] = bad_sid
                self.assert_unattributed(entries)
        # isApiErrorMessage True / non-bool
        for bad_err in (True, 1, "true", None):
            with self.subTest(isApiErrorMessage=bad_err):
                entries = _minimal_valid()
                entries[2]["isApiErrorMessage"] = bad_err
                self.assert_unattributed(entries)
        # Missing or non-dict message
        for bad_msg in (None, "text", []):
            with self.subTest(bad_msg=bad_msg):
                entries = _minimal_valid()
                entries[2]["message"] = bad_msg
                self.assert_unattributed(entries)
        # Message field mutations
        for field, value in (
            ("model", "<synthetic>"),
            ("model", "gpt-5"),
            ("model", "claude-opus-5-5"),  # model switch vs entries[2]
            ("provider", "openai"),
            ("provider", "bedrock"),
            ("provider", None),
            ("role", "user"),
            ("type", "error"),
            ("id", ""),
            ("id", "bad id with spaces"),
            ("id", "a" * 129),
            ("stop_reason", None),
            ("stop_reason", "max_tokens"),
            ("stop_reason", "stop_sequence"),
            ("stop_reason", "refusal"),
            ("stop_reason", "pause_turn"),
            ("stop_reason", "unknown"),
            ("stop_reason", ["end_turn"]),
            ("unexpected_msg_key", "x"),
        ):
            with self.subTest(msg_field=field, value=value):
                entries = _minimal_valid()
                entries[3]["message"][field] = value
                self.assert_unattributed(entries)
        # Missing required message keys
        for missing in ("id", "role", "model", "stop_reason", "usage"):
            with self.subTest(missing_msg_key=missing):
                entries = _minimal_valid()
                del entries[3]["message"][missing]
                self.assert_unattributed(entries)
        # Only tool_use, no end_turn
        entries = _minimal_valid()
        entries[3]["message"]["stop_reason"] = "tool_use"
        self.assert_unattributed(entries)
        # No assistant rows at all
        entries = [_route("anthropic"),
                   _graph_node("user", _uid(1), None, "2026-12-01T01:00:00Z"),
                   _graph_node("system", _uid(2), _uid(1), "2026-12-01T01:01:00Z")]
        self.assert_unattributed(entries)

    def test_usage_and_grouping_mutations_are_unattributed(self):
        # Usage field value / key errors
        for bad_usage in (
            None,
            [],
            {"input_tokens": 10},  # missing output_tokens
            {"output_tokens": 20},  # missing input_tokens
            {"input_tokens": -1, "output_tokens": 0},
            {"input_tokens": 0, "output_tokens": True},
            {"input_tokens": 1.5, "output_tokens": 0},
            {"input_tokens": 2**63, "output_tokens": 0},
            {"input_tokens": 2**63 - 1, "output_tokens": 1},
            {"input_tokens": 2**63 - 31, "output_tokens": 1},  # cumulative overflow with entries[2]
            {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": -1},
            {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": True},
            {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 2**63},
            {"input_tokens": 1, "output_tokens": 1, "unknown_usage_key": 0},
        ):
            with self.subTest(bad_usage=bad_usage):
                entries = _minimal_valid()
                entries[3]["message"]["usage"] = bad_usage
                self.assert_unattributed(entries)

        # Group usage mismatch within same message.id
        entries = _session_21353()
        # Line 15 & 16 are msg_resp_2 blocks 0 and 1
        entries[16]["message"]["usage"]["output_tokens"] = 999
        self.assert_unattributed(entries)

        # Group stop_reason mismatch within same message.id
        entries = _session_21353()
        entries[16]["message"]["stop_reason"] = "end_turn"
        self.assert_unattributed(entries)

        # apiBlockIndex non-contiguous or invalid
        for bad_seq in (
            (0, 2, 3),  # gap
            (1, 2, 3),  # does not start at 0
            (0, 0, 1),  # duplicate index
            (0, True, 2),  # bool
            (False, 1, 2),  # bool 0
            (0, -1, 2),  # negative
            (0, "1", 2),  # string
            (0, 1.0, 2),  # float
            (0, None, 2),  # null
            (0, 2**63, 2),  # int overflow
        ):
            with self.subTest(bad_seq=bad_seq):
                entries = _session_21353()
                entries[15]["apiBlockIndex"] = bad_seq[0]
                entries[16]["apiBlockIndex"] = bad_seq[1]
                entries[18]["apiBlockIndex"] = bad_seq[2]
                self.assert_unattributed(entries)

        # Single-block response group must also have apiBlockIndex == 0
        for bad_single in (1, -1, False, True, "0", 0.0, None, 2**63):
            with self.subTest(bad_single_block_index=bad_single):
                entries = _minimal_valid()
                entries[2]["apiBlockIndex"] = bad_single
                self.assert_unattributed(entries)

        # Single-block response missing apiBlockIndex
        entries = _minimal_valid()
        del entries[2]["apiBlockIndex"]
        self.assert_unattributed(entries)

        # All rows missing apiBlockIndex in single-block responses
        entries = _minimal_valid()
        del entries[2]["apiBlockIndex"]
        del entries[3]["apiBlockIndex"]
        self.assert_unattributed(entries)

        # Entire multi-block group missing apiBlockIndex on every row
        entries = _session_21353()
        del entries[15]["apiBlockIndex"]
        del entries[16]["apiBlockIndex"]
        del entries[18]["apiBlockIndex"]
        self.assert_unattributed(entries)

        # Mixed presence of apiBlockIndex within same message.id group
        entries = _session_21353()
        del entries[16]["apiBlockIndex"]
        self.assert_unattributed(entries)

        # Interleaved / replayed message.id (msg_1 -> msg_2 -> msg_1)
        entries = _minimal_valid()
        u4 = entries[4]["uuid"]
        u5 = _uid(50)
        replayed = _assistant_21353(u4, entries[3]["uuid"], "2026-12-01T01:03:00Z", "msg_1",
                                    block_index=1, model="claude-3-7-sonnet",
                                    stop_reason="tool_use",
                                    usage={"input_tokens": 10, "output_tokens": 20})
        entries[4] = replayed
        entries.append(_graph_node("system", u5, u4, "2026-12-01T02:02:00Z"))
        self.assert_unattributed(entries)

    def test_timestamp_format_and_ordering(self):
        # Valid mixed timezones and fractional digits
        entries = _minimal_valid()
        entries[2]["timestamp"] = "2026-12-01T09:01:59.999999+08:00"
        entries[3]["timestamp"] = "2026-12-01T01:02:00.1Z"
        self.write(entries)
        self.assertEqual(self.read().attested_response_at, "2026-12-01T01:02:00.100000+00:00")

        # Equal timestamps on consecutive assistant rows are allowed
        entries = _minimal_valid()
        entries[2]["timestamp"] = "2026-12-01T01:02:00Z"
        entries[3]["timestamp"] = "2026-12-01T01:02:00+00:00"
        self.write(entries)
        self.assertTrue(self.read().available)

        # Invalid timestamp formats or backwards assistant order
        for bad_ts in ("2026-12-01T01:00:00", "2026-12-01T00:59:59Z",
                       "2026-12-01T01:02:00.1234567Z", "not-a-timestamp", None):
            with self.subTest(bad_ts=bad_ts):
                entries = _minimal_valid()
                entries[3]["timestamp"] = bad_ts
                self.assert_unattributed(entries)
        # Missing timezone on non-assistant graph node
        entries = _minimal_valid()
        entries[1]["timestamp"] = "2026-12-01T00:59:00"
        self.assert_unattributed(entries)

    def test_bad_bytes_duplicate_keys_and_partial_line_are_invalid(self):
        bad_json = b'{"type":\n'
        duplicate_key = b'{"type":"assistant","type":"assistant"}\n'
        invalid_utf8 = b"\xff\n"
        half_line = json.dumps(_minimal_valid()[0]).encode("utf-8")
        for raw in (bad_json, duplicate_key, invalid_utf8, half_line, b"\n", b"[]\n",
                    b'{"value":NaN}\n', b'{"value":Infinity}\n',
                    b'{"value":1e999}\n', b'{"value":-1e999}\n',
                    b"[" * 2000 + b"]" * 2000 + b"\n"):
            with self.subTest(raw=raw[:16]):
                self.write(raw=raw)
                result = self.read()
                self.assertFalse(result.available)
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.ledger_digest)

        # Legal JSON numbers that overflow IEEE-754 float (1e999 / -1e999) inside
        # optional usage fields must fail closed as ledger_invalid.
        for overflow_literal in ("1e999", "-1e999"):
            with self.subTest(usage_overflow=overflow_literal):
                entries = _minimal_valid()
                entries[3]["message"]["usage"]["iterations"] = ["__OVERFLOW__"]
                raw = b"".join(
                    json.dumps(value, separators=(",", ":")).replace(
                        '"__OVERFLOW__"', overflow_literal
                    ).encode("utf-8") + b"\n"
                    for value in entries
                )
                self.write(raw=raw)
                result = self.read()
                self.assertFalse(result.available)
                self.assertEqual(result.reason, "ledger_invalid")
                self.assertIsNone(result.attested_model)
                self.assertIsNone(result.attested_response_at)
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
        for path in (
            outside,
            self.root / "AuTh.JsOn" / self.path.name,
            self.root / ".credentials.json" / self.path.name,
            self.root / ".env" / self.path.name,
            self.directory / ".." / self.path.name,
            Path(PROJECT) / self.path.name,
            self.directory / "subagents" / self.path.name,
            self.root / "*" / self.path.name,
            self.root / "x\x00" / self.path.name,
        ):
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
        self.write(_session_21353())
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
        self.assertIsNone(result.ledger_digest)

    def test_file_appended_during_read_is_reported_as_changed(self):
        self.write()
        original = harness_usage._parse_claude_handle

        def append_then_parse(stream, path_text, native):
            result = original(stream, path_text, native)
            with self.path.open("ab") as handle:
                handle.write(b'{"type":"atis-latch","sessionId":"' + SESSION.encode() + b'"}\n')
            return result

        with mock.patch.object(harness_usage, "_parse_claude_handle", append_then_parse):
            result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_changed")
        self.assertIsNone(result.ledger_digest)


class ClaudeD5ASecurityAndDagTests(ClaudeLedgerCase):
    """D5-A DAG negative cases and M4 usage-complexity resource hardening."""

    def test_sibling_branches_reusing_same_message_id_rejected(self):
        u1, u2, u3 = _uid(101), _uid(102), _uid(103)
        usage_1 = _usage_21353(inp=5, out=10)
        entries = [
            _route("anthropic"),
            _graph_node("user", u1, None, "2026-12-21T06:00:00Z"),
            _assistant_21353(u2, u1, "2026-12-21T06:00:01Z", "msg_dup",
                             block_index=0, stop_reason="end_turn", usage=usage_1),
            _assistant_21353(u3, u1, "2026-12-21T06:00:02Z", "msg_dup",
                             block_index=0, stop_reason="end_turn", usage=usage_1),
        ]
        self.write(entries)
        result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_unattributed")

    def test_closed_message_group_reopened_on_another_branch_rejected(self):
        u1, u2, u3, u4 = _uid(111), _uid(112), _uid(113), _uid(114)
        usage_1 = _usage_21353(inp=5, out=10)
        usage_2 = _usage_21353(inp=6, out=12)
        entries = [
            _route("anthropic"),
            _graph_node("user", u1, None, "2026-12-21T06:00:00Z"),
            _assistant_21353(u2, u1, "2026-12-21T06:00:01Z", "msg_a",
                             block_index=0, stop_reason="tool_use", usage=usage_1),
            _assistant_21353(u3, u2, "2026-12-21T06:00:02Z", "msg_b",
                             block_index=0, stop_reason="end_turn", usage=usage_2),
            # Branch back to u1 and attempt to reopen closed msg_a.
            _assistant_21353(u4, u1, "2026-12-21T06:00:03Z", "msg_a",
                             block_index=1, stop_reason="tool_use", usage=usage_1),
        ]
        self.write(entries)
        result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_unattributed")

    def test_same_message_id_blocks_on_different_parent_branches_rejected(self):
        u1, u2, u3, u4 = _uid(121), _uid(122), _uid(123), _uid(124)
        usage_1 = _usage_21353(inp=5, out=10)
        entries = [
            _route("anthropic"),
            _graph_node("user", u1, None, "2026-12-21T06:00:00Z"),
            _graph_node("user", u2, u1, "2026-12-21T06:00:01Z"),
            _assistant_21353(u3, u1, "2026-12-21T06:00:02Z", "msg_split",
                             block_index=0, stop_reason="end_turn", usage=usage_1),
            # apiBlockIndex=1 but parentUuid points to u2 instead of u3.
            _assistant_21353(u4, u2, "2026-12-21T06:00:03Z", "msg_split",
                             block_index=1, stop_reason="end_turn", usage=usage_1),
        ]
        self.write(entries)
        result = self.read()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "ledger_unattributed")

    def test_early_end_turn_followed_by_trailing_tool_use_contract(self):
        """Pin §12.79 contract: at least one end_turn suffices for availability."""
        u1, u2, u3, u4 = _uid(131), _uid(132), _uid(133), _uid(134)
        usage_1 = _usage_21353(inp=5, out=10)
        usage_2 = _usage_21353(inp=7, out=14)
        entries = [
            _route("anthropic"),
            _graph_node("user", u1, None, "2026-12-21T06:00:00Z"),
            _assistant_21353(u2, u1, "2026-12-21T06:00:01Z", "msg_done",
                             block_index=0, stop_reason="end_turn", usage=usage_1),
            _graph_node("user", u3, u2, "2026-12-21T06:00:02Z"),
            _assistant_21353(u4, u3, "2026-12-21T06:00:03Z", "msg_tail_tool",
                             block_index=0, stop_reason="tool_use", usage=usage_2),
        ]
        self.write(entries)
        result = self.read()
        self.assertTrue(result.available, result.reason)
        self.assertEqual(result.response_count, 2)
        self.assertEqual(result.attested_response_at, "2026-12-21T06:00:03+00:00")

    def test_m4_deeply_nested_and_oversized_usage_fails_closed_ledger_invalid(self):
        # 1. Exceeds nesting depth bound (_CLAUDE_USAGE_MAX_DEPTH = 16).
        deep: dict = {"leaf": 1}
        for _ in range(25):
            deep = {"nested": deep}
        entries_deep = _minimal_valid()
        entries_deep[2]["message"]["usage"]["cache_creation"] = deep
        self.write(entries_deep)
        res_deep = self.read()
        self.assertFalse(res_deep.available)
        self.assertEqual(res_deep.reason, "ledger_invalid")

        # 2. Exceeds node count bound (_CLAUDE_USAGE_MAX_NODES = 1024).
        entries_wide = _minimal_valid()
        entries_wide[2]["message"]["usage"]["iterations"] = [1] * 1200
        self.write(entries_wide)
        res_wide = self.read()
        self.assertFalse(res_wide.available)
        self.assertEqual(res_wide.reason, "ledger_invalid")

        # 3. Exceeds serialized byte bound (_CLAUDE_USAGE_MAX_BYTES = 65536).
        entries_big = _minimal_valid()
        entries_big[2]["message"]["usage"]["service_tier"] = "x" * 70_000
        self.write(entries_big)
        res_big = self.read()
        self.assertFalse(res_big.available)
        self.assertEqual(res_big.reason, "ledger_invalid")

        # Gate remains pinned to exact verified versions.
        self.assertEqual(
            providers.CLAUDE_COMPATIBLE_VERSIONS,
            frozenset({"2.1.348 (Claude Code)", "2.1.353 (Claude Code)"}),
        )
