"""Configurable Rule Scoring + ML Conversion Probability + Explainable SHAP-style Reasons."""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session

from app.models import Lead, Product, SalesRepresentative
from app.services.settings_service import get_setting

FEATURE_NAMES = [
    "org_tier_value",
    "business_potential_lakhs",
    "engagement_points",
    "demo_requested",
    "quotation_requested",
    "historical_interactions",
    "product_matched",
    "territory_coverage_ok",
    "consent_yes",
]

FEATURE_LABELS = {
    "org_tier_value": "Organization Tier",
    "business_potential_lakhs": "Annual Potential (INR)",
    "engagement_points": "Digital Engagement",
    "demo_requested": "Demo Request Intent",
    "quotation_requested": "Quotation Request Intent",
    "historical_interactions": "Prior Interactions",
    "product_matched": "Product-Area Alignment",
    "territory_coverage_ok": "Territory Specialist Coverage",
    "consent_yes": "Verified Outreach Consent",
}


class ConversionModelManager:
    """In-memory calibrated conversion probability model with exact additive attributions."""

    def __init__(self) -> None:
        self.scaler: StandardScaler | None = None
        self.clf: LogisticRegression | None = None
        self.base_log_odds: float = 0.0
        self.trained_samples: int = 0
        self.feature_means: np.ndarray | None = None

    @staticmethod
    def extract_features(
        lead: Lead,
        product_map: dict[str, str],
        covered_pairs: set[tuple[str, str]],
        org_scores: dict[str, float],
    ) -> np.ndarray:
        org_val = float(org_scores.get(lead.organization_type or "", 10.0))
        potential_lakhs = float(lead.estimated_annual_business_potential_inr or 0.0) / 100000.0
        eng_pts = float((lead.website_visits or 0) + 2 * (lead.webinar_attendance_count or 0))
        demo = float(lead.demo_requested or 0)
        quote = float(lead.quotation_requested or 0)
        hist = float(lead.historical_interaction_count or 0)
        prod_ok = 1.0 if (
            lead.product_interest
            and lead.therapeutic_area
            and product_map.get(lead.product_interest) == lead.therapeutic_area
        ) else 0.0
        cov_ok = 1.0 if (lead.territory, lead.therapeutic_area) in covered_pairs else 0.0
        consent_ok = 1.0 if (lead.consent_status == "Yes") else 0.0
        return np.array(
            [org_val, potential_lakhs, eng_pts, demo, quote, hist, prod_ok, cov_ok, consent_ok],
            dtype=float,
        )

    def fit_from_db(self, db: Session) -> dict[str, Any]:
        products = db.query(Product).all()
        product_map = {p.product_name: p.therapeutic_area for p in products}
        covered_pairs = _get_covered_territory_areas(db)
        cfg = get_setting(db, "scoring_weights")
        org_scores = cfg.get("org_type_scores", {})

        closed_leads = (
            db.query(Lead)
            .filter(Lead.opportunity_stage.in_(["Converted", "Lost"]), Lead.is_merged.is_(False))
            .all()
        )

        X_list = []
        y_list = []
        for ld in closed_leads:
            X_list.append(self.extract_features(ld, product_map, covered_pairs, org_scores))
            y_list.append(1 if ld.opportunity_stage == "Converted" else 0)

        # Augment with deterministic realistic pharma prior samples if few closed leads exist
        if len(X_list) < 30 or len(set(y_list)) < 2:
            rng = np.random.default_rng(42)
            for _ in range(180):
                org_v = rng.choice([20.0, 18.0, 17.0, 16.0, 14.0, 12.0])
                pot = float(rng.uniform(2.0, 35.0))
                eng = float(rng.integers(0, 26))
                demo = float(rng.choice([0, 1], p=[0.4, 0.6]))
                quote = float(rng.choice([0, 1], p=[0.65, 0.35]))
                hist = float(rng.integers(0, 16))
                prod_ok = float(rng.choice([0, 1], p=[0.1, 0.9]))
                cov_ok = float(rng.choice([0, 1], p=[0.15, 0.85]))
                cons = float(rng.choice([0, 1], p=[0.15, 0.85]))
                logit = (
                    -3.2
                    + 0.08 * (org_v - 14)
                    + 0.06 * pot
                    + 0.07 * eng
                    + 0.95 * demo
                    + 1.35 * quote
                    + 0.08 * hist
                    + 0.45 * prod_ok
                    + 0.35 * cov_ok
                    + 0.45 * cons
                )
                prob = 1.0 / (1.0 + math.exp(-logit))
                X_list.append(
                    np.array([org_v, pot, eng, demo, quote, hist, prod_ok, cov_ok, cons], dtype=float)
                )
                y_list.append(int(rng.random() < prob))

        X = np.vstack(X_list)
        y = np.array(y_list, dtype=int)

        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        clf = LogisticRegression(C=1.0, max_iter=500, random_state=42)
        clf.fit(X_scaled, y)

        self.scaler = scaler
        self.clf = clf
        self.feature_means = X.mean(axis=0)
        self.base_log_odds = float(clf.intercept_[0])
        self.trained_samples = len(y)
        return {
            "trained_samples": self.trained_samples,
            "positive_rate": round(float(y.mean()), 4),
        }

    def predict_with_shap(
        self,
        lead: Lead,
        product_map: dict[str, str],
        covered_pairs: set[tuple[str, str]],
        org_scores: dict[str, float],
        db: Session,
    ) -> tuple[float, list[dict[str, Any]]]:
        if self.clf is None or self.scaler is None or self.feature_means is None:
            self.fit_from_db(db)

        assert self.clf is not None and self.scaler is not None and self.feature_means is not None
        x = self.extract_features(lead, product_map, covered_pairs, org_scores)
        x_scaled = self.scaler.transform(x.reshape(1, -1))[0]
        prob = float(self.clf.predict_proba(x_scaled.reshape(1, -1))[0][1])

        # Exact linear SHAP attribution on standardized features relative to training mean
        # Since mean(x_scaled) == 0, phi_i = w_i * x_scaled_i
        coefs = self.clf.coef_[0]
        attributions = []
        for idx, fname in enumerate(FEATURE_NAMES):
            phi = float(coefs[idx] * x_scaled[idx])
            attributions.append(
                {
                    "feature": fname,
                    "label": FEATURE_LABELS[fname],
                    "raw_value": round(float(x[idx]), 2),
                    "shap_impact": round(phi, 4),
                    "direction": "positive" if phi >= 0 else "negative",
                    "description": _describe_feature_reason(fname, lead, x[idx], phi),
                }
            )
        attributions.sort(key=lambda item: abs(item["shap_impact"]), reverse=True)
        return prob, attributions


