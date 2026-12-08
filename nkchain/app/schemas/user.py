from datetime import datetime

from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    """
    Validates incoming user creation requests.

    Username length is restricted to match the database column.
    """

    username: str = Field(max_length=50)


class UserResponse(BaseModel):
    """
    Defines the user information returned to the client.

    from_attributes allows Pydantic to construct this response
    directly from a SQLAlchemy User model instance.
    """

    id: int
    username: str
    created_at: datetime

    model_config = {
        "from_attributes": True
    }
