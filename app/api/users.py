# NKCHAIN FILE SUMMARY
# Purpose: User creation and administrator user-management endpoints.
# Why this file matters: verification and password changes are privileged state transitions recorded in the audit trail.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Public registration and verified-administrator user management."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.database.connection import get_db
from app.models.user import User
from app.models.audit import AuditLog
from app.schemas.user import UserCreate, UserResponse
from app.services.user_service import create_user as create_user_service, get_users
from app.core.security import hash_password

router = APIRouter(prefix="/users", tags=["Users"])


class VerificationUpdate(BaseModel):
    is_verified: bool


class PasswordResetRequest(BaseModel):
    password: str = Field(min_length=12, max_length=128)


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(user_data: UserCreate, db: Session = Depends(get_db)):
    try:
        user = create_user_service(db, user_data.username, user_data.password)
        db.commit()
        db.refresh(user)
        return user
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with this username already exists") from exc


@router.get("/", response_model=list[UserResponse])
def list_users(db: Session = Depends(get_db), admin: User = Depends(require_verified_admin)):
    return get_users(db=db)


@router.patch("/{user_id}/verification", response_model=UserResponse)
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


@router.patch("/{user_id}/password", response_model=UserResponse)
def provision_user_password(user_id: int, payload: PasswordResetRequest,
                            db: Session = Depends(get_db),
                            admin: User = Depends(require_verified_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.password_hash = hash_password(payload.password)
    # Revoke all outstanding access tokens for this account in one operation.
    user.token_version += 1
    db.add(AuditLog(actor_user_id=admin.id, action="USER_PASSWORD_PROVISIONED",
                    target_type="USER", target_id=str(user.id), details={}))
    db.commit()
    db.refresh(user)
    return user
