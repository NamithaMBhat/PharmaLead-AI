"""DPDP Act 2023 & UCPMP 2024 Compliance Guardrail routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, ComplianceCheckLog, Lead, User
from app.services.auth_service import (
    get_authorized_lead,
    get_current_user,
    require_compliance_or_manager,
)
from app.services.compliance_service import (
    DPDP_RIGHTS_SUMMARY,
    erase_lead_pii,
    evaluate_outreach_compliance,
)

router = APIRouter(prefix="/api/compliance", tags=["Compliance"])


class CheckDraftRequest(BaseModel):
    lead_id: str
    channel: str = "Email"
    draft_text: str


@router.get("/summary")
def compliance_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Lead).filter(Lead.is_merged.is_(False))
    if current_user.role == "rep":
        query = query.filter(Lead.assigned_rep_id == current_user.rep_id)

    consent_rows = query.with_entities(Lead.consent_status, func.count(Lead.lead_id)).group_by(Lead.consent_status).all()
    consent_counts = {k or "Unknown": v for k, v in consent_rows}
    erased_count = query.filter(Lead.is_erased.is_(True)).count()

    log_q = db.query(ComplianceCheckLog)
    if current_user.role == "rep":
        log_q = log_q.filter(ComplianceCheckLog.checked_by == current_user.username)
    recent_logs = log_q.order_by(ComplianceCheckLog.created_at.desc()).limit(25).all()

    return {
        "consent_counts": consent_counts,
        "erased_count": erased_count,
        "principles": DPDP_RIGHTS_SUMMARY,
        "recent_checks": [
            {
                "id": cl.id,
                "lead_id": cl.lead_id,
                "checked_by": cl.checked_by,
                "channel": cl.channel,
                "consent_status": cl.consent_status,
                "verdict": cl.verdict,
                "flags": json.loads(cl.flags_json or "[]"),
                "draft_preview": cl.draft_text[:180],
                "created_at": cl.created_at.isoformat() if cl.created_at else None,
            }
            for cl in recent_logs
        ],
    }


@router.post("/check-draft")
def check_draft(
    payload: CheckDraftRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, payload.lead_id, current_user)
    res = evaluate_outreach_compliance(
        lead=lead,
        draft_text=payload.draft_text,
        channel=payload.channel,
        actor_username=current_user.username,
        db=db,
        persist_log=True,
    )
    db.commit()
    return res


@router.post("/leads/{lead_id}/erasure")
def right_to_erasure(
    lead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_compliance_or_manager),
):
    lead = db.query(Lead).filter(Lead.lead_id == lead_id).first()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    updated = erase_lead_pii(lead, current_user.username, current_user.role, db)
    return {"lead_id": updated.lead_id, "is_erased": updated.is_erased, "consent_status": updated.consent_status}


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = 60,
    db: Session = Depends(get_db),
    _user: User = Depends(require_compliance_or_manager),
):
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()
    return {
        "logs": [
            {
                "id": lg.id,
                "actor_username": lg.actor_username,
                "actor_role": lg.actor_role,
                "action": lg.action,
                "entity_type": lg.entity_type,
                "entity_id": lg.entity_id,
                "old_value": lg.old_value_json,
                "new_value": lg.new_value_json,
                "created_at": lg.created_at.isoformat() if lg.created_at else None,
            }
            for lg in logs
        ]
    }
