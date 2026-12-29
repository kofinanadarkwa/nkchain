# NKCHAIN FILE SUMMARY
# Purpose: User creation and retrieval business operations.
# Why this file matters: separates identity workflows from HTTP routing so they can be reused and tested independently.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""User business operations; persistence transaction boundaries remain with callers."""

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User


# Normalizes the username, hashes the password, adds the user and flushes to obtain its ID without committing. This keeps credential handling and identity creation reusable while the caller controls transaction atomicity.
def create_user(db: Session, username: str, password: str) -> User:
    # Hash before persistence so credentials are never stored or logged in plaintext.
    user = User(username=username.strip(), password_hash=hash_password(password))
    db.add(user)
    db.flush()
    return user


# Returns users in stable primary-key order for the administrator user-management workflow. Authorization is enforced by the API route before this service is called.
def get_users(db: Session) -> list[User]:
    return db.query(User).order_by(User.id.asc()).all()
