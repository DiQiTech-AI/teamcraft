"""SQLite storage boundary: connections, migrations, and verified backup/restore.

WAL enablement is capability evidence, not proof of local disk; same-uid processes are a trusted boundary.
"""

from __future__ import annotations

import contextlib


import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess


import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from ._version import APP_VERSION
from .clock import SystemClock, require_utc
from .errors import (
    BackupError,
    CorruptDatabaseError,
    MigrationError,
    SchemaTooNewError,
    StorageError,
    UnsupportedLocationError,
    ValidationError,
    WriteOutsideTransactionError,
)

# Highest schema version this build understands. v2 and v3 are strictly ADDITIVE forward migrations.
SCHEMA_VERSION = 17


# Default database filename inside the project runtime directory.
DEFAULT_DATABASE_FILENAME = "teamcraft.db"

# Attempt statuses that occupy the task's single concurrent-attempt slot.
OCCUPYING_ATTEMPT_STATUSES: tuple[str, ...] = (
    "created",
    "starting",
    "active",
    "unknown",
)

# Delivery kinds recognised by the v1 ``tasks.kind`` CHECK.
TASK_KINDS = ("ship", "scout")

MIGRATION_STATEMENT_HOOK: Callable[[int, str], None] | None = None

# Tables introduced by v1.
_V1_TABLES = frozenset(
    {"schema_migrations", "projects", "tasks", "agents", "attempts", "sessions"}
)

# Tables added by the forward-only v2 migration.
_V2_TABLES = frozenset({"task_dependencies"})

_V1_STATEMENTS = (
    """
CREATE TABLE schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
)""",
    """
CREATE TABLE projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  repo_path TEXT NOT NULL UNIQUE,
  config_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
)""",
    """
CREATE TABLE agents (
  id TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  harness TEXT NOT NULL,
  model TEXT,
  provider TEXT,
  config_json TEXT NOT NULL DEFAULT '{}'
)""",
    """
CREATE TABLE tasks (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  acceptance_json TEXT NOT NULL DEFAULT '[]',
  kind TEXT NOT NULL DEFAULT 'ship' CHECK (kind IN ('ship', 'scout')),
  priority INTEGER NOT NULL DEFAULT 50,
  status TEXT NOT NULL,
  risk TEXT NOT NULL DEFAULT 'normal',
  ownership_json TEXT NOT NULL DEFAULT '[]',
  version INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
)""",
    """
CREATE TABLE attempts (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES tasks(id),
  agent_id TEXT REFERENCES agents(id),
  attempt_no INTEGER NOT NULL,
  status TEXT NOT NULL,
  worktree_path TEXT,
  branch TEXT,
  lease_owner TEXT,
  lease_expires_at TEXT,
  started_at TEXT,
  finished_at TEXT,
  commit_sha TEXT,
  report_ref TEXT,
  result_json TEXT,
  UNIQUE (task_id, attempt_no)
)""",
    """
CREATE UNIQUE INDEX ux_attempts_single_occupying
  ON attempts (task_id) WHERE upper(status) IN ('CREATED', 'STARTING', 'ACTIVE', 'UNKNOWN')""",
    """
CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  attempt_id TEXT REFERENCES attempts(id),
  backend TEXT NOT NULL,
  native_session_id TEXT,
  pane_id TEXT,
  state TEXT NOT NULL,
  last_observed_at TEXT,
  created_at TEXT NOT NULL
)""",
)

# Forward-only v2 step: the DAG edge table.
_V2_STATEMENTS = (
    """
CREATE TABLE task_dependencies (
  task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  depends_on_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  PRIMARY KEY (task_id, depends_on_id),
  CHECK (task_id <> depends_on_id)
)""",
)

# Tables added by the forward-only v3 migration.
_V3_TABLES = frozenset({"events", "commands"})

# Forward-only v3 step: the append-only event stream and the persistent command ledger.
_V3_STATEMENTS = (
    """
CREATE TABLE events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  project_id TEXT REFERENCES projects(id),
  task_id TEXT REFERENCES tasks(id),
  attempt_id TEXT REFERENCES attempts(id),
  payload_json TEXT NOT NULL DEFAULT '{}',
  occurred_at TEXT NOT NULL
)""",
    "CREATE INDEX idx_events_task_seq ON events(task_id, seq)",
    """
CREATE TRIGGER trg_events_no_update BEFORE UPDATE ON events
BEGIN
  SELECT RAISE(ABORT, 'events is append-only: UPDATE forbidden');
END""",
    """
CREATE TRIGGER trg_events_no_delete BEFORE DELETE ON events
BEGIN
  SELECT RAISE(ABORT, 'events is append-only: DELETE forbidden');
END""",
    """
CREATE TABLE commands (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL CHECK (state IN ('pending', 'running', 'confirmed', 'unknown', 'expired')),
  requested_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  expires_at TEXT,
  result_json TEXT,
  note TEXT
)""",
    "CREATE INDEX idx_commands_state ON commands(state)",
    """
CREATE TRIGGER trg_commands_no_delete BEFORE DELETE ON commands
BEGIN
  SELECT RAISE(ABORT, 'commands rows are permanent audit records: DELETE forbidden');
END""",
)

# Tables added by the forward-only v4 migration.
_V4_TABLES = frozenset({"leader_lease", "runtime_meta", "members"})

# Forward-only v4 step: the SQLite runtime authority the CLI/Skill layer uses instead of any JSON state file.
_V4_STATEMENTS = (
    """
CREATE TABLE leader_lease (
  scope TEXT PRIMARY KEY,
  holder_id TEXT NOT NULL,
  epoch INTEGER NOT NULL CHECK (epoch >= 1),
  state TEXT NOT NULL DEFAULT 'held' CHECK (state IN ('held', 'released')),
  acquired_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  released_at TEXT
)""",
    """
CREATE TABLE runtime_meta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  team_id TEXT NOT NULL UNIQUE,
  project_root TEXT NOT NULL,
  herdr_session_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
)""",
    """
CREATE TABLE members (
  name TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  responsibility TEXT NOT NULL,
  kind TEXT NOT NULL,
  task TEXT NOT NULL,
  ownership_json TEXT NOT NULL DEFAULT '[]',
  read_only INTEGER NOT NULL DEFAULT 0,
  cwd TEXT NOT NULL,
  from_pane_id TEXT,
  pane_id TEXT,
  terminal_id TEXT,
  agent_session_json TEXT,
  agent_args_json TEXT NOT NULL DEFAULT '[]',
  opencode_config_content TEXT,
  direction TEXT,
  start_timeout_ms INTEGER NOT NULL DEFAULT 30000,
  phase TEXT NOT NULL,
  prompt_may_have_been_delivered INTEGER NOT NULL DEFAULT 0,
  live_state TEXT,
  error TEXT,
  task_id TEXT REFERENCES tasks(id),
  attempt_id TEXT REFERENCES attempts(id),
  session_id TEXT REFERENCES sessions(id),
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
)""",
    "CREATE INDEX idx_members_phase ON members(phase)",
)

# V5: attempts pin the exact CEO protocol identity at creation.
_V5_TABLES = frozenset()
_V5_TRIGGERS = frozenset({
    "trg_attempt_protocol_pin_pair_insert",
    "trg_attempt_protocol_pin_pair_update",
    "trg_attempt_protocol_pin_fixed",
})
_V5_STATEMENTS = (
    "ALTER TABLE attempts ADD COLUMN protocol_version TEXT",
    "ALTER TABLE attempts ADD COLUMN protocol_hash TEXT",
    """CREATE TRIGGER trg_attempt_protocol_pin_pair_insert
       BEFORE INSERT ON attempts
       WHEN (NEW.protocol_version IS NULL) != (NEW.protocol_hash IS NULL)
       BEGIN SELECT RAISE(ABORT, 'protocol version/hash must be pinned together'); END""",
    """CREATE TRIGGER trg_attempt_protocol_pin_pair_update
       BEFORE UPDATE OF protocol_version, protocol_hash ON attempts
       WHEN (NEW.protocol_version IS NULL) != (NEW.protocol_hash IS NULL)
       BEGIN SELECT RAISE(ABORT, 'protocol version/hash must be pinned together'); END""",
    """CREATE TRIGGER trg_attempt_protocol_pin_fixed
       BEFORE UPDATE OF protocol_version, protocol_hash ON attempts
       WHEN NEW.protocol_version IS NOT OLD.protocol_version OR
            NEW.protocol_hash IS NOT OLD.protocol_hash
       BEGIN SELECT RAISE(ABORT, 'attempt protocol pin cannot be changed'); END""",
)

# V6: an Attempt receives one fixed execution brief and may append validated worker reports.
_V6_TABLES = frozenset({"attempt_briefs", "worker_reports", "prompt_deliveries"})
_V6_STATEMENTS = (
    """
CREATE TABLE attempt_briefs (
  attempt_id TEXT PRIMARY KEY REFERENCES attempts(id),
  task_id TEXT NOT NULL REFERENCES tasks(id),
  task_version INTEGER NOT NULL CHECK (task_version >= 0),
  brief_version INTEGER NOT NULL CHECK (brief_version >= 1),
  brief_digest TEXT NOT NULL,
  deadline_at TEXT,
  no_progress_timeout_seconds INTEGER,
  poll_interval_seconds INTEGER,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(task_id, brief_version),
  CHECK (no_progress_timeout_seconds IS NULL OR no_progress_timeout_seconds > 0),
  CHECK (poll_interval_seconds IS NULL OR poll_interval_seconds > 0)
)""",
    "CREATE INDEX idx_attempt_briefs_task ON attempt_briefs(task_id, task_version)",
    """CREATE TRIGGER trg_attempt_briefs_no_update BEFORE UPDATE ON attempt_briefs
       BEGIN SELECT RAISE(ABORT, 'attempt briefs are fixed: UPDATE forbidden'); END""",
    """CREATE TRIGGER trg_attempt_briefs_no_delete BEFORE DELETE ON attempt_briefs
       BEGIN SELECT RAISE(ABORT, 'attempt briefs are permanent audit records: DELETE forbidden'); END""",
    """
CREATE TABLE worker_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attempt_id TEXT NOT NULL REFERENCES attempts(id),
  task_id TEXT NOT NULL REFERENCES tasks(id),
  task_version INTEGER NOT NULL CHECK (task_version >= 0),
  brief_digest TEXT NOT NULL,
  report_kind TEXT NOT NULL CHECK (report_kind IN ('progress', 'final')),
  outcome TEXT CHECK (outcome IN ('completed', 'blocked', 'failed')),
  milestone_id TEXT NOT NULL,
  report_digest TEXT NOT NULL,
  artifact_digest TEXT,
  report_json TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  UNIQUE(attempt_id, report_digest)
)""",
    "CREATE INDEX idx_worker_reports_attempt_id ON worker_reports(attempt_id, id)",
    """CREATE TRIGGER trg_worker_reports_no_update BEFORE UPDATE ON worker_reports
       BEGIN SELECT RAISE(ABORT, 'worker reports are append-only: UPDATE forbidden'); END""",
    """CREATE TRIGGER trg_worker_reports_no_delete BEFORE DELETE ON worker_reports
       BEGIN SELECT RAISE(ABORT, 'worker reports are permanent audit records: DELETE forbidden'); END""",
    """CREATE TABLE prompt_deliveries (
  command_id TEXT PRIMARY KEY REFERENCES commands(id),
  attempt_id TEXT NOT NULL REFERENCES attempts(id),
  session_id TEXT REFERENCES sessions(id),
  task_version INTEGER NOT NULL CHECK (task_version >= 0),
  brief_version INTEGER NOT NULL CHECK (brief_version >= 1),
  brief_digest TEXT NOT NULL,
  evidence_version INTEGER NOT NULL CHECK (evidence_version >= 0),
  state TEXT NOT NULL CHECK (state IN ('pending','sending','submitted','acknowledged','unknown')),
  updated_at TEXT NOT NULL,
  note TEXT
)""",
    "CREATE INDEX idx_prompt_deliveries_attempt ON prompt_deliveries(attempt_id, state)",
)
_V7_TABLES = frozenset()
_V7_STATEMENTS = ("ALTER TABLE tasks ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1)",)
_V7_COLUMNS = {"tasks": frozenset({"max_attempts"})}

