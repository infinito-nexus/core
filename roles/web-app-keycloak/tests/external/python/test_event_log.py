"""External: pulls the Keycloak image from its registry and reads the lines a real server writes."""

from __future__ import annotations

import base64
import hashlib
import html
import importlib
import json
import re
import secrets
import subprocess
import tempfile
import time
import unittest
from functools import cached_property
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import (
    BLOCKER,
    NETWORK_FAILURE,
    PULL_SECONDS,
)
from utils.annotations.message import warning
from utils.roles.mapping import ROLE_FILE_META_SERVICES

UNIT = "roles.web-app-keycloak.tests.unit.python"
_realm = importlib.import_module(f"{UNIT}.templates.test_realm_import_json")
_env = importlib.import_module(f"{UNIT}.templates.test_backchannel_tls")
_event_log = importlib.import_module(f"{UNIT}.templates.test_event_log")

REALM = _event_log.REALM
REALM_ID = _event_log.REALM_ID
CONSOLE = _event_log.CONSOLE
ORIGIN = "https://auth.example.test"
CONSOLE_URL = f"{ORIGIN}/admin/{REALM}/console/"
USER_ADDRESS = "203.0.113.5"
ADMIN_ADDRESS = "198.51.100.7"
PASSWORD, WRONG_PASSWORD, CLIENT_SECRET = (
    f"Aa1-{secrets.token_hex(12)}" for _ in range(3)
)
CODE_VERIFIER = secrets.token_urlsafe(48)
CODE_CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(CODE_VERIFIER.encode()).digest())
    .rstrip(b"=")
    .decode()
)
START_SECONDS = 240
LOG_SECONDS = 20
REQUEST_SECONDS = 60


def image() -> str:
    service = _realm.ROLE_SERVICES["keycloak"]
    return f"{service['image']}:{service['version']}"


def pull(reference: str) -> None:
    """
    Args:
        reference: the image to pull; the tests are skipped while its registry
            is out of reach.
    """
    try:
        subprocess.run(
            ["docker", "pull", "--quiet", reference],
            capture_output=True,
            text=True,
            timeout=PULL_SECONDS,
            check=True,
        )
    except subprocess.TimeoutExpired:
        reason = f"no answer within {PULL_SECONDS} s"
    except subprocess.CalledProcessError as error:
        reason = error.stderr.strip()
        if not NETWORK_FAILURE.search(reason):
            raise AssertionError(f"{reference} was not pulled: {reason}") from error
    else:
        return
    warning(
        f"the event log of {reference} stays unread: {reason}",
        title="Keycloak event log",
        file=f"roles/web-app-keycloak/{ROLE_FILE_META_SERVICES}",
    )
    raise unittest.SkipTest(f"{reference} is out of reach")


