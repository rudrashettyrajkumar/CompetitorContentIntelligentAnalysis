"""Single-administrator sign-in.

Visitors may read demo runs. Everything else needs the ``ADMIN_TOKEN``, presented either as
``Authorization: Bearer <token>`` (cron jobs, scripts) or as the session cookie the dashboard
gets from ``POST /api/auth/login``.

The cookie holds an expiry time signed with a key derived from the token, so there is no
session storage and changing ``ADMIN_TOKEN`` signs everybody out. Without an ``ADMIN_TOKEN``
nobody can sign in.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.config.settings import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import Run
from app.db.repos import DEMO_TRIGGER

log = get_logger(__name__)

COOKIE_NAME = "ccia_session"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

router = APIRouter(prefix="/api/auth", tags=["auth"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _sign(token: str, expires: str) -> str:
    return hmac.new(token.encode(), f"session:{expires}".encode(), hashlib.sha256).hexdigest()


def issue_session(token: str, *, hours: int) -> str:
    expires = str(int(time.time()) + hours * 3600)
    return f"{expires}.{_sign(token, expires)}"


def session_is_valid(token: str, cookie: str) -> bool:
    expires, _, signature = cookie.partition(".")
    if not _same(signature, _sign(token, expires)):
        return False
    return int(expires) > time.time()  # signed by us, so it is a number


def is_admin(request: Request, settings: SettingsDep) -> bool:
    if settings.admin_token is None:
        return False
    token = settings.admin_token.get_secret_value()
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and _same(credential.strip(), token):
        return True
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie or not session_is_valid(token, cookie):
        return False
    # The cookie is SameSite=Strict; this also stops writes from a sibling subdomain.
    site = request.headers.get("sec-fetch-site", "same-origin")
    return request.method in _SAFE_METHODS or site in ("same-origin", "none")


IsAdmin = Annotated[bool, Depends(is_admin)]


def require_admin(admin: IsAdmin) -> None:
    if not admin:
        raise HTTPException(
            status_code=401, detail="Sign in to do this", headers={"WWW-Authenticate": "Bearer"}
        )


def can_view_run(run: Run, admin: bool) -> bool:
    return admin or run.trigger == DEMO_TRIGGER


class LoginRequest(BaseModel):
    token: str = Field(min_length=1, max_length=500)


class AuthState(BaseModel):
    signed_in: bool
    sign_in_available: bool


@router.get("/me")
def me(admin: IsAdmin, settings: SettingsDep) -> AuthState:
    return AuthState(signed_in=admin, sign_in_available=settings.admin_token is not None)


@router.post("/login")
def login(body: LoginRequest, response: Response, settings: SettingsDep) -> AuthState:
    if settings.admin_token is None:
        raise HTTPException(status_code=503, detail="Sign-in is not set up on this server")
    token = settings.admin_token.get_secret_value()
    if not _same(body.token.strip(), token):
        log.warning("login_failed")
        raise HTTPException(status_code=401, detail="That token is not right")
    response.set_cookie(
        COOKIE_NAME,
        issue_session(token, hours=settings.session_hours),
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    log.info("login_succeeded")
    return AuthState(signed_in=True, sign_in_available=True)


@router.post("/logout")
def logout(response: Response, settings: SettingsDep) -> AuthState:
    response.delete_cookie(
        COOKIE_NAME, httponly=True, secure=settings.cookie_secure, samesite="strict"
    )
    return AuthState(signed_in=False, sign_in_available=settings.admin_token is not None)
