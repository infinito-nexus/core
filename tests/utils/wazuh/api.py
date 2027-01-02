from __future__ import annotations

import argparse
import base64
import json
import os
import runpy
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

SIGN_IN = "/security/user/authenticate"
ACCOUNT, PASSWORD = "wazuh", "s3cret"
BASIC = f"Basic {base64.b64encode(f'{ACCOUNT}:{PASSWORD}'.encode()).decode()}"
BEARER = "jwt"


class WazuhApi:
    def __init__(self, agents: list[dict[str, str]], port: int, refuses: bool) -> None:
        """
        Args:
            agents: the agents the manager lists, each with id, name and status.
                Its filter by name does not tell upper from lower case.
            port: the port the API listens on.
            refuses: whether every removal fails.
        """
        self.agents = agents
        self.port = port
        self.refuses = refuses

    def __call__(self, _host, port, context):
        if port != self.port or context is None:
            raise ConnectionRefusedError(port)
        return self

    def close(self) -> None:
        self.body = None

    def request(self, method, path, headers) -> None:
        address = urlsplit(path)
        signing_in = address.path == SIGN_IN
        expected = BASIC if signing_in else f"Bearer {BEARER}"
        self.status = 200 if headers["Authorization"] == expected else 401
        query = {key: values[0] for key, values in parse_qs(address.query).items()}
        data = {"token": BEARER} if signing_in else self._agents(method, query)
        self.body = json.dumps({"data": data}).encode()

    def _agents(self, method: str, query: dict[str, str]) -> dict:
        if method == "GET":
            wanted = query["name"].casefold()
            named = [a for a in self.agents if a["name"].casefold() == wanted]
            return {"affected_items": named}
        if self.refuses:
            return {"affected_items": [], "failed_items": [{"error": {"code": 1766}}]}
        gone = query["agents_list"].split(",")
        self.agents[:] = [agent for agent in self.agents if agent["id"] not in gone]
        return {"affected_items": gone, "failed_items": []}

    def getresponse(self):
        return self

    def read(self) -> bytes:
        return self.body


def exec_call(given: list[str]) -> argparse.Namespace:
    """
    Args:
        given: what follows ``container exec`` on the command line.

    Returns:
        The call: ``interactive``, the ``names`` of the variables it hands
        over, the ``container`` and the ``command`` in it.
    """
    parser = argparse.ArgumentParser(prog="container exec")
    parser.add_argument("-i", action="store_true", dest="interactive")
    parser.add_argument("-e", action="append", default=[], dest="names")
    parser.add_argument("container")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    return parser.parse_args(given)


def run_in_manager(
    call: argparse.Namespace, agents: list[dict[str, str]], port: int
) -> None:
    """
    Args:
        call: the call that brings its program on stdin.
        agents: the agents the manager lists; a removal changes them.
        port: the port its Server API listens on.

    Raises:
        SystemExit: no program came, or it was not content.
    """
    script = sys.stdin.read() if call.interactive else ""
    if not script.strip():
        raise SystemExit("python3 was handed no script on stdin")
    inside = {name: os.environ[name] for name in call.names if name in os.environ}
    inside["WAZUH_MANAGER_API_PASSWORD"] = PASSWORD
    with tempfile.NamedTemporaryFile("w", suffix=".py") as file:
        file.write(script)
        file.flush()
        with (
            patch.dict(os.environ, inside, clear=True),
            patch("http.client.HTTPSConnection", WazuhApi(agents, port, False)),
            patch("ssl.create_default_context"),
        ):
            runpy.run_path(file.name, run_name="__main__")
