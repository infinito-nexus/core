from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import TYPE_CHECKING
from urllib.parse import quote, urljoin, urlsplit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

HERE = "127.0.0.1"
PORTS = (80, 443)
SECONDS = 20
REDIRECTS = 10
LINKS = 3
UNAUTHORIZED = 401
BASIC = "basic"
NO_ANSWER = "the application does not answer on this host"
NO_FORM = "no page of the application holds a sign-in form without a script"
UNCLEAR = "the answer does not show that the password was refused"

_SIGN_IN = re.compile(r"log[-_ ]?in|sign[-_ ]?in|anmeld", re.IGNORECASE)
_WRITTEN = ("text", "email", "tel")


@dataclass
class Form:
    """
    Args:
        action: where it is sent, relative to its page.
        fields: type, name and value of each input.
    """

    action: str
    fields: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def asks_for_password(self) -> bool:
        return any(kind == "password" for kind, _, _ in self.fields)

    def filled(self, account: str, password: str) -> list[tuple[str, str]]:
        """
        Args:
            account: the name of an account.
            password: its password.

        Returns:
            Name and value of each input. The first one a person writes into
            gets the account, as an address where one is asked for.
        """
        given, named = [], False
        for kind, name, value in self.fields:
            if not name:
                continue
            text = value
            if kind == "password":
                text = password
            elif kind in _WRITTEN and not named:
                named = True
                text = f"{account}@example.org" if kind == "email" else account
            given.append((name, text))
        return given


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[Form] = []
        self.links: list[str] = []
        self.address = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        if tag == "form":
            self.forms.append(Form(given.get("action", "")))
        elif tag == "input" and self.forms:
            kind = given.get("type", "text").lower()
            if kind not in ("checkbox", "radio", "button", "file", "image"):
                self.forms[-1].fields.append(
                    (kind, given.get("name", ""), given.get("value", ""))
                )
        elif tag == "a":
            self.address = given.get("href", "")
            if _SIGN_IN.search(self.address):
                self.links.append(self.address)

    def handle_data(self, data: str) -> None:
        if self.address and _SIGN_IN.search(data):
            self.links.append(self.address)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.address = ""


@dataclass(frozen=True)
class Page:
    """
    Args:
        url: its address after every redirect.
        status: the status of the answer, 0 for none.
        asked: the way of the sign-in the answer asks for in its header.
        text: its content.
    """

    url: str
    status: int
    asked: str
    text: str

    def read(self) -> _Reader:
        reader = _Reader()
        reader.feed(self.text)
        return reader

    @property
    def form(self) -> Form | None:
        return next((one for one in self.read().forms if one.asks_for_password), None)

    @property
    def links(self) -> list[str]:
        found = dict.fromkeys(urljoin(self.url, link) for link in self.read().links)
        return [link for link in found if link.startswith("http")][:LINKS]

    @property
    def refuses(self) -> bool:
        return self.status == UNAUTHORIZED or self.form is not None


class Browser:
    """A visitor on the host itself: every name it asks for leads to the host.

    Args:
        folder: where it keeps its cookies.
        run: starts a command.
    """

    def __init__(
        self,
        folder: Path,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.cookies = folder / "cookies"
        self.body = folder / "body"
        self.run = run

    def load(self, url: str, *more: str) -> Page:
        """
        Args:
            url: a page.
            more: further arguments of curl.

        Returns:
            What the host answers in the end.
        """
        self.body.write_text("", encoding="utf-8")
        led = [
            word
            for port in PORTS
            for word in ("--connect-to", f":{port}:{HERE}:{port}")
        ]
        done = self.run(
            [
                *("curl", "--silent", "--location"),
                *("--max-redirs", str(REDIRECTS), "--max-time", str(SECONDS)),
                *led,
                *("--cookie", str(self.cookies), "--cookie-jar", str(self.cookies)),
                *("--output", str(self.body)),
                *(
                    "--write-out",
                    "%{http_code} %{url_effective}\n%header{www-authenticate}",
                ),
                *more,
                url,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            return Page(url, 0, "", "")
        said, _, asked = done.stdout.partition("\n")
        status, _, last = said.partition(" ")
        with self.body.open(encoding="utf-8", errors="replace") as held:
            return Page(last, int(status), asked.strip().lower(), held.read())

    def submit(self, page: Page, form: Form, account: str, password: str) -> Page:
        """
        Args:
            page: the page that holds the form.
            form: its sign-in form.
            account: the name of an account.
            password: its password.

        Returns:
            What the host answers in the end.
        """
        parts = urlsplit(page.url)
        fields: Sequence[str] = [
            word
            for name, value in form.filled(account, password)
            for word in ("--data-urlencode", f"{quote(name)}={value}")
        ]
        origin = f"Origin: {parts.scheme}://{parts.netloc}"
        target = urljoin(page.url, form.action)
        return self.load(target, "--referer", page.url, "--header", origin, *fields)


def give_wrong_password(browser: Browser, url: str, account: str, password: str) -> str:
    """
    Args:
        browser: a visitor nobody knows yet.
        url: the first page of an application.
        account: a name nobody has.
        password: a password nobody has.

    Returns:
        Empty when the application refused the sign-in, else why nothing is
        known about it.
    """
    start = browser.load(url)
    if not start.status:
        return NO_ANSWER
    if start.asked.startswith(BASIC):
        answer = browser.load(url, "--user", f"{account}:{password}")
        return "" if answer.refuses else UNCLEAR
    page = start
    links = iter(start.links)
    while page.form is None:
        following = next(links, None)
        if following is None:
            return NO_FORM
        page = browser.load(following)
    answer = browser.submit(page, page.form, account, password)
    return "" if answer.refuses else UNCLEAR