# V8: immutable project verifier policy, captured verification artifacts, and append-only human approval decisions.
_V8_TABLES = frozenset({"verification_configs", "verifications", "approvals"})
_V8_STATEMENTS = (
    """CREATE TABLE verification_configs (
      id TEXT PRIMARY KEY,
      command_id TEXT NOT NULL UNIQUE REFERENCES commands(id),
      project_id TEXT NOT NULL REFERENCES projects(id),
      config_version INTEGER NOT NULL CHECK (config_version >= 1),
      rules_version TEXT NOT NULL,
      argv_json TEXT NOT NULL,
      timeout_seconds INTEGER NOT NULL CHECK (timeout_seconds BETWEEN 1 AND 3600),
      config_digest TEXT NOT NULL,
      approved_by TEXT NOT NULL,
      idempotency_key TEXT NOT NULL UNIQUE,
      created_at TEXT NOT NULL,
      UNIQUE(project_id, config_version)
    )""",
    "CREATE INDEX idx_verification_configs_project ON verification_configs(project_id, config_version DESC)",
    """CREATE TRIGGER trg_verification_configs_no_update BEFORE UPDATE ON verification_configs
       BEGIN SELECT RAISE(ABORT, 'verification configs are append-only'); END""",
    """CREATE TRIGGER trg_verification_configs_no_delete BEFORE DELETE ON verification_configs
       BEGIN SELECT RAISE(ABORT, 'verification configs are permanent audit records'); END""",
    """CREATE TABLE verifications (
      id TEXT PRIMARY KEY,
      command_id TEXT NOT NULL UNIQUE REFERENCES commands(id),
      project_id TEXT NOT NULL REFERENCES projects(id),
      task_id TEXT NOT NULL REFERENCES tasks(id),
      attempt_id TEXT NOT NULL REFERENCES attempts(id),
      attempt_no INTEGER NOT NULL CHECK (attempt_no >= 1),
      task_version INTEGER NOT NULL CHECK (task_version >= 0),
      dispatch_task_version INTEGER NOT NULL CHECK (dispatch_task_version >= 0),
      brief_digest TEXT NOT NULL,
      worker_report_id INTEGER NOT NULL REFERENCES worker_reports(id),
      worker_report_digest TEXT NOT NULL,
      config_version INTEGER NOT NULL CHECK (config_version >= 1),
      rules_version TEXT NOT NULL,
      config_digest TEXT NOT NULL,
      argv_json TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('pass','fail','error','stale')),
      exit_code INTEGER,
      artifact BLOB NOT NULL CHECK (length(artifact) <= 2097152),
      artifact_digest TEXT NOT NULL,
      created_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_verifications_task ON verifications(task_id, created_at)",
    "CREATE INDEX idx_verifications_attempt ON verifications(attempt_id, created_at)",
    """CREATE TRIGGER trg_verifications_no_update BEFORE UPDATE ON verifications
       BEGIN SELECT RAISE(ABORT, 'verifications and artifacts are immutable'); END""",
    """CREATE TRIGGER trg_verifications_no_delete BEFORE DELETE ON verifications
       BEGIN SELECT RAISE(ABORT, 'verifications are permanent audit records'); END""",
    """CREATE TABLE approvals (
      id TEXT PRIMARY KEY,
      command_id TEXT NOT NULL UNIQUE REFERENCES commands(id),
      verification_id TEXT NOT NULL UNIQUE REFERENCES verifications(id),
      project_id TEXT NOT NULL REFERENCES projects(id),
      task_id TEXT NOT NULL REFERENCES tasks(id),
      attempt_id TEXT NOT NULL REFERENCES attempts(id),
      attempt_no INTEGER NOT NULL CHECK (attempt_no >= 1),
      task_version INTEGER NOT NULL CHECK (task_version >= 0),
      brief_digest TEXT NOT NULL,
      artifact_digest TEXT NOT NULL,
      config_version INTEGER NOT NULL CHECK (config_version >= 1),
      rules_version TEXT NOT NULL,
      config_digest TEXT NOT NULL,
      proposed_action TEXT NOT NULL,
      decision TEXT NOT NULL CHECK (decision IN ('accept','reject')),
      actor TEXT NOT NULL,
      reason TEXT NOT NULL,
      created_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_approvals_task ON approvals(task_id, created_at)",
    """CREATE TRIGGER trg_approvals_no_update BEFORE UPDATE ON approvals
       BEGIN SELECT RAISE(ABORT, 'approvals are append-only'); END""",
    """CREATE TRIGGER trg_approvals_no_delete BEFORE DELETE ON approvals
       BEGIN SELECT RAISE(ABORT, 'approvals are permanent audit records'); END""",
)

# V9: one project-scoped CEO initialization record.
_V9_TABLES = frozenset({"ceo_initializations"})
_V9_COLUMNS = {"ceo_initializations": frozenset({
    "project_id", "canonical_ceo_name", "state", "team_id",
    "teamcraft_session_id", "herdr_session_identity_json", "native_session_id",
    "terminal_id", "protocol_version", "protocol_hash", "runtime_skill_hash",
    "snapshot_digest", "nonce_hash", "nonce_expires_at", "nonce_consumed_at",
    "audit_material_json", "detail", "created_at", "updated_at",
})}
_V9_STATEMENTS = (
    """CREATE TABLE ceo_initializations (
      project_id TEXT PRIMARY KEY REFERENCES projects(id),
      canonical_ceo_name TEXT NOT NULL,
      state TEXT NOT NULL CHECK (state IN ('discovered','read_unverified','initialized','failed','incompatible','unknown')),
      team_id TEXT NOT NULL,
      teamcraft_session_id TEXT REFERENCES sessions(id),
      herdr_session_identity_json TEXT NOT NULL,
      native_session_id TEXT,
      terminal_id TEXT,
      protocol_version TEXT,
      protocol_hash TEXT,
      runtime_skill_hash TEXT,
      snapshot_digest TEXT,
      nonce_hash TEXT,
      nonce_expires_at TEXT,
      nonce_consumed_at TEXT,
      audit_material_json TEXT,
      detail TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      CHECK (protocol_hash IS NULL OR length(protocol_hash)=64),
      CHECK (runtime_skill_hash IS NULL OR length(runtime_skill_hash)=64),
      CHECK (snapshot_digest IS NULL OR length(snapshot_digest)=64),
      CHECK (nonce_hash IS NULL OR length(nonce_hash)=64)
    )""",
    "CREATE INDEX idx_ceo_initializations_state ON ceo_initializations(state, updated_at)",
    """CREATE TRIGGER trg_ceo_initializations_require_host_receipt
       BEFORE INSERT ON ceo_initializations WHEN NEW.state='initialized'
       BEGIN SELECT RAISE(ABORT, 'initialized CEO requires a host-trusted receipt provider'); END""",
    """CREATE TRIGGER trg_ceo_initializations_update_require_host_receipt
       BEFORE UPDATE OF state ON ceo_initializations WHEN NEW.state='initialized'
       BEGIN SELECT RAISE(ABORT, 'initialized CEO requires a host-trusted receipt provider'); END""",
    """CREATE TRIGGER trg_ceo_initializations_state_machine
       BEFORE UPDATE OF state ON ceo_initializations
       WHEN NOT (NEW.state=OLD.state OR
         (OLD.state='discovered' AND NEW.state IN ('unknown','read_unverified','failed','incompatible')) OR
         (OLD.state='unknown' AND NEW.state IN ('read_unverified','failed','incompatible')))
       BEGIN SELECT RAISE(ABORT, 'invalid CEO initialization state transition'); END""",
    """CREATE TRIGGER trg_ceo_initializations_binding_fixed
       BEFORE UPDATE OF canonical_ceo_name, team_id, teamcraft_session_id,
         herdr_session_identity_json, native_session_id, terminal_id,
         protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,
         nonce_hash, nonce_expires_at, created_at ON ceo_initializations
       WHEN NEW.canonical_ceo_name IS NOT OLD.canonical_ceo_name OR
         NEW.team_id IS NOT OLD.team_id OR
         NEW.teamcraft_session_id IS NOT OLD.teamcraft_session_id OR
         NEW.herdr_session_identity_json IS NOT OLD.herdr_session_identity_json OR
         NEW.native_session_id IS NOT OLD.native_session_id OR
         NEW.terminal_id IS NOT OLD.terminal_id OR
         NEW.protocol_version IS NOT OLD.protocol_version OR
         NEW.protocol_hash IS NOT OLD.protocol_hash OR
         NEW.runtime_skill_hash IS NOT OLD.runtime_skill_hash OR
         NEW.snapshot_digest IS NOT OLD.snapshot_digest OR
         NEW.nonce_hash IS NOT OLD.nonce_hash OR
         NEW.nonce_expires_at IS NOT OLD.nonce_expires_at OR
         NEW.created_at IS NOT OLD.created_at
       BEGIN SELECT RAISE(ABORT, 'CEO initialization challenge bindings are immutable'); END""",
    """CREATE TRIGGER trg_ceo_initializations_consumed_once
       BEFORE UPDATE OF nonce_consumed_at ON ceo_initializations
       WHEN OLD.nonce_consumed_at IS NOT NULL AND NEW.nonce_consumed_at IS NOT OLD.nonce_consumed_at
       BEGIN SELECT RAISE(ABORT, 'CEO initialization nonce is one-use'); END""",
    """CREATE TRIGGER trg_ceo_initializations_no_delete BEFORE DELETE ON ceo_initializations
       BEGIN SELECT RAISE(ABORT, 'CEO initialization history is permanent'); END""",
)

# V10: durable, project-scoped Wake inbox.
_V10_TABLES = frozenset({"wake_cursors", "wakes", "wake_events"})
_V10_COLUMNS = {
    "wake_cursors": frozenset({
        "project_id", "target_ceo_name", "target_session_id",
        "scanned_seq", "acknowledged_seq", "processed_seq",
        "created_at", "updated_at",
    }),
    "wakes": frozenset({
        "id", "project_id", "target_ceo_name", "target_session_id",
        "dedupe_key", "window_start", "priority", "state",
        "first_seq", "last_seq", "event_count", "event_digest",
        "command_id", "detail", "created_at", "updated_at",
        "submitted_at", "acknowledged_at", "processed_at",
    }),
    "wake_events": frozenset({"wake_id", "event_seq", "linked_at"}),
}
_V10_STATEMENTS = (
    "CREATE INDEX idx_events_project_seq ON events(project_id, seq)",
    """CREATE TABLE wake_cursors (
      project_id TEXT NOT NULL REFERENCES projects(id),
      target_ceo_name TEXT NOT NULL,
      target_session_id TEXT,
      scanned_seq INTEGER NOT NULL DEFAULT 0 CHECK (scanned_seq >= 0),
      acknowledged_seq INTEGER NOT NULL DEFAULT 0 CHECK (acknowledged_seq >= 0),
      processed_seq INTEGER NOT NULL DEFAULT 0 CHECK (processed_seq >= 0),
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY (project_id, target_ceo_name),
      CHECK (processed_seq <= acknowledged_seq),
      CHECK (acknowledged_seq <= scanned_seq)
    )""",
    """CREATE TABLE wakes (
      id TEXT PRIMARY KEY,
      project_id TEXT NOT NULL REFERENCES projects(id),
      target_ceo_name TEXT NOT NULL,
      target_session_id TEXT,
      dedupe_key TEXT NOT NULL,
      window_start TEXT NOT NULL,
      priority INTEGER NOT NULL CHECK (priority BETWEEN 0 AND 100),
      state TEXT NOT NULL CHECK (state IN
        ('pending','sending','submitted','acknowledged','processed','unknown','blocked')),
      first_seq INTEGER NOT NULL REFERENCES events(seq),
      last_seq INTEGER NOT NULL REFERENCES events(seq),
      event_count INTEGER NOT NULL CHECK (event_count >= 1),
      event_digest TEXT NOT NULL CHECK (length(event_digest) = 64),
      command_id TEXT REFERENCES commands(id),
      detail TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      submitted_at TEXT,
      acknowledged_at TEXT,
      processed_at TEXT,
      CHECK (first_seq <= last_seq)
    )""",
    """CREATE TABLE wake_events (
      wake_id TEXT NOT NULL REFERENCES wakes(id),
      event_seq INTEGER NOT NULL UNIQUE REFERENCES events(seq),
      linked_at TEXT NOT NULL,
      PRIMARY KEY (wake_id, event_seq)
    )""",
    "CREATE INDEX idx_wake_queue ON wakes(project_id, target_ceo_name, state, priority DESC, first_seq)",
    "CREATE UNIQUE INDEX ux_wake_pending_dedupe_window ON wakes(project_id, target_ceo_name, dedupe_key, window_start) WHERE state='pending'",
    "CREATE INDEX idx_wake_events_wake_seq ON wake_events(wake_id, event_seq)",
    """CREATE TRIGGER trg_wake_cursors_monotonic
       BEFORE UPDATE OF scanned_seq, acknowledged_seq, processed_seq ON wake_cursors
       WHEN NEW.scanned_seq < OLD.scanned_seq OR
         NEW.acknowledged_seq < OLD.acknowledged_seq OR
         NEW.processed_seq < OLD.processed_seq OR
         NEW.processed_seq > NEW.acknowledged_seq OR
         NEW.acknowledged_seq > NEW.scanned_seq
       BEGIN SELECT RAISE(ABORT, 'wake cursors must be monotonic and ordered'); END""",
    """CREATE TRIGGER trg_wake_cursor_identity_fixed
       BEFORE UPDATE OF project_id, target_ceo_name, created_at ON wake_cursors
       WHEN NEW.project_id IS NOT OLD.project_id OR
         NEW.target_ceo_name IS NOT OLD.target_ceo_name OR
         NEW.created_at IS NOT OLD.created_at
       BEGIN SELECT RAISE(ABORT, 'wake cursor identity is immutable'); END""",
    """CREATE TRIGGER trg_wake_cursor_session_fixed
       BEFORE UPDATE OF target_session_id ON wake_cursors
       WHEN OLD.target_session_id IS NOT NULL AND NEW.target_session_id IS NOT OLD.target_session_id
       BEGIN SELECT RAISE(ABORT, 'wake cursor target session is immutable'); END""",
    """CREATE TRIGGER trg_wakes_state_machine
       BEFORE UPDATE OF state ON wakes
       WHEN NOT (NEW.state = OLD.state OR
         (OLD.state='pending' AND NEW.state IN ('sending','blocked','unknown')) OR
         (OLD.state='sending' AND NEW.state IN ('submitted','unknown')) OR
         (OLD.state='submitted' AND NEW.state IN ('acknowledged','unknown')) OR
         (OLD.state='acknowledged' AND NEW.state='processed'))
       BEGIN SELECT RAISE(ABORT, 'invalid wake state transition'); END""",
    """CREATE TRIGGER trg_wakes_pending_only_grows
       BEFORE UPDATE OF priority, last_seq, event_count, event_digest ON wakes
       WHEN OLD.state <> 'pending'
       BEGIN SELECT RAISE(ABORT, 'only pending wakes may be merged'); END""",
    """CREATE TRIGGER trg_wakes_bindings_fixed
       BEFORE UPDATE OF id, project_id, target_ceo_name, dedupe_key, window_start,
         first_seq, created_at ON wakes
       WHEN NEW.id IS NOT OLD.id OR NEW.project_id IS NOT OLD.project_id OR
         NEW.target_ceo_name IS NOT OLD.target_ceo_name OR
         NEW.dedupe_key IS NOT OLD.dedupe_key OR NEW.window_start IS NOT OLD.window_start OR
         NEW.first_seq IS NOT OLD.first_seq OR NEW.created_at IS NOT OLD.created_at
       BEGIN SELECT RAISE(ABORT, 'wake bindings are immutable'); END""",
    """CREATE TRIGGER trg_wakes_session_fixed
       BEFORE UPDATE OF target_session_id ON wakes
       WHEN OLD.target_session_id IS NOT NULL AND NEW.target_session_id IS NOT OLD.target_session_id
       BEGIN SELECT RAISE(ABORT, 'wake target session is immutable'); END""",
    """CREATE TRIGGER trg_wakes_command_fixed
       BEFORE UPDATE OF command_id ON wakes
       WHEN OLD.command_id IS NOT NULL AND NEW.command_id IS NOT OLD.command_id
       BEGIN SELECT RAISE(ABORT, 'wake command binding is immutable'); END""",
    """CREATE TRIGGER trg_wakes_no_delete BEFORE DELETE ON wakes
       BEGIN SELECT RAISE(ABORT, 'wake records are permanent'); END""",
    """CREATE TRIGGER trg_wake_events_no_update BEFORE UPDATE ON wake_events
       BEGIN SELECT RAISE(ABORT, 'wake event links are immutable'); END""",
    """CREATE TRIGGER trg_wake_events_no_delete BEFORE DELETE ON wake_events
       BEGIN SELECT RAISE(ABORT, 'wake event links are permanent'); END""",
    """CREATE TRIGGER trg_wake_events_pending_only
       BEFORE INSERT ON wake_events
       WHEN (SELECT state FROM wakes WHERE id=NEW.wake_id) <> 'pending'
       BEGIN SELECT RAISE(ABORT, 'only pending wakes accept source events'); END""",
)

_V11_COLUMNS = {"ceo_initializations": frozenset({"receipt_source"})}
_V11_STATEMENTS = (
    "ALTER TABLE ceo_initializations ADD COLUMN receipt_source TEXT NOT NULL DEFAULT 'unverified' CHECK (receipt_source IN ('unverified','assumed_default','host_verified'))",
    "DROP TRIGGER trg_ceo_initializations_require_host_receipt",
    "DROP TRIGGER trg_ceo_initializations_update_require_host_receipt",
    "DROP TRIGGER trg_ceo_initializations_state_machine",
    """CREATE TRIGGER trg_ceo_initializations_require_host_receipt
       BEFORE INSERT ON ceo_initializations WHEN NEW.state='initialized'
         AND NEW.receipt_source NOT IN ('assumed_default','host_verified')
       BEGIN SELECT RAISE(ABORT, 'initialized CEO requires an accepted receipt source'); END""",
    """CREATE TRIGGER trg_ceo_initializations_update_require_host_receipt
       BEFORE UPDATE OF state, receipt_source ON ceo_initializations WHEN NEW.state='initialized'
         AND NEW.receipt_source NOT IN ('assumed_default','host_verified')
       BEGIN SELECT RAISE(ABORT, 'initialized CEO requires an accepted receipt source'); END""",
    """CREATE TRIGGER trg_ceo_initializations_state_machine
       BEFORE UPDATE OF state ON ceo_initializations
       WHEN NOT (NEW.state=OLD.state OR
         (OLD.state='discovered' AND NEW.state IN ('unknown','read_unverified','initialized','failed','incompatible')) OR
         (OLD.state='unknown' AND NEW.state IN ('read_unverified','initialized','failed','incompatible')))
       BEGIN SELECT RAISE(ABORT, 'invalid CEO initialization state transition'); END""",
    """CREATE TRIGGER trg_ceo_initializations_receipt_source_fixed
       BEFORE UPDATE OF receipt_source ON ceo_initializations
       WHEN OLD.receipt_source <> 'unverified' AND NEW.receipt_source IS NOT OLD.receipt_source
       BEGIN SELECT RAISE(ABORT, 'CEO receipt source is immutable once recorded'); END""",
)

# V12: reconciliation may settle an ambiguous Wake as submitted, or block it when inspection establishes that delivery did not occur.
_V12_STATEMENTS = (
    "DROP TRIGGER trg_wakes_state_machine",
    """CREATE TRIGGER trg_wakes_state_machine
       BEFORE UPDATE OF state ON wakes
       WHEN NOT (NEW.state = OLD.state OR
         (OLD.state='pending' AND NEW.state IN ('sending','blocked','unknown')) OR
         (OLD.state='sending' AND NEW.state IN ('submitted','unknown')) OR
         (OLD.state='submitted' AND NEW.state IN ('acknowledged','unknown')) OR
         (OLD.state='unknown' AND NEW.state IN ('submitted','blocked')) OR
         (OLD.state='acknowledged' AND NEW.state='processed'))
       BEGIN SELECT RAISE(ABORT, 'invalid wake state transition'); END""",
)

# V13: a Harness may not expose its native Session identity until the first prompt has been submitted.
_V13_STATEMENTS = (
    "DROP TRIGGER trg_ceo_initializations_binding_fixed",
    """CREATE TRIGGER trg_ceo_initializations_binding_fixed
       BEFORE UPDATE OF canonical_ceo_name, team_id, teamcraft_session_id,
         herdr_session_identity_json, native_session_id, terminal_id,
         protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,
         nonce_hash, nonce_expires_at, created_at ON ceo_initializations
       WHEN NEW.canonical_ceo_name IS NOT OLD.canonical_ceo_name OR
         NEW.team_id IS NOT OLD.team_id OR
         NEW.teamcraft_session_id IS NOT OLD.teamcraft_session_id OR
         NEW.herdr_session_identity_json IS NOT OLD.herdr_session_identity_json OR
         (NEW.native_session_id IS NOT OLD.native_session_id AND NOT (
           OLD.native_session_id IS NULL AND NEW.native_session_id IS NOT NULL AND
           OLD.state='unknown' AND NEW.state='initialized'
         )) OR
         NEW.terminal_id IS NOT OLD.terminal_id OR
         NEW.protocol_version IS NOT OLD.protocol_version OR
         NEW.protocol_hash IS NOT OLD.protocol_hash OR
         NEW.runtime_skill_hash IS NOT OLD.runtime_skill_hash OR
         NEW.snapshot_digest IS NOT OLD.snapshot_digest OR
         (NEW.nonce_hash IS NOT OLD.nonce_hash AND NOT (
           OLD.state='discovered' AND NEW.state='discovered' AND
           OLD.nonce_consumed_at IS NULL AND NEW.nonce_consumed_at IS NULL
         )) OR
         (NEW.nonce_expires_at IS NOT OLD.nonce_expires_at AND NOT (
           OLD.state='discovered' AND NEW.state='discovered' AND
           OLD.nonce_consumed_at IS NULL AND NEW.nonce_consumed_at IS NULL
         )) OR
         NEW.created_at IS NOT OLD.created_at
       BEGIN SELECT RAISE(ABORT, 'CEO initialization challenge bindings are immutable'); END""",
)

_V14_COLUMNS = {"ceo_initializations": frozenset({
    "identity_mode", "live_process_identity_json",
})}
_V14_STATEMENTS = (
    "ALTER TABLE ceo_initializations ADD COLUMN identity_mode TEXT NOT NULL "
    "DEFAULT 'native' CHECK (identity_mode IN ('native','live_process'))",
    "ALTER TABLE ceo_initializations ADD COLUMN live_process_identity_json TEXT",
    "DROP TRIGGER trg_ceo_initializations_binding_fixed",
    """CREATE TRIGGER trg_ceo_initializations_binding_fixed
       BEFORE UPDATE OF canonical_ceo_name, team_id, teamcraft_session_id,
         herdr_session_identity_json, native_session_id, terminal_id,
         protocol_version, protocol_hash, runtime_skill_hash, snapshot_digest,
         nonce_hash, nonce_expires_at, created_at, identity_mode,
         live_process_identity_json ON ceo_initializations
       WHEN NEW.canonical_ceo_name IS NOT OLD.canonical_ceo_name OR
         NEW.team_id IS NOT OLD.team_id OR
         NEW.teamcraft_session_id IS NOT OLD.teamcraft_session_id OR
         NEW.herdr_session_identity_json IS NOT OLD.herdr_session_identity_json OR
         (NEW.native_session_id IS NOT OLD.native_session_id AND NOT (
           OLD.native_session_id IS NULL AND NEW.native_session_id IS NOT NULL AND
           OLD.state='unknown' AND NEW.state='initialized' AND NEW.identity_mode='native'
         )) OR
         NEW.terminal_id IS NOT OLD.terminal_id OR
         NEW.protocol_version IS NOT OLD.protocol_version OR
         NEW.protocol_hash IS NOT OLD.protocol_hash OR
         NEW.runtime_skill_hash IS NOT OLD.runtime_skill_hash OR
         NEW.snapshot_digest IS NOT OLD.snapshot_digest OR
         (NEW.nonce_hash IS NOT OLD.nonce_hash AND NOT (
           OLD.state='discovered' AND NEW.state='discovered' AND
           OLD.nonce_consumed_at IS NULL AND NEW.nonce_consumed_at IS NULL
         )) OR
         (NEW.nonce_expires_at IS NOT OLD.nonce_expires_at AND NOT (
           OLD.state='discovered' AND NEW.state='discovered' AND
           OLD.nonce_consumed_at IS NULL AND NEW.nonce_consumed_at IS NULL
         )) OR
         NEW.created_at IS NOT OLD.created_at OR
         (NEW.identity_mode IS NOT OLD.identity_mode AND NOT (
           OLD.identity_mode='native' AND NEW.identity_mode='live_process' AND
           OLD.native_session_id IS NULL AND NEW.native_session_id IS NULL AND
           OLD.state='unknown' AND NEW.state='initialized'
         )) OR
         (NEW.live_process_identity_json IS NOT OLD.live_process_identity_json AND NOT (
           OLD.live_process_identity_json IS NULL AND
           NEW.live_process_identity_json IS NOT NULL AND
           OLD.state='unknown' AND NEW.state='initialized' AND
           NEW.identity_mode='live_process' AND NEW.native_session_id IS NULL
         ))
       BEGIN SELECT RAISE(ABORT, 'CEO initialization challenge bindings are immutable'); END""",
    """CREATE TRIGGER trg_ceo_initializations_identity_mode_valid
       BEFORE UPDATE OF state, identity_mode, native_session_id,
         live_process_identity_json ON ceo_initializations
       WHEN NEW.state='initialized' AND NOT (
         (NEW.identity_mode='native' AND NEW.native_session_id IS NOT NULL AND
          NEW.live_process_identity_json IS NULL) OR
         (NEW.identity_mode='live_process' AND NEW.native_session_id IS NULL AND
          NEW.live_process_identity_json IS NOT NULL)
       )
       BEGIN SELECT RAISE(ABORT, 'initialized CEO identity mode is inconsistent'); END""",
)

# Ordered migration ladder: version -> DDL statements executed to reach it from the immediately preceding version.
_V15_TABLES = frozenset({"scheduler_controls"})
_V15_COLUMNS = {"tasks": frozenset({"paused", "execution_policy_json"})}
_V15_TRIGGERS = frozenset()
_V15_STATEMENTS = (
    "ALTER TABLE tasks ADD COLUMN paused INTEGER NOT NULL DEFAULT 0 "
    "CHECK (paused IN (0,1))",
    "ALTER TABLE tasks ADD COLUMN execution_policy_json TEXT NOT NULL "
    "DEFAULT '{}'",
    """CREATE TABLE scheduler_controls (
  project_id TEXT PRIMARY KEY REFERENCES projects(id),
  paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0,1)),
  actor TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
  updated_at TEXT NOT NULL
)""",
)

# (v16): durable, immutable base-SHA evidence rides the append-only ``events`` stream (kind ``workspace_base_evidence``).
_V16_TRIGGERS = frozenset({"trg_events_base_evidence_binding"})
_V16_INDEXES = frozenset({
    "ux_workspace_base_evidence_attempt",
    "idx_workspace_base_evidence_task",
})
_V16_STATEMENTS = (
    """CREATE TRIGGER IF NOT EXISTS trg_events_base_evidence_binding
       BEFORE INSERT ON events
       WHEN NEW.kind = 'workspace_base_evidence'
       BEGIN
         SELECT RAISE(ABORT, 'workspace base evidence must bind project, task and attempt')
           WHERE NEW.project_id IS NULL OR NEW.task_id IS NULL OR NEW.attempt_id IS NULL;
         SELECT RAISE(ABORT, 'workspace base evidence payload is missing required fields')
           WHERE json_valid(NEW.payload_json) = 0
              OR COALESCE(json_extract(NEW.payload_json, '$.base_sha'), '') = ''
              OR COALESCE(json_extract(NEW.payload_json, '$.repo_root'), '') = ''
              OR json_extract(NEW.payload_json, '$.task_version') IS NULL;
       END""",
    """CREATE UNIQUE INDEX IF NOT EXISTS ux_workspace_base_evidence_attempt
       ON events (attempt_id)
       WHERE kind = 'workspace_base_evidence'""",
    """CREATE INDEX IF NOT EXISTS idx_workspace_base_evidence_task
       ON events (task_id)
       WHERE kind = 'workspace_base_evidence'""",
)

_V17_TABLES = frozenset({"verifier_profiles", "worktree_verifications"})
_V17_TRIGGERS = frozenset({
    "trg_verifier_profiles_no_update", "trg_verifier_profiles_no_delete",
    "trg_worktree_verifications_no_update", "trg_worktree_verifications_no_delete",
    "trg_worktree_verifications_pass_evidence",
    "trg_worktree_verifications_log_containment",
})
_V17_INDEXES = frozenset({
    "idx_verifier_profiles_project", "idx_worktree_verifications_attempt",
    "idx_worktree_verifications_task", "ux_worktree_verifications_accepted",
})
_V17_STATEMENTS = (
    """CREATE TABLE verifier_profiles (
       id TEXT PRIMARY KEY,
       command_id TEXT NOT NULL UNIQUE REFERENCES commands(id),
       project_id TEXT NOT NULL REFERENCES projects(id),
       profile TEXT NOT NULL CHECK (profile IN ('lint','test','typecheck','secret_scan')),
       profile_version INTEGER NOT NULL CHECK (profile_version >= 1),
       enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
       argv_json TEXT NOT NULL,
       timeout_seconds INTEGER NOT NULL CHECK (timeout_seconds BETWEEN 1 AND 3600),
       config_digest TEXT NOT NULL,
       approved_by TEXT NOT NULL,
       idempotency_key TEXT NOT NULL UNIQUE,
       created_at TEXT NOT NULL,
       UNIQUE(project_id, profile, profile_version)
     )""",
    "CREATE INDEX idx_verifier_profiles_project ON verifier_profiles(project_id, profile, profile_version DESC)",
    """CREATE TRIGGER trg_verifier_profiles_no_update BEFORE UPDATE ON verifier_profiles
       BEGIN SELECT RAISE(ABORT, 'verifier profiles are append-only'); END""",
    """CREATE TRIGGER trg_verifier_profiles_no_delete BEFORE DELETE ON verifier_profiles
       BEGIN SELECT RAISE(ABORT, 'verifier profiles are permanent audit records'); END""",
    """CREATE TABLE worktree_verifications (
       id TEXT PRIMARY KEY,
       command_id TEXT NOT NULL UNIQUE REFERENCES commands(id),
       project_id TEXT NOT NULL REFERENCES projects(id),
       task_id TEXT NOT NULL REFERENCES tasks(id),
       attempt_id TEXT NOT NULL REFERENCES attempts(id),
       attempt_no INTEGER NOT NULL CHECK (attempt_no >= 1),
       task_version INTEGER NOT NULL CHECK (task_version >= 0),
       dispatch_task_version INTEGER NOT NULL CHECK (dispatch_task_version >= 0),
       brief_digest TEXT NOT NULL,
       worker_report_id INTEGER NOT NULL REFERENCES worker_reports(id),
       worker_report_digest TEXT NOT NULL,
       allocation_id TEXT NOT NULL,
       worktree_path TEXT NOT NULL,
       branch TEXT NOT NULL,
       base_sha TEXT NOT NULL,
       claims_json TEXT NOT NULL,
       profile TEXT NOT NULL CHECK (profile IN ('lint','test','typecheck','secret_scan')),
       profile_version INTEGER CHECK (profile_version IS NULL OR profile_version >= 1),
       config_digest TEXT,
       argv_json TEXT CHECK (argv_json IS NULL OR json_valid(argv_json) = 1),
       status TEXT NOT NULL CHECK (status IN ('pass','fail','error','skipped','stale')),
       exit_code INTEGER,
       report_json TEXT NOT NULL CHECK (length(report_json) <= 262144),
       report_digest TEXT NOT NULL CHECK (length(report_digest) = 64),
       log_relpath TEXT,
       log_digest TEXT CHECK (log_digest IS NULL OR length(log_digest) = 64),
       created_at TEXT NOT NULL
     )""",
    "CREATE INDEX idx_worktree_verifications_attempt ON worktree_verifications(attempt_id, profile, created_at)",
    "CREATE INDEX idx_worktree_verifications_task ON worktree_verifications(task_id, created_at)",
    # At most ONE accepted (pass) result per Attempt+profile: an accepted verification can never be duplicated by replay or a concurrent runner.
    "CREATE UNIQUE INDEX ux_worktree_verifications_accepted ON worktree_verifications(attempt_id, profile) WHERE status = 'pass'",
    """CREATE TRIGGER trg_worktree_verifications_no_update BEFORE UPDATE ON worktree_verifications
       BEGIN SELECT RAISE(ABORT, 'worktree verifications and artifacts are immutable'); END""",
    """CREATE TRIGGER trg_worktree_verifications_no_delete BEFORE DELETE ON worktree_verifications
       BEGIN SELECT RAISE(ABORT, 'worktree verifications are permanent audit records'); END""",
    # A PASS is only storable when the storage-visible evidence is complete.
    """CREATE TRIGGER trg_worktree_verifications_pass_evidence
       BEFORE INSERT ON worktree_verifications
       WHEN NEW.status = 'pass'
       BEGIN
         SELECT RAISE(ABORT, 'passing worktree verification requires a bound profile version and the exact workspace binding')
           WHERE NEW.profile_version IS NULL OR NEW.config_digest IS NULL
              OR NEW.argv_json IS NULL OR NEW.allocation_id IS NULL
              OR NEW.worktree_path IS NULL OR NEW.branch IS NULL OR NEW.base_sha IS NULL;
         SELECT RAISE(ABORT, 'passing worktree verification requires verified identity and both Diff Gates ok')
           WHERE json_valid(NEW.report_json) = 0
              OR COALESCE(json_extract(NEW.report_json, '$.identity_verified'), 0) <> 1
              OR COALESCE(json_extract(NEW.report_json, '$.diff_gate_before.ok'), 0) <> 1
              OR COALESCE(json_extract(NEW.report_json, '$.diff_gate_after.ok'), 0) <> 1;
         SELECT RAISE(ABORT, 'passing worktree verification requires exit code 0 without timeout or truncation')
           WHERE NEW.exit_code IS NULL OR NEW.exit_code <> 0
              OR COALESCE(json_extract(NEW.report_json, '$.timed_out'), 0) <> 0
              OR COALESCE(json_extract(NEW.report_json, '$.truncated'), 0) <> 0
              OR COALESCE(json_extract(NEW.report_json, '$.ran'), 0) <> 1;
       END""",
    # Persisted log paths are artifact-root-relative: absolute spellings, traversal, backslashes and NUL can never enter the audit record.
    """CREATE TRIGGER trg_worktree_verifications_log_containment
       BEFORE INSERT ON worktree_verifications
       WHEN NEW.log_relpath IS NOT NULL
       BEGIN
         SELECT RAISE(ABORT, 'verifier log path must be artifact-root-relative (no absolute, traversal, backslash or NUL)')
           WHERE substr(NEW.log_relpath, 1, 1) = '/'
              OR NEW.log_relpath LIKE '%..%'
              OR NEW.log_relpath LIKE '%\\%%'
              OR instr(NEW.log_relpath, char(0)) > 0;
       END""",
)

_MIGRATION_STEPS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, _V1_STATEMENTS),
    (2, _V2_STATEMENTS),
    (3, _V3_STATEMENTS),
    (4, _V4_STATEMENTS),
    (5, _V5_STATEMENTS),
    (6, _V6_STATEMENTS),
    (7, _V7_STATEMENTS),
    (8, _V8_STATEMENTS),
    (9, _V9_STATEMENTS),
    (10, _V10_STATEMENTS),
    (11, _V11_STATEMENTS),
    (12, _V12_STATEMENTS),
    (13, _V13_STATEMENTS),
    (14, _V14_STATEMENTS),
    (15, _V15_STATEMENTS),
    (16, _V16_STATEMENTS),
    (17, _V17_STATEMENTS),
)

