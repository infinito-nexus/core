from __future__ import annotations

import ast
import importlib
import importlib.util
import json
import textwrap
import unittest
from collections.abc import Mapping
from pathlib import Path

from jinja2 import (
    Environment,
    StrictUndefined,
    UndefinedError,
    is_undefined,
    select_autoescape,
)

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_MCP, ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ADAPTER_DIR = PROJECT_ROOT / "roles" / "svc-ai-mcp-adapter"
SERVER = ADAPTER_DIR / "files" / "python" / "server.py"
OIDC = ADAPTER_DIR / "files" / "python" / "oidc.py"
TEMPLATE = ADAPTER_DIR / "templates" / "environment.yml.j2"
AI_VARS = PROJECT_ROOT / "group_vars" / "all" / "16_ai.yml"
INCLUDE = "roles/svc-ai-mcp-adapter/templates/environment.yml.j2"
BROKER_CLIENT = "agent-broker"
TOR_ORIGIN = "http://keycloakexample.onion"
AUDIENCE_PREFIX = "mcp-adapter"
CONFIG = {
    ("svc-ai-agent-broker", "services.sso.oidc.clients.broker"): BROKER_CLIENT,
}
STATIC_CLIENTS = ["web-app-flowise", "web-app-openwebui"]
PROVIDER_VALUES = {
    "ADAPTER_CONTRACT": {"provider": "web-app-example", "tools": {}},
    "ADAPTER_BEARER": "base-bearer",
    "ADAPTER_PORT": 8080,
    "ADAPTER_UPSTREAM_KEY": "upstream-key",
    "ADAPTER_UPSTREAM_AUTH_HEADER": "Authorization",
    "ADAPTER_UPSTREAM_AUTH_FORMAT": "Bearer {key}",
    "ADAPTER_UPSTREAM_PATH_KEY": "path-key",
    "ADAPTER_UPSTREAM_PATH_SUFFIX": "sse",
    "ADAPTER_AGENT_TOKENS": {},
}
AGENT_POLICIES = {"mant": {"allow": [], "ask": [], "deny": []}}
RBAC = load_yaml_any(str(PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"))[
    "RBAC"
]
RBAC_LOOKUP = importlib.import_module("plugins.lookup.rbac_group_path")


def _oidc_suffixes() -> tuple[str, ...]:
    spec = importlib.util.spec_from_file_location("adapter_oidc_lint", OIDC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ENVIRONMENT_SUFFIXES


def _is_environ(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "environ"


def read_variables(source: str) -> set[str]:
    """
    Args:
        source: the adapter server's source.

    Returns:
        Every variable it reads: ``os.environ[...]``, ``os.environ.get(...)``,
        and the ``<prefix>_<suffix>`` set ``oidc.from_environment`` reads.
    """
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Subscript) and _is_environ(node.value):
            key = node.slice
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and _is_environ(node.func.value)
        ):
            key = node.args[0]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "from_environment"
        ):
            prefix = node.args[1].value
            names.update(f"{prefix}_{suffix}" for suffix in _oidc_suffixes())
            continue
        else:
            continue
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            names.add(key.value)
    return names


def ai_var(name: str) -> str:
    """
    Args:
        name: a variable of group_vars/all/16_ai.yml.

    Returns:
        Its raw, unrendered value.
    """
    return load_yaml_any(str(AI_VARS))[name]


def rbac_group_path(application_id: str, role: str) -> str:
    """
    Args:
        application_id: the application the group belongs to.
        role: a global-scope RBAC role of that application.

    Returns:
        The group path ``lookup('rbac_group_path')`` gives that role, built
        from ``RBAC.GROUP.NAME`` of ``group_vars/all``.
    """
    root = RBAC_LOOKUP._get_rbac_group_name({"RBAC": RBAC})
    return f"{root}/{application_id}/{role}"


def _mandatory(value, msg: str):
    """
    Args:
        value: what the include hands Ansible's ``mandatory`` filter.
        msg: the error Ansible raises for an undefined value.

    Returns:
        ``value`` when it is defined.
    """
    if is_undefined(value):
        raise UndefinedError(msg)
    return value


def oidc_client(origin: str) -> dict:
    """
    Args:
        origin: the Keycloak origin, ``url.origin`` of the ``tls`` lookup.

    Returns:
        ``OIDC.CLIENT`` as group_vars/all/11_oidc.yml derives it from that origin.
    """
    issuer = f"{origin}/realms/r"
    return {
        "ISSUER_URL": issuer,
        "CERTS": f"{issuer}/protocol/openid-connect/certs",
    }


def render(*args, **kwargs) -> dict:
    """
    Args:
        args: the positional arguments of :func:`render_service`.
        kwargs: its keyword arguments.

    Returns:
        The rendered ``environment:`` mapping.
    """
    return render_service(*args, **kwargs).get("environment") or {}


