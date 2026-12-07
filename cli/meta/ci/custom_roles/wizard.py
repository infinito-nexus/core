from __future__ import annotations

import argparse
import getpass
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from utils.cache import ROLES_DIR
from utils.cache.yaml import dump_yaml_str
from utils.roles.custom import is_custom

from .declaration import (
    CLIENT_ID_NAME,
    DECLARATION_NAME,
    ENVIRONMENT,
    PRIVATE_KEY_NAME,
    DeclarationError,
    Prepared,
    github_repository,
    prepare,
)
from .github_api import (
    READ_ONLY,
    Runner,
    SetupError,
    app_permissions,
    configure_environment,
    installation_problems,
    registration_url,
    run_gh,
    store_secret,
    stored_secrets,
    sync_branch_policies,
)

Ask = Callable[[str], str]

DEFAULT_BRANCHES = "main"

_SLUG = re.compile(r"^(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<repo>[A-Za-z0-9._-]+)$")
_PEM = re.compile(r"^-----BEGIN [A-Z ]*PRIVATE KEY-----")


def repository_url(answer: str) -> str:
    """
    Args:
        answer: an ``owner/repo`` or URL the operator typed.

    Returns:
        The HTTPS GitHub URL the answer names.

    Raises:
        DeclarationError: the answer names no GitHub repository.
    """
    text = answer.strip()
    if match := _SLUG.match(text):
        return f"https://github.com/{match['owner']}/{match['repo'].removesuffix('.git')}.git"
    if repository := github_repository(text):
        return f"https://github.com/{repository[0]}/{repository[1]}.git"
    raise DeclarationError(
        "the repository must be owner/repo or an https://github.com/<owner>/<repo> URL"
    )


def build_declaration(entries: list[dict[str, str]]) -> str:
    """
    Args:
        entries: one ``{"role", "url", "version", "path"}`` mapping per role.

    Returns:
        The declaration secret's YAML.
    """
    applications = {
        entry["role"]: {
            "custom": True,
            "source": {
                "url": entry["url"],
                "version": entry["version"],
                "path": entry["path"],
            },
        }
        for entry in entries
    }
    return dump_yaml_str({"applications": applications}, sort_keys=True)


def check_declaration(text: str, roles_dir: Path, own_owner: str) -> Prepared:
    """
    Args:
        text: the declaration's YAML.
        roles_dir: the core ``roles/``.
        own_owner: the owner of the repository the CI runs in.

    Returns:
        The declaration as the CI run's prepare step reads it; its inventory is
        already deleted.

    Raises:
        DeclarationError: naming the role at fault.
    """
    with tempfile.TemporaryDirectory(prefix="infinito-custom-roles-") as scratch:
        return prepare(text, Path(scratch) / "inventory", roles_dir, own_owner)


def collect_entries(ask: Ask) -> list[dict[str, str]]:
    """
    Args:
        ask: prompts the operator and returns the answer.

    Returns:
        Role, repository, ref and path per entry, asked until the role is empty.
    """
    entries: list[dict[str, str]] = []
    while role := ask("Role (web-app-cst-..., empty to finish): ").strip():
        if not is_custom(role):
            print(f"  {role} lacks the web-app-cst- prefix, try again.")
            continue
        if any(entry["role"] == role for entry in entries):
            print(f"  {role} is already declared, try again.")
            continue
        try:
            url = repository_url(ask("  Repository (owner/repo): "))
        except DeclarationError as exc:
            print(f"  {exc}, try again.")
            continue
        version = ask("  Tag or full commit SHA: ").strip()
        path = ask(f"  Role directory in the repository [{role}]: ").strip() or role
        entries.append({"role": role, "url": url, "version": version, "path": path})
    return entries


def declare(ask: Ask, roles_dir: Path, own_owner: str) -> tuple[str, Prepared]:
    """
    Args:
        ask: prompts the operator and returns the answer.
        roles_dir: the core ``roles/``.
        own_owner: the owner of the repository the CI runs in.

    Returns:
        The declaration YAML and its checked form.

    Raises:
        SetupError: no role was declared or the declaration is refused.
    """
    entries = collect_entries(ask)
    if not entries:
        raise SetupError("no role declared; nothing stored")
    text = build_declaration(entries)
    try:
        return text, check_declaration(text, roles_dir, own_owner)
    except DeclarationError as exc:
        raise SetupError(f"the declaration is refused: {exc}") from None


