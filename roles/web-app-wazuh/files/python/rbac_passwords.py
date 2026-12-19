import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

from wazuh.rbac.orm import AuthenticationManager, TokenManager


def authenticates(username, password):
    credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
    try:
        with urllib.request.urlopen(
            urllib.request.Request(
                "https://localhost:55000/security/user/authenticate",
                method="POST",
                headers={"Authorization": f"Basic {credentials}"},
            ),
            context=ssl.create_default_context(cafile=os.environ["WAZUH_API_CA"]),
        ):
            return True
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return False
        raise RuntimeError(
            f"POST /security/user/authenticate as {username} answered HTTP "
            f"{error.code}: {error.read().decode()}"
        ) from error


def revoke(user_id):
    with TokenManager() as tokens:
        tokens.add_user_roles_rules(users={user_id})


def store(username, password):
    with AuthenticationManager() as auth:
        user = auth.get_user(username)
    if not user:
        raise RuntimeError(f"Wazuh API user {username} is missing from rbac.db")
    revoke(user["id"])
    with AuthenticationManager() as auth:
        if not auth.update_user(user["id"], password):
            raise RuntimeError(f"rbac.db refused the new password of {username}")
    revoke(user["id"])


def main():
    changed = False
    for username, password in json.loads(os.environ["WAZUH_API_USERS"]).items():
        if authenticates(username, password):
            continue
        store(username, password)
        if not authenticates(username, password):
            sys.exit(
                f"Wazuh API user {username} still answers HTTP 401 after its "
                "stored password was replaced with the inventory password"
            )
        changed = True
    print("CHANGED" if changed else "OK")


if __name__ == "__main__":
    main()