# Tables each step introduces.
_TABLES_BY_VERSION: dict[int, frozenset[str]] = {
    1: _V1_TABLES,
    2: _V2_TABLES,
    3: _V3_TABLES,
    4: _V4_TABLES,
    5: _V5_TABLES,
    6: _V6_TABLES,
    7: _V7_TABLES,
    8: _V8_TABLES,
    9: _V9_TABLES,
    10: _V10_TABLES,
    11: frozenset(),
    12: frozenset(),
    13: frozenset(),
    15: _V15_TABLES,
    17: _V17_TABLES,
}


def _head_tables() -> frozenset[str]:
    """All tables that must exist for a schema to be complete at head."""

    return (_V1_TABLES | _V2_TABLES | _V3_TABLES | _V4_TABLES | _V6_TABLES
            | _V8_TABLES | _V9_TABLES | _V10_TABLES | _V15_TABLES | _V17_TABLES)


def _required_tables_for(version: int) -> frozenset[str]:
    """Tables a database at ``version`` MUST already contain."""

    if version <= 0:
        return frozenset()
    required: frozenset[str] = frozenset()
    for step, step_tables in sorted(_TABLES_BY_VERSION.items()):
        if step <= version:
            required = required | step_tables
    return required


# Non-table schema objects each migration step introduces: the append-only triggers ARE the integrity contract of the events/commands tables.
_V3_TRIGGERS = frozenset(
    {
        "trg_events_no_update",
        "trg_events_no_delete",
        "trg_commands_no_delete",
    }
)
_V3_INDEXES = frozenset({"idx_events_task_seq", "idx_commands_state"})

