from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.auth.deps import bearer_token, current_user, get_auth_service
from app.auth.service import AuthService, User

router = APIRouter(prefix="/api/auth")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class Me(BaseModel):
    username: str
    role: str


class LoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: Me


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, auth: AuthService = Depends(get_auth_service)):
    """Exchange a username and password for a bearer token. Repeated failures lock the username and the
    client address for a while (HTTP 429)."""
    address = request.client.host if request.client else "unknown"
    token, user, expires = auth.login(body.username, body.password, address)
    return LoginResponse(token=token, expires_at=expires, user=Me(username=user.username, role=user.role.value))


@router.get("/me", response_model=Me)
def me(user: User = Depends(current_user)):
    return Me(username=user.username, role=user.role.value)


@router.post("/logout", status_code=204)
def logout(token: str = Depends(bearer_token), auth: AuthService = Depends(get_auth_service)):
    auth.logout(token)
