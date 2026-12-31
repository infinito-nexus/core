from __future__ import annotations

import copy
import http.client
import json
from itertools import count
from typing import Any
from urllib.parse import parse_qs, urlsplit

BASE = "/_plugins/_content_manager"
SETTINGS = "/_cluster/settings"
WATCHERS = {
    "/_plugins/_security_analytics/detectors": "detector",
    "/_plugins/_alerting/monitors": "monitor",
}
COPIES = "/_plugins/_security_analytics/rules/_search"
MAXIMUM, MAXIMUM_BY_DEFAULT = "plugins.alerting.monitor.max_monitors", "10"
CHANNELS = "/_plugins/_notifications/configs"
SPACES = ("draft", "test", "custom")
KINDS = ("integrations", "decoders", "rules")
UNKNOWN_HELPER = "no_such_helper"
BOUNDS = {
    "gt": ("from", "include_lower", False),
    "gte": ("from", "include_lower", True),
    "lt": ("to", "include_upper", False),
    "lte": ("to", "include_upper", True),
}


def as_stored(body: Any) -> Any:
    """
    Args:
        body: a part of a detector or monitor.

    Returns:
        What the manager shows of it later: both ends of a range by other names.
    """
    if isinstance(body, list):
        return [as_stored(one) for one in body]
    if not isinstance(body, dict):
        return body
    stored: dict[str, Any] = {}
    for key, value in body.items():
        if key in BOUNDS:
            end, inclusive, included = BOUNDS[key]
            stored |= {end: value, inclusive: included}
        else:
            stored[key] = as_stored(value)
    return stored


def copy_of(rule: str, space: str) -> str:
    """
    Args:
        rule: the id of a rule.
        space: where it is.

    Returns:
        The id of the copy the detectors work with and a finding names.
    """
    return f"{space}-copy-of-{rule}"


