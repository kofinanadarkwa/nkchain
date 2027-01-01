# NKCHAIN FILE SUMMARY
# Purpose: User creation and retrieval business operations.
# Why this file matters: password and recovery phrase hashing happen before persistence; callers retain transaction ownership.
"""User business operations; persistence transaction boundaries remain with callers."""
from sqlalchemy.orm import Session
from app.core.security import hash_password
from app.models.user import User


def has_verified_administrator(db: Session) -> bool:
    """Return whether customer self-registration has been bootstrapped by a verified administrator."""
    return db.query(User.id).filter(
        User.role == "ADMIN", User.is_verified.is_(True)
    ).first() is not None


def create_user(db: Session, username: str, password: str, *, reset_phrase: str | None = None) -> User:
    if reset_phrase is not None and len(reset_phrase) < 10:
        raise ValueError("Recovery phrase must contain at least 10 characters")
    user = User(username=username.strip(), password_hash=hash_password(password),
                reset_phrase_hash=hash_password(reset_phrase) if reset_phrase is not None else None)
    db.add(user)
    db.flush()
    return user

def get_users(db: Session) -> list[User]:
    return db.query(User).order_by(User.id.asc()).all()
