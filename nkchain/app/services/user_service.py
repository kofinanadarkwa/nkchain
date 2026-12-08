
"""
This module contains the business logic for NKChain users.

It handles user creation and retrieval.

The service layer manages user-related database operations,
while the API layer manages HTTP requests and transaction
boundaries.
"""

from sqlalchemy.orm import Session

from app.models.user import User


def create_user(db: Session, username: str) -> User:
    """
    Creates a new user.

    The database generates the user's ID and creation timestamp.

    This function flushes the new user but does not commit.
    The caller owns the transaction boundary.
    """

    user = User(username=username)

    db.add(user)

    # Generate database-managed values without committing.
    db.flush()

    return user


def get_users(db: Session) -> list[User]:
    """
    Retrieves all registered users.

    Users are returned in ascending ID order.
    """

    return (
        db.query(User)
        .order_by(User.id.asc())
        .all()
    )
