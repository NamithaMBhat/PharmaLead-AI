"""Generative AI Sales Copilot & Opportunity Acceleration service (Module 4).

Supports optional external LLM (Gemini / OpenAI) with strict PII masking via
compliance_service.mask_pii, and provides a deterministic, domain-grounded
pharma copilot fallback when LLM_PROVIDER=none or no API key is configured.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Alert, Interaction, Lead, SalesRepresentative, User
from app.services.assignment_service import evaluate_lead_assignment
from app.services.compliance_service import evaluate_outreach_compliance, mask_pii


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _call_external_llm(prompt: str, lead: Lead | None = None) -> str | None:
    """Optionally call configured Gemini or OpenAI endpoint with PII-masked prompt."""
    provider = settings.LLM_PROVIDER
    api_key = settings.LLM_API_KEY
    if not api_key or provider not in {"gemini", "openai"}:
        return None

    safe_prompt = mask_pii(prompt, lead)
    try:
        if provider == "gemini":
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.LLM_MODEL}:generateContent?key={api_key}"
            )
            payload = {"contents": [{"parts": [{"text": safe_prompt}]}]}
            resp = httpx.post(url, json=payload, timeout=15.0)
            resp.raise_for_status()
            data = resp.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        if provider == "openai":
            url = "https://api.openai.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {api_key}"}
            payload = {
                "model": settings.LLM_MODEL or "gpt-4o-mini",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are PharmaLead AI, a UCPMP-2024 & India DPDP-2023 compliant "
                            "pharmaceutical B2B sales copilot. Never invent clinical efficacy claims."
                        ),
                    },
                    {"role": "user", "content": safe_prompt},
                ],
                "temperature": 0.3,
            }
            resp = httpx.post(url, json=payload, headers=headers, timeout=15.0)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
    except Exception:
        return None
    return None


def generate_lead_brief(lead: Lead, db: Session) -> dict[str, Any]:
    """Generate executive summary, meeting prep brief, risk flags, and Next Best Action."""
    shap_reasons = _safe_json_loads(lead.shap_reasons_json, [])
    breakdown = _safe_json_loads(lead.score_breakdown_json, [])
    interactions = (
        db.query(Interaction)
        .filter(Interaction.lead_id == lead.lead_id)
        .order_by(Interaction.created_at.desc())
        .limit(5)
        .all()
    )
    alerts = (
        db.query(Alert)
        .filter(Alert.lead_id == lead.lead_id, Alert.status != "Resolved")
        .all()
    )
    assign_eval = evaluate_lead_assignment(lead, db)
    rec_rep = assign_eval.get("recommended_rep")

    potential_lakhs = (lead.estimated_annual_business_potential_inr or 0.0) / 100000.0
    org = lead.organization_name or "Healthcare Organization"
    area = lead.therapeutic_area or "General Medicine"
    product = lead.product_interest or f"{area} portfolio"
    city = lead.city or "territory"

    # Build Next Best Action tailored to stage, intent, consent, and stall status
    if lead.is_erased:
        nba = "Lead PII erased under DPDP Act 2023 Sec. 12. Retain anonymized record only; do not initiate outreach."
        timeline = "Blocked"
        channel = "None"
    elif lead.consent_status != "Yes":
        nba = (
            f"Capture verifiable DPDP opt-in consent from {lead.contact_person or 'decision maker'} "
            f"before sending {product} promotional material."
        )
        timeline = "Within 24 hours (non-promotional consent request only)"
        channel = "Inbound Verification / Consent Portal"
    elif lead.is_escalated:
        nba = (
            f"Manager Escalation Recovery: Schedule an executive clinical alignment call with "
            f"{lead.contact_person or org} to address {lead.days_inactive}d inactivity."
        )
        timeline = "Urgent — within 24 hours"
        channel = "Phone Call + Executive Visit"
    elif lead.quotation_requested or lead.opportunity_stage in {"Quotation Requested", "Quotation Sent", "Negotiation"}:
        nba = (
            f"Deliver institutional pricing slab & approved clinical dossier for {product} "
            f"(est. INR {potential_lakhs:.1f}L/yr) and lock procurement review."
        )
        timeline = "Within 48 hours"
        channel = lead.preferred_channel or "Email"
    elif lead.demo_requested or lead.opportunity_stage in {"Demo Requested", "Meeting Scheduled"}:
        nba = (
            f"Confirm live clinical product walkthrough of {product} with {area} specialist "
            f"and share peer-reviewed prescribing information."
        )
        timeline = "Within 24-48 hours"
        channel = "Video / In-person Clinical Demo"
    else:
        nba = (
            f"Initiate scientific discovery outreach introducing {product} for {org}'s {area} unit."
        )
        timeline = "Within 3 business days"
        channel = lead.preferred_channel or "Email"

    # Executive summary
    summary = (
        f"{org} ({lead.organization_type or 'Healthcare Account'}) in {city}, {lead.territory or 'India'} "
        f"has expressed interest in {product} ({area}) via {lead.lead_source or 'Direct Channel'}. "
        f"Qualified as {lead.priority_category} priority ({lead.blended_score}/100 blended score; "
        f"{round((lead.ml_conversion_probability or 0) * 100, 1)}% ML conversion probability) with "
        f"estimated annual potential of INR {potential_lakhs:.1f}L."
    )
    if rec_rep and lead.assignment_status == "Pending":
        summary += (
            f" Recommend assigning to {rec_rep['representative_name']} "
            f"({rec_rep['fit_score']}/100 fit — {rec_rep['summary']})."
        )

    # Meeting preparation brief
    talking_points = [
        f"Account Profile: {org} ({lead.organization_type or 'Institution'}) • Contact: {lead.contact_person or 'TBD'} ({lead.contact_role or 'Stakeholder'}).",
        f"Therapeutic Focus: {product} under {area}; address formulary onboarding, diagnostic turnaround, and approved indication scope.",
        f"Engagement Signals: {lead.website_visits or 0} site visits, {lead.webinar_attendance_count or 0} webinars, {lead.historical_interaction_count or 0} prior touchpoints.",
    ]
    if lead.inquiry_message:
        talking_points.append(f"Latest Inquiry Context: \"{lead.inquiry_message[:180]}\"")
    if shap_reasons:
        top_drivers = ", ".join(f"{r['label']} ({r['shap_impact']:+.2f})" for r in shap_reasons[:3])
        talking_points.append(f"Top AI Score Drivers: {top_drivers}.")

    risk_flags: list[str] = []
    if lead.consent_status != "Yes":
        risk_flags.append(f"DPDP Consent '{lead.consent_status}': Promotional messaging gated until opt-in recorded.")
    if lead.is_stalled:
        risk_flags.append(lead.stalled_reason or f"Stalled for {lead.days_inactive} days in '{lead.opportunity_stage}'.")
    if lead.completeness_status != "Complete":
        risk_flags.append(f"Profile completeness is '{lead.completeness_status}'; verify missing contact/account fields.")
    for al in alerts:
        if al.reason not in risk_flags:
            risk_flags.append(f"[{al.alert_type.upper()}] {al.reason}")

    # Optional external LLM enhancement if configured
    llm_note = _call_external_llm(
        (
            f"Summarize a 2-sentence UCPMP-compliant pre-call brief for a {lead.organization_type} "
            f"interested in {product} ({area}) at stage {lead.opportunity_stage}, "
            f"score {lead.blended_score}/100, potential INR {potential_lakhs:.1f}L."
        ),
        lead=lead,
    )

    return {
        "lead_id": lead.lead_id,
        "executive_summary": llm_note or summary,
        "next_best_action": nba,
        "recommended_channel": channel,
        "recommended_timeline": timeline,
        "recommended_rep": rec_rep,
        "meeting_prep_brief": talking_points,
        "risk_flags": risk_flags,
        "recent_interactions": [
            {
                "id": it.id,
                "interaction_type": it.interaction_type,
                "summary": it.summary,
                "outcome": it.outcome,
                "created_at": it.created_at.isoformat() if it.created_at else None,
            }
            for it in interactions
        ],
        "score_breakdown": breakdown,
        "shap_reasons": shap_reasons,
        "llm_mode": settings.LLM_PROVIDER if llm_note else "deterministic_pharma_copilot",
    }


def draft_outreach_message(
    lead: Lead,
    channel: str,
    purpose: str,
    db: Session,
    actor_username: str,
) -> dict[str, Any]:
    """Generate a personalized UCPMP-2024 compliant draft and run compliance verification."""
    contact = lead.contact_person or "Healthcare Partner"
    org = lead.organization_name or "your institution"
    product = lead.product_interest or f"{lead.therapeutic_area or 'therapeutic'} portfolio"
    area = lead.therapeutic_area or "clinical care"

    if purpose == "consent_verification":
        subject = f"Communication Preferences & Scientific Updates — {org}"
        body = (
            f"Dear {contact},\n\n"
            f"Thank you for connecting with our Life Sciences team regarding {org}'s requirements in {area}. "
            f"In accordance with the Digital Personal Data Protection (DPDP) Act 2023, please confirm if you "
            f"would like to receive approved scientific literature and product updates on {product}.\n\n"
            f"Reply YES to opt in, or let us know your preferred communication channel.\n\n"
            f"Warm regards,\nPharmaLead Scientific & Institutional Team"
        )
    elif purpose == "quotation_follow_up":
        subject = f"Institutional Proposal & Approved Dossier: {product} — {org}"
        body = (
            f"Dear {contact},\n\n"
            f"Following up on {org}'s interest in {product} for your {area} department, we have prepared "
            f"the institutional supply schedule, cold-chain quality assurance documentation, and commercial "
            f"quotation for your procurement committee's review.\n\n"
            f"Would Thursday or Friday work for a 20-minute review with our {area} specialist?\n\n"
            f"Note: All clinical claims are strictly aligned with approved prescribing information.\n\n"
            f"Best regards,\nPharmaLead Institutional Desk"
        )
    elif purpose == "demo_scheduling":
        subject = f"Clinical Walkthrough Request: {product} for {org}"
        body = (
            f"Dear {contact},\n\n"
            f"Thank you for requesting a clinical demonstration of {product}. Our {lead.territory or 'regional'} "
            f"{area} specialist would be glad to walk your team through the approved clinical profile, workflow "
            f"integration, and peer-reviewed evidence.\n\n"
            f"Please share two preferred slots this week for a 25-minute session.\n\n"
            f"Warm regards,\nPharmaLead Medical Affairs & Sales"
        )
    else:
        subject = f"Scientific Brief: {product} ({area}) — {org}"
        body = (
            f"Dear {contact},\n\n"
            f"I am reaching out regarding {org}'s {area} initiatives in {lead.city or 'your region'}. "
            f"Based on your recent inquiry on {product}, I would like to share our approved clinical monograph "
            f"and institutional onboarding details.\n\n"
            f"Please let me know if a brief introductory call this week would be helpful.\n\n"
            f"Best regards,\nPharmaLead Institutional Team"
        )

    if channel.lower() == "whatsapp":
        draft_text = (
            f"Hello {contact}, greetings from PharmaLead Scientific Team. "
            f"Regarding {org}'s interest in {product} ({area}), "
            + (
                "could you confirm opt-in consent (DPDP Act 2023) to share approved clinical details?"
                if purpose == "consent_verification"
                else "we have the approved clinical brief & scheduling slots ready. Shall we connect for 15 mins this week?"
            )
        )
    else:
        draft_text = f"Subject: {subject}\n\n{body}"

    compliance = evaluate_outreach_compliance(
        lead=lead,
        draft_text=draft_text,
        channel=channel,
        actor_username=actor_username,
        db=db,
        persist_log=True,
    )
    db.commit()

    return {
        "lead_id": lead.lead_id,
        "channel": channel,
        "purpose": purpose,
        "subject": subject,
        "draft_text": draft_text,
        "compliance": compliance,
    }


def answer_sales_copilot_query(query: str, db: Session, current_user: User) -> dict[str, Any]:
    """Answer natural-language questions over live CRM/lead data respecting RBAC isolation."""
    q = (query or "").strip()
    low = q.lower()

    base = db.query(Lead).filter(Lead.is_merged.is_(False))
    if current_user.role == "rep":
        base = base.filter(Lead.assigned_rep_id == current_user.rep_id)

    # Check if user references a specific lead ID like PHL0001
    lead_id_match = re.search(r"\b(PHL\d{3,6})\b", q, re.IGNORECASE)
    if lead_id_match:
        lid = lead_id_match.group(1).upper()
        ld = base.filter(Lead.lead_id == lid).first()
        if ld is None:
            return {
                "answer": f"Lead {lid} was not found in your authorized workspace.",
                "matched_leads": [],
                "suggested_follow_ups": ["Show top high-priority leads", "Which leads are stalled?"],
            }
        brief = generate_lead_brief(ld, db)
        return {
            "answer": f"{brief['executive_summary']}\n\nNext Best Action: {brief['next_best_action']}",
            "matched_leads": [_lead_card(ld)],
            "brief": brief,
            "suggested_follow_ups": [
                f"Draft outreach for {ld.lead_id}",
                "Show stalled high-priority opportunities",
            ],
        }

    # Filter by territory or therapeutic area mentioned in query
    territory_filter = None
    for terr in ("Karnataka South", "Karnataka North", "Tamil Nadu", "Kerala", "Maharashtra West", "Telangana"):
        if terr.lower() in low:
            territory_filter = terr
            base = base.filter(Lead.territory == terr)
            break

    area_filter = None
    for area in ("Oncology", "Cardiology", "Diagnostics", "Vaccines", "Critical Care", "General Medicine"):
        if area.lower() in low:
            area_filter = area
            base = base.filter(Lead.therapeutic_area == area)
            break

    if any(w in low for w in ("stall", "overdue", "risk", "escalat", "inactive")):
        leads = (
            base.filter((Lead.is_stalled.is_(True)) | (Lead.is_overdue.is_(True)))
            .order_by(Lead.blended_score.desc())
            .limit(8)
            .all()
        )
        total = base.filter((Lead.is_stalled.is_(True)) | (Lead.is_overdue.is_(True))).count()
        total_inr = sum((ld.estimated_annual_business_potential_inr or 0.0) for ld in leads)
        answer = (
            f"Found {total} stalled or overdue opportunities"
            + (f" in {territory_filter}" if territory_filter else "")
            + (f" ({area_filter})" if area_filter else "")
            + f". Top {len(leads)} accounts represent INR {total_inr / 100000:.1f}L in annual potential. "
            f"Recommend triggering recovery outreach for escalated accounts first."
        )
    elif any(w in low for w in ("unassigned", "pending assignment", "assign")):
        leads = (
            base.filter(Lead.assignment_status == "Pending")
            .order_by(Lead.blended_score.desc())
            .limit(8)
            .all()
        )
        total = base.filter(Lead.assignment_status == "Pending").count()
        answer = (
            f"There are {total} leads pending representative assignment"
            + (f" in {territory_filter}" if territory_filter else "")
            + ". Showing the highest-scoring pending leads ready for intelligent matching or batch optimization."
        )
    elif any(w in low for w in ("consent", "dpdp", "compliance", "ucpmp")):
        leads = (
            base.filter(Lead.consent_status != "Yes")
            .order_by(Lead.blended_score.desc())
            .limit(8)
            .all()
        )
        total = base.filter(Lead.consent_status != "Yes").count()
        answer = (
            f"{total} active leads lack verified DPDP 'Yes' consent. Promotional messaging is automatically "
            f"blocked for these accounts until opt-in consent is captured."
        )
    elif any(w in low for w in ("rep", "workload", "capacity", "team")) and current_user.role != "rep":
        reps = db.query(SalesRepresentative).all()
        if territory_filter:
            reps = [r for r in reps if r.territory == territory_filter]
        reps.sort(key=lambda r: (r.max_active_leads - r.current_open_leads), reverse=True)
        top_reps = reps[:5]
        rep_lines = ", ".join(
            f"{r.representative_name} ({r.territory}, {r.current_open_leads}/{r.max_active_leads} open, {r.availability_status})"
            for r in top_reps
        )
        return {
            "answer": f"Representatives with highest available capacity: {rep_lines}.",
            "matched_leads": [],
            "suggested_follow_ups": ["Show pending high-priority leads", "Which leads are stalled?"],
        }
    else:
        if any(w in low for w in ("high", "top", "best", "hot", "priority", "convert")):
            base = base.filter(Lead.priority_category == "High")
        leads = base.order_by(Lead.blended_score.desc()).limit(8).all()
        total = base.count()
        avg_prob = (
            sum(ld.ml_conversion_probability or 0 for ld in leads) / len(leads) * 100
            if leads
            else 0.0
        )
        answer = (
            f"Identified {total} matching leads"
            + (f" in {territory_filter}" if territory_filter else "")
            + (f" for {area_filter}" if area_filter else "")
            + f". Top {len(leads)} have an average ML conversion probability of {avg_prob:.1f}%."
        )

    return {
        "answer": answer,
        "matched_leads": [_lead_card(ld) for ld in leads],
        "suggested_follow_ups": [
            "Which high-priority leads are stalled?",
            "Show unassigned Oncology leads",
            "Which leads need DPDP consent?",
        ],
    }


def _lead_card(ld: Lead) -> dict[str, Any]:
    return {
        "lead_id": ld.lead_id,
        "organization_name": ld.organization_name,
        "territory": ld.territory,
        "therapeutic_area": ld.therapeutic_area,
        "product_interest": ld.product_interest,
        "blended_score": ld.blended_score,
        "priority_category": ld.priority_category,
        "opportunity_stage": ld.opportunity_stage,
        "assignment_status": ld.assignment_status,
        "assigned_rep_id": ld.assigned_rep_id,
        "is_stalled": ld.is_stalled,
        "consent_status": ld.consent_status,
        "estimated_annual_business_potential_inr": ld.estimated_annual_business_potential_inr,
    }
