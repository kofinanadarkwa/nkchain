# NKCHAIN FILE SUMMARY
# Purpose: Verified-administrator audit-log endpoint.
# Why this file matters: privileged operational history is exposed only through a server-enforced administrator dependency.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Verified-administrator audit and operational endpoints."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.database.connection import get_db
from app.models.audit import AuditLog
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get("/audit-logs")
# Returns the newest audit events with a bounded result count. The verified-admin dependency protects operational history, which is essential for accountability without exposing sensitive activity to ordinary users.
def list_audit_logs(limit: int = Query(default=100, ge=1, le=500),
                    _admin: User = Depends(require_verified_admin),
                    db: Session = Depends(get_db)):
    rows = (db.query(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit).all())
    return [{"id": row.id, "actor_user_id": row.actor_user_id, "action": row.action,
             "target_type": row.target_type, "target_id": row.target_id,
             "details": row.details, "created_at": row.created_at.isoformat()}
            for row in rows]
