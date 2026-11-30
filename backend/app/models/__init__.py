"""SQLAlchemy ORM models for PharmaLead AI."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    full_name = Column(String(128), nullable=False)
    role = Column(String(32), nullable=False)  # "manager" | "rep"
    rep_id = Column(String(32), ForeignKey("sales_representatives.rep_id"), nullable=True)
    password_hash = Column(String(256), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Territory(Base):
    __tablename__ = "territories"

    territory = Column(String(64), primary_key=True)
    state = Column(String(64), nullable=False)
    cities_covered = Column(Text, nullable=False)


class Product(Base):
    __tablename__ = "products"

    product_name = Column(String(128), primary_key=True)
    therapeutic_area = Column(String(64), nullable=False)


class SalesRepresentative(Base):
    __tablename__ = "sales_representatives"

    rep_id = Column(String(32), primary_key=True)
    representative_name = Column(String(128), nullable=False)
    territory = Column(String(64), nullable=False, index=True)
    base_city = Column(String(64), nullable=False)
    specializations = Column(Text, nullable=False)
    segment_expertise = Column(Text, nullable=False)
    current_open_leads = Column(Integer, default=0, nullable=False)
    max_active_leads = Column(Integer, default=25, nullable=False)
    availability_status = Column(String(32), default="Available", nullable=False)
    historical_conversion_rate_pct = Column(Float, default=0.0, nullable=False)
    manager_id = Column(String(32), nullable=True)


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(256), nullable=False)
    file_hash = Column(String(64), nullable=False, index=True)
    total_rows = Column(Integer, default=0, nullable=False)
    imported_count = Column(Integer, default=0, nullable=False)
    skipped_count = Column(Integer, default=0, nullable=False)
    invalid_count = Column(Integer, default=0, nullable=False)
    report_json = Column(Text, nullable=False, default="{}")
    imported_by = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Lead(Base):
    __tablename__ = "leads"

    lead_id = Column(String(32), primary_key=True, index=True)
    organization_name = Column(String(256), nullable=True)
    organization_type = Column(String(64), nullable=True)
    city = Column(String(64), nullable=True)
    territory = Column(String(64), nullable=True, index=True)
    state = Column(String(64), nullable=True)
    country = Column(String(64), nullable=True, default="India")
    contact_person = Column(String(128), nullable=True)
    contact_role = Column(String(128), nullable=True)
    email = Column(String(256), nullable=True)
    phone = Column(String(64), nullable=True)
    preferred_channel = Column(String(64), nullable=True)
    lead_source = Column(String(64), nullable=True, index=True)
    source_campaign = Column(String(128), nullable=True)
    product_interest = Column(String(128), nullable=True)
    therapeutic_area = Column(String(64), nullable=True, index=True)
    estimated_annual_business_potential_inr = Column(Float, nullable=True)
    website_visits = Column(Integer, default=0, nullable=False)
    webinar_attendance_count = Column(Integer, default=0, nullable=False)
    demo_requested = Column(Integer, default=0, nullable=False)
    quotation_requested = Column(Integer, default=0, nullable=False)
    historical_interaction_count = Column(Integer, default=0, nullable=False)
    inquiry_message = Column(Text, nullable=True)
    opportunity_stage = Column(String(64), nullable=False, default="New", index=True)
    lead_created_date = Column(String(32), nullable=True)
    last_interaction_date = Column(String(32), nullable=True)
    follow_up_due_date = Column(String(32), nullable=True)
    closed_date = Column(String(32), nullable=True)
    consent_status = Column(String(32), nullable=False, default="Unknown")
    consent_date = Column(String(32), nullable=True)

    # Raw contact values preserved before any formatting normalization
    raw_email = Column(String(256), nullable=True)
    raw_phone = Column(String(64), nullable=True)

    # Provenance (kept separate from lead_source)
    entered_by = Column(String(64), nullable=True, default="system")
    entry_method = Column(String(64), nullable=True, default="xlsx_import")

    # Missing Information Detector fields
    completeness_status = Column(String(32), nullable=False, default="Needs Review", index=True)
    missing_fields_json = Column(Text, nullable=False, default="[]")
    hold_until_completed = Column(Boolean, default=False, nullable=False)
    info_requested = Column(Boolean, default=False, nullable=False)
    info_request_note = Column(Text, nullable=True)

    # Rule-based & ML Lead Scoring fields
    rule_score = Column(Integer, default=0, nullable=False, index=True)
    ml_conversion_probability = Column(Float, default=0.0, nullable=False)
    blended_score = Column(Integer, default=0, nullable=False, index=True)
    priority_category = Column(String(16), nullable=False, default="Low", index=True)
    qualification_status = Column(String(32), nullable=False, default="Unqualified", index=True)
    score_breakdown_json = Column(Text, nullable=False, default="[]")
    shap_reasons_json = Column(Text, nullable=False, default="[]")
    explainability_summary = Column(Text, nullable=True)

    # Assignment fields
    assigned_rep_id = Column(
        String(32), ForeignKey("sales_representatives.rep_id"), nullable=True, index=True
    )
    recommended_rep_id = Column(String(32), nullable=True)
    assignment_status = Column(String(32), nullable=False, default="Pending", index=True)
    assignment_recommendations_json = Column(Text, nullable=False, default="[]")
    assigned_at = Column(DateTime(timezone=True), nullable=True)

    # Duplicate / Merge soft-link fields
    is_merged = Column(Boolean, default=False, nullable=False, index=True)
    merged_into_lead_id = Column(String(32), nullable=True)

    # Stalled Opportunity Detector fields
    is_overdue = Column(Boolean, default=False, nullable=False, index=True)
    days_overdue = Column(Integer, default=0, nullable=False)
    is_stalled = Column(Boolean, default=False, nullable=False, index=True)
    days_inactive = Column(Integer, default=0, nullable=False)
    is_escalated = Column(Boolean, default=False, nullable=False, index=True)
    risk_level = Column(String(16), nullable=False, default="Low")
    stalled_reason = Column(Text, nullable=True)
    stage_percentile_days = Column(Float, nullable=True)
    recommended_next_action = Column(Text, nullable=True)

    # DPDP Right to Erasure / Geo enrichment
    pincode = Column(String(16), nullable=True)
    is_erased = Column(Boolean, default=False, nullable=False)

    import_batch_id = Column(Integer, ForeignKey("import_batches.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class EnrichmentSuggestion(Base):
    __tablename__ = "enrichment_suggestions"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    field_name = Column(String(64), nullable=False)
    suggested_value = Column(String(256), nullable=False)
    confidence = Column(Float, default=0.85, nullable=False)
    source_snippet = Column(Text, nullable=True)
    status = Column(String(32), default="Pending", nullable=False)  # Pending | Accepted | Rejected
    decided_by = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    decided_at = Column(DateTime(timezone=True), nullable=True)


class DuplicateCandidate(Base):
    __tablename__ = "duplicate_candidates"

    id = Column(Integer, primary_key=True, index=True)
    lead_id_1 = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    lead_id_2 = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    confidence_score = Column(Float, nullable=False)
    reasons_json = Column(Text, nullable=False, default="[]")
    status = Column(
        String(32), nullable=False, default="Pending", index=True
    )  # Pending | Merged | Not a duplicate | Keep both
    primary_lead_id = Column(String(32), nullable=True)
    decided_by = Column(String(64), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AssignmentHistory(Base):
    __tablename__ = "assignment_history"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    recommended_rep_id = Column(String(32), nullable=True)
    chosen_rep_id = Column(String(32), ForeignKey("sales_representatives.rep_id"), nullable=False)
    is_override = Column(Boolean, default=False, nullable=False)
    override_reason = Column(Text, nullable=True)
    feedback_status = Column(String(32), default="Accepted", nullable=False)
    breakdown_json = Column(Text, nullable=False, default="{}")
    decided_by = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Interaction(Base):
    __tablename__ = "interactions"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    rep_id = Column(String(32), nullable=True)
    created_by = Column(String(64), nullable=False)
    interaction_type = Column(String(64), nullable=False)
    summary = Column(Text, nullable=False)
    outcome = Column(String(128), nullable=True)
    next_follow_up_date = Column(String(32), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    rep_id = Column(String(32), nullable=True, index=True)
    alert_type = Column(String(32), nullable=False, index=True)  # overdue | stalled | escalation | consent_unknown
    reason = Column(Text, nullable=False)
    suggested_next_action = Column(Text, nullable=False)
    status = Column(String(32), default="Open", nullable=False, index=True)  # Open | Resolved | Escalated
    action_taken = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    recipient_username = Column(String(64), nullable=False, index=True)
    lead_id = Column(String(32), nullable=True)
    notification_type = Column(String(64), nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False, nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ComplianceCheckLog(Base):
    __tablename__ = "compliance_check_logs"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(String(32), ForeignKey("leads.lead_id"), nullable=False, index=True)
    checked_by = Column(String(64), nullable=False)
    channel = Column(String(32), nullable=False)
    draft_text = Column(Text, nullable=False)
    consent_status = Column(String(32), nullable=False)
    verdict = Column(String(32), nullable=False)  # Approved | Needs Edit | Blocked
    flags_json = Column(Text, nullable=False, default="[]")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(64), primary_key=True)
    value_json = Column(Text, nullable=False)
    updated_by = Column(String(64), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_username = Column(String(64), nullable=False, index=True)
    actor_role = Column(String(32), nullable=False)
    action = Column(String(64), nullable=False, index=True)
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(String(64), nullable=True)
    old_value_json = Column(Text, nullable=True)
    new_value_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