def register_app(app: str, owner: str, repo: str, ask: Ask, gh: Runner) -> str:
    """
    Args:
        app: the slug to look for.
        owner: the account owning the private repositories.
        repo: the ``owner/repo`` the CI runs in, the App's homepage.
        ask: prompts the operator and returns the answer.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        The slug of the existing or newly registered read-only App.

    Raises:
        SetupError: the App is missing or grants anything but Contents: read.
    """
    permissions = app_permissions(app, gh)
    if permissions is None:
        kind = gh(["api", f"/users/{owner}", "--jq", ".type"], None).stdout.strip()
        url = registration_url(
            owner, kind == "Organization", app, f"https://github.com/{repo}"
        )
        print(
            f"  Register the App as {owner}, private, Contents: read only, no webhook:"
        )
        print(f"  {url}")
        print("  Then generate a private key on the App's page and download the .pem.")
        app = ask(f"Registered? Its slug [{app}]: ").strip() or app
        permissions = app_permissions(app, gh)
        if permissions is None:
            raise SetupError(f"no GitHub App {app} is visible to the gh login")
    granted = {key: value for key, value in permissions.items() if key != "metadata"}
    if not granted:
        raise SetupError(
            f"the {app} App grants no repository permission; give it Contents: read"
        )
    if granted != READ_ONLY:
        raise SetupError(
            f"the {app} App grants {', '.join(sorted(granted))}; "
            "narrow its permissions to Contents: read only and start again"
        )
    return app


def install_app(app: str, needed: set[str], ask: Ask, gh: Runner) -> None:
    """
    Args:
        app: the App's slug.
        needed: the ``owner/repo`` names the declaration pulls; the App must
            be installed on exactly these.
        ask: prompts the operator and returns the answer.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: the operator stops before the installation fits.
    """
    url = f"https://github.com/apps/{app}/installations/new"
    while problems := installation_problems(app, needed, gh):
        for problem in problems:
            print(f"  {problem}")
        print(f"  Install it on 'Only select repositories', exactly these: {url}")
        if ask("Fixed? Check again [y/N]: ").strip().lower() != "y":
            raise SetupError("the App installation does not fit; nothing stored")
    if problems is None:
        print(
            f"  gh cannot prove the full scope of the App installations; check them at {url}"
        )
        if (
            ask("Installed on exactly these repositories? [y/N]: ").strip().lower()
            != "y"
        ):
            raise SetupError("the App installation is unconfirmed; nothing stored")


def protect_environment(repo: str, ask: Ask, gh: Runner) -> None:
    """
    Args:
        repo: the ``owner/repo`` whose environment gets a branch policy and a
            required reviewer.
        ask: prompts the operator and returns the answer.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: the reviewer is unknown or ``gh`` refused a write.
    """
    current = gh(["api", "/user", "--jq", ".login"], None).stdout.strip()
    login = ask(f"Required reviewer [{current}]: ").strip() or current
    found = gh(["api", f"/users/{login}", "--jq", ".id"], None)
    if found.returncode != 0 or not found.stdout.strip().isdigit():
        raise SetupError(f"no GitHub user {login}")
    answer = ask(f"Branches allowed to pull, space-separated [{DEFAULT_BRANCHES}]: ")
    patterns = (answer.strip() or DEFAULT_BRANCHES).split()
    configure_environment(repo, int(found.stdout.strip()), gh)
    extra, removed = sync_branch_policies(repo, patterns, gh)
    if extra:
        print(f"  Also allowed by an earlier setup: {' '.join(extra)}")
    if removed:
        print(f"  Removed, the environment admits branches only: {' '.join(removed)}")


def read_private_key(answer: str) -> str:
    """
    Args:
        answer: the path of the downloaded ``.pem`` file.

    Returns:
        The PEM private key, never echoed.

    Raises:
        SetupError: the file is missing or holds no PEM private key.
    """
    path = Path(answer.strip()).expanduser()
    try:
        text = path.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read -- the operator's private key lives outside the project tree; the process-wide cache would keep it in memory
    except OSError:
        raise SetupError(f"cannot read {path}") from None
    if not _PEM.match(text.lstrip()):
        raise SetupError(f"{path} holds no PEM private key")
    return text


