"""Shared password-recovery lifecycle operations.

Recovery requests are open only while PENDING or APPROVED. Credential changes
cancel outstanding requests and invalidate any reset token already delivered.
"""
from sqlalchemy.orm import Session

from app.models.password_reset import PasswordResetRequest


OPEN_RECOVERY_STATUSES = ("PENDING", "APPROVED")


def cancel_open_recovery_requests(
    db: Session,
    user_id: int,
    *,
    exclude_request_id: int | None = None,
) -> int:
    """Cancel a user's outstanding recovery requests without committing.

    The caller owns the surrounding credential-change transaction. The
    currently consumed request may be excluded so it remains an auditable
    APPROVED request with consumed_at set.
    """
    query = (
        db.query(PasswordResetRequest)
        .filter(
            PasswordResetRequest.user_id == user_id,
            PasswordResetRequest.status.in_(OPEN_RECOVERY_STATUSES),
        )
        .with_for_update()
    )
    if exclude_request_id is not None:
        query = query.filter(PasswordResetRequest.id != exclude_request_id)

    requests = query.all()
    for request in requests:
        request.status = "CANCELLED"
        request.reset_token_hash = None
        request.reset_token_expires_at = None
        request.reset_token_delivered_at = None

    db.flush()
    return len(requests)
