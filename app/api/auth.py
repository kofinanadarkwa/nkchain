# NKCHAIN FILE SUMMARY
# Purpose: Registration, login, recovery requests, password reset and session endpoints.
# Why this file matters: all credential transitions are verified and committed server-side; administrator approval never exposes recovery phrases or passwords.
"""Authentication, account recovery and session endpoints."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from app.core.security import create_access_token, get_current_user, get_token_payload, hash_password, verify_password
from app.database.connection import get_db
from app.models.user import User
from app.models.revoked_token import RevokedToken
from app.models.password_reset import PasswordResetRequest
from app.models.audit import AuditLog
from app.models.rate_limit import RateLimitBucket
from app.services.user_service import create_user as create_user_service

router = APIRouter(prefix="/auth", tags=["Authentication"])
LOGIN_FAILURE_LIMIT = 4
LOGIN_LOCK_MINUTES = 30
RESET_COOLDOWN_MINUTES = 30
RESET_DAILY_LIMIT = 3
RESET_REQUEST_LIFETIME_HOURS = 24
RESET_TOKEN_LIFETIME_MINUTES = 5
RECOVERY_PHRASE_FAILURE_LIMIT = 5
RECOVERY_PHRASE_LOCK_MINUTES = 30
IP_WINDOW_MINUTES = 15
LOGIN_IP_LIMIT = 10
RECOVERY_IP_LIMIT = 5

class Registration(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)
    reset_phrase: str = Field(min_length=20, max_length=256)
    reset_phrase_confirmation: str = Field(min_length=20, max_length=256)
    @model_validator(mode="after")
    def phrases_match(self):
        if self.reset_phrase != self.reset_phrase_confirmation:
            raise ValueError("Recovery phrases do not match")
        return self

class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)

class RecoveryRequestCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    reset_phrase: str = Field(min_length=1, max_length=256)

class RecoveryPhraseUpdate(BaseModel):
    current_password: str = Field(min_length=12, max_length=128)
    reset_phrase: str = Field(min_length=20, max_length=256)
    reset_phrase_confirmation: str = Field(min_length=20, max_length=256)
    @model_validator(mode="after")
    def phrases_match(self):
        if self.reset_phrase != self.reset_phrase_confirmation:
            raise ValueError("Recovery phrases do not match")
        return self

class PasswordChange(BaseModel):
    reset_token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)
    password_confirmation: str = Field(min_length=12, max_length=128)
    @model_validator(mode="after")
    def passwords_match(self):
        if self.new_password != self.password_confirmation:
            raise ValueError("Passwords do not match")
        return self

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 1800

class ProfileResponse(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool
    is_admin: bool

def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def _aware(value):
    # SQLite may return naive timestamps in tests; PostgreSQL stores aware values.
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value

def _enforce_ip_rate_limit(db: Session, request: Request, action: str, limit: int):
    # Fixed 15-minute UTC windows and an atomic PostgreSQL upsert make this
    # counter consistent across multiple API workers. Raw IPs are never stored.
    now = datetime.now(timezone.utc)
    window_minute = (now.minute // IP_WINDOW_MINUTES) * IP_WINDOW_MINUTES
    window_start = now.replace(minute=window_minute, second=0, microsecond=0)
    client_ip = request.client.host if request.client else "unknown-client"
    key_hash = _digest(f"{action}:{client_ip}")
    # Keep only two days of coarse counters so the security table does not grow forever.
    db.execute(delete(RateLimitBucket).where(RateLimitBucket.window_start < now - timedelta(days=2)))
    statement = pg_insert(RateLimitBucket).values(
        action=action, key_hash=key_hash, window_start=window_start, request_count=1
    ).on_conflict_do_update(
        index_elements=["action", "key_hash", "window_start"],
        set_={"request_count": RateLimitBucket.request_count + 1},
    ).returning(RateLimitBucket.request_count)
    count = db.execute(statement).scalar_one()
    db.commit()
    if count > limit:
        raise HTTPException(status_code=429, detail=f"Too many {action} attempts from this network. Try again after the 15-minute window.")

def permissions_for(user: User) -> list[str]:
    permissions = ["profile:read"]
    if not user.is_verified:
        return permissions
    permissions += ["account:create", "account:read", "transfer:create", "transfer:read",
                    "balance:read", "asset:read", "transaction:read"]
    if user.role == "ADMIN":
        permissions += ["asset:create", "asset:activate", "asset:deactivate",
                        "user:read", "user:verify", "password-reset:review",
                        "audit:read", "transaction:reverse", "funding:create"]
    return sorted(permissions)

@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: Registration, db: Session = Depends(get_db)):
    try:
        user = create_user_service(db, payload.username, payload.password,
                                   reset_phrase=payload.reset_phrase)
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
def login(payload: Credentials, client_request: Request, db: Session = Depends(get_db)):
    _enforce_ip_rate_limit(db, client_request, "login", LOGIN_IP_LIMIT)
    user = db.query(User).filter(User.username == payload.username.strip()).with_for_update().first()
    now = datetime.now(timezone.utc)
    if user is None:
        # Perform a slow hash verification for unknown names to reduce timing-based enumeration.
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(status_code=401, detail="Invalid username or password",
                            headers={"WWW-Authenticate": "Bearer"})
    locked_until = _aware(user.locked_until)
    if locked_until and locked_until > now:
        raise HTTPException(status_code=423, detail=f"Account login is temporarily locked until {locked_until.isoformat()}")
    if locked_until and locked_until <= now:
        user.locked_until = None
        user.failed_login_attempts = 0
    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= LOGIN_FAILURE_LIMIT:
            user.failed_login_attempts = 0
            user.locked_until = now + timedelta(minutes=LOGIN_LOCK_MINUTES)
            db.add(AuditLog(actor_user_id=user.id, action="LOGIN_LOCKOUT_TRIGGERED",
                            target_type="USER", target_id=str(user.id), details={"duration_minutes": LOGIN_LOCK_MINUTES}))
            db.commit()
            raise HTTPException(status_code=423, detail="Four consecutive failed attempts. Login is locked for 30 minutes.")
        db.commit()  # Persist the failure before returning; raising first would roll it back.
        raise HTTPException(status_code=401, detail="Invalid username or password",
                            headers={"WWW-Authenticate": "Bearer"})
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    return {"access_token": create_access_token(user), "token_type": "bearer", "expires_in": 1800,
            "user": {"id": user.id, "username": user.username, "role": user.role,
                     "is_verified": user.is_verified, "is_admin": user.role == "ADMIN"},
            "permissions": permissions_for(user)}

@router.post("/recovery-requests", status_code=status.HTTP_202_ACCEPTED)
def create_recovery_request(payload: RecoveryRequestCreate, client_request: Request, db: Session = Depends(get_db)):
    _enforce_ip_rate_limit(db, client_request, "recovery", RECOVERY_IP_LIMIT)
    now = datetime.now(timezone.utc)
    user = db.query(User).filter(User.username == payload.username.strip()).with_for_update().first()
    # Generic response for missing users and incorrect phrases avoids confirming account existence.
    if user is None or not user.reset_phrase_hash:
        raise HTTPException(status_code=202, detail="If the supplied recovery details are valid, a request can be submitted.")
    phrase_lock = _aware(user.recovery_phrase_locked_until)
    if phrase_lock and phrase_lock > now:
        raise HTTPException(status_code=429, detail="Recovery phrase verification is temporarily rate-limited.")
    if not verify_password(payload.reset_phrase, user.reset_phrase_hash):
        user.recovery_phrase_failures += 1
        if user.recovery_phrase_failures >= RECOVERY_PHRASE_FAILURE_LIMIT:
            user.recovery_phrase_failures = 0
            user.recovery_phrase_locked_until = now + timedelta(minutes=RECOVERY_PHRASE_LOCK_MINUTES)
        db.commit()
        raise HTTPException(status_code=202, detail="If the supplied recovery details are valid, a request can be submitted.")
    user.recovery_phrase_failures = 0
    user.recovery_phrase_locked_until = None
    latest = (db.query(PasswordResetRequest).filter(PasswordResetRequest.user_id == user.id)
              .order_by(PasswordResetRequest.created_at.desc()).first())
    if latest and _aware(latest.created_at) > now - timedelta(minutes=RESET_COOLDOWN_MINUTES):
        raise HTTPException(status_code=429, detail="Only one password-reset request may be submitted every 30 minutes.")
    recent_count = (db.query(PasswordResetRequest).filter(
        PasswordResetRequest.user_id == user.id,
        PasswordResetRequest.created_at >= now - timedelta(hours=24)).count())
    if recent_count >= RESET_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="The limit of three password-reset requests in 24 hours has been reached.")
    receipt = secrets.token_urlsafe(32)
    request = PasswordResetRequest(user_id=user.id, receipt_hash=_digest(receipt),
        status="PENDING", created_at=now, expires_at=now + timedelta(hours=RESET_REQUEST_LIFETIME_HOURS))
    db.add(request)
    db.commit()
    db.refresh(request)
    return {"request_id": request.id, "receipt": receipt,
            "message": "Save this private receipt. Use it to check the administrator's decision."}

@router.get("/recovery-requests/{request_id}/status")
def recovery_request_status(request_id: int, client_request: Request,
                            receipt: str = Query(min_length=32, max_length=256),
                            db: Session = Depends(get_db)):
    _enforce_ip_rate_limit(db, client_request, "recovery-status", 10)
    request = (db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id)
               .with_for_update().first())
    if request is None or not secrets.compare_digest(request.receipt_hash, _digest(receipt)):
        raise HTTPException(status_code=404, detail="Recovery request not found.")
    now = datetime.now(timezone.utc)
    if request.status == "PENDING" and _aware(request.expires_at) <= now:
        request.status = "EXPIRED"
        db.commit()
    result = {"request_id": request.id, "status": request.status}
    if request.status == "APPROVED":
        if request.reset_token_delivered_at is None and request.consumed_at is None:
            raw_token = secrets.token_urlsafe(48)
            request.reset_token_hash = _digest(raw_token)
            request.reset_token_expires_at = now + timedelta(minutes=RESET_TOKEN_LIFETIME_MINUTES)
            request.reset_token_delivered_at = now
            db.commit()
            result["reset_token"] = raw_token
            result["expires_in_seconds"] = 300
        else:
            result["message"] = "The one-time reset token has already been delivered or consumed. If it was lost, submit a new request after the cooldown."
    return result

@router.post("/password-reset")
def reset_password(payload: PasswordChange, client_request: Request, db: Session = Depends(get_db)):
    _enforce_ip_rate_limit(db, client_request, "password-reset", 5)
    now = datetime.now(timezone.utc)
    request = (db.query(PasswordResetRequest)
               .filter(PasswordResetRequest.reset_token_hash == _digest(payload.reset_token))
               .with_for_update().first())
    if (request is None or request.consumed_at is not None or request.status != "APPROVED"
        or request.reset_token_expires_at is None
        or _aware(request.reset_token_expires_at) <= now):
        raise HTTPException(status_code=400, detail="Reset token is invalid, expired or already used.")
    user = db.query(User).filter(User.id == request.user_id).with_for_update().first()
    if user is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid.")
    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    user.failed_login_attempts = 0
    user.locked_until = None
    request.consumed_at = now
    db.add(AuditLog(actor_user_id=user.id, action="PASSWORD_RESET_COMPLETED",
                    target_type="USER", target_id=str(user.id), details={"request_id": request.id}))
    db.commit()
    return {"message": "Password changed. All previous sessions have been invalidated."}

@router.put("/recovery-phrase")
def update_recovery_phrase(payload: RecoveryPhraseUpdate, request: Request,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _enforce_ip_rate_limit(db, request, "recovery-phrase", RECOVERY_IP_LIMIT)
    user = db.query(User).filter(User.id == user.id).with_for_update().one()
    if not verify_password(payload.current_password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= LOGIN_FAILURE_LIMIT:
            user.failed_login_attempts = 0
            user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=LOGIN_LOCK_MINUTES)
        db.commit()
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    user.failed_login_attempts = 0
    user.reset_phrase_hash = hash_password(payload.reset_phrase)
    user.token_version += 1
    db.add(AuditLog(actor_user_id=user.id, action="RECOVERY_PHRASE_CHANGED",
        target_type="USER", target_id=str(user.id), details={}))
    db.commit()
    return {"message": "Recovery phrase updated. Sign in again to continue."}

@router.get("/me", response_model=ProfileResponse)
def current_profile(user: User = Depends(get_current_user)):
    return ProfileResponse(id=user.id, username=user.username, role=user.role,
                           is_verified=user.is_verified, is_admin=user.role == "ADMIN")

@router.get("/permissions")
def current_permissions(user: User = Depends(get_current_user)):
    return {"permissions": permissions_for(user)}

@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: dict = Depends(get_token_payload), db: Session = Depends(get_db),
           _user: User = Depends(get_current_user)):
    expires = datetime.fromtimestamp(int(payload["exp"]), timezone.utc)
    if db.query(RevokedToken).filter(RevokedToken.jti == payload["jti"]).first() is None:
        db.add(RevokedToken(jti=payload["jti"], expires_at=expires))
        db.commit()
    return None

# A valid dummy hash equalizes the expensive password-verification path for unknown usernames.
_DUMMY_PASSWORD_HASH = hash_password("dummy-password-used-only-for-timing-equalization")
