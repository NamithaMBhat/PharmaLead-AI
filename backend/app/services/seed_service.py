"""Excel/CSV dataset importer and deterministic initial database seeder."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    ImportBatch,
    Interaction,
    Lead,
    Product,
    SalesRepresentative,
    Territory,
)
from app.services.assignment_service import evaluate_lead_assignment
from app.services.audit import log_audit
from app.services.auth_service import seed_default_users
from app.services.dedupe_service import scan_duplicates_for_all_leads
from app.services.enrichment_service import apply_enrichment_to_lead
from app.services.scoring_service import rescore_all_leads
from app.services.settings_service import ensure_default_settings
from app.services.stalled_service import scan_all_stalled_leads


def _clean_str(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return None if s == "" or s.lower() == "nan" else s


def _clean_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _clean_float(val: Any, default: float | None = None) -> float | None:
    if val is None or pd.isna(val):
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _clean_date_str(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    if isinstance(val, (datetime, date, pd.Timestamp)):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return None
    return s[:10]


def _derive_pipeline_dates(row_idx: int, lead: Lead, as_of: date) -> None:
    """Deterministically assign realistic CRM stage and interaction dates for 500 leads."""
    created_str = lead.lead_created_date or as_of.isoformat()
    try:
        created_dt = datetime.strptime(created_str[:10], "%Y-%m-%d").date()
    except ValueError:
        created_dt = as_of - timedelta(days=15)

    hc = lead.historical_interaction_count or 0
    if row_idx % 11 == 0 and hc >= 4:
        stage = "Converted"
        last_dt = min(as_of, created_dt + timedelta(days=14 + (row_idx % 20)))
        lead.closed_date = last_dt.isoformat()
        due_dt = None
    elif row_idx % 17 == 0 and hc <= 2:
        stage = "Lost"
        last_dt = min(as_of, created_dt + timedelta(days=10 + (row_idx % 15)))
        lead.closed_date = last_dt.isoformat()
        due_dt = None
    elif lead.quotation_requested:
        stage = "Negotiation" if row_idx % 3 == 0 else ("Quotation Sent" if row_idx % 2 == 0 else "Quotation Requested")
        # Create realistic mix of fresh, overdue, and stalled leads
        offset = 16 if row_idx % 5 == 0 else (7 if row_idx % 4 == 0 else 2)
        last_dt = max(created_dt, as_of - timedelta(days=offset))
        due_dt = last_dt + timedelta(days=4)
    elif lead.demo_requested:
        stage = "Meeting Scheduled" if row_idx % 2 == 0 else "Demo Requested"
        offset = 15 if row_idx % 6 == 0 else (8 if row_idx % 4 == 0 else 3)
        last_dt = max(created_dt, as_of - timedelta(days=offset))
        due_dt = last_dt + timedelta(days=5)
    elif hc >= 3:
        stage = "Contacted"
        offset = 10 if row_idx % 5 == 0 else 3
        last_dt = max(created_dt, as_of - timedelta(days=offset))
        due_dt = last_dt + timedelta(days=5)
    else:
        stage = "New"
        offset = 9 if row_idx % 7 == 0 else 2
        last_dt = max(created_dt, min(as_of, created_dt + timedelta(days=1)))
        if (as_of - created_dt).days > 12 and row_idx % 4 == 0:
            last_dt = as_of - timedelta(days=offset)
        due_dt = last_dt + timedelta(days=4)

    lead.opportunity_stage = stage
    lead.last_interaction_date = last_dt.isoformat()
    lead.follow_up_due_date = due_dt.isoformat() if due_dt else None


def _next_lead_id(db: Session) -> int:
    existing = db.query(Lead.lead_id).all()
    max_num = 0
    for (lid,) in existing:
        if lid and lid.startswith("PHL") and lid[3:].isdigit():
            max_num = max(max_num, int(lid[3:]))
    return max_num + 1


def import_excel_dataset(
    xlsx_path: Path,
    db: Session,
    actor_username: str = "system",
) -> dict[str, Any]:
    """Import territories, products, reps, and leads from the cleaned PharmaLead workbook."""
    file_bytes = xlsx_path.read_bytes()
    file_hash = hashlib.sha256(file_bytes).hexdigest()

    xl = pd.ExcelFile(xlsx_path)

    if "Territories" in xl.sheet_names:
        t_df = pd.read_excel(xl, "Territories")
        for _, row in t_df.iterrows():
            t_name = _clean_str(row.get("territory"))
            if not t_name:
                continue
            existing_t = db.query(Territory).filter(Territory.territory == t_name).first()
            if existing_t is None:
                db.add(
                    Territory(
                        territory=t_name,
                        state=_clean_str(row.get("state")) or "",
                        cities_covered=_clean_str(row.get("cities_covered")) or "",
                    )
                )

    if "Products" in xl.sheet_names:
        p_df = pd.read_excel(xl, "Products")
        for _, row in p_df.iterrows():
            p_name = _clean_str(row.get("product_name"))
            if not p_name:
                continue
            existing_p = db.query(Product).filter(Product.product_name == p_name).first()
            if existing_p is None:
                db.add(
                    Product(
                        product_name=p_name,
                        therapeutic_area=_clean_str(row.get("therapeutic_area")) or "General Medicine",
                    )
                )

    if "Sales_Representatives" in xl.sheet_names:
        r_df = pd.read_excel(xl, "Sales_Representatives")
        for _, row in r_df.iterrows():
            rid = _clean_str(row.get("rep_id"))
            if not rid:
                continue
            existing_r = db.query(SalesRepresentative).filter(SalesRepresentative.rep_id == rid).first()
            if existing_r is None:
                db.add(
                    SalesRepresentative(
                        rep_id=rid,
                        representative_name=_clean_str(row.get("representative_name")) or rid,
                        territory=_clean_str(row.get("territory")) or "Karnataka South",
                        base_city=_clean_str(row.get("base_city")) or "Bengaluru",
                        specializations=_clean_str(row.get("specializations")) or "",
                        segment_expertise=_clean_str(row.get("segment_expertise")) or "",
                        current_open_leads=_clean_int(row.get("current_open_leads"), 0),
                        max_active_leads=_clean_int(row.get("max_active_leads"), 25),
                        availability_status=_clean_str(row.get("availability_status")) or "Available",
                        historical_conversion_rate_pct=_clean_float(row.get("historical_conversion_rate_pct"), 15.0) or 15.0,
                        manager_id=_clean_str(row.get("manager_id")) or "MGR01",
                    )
                )
    db.commit()

    leads_sheet = "Leads_500" if "Leads_500" in xl.sheet_names else xl.sheet_names[0]
    df = pd.read_excel(xl, leads_sheet)

    batch = ImportBatch(
        filename=xlsx_path.name,
        file_hash=file_hash,
        total_rows=len(df),
        imported_by=actor_username,
    )
    db.add(batch)
    db.flush()

    as_of = settings.as_of_date
    imported = 0
    skipped = 0
    invalid = 0
    next_num = _next_lead_id(db)

    for idx, row in df.iterrows():
        lid = _clean_str(row.get("lead_id"))
        if not lid:
            lid = f"PHL{next_num:04d}"
            next_num += 1
        if db.query(Lead).filter(Lead.lead_id == lid).first() is not None:
            skipped += 1
            continue

        lead = Lead(
            lead_id=lid,
            organization_name=_clean_str(row.get("organization_name")),
            organization_type=_clean_str(row.get("organization_type")),
            city=_clean_str(row.get("city")),
            territory=_clean_str(row.get("territory")),
            state=_clean_str(row.get("state")),
            country=_clean_str(row.get("country")) or "India",
            contact_person=_clean_str(row.get("contact_person")),
            contact_role=_clean_str(row.get("contact_role")),
            email=_clean_str(row.get("email")),
            phone=_clean_str(row.get("phone")),
            preferred_channel=_clean_str(row.get("preferred_channel")),
            lead_source=_clean_str(row.get("lead_source")),
            source_campaign=_clean_str(row.get("source_campaign")),
            product_interest=_clean_str(row.get("product_interest")),
            therapeutic_area=_clean_str(row.get("therapeutic_area")),
            estimated_annual_business_potential_inr=_clean_float(
                row.get("estimated_annual_business_potential_inr"), 0.0
            ),
            website_visits=_clean_int(row.get("website_visits"), 0),
            webinar_attendance_count=_clean_int(row.get("webinar_attendance_count"), 0),
            demo_requested=_clean_int(row.get("demo_requested"), 0),
            quotation_requested=_clean_int(row.get("quotation_requested"), 0),
            historical_interaction_count=_clean_int(row.get("historical_interaction_count"), 0),
            inquiry_message=_clean_str(row.get("inquiry_message")),
            lead_created_date=_clean_date_str(row.get("lead_created_date")) or as_of.isoformat(),
            consent_status=_clean_str(row.get("consent_status")) or "Unknown",
            consent_date=_clean_date_str(row.get("consent_date")),
            entered_by=actor_username,
            entry_method="xlsx_import",
            import_batch_id=batch.id,
        )
        _derive_pipeline_dates(int(idx), lead, as_of)
        db.add(lead)
        db.flush()
        apply_enrichment_to_lead(lead, db)
        imported += 1

    batch.imported_count = imported
    batch.skipped_count = skipped
    batch.invalid_count = invalid
    batch.report_json = json.dumps({"imported": imported, "skipped": skipped, "invalid": invalid})
    db.commit()

    # Run ML training + scoring, duplicate scan, and stalled scan
    score_res = rescore_all_leads(db, retrain=True)
    dedupe_res = scan_duplicates_for_all_leads(db)

    # Assign ~70% of non-New complete leads to best matching rep so dashboards & rep logins have rich data
    reps = db.query(SalesRepresentative).all()
    all_leads = (
        db.query(Lead)
        .filter(Lead.is_merged.is_(False), Lead.assignment_status == "Pending")
        .order_by(Lead.blended_score.desc())
        .all()
    )
    assigned_init = 0
    for idx, ld in enumerate(all_leads):
        if ld.completeness_status == "Incomplete" or ld.opportunity_stage == "New" or idx % 4 == 0:
            continue
        ev = evaluate_lead_assignment(ld, db, reps_cache=reps)
        rec = ev.get("recommended_rep")
        if rec:
            ld.assigned_rep_id = rec["rep_id"]
            ld.recommended_rep_id = rec["rep_id"]
            ld.assignment_status = "Assigned"
            ld.assigned_at = datetime.now()
            assigned_init += 1
            if ld.historical_interaction_count > 0 and ld.opportunity_stage not in ("New",):
                db.add(
                    Interaction(
                        lead_id=ld.lead_id,
                        rep_id=rec["rep_id"],
                        created_by=rec["rep_id"].lower(),
                        interaction_type="Discovery Call" if not ld.demo_requested else "Clinical Demo",
                        summary=f"Initial {ld.therapeutic_area} consultation for {ld.product_interest or 'portfolio'}.",
                        outcome="Follow-up scheduled" if ld.opportunity_stage not in ("Converted", "Lost") else ld.opportunity_stage,
                        next_follow_up_date=ld.follow_up_due_date,
                    )
                )
    db.commit()

    stalled_res = scan_all_stalled_leads(db)
    seed_default_users(db)

    log_audit(
        db=db,
        actor_username=actor_username,
        actor_role="system",
        action="dataset_imported",
        entity_type="import_batch",
        entity_id=str(batch.id),
        new_value={
            "filename": xlsx_path.name,
            "imported": imported,
            "assigned_initial": assigned_init,
        },
    )
    db.commit()

    return {
        "batch_id": batch.id,
        "imported": imported,
        "skipped": skipped,
        "scoring": score_res,
        "duplicates": dedupe_res,
        "stalled": stalled_res,
        "initial_assigned": assigned_init,
    }


def import_uploaded_file(
    filename: str,
    file_bytes: bytes,
    db: Session,
    actor_username: str,
) -> dict[str, Any]:
    """Import an uploaded CSV or XLSX file of new leads into the CRM."""
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    from io import BytesIO

    buf = BytesIO(file_bytes)
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(buf)
    else:
        xl = pd.ExcelFile(buf)
        sheet = "Leads_500" if "Leads_500" in xl.sheet_names else xl.sheet_names[0]
        df = pd.read_excel(xl, sheet)

    batch = ImportBatch(
        filename=filename,
        file_hash=file_hash,
        total_rows=len(df),
        imported_by=actor_username,
    )
    db.add(batch)
    db.flush()

    as_of = settings.as_of_date
    next_num = _next_lead_id(db)
    imported = 0
    skipped = 0
    created_ids: list[str] = []

    for idx, row in df.iterrows():
        lid = _clean_str(row.get("lead_id"))
        if not lid or db.query(Lead).filter(Lead.lead_id == lid).first() is not None:
            lid = f"PHL{next_num:04d}"
            next_num += 1

        org = _clean_str(row.get("organization_name"))
        if not org and not _clean_str(row.get("inquiry_message")):
            skipped += 1
            continue

        lead = Lead(
            lead_id=lid,
            organization_name=org,
            organization_type=_clean_str(row.get("organization_type")),
            city=_clean_str(row.get("city")),
            territory=_clean_str(row.get("territory")),
            state=_clean_str(row.get("state")),
            country=_clean_str(row.get("country")) or "India",
            contact_person=_clean_str(row.get("contact_person")),
            contact_role=_clean_str(row.get("contact_role")),
            email=_clean_str(row.get("email")),
            phone=_clean_str(row.get("phone")),
            preferred_channel=_clean_str(row.get("preferred_channel")),
            lead_source=_clean_str(row.get("lead_source")) or "Batch Upload",
            source_campaign=_clean_str(row.get("source_campaign")),
            product_interest=_clean_str(row.get("product_interest")),
            therapeutic_area=_clean_str(row.get("therapeutic_area")),
            estimated_annual_business_potential_inr=_clean_float(
                row.get("estimated_annual_business_potential_inr"), 500000.0
            ),
            website_visits=_clean_int(row.get("website_visits"), 0),
            webinar_attendance_count=_clean_int(row.get("webinar_attendance_count"), 0),
            demo_requested=_clean_int(row.get("demo_requested"), 0),
            quotation_requested=_clean_int(row.get("quotation_requested"), 0),
            historical_interaction_count=_clean_int(row.get("historical_interaction_count"), 0),
            inquiry_message=_clean_str(row.get("inquiry_message")),
            lead_created_date=_clean_date_str(row.get("lead_created_date")) or as_of.isoformat(),
            consent_status=_clean_str(row.get("consent_status")) or "Unknown",
            consent_date=_clean_date_str(row.get("consent_date")),
            opportunity_stage=_clean_str(row.get("opportunity_stage")) or "New",
            last_interaction_date=as_of.isoformat(),
            follow_up_due_date=(as_of + timedelta(days=3)).isoformat(),
            entered_by=actor_username,
            entry_method="file_upload",
            import_batch_id=batch.id,
        )
        db.add(lead)
        db.flush()
        apply_enrichment_to_lead(lead, db)
        created_ids.append(lead.lead_id)
        imported += 1

    batch.imported_count = imported
    batch.skipped_count = skipped
    batch.report_json = json.dumps({"imported": imported, "skipped": skipped, "lead_ids": created_ids[:50]})
    db.commit()

    rescore_all_leads(db, retrain=False)
    scan_duplicates_for_all_leads(db)
    scan_all_stalled_leads(db)
    return {"batch_id": batch.id, "imported": imported, "skipped": skipped, "lead_ids": created_ids}


def seed_if_empty(db: Session) -> dict[str, Any] | None:
    """Ensure settings, default accounts, and initial 500-lead dataset exist."""
    ensure_default_settings(db)
    lead_count = db.query(Lead).count()
    if lead_count > 0:
        seed_default_users(db)
        return None

    xlsx_path = settings.DATA_INPUT_DIR / "PharmaLeadAI_500_Lead_Dataset_Cleaned.xlsx"
    if xlsx_path.exists():
        return import_excel_dataset(xlsx_path, db, actor_username="system")

    seed_default_users(db)
    return {"imported": 0, "note": "Dataset workbook not found; seeded default users only."}
