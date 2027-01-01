"""Username-and-source-IP scoped authentication throttling."""
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.security import hash_identifier
from app.models.auth_attempt import AuthAttempt


# Delay applied after each consecutive failure. The delay is scoped to a
# username/action/IP tuple, never to the user globally.
_FAILURE_DELAYS_SECONDS = (0, 2, 5, 15, 30, 60, 120, 300)


def username_key_hash(username: str) -> str:
    """Return a stable keyed digest for all throttle buckets belonging to a user."""
    normalized_username = username.strip().casefold()
    return hash_identifier(f"auth-throttle-user:{normalized_username}")


def _key(action: str, username: str, request: Request) -> str:
    ip = request.client.host if request.client else "unknown-client"
    normalized_username = username.strip().casefold()
    return hash_identifier(f"{action}:{normalized_username}:{ip}")


def remaining_delay(db: Session, action: str, username: str, request: Request) -> int:
    key_hash = _key(action, username, request)
    row = db.query(AuthAttempt).filter(AuthAttempt.key_hash == key_hash).first()
    if row is None or row.locked_until is None:
        return 0
    remaining = (row.locked_until - datetime.now(timezone.utc)).total_seconds()
    return max(0, int(remaining + 0.999))


def record_failure(db: Session, action: str, username: str, request: Request) -> int:
    now = datetime.now(timezone.utc)
    key_hash = _key(action, username, request)
    statement = insert(AuthAttempt).values(
        action=action, key_hash=key_hash, username_hash=username_key_hash(username),
        failure_count=1,
        locked_until=None, updated_at=now,
    ).on_conflict_do_update(
        index_elements=["key_hash"],
        set_={
            "failure_count": AuthAttempt.failure_count + 1,
            "updated_at": now,
        },
    ).returning(AuthAttempt.failure_count)
    count = db.execute(statement).scalar_one()
    delay = _FAILURE_DELAYS_SECONDS[min(count - 1, len(_FAILURE_DELAYS_SECONDS) - 1)]
    locked_until = now + timedelta(seconds=delay) if delay else None
    db.query(AuthAttempt).filter(AuthAttempt.key_hash == key_hash).update(
        {AuthAttempt.locked_until: locked_until, AuthAttempt.updated_at: now},
        synchronize_session=False,
    )
    db.flush()
    return delay


def clear_failures(db: Session, action: str, username: str, request: Request) -> None:
    key_hash = _key(action, username, request)
    db.query(AuthAttempt).filter(AuthAttempt.key_hash == key_hash).delete(
        synchronize_session=False
    )
    db.flush()



def clear_user_failures(db: Session, username: str) -> None:
    """Clear every action/IP throttle bucket for one username."""
    db.query(AuthAttempt).filter(
        AuthAttempt.username_hash == username_key_hash(username)
    ).delete(synchronize_session=False)
    db.flush()
