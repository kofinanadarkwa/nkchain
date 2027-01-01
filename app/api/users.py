# NKCHAIN FILE SUMMARY
# Purpose: User registration and verified-administrator identity management.
# Why this file matters: administrators can verify users but cannot set, view or provision their passwords; recovery approval is a separate workflow.
"""User registration and verified-administrator user management."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from app.schemas.base import StrictRequestModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.core.rate_limit import user_rate_limit
from app.database.connection import get_db
from app.models.user import User
from app.models.audit import AuditLog
from app.schemas.user import UserCreate, UserResponse
from app.services.user_service import create_user as create_user_service, get_users, has_verified_administrator
from app.core.rate_limit import enforce_ip_rate_limit

router = APIRouter(prefix="/users", tags=["Users"])

class VerificationUpdate(StrictRequestModel):
    is_verified: bool

@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(user_data: UserCreate, request: Request, db: Session = Depends(get_db)):
    # Keep the legacy public creation route behind the same bootstrap gate as /auth/register.
    if not has_verified_administrator(db):
        raise HTTPException(
            status_code=403,
            detail="Customer registration is unavailable until a trusted operator provisions the initial administrator.",
        )
    enforce_ip_rate_limit(db, request, "registration", 5)
    try:
        user = create_user_service(db, user_data.username, user_data.password,
                                   reset_phrase=user_data.reset_phrase)
        db.commit()
        db.refresh(user)
        return user
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with this username already exists") from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.get("/", response_model=list[UserResponse], dependencies=[Depends(user_rate_limit("user_admin", 30))])
def list_users(db: Session = Depends(get_db), admin: User = Depends(require_verified_admin)):
    return get_users(db=db)

@router.patch("/{user_id}/verification", response_model=UserResponse, dependencies=[Depends(user_rate_limit("user_admin", 20))])
def update_verification(user_id: int, payload: VerificationUpdate,
                        db: Session = Depends(get_db),
                        admin: User = Depends(require_verified_admin)):
    if user_id == admin.id and not payload.is_verified:
        raise HTTPException(status_code=400, detail="An administrator cannot revoke their own verification")
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_verified = payload.is_verified
    db.add(AuditLog(actor_user_id=admin.id, action="USER_VERIFICATION_CHANGED",
                    target_type="USER", target_id=str(user.id),
                    details={"is_verified": payload.is_verified}))
    db.commit()
    db.refresh(user)
    return user
