"""Intelligent Lead Assignment Engine: Hard Filters + Weighted Fit + SciPy Batch Optimizer."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment
from sqlalchemy.orm import Session

from app.models import AssignmentHistory, Lead, Notification, SalesRepresentative
from app.services.audit import log_audit
from app.services.settings_service import get_setting

SEGMENT_ALIAS_MAP = {
    "Multi-specialty Hospital": "Hospitals",
    "Diagnostic Laboratory": "Diagnostic Labs",
    "Research Institution": "Research Institutions",
    "Distributor": "Distributors",
    "Pharmacy Chain": "Pharmacy Chains",
    "Clinic": "Clinics",
}


def _rep_feedback_bonus(rep_id: str, db: Session) -> float:
    """Compute small [-4, +4] feedback bonus based on historical manager acceptances/overrides."""
    rows = db.query(AssignmentHistory).filter(AssignmentHistory.chosen_rep_id == rep_id).all()
    if not rows:
        return 0.0
    accepted = sum(1 for r in rows if not r.is_override)
    overridden_in = sum(1 for r in rows if r.is_override)
    return min(4.0, (accepted * 0.3 + overridden_in * 0.8))


def evaluate_lead_assignment(
    lead: Lead,
    db: Session,
    reps_cache: list[SalesRepresentative] | None = None,
    weights_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate all reps for a lead: hard filters, weighted fit score, runners-up, and why-not explanations."""
    weights = weights_override or get_setting(db, "assignment_weights")
    reps = reps_cache or db.query(SalesRepresentative).all()

    w_terr = float(weights.get("territory", 30))
    w_area = float(weights.get("therapeutic_area", 25))
    w_seg = float(weights.get("segment", 15))
    w_work = float(weights.get("workload", 15))
    w_avail = float(weights.get("availability", 10))
    w_perf = float(weights.get("performance", 5))

    lead_seg = SEGMENT_ALIAS_MAP.get(lead.organization_type or "", lead.organization_type or "")

    # Pre-fetch assignment feedback counts in a single query instead of per-rep N+1 queries
    fb_rows = db.query(AssignmentHistory.chosen_rep_id, AssignmentHistory.is_override).all()
    fb_counts: dict[str, tuple[int, int]] = {}
    for rep_id_val, is_ov in fb_rows:
        acc, ov = fb_counts.get(rep_id_val, (0, 0))
        fb_counts[rep_id_val] = (acc + (0 if is_ov else 1), ov + (1 if is_ov else 0))

    eligible: list[dict[str, Any]] = []
    disqualified: list[dict[str, Any]] = []

    for rep in reps:
        hard_reasons: list[str] = []
        if rep.availability_status == "Unavailable":
            hard_reasons.append("Rep is Unavailable / on leave")
        if rep.current_open_leads >= rep.max_active_leads:
            hard_reasons.append(f"At capacity ({rep.current_open_leads}/{rep.max_active_leads} open leads)")
        if lead.territory and rep.territory != lead.territory:
            hard_reasons.append(f"Wrong territory ({rep.territory} != {lead.territory})")

        if hard_reasons:
            disqualified.append(
                {
                    "rep_id": rep.rep_id,
                    "representative_name": rep.representative_name,
                    "territory": rep.territory,
                    "availability_status": rep.availability_status,
                    "reasons": hard_reasons,
                }
            )
            continue

        # 1. Territory & City proximity
        terr_pts = w_terr
        city_bonus = 0.0
        if lead.city and rep.base_city and lead.city.strip().lower() == rep.base_city.strip().lower():
            city_bonus = 3.0

        # 2. Therapeutic specialization
        specs = [s.strip().lower() for s in rep.specializations.split(",")]
        area_match = bool(lead.therapeutic_area and lead.therapeutic_area.lower() in specs)
        area_pts = w_area if area_match else 0.0

        # 3. Customer segment expertise
        segs = [s.strip().lower() for s in rep.segment_expertise.split(",")]
        seg_match = bool(lead_seg and lead_seg.lower() in segs)
        seg_pts = w_seg if seg_match else round(w_seg * 0.25, 1)

        # 4. Available capacity
        free_ratio = max(0.0, (rep.max_active_leads - rep.current_open_leads) / max(1, rep.max_active_leads))
        work_pts = round(w_work * free_ratio, 2)

        # 5. Availability
        avail_pts = w_avail if rep.availability_status == "Available" else round(w_avail * 0.6, 2)

        # 6. Historical performance + feedback loop
        perf_ratio = min(1.0, (rep.historical_conversion_rate_pct or 0.0) / 30.0)
        perf_pts = round(w_perf * perf_ratio, 2)
        acc_cnt, ov_cnt = fb_counts.get(rep.rep_id, (0, 0))
        fb_bonus = min(4.0, (acc_cnt * 0.3 + ov_cnt * 0.8))

        total_fit = round(min(100.0, terr_pts + city_bonus + area_pts + seg_pts + work_pts + avail_pts + perf_pts + fb_bonus), 2)

        why_summary = []
        if area_match:
            why_summary.append(f"Specializes in {lead.therapeutic_area}")
        else:
            why_summary.append(f"No direct {lead.therapeutic_area} specialization")
        if city_bonus > 0:
            why_summary.append(f"Based in {rep.base_city} (same city)")
        if seg_match:
            why_summary.append(f"Segment expert ({lead_seg})")
        why_summary.append(f"Capacity {rep.max_active_leads - rep.current_open_leads} slots free ({rep.availability_status})")

        eligible.append(
            {
                "rep_id": rep.rep_id,
                "representative_name": rep.representative_name,
                "territory": rep.territory,
                "base_city": rep.base_city,
                "specializations": rep.specializations,
                "segment_expertise": rep.segment_expertise,
                "availability_status": rep.availability_status,
                "current_open_leads": rep.current_open_leads,
                "max_active_leads": rep.max_active_leads,
                "historical_conversion_rate_pct": rep.historical_conversion_rate_pct,
                "fit_score": total_fit,
                "summary": "; ".join(why_summary),
                "factor_breakdown": {
                    "territory_proximity": round(terr_pts + city_bonus, 2),
                    "therapeutic_match": area_pts,
                    "segment_expertise": seg_pts,
                    "workload_capacity": work_pts,
                    "availability": avail_pts,
                    "historical_performance": perf_pts,
                    "feedback_bonus": round(fb_bonus, 2),
                },
            }
        )

    eligible.sort(key=lambda r: r["fit_score"], reverse=True)
    recommended = eligible[0] if eligible else None
    runners_up = eligible[1:3]

    # Build "Why Rep A, Why Not Rep B" comparison notes
    same_terr_disq = [d for d in disqualified if any("territory" not in r.lower() for r in d["reasons"])]
    return {
        "lead_id": lead.lead_id,
        "recommended_rep": recommended,
        "runners_up": runners_up,
        "all_eligible": eligible,
        "disqualified_in_territory": same_terr_disq,
        "disqualified_count": len(disqualified),
    }


