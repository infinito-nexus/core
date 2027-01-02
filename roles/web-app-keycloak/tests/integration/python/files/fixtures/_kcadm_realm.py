"""Stand-in for kcadm.sh on a realm whose accounts are kept in a JSON file.

Args:
    STUB_STATE: path of the JSON file with `users` and `calls`.
    STUB_NEW_ID: id of an account the script creates.
    STUB_NEW_PASSWORD_ID: id of the password an account without one gets.
    STUB_REGISTRATION: whether the realm allows self-registration.
    STUB_FAIL_QUERY, STUB_FAIL_LINKS, STUB_FAIL_RESET: refuse the lookup by
        attribute, the listing of linked providers or the new password.
    STUB_NOISE: print a warning of the Java runtime ahead of every answer.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

FAILURES = {
    "STUB_FAIL_QUERY": lambda verb, path, fields: (
        (verb, path) == ("get", ["users"]) and "q" in fields
    ),
    "STUB_FAIL_LINKS": lambda verb, path, fields: (
        (verb, path[2:]) == ("get", ["federated-identity"])
    ),
    "STUB_FAIL_RESET": lambda verb, path, fields: path[2:] == ["reset-password"],
}


def rows(users: list[dict], fields: dict[str, str]) -> list[str]:
    wanted = dict([fields["q"].split(":", 1)]) if "q" in fields else {}
    name = fields["username"]
    exact = fields.get("exact") == "true"
    return [
        ",".join(
            [
                user["id"],
                user["username"],
                user["email"],
                str(user.get("emailVerified", False)).lower(),
            ]
        )
        for user in users
        if (user["username"] == name if exact else name in user["username"])
        and wanted.items() <= user.get("attributes", {}).items()
    ]


def write(user: dict, fields: dict[str, str]) -> None:
    held = user.setdefault("attributes", {})
    for key, value in fields.items():
        group, _, name = key.partition(".")
        if name:
            held[name] = value
        else:
            user[group] = value


def set_password(user: dict) -> None:
    credentials = user.setdefault("credentials", [])
    if not any(held["type"] == "password" for held in credentials):
        credentials.append(
            {"id": os.environ["STUB_NEW_PASSWORD_ID"], "type": "password"}
        )
    user["password"] = json.load(sys.stdin)["value"]


def answer(users: list[dict], args: list[str]) -> list[str]:
    """
    Args:
        users: the accounts of the realm, changed in place.
        args: the arguments kcadm.sh was called with.

    Returns:
        The lines kcadm.sh prints.
    """
    verb, path = args[0], args[1].split("/")
    fields = dict(arg.split("=", 1) for arg in args if "=" in arg)
    if any(
        os.environ.get(name) and hit(verb, path, fields)
        for name, hit in FAILURES.items()
    ):
        raise ConnectionError(f"the realm refuses {verb} {args[1]}")
    if path[0] == "realms":
        return [os.environ["STUB_REGISTRATION"]]
    if len(path) == 1:
        if verb == "get":
            return rows(users, fields)
        users.append({"id": os.environ["STUB_NEW_ID"]})
        write(users[-1], fields)
        return []
    user = next(held for held in users if held["id"] == path[1])
    match verb, path[2:]:
        case "update", []:
            write(user, fields)
        case "update", ["reset-password"]:
            set_password(user)
        case "create", ["logout"]:
            user["sessions"] = 0
        case "get", ["credentials"]:
            return [
                f"{held['id']},{held['type']}" for held in user.get("credentials", [])
            ]
        case "delete", ["credentials", held_id]:
            user["credentials"] = [
                held for held in user["credentials"] if held["id"] != held_id
            ]
        case "get", ["federated-identity"]:
            return user.get("links", [])
        case "delete", ["federated-identity", provider]:
            user["links"].remove(provider)
        case _:
            raise NotImplementedError(f"kcadm.sh {verb} {args[1]}")
    return []


def main() -> int:
    path = Path(os.environ["STUB_STATE"])
    with path.open(encoding="utf-8") as held:
        state = json.load(held)
    args = sys.argv[1:]
    state["calls"].append(args)
    if os.environ.get("STUB_NOISE") and args[0] == "get":
        print("[0.001s][warning][os,thread] Failed to start the native thread")
    try:
        for line in answer(state["users"], args):
            print(line)
    except ConnectionError as refused:
        print(refused, file=sys.stderr)
        return 1
    finally:
        with path.open("w", encoding="utf-8") as held:
            json.dump(state, held)
    return 0


if __name__ == "__main__":
    sys.exit(main())
