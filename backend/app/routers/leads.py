"""Lead capture, multimodal NLP parsing, enrichment, and interaction routes."""

from __future__ import annotations

from datetime import timedelta
import json
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Alert,
    ComplianceCheckLog,
    EnrichmentSuggestion,
    Interaction,
    Lead,
    Product,
    SalesRepresentative,
    Territory,
    User,
)
from app.services.audit import log_audit
from app.services.auth_service import get_authorized_lead, get_current_user
from app.services.dedupe_service import detect_duplicates_for_lead
from app.services.enrichment_service import apply_enrichment_to_lead, parse_multimodal_text
from app.services.scoring_service import score_single_lead
from app.services.seed_service import _next_lead_id, import_uploaded_file
from app.services.stalled_service import evaluate_lead_stall

router = APIRouter(prefix="/api/leads", tags=["Leads"])


def _safe_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _serialize_lead(ld: Lead, rep_map: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "lead_id": ld.lead_id,
        "organization_name": ld.organization_name,
        "organization_type": ld.organization_type,
        "city": ld.city,
        "territory": ld.territory,
        "state": ld.state,
        "country": ld.country,
        "pincode": ld.pincode,
        "contact_person": ld.contact_person,
        "contact_role": ld.contact_role,
        "email": ld.email,
        "phone": ld.phone,
        "preferred_channel": ld.preferred_channel,
        "lead_source": ld.lead_source,
        "source_campaign": ld.source_campaign,
        "product_interest": ld.product_interest,
        "therapeutic_area": ld.therapeutic_area,
        "estimated_annual_business_potential_inr": ld.estimated_annual_business_potential_inr,
        "website_visits": ld.website_visits,
        "webinar_attendance_count": ld.webinar_attendance_count,
        "demo_requested": ld.demo_requested,
        "quotation_requested": ld.quotation_requested,
        "historical_interaction_count": ld.historical_interaction_count,
        "inquiry_message": ld.inquiry_message,
        "opportunity_stage": ld.opportunity_stage,
        "lead_created_date": ld.lead_created_date,
        "last_interaction_date": ld.last_interaction_date,
        "follow_up_due_date": ld.follow_up_due_date,
        "closed_date": ld.closed_date,
        "consent_status": ld.consent_status,
        "consent_date": ld.consent_date,
        "completeness_status": ld.completeness_status,
        "missing_fields": _safe_json(ld.missing_fields_json, []),
        "rule_score": ld.rule_score,
        "ml_conversion_probability": ld.ml_conversion_probability,
        "blended_score": ld.blended_score,
        "priority_category": ld.priority_category,
        "qualification_status": ld.qualification_status,
        "score_breakdown": _safe_json(ld.score_breakdown_json, []),
        "shap_reasons": _safe_json(ld.shap_reasons_json, []),
        "explainability_summary": ld.explainability_summary,
        "assigned_rep_id": ld.assigned_rep_id,
        "assigned_rep_name": rep_map.get(ld.assigned_rep_id or "", None) if rep_map else None,
        "recommended_rep_id": ld.recommended_rep_id,
        "assignment_status": ld.assignment_status,
        "is_overdue": ld.is_overdue,
        "days_overdue": ld.days_overdue,
        "is_stalled": ld.is_stalled,
        "days_inactive": ld.days_inactive,
        "is_escalated": ld.is_escalated,
        "risk_level": ld.risk_level,
        "stalled_reason": ld.stalled_reason,
        "recommended_next_action": ld.recommended_next_action,
        "is_erased": ld.is_erased,
        "is_merged": ld.is_merged,
    }


