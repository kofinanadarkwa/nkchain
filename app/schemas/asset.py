# NKCHAIN FILE SUMMARY
# Purpose: Asset Registry request and response contracts.
# Why this file matters: boundary validation rejects invalid symbols, names and precision before registry mutations.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Request and response contracts for the Asset Registry."""

from pydantic import BaseModel, ConfigDict, Field
from app.schemas.base import StrictRequestModel


# Validates new asset metadata, including symbol/name lengths and supported decimal precision. Rejecting invalid registry input at the boundary prevents inconsistent asset definitions.
class AssetCreate(StrictRequestModel):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    decimal_places: int = Field(ge=0, le=18)


# Defines the boolean activation-state request used by administrator asset lifecycle routes.
class AssetStatusUpdate(StrictRequestModel):
    is_active: bool


# Defines the asset metadata exposed to clients, including whether it is active. This lets clients discover supported assets without accessing persistence internals.
class AssetResponse(BaseModel):
    id: int
    symbol: str
    name: str
    decimal_places: int
    is_active: bool

    model_config = ConfigDict(from_attributes=True)
