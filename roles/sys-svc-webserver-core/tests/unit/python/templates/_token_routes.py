from __future__ import annotations

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

SERVICES = PROJECT_ROOT / "roles/svc-prx-openresty" / ROLE_FILE_META_SERVICES
WEBSERVER = PROJECT_ROOT / "group_vars/all/04_webserver.yml"


def token_routes() -> str:
    """Return the expression that ``WEBSERVER_PROXY_TOKEN_ROUTES`` renders to."""
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    return env.from_string(load_yaml(WEBSERVER)["WEBSERVER_PROXY_TOKEN_ROUTES"]).render(
        lookup=lambda *_: load_yaml(SERVICES)["openresty"]["token_routes"]
    )
