from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .test_realm_import_json import fake_lookup, organizations_context, render

STORE = "web-app-cst-store"
STORE_FRAGMENT = """\
{% from 'roles/web-app-keycloak/templates/import/clients/consumer.json.j2' import consumer_client with context %}
{{ consumer_client(
     application_id='web-app-cst-store',
     client_id=lookup('config', 'web-app-cst-store', 'services.sso.oidc.clients.web'),
     name='Store',
     secret=lookup('config', 'web-app-cst-store', 'secrets.credentials.oidc_client_secret'),
     login_url=true,
     audience=true,
     scopes=[KEYCLOAK_WORKSPACE_ROLES_SCOPE]) }}
"""
AUDIENCE_MAPPER = "oidc-audience-mapper"
LOGIN_CLIENT = {
    "publicClient": False,
    "standardFlowEnabled": True,
    "implicitFlowEnabled": False,
    "directAccessGrantsEnabled": False,
    "serviceAccountsEnabled": False,
}


def origin(application_id: str) -> str:
    """
    Args:
        application_id: the application.

    Returns:
        Its fixture origin.
    """
    return f"https://{application_id}.example.com"


def client_id(application_id: str) -> str:
    """
    Args:
        application_id: the application.

    Returns:
        The fixture client id it declares.
    """
    return f"{application_id}-web"


def answer(name, *args, **kwargs):
    """
    Args:
        name: the lookup plugin the template asked for.
        *args: its terms.
        **kwargs: its options.

    Returns:
        One origin, client id and secret per application, else the shared fake answer.
    """
    if name == "tls":
        return origin(args[0])
    if name == "network_urls":
        return [args[0]]
    if name == "config" and str(args[-1]) == "services.sso.oidc.clients.web":
        return client_id(args[0])
    if name == "config" and str(args[-1]).startswith("services.sso.oidc.clients."):
        return f"{args[0]}-{str(args[-1]).rsplit('.', 1)[-1]}"
    if name == "config" and str(args[-1]) == "secrets.credentials.oidc_client_secret":
        return f"{args[0]}-secret"
    return fake_lookup(name, *args, **kwargs)


def realm(
    enabled: bool = True,
    invite_client_id: str | None = None,
    client_apps: list[str] | None = None,
) -> dict:
    """
    Args:
        enabled: the organizations switch.
        invite_client_id: the invite client id ``web-app-semaphore`` declares.
        client_apps: the client-declaring apps rendered besides the store's fragment.

    Returns:
        The parsed realm import with those apps and the store's fragment.
    """
    with tempfile.TemporaryDirectory() as root:
        fragment = Path(root) / "roles" / STORE / "templates/keycloak/clients.json.j2"
        fragment.parent.mkdir(parents=True)
        fragment.write_text(STORE_FRAGMENT, encoding="utf-8")
        return json.loads(
            render(
                [],
                client_apps=[*(client_apps or []), STORE],
                overrides=organizations_context(enabled, invite_client_id),
                roots=[root],
                answer=answer,
            )
        )


def clients_of(realm: dict, wanted: str) -> list[dict]:
    """
    Args:
        realm: the parsed realm import.
        wanted: the client id.

    Returns:
        The clients of ``realm`` whose clientId is ``wanted``.
    """
    return [c for c in realm["clients"] if c["clientId"] == wanted]


def admin_findings(realm: dict, wanted: str) -> list[str]:
    """
    Args:
        realm: the parsed realm import.
        wanted: the client id.

    Returns:
        Every admin right ``realm`` gives that client.
    """
    findings = [
        "service account enabled"
        for c in clients_of(realm, wanted)
        if c.get("serviceAccountsEnabled")
    ]
    findings.extend(
        f"service account user {u['username']} with {sorted(u.get('clientRoles', {}))}"
        for u in realm["users"]
        if u.get("serviceAccountClientId") == wanted
    )
    findings.extend(
        f"scope mapping {m.get('roles')}"
        for mappings in realm.get("clientScopeMappings", {}).values()
        for m in mappings
        if m.get("client") == wanted
    )
    findings.extend(
        f"permission {p.get('name')}"
        for c in realm["clients"]
        for p in (c.get("authorizationSettings") or {}).get("policies", [])
        if wanted in json.dumps(p)
    )
    return findings


def audience_findings(realm: dict, wanted: str) -> list[str]:
    """
    Args:
        realm: the parsed realm import.
        wanted: the client id.

    Returns:
        What keeps that client from naming itself as audience exactly once.
    """
    client = clients_of(realm, wanted)[0]
    mappers = [
        m
        for m in client.get("protocolMappers", [])
        if m["protocolMapper"] == AUDIENCE_MAPPER
    ]
    if len(mappers) != 1:
        return [f"{len(mappers)} audience mappers"]
    config = mappers[0]["config"]
    return [
        f"{key} is {config.get(key)!r}"
        for key, value in (
            ("included.client.audience", wanted),
            ("access.token.claim", "true"),
        )
        if config.get(key) != value
    ]
