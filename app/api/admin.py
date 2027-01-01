# NKCHAIN FILE SUMMARY
# Purpose: Verified-administrator system funding and audit-log endpoints.
# Why this file matters: internal funding and privileged operational history are protected and attributable at the API boundary.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Verified-administrator audit and operational endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.database.connection import get_db
from app.models.audit import AuditLog
from app.models.user import User
from app.models.account import Account
from app.schemas.funding import FundingCreate
from app.schemas.transfer import TransferResponse
from app.services.funding_service import fund_user_account
from sqlalchemy.exc import IntegrityError

router = APIRouter(prefix="/admin", tags=["Administration"])



@router.get("/accounts")
# Lists customer USER accounts and their usernames for the verified administrator funding workflow. It exposes no ledger balance or SYSTEM account details and never makes this administrative view available to customers.
def list_fundable_accounts(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_verified_admin),
):
    rows = (
        db.query(Account, User.username)
        .join(User, User.id == Account.user_id)
        .filter(Account.account_type == "USER")
        .order_by(User.username.asc(), Account.id.asc())
        .all()
    )
    return [
        {
            "account_id": account.id,
            "user_id": account.user_id,
            "username": username,
            "account_type": account.account_type,
        }
        for account, username in rows
    ]


@router.post("/funding", response_model=TransferResponse)
# Allows only a verified administrator to credit a USER account through the reserved EXTERNAL_FUNDING system account. The funding transaction and attributable audit event share one atomic commit.
def create_system_funding(
    payload: FundingCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_verified_admin),
):
    account = db.query(Account).filter(Account.id == payload.account_id).first()
    if account is None or account.account_type != "USER":
        raise HTTPException(status_code=404, detail="Customer account not found")
    try:
        transaction = fund_user_account(
            db=db,
            account_id=payload.account_id,
            asset=payload.asset,
            amount=payload.amount,
            reference=payload.reference,
        )
        prior_audit = (
            db.query(AuditLog)
            .filter(
                AuditLog.action == "ACCOUNT_FUNDED",
                AuditLog.target_type == "ACCOUNT",
                AuditLog.target_id == str(payload.account_id),
            )
            .all()
        )
        already_audited = any(
            row.details.get("transaction_id") == transaction.id
            for row in prior_audit
        )
        if not already_audited:
            db.add(AuditLog(
                actor_user_id=admin.id,
                action="ACCOUNT_FUNDED",
                target_type="ACCOUNT",
                target_id=str(payload.account_id),
                details={
                    "account_id": payload.account_id,
                    "asset": payload.asset.strip().upper(),
                    "amount": str(payload.amount),
                    "reference": transaction.reference,
                    "transaction_id": transaction.id,
                },
            ))
        db.commit()
        db.refresh(transaction)
        return TransferResponse(
            transaction_id=transaction.id,
            reference=transaction.reference,
            status=transaction.status,
            reversal_of_id=transaction.reversal_of_id,
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Funding reference is already in use",
        ) from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        raise HTTPException(
            status_code=409 if "Funding reference" in message else 400,
            detail=message,
        ) from exc


@router.get("/audit-logs")
# Returns the newest audit events with a bounded result count. The verified-admin dependency protects operational history, which is essential for accountability without exposing sensitive activity to ordinary users.
def list_audit_logs(limit: int = Query(default=100, ge=1, le=500),
                    _admin: User = Depends(require_verified_admin),
                    db: Session = Depends(get_db)):
    rows = (db.query(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit).all())
    return [{"id": row.id, "actor_user_id": row.actor_user_id, "action": row.action,
             "target_type": row.target_type, "target_id": row.target_id,
             "details": row.details, "created_at": row.created_at.isoformat()}
            for row in rows]
