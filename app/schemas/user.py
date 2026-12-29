# NKCHAIN FILE SUMMARY
# Purpose: User registration and response contracts.
# Why this file matters: validates public identity input and restricts serialization to fields safe for clients.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Public user request and response contracts; credential hashes are never exposed."""
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

# Validates public user registration input, restricting usernames to a predictable character set and requiring a sufficiently long password before service logic runs.
class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)

# Defines the user fields safe to serialize to clients. It deliberately excludes password hashes and other authentication internals.
class UserResponse(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)
