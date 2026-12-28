# NKCHAIN FILE SUMMARY
# Purpose: Authentication, token lifecycle and authorization dependencies.
# Why this file matters: database-backed user state, revocation and token versions prevent stale JWT claims from becoming permanent authority.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Authentication and authorization dependencies for NKChain.

The database remains authoritative for roles and verification. JWT claims
identify a session but never grant permissions on their own.
"""
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.user import User
from app.models.revoked_token import RevokedToken

_password_hash = PasswordHash.recommended()
_bearer = HTTPBearer(auto_error=False)
_ALGORITHM = "HS256"


def _secret() -> str:
    secret = os.getenv("JWT_SECRET_KEY")
    if not secret or len(secret) < 32:
        raise RuntimeError("JWT_SECRET_KEY must be configured with at least 32 characters")
    return secret


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    return bool(password_hash) and _password_hash.verify(password, password_hash)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "jti": str(uuid4()),
        "token_version": user.token_version,
        "iat": now,
        "exp": now + timedelta(minutes=30),
    }
    return jwt.encode(payload, _secret(), algorithm=_ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, _secret(), algorithms=[_ALGORITHM])
    except (jwt.InvalidTokenError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_token_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(credentials.credentials)
    if not payload.get("jti") or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    return payload


def get_current_user(
    payload: dict = Depends(get_token_payload),
    db: Session = Depends(get_db),
) -> User:
    revoked = db.query(RevokedToken).filter(RevokedToken.jti == payload["jti"]).first()
    if revoked is not None:
        raise HTTPException(status_code=401, detail="This session has been revoked")
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token") from exc
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication is required")
    # Password provisioning increments the database version. Tokens issued
    # before that change (or before versioned tokens were introduced) are stale.
    if payload.get("token_version") != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This session is no longer valid",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_verified_user(user: User = Depends(get_current_user)) -> User:
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Your NKChain account is awaiting verification")
    return user


def require_verified_admin(user: User = Depends(require_verified_user)) -> User:
    if user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="A verified administrator is required")
    return user