# V4 lookup index for phase scans (active-member ownership checks).
_V4_INDEXES = frozenset({"idx_members_phase"})

_V6_TRIGGERS = frozenset({
    "trg_attempt_briefs_no_update", "trg_attempt_briefs_no_delete",
    "trg_worker_reports_no_update", "trg_worker_reports_no_delete",
})
_V6_INDEXES = frozenset({"idx_attempt_briefs_task", "idx_worker_reports_attempt_id", "idx_prompt_deliveries_attempt"})
_V8_TRIGGERS = frozenset({
    "trg_verification_configs_no_update", "trg_verification_configs_no_delete",
    "trg_verifications_no_update", "trg_verifications_no_delete",
    "trg_approvals_no_update", "trg_approvals_no_delete",
})
_V8_INDEXES = frozenset({
    "idx_verification_configs_project", "idx_verifications_task",
    "idx_verifications_attempt", "idx_approvals_task",
})
_V9_INDEXES = frozenset({"idx_ceo_initializations_state"})
_V9_TRIGGERS = frozenset({
    "trg_ceo_initializations_require_host_receipt",
    "trg_ceo_initializations_update_require_host_receipt",
    "trg_ceo_initializations_state_machine",
    "trg_ceo_initializations_binding_fixed",
    "trg_ceo_initializations_consumed_once",
    "trg_ceo_initializations_no_delete",
})
_V10_INDEXES = frozenset({"idx_events_project_seq", "idx_wake_queue", "ux_wake_pending_dedupe_window", "idx_wake_events_wake_seq"})
_V10_TRIGGERS = frozenset({
    "trg_wake_cursors_monotonic", "trg_wake_cursor_identity_fixed",
    "trg_wake_cursor_session_fixed", "trg_wakes_state_machine",
    "trg_wakes_pending_only_grows", "trg_wakes_bindings_fixed",
    "trg_wakes_session_fixed", "trg_wakes_command_fixed", "trg_wakes_no_delete",
    "trg_wake_events_no_update", "trg_wake_events_no_delete",
    "trg_wake_events_pending_only",
})
_V11_TRIGGERS = frozenset({"trg_ceo_initializations_receipt_source_fixed"})
_V12_TRIGGERS = frozenset()
_V13_TRIGGERS = frozenset()
_V14_TRIGGERS = frozenset({"trg_ceo_initializations_identity_mode_valid"})

# Version -> (required triggers, required indexes) added by that step; cumulative lookups mirror:func:`_required_tables_for`.
_OBJECTS_BY_VERSION: dict[int, tuple[frozenset[str], frozenset[str]]] = {
    3: (_V3_TRIGGERS, _V3_INDEXES),
    4: (frozenset(), _V4_INDEXES),
    5: (_V5_TRIGGERS, frozenset()),
    6: (_V6_TRIGGERS, _V6_INDEXES),
    8: (_V8_TRIGGERS, _V8_INDEXES),
    9: (_V9_TRIGGERS, _V9_INDEXES),
    10: (_V10_TRIGGERS, _V10_INDEXES),
    11: (_V11_TRIGGERS, frozenset()),
    12: (_V12_TRIGGERS, frozenset()),
    13: (_V13_TRIGGERS, frozenset()),
    14: (_V14_TRIGGERS, frozenset()),
    15: (_V15_TRIGGERS, frozenset()),
    16: (_V16_TRIGGERS, _V16_INDEXES),
    17: (_V17_TRIGGERS, _V17_INDEXES),
}


def _required_objects_for(version: int) -> tuple[frozenset[str], frozenset[str]]:
    """(triggers, indexes) a database at ``version`` MUST already contain."""

    triggers: frozenset[str] = frozenset()
    indexes: frozenset[str] = frozenset()
    for step, (step_triggers, step_indexes) in sorted(_OBJECTS_BY_VERSION.items()):
        if step <= version:
            triggers = triggers | step_triggers
            indexes = indexes | step_indexes
    return triggers, indexes


# Additive-column steps: columns each migration step introduces WITHOUT a new table.
_COLUMNS_BY_VERSION: dict[int, dict[str, frozenset[str]]] = {
    7: _V7_COLUMNS,
    9: _V9_COLUMNS,
    10: _V10_COLUMNS,
    11: _V11_COLUMNS,
    14: _V14_COLUMNS,
    15: _V15_COLUMNS,
}


def _required_columns_for(version: int) -> dict[str, frozenset[str]]:
    """Required additive columns for an audited schema version."""
    return {table: columns for step, mapping in _COLUMNS_BY_VERSION.items()
            if step <= version for table, columns in mapping.items()}


def _missing_required_columns(conn: sqlite3.Connection, version: int) -> tuple[str, ...]:
    missing: list[str] = []
    for table, required in _required_columns_for(version).items():
        rows = {str(row[1]): row for row in conn.execute(f"PRAGMA table_info({table})")}
        missing.extend(f"{table}.{column}" for column in sorted(required - set(rows)))
        if table == "tasks" and "max_attempts" in rows:
            column = rows["max_attempts"]
            if str(column[2]).upper() != "INTEGER":
                missing.append("tasks.max_attempts:type")
            if int(column[3]) != 1:
                missing.append("tasks.max_attempts:not_null")
            if str(column[4]).strip("'\"") != "3":
                missing.append("tasks.max_attempts:default")
            ddl_row = conn.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='tasks'").fetchone()
            ddl = "" if ddl_row is None or ddl_row[0] is None else str(ddl_row[0])
            if not re.search(r"CHECK\s*\(\s*[`\"\[]?max_attempts[`\"\]]?\s*>=\s*1\s*\)", ddl, re.IGNORECASE):
                missing.append("tasks.max_attempts:check")
        if table == "tasks" and "paused" in rows:
            column = rows["paused"]
            if str(column[2]).upper() != "INTEGER":
                missing.append("tasks.paused:type")
            if int(column[3]) != 1:
                missing.append("tasks.paused:not_null")
            if str(column[4]).strip("'\"") != "0":
                missing.append("tasks.paused:default")
        if table == "tasks" and "execution_policy_json" in rows:
            column = rows["execution_policy_json"]
            if str(column[2]).upper() != "TEXT":
                missing.append("tasks.execution_policy_json:type")
            if int(column[3]) != 1:
                missing.append("tasks.execution_policy_json:not_null")
            if str(column[4]).strip("'\"") != "{}":
                missing.append("tasks.execution_policy_json:default")
    return tuple(missing)


def _head_objects() -> tuple[frozenset[str], frozenset[str]]:
    """All non-table objects required at head (diagnostics for ``at_head``)."""

    return _required_objects_for(SCHEMA_VERSION)

