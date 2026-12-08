
"""
This module defines the Pydantic schemas for transfer requests and responses.

Transfer schemas are kept separate from account schemas because a transfer
represents an operation between accounts, rather than an account itself.
"""

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class TransferCreate(BaseModel):
    """
    Defines the information required to initiate a transfer.

    The client identifies the sending and receiving accounts, specifies
    the asset and amount, and may provide a reference for idempotency.
    """

    sender_account_id: int
    receiver_account_id: int
    asset: str
    amount: Decimal

    # Optional client-provided idempotency key.
    # When omitted, the transfer service generates a reference.
    reference: Optional[str] = None


class TransferResponse(BaseModel):
    """
    Defines the information returned after a transfer is created.

    The response identifies the resulting ledger transaction.
    """

    transaction_id: int
    reference: str
    status: str
