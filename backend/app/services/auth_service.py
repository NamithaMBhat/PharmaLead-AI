"""JWT authentication, bcrypt password hashing, and RBAC dependencies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Lead, SalesRepresentative, User

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.username,
        "role": user.role,
        "rep_id": user.rep_id,
        "full_name": user.full_name,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def seed_default_users(db: Session) -> None:
    """Create manager, compliance, admin, and rep users if missing."""
    pwd_hash = hash_password(settings.DEMO_PASSWORD)

    fixed_accounts = [
        (settings.MANAGER_USERNAME, "Regional Sales Manager", "manager"),
        ("compliance", "UCPMP & DPDP Compliance Officer", "compliance"),
        ("admin", "Platform Administrator", "admin"),
    ]
    for uname, fname, role in fixed_accounts:
        existing = db.query(User).filter(User.username == uname).first()
        if existing is None:
            db.add(
                User(
                    username=uname,
                    full_name=fname,
                    role=role,
                    rep_id=None,
                    password_hash=pwd_hash,
                    is_active=True,
                )
            )

    reps = db.query(SalesRepresentative).all()
    for rep in reps:
        uname = rep.rep_id.lower()
        existing = db.query(User).filter(User.username == uname).first()
        if existing is None:
            db.add(
                User(
                    username=uname,
                    full_name=rep.representative_name,
                    role="rep",
                    rep_id=rep.rep_id,
                    password_hash=pwd_hash,
                    is_active=True,
                )
            )
    db.commit()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials required.",
        )
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
        )
        username = payload.get("sub")
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please log in again.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    user = db.query(User).filter(User.username == username, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )
    return user


def require_manager(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in {"manager", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manager or Admin role required for this action.",
        )
    return current_user


def require_compliance_or_manager(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in {"manager", "admin", "compliance"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Compliance, Manager, or Admin role required for this action.",
        )
    return current_user


def get_authorized_lead(db: Session, lead_id: str, current_user: User) -> Lead:
    """Fetch a lead and enforce strict representative isolation."""
    lead = db.query(Lead).filter(Lead.lead_id == lead_id).first()
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")
    if current_user.role == "rep":
        if not current_user.rep_id or lead.assigned_rep_id != current_user.rep_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: this lead is not assigned to you.",
            )
    return lead