_model_manager = ConversionModelManager()


def _describe_feature_reason(fname: str, lead: Lead, val: float, phi: float) -> str:
    sign = "+" if phi >= 0 else ""
    if fname == "org_tier_value":
        return f"{lead.organization_type or 'Unknown Org'} segment ({sign}{phi:.2f} log-odds)"
    if fname == "business_potential_lakhs":
        return f"INR {val:.1f}L annual potential ({sign}{phi:.2f})"
    if fname == "engagement_points":
        return f"{int(lead.website_visits or 0)} site visits & {int(lead.webinar_attendance_count or 0)} webinars ({sign}{phi:.2f})"
    if fname == "demo_requested":
        return ("Demo requested" if val >= 1 else "No demo requested yet") + f" ({sign}{phi:.2f})"
    if fname == "quotation_requested":
        return ("Quotation requested" if val >= 1 else "No quotation requested yet") + f" ({sign}{phi:.2f})"
    if fname == "historical_interactions":
        return f"{int(val)} historical touchpoints ({sign}{phi:.2f})"
    if fname == "product_matched":
        return (f"Aligned product {lead.product_interest}" if val >= 1 else "Missing/unmatched product") + f" ({sign}{phi:.2f})"
    if fname == "territory_coverage_ok":
        return (f"Specialist coverage in {lead.territory}" if val >= 1 else "Limited territory specialist coverage") + f" ({sign}{phi:.2f})"
    return (f"DPDP consent verified" if val >= 1 else f"Consent is {lead.consent_status}") + f" ({sign}{phi:.2f})"


def _get_covered_territory_areas(db: Session) -> set[tuple[str, str]]:
    reps = (
        db.query(SalesRepresentative)
        .filter(SalesRepresentative.availability_status != "Unavailable")
        .all()
    )
    covered: set[tuple[str, str]] = set()
    for rep in reps:
        for spec in rep.specializations.split(","):
            s = spec.strip()
            if s:
                covered.add((rep.territory, s))
    return covered


