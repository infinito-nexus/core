from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.test.core import TestModule as CoreTests
from jinja2 import ChoiceLoader, DictLoader, FileSystemLoader, select_autoescape
from jinja2.sandbox import SandboxedEnvironment

from plugins.lookup.access_classes import as_dict
from utils import PROJECT_ROOT
from utils.access.classes import resolve, validate_classes
from utils.access.routes import vhost_plan
from utils.access.sources import builtin_sources
from utils.networks.proxy import render_proxy_pass

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

REFUSAL_PAGE = "/.infinito/access-refused.html"
ACCESS_REQUEST_URL = "https://access.example.org/"
HTML_DIR = "/var/www/public_html/"
SOURCES = builtin_sources(
    mesh_ranges=["10.100.0.0/16"],
    private_cidrs={"a": "10.0.0.0/8", "b": "172.16.0.0/12", "c": "192.168.0.0/16"},
    role_subnets=["192.168.101.0/28"],
    docker_address_pools=[{"base": "10.208.0.0/12", "size": 24}],
    live_subnets=[],
)
DEFAULT_CLASSES = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["any"],
}
STUBBED_INCLUDES = {
    "roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/access_control_allow.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/forwarded.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/upstream_strips.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/identity_request_strips.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/untrusted_identity_strips.conf.j2": "",
    "roles/sys-front-inj-all/templates/location.lua.j2": "",
}
_LOCATION = re.compile(
    r"location\s+([^{\n]+?)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", re.MULTILINE
)


