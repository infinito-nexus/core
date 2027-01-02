from __future__ import annotations

import base64
import binascii
import re
from typing import TYPE_CHECKING, Any

from utils.packages.calls import EXTERNAL_FETCH, ModuleCall, write_call

if TYPE_CHECKING:
    from collections.abc import Mapping

SIGNING_KEY = "signing_key"
"""Marker module of the key step. What is written depends on the downloaded file,
so the action plugin swaps it for a read, a fetch, the check and a write."""

FINGERPRINT = "fingerprint"

SOURCE_KEYS: frozenset[str] = frozenset(
    {"name", "description", "baseurl", "gpgkey", FINGERPRINT}
)
APT_KEYS: frozenset[str] = frozenset({"suite", "components"})

FAMILY_KEYS: dict[str, frozenset[str]] = {
    "Debian": SOURCE_KEYS | APT_KEYS,
    "RedHat": SOURCE_KEYS,
}
"""Exactly the keys a source definition carries, per ``os_family``."""

APT_KEY_DIR = "/etc/apt/keyrings"
APT_SOURCE_DIR = "/etc/apt/sources.list.d"
YUM_SOURCE_DIR = "/etc/yum.repos.d"
RPM_KEY_DIR = "/etc/pki/rpm-gpg"

NO_CONNECTION = -1
TOO_MANY_REQUESTS = 429
SERVER_ERROR = 500

_URL = re.compile(r"https://[^\s,]+")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")

VALUE_FORMS: dict[str, tuple[re.Pattern[str], str]] = {
    "name": (
        re.compile(r"[a-z0-9][a-z0-9._-]*"),
        "a lower-case file name without a path",
    ),
    "description": (re.compile(r"\S(?:[^\r\n]*\S)?"), "one line of text"),
    "baseurl": (_URL, "one https URL"),
    "gpgkey": (_URL, "one https URL"),
    FINGERPRINT: (
        re.compile(r"[0-9A-F]{40}"),
        "the 40 upper-case hex digits of the primary key's fingerprint",
    ),
    "suite": (_WORD, "one suite name"),
}


def source_fault(family: str, repo: Mapping[str, Any]) -> str | None:
    """
    Args:
        family: the ``os_family`` the source is declared for.
        repo: the ``repo`` mapping of a package entry.

    Returns:
        why the source cannot be registered with its key, None when it can or
        when *repo* defines no source of its own.
    """
    if "baseurl" not in repo:
        return (
            f"{FINGERPRINT} needs a baseurl, nothing else checks it."
            if FINGERPRINT in repo
            else None
        )
    keys = FAMILY_KEYS.get(family)
    if keys is None:
        return (
            f"baseurl cannot be registered on {family}, only on "
            f"{', '.join(FAMILY_KEYS)}."
        )
    if set(repo) != keys:
        return (
            f"a source on {family} carries exactly {sorted(keys)}; missing "
            f"{sorted(keys - set(repo))}, unknown {sorted(set(repo) - keys)}."
        )
    for key, (form, meaning) in VALUE_FORMS.items():
        if key in repo and not (
            isinstance(repo[key], str) and form.fullmatch(repo[key])
        ):
            return f"{key} must be {meaning}, got {repo[key]!r}."
    if "components" in repo and not _is_word_list(repo["components"]):
        return (
            f"components must be a list of component names, got {repo['components']!r}."
        )
    return None


def _is_word_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(word, str) and _WORD.fullmatch(word) for word in value)
    )


def signed_source_calls(repo: Mapping[str, Any]) -> list[ModuleCall]:
    """
    Args:
        repo: a source definition :func:`source_fault` finds nothing wrong with.
            The apt keys tell an apt source from a yum one.

    Returns:
        the key step, then the source that trusts the key it wrote.
    """
    key_dir = APT_KEY_DIR if "suite" in repo else RPM_KEY_DIR
    key_file = f"{key_dir}/{repo['name']}.asc"
    key = ModuleCall(
        SIGNING_KEY,
        {
            "url": repo["gpgkey"],
            FINGERPRINT: repo[FINGERPRINT],
            "dest": key_file,
        },
    )
    if "suite" in repo:
        return [key, _apt_source(repo, key_file)]
    return [
        key,
        ModuleCall(
            "ansible.builtin.yum_repository",
            {
                "name": repo["name"],
                "description": repo["description"],
                "baseurl": repo["baseurl"],
                "gpgkey": f"file://{key_file}",
                "gpgcheck": True,
            },
        ),
    ]


def _apt_source(repo: Mapping[str, Any], key_file: str) -> ModuleCall:
    fields = {
        "X-Repolib-Name": repo["description"],
        "Types": "deb",
        "URIs": repo["baseurl"],
        "Suites": repo["suite"],
        "Components": " ".join(repo["components"]),
        "Signed-By": key_file,
    }
    return write_call(
        f"{APT_SOURCE_DIR}/{repo['name']}.sources",
        "".join(f"{field}: {value}\n" for field, value in fields.items()),
    )


def fetch_call(url: str) -> ModuleCall:
    return ModuleCall(
        "ansible.builtin.uri",
        {"url": url, "return_content": True},
        retry=EXTERNAL_FETCH,
    )


def unanswered(result: Mapping[str, Any]) -> bool:
    """
    Args:
        result: the result of :func:`fetch_call`.

    Returns:
        whether the vendor said nothing about the key: check mode asked
        nobody, no connection came about, or the server is overloaded or
        broken. Any other refusal is an answer.
    """
    if result.get("skipped"):
        return True
    status = result.get("status")
    return bool(result.get("failed")) and (
        status in (NO_CONNECTION, TOO_MANY_REQUESTS)
        or (isinstance(status, int) and status >= SERVER_ERROR)
    )


def stored_text(result: Mapping[str, Any]) -> str | None:
    """
    Args:
        result: the ``ansible.builtin.slurp`` result of the key file on the host.

    Returns:
        the file's text, None when there is no file or it is no ASCII text.
    """
    if result.get("failed") or not result.get("content"):
        return None
    try:
        return base64.b64decode(result["content"], validate=True).decode("ascii")
    except (binascii.Error, UnicodeDecodeError):
        return None
