# NKCHAIN FILE SUMMARY
# Purpose: Customer account business operations.
# Why this file matters: account creation and lookup are reusable outside route handlers, and the service does not own commit/rollback.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module contains the business logic for NKChain accounts.

It handles customer account creation and account retrieval.

The service layer enforces account-related business rules,
while the API layer manages HTTP requests and database
transaction boundaries.
"""

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.user import User


# Verifies that the customer exists, creates a USER account and flushes it to obtain its database ID without committing. Keeping this rule in a service makes account creation reusable and leaves atomic transaction ownership with the caller.
def create_account(db: Session, user_id: int) -> Account:
    """
    Creates a new customer account.

    A customer must exist before an account can be created.

    New accounts are USER accounts. SYSTEM accounts are
    managed separately through application initialization
    and dedicated administrative operations.

    This function flushes the new account to the database
    but does not commit. The caller owns the transaction boundary.
    """

    # Verify that the customer exists before creating the account.
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise ValueError("User not found")

    account = Account(
        user_id=user_id,
        account_type="USER",
        code=None,
    )

    db.add(account)

    # Assigns the database-generated account ID without committing.
    db.flush()

    return account


# Loads one account by its primary key and raises a domain-level error when it does not exist. It centralizes lookup behavior without embedding HTTP response policy in the service.
def get_account(db: Session, account_id: int) -> Account:
    """
    Retrieves an account using its unique database ID.

    Raises ValueError when the requested account does not exist.
    """

    account = (
        db.query(Account)
        .filter(Account.id == account_id)
        .first()
    )

    if account is None:
        raise ValueError("Account not found")

    return account



# Verifies the user exists and returns that user's USER accounts in stable ID order. It supports multiple accounts per customer and returns an empty list when the customer has none.
def get_user_accounts(db: Session, user_id: int) -> list[Account]:
    """
    Retrieves all customer accounts belonging to a user.

    First verifies that the requested customer exists.
    A customer may have multiple accounts.

    Raises ValueError if the user does not exist.
    Returns an empty list if the user exists but has no accounts.
    """

    # Verify that the requested customer exists.
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise ValueError("User not found")

    return (
        db.query(Account)
        .filter(
            Account.user_id == user_id,
            Account.account_type == "USER",
        )
        .order_by(Account.id)
        .all()
    )
