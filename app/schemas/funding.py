# NKCHAIN FILE SUMMARY
# Purpose: Validate administrator system-funding requests at the HTTP boundary.
# Why this file matters: prevents malformed account, asset, amount and reference values reaching financial services.
# Keep business posting rules in services, not in this schema.

"""Validated request contract for administrator system funding."""
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator
from app.schemas.base import StrictRequestModel


# Defines the exact caller-controlled fields for one customer funding instruction. The API supplies administrator identity from authentication rather than accepting it in this payload.
class FundingCreate(StrictRequestModel):
    account_id: int = Field(gt=0)
    asset: str = Field(min_length=1, max_length=20)
    amount: Decimal = Field(gt=0)
    reference: str = Field(min_length=1, max_length=100)

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Funding reference cannot be empty")
        return value
