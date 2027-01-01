"""Shared PostgreSQL-backed IP and authenticated-principal request throttling."""
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.security import hash_identifier, get_current_user
from app.database.connection import get_db
from app.models.rate_limit import RateLimitBucket


def _increment_bucket(db: Session, action: str, identifier: str,
                      limit: int, window_minutes: int) -> None:
    if limit < 1 or window_minutes < 1 or 60 % window_minutes:
        raise ValueError("Rate-limit configuration must use positive limits and a window dividing 60")
    now = datetime.now(timezone.utc)
    window_start = now.replace(
        minute=(now.minute // window_minutes) * window_minutes,
        second=0, microsecond=0,
    )
    key_hash = hash_identifier(f"{action}:{identifier}")
    # Keep cleanup off the hot path except briefly at the start of each hour.
    if now.minute == 0 and now.second < 5:
        db.execute(delete(RateLimitBucket).where(
            RateLimitBucket.window_start < now - timedelta(days=2)
        ))
    statement = insert(RateLimitBucket).values(
        action=action, key_hash=key_hash, window_start=window_start, request_count=1
    ).on_conflict_do_update(
        index_elements=["action", "key_hash", "window_start"],
        set_={"request_count": RateLimitBucket.request_count + 1},
    ).returning(RateLimitBucket.request_count)
    count = db.execute(statement).scalar_one()
    # Commit before continuing: denied requests must count, and this dependency
    # runs before endpoint business logic starts its own transaction.
    db.commit()
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Request rate limit exceeded. Try again after the current window.",
            headers={"Retry-After": str(window_minutes * 60)},
        )


def enforce_ip_rate_limit(db: Session, request: Request, action: str, limit: int,
                          window_minutes: int = 15) -> None:
    """Atomically increment a per-action/client bucket shared across API workers."""
    client_ip = request.client.host if request.client else "unknown-client"
    _increment_bucket(db, action, client_ip, limit, window_minutes)


def enforce_user_rate_limit(db: Session, user_id: int, action: str, limit: int,
                            window_minutes: int = 15) -> None:
    """Apply an additional authenticated-principal limit, independent of source IP."""
    _increment_bucket(db, f"user:{action}", str(user_id), limit, window_minutes)


def user_rate_limit(action: str, limit: int, window_minutes: int = 15):
    """Build a FastAPI dependency for per-user limits on authenticated routers."""
    def dependency(
        db: Session = Depends(get_db),
        user=Depends(get_current_user),
    ) -> None:
        enforce_user_rate_limit(db, user.id, action, limit, window_minutes)
    return dependency
