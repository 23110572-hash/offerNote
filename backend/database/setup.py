"""Create the database tables and the first administrator.

Run from the backend folder:
    python -m database.setup --email admin@example.com --name "Admin Name"

The password is typed at the prompt and never stored in shell history.
Tables are also created automatically when the API starts, so this is only
needed once, to add the first administrator.
"""

import argparse
import getpass
import os
import sys

from fastapi import HTTPException
from sqlalchemy import func, select

from database.connection import Base, SessionLocal, engine
from database.models import Confidentiality, Role, User


def create_tables() -> None:
    Base.metadata.create_all(engine)


def create_admin(email: str, name: str, password: str) -> int:
    from app.security import hash_password, validate_password_strength

    try:
        validate_password_strength(password)
    except HTTPException as exc:
        print(exc.detail, file=sys.stderr)
        return 1
    with SessionLocal() as db:
        if db.scalar(select(User).where(func.lower(User.email) == email.lower())):
            print("A user with this email already exists")
            return 0
        db.add(User(email=email.lower(), full_name=name, password_hash=hash_password(password),
                    role=Role.admin, clearance=Confidentiality.confidential))
        db.commit()
    print(f"Created administrator {email.lower()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m database.setup")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--password-env", help="read the password from this environment variable")
    args = parser.parse_args()

    create_tables()
    print("Tables are ready")
    if args.password_env:
        password = os.environ.get(args.password_env, "")
    else:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match", file=sys.stderr)
            return 1
    return create_admin(args.email, args.name, password)


if __name__ == "__main__":
    raise SystemExit(main())