def render_service(
    source: str,
    mode: str,
    values: Mapping,
    contract_client: bool = False,
    group_paths: list[tuple[str, str]] | None = None,
    origin: str = "https://auth.example",
    test_runtime: bool = False,
    clients_asked: list[tuple[str, bool]] | None = None,
) -> dict:
    """
    Args:
        source: the include's text.
        mode: the ``MCP_ADAPTER_AUTH_MODE`` the provider runs in.
        values: the provider's ``mcp_adapter`` mapping.
        contract_client: whether the test-only contract client is enabled.
        group_paths: collects ``(application_id, role)`` of every
            ``rbac_group_path`` lookup the include makes.
        origin: the Keycloak origin ``OIDC.CLIENT`` is derived from.
        test_runtime: the value of ``MCP_TEST_RUNTIME``.
        clients_asked: collects ``(application_id, oidc)`` of every
            ``mcp_adapter_clients`` lookup the include makes, which answers
            ``STATIC_CLIENTS``.

    Returns:
        Every service key the include renders; ``extra_hosts`` holds the
        ``onion_peers`` the include hands ``container_extra_hosts``.
    """

    def lookup(name, *terms, **kwargs):
        if name == "config":
            return CONFIG[terms]
        if name == "mcp_agent_policies":
            return AGENT_POLICIES
        if name == "mcp_adapter_clients":
            if clients_asked is not None:
                clients_asked.append((terms[0], kwargs["oidc"]))
            return list(STATIC_CLIENTS)
        if name == "rbac_group_path":
            if group_paths is not None:
                group_paths.append((kwargs["application_id"], kwargs["role"]))
            return rbac_group_path(kwargs["application_id"], kwargs["role"])
        if name == "container_extra_hosts" and not terms:
            return "extra_hosts: " + json.dumps(kwargs["onion_peers"])
        raise AssertionError(f"unexpected lookup {name}{terms}")

    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    environment.filters["to_json"] = json.dumps
    environment.filters["bool"] = bool
    environment.filters["mandatory"] = _mandatory
    environment.globals["undef"] = StrictUndefined
    text = environment.from_string(source).render(
        mcp_adapter=dict(values),
        application_id="web-app-example",
        MCP_ADAPTER_AUTH_MODE=mode,
        MCP_ADAPTER_AUDIENCE_PREFIX=AUDIENCE_PREFIX,
        MCP_TEST_RUNTIME=test_runtime,
        MCP_TEST_CONSUMER=ai_var("MCP_TEST_CONSUMER"),
        MCP_CONTRACT_CLIENT_ID=ai_var("MCP_CONTRACT_CLIENT_ID"),
        MCP_CONTRACT_CLIENT_ENABLED=contract_client,
        lookup=lookup,
        OIDC={"CLIENT": oidc_client(origin)},
        RBAC=RBAC,
    )
    return load_yaml_str(textwrap.dedent(text)) or {}


def unrendered(source: str) -> list[str]:
    """
    Args:
        source: the include's text.

    Returns:
        The variables the server reads that neither mode of ``source`` renders.
    """
    rendered = set(render(source, "oidc", PROVIDER_VALUES))
    rendered |= set(render(source, "bearer", PROVIDER_VALUES))
    return sorted(read_variables(read_text(str(SERVER))) - rendered)


def adapter_providers() -> list[Path]:
    """
    Returns:
        Every role whose ``meta/mcp.yml`` declares ``implementation: adapter``.
    """
    return [
        path.parent.parent
        for path in sorted(Path(PROJECT_ROOT, "roles").glob(f"*/{ROLE_FILE_META_MCP}"))
        if isinstance(mcp := load_yaml_any(str(path), default_if_missing={}), Mapping)
        and str(mcp.get("implementation") or "").strip() == "adapter"
    ]


def provider_findings(role: Path) -> list[str]:
    """
    Args:
        role: an adapter-backed provider role.

    Returns:
        What keeps its compose template from rendering the adapter's
        variables through the shared include alone.
    """
    compose = role / ROLE_FILE_TEMPL_COMPOSE
    text = read_text(str(compose)) if compose.is_file() else ""
    findings = [] if INCLUDE in text else [f"{role.name}: does not include {INCLUDE}"]
    findings.extend(
        f"{role.name}: renders {line.strip().split(':', 1)[0]} itself"
        for line in text.splitlines()
        if line.strip().startswith("ADAPTER_")
        and ":" in line
        and not line.strip().startswith("'")
    )
    return findings


class TestMcpAdapterEnvRendered(unittest.TestCase):
    def test_every_adapter_variable_is_rendered(self) -> None:
        self.assertEqual([], unrendered(read_text(str(TEMPLATE))))

    def test_the_check_catches_a_template_without_the_agent_policies(self) -> None:
        dropped = "\n".join(
            line
            for line in read_text(str(TEMPLATE)).splitlines()
            if "ADAPTER_AGENT_POLICIES:" not in line
        )
        self.assertEqual(["ADAPTER_AGENT_POLICIES"], unrendered(dropped))

    def test_the_server_reads_the_variables_the_check_looks_for(self) -> None:
        names = read_variables(read_text(str(SERVER)))
        self.assertTrue(
            {
                "ADAPTER_AGENT_POLICIES",
                "ADAPTER_AUTH_MODE",
                "ADAPTER_CLIENTS",
                "ADAPTER_OIDC_AZP",
            }
            <= names,
            names,
        )

    def test_every_adapter_service_pins_its_hosts_through_the_include(self) -> None:
        source = read_text(str(TEMPLATE))
        certs = oidc_client(TOR_ORIGIN)["CERTS"]
        for mode, peers in (("oidc", [certs]), ("bearer", None)):
            with self.subTest(mode=mode):
                service = render_service(
                    source, mode, PROVIDER_VALUES, origin=TOR_ORIGIN
                )
                self.assertEqual(peers, service.get("extra_hosts"))

    def test_negative_control_an_include_without_the_pins_is_caught(self) -> None:
        dropped = "\n".join(
            line
            for line in read_text(str(TEMPLATE)).splitlines()
            if "container_extra_hosts" not in line
        )
        self.assertNotIn(
            "extra_hosts", render_service(dropped, "oidc", PROVIDER_VALUES)
        )

    def test_every_provider_includes_the_shared_environment(self) -> None:
        providers = adapter_providers()
        self.assertTrue(providers, "no adapter provider found; the scan is vacuous")
        findings = [f for role in providers for f in provider_findings(role)]
        self.assertEqual([], findings)


if __name__ == "__main__":
    unittest.main()
