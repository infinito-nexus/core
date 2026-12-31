"""Report what happens to the containers of this host and what their images lack.

Usage::

    python3 watch.py SETTINGS_JSON

Every report is one journal entry, so it reaches Wazuh on the way every other
line takes: ``relay.py`` reads the application it is about out of it.

SETTINGS_JSON:
    ``tag`` of the entries and the journal ``field`` that names it, the
    ``label`` of a container that names its application, the application of one
    that names none (``unnamed``), the names of the ``shells``, the paths of the
    ``sockets`` that rule over the containers, the ``powers`` each application
    and each ``images`` entry without one may have, the ``report`` of the
    vulnerability scan and the ``severities`` that count, the ``state`` file,
    the ``metric`` file for Prometheus that says when a deploy was last seen,
    and the seconds between two looks at the report (``pause``).
"""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep, time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

SHELL, MEMORY = "container-shell", "container-memory"
EXIT, POWER = "container-exit", "container-power"
PRIVILEGED, HOST_NETWORK, SOCKET = "privileged", "host-network", "container-socket"
HOST_PROCESSES, HOST_ADMIN = "host-processes", "host-admin"
ADMIN_CAPABILITIES = {"ALL", "SYS_ADMIN"}
WATCHED = ("create", "die", "exec_start", "oom")
STACK_LABELS = ("com.docker.stack.namespace", "com.docker.compose.project")
SWARM_SERVICE = "com.docker.swarm.service.name"
SERVICE_LABELS = (SWARM_SERVICE, "com.docker.compose.service")
MODULE = b"AnsiballZ_"
DEPLOY_SEEN = "infinito_deploy_seen_timestamp_seconds"
COMMAND_SECONDS = 60
LOOK_SECONDS = 5
INSPECTIONS, INSPECTION_PAUSE = 2, 1
CHUNK = 65536
LONGEST_COMMAND = 2048
LONGEST_VALUE = 1024
LONGEST_NAME = 256

_VERSION = re.compile(r"(?::[\w.-]+)?(?:@.*)?$")
_BARE_PYTHON = re.compile(rb"(?:\S*/)?python[\d.]*\0")
_PIPED = re.compile(r"(?:pipe|socket):")
_STARTERS = (
    "busybox|chroot|doas|env|exec|gosu|nice|nohup|nsenter|script|setpriv|setsid"
    "|stdbuf|su-exec|sudo|timeout|unshare"
)


