from __future__ import annotations

import functools
import importlib
from typing import Any

from ansible.plugins.loader import filter_loader

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

_fold = importlib.import_module(
    "roles.svc-stack.tests.integration.python.test_body_filter_fold_render"
)

ROLES = PROJECT_ROOT / "roles"
WEBSERVER = ROLES / "sys-svc-webserver-core"
REDIRECTS = ROLES / "web-opt-rdr-domains"
CRAWLERS = ROLES / "sys-front-crawlers"
FILTER_ROLES = ("svc-virt-showroom", "web-app-keycloak")
DOMAIN = _fold.DOMAIN
ONION = _fold.ONION
FRONT_PROXY_ROLES = _fold.FRONT_PROXY_ROLES
SHOWROOM = f"demo.{DOMAIN}"
ALIAS = f"old-blog.{DOMAIN}"
FOREIGN = f"elsewhere.{DOMAIN}"
REDIRECT_MAPPINGS = (
    {"source": ALIAS, "target": f"blog.{DOMAIN}"},
    {"source": f"www.blog.{DOMAIN}", "target": f"blog.{DOMAIN}"},
    {"source": FOREIGN, "target": "www.example.org"},
)
REDIRECT_APPLICATIONS = {
    ALIAS: "web-app-wordpress",
    f"www.blog.{DOMAIN}": "web-app-wordpress",
    FOREIGN: "web-opt-rdr-domains",
}


@functools.cache
def _applications(tor: bool) -> dict[str, Any]:
    """Return a value for every declared credential and one showroom project.

    Args:
        tor: whether the node serves an onion address.
    """
    applications: dict[str, Any] = {
        "svc-virt-showroom": {
            "domains": {"canonical": [SHOWROOM]},
            "services": {
                "showroom": {
                    "projects": {
                        "demo": {"domains": [SHOWROOM], "address": "192.0.2.10"}
                    }
                }
            },
        }
    }
    if tor:
        applications["svc-net-tor"] = {"services": {"tor": {"node": ONION}}}
    for path in sorted(ROLES.glob(f"*/{ROLE_FILE_META_SECRETS}")):
        declared = load_yaml_any(str(path), default_if_missing={}) or {}
        if credentials := declared.get("credentials"):
            role = path.relative_to(ROLES).parts[0]
            applications.setdefault(role, {})["secrets"] = {
                "credentials": dict.fromkeys(credentials, "c" * 64)
            }
    return applications


def _written(scope: dict[str, Any], declared: list) -> dict[str, str]:
    """
    Args:
        scope: the variables of the task.
        declared: the ``files`` of a ``stack_host_contents`` task.
    """
    return {
        entry["path"]: entry["content"] for entry in _fold._template(scope, declared)
    }


