"""Configurable business rules, scoring weights, and model retraining routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.services.audit import log_audit
from app.services.auth_service import require_manager
from app.services.scoring_service import rescore_all_leads
from app.services.settings_service import get_all_settings, get_setting, update_setting

router = APIRouter(prefix="/api/settings", tags=["Settings & Rules"])


class SettingUpdateRequest(BaseModel):
    value: dict[str, Any]


@router.get("")
def read_settings(
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    return {"settings": get_all_settings(db)}


@router.put("/{key}")
def save_setting(
    key: str,
    payload: SettingUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    old_val = get_setting(db, key)
    updated = update_setting(db, key, payload.value, current_user.username)
    log_audit(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        action="update_setting",
        entity_type="setting",
        entity_id=key,
        old_value=old_val,
        new_value=updated,
    )
    db.commit()
    rescore_res = rescore_all_leads(db, retrain=False) if key == "scoring_weights" else None
    return {"key": key, "value": updated, "rescore": rescore_res}


@router.post("/rescore")
def rescore_all(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    res = rescore_all_leads(db, retrain=True)
    log_audit(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        action="rescore_all_leads",
        entity_type="ml_model",
        new_value=res,
    )
    db.commit()
    return res
