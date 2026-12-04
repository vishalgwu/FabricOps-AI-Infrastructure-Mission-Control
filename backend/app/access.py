"""Open access for a public demo: there are no accounts, passwords or tokens.

A visitor picks a name on the home page, "owner" or "reviewer", and the browser sends it in the
`X-FabricOps-Visitor` header. Both names can do everything. The name is not proof of anything: it only says who
a decision or an incident is attributed to. Anyone can read; changing anything (creating an incident, starting
an investigation, approving or rejecting) needs one of the two names, so every change is attributed.

Usage limits count per visitor by network address. The address is never stored: only a keyed hash of it, so the
limits can tell visitors apart without keeping anyone's IP.
"""
import hashlib
import hmac
from dataclasses import dataclass

from fastapi import Depends, Request

from app.core.errors import ForbiddenError

VISITOR_HEADER = "X-FabricOps-Visitor"
VISITOR_NAMES = ("owner", "reviewer")


@dataclass(frozen=True)
class Visitor:
    name: str | None  # "owner" | "reviewer", or None when no name was chosen
    key: str          # "visitor-<hash of the network address>", used for the usage limits

    @property
    def label(self) -> str:
        """How a change is attributed in the records, e.g. "reviewer (visitor-1a2b3c4d5e)"."""
        return f"{self.name} ({self.key})" if self.name else self.key


def client_address(request: Request) -> str:
    """The client's address. Behind a trusted proxy, the header it sets (configured, never trusted otherwise)."""
    header = getattr(request.app.state, "client_ip_header", None)
    if header:
        value = request.headers.get(header, "").split(",")[0].strip()
        if value:
            return value[:100]
    return request.client.host if request.client else "unknown"


def visitor_key(address: str, salt: str) -> str:
    digest = hmac.new(salt.encode(), address.encode(), hashlib.sha256).hexdigest()
    return f"visitor-{digest[:10]}"


def current_visitor(request: Request) -> Visitor:
    raw = request.headers.get(VISITOR_HEADER, "").strip().lower()
    name = raw if raw in VISITOR_NAMES else None
    return Visitor(name=name, key=visitor_key(client_address(request), request.app.state.visitor_salt))


def named_visitor(visitor: Visitor = Depends(current_visitor)) -> Visitor:
    """For changes: the visitor must have chosen a name, so the change can be attributed."""
    if visitor.name is None:
        raise ForbiddenError(f"choose 'owner' or 'reviewer' on the home page first (send {VISITOR_HEADER})")
    return visitor


def visitor_client(app, name: str | None = "reviewer", **client_kwargs):
    """A TestClient that acts as the named visitor. Used by the tests and the evaluation runner."""
    from fastapi.testclient import TestClient  # test-only dependency (httpx); not needed to serve

    client = TestClient(app, **client_kwargs)
    if name:
        client.headers[VISITOR_HEADER] = name
    return client