_REMOTE_FSTYPES = frozenset(
    {
        "nfs",
        "nfs4",
        "cifs",
        "smbfs",
        "smb2",
        "afpfs",
        "webdav",
        "davfs",
        "curlfs",
        "sshfs",
        "fuse.sshfs",
        "fuse",
        "s3fs",
        "glusterfs",
        "ceph",
        "9p",
        "9ps",
    }
)
_LOCAL_FSTYPES = frozenset(
    {"apfs", "ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "hfs", "hfsplus", "f2fs"}
)


def _utc_now_iso() -> str:
    return require_utc(SystemClock().now()).isoformat()


def _sqlite_uri(path: Path, params: str) -> str:
    """Build a file URI with the path percent-encoded (RFC 3986)."""

    encoded = (
        path.as_posix()
        .replace("%", "%25")
        .replace("#", "%23")
        .replace("?", "%3f")
        .replace(" ", "%20")
    )
    return f"file:{encoded}?{params}"


def _validate_database_path(path: str | os.PathLike[str]) -> Path:
    """Reject structurally invalid locations before touching SQLite."""

    candidate = Path(path)
    if not candidate.is_absolute():
        raise UnsupportedLocationError(f"database path must be absolute: {path!s}")
    resolved_shape = candidate.resolve(strict=False)
    if resolved_shape.parts[:2] == ("/", "dev"):
        raise UnsupportedLocationError(f"device paths are not supported: {path!s}")
    if candidate.name in ("", ".", ".."):
        raise UnsupportedLocationError(f"invalid database filename: {path!s}")
    parent = candidate.parent
    if not parent.is_dir():
        raise UnsupportedLocationError(
            f"database parent directory does not exist: {parent}"
        )
    if candidate.is_symlink():
        raise UnsupportedLocationError(
            f"database path must not be a symlink: {path!s}"
        )
    if candidate.exists():
        mode = candidate.stat().st_mode
        if not stat.S_ISREG(mode):
            raise UnsupportedLocationError(
                f"database path exists but is not a regular file: {path!s}"
            )
    if not os.access(parent, os.R_OK | os.W_OK | os.X_OK):
        raise UnsupportedLocationError(f"database directory is not usable: {parent}")
    if candidate.exists() and not os.access(candidate, os.R_OK | os.W_OK):
        raise UnsupportedLocationError(
            f"database file is not readable/writable: {path!s}"
        )
    return candidate


def _mount_lines() -> list[str]:
    """OS mount table lines (best effort, empty when unavailable)."""

    for program in ("/sbin/mount", "/bin/mount", "/usr/bin/mount", "mount"):
        try:
            result = subprocess.run(
                [program], capture_output=True, text=True, timeout=5, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout:
            return result.stdout.splitlines()
    try:
        return Path("/proc/mounts").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _unescape_mount_path(token: str) -> str:
    """Undo the octal escapes mount/proc use for whitespace and backslash."""

    for escape, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        token = token.replace(escape, char)
    return token


def _covers(target: str, point: str) -> bool:
    return target == point or target.startswith(point.rstrip("/") + "/") or point == "/"


def _unparsed_candidate_depth(target: str, line: str) -> int:
    """Depth of any path-like candidate inside an unparseable mount line."""

    tokens = line.split()
    best = 0
    for start, token in enumerate(tokens):
        if not token.startswith("/"):
            continue
        candidate = token
        for follow in tokens[start + 1 :]:
            if _covers(target, candidate):
                best = max(best, len(candidate))
            if follow.startswith("(") or follow.endswith(")") or follow == "on":
                break
            candidate = f"{candidate} {follow}"
        if _covers(target, candidate):
            best = max(best, len(candidate))
    return best


def _classify_mount(path: Path, lines: list[str]) -> dict[str, str]:
    """Classify ``path`` against mount table lines."""

    target = str(path)
    best_point: str | None = None
    best_dev = ""
    best_fstype = ""
    best_opts = ""
    unparsed_depth = 0
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        # Util-linux form: "<dev> on <point> type <fstype> (<opts>)".
        match = re.match(r"^(\S+) on (.+?) type (\S+) \((.*)\)\s*$", line)
        if match:
            device = match.group(1)
            point = _unescape_mount_path(match.group(2))
            fstype = match.group(3)
            opts = match.group(4)
        else:
            # MacOS/BSD form: "<dev> on <point> (<opts>)" — the mount point may contain literal spaces, so match it non-greedily up to the options.
            match = re.match(r"^(\S+) on (.+?) \((.*)\)\s*$", line)
            if match:
                device = match.group(1)
                point = _unescape_mount_path(match.group(2))
                opts = match.group(3)
                fstype = opts.split(",")[0].strip()
            else:
                # /proc/mounts form: "<dev> <point> <fstype> <opts> 0 0"
                parts = line.split()
                if len(parts) >= 3 and parts[1] != "on":
                    device = parts[0]
                    point = _unescape_mount_path(parts[1])
                    fstype = parts[2]
                    opts = parts[3] if len(parts) > 3 else ""
                else:
                    unparsed_depth = max(
                        unparsed_depth, _unparsed_candidate_depth(target, line)
                    )
                    continue
        if _covers(target, point) and (best_point is None or len(point) > len(best_point)):
            best_point, best_dev, best_fstype, best_opts = point, device, fstype, opts

    if best_point is None:
        if unparsed_depth:
            return {
                "status": "unknown",
                "method": "mount-table",
                "reason": "unparsed mount entry may cover target; cannot confirm locality",
            }
        return {"status": "unknown", "method": "mount-table", "reason": "no covering mount entry"}
    if best_fstype in _REMOTE_FSTYPES or not best_dev.startswith(("/dev/", "\\Device")):
        return {
            "status": "remote",
            "method": "mount-table",
            "reason": f"mount {best_point} device={best_dev} fstype={best_fstype}",
        }
    if unparsed_depth > len(best_point):
        # A closer mount exists that we could not parse: fail closed.
        return {
            "status": "unknown",
            "method": "mount-table",
            "reason": "unparsed mount entry deeper than best parsed coverage; cannot confirm locality",
        }
    if best_fstype in _LOCAL_FSTYPES and best_dev.startswith(("/dev/", "\\Device")):
        return {"status": "local", "method": "mount-table", "reason": f"mount {best_point} ({best_opts})"}
    return {
        "status": "unknown",
        "method": "mount-table",
        "reason": f"mount {best_point} fstype={best_fstype} not classifiable",
    }


def describe_path_support(
    path: str | os.PathLike[str], *, mount_lines: list[str] | None = None
) -> dict[str, str]:
    """Best-effort local-disk classification (never a locality guarantee)."""

    candidate = Path(path)
    lines = _mount_lines() if mount_lines is None else mount_lines
    if not lines:
        return {"status": "unknown", "method": "none", "reason": "mount table unavailable"}
    return _classify_mount(candidate, lines)


def _ensure_supportable(path: Path, *, allow_unverified_location: bool = False) -> None:
    """Locality gate for write-side opens."""

    support = describe_path_support(path)
    status = support["status"]
    if status == "remote":
        raise UnsupportedLocationError(
            f"network/sync mount detected for {path}: {support['reason']}; "
            "SQLite single-writer databases must live on a local disk (8.2-1)"
        )
    if status == "unknown" and not allow_unverified_location:
        raise UnsupportedLocationError(
            f"cannot verify {path} sits on a local disk ({support['reason']}); "
            "WAL support alone is not locality proof. Pass "
            "allow_unverified_location=True only after an auditable human "
            "confirmation that this location is acceptable."
        )


@contextlib.contextmanager
def _open_read_connection(path: Path) -> Iterator[sqlite3.Connection]:
    """Strict ``mode=ro`` connection — fail closed, no fallback of any kind."""

    try:
        conn = sqlite3.connect(_sqlite_uri(path, "mode=ro"), uri=True)
    except sqlite3.Error as exc:
        raise CorruptDatabaseError(
            f"database cannot be opened strictly read-only (suspected corruption "
            f"or unreadable WAL state); refusing to proceed: {exc}"
        ) from exc
    try:
        yield conn
    finally:
        conn.close()


def _read_user_version(path: Path) -> int:
    with _open_read_connection(path) as conn:
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
        except sqlite3.Error as exc:
            raise CorruptDatabaseError(
                f"database header/version unreadable (suspected corruption): {exc}"
            ) from exc
        return int(row[0]) if row else 0


def _exclusive_create(path: Path) -> int | None:
    """Atomically create ``path`` with O_EXCL; return the open fd, or None."""

    try:
        return os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    except FileExistsError:
        return None
    except OSError as exc:
        raise BackupError(f"cannot create {path}: {exc}") from exc


def _fd_token(fd: int) -> tuple[int, int]:
    """Ownership token ``(st_dev, st_ino)`` for a file this call just created."""

    st = os.fstat(fd)
    return (st.st_dev, st.st_ino)


def _retain_created_file(path: Path, token: tuple[int, int] | None) -> None:
    """Conservatively retain a database or manifest artefact this call created but could not finish — NEVER unlink it."""

    return None


# Test-only seam invoked with ``(src, dst)`` immediately before the page-level copy in:func:`_exclusive_online_copy`; ``None`` in production.
BACKUP_COPY_HOOK: Callable[[sqlite3.Connection, sqlite3.Connection], None] | None = None


def _exclusive_online_copy(
    source: Path,
    target: Path,
    *,
    creation_fd: int,
    expect_sha256: str | None = None,
    expect_version: int | None = None,
) -> str:
    """First-party Online Backup into a caller-provided STAGING inode."""

    source_journal: str | None = None
    source_fd: int | None = None
    try:
        if expect_sha256 is not None:
            try:
                source_fd = os.open(
                    str(source), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                )
            except OSError as exc:
                raise BackupError(
                    f"cannot open verified copy source {source}: {exc}"
                ) from exc
            if _hash_fd(source_fd) != expect_sha256:
                raise BackupError(
                    f"copy source {source} no longer matches the verified digest; "
                    "refusing to copy"
                )
        with _open_read_connection(source) as src_conn:
            if source_fd is not None:
                try:
                    source_path_stat = os.stat(str(source))
                except OSError as exc:
                    raise BackupError(
                        f"verified copy source disappeared before SQLite opened it: {exc}"
                    ) from exc
                source_fd_stat = os.fstat(source_fd)
                if (source_path_stat.st_dev, source_path_stat.st_ino) != (
                    source_fd_stat.st_dev, source_fd_stat.st_ino,
                ):
                    raise BackupError(
                        f"SQLite copy source {source} drifted from the verified inode; "
                        "refusing to copy"
                    )
            if expect_version is not None:
                live_version = int(
                    src_conn.execute("PRAGMA user_version").fetchone()[0]
                )
                if live_version != expect_version:
                    raise BackupError(
                        f"backup source {source} reports user_version {live_version} "
                        f"at copy time but {expect_version} was verified earlier; "
                        "the file behind this path changed, refusing to copy"
                    )
            source_journal = str(
                src_conn.execute("PRAGMA journal_mode").fetchone()[0]
            ).lower()
            try:
                # The destination is our private staged path inside the private 0700 staging dir; public targets are never opened for writing.
                dst_conn = sqlite3.connect(str(target), isolation_level=None)
            except sqlite3.Error as exc:
                raise BackupError(
                    f"cannot open staging destination {target}: {exc}"
                ) from exc
            try:
                hook = BACKUP_COPY_HOOK
                if hook is not None:
                    hook(src_conn, dst_conn)
                src_conn.backup(dst_conn)
                # sqlite3.backup preserves WAL mode in the copied header.
                if source_journal == "wal":
                    journal_row = dst_conn.execute("PRAGMA journal_mode=DELETE").fetchone()
                    if journal_row is None or str(journal_row[0]).lower() != "delete":
                        raise BackupError(
                            "SQLite could not make the staged backup a standalone "
                            "DELETE-journal database"
                        )
            finally:
                # Close BEFORE hashing so every copied page is durable.
                dst_conn.close()
        if source_fd is not None and _hash_fd(source_fd) != expect_sha256:
            raise BackupError(
                f"copy source {source} changed while SQLite copied it; refusing"
            )
    except BaseException as exc:
        # Retain-on-failure: the staging file keeps whatever it received; nothing is deleted, and no public name was ever touched.
        if isinstance(exc, sqlite3.Error):
            raise BackupError(f"online backup into staging failed: {exc}") from exc
        raise
    finally:
        if source_fd is not None:
            os.close(source_fd)
    copied_sha = _hash_fd(creation_fd)
    with contextlib.suppress(OSError):
        os.fsync(creation_fd)
    return copied_sha


def _existing_tables(conn: sqlite3.Connection) -> frozenset[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return frozenset(str(row[0]) for row in rows)


def _existing_tables_safe(conn: sqlite3.Connection) -> frozenset[str]:
    try:
        return _existing_tables(conn)
    except sqlite3.Error as exc:
        raise CorruptDatabaseError(
            f"schema catalog unreadable (suspected corruption): {exc}"
        ) from exc


def _existing_named_objects(
    conn: sqlite3.Connection, type_name: str
) -> frozenset[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ?", (type_name,)
    ).fetchall()
    return frozenset(str(row[0]) for row in rows)


def _existing_objects_safe(
    conn: sqlite3.Connection
) -> tuple[frozenset[str], frozenset[str]]:
    """(triggers, indexes) present in sqlite_master, corruption-hardened."""

    try:
        return (
            _existing_named_objects(conn, "trigger"),
            _existing_named_objects(conn, "index"),
        )
    except sqlite3.Error as exc:
        raise CorruptDatabaseError(
            f"schema catalog unreadable (suspected corruption): {exc}"
        ) from exc


def _assert_writable_version(conn: sqlite3.Connection, stage: str) -> None:
    """Re-check ``user_version`` on an already-open connection."""

    try:
        row = conn.execute("PRAGMA user_version").fetchone()
    except sqlite3.Error as exc:
        raise StorageError(f"schema version unreadable on live connection: {exc}") from exc
    version = int(row[0]) if row else 0
    if version > SCHEMA_VERSION:
        raise SchemaTooNewError(
            f"database schema version {version} is newer than this build "
            f"supports ({SCHEMA_VERSION}); refusing to write ({stage})"
        )


def _migration_record(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    except sqlite3.Error:
        return None
    return int(row[0]) if row and row[0] is not None else None


def _assert_schema_consistent(conn: sqlite3.Connection, stage: str) -> None:
    """Ordinary transactions require a coherent, audited schema."""

    _assert_writable_version(conn, stage)
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version == 0:
        raise StorageError(
            "database is not initialised (user_version=0): the public write "
            "gate never writes to uninitialised databases; run "
            f"teamcraft.migrate_to_head() to publish v1 first ({stage})"
        )
    try:
        tables = _existing_tables(conn)
    except sqlite3.Error as exc:
        raise StorageError(f"schema catalog unreadable on live connection: {exc}") from exc
    missing = _required_tables_for(version) - tables
    if missing:
        raise StorageError(
            f"schema is incomplete for ordinary writes at version {version}, "
            f"missing tables: {sorted(missing)}; run "
            f"teamcraft.migrate_to_head() ({stage})"
        )
    missing_columns = _missing_required_columns(conn, version)
    if missing_columns:
        raise StorageError(
            f"schema is incomplete for ordinary writes at version {version}, "
            f"missing columns: {list(missing_columns)}; run "
            f"teamcraft.migrate_to_head() ({stage})"
        )
    required_triggers, required_indexes = _required_objects_for(version)
    try:
        triggers, indexes = _existing_objects_safe(conn)
    except CorruptDatabaseError as exc:
        raise StorageError(f"{exc} ({stage})") from exc
    missing_objects = (required_triggers - triggers) | (required_indexes - indexes)
    if missing_objects:
        raise StorageError(
            f"schema is incomplete for ordinary writes at version {version}, "
            f"missing integrity objects: {sorted(missing_objects)}; refusing "
            f"to write ({stage})"
        )
    recorded = _migration_record(conn)
    if recorded is None:
        raise StorageError(
            f"schema_migrations carries no record although user_version={version}; "
            f"refusing to write against an unaudited schema ({stage})"
        )
    if recorded != version:
        raise StorageError(
            f"user_version={version} disagrees with schema_migrations "
            f"record {recorded}; refusing to write against an inconsistent "
            f"schema ({stage})"
        )

# SQLite authorizer action codes that never mutate database contents.
_READ_OK_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
)
# Action codes that are refused on every facade channel regardless of the gate depth.
_NEVER_OK_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_ATTACH,
        sqlite3.SQLITE_DETACH,
    }
)
_AUTH_DENIED_MARKERS = (
    "not authorized",
    "authorization denied",
    "attempt to write a readonly database",
)


def _authorization_denied(exc: sqlite3.Error) -> bool:
    text = str(exc).strip().lower()
    return any(marker in text for marker in _AUTH_DENIED_MARKERS)


class _GatedCursor:
    """Controlled cursor facade; the write channel is re-resolved per call."""

    def __init__(self, owner: "TeamCraftConnection") -> None:
        self._owner = owner
        self._cursor: sqlite3.Cursor | None = None

    def execute(self, sql: str, parameters: Any = None) -> "_GatedCursor":
        self._cursor = self._owner._execute(sql, parameters, "cursor.execute")
        return self

    def executemany(self, sql: str, parameters_seq: Any) -> "_GatedCursor":
        self._cursor = self._owner._executemany(
            sql, parameters_seq, "cursor.executemany"
        )
        return self

    def executescript(self, sql: str) -> Any:
        raise WriteOutsideTransactionError(
            "cursor.executescript is not exposed: scripts may write and "
            "implicitly commit (even mid-script), which no per-statement gate "
            "can contain; execute statements individually inside "
            "teamcraft.transaction()"
        )

    def close(self) -> None:
        if self._cursor is not None:
            self._cursor.close()
            self._cursor = None

    def _bound(self) -> sqlite3.Cursor:
        if self._cursor is None:
            raise sqlite3.ProgrammingError(
                "no statement has been executed on this cursor"
            )
        return self._cursor

    def fetchone(self) -> Any:
        return self._bound().fetchone()

    def fetchmany(self, size: int | None = None) -> Any:
        if size is None:
            return self._bound().fetchmany()
        return self._bound().fetchmany(size)

    def fetchall(self) -> Any:
        return self._bound().fetchall()

    def __iter__(self) -> Any:
        return iter(self._bound())

    @property
    def description(self) -> Any:
        return self._bound().description

    @property
    def rowcount(self) -> int:
        return self._bound().rowcount

    @property
    def lastrowid(self) -> Any:
        return self._bound().lastrowid


class TeamCraftConnection:
    """Narrowed public facade: two channels, one SQLite-enforced write gate."""

    def __init__(
        self, rw: sqlite3.Connection, path: str, busy_timeout_ms: int
    ) -> None:
        self._rw = rw
        self.path = path
        self._busy_timeout_ms = busy_timeout_ms
        self._ro: sqlite3.Connection | None = None
        self._write_depth = 0  # Open teamcraft.transaction() gate
        self._internal_depth = 0  # First-party primitives (BEGIN/COMMIT/DDL)
        self._row_factory: Any = None
        rw.set_authorizer(self._authorize)

    # SQLite-enforced boundary
    def _authorize(
        self,
        action: int,
        arg1: Any,
        arg2: Any,
        database: Any,
        trigger: Any,
    ) -> int:
        if action in _NEVER_OK_ACTIONS:
            # ATTACH/DETACH/VACUUM are denied at SQLite's execution boundary on every facade channel, gate open or closed.
            return sqlite3.SQLITE_DENY
        if self._write_depth or self._internal_depth:
            return sqlite3.SQLITE_OK
        if action in _READ_OK_ACTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    def _authorize_ro(
        self,
        action: int,
        arg1: Any,
        arg2: Any,
        database: Any,
        trigger: Any,
    ) -> int:
        """Authorizer for the strict ``mode=ro`` channel."""

        if action in _NEVER_OK_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA:
            return sqlite3.SQLITE_OK
        return self._authorize(action, arg1, arg2, database, trigger)

    @property
    def _gate_open(self) -> bool:
        return self._write_depth > 0

    @contextlib.contextmanager
    def _privileged(self) -> Iterator[None]:
        """First-party primitives only (transaction/migrate internals)."""

        self._internal_depth += 1
        try:
            yield
        finally:
            self._internal_depth -= 1

    def _open_write_gate(self) -> None:
        self._write_depth += 1

    def _close_write_gate(self) -> None:
        self._write_depth = max(0, self._write_depth - 1)

    # Channel routing
    def _read_channel(self) -> sqlite3.Connection:
        if self._ro is None:
            self._ro = sqlite3.connect(
                _sqlite_uri(Path(self.path), "mode=ro"), uri=True
            )
            self._ro.execute(f"PRAGMA busy_timeout={int(self._busy_timeout_ms)}")
            self._ro.execute("PRAGMA foreign_keys=ON")
            # Mode=ro binds the MAIN file only.
            self._ro.set_authorizer(self._authorize_ro)
            if self._row_factory is not None:
                self._ro.row_factory = self._row_factory
        return self._ro

    def _execute(
        self, sql: str, parameters: Any, entrypoint: str
    ) -> sqlite3.Cursor:
        conn = self._rw if self._gate_open else self._read_channel()
        try:
            if parameters is None:
                return conn.execute(sql)
            return conn.execute(sql, parameters)
        except sqlite3.Error as exc:
            if not self._gate_open and _authorization_denied(exc):
                raise WriteOutsideTransactionError(
                    f"{entrypoint}: writes outside teamcraft.transaction() are "
                    "refused at the SQLite execution boundary (the read "
                    "channel is mode=ro and the writable connection denies "
                    f"mutating actions while the gate is closed): {self.path}"
                ) from exc
            raise

    def _executemany(
        self, sql: str, parameters_seq: Any, entrypoint: str
    ) -> sqlite3.Cursor:
        conn = self._rw if self._gate_open else self._read_channel()
        try:
            return conn.executemany(sql, parameters_seq)
        except sqlite3.Error as exc:
            if not self._gate_open and _authorization_denied(exc):
                raise WriteOutsideTransactionError(
                    f"{entrypoint}: writes outside teamcraft.transaction() are "
                    "refused at the SQLite execution boundary (the read "
                    "channel is mode=ro and the writable connection denies "
                    f"mutating actions while the gate is closed): {self.path}"
                ) from exc
            raise

    # Public surface
    def execute(self, sql: str, parameters: Any = None) -> _GatedCursor:
        facade_cursor = _GatedCursor(self)
        facade_cursor._cursor = self._execute(sql, parameters, "execute")
        return facade_cursor

    def executemany(self, sql: str, parameters_seq: Any) -> _GatedCursor:
        facade_cursor = _GatedCursor(self)
        facade_cursor._cursor = self._executemany(
            sql, parameters_seq, "executemany"
        )
        return facade_cursor

    def executescript(self, sql: str) -> Any:
        raise WriteOutsideTransactionError(
            "executescript is not exposed: scripts may write and implicitly "
            "commit (even mid-script), which no per-statement gate can "
            "contain; execute statements individually inside "
            "teamcraft.transaction()"
        )

    def cursor(self) -> _GatedCursor:
        return _GatedCursor(self)

    def backup(self, target: Any = None, **kwargs: Any) -> None:
        raise BackupError(
            "backup() is not exposed on the facade: the SQLite Online Backup "
            "API is page-level and bypasses SQL authorization entirely, so a "
            "public handle could overwrite other databases regardless of the "
            "write gate or schema version (review R6). Use "
            "teamcraft.backup_database()/restore_backup(): they copy into a "
            "private staging file, verify fully, and publish only via "
            "os.link, which can never overwrite an existing target "
            "(review P-fixes 10)"
        )

    def close(self) -> None:
        try:
            self._rw.close()
        finally:
            if self._ro is not None:
                self._ro.close()
                self._ro = None

    def commit(self) -> None:
        raise WriteOutsideTransactionError(
            "commit is not exposed: teamcraft.transaction() owns commit boundaries"
        )

    def rollback(self) -> None:
        raise WriteOutsideTransactionError(
            "rollback is not exposed: teamcraft.transaction() owns commit boundaries"
        )

    @property
    def in_transaction(self) -> bool:
        return bool(self._rw.in_transaction)

    @property
    def total_changes(self) -> int:
        return int(self._rw.total_changes)

    @property
    def isolation_level(self) -> Any:
        return self._rw.isolation_level

    @property
    def row_factory(self) -> Any:
        return self._row_factory

    @row_factory.setter
    def row_factory(self, value: Any) -> None:
        self._row_factory = value
        self._rw.row_factory = value
        if self._ro is not None:
            self._ro.row_factory = value


def _inner_connection(conn: TeamCraftConnection) -> sqlite3.Connection:
    """The underlying writable sqlite connection, first-party internals only."""

    if not isinstance(conn, TeamCraftConnection):
        raise TypeError("expected TeamCraftConnection")
    return conn._rw


def connect(
    path: str | os.PathLike[str],
    *,
    busy_timeout_ms: int = 5000,
    allow_unverified_location: bool = False,
) -> TeamCraftConnection:
    """Open a guarded SQLite connection (WAL is a capability probe, not proof of locality)."""

    resolved = _validate_database_path(path)
    if busy_timeout_ms < 0:
        raise ValueError("busy_timeout_ms must not be negative")
    _ensure_supportable(resolved.parent, allow_unverified_location=allow_unverified_location)
    if resolved.exists():
        version = _read_user_version(resolved)
        if version > SCHEMA_VERSION:
            raise SchemaTooNewError(
                f"database schema version {version} is newer than this build "
                f"supports ({SCHEMA_VERSION}); refusing to write"
            )
    # Creation ownership is decided atomically (O_EXCL) and pinned to the created inode.
    owned_token: tuple[int, int] | None = None
    try:
        creation_fd = os.open(str(resolved), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    except FileExistsError:
        owned_token = None
    except OSError as exc:
        raise UnsupportedLocationError(
            f"cannot create database file {resolved}: {exc}"
        ) from exc
    else:
        owned_token = _fd_token(creation_fd)
        os.close(creation_fd)
    try:
        conn = sqlite3.connect(str(resolved), isolation_level=None)
    except sqlite3.Error as exc:
        _retain_created_file(resolved, owned_token)
        raise StorageError(f"cannot open connection for {resolved}: {exc}") from exc
    try:
        # Layer 2 of the TOCTOU defence: never configure a database that out-grew this build between the ro gate and this open.
        _assert_writable_version(
            conn, "re-checked on the writable connection before persistent pragmas"
        )
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        # Concurrent first-time WAL conversion can surface a transient I/O error to the loser of the race.
        journal: tuple[Any, ...] | None = None
        for attempt in range(10):
            try:
                journal = conn.execute("PRAGMA journal_mode=WAL").fetchone()
                if journal and str(journal[0]).lower() == "wal":
                    break
            except sqlite3.Error:
                journal = None
            time.sleep(0.05 * (attempt + 1))
        if not journal or str(journal[0]).lower() != "wal":
            journal_value = journal[0] if journal else "error"
            raise UnsupportedLocationError(
                f"filesystem does not enable WAL (got journal_mode={journal_value!r}); "
                "network or exotic filesystems are outside the support boundary "
                "(WAL success is capability evidence, not proof of locality)"
            )
        # A newly WAL-enabled connection can have only its -shm sidecar until SQLite performs a database read.
        conn.execute("PRAGMA user_version").fetchone()
        conn.execute("PRAGMA foreign_keys=ON")
    except sqlite3.Error as exc:
        conn.close()
        _retain_created_file(resolved, owned_token)
        raise StorageError(f"cannot initialise connection for {resolved}: {exc}") from exc
    except BaseException:
        # Every non-sqlite exit (SchemaTooNewError, UnsupportedLocationError, KeyboardInterrupt,...) must still release the connection.
        conn.close()
        _retain_created_file(resolved, owned_token)
        raise
    return TeamCraftConnection(conn, str(resolved), busy_timeout_ms)


@contextlib.contextmanager
def transaction(
    conn: TeamCraftConnection, *, immediate: bool = True
) -> Iterator[TeamCraftConnection]:
    """The module's write gate: lock, version re-check, then open the gate."""

    inner = _inner_connection(conn)
    gated = conn
    with gated._privileged():
        inner.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        with gated._privileged():
            stage = (
                "re-checked under the write lock"
                if immediate
                else "re-checked inside the deferred transaction before first write"
            )
            _assert_schema_consistent(inner, stage)
        gated._open_write_gate()
        try:
            yield conn
        finally:
            gated._close_write_gate()
        with gated._privileged():
            inner.execute("COMMIT")
    except BaseException:
        with gated._privileged():
            with contextlib.suppress(sqlite3.Error):
                inner.execute("ROLLBACK")
        raise


@dataclass(frozen=True)
class MigrationReport:
    fresh: bool
    from_version: int
    to_version: int
    applied: tuple[int, ...]


def migrate_to_head(
    path: str | os.PathLike[str],
    *,
    busy_timeout_ms: int = 10000,
    allow_unverified_location: bool = False,
) -> MigrationReport:
    """Create/upgrade to:data:`SCHEMA_VERSION` atomically and concurrently safe."""

    conn = connect(
        path,
        busy_timeout_ms=busy_timeout_ms,
        allow_unverified_location=allow_unverified_location,
    )
    inner = _inner_connection(conn)
    try:
        # Migration primitives (BEGIN, DDL, user_version bump, COMMIT) run as first-party internals.
        with conn._privileged():
            inner.execute("BEGIN IMMEDIATE")
            try:
                _assert_writable_version(
                    inner,
                    "re-checked inside the migration transaction under the write lock",
                )
                user_version = int(inner.execute("PRAGMA user_version").fetchone()[0])
                tables = _existing_tables_safe(inner)
                if user_version > SCHEMA_VERSION:
                    # Defensive: ``connect`` already gates this before any write-capable open; re-asserted under the write lock.
                    raise SchemaTooNewError(
                        f"database schema version {user_version} is newer than "
                        f"this build supports ({SCHEMA_VERSION})"
                    )
                if user_version == SCHEMA_VERSION:
                    missing = _head_tables() - tables
                    missing_columns = _missing_required_columns(inner, user_version)
                    if missing_columns:
                        raise MigrationError(
                            f"user_version={SCHEMA_VERSION} but columns are missing: "
                            f"{list(missing_columns)}; refusing to continue"
                        )
                    if missing:
                        raise MigrationError(
                            f"user_version={SCHEMA_VERSION} but tables are missing: "
                            f"{sorted(missing)}; refusing to continue"
                        )
                    head_triggers, head_indexes = _head_objects()
                    triggers, indexes = _existing_objects_safe(inner)
                    missing_objects = (
                        (head_triggers - triggers) | (head_indexes - indexes)
                    )
                    if missing_objects:
                        raise MigrationError(
                            f"user_version={SCHEMA_VERSION} but integrity "
                            f"objects are missing: {sorted(missing_objects)}; "
                            "refusing to continue"
                        )
                    recorded = inner.execute(
                        "SELECT MAX(version) FROM schema_migrations"
                    ).fetchone()
                    if recorded is None or int(recorded[0]) != SCHEMA_VERSION:
                        raise MigrationError(
                            f"user_version={SCHEMA_VERSION} disagrees with "
                            f"schema_migrations record {recorded!r}"
                        )
                    inner.execute("COMMIT")
                    return MigrationReport(
                        fresh=False,
                        from_version=user_version,
                        to_version=SCHEMA_VERSION,
                        applied=(),
                    )
                if user_version != 0:
                    # Forward-only incremental upgrade.
                    recorded = inner.execute(
                        "SELECT MAX(version) FROM schema_migrations"
                    ).fetchone()
                    if recorded is None or int(recorded[0]) != user_version:
                        raise MigrationError(
                            f"user_version={user_version} disagrees with "
                            f"schema_migrations record {recorded!r}; refusing to "
                            "upgrade an unaudited database"
                        )
                    floor: frozenset[str] = frozenset()
                    for step, step_tables in sorted(_TABLES_BY_VERSION.items()):
                        if step <= user_version:
                            floor = floor | step_tables
                    missing_floor = floor - tables
                    if missing_floor:
                        raise MigrationError(
                            f"cannot upgrade from schema version {user_version}: "
                            f"tables are missing: {sorted(missing_floor)}"
                        )
                    # (too-new schemas were already refused under the write lock above, so here 0 < user_version < SCHEMA_VERSION.)
                    pending: frozenset[str] = frozenset()
                    for step, step_tables in _TABLES_BY_VERSION.items():
                        if user_version < step <= SCHEMA_VERSION:
                            pending = pending | step_tables
                    overlap = pending & tables
                    if overlap:
                        raise MigrationError(
                            f"cannot upgrade from schema version {user_version}: "
                            f"later-step tables already present: {sorted(overlap)}; "
                            "refusing to continue"
                        )
                    # The same half-applied refusal for ADDITIVE COLUMNS (v7/v9/v10/v11/v14/v15 add columns without new tables).
                    column_overlap: set[str] = set()
                    for step, mapping in _COLUMNS_BY_VERSION.items():
                        if not user_version < step <= SCHEMA_VERSION:
                            continue
                        for table, columns in mapping.items():
                            existing_columns = {
                                str(row[1])
                                for row in inner.execute(
                                    f"PRAGMA table_info({table})"
                                ).fetchall()
                            }
                            column_overlap |= {
                                f"{table}.{column}"
                                for column in sorted(columns)
                                if column in existing_columns
                            }
                    if column_overlap:
                        raise MigrationError(
                            f"cannot upgrade from schema version {user_version}: "
                            f"later-step columns already present: "
                            f"{sorted(column_overlap)}; refusing to continue"
                        )
                    applied_upgrade: tuple[int, ...] = ()
                    for version, statements in _MIGRATION_STEPS:
                        if version <= user_version:
                            continue
                        for index, statement in enumerate(statements):
                            inner.execute(statement)
                            hook = MIGRATION_STATEMENT_HOOK
                            if hook is not None:
                                hook(index, statement)
                        inner.execute(
                            "INSERT INTO schema_migrations (version, applied_at)"
                            " VALUES (?, ?)",
                            (version, _utc_now_iso()),
                        )
                        applied_upgrade = applied_upgrade + (version,)
                    inner.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    inner.execute("COMMIT")
                    return MigrationReport(
                        fresh=False,
                        from_version=user_version,
                        to_version=SCHEMA_VERSION,
                        applied=applied_upgrade,
                    )
                if tables:
                    raise MigrationError(
                        "file already contains unversioned tables; refusing to adopt "
                        "an unknown database as v1"
                    )
                applied: tuple[int, ...] = ()
                for version, statements in _MIGRATION_STEPS:
                    for index, statement in enumerate(statements):
                        inner.execute(statement)
                        hook = MIGRATION_STATEMENT_HOOK
                        if hook is not None:
                            hook(index, statement)
                    inner.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _utc_now_iso()),
                    )
                    applied = applied + (version,)
                inner.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                inner.execute("COMMIT")
                return MigrationReport(
                    fresh=True,
                    from_version=0,
                    to_version=SCHEMA_VERSION,
                    applied=applied,
                )
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    inner.execute("ROLLBACK")
                raise
    finally:
        conn.close()


