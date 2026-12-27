"""Provision a verified administrator through an interactive local operator session.

This is deliberately not an unauthenticated HTTP endpoint: elevating privilege
must require trusted database/operator access rather than self-service signup.
"""

import getpass
import os
import sys

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.database.connection import SessionLocal
from app.models.user import User


def main() -> None:
    username = input("Administrator username: ").strip()
    if not username:
        raise SystemExit("Administrator username cannot be empty.")
    password = getpass.getpass("New password (12+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if len(password) < 12 or password != confirmation:
        raise SystemExit("Passwords must match and contain at least 12 characters.")
    if not os.getenv("JWT_SECRET_KEY") or len(os.environ["JWT_SECRET_KEY"]) < 32:
        raise SystemExit("Configure JWT_SECRET_KEY (at least 32 characters) first.")

    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(username=username)
            db.add(user)
        user.password_hash = hash_password(password)
        user.role = "ADMIN"
        user.is_verified = True
        db.commit()
        print(f"Verified administrator provisioned: {username}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
