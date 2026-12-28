# NKCHAIN FILE SUMMARY
# Purpose: Registration, login, permissions and logout endpoints.
# Why this file matters: HTTP authentication workflows are separated from password/token mechanics, while logout persists revocation server-side.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Registration, login, profile, permissions and session revocation endpoints."""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import create_access_token, get_current_user, get_token_payload, verify_password
from app.database.connection import get_db
from app.models.user import User
from app.models.revoked_token import RevokedToken
from app.services.user_service import create_user as create_user_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 1800


def permissions_for(user: User) -> list[str]:
    permissions = ["profile:read"]
    if not user.is_verified:
        return permissions
    permissions += ["account:create", "account:read", "transfer:create", "transfer:read",
                    "balance:read", "asset:read", "transaction:read"]
    if user.role == "ADMIN":
        permissions += ["asset:create", "asset:activate", "asset:deactivate",
                        "user:read", "user:verify", "user:credentials", "audit:read", "transaction:reverse"]
    return sorted(permissions)


class ProfileResponse(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool
    is_admin: bool


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: Credentials, db: Session = Depends(get_db)):
    try:
        user = create_user_service(db, payload.username, payload.password)
        db.commit()
        db.refresh(user)
        return {"id": user.id, "username": user.username, "is_verified": user.is_verified}
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username is already registered") from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/token", response_model=TokenResponse)
@router.post("/login")
def login(payload: Credentials, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password",
                            headers={"WWW-Authenticate": "Bearer"})
    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "expires_in": 1800,
        "user": {"id": user.id, "username": user.username, "role": user.role,
                 "is_verified": user.is_verified, "is_admin": user.role == "ADMIN"},
        "permissions": permissions_for(user),
    }


@router.get("/me", response_model=ProfileResponse)
def current_profile(user: User = Depends(get_current_user)):
    return ProfileResponse(id=user.id, username=user.username, role=user.role,
                           is_verified=user.is_verified, is_admin=user.role == "ADMIN")


@router.get("/permissions")
def current_permissions(user: User = Depends(get_current_user)):
    return {"permissions": permissions_for(user)}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: dict = Depends(get_token_payload),
           db: Session = Depends(get_db),
           _user: User = Depends(get_current_user)):
    # Revocation is stored server-side so logout takes effect before JWT expiry.
    expires = datetime.fromtimestamp(int(payload["exp"]), timezone.utc)
    if db.query(RevokedToken).filter(RevokedToken.jti == payload["jti"]).first() is None:
        db.add(RevokedToken(jti=payload["jti"], expires_at=expires))
        db.commit()
    return None
