"""Local login for the single user of this app.

Only a salted scrypt hash of the password is stored. If the password is forgotten,
remove the account and create a new one (ledger data is kept):

    uv run python -m app.services.auth reset
"""

import hashlib
import hmac
import secrets
import sys

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import LoginSession, User
from app.db.session import get_engine

MIN_PASSWORD_LENGTH = 8
MAX_USERNAME_LENGTH = 64

_ACCOUNT_ID = 1  # a fixed primary key allows only one account
_N, _R, _P = 2**17, 8, 1
_MAX_MEMORY = 256 * 1024 * 1024


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAX_MEMORY)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, bytes.fromhex(digest))


def _normalise(username: str) -> str:
    return username.strip().casefold()


def has_account() -> bool:
    with Session(get_engine()) as session:
        return session.scalar(select(User.id)) is not None


def create_account(username: str, password: str) -> None:
    """Create the one account. Raises ValueError with a message fit to show the user."""
    name = _normalise(username)
    if not name:
        raise ValueError("Enter a username.")
    if len(name) > MAX_USERNAME_LENGTH:
        raise ValueError(f"The username can be at most {MAX_USERNAME_LENGTH} characters.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")

    with Session(get_engine()) as session:
        session.add(User(id=_ACCOUNT_ID, username=name, password_hash=hash_password(password)))
        try:
            session.commit()
        except IntegrityError as error:
            raise ValueError("An account already exists. Reload the page to log in.") from error


def authenticate(username: str, password: str) -> bool:
    with Session(get_engine()) as session:
        user = session.get(User, _ACCOUNT_ID)
    if user is None:
        return False
    # Check the password even for a wrong username, so both take the same time.
    password_matches = verify_password(password, user.password_hash)
    return password_matches and _normalise(username) == user.username


def _token_hash(token: str) -> str:
    # The token is long and random, so a fast unsalted hash is enough.
    return hashlib.sha256(token.encode()).hexdigest()


def start_session() -> str:
    """Return a new token that keeps one browser logged in until it is ended."""
    token = secrets.token_urlsafe(32)
    with Session(get_engine()) as session:
        session.add(LoginSession(token_hash=_token_hash(token)))
        session.commit()
    return token


def is_session_active(token: str) -> bool:
    with Session(get_engine()) as session:
        return session.get(LoginSession, _token_hash(token)) is not None


def end_session(token: str) -> None:
    with Session(get_engine()) as session:
        session.execute(delete(LoginSession).where(LoginSession.token_hash == _token_hash(token)))
        session.commit()


def delete_account() -> None:
    """Remove the account and log out every browser."""
    with Session(get_engine()) as session:
        session.execute(delete(LoginSession))
        session.execute(delete(User))
        session.commit()


if __name__ == "__main__":
    if sys.argv[1:] != ["reset"]:
        sys.exit("Usage: python -m app.services.auth reset")
    delete_account()
    print("Account removed. Open the app to create a new one.")
