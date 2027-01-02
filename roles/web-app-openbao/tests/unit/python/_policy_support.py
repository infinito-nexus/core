from __future__ import annotations

import re
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
JWT_ACCESSOR = "auth_jwt_1a2b3c4d"
EXPORT_ACCESSOR = "auth_jwt_5e6f7a8b"
POLICY_PATH = re.compile(
    r'path "(?P<path>[^"]+)" \{\s*capabilities = \[(?P<caps>[^\]]*)\]\s*\}'
)
NEW_MOUNTS = ("tenant", "platform")
INVITE_METADATA = "platform/metadata/store/invites/ws-0a/3f2a"
OWN_ZONE = "ws.example.org"
TRANSIT_POLICY = ROLE_DIR / "templates/workspace/transit_policy.hcl.j2"
WILDCARD = 'path "platform/data/provision/*" {\n  capabilities = ["read"]\n}'
PROVISION_POLICY = ROLE_DIR / "templates/workspace/provision_policy.hcl.j2"


def literal_vars() -> dict[str, Any]:
    values = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
    return {
        key: value
        for key, value in values.items()
        if isinstance(value, str) and "{{" not in value
    }


def render(policy: str, source: str | None = None) -> str:
    """
    Args:
        policy: the policy template's name without ``.hcl.j2``.
        source: a template text that replaces the role's own file.

    Returns:
        The rendered policy.
    """
    env = Environment(
        loader=FileSystemLoader(str(ROLE_DIR / "templates")),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    template = (
        env.from_string(source)
        if source is not None
        else env.get_template(f"policies/{policy}.hcl.j2")
    )
    return template.render(
        **literal_vars(),
        OPENBAO_JWT_ACCESSOR=JWT_ACCESSOR,
        OPENBAO_JWT_EXPORT_ACCESSOR=EXPORT_ACCESSOR,
        OPENBAO_STORE_ERPNEXT_IDENTITIES=load_yaml_any(
            str(ROLE_DIR / ROLE_FILE_VARS_MAIN)
        )["OPENBAO_STORE_ERPNEXT_IDENTITIES"],
    )


def zone_policy(workspace: str) -> str:
    """
    Args:
        workspace: the workspace id without its ``ws-`` prefix.

    Returns:
        The zone policy ``workspace apply`` writes for that workspace.
    """
    source = read_text(str(ROLE_DIR / "templates/workspace/zone_policy.hcl.j2"))
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return env.from_string(source).render(**literal_vars(), WORKSPACE=workspace)


def transit_policy(workspace: str, source: str | None = None) -> str:
    """
    Args:
        workspace: the workspace id without its ``ws-`` prefix.
        source: a template text that replaces the role's own file.

    Returns:
        The policy of the child token OpenTofu gets for that workspace.
    """
    text = source if source is not None else read_text(str(TRANSIT_POLICY))
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return env.from_string(text).render(**literal_vars(), WORKSPACE=workspace)


def provision_secrets() -> dict[str, dict[str, list[str]]]:
    """
    Returns:
        ``OPENBAO_PROVISION_SECRETS`` with its mounts rendered, the path
        templates of each provider's platform and workspace secrets.
    """
    table = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))[
        "OPENBAO_PROVISION_SECRETS"
    ]
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return {
        provider: {
            kind: [env.from_string(path).render(**literal_vars()) for path in paths]
            for kind, paths in sources.items()
        }
        for provider, sources in table.items()
    }


def provision_policy(
    workspace: str,
    provider: str,
    granted: bool,
    zone: str,
    source: str | None = None,
) -> str:
    """
    Args:
        workspace: the workspace id without its ``ws-`` prefix.
        provider: the provider of the role, empty for the provider-free role.
        granted: the store's switch ``WORKSPACE_PLATFORM_TOKENS``.
        zone: ``workspace_dns.zone`` of the workspace.
        source: a template text that replaces the role's own file.

    Returns:
        The provision policy ``workspace apply`` writes for that role.
    """
    text = source if source is not None else read_text(str(PROVISION_POLICY))
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return env.from_string(text).render(
        **literal_vars(),
        WORKSPACE=workspace,
        OPENBAO_PROVISION_SECRETS=provision_secrets(),
        WORKSPACE_PLATFORM_TOKENS=granted,
        workspace_dns={"zone": zone},
        openbao_provider=provider,
    )


def own_policy(provider: str, granted: bool, source: str | None = None) -> str:
    return provision_policy("0a", provider, granted, OWN_ZONE, source)


def parse(rendered: str) -> dict[str, set[str]]:
    parsed = {
        match["path"]: set(re.findall(r'"([^"]+)"', match["caps"]))
        for match in POLICY_PATH.finditer(rendered)
    }
    if len(parsed) != rendered.count('path "'):
        raise AssertionError("a path stanza escaped the parser")
    return parsed


def template_source(policy: str) -> str:
    return read_text(str(ROLE_DIR / f"templates/policies/{policy}.hcl.j2"))


def _priority(pattern: str) -> tuple[int, int, int, int]:
    wildcard = min(
        (index for index, char in enumerate(pattern) if char in "*+"),
        default=len(pattern),
    )
    return (
        wildcard,
        0 if pattern.endswith("*") else 1,
        -pattern.count("+"),
        len(pattern),
    )


def covers(pattern: str, path: str) -> bool:
    regex = re.escape(pattern).replace(r"\+", "[^/]+")
    if regex.endswith(r"\*"):
        regex = regex[:-2] + ".*"
    return re.fullmatch(regex, path) is not None


def effective(grants: dict[str, set[str]], path: str) -> set[str]:
    """
    Args:
        grants: the capabilities of a policy per path pattern.
        path: a request path.

    Returns:
        The capabilities of the one pattern OpenBao applies to the path, the
        most specific match, or none when no pattern matches.
    """
    matching = [pattern for pattern in grants if covers(pattern, path)]
    if not matching:
        return set()
    return grants[max(matching, key=_priority)]


def planted(policy: str, stanza: str) -> dict[str, set[str]]:
    return parse(render(policy, template_source(policy) + "\n" + stanza + "\n"))
