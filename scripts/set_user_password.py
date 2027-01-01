# NKCHAIN FILE SUMMARY
# Purpose: Trusted local password provisioning utility.
# Why this file matters: supports credential recovery for an existing user without changing role or verification privileges.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Set credentials for an existing customer using a trusted local operator session.

This is the migration path for accounts created before password authentication
was introduced. It does not change verification or role privileges.
"""

import getpass
import os

from app.core.security import hash_password
from app.database.connection import SessionLocal
from app.models.user import User
from app.services.password_recovery_service import cancel_open_recovery_requests


# Replaces the password hash for an existing user and increments token_version to invalidate all outstanding sessions. It deliberately leaves role and verification unchanged so credential recovery cannot silently grant privileges.
def set_user_password(db, username: str, password: str) -> User:
    """Replace an existing user's password and invalidate all prior sessions."""
    user = db.query(User).filter(User.username == username).with_for_update().first()
    if user is None:
        raise ValueError("User not found; this command does not create accounts.")
    cancel_open_recovery_requests(db, user.id)
    user.password_hash = hash_password(password)
    user.token_version = (user.token_version or 0) + 1
    return user


# Collects the target username and new password from a trusted local operator, then runs the password update with explicit transaction handling. This supports recovery for existing accounts without a public unauthenticated reset endpoint.
def main() -> None:
    username = input("Existing username: ").strip()
    if not username:
        raise SystemExit("Username cannot be empty.")
    password = getpass.getpass("New password (12+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if len(password) < 12 or password != confirmation:
        raise SystemExit("Passwords must match and contain at least 12 characters.")
    secret = os.getenv("JWT_SECRET_KEY", "")
    if len(secret) < 32:
        raise SystemExit("Configure JWT_SECRET_KEY (at least 32 characters) first.")

    db = SessionLocal()
    try:
        set_user_password(db, username, password)
        db.commit()
        print(f"Credentials updated for {username}; role and verification were unchanged.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
