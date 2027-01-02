from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from tests.utils.wazuh.relay import NOW, ROLE, event, journal, load_relay, settings
from utils.tests.wazuh.relay import declared_agent, load_program

watch = load_program("watch")
DECLARED = declared_agent()["watch"]
LABEL, FIELD = "infinito.application", "NAME_OF_THE_APPLICATION"
APPLICATION = "web-app-pixelfed"
SCANNER = "ghcr.io/aquasecurity/trivy"
IMAGE = "example.org/pixelfed:1@sha256:0"


class Host:
    """A host whose container engine and journal are these lists."""

    def __init__(self) -> None:
        self.container: dict = {}
        self.listing: list[str] = []
        self.entries: list[dict] = []
        self.silent: list[str] = []

    def run(self, *argv: str, given: str | None = None) -> str | None:
        if self.silent and self.silent[0] in argv[:2]:
            self.silent.pop(0)
            return None
        if argv[0] == "logger":
            fields = dict(line.partition("=")[::2] for line in given.splitlines())
            self.entries.append(fields)
            return ""
        if argv[1] == "inspect":
            return json.dumps([self.container])
        return "\n".join(self.listing)


class WatchCase:
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.host = Host()
        for name, stand_in in (("run", self.host.run), ("sleep", lambda _: None)):
            patched = unittest.mock.patch.object(watch, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)
        self.settings = {
            **DECLARED,
            "tag": ROLE.name,
            "field": FIELD,
            "label": LABEL,
            "images": {SCANNER: ["container-socket"]},
            "report": str(self.folder / "report.json"),
            "state": str(self.folder / "state.json"),
            "metric": str(self.folder / "metrics/deploy.prom"),
            "pause": 1,
        }

    def watcher(self) -> object:
        return watch.Watch(self.settings, self.folder / "proc")

    def told(self) -> list[dict]:
        """
        Returns:
            What the relay sends of the entries written since the last call.
        """
        module = load_relay()
        relay = module.Filter(settings(self.folder))
        entries, self.host.entries = self.host.entries, []
        lines = [
            journal(one["SYSLOG_IDENTIFIER"], one["MESSAGE"])[: module.DATAGRAM_BYTES]
            for one in entries
        ]
        sent = [event(relay.payload(relay.read(line, NOW))) for line in lines]
        self.assertTrue(all(one[FIELD] == ROLE.name for one in entries))
        return [{**one["infinito"], "text": one["message"]} for one in sent]

    def take(self, action: str, **labels: str) -> list[dict]:
        """
        Args:
            action: the action of an event of the container engine.
            labels: what differs in its attributes, with ``__`` for ``.``.

        Returns:
            What Wazuh gets to know about it.
        """
        attributes = {
            LABEL: APPLICATION,
            "name": "pixelfed-web-1",
            "com.docker.compose.service": "pixelfed",
            "image": IMAGE,
            **{key.replace("__", "."): value for key, value in labels.items()},
        }
        self.watcher().take(
            {"Action": action, "Actor": {"ID": "c1", "Attributes": attributes}}
        )
        return self.told()
