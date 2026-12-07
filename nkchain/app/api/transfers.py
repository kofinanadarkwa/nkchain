#this is the code that makes up the transfer API

#from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.ledger.transaction import LedgerTransaction
from app.schemas.transfer import TransferCreate, TransferResponse
from app.services.transfer_service import transfer_funds
from app.services.wallet_service import (WalletAssetMismatchError, WalletNotFoundError,)


#the below five imports were added later and seperately from the above imports.
#they were added so that the get_wallet_balance function in the code below is able to run in this file
#they were copied from C:\nkchain\tests\test_ledger.py
#and the initial reason why added the get_wallet_balance function in the first place was because I already had the create_transfer import
"""
And another reason why I added the get_wallet_balance function is because so that I don't have to add this code:

from app.services.ledger_service import(
    create_transfer,
    get_wallet_balance
    )"""


#the ledger is the ultimate source of truth for wallet balances.
#



router = APIRouter(prefix = "/transfers", tags = ["Transfers"],)

@router.post("/", response_model = TransferResponse)
def create_transfer_endpoint(
    transfer_data: TransferCreate,
    db: Session = Depends(get_db)

    ):

    """
The purpose of the rest of this block is to accept a transfer request and translate the 
service outcomes in HTTP.
    """
    try:
        transaction = transfer_funds(
            db = db,
            sender_wallet_id = transfer_data.sender_wallet_id,
            receiver_wallet_id = transfer_data.receiver_wallet_id,
            asset = transfer_data.asset,
            amount = transfer_data.amount,
            reference = transfer_data.reference,
        )

        db.commit()
        db.refresh(transaction)

    except WalletNotFoundError as error:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = str(error),
        ) from error

    except (WalletAssetMismatchError, ValueError) as error:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = str(error),
        ) from error

    except IntegrityError as error:
        db.rollback()
        reference = transfer_data.reference or "the generated transaction reference"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail = f"Transaction with reference '{reference}' already exists.",
        ) from error

    return TransferResponse(
        transaction_id = transaction.id,
        reference = transaction.reference,
        status = transaction.status,
    )




@router.get("/")
def list_transactions(
    limit: int = 100,
    db: Session = Depends(get_db),
):
    """
    The below block of code returns the most recent ledger transactions, the newest are returned first."""
    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "limit must be between 1 and 500",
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
