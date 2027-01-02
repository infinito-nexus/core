"""Prove that a finding reaches a person, against stand-ins for the receivers.

Usage::

    python3 -m utils.tests.wazuh.messages config --host HOST --telegram PORT \\
        --mail PORT --out FILE
    python3 -m utils.tests.wazuh.messages prove --host HOST --telegram PORT \\
        --mail PORT --url URL --alertmanager ADDRESS:PORT --other ADDRESS:PORT

``config`` writes the configuration of an Alertmanager whose receivers read
German and are this program at HOST. ``prove`` teaches the indexer at URL the
content of every role, stores what an attack leaves behind and waits for the
messages: first through the Alertmanager, then through the mail of the indexer.
``--other`` is an address in a range a webhook may not reach. The stand-ins
listen at HOST.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.channels import TO_ALERTMANAGER
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.texts import Texts
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.wazuh.manager import (
    LOADER,
    ROLES_DIR,
    Manager,
    load_program,
    settings_of,
)
from utils.tests.wazuh.receivers import MAIL, TELEGRAM, receivers

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

ALERTMANAGER = "web-app-prometheus"
LANGUAGE = "de"
READY_SECONDS = 600
SECONDS = 300
PAUSE = 5
AFTERWARDS = 90
ADDRESS, USER, HOSTS = "203.0.113.7", "mallory", ("server-1", "server-2")
RECEIVER, SENDER = "administrator@example.org", "alerts@example.org"
SHELL, GUESSING = "container/shell", "sign-in-guessing"
SAMPLES = {
    SHELL: ("a shell in a container", 50, HOSTS[:1]),
    GUESSING: ("one wrong password, which only counts", 10, HOSTS),
}
TRIAL = "infinito-trial"


def _services(role: str) -> dict[str, Any]:
    return load_yaml_any(str(ROLES_DIR / role / ROLE_FILE_META_SERVICES))


def configuration(host: str, telegram: int, mail: int) -> dict[str, Any]:
    """
    Args:
        host: where the Alertmanager reaches the stand-ins.
        telegram: port of the stand-in for the Telegram API.
        mail: port of the stand-in for the mail server.

    Returns:
        What the deploy writes for the Alertmanager, with German receivers.
    """
    build = load_program(
        ROLES_DIR / ALERTMANAGER / "filter_plugins/alertmanager_config.py"
    ).alertmanager_config
    declared = _services(ALERTMANAGER)["alertmanager"]
    messages = declared["messages"]
    return build(
        {
            "email": {**mail_server(host, mail), "enabled": True, "auth": False},
            "administrator": {"email": RECEIVER},
            "channels": [],
            "telegram": {"api_url": f"http://{host}:{telegram}", "chat_id": 1},
            "telegram_token": "stand-in",
            "mattermost": "",
            "alerts": declared["alerts"],
            "messages": {
                **messages,
                "languages": dict.fromkeys(messages["languages"], LANGUAGE),
            },
        }
    )


def mail_server(host: str, port: int) -> dict[str, Any]:
    return {
        "host": host,
        "port": port,
        "from": SENDER,
        "domain": "example.org",
        "external": True,
        "tls": False,
        "start_tls": False,
    }


def attack(line: Mapping[str, Any], application: str, now: datetime) -> dict[str, Any]:
    """
    Args:
        line: the line of a sample.
        application: whose line it becomes.
        now: when it was logged.

    Returns:
        The line with a user in it, as the agent sends it.
    """
    made = copy.deepcopy(dict(line))
    made["infinito"]["application"] = application
    made["time"] = f"{now:%Y-%m-%dT%H:%M:%SZ}"
    made["message"] = f"{made['message']} user={USER}"
    return made


def faults(
    kept: Iterable[Mapping[str, Any]],
    kinds: Sequence[str],
    application: str,
    raw: Mapping[str, str],
    began: float,
) -> list[str]:
    """
    Args:
        kept: what the stand-ins got.
        kinds: the receivers that have to be told.
        application: whose findings they are.
        raw: per finding the line that led to it.
        began: when the lines were stored.

    Returns:
        What is wrong with the messages, nothing when each receiver got one per
        finding, in time, in its language and without what it must not see.
    """
    texts = Texts(ROLES_DIR).of(WATCHER, LANGUAGE)
    found = []
    for kind in kinds:
        for finding, (_, copies, hosts) in SAMPLES.items():
            name = f"{kind}: {finding} of {application}"
            what = texts[f"{finding}.what"]
            got = [
                one
                for one in kept
                if one["kind"] == kind
                and what in one["text"]
                and application in one["text"]
            ]
            if len(got) != 1:
                found.append(f"{name}: {len(got)} messages instead of one")
                continue
            (one,) = got
            title = one["subject"] if kind == MAIL else one["text"].partition("\n")[0]
            wanted = {
                "the severity in the language of the receiver": (
                    texts["severity.high"],
                    title,
                ),
                "what happened in its first line": (what, title),
                "the number": (f"{copies}×", title),
                **{f"the host {host}": (host, one["text"]) for host in hosts},
                "the next step": (texts[f"{finding}.next"], one["text"]),
                "a link": ("https://", one["text"]),
            }
            found += [
                f"{name}: {part} is missing"
                for part, (text, place) in wanted.items()
                if text not in place
            ]
            if one["at"] - began > SECONDS:
                found.append(f"{name}: took {one['at'] - began:.0f} s")
            if raw[finding] in one["text"] or USER in one["text"]:
                found.append(f"{name}: holds a raw line or a user")
            if finding == GUESSING and (ADDRESS in one["text"]) != (kind == MAIL):
                found.append(f"{name}: only a mail names the source")
    return found


class Proof:
    """
    Args:
        url: the address of the indexer.
        ways: what ``settings_of`` takes to know the receivers.
    """

    def __init__(self, url: str, **ways: Any) -> None:
        settings = settings_of(url, **ways)
        self.manager = Manager(settings, READY_SECONDS)
        shared = next(
            one
            for one in settings["integrations"]
            if any(sample["name"] == SAMPLES[SHELL][0] for sample in one["samples"])
        )
        self.title = shared["metadata"]["title"]
        self.lines = {one["name"]: one["line"] for one in shared["samples"]}

    def strike(self, application: str) -> dict[str, str]:
        """
        Args:
            application: whose containers are attacked.

        Returns:
            Per finding the line that was stored, in equal parts on each of
            its hosts.
        """
        raw = {}
        for finding, (sample, copies, hosts) in SAMPLES.items():
            line = attack(self.lines[sample], application, datetime.now(UTC))
            fields = self.manager.look(line, self.title)["fields"]
            fields[LOADER.STORED] = line["time"]
            for host in hosts:
                fields["wazuh"]["agent"] = {"host": {"hostname": host}}
                self.manager.store(fields, copies // len(hosts))
            raw[finding] = line["message"]
        return raw

    def told(
        self,
        kept: Sequence[Mapping[str, Any]],
        kinds: Sequence[str],
        application: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> list[str]:
        """
        Args:
            kept: the list the stand-ins fill.
            kinds: the receivers that have to be told.
            application: whose containers are attacked.
            sleep: waits the seconds it is given.

        Returns:
            What :func:`faults` finds, once every message had time to arrive
            and every monitor had time to send it twice.
        """
        self.manager.publish()
        before = len(kept)
        began = time.time()
        raw = self.strike(application)

        def judged() -> list[str]:
            return faults(kept[before:], kinds, application, raw, began)

        for _ in range(SECONDS // PAUSE):
            if not judged():
                sleep(AFTERWARDS)
                break
            sleep(PAUSE)
        return judged()

    def guarded(self, other: str) -> list[str]:
        """
        Args:
            other: ``<address>:<port>`` in a range a webhook may not reach.

        Returns:
            What is wrong with the addresses a webhook may reach.
        """
        found = []
        call = self.manager.indexer.call
        call("PUT", LOADER.SETTINGS, {"persistent": {LOADER.DENIED: None}})
        asked = f"{LOADER.SETTINGS}?include_defaults=true&flat_settings=true"
        ranges = call("GET", asked)["defaults"][LOADER.DENIED]
        declared = _services(WATCHER)["manager"]["messages"]["denied"]
        if set(ranges) != set(declared):
            differ = sorted(set(ranges) ^ set(declared))
            found.append(f"the indexer has other ranges by default: {differ}")
        self.manager.publish()
        config = {
            **self.manager.channels.wanted[TO_ALERTMANAGER],
            "name": TRIAL,
            "description": TRIAL,
        }
        config["webhook"] = {**config["webhook"], "url": f"http://{other}/"}
        call("POST", LOADER.CHANNELS, {"config_id": TRIAL, "config": config})
        try:
            call("GET", f"/_plugins/_notifications/feature/test/{TRIAL}")
            found.append(f"a webhook reaches {other}")
        except SystemExit as refused:
            if "denied" not in str(refused):
                found.append(
                    f"a webhook to {other} fails for another reason: {refused}"
                )
        finally:
            call("DELETE", f"{LOADER.CHANNELS}/{TRIAL}")
        return found


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="messages")
    steps = parser.add_subparsers(dest="step", required=True)
    config, prove = steps.add_parser("config"), steps.add_parser("prove")
    for step in (config, prove):
        step.add_argument("--host", required=True)
        step.add_argument("--telegram", required=True, type=int)
        step.add_argument("--mail", required=True, type=int)
    config.add_argument("--out", required=True, type=Path)
    prove.add_argument("--url", required=True)
    prove.add_argument("--alertmanager", required=True)
    prove.add_argument("--other", required=True)
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    """
    Args:
        argv: the arguments.

    Returns:
        1 when a message is missing, late or says too much.
    """
    args = parse_args(argv)
    if args.step == "config":
        made = configuration(args.host, args.telegram, args.mail)
        args.out.write_text(json.dumps(made, indent=2), encoding="utf-8")
        return 0
    with receivers(args.host, args.telegram, args.mail) as kept:
        proof = Proof(args.url, alertmanager=(args.alertmanager, [LANGUAGE]))
        errors = proof.guarded(args.other)
        errors += proof.told(kept, (TELEGRAM, MAIL), "web-app-example")
        alone = Proof(
            args.url,
            language=LANGUAGE,
            mail=(mail_server(args.host, args.mail), RECEIVER),
        )
        errors += alone.told(kept, (MAIL,), "web-app-another")
        for one in kept:
            print(f"--- {one['kind']} {one.get('subject', '')}\n{one['text']}")
    for error in errors:
        print(f"::error::{error}")
    print(f"{len(kept)} messages arrived, {len(errors)} faults")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
