"""Verified-administrator endpoints for managing registered assets."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import require_verified_admin
from app.database.connection import get_db
from app.models.user import User
from app.schemas.asset import AssetCreate, AssetResponse, AssetStatusUpdate
from app.services.asset_service import list_assets, register_asset, set_asset_active

router = APIRouter(prefix="/assets", tags=["Assets"])


@router.get("/", response_model=list[AssetResponse])
def get_assets(db: Session = Depends(get_db)):
    # Asset metadata is public; only mutations alter what new postings accept.
    return list_assets(db)


@router.post("/", response_model=AssetResponse, status_code=status.HTTP_201_CREATED)
def create_asset(
    payload: AssetCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_verified_admin),
):
    try:
        asset = register_asset(db, payload.symbol, payload.name, payload.decimal_places)
        db.commit()
        db.refresh(asset)
        return asset
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Asset symbol is already registered") from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{symbol}/status", response_model=AssetResponse)
def update_asset_status(
    symbol: str,
    payload: AssetStatusUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_verified_admin),
):
    try:
        asset = set_asset_active(db, symbol, payload.is_active)
        db.commit()
        db.refresh(asset)
        return asset
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
