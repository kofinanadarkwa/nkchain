"""Strict base model for externally supplied API request bodies."""
from pydantic import BaseModel, ConfigDict


class StrictRequestModel(BaseModel):
    """Reject undeclared fields instead of silently ignoring client mistakes or tampering."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
