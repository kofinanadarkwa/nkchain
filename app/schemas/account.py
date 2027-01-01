# NKCHAIN FILE SUMMARY
# Purpose: Account request and response contracts.
# Why this file matters: client-supplied ownership is compatibility input only; authenticated identity remains authoritative.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Account API contracts. Ownership is always derived from the bearer identity."""
from pydantic import BaseModel, ConfigDict, Field
from app.schemas.base import StrictRequestModel


# Validates an account-creation request. The optional user_id exists only for older clients; the API derives actual ownership from the authenticated user.
class AccountCreate(StrictRequestModel):
    # Optional only for compatibility with older clients. The API never trusts
    # this value to choose ownership; if supplied, it must match the caller.
    user_id: int | None = Field(default=None, gt=0)


# Defines the safe account fields serialized to API clients. Explicit response fields prevent internal ORM state from leaking.
class AccountResponse(BaseModel):
    id: int
    user_id: int | None
    account_type: str
    code: str | None
    model_config = ConfigDict(from_attributes=True)
