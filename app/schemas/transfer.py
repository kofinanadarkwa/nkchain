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
from app.schemas.base import StrictRequestModel


# Validates the sender, receiver, asset, positive Decimal amount and caller-provided idempotency reference. A stable reference is required so clients can safely retry a request after network uncertainty.
class TransferCreate(StrictRequestModel):
    sender_account_id: int = Field(gt=0)
    receiver_account_id: int = Field(gt=0)
    asset: str = Field(min_length=1, max_length=20)
    amount: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    reference: str = Field(min_length=1, max_length=100)

    @field_validator("amount")
    @classmethod
    def finite_amount(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("Amount must be a finite decimal number")
        return value

    @field_validator("reference")
    @classmethod
    # Trims whitespace and rejects a reference that becomes empty. Canonicalizing the key avoids treating visually identical references as separate operations.
    def normalize_reference(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Transaction reference must be non-empty and contain no control characters")
        return value


# Defines the stable result returned for a posted or reversed transaction, including its lineage when it is a reversal.
class TransferResponse(BaseModel):
    transaction_id: int
    reference: str
    status: str
    reversal_of_id: int | None = None


# Validates the caller-supplied unique reference for a compensating transaction. Requiring a separate reference makes the reversal independently traceable and retryable.
class ReversalCreate(StrictRequestModel):
    reference: str = Field(min_length=1, max_length=100)

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Reversal reference must be non-empty and contain no control characters")
        return value