class EveryVhost(_fold._Harness):
    """
    Args:
        matrix_flavor: the deployment flavor of ``web-app-matrix``, which picks
            its vhost template.
    """

    def __init__(self, matrix_flavor: str) -> None:
        super().__init__()
        self.matrix_flavor = matrix_flavor
        for role in FILTER_ROLES:
            filter_loader.add_directory(str(ROLES / role / "filter_plugins"))

    def base(self, app: str, tls: bool, tor: bool, providers: bool) -> dict:
        return {
            **super().base(app, tls, tor, providers),
            "applications": _applications(tor),
            "matrix_flavor": self.matrix_flavor,
            "loki_retired_push_digests": {},
            "CURRENT_PLAY_REDIRECT_DOMAINS": list(REDIRECT_MAPPINGS),
            "CURRENT_PLAY_DOMAINS_ALL": [m["source"] for m in REDIRECT_MAPPINGS],
        }

    def vhosts(self, tls: bool, tor: bool) -> dict[str, str]:
        """Return the application of every vhost svc-stack writes.

        Args:
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
        """
        found: dict[str, str] = {}
        for app in FRONT_PROXY_ROLES:
            variables = self.base(app, tls, tor, False)
            variables.update(_fold._yaml(_fold.STACK / ROLE_FILE_VARS_MAIN))
            variables["application_id"] = app
            found.update((vhost, app) for vhost, _ in self.stack_vhosts(variables, app))
        return found

    def table(self, tls: bool, tor: bool) -> dict[str, str]:
        """Return the application table the proxy names its vhosts with.

        Args:
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
        """
        return _fold.render_expression(
            self.base("svc-prx-openresty", tls, tor, False),
            "{{ lookup('vhost_applications') }}",
        )

    def vhost_files(self, roles: tuple[str, ...], tls: bool, tor: bool) -> dict:
        """Return ``{path: content}`` of every file svc-stack writes for a vhost.

        Args:
            roles: the roles whose vhosts are rendered.
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
        """
        expression = self.deploy["stack_host_contents"]["files"]
        return {
            entry["path"]: entry["content"]
            for _, _, scope in self.cases(roles, [(tls, tor, False)])
            for entry in _fold.render_expression(scope, expression)
        }

    def redirect_files(self, tls: bool, tor: bool) -> dict[str, str]:
        """Return ``{path: content}`` of the vhosts of ``REDIRECT_MAPPINGS``.

        Args:
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
        """
        task = next(
            task
            for task in load_yaml_any(str(REDIRECTS / ROLE_FILE_TASKS_MAIN))
            if "redirect_source" in task.get("vars", {})
        )
        scope = {
            **self.base("web-opt-rdr-domains", tls, tor, False),
            **_fold._trusted(task["vars"]),
            "web_opt_rdr_domains_logout_enabled": False,
            "ansible_search_path": [str(REDIRECTS), str(PROJECT_ROOT)],
        }
        return {
            entry["path"]: entry["content"]
            for item in REDIRECT_MAPPINGS
            for entry in _fold.render_expression(
                {**scope, "item": item}, "{{ redirect_source.files }}"
            )
        }

    def crawler_files(self, tls: bool, tor: bool) -> dict[str, str]:
        """Return ``{path: content}`` of what sys-front-crawlers writes.

        Args:
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
        """
        scope = {
            **self.base("svc-prx-openresty", tls, tor, False),
            "ansible_search_path": [str(CRAWLERS), str(PROJECT_ROOT)],
        }
        files: dict[str, str] = {}
        for task in load_yaml_any(str(CRAWLERS / "tasks/00_core.yml")):
            if copy := task.get("stack_host_copy"):
                target = _fold.render_expression(scope, copy["dest"]).rstrip("/")
                for source in sorted((CRAWLERS / "files" / copy["src"]).glob("*.lua")):
                    files[f"{target}/{source.name}"] = read_text(str(source))
            if template := task.get("stack_host_template"):
                path = _fold.render_expression(scope, template["dest"])
                files[path] = _fold.render_expression(
                    scope, f"{{{{ lookup('template', '{template['src']}') }}}}"
                )
            if contents := task.get("stack_host_contents"):
                files.update(_written(scope, contents["files"]))
        rules = next(
            task["stack_host_contents"]["files"]
            for task in load_yaml_any(str(CRAWLERS / ROLE_FILE_TASKS_MAIN))
            if "stack_host_contents" in task
        )
        for app in FRONT_PROXY_ROLES:
            files.update(_written({**scope, "application_id": app}, rules))
        return files

    def base_files(self, tls: bool, tor: bool, debug: bool) -> dict[str, str]:
        """Return ``{path: content}`` of what every vhost needs before its own file.

        Args:
            tls: the inventory ``TLS_ENABLED``.
            tor: whether the node serves an onion address.
            debug: the inventory ``DEBUG``, which selects the log format.
        """
        scope = {
            **self.base("svc-prx-openresty", tls, tor, False),
            "DEBUG": debug,
            "ansible_search_path": [str(WEBSERVER), str(PROJECT_ROOT)],
        }
        files = {}
        for task in load_yaml_any(str(WEBSERVER / "tasks/00_core/manager_setup.yml")):
            if template := task.get("stack_host_template"):
                path = _fold.render_expression(scope, template["dest"])
                files[path] = _fold.render_expression(
                    scope, f"{{{{ lookup('template', '{template['src']}') }}}}"
                )
        return {**files, **self.crawler_files(tls, tor)}
