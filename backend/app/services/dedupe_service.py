"""Duplicate detection (blocking + RapidFuzz + TF-IDF cosine embeddings) and golden-record merge."""

from __future__ import annotations

import json
import re
from typing import Any

from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import Session

from app.models import DuplicateCandidate, Interaction, Lead
from app.services.audit import log_audit
from app.services.enrichment_service import is_valid_email, normalize_phone

GENERIC_ORG_WORDS = {
    "hospital", "multi-specialty", "multispecialty", "clinic", "family",
    "diagnostic", "diagnostics", "laboratory", "labs", "pathology",
    "pharmacy", "medicals", "medical", "centre", "center", "institute",
    "sciences", "life", "research", "foundation", "healthcare", "distribution",
    "distributors", "agencies", "pharma", "of", "the", "and",
}


def _strip_org_core(org_name: str | None, city: str | None = None) -> str:
    if not org_name:
        return ""
    text = org_name.lower()
    if city:
        text = re.sub(rf"\b{re.escape(city.lower())}\b", " ", text)
    tokens = re.findall(r"[a-z0-9]+", text)
    core = [t for t in tokens if t not in GENERIC_ORG_WORDS]
    return " ".join(core) if core else " ".join(tokens)


def _contact_similarity(c1: str | None, c2: str | None) -> float:
    if not c1 or not c2:
        return 0.0
    n1, n2 = c1.strip().lower(), c2.strip().lower()
    if n1 == n2:
        return 1.0
    p1 = n1.replace(".", " ").split()
    p2 = n2.replace(".", " ").split()
    # Handle initial match like "S. Desai" vs "Sneha Desai"
    if len(p1) >= 2 and len(p2) >= 2 and p1[-1] == p2[-1] and p1[0][0] == p2[0][0]:
        return 0.92
    return fuzz.token_sort_ratio(n1, n2) / 100.0


def compute_pair_similarity(
    l1: Lead,
    l2: Lead,
    tfidf_sim: float = 0.0,
) -> tuple[float, list[str]]:
    """Compute composite duplicate confidence in [0, 1] with human-readable reasons."""
    reasons: list[str] = []
    score = 0.0

    e1 = l1.email.strip().lower() if is_valid_email(l1.email) else None
    e2 = l2.email.strip().lower() if is_valid_email(l2.email) else None
    p1, p1_ok = normalize_phone(l1.phone)
    p2, p2_ok = normalize_phone(l2.phone)

    email_match = bool(e1 and e2 and e1 == e2)
    phone_match = bool(p1_ok and p2_ok and p1 and p2 and p1 == p2)

    org1 = (l1.organization_name or "").strip().lower()
    org2 = (l2.organization_name or "").strip().lower()
    org_fuzz = fuzz.token_sort_ratio(org1, org2) / 100.0 if org1 and org2 else 0.0

    core1 = _strip_org_core(l1.organization_name, l1.city)
    core2 = _strip_org_core(l2.organization_name, l2.city)
    core_fuzz = fuzz.token_sort_ratio(core1, core2) / 100.0 if core1 and core2 else 0.0
    contact_sim = _contact_similarity(l1.contact_person, l2.contact_person)
    same_city = bool(l1.city and l2.city and l1.city.strip().lower() == l2.city.strip().lower())

    if email_match and phone_match:
        score = 0.98 if org_fuzz >= 0.85 else 0.94
        reasons.append("Exact normalized email & phone match")
    elif email_match:
        score = 0.93 if (org_fuzz >= 0.80 or same_city) else 0.86
        reasons.append("Exact normalized email match")
    elif phone_match:
        score = 0.92 if (org_fuzz >= 0.80 or same_city) else 0.84
        reasons.append("Exact normalized 10-digit phone match")
    elif same_city and core_fuzz >= 0.88 and contact_sim >= 0.80:
        score = min(0.91, 0.45 * core_fuzz + 0.30 * contact_sim + 0.25 * max(org_fuzz, tfidf_sim))
        reasons.append("Same city + high organization & contact match")

    if org_fuzz >= 0.90 and score > 0:
        reasons.append(f"Organization fuzzy match {int(org_fuzz * 100)}%")
    if contact_sim >= 0.85 and score > 0:
        reasons.append(f"Contact match ({l1.contact_person} ~ {l2.contact_person})")
    if tfidf_sim >= 0.70 and score > 0:
        reasons.append(f"Embedding cosine similarity {tfidf_sim:.2f}")

    return round(min(1.0, score), 4), reasons


