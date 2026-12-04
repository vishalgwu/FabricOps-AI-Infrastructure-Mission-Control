"""Manage FabricOps accounts on the server. There is no self sign-up.

    python -m app.admin create-user alice --role reviewer      (asks for the password twice)
    python -m app.admin list-users
    python -m app.admin set-role alice operator
    python -m app.admin set-password alice
    python -m app.admin disable-user alice                     (also signs them out everywhere)
    python -m app.admin enable-user alice

Roles: viewer (read only), operator (also create incidents and start investigations, which can cost money),
reviewer (also approve or reject proposals). Passwords are at least 12 characters and are stored as scrypt
hashes. Add --password-stdin to read the password from standard input instead of prompting.

For a hosted deployment, run it on your own computer with the deployment's Postgres URL set, for example
DATABASE_URL=postgresql://... python -m app.admin create-user alice --role reviewer
"""
import argparse
import getpass
import sys
from urllib.parse import urlsplit

from app.auth.passwords import PasswordPolicyError
from app.auth.service import AuthService, Role
from app.core.config import get_settings
from app.storage.db import Database


def describe(db: Database) -> str:
    """Where accounts are being written, without the password in a Postgres URL."""
    if db.dialect == "postgres":
        parts = urlsplit(db.path)
        return f"Postgres at {parts.hostname}{parts.path}"
    return f"SQLite file {db.path}"


def _password(args) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("New password (12+ characters): ")
    if first != getpass.getpass("Repeat it: "):
        raise SystemExit("The two passwords did not match. Nothing was changed.")
    return first


def main(argv: list[str] | None = None, db: Database | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.admin", description="Manage FabricOps accounts.")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create-user")
    c.add_argument("username")
    c.add_argument("--role", choices=[r.value for r in Role], default=Role.VIEWER.value)
    c.add_argument("--password-stdin", action="store_true")
    sub.add_parser("list-users")
    r = sub.add_parser("set-role")
    r.add_argument("username")
    r.add_argument("role", choices=[x.value for x in Role])
    p = sub.add_parser("set-password")
    p.add_argument("username")
    p.add_argument("--password-stdin", action="store_true")
    for name in ("disable-user", "enable-user"):
        sub.add_parser(name).add_argument("username")
    args = parser.parse_args(argv)

    db = db or Database(get_settings().database_target())
    print(f"Database: {describe(db)}", file=sys.stderr)  # so it is clear which deployment is being changed
    auth = AuthService(db)
    try:
        if args.command == "create-user":
            user = auth.create_user(args.username, _password(args), Role(args.role))
            print(f"Created '{user.username}' with role {user.role.value}.")
        elif args.command == "list-users":
            users = auth.list_users()
            if not users:
                print("No users yet. Create one with: python -m app.admin create-user <name> --role reviewer")
            for u in users:
                print(f"{u.username:32} {u.role.value:9} {'disabled' if u.disabled else 'active'}")
        elif args.command == "set-role":
            auth.set_role(args.username, Role(args.role))
            print(f"'{args.username}' is now {args.role}.")
        elif args.command == "set-password":
            auth.set_password(args.username, _password(args))
            print(f"Password changed for '{args.username}'; their sessions were signed out.")
        elif args.command == "disable-user":
            auth.set_disabled(args.username, True)
            print(f"'{args.username}' is disabled and signed out.")
        elif args.command == "enable-user":
            auth.set_disabled(args.username, False)
            print(f"'{args.username}' is enabled.")
    except (ValueError, PasswordPolicyError) as exc:
        print(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
