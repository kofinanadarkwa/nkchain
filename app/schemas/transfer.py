# NKCHAIN FILE SUMMARY
# Purpose: Transfer, reversal and response contracts.
# Why this file matters: positive Decimal amounts and caller-retained references are validated before financial services execute.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""
Pydantic schemas for transfer requests and responses.

The request reference is mandatory at the HTTP boundary: only the caller
can retain a stable idempotency key across network retries.
"""

from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class TransferCreate(BaseModel):
    sender_account_id: int = Field(gt=0)
    receiver_account_id: int = Field(gt=0)
    asset: str = Field(min_length=1, max_length=20)
    amount: Decimal = Field(gt=0)
    reference: str = Field(min_length=1, max_length=100)

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Transaction reference cannot be empty")
        return value


class TransferResponse(BaseModel):
    transaction_id: int
    reference: str
    status: str
    reversal_of_id: int | None = None


class ReversalCreate(BaseModel):
    reference: str = Field(min_length=1, max_length=100)

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reversal reference cannot be empty")
        return value
