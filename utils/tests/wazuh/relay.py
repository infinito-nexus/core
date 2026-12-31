from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.mail.provider import default_provider
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.templating.jinja import render_strict

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import ModuleType

ROLE = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent"
REDACTOR = PROJECT_ROOT / "roles/sys-ctl-hlth-container/files/python/redact.py"
LOGGING = PROJECT_ROOT / "group_vars/all/22_logging.yml"
PROXY = "svc-prx-openresty"


def load_program(name: str) -> ModuleType:
    """
    Args:
        name: a program the agent role copies to each host, without its suffix.

    Returns:
        It as a module, beside the redactor it shares.
    """
    folders = [str(ROLE / "files/python"), str(REDACTOR.parent)]
    sys.path[:0] = folders
    try:
        return importlib.import_module(name)
    finally:
        for folder in folders:
            sys.path.remove(folder)


def _rendered(rules: list[dict], variables: dict[str, Any]) -> list[dict]:
    return [
        {
            **rule,
            "pattern": render_strict(
                rule["pattern"],
                variables=variables,
                var_name=rule["name"],
                err_prefix="rules",
            ),
        }
        for rule in rules
    ]


def declared_agent() -> dict[str, Any]:
    """
    Returns:
        What the agent role declares about its service.
    """
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["svc-wazuh-agent"]


def declared_forms() -> list[dict[str, str]]:
    """
    Returns:
        The forms of the agent role, each with the role it is bound to when
        the inventory chooses no mail server.
    """
    known = {"MAIL_PROVIDER": default_provider(PROJECT_ROOT / "roles")}
    return [
        {
            key: value
            if key == "pattern"
            else render_strict(
                value, variables=known, var_name=form["name"], err_prefix="forms"
            )
            for key, value in form.items()
        }
        for form in declared_agent()["relay"]["forms"]
    ]


def shared_logging() -> dict[str, Any]:
    return load_yaml_any(str(LOGGING))


def filter_settings(hosts: Mapping[str, str]) -> dict[str, Any]:
    """
    Args:
        hosts: the application of each host name.

    Returns:
        What the role gives the filter of the redaction service, with no
        application that declares a profile.
    """
    shared = shared_logging()
    proxy = load_yaml_any(str(PROJECT_ROOT / "roles" / PROXY / ROLE_FILE_META_SERVICES))
    routes = "|".join(proxy["openresty"]["token_routes"]).replace("/", "/{1,8}")
    relay = declared_agent()["relay"]
    return {
        "replacement": shared["LOG_REDACTION_REPLACEMENT"],
        "rules": [
            *_rendered(shared["LOG_REDACTION_RULES"], shared),
            *_rendered(relay["rules"], {"WEBSERVER_PROXY_TOKEN_ROUTES": routes}),
        ],
        "forms": declared_forms(),
        "views": relay["views"],
        "hosts": dict(hosts),
        "proxy": PROXY,
        "attacks": list(proxy["openresty"]["request_classes"]),
        "reporter": ROLE.name,
        "watcher": WATCHER,
        "profile": relay["profile"],
        "profiles": {},
    }
