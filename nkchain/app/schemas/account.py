
"""
This module defines the Pydantic schemas for NKChain accounts.

AccountCreate validates incoming account creation requests.
AccountResponse defines the structure of account data returned
to API clients.
"""

from pydantic import BaseModel, ConfigDict, Field


class AccountCreate(BaseModel):
    """
    Validates the information required to create a customer account.

    Customers do not provide an account ID or system account code.
    Those are managed internally by NKChain.
    """

    user_id: int = Field(gt=0)


class AccountResponse(BaseModel):
    """
    Defines the account information returned by the API.

    ORM mode allows Pydantic to construct this schema directly
    from a SQLAlchemy Account model instance.
    """

    id: int
    user_id: int | None
    account_type: str
    code: str | None

    model_config = ConfigDict(from_attributes=True)
