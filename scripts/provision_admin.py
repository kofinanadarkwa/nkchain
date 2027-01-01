# NKCHAIN FILE SUMMARY
# Purpose: Trusted local administrator provisioning utility.
# Why this file matters: privilege elevation is intentionally kept outside public self-service endpoints and invalidates previously issued sessions.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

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
from app.services.password_recovery_service import cancel_open_recovery_requests


# Creates or elevates the selected user to a verified administrator, hashes the supplied password and increments token_version so existing sessions become invalid. This trusted local path avoids exposing privilege elevation through public registration.
def provision_admin(db: Session, username: str, password: str) -> User:
    """Create or elevate an administrator and invalidate every prior session."""
    user = db.query(User).filter(User.username == username).with_for_update().first()
    if user is None:
        user = User(username=username)
        db.add(user)
    cancel_open_recovery_requests(db, user.id)
    user.password_hash = hash_password(password)
    user.role = "ADMIN"
    user.is_verified = True
    # Privilege elevation and credential replacement must stale every prior JWT.
    user.token_version = (user.token_version or 0) + 1
    return user


# Collects operator-approved administrator credentials, opens a database session and invokes provision_admin with commit/rollback handling. It provides a controlled operational entry point for bootstrapping or recovering administrative access.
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
        provision_admin(db, username, password)
        db.commit()
        print(f"Verified administrator provisioned: {username}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
