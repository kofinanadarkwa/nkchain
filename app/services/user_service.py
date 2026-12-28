# NKCHAIN FILE SUMMARY
# Purpose: User creation and retrieval business operations.
# Why this file matters: separates identity workflows from HTTP routing so they can be reused and tested independently.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""User business operations; persistence transaction boundaries remain with callers."""

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User


def create_user(db: Session, username: str, password: str) -> User:
    # Hash before persistence so credentials are never stored or logged in plaintext.
    user = User(username=username.strip(), password_hash=hash_password(password))
    db.add(user)
    db.flush()
    return user


def get_users(db: Session) -> list[User]:
    return db.query(User).order_by(User.id.asc()).all()
