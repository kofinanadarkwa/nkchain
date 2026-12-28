# NKCHAIN FILE SUMMARY
# Purpose: Asset discovery and administrator registry endpoints.
# Why this file matters: public reads are separated from privileged mutations, and mutations commit with their audit events.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Public asset discovery and verified-administrator registry mutations."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import require_verified_admin
from app.database.connection import get_db
from app.models.user import User
from app.models.audit import AuditLog
from app.schemas.asset import AssetCreate, AssetResponse, AssetStatusUpdate
from app.services.asset_service import list_assets, register_asset, set_asset_active, get_asset_by_symbol

router = APIRouter(prefix="/assets", tags=["Assets"])


@router.get("/", response_model=list[AssetResponse])
def get_assets(db: Session = Depends(get_db)):
    return list_assets(db)


@router.get("/{symbol}", response_model=AssetResponse)
def get_asset(symbol: str, db: Session = Depends(get_db)):
    try:
        return get_asset_by_symbol(db, symbol)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/", response_model=AssetResponse, status_code=status.HTTP_201_CREATED)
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


@router.patch("/{symbol}/status", response_model=AssetResponse)
def update_asset_status(symbol: str, payload: AssetStatusUpdate,
                        db: Session = Depends(get_db),
                        admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, payload.is_active, db, admin)


@router.patch("/{symbol}/activate", response_model=AssetResponse)
def activate_asset(symbol: str, db: Session = Depends(get_db),
                   admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, True, db, admin)


@router.patch("/{symbol}/deactivate", response_model=AssetResponse)
def deactivate_asset(symbol: str, db: Session = Depends(get_db),
                     admin: User = Depends(require_verified_admin)):
    return _change_status(symbol, False, db, admin)
