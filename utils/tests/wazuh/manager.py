from __future__ import annotations

import http.client
import importlib.util
import time
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.content import FOLDER, content_of
from utils.roles.applications.wazuh.messages import plan_of
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import APPLICATION
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path
    from types import ModuleType

ROLES_DIR = PROJECT_ROOT / "roles"
PAUSE = 5
PAGE = "https://wazuh.example.org"


def load_program(path: Path) -> ModuleType:
    """
    Args:
        path: a program a role copies to a host or into a container.

    Returns:
        It as a module, which starts nothing.
    """
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOADER = load_program(ROLES_DIR / WATCHER / "files/python/content.py")


class PlainIndexer(LOADER.Indexer):
    """The indexer of a test job, which speaks HTTP and asks nobody who they are."""

    def connect(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(self.address, timeout=self.timeout)


def settings_of(
    url: str, roles_dir: Path = ROLES_DIR, language: str = "", **ways: Any
) -> dict[str, Any]:
    """
    Args:
        url: the address of the indexer.
        roles_dir: the ``roles/`` directory of a checkout.
        language: the one of a mail the indexer sends itself, empty for the
            declared one.
        ways: how a finding reaches a person, as ``plan_of`` takes it.

    Returns:
        What the deploy gives the loader, with the content of every role.
    """
    services = load_yaml_any(str(roles_dir / WATCHER / ROLE_FILE_META_SERVICES))
    given, messages = (services["manager"][key] for key in ("content", "messages"))
    if language:
        messages = {**messages, "language": language}
    roles = {
        path.relative_to(roles_dir).parts[0] for path in roles_dir.glob(f"*/{FOLDER}")
    }
    return {
        "url": url,
        "ca": None,
        "username": "",
        "password": "",
        "timeout": given["timeout"],
        "author": given["author"],
        "root": given["root_decoder"],
        "minutes": given["minutes"],
        "maximum": given["limits"]["monitors"],
        "integrations": content_of(roles, roles_dir, given["pages"]),
        "messages": plan_of(roles, roles_dir, messages, PAGE, **ways),
    }


class Manager:
    """
    Args:
        settings: what :func:`settings_of` returns.
        seconds: how long the indexer may take to be ready.
        sleep: waits the seconds it is given.
    """

    def __init__(
        self,
        settings: Mapping[str, Any],
        seconds: int,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.indexer = PlainIndexer(settings)
        self.content = LOADER.Content(self.indexer, settings)
        self.detection = LOADER.Detection(self.indexer, settings)
        self.channels = LOADER.Channels(self.indexer, settings)
        self.seconds = seconds
        self.sleep = sleep

    def patiently(self, step: Callable[[], Any]) -> Any:
        """
        Args:
            step: a call that may come too early.

        Returns:
            What it returned once the indexer was ready.

        Raises:
            SystemExit: it was not ready in time.
        """
        for _ in range(self.seconds // PAUSE):
            try:
                return step()
            except LOADER.NotReadyError as error:
                waiting = error
                self.sleep(PAUSE)
        raise SystemExit(f"the indexer was not ready in {self.seconds} s: {waiting}")

    def publish(self) -> None:
        """
        Raises:
            SystemExit: a decoder, a rule or a sample of a role is refused.
        """
        self.patiently(self.content.refuse_foreign)
        steps = self.content, self.detection, self.channels
        self.patiently(lambda: LOADER.publish(*steps))
        self.readers = self.content.readers()

    def look(self, line: Mapping[str, Any], title: str) -> dict[str, Any]:
        """
        Args:
            line: an event as the agent sends it.
            title: the integration whose rules read it.

        Returns:
            What ``Content.look`` returns: ``fields``, ``errors`` and ``rules``.
        """
        return self.patiently(lambda: self.content.look(line, self.readers[title]))

    def store(self, fields: Mapping[str, Any], copies: int) -> None:
        """
        Args:
            fields: what the decoders made of a line.
            copies: how often it was seen.
        """
        index = LOADER.EVENTS.format(fields["wazuh"]["integration"]["category"])
        for left in reversed(range(copies)):
            shown = "false" if left else "true"
            self.indexer.call("POST", f"/{index}/_doc?refresh={shown}", fields)

    def alerts(self) -> dict[tuple[str, str | None], set[str]]:
        """
        Returns:
            Per application and source address the titles of our monitors that
            count enough of its stored lines, with ``None`` for a monitor that
            does not count by the address.
        """
        end = int((time.time() + self.detection.minutes * 60 * 2) * 1000)
        found: dict[tuple[str, str | None], set[str]] = {}
        for name, (key, _) in self.detection.monitors().items():
            done = self.indexer.call(
                "POST",
                f"{LOADER.MONITORS}/{key}/_execute?dryrun=true&period_end={end}ms",
            )
            for trigger in done["trigger_results"].values():
                for one in trigger["agg_result_buckets"].values():
                    group = one["agg_alert_content"]["bucket"]["key"]
                    application = group[LOADER.key_of(APPLICATION)]
                    address = group.get(LOADER.key_of(LOADER.SOURCE))
                    found.setdefault((application, address), set()).add(name)
        return found
