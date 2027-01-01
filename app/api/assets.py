# NKCHAIN FILE SUMMARY
# Purpose: Asset discovery and administrator registry endpoints.
# Why this file matters: public reads are separated from privileged mutations, and mutations commit with their audit events.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Public asset discovery and verified-administrator registry mutations."""
from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.core.rate_limit import user_rate_limit
from app.database.connection import get_db
from app.models.user import User
from app.models.audit import AuditLog
from app.schemas.asset import AssetCreate, AssetResponse, AssetStatusUpdate
from app.services.asset_service import list_assets, register_asset, set_asset_active, get_asset_by_symbol

router = APIRouter(prefix="/assets", tags=["Assets"])


@router.get("/", response_model=list[AssetResponse])
# Lists registered assets for discovery. Keeping reads separate from administrator-only mutations lets clients inspect supported assets without granting registry privileges.
def get_assets(db: Session = Depends(get_db)):
    return list_assets(db)


@router.get("/{symbol}", response_model=AssetResponse)
# Looks up one asset by symbol and translates a missing-asset service error into HTTP 404. This keeps domain lookup behavior consistent at the API boundary.
def get_asset(symbol: str = Path(min_length=1, max_length=20), db: Session = Depends(get_db)):
    try:
        return get_asset_by_symbol(db, symbol)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/", response_model=AssetResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit("asset_admin", 20))])
# Registers an asset and writes its audit event in the same database transaction. The shared commit ensures a registry change cannot succeed without its operational record.
def create_asset(payload: AssetCreate, db: Session = Depends(get_db),
                 admin: User = Depends(require_verified_admin)):
    try:
        asset = register_asset(db, payload.symbol, payload.name, payload.decimal_places)
        db.add(AuditLog(actor_user_id=admin.id, action="ASSET_REGISTERED",
            target_type="ASSET", target_id=asset.symbol,
            details={"name": asset.name, "decimal_places": asset.decimal_places}))
        db.commit()
        db.refresh(asset)
        return asset
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Asset symbol is already registered") from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# Activates or deactivates an asset and records the administrator action atomically. This preserves the distinction between allowing new transfers and retaining historical asset records.
def _change_status(symbol: str, active: bool, db: Session, admin: User):
    try:
        asset = set_asset_active(db, symbol, active)
        db.add(AuditLog(actor_user_id=admin.id,
            action="ASSET_ACTIVATED" if active else "ASSET_DEACTIVATED",
            target_type="ASSET", target_id=asset.symbol, details={"is_active": active}))
        db.commit()
        db.refresh(asset)
        return asset
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{symbol}/status", response_model=AssetResponse, dependencies=[Depends(user_rate_limit("asset_admin", 20))])
# Applies the requested active state through the shared status workflow. Reusing one path prevents the generic status route from bypassing audit or transaction handling.
def update_asset_status(payload: AssetStatusUpdate, symbol: str = Path(min_length=1, max_length=20),
                        db: Session = Depends(get_db),
                        admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, payload.is_active, db, admin)


@router.patch("/{symbol}/activate", response_model=AssetResponse, dependencies=[Depends(user_rate_limit("asset_admin", 20))])
# Enables an existing asset through the shared audited status workflow. This makes the asset available for new operations without duplicating lifecycle logic.
def activate_asset(symbol: str = Path(min_length=1, max_length=20), db: Session = Depends(get_db),
                   admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, True, db, admin)


@router.patch("/{symbol}/deactivate", response_model=AssetResponse, dependencies=[Depends(user_rate_limit("asset_admin", 20))])
# Disables an asset through the shared audited status workflow. Historical ledger entries remain readable while new use can be blocked.
def deactivate_asset(symbol: str = Path(min_length=1, max_length=20), db: Session = Depends(get_db),
                     admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, False, db, admin)