class LeadCreateRequest(BaseModel):
    organization_name: str
    organization_type: str | None = None
    city: str | None = None
    territory: str | None = None
    state: str | None = None
    pincode: str | None = None
    contact_person: str | None = None
    contact_role: str | None = None
    email: str | None = None
    phone: str | None = None
    preferred_channel: str | None = "Email"
    lead_source: str | None = "Website"
    source_campaign: str | None = None
    product_interest: str | None = None
    therapeutic_area: str | None = None
    estimated_annual_business_potential_inr: float | None = 500000.0
    website_visits: int = 1
    webinar_attendance_count: int = 0
    demo_requested: int = 0
    quotation_requested: int = 0
    inquiry_message: str | None = None
    consent_status: str = "Unknown"


class LeadUpdateRequest(BaseModel):
    organization_name: str | None = None
    organization_type: str | None = None
    city: str | None = None
    territory: str | None = None
    state: str | None = None
    contact_person: str | None = None
    contact_role: str | None = None
    email: str | None = None
    phone: str | None = None
    preferred_channel: str | None = None
    product_interest: str | None = None
    therapeutic_area: str | None = None
    estimated_annual_business_potential_inr: float | None = None
    opportunity_stage: str | None = None
    follow_up_due_date: str | None = None
    consent_status: str | None = None
    demo_requested: int | None = None
    quotation_requested: int | None = None


class MultimodalParseRequest(BaseModel):
    raw_text: str
    channel: str = "voice_note"
    auto_create: bool = False


class SuggestionDecisionRequest(BaseModel):
    decision: str  # Accepted | Rejected


class InteractionCreateRequest(BaseModel):
    interaction_type: str
    summary: str
    outcome: str | None = None
    next_follow_up_date: str | None = None
    new_stage: str | None = None


