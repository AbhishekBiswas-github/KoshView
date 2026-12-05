"""HTTP Basic login for the API, using the same account as the web page."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.services import auth

_basic = HTTPBasic()


def require_login(credentials: Annotated[HTTPBasicCredentials, Depends(_basic)]) -> None:
    if not auth.authenticate(credentials.username, credentials.password):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Wrong username or password.",
            headers={"WWW-Authenticate": "Basic"},
        )
