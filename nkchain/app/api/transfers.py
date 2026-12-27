"""Transfer endpoints; identity and ownership checks precede ledger posting."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_verified_admin
from app.database.connection import get_db
from app.models.account import Account
from app.models.ledger.entry import LedgerEntry
from app.models.ledger.transaction import LedgerTransaction
from app.models.user import User
from app.schemas.transfer import TransferCreate, TransferResponse, ReversalCreate
from app.services.transfer_service import transfer_funds
from app.services.ledger_service import reverse_transaction

router = APIRouter(prefix="/transfers", tags=["Transfers"])


@router.post("/", response_model=TransferResponse)
def create_transfer_endpoint(
    transfer_data: TransferCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sender = db.query(Account).filter(Account.id == transfer_data.sender_account_id).first()
    if sender is None or sender.user_id != current_user.id or sender.account_type != "USER":
        raise HTTPException(status_code=404, detail="Sender account not found")
    try:
        transaction = transfer_funds(
            db=db,
            sender_account_id=transfer_data.sender_account_id,
            receiver_account_id=transfer_data.receiver_account_id,
            asset=transfer_data.asset,
            amount=transfer_data.amount,
            reference=transfer_data.reference,
        )
        db.commit()
        db.refresh(transaction)
    except IntegrityError as exc:
        db.rollback()
        # A concurrent duplicate key may win the insert race. The caller can
        # safely retry; the persisted fingerprint prevents changed-payload reuse.
        raise HTTPException(status_code=409, detail="Idempotency reference conflict; retry with the same request") from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        code = 409 if "Idempotency reference" in message else 400
        raise HTTPException(status_code=code, detail=message) from exc

    return TransferResponse(
        transaction_id=transaction.id,
        reference=transaction.reference,
        status=transaction.status,
    )


@router.get("/")
def list_transactions(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Restrict history to transactions touching one of the caller's accounts.
    rows = (
        db.query(LedgerTransaction)
        .join(LedgerEntry, LedgerEntry.transaction_id == LedgerTransaction.id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .filter(Account.user_id == current_user.id)
        .distinct()
        .order_by(LedgerTransaction.created_at.desc(), LedgerTransaction.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {"id": row.id, "reference": row.reference, "status": row.status,
         "created_at": row.created_at.isoformat(),
         "reversal_of_id": row.reversal_of_id}
        for row in rows
    ]


@router.post("/{transaction_id}/reverse", response_model=TransferResponse)
def reverse_transfer_endpoint(
    transaction_id: int,
    payload: ReversalCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_verified_admin),
):
    """Only verified administrators may post compensating reversals."""
    try:
        transaction = reverse_transaction(
            db=db,
            transaction_id=transaction_id,
            reference=payload.reference,
        )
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
            status_code=status.HTTP_409_CONFLICT,
            detail="The transaction has already been reversed or the reference is in use",
        ) from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        code = 409 if "already been reversed" in message else 400
        raise HTTPException(status_code=code, detail=message) from exc
