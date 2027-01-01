# NKCHAIN FILE SUMMARY
# Purpose: Trusted local administrator provisioning utility.
# Why this file matters: privilege elevation is restricted to trusted operators, explicitly confirmed for existing accounts, audited, and clears authentication throttles while invalidating prior sessions.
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
from app.models.audit import AuditLog
from app.services.auth_throttle import clear_user_failures
from app.services.password_recovery_service import cancel_open_recovery_requests


# Creates or elevates the selected user to a verified administrator, hashes the supplied password and increments token_version so existing sessions become invalid. This trusted local path avoids exposing privilege elevation through public registration.
def provision_admin(
    db: Session,
    username: str,
    password: str,
    *,
    confirm_existing: bool = False,
) -> User:
    """Create the initial admin or elevate an existing user after explicit confirmation."""
    user = db.query(User).filter(User.username == username).with_for_update().first()
    created = user is None
    if created:
        user = User(username=username)
        db.add(user)
        db.flush()
    elif not confirm_existing:
        raise ValueError(
            "Explicit confirmation is required before changing an existing account."
        )

    previous_role = user.role
    previous_is_verified = user.is_verified
    cancel_open_recovery_requests(db, user.id)
    clear_user_failures(db, user.username)
    # Retain compatibility with legacy per-user counters while clearing the
    # current username/action/IP buckets above.
    user.failed_login_attempts = 0
    user.locked_until = None
    user.recovery_phrase_failures = 0
    user.recovery_phrase_locked_until = None
    user.password_hash = hash_password(password)
    user.role = "ADMIN"
    user.is_verified = True
    # Privilege elevation and credential replacement must stale every prior JWT.
    user.token_version = (user.token_version or 0) + 1
    db.add(AuditLog(
        actor_user_id=None,
        actor_source="TRUSTED_LOCAL_OPERATOR",
        action="ADMIN_ACCOUNT_PROVISIONED",
        target_type="USER",
        target_id=str(user.id),
        details={
            "created": created,
            "previous_role": previous_role,
            "previous_is_verified": previous_is_verified,
            "new_role": "ADMIN",
            "new_is_verified": True,
            "sessions_invalidated": True,
            "open_recovery_requests_cancelled": True,
        },
    ))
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
        existing = db.query(User).filter(User.username == username).first()
        confirm_existing = False
        if existing is not None:
            confirmation = input(
                f"Account '{username}' already exists. This will replace its password, "
                "promote it to ADMIN and mark it verified. Type 'yes' to continue: "
            )
            if confirmation.strip().casefold() != "yes":
                raise SystemExit("Administrator provisioning cancelled.")
            confirm_existing = True

        provision_admin(
            db, username, password, confirm_existing=confirm_existing
        )
        db.commit()
        print(f"Verified administrator provisioned: {username}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