def assign_lead_to_rep(
    lead: Lead,
    chosen_rep_id: str,
    actor_username: str,
    actor_role: str,
    db: Session,
    override_reason: str | None = None,
) -> dict[str, Any]:
    """Assign a lead to a rep, update workload, record feedback history, and notify."""
    rep = db.query(SalesRepresentative).filter(SalesRepresentative.rep_id == chosen_rep_id).first()
    if rep is None:
        raise ValueError(f"Rep {chosen_rep_id} not found.")

    eval_res = evaluate_lead_assignment(lead, db)
    rec = eval_res["recommended_rep"]
    rec_rep_id = rec["rep_id"] if rec else None
    is_override = bool(rec_rep_id and rec_rep_id != chosen_rep_id)

    old_rep_id = lead.assigned_rep_id
    if old_rep_id and old_rep_id != chosen_rep_id:
        old_rep = db.query(SalesRepresentative).filter(SalesRepresentative.rep_id == old_rep_id).first()
        if old_rep and old_rep.current_open_leads > 0:
            old_rep.current_open_leads -= 1

    if old_rep_id != chosen_rep_id:
        rep.current_open_leads += 1

    lead.assigned_rep_id = chosen_rep_id
    lead.recommended_rep_id = rec_rep_id or chosen_rep_id
    lead.assignment_status = "Assigned"
    lead.assigned_at = datetime.now(timezone.utc)
    lead.assignment_recommendations_json = json.dumps(
        {
            "recommended": rec,
            "runners_up": eval_res["runners_up"],
            "disqualified_in_territory": eval_res["disqualified_in_territory"],
        }
    )

    history = AssignmentHistory(
        lead_id=lead.lead_id,
        recommended_rep_id=rec_rep_id,
        chosen_rep_id=chosen_rep_id,
        is_override=is_override,
        override_reason=override_reason,
        feedback_status="Overridden" if is_override else "Accepted",
        breakdown_json=json.dumps(rec["factor_breakdown"] if rec else {}),
        decided_by=actor_username,
    )
    db.add(history)

    # Notify rep
    db.add(
        Notification(
            recipient_username=chosen_rep_id.lower(),
            lead_id=lead.lead_id,
            notification_type="lead_assigned",
            title=f"New {lead.priority_category} Priority Lead Assigned",
            message=(
                f"{lead.organization_name} ({lead.therapeutic_area}, {lead.city}) "
                f"scored {lead.blended_score}/100 and was assigned to you."
            ),
        )
    )

    log_audit(
        db=db,
        actor_username=actor_username,
        actor_role=actor_role,
        action="assign_lead" if not is_override else "override_lead_assignment",
        entity_type="lead",
        entity_id=lead.lead_id,
        old_value={"assigned_rep_id": old_rep_id},
        new_value={
            "assigned_rep_id": chosen_rep_id,
            "recommended_rep_id": rec_rep_id,
            "is_override": is_override,
            "override_reason": override_reason,
        },
    )
    db.commit()
    return {
        "lead_id": lead.lead_id,
        "assigned_rep_id": chosen_rep_id,
        "representative_name": rep.representative_name,
        "is_override": is_override,
        "evaluation": eval_res,
    }