def run(*argv: str, given: str | None = None) -> str | None:
    """
    Args:
        argv: the command.
        given: its standard input.

    Returns:
        Its output, ``None`` when it failed or took too long.
    """
    try:
        done = subprocess.run(
            argv,
            input=given,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=COMMAND_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None
    return done.stdout if done.returncode == 0 else None


def shell_pattern(shells: Iterable[str]) -> re.Pattern[str]:
    """
    Args:
        shells: names of programs.

    Returns:
        What finds one of them where a command begins, or behind a program that
        starts another one, when it waits for commands: nothing but options
        follows, or anything behind the option ``-s``. ``su`` without a command
        is one as well.
    """
    names = "|".join(map(re.escape, shells))
    word = r"[^\s;&|()<>]+"
    with_value = rf"(?:--(?:rcfile|init-file)|[-+][oO])\s+{word}"
    end = r"\s*(?:$|['\";&|)]|\d*[<>])"
    return re.compile(
        r"(?:^|[;&|(]\s*|\s-\w*c\s+)['\"]?"
        rf"(?:(?:\S*/)?(?:{_STARTERS})\s+(?:{word}\s+)*?)?(?:\S*/)?"
        rf"(?:(?:{names})"
        rf"(?:\s+(?:{with_value}|(?!{with_value})[-+](?!\w*c\b){word}))*"
        rf"(?:\s+-(?!\w*c\b)(?=\w*s)\w+(?=\s|{end})|(?:\s+-)?{end})"
        rf"|su(?:\s+(?!-\w*c\b|--command\b){word})*{end})"
    )


def head(command: str) -> str:
    """
    Args:
        command: a command of any length.

    Returns:
        The part a pattern looks at. A word at the cut goes on, so it is never
        taken for a shorter one.
    """
    if len(command) <= LONGEST_COMMAND:
        return command
    return f"{command[:LONGEST_COMMAND]}_"


def first(labels: Mapping[str, str], names: tuple[str, ...]) -> str:
    return next((labels[name] for name in names if labels.get(name)), "")


def is_step(process: Path) -> bool:
    """
    Args:
        process: the folder of a process.

    Returns:
        Whether it is a step of a deploy: a module of Ansible in a file, or a
        Python without arguments that got the module through a pipe, as
        ``pipelining`` in ``ansible.cfg`` sends it.
    """
    command = (process / "cmdline").read_bytes()
    if MODULE in command:
        return True
    if not _BARE_PYTHON.fullmatch(command):
        return False
    return bool(_PIPED.match(str((process / "fd/0").readlink())))


def deploying(processes: Path) -> bool:
    """
    Args:
        processes: the folder ``/proc``.

    Returns:
        Whether root runs a step of a deploy on this host, outside of every
        container.
    """
    try:
        host = (processes / "1/ns/pid").readlink()
    except OSError:
        return False
    for path in processes.glob("[0-9]*/cmdline"):
        try:
            if (
                path.stat().st_uid == 0
                and (path.parent / "ns/pid").readlink() == host
                and is_step(path.parent)
            ):
                return True
        except OSError:
            continue
    return False


class Watch:
    """
    Args:
        settings: the object of SETTINGS_JSON.
        processes: the folder ``/proc``.
    """

    def __init__(
        self, settings: Mapping[str, Any], processes: Path = Path("/proc")
    ) -> None:
        self.settings = settings
        self.processes = processes
        self.shells = shell_pattern(settings["shells"])
        self.step = float("-inf")
        self.path = Path(settings["state"])
        self.state = {"since": "", "scanned": 0, "known": []}
        if self.path.exists():
            try:
                self.state |= json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError as error:
                print(f"{self.path} is damaged, so it is new: {error}", file=sys.stderr)

    def keep(self) -> None:
        beside = self.path.with_suffix(".new")
        beside.write_text(json.dumps(self.state), encoding="utf-8")
        beside.replace(self.path)

    def tell(self, event: str, application: str, text: str, **more: str) -> None:
        """
        Args:
            event: what happened.
            application: whose container it is about, empty for none.
            text: one sentence for a person.
            more: ``instance``, ``image`` and ``vulnerability``.
        """
        message = {
            "event": event,
            "application": application or self.settings["unnamed"],
            "text": text,
            **{key: value for key, value in more.items() if value},
        }
        self.write(
            json.dumps({key: said[:LONGEST_VALUE] for key, said in message.items()})
        )

    def deploy_runs(self) -> bool:
        """
        Returns:
            Whether a step of a deploy runs, or ran within the last pause,
            because nothing runs on this host between two of them.
        """
        if deploying(self.processes):
            self.step = monotonic()
        return monotonic() - self.step < self.settings["pause"]

    def write(self, message: str) -> None:
        """
        Args:
            message: the message of a journal entry.

        Raises:
            SystemExit: the journal did not take it. The next start of the
                service reads the event again.
        """
        tag = self.settings["tag"]
        entry = "\n".join(
            (
                f"MESSAGE={message}",
                f"SYSLOG_IDENTIFIER={tag}",
                f"{self.settings['field']}={tag}",
                "",
            )
        )
        if run("logger", "--journald", given=entry) is None:
            raise SystemExit("the journal does not take a report")

    def inspect(self, container: str) -> dict[str, Any]:
        """
        Args:
            container: the id of a container.

        Returns:
            What the engine knows about it, nothing for one that is gone.
        """
        for number in range(INSPECTIONS):
            if number:
                sleep(INSPECTION_PAUSE)
            shown = run("container", "inspect", "--type", "container", container)
            if shown:
                return json.loads(shown)[0]
        print(f"the engine does not show the container {container}", file=sys.stderr)
        return {}

    def is_health_check(self, container: str, command: str) -> bool:
        """
        Args:
            container: the id of a container.
            command: a command that ran in it.

        Returns:
            Whether the command is the health check of the container, the one
            its image defines included.
        """
        config = self.inspect(container).get("Config", {})
        test = (config.get("Healthcheck") or {}).get("Test") or [""]
        wanted = " ".join(test[1:])
        return bool(wanted) and command.endswith(wanted)

    def powers(self, container: str) -> set[str]:
        """
        Args:
            container: the id of a container.

        Returns:
            What it may do beyond its own borders.
        """
        shown = self.inspect(container)
        host = shown.get("HostConfig", {})
        found = set()
        if host.get("Privileged"):
            found.add(PRIVILEGED)
        if host.get("NetworkMode") == "host":
            found.add(HOST_NETWORK)
        if host.get("PidMode") == "host":
            found.add(HOST_PROCESSES)
        given = {name.removeprefix("CAP_") for name in host.get("CapAdd") or ()}
        if given & ADMIN_CAPABILITIES:
            found.add(HOST_ADMIN)
        sockets = [Path(socket) for socket in self.settings["sockets"]]
        for source in (mount.get("Source") for mount in shown.get("Mounts", ())):
            if source and any(one.is_relative_to(source) for one in sockets):
                found.add(SOCKET)
        return found

    def declared(self, application: str, image: str) -> set[str]:
        if application:
            return set(self.settings["powers"].get(application, ()))
        return set(self.settings["images"].get(_VERSION.sub("", image), ()))

    def comes_back(self, container: str, labels: Mapping[str, str]) -> bool:
        if SWARM_SERVICE in labels:
            return True
        policy = self.inspect(container).get("HostConfig", {}).get("RestartPolicy", {})
        return policy.get("Name", "no") not in ("", "no")

    def take(self, event: Mapping[str, Any]) -> None:
        """
        Args:
            event: an entry of the event stream of the container engine.
        """
        action, _, command = event["Action"].partition(": ")
        labels = event["Actor"]["Attributes"]
        container = event["Actor"]["ID"]
        application = labels.get(self.settings["label"], "")
        instance = first(labels, SERVICE_LABELS) or labels.get("name", "")
        instance = instance[:LONGEST_NAME]
        image = labels.get("image", "")
        said = None
        if action == "exec_start":
            opened = (
                self.shells.search(head(command))
                and not self.deploy_runs()
                and not self.is_health_check(container, command)
            )
            if opened:
                said = SHELL, f"a shell was opened in the container {instance}"
        elif action == "oom":
            said = MEMORY, f"the container {instance} ran out of memory"
        elif action == "die":
            code = labels.get("exitCode", "")
            if code != "0" or self.comes_back(container, labels):
                said = EXIT, f"the container {instance} ended with the code {code}"
        elif action == "create":
            beyond = self.powers(container) - self.declared(application, image)
            if beyond:
                what = ", ".join(sorted(beyond))
                said = POWER, f"nobody declared this right of {instance}: {what}"
        if said:
            self.tell(said[0], application, said[1], instance=instance, image=image)

    def owners(self) -> dict[str, str] | None:
        """
        Returns:
            Per stack or compose project the application of its containers,
            ``None`` when the engine does not answer.
        """
        names = (*STACK_LABELS, self.settings["label"])
        form = "\t".join(f'{{{{.Label "{name}"}}}}' for name in names)
        listed = run("container", "ps", "--all", "--format", form)
        if listed is None:
            return None
        found = {}
        for line in listed.splitlines():
            *stacks, application = line.split("\t")
            stack = next(filter(None, stacks), "")
            if stack and application:
                found[stack] = application
        return found

    def scan(self) -> None:
        """
        Report what the last scan found new in the image of an application. When
        the engine cannot say whose image it is, the next call tries again.
        """
        path = Path(self.settings["report"])
        if not path.exists():
            return
        written = path.stat().st_mtime_ns
        if written == self.state["scanned"]:
            return
        report = json.loads(path.read_text(encoding="utf-8"))
        owners = self.owners()
        if owners is None:
            return
        found = {}
        for one in (*report["findings"], *report.get("unfixed", ())):
            application = owners.get(one["target"].partition("/")[0])
            if (
                application
                and one["kind"] == "container"
                and not one["suppressed"]
                and one["severity"] in self.settings["severities"]
            ):
                image = one["image"].partition("@")[0]
                found.setdefault((application, image, one["id"]), one)
        known = {tuple(entry) for entry in self.state["known"]}
        for key in sorted(found.keys() - known):
            application, image, name = key
            one = found[key]
            repaired = one["fixed_version"]
            advice = f"repaired in {repaired}" if repaired else "not repaired yet"
            self.tell(
                f"{one['severity'].lower()}-vulnerability",
                application,
                f"the image {image} holds {one['package']} "
                f"{one['installed_version']} with {name}, {advice}",
                image=image,
                vulnerability=name,
            )
        kept = known if report["errors"] else set()
        self.state["known"] = sorted(map(list, found.keys() | kept))
        self.state["scanned"] = written

    def stream(self) -> Iterator[list[dict[str, Any]]]:
        """
        Yields:
            The events of the containers since the last one that was taken, in
            parts; an empty part when nothing happened for a while.
        """
        since = ("--since", self.state["since"]) if self.state["since"] else ()
        wanted = [word for name in WATCHED for word in ("--filter", f"event={name}")]
        command = ("container", "events", "--format", "{{json .}}", *since)
        with subprocess.Popen(
            (*command, "--filter", "type=container", *wanted), stdout=subprocess.PIPE
        ) as events:
            held = b""
            try:
                while True:
                    pause = self.settings["pause"]
                    if not select.select([events.stdout], [], [], pause)[0]:
                        yield []
                        continue
                    chunk = os.read(events.stdout.fileno(), CHUNK)
                    if not chunk:
                        return
                    *lines, held = (held + chunk).split(b"\n")
                    yield [json.loads(line) for line in lines if line]
            finally:
                events.terminate()

    def mark_deploy(self) -> None:
        """Write down that a deploy runs, so nobody is told what it causes."""
        if not self.deploy_runs():
            return
        path = Path(self.settings["metric"])
        beside = path.with_suffix(".new")
        beside.write_text(
            f"# TYPE {DEPLOY_SEEN} gauge\n{DEPLOY_SEEN} {time():.0f}\n",
            encoding="utf-8",
        )
        beside.chmod(0o644)
        beside.replace(path)

    def follow(self) -> None:
        """Report until the event stream ends."""
        due = look = 0.0
        for part in self.stream():
            for event in part:
                self.take(event)
                seconds, nanoseconds = divmod(event["timeNano"] + 1, 10**9)
                self.state["since"] = f"{seconds}.{nanoseconds:09d}"
            if part:
                self.keep()
            if monotonic() >= look:
                self.deploy_runs()
                look = monotonic() + LOOK_SECONDS
            if monotonic() >= due:
                self.mark_deploy()
                self.scan()
                self.keep()
                due = monotonic() + self.settings["pause"]


def main(argv: list[str]) -> int:
    """
    Args:
        argv: ``[program, settings_json_path]``.

    Returns:
        1, because the event stream of the container engine never ends by itself.
    """
    Watch(json.loads(Path(argv[1]).read_text(encoding="utf-8"))).follow()
    print("the event stream of the container engine ended", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
