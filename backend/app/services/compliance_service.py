"""Compliance Guardrail Agent enforcing India DPDP Act 2023 and UCPMP 2024 rules."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models import Alert, ComplianceCheckLog, Lead
from app.services.audit import log_audit

# UCPMP 2024 & promotional compliance rules
BANNED_SUPERLATIVES = [
    (r"\b100%\s*(?:cure|effective|safe|success|guaranteed)\b", "Unsubstantiated 100% efficacy/safety claim (UCPMP Para 3.2: claims must be evidence-based)"),
    (r"\b(?:miracle|magic\s*bullet|wonder\s*drug|zero\s*side\s*effects|completely\s*risk[-\s]*free)\b", "Exaggerated/misleading therapeutic claim (UCPMP Para 3.3)"),
    (r"\b(?:best\s+in\s+(?:the\s+)?world|unmatched\s+superiority|beats\s+every\s+competitor|far\s+superior\s+to)\b", "Unsubstantiated comparative/superlative claim (UCPMP Para 3.4)"),
    (r"\b(?:guaranteed\s+cure|no\s+adverse\s+events)\b", "Prohibited guarantee of clinical outcome (UCPMP Para 3.2)"),
]

OFF_LABEL_PATTERNS = [
    (r"\boff[-\s]*label\b", "Explicit off-label promotion detected (UCPMP Para 3.1: promotion must strictly adhere to approved prescribing information)"),
    (r"\bunapproved\s+(?:indication|use|dosage)\b", "Promotion of unapproved indication (UCPMP Para 3.1)"),
]

INDUCEMENT_PATTERNS = [
    (r"\b(?:free\s+(?:trip|vacation|holiday|flight|hotel|stay)|sponsored\s+(?:travel|vacation|tourism|family\s+trip))\b", "Prohibited HCP travel/hospitality inducement (UCPMP 2024 Para 6 & 7)"),
    (r"\b(?:cash\s+(?:gift|reward|incentive|bonus)|kickback|gift\s+voucher|gold\s+coin|expensive\s+gift)\b", "Prohibited gift or pecuniary benefit to HCP (UCPMP 2024 Para 5)"),
    (r"\b(?:personal\s+favour|luxury\s+dinner)\b", "Prohibited hospitality/personal favour to HCP (UCPMP 2024 Para 7)"),
]

DPDP_RIGHTS_SUMMARY = [
    {
        "principle": "Consent & Notice (DPDP Act 2023, Sec. 5-6)",
        "enforcement": "Promotional outreach is blocked unless consent_status == 'Yes' with timestamped consent_date.",
    },
    {
        "principle": "Purpose Limitation & Data Minimisation (Sec. 4 & 8)",
        "enforcement": "Only business-contact fields needed for B2B healthcare engagement are collected; PII is masked before external LLM calls.",
    },
    {
        "principle": "Right to Erasure / Correction (Sec. 12)",
        "enforcement": "Compliance Officer / Admin can trigger Right to Erasure to anonymize PII while retaining immutable audit trail.",
    },
    {
        "principle": "UCPMP 2024 Promotional Guardrail",
        "enforcement": "Pre-send scanner blocks off-label claims, unsubstantiated superlatives, and HCP gifts/travel/hospitality inducements.",
    },
]


def mask_pii(text: str, lead: Lead | None = None) -> str:
    """Mask email, phone, and contact person before sending any prompt to an external LLM."""
    masked = text
    if lead:
        if lead.email:
            masked = masked.replace(lead.email, "[MASKED_EMAIL]")
        if lead.raw_email:
            masked = masked.replace(lead.raw_email, "[MASKED_EMAIL]")
        if lead.phone:
            masked = masked.replace(lead.phone, "[MASKED_PHONE]")
        if lead.raw_phone:
            masked = masked.replace(lead.raw_phone, "[MASKED_PHONE]")
        if lead.contact_person:
            masked = masked.replace(lead.contact_person, "[MASKED_HCP_NAME]")
    masked = re.sub(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", "[MASKED_EMAIL]", masked)
    masked = re.sub(r"(?:\+?91[\-\s]?)?[6-9]\d{9}\b", "[MASKED_PHONE]", masked)
    return masked


def evaluate_outreach_compliance(
    lead: Lead,
    draft_text: str,
    channel: str,
    actor_username: str,
    db: Session,
    persist_log: bool = True,
) -> dict[str, Any]:
    """Run DPDP consent gate + UCPMP promotional claim guardrail on a draft message."""
    flags: list[dict[str, str]] = []
    consent = (lead.consent_status or "Unknown").strip()

    if lead.is_erased:
        flags.append(
            {
                "severity": "BLOCK",
                "category": "DPDP_ERASURE",
                "clause": "DPDP Act 2023 Sec. 12",
                "message": "Lead exercised Right to Erasure; all outreach is permanently disabled.",
            }
        )
    elif consent == "No":
        flags.append(
            {
                "severity": "BLOCK",
                "category": "DPDP_CONSENT_DENIED",
                "clause": "DPDP Act 2023 Sec. 6",
                "message": "Consent status is 'No' (Opted Out). Promotional communication is strictly prohibited.",
            }
        )
    elif consent != "Yes":
        flags.append(
            {
                "severity": "BLOCK",
                "category": "DPDP_CONSENT_UNKNOWN",
                "clause": "DPDP Act 2023 Sec. 5-6",
                "message": "Explicit consent is 'Unknown'. Capture verifiable consent before sending promotional outreach.",
            }
        )
        # Ensure an open consent-capture alert exists
        existing_alert = (
            db.query(Alert)
            .filter(
                Alert.lead_id == lead.lead_id,
                Alert.alert_type == "consent_unknown",
                Alert.status == "Open",
            )
            .first()
        )
        if existing_alert is None:
            db.add(
                Alert(
                    lead_id=lead.lead_id,
                    rep_id=lead.assigned_rep_id,
                    alert_type="consent_unknown",
                    reason="Promotional draft requested while consent_status is Unknown.",
                    suggested_next_action="Send non-promotional consent verification request or capture opt-in during inbound call.",
                    status="Open",
                )
            )

    low_text = draft_text or ""
    for pat, msg in INDUCEMENT_PATTERNS:
        m = re.search(pat, low_text, re.IGNORECASE)
        if m:
            flags.append(
                {
                    "severity": "BLOCK",
                    "category": "UCPMP_INDUCEMENT",
                    "clause": "UCPMP 2024 Para 5-7",
                    "matched": m.group(0),
                    "message": msg,
                }
            )

    for pat, msg in OFF_LABEL_PATTERNS:
        m = re.search(pat, low_text, re.IGNORECASE)
        if m:
            flags.append(
                {
                    "severity": "BLOCK",
                    "category": "UCPMP_OFF_LABEL",
                    "clause": "UCPMP 2024 Para 3.1",
                    "matched": m.group(0),
                    "message": msg,
                }
            )

    for pat, msg in BANNED_SUPERLATIVES:
        m = re.search(pat, low_text, re.IGNORECASE)
        if m:
            flags.append(
                {
                    "severity": "WARN",
                    "category": "UCPMP_SUPERLATIVE",
                    "clause": "UCPMP 2024 Para 3.2-3.4",
                    "matched": m.group(0),
                    "message": msg,
                }
            )

    if any(f["severity"] == "BLOCK" for f in flags):
        verdict = "Blocked"
    elif flags:
        verdict = "Needs Edit"
    else:
        verdict = "Approved"

    compliant_rewrite = None
    if verdict == "Needs Edit":
        cleaned = draft_text
        for pat, _ in BANNED_SUPERLATIVES:
            cleaned = re.sub(pat, "clinically evaluated", cleaned, flags=re.IGNORECASE)
        compliant_rewrite = (
            f"{cleaned}\n\n"
            "[Compliance Note: Full prescribing information and peer-reviewed clinical data available upon request.]"
        )

    if persist_log:
        log_entry = ComplianceCheckLog(
            lead_id=lead.lead_id,
            checked_by=actor_username,
            channel=channel,
            draft_text=draft_text,
            consent_status=consent,
            verdict=verdict,
            flags_json=json.dumps(flags),
        )
        db.add(log_entry)
        db.flush()

    return {
        "lead_id": lead.lead_id,
        "channel": channel,
        "consent_status": consent,
        "verdict": verdict,
        "flags": flags,
        "compliant_suggestion": compliant_rewrite,
    }


def erase_lead_pii(lead: Lead, actor_username: str, actor_role: str, db: Session) -> Lead:
    """Execute DPDP Act 2023 Right to Erasure while preserving anonymized analytics & audit log."""
    old_snap = {
        "contact_person": "[REDACTED_IN_AUDIT]",
        "consent_status": lead.consent_status,
        "is_erased": lead.is_erased,
    }
    lead.contact_person = f"ERASED-{lead.lead_id}"
    lead.email = None
    lead.raw_email = None
    lead.phone = None
    lead.raw_phone = None
    lead.inquiry_message = "[Personal inquiry text erased under DPDP Act 2023 Right to Erasure]"
    lead.consent_status = "No"
    lead.is_erased = True
    lead.completeness_status = "Incomplete"
    log_audit(
        db=db,
        actor_username=actor_username,
        actor_role=actor_role,
        action="dpdp_right_to_erasure",
        entity_type="lead",
        entity_id=lead.lead_id,
        old_value=old_snap,
        new_value={"is_erased": True, "consent_status": "No"},
    )
    db.commit()
    db.refresh(lead)
    return lead
