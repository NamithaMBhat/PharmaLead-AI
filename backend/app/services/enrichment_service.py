"""Lead validation, missing-information detection, and multimodal NLP enrichment."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models import EnrichmentSuggestion, Lead, Product, Territory
from app.services.settings_service import get_setting

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

ORG_TYPE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Multi-specialty Hospital", ("hospital", "institute of medical sciences", "medical college", "multispecialty", "multi-specialty", "nursing home")),
    ("Diagnostic Laboratory", ("diagnostic", "pathology", "lab", "laboratory", "diagnostics")),
    ("Research Institution", ("research", "foundation", "life sciences institute", "icmr", "biotech")),
    ("Distributor", ("distributor", "distribution", "agencies", "agency", "stockist", "wholesaler")),
    ("Pharmacy Chain", ("pharmacy", "medicals", "chemist", "pharma store", "apollo pharmacy", "medplus")),
    ("Clinic", ("clinic", "polyclinic", "care centre", "medical centre", "health centre")),
]

THERAPEUTIC_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Oncology", ("oncology", "cancer", "tumor", "chemo", "oncocare")),
    ("Cardiology", ("cardiology", "cardiac", "heart", "cardiomed", "hypertension")),
    ("Diagnostics", ("diagnostic", "diagnostics", "assay", "panel", "biomarker", "dxsure", "rapiddx")),
    ("Vaccines", ("vaccine", "vaccines", "immunization", "vaxprotect")),
    ("Critical Care", ("critical care", "icu", "ventilator", "sepsis", "criticalcare")),
    ("General Medicine", ("general medicine", "primary care", "medicore", "antibiotic", "fever")),
]

PINCODE_PREFIX_TERRITORY = {
    "56": ("Karnataka South", "Karnataka", "Bengaluru"),
    "57": ("Karnataka South", "Karnataka", "Mysuru"),
    "58": ("Karnataka North", "Karnataka", "Dharwad"),
    "59": ("Karnataka North", "Karnataka", "Belagavi"),
    "67": ("Kerala", "Kerala", "Kozhikode"),
    "68": ("Kerala", "Kerala", "Kochi"),
    "69": ("Kerala", "Kerala", "Thiruvananthapuram"),
    "40": ("Maharashtra West", "Maharashtra", "Mumbai"),
    "41": ("Maharashtra West", "Maharashtra", "Pune"),
    "42": ("Maharashtra West", "Maharashtra", "Nashik"),
    "60": ("Tamil Nadu", "Tamil Nadu", "Chennai"),
    "62": ("Tamil Nadu", "Tamil Nadu", "Madurai"),
    "64": ("Tamil Nadu", "Tamil Nadu", "Coimbatore"),
    "50": ("Telangana", "Telangana", "Hyderabad"),
}


def is_valid_email(email: str | None) -> bool:
    if not email:
        return False
    s = str(email).strip()
    return bool(EMAIL_REGEX.match(s))


def normalize_phone(phone: str | None) -> tuple[str | None, bool]:
    """Return (normalized +91XXXXXXXXXX or None, is_valid)."""
    if not phone:
        return None, False
    digits = re.sub(r"\D", "", str(phone))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    # Reject dummy or short numbers (e.g., 98765, 1234567890)
    if len(digits) != 10 or digits[0] not in "6789" or digits in {"9876543210", "1234567890"}:
        return str(phone).strip(), False
    return f"+91{digits}", True


def evaluate_completeness(lead: Lead, db: Session) -> tuple[str, list[dict[str, str]]]:
    """Check missing or invalid fields across assignment, outreach, and important tiers."""
    tiers = get_setting(db, "completeness_tiers")
    missing: list[dict[str, str]] = []

    def _present(val: Any) -> bool:
        return val is not None and str(val).strip() != "" and str(val).strip().lower() != "nan"

    email_ok = is_valid_email(lead.email)
    _, phone_ok = normalize_phone(lead.phone)

    for field in tiers.get("assignment_blocking", []):
        if not _present(getattr(lead, field, None)):
            missing.append({"field": field, "tier": "assignment_blocking", "issue": "missing"})

    if (lead.consent_status or "Unknown") != "Yes":
        missing.append(
            {
                "field": "consent_status",
                "tier": "outreach_blocking",
                "issue": f"consent is {lead.consent_status or 'Unknown'}",
            }
        )
    if not email_ok and not phone_ok:
        missing.append(
            {
                "field": "contact_channel",
                "tier": "outreach_blocking",
                "issue": "no valid email or phone",
            }
        )

    if _present(lead.email) and not email_ok:
        missing.append({"field": "email", "tier": "important", "issue": "invalid"})
    elif not _present(lead.email):
        missing.append({"field": "email", "tier": "important", "issue": "missing"})

    if _present(lead.phone) and not phone_ok:
        missing.append({"field": "phone", "tier": "important", "issue": "invalid"})
    elif not _present(lead.phone):
        missing.append({"field": "phone", "tier": "important", "issue": "missing"})

    for field in tiers.get("important", []):
        if not _present(getattr(lead, field, None)):
            missing.append({"field": field, "tier": "important", "issue": "missing"})

    blocking_count = sum(
        1 for m in missing if m["tier"] in ("assignment_blocking", "outreach_blocking")
    )
    if blocking_count > 0:
        status = "Incomplete"
    elif missing:
        status = "Needs Review"
    else:
        status = "Complete"
    return status, missing


def _infer_city_and_territory(
    text: str, territories: list[Territory]
) -> tuple[str | None, str | None, str | None]:
    low = text.lower()
    # Check Bangalore -> Bengaluru alias
    alias_map = {
        "bangalore": "Bengaluru",
        "mysore": "Mysuru",
        "hubli": "Hubballi",
        "belgaum": "Belagavi",
        "shimoga": "Shivamogga",
        "trivandrum": "Thiruvananthapuram",
        "cochin": "Kochi",
        "calicut": "Kozhikode",
        "trichy": "Tiruchirappalli",
        "bombay": "Mumbai",
    }
    for alias, canonical in alias_map.items():
        if alias in low:
            low = f"{low} {canonical.lower()}"

    for terr in territories:
        cities = [c.strip() for c in terr.cities_covered.split(",") if c.strip()]
        for city in cities:
            if re.search(rf"\b{re.escape(city.lower())}\b", low):
                return city, terr.territory, terr.state

    # Fallback pincode lookup
    pin_match = re.search(r"\b([1-9]\d{5})\b", text)
    if pin_match:
        prefix = pin_match.group(1)[:2]
        if prefix in PINCODE_PREFIX_TERRITORY:
            t_name, state_name, city_name = PINCODE_PREFIX_TERRITORY[prefix]
            return city_name, t_name, state_name
    return None, None, None


def generate_enrichment_suggestions(lead: Lead, db: Session) -> list[EnrichmentSuggestion]:
    """Inspect lead name/message and create pending EnrichmentSuggestion records for missing fields."""
    territories = db.query(Territory).all()
    products = db.query(Product).all()
    combined = " ".join(
        filter(None, [lead.organization_name, lead.inquiry_message, lead.source_campaign])
    )
    combined_low = combined.lower()

    # Clear prior pending suggestions so re-enrichment is idempotent
    db.query(EnrichmentSuggestion).filter(
        EnrichmentSuggestion.lead_id == lead.lead_id,
        EnrichmentSuggestion.status == "Pending",
    ).delete()

    suggestions: list[EnrichmentSuggestion] = []

    def _add(field_name: str, val: str, conf: float, snippet: str) -> None:
        item = EnrichmentSuggestion(
            lead_id=lead.lead_id,
            field_name=field_name,
            suggested_value=val,
            confidence=conf,
            source_snippet=snippet[:240],
            status="Pending",
        )
        db.add(item)
        suggestions.append(item)

    if not lead.organization_type:
        for org_type, kws in ORG_TYPE_KEYWORDS:
            if any(kw in combined_low for kw in kws):
                _add(
                    "organization_type",
                    org_type,
                    0.92,
                    f"Inferred from '{lead.organization_name or lead.inquiry_message}'",
                )
                break

    if not lead.city or not lead.territory:
        city, terr, state = _infer_city_and_territory(combined, territories)
        if city and not lead.city:
            _add("city", city, 0.94, f"Matched city '{city}' from text")
        if terr and not lead.territory:
            _add("territory", terr, 0.94, f"Mapped city '{city}' to {terr}")
        if state and not lead.state:
            _add("state", state, 0.94, f"Mapped territory to {state}")

    if not lead.product_interest:
        matched_prod = None
        for prod in products:
            if prod.product_name.lower() in combined_low:
                matched_prod = prod
                break
        if matched_prod is None and lead.therapeutic_area:
            area_prods = [p for p in products if p.therapeutic_area == lead.therapeutic_area]
            if area_prods:
                matched_prod = area_prods[0]
        if matched_prod:
            conf = 0.95 if matched_prod.product_name.lower() in combined_low else 0.78
            _add(
                "product_interest",
                matched_prod.product_name,
                conf,
                f"Matched therapeutic area '{matched_prod.therapeutic_area}'",
            )

    if not lead.therapeutic_area:
        for area, kws in THERAPEUTIC_KEYWORDS:
            if any(kw in combined_low for kw in kws):
                _add("therapeutic_area", area, 0.90, f"Detected '{area}' keywords in inquiry")
                break

    if not lead.contact_person and lead.inquiry_message:
        m = re.search(r"(?:Dr\.?|Mr\.?|Ms\.?|Mrs\.?)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", lead.inquiry_message)
        if m:
            _add("contact_person", m.group(0).strip(), 0.85, "Extracted contact name from inquiry text")

    return suggestions


def parse_multimodal_text(
    raw_text: str,
    db: Session,
    channel: str = "voice_note",
) -> dict[str, Any]:
    """Extract structured pharma lead fields from business card text, WhatsApp, or Kannada/Hindi/English notes."""
    territories = db.query(Territory).all()
    products = db.query(Product).all()
    text = raw_text.strip()
    low = text.lower()

    # Translate/normalize common Kannada & Hindi transliterated sales phrases
    intent_demo_kws = (
        "demo", "demonstration", "trial", "beku", "torisi", "chahiye", "dikhaiye", "sample"
    )
    intent_quote_kws = (
        "quote", "quotation", "price", "rate", "pricing", "cost", "dar", "bela", "estimate", "rfq"
    )

    email_match = re.search(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", text)
    phone_match = re.search(r"(?:\+?91[\-\s]?)?[6-9]\d{4}[\-\s]?\d{5}", text)
    pin_match = re.search(r"\b([1-9]\d{5})\b", text)

    # Contact person extraction
    contact_person = None
    doc_match = re.search(
        r"(?:Dr\.?|Prof\.?|Mr\.?|Ms\.?|Mrs\.?)\s+([A-Za-z]+(?:\s+[A-Za-z]+){0,2})",
        text,
        re.IGNORECASE,
    )
    if doc_match:
        contact_person = doc_match.group(0).strip().title()

    # Organization name extraction
    org_name = None
    org_patterns = [
        r"([A-Z][A-Za-z0-9&\.\-\s]{2,45}(?:Hospital|Clinic|Diagnostics|Diagnostic Laboratory|Laboratory|Labs|Pharmacy|Medicals|Institute|Foundation|Distributors|Agencies|Centre))",
    ]
    for pat in org_patterns:
        om = re.search(pat, text, re.IGNORECASE)
        if om:
            org_name = om.group(1).strip(" ,.-")
            break
    if not org_name:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for ln in lines:
            if "@" not in ln and not re.search(r"\d{8,}", ln) and (not contact_person or contact_person.lower() not in ln.lower()):
                org_name = ln[:120]
                break

    org_type = None
    for ot, kws in ORG_TYPE_KEYWORDS:
        if any(kw in low for kw in kws):
            org_type = ot
            break

    city, territory, state = _infer_city_and_territory(text, territories)
    if org_name and city and city.lower() not in org_name.lower():
        org_name = f"{org_name}, {city}"

    therapeutic_area = None
    product_interest = None
    for prod in products:
        if prod.product_name.lower() in low:
            product_interest = prod.product_name
            therapeutic_area = prod.therapeutic_area
            break
    if not therapeutic_area:
        for area, kws in THERAPEUTIC_KEYWORDS:
            if any(kw in low for kw in kws):
                therapeutic_area = area
                area_prods = [p for p in products if p.therapeutic_area == area]
                if area_prods:
                    product_interest = area_prods[0].product_name
                break

    demo_requested = 1 if any(kw in low for kw in intent_demo_kws) else 0
    quotation_requested = 1 if any(kw in low for kw in intent_quote_kws) else 0

    est_value = 500000.0
    lakh_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakh|lac|lakhs|lacs|L)\b", text, re.IGNORECASE)
    if lakh_match:
        est_value = float(lakh_match.group(1)) * 100000.0
    elif org_type == "Multi-specialty Hospital":
        est_value = 2200000.0
    elif org_type == "Distributor":
        est_value = 1800000.0
    elif org_type == "Diagnostic Laboratory":
        est_value = 1100000.0

    norm_ph, _ = normalize_phone(phone_match.group(0)) if phone_match else (None, False)
    detected_lang = "English"
    if any(w in low for w in ("namaskara", "beku", "torisi", "dhanyavada", "bela")):
        detected_lang = "Kannada / English"
    elif any(w in low for w in ("namaste", "chahiye", "dikhaiye", "kripya", "bhejiye")):
        detected_lang = "Hindi / English"

    return {
        "source_channel": channel,
        "detected_language": detected_lang,
        "organization_name": org_name or "Field Captured Healthcare Lead",
        "organization_type": org_type or "Multi-specialty Hospital",
        "city": city or "Bengaluru",
        "territory": territory or "Karnataka South",
        "state": state or "Karnataka",
        "pincode": pin_match.group(1) if pin_match else None,
        "contact_person": contact_person,
        "contact_role": "Chief Medical Officer" if (org_type or "").endswith("Hospital") else "Procurement Lead",
        "email": email_match.group(0).lower() if email_match else None,
        "phone": norm_ph,
        "product_interest": product_interest,
        "therapeutic_area": therapeutic_area or "Oncology",
        "estimated_annual_business_potential_inr": est_value,
        "demo_requested": demo_requested,
        "quotation_requested": quotation_requested,
        "preferred_channel": "WhatsApp" if channel == "whatsapp_note" else "Phone Call",
        "lead_source": "Medical Conference" if channel == "business_card" else "Sales Representative",
        "inquiry_message": text,
        "consent_status": "Yes" if ("consent" in low or "agree" in low or demo_requested or quotation_requested) else "Unknown",
    }


def apply_enrichment_to_lead(lead: Lead, db: Session) -> None:
    """Recompute completeness status and refresh suggestions without mutating raw fields silently."""
    lead.raw_email = lead.raw_email or lead.email
    lead.raw_phone = lead.raw_phone or lead.phone

    if lead.phone:
        norm_p, valid_p = normalize_phone(lead.phone)
        if valid_p and norm_p:
            lead.phone = norm_p

    if lead.email and is_valid_email(lead.email):
        lead.email = lead.email.strip().lower()

    status, missing = evaluate_completeness(lead, db)
    lead.completeness_status = status
    lead.missing_fields_json = json.dumps(missing)
    generate_enrichment_suggestions(lead, db)
