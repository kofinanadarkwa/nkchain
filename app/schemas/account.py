# NKCHAIN FILE SUMMARY
# Purpose: Account request and response contracts.
# Why this file matters: client-supplied ownership is compatibility input only; authenticated identity remains authoritative.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Account API contracts. Ownership is always derived from the bearer identity."""
from pydantic import BaseModel, ConfigDict, Field


class AccountCreate(BaseModel):
    # Optional only for compatibility with older clients. The API never trusts
    # this value to choose ownership; if supplied, it must match the caller.
    user_id: int | None = Field(default=None, gt=0)


class AccountResponse(BaseModel):
    id: int
    user_id: int | None
    account_type: str
    code: str | None
    model_config = ConfigDict(from_attributes=True)
