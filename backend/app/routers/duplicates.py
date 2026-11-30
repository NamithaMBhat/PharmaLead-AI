"""Duplicate detection & golden-record merge routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import DuplicateCandidate, Lead, User
from app.services.auth_service import require_manager
from app.services.dedupe_service import resolve_duplicate_candidate, scan_duplicates_for_all_leads

router = APIRouter(prefix="/api/duplicates", tags=["Duplicates"])


class ResolveDuplicateRequest(BaseModel):
    action: str  # Merged | Keep both | Not a duplicate
    primary_lead_id: str | None = None


def _snap(ld: Lead | None) -> dict | None:
    if ld is None:
        return None
    return {
        "lead_id": ld.lead_id,
        "organization_name": ld.organization_name,
        "organization_type": ld.organization_type,
        "city": ld.city,
        "territory": ld.territory,
        "contact_person": ld.contact_person,
        "email": ld.email,
        "phone": ld.phone,
        "product_interest": ld.product_interest,
        "therapeutic_area": ld.therapeutic_area,
        "blended_score": ld.blended_score,
        "assigned_rep_id": ld.assigned_rep_id,
        "consent_status": ld.consent_status,
        "estimated_annual_business_potential_inr": ld.estimated_annual_business_potential_inr,
    }


@router.get("")
def list_duplicates(
    status: str = "Pending",
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    query = db.query(DuplicateCandidate)
    if status != "All":
        query = query.filter(DuplicateCandidate.status == status)
    cands = query.order_by(DuplicateCandidate.confidence_score.desc()).limit(100).all()
    items = []
    for c in cands:
        l1 = db.query(Lead).filter(Lead.lead_id == c.lead_id_1).first()
        l2 = db.query(Lead).filter(Lead.lead_id == c.lead_id_2).first()
        items.append(
            {
                "id": c.id,
                "confidence_score": c.confidence_score,
                "reasons": json.loads(c.reasons_json or "[]"),
                "status": c.status,
                "primary_lead_id": c.primary_lead_id,
                "lead_1": _snap(l1),
                "lead_2": _snap(l2),
            }
        )
    return {"total": len(items), "items": items}


@router.post("/scan")
def rescan_duplicates(
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    return scan_duplicates_for_all_leads(db)


@router.post("/{candidate_id}/resolve")
def resolve_duplicate(
    candidate_id: int,
    payload: ResolveDuplicateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    cand = db.query(DuplicateCandidate).filter(DuplicateCandidate.id == candidate_id).first()
    if cand is None:
        raise HTTPException(status_code=404, detail="Duplicate candidate not found.")
    if payload.action not in {"Merged", "Keep both", "Not a duplicate"}:
        raise HTTPException(status_code=400, detail="Invalid resolution action.")
    return resolve_duplicate_candidate(
        candidate=cand,
        action=payload.action,
        primary_lead_id=payload.primary_lead_id,
        actor_username=current_user.username,
        actor_role=current_user.role,
        db=db,
    )