def compute_rule_score(
    lead: Lead,
    weights: dict[str, Any],
    product_map: dict[str, str],
    covered_pairs: set[tuple[str, str]],
) -> tuple[int, list[dict[str, Any]]]:
    """Evaluate the 7 configurable business criteria from Suggested_Scoring_Rules."""
    breakdown: list[dict[str, Any]] = []

    # 1. Organization Type (default max 20)
    org_max = float(weights.get("organization_type_max", 20))
    org_scores = weights.get("org_type_scores", {})
    raw_org = float(org_scores.get(lead.organization_type or "", 8))
    org_pts = min(org_max, round(raw_org * (org_max / 20.0), 1))
    breakdown.append(
        {
            "factor": "Organization Type",
            "points": org_pts,
            "max_points": org_max,
            "reason": lead.organization_type or "Missing organization type (default base)",
        }
    )

    # 2. Product Interest (default max 15)
    prod_max = float(weights.get("product_interest_max", 15))
    if lead.product_interest and product_map.get(lead.product_interest) == lead.therapeutic_area:
        prod_pts = prod_max
        prod_reason = f"{lead.product_interest} matches {lead.therapeutic_area}"
    elif lead.product_interest:
        prod_pts = round(prod_max * 0.5, 1)
        prod_reason = f"{lead.product_interest} provided"
    else:
        prod_pts = 0.0
        prod_reason = "Product interest missing (enrichment suggested)"
    breakdown.append(
        {
            "factor": "Product Interest",
            "points": prod_pts,
            "max_points": prod_max,
            "reason": prod_reason,
        }
    )

    # 3. Business Potential (default max 20)
    bp_max = float(weights.get("business_potential_max", 20))
    inr = float(lead.estimated_annual_business_potential_inr or 0.0)
    if inr >= 2_000_000:
        bp_base = 20.0
    elif inr >= 1_000_000:
        bp_base = 15.0
    elif inr >= 400_000:
        bp_base = 10.0
    else:
        bp_base = 5.0 if inr > 0 else 0.0
    bp_pts = round(bp_base * (bp_max / 20.0), 1)
    breakdown.append(
        {
            "factor": "Business Potential",
            "points": bp_pts,
            "max_points": bp_max,
            "reason": f"INR {inr/100000:.1f}L est. annual value",
        }
    )

    # 4. Engagement (default max 15)
    eng_max = float(weights.get("engagement_max", 15))
    eng_raw = (lead.website_visits or 0) + 2 * (lead.webinar_attendance_count or 0)
    if eng_raw >= 20:
        eng_base = 15.0
    elif eng_raw >= 14:
        eng_base = 12.0
    elif eng_raw >= 8:
        eng_base = 8.0
    elif eng_raw >= 3:
        eng_base = 4.0
    else:
        eng_base = 0.0
    eng_pts = round(eng_base * (eng_max / 15.0), 1)
    breakdown.append(
        {
            "factor": "Digital Engagement",
            "points": eng_pts,
            "max_points": eng_max,
            "reason": f"{lead.website_visits or 0} visits + 2x{lead.webinar_attendance_count or 0} webinars = {eng_raw} pts",
        }
    )

    # 5. Purchase Intent (default max 15)
    pi_max = float(weights.get("purchase_intent_max", 15))
    if lead.quotation_requested:
        pi_base = 15.0
        pi_reason = "Quotation requested (high intent)"
    elif lead.demo_requested:
        pi_base = 10.0
        pi_reason = "Demo requested (elevated intent)"
    else:
        pi_base = 4.0
        pi_reason = "Product inquiry only"
    pi_pts = round(pi_base * (pi_max / 15.0), 1)
    breakdown.append(
        {
            "factor": "Purchase Intent",
            "points": pi_pts,
            "max_points": pi_max,
            "reason": pi_reason,
        }
    )

    # 6. Geography / Specialist Coverage (default max 5)
    geo_max = float(weights.get("geography_coverage_max", 5))
    if lead.territory and lead.therapeutic_area and (lead.territory, lead.therapeutic_area) in covered_pairs:
        geo_base = 5.0
        geo_reason = f"Active specialist rep covers {lead.therapeutic_area} in {lead.territory}"
    else:
        geo_base = 2.0
        geo_reason = "No active specialist match in territory"
    geo_pts = round(geo_base * (geo_max / 5.0), 1)
    breakdown.append(
        {
            "factor": "Territory Coverage",
            "points": geo_pts,
            "max_points": geo_max,
            "reason": geo_reason,
        }
    )

    # 7. Historical Interactions (default max 10)
    hist_max = float(weights.get("historical_interactions_max", 10))
    hc = int(lead.historical_interaction_count or 0)
    if hc >= 12:
        hist_base = 10.0
    elif hc >= 7:
        hist_base = 7.0
    elif hc >= 3:
        hist_base = 4.0
    else:
        hist_base = 0.0
    hist_pts = round(hist_base * (hist_max / 10.0), 1)
    breakdown.append(
        {
            "factor": "Historical Interactions",
            "points": hist_pts,
            "max_points": hist_max,
            "reason": f"{hc} prior interactions recorded",
        }
    )

    total = min(100, max(0, int(round(sum(item["points"] for item in breakdown)))))
    return total, breakdown


