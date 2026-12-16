from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
import warnings
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlencode

Ask = Callable[[str], str]
Runner = Callable[[list[str], str | None, str | None], subprocess.CompletedProcess]

NAME = "CI_SYNC_MAIN_TOKEN"
PERMISSIONS = {"contents": "write", "workflows": "write"}
TOKENS_PAGE = "https://github.com/settings/personal-access-tokens"

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")


class SetupError(Exception):
    pass


def run_gh(
    args: list[str], stdin: str | None, token: str | None
) -> subprocess.CompletedProcess:
    """
    Args:
        args: the arguments after ``gh``.
        stdin: text passed on standard input, ``None`` for none.
        token: a token ``gh`` authenticates with instead of its login, ``None``
            for the login.

    Returns:
        The completed ``gh`` process with captured output, run against
        github.com whatever host ``GH_HOST`` names.
    """
    env = {**os.environ, "GH_HOST": "github.com"}
    if token is not None:
        env["GH_TOKEN"] = token
    return subprocess.run(
        ["gh", *args],
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def ask_hidden(prompt: str) -> str:
    """
    Args:
        prompt: the prompt the terminal shows.

    Returns:
        The answer, typed without echo.

    Raises:
        SetupError: no terminal hides the answer, so nothing was read.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except getpass.GetPassWarning:
            raise SetupError(
                "no terminal hides the token, nothing read; start again in a "
                f"terminal (ssh -t) and delete the unused token at {TOKENS_PAGE}"
            ) from None


def token_url(repo: str, created: datetime) -> str:
    """
    Args:
        repo: the ``owner/repo`` whose ``main`` the token pushes.
        created: when the token is created, in UTC; its second is part of the name.

    Returns:
        The GitHub page creating a fine-grained token for the repository's owner
        with Contents and Workflows write.
    """
    owner = repo.partition("/")[0]
    query = {
        "name": f"{NAME} {created:%Y%m%dT%H%M%SZ}",
        "description": f"Pushes the synced main into {repo} for the Sync main job.",
        "target_name": owner,
        **PERMISSIONS,
    }
    return f"{TOKENS_PAGE}/new?{urlencode(query)}"


def wanted(repo: str, ask: Ask, gh: Runner) -> bool:
    """
    Args:
        repo: the ``owner/repo`` to look in.
        ask: prompts the operator and returns the answer.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        Whether a token is to be stored: the secret is missing, or the operator
        replaces the stored one.

    Raises:
        SetupError: ``gh`` cannot list the repository secrets.
    """
    listed = gh(
        ["secret", "list", "--repo", repo, "--json", "name", "--jq", ".[].name"],
        None,
        None,
    )
    if listed.returncode != 0:
        raise SetupError(f"gh cannot list the secrets of {repo}")
    if NAME not in listed.stdout.split():
        return True
    answer = ask(f"{repo} already holds {NAME}. Replace it? [y/N]: ")
    return answer.strip().lower() == "y"


def prove(repo: str, token: str, gh: Runner) -> None:
    """
    Args:
        repo: the ``owner/repo`` the token must reach.
        token: the pasted token.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: the token is no fine-grained token or cannot see the repository.
    """
    if not token.startswith("github_pat_"):
        raise SetupError(
            "that is no fine-grained token (github_pat_...); a classic token "
            "reaches every repository of the account, nothing stored"
        )
    seen = gh(["api", f"/repos/{repo}", "--jq", ".full_name"], None, token)
    if seen.returncode != 0 or seen.stdout.strip().lower() != repo.lower():
        raise SetupError(
            f"the token cannot see {repo}; select it under Repository access, "
            "nothing stored"
        )


def store(repo: str, token: str, gh: Runner) -> None:
    """
    Args:
        repo: the ``owner/repo`` that gets the secret.
        token: the proven token, handed to ``gh secret set`` on stdin.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: ``gh`` refused the secret.
    """
    if gh(["secret", "set", NAME, "--repo", repo], token, None).returncode != 0:
        raise SetupError(f"gh secret set failed for {NAME}")


def run(repo: str, ask: Ask, secret_ask: Ask, gh: Runner) -> int:
    """
    Args:
        repo: the ``owner/repo`` whose Sync main job pushes with the token.
        ask: prompts the operator and returns the answer.
        secret_ask: prompts without echo and returns the answer.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        0 once the secret is stored or kept, else 1.
    """
    if not _SLUG.match(repo):
        print(f"{repo!r} is no owner/repo")
        return 1
    print("1/4 Checking the gh login")
    if gh(["auth", "status", "--hostname", "github.com"], None, None).returncode != 0:
        print("gh is not logged in; run 'gh auth login' and start again")
        return 1
    token = None
    try:
        if not wanted(repo, ask, gh):
            print(f"Kept the stored {NAME}.")
            return 0
        print("2/4 Creating the token")
        print(f"  Open {token_url(repo, datetime.now(UTC))}")
        print(f"  Repository access: Only select repositories, {repo} alone.")
        print("  Pick an expiration date and note it, then generate the token.")
        token = secret_ask("  Paste the token (not echoed): ").strip()
        print(f"3/4 Checking the token is valid and sees {repo}")
        prove(repo, token, gh)
        print(f"4/4 Storing {NAME} in {repo}")
        store(repo, token, gh)
    except SetupError as exc:
        print(exc)
        if token is not None:
            print(f"Delete the generated token at {TOKENS_PAGE}; it stays valid.")
        return 1
    print(
        "Done. The next Sync main run proves the write access; "
        "run this wizard again before the token expires."
    )
    print(f"Delete any token this one replaces at {TOKENS_PAGE}; it stays valid.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.sync_main_token",
        description=f"Create the {NAME} secret the Sync main job of a fork pushes with.",
    )
    parser.add_argument(
        "--repo", required=True, help="owner/repo of the fork whose main is synced."
    )
    args = parser.parse_args(argv)
    if shutil.which("gh") is None:
        print("gh is not installed; install the GitHub CLI and start again")
        return 1
    return run(args.repo, input, ask_hidden, run_gh)


if __name__ == "__main__":
    sys.exit(main())
