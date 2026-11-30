"""Append-only audit logging service."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def _serialize(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val
    return json.dumps(val, default=str, ensure_ascii=False)


def log_audit(
    db: Session,
    actor_username: str,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    old_value: Any = None,
    new_value: Any = None,
) -> AuditLog:
    """Write an immutable audit entry (caller commits)."""
    entry = AuditLog(
        actor_username=actor_username,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_value_json=_serialize(old_value),
        new_value_json=_serialize(new_value),
    )
    db.add(entry)
    return entry
