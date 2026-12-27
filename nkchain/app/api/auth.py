"""Authentication endpoints for customer sessions."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import create_access_token, get_current_user, verify_password
from app.database.connection import get_db
from app.models.user import User

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 1800


@router.post("/token", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == payload.username).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        # Use the same response for unknown users and bad passwords to avoid
        # exposing whether a username is registered.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(access_token=create_access_token(user))


class UserProfile(BaseModel):
    id: int
    username: str
    role: str
    is_verified: bool


@router.get("/me", response_model=UserProfile)
def current_profile(user: User = Depends(get_current_user)):
    return UserProfile(
        id=user.id,
        username=user.username,
        role=user.role,
        is_verified=user.is_verified,
    )
