from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from cli.contributing.update.apps.api import Setup, get
from cli.contributing.update.apps.spec import CLIENT_ID_PATTERN

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.apps.api import Ask, Gh, Say


def read_private_key(path: Path) -> bytes:
    """
    Args:
        path: the file the App's settings page downloaded.

    Returns:
        the file's bytes, never printed.

    Raises:
        SystemExit: the file is missing or holds no unencrypted RSA private key.
    """
    if not path.is_file():
        raise SystemExit(f"no file at {path}")
    data = path.read_bytes()  # nocheck: cache-read
    try:
        key = load_pem_private_key(data, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise SystemExit(f"{path} holds no unencrypted PEM private key") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise SystemExit(f"{path} holds no RSA private key")
    return data


def ask_client_id(ask: Ask, say: Say, app: str) -> str:
    say(
        f"   In the left menu of {app} open 'General'; under 'About' copy the 'Client ID'."
    )
    value = ask("   Client ID (starts with Iv): ").strip()
    if not CLIENT_ID_PATTERN.fullmatch(value):
        raise SystemExit(f"{value!r} is no GitHub App Client ID; it starts with Iv")
    return value


def confirm(ask: Ask, question: str) -> None:
    if ask(f"{question} [y/N] ").strip().lower() != "y":
        raise SystemExit("stopped; run again once that step is done")


def wait(ask: Ask, what: str) -> None:
    ask(f"   {what} Press Enter when done.")


def newest_pem(downloads: Path, since: float) -> Path | None:
    """
    Args:
        downloads: the directory the browser saves into.
        since: epoch seconds; older files are ignored.

    Returns:
        the most recently modified ``*.pem`` saved at or after *since*, or
        ``None`` when there is none.
    """
    fresh = [p for p in downloads.glob("*.pem") if p.stat().st_mtime >= since]
    return max(fresh, key=lambda p: p.stat().st_mtime) if fresh else None


def ask_pem(ask: Ask, say: Say, downloads: Path | None, since: float) -> Path:
    found = newest_pem(downloads, since) if downloads is not None else None
    if found is None:
        return Path(ask("   Path of the downloaded .pem: ").strip()).expanduser()
    say(f"   Found the new key {found}")
    typed = ask("   Press Enter to use it, or type another path: ").strip()
    return Path(typed).expanduser() if typed else found


def generate_key(ask: Ask, say: Say, page: str) -> float:
    since = time.time()
    say(f"   Open {page}")
    say(
        "   In the left menu open 'Credentials', tab 'Key pairs', press 'Generate a private key'."
    )
    wait(ask, "The browser downloads a .pem file.")
    return since


def new_credentials(setup: Setup, slug: str) -> tuple[bytes, str]:
    """
    Args:
        setup: the run's state; the chosen ``.pem`` joins ``setup.pems``.
        slug: the App to generate a key for.

    Returns:
        the validated private key and the App's Client ID.
    """
    since = generate_key(setup.ask, setup.say, app_page(setup.org, slug))
    pem = ask_pem(setup.ask, setup.say, setup.downloads, since)
    key = read_private_key(pem)
    setup.pems.append(pem)
    return key, ask_client_id(setup.ask, setup.say, slug)


def set_secret(
    gh: Gh, repo: str, name: str, value: bytes, environment: str | None
) -> None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and stdin.
        repo: ``owner/name``.
        name: the secret's name.
        value: the secret's bytes.
        environment: the environment holding it, ``None`` for a repository secret.
    """
    scope = ["--env", environment] if environment is not None else []
    gh(["secret", "set", name, "--repo", repo, *scope], value)


def app_page(org: str, slug: str) -> str:
    return f"https://github.com/organizations/{org}/settings/apps/{slug}"


def new_app_url(org: str, repo: str, name: str, permissions: Sequence[str]) -> str:
    query = urlencode(
        {
            "name": name,
            "url": f"https://github.com/{repo}",
            "public": "false",
            "webhook_active": "false",
            **dict.fromkeys(permissions, "write"),
        }
    )
    return f"https://github.com/organizations/{org}/settings/apps/new?{query}"


def app_id(setup: Setup, slug: str) -> int | None:
    body = get(setup, f"apps/{slug}")
    return body["id"] if body else None
