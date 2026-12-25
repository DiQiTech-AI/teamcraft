"""Project milestone plan stored in the durable event ledger.

The v17 runtime remains wire-compatible with the old console. Milestone
events are an additive projection on the append-only event stream, so plan
changes are immediately visible to SSE consumers.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from . import events
from .clock import Clock
from .errors import ConflictError, NotFoundError, ValidationError
from .ids import DEFAULT_ID_FACTORY, IdFactory, require_entity_id
from .storage import TeamCraftConnection

MILESTONE_STATUSES = frozenset({"planned", "active", "blocked", "completed"})


@dataclass(frozen=True)
class ProjectMilestone:
    id: str
    project_id: str
    title: str
    description: str
    status: str
    position: int
    created_at: str
    updated_at: str
    task_ids: tuple[str, ...] = ()


def _payload(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def create_milestone(conn: TeamCraftConnection, project_id: str, title: str, *,
                     description: str = "", status: str = "planned", position: int = 0,
                     id_factory: IdFactory | None = None, clock: Clock | None = None) -> ProjectMilestone:
    project_id = require_entity_id(project_id)
    if not isinstance(title, str) or not title.strip(): raise ValidationError("milestone title must not be blank")
    if status not in MILESTONE_STATUSES: raise ValidationError("unknown milestone status")
    if isinstance(position, bool) or not isinstance(position, int) or position < 0: raise ValidationError("milestone position must be a non-negative integer")
    if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise NotFoundError(f"project not found: {project_id}")
    milestone_id = str((id_factory or DEFAULT_ID_FACTORY).new("milestone"))
    event = events.append_event(conn, "project.milestone.created", project_id=project_id, payload_json=_payload({
        "milestone_id": milestone_id, "title": title.strip(), "description": description,
        "status": status, "position": position,
    }), clock=clock)
    return ProjectMilestone(milestone_id, project_id, title.strip(), description, status, position, event.occurred_at, event.occurred_at)


def require_milestone(conn: TeamCraftConnection, project_id: str, milestone_id: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM events WHERE project_id=? AND kind='project.milestone.created'"
        " AND json_extract(payload_json,'$.milestone_id')=? LIMIT 1",
        (require_entity_id(project_id), require_entity_id(milestone_id)),
    ).fetchone()
    if row is None:
        raise NotFoundError("milestone not found")


def update_milestone(conn: TeamCraftConnection, project_id: str, milestone_id: str, *,
                     title: str | None = None, description: str | None = None,
                     status: str | None = None, position: int | None = None,
                     clock: Clock | None = None) -> None:
    require_milestone(conn, project_id, milestone_id)
    if status is not None and status not in MILESTONE_STATUSES: raise ValidationError("unknown milestone status")
    if title is not None and not title.strip(): raise ValidationError("milestone title must not be blank")
    if position is not None and (isinstance(position, bool) or not isinstance(position, int) or position < 0): raise ValidationError("milestone position must be a non-negative integer")
    changes = {
        key: (value.strip() if key == "title" and isinstance(value, str) else value)
        for key, value in {"title": title, "description": description, "status": status, "position": position}.items()
        if value is not None
    }
    if not changes: raise ValidationError("at least one milestone field is required")
    events.append_event(conn, "project.milestone.updated", project_id=require_entity_id(project_id), payload_json=_payload({"milestone_id": require_entity_id(milestone_id), **changes}), clock=clock)


def _fold_milestones(
    conn: TeamCraftConnection, project_id: str
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Fold immutable milestone events into stage dicts and task assignments."""
    project_id = require_entity_id(project_id)
    rows = conn.execute(
        "SELECT kind, task_id, payload_json, occurred_at FROM events"
        " WHERE project_id = ? AND kind LIKE 'project.milestone.%' ORDER BY seq",
        (project_id,),
    ).fetchall()
    stages: dict[str, dict[str, Any]] = {}
    assignments: dict[str, str] = {}
    for kind, task_id, raw, occurred_at in rows:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            continue
        milestone_id = payload.get("milestone_id")
        if not isinstance(milestone_id, str):
            continue
        if kind == "project.milestone.created":
            stages[milestone_id] = {
                "id": milestone_id, "project_id": project_id,
                "title": payload["title"], "description": payload.get("description", ""),
                "position": payload.get("position", 0), "status": payload.get("status", "planned"),
                "created_at": occurred_at, "updated_at": occurred_at,
            }
        elif milestone_id in stages:
            if kind == "project.milestone.updated":
                for field in ("title", "description", "status", "position"):
                    if field in payload:
                        stages[milestone_id][field] = payload[field]
                stages[milestone_id]["updated_at"] = occurred_at
            elif kind == "project.milestone.task_assigned" and task_id:
                assignments[task_id] = milestone_id
            elif kind == "project.milestone.task_unassigned" and task_id:
                if assignments.get(task_id) == milestone_id:
                    assignments.pop(task_id, None)
    return stages, assignments


