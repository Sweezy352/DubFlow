import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import User


def _set_admin(email: str, enabled: bool) -> int:
    normalized_email = email.strip().lower()
    with Session(get_engine()) as session:
        user = session.scalar(
            select(User).where(User.email == normalized_email).with_for_update()
        )
        if user is None:
            print("User not found.", file=sys.stderr)
            return 2
        user.is_admin = enabled
        session.commit()
    print("Administrator access granted." if enabled else "Administrator access revoked.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DubFlow local administration CLI.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    set_admin_parser = subparsers.add_parser(
        "set-admin", help="Grant or revoke administrator access for a user email."
    )
    set_admin_parser.add_argument("email")
    mode = set_admin_parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--grant", action="store_true")
    mode.add_argument("--revoke", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "set-admin":
        return _set_admin(args.email, bool(args.grant))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
