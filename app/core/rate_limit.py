"""Shared PostgreSQL-backed fixed-window IP request throttling."""
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.core.security import hash_identifier
from app.models.rate_limit import RateLimitBucket

def enforce_ip_rate_limit(db: Session, request: Request, action: str, limit: int,
                          window_minutes: int = 15) -> None:
    """Atomically increment a per-action/client bucket shared across API workers."""
    now = datetime.now(timezone.utc)
    window_start = now.replace(
        minute=(now.minute // window_minutes) * window_minutes,
        second=0, microsecond=0,
    )
    client_ip = request.client.host if request.client else "unknown-client"
    key_hash = hash_identifier(f"{action}:{client_ip}")
    # Bound table growth while retaining enough history to cover active windows.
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
    # Commit before the endpoint continues so rejected requests are counted too.
    db.commit()
    if count > limit:
        raise HTTPException(status_code=429,
            detail=f"Too many {action} attempts from this network. Try again after the 15-minute window.")