def current_task_milestone(conn: TeamCraftConnection, project_id: str, task_id: str) -> str | None:
    """Return the milestone_id currently assigned to task_id, or None."""
    project_id = require_entity_id(project_id)
    task_id = require_entity_id(task_id)
    _, assignments = _fold_milestones(conn, project_id)
    return assignments.get(task_id)


def assign_task(conn: TeamCraftConnection, project_id: str, milestone_id: str, task_id: str, *, clock: Clock | None = None) -> None:
    project_id, milestone_id, task_id = require_entity_id(project_id), require_entity_id(milestone_id), require_entity_id(task_id)
    require_milestone(conn, project_id, milestone_id)
    task = conn.execute("SELECT project_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None: raise NotFoundError(f"task not found: {task_id}")
    if str(task[0]) != project_id: raise ValidationError("task and milestone must belong to the same project")
    if current_task_milestone(conn, project_id, task_id) == milestone_id:
        return
    events.append_event(conn, "project.milestone.task_assigned", project_id=project_id, task_id=task_id, payload_json=_payload({"milestone_id": milestone_id}), clock=clock)


def unassign_task(conn: TeamCraftConnection, project_id: str, milestone_id: str, task_id: str, *, clock: Clock | None = None) -> bool:
    """Unassign a task from its current milestone.

    Returns True if an unassignment event was appended, False if the task was
    already unassigned (idempotent no-op). Raises ConflictError if the task is
    currently assigned to a different milestone.
    """
    project_id, milestone_id, task_id = require_entity_id(project_id), require_entity_id(milestone_id), require_entity_id(task_id)
    require_milestone(conn, project_id, milestone_id)
    task = conn.execute("SELECT project_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None: raise NotFoundError(f"task not found: {task_id}")
    if str(task[0]) != project_id: raise ValidationError("task and milestone must belong to the same project")
    current = current_task_milestone(conn, project_id, task_id)
    if current is None:
        return False
    if current != milestone_id:
        raise ConflictError(f"task {task_id} is assigned to milestone {current}, not {milestone_id}")
    events.append_event(conn, "project.milestone.task_unassigned", project_id=project_id, task_id=task_id, payload_json=_payload({"milestone_id": milestone_id}), clock=clock)
    return True


def project_milestones(conn: TeamCraftConnection, project_id: str) -> list[ProjectMilestone]:
    """Fold immutable plan events into the current project plan."""
    stages, assignments = _fold_milestones(conn, project_id)
    tasks_by_stage: dict[str, list[str]] = {key: [] for key in stages}
    for task_id, stage_id in assignments.items():
        if stage_id in tasks_by_stage:
            tasks_by_stage[stage_id].append(task_id)
    plan = sorted(stages.values(), key=lambda item: (item["position"], item["created_at"], item["id"]))
    return [ProjectMilestone(**stage, task_ids=tuple(tasks_by_stage[stage["id"]])) for stage in plan]