def store_secrets(
    repo: str, declaration: str, ask: Ask, secret_ask: Ask, gh: Runner
) -> None:
    """
    Args:
        repo: the ``owner/repo`` of the environment.
        declaration: the checked declaration YAML; always replaces the stored one.
        ask: prompts the operator and returns the answer; an empty private key
            path keeps the stored key.
        secret_ask: prompts without echo and returns the answer; an empty
            client ID keeps the stored one.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: a credential is missing or ``gh`` refused a secret.
    """
    stored = stored_secrets(repo, gh)
    keep = " (empty keeps the stored one)"
    client_id = secret_ask(
        f"App client ID{keep if CLIENT_ID_NAME in stored else ''}: "
    ).strip()
    key_path = ask(
        f"Path of the App's private key .pem{keep if PRIVATE_KEY_NAME in stored else ''}: "
    ).strip()
    if not client_id and CLIENT_ID_NAME not in stored:
        raise SetupError(f"{CLIENT_ID_NAME} is required")
    if not key_path and PRIVATE_KEY_NAME not in stored:
        raise SetupError(f"{PRIVATE_KEY_NAME} is required")
    private_key = read_private_key(key_path) if key_path else ""
    if client_id:
        store_secret(repo, CLIENT_ID_NAME, client_id, gh)
    if private_key:
        store_secret(repo, PRIVATE_KEY_NAME, private_key, gh)
    store_secret(repo, DECLARATION_NAME, declaration, gh)


def run(
    repo: str,
    app: str,
    ask: Ask,
    secret_ask: Ask,
    gh: Runner,
    roles_dir: Path,
) -> int:
    """
    Args:
        repo: the ``owner/repo`` the CI runs in.
        app: the slug of the read-only App; empty asks for it.
        ask: prompts the operator and returns the answer.
        secret_ask: prompts without echo and returns the answer.
        gh: runs ``gh`` and returns the completed process.
        roles_dir: the core ``roles/``.

    Returns:
        0 once the environment and its secrets are stored, else 1.
    """
    print("1/6 Checking the gh login")
    if gh(["auth", "status"], None).returncode != 0:
        print("gh is not logged in; run 'gh auth login' and start again")
        return 1
    try:
        print("2/6 Declaring the roles")
        declaration, prepared = declare(ask, roles_dir, repo.partition("/")[0])
        owner = prepared.owner
        print("3/6 Registering the read-only GitHub App")
        suggested = f"{owner}-custom-roles"
        chosen = app or ask(f"App slug [{suggested}]: ").strip() or suggested
        slug = register_app(chosen, owner, repo, ask, gh)
        print(f"4/6 Installing {slug} on the private repositories only")
        install_app(
            slug, {f"{owner}/{name}" for name in prepared.repositories}, ask, gh
        )
        print(f"5/6 Protecting the {ENVIRONMENT} environment of {repo}")
        protect_environment(repo, ask, gh)
        print(f"6/6 Storing the {ENVIRONMENT} environment secrets")
        store_secrets(repo, declaration, ask, secret_ask, gh)
        print(
            f"Done. Dispatch the manual CI with custom_roles on, name "
            f"{' '.join(prepared.roles)} in whitelist or priority and approve the "
            f"{ENVIRONMENT} deployments it waits for."
        )
    except SetupError as exc:
        print(exc)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.custom_roles.wizard",
        description=(
            f"Set up the {ENVIRONMENT} environment whose private custom roles a "
            "manual CI run may pull."
        ),
    )
    parser.add_argument("--repo", required=True, help="owner/repo the CI runs in.")
    parser.add_argument(
        "--app",
        required=True,
        help="Slug of the read-only GitHub App. Empty: asked, <owner>-custom-roles suggested.",
    )
    args = parser.parse_args(argv)
    return run(args.repo, args.app, input, getpass.getpass, run_gh, ROLES_DIR)


if __name__ == "__main__":
    sys.exit(main())
