# NKCHAIN FILE SUMMARY
# Purpose: Registration, login, recovery requests, password reset and session endpoints.
# Why this file matters: all credential transitions are verified and committed server-side; administrator approval never exposes recovery phrases or passwords.
"""Authentication, account recovery and session endpoints."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, Field, model_validator
from app.schemas.base import StrictRequestModel
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.core.security import create_access_token, get_current_user, get_token_payload, hash_password, hash_identifier, verify_password
from app.database.connection import get_db
from app.models.user import User
from app.models.revoked_token import RevokedToken
from app.models.password_reset import PasswordResetRequest
from app.models.audit import AuditLog
from app.models.rate_limit import RateLimitBucket
from app.services.user_service import create_user as create_user_service, has_verified_administrator
from app.services.password_recovery_service import cancel_open_recovery_requests
from app.core.rate_limit import enforce_ip_rate_limit, user_rate_limit
from app.services.auth_throttle import remaining_delay, record_failure, clear_failures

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

class Registration(StrictRequestModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)
    reset_phrase: str = Field(min_length=10, max_length=256)
    reset_phrase_confirmation: str = Field(min_length=10, max_length=256)
    @model_validator(mode="after")
    def phrases_match(self):
        if self.reset_phrase != self.reset_phrase_confirmation:
            raise ValueError("Recovery phrases do not match")
        return self

class Credentials(StrictRequestModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)

class RecoveryRequestCreate(StrictRequestModel):
    username: str = Field(min_length=3, max_length=50)
    reset_phrase: str = Field(min_length=1, max_length=256)

class RecoveryStatusRequest(StrictRequestModel):
    receipt: str = Field(min_length=32, max_length=256)

class RecoveryPhraseUpdate(StrictRequestModel):
    current_password: str = Field(min_length=12, max_length=128)
    reset_phrase: str = Field(min_length=10, max_length=256)
    reset_phrase_confirmation: str = Field(min_length=10, max_length=256)
    @model_validator(mode="after")
    def phrases_match(self):
        if self.reset_phrase != self.reset_phrase_confirmation:
            raise ValueError("Recovery phrases do not match")
        return self

class PasswordChange(StrictRequestModel):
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
def register(payload: Registration, client_request: Request, db: Session = Depends(get_db)):
    # Bootstrap is a trusted operator action: no customer can become the first human identity.
    if not has_verified_administrator(db):
        raise HTTPException(
            status_code=403,
            detail="Customer registration is unavailable until a trusted operator provisions the initial administrator.",
        )
    enforce_ip_rate_limit(db, client_request, "registration", 5)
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
    enforce_ip_rate_limit(db, client_request, "login", LOGIN_IP_LIMIT)
    username = payload.username.strip()
    delay = remaining_delay(db, "login", username, client_request)
    if delay:
        raise HTTPException(
            status_code=429,
            detail="Invalid username or password",
            headers={"Retry-After": str(delay)},
        )
    user = db.query(User).filter(User.username == username).with_for_update().first()
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    if not verify_password(payload.password, password_hash):
        record_failure(db, "login", username, client_request)
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid username or password",
                            headers={"WWW-Authenticate": "Bearer"})
    clear_failures(db, "login", username, client_request)
    db.commit()
    return {"access_token": create_access_token(user), "token_type": "bearer", "expires_in": 1800,
            "user": {"id": user.id, "username": user.username, "role": user.role,
                     "is_verified": user.is_verified, "is_admin": user.role == "ADMIN"},
            "permissions": permissions_for(user)}

@router.post("/recovery-requests", status_code=status.HTTP_202_ACCEPTED)
def create_recovery_request(payload: RecoveryRequestCreate, client_request: Request, db: Session = Depends(get_db)):
    enforce_ip_rate_limit(db, client_request, "recovery", RECOVERY_IP_LIMIT)
    now = datetime.now(timezone.utc)
    username = payload.username.strip()
    generic_response = "If the supplied recovery details are valid, a request can be submitted."
    if remaining_delay(db, "recovery", username, client_request):
        raise HTTPException(status_code=202, detail=generic_response)
    user = db.query(User).filter(User.username == username).with_for_update().first()
    phrase_hash = user.reset_phrase_hash if user is not None else None
    if not phrase_hash:
        verify_password(payload.reset_phrase, _DUMMY_PASSWORD_HASH)
        db.commit()
        raise HTTPException(status_code=202, detail=generic_response)
    if not verify_password(payload.reset_phrase, phrase_hash):
        record_failure(db, "recovery", username, client_request)
        db.commit()
        raise HTTPException(status_code=202, detail=generic_response)
    clear_failures(db, "recovery", username, client_request)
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

@router.post("/recovery-requests/{request_id}/status")
def recovery_request_status(payload: RecoveryStatusRequest, client_request: Request,
                            request_id: int = Path(gt=0), db: Session = Depends(get_db)):
    enforce_ip_rate_limit(db, client_request, "recovery-status", 10)
    request = (db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id)
               .with_for_update().first())
    if request is None or not secrets.compare_digest(request.receipt_hash, _digest(payload.receipt)):
        raise HTTPException(status_code=404, detail="Recovery request not found.")
    now = datetime.now(timezone.utc)
    if request.status in {"PENDING", "APPROVED"} and _aware(request.expires_at) <= now:
        request.status = "EXPIRED"
        request.reset_token_hash = None
        request.reset_token_expires_at = None
        request.reset_token_delivered_at = None
        db.commit()
    result = {"request_id": request.id, "status": request.status}
    if request.status == "APPROVED":
        if request.consumed_at is None:
            # Rotate the outstanding token on each receipt-authenticated poll.
            # Only the latest hash is valid; the token itself is never persisted.
            raw_token = secrets.token_urlsafe(48)
            request.reset_token_hash = _digest(raw_token)
            request.reset_token_expires_at = now + timedelta(minutes=RESET_TOKEN_LIFETIME_MINUTES)
            request.reset_token_delivered_at = now
            db.commit()
            result["reset_token"] = raw_token
            result["expires_in_seconds"] = 300
    return result

@router.post("/password-reset")
def reset_password(payload: PasswordChange, client_request: Request, db: Session = Depends(get_db)):
    enforce_ip_rate_limit(db, client_request, "password-reset", 5)
    now = datetime.now(timezone.utc)
    request = (db.query(PasswordResetRequest)
               .filter(PasswordResetRequest.reset_token_hash == _digest(payload.reset_token))
               .with_for_update().first())
    if (request is None or request.consumed_at is not None or request.status != "APPROVED"
        or request.reset_token_expires_at is None
        or _aware(request.expires_at) <= now
        or _aware(request.reset_token_expires_at) <= now):
        raise HTTPException(status_code=400, detail="Reset token is invalid, expired or already used.")
    user = db.query(User).filter(User.id == request.user_id).with_for_update().first()
    if user is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid.")
    cancel_open_recovery_requests(db, user.id, exclude_request_id=request.id)
    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    user.failed_login_attempts = 0
    user.locked_until = None
    request.consumed_at = now
    db.add(AuditLog(actor_user_id=user.id, action="PASSWORD_RESET_COMPLETED",
                    target_type="USER", target_id=str(user.id), details={"request_id": request.id}))
    db.commit()
    return {"message": "Password changed. All previous sessions have been invalidated."}

@router.put("/recovery-phrase", dependencies=[Depends(user_rate_limit("recovery_phrase", 5))])
def update_recovery_phrase(payload: RecoveryPhraseUpdate, request: Request,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_ip_rate_limit(db, request, "recovery-phrase", RECOVERY_IP_LIMIT)
    user = db.query(User).filter(User.id == user.id).with_for_update().one()
    username = user.username
    if remaining_delay(db, "recovery-phrase-change", username, request):
        raise HTTPException(status_code=429, detail="Current password is incorrect.")
    if not verify_password(payload.current_password, user.password_hash):
        record_failure(db, "recovery-phrase-change", username, request)
        db.commit()
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    clear_failures(db, "recovery-phrase-change", username, request)
    cancel_open_recovery_requests(db, user.id)
    user.reset_phrase_hash = hash_password(payload.reset_phrase)
    user.token_version += 1
    db.add(AuditLog(actor_user_id=user.id, action="RECOVERY_PHRASE_CHANGED",
        target_type="USER", target_id=str(user.id), details={}))
    db.commit()
    return {"message": "Recovery phrase updated. Sign in again to continue."}

@router.get("/me", response_model=ProfileResponse, dependencies=[Depends(user_rate_limit("profile", 90))])
def current_profile(user: User = Depends(get_current_user)):
    return ProfileResponse(id=user.id, username=user.username, role=user.role,
                           is_verified=user.is_verified, is_admin=user.role == "ADMIN")

@router.get("/permissions", dependencies=[Depends(user_rate_limit("permissions", 90))])
def current_permissions(user: User = Depends(get_current_user)):
    return {"permissions": permissions_for(user)}

@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(user_rate_limit("logout", 30))])
def logout(payload: dict = Depends(get_token_payload), db: Session = Depends(get_db),
           _user: User = Depends(get_current_user)):
    expires = datetime.fromtimestamp(int(payload["exp"]), timezone.utc)
    if db.query(RevokedToken).filter(RevokedToken.jti == payload["jti"]).first() is None:
        db.add(RevokedToken(jti=payload["jti"], expires_at=expires))
        db.commit()
    return None

# A valid dummy hash equalizes the expensive password-verification path for unknown usernames.
_DUMMY_PASSWORD_HASH = hash_password("dummy-password-used-only-for-timing-equalization")
