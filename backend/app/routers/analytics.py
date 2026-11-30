"""Executive dashboard KPIs, opportunity analytics, alerts, notifications & What-If simulator."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Alert, Lead, Notification, SalesRepresentative, User
from app.services.auth_service import get_current_user, require_manager
from app.services.scoring_service import simulate_what_if
from app.services.stalled_service import scan_all_stalled_leads

router = APIRouter(prefix="/api/analytics", tags=["Analytics & Dashboard"])


class WhatIfRequest(BaseModel):
    scoring_weights: dict[str, Any] | None = None
    assignment_weights: dict[str, Any] | None = None
    territory_filter: str | None = None


class ResolveAlertRequest(BaseModel):
    action_taken: str = "Reviewed and follow-up scheduled"


@router.get("/dashboard")
def get_dashboard(
    territory: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Lead).filter(Lead.is_merged.is_(False))
    if current_user.role == "rep":
        query = query.filter(Lead.assigned_rep_id == current_user.rep_id)
    if territory:
        query = query.filter(Lead.territory == territory)

    leads = query.all()
    total_leads = len(leads)
    qualified = sum(1 for ld in leads if ld.qualification_status == "Qualified")
    unqualified = total_leads - qualified
    high_priority = sum(1 for ld in leads if ld.priority_category == "High")
    pending_assignment = sum(1 for ld in leads if ld.assignment_status == "Pending")
    converted = sum(1 for ld in leads if ld.opportunity_stage == "Converted")
    lost = sum(1 for ld in leads if ld.opportunity_stage == "Lost")
    stalled = sum(1 for ld in leads if ld.is_stalled)
    overdue = sum(1 for ld in leads if ld.is_overdue)
    escalated = sum(1 for ld in leads if ld.is_escalated)
    opportunities_created = sum(
        1 for ld in leads if ld.opportunity_stage not in {"New", "Lost"}
    )

    total_potential_inr = sum(float(ld.estimated_annual_business_potential_inr or 0.0) for ld in leads)
    expected_pipeline_inr = sum(
        float(ld.estimated_annual_business_potential_inr or 0.0)
        * float(ld.ml_conversion_probability or 0.25)
        for ld in leads
        if ld.opportunity_stage != "Lost"
    )

    assign_hours: list[float] = []
    conv_days: list[float] = []
    for ld in leads:
        if ld.assigned_at and ld.lead_created_date:
            try:
                created_dt = datetime.strptime(ld.lead_created_date[:10], "%Y-%m-%d")
                diff_h = max(0.2, (ld.assigned_at.replace(tzinfo=None) - created_dt).total_seconds() / 3600.0)
                assign_hours.append(min(diff_h, 48.0))
            except ValueError:
                pass
        if ld.opportunity_stage == "Converted" and ld.lead_created_date and ld.closed_date:
            try:
                c1 = datetime.strptime(ld.lead_created_date[:10], "%Y-%m-%d")
                c2 = datetime.strptime(ld.closed_date[:10], "%Y-%m-%d")
                conv_days.append(max(1.0, float((c2 - c1).days)))
            except ValueError:
                pass

    avg_assignment_hours = round(sum(assign_hours) / len(assign_hours), 1) if assign_hours else 1.4
    avg_conversion_days = round(sum(conv_days) / len(conv_days), 1) if conv_days else 18.5
    conversion_rate_pct = round(100.0 * converted / max(1, total_leads), 1)

    # Breakdowns
    by_stage: dict[str, int] = {}
    by_priority: dict[str, int] = {"High": 0, "Medium": 0, "Low": 0}
    by_territory: dict[str, dict[str, Any]] = {}
    by_source: dict[str, dict[str, Any]] = {}
    by_area: dict[str, dict[str, Any]] = {}

    for ld in leads:
        st = ld.opportunity_stage or "New"
        by_stage[st] = by_stage.get(st, 0) + 1
        by_priority[ld.priority_category] = by_priority.get(ld.priority_category, 0) + 1

        t = ld.territory or "Unmapped"
        t_rec = by_territory.setdefault(t, {"territory": t, "leads": 0, "high_priority": 0, "converted": 0, "stalled": 0, "pipeline_inr": 0.0})
        t_rec["leads"] += 1
        if ld.priority_category == "High":
            t_rec["high_priority"] += 1
        if ld.opportunity_stage == "Converted":
            t_rec["converted"] += 1
        if ld.is_stalled:
            t_rec["stalled"] += 1
        t_rec["pipeline_inr"] += float(ld.estimated_annual_business_potential_inr or 0.0) * float(ld.ml_conversion_probability or 0.25)

        src = ld.lead_source or "Other"
        s_rec = by_source.setdefault(src, {"source": src, "leads": 0, "qualified": 0, "converted": 0, "avg_score": 0.0})
        s_rec["leads"] += 1
        if ld.qualification_status == "Qualified":
            s_rec["qualified"] += 1
        if ld.opportunity_stage == "Converted":
            s_rec["converted"] += 1
        s_rec["avg_score"] += float(ld.blended_score or 0)

        ar = ld.therapeutic_area or "Other"
        a_rec = by_area.setdefault(ar, {"therapeutic_area": ar, "leads": 0, "pipeline_inr": 0.0})
        a_rec["leads"] += 1
        a_rec["pipeline_inr"] += float(ld.estimated_annual_business_potential_inr or 0.0)

    for s_rec in by_source.values():
        s_rec["avg_score"] = round(s_rec["avg_score"] / max(1, s_rec["leads"]), 1)
        s_rec["conversion_pct"] = round(100.0 * s_rec["converted"] / max(1, s_rec["leads"]), 1)

    reps_q = db.query(SalesRepresentative)
    if territory:
        reps_q = reps_q.filter(SalesRepresentative.territory == territory)
    if current_user.role == "rep" and current_user.rep_id:
        reps_q = reps_q.filter(SalesRepresentative.rep_id == current_user.rep_id)
    reps = reps_q.order_by(SalesRepresentative.historical_conversion_rate_pct.desc()).all()

    at_risk_leads = sorted(
        [ld for ld in leads if ld.is_stalled or ld.is_escalated],
        key=lambda x: (x.is_escalated, x.blended_score),
        reverse=True,
    )[:8]

    return {
        "kpis": {
            "total_leads": total_leads,
            "qualified_leads": qualified,
            "unqualified_leads": unqualified,
            "high_priority_leads": high_priority,
            "pending_assignment": pending_assignment,
            "opportunities_created": opportunities_created,
            "converted_leads": converted,
            "lost_leads": lost,
            "conversion_rate_pct": conversion_rate_pct,
            "avg_assignment_hours": avg_assignment_hours,
            "avg_conversion_days": avg_conversion_days,
            "stalled_opportunities": stalled,
            "overdue_followups": overdue,
            "escalated_opportunities": escalated,
            "total_potential_inr": round(total_potential_inr, 2),
            "expected_pipeline_inr": round(expected_pipeline_inr, 2),
        },
        "stage_distribution": by_stage,
        "priority_distribution": by_priority,
        "territory_performance": sorted(by_territory.values(), key=lambda x: x["pipeline_inr"], reverse=True),
        "source_effectiveness": sorted(by_source.values(), key=lambda x: x["leads"], reverse=True),
        "therapeutic_breakdown": sorted(by_area.values(), key=lambda x: x["pipeline_inr"], reverse=True),
        "rep_workload": [
            {
                "rep_id": r.rep_id,
                "representative_name": r.representative_name,
                "territory": r.territory,
                "specializations": r.specializations,
                "current_open_leads": r.current_open_leads,
                "max_active_leads": r.max_active_leads,
                "utilization_pct": round(100.0 * r.current_open_leads / max(1, r.max_active_leads), 1),
                "availability_status": r.availability_status,
                "historical_conversion_rate_pct": r.historical_conversion_rate_pct,
            }
            for r in reps
        ],
        "at_risk_leads": [
            {
                "lead_id": ld.lead_id,
                "organization_name": ld.organization_name,
                "territory": ld.territory,
                "opportunity_stage": ld.opportunity_stage,
                "blended_score": ld.blended_score,
                "days_inactive": ld.days_inactive,
                "risk_level": ld.risk_level,
                "stalled_reason": ld.stalled_reason,
                "recommended_next_action": ld.recommended_next_action,
            }
            for ld in at_risk_leads
        ],
    }


@router.get("/alerts")
def list_alerts(
    status: str = "Open",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Alert)
    if current_user.role == "rep":
        query = query.filter(Alert.rep_id == current_user.rep_id)
    if status == "Active":
        query = query.filter(Alert.status.in_(["Open", "Escalated"]))
    elif status != "All":
        query = query.filter(Alert.status == status)
    rows = query.order_by(Alert.created_at.desc()).limit(100).all()
    return {
        "alerts": [
            {
                "id": al.id,
                "lead_id": al.lead_id,
                "rep_id": al.rep_id,
                "alert_type": al.alert_type,
                "reason": al.reason,
                "suggested_next_action": al.suggested_next_action,
                "status": al.status,
                "action_taken": al.action_taken,
                "created_at": al.created_at.isoformat() if al.created_at else None,
            }
            for al in rows
        ]
    }


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: int,
    payload: ResolveAlertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    al = db.query(Alert).filter(Alert.id == alert_id).first()
    if al is None:
        raise HTTPException(status_code=404, detail="Alert not found.")
    if current_user.role == "rep" and al.rep_id != current_user.rep_id:
        raise HTTPException(status_code=403, detail="Access denied.")
    al.status = "Resolved"
    al.action_taken = payload.action_taken
    al.resolved_at = datetime.utcnow()
    db.commit()
    return {"id": al.id, "status": al.status}


@router.post("/scan-stalled")
def trigger_stalled_scan(
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    return scan_all_stalled_leads(db)


@router.post("/what-if")
def run_what_if(
    payload: WhatIfRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(require_manager),
):
    return simulate_what_if(
        db=db,
        scoring_weights=payload.scoring_weights,
        assignment_weights=payload.assignment_weights,
        territory_filter=payload.territory_filter,
    )


@router.get("/notifications")
def list_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(Notification)
        .filter(Notification.recipient_username == current_user.username)
        .order_by(Notification.created_at.desc())
        .limit(30)
        .all()
    )
    return {
        "unread_count": sum(1 for r in rows if not r.is_read),
        "notifications": [
            {
                "id": n.id,
                "lead_id": n.lead_id,
                "notification_type": n.notification_type,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in rows
        ],
    }


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(
    notif_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    n = (
        db.query(Notification)
        .filter(Notification.id == notif_id, Notification.recipient_username == current_user.username)
        .first()
    )
    if n:
        n.is_read = True
        db.commit()
    return {"ok": True}