def scan_duplicates_for_all_leads(db: Session, min_threshold: float = 0.75) -> dict[str, int]:
    """Scan non-merged leads with blocking + RapidFuzz + TF-IDF embeddings."""
    leads = (
        db.query(Lead)
        .filter(Lead.is_merged.is_(False))
        .order_by(Lead.lead_id.asc())
        .all()
    )
    if len(leads) < 2:
        return {"scanned": len(leads), "candidates_found": 0, "high_confidence": 0}

    corpus = [
        f"{ld.organization_name or ''} {ld.city or ''} {ld.contact_person or ''} {ld.therapeutic_area or ''}"
        for ld in leads
    ]
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
    tfidf_mat = vec.fit_transform(corpus)
    sim_matrix = (tfidf_mat @ tfidf_mat.T).toarray()

    # Clear prior pending candidates for clean rescan
    db.query(DuplicateCandidate).filter(DuplicateCandidate.status == "Pending").delete()

    existing_resolved = {
        tuple(sorted([c.lead_id_1, c.lead_id_2]))
        for c in db.query(DuplicateCandidate).filter(DuplicateCandidate.status != "Pending").all()
    }

    # Build blocking buckets: by territory, valid email, valid phone
    buckets: dict[str, list[int]] = {}
    for idx, ld in enumerate(leads):
        if ld.territory:
            buckets.setdefault(f"t:{ld.territory}", []).append(idx)
        if is_valid_email(ld.email):
            buckets.setdefault(f"e:{ld.email.strip().lower()}", []).append(idx)
        ph, ph_ok = normalize_phone(ld.phone)
        if ph_ok and ph:
            buckets.setdefault(f"p:{ph}", []).append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    found = 0
    high_conf = 0

    for idxs in buckets.values():
        if len(idxs) < 2:
            continue
        for i_pos in range(len(idxs)):
            for j_pos in range(i_pos + 1, len(idxs)):
                i, j = min(idxs[i_pos], idxs[j_pos]), max(idxs[i_pos], idxs[j_pos])
                if (i, j) in seen_pairs:
                    continue
                seen_pairs.add((i, j))

                l1, l2 = leads[i], leads[j]
                if tuple(sorted([l1.lead_id, l2.lead_id])) in existing_resolved:
                    continue

                cos_sim = float(sim_matrix[i, j])
                conf, reasons = compute_pair_similarity(l1, l2, tfidf_sim=cos_sim)
                if conf >= min_threshold:
                    db.add(
                        DuplicateCandidate(
                            lead_id_1=l1.lead_id,
                            lead_id_2=l2.lead_id,
                            confidence_score=conf,
                            reasons_json=json.dumps(reasons),
                            status="Pending",
                        )
                    )
                    found += 1
                    if conf >= 0.92:
                        high_conf += 1

    db.commit()
    return {"scanned": len(leads), "candidates_found": found, "high_confidence": high_conf}


def detect_duplicates_for_lead(lead: Lead, db: Session, min_threshold: float = 0.75) -> list[DuplicateCandidate]:
    """Detect duplicates for a newly captured lead against existing active leads."""
    others = (
        db.query(Lead)
        .filter(Lead.lead_id != lead.lead_id, Lead.is_merged.is_(False))
        .all()
    )
    created: list[DuplicateCandidate] = []
    for other in others:
        # Quick pre-filter: same territory or matching email/phone
        same_terr = bool(lead.territory and other.territory and lead.territory == other.territory)
        e_match = is_valid_email(lead.email) and is_valid_email(other.email) and lead.email.lower() == other.email.lower()
        p1, ok1 = normalize_phone(lead.phone)
        p2, ok2 = normalize_phone(other.phone)
        p_match = ok1 and ok2 and p1 == p2
        if not (same_terr or e_match or p_match):
            continue

        conf, reasons = compute_pair_similarity(lead, other, tfidf_sim=0.8 if (e_match or p_match) else 0.65)
        if conf >= min_threshold:
            cand = DuplicateCandidate(
                lead_id_1=other.lead_id,
                lead_id_2=lead.lead_id,
                confidence_score=conf,
                reasons_json=json.dumps(reasons),
                status="Pending",
            )
            db.add(cand)
            created.append(cand)

            # Auto-route to existing owner if high confidence & other already has an owner
            if conf >= 0.92 and other.assigned_rep_id and not lead.assigned_rep_id:
                lead.recommended_rep_id = other.assigned_rep_id
                lead.assigned_rep_id = other.assigned_rep_id
                lead.assignment_status = "Assigned"
    return created


