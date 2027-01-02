"""
Args:
    WAZUH_AGENT_ACTION: ``list``, ``active`` or ``remove``.
    WAZUH_AGENT_NAME: Name the agents are enrolled under.
    WAZUH_API_CA: Path of the root CA that signed the Server API certificate.
    WAZUH_API_PORT: Port the Server API listens on inside the container.
    API_USERNAME: Wazuh API superuser name.
    WAZUH_MANAGER_API_PASSWORD: Its password, set by the manager container itself.

Returns:
    The agents found as a JSON list of id, name and status.

Raises:
    SystemExit: ``active`` found anything but one agent the manager hears.
"""

import base64
import http.client
import json
import os
import ssl
import urllib.parse

HOST = "localhost"
FIELDS = ("id", "name", "status")


def call(method, path, authorization):
    connection = http.client.HTTPSConnection(
        HOST,
        int(os.environ["WAZUH_API_PORT"]),
        context=ssl.create_default_context(cafile=os.environ["WAZUH_API_CA"]),
    )
    try:
        connection.request(method, path, headers={"Authorization": authorization})
        response = connection.getresponse()
        body = response.read().decode()
    finally:
        connection.close()
    if response.status != http.client.OK:
        raise RuntimeError(f"{method} {path} answered HTTP {response.status}: {body}")
    data = json.loads(body)["data"]
    if data.get("failed_items"):
        raise RuntimeError(f"{method} {path} failed for {data['failed_items']}")
    return data


def sign_in():
    login = f"{os.environ['API_USERNAME']}:{os.environ['WAZUH_MANAGER_API_PASSWORD']}"
    token = call(
        "POST",
        "/security/user/authenticate",
        "Basic " + base64.b64encode(login.encode()).decode(),
    )["token"]
    return f"Bearer {token}"


def find(name, bearer):
    query = urllib.parse.urlencode(
        {"name": name, "select": ",".join(FIELDS), "limit": 500}
    )
    return [
        {field: agent[field] for field in FIELDS}
        for agent in call("GET", f"/agents?{query}", bearer)["affected_items"]
        if agent["name"] == name
    ]


def remove(agents, bearer):
    query = urllib.parse.urlencode(
        {
            "agents_list": ",".join(agent["id"] for agent in agents),
            "status": "all",
            "older_than": "0s",
            "purge": "true",
        }
    )
    call("DELETE", f"/agents?{query}", bearer)


def main():
    action = os.environ["WAZUH_AGENT_ACTION"]
    if action not in ("list", "active", "remove"):
        raise ValueError(f"unknown action {action!r}")
    name = os.environ["WAZUH_AGENT_NAME"]
    bearer = sign_in()
    agents = find(name, bearer)
    if action == "active" and [agent["status"] for agent in agents] != ["active"]:
        raise SystemExit(
            f"{name} has no active Wazuh agent: the manager lists {json.dumps(agents)}"
        )
    if action == "remove" and agents:
        remove(agents, bearer)
    print(json.dumps(agents))


if __name__ == "__main__":
    main()