@router.get("/meta")
def get_meta(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    territories = db.query(Territory).order_by(Territory.territory.asc()).all()
    products = db.query(Product).order_by(Product.therapeutic_area.asc(), Product.product_name.asc()).all()
    return {
        "territories": [
            {"territory": t.territory, "state": t.state, "cities_covered": t.cities_covered}
            for t in territories
        ],
        "products": [
            {"product_name": p.product_name, "therapeutic_area": p.therapeutic_area}
            for p in products
        ],
        "organization_types": [
            "Multi-specialty Hospital",
            "Diagnostic Laboratory",
            "Research Institution",
            "Distributor",
            "Pharmacy Chain",
            "Clinic",
        ],
        "stages": [
            "New",
            "Contacted",
            "Demo Requested",
            "Meeting Scheduled",
            "Quotation Requested",
            "Quotation Sent",
            "Negotiation",
            "Converted",
            "Lost",
            "On Hold",
        ],
        "lead_sources": [
            "Website",
            "Medical Conference",
            "Digital Campaign",
            "Sales Representative",
            "Distributor Network",
            "Webinar",
            "Inbound Inquiry",
        ],
    }


@router.get("")
def list_leads(
    search: str | None = None,
    territory: str | None = None,
    therapeutic_area: str | None = None,
    priority: str | None = None,
    assignment_status: str | None = None,
    stage: str | None = None,
    completeness: str | None = None,
    consent_status: str | None = None,
    stalled_only: bool = False,
    sort_by: str = "blended_score",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Lead).filter(Lead.is_merged.is_(False))
    if current_user.role == "rep":
        query = query.filter(Lead.assigned_rep_id == current_user.rep_id)

    if search:
        like = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Lead.lead_id.ilike(like),
                Lead.organization_name.ilike(like),
                Lead.contact_person.ilike(like),
                Lead.city.ilike(like),
                Lead.product_interest.ilike(like),
            )
        )
    if territory:
        query = query.filter(Lead.territory == territory)
    if therapeutic_area:
        query = query.filter(Lead.therapeutic_area == therapeutic_area)
    if priority:
        query = query.filter(Lead.priority_category == priority)
    if assignment_status:
        query = query.filter(Lead.assignment_status == assignment_status)
    if stage:
        query = query.filter(Lead.opportunity_stage == stage)
    if completeness:
        query = query.filter(Lead.completeness_status == completeness)
    if consent_status:
        query = query.filter(Lead.consent_status == consent_status)
    if stalled_only:
        query = query.filter((Lead.is_stalled.is_(True)) | (Lead.is_overdue.is_(True)))

    total = query.count()
    sort_col = {
        "blended_score": Lead.blended_score.desc(),
        "potential": Lead.estimated_annual_business_potential_inr.desc(),
        "ml_prob": Lead.ml_conversion_probability.desc(),
        "recent": Lead.created_at.desc(),
        "inactive": Lead.days_inactive.desc(),
    }.get(sort_by, Lead.blended_score.desc())

    rows = query.order_by(sort_col, Lead.lead_id.asc()).offset((page - 1) * page_size).limit(page_size).all()
    rep_map = {r.rep_id: r.representative_name for r in db.query(SalesRepresentative).all()}
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_serialize_lead(ld, rep_map) for ld in rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_lead(
    payload: LeadCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    as_of = settings.as_of_date
    lid = f"PHL{_next_lead_id(db):04d}"
    lead = Lead(
        lead_id=lid,
        organization_name=payload.organization_name.strip(),
        organization_type=payload.organization_type,
        city=payload.city,
        territory=payload.territory,
        state=payload.state,
        pincode=payload.pincode,
        contact_person=payload.contact_person,
        contact_role=payload.contact_role,
        email=payload.email,
        phone=payload.phone,
        preferred_channel=payload.preferred_channel,
        lead_source=payload.lead_source,
        source_campaign=payload.source_campaign,
        product_interest=payload.product_interest,
        therapeutic_area=payload.therapeutic_area,
        estimated_annual_business_potential_inr=payload.estimated_annual_business_potential_inr,
        website_visits=payload.website_visits,
        webinar_attendance_count=payload.webinar_attendance_count,
        demo_requested=payload.demo_requested,
        quotation_requested=payload.quotation_requested,
        inquiry_message=payload.inquiry_message,
        lead_created_date=as_of.isoformat(),
        last_interaction_date=as_of.isoformat(),
        follow_up_due_date=(as_of + timedelta(days=3)).isoformat(),
        consent_status=payload.consent_status,
        consent_date=as_of.isoformat() if payload.consent_status == "Yes" else None,
        entered_by=current_user.username,
        entry_method="web_form",
    )
    if current_user.role == "rep" and current_user.rep_id:
        lead.assigned_rep_id = current_user.rep_id
        lead.assignment_status = "Assigned"

    db.add(lead)
    db.flush()

    apply_enrichment_to_lead(lead, db)
    dupes = detect_duplicates_for_lead(lead, db)
    score_single_lead(lead, db, persist=True)
    evaluate_lead_stall(lead, db, create_alerts=True)

    log_audit(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        action="create_lead",
        entity_type="lead",
        entity_id=lead.lead_id,
        new_value={"organization_name": lead.organization_name, "score": lead.blended_score},
    )
    db.commit()
    db.refresh(lead)
    return {
        "lead": _serialize_lead(lead),
        "duplicates_flagged": len(dupes),
    }


@router.post("/parse-multimodal")
def parse_multimodal(
    payload: MultimodalParseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not payload.raw_text.strip():
        raise HTTPException(status_code=400, detail="Input text cannot be empty.")
    extracted = parse_multimodal_text(payload.raw_text, db, channel=payload.channel)
    if not payload.auto_create:
        return {"extracted": extracted, "created_lead": None}

    create_req = LeadCreateRequest(
        organization_name=extracted["organization_name"],
        organization_type=extracted.get("organization_type"),
        city=extracted.get("city"),
        territory=extracted.get("territory"),
        state=extracted.get("state"),
        pincode=extracted.get("pincode"),
        contact_person=extracted.get("contact_person"),
        contact_role=extracted.get("contact_role"),
        email=extracted.get("email"),
        phone=extracted.get("phone"),
        preferred_channel=extracted.get("preferred_channel"),
        lead_source=extracted.get("lead_source"),
        product_interest=extracted.get("product_interest"),
        therapeutic_area=extracted.get("therapeutic_area"),
        estimated_annual_business_potential_inr=extracted.get("estimated_annual_business_potential_inr"),
        demo_requested=extracted.get("demo_requested", 0),
        quotation_requested=extracted.get("quotation_requested", 0),
        inquiry_message=extracted.get("inquiry_message"),
        consent_status=extracted.get("consent_status", "Unknown"),
    )
    created = create_lead(create_req, db=db, current_user=current_user)
    return {"extracted": extracted, "created_lead": created["lead"], "duplicates_flagged": created["duplicates_flagged"]}


@router.post("/upload")
async def upload_leads_file(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in {"manager", "admin"}:
        raise HTTPException(status_code=403, detail="Only Managers or Admins can batch-import files.")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    res = import_uploaded_file(file.filename or "upload.xlsx", content, db, current_user.username)
    return res


@router.get("/{lead_id}")
def get_lead_detail(
    lead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    rep_map = {r.rep_id: r.representative_name for r in db.query(SalesRepresentative).all()}
    suggestions = (
        db.query(EnrichmentSuggestion)
        .filter(EnrichmentSuggestion.lead_id == lead.lead_id)
        .order_by(EnrichmentSuggestion.created_at.desc())
        .all()
    )
    interactions = (
        db.query(Interaction)
        .filter(Interaction.lead_id == lead.lead_id)
        .order_by(Interaction.created_at.desc())
        .all()
    )
    alerts = (
        db.query(Alert)
        .filter(Alert.lead_id == lead.lead_id)
        .order_by(Alert.created_at.desc())
        .all()
    )
    comp_logs = (
        db.query(ComplianceCheckLog)
        .filter(ComplianceCheckLog.lead_id == lead.lead_id)
        .order_by(ComplianceCheckLog.created_at.desc())
        .limit(10)
        .all()
    )
    return {
        "lead": _serialize_lead(lead, rep_map),
        "enrichment_suggestions": [
            {
                "id": s.id,
                "field_name": s.field_name,
                "suggested_value": s.suggested_value,
                "confidence": s.confidence,
                "source_snippet": s.source_snippet,
                "status": s.status,
            }
            for s in suggestions
        ],
        "interactions": [
            {
                "id": it.id,
                "interaction_type": it.interaction_type,
                "summary": it.summary,
                "outcome": it.outcome,
                "next_follow_up_date": it.next_follow_up_date,
                "created_by": it.created_by,
                "created_at": it.created_at.isoformat() if it.created_at else None,
            }
            for it in interactions
        ],
        "alerts": [
            {
                "id": al.id,
                "alert_type": al.alert_type,
                "reason": al.reason,
                "suggested_next_action": al.suggested_next_action,
                "status": al.status,
            }
            for al in alerts
        ],
        "compliance_logs": [
            {
                "id": cl.id,
                "channel": cl.channel,
                "verdict": cl.verdict,
                "flags": _safe_json(cl.flags_json, []),
                "created_at": cl.created_at.isoformat() if cl.created_at else None,
            }
            for cl in comp_logs
        ],
    }


@router.patch("/{lead_id}")
def update_lead(
    lead_id: str,
    payload: LeadUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    updates = payload.model_dump(exclude_none=True)
    old_stage = lead.opportunity_stage

    for k, v in updates.items():
        setattr(lead, k, v)
    if payload.consent_status == "Yes" and not lead.consent_date:
        lead.consent_date = settings.as_of_date.isoformat()
    if payload.opportunity_stage in {"Converted", "Lost"} and not lead.closed_date:
        lead.closed_date = settings.as_of_date.isoformat()

    apply_enrichment_to_lead(lead, db)
    score_single_lead(lead, db, persist=True)
    evaluate_lead_stall(lead, db, create_alerts=True)

    log_audit(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        action="update_lead",
        entity_type="lead",
        entity_id=lead.lead_id,
        old_value={"opportunity_stage": old_stage},
        new_value=updates,
    )
    db.commit()
    db.refresh(lead)
    return {"lead": _serialize_lead(lead)}


@router.post("/{lead_id}/enrich")
def enrich_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    apply_enrichment_to_lead(lead, db)
    score_single_lead(lead, db, persist=True)
    db.commit()
    suggestions = (
        db.query(EnrichmentSuggestion)
        .filter(EnrichmentSuggestion.lead_id == lead.lead_id)
        .all()
    )
    return {
        "lead": _serialize_lead(lead),
        "suggestions": [
            {
                "id": s.id,
                "field_name": s.field_name,
                "suggested_value": s.suggested_value,
                "confidence": s.confidence,
                "source_snippet": s.source_snippet,
                "status": s.status,
            }
            for s in suggestions
        ],
    }


@router.post("/{lead_id}/suggestions/{suggestion_id}/decide")
def decide_enrichment_suggestion(
    lead_id: str,
    suggestion_id: int,
    payload: SuggestionDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    sugg = (
        db.query(EnrichmentSuggestion)
        .filter(EnrichmentSuggestion.id == suggestion_id, EnrichmentSuggestion.lead_id == lead.lead_id)
        .first()
    )
    if sugg is None:
        raise HTTPException(status_code=404, detail="Enrichment suggestion not found.")

    decision = payload.decision if payload.decision in {"Accepted", "Rejected"} else "Rejected"
    sugg.status = decision
    sugg.decided_by = current_user.username

    if decision == "Accepted" and hasattr(lead, sugg.field_name):
        setattr(lead, sugg.field_name, sugg.suggested_value)

    apply_enrichment_to_lead(lead, db)
    score_single_lead(lead, db, persist=True)
    db.commit()
    return {"lead": _serialize_lead(lead), "decision": decision}


@router.post("/{lead_id}/interactions")
def log_interaction(
    lead_id: str,
    payload: InteractionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    as_of = settings.as_of_date
    inter = Interaction(
        lead_id=lead.lead_id,
        rep_id=current_user.rep_id or lead.assigned_rep_id,
        created_by=current_user.username,
        interaction_type=payload.interaction_type,
        summary=payload.summary,
        outcome=payload.outcome,
        next_follow_up_date=payload.next_follow_up_date,
    )
    db.add(inter)

    lead.historical_interaction_count = (lead.historical_interaction_count or 0) + 1
    lead.last_interaction_date = as_of.isoformat()
    if payload.next_follow_up_date:
        lead.follow_up_due_date = payload.next_follow_up_date
    else:
        lead.follow_up_due_date = (as_of + timedelta(days=5)).isoformat()
    if payload.new_stage:
        lead.opportunity_stage = payload.new_stage
        if payload.new_stage in {"Converted", "Lost"}:
            lead.closed_date = as_of.isoformat()

    # Resolve open stalled/overdue alerts upon fresh interaction
    db.query(Alert).filter(
        Alert.lead_id == lead.lead_id,
        Alert.status.in_(["Open", "Escalated"]),
        Alert.alert_type.in_(["stalled", "overdue", "escalation"]),
    ).update({"status": "Resolved", "action_taken": f"Logged {payload.interaction_type}: {payload.summary[:120]}"})

    score_single_lead(lead, db, persist=True)
    evaluate_lead_stall(lead, db, create_alerts=True)

    log_audit(
        db=db,
        actor_username=current_user.username,
        actor_role=current_user.role,
        action="log_interaction",
        entity_type="lead",
        entity_id=lead.lead_id,
        new_value={"type": payload.interaction_type, "stage": lead.opportunity_stage},
    )
    db.commit()
    return {"lead": _serialize_lead(lead), "interaction_id": inter.id}
