"""Default configurable rules and DB-backed settings accessors."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from sqlalchemy.orm import Session

from app.models import Setting

DEFAULT_SETTINGS: dict[str, Any] = {
    "scoring_weights": {
        "organization_type_max": 20,
        "product_interest_max": 15,
        "business_potential_max": 20,
        "engagement_max": 15,
        "purchase_intent_max": 15,
        "geography_coverage_max": 5,
        "historical_interactions_max": 10,
        "org_type_scores": {
            "Multi-specialty Hospital": 20,
            "Research Institution": 18,
            "Diagnostic Laboratory": 17,
            "Distributor": 16,
            "Pharmacy Chain": 14,
            "Clinic": 12,
        },
        "priority_thresholds": {
            "high": 75,
            "medium": 50,
        },
    },
    "completeness_tiers": {
        "assignment_blocking": [
            "organization_name",
            "organization_type",
            "territory",
            "therapeutic_area",
        ],
        "outreach_blocking": ["consent_status", "contact_channel"],
        "important": ["contact_person", "product_interest", "city"],
        "optional": ["source_campaign", "contact_role", "preferred_channel"],
    },
    "stalled_thresholds": {
        "default_inactive_days": 7,
        "escalation_inactive_days": 14,
        "stage_overrides": {
            "Quotation Sent": 5,
            "Quotation Requested": 5,
            "Negotiation": 5,
        },
        "excluded_stages": ["Converted", "Lost", "On Hold"],
    },
    "assignment_weights": {
        "territory": 30,
        "therapeutic_area": 25,
        "segment": 15,
        "workload": 15,
        "availability": 10,
        "performance": 5,
    },
}


def ensure_default_settings(db: Session) -> None:
    """Seed missing settings keys with defaults."""
    for key, val in DEFAULT_SETTINGS.items():
        existing = db.query(Setting).filter(Setting.key == key).first()
        if existing is None:
            db.add(
                Setting(
                    key=key,
                    value_json=json.dumps(val),
                    updated_by="system",
                )
            )
    db.commit()


def get_all_settings(db: Session) -> dict[str, Any]:
    """Return all settings merged with defaults."""
    result = deepcopy(DEFAULT_SETTINGS)
    rows = db.query(Setting).all()
    for row in rows:
        try:
            parsed = json.loads(row.value_json)
            if isinstance(parsed, dict) and isinstance(result.get(row.key), dict):
                result[row.key].update(parsed)
            else:
                result[row.key] = parsed
        except json.JSONDecodeError:
            pass
    return result


def get_setting(db: Session, key: str) -> dict[str, Any]:
    all_cfg = get_all_settings(db)
    return all_cfg.get(key, deepcopy(DEFAULT_SETTINGS.get(key, {})))


def update_setting(db: Session, key: str, value: dict[str, Any], updated_by: str) -> dict[str, Any]:
    existing = db.query(Setting).filter(Setting.key == key).first()
    if existing is None:
        existing = Setting(key=key, value_json=json.dumps(value), updated_by=updated_by)
        db.add(existing)
    else:
        existing.value_json = json.dumps(value)
        existing.updated_by = updated_by
    db.commit()
    return get_setting(db, key)
