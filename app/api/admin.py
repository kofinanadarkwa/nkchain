# NKCHAIN FILE SUMMARY
# Purpose: Verified-administrator funding, recovery approval and audit endpoints.
# Why this file matters: privileged actions are server-authorized and auditable; admins receive recovery metadata only, never recovery secrets.
"""Verified-administrator operational endpoints."""
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel
from app.schemas.base import StrictRequestModel
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.core.security import require_verified_admin
from app.core.rate_limit import user_rate_limit
from app.database.connection import get_db
from app.models.audit import AuditLog
from app.models.user import User
from app.models.account import Account
from app.models.password_reset import PasswordResetRequest
from app.schemas.funding import FundingCreate
from app.schemas.transfer import TransferResponse
from app.services.funding_service import fund_user_account

router = APIRouter(prefix="/admin", tags=["Administration"], dependencies=[Depends(user_rate_limit("admin", 30))])
RECOVERY_APPROVAL_LIFETIME_MINUTES = 15

class RecoveryDecision(StrictRequestModel):
    approved: bool

@router.get("/accounts")
def list_fundable_accounts(db: Session = Depends(get_db), _admin: User = Depends(require_verified_admin)):
    rows = (db.query(Account, User.username).join(User, User.id == Account.user_id)
            .filter(Account.account_type == "USER").order_by(User.username.asc(), Account.id.asc()).all())
    return [{"account_id": a.id, "user_id": a.user_id, "username": name, "account_type": a.account_type}
            for a, name in rows]

@router.post("/funding", response_model=TransferResponse, dependencies=[Depends(user_rate_limit("system_funding", 10))])
def create_system_funding(payload: FundingCreate, db: Session = Depends(get_db),
                          admin: User = Depends(require_verified_admin)):
    account = db.query(Account).filter(Account.id == payload.account_id).first()
    if account is None or account.account_type != "USER":
        raise HTTPException(status_code=404, detail="Customer account not found")
    try:
        transaction = fund_user_account(db=db, account_id=payload.account_id, asset=payload.asset,
                                        amount=payload.amount, reference=payload.reference)
        prior = db.query(AuditLog).filter(AuditLog.action == "ACCOUNT_FUNDED",
            AuditLog.target_type == "ACCOUNT", AuditLog.target_id == str(payload.account_id)).all()
        if not any(row.details.get("transaction_id") == transaction.id for row in prior):
            db.add(AuditLog(actor_user_id=admin.id, action="ACCOUNT_FUNDED", target_type="ACCOUNT",
                target_id=str(payload.account_id), details={"account_id": payload.account_id,
                "asset": payload.asset.strip().upper(), "amount": str(payload.amount),
                "reference": transaction.reference, "transaction_id": transaction.id}))
        db.commit()
        db.refresh(transaction)
        return TransferResponse(transaction_id=transaction.id, reference=transaction.reference,
            status=transaction.status, reversal_of_id=transaction.reversal_of_id)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Funding reference is already in use") from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        raise HTTPException(status_code=409 if "Funding reference" in message else 400, detail=message) from exc

@router.get("/password-reset-requests")
def list_password_reset_requests(limit: int = Query(default=100, ge=1, le=500),
        db: Session = Depends(get_db), _admin: User = Depends(require_verified_admin)):
    rows = (db.query(PasswordResetRequest, User.username)
            .join(User, User.id == PasswordResetRequest.user_id)
            .filter(PasswordResetRequest.status == "PENDING")
            .order_by(PasswordResetRequest.created_at.asc()).limit(limit).all())
    # Deliberately omit receipt hashes, recovery phrases and reset-token fields.
    return [{"request_id": r.id, "username": username, "status": r.status,
             "created_at": r.created_at.isoformat(), "expires_at": r.expires_at.isoformat()}
            for r, username in rows]

@router.post("/password-reset-requests/{request_id}/decision")
def decide_password_reset(payload: RecoveryDecision, request_id: int = Path(gt=0),
        db: Session = Depends(get_db), admin: User = Depends(require_verified_admin)):
    request = (db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id)
               .with_for_update().first())
    if request is None:
        raise HTTPException(status_code=404, detail="Password-reset request not found")
    now = datetime.now(timezone.utc)
    expiry = request.expires_at.replace(tzinfo=timezone.utc) if request.expires_at.tzinfo is None else request.expires_at
    if request.status != "PENDING" or expiry <= now:
        if request.status == "PENDING":
            request.status = "EXPIRED"
            db.commit()
        raise HTTPException(status_code=409, detail="Request is no longer pending or has expired")
    request.status = "APPROVED" if payload.approved else "REJECTED"
    if payload.approved:
        # Approval has a short independent lifetime from the original request.
        request.expires_at = now + timedelta(minutes=RECOVERY_APPROVAL_LIFETIME_MINUTES)
    request.decided_at = now
    request.decided_by_user_id = admin.id
    db.add(AuditLog(actor_user_id=admin.id,
        action="PASSWORD_RESET_APPROVED" if payload.approved else "PASSWORD_RESET_REJECTED",
        target_type="USER", target_id=str(request.user_id),
        details={"request_id": request.id}))
    db.commit()
    return {"request_id": request.id, "status": request.status}

@router.get("/audit-logs")
def list_audit_logs(limit: int = Query(default=100, ge=1, le=500),
                    _admin: User = Depends(require_verified_admin), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
    return [{"id": row.id, "actor_user_id": row.actor_user_id,
             "actor_source": row.actor_source, "action": row.action,
             "target_type": row.target_type, "target_id": row.target_id,
             "details": row.details, "created_at": row.created_at.isoformat()} for row in rows]
