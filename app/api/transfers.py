# NKCHAIN FILE SUMMARY
# Purpose: Transfer, transaction inspection and reversal endpoints.
# Why this file matters: participant ownership and administrator permissions are enforced at the API boundary; postings and audit records share atomic commits.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Transfer endpoints with authenticated ownership and ledger-backed history."""
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_user, require_verified_admin
from app.core.rate_limit import user_rate_limit
from app.database.connection import get_db
from app.models.account import Account
from app.models.ledger.entry import LedgerEntry
from app.models.ledger.transaction import LedgerTransaction
from app.models.asset import Asset
from app.models.user import User
from app.models.audit import AuditLog
from app.schemas.transfer import TransferCreate, TransferResponse, ReversalCreate
from app.services.transfer_service import transfer_funds
from app.services.ledger_service import reverse_transaction

router = APIRouter(prefix="/transfers", tags=["Transfers"], dependencies=[Depends(user_rate_limit("transfers", 30))])


# Finds a transaction only when one of its ledger accounts belongs to the requesting user. This participant-scoped lookup prevents transaction references from becoming an information-disclosure path.
def _visible_transaction(db: Session, reference: str, user: User):
    row = (db.query(LedgerTransaction)
           .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
           .join(Account, Account.id == LedgerEntry.account_id)
           .filter(LedgerTransaction.reference == reference,
                   Account.user_id == user.id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return row


@router.post("/", response_model=TransferResponse, dependencies=[Depends(user_rate_limit("transfer_create", 30))])
# Verifies sender ownership, delegates transfer invariants and ledger postings to the service, then commits the transaction. It translates idempotency conflicts and validation failures into HTTP responses while preserving atomic rollback.
def create_transfer_endpoint(payload: TransferCreate, db: Session = Depends(get_db),
                             user: User = Depends(require_verified_user)):
    sender = db.query(Account).filter(Account.id == payload.sender_account_id).first()
    if sender is None or sender.user_id != user.id or sender.account_type != "USER":
        raise HTTPException(status_code=404, detail="Sender account not found")
    try:
        transaction = transfer_funds(db=db, sender_account_id=payload.sender_account_id,
            receiver_account_id=payload.receiver_account_id, asset=payload.asset,
            amount=payload.amount, reference=payload.reference)
        db.commit()
        db.refresh(transaction)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Idempotency reference conflict; retry with the same request") from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        raise HTTPException(status_code=409 if "Idempotency reference" in message else 400,
                            detail=message) from exc
    return TransferResponse(transaction_id=transaction.id, reference=transaction.reference,
                            status=transaction.status, reversal_of_id=transaction.reversal_of_id)


@router.get("/")
# Lists distinct transactions visible through the authenticated user's accounts, newest first. Scoping through ledger participation prevents users from browsing unrelated transaction history.
def list_transactions(limit: int = Query(default=100, ge=1, le=500),
                      db: Session = Depends(get_db),
                      user: User = Depends(require_verified_user)):
    rows = (db.query(LedgerTransaction)
            .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
            .join(Account, Account.id == LedgerEntry.account_id)
            .filter(Account.user_id == user.id).distinct()
            .order_by(LedgerTransaction.created_at.desc(), LedgerTransaction.id.desc())
            .limit(limit).all())
    return [{"id": row.id, "reference": row.reference, "status": row.status,
             "created_at": row.created_at.isoformat(), "reversal_of_id": row.reversal_of_id}
            for row in rows]


@router.get("/{reference:path}")
# Returns a transaction header and its ordered ledger postings only after participant authorization. It hides internal system-account IDs and serializes exact decimal values as strings to avoid precision loss.
def get_transfer(reference: str = Path(min_length=1, max_length=100), db: Session = Depends(get_db),
                 user: User = Depends(require_verified_user)):
    row = _visible_transaction(db, reference, user)

    # The same participant check gates both the transaction header and its
    # postings. Never expose ledger rows through an unscoped transaction ID.
    postings = (
        db.query(LedgerEntry, Account, Asset)
        .join(Account, Account.id == LedgerEntry.account_id)
        .join(Asset, Asset.id == LedgerEntry.asset_id)
        .filter(LedgerEntry.transaction_id == row.id)
        .order_by(LedgerEntry.id.asc())
        .all()
    )

    return {
        "id": row.id,
        "reference": row.reference,
        "status": row.status,
        "created_at": row.created_at.isoformat(),
        "reversal_of_id": row.reversal_of_id,
        "entries": [
            {
                "entry_id": entry.id,
                # System account identifiers are internal implementation details.
                "account_id": account.id if account.account_type == "USER" else None,
                "account_type": account.account_type,
                "asset": asset.symbol,
                # Decimal strings preserve the database's exact numeric value.
                "debit": str(entry.debit),
                "credit": str(entry.credit),
            }
            for entry, account, asset in postings
        ],
    }


@router.post("/{transaction_id}/reverse", response_model=TransferResponse, dependencies=[Depends(user_rate_limit("transaction_reverse", 10))])
# Runs an administrator-authorized compensating reversal and records its audit event in the same commit. It checks for an existing matching audit record so retries do not duplicate the audit trail.
def reverse_transfer_endpoint(payload: ReversalCreate, transaction_id: int = Path(gt=0),
                              db: Session = Depends(get_db),
                              admin: User = Depends(require_verified_admin)):
    try:
        transaction = reverse_transaction(db=db, transaction_id=transaction_id,
                                           reference=payload.reference)

        # The ledger reversal and its audit event share one commit. Querying
        # after reverse_transaction() is safe because that service locks the
        # original transaction before returning an existing or new reversal.
        prior_audits = (
            db.query(AuditLog)
            .filter(
                AuditLog.action == "TRANSACTION_REVERSED",
                AuditLog.target_type == "TRANSACTION",
                AuditLog.target_id == str(transaction_id),
            )
            .all()
        )
        already_audited = any(
            log.details.get("reversal_transaction_id") == transaction.id
            for log in prior_audits
        )
        if not already_audited:
            db.add(AuditLog(
                actor_user_id=admin.id,
                action="TRANSACTION_REVERSED",
                target_type="TRANSACTION",
                target_id=str(transaction_id),
                details={
                    "original_transaction_id": transaction_id,
                    "reversal_transaction_id": transaction.id,
                    "reference": transaction.reference,
                },
            ))
        db.commit()
        db.refresh(transaction)
        return TransferResponse(transaction_id=transaction.id, reference=transaction.reference,
            status=transaction.status, reversal_of_id=transaction.reversal_of_id)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409,
            detail="The transaction has already been reversed or the reference is in use") from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        raise HTTPException(status_code=409 if "already been reversed" in message else 400,
                            detail=message) from exc