def resolve_duplicate_candidate(
    candidate: DuplicateCandidate,
    action: str,
    primary_lead_id: str | None,
    actor_username: str,
    actor_role: str,
    db: Session,
) -> dict[str, Any]:
    """Resolve a duplicate candidate: Merged (golden record), Keep both, or Not a duplicate."""
    from datetime import datetime, timezone

    l1 = db.query(Lead).filter(Lead.lead_id == candidate.lead_id_1).first()
    l2 = db.query(Lead).filter(Lead.lead_id == candidate.lead_id_2).first()
    if not l1 or not l2:
        raise ValueError("One or both duplicate leads not found.")

    if action == "Merged":
        primary = l1 if (primary_lead_id is None or primary_lead_id == l1.lead_id) else l2
        secondary = l2 if primary.lead_id == l1.lead_id else l1

        # Survivorship rules: retain richest non-null fields & highest engagement/potential
        survivorship_fields = [
            "organization_type", "city", "territory", "state", "contact_person",
            "contact_role", "email", "phone", "product_interest", "therapeutic_area",
            "preferred_channel", "consent_date",
        ]
        for f in survivorship_fields:
            if not getattr(primary, f) and getattr(secondary, f):
                setattr(primary, f, getattr(secondary, f))

        if (secondary.estimated_annual_business_potential_inr or 0) > (primary.estimated_annual_business_potential_inr or 0):
            primary.estimated_annual_business_potential_inr = secondary.estimated_annual_business_potential_inr
        primary.website_visits = max(primary.website_visits or 0, secondary.website_visits or 0)
        primary.webinar_attendance_count = max(primary.webinar_attendance_count or 0, secondary.webinar_attendance_count or 0)
        primary.demo_requested = max(primary.demo_requested or 0, secondary.demo_requested or 0)
        primary.quotation_requested = max(primary.quotation_requested or 0, secondary.quotation_requested or 0)
        primary.historical_interaction_count = (primary.historical_interaction_count or 0) + (secondary.historical_interaction_count or 0)
        if not primary.assigned_rep_id and secondary.assigned_rep_id:
            primary.assigned_rep_id = secondary.assigned_rep_id
            primary.assignment_status = "Assigned"
        if primary.consent_status != "Yes" and secondary.consent_status == "Yes":
            primary.consent_status = "Yes"
            primary.consent_date = secondary.consent_date

        # Re-link interactions from secondary to primary
        db.query(Interaction).filter(Interaction.lead_id == secondary.lead_id).update(
            {"lead_id": primary.lead_id}
        )

        secondary.is_merged = True
        secondary.merged_into_lead_id = primary.lead_id
        candidate.status = "Merged"
        candidate.primary_lead_id = primary.lead_id
    else:
        candidate.status = action  # "Keep both" or "Not a duplicate"
        candidate.primary_lead_id = primary_lead_id

    candidate.decided_by = actor_username
    candidate.decided_at = datetime.now(timezone.utc)

    log_audit(
        db=db,
        actor_username=actor_username,
        actor_role=actor_role,
        action=f"duplicate_{action.lower().replace(' ', '_')}",
        entity_type="duplicate_candidate",
        entity_id=str(candidate.id),
        old_value={"lead_id_1": l1.lead_id, "lead_id_2": l2.lead_id},
        new_value={"status": candidate.status, "primary_lead_id": candidate.primary_lead_id},
    )
    db.commit()
    return {
        "id": candidate.id,
        "status": candidate.status,
        "primary_lead_id": candidate.primary_lead_id,
    }
