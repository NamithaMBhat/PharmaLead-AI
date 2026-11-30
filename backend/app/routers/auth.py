"""Authentication & RBAC profile routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import SalesRepresentative, User
from app.services.audit import log_audit
from app.services.auth_service import (
    create_access_token,
    get_current_user,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    uname = payload.username.strip().lower()
    user = db.query(User).filter(User.username == uname, User.is_active.is_(True)).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    token = create_access_token(user)
    log_audit(
        db=db,
        actor_username=user.username,
        actor_role=user.role,
        action="user_login",
        entity_type="user",
        entity_id=str(user.id),
    )
    db.commit()

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "username": user.username,
            "full_name": user.full_name,
            "role": user.role,
            "rep_id": user.rep_id,
        },
    }


@router.get("/me")
def me(current_user: User = Depends(get_current_user)):
    return {
        "username": current_user.username,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "rep_id": current_user.rep_id,
    }


@router.get("/demo-accounts")
def demo_accounts(db: Session = Depends(get_db)):
    """Return available demo usernames/roles (passwords are never exposed by API)."""
    reps = db.query(SalesRepresentative).order_by(SalesRepresentative.rep_id.asc()).limit(4).all()
    accounts = [
        {"username": settings.MANAGER_USERNAME, "role": "manager", "label": "Sales Manager"},
        {"username": "compliance", "role": "compliance", "label": "Compliance Officer"},
        {"username": "admin", "role": "admin", "label": "Administrator"},
    ]
    for r in reps:
        accounts.append(
            {
                "username": r.rep_id.lower(),
                "role": "rep",
                "label": f"{r.representative_name} ({r.territory})",
            }
        )
    return {"accounts": accounts}
