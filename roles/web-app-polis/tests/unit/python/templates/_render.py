from __future__ import annotations

import base64
import json

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

APP = "web-app-polis"
ROLE = PROJECT_ROOT / "roles" / APP
ORIGIN = "https://polis.example"
ONION_ORIGIN = "https://polis.abc.onion"
SIGNING_KEY = "-----BEGIN RSA PRIVATE KEY-----\nfixture\n-----END RSA PRIVATE KEY-----"
SECRETS = {
    "database_password": "d" * 64,
    "participant_signing_key": SIGNING_KEY,
    "login_code_pepper": "e" * 64,
    "mail_link_key": "f" * 64,
}
NO_MAIL = {"enabled": False}
FACTS = {
    "OIDC": {
        "CLIENT": {
            "ISSUER_URL": "https://id.example/realms/fixture",
            "CERTS": "https://id.example/realms/fixture/certs",
        }
    },
    "RBAC": {"GROUP": {"CLAIM": "groups"}},
    "KEYCLOAK_FRONTCHANNEL_LOGOUT_URL": "https://logout.example/",
    "KEYCLOAK_RBAC_GROUP_CLAIM": "groups",
}
INCLUDES = {"roles/sys-svc-container/templates/env.j2": ""}


def _lookup(mail: dict, participation: str):
    services = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
    services["polis"]["participation"] = participation
    config = {"services": services, "secrets": {"credentials": SECRETS}}

    def lookup(name, *terms, **options):
        if name == "config":
            node = config
            for part in terms[1].split("."):
                node = node[part]
            return node
        if name == "users":
            return {"uid": f"uid of {terms[0]}", "gid": f"gid of {terms[0]}"}
        if name == "rbac_group_path":
            return f"roles/{options['application_id']}/{options['role']}"
        return {
            "container": "/opt/compose/polis",
            "debug": False,
            "domain": "polis.example",
            "email": mail,
            "image": terms[-1] if terms else "",
            "network_urls": [ORIGIN, ONION_ORIGIN],
            "service_memory_mb": "600",
            "tls": ORIGIN,
        }[name]

    return lookup


def environment(mail: dict, participation: str) -> Environment:
    """
    Args:
        mail: the answer of the email lookup.
        participation: the value of ``services.polis.participation``.

    Returns:
        A Jinja environment with stubbed lookups and the filters the role uses.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.globals["lookup"] = _lookup(mail, participation)
    env.filters["b64encode"] = lambda text: base64.b64encode(text.encode()).decode()
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = lambda text: f"'{text}'"
    env.filters["entity_name"] = lambda name: name.removeprefix("web-app-")
    env.filters["path_join"] = "/".join
    env.filters["regex_replace"] = lambda text, _end, tail: text + tail
    env.filters["to_json"] = json.dumps
    return env


def role_vars(env: Environment) -> dict:
    """
    Args:
        env: the environment from ``environment``.

    Returns:
        ``vars/main.yml`` with every expression evaluated, on top of the facts.
    """
    known = dict(FACTS)

    def resolve(value):
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        if not isinstance(value, str) or "{{" not in value:
            return value
        text = value.strip()
        if text.startswith("{{") and text.count("{{") == 1 and text.endswith("}}"):
            return env.compile_expression(text[2:-2])(**known)
        return env.from_string(value).render(**known)

    for name, value in load_yaml_str(
        read_text(str(ROLE / ROLE_FILE_VARS_MAIN))
    ).items():
        known[name] = resolve(value)
    return known


def render(template: str, mail: dict, participation: str) -> str:
    """
    Args:
        template: the path of the template below ``templates/``.
        mail: the answer of the email lookup.
        participation: the value of ``services.polis.participation``.

    Returns:
        The rendered text.
    """
    env = environment(mail, participation)
    source = read_text(str(ROLE / "templates" / template))
    return env.from_string(source).render(**role_vars(env))


def settings(template: str, mail: dict, participation: str) -> dict[str, str]:
    """
    Args:
        template: the path of an env template below ``templates/``.
        mail: the answer of the email lookup.
        participation: the value of ``services.polis.participation``.

    Returns:
        Each rendered variable with its value.
    """
    lines = render(template, mail, participation).splitlines()
    return dict(line.split("=", 1) for line in lines if line.strip())
