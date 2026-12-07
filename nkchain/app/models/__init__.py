#these models are imported becuase SQLAlchemy needs to know about my models before their tables can be created.

from app.models.user import User
from app.models.account import Account

from app.models.ledger.transaction import (
    LedgerTransaction,
    TransactionStatus,
)

from app.models.ledger.entry import LedgerEntry

__all__ = ["User", "Account", "LedgerTransaction", "LedgerEntry", "TransactionStatus",]
#This makes the enum available elsewhere in the application.



"""
This ensures SQLAlchemy registers the new model before table creation.

The two above imports are important because Base.metadata.create_all() must  know about the models before it  creates the
tables.

"""
