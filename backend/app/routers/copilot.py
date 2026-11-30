"""Generative AI Sales Copilot & Opportunity Acceleration routes (Module 4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.services.auth_service import get_authorized_lead, get_current_user
from app.services.genai_service import (
    answer_sales_copilot_query,
    draft_outreach_message,
    generate_lead_brief,
)

router = APIRouter(prefix="/api/copilot", tags=["GenAI Copilot"])


class DraftOutreachRequest(BaseModel):
    channel: str = "Email"
    purpose: str = "introduction"


class CopilotQueryRequest(BaseModel):
    query: str


@router.get("/leads/{lead_id}/brief")
def get_lead_brief(
    lead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    return generate_lead_brief(lead, db)


@router.post("/leads/{lead_id}/draft-outreach")
def generate_draft(
    lead_id: str,
    payload: DraftOutreachRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = get_authorized_lead(db, lead_id, current_user)
    return draft_outreach_message(
        lead=lead,
        channel=payload.channel,
        purpose=payload.purpose,
        db=db,
        actor_username=current_user.username,
    )


@router.post("/ask")
def ask_copilot(
    payload: CopilotQueryRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return answer_sales_copilot_query(payload.query, db, current_user)