class Container:
    """
    Args:
        env: the container's environment.
        realm: the realm it imports at its start.
        folder: directory for the files the container reads.
    """

    def __init__(self, env: dict[str, str], realm: dict, folder: Path) -> None:
        reference = image()
        pull(reference)
        variables = folder / "env"
        variables.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
        folder.chmod(0o755)
        (folder / "realm.json").write_text(json.dumps(realm))
        (folder / "realm.json").chmod(0o644)
        run = ["docker", "run", "--detach", "--env-file", str(variables)]
        run += ["--volume", f"{folder}/realm.json:/opt/keycloak/data/import/realm.json"]
        run += ["--publish", "127.0.0.1::8080", reference, "start", "--import-realm"]
        self.name = self._docker(run).stdout.strip()

    @staticmethod
    def _docker(argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(argv, capture_output=True, text=True, check=True)

    @cached_property
    def url(self) -> str:
        port = self._docker(["docker", "port", self.name, "8080"])
        return f"http://{port.stdout.strip()}"

    def log(self) -> str:
        logs = self._docker(["docker", "logs", self.name])
        return logs.stdout + logs.stderr

    def stop(self) -> None:
        self._docker(["docker", "rm", "--force", "--volumes", self.name])


def allow_plain_http(cookies: requests.cookies.RequestsCookieJar) -> None:
    """
    Args:
        cookies: those of Keycloak, which marks them as secure; requests keeps
            such a cookie off plain HTTP.
    """
    for cookie in cookies:
        cookie.secure = False


class Caller:
    """
    Args:
        url: where Keycloak listens.
        address: the client address the proxy reports.
    """

    def __init__(self, url: str, address: str) -> None:
        self.url = url
        self.session = requests.Session()
        self.session.headers.update(
            {"X-Forwarded-For": address, "X-Forwarded-Proto": "https"}
        )

    def call(self, method: str, path: str, ok: int, **kwargs) -> requests.Response:
        """
        Args:
            method: HTTP method.
            path: path on the server.
            ok: the status it has to answer.
            kwargs: arguments of ``requests.Session.request``.
        """
        answer = self.session.request(
            method,
            f"{self.url}{path}",
            timeout=REQUEST_SECONDS,
            allow_redirects=False,
            **kwargs,
        )
        allow_plain_http(self.session.cookies)
        if answer.status_code != ok:
            raise AssertionError(
                f"{method} {path} answered {answer.status_code}: {answer.text[:200]}"
            )
        return answer

    def grant(
        self, realm: str, client: str, login: dict[str, str], ok: int
    ) -> dict[str, str]:
        """
        Args:
            realm: the realm to sign in to.
            client: the client that asks.
            login: ``username`` and ``password``.
            ok: the status the token endpoint has to answer.

        Returns:
            The answer of the token endpoint.
        """
        form = {"grant_type": "password", "client_id": client, **login}
        path = f"/realms/{realm}/protocol/openid-connect/token"
        return self.call("POST", path, ok, data=form).json()

    def sign_in(
        self, client: str, redirect: str, login: dict[str, str], ok: int
    ) -> requests.Response:
        """
        Args:
            client: the client whose login page is used.
            redirect: where that client takes the code.
            login: ``username`` and ``password`` for the login form.
            ok: the status the sent form has to answer: 302 with the code, 200
                with the form again for a wrong password.

        Returns:
            The answer to the sent form.
        """
        query = {
            "client_id": client,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": "openid",
            "code_challenge": CODE_CHALLENGE,
            "code_challenge_method": "S256",
        }
        path = f"/realms/{REALM}/protocol/openid-connect/auth"
        page = self.call("GET", path, 200, params=query).text
        action = re.search(r'<form[^>]*action="([^"]+)"', page).group(1)
        target = urlsplit(html.unescape(action))
        return self.call("POST", f"{target.path}?{target.query}", ok, data=login)


def cause_events(url: str) -> dict[str, object]:
    """
    Args:
        url: where Keycloak listens.

    Returns:
        The ids of the ``user`` and the ``client``, the ``tokens`` Keycloak
        issued and the ``types`` of events the server names.
    """
    admin = Caller(url, ADMIN_ADDRESS)
    bootstrap = {"username": "bootstrap", "password": "bootstrap-value"}
    token = admin.grant("master", "admin-cli", bootstrap, 200)["access_token"]
    admin.session.headers["Authorization"] = f"Bearer {token}"
    base = f"/admin/realms/{REALM}"
    alice = {
        "username": "alice",
        "enabled": True,
        "email": "alice@example.com",
        "emailVerified": True,
        "firstName": "Alice",
        "lastName": "Example",
        "credentials": [{"type": "password", "value": PASSWORD}],
    }
    created = admin.call("POST", f"{base}/users", 201, json=alice)
    user = created.headers["Location"].rsplit("/", 1)[-1]
    query = {"clientId": REALM}
    (shared,) = admin.call("GET", f"{base}/clients", 200, params=query).json()
    secret = admin.call("GET", f"{base}/clients/{shared['id']}/client-secret", 200)
    redirect = shared["redirectUris"][0].replace("*", "")
    login = {"username": "alice", "password": PASSWORD}
    person = Caller(url, USER_ADDRESS)
    person.sign_in(REALM, redirect, {**login, "password": WRONG_PASSWORD}, 200)
    signed_in = person.sign_in(REALM, redirect, login, 302).headers["Location"]
    exchange = {
        "grant_type": "authorization_code",
        "client_id": REALM,
        "client_secret": secret.json()["value"],
        "code": parse_qs(urlsplit(signed_in).query)["code"][0],
        "redirect_uri": redirect,
        "code_verifier": CODE_VERIFIER,
    }
    path = f"/realms/{REALM}/protocol/openid-connect/token"
    own = person.call("POST", path, 200, data=exchange).json()["access_token"]
    Caller(url, USER_ADDRESS).sign_in(CONSOLE, CONSOLE_URL, login, 302)
    admin.call("POST", f"{base}/roles", 201, json={"name": "auditor"})
    role = admin.call("GET", f"{base}/roles/auditor", 200).json()
    mapping = f"{base}/users/{user}/role-mappings/realm"
    admin.call("POST", mapping, 204, json=[role])
    admin.call("POST", f"{base}/users/{user}/impersonation", 200)
    changed = {**shared, "secret": CLIENT_SECRET}
    admin.call("PUT", f"{base}/clients/{shared['id']}", 204, json=changed)
    enums = admin.call("GET", "/admin/serverinfo", 200).json()["enums"]
    return {
        "user": user,
        "client": shared["id"],
        "tokens": [token, own],
        "types": {n for n in enums["eventType"] if not n.endswith("_ERROR")},
    }


@unittest.skipIf(BLOCKER, BLOCKER)
class TestEventLogOfTheRealServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        realm = json.loads(
            _realm.render([], overrides={"KEYCLOAK_LDAP_ENABLED": False})
        )
        realm["id"] = REALM_ID
        variables = _event_log.event_log_variables(
            realm, REALM_ID, sign_in_clients=[CONSOLE]
        )
        env = _env.render_env(False, False, variables)
        env = {k: v for k, v in env.items() if not k.startswith("KC_DB")}
        env.update(KC_DB="dev-file", KC_HOSTNAME=ORIGIN)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        server = Container(env, realm, Path(folder.name))
        cls.addClassCleanup(server.stop)
        cls._wait(lambda: cls._answers(server.url), START_SECONDS, "Keycloak")
        cls.caused = cause_events(server.url)
        last = f'resourcePath="clients/{cls.caused["client"]}"'
        cls._wait(lambda: last in server.log(), LOG_SECONDS, "the client change")
        cls.log = server.log()
        cls.events = [
            dict(re.findall(r'(\w+)="([^"]*)"', line))
            for line in cls.log.split("\n")
            if "[org.keycloak.events]" in line
        ]

    @staticmethod
    def _answers(url: str) -> bool:
        try:
            return requests.get(f"{url}/realms/{REALM}", timeout=5).ok
        except requests.RequestException:
            return False

    @staticmethod
    def _wait(ready, seconds: int, what: str) -> None:
        end = time.monotonic() + seconds
        while not ready():
            if time.monotonic() > end:
                raise AssertionError(f"{what} did not show up within {seconds} s")
            time.sleep(1)

    def found(self, **fields: str) -> list[dict[str, str]]:
        """
        Args:
            fields: field names and their values.

        Returns:
            The logged events that hold every one of them.
        """
        return [e for e in self.events if fields.items() <= e.items()]

    def test_a_failed_sign_in_names_account_app_and_address(self) -> None:
        (event,) = self.found(type="LOGIN_ERROR")
        self.assertEqual(
            (event["username"], event["userId"], event["clientId"], event["ipAddress"]),
            ("alice", self.caused["user"], REALM, USER_ADDRESS),
        )

    def test_a_role_grant_names_admin_account_and_address(self) -> None:
        (event,) = self.found(resourceType="REALM_ROLE_MAPPING")
        (admin,) = {e["userId"] for e in self.found(type="LOGIN", username="bootstrap")}
        self.assertEqual(
            (event["operationType"], event["userId"], event["ipAddress"]),
            ("CREATE", admin, ADMIN_ADDRESS),
        )
        self.assertEqual(
            event["resourcePath"], f"users/{self.caused['user']}/role-mappings/realm"
        )

    def test_an_impersonation_names_the_account_the_admin_and_the_address(self) -> None:
        (event,) = self.found(type="IMPERSONATE")
        self.assertEqual(
            (event["userId"], event["impersonator"], event["ipAddress"]),
            (self.caused["user"], "bootstrap", ADMIN_ADDRESS),
        )

    def test_of_the_users_sign_ins_only_the_console_one_is_logged(self) -> None:
        events = self.found(realmName=REALM, username="alice")
        self.assertEqual(
            [(e["type"], e["clientId"]) for e in events],
            [("LOGIN_ERROR", REALM), ("LOGIN", CONSOLE)],
        )

    def test_no_line_holds_a_password_a_secret_or_a_token(self) -> None:
        planted = [PASSWORD, WRONG_PASSWORD, CLIENT_SECRET, *self.caused["tokens"]]
        self.assertTrue(all(planted))
        self.assertEqual([p for p in planted if p in self.log], [])

    def test_the_role_knows_every_event_type_of_the_server(self) -> None:
        self.assertEqual(
            set(_realm.ROLE_VARS["KEYCLOAK_EVENT_TYPES"]), self.caused["types"]
        )


if __name__ == "__main__":
    unittest.main()
