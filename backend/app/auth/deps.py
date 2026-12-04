"""FastAPI dependencies for authentication and roles. The browser hides buttons it cannot use, but the
real check is here, on every request."""
from fastapi import Depends, Request

from app.auth.service import AuthService, Role, User
from app.core.errors import UnauthenticatedError


def get_auth_service(request: Request) -> AuthService:
    app = request.app
    return AuthService(app.state.db, app.state.auth_config, clock=app.state.clock)


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise UnauthenticatedError("sign in first (send Authorization: Bearer <token>)")
    return token.strip()


def current_user(token: str = Depends(bearer_token), auth: AuthService = Depends(get_auth_service)) -> User:
    return auth.user_for_token(token)


def require_operator(user: User = Depends(current_user)) -> User:
    return AuthService.require(user, Role.OPERATOR)


def require_reviewer(user: User = Depends(current_user)) -> User:
    return AuthService.require(user, Role.REVIEWER)
