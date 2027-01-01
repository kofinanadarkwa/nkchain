# NKCHAIN FILE SUMMARY
# Purpose: Customer account and balance HTTP endpoints.
# Why this file matters: ownership is derived from the authenticated principal, and the router owns the commit boundary for account creation.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Customer account endpoints; identity and ownership are enforced server-side."""
from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_user
from app.core.rate_limit import user_rate_limit
from app.database.connection import get_db
from app.models.user import User
from app.models.account import Account
from app.models.asset import Asset
from app.models.ledger.entry import LedgerEntry
from app.schemas.account import AccountCreate, AccountResponse
from app.services.account_service import create_account, get_account, get_user_accounts
from app.services.ledger_service import get_account_balance

router = APIRouter(prefix="/accounts", tags=["Accounts"], dependencies=[Depends(user_rate_limit("accounts", 90))])


@router.post("/", response_model=AccountResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit("account_create", 5))])
# Creates a USER account for the authenticated, verified user. Rejects attempts to create an account for another user, delegates account rules to the service, and commits or rolls back at the HTTP boundary; this keeps ownership and transaction completion server-controlled.
def create_account_endpoint(payload: AccountCreate, db: Session = Depends(get_db),
                            user: User = Depends(require_verified_user)):
    if payload.user_id is not None and payload.user_id != user.id:
        raise HTTPException(status_code=403, detail="You can only create accounts for yourself")
    try:
        account = create_account(db, user.id)
        db.commit()
        db.refresh(account)
        return account
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account could not be created") from exc


@router.get("/", response_model=list[AccountResponse])
# Returns only the verified caller's accounts. Deriving the user ID from the authenticated principal prevents callers from enumerating another user's accounts.
def list_my_accounts(user: User = Depends(require_verified_user), db: Session = Depends(get_db)):
    return get_user_accounts(db, user.id)


@router.get("/user/{user_id}", response_model=list[AccountResponse])
# Provides the user-scoped account listing route while enforcing that the requested ID belongs to the caller. Returning 404 for mismatches avoids confirming another user's existence.
def get_user_accounts_endpoint(user_id: int = Path(gt=0), db: Session = Depends(get_db),
                               user: User = Depends(require_verified_user)):
    if user_id != user.id:
        raise HTTPException(status_code=404, detail="User not found")
    return get_user_accounts(db, user.id)


@router.get("/{account_id}/balances")
# Checks account ownership before deriving per-asset balances from ledger postings. This matters because balances must come from the ledger, not a client-supplied or independently mutable balance field.
def account_balances(account_id: int = Path(gt=0), user: User = Depends(require_verified_user),
                     db: Session = Depends(get_db)):
    account = db.query(Account).filter(Account.id == account_id,
        Account.user_id == user.id, Account.account_type == "USER").first()
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    assets = (db.query(Asset).join(LedgerEntry, LedgerEntry.asset_id == Asset.id)
              .filter(LedgerEntry.account_id == account_id).distinct()
              .order_by(Asset.symbol.asc()).all())
    return [{"asset": asset.symbol,
             "balance": get_account_balance(db, account_id, asset.symbol),
             "is_active": asset.is_active} for asset in assets]


@router.get("/{account_id}", response_model=AccountResponse)
# Loads an account and applies an ownership/type check before returning it. The 404 response hides whether an inaccessible account exists.
def get_account_endpoint(account_id: int = Path(gt=0), db: Session = Depends(get_db),
                         user: User = Depends(require_verified_user)):
    try:
        account = get_account(db, account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Account not found") from exc
    if account.user_id != user.id or account.account_type != "USER":
        raise HTTPException(status_code=404, detail="Account not found")
    return account
