"""A crowd of visitors slows down neither git, feeds nor a signed-in person.

Env:
    GITEA_TEST_URLS            base URLs of the site, one per network
    GITEA_TEST_BASIC_AUTH_B64  ``name:password`` of the administrator, base64
    GITEA_TEST_CA_FILE         CA that signs the site, empty for a public one
    GITEA_TEST_EMAIL_DOMAIN    domain of the address of the probe account
    GITEA_TEST_RULES           ``lookup('crawlers', 'web-app-gitea')`` as JSON
    TOR_SOCKS                  SOCKS proxy for the onion, host:port
    ONION_SUFFIX               host suffix of the Tor network
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import secrets
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlsplit

REPOSITORY = "probe"
VISITORS_ABOVE_THE_LIMIT = 90
VISITS_PER_ADDRESS = 5
FIRST_ADDRESS = ipaddress.IPv4Address("127.1.0.1")
PORTS = {"http": 80, "https": 443}
AT_ONCE = 16
FEEDS = ("/{owner}.rss", "/{owner}/{name}.atom", "/{owner}/{name}/releases.rss")
SEARCH_ENGINE = (
    "User-Agent: Mozilla/5.0 (compatible; Googlebot/2.1; "
    "+http://www.google.com/bot.html)"
)
QUESTIONS = ("/.well-known/webfinger?resource=acct:{owner}@{host}", "/api/healthz")
CIRCUIT = threading.local()


class Answer(NamedTuple):
    status: int
    location: str
    seconds: float
    body: str


class Site:
    """One address of the site on one network.

    Args:
        url: its base URL.
    """

    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/")
        self.host = urlsplit(self.url).hostname or ""
        self.onion = self.host.endswith(os.environ["ONION_SUFFIX"])
        self.ca_file = "" if self.onion else os.environ["GITEA_TEST_CA_FILE"]

    def proxy(self, *, renew: bool) -> str:
        """
        Args:
            renew: whether to leave the circuit this thread used before.

        Returns:
            The proxy of an onion address, one Tor circuit per thread; empty for
            any other address.
        """
        if not self.onion:
            return ""
        if renew or not hasattr(CIRCUIT, "key"):
            CIRCUIT.key = secrets.token_hex(8)
        return f"socks5h://{CIRCUIT.key}:{CIRCUIT.key}@{os.environ['TOR_SOCKS']}"

    def is_on_this_host(self) -> bool:
        """
        Returns:
            Whether a visit can come from any loopback address.
        """
        if self.onion:
            return False
        address = urlsplit(self.url)
        target = (self.host, address.port or PORTS[address.scheme])
        try:
            socket.create_connection(target, 5, (str(FIRST_ADDRESS), 0)).close()
        except OSError:
            return False
        return True

    def _send(self, lines: list[str]) -> subprocess.CompletedProcess:
        """
        Args:
            lines: the curl config without the proxy.

        Returns:
            What curl did; a request that never left its onion circuit went out
            once more over a new one.
        """
        for renew in (False, True):
            proxy = self.proxy(renew=renew)
            route = [f"proxy = {json.dumps(proxy)}"] if proxy else []
            done = subprocess.run(
                [
                    "curl",
                    "--config",
                    "-",
                    "--silent",
                    "--show-error",
                    "--max-time",
                    "60",
                    "--write-out",
                    "\n%{http_code} %{time_total} %{redirect_url}",
                ],
                input="\n".join(lines + route).encode(),
                capture_output=True,
                check=False,
            )
            if not self.onion or b"Connection timed out" not in done.stderr:
                break
        return done

    def fetch(
        self,
        path: str,
        headers: tuple[str, ...] = (),
        method: str = "GET",
        data: dict | None = None,
        sender: str = "",
    ) -> Answer:
        """
        Args:
            path: what to ask for, with its query.
            headers: header lines; they reach curl over stdin and stay out of
                the process list.
            method: the HTTP method.
            data: a JSON body.
            sender: the loopback address to come from; empty for the usual one.

        Returns:
            The first answer, no redirect followed.
        """
        options = {
            "url": f"{self.url}{path}",
            "request": method,
            "cacert": self.ca_file,
            "data": "" if data is None else json.dumps(data),
            "interface": sender,
        }
        lines = [
            f"{name} = {json.dumps(text)}" for name, text in options.items() if text
        ]
        lines += [f"header = {json.dumps(line)}" for line in headers]
        if data is not None:
            lines.append('header = "Content-Type: application/json"')
        if sender:
            lines.append("ipv4")
        done = self._send(lines)
        if done.returncode:
            raise SystemExit(f"FAIL: {self.host}{path}: {done.stderr.decode().strip()}")
        body, _, tail = done.stdout.decode(errors="replace").rpartition("\n")
        status, seconds, location = tail.split(" ", 2)
        return Answer(int(status), location, float(seconds), body)


def expect(holds: bool, claim: str) -> None:
    if not holds:
        raise SystemExit(f"FAIL: {claim}")
    print(f"OK: {claim}")


def git(site: Site, command: str, *arguments: str, store: str = "") -> str:
    """
    Args:
        site: the address git talks to.
        command: the git command.
        arguments: its arguments.
        store: a credential file; without one git knows no credential.

    Returns:
        Why git failed, empty when it did not.
    """
    options = {
        "http.proxy": site.proxy(renew=False),
        "http.sslCAInfo": site.ca_file,
        "credential.helper": f"store --file={store}" if store else "",
    }
    done = subprocess.run(
        [
            "git",
            *(
                part
                for name, value in options.items()
                if value
                for part in ("-c", f"{name}={value}")
            ),
            command,
            *arguments,
        ],
        env={
            **{
                name: value
                for name, value in os.environ.items()
                if name != "GITEA_TEST_BASIC_AUTH_B64"
            },
            "GIT_TERMINAL_PROMPT": "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return f" {done.stderr.strip()[-200:]}" if done.returncode else ""


def machines(site: Site, owner: str) -> None:
    """
    Args:
        site: the address to ask.
        owner: the account that owns the public probe repository.
    """
    with tempfile.TemporaryDirectory(prefix="gitea-clone-") as folder:
        fault = git(site, "clone", f"{site.url}/{owner}/{REPOSITORY}.git", folder)
        cloned = Path(folder, "README.md").exists()
    expect(cloned, f"{site.host}: git clones without a sign-in{fault}")
    names = {"owner": owner, "name": REPOSITORY, "host": site.host}
    for path in (feed.format(**names) for feed in FEEDS):
        feed = site.fetch(path)
        expect(
            feed.status == 200 and "<?xml" in feed.body[:100],
            f"{site.host}: {path} is a feed ({feed.status})",
        )
    for path in (question.format(**names) for question in QUESTIONS):
        answer = site.fetch(path)
        expect(
            answer.status in (200, 404),
            f"{site.host}: Gitea itself answers {path} ({answer.status})",
        )


def crowd_of(site: Site, limit: dict) -> list[str]:
    """
    Args:
        site: the address the crowd comes to.
        limit: the limit of its pages.

    Returns:
        The address each visitor comes from: first one address with more visits
        than its share, then many with few visits each. Without a loopback
        address to come from they are all the same one.
    """
    alone = int(limit["each"]["burst"]) + VISITORS_ABOVE_THE_LIMIT
    others = range(limit["burst"] + VISITORS_ABOVE_THE_LIMIT)
    if not site.is_on_this_host():
        return [""] * (alone + len(others))
    return [""] * alone + [
        str(FIRST_ADDRESS + number // VISITS_PER_ADDRESS) for number in others
    ]


def expect_protected(
    senders: list[str], answers: list[Answer], elapsed: float, rules: dict
) -> None:
    """
    Args:
        senders: the address each visitor came from.
        answers: what the visitors got, in the same order.
        elapsed: seconds all of them took together.
        rules: the protection of the application.
    """
    count = len(answers)
    if rules["check"]["enabled"]:
        checked = sum(rules["check"]["page"] in answer.location for answer in answers)
        expect(checked == count, f"{checked} of {count} visitors meet the check page")
        return
    limit = rules["limit"]["pages"]
    allowed, allowed_each = (
        bound["burst"] + bound["rate"] * elapsed + 1 for bound in (limit, limit["each"])
    )
    passed = Counter(
        sender
        for sender, answer in zip(senders, answers, strict=True)
        if answer.status == 200
    )
    passes = sum(passed.values())
    turned_away = sum(answer.status == 429 for answer in answers)
    expect(
        0 < passes <= allowed and passes + turned_away == count,
        f"{passes} of {count} visitors from {len(set(senders))} addresses pass in "
        f"{elapsed:.1f} s, at most {allowed:.0f} may, {turned_away} read that the "
        "site is busy",
    )
    most = max(passed.values())
    expect(
        most <= allowed_each,
        f"no address passes more than {most} times, at most {allowed_each:.0f} may",
    )
    with_shares_alone = sum(
        min(visits, allowed_each) for visits in Counter(senders).values()
    )
    if passes <= allowed_each or with_shares_alone <= allowed:
        print(
            "SKIP: this run does not tell whether a common limit holds, because the "
            "proxy sees one address or the limit lets a crowd of this size in"
        )


def pages_during(
    site: Site, page: str, person: tuple[str, ...], visitors: list[Future]
) -> list[Answer]:
    """
    Args:
        site: the address to ask.
        page: the page the signed-in person reads.
        person: the header lines of that person.
        visitors: the visits to outlast.

    Returns:
        The answers the person gets, one after the other, until all are done.
    """
    answers = [site.fetch(page, person)]
    while not all(visitor.done() for visitor in visitors):
        answers.append(site.fetch(page, person))
    return answers


def crowd(site: Site, page: str, person: tuple[str, ...], rules: dict) -> None:
    """
    Args:
        site: the address the crowd comes to.
        page: the page it reads.
        person: the header lines of a signed-in person.
        rules: the protection of the application.
    """
    forged = (
        lambda: (),
        lambda: (f"Cookie: {rules['session']['cookies'][0]}={secrets.token_hex(8)}",),
        lambda: (f"Authorization: token {secrets.token_hex(20)}",),
        lambda: (SEARCH_ENGINE,),
    )
    senders = crowd_of(site, rules["limit"]["pages"])
    quiet = [site.fetch(page, person) for _ in range(5)]
    start = time.monotonic()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        visitors = [
            pool.submit(site.fetch, page, forged[number % len(forged)](), sender=sender)
            for number, sender in enumerate(senders)
        ]
        filling, busy = (
            pages_during(site, page, person, some)
            for some in (visitors[:-VISITORS_ABOVE_THE_LIMIT], visitors)
        )
    elapsed = time.monotonic() - start
    answers = [visitor.result() for visitor in visitors]
    expect_protected(senders, answers, elapsed, rules)
    expect(
        all(answer.status == 200 for answer in quiet + filling + busy),
        f"the signed-in person gets each of {len(filling + busy)} pages in the crowd",
    )
    before, during = (
        statistics.median(answer.seconds for answer in answers)
        for answers in (quiet, busy)
    )
    expect(
        during <= 3 * before + 0.5,
        f"a page takes the signed-in person {during:.2f} s once the crowd has used "
        f"up the reserve, {before:.2f} s without a crowd",
    )


def signed_in_git(site: Site, repository: str, rules: dict) -> None:
    """
    Args:
        site: the address the crowd comes to.
        repository: path of a public repository.
        rules: the protection of the application.
    """
    count = int(rules["limit"]["machines"]["each"]["burst"]) + VISITORS_ABOVE_THE_LIMIT
    first_request = f"{repository}.git/info/refs?service=git-upload-pack"
    with ThreadPoolExecutor(AT_ONCE) as pool:
        answers = list(pool.map(site.fetch, [first_request] * count))
    asked = sum(answer.status == 401 for answer in answers)
    expect(asked > 0, f"git of {asked} of {count} visitors reads that it may sign in")
    name, _, password = (
        base64.b64decode(os.environ["GITEA_TEST_BASIC_AUTH_B64"])
        .decode()
        .partition(":")
    )
    scheme, _, address = site.url.partition("://")
    with tempfile.TemporaryDirectory(prefix="gitea-git-") as folder:
        store = Path(folder, "credentials")
        store.touch(0o600)
        store.write_text(
            f"{scheme}://{quote(name, safe='')}:{quote(password, safe='')}@{address}\n",
            encoding="utf-8",
        )
        fault = git(site, "ls-remote", f"{site.url}{repository}.git", store=str(store))
    expect(not fault, f"git with a password gets through that crowd{fault}")


def main() -> None:
    rules = json.loads(os.environ["GITEA_TEST_RULES"])
    sites = [Site(url) for url in os.environ["GITEA_TEST_URLS"].split()]
    person = (f"Authorization: Basic {os.environ['GITEA_TEST_BASIC_AUTH_B64']}",)
    owner = f"infinito-crawlers-{secrets.token_hex(4)}"
    password = base64.urlsafe_b64encode(secrets.token_bytes(18)).decode() + "Aa1!"
    account = {
        "username": owner,
        "email": f"{owner}@{os.environ['GITEA_TEST_EMAIL_DOMAIN']}",
        "password": password,
        "must_change_password": False,
        "send_notify": False,
    }
    repository = {"name": REPOSITORY, "private": False, "auto_init": True}
    try:
        for path, data in (
            ("/api/v1/admin/users", account),
            (f"/api/v1/admin/users/{owner}/repos", repository),
        ):
            made = sites[0].fetch(path, person, "POST", data)
            if made.status != 201:
                raise SystemExit(f"FAIL: {path} answers {made.status}: {made.body}")
        busiest = next((site for site in sites if not site.onion), sites[0])
        page = f"/{owner}/{REPOSITORY}"
        if rules["active"]:
            crowd(busiest, page, person, rules)
        else:
            print("SKIP: the inventory switches the crawler protection off")
        for site in sites:
            machines(site, owner)
        if rules["active"] and rules["limit"]["enabled"]:
            signed_in_git(busiest, page, rules)
    finally:
        sites[0].fetch(f"/api/v1/admin/users/{owner}?purge=true", person, "DELETE")


if __name__ == "__main__":
    sys.exit(main())
