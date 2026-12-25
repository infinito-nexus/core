from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.roles.entity.name import entity_name
from utils.roles.lifecycle_evidence.criteria.cli import ENV_TEMPLATE as CLI_ENV
from utils.roles.lifecycle_evidence.criteria.cli import SCRIPT as CLI_SCRIPT
from utils.roles.lifecycle_evidence.criteria.playwright import ENV_TEMPLATE, SPEC
from utils.roles.lifecycle_evidence.criteria.readme import NO_SSO_BANNER
from utils.roles.mapping import ROLE_FILE_META_DOMAINS, ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from pathlib import Path

KEYCLOAK = "web-app-keycloak"
EMAIL = "web-app-email"
SSO_BLOCK = (
    "sso:\n  enabled: \"{{ 'web-app-keycloak' in group_names }}\"\n  flavor: oidc\n"
)
EMAIL_BLOCK = "email:\n  enabled: \"{{ 'web-app-email' in group_names }}\"\n"


@dataclass(frozen=True)
class Body:
    """
    Attributes:
        blocks: further top-level ``meta/services.yml`` entries.
        spec: the Playwright spec body, ``None`` for a role without specs.
        readme: the README body.
    """

    blocks: str
    spec: str | None
    readme: str


def write(path: Path, text: str) -> Path:
    """
    Args:
        path: the file to write, parents created.
        text: its body.

    Returns:
        *path*.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def role(roles_dir: Path, name: str, stage: str, body: Body) -> Path:
    """
    Args:
        roles_dir: the tree to write into.
        name: the role id; its primary entity is the id itself.
        stage: the ``lifecycle`` value.
        body: the role's services entries, spec and README.

    Returns:
        The role directory.
    """
    role_dir = roles_dir / name
    write(
        role_dir / ROLE_FILE_META_SERVICES,
        f"{body.blocks}{entity_name(name)}:\n  image: x\n  lifecycle: {stage}\n",
    )
    write(
        role_dir / ROLE_FILE_META_DOMAINS,
        f"canonical:\n  - {name}.{{{{ DOMAIN_PRIMARY }}}}\n",
    )
    write(role_dir / "README.md", body.readme)
    if body.spec is not None:
        write(role_dir / ENV_TEMPLATE, "BASE_URL=x\n")
        write(role_dir / SPEC, body.spec)
    return role_dir


def spec(*gates: str) -> str:
    """
    Args:
        gates: service keys the test gates on through ``isServiceEnabled``.

    Returns:
        A spec with one test asserting with ``expect`` in its own body.
    """
    calls = "".join(f'  isServiceEnabled("{gate}");\n' for gate in gates)
    return f'test("x", async () => {{\n{calls}  expect(1).toBe(1);\n}});\n'


def cli_test(role_dir: Path, env: str, script: str) -> Path:
    """
    Args:
        role_dir: the role directory.
        env: the body of its ``templates/test.env.j2``.
        script: the body of its ``tests/e2e/cli/test.sh``.

    Returns:
        *role_dir*.
    """
    write(role_dir / CLI_ENV, env)
    write(role_dir / CLI_SCRIPT, script)
    return role_dir


def providers(roles_dir: Path) -> None:
    """
    Args:
        roles_dir: the tree to write the Keycloak and email peers into.
    """
    readme = f"# P\n\n{NO_SSO_BANNER} Upstream ships neither adapter.\n"
    role(roles_dir, KEYCLOAK, "beta", Body("", spec(), readme))
    role(roles_dir, EMAIL, "beta", Body("", spec(), readme))
