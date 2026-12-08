
"""
This module exposes HTTP endpoints for NKChain users.

The API layer handles incoming requests, delegates user
operations to the user service, manages database transaction
boundaries and translates database errors into HTTP responses.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.user import UserCreate, UserResponse
from app.services.user_service import (
    create_user as create_user_service,
    get_users,
)


router = APIRouter(prefix="/users", tags=["Users"])


@router.post(
    "/",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user_endpoint(
    user_data: UserCreate,
    db: Session = Depends(get_db),
):
    """
    Creates a new user through the user service.

    The API owns the transaction boundary and translates
    duplicate username conflicts into HTTP 409 responses.
    """

    try:
        user = create_user_service(
            db=db,
            username=user_data.username,
        )

        db.commit()
        db.refresh(user)

        return user

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this username already exists",
        )


@router.get("/", response_model=list[UserResponse])
def list_users(db: Session = Depends(get_db)):
    """
    Returns all registered users.

    The user service handles the database query.
    """

    return get_users(db=db)
