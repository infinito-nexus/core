from __future__ import annotations

import re
from typing import NamedTuple

from jinja2 import ChoiceLoader, DictLoader, FunctionLoader

from utils.cache.files import PROJECT_ROOT, read_text

from .._inventory import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    APP,
    ROLE,
    UPSTREAM,
    environment,
    render,
)

TEMPLATE = "proxy.conf.j2"
PROXYING = "roles/sys-svc-proxy/templates/location/html.conf.j2"
UPSTREAM_PASS = "proxy_pass http://peertube.example$request_uri;"
LIMITS = (
    "PEERTUBE_UPLOAD_VIDEO_MAX_SIZE",
    "PEERTUBE_UPLOAD_VIDEO_FILE_MAX_SIZE",
    "PEERTUBE_UPLOAD_RESUMABLE_MAX_SIZE",
    "PEERTUBE_UPLOAD_API_MAX_SIZE",
    "PEERTUBE_UPLOAD_API_FILE_MAX_SIZE",
    "PEERTUBE_TRACKER_READ_TIMEOUT",
)
_COMMENT = re.compile(r"(?m)#.*$")
_TOKEN = re.compile(r'"[^"]*"|[^\s;{}"]+|[;{}]')


class Location(NamedTuple):
    modifier: str
    path: str
    directives: dict[str, str]


class Upload(NamedTuple):
    limit: str
    announced_limit: str
    request_buffering: str
    upstream: str


def rendered() -> str:
    """
    Returns:
        The vhost with the real location that proxies, and every other shared
        include left out.
    """
    sources = {
        TEMPLATE: read_text(str(ROLE / "templates" / TEMPLATE)),
        PROXYING: read_text(str(PROJECT_ROOT / PROXYING)),
    }
    env = environment(
        ChoiceLoader([DictLoader(sources), FunctionLoader(lambda _name: "")])
    )
    env.filters["entity_name"] = lambda role: role.rsplit("-", 1)[-1]
    env.globals["lookup"] = lambda name, *_terms, **_options: (
        UPSTREAM_PASS if name == "proxy_pass" else "100m"
    )
    limits = {name: render(f"{{{{ {name} }}}}", UPSTREAM) for name in LIMITS}
    return env.get_template(TEMPLATE).render(
        application_id=APP, domain="video.example", http_port=8011, **limits
    )


def locations() -> list[Location]:
    """
    Returns:
        Every location of the vhost, in the order of the file.
    """
    found: list[Location] = []
    open_blocks: list[Location | None] = []
    statement: list[str] = []
    for token in _TOKEN.findall(_COMMENT.sub("", rendered())):
        if token == "{":
            block = None
            if statement[0] == "location":
                *modifier, path = statement[1:]
                block = Location("".join(modifier), path, {})
                found.append(block)
            elif statement[0] == "limit_except":
                block = open_blocks[-1]
                block.directives["limit_except"] = " ".join(statement[1:])
            open_blocks.append(block)
        elif token == "}":
            open_blocks.pop()
        elif token == ";":
            if open_blocks[-1] is not None:
                name, *values = statement
                if name == "add_header":
                    name, *values = values
                open_blocks[-1].directives[name] = " ".join(values)
        else:
            statement.append(token)
            continue
        statement = []
    return found


def picked(path: str) -> Location:
    """
    Args:
        path: the path of a request.

    Returns:
        The location nginx picks: an exact match first, then the first matching
        expression, then the longest prefix.
    """
    declared = locations()
    exact = [
        entry for entry in declared if entry.modifier == "=" and entry.path == path
    ]
    expressions = [
        entry
        for entry in declared
        if entry.modifier == "~" and re.search(entry.path, path)
    ]
    prefixes = [
        entry
        for entry in declared
        if not entry.modifier and path.startswith(entry.path)
    ]
    longest = sorted(prefixes, key=lambda entry: len(entry.path), reverse=True)
    return [*exact, *expressions, *longest][0]


def upload(path: str) -> Upload:
    """
    Args:
        path: the path of an upload.

    Returns:
        What nginx applies to it. The limit counts in the location it picks,
        while buffering is up to the location that proxies, which may be the
        named one that ``try_files`` hands the request to.
    """
    location = picked(path)
    proxying = location
    if "proxy_pass" not in location.directives:
        target = location.directives["try_files"].split()[-1]
        [proxying] = [entry for entry in locations() if entry.path == target]
    return Upload(
        location.directives["client_max_body_size"],
        location.directives.get("X-File-Maximum-Size", ""),
        proxying.directives["proxy_request_buffering"],
        proxying.directives["proxy_pass"],
    )
