"""Intelligent lead assignment, rep workload, and SciPy batch optimizer routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AssignmentHistory, Lead, SalesRepresentative, User
from app.services.assignment_service import (
    assign_lead_to_rep,
    batch_optimize_assignments,
    evaluate_lead_assignment,
)
from app.services.auth_service import get_authorized_lead, get_current_user, require_manager

router = APIRouter(prefix="/api/assignment", tags=["Assignment"])


class AssignLeadRequest(BaseModel):
    rep_id: str
    override_reason: str | None = None


class BatchOptimizeRequest(BaseModel):
    lead_ids: list[str] | None = None
    limit: int = 50


class RepUpdateRequest(BaseModel):
    availability_status: str | None = None
    max_active_leads: int | None = None


@router.get("/leads/{lead_id}/evaluate")
def evaluate_assignment(
    lead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    return evaluate_lead_assignment(lead, db)


@router.post("/leads/{lead_id}/assign")
def assign_lead(
    lead_id: str,
    payload: AssignLeadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    lead = db.query(Lead).filter(Lead.lead_id == lead_id).first()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    try:
        return assign_lead_to_rep(
            lead=lead,
            chosen_rep_id=payload.rep_id,
            actor_username=current_user.username,
            actor_role=current_user.role,
            db=db,
            override_reason=payload.override_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/batch-optimize")
def batch_optimize(
    payload: BatchOptimizeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    return batch_optimize_assignments(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        lead_ids=payload.lead_ids,
        limit=payload.limit,
    )


@router.get("/reps")
def list_reps(
    territory: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    query = db.query(SalesRepresentative)
    if territory:
        query = query.filter(SalesRepresentative.territory == territory)
    reps = query.order_by(SalesRepresentative.territory.asc(), SalesRepresentative.rep_id.asc()).all()
    return {
        "reps": [
            {
                "rep_id": r.rep_id,
                "representative_name": r.representative_name,
                "territory": r.territory,
                "base_city": r.base_city,
                "specializations": r.specializations,
                "segment_expertise": r.segment_expertise,
                "current_open_leads": r.current_open_leads,
                "max_active_leads": r.max_active_leads,
                "utilization_pct": round(100.0 * r.current_open_leads / max(1, r.max_active_leads), 1),
                "availability_status": r.availability_status,
                "historical_conversion_rate_pct": r.historical_conversion_rate_pct,
            }
            for r in reps
        ]
    }


@router.patch("/reps/{rep_id}")
def update_rep(
    rep_id: str,
    payload: RepUpdateRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    rep = db.query(SalesRepresentative).filter(SalesRepresentative.rep_id == rep_id).first()
    if rep is None:
        raise HTTPException(status_code=404, detail="Sales representative not found.")
    if payload.availability_status:
        rep.availability_status = payload.availability_status
    if payload.max_active_leads is not None:
        rep.max_active_leads = max(1, payload.max_active_leads)
    db.commit()
    return {"rep_id": rep.rep_id, "availability_status": rep.availability_status, "max_active_leads": rep.max_active_leads}


@router.get("/history")
def assignment_history(
    limit: int = 40,
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    rows = (
        db.query(AssignmentHistory)
        .order_by(AssignmentHistory.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "history": [
            {
                "id": h.id,
                "lead_id": h.lead_id,
                "recommended_rep_id": h.recommended_rep_id,
                "chosen_rep_id": h.chosen_rep_id,
                "is_override": h.is_override,
                "override_reason": h.override_reason,
                "feedback_status": h.feedback_status,
                "breakdown": json.loads(h.breakdown_json or "{}"),
                "decided_by": h.decided_by,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in rows
        ]
    }
