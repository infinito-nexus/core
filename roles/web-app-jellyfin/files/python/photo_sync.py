"""Push directory photos and point SSO accounts at the directory for the apps.

Files:
    state.json: digest of the photo pushed per account, in the working directory.

Environment:
    RBAC_SYNC_MEMBERS_FILE: JSON ``{"@users:<photo attribute>": [members]}`` the
        runner hands over, every account that holds a photo with the photo
        base64-encoded under ``attributes``; a member without ``attributes``
        counts as one without a photo.
    LDAP_PHOTO_ATTRIBUTE: attribute that holds the photo.
    RBAC_SYNC_CONTAINER_BIN, RBAC_SYNC_CID: how to reach the Jellyfin container.
    JELLYFIN_API: Jellyfin's URL inside its container.
    JELLYFIN_API_CLIENT: value of the ``X-Emby-Authorization`` header.
    JELLYFIN_ADMIN_USERNAME, JELLYFIN_ADMIN_PASSWORD: the local administrator.
    JELLYFIN_NATIVE_APPS_OPEN: ``true`` while the native apps may ask the
        directory for a password beside single sign-on, else ``false``.

Output:
    One ``CHANGED <username> native-apps`` line per account that asks the
    directory from now on and one ``CHANGED <username> photo`` line per pushed
    photo, else ``UNCHANGED``.
"""

import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path

STATE_FILE = Path("state.json")
USERS_ROLE = "@users"
TIMEOUT_SECONDS = "60"
SSO_PROVIDER = "Jellyfin.Plugin.SSO_Auth.Api.SSOController"
DIRECTORY_PROVIDER = "Jellyfin.Plugin.LDAP_Auth.LdapAuthenticationProviderPlugin"


def directory_photos(environ):
    """Return ``{username: photo octets}`` of every account that has a photo.

    Args:
        environ: the process environment.
    """
    photo = environ["LDAP_PHOTO_ATTRIBUTE"]
    members = json.loads(
        Path(environ["RBAC_SYNC_MEMBERS_FILE"]).read_text(encoding="utf-8")
    )[f"{USERS_ROLE}:{photo}"]
    encoded = {
        member["username"]: member["attributes"][photo]
        for member in members
        if "attributes" in member
    }
    return {
        username: base64.b64decode(value)
        for username, value in encoded.items()
        if value
    }


def api(environ, run, path, method, body, headers):
    """Return the body of one Jellyfin API answer, requested inside the container.

    Args:
        environ: the process environment.
        run: ``subprocess.run`` or a stand-in.
        path: path below the API URL.
        method: the HTTP method.
        body: the request body, or None.
        headers: the request headers.
    """
    config = [
        f"url = {json.dumps(environ['JELLYFIN_API'] + path)}",
        f"request = {json.dumps(method)}",
        *(
            f"header = {json.dumps(f'{name}: {value}', ensure_ascii=False)}"
            for name, value in headers.items()
        ),
    ]
    if body is not None:
        config.append(f"data-binary = {json.dumps(body, ensure_ascii=False)}")
    argv = [
        environ["RBAC_SYNC_CONTAINER_BIN"],
        "exec",
        "-i",
        environ["RBAC_SYNC_CID"],
        "curl",
        "-sS",
        "-f",
        "--max-time",
        TIMEOUT_SECONDS,
        "-K",
        "-",
    ]
    result = run(
        argv,
        input="\n".join(config) + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"curl exited {result.returncode} on {method} {path}: {result.stderr.strip()}"
        )
    return result.stdout


def open_native_apps(environ, run, users, authorization):
    """
    Args:
        environ: the process environment.
        run: ``subprocess.run`` or a stand-in.
        users: the accounts as ``GET /Users`` returns them.
        authorization: the headers that authorise the administrator.
    """
    lines = []
    for user in sorted(users, key=lambda account: account["Name"]):
        if user["Policy"]["AuthenticationProviderId"] != SSO_PROVIDER:
            continue
        api(
            environ,
            run,
            f"/Users/{user['Id']}/Policy",
            "POST",
            json.dumps(
                {**user["Policy"], "AuthenticationProviderId": DIRECTORY_PROVIDER}
            ),
            {**authorization, "Content-Type": "application/json"},
        )
        lines.append(f"CHANGED {user['Name']} native-apps")
    return lines


def main(environ, run=subprocess.run, state_file=STATE_FILE):
    """Push every changed directory photo, open the native apps, print the result.

    Args:
        environ: the process environment.
        run: ``subprocess.run`` or a stand-in.
        state_file: where the pushed digests are remembered.
    """
    photos = directory_photos(environ)
    pushed = (
        json.loads(state_file.read_text(encoding="utf-8"))
        if state_file.exists()
        else {}
    )
    client = {
        "X-Emby-Authorization": environ["JELLYFIN_API_CLIENT"],
        "Content-Type": "application/json",
    }
    session = json.loads(
        api(
            environ,
            run,
            "/Users/AuthenticateByName",
            "POST",
            json.dumps(
                {
                    "Username": environ["JELLYFIN_ADMIN_USERNAME"],
                    "Pw": environ["JELLYFIN_ADMIN_PASSWORD"],
                }
            ),
            client,
        )
    )
    authorization = {"Authorization": f'MediaBrowser Token="{session["AccessToken"]}"'}
    users = json.loads(api(environ, run, "/Users", "GET", None, authorization))
    accounts = {user["Name"]: user["Id"] for user in users}
    lines = (
        open_native_apps(environ, run, users, authorization)
        if environ["JELLYFIN_NATIVE_APPS_OPEN"] == "true"
        else []
    )
    for username, image in sorted(photos.items()):
        digest = hashlib.sha256(image).hexdigest()
        if username not in accounts or pushed.get(username) == digest:
            continue
        api(
            environ,
            run,
            f"/UserImage?userId={accounts[username]}",
            "POST",
            base64.b64encode(image).decode(),
            {**authorization, "Content-Type": "image/jpeg"},
        )
        pushed[username] = digest
        lines.append(f"CHANGED {username} photo")
    state_file.write_text(json.dumps(pushed, sort_keys=True), encoding="utf-8")
    print("\n".join(lines) or "UNCHANGED")


if __name__ == "__main__":
    main(os.environ)
