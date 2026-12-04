"""Sign in programmatically against an app instance: used by the evaluation runner, the live smoke test
and the test suite, which all drive the real HTTP API and therefore need a real account and token."""
import secrets

from fastapi.testclient import TestClient

from app.auth.service import AuthService, Role

DEFAULT_NAMES = {Role.REVIEWER: "demo-reviewer", Role.OPERATOR: "demo-operator", Role.VIEWER: "demo-viewer"}


def signed_in_client(app, role: Role | str = Role.REVIEWER, username: str | None = None,
                     **client_kwargs) -> TestClient:
    """A TestClient for `app` that is signed in as a user with `role` (created if needed, random password)."""
    role = Role(role)
    username = username or DEFAULT_NAMES[role]
    auth = AuthService(app.state.db)
    password = secrets.token_urlsafe(18)
    if auth.get_user(username) is None:
        auth.create_user(username, password, role)
    else:
        auth.set_password(username, password)
    client = TestClient(app, **client_kwargs)
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    r.raise_for_status()
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return client
