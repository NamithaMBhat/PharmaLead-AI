"""Stalled opportunity detection via stage survival benchmarks & risk alerts."""

from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Alert, Interaction, Lead
from app.services.settings_service import get_setting

# Kaplan-Meier inspired 75th percentile expected days-in-stage benchmarks
STAGE_75TH_PERCENTILE_DAYS = {
    "New": 5.0,
    "Contacted": 7.0,
    "Demo Requested": 7.0,
    "Meeting Scheduled": 6.0,
    "Quotation Requested": 5.0,
    "Quotation Sent": 5.0,
    "Negotiation": 5.0,
}

COMPETITOR_MENTION_RE = re.compile(
    r"\b(?:competitor|alternative\s+vendor|other\s+quote|cheaper\s+option|cipla|sun\s+pharma|dr\.\s*reddy|roche|novartis|abbott)\b",
    re.IGNORECASE,
)


def _parse_date(val: str | None) -> date | None:
    if not val:
        return None
    s = str(val).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def evaluate_lead_stall(
    lead: Lead,
    db: Session,
    as_of: date | None = None,
    create_alerts: bool = True,
) -> dict[str, Any]:
    """Compute overdue, stalled, escalation, and risk flags for a single lead."""
    ref_date = as_of or settings.as_of_date
    cfg = get_setting(db, "stalled_thresholds")
    excluded = set(cfg.get("excluded_stages", ["Converted", "Lost", "On Hold"]))
    default_inactive = int(cfg.get("default_inactive_days", 7))
    escalation_days = int(cfg.get("escalation_inactive_days", 14))
    stage_overrides = cfg.get("stage_overrides", {})

    if lead.opportunity_stage in excluded or lead.is_merged:
        lead.is_overdue = False
        lead.days_overdue = 0
        lead.is_stalled = False
        lead.days_inactive = 0
        lead.is_escalated = False
        lead.risk_level = "Low"
        lead.stalled_reason = None
        return {
            "is_overdue": False,
            "days_overdue": 0,
            "is_stalled": False,
            "days_inactive": 0,
            "is_escalated": False,
            "risk_level": "Low",
            "stalled_reason": None,
        }

    last_dt = _parse_date(lead.last_interaction_date) or _parse_date(lead.lead_created_date) or ref_date
    due_dt = _parse_date(lead.follow_up_due_date)

    days_inactive = max(0, (ref_date - last_dt).days)
    days_overdue = max(0, (ref_date - due_dt).days) if due_dt and due_dt < ref_date else 0
    is_overdue = days_overdue > 0

    stage_p75 = float(
        stage_overrides.get(
            lead.opportunity_stage,
            STAGE_75TH_PERCENTILE_DAYS.get(lead.opportunity_stage, default_inactive),
        )
    )
    lead.stage_percentile_days = stage_p75

    # Check notes/interactions for silent client or competitor mention
    notes_blob = lead.inquiry_message or ""
    recent_interactions = (
        db.query(Interaction)
        .filter(Interaction.lead_id == lead.lead_id)
        .order_by(Interaction.created_at.desc())
        .limit(5)
        .all()
    )
    for inter in recent_interactions:
        notes_blob += f" {inter.summary} {inter.outcome or ''}"
    competitor_risk = bool(COMPETITOR_MENTION_RE.search(notes_blob))

    is_stalled = (days_inactive >= stage_p75) or (is_overdue and days_inactive >= 5)
    is_escalated = days_inactive >= escalation_days or days_overdue >= 7

    reasons = []
    if is_overdue:
        reasons.append(f"Follow-up overdue by {days_overdue} days")
    if days_inactive >= stage_p75:
        reasons.append(
            f"Inactive {days_inactive}d (exceeds {stage_p75:.0f}d 75th-percentile benchmark for '{lead.opportunity_stage}')"
        )
    if competitor_risk:
        reasons.append("Competitor/alternative mention detected in notes")

    if is_escalated or (is_stalled and competitor_risk) or (is_stalled and lead.priority_category == "High"):
        risk_level = "High"
    elif is_stalled or is_overdue or competitor_risk:
        risk_level = "Medium"
    else:
        risk_level = "Low"

    lead.is_overdue = is_overdue
    lead.days_overdue = days_overdue
    lead.is_stalled = is_stalled
    lead.days_inactive = days_inactive
    lead.is_escalated = is_escalated
    lead.risk_level = risk_level
    lead.stalled_reason = "; ".join(reasons) if reasons else None

    if not lead.recommended_next_action:
        if lead.consent_status != "Yes":
            lead.recommended_next_action = "Capture verifiable DPDP consent before promotional outreach."
        elif is_escalated:
            lead.recommended_next_action = "Manager escalation: schedule executive recovery call within 24h."
        elif is_stalled:
            lead.recommended_next_action = f"Send tailored {lead.product_interest or lead.therapeutic_area} follow-up and book clinical demo."
        elif lead.quotation_requested:
            lead.recommended_next_action = "Deliver commercial quotation & institutional pricing slab."
        elif lead.demo_requested:
            lead.recommended_next_action = "Confirm product demonstration slot with clinical team."
        else:
            lead.recommended_next_action = f"Reach out via {lead.preferred_channel or 'Email'} with therapeutic portfolio brief."

    if create_alerts and (is_stalled or is_escalated):
        alert_type = "escalation" if is_escalated else "stalled"
        existing = (
            db.query(Alert)
            .filter(
                Alert.lead_id == lead.lead_id,
                Alert.alert_type == alert_type,
                Alert.status == "Open",
            )
            .first()
        )
        if existing is None:
            db.add(
                Alert(
                    lead_id=lead.lead_id,
                    rep_id=lead.assigned_rep_id,
                    alert_type=alert_type,
                    reason=lead.stalled_reason or f"Inactive for {days_inactive} days",
                    suggested_next_action=lead.recommended_next_action or "Immediate follow-up required.",
                    status="Escalated" if is_escalated else "Open",
                )
            )

    return {
        "is_overdue": is_overdue,
        "days_overdue": days_overdue,
        "is_stalled": is_stalled,
        "days_inactive": days_inactive,
        "is_escalated": is_escalated,
        "risk_level": risk_level,
        "stalled_reason": lead.stalled_reason,
    }


def scan_all_stalled_leads(db: Session) -> dict[str, int]:
    """Scan all active leads and refresh stalled/overdue/escalation flags and alerts."""
    leads = db.query(Lead).filter(Lead.is_merged.is_(False)).all()
    stalled_count = 0
    overdue_count = 0
    escalated_count = 0
    for lead in leads:
        res = evaluate_lead_stall(lead, db, create_alerts=True)
        if res["is_stalled"]:
            stalled_count += 1
        if res["is_overdue"]:
            overdue_count += 1
        if res["is_escalated"]:
            escalated_count += 1
    db.commit()
    return {
        "scanned": len(leads),
        "stalled": stalled_count,
        "overdue": overdue_count,
        "escalated": escalated_count,
    }
