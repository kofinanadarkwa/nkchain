# NKCHAIN FILE SUMMARY
# Purpose: SQLAlchemy model registration package.
# Why this file matters: imports every mapped entity so metadata creation and Alembic see the complete schema.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Import all mapped entities so migrations and SQLAlchemy metadata stay complete."""
from app.models.user import User
from app.models.account import Account
from app.models.asset import Asset
from app.models.audit import AuditLog
from app.models.revoked_token import RevokedToken
from app.models.ledger.transaction import LedgerTransaction, TransactionStatus
from app.models.ledger.entry import LedgerEntry

__all__ = [
    "User", "Account", "Asset", "AuditLog", "RevokedToken",
    "LedgerTransaction", "LedgerEntry", "TransactionStatus",
]
