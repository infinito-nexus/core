"""Presenton's API server with the platform gate as its sign-in.

Replaces the pinned image's own ``server.py``, which ``start.js`` starts with
``--port`` and ``--reload``. Upstream's answer to every origin goes, because
page and API share one address here.

Env:
    AUTH_USERNAME: name of the one administrator account Presenton knows.
    AUTH_PASSWORD: password of that account.
    PRESENTON_ADMINISTRATOR_GROUP: group path a person must hold to enter the
        administrator account.
    PRESENTON_PROVIDER_SETTINGS: JSON object of the provider settings the
        inventory declares.
    PRESENTON_SSO_PROXY_SECRET: secret only the platform proxy sends.
"""

import argparse
import json
import os
import re
import secrets
from contextlib import asynccontextmanager

import uvicorn
from api.main import app
from api.v1.auth.config import SESSION_COOKIE_NAME, get_legacy_admin_credentials
from api.v1.auth.users import PASSWORD_HELPER, get_jwt_strategy
from fastapi import Request, Response
from fastapi.middleware.cors import CORSMiddleware
from models.sql.provider_settings import ProviderSettings
from models.sql.user import User
from services.database import async_session_maker
from services.provider_settings import (
    PROVIDER_SETTINGS_ID,
    merge_provider_settings,
    migrate_provider_settings_from_file,
)
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from utils.user_config import update_env_with_user_config

ADMINISTRATOR_GROUP = os.environ["PRESENTON_ADMINISTRATOR_GROUP"]
PROVIDER_SETTINGS = json.loads(os.environ["PRESENTON_PROVIDER_SETTINGS"])
PROXY_SECRET = os.environ["PRESENTON_SSO_PROXY_SECRET"].encode()

LOCALE_COOKIE_NAME = "NEXT_LOCALE"
LOCALE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?")


async def gate_account(username, groups):
    """Return the account of a person the gate admitted, or None.

    A first page view asks for the session several times at once, so a second
    insert of the same person is no error.

    Args:
        username: the Keycloak username.
        groups: the group paths the person holds.
    """
    by_username = select(User).where(func.lower(User.username) == username.lower())
    async with async_session_maker() as session:
        account = await session.scalar(by_username)
        if account is None:
            await session.execute(
                insert(User)
                .values(
                    username=username,
                    hashed_password=PASSWORD_HELPER.hash(PASSWORD_HELPER.generate()),
                )
                .on_conflict_do_nothing()
            )
            await session.commit()
            account = await session.scalar(by_username)
    if account.is_superuser and ADMINISTRATOR_GROUP not in groups:
        return None
    return account


async def gate_cookies(username, groups, locale):
    """Return the Cookie header the app gets in place of the browser's.

    Args:
        username: the Keycloak username, empty when the gate named nobody.
        groups: the group paths the person holds.
        locale: the browser's language cookie. A quoted cookie value can hold
            ";" after decoding, so only a plain language tag is passed on.
    """
    cookies = []
    account = await gate_account(username, groups) if username else None
    if account is not None:
        token = await get_jwt_strategy().write_token(account)
        cookies.append(f"{SESSION_COOKIE_NAME}={token}")
    if LOCALE.fullmatch(locale):
        cookies.append(f"{LOCALE_COOKIE_NAME}={locale}")
    return "; ".join(cookies)


@app.get("/infinito/session", status_code=204, include_in_schema=False)
async def session(request: Request, response: Response) -> None:
    """Answer the web server with the Cookie header a request goes on with.

    Without the proxy secret the browser's own cookies stay: the export opens
    the page from inside the container with a session of its own.

    Args:
        request: the web server's question, with the headers of the browser.
        response: the answer that carries the header.
    """
    headers = request.headers
    if secrets.compare_digest(
        headers.get("x-infinito-sso-proxy", "").encode(), PROXY_SECRET
    ):
        cookies = await gate_cookies(
            headers.get("x-forwarded-preferred-username", "").strip(),
            headers.get("x-forwarded-groups", "").split(","),
            request.cookies.get(LOCALE_COOKIE_NAME, ""),
        )
    else:
        cookies = headers.get("cookie", "")
    response.headers["X-Session-Cookie"] = cookies


def administrator_changed():
    """Return whether the declared administrator differs from the stored one."""
    username, password_hash = get_legacy_admin_credentials()
    if username != os.environ["AUTH_USERNAME"] or password_hash is None:
        return True
    verified, _ = PASSWORD_HELPER.verify_and_update(
        os.environ["AUTH_PASSWORD"], password_hash
    )
    return not verified


async def write_provider_settings():
    """Store the declared provider settings.

    Upstream prefers its database row over the environment, so a changed
    inventory value would never arrive. Its own save function asks a hand-entered
    ChatGPT provider first and would stop the start when that one is away.
    """
    async with async_session_maker() as database:
        stored = await database.get(ProviderSettings, PROVIDER_SETTINGS_ID)
        stored.config = merge_provider_settings(stored.config, PROVIDER_SETTINGS)
        await database.commit()
        await migrate_provider_settings_from_file(database)
    update_env_with_user_config()


upstream_lifespan = app.router.lifespan_context


@asynccontextmanager
async def lifespan(application):
    """Wrap upstream's start.

    Upstream's override of the administrator ends every session and deletes
    every API key, so it is asked for only after a change.

    Args:
        application: the FastAPI application.
    """
    if administrator_changed():
        os.environ["AUTH_OVERRIDE_FROM_ENV"] = "true"
    async with upstream_lifespan(application) as state:
        await write_provider_settings()
        yield state


app.router.lifespan_context = lifespan

app.user_middleware = [
    entry for entry in app.user_middleware if entry.cls is not CORSMiddleware
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--reload", choices=["false"], required=True)
    uvicorn.run(app, host="127.0.0.1", port=parser.parse_args().port)