def verify_database(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Read-only inspection used after restore."""

    resolved = _validate_database_path(path)
    if not resolved.exists():
        raise StorageError(f"database does not exist: {resolved}")
    version = _read_user_version(resolved)
    with _open_read_connection(resolved) as conn:
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity = str(row[0]) if row else "unknown"
            tables = _existing_tables_safe(conn)
            triggers, indexes = _existing_objects_safe(conn)
            missing_columns = _missing_required_columns(conn, version)
            missing_head_columns = _missing_required_columns(conn, SCHEMA_VERSION)
        except sqlite3.Error as exc:
            raise CorruptDatabaseError(f"integrity check failed to run: {exc}") from exc
        recorded = _migration_record(conn)
    missing = sorted(_V1_TABLES - tables)
    missing_for_version = sorted(_required_tables_for(version) - tables)
    missing_columns = list(missing_columns)
    required_triggers, required_indexes = _required_objects_for(version)
    missing_triggers = sorted(required_triggers - triggers)
    missing_indexes = sorted(required_indexes - indexes)
    schema_usable = (
        not missing_for_version
        and not missing_columns
        and not missing_triggers
        and not missing_indexes
        and recorded is not None
        and recorded == version
        and 0 <= version <= SCHEMA_VERSION
    )
    ok = integrity == "ok" and 0 <= version <= SCHEMA_VERSION
    # ``at_head`` distinguishes "audited and usable at some historical schema" from "up to date with this build".
    missing_head = sorted(_head_tables() - tables)
    head_triggers, head_indexes = _head_objects()
    missing_head_objects = sorted(
        (head_triggers - triggers) | (head_indexes - indexes)
    )
    at_head = (
        version == SCHEMA_VERSION
        and recorded == SCHEMA_VERSION
        and not missing_head
        and not missing_head_columns
        and not missing_head_objects
    )
    return {
        "ok": ok,
        "integrity": integrity,
        "user_version": version,
        "tables": sorted(tables),
        "missing_tables": missing,
        "missing_version_tables": missing_for_version,
        "missing_version_columns": missing_columns,
        "missing_version_triggers": missing_triggers,
        "missing_version_indexes": missing_indexes,
        "missing_head_tables": missing_head,
        "missing_head_columns": sorted(missing_head_columns),
        "missing_head_objects": missing_head_objects,
        "at_head": at_head,
        "schema_migrations_recorded": recorded,
        "schema_usable": schema_usable,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_fd(fd: int) -> str:
    """SHA-256 of OUR inode's current bytes, read through an open descriptor."""

    digest = hashlib.sha256()
    offset = 0
    while True:
        chunk = os.pread(fd, 1024 * 256, offset)
        if not chunk:
            break
        digest.update(chunk)
        offset += len(chunk)
    return digest.hexdigest()


def _snapshot_versions(path: Path) -> tuple[int, int | None, frozenset[str]]:
    """(user_version, schema_migrations_max, missing_version_required_objects)."""

    with _open_read_connection(path) as conn:
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        tables = _existing_tables_safe(conn)
        triggers, indexes = _existing_objects_safe(conn)
        recorded: int | None = None
        if "schema_migrations" in tables:
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            recorded = int(row[0]) if row and row[0] is not None else None
        # Completeness for the recorded schema version is a hard consistency requirement for any snapshot we would copy or restore.
        missing = _required_tables_for(user_version) - tables
        missing = set(missing) | set(_missing_required_columns(conn, user_version))
        required_triggers, required_indexes = _required_objects_for(user_version)
        missing = missing | (required_triggers - triggers) | (required_indexes - indexes)
    return user_version, recorded, frozenset(missing)


def _assert_restorable_snapshot(
    version: int, recorded: int | None, missing: frozenset[str], *, subject: str
) -> None:
    """Single source of truth for what counts as a restorable snapshot."""

    if missing:
        raise BackupError(
            f"{subject} is incomplete for schema version {version}, missing "
            f"tables or integrity objects: {sorted(missing)}"
        )
    if recorded is None:
        raise BackupError(
            f"{subject} has no schema_migrations record; refusing to use an "
            "unaudited database"
        )
    if version > SCHEMA_VERSION:
        raise SchemaTooNewError(
            f"{subject} user_version {version} is newer than this build supports "
            f"({SCHEMA_VERSION})"
        )
    if recorded != version:
        raise BackupError(
            f"{subject} user_version={version} disagrees with "
            f"schema_migrations={recorded}"
        )


@dataclass(frozen=True)
class BackupResult:
    backup_path: Path
    manifest_path: Path
    sha256: str
    schema_version: int
    generation: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "backup_path": str(self.backup_path),
            "manifest_path": str(self.manifest_path),
            "sha256": self.sha256,
            "schema_version": self.schema_version,
            "generation": self.generation,
        }


