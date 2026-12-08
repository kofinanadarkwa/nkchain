
"""
This module exposes HTTP endpoints for ledger transfers.

The API layer accepts transfer requests, delegates business logic to
the transfer service, manages the database transaction boundary and
translates service outcomes into HTTP responses.

The ledger remains the ultimate source of truth for account balances.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.ledger.transaction import LedgerTransaction
from app.schemas.transfer import TransferCreate, TransferResponse
from app.services.transfer_service import transfer_funds


router = APIRouter(
    prefix="/transfers",
    tags=["Transfers"],
)


@router.post("/", response_model=TransferResponse)
def create_transfer_endpoint(
    transfer_data: TransferCreate,
    db: Session = Depends(get_db),
):
    """
    Accepts a transfer request and translates service outcomes into HTTP responses.

    Args:
        transfer_data: Validated transfer details supplied by the client.
        db: SQLAlchemy session provided by the database dependency.

    Returns:
        TransferResponse containing the transaction ID, reference and status.

    Important behaviour:
        - Delegates transfer coordination to the transfer service.
        - Commits the transaction only after the service succeeds.
        - Rolls back the database transaction if an error occurs.
        - Converts application-level errors into appropriate HTTP responses.

    The API owns the database transaction boundary so that the transaction
    record and its associated ledger entries are committed atomically.
    """

    try:
        transaction = transfer_funds(
            db=db,
            sender_account_id=transfer_data.sender_account_id,
            receiver_account_id=transfer_data.receiver_account_id,
            asset=transfer_data.asset,
            amount=transfer_data.amount,
            reference=transfer_data.reference,
        )

        # The transaction record and both ledger entries must be committed
        # together. A failure must not leave a partially recorded transfer.
        db.commit()
        db.refresh(transaction)

    except IntegrityError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The transfer conflicts with an existing record or database constraint.",
        ) from error

    except ValueError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error

    return TransferResponse(
        transaction_id=transaction.id,
        reference=transaction.reference,
        status=transaction.status,
    )


@router.get("/")
def list_transactions(
    limit: int = 100,
    db: Session = Depends(get_db),
):
    """
    Returns the most recent ledger transactions, with the newest first.

    Args:
        limit: Maximum number of transactions to return.
        db: SQLAlchemy session provided by the database dependency.

    Returns:
        A list of transaction details.

    The limit is restricted to prevent unnecessarily large database queries.
    """

    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit must be between 1 and 500",
        )

    rows = (
        db.query(LedgerTransaction)
        .order_by(
            LedgerTransaction.created_at.desc(),
            LedgerTransaction.id.desc(),
        )
        .limit(limit)
        .all()
    )

    return [
        {
            "id": row.id,
            "reference": row.reference,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
