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


# Defines and validates the username/password request contract, including length limits. Centralized validation keeps malformed credentials out of authentication and registration logic.
class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)


# Defines the stable bearer-token response shape and expiry metadata. A response model documents the client contract and validates what the API returns.
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 1800


# Builds the permission list from the user's current verification and role state. This is important because the client can adapt its menu, while the server still independently enforces every protected operation.
def permissions_for(user: User) -> list[str]:
    permissions = ["profile:read"]
    if not user.is_verified:
        return permissions
    permissions += ["account:create", "account:read", "transfer:create", "transfer:read",
                    "balance:read", "asset:read", "transaction:read"]
    if user.role == "ADMIN":
        permissions += ["asset:create", "asset:activate", "asset:deactivate",
                        "user:read", "user:verify", "user:credentials", "audit:read", "transaction:reverse", "funding:create"]
    return sorted(permissions)


# Defines the public profile fields returned for the authenticated session. It avoids exposing password hashes or internal authentication state.
class ProfileResponse(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool
    is_admin: bool


@router.post("/register", status_code=status.HTTP_201_CREATED)
# Creates a user through the user service and commits the registration atomically. It maps duplicate usernames and domain validation failures to safe HTTP responses.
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
# Verifies the submitted password against the stored hash and issues a signed access token only on success. It also returns current profile and permission data so clients can render the appropriate experience.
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
# Returns the authenticated user's safe profile fields. The dependency supplies identity from the validated token rather than trusting a user ID in the request.
def current_profile(user: User = Depends(get_current_user)):
    return ProfileResponse(id=user.id, username=user.username, role=user.role,
                           is_verified=user.is_verified, is_admin=user.role == "ADMIN")


@router.get("/permissions")
# Returns permissions calculated from current database-backed user state. This helps clients present available actions without making the client the authorization authority.
def current_permissions(user: User = Depends(get_current_user)):
    return {"permissions": permissions_for(user)}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
# Persists the current token's unique identifier and expiry in the revocation table. Server-side revocation makes logout effective before the JWT's natural expiry.
def logout(payload: dict = Depends(get_token_payload),
           db: Session = Depends(get_db),
           _user: User = Depends(get_current_user)):
    # Revocation is stored server-side so logout takes effect before JWT expiry.
    expires = datetime.fromtimestamp(int(payload["exp"]), timezone.utc)
    if db.query(RevokedToken).filter(RevokedToken.jti == payload["jti"]).first() is None:
        db.add(RevokedToken(jti=payload["jti"], expires_at=expires))
        db.commit()
    return None