def checkpoint_database(
    database_path: str | os.PathLike[str], *, timeout_seconds: float = 5.0,
    allow_unverified_location: bool = False,
) -> tuple[int, int, int]:
    """Checkpoint a WAL database for an explicit runtime replacement."""
    path = _validate_database_path(database_path)
    if not path.exists():
        raise BackupError(f"checkpoint source does not exist: {path}")
    if timeout_seconds <= 0:
        raise ValidationError("checkpoint timeout must be positive")
    _ensure_supportable(path.parent, allow_unverified_location=allow_unverified_location)
    raw: sqlite3.Connection | None = None
    try:
        raw = sqlite3.connect(str(path), timeout=timeout_seconds, isolation_level=None)
        row = raw.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if row is None or len(row) != 3:
            raise BackupError("SQLite returned malformed WAL checkpoint evidence")
        result = tuple(int(value) for value in row)
        if result[0] != 0:
            raise BackupError(
                f"database has active readers or writers; checkpoint refused: {result}"
            )
        return result
    except sqlite3.Error as exc:
        raise BackupError(f"database checkpoint failed: {exc}") from exc
    finally:
        if raw is not None:
            raw.close()


# Fields every restore must find in a backup manifest (audit completeness).
_REQUIRED_MANIFEST_FIELDS = (
    "backup_file",
    "backup_sha256",
    "backup_size_bytes",
    "schema_version",
    "app_version",
    "created_at_utc",
    "origin_database",
    "integrity_check",
    "applicable_generation",
    "tool",
)


def _manifest_integer(
    manifest: dict[str, Any], field: str, *, minimum: int = 0
) -> int:
    """Return a strictly typed manifest integer or fail as backup metadata."""

    value = manifest.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise BackupError(
            f"manifest {field} must be a JSON integer, got {value!r}"
        )
    if value < minimum:
        raise BackupError(
            f"manifest {field} must be at least {minimum}, got {value}"
        )
    return value


# Target-publication mechanism.
TARGET_PUBLICATION_MECHANISM = (
    "verify-in-private-0700-staging + os.link non-overwriting atomic "
    "publish; same-uid-trusted local model (path games out of scope by "
    "declaration); verify-before-publish; retain-never-delete (success "
    "staging retained, zero-copy hard link); retention delete=True "
    "unavailable (dry-run only)"
)

_STAGING_PREFIX = ".tc-staging-"


def _create_staging_dir(parent: Path) -> Path:
    """Create a private 0700 staging directory (same fs as its parent)."""

    for _attempt in range(5):
        candidate = parent / f"{_STAGING_PREFIX}{datetime.now().strftime('%Y%m%dT%H%M%S')}-{os.urandom(4).hex()}"
        try:
            os.mkdir(str(candidate), 0o700)
            return candidate
        except FileExistsError:
            continue
        except OSError as exc:
            raise BackupError(f"cannot create staging directory in {parent}: {exc}") from exc
    raise BackupError(f"cannot allocate a free staging directory in {parent}")


def _write_all(fd: int, payload: bytes) -> None:
    """Write the whole payload through ``fd`` (test seam for crash injection)."""

    written = 0
    while written < len(payload):
        written += os.write(fd, payload[written:])


def _link_publish(staged: Path, dest: Path, *, what: str) -> None:
    """Create ``dest`` atomically as a hard link to the verified staging inode."""

    try:
        os.link(str(staged), str(dest))
    except FileExistsError as exc:
        raise BackupError(
            f"{what} target already exists; refusing to overwrite: {dest}"
        ) from exc
    except OSError as exc:
        raise BackupError(f"failed to publish {what} to {dest}: {exc}") from exc