def batch_optimize_assignments(
    db: Session,
    actor_username: str,
    actor_role: str,
    lead_ids: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Use SciPy linear_sum_assignment across capacity slots so high-value leads are globally balanced."""
    query = db.query(Lead).filter(
        Lead.is_merged.is_(False),
        Lead.assignment_status == "Pending",
        Lead.completeness_status != "Incomplete",
    )
    if lead_ids:
        query = query.filter(Lead.lead_id.in_(lead_ids))
    pending_leads = query.order_by(Lead.blended_score.desc()).limit(limit).all()

    if not pending_leads:
        return {"assigned_count": 0, "assignments": []}

    reps = db.query(SalesRepresentative).all()
    # Expand each eligible rep into capacity slots (max 4 slots per rep per batch to preserve fairness)
    slots: list[SalesRepresentative] = []
    for rep in reps:
        if rep.availability_status == "Unavailable":
            continue
        free = max(0, rep.max_active_leads - rep.current_open_leads)
        for _ in range(min(free, 5)):
            slots.append(rep)

    if not slots:
        return {"assigned_count": 0, "assignments": [], "note": "No rep capacity slots available."}

    n_leads = len(pending_leads)
    n_slots = len(slots)
    cost_matrix = np.full((n_leads, n_slots), 1000.0, dtype=float)

    eval_cache: dict[str, dict[str, dict[str, Any]]] = {}
    for i, lead in enumerate(pending_leads):
        ev = evaluate_lead_assignment(lead, db, reps_cache=reps)
        by_rep = {item["rep_id"]: item for item in ev["all_eligible"]}
        eval_cache[lead.lead_id] = by_rep
        for j, slot_rep in enumerate(slots):
            if slot_rep.rep_id in by_rep:
                fit = by_rep[slot_rep.rep_id]["fit_score"]
                cost_matrix[i, j] = 100.0 - fit

    row_ind, col_ind = linear_sum_assignment(cost_matrix)
    assigned_results = []
    for r_idx, c_idx in zip(row_ind, col_ind):
        if cost_matrix[r_idx, c_idx] >= 900.0:
            continue
        lead = pending_leads[r_idx]
        rep = slots[c_idx]
        res = assign_lead_to_rep(lead, rep.rep_id, actor_username, actor_role, db)
        assigned_results.append(
            {
                "lead_id": lead.lead_id,
                "organization_name": lead.organization_name,
                "assigned_rep_id": rep.rep_id,
                "representative_name": rep.representative_name,
                "fit_score": eval_cache[lead.lead_id][rep.rep_id]["fit_score"],
            }
        )

    return {
        "assigned_count": len(assigned_results),
        "assignments": assigned_results,
    }