def _build_plain_english_summary(
    priority: str,
    blended_score: int,
    lead: Lead,
    shap_reasons: list[dict[str, Any]],
) -> str:
    top_pos = [r for r in shap_reasons if r["shap_impact"] > 0][:3]
    parts = []
    if lead.therapeutic_area:
        parts.append(f"{lead.therapeutic_area} {lead.organization_type or 'lead'}")
    if lead.city:
        parts.append(f"in {lead.city}")
    if lead.quotation_requested:
        parts.append("quotation requested")
    elif lead.demo_requested:
        parts.append("demo requested")
    for r in top_pos:
        if r["feature"] in ("business_potential_lakhs", "engagement_points", "historical_interactions"):
            parts.append(r["description"].split(" (")[0].lower())
    if not parts:
        parts.append("baseline profile evaluated")
    tag = "P1 High" if priority == "High" else ("P2 Medium" if priority == "Medium" else "P3 Low")
    return f"{tag} ({blended_score}/100): " + ", ".join(parts[:4])


def score_single_lead(
    lead: Lead,
    db: Session,
    weights_override: dict[str, Any] | None = None,
    product_map: dict[str, str] | None = None,
    covered_pairs: set[tuple[str, str]] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Score a single lead using rules + ML conversion model + SHAP attributions."""
    weights = weights_override or get_setting(db, "scoring_weights")
    if product_map is None:
        product_map = {p.product_name: p.therapeutic_area for p in db.query(Product).all()}
    if covered_pairs is None:
        covered_pairs = _get_covered_territory_areas(db)

    rule_score, breakdown = compute_rule_score(lead, weights, product_map, covered_pairs)
    ml_prob, shap_reasons = _model_manager.predict_with_shap(
        lead, product_map, covered_pairs, weights.get("org_type_scores", {}), db
    )

    ml_weight = float(weights.get("ml_blend_weight", 0.5))
    blended = int(round((1.0 - ml_weight) * rule_score + ml_weight * (ml_prob * 100.0)))
    blended = min(100, max(0, blended))

    thresholds = weights.get("priority_thresholds", {"high": 75, "medium": 50})
    high_t = int(thresholds.get("high", 75))
    med_t = int(thresholds.get("medium", 50))

    if blended >= high_t or rule_score >= high_t:
        priority = "High"
    elif blended >= med_t or rule_score >= med_t:
        priority = "Medium"
    else:
        priority = "Low"

    qual = "Qualified" if priority in ("High", "Medium") else "Nurture"
    if lead.completeness_status == "Incomplete" and not (lead.organization_type and lead.territory):
        qual = "Pending Info"

    summary = _build_plain_english_summary(priority, blended, lead, shap_reasons)

    if persist:
        lead.rule_score = rule_score
        lead.ml_conversion_probability = round(ml_prob, 4)
        lead.blended_score = blended
        lead.priority_category = priority
        lead.qualification_status = qual
        lead.score_breakdown_json = json.dumps(breakdown)
        lead.shap_reasons_json = json.dumps(shap_reasons[:5])
        lead.explainability_summary = summary

    return {
        "lead_id": lead.lead_id,
        "rule_score": rule_score,
        "ml_conversion_probability": round(ml_prob, 4),
        "blended_score": blended,
        "priority_category": priority,
        "qualification_status": qual,
        "explainability_summary": summary,
        "score_breakdown": breakdown,
        "shap_reasons": shap_reasons[:5],
    }


def rescore_all_leads(db: Session, retrain: bool = True) -> dict[str, Any]:
    """Retrain ML model (optional) and rescore all active leads."""
    train_stats = _model_manager.fit_from_db(db) if retrain else {}
    weights = get_setting(db, "scoring_weights")
    product_map = {p.product_name: p.therapeutic_area for p in db.query(Product).all()}
    covered_pairs = _get_covered_territory_areas(db)
    leads = db.query(Lead).filter(Lead.is_merged.is_(False)).all()
    counts = {"High": 0, "Medium": 0, "Low": 0}
    for lead in leads:
        res = score_single_lead(
            lead,
            db,
            weights_override=weights,
            product_map=product_map,
            covered_pairs=covered_pairs,
            persist=True,
        )
        counts[res["priority_category"]] += 1
    db.commit()
    return {"rescored": len(leads), "priority_distribution": counts, "model": train_stats}


def simulate_what_if(
    db: Session,
    scoring_weights: dict[str, Any] | None = None,
    assignment_weights: dict[str, Any] | None = None,
    territory_filter: str | None = None,
) -> dict[str, Any]:
    """Run an in-memory what-if simulation without mutating DB state."""
    base_weights = get_setting(db, "scoring_weights")
    sim_weights = {**base_weights, **(scoring_weights or {})}
    if scoring_weights and "priority_thresholds" in scoring_weights:
        sim_weights["priority_thresholds"] = {
            **base_weights.get("priority_thresholds", {}),
            **scoring_weights["priority_thresholds"],
        }

    product_map = {p.product_name: p.therapeutic_area for p in db.query(Product).all()}
    covered_pairs = _get_covered_territory_areas(db)

    query = db.query(Lead).filter(Lead.is_merged.is_(False))
    if territory_filter:
        query = query.filter(Lead.territory == territory_filter)
    leads = query.all()

    before_counts = {"High": 0, "Medium": 0, "Low": 0}
    after_counts = {"High": 0, "Medium": 0, "Low": 0}
    before_pipeline = 0.0
    after_pipeline = 0.0
    changed_leads: list[dict[str, Any]] = []

    for lead in leads:
        before_counts[lead.priority_category] = before_counts.get(lead.priority_category, 0) + 1
        val = float(lead.estimated_annual_business_potential_inr or 0.0)
        before_pipeline += val * float(lead.ml_conversion_probability or 0.25)

        sim = score_single_lead(
            lead,
            db,
            weights_override=sim_weights,
            product_map=product_map,
            covered_pairs=covered_pairs,
            persist=False,
        )
        after_counts[sim["priority_category"]] += 1
        # Weight simulated pipeline boost by priority shift
        priority_factor = 1.0 if sim["priority_category"] == "High" else (0.75 if sim["priority_category"] == "Medium" else 0.45)
        after_pipeline += val * max(sim["ml_conversion_probability"], 0.1) * (0.8 + 0.4 * priority_factor)

        if sim["priority_category"] != lead.priority_category or abs(sim["blended_score"] - lead.blended_score) >= 5:
            changed_leads.append(
                {
                    "lead_id": lead.lead_id,
                    "organization_name": lead.organization_name,
                    "territory": lead.territory,
                    "before_score": lead.blended_score,
                    "after_score": sim["blended_score"],
                    "before_priority": lead.priority_category,
                    "after_priority": sim["priority_category"],
                }
            )

    # Simulate rep workload sensitivity if assignment weights passed
    reps = db.query(SalesRepresentative).all()
    if territory_filter:
        reps = [r for r in reps if r.territory == territory_filter]
    rep_impact = [
        {
            "rep_id": r.rep_id,
            "representative_name": r.representative_name,
            "territory": r.territory,
            "current_open_leads": r.current_open_leads,
            "max_active_leads": r.max_active_leads,
            "utilization_pct": round(100.0 * r.current_open_leads / max(1, r.max_active_leads), 1),
        }
        for r in reps
    ]

    return {
        "total_simulated": len(leads),
        "territory_filter": territory_filter,
        "before_priority_counts": before_counts,
        "after_priority_counts": after_counts,
        "before_expected_pipeline_inr": round(before_pipeline, 2),
        "after_expected_pipeline_inr": round(after_pipeline, 2),
        "sample_impacted_leads": changed_leads[:15],
        "rep_capacity_snapshot": rep_impact,
    }