def _assert_staging_intact(staged: Path, expect_inode: tuple[int, int], *, what: str) -> None:
    """Cheap pre-publish sanity gate: identity and adoption."""

    st = os.stat(str(staged))
    if (st.st_dev, st.st_ino) != expect_inode:
        raise BackupError(
            f"{what} staging path no longer resolves to the verified inode "
            f"(expected {expect_inode}, found {(st.st_dev, st.st_ino)}); "
            "swap detected, refusing to publish (nothing deleted)"
        )
    if st.st_nlink != 1:
        raise BackupError(
            f"{what} staging inode has been adopted (st_nlink={st.st_nlink}); "
            "refusing to publish or destroy it (nothing deleted)"
        )


def _publish_atomically(
    staging_file: Path,
    directory: Path,
    name: str,
    *,
    expect_inode: tuple[int, int],
    expect_sha: str,
    what: str,
) -> None:
    """Atomically publish the fully-written, fully-verified staging file."""

    dest = directory / name
    # Conservative anomaly hygiene: refuse early on swap/adoption/sidecar signs (cheap accident detection under the declared same-uid trust model.
    _assert_staging_intact(staging_file, expect_inode, what=what)
    # Atomic, non-overwriting publication: the bytes were complete and verified in private staging BEFORE any public name exists.
    _link_publish(staging_file, dest, what=what)
    # Post-publish identity proof: anomaly DETECTION only (it can neither revoke the name nor be relied upon to.
    try:
        dir_fd = os.open(str(directory), os.O_RDONLY)
    except OSError as exc:
        raise BackupError(
            f"published {what} cannot be re-verified (directory unreadable); "
            f"failing closed, nothing deleted: {exc}"
        ) from exc
    try:
        try:
            fd = os.open(
                name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=dir_fd
            )
        except OSError as exc:
            raise BackupError(
                f"published {what} vanished or is not a plain file at {dest}; "
                f"failing closed, nothing deleted: {exc}"
            ) from exc
        try:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) != expect_inode:
                raise BackupError(
                    f"published {what} at {dest} is not the verified inode "
                    f"(expected {expect_inode}, found {(st.st_dev, st.st_ino)}); "
                    "post-publish swap detected, failing closed (nothing deleted)"
                )
            if _hash_fd(fd) != expect_sha:
                raise BackupError(
                    f"published {what} at {dest} no longer digests to the "
                    "verified value; post-publish mutation detected, failing "
                    "closed (nothing deleted)"
                )
        finally:
            os.close(fd)
        with contextlib.suppress(OSError):
            os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def backup_database(
    source_path: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    generation: str | None = None,
    app_version: str = APP_VERSION,
    allow_unverified_location: bool = False,
) -> BackupResult:
    """Create a verified SQLite backup via private staging; same-uid processes are trusted (post-publish changes after link remain detectable via digests)."""

    source = _validate_database_path(source_path)
    if not source.exists():
        raise BackupError(f"backup source does not exist: {source}")
    destination_dir = Path(dest_dir)
    if not destination_dir.is_dir():
        raise BackupError(f"backup destination directory missing: {destination_dir}")
    _ensure_supportable(destination_dir, allow_unverified_location=allow_unverified_location)

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    suffix = os.urandom(3).hex()
    backup_path = destination_dir / f"{source.stem}-{stamp}-{suffix}.db"
    manifest_path = backup_path.with_name(backup_path.name + ".manifest.json")
    if backup_path.exists() or manifest_path.exists():
        raise BackupError(f"backup targets unexpectedly exist: {backup_path}")

    db_fd: int | None = None
    try:
        # Acceptance gate first (strict mode=ro, WAL-aware).
        _ensure_supportable(source.parent, allow_unverified_location=allow_unverified_location)
        version, recorded, missing = _snapshot_versions(source)
        _assert_restorable_snapshot(
            version, recorded, missing, subject="backup source"
        )
        staging_dir = _create_staging_dir(destination_dir)
        staged_db = staging_dir / backup_path.name
        staged_manifest = staging_dir / manifest_path.name
        db_fd = os.open(str(staged_db), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        db_inode = _fd_token(db_fd)
        # The copy writes ONLY into this private O_EXCL-created staged file inside the private 0700 staging dir.
        copied_sha = _exclusive_online_copy(source, staged_db, creation_fd=db_fd)
        # Full verification of the standalone STAGED FILE (still private) BEFORE anything is published.
        report = verify_database(staged_db)
        if not (report["ok"] and report["schema_usable"]):
            raise BackupError(f"backup failed verification: {report}")
        integrity = str(report["integrity"])
        staged_version, staged_recorded, staged_missing = _snapshot_versions(staged_db)
        if staged_version != version:
            raise BackupError(
                f"backup snapshot user_version {staged_version} does not match "
                f"the source snapshot version {version}; refusing"
            )
        _assert_restorable_snapshot(
            staged_version, staged_recorded, staged_missing,
            subject="backup snapshot",
        )
        manifest = {
            "backup_file": backup_path.name,
            "backup_sha256": copied_sha,
            "backup_size_bytes": os.fstat(db_fd).st_size,
            "schema_version": version,
            "app_version": app_version,
            "created_at_utc": _utc_now_iso(),
            "origin_database": source.name,
            "integrity_check": integrity,
            "applicable_generation": generation,
            "tool": "teamcraft.storage",
        }
        # Publish atomically: the verified staging inode was written completely BEFORE any public name exists.
        _publish_atomically(
            staged_db,
            destination_dir,
            backup_path.name,
            expect_inode=db_inode,
            expect_sha=copied_sha,
            what="backup database",
        )
        payload = (
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        ).encode("utf-8")
        # The manifest is fully written and digest-proven inside our private staging directory first, then link-published the same way.
        staged_manifest_fd = os.open(
            str(staged_manifest), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600
        )
        try:
            _write_all(staged_manifest_fd, payload)
            os.fsync(staged_manifest_fd)
            manifest_inode = _fd_token(staged_manifest_fd)
            manifest_digest = _hash_fd(staged_manifest_fd)
            if manifest_digest != hashlib.sha256(payload).hexdigest():
                raise BackupError(
                    "staged manifest bytes do not digest to the payload we "
                    "built; failing closed before publishing (nothing deleted)"
                )
            _publish_atomically(
                staged_manifest,
                destination_dir,
                manifest_path.name,
                expect_inode=manifest_inode,
                expect_sha=manifest_digest,
                what="backup manifest",
            )
        finally:
            os.close(staged_manifest_fd)
    except BaseException:
        # Failure policy: NOTHING is deleted and nothing is truncated.
        raise
    finally:
        if db_fd is not None:
            with contextlib.suppress(OSError):
                os.close(db_fd)
    return BackupResult(
        backup_path=backup_path,
        manifest_path=manifest_path,
        sha256=copied_sha,
        schema_version=version,
        generation=generation,
    )


@dataclass(frozen=True)
class RestoreResult:
    restored_path: Path
    schema_version: int
    integrity: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "restored_path": str(self.restored_path),
            "schema_version": self.schema_version,
            "integrity": self.integrity,
        }


def restore_backup(
    backup_path: str | os.PathLike[str],
    dest_path: str | os.PathLike[str],
    *,
    require_manifest: bool = True,
    allow_unverified_location: bool = False,
) -> RestoreResult:
    """Restore a manifest-verified backup via non-overwriting publish; same-uid processes are trusted (changes after restore remain detectable via digests)."""


    backup = _validate_database_path(backup_path)
    if not backup.exists():
        raise BackupError(f"backup does not exist: {backup}")
    dest = _validate_database_path(dest_path)
    if dest.exists():
        raise BackupError(f"refusing to overwrite existing database: {dest}")
    _ensure_supportable(dest.parent, allow_unverified_location=allow_unverified_location)

    manifest_path = backup.with_name(backup.name + ".manifest.json")
    manifest: dict[str, Any] | None = None
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BackupError(f"manifest unreadable: {exc}") from exc
        if not isinstance(manifest, dict):
            raise BackupError("manifest root must be a JSON object")
    elif require_manifest:
        raise BackupError(f"manifest missing next to backup: {manifest_path.name}")

    if manifest is not None:
        missing_fields = [field for field in _REQUIRED_MANIFEST_FIELDS if field not in manifest]
        if missing_fields:
            raise BackupError(
                f"manifest is missing required fields: {sorted(missing_fields)}"
            )
        if manifest.get("backup_file") != backup.name:
            raise BackupError(
                f"manifest backup_file {manifest.get('backup_file')!r} does not "
                f"match backup {backup.name!r}"
            )
        # Bind through a NOFOLLOW read fd.
        bfd = os.open(str(backup), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            expected_size = _manifest_integer(manifest, "backup_size_bytes")
            if expected_size != os.fstat(bfd).st_size:
                raise BackupError("manifest size does not match backup file")
            if _hash_fd(bfd) != manifest.get("backup_sha256"):
                raise BackupError("manifest digest does not match backup file")
        finally:
            os.close(bfd)
        if str(manifest.get("integrity_check")) != "ok":
            raise BackupError(
                f"manifest integrity_check is {manifest.get('integrity_check')!r}, "
                "not 'ok'"
            )

    snapshot_user_version, snapshot_recorded, missing = _snapshot_versions(backup)
    # Identical predicate set that backup_database applied before shipping this snapshot.
    _assert_restorable_snapshot(
        snapshot_user_version,
        snapshot_recorded,
        missing,
        subject="backup snapshot",
    )
    if manifest is not None:
        manifest_version = _manifest_integer(manifest, "schema_version")
        if manifest_version > SCHEMA_VERSION:
            raise BackupError(
                f"manifest schema_version {manifest_version} is newer than this "
                f"build supports ({SCHEMA_VERSION})"
            )
        if manifest_version != snapshot_user_version:
            raise BackupError(
                f"manifest schema_version {manifest_version!r} does not match the "
                f"backup snapshot user_version {snapshot_user_version}"
            )

    integrity = "unknown"
    bound_sha: str | None = None
    if manifest is not None:
        bound_sha = str(manifest.get("backup_sha256"))
    dest_fd: int | None = None
    try:
        staging_dir = _create_staging_dir(dest.parent)
        staged_dest = staging_dir / dest.name
        dest_fd = os.open(str(staged_dest), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        dest_inode = _fd_token(dest_fd)
        copied_sha = _exclusive_online_copy(
            backup,
            staged_dest,
            creation_fd=dest_fd,
            expect_sha256=bound_sha,
            expect_version=snapshot_user_version,
        )
        # Full verification of the STAGED destination (still private) before publication.
        report = verify_database(staged_dest)
        if not (report["ok"] and report["schema_usable"]):
            raise BackupError(f"restore failed verification: {report}")
        integrity = str(report["integrity"])
        staged_version, staged_recorded, staged_missing = _snapshot_versions(staged_dest)
        if staged_version != snapshot_user_version:
            raise BackupError(
                f"restored database user_version {staged_version} does not "
                f"match the verified backup snapshot version "
                f"{snapshot_user_version}; refusing"
            )
        _assert_restorable_snapshot(
            staged_version, staged_recorded, staged_missing,
            subject="restored database",
        )
        # Publish atomically: the staged destination holds the complete verified bytes before any public name exists.
        _publish_atomically(
            staged_dest,
            dest.parent,
            dest.name,
            expect_inode=dest_inode,
            expect_sha=copied_sha,
            what="restore destination",
        )
    except BaseException:
        # Failure policy: NOTHING is deleted and nothing is truncated.
        raise
    finally:
        if dest_fd is not None:
            with contextlib.suppress(OSError):
                os.close(dest_fd)
    return RestoreResult(
        restored_path=dest,
        schema_version=int(snapshot_user_version),
        integrity=integrity,
    )


def plan_retention(
    backup_dir: str | os.PathLike[str],
    *,
    keep_last: int | None = None,
    older_than_days: int | None = None,
    delete: bool = False,
) -> list[Path]:
    """Dry-run backup retention planner; delete=True is always refused."""

    directory = Path(backup_dir)
    if not directory.is_dir():
        raise BackupError(f"backup directory missing: {directory}")
    if keep_last is None and older_than_days is None:
        raise ValueError("plan_retention requires keep_last and/or older_than_days")
    # Negative retention knobs are always nonsense (keep_last=-1 would select EVERY entry).
    if isinstance(keep_last, bool) or (keep_last is not None and keep_last < 0):
        raise ValueError(f"keep_last must be a non-negative integer, got {keep_last!r}")
    if isinstance(older_than_days, bool) or (
        older_than_days is not None and older_than_days < 0
    ):
        raise ValueError(
            f"older_than_days must be a non-negative integer, got {older_than_days!r}"
        )

    entries: list[tuple[str, Path, Path]] = []
    for backup_file in sorted(directory.glob("*.db")):
        manifest_path = backup_file.with_name(backup_file.name + ".manifest.json")
        if not manifest_path.is_file():
            continue  # Unknown provenance: never touch
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict):
            continue
        if manifest.get("protect") is True:
            continue
        if manifest.get("applicable_generation") in (None, ""):
            continue  # Generation-unknown recovery evidence: never auto-delete
        if manifest.get("backup_file") != backup_file.name:
            continue  # Manifest does not describe this file: conservative skip
        entries.append((str(manifest.get("created_at_utc", "")), backup_file, manifest_path))
    entries.sort(key=lambda item: item[0])

    selected: list[tuple[str, Path, Path]] = []
    if keep_last is not None and len(entries) > keep_last:
        selected.extend(entries[: len(entries) - keep_last])
    if older_than_days is not None:
        cutoff = datetime.now().timestamp() - older_than_days * 86400
        chosen_paths = {entry[1] for entry in selected}
        for entry in entries:
            if entry[1] in chosen_paths:
                continue
            try:
                when = datetime.fromisoformat(entry[0]).timestamp()
            except (TypeError, ValueError):
                continue  # Unparseable timestamp: conservative, keep it
            if when < cutoff:
                selected.append(entry)
                chosen_paths.add(entry[1])

    seen: set[Path] = set()
    unique = [entry[1] for entry in selected if not (entry[1] in seen or seen.add(entry[1]))]

    # Actual deletion is refused: "verify everything, then unlink" is not atomic against cross-process races.
    if delete:
        raise BackupError(
            "plan_retention(delete=True) is refused: check-then-unlink cannot "
            "be made atomic against cross-process replacement, so real "
            "deletion stays disabled (fail closed) until the retention "
            "protocol can prove ownership at removal time (M1-06). Call with "
            "delete=False for the dry-run selection"
        )
    return unique