def classes_lookup(
    classes: Mapping[str, list[str]] | None = None,
    sources: Mapping[str, list[str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Args:
        classes: ``ACCESS_CLASSES``; the shipped defaults when None.
        sources: every source; the compose sources when None.
    """
    known = dict(SOURCES if sources is None else sources)
    validated = validate_classes(
        dict(DEFAULT_CLASSES if classes is None else classes), known
    )
    return {name: as_dict(geo) for name, geo in resolve(validated, known).items()}


def stub_lookup(
    *,
    classes: Mapping[str, list[str]] | None = None,
    routes: Mapping[str, Any] | None = None,
    gated: bool = False,
    restricted: list[dict[str, Any]] | None = None,
    config: Mapping[str, Any] | None = None,
) -> Callable[..., Any]:
    """
    Args:
        classes: ``ACCESS_CLASSES``.
        routes: the role's ``routes`` topic.
        gated: whether oauth2-proxy fronts the role.
        restricted: the role's ``oauth2_restricted_locations``.
        config: config paths the templates read, mapped to their values.
    """
    answers = classes_lookup(classes)
    settings = dict(config or {})

    def lookup(kind: str, *args: Any, **kwargs: Any) -> Any:
        if kind == "access_classes":
            return answers
        if kind == "access_routes":
            any_classes = [name for name, entry in answers.items() if entry["any"]]
            return vhost_plan(
                routes or {},
                args[1] or None,
                any_classes,
                bool(kwargs.get("redirect", False)),
            )
        if kind == "sso":
            return {
                "is_proxy_gated": gated,
                "oauth2_restricted_locations": restricted or [],
                "oauth2_pass_access_token": False,
                "oauth2_claim_headers": [],
                "oauth2_acl": {},
            }[args[1]]
        if kind == "nginx":
            return HTML_DIR
        if kind == "tls":
            return ACCESS_REQUEST_URL
        if kind == "config":
            return settings.get(args[1], args[2] if len(args) > 2 else None)
        if kind == "proxy_pass":
            return render_proxy_pass(
                f"127.0.0.1:{kwargs['local_port']}", "compose", tail=kwargs["tail"]
            )
        raise AssertionError(f"unexpected lookup({kind!r}, ...)")

    return lookup


def environment(overrides: Mapping[str, str] | None = None) -> SandboxedEnvironment:
    """
    Args:
        overrides: template path mapped to replacement text.
    """
    env = SandboxedEnvironment(
        loader=ChoiceLoader(
            [
                DictLoader({**STUBBED_INCLUDES, **(overrides or {})}),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = lambda value: (
        value
        if isinstance(value, bool)
        else str(value).strip().lower() in {"true", "1", "yes", "on"}
    )
    env.filters["entity_name"] = lambda value: value.rsplit("-", 1)[-1]
    env.filters.update(CoreFilters().filters())
    env.filters["oauth2_claim_headers"] = lambda _value: []
    env.tests.update(CoreTests().tests())
    return env


def render(
    template: str, lookup: Callable[..., Any], overrides=None, **variables: Any
) -> str:
    """
    Args:
        template: the template path relative to the repository.
        lookup: the stubbed ``lookup``.
        overrides: template path mapped to replacement text.
        variables: further template variables.
    """
    context = {
        "application_id": "web-app-example",
        "http_port": 8080,
        "group_names": [],
        "OIDC": {"ATTRIBUTES": {}},
        "RBAC": {"GROUP": {"NAME": "/roles"}},
        **variables,
    }
    loaded = environment(overrides).get_template(template)
    return loaded.render(lookup=lookup, **context)


def locations(rendered: str) -> dict[str, list[str]]:
    """
    Args:
        rendered: the rendered nginx text.

    Returns:
        Every top-level location matcher mapped to its directive lines.
    """
    return {
        match.group(1).strip(): [
            line.strip() for line in match.group(2).splitlines() if line.strip()
        ]
        for match in _LOCATION.finditer(rendered)
    }


def server_scope(rendered: str) -> list[str]:
    """
    Args:
        rendered: the rendered nginx text.

    Returns:
        The directive lines outside every location.
    """
    return [
        line.strip()
        for line in _LOCATION.sub("", rendered).splitlines()
        if line.strip()
    ]


def select(matchers: list[str], path: str) -> str | None:
    """
    Args:
        matchers: the location matchers in rendering order.
        path: the normalised request path.

    Returns:
        The location nginx selects: an exact match, then the longest prefix
        when it carries ``^~``, then the first matching regex in order, then
        the longest prefix; None when nothing matches.
    """
    exact = exact_match(matchers, path)
    if exact is not None:
        return exact
    best = longest_prefix(matchers, path)
    if best and best[2]:
        return best[1]
    regex = first_regex(matchers, path)
    if regex is not None:
        return regex
    return best[1] if best else None


def exact_match(matchers: list[str], path: str) -> str | None:
    """
    Args:
        matchers: the location matchers in rendering order.
        path: the normalised request path.

    Returns:
        The first ``=`` matcher equal to the path, else None.
    """
    for matcher in matchers:
        modifier, _, target = matcher.partition(" ")
        if modifier == "=" and target.strip() == path:
            return matcher
    return None


def longest_prefix(matchers: list[str], path: str) -> tuple[int, str, bool] | None:
    """
    Args:
        matchers: the location matchers in rendering order.
        path: the normalised request path.

    Returns:
        The longest matching prefix as ``(length, matcher, carries ^~)``, else None.
    """
    prefixes = []
    for matcher in matchers:
        parts = matcher.split(None, 1)
        if len(parts) == 1 and path.startswith(parts[0]):
            prefixes.append((len(parts[0]), matcher, False))
        elif parts[0] == "^~" and path.startswith(parts[1].strip()):
            prefixes.append((len(parts[1].strip()), matcher, True))
    return max(prefixes, default=None)


def first_regex(matchers: list[str], path: str) -> str | None:
    """
    Args:
        matchers: the location matchers in rendering order.
        path: the normalised request path.

    Returns:
        The first ``~`` or ``~*`` matcher whose pattern matches, else None.
    """
    for matcher in matchers:
        modifier, _, pattern = matcher.partition(" ")
        flags = re.IGNORECASE if modifier == "~*" else 0
        if modifier in ("~", "~*") and re.search(pattern.strip(), path, flags):
            return matcher
    return None


def error_page_target(directives: list[str], code: int) -> str | None:
    """
    Args:
        directives: the directive lines of the block.
        code: the status code.

    Returns:
        Where the block's own ``error_page`` sends the status code, else None.
    """
    for line in directives:
        parts = line.rstrip(";").split()
        if parts and parts[0] == "error_page" and str(code) in parts[1:-1]:
            return parts[-1].strip('"')
    return None
