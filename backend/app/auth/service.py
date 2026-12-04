"""Accounts, sessions and login throttling. All state is in the database, so it works with several
server processes and survives restarts.

Roles, each including the ones before it:
  viewer    read everything
  operator  also create incidents and start investigations (these can cost money)
  reviewer  also approve or reject proposals
There is no self sign-up: accounts are created on the server with `python -m app.admin`.
"""
import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from app.auth.passwords import DUMMY_HASH, check_policy, hash_password, verify_password
from app.core.errors import ForbiddenError, TooManyRequestsError, UnauthenticatedError
from app.storage.db import Database

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")


class Role(str, Enum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    REVIEWER = "reviewer"


_RANK = {Role.VIEWER: 0, Role.OPERATOR: 1, Role.REVIEWER: 2}


@dataclass(frozen=True)
class User:
    username: str
    role: Role
    disabled: bool = False

    def can(self, needed: Role) -> bool:
        return not self.disabled and _RANK[self.role] >= _RANK[needed]


@dataclass(frozen=True)
class AuthConfig:
    session_ttl: timedelta = timedelta(hours=12)
    max_failures: int = 5                       # failed logins allowed per window, per username and per address
    failure_window: timedelta = timedelta(minutes=15)
    lockout: timedelta = timedelta(minutes=15)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, db: Database, config: AuthConfig = AuthConfig(), clock: Callable[[], datetime] = _now):
        self._db, self._config, self._clock = db, config, clock

    # ---- accounts (used by the admin CLI) ----

    def create_user(self, username: str, password: str, role: Role) -> User:
        username = username.strip().lower()
        if not USERNAME.match(username):
            raise ValueError("usernames are 3 to 32 characters: lowercase letters, digits, '.', '_' or '-'")
        check_policy(password)
        with self._db.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                raise ValueError(f"user '{username}' already exists")
            conn.execute("INSERT INTO users (username, password_hash, role, disabled, created_at)"
                         " VALUES (?, ?, ?, 0, ?)",
                         (username, hash_password(password), Role(role).value, _iso(self._clock())))
        return User(username, Role(role))

    def get_user(self, username: str) -> User | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT username, role, disabled FROM users WHERE username = ?",
                               (username.strip().lower(),)).fetchone()
        return User(row["username"], Role(row["role"]), bool(row["disabled"])) if row else None

    def list_users(self) -> list[User]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT username, role, disabled FROM users ORDER BY username").fetchall()
        return [User(r["username"], Role(r["role"]), bool(r["disabled"])) for r in rows]

    def set_password(self, username: str, password: str) -> None:
        check_policy(password)
        self._update(username, "password_hash = ?", hash_password(password))
        self.revoke_sessions(username)  # a new password signs everyone out

    def set_role(self, username: str, role: Role) -> None:
        self._update(username, "role = ?", Role(role).value)

    def set_disabled(self, username: str, disabled: bool) -> None:
        self._update(username, "disabled = ?", int(disabled))
        if disabled:
            self.revoke_sessions(username)

    def _update(self, username: str, assignment: str, value) -> None:
        with self._db.connect() as conn:
            # `assignment` is one of three fixed strings from this class, never user input.
            sql = f"UPDATE users SET {assignment} WHERE username = ?"
            cur = conn.execute(sql, (value, username.strip().lower()))
            if cur.rowcount != 1:
                raise ValueError(f"no user named '{username}'")

    # ---- login and sessions ----

    def login(self, username: str, password: str, address: str) -> tuple[str, User, datetime]:
        """Return (token, user, expires_at). Wrong credentials and lockouts give deliberately vague errors."""
        username = username.strip().lower()
        keys = [f"user:{username}", f"ip:{address}"]
        now = self._clock()
        self._refuse_if_locked(keys, now)
        with self._db.connect() as conn:
            row = conn.execute("SELECT username, password_hash, role, disabled FROM users WHERE username = ?",
                               (username,)).fetchone()
        valid = verify_password(password, row["password_hash"] if row else DUMMY_HASH)
        if not row or not valid or row["disabled"]:
            self._record_failure(keys, now)
            raise UnauthenticatedError("the username or password is wrong, or the account is disabled")
        self._clear_failures(keys)
        token = secrets.token_urlsafe(32)
        expires = now + self._config.session_ttl
        with self._db.connect() as conn:
            conn.execute("INSERT INTO sessions (token_hash, username, created_at, expires_at) VALUES (?, ?, ?, ?)",
                         (_token_hash(token), row["username"], _iso(now), _iso(expires)))
        return token, User(row["username"], Role(row["role"])), expires

    def user_for_token(self, token: str) -> User:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT s.expires_at, u.username, u.role, u.disabled FROM sessions s JOIN users u"
                " ON u.username = s.username WHERE s.token_hash = ?", (_token_hash(token),)).fetchone()
        if row is None or _parse(row["expires_at"]) <= self._clock():
            raise UnauthenticatedError("your session has expired or is not valid; sign in again")
        if row["disabled"]:
            raise UnauthenticatedError("this account is disabled")
        return User(row["username"], Role(row["role"]))

    def logout(self, token: str) -> None:
        with self._db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))

    def revoke_sessions(self, username: str) -> int:
        with self._db.connect() as conn:
            return conn.execute("DELETE FROM sessions WHERE username = ?", (username.strip().lower(),)).rowcount

    def purge_expired(self) -> int:
        with self._db.connect() as conn:
            return conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(self._clock()),)).rowcount

    @staticmethod
    def require(user: User, needed: Role) -> User:
        if not user.can(needed):
            raise ForbiddenError(f"this needs the '{needed.value}' role; you are '{user.role.value}'")
        return user

    # ---- throttling ----

    def _refuse_if_locked(self, keys: list[str], now: datetime) -> None:
        with self._db.connect() as conn:
            for key in keys:
                row = conn.execute("SELECT locked_until FROM login_attempts WHERE key = ?", (key,)).fetchone()
                if row and row["locked_until"] and _parse(row["locked_until"]) > now:
                    wait = int((_parse(row["locked_until"]) - now).total_seconds()) + 1
                    raise TooManyRequestsError("too many failed sign-in attempts; try again later", retry_after=wait)

    def _record_failure(self, keys: list[str], now: datetime) -> None:
        cfg = self._config
        with self._db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for key in keys:
                row = conn.execute("SELECT failures, window_start FROM login_attempts WHERE key = ?", (key,)).fetchone()
                if row is None or now - _parse(row["window_start"]) > cfg.failure_window:
                    failures, start = 1, now
                else:
                    failures, start = row["failures"] + 1, _parse(row["window_start"])
                locked = _iso(now + cfg.lockout) if failures >= cfg.max_failures else None
                conn.execute("INSERT INTO login_attempts (key, failures, window_start, locked_until)"
                             " VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET failures = excluded.failures,"
                             " window_start = excluded.window_start, locked_until = excluded.locked_until",
                             (key, failures, _iso(start), locked))

    def _clear_failures(self, keys: list[str]) -> None:
        with self._db.connect() as conn:
            conn.executemany("DELETE FROM login_attempts WHERE key = ?", [(k,) for k in keys])
