"""Request and response contracts for the Asset Registry."""

from pydantic import BaseModel, ConfigDict, Field


class AssetCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    decimal_places: int = Field(ge=0, le=18)


class AssetStatusUpdate(BaseModel):
    is_active: bool


class AssetResponse(BaseModel):
    id: int
    symbol: str
    name: str
    decimal_places: int
    is_active: bool

    model_config = ConfigDict(from_attributes=True)
