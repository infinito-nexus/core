from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from utils.install.interpreters import LUA_INTERPRETER

from ._node import (
    APP,
    CONDUCTOR,
    DOMAINS,
    ISSUER,
    ONION,
    OTHER_APP,
    Node,
    header_hook,
    lua_of,
    server_hook,
)

BROWSER = Path(__file__).with_name("browser.lua")
SID = "00000000-0000-4000-8000-000000000001"
LATER_SID = "00000000-0000-4000-8000-000000000002"
FOREIGN_SID = "00000000-0000-4000-8000-000000000003"
VHOSTS = {
    "conductor": (CONDUCTOR, DOMAINS[CONDUCTOR][0]),
    "clearnet_forum": (APP, DOMAINS[APP][0]),
    "forum": (APP, ONION),
    "kanban": (OTHER_APP, DOMAINS[OTHER_APP][1]),
}


def lua(value) -> str:
    """
    Args:
        value: a string, a number, a list or a dict of them.
    """
    if isinstance(value, dict):
        fields = [f"[{lua(key)}] = {lua(entry)}" for key, entry in value.items()]
        return "{ " + ", ".join(fields) + " }"
    if isinstance(value, list):
        return "{ " + ", ".join(lua(entry) for entry in value) + " }"
    return json.dumps(value)


def hooks_of(node: Node) -> dict[str, tuple[str, str]]:
    """
    Args:
        node: the node the browser visits.

    Returns:
        Per name a step uses the vhost and the Lua that runs on it.
    """
    issuer = DOMAINS[ISSUER][0]
    return {
        "issuer": (issuer, lua_of(header_hook(node, ISSUER, issuer))),
        **{
            name: (domain, lua_of(server_hook(node, app, domain)))
            for name, (app, domain) in VHOSTS.items()
        },
    }


def script_of(node: Node, steps: tuple[str, ...], work: Path) -> Path:
    """
    Args:
        node: the node the browser visits.
        steps: Lua statements for ``browser.lua``.
        work: the folder that takes the script and the Lua of the hooks.
    """
    lines = [f"node = {{ entries = {node.entries} }}"]
    for name, (domain, body) in hooks_of(node).items():
        block = work / f"{name}.lua"
        block.write_text(body, encoding="utf-8")
        secure = node.tls and not domain.endswith(".onion")
        place = {
            "host": domain,
            "scheme": "https" if secure else "http",
            "block": str(block) if body else "",
        }
        lines.append(f"{name} = {lua(place)}")
    script = work / "steps.lua"
    script.write_text("\n".join([*lines, *steps]) + "\n", encoding="utf-8")
    return script


def drive(node: Node, *steps: str) -> list[str]:
    """
    Args:
        node: the node the browser visits.
        steps: Lua statements for ``browser.lua``. ``issuer`` and the
            names in ``VHOSTS`` stand for the vhosts.

    Returns:
        Per request ``<status> <Location> <app cookie> <wiped|kept>``, and what
        the other statements report.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the rendered hooks")
    with tempfile.TemporaryDirectory() as work:
        result = subprocess.run(
            [interpreter, str(BROWSER), str(script_of(node, steps, Path(work)))],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the rendered hook failed: {result.stderr}")
    return result.stdout.splitlines()


def request(place: str, method: str, target: str, headers: dict[str, str]) -> str:
    """
    Args:
        place: the vhost.
        method: the HTTP method.
        target: the path with its query.
        headers: the request headers in the spelling of ``ngx.var.http_*``.
    """
    return f"visit({place}, {lua(method)}, {lua(target)}, {{}}, 200, {lua(headers)})"


def page(place: str, target: str) -> str:
    """
    Args:
        place: the vhost.
        target: the path with its query.
    """
    return request(place, "GET", target, {})


def keycloak_answers(headers: dict) -> str:
    """
    Args:
        headers: the headers Keycloak sends with its redirect.
    """
    auth = "/realms/x/protocol/openid-connect/auth"
    return f"visit(issuer, 'GET', {lua(auth)}, {lua(headers)}, 302, {{}})"


def opens(sid: str) -> str:
    """
    Args:
        sid: the id of the session Keycloak opens or confirms.
    """
    return keycloak_answers(
        {
            "Location": f"http://{ONION}/auth/callback?state=s&session_state={sid}&iss=i&code=c",
            "Set-Cookie": "KEYCLOAK_IDENTITY=token; Path=/realms/x/; HttpOnly",
        }
    )


def returns(place: str, sid: str) -> str:
    """
    Args:
        place: the vhost the sign-in returns to.
        sid: the session id in the address of the return.
    """
    return page(place, f"/auth/callback?state=s&session_state={sid}&iss=i&code=c")


def signs_in(sid: str, place: str) -> str:
    """
    Args:
        sid: the id of the session Keycloak opens or confirms.
        place: the vhost of the application.
    """
    return "\n".join([opens(sid), returns(place, sid), f"open_app({place})"])


def logs_out(method: str, endpoint: str, status: int, realm: str) -> str:
    """
    Args:
        method: the HTTP method.
        endpoint: the logout endpoint of Keycloak, with its query.
        status: the status Keycloak answers.
        realm: the realm in the address.
    """
    headers = {"Location": "https://forum.example.test/"} if status == 302 else {}
    target = f"/realms/{realm}/protocol/openid-connect/{endpoint}"
    return (
        f"visit(issuer, {lua(method)}, {lua(target)}, {lua(headers)}, {status}, {{}})"
    )


def logout(sid: str) -> str:
    """
    Args:
        sid: the session Keycloak names when it frames the conductor.
    """
    return page("conductor", f"/?sid={sid}&iss=https%3A%2F%2F{DOMAINS[ISSUER][0]}")


SIGNED_IN = signs_in(SID, "forum")
NEXT = page("forum", "/latest?page=2")
SWEPT = f"302 http://{ONION}/latest?page=2 -"
ALIVE = "200 - alive kept"
SIGNED_OUT = "200 - - kept"
ALIAS = 'value_of(forum, "infinito_sso_session")'
MARK_COOKIE = "__Host-infinito_sso_session"
MARK = f"value_of(issuer, {lua(MARK_COOKIE)})"
