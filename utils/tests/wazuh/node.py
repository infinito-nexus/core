"""Raise what Wazuh has to see on this host, and read what the host logged.

Usage::

    python3 -m utils.tests.wazuh.node act|collect|findings < REQUEST_JSON

REQUEST_JSON:
    The ``seconds`` it may take, for ``act`` an ``account`` and a ``password``
    nobody has and the applications that come ``first``, for ``collect`` the ``since`` that ``act`` returned, the probes
    per application it has to find (``wanted``) and those another test may have
    raised (``hoped``), for ``findings`` ``since`` and the ``applications``.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.reachability import TOR, is_network
from utils.roles.applications.wazuh.monitoring import WATCHER, read_role
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES
from utils.tests.wazuh import (
    PROBE_ATTACK,
    PROBE_CVE,
    PROBE_LOGIN,
    PROBE_REQUEST,
    PROBE_SHELL,
)
from utils.tests.wazuh.findings import findings_query, found_titles
from utils.tests.wazuh.relay import (
    PROXY,
    ROLE,
    declared_agent,
    filter_settings,
    load_program,
    shared_logging,
)
from utils.tests.wazuh.sign_in import HERE, NO_ANSWER, Browser, give_wrong_password

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping

ROLES_DIR = PROJECT_ROOT / "roles"
HOST_NAMES = Path("/etc/nginx/conf.d/access_log_fields.conf")
ATTACK = "?id=1%27%20OR%20%271%27%3D%271"
NO_SHELL = "no container of the application has a shell"
NO_TIME = "the time of the probes was over before its turn"
STAND_IN = {
    "kind": "container",
    "suppressed": False,
    "severity": "CRITICAL",
    "id": "CVE-0000-0000",
    "package": "stand-in",
    "installed_version": "1",
    "fixed_version": "2",
}
FULL = "full"
PAUSE = 5
CERTIFICATES = {
    "--cacert": "root_ca_pem",
    "--cert": "admin_cert_pem",
    "--key": "admin_key_pem",
}

_HOSTS = re.compile(r"map \$server_name \$infinito_app \{(.*?)\n\}", re.DOTALL)
_HOST = re.compile(r'"([^"]+)" "([^"]+)";')


def run(*argv: str, given: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, input=given, capture_output=True, text=True, errors="replace", check=False
    )


def host_names(path: Path = HOST_NAMES) -> dict[str, str]:
    """
    Args:
        path: the table the front proxy names the application of a host with.

    Returns:
        The application of each host name, empty without a front proxy.
    """
    text = read_text(str(path)) if path.is_file() else ""
    return {
        name: application
        for table in _HOSTS.findall(text)
        for name, application in _HOST.findall(table)
    }


def message_of(entry: Mapping[str, Any]) -> str:
    """
    Args:
        entry: a line of ``journalctl --output=json``.

    Returns:
        Its message, which is a list of bytes when it is no plain text.
    """
    message = entry.get("MESSAGE") or ""
    if isinstance(message, list):
        return bytes(message).decode("utf-8", "replace")
    return message


class Host:
    """
    Args:
        run: starts a command.
        names: the application of each host name.
    """

    def __init__(
        self,
        run: Callable[..., subprocess.CompletedProcess[str]] = run,
        names: Mapping[str, str] | None = None,
    ) -> None:
        self.run = run
        self.names = host_names() if names is None else names
        self.label = shared_logging()["DOCKER_LOG_LABEL"]
        self.relay = load_program("relay")
        self.filter = self.relay.Filter(
            {**filter_settings(self.names), "profile": FULL}
        )

    def containers(self, *chosen: str) -> dict[str, list[tuple[str, str]]]:
        """
        Args:
            chosen: further arguments of the listing.

        Returns:
            Id and image of the running containers of each application.
        """
        form = f'{{{{.ID}}}}\t{{{{.Image}}}}\t{{{{.Label "{self.label}"}}}}'
        found: dict[str, list[tuple[str, str]]] = {}
        listed = self.run("container", "ps", "--format", form, *chosen)
        for line in listed.stdout.splitlines():
            key, image, application = line.split("\t")
            if application:
                found.setdefault(application, []).append((key, image))
        return found

    def address(self, application: str) -> str:
        """
        Args:
            application: an application.

        Returns:
            The address of its first host name, empty when it has none. One
            of the Tor network comes last, because its visitors have no address.
        """
        names = [name for name, owner in self.names.items() if owner == application]
        name = min(names, key=lambda one: is_network(one, TOR), default="")
        return name and f"https://{name}/"

    def act(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """
        Args:
            request: the object of the standard input.

        Returns:
            Since when to look (``since``), and per application and probe why it
            was not raised, empty for one that was (``raised``). Those the
            deploy is about (``first``) come first.
        """
        since = time.time()
        due = time.monotonic() + request["seconds"]
        containers = self.containers()
        raised: dict[str, dict[str, str]] = {}
        first = set(request["first"])
        for application in sorted(
            containers.keys() | set(self.names.values()),
            key=lambda name: (name not in first, name),
        ):
            role = ROLES_DIR / application
            if application == WATCHER or not (role / "meta").is_dir():
                continue
            probes = read_role(role).probes
            if time.monotonic() > due:
                missed = (PROBE_REQUEST, *probes)
                raised[application] = dict.fromkeys(missed, NO_TIME)
                continue
            said = raised.setdefault(application, {PROBE_REQUEST: ""})
            url = self.address(application)
            if url:
                said |= self._visit(url, probes, request)
            if application in containers:
                said[PROBE_SHELL] = self._open_shell(containers[application])
                said[PROBE_CVE] = ""
        return {"since": since, "raised": raised}

    def _visit(
        self, url: str, probes: Iterable[str], request: Mapping[str, Any]
    ) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as folder:
            browser = Browser(Path(folder), self.run_curl)
            answers = {
                PROBE_REQUEST: browser.load(url),
                PROBE_ATTACK: browser.load(url + ATTACK),
            }
            said = {
                probe: "" if page.status else NO_ANSWER
                for probe, page in answers.items()
            }
        if PROBE_LOGIN in probes:
            with tempfile.TemporaryDirectory() as folder:
                browser = Browser(Path(folder), self.run_curl)
                said[PROBE_LOGIN] = give_wrong_password(
                    browser, url, request["account"], request["password"]
                )
        return said

    def run_curl(self, argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return self.run(*argv)

    def _open_shell(self, containers: Iterable[tuple[str, str]]) -> str:
        for key, _ in containers:
            if self.run("container", "exec", "-i", key, "sh").returncode == 0:
                return ""
        return NO_SHELL

    def sent(self, tag: str, text: str, written: datetime) -> Any:
        """
        Args:
            tag: the tag of a journal entry.
            text: its message.
            written: when it was written.

        Returns:
            The line as the redaction service reads it.
        """
        datagram = f"{written:%b %d %H:%M:%S} host {tag}[1]: {text}"
        return self.filter.read(datagram.encode(), datetime.now(UTC))

    def journal(self, due: float, *chosen: str) -> Iterator[Any]:
        """
        Args:
            due: when to stop, on the monotonic clock.
            chosen: what journalctl shows.

        Yields:
            Each line of an application as the redaction service reads it.
        """
        wanted = "MESSAGE,SYSLOG_IDENTIFIER"
        argv = ("journalctl", "--output=json", f"--output-fields={wanted}", *chosen)
        with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as shown:
            for text in shown.stdout:
                if time.monotonic() > due:
                    break
                entry = json.loads(text)
                tag = entry.get("SYSLOG_IDENTIFIER")
                if tag:
                    seconds = int(entry["__REALTIME_TIMESTAMP"]) / 10**6
                    written = datetime.fromtimestamp(seconds, UTC)
                    line = self.sent(tag, message_of(entry), written)
                    if line:
                        yield line

    def probe_of(self, line: Any) -> str:
        """
        Args:
            line: a line as the redaction service reads it.

        Returns:
            The probe it answers. A line that says nothing more is one of a
            normal request when it comes from the front proxy or when the
            application has no address.
        """
        event = line.facts.get("event")
        if event == self.relay.SIGN_IN:
            failed = line.facts["outcome"] == self.relay.FAILURE
            return PROBE_LOGIN if failed else ""
        if event:
            return PROBE_ATTACK if line.source == PROXY else ""
        plain = line.source == PROXY or not self.address(line.application)
        return PROBE_REQUEST if plain else ""

    def shells(self, since: float) -> Iterator[Any]:
        """
        Args:
            since: when the first shell was opened.

        Yields:
            What the watcher of the host reports about each opened shell.
        """
        shown = self.run(
            *("container", "events", "--since", str(int(since))),
            *("--until", str(ceil(time.time())), "--format", "{{json .}}"),
            *("--filter", "type=container", "--filter", "event=exec_start"),
        )
        with Watcher(self) as watcher:
            for text in shown.stdout.splitlines():
                watcher.take(json.loads(text))
            yield from watcher.reported

    def weaknesses(self, applications: Iterable[str]) -> Iterator[Any]:
        """
        Args:
            applications: the applications whose image is held to be weak.

        Yields:
            What the watcher of the host reports about the image of each of
            them when a scan finds one critical weakness in it.
        """
        images = {
            application: held[0][1]
            for application, held in self.containers().items()
            if application in set(applications)
        }
        with Watcher(self, images) as watcher:
            watcher.scan()
            yield from watcher.reported

    def collect(self, request: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """
        Args:
            request: the object of the standard input.

        Returns:
            Per application and probe the first line that answers it, as the
            agent sends it to Wazuh.
        """
        wanted = {
            (name, one) for name, ones in request["wanted"].items() for one in ones
        }
        hoped = {(name, one) for name, ones in request["hoped"].items() for one in ones}
        found: dict[tuple[str, str], Any] = {}

        def keep(lines: Iterable[Any], probe: str = "") -> None:
            for line in lines:
                key = (line.application, probe or self.probe_of(line))
                payload = self.filter.payload(line)
                if payload and key in wanted | hoped and key not in found:
                    found[key] = json.loads(payload)
                    if wanted <= found.keys() >= hoped:
                        return

        since = request["since"]
        due = time.monotonic() + request["seconds"]
        late = due + request["seconds"]
        keep(self.shells(since), PROBE_SHELL)
        weak = [name for name, probe in wanted if probe == PROBE_CVE]
        keep(self.weaknesses(weak), PROBE_CVE)
        while wanted - found.keys():
            keep(self.journal(late, f"--since=@{int(since)}"))
            if time.monotonic() > due:
                break
            time.sleep(PAUSE)
        if (wanted | hoped) - found.keys():
            keep(self.journal(late))
        answers: dict[str, dict[str, Any]] = {}
        for (name, probe), line in found.items():
            answers.setdefault(name, {})[probe] = line
        return answers

    def findings(self, request: Mapping[str, Any]) -> dict[str, str] | None:
        """
        Args:
            request: the object of the standard input.

        Returns:
            Per application the title of a finding Wazuh indexed since then,
            none while the indexer does not answer, ``None`` when Wazuh has no
            container on this host.
        """
        if WATCHER not in self.containers("--all"):
            return None
        image = load_yaml_any(str(ROLES_DIR / WATCHER / ROLE_FILE_META_SERVICES))
        indexer = image["indexer"]
        running = [
            key
            for key, name in self.containers().get(WATCHER, ())
            if indexer["image"] in name
        ]
        if not running:
            return {}
        volumes = load_yaml_any(str(ROLES_DIR / WATCHER / ROLE_FILE_META_VOLUMES))
        given = [
            word
            for option, volume in CERTIFICATES.items()
            for mount in volumes[volume]["mounts"]
            if mount["service"] == "indexer"
            for word in (option, mount["target"])
        ]
        name, port = indexer["name"], indexer["ports"]["internal"]["http"]
        asked = self.run(
            *("container", "exec", "-i", running[0], "curl", "--silent", "--fail"),
            *given,
            *("--resolve", f"{name}:{port}:{HERE}"),
            *("--header", "Content-Type: application/json", "--data-binary", "@-"),
            f"https://{name}:{port}/wazuh-findings-v5-*/_search",
            given=json.dumps(findings_query(request["since"], request["applications"])),
        )
        return found_titles(json.loads(asked.stdout)) if asked.returncode == 0 else {}


class Watcher(load_program("watch").Watch):
    """The watcher of the host, which keeps what it would write to the journal.

    Args:
        host: the host it runs on.
        images: the image of each application a scan found weak.
    """

    def __init__(self, host: Host, images: Mapping[str, str] | None = None) -> None:
        self.host = host
        self.images = images or {}
        self.reported: list[Any] = []
        self.folder = tempfile.TemporaryDirectory()
        folder = Path(self.folder.name)
        report = {
            "errors": [],
            "findings": [
                {**STAND_IN, "target": f"{application}/image", "image": image}
                for application, image in self.images.items()
            ],
        }
        (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
        given = declared_agent()["watch"]
        super().__init__(
            {
                "tag": ROLE.name,
                "field": "",
                "label": host.label,
                "unnamed": given["unnamed"],
                "shells": given["shells"],
                "severities": given["severities"],
                "pause": given["pause_seconds"],
                "report": str(folder / "report.json"),
                "state": str(folder / "state.json"),
            }
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.folder.cleanup()

    def owners(self) -> dict[str, str]:
        return {application: application for application in self.images}

    def write(self, message: str) -> None:
        self.reported.append(self.host.sent(ROLE.name, message, datetime.now(UTC)))


def main(argv: list[str]) -> int:
    """
    Args:
        argv: ``[program, action]``.

    Returns:
        The exit code.
    """
    host = Host()
    actions = {"act": host.act, "collect": host.collect, "findings": host.findings}
    print(json.dumps(actions[argv[1]](json.load(sys.stdin))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
