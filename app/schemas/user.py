# NKCHAIN FILE SUMMARY
# Purpose: User registration and response contracts.
# Why this file matters: recovery credentials are accepted at registration but never serialized back to clients.
"""Public user request and response contracts."""
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.schemas.base import StrictRequestModel

class UserCreate(StrictRequestModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)
    reset_phrase: str = Field(min_length=10, max_length=256)
    reset_phrase_confirmation: str = Field(min_length=10, max_length=256)
    @model_validator(mode="after")
    def phrases_match(self):
        if self.reset_phrase != self.reset_phrase_confirmation:
            raise ValueError("Recovery phrases do not match")
        return self

class UserResponse(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)