class ContentManager:
    """The parts of the indexer of Wazuh 5.0.0 the loader uses.

    It answers as the real one was seen to: a search and the preview of a
    promotion read what the last refresh showed, a promotion takes the whole
    policy along, the list of integrations follows their own calls only, a rule
    a detector uses stays, and a monitor above the maximum is refused, where the
    one each detector brings does not count. A channel is refused when another
    has its id, when it sends mail through a server nobody made or when it
    becomes one of another type, and a server stays as long as a channel uses it.
    """

    def __init__(self) -> None:
        self.numbers = count(1)
        self.live: dict[str, dict[str, dict[str, Any]]] = {
            space: {
                **{kind: {} for kind in KINDS},
                "policies": {
                    "policy": {
                        "id": "policy",
                        "metadata": {"title": space, "author": ""},
                        "root_decoder": "",
                        "integrations": [],
                        "filters": ["kept"],
                        "enrichments": [],
                        "enabled": True,
                        "index_unclassified_events": False,
                        "index_discarded_events": False,
                    }
                },
            }
            for space in SPACES
        }
        self.seen = copy.deepcopy(self.live)
        self.watchers: dict[str, dict[str, dict[str, Any]]] = {
            kind: {} for kind in WATCHERS.values()
        }
        self.settings: dict[str, Any] = {}
        self.channels: dict[str, dict[str, Any]] = {}
        self.calls: list[str] = []
        self.starting = 0
        self.loading = 0
        self.broken = 0

    def __call__(self, _address, timeout, context):
        return self

    def close(self) -> None:
        self.text = ""

    def getresponse(self):
        return self

    def read(self) -> bytes:
        if self.broken:
            self.broken -= 1
            raise http.client.IncompleteRead(self.text[:1].encode())
        return self.text.encode()

    def request(self, method, path, body, headers) -> None:
        self.answer = json.dumps(self._answer(method, path, json.loads(body or "{}")))
        self.text = self.answer

    def policy(self, space: str) -> dict[str, Any]:
        return self.live[space]["policies"]["policy"]

    def titles(self, space: str) -> list[str]:
        held = self.live[space]["integrations"]
        return [
            held[key]["metadata"]["title"] for key in self.policy(space)["integrations"]
        ]

    def _refuse(self, message: str, status: int = 400) -> dict[str, Any]:
        self.status = status
        return {"message": message, "status": status}

    def _answer(self, method: str, path: str, body: dict[str, Any]) -> Any:
        self.status = 200
        if self.starting:
            self.starting -= 1
            return self._refuse("no such index", 404)
        address = urlsplit(path)
        if address.path.startswith("/wazuh-threatintel-"):
            return self._index(address.path)
        if address.path == COPIES:
            return {"hits": {"hits": self._copies()}}
        for place, kind in WATCHERS.items():
            if address.path == f"{place}/_search":
                return self._watchers(kind)
        if method != "GET":
            self.calls.append(f"{method} {address.path.removeprefix(BASE)}")
        if address.path == SETTINGS:
            for key, value in body.get("persistent", {}).items():
                if value is None:
                    self.settings.pop(key, None)
                else:
                    self.settings[key] = (
                        value if isinstance(value, list) else str(value)
                    )
            return {"persistent": self.settings}
        if address.path.startswith(CHANNELS):
            key = address.path.removeprefix(CHANNELS).strip("/")
            return self._channel(method, key or body.get("config_id", ""), body)
        for place, kind in WATCHERS.items():
            if address.path.startswith(place):
                key = address.path.removeprefix(place).strip("/")
                return self._watch(method, kind, key, body)
        parts = address.path.removeprefix(BASE).strip("/").split("/")
        if parts[0] == "logtest" and self.loading:
            self.loading -= 1
            missing = f"The '{body['space']}' environment does not exist."
            error = {"message": missing, "code": "ENGINE_ERROR"}
            return {"message": {"normalization": {"status": "error", "error": error}}}
        if parts[0] == "logtest":
            read = self._read(body)
            found = self._detect(body, read["output"])
            return {"message": {"normalization": read, "detection": found}}
        if parts[0] == "promote":
            if method == "GET":
                space = parse_qs(address.query)["space"][0]
                return {"changes": self._changes(space, self.seen)}
            return self._promote(body["space"], body["changes"])
        if parts[0] == "policy":
            return self._write_policy(body["resource"])
        return self._write(method, parts, body)

    def _index(self, path: str) -> Any:
        kind, action = path.removeprefix("/wazuh-threatintel-").split("/")
        if action == "_refresh":
            for space in SPACES:
                for one in self.live[space] if kind == "*" else [kind]:
                    self.seen[space][one] = copy.deepcopy(self.live[space][one])
            return {}
        hits = [
            {"_source": {"document": document, "space": {"name": space}}}
            for space in SPACES
            for document in self.seen[space][kind].values()
        ]
        return {"hits": {"hits": hits}}

    def _copies(self) -> list[dict[str, Any]]:
        return [
            {
                "_id": copy_of(key, space),
                "_source": {"document": {"id": key}, "space": space},
            }
            for space in SPACES
            for key in self.live[space]["rules"]
        ]

    def _watchers(self, kind: str) -> Any:
        detectors = self.watchers["detector"].items()
        if kind == "detector":
            hits = [{"_id": key, "_source": {kind: body}} for key, body in detectors]
        else:
            hits = [
                {"_id": key, "_source": {"owner": "alerting", **body}}
                for key, body in self.watchers[kind].items()
            ] + [
                {
                    "_id": f"monitor-of-{key}",
                    "_source": {"owner": "security_analytics", "name": body["name"]},
                }
                for key, body in detectors
            ]
        return {"hits": {"hits": copy.deepcopy(hits)}}

    def _watch(self, method: str, kind: str, key: str, body: dict[str, Any]) -> Any:
        held = self.watchers[kind]
        if method == "DELETE":
            del held[key]
            return {"_id": key}
        most = int(self.settings.get(MAXIMUM, MAXIMUM_BY_DEFAULT))
        if method == "POST" and kind == "monitor" and len(held) >= most:
            return self._refuse(f"more than the allowed monitors [{most}]")
        key = key or f"{kind}-{next(self.numbers)}"
        held[key] = {**as_stored(body), "last_update_time": next(self.numbers)}
        self.status = 201 if method == "POST" else 200
        return {"_id": key}

    def _channel(self, method: str, key: str, body: dict[str, Any]) -> Any:
        if method == "GET":
            held = [
                {"config_id": name, "config": {**config, "added": True}}
                for name, config in self.channels.items()
            ]
            return {"config_list": copy.deepcopy(held)}
        servers = {
            config.get("email", {}).get("email_account_id")
            for name, config in self.channels.items()
            if name != key
        }
        if method == "DELETE":
            if key in servers:
                return self._refuse(f"{key} is used by a channel")
            del self.channels[key]
            return {"delete_response_list": {key: "OK"}}
        if method == "POST" and key in self.channels:
            return self._refuse(f"{key} exists", 409)
        server = body["config"].get("email", {}).get("email_account_id")
        if server and server not in self.channels:
            return self._refuse(f"no server {server}")
        kind = body["config"]["config_type"]
        if self.channels.get(key, body["config"])["config_type"] != kind:
            return self._refuse("Config type cannot be changed after creation", 409)
        self.channels[key] = body["config"]
        return {"config_id": key}

    def rules_watched(self) -> set[str]:
        """
        Returns:
            The ids of the rules a detector uses.
        """
        return {
            rule["id"]
            for one in self.watchers["detector"].values()
            for given in one["inputs"]
            for rule in given["detector_input"]["custom_rules"]
        }

    def _write(self, method: str, parts: list[str], body: dict[str, Any]) -> Any:
        kind, held = parts[0], self.live["draft"][parts[0]]
        if method == "DELETE":
            del held[parts[1]]
            if kind == "integrations":
                self.policy("draft")["integrations"].remove(parts[1])
                return {"message": parts[1]}
            for one in self.live["draft"]["integrations"].values():
                if parts[1] in one[kind]:
                    one[kind].remove(parts[1])
            return {"message": parts[1]}
        document = body["resource"]
        if UNKNOWN_HELPER in json.dumps(document):
            return self._refuse(f"Operation builder '{UNKNOWN_HELPER}' not found")
        key = parts[1] if method == "PUT" else f"{kind}-{next(self.numbers)}"
        stamps = {"date": "2026", "modified": "2026"}
        held[key] = {
            **document,
            "id": key,
            "metadata": {**document["metadata"], **stamps},
        }
        if kind == "integrations" and method == "POST":
            held[key] |= {
                "mode": "user-managed",
                "kvdbs": [],
                "rules": [],
                "decoders": [],
            }
            self.policy("draft")["integrations"].append(key)
        elif method == "POST":
            self.live["draft"]["integrations"][body["integration"]][kind].append(key)
        self.status = 201 if method == "POST" else 200
        return {"message": key}

    def _write_policy(self, resource: dict[str, Any]) -> Any:
        held = self.policy("draft")
        if sorted(resource["integrations"]) != sorted(held["integrations"]):
            return self._refuse("Content of 'integrations' cannot be added or removed")
        held.update(resource)
        return {"message": "policy"}

    def _changes(self, space: str, spaces: dict[str, Any]) -> dict[str, list]:
        source, target = spaces[space], spaces[SPACES[SPACES.index(space) + 1]]
        changes: dict[str, list] = {"kvdbs": [], "filters": [], "policy": []}
        for kind in KINDS:
            left, right = source[kind], target[kind]
            changes[kind] = [
                {"id": key, "operation": "remove"} for key in right.keys() - left.keys()
            ] + [
                {"id": key, "operation": "update" if key in right else "add"}
                for key in left
                if left[key] != right.get(key)
            ]
        if source["policies"] != target["policies"]:
            changes["policy"] = [{"id": "policy", "operation": "update"}]
        return changes

    def _promote(self, space: str, changes: dict[str, list]) -> Any:
        source, target = self.live[space], self.live[SPACES[SPACES.index(space) + 1]]
        after = copy.deepcopy(target)
        for kind in KINDS:
            for change in changes[kind]:
                gone = change["operation"] == "remove"
                if gone == (change["id"] in source[kind]):
                    return self._refuse("The promotion does not match the content")
                if gone and space == "test" and change["id"] in self.rules_watched():
                    return self._refuse(f"Rule {change['id']} is used by detectors")
                if gone:
                    del after[kind][change["id"]]
                else:
                    after[kind][change["id"]] = copy.deepcopy(
                        source[kind][change["id"]]
                    )
        after["policies"] = copy.deepcopy(source["policies"])
        for key in after["policies"]["policy"]["integrations"]:
            if key not in after["integrations"]:
                return self._refuse(f"Integration with UUID '{key}' does not exist")
        target.update(after)
        return {"message": "Promotion completed successfully."}

    def _read(self, body: dict[str, Any]) -> dict[str, Any]:
        space = self.live[body["space"]]
        root = space["decoders"][space["policies"]["policy"]["root_decoder"]]
        line, output = json.loads(body["event"]), {}
        for step in root["normalize"]:
            for entry in step["map"]:
                for field, source in entry.items():
                    value = self._value(source, line)
                    *parents, name = field.split(".")
                    into = output
                    for parent in parents:
                        into = into.setdefault(parent, {})
                    if value is not None:
                        into[name] = value
        return {"output": output, "validation": {"valid": True, "errors": []}}

    def _detect(self, body: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        space = self.live[body["space"]]
        matches = []
        for key in space["integrations"][body["integration"]]["rules"]:
            rule = space["rules"][key]
            chosen = rule["detection"][rule["detection"]["condition"]]
            if all(
                self._value(f"$_line.{field}", event) == value
                for field, value in chosen.items()
            ):
                matches.append({"rule": {"title": rule["metadata"]["title"]}})
        return {"matches": matches}

    def _value(self, source: str, line: dict[str, Any]) -> Any:
        if not source.startswith("$_line."):
            return None if source == "delete()" else source
        value: Any = line
        for part in source.removeprefix("$_line.").split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value
