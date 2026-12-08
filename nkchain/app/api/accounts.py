
"""
This module exposes HTTP endpoints for NKChain accounts.

The API layer handles incoming requests, delegates account
operations to the account service, manages database
transactions and translates service errors into HTTP responses.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.account import AccountCreate, AccountResponse
from app.services.account_service import (
    create_account,
    get_account,
    get_user_accounts,
)


router = APIRouter(
    prefix="/accounts",
    tags=["Accounts"],
)


@router.post(
    "/",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_account_endpoint(
    account_data: AccountCreate,
    db: Session = Depends(get_db),
):
    """
    Creates a new customer account.

    The service validates the user and creates the account.
    The API commits the database transaction.
    """

    try:
        account = create_account(
            db=db,
            user_id=account_data.user_id,
        )

        db.commit()
        db.refresh(account)

        return account

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Account could not be created because of a database conflict",
        )


@router.get(
    "/{account_id}",
    response_model=AccountResponse,
)
def get_account_endpoint(
    account_id: int,
    db: Session = Depends(get_db),
):
    """
    Retrieves an account by its ID.
    """

    try:
        return get_account(
            db=db,
            account_id=account_id,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )



@router.get(
    "/user/{user_id}",
    response_model=list[AccountResponse],
)
def get_user_accounts_endpoint(
    user_id: int,
    db: Session = Depends(get_db),
):
    """
    Retrieves all accounts belonging to a customer.

    Returns 404 if the requested customer does not exist.
    """

    try:
        return get_user_accounts(
            db=db,
            user_id=user_id,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
