"""Write a marker where an application logs, and follow it on this host.

Usage::

    python3 mark.py send|trace < SETTINGS_JSON

Stdin:
    ``marker``, the ``targets`` as ``lookup('wazuh_ruleset', reachable=True)``
    lists them, the ``label`` of a container and the journal ``field`` that name
    its application, the tag of the front ``proxy``, the name of the
    ``pause_file`` in the folder of a paused application, the ``state`` file of
    the redaction service, and for ``trace`` what ``send`` returned as ``sent``.

Returns:
    ``{application: {station, next, received, passed}}`` on stdout. ``station``
    is the last one the marker reached, ``paused`` for a paused application or
    ``elsewhere`` when it does not run on this host, and ``next`` the command
    that shows more.
"""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

PAUSED, ELSEWHERE = "paused", "elsewhere"
NOWHERE, WRITTEN, JOURNAL = "nowhere", "the log of the application", "the journal"
READ, SENT = "the redaction service", "the Wazuh agent"
FORM = 'signin result=ok way=probe account="{}"'
PROBED = ".git/{}"
SINCE = "--since=-1h"
COMMAND_SECONDS = 60
CONNECTION_REFUSED = 7


def run(*argv, given=None):
    """
    Args:
        argv: the command.
        given: its standard input.

    Returns:
        The finished process; the exit code is 124 when it took too long.
    """
    try:
        return subprocess.run(
            argv,
            input=given,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=COMMAND_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", "")


def containers(label):
    """
    Args:
        label: the label that names the application.

    Returns:
        Per application the process ids of its running containers.
    """
    listed = run("container", "ps", "-q", "--filter", f"label={label}").stdout.split()
    if not listed:
        return {}
    form = "{{.State.Pid}} {{index .Config.Labels " + json.dumps(label) + "}}"
    shown = run("container", "inspect", "--format", form, *listed)
    found = {}
    for line in shown.stdout.splitlines():
        pid, _, application = line.partition(" ")
        found.setdefault(application, []).append(pid)
    return found


def write_to(pid, text):
    """
    Args:
        pid: the first process of a container.
        text: the line.

    Returns:
        Whether the log of the container took the line. A stream the program
        sent into a file or a socket is left alone.
    """
    for stream in ("1", "2"):
        path = Path("/proc", pid, "fd", stream)
        try:
            piped = stat.S_ISFIFO(path.stat().st_mode)
            if not piped and "/pts/" not in str(path.readlink()):
                continue
            handle = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
        except OSError:
            continue
        try:
            os.write(handle, f"{text}\n".encode())
        except OSError:
            continue
        finally:
            os.close(handle)
        return True
    return False


class Host:
    """
    Args:
        settings: the object of the standard input.
    """

    def __init__(self, settings):
        self.settings = settings
        self.marker = settings["marker"]
        self.text = FORM.format(self.marker)

    def counted(self, application):
        """
        Args:
            application: an application.

        Returns:
            How many of its lines the redaction service received and passed on.
        """
        path = Path(self.settings["state"])
        held = json.loads(path.read_text())["applications"] if path.exists() else {}
        counts = held.get(application, {})
        return {"received": counts.get("received", 0), "passed": counts.get("sent", 0)}

    def mark_unit(self, target):
        """
        Args:
            target: an application whose log is the one of a systemd unit.

        Returns:
            Where the marker went and the command that shows more.
        """
        named = f"{self.settings['field']}={target['application']}"
        asked = ("systemctl", "show", "--property=LogExtraFields", target["unit"])
        words = re.split(r"\s|LogExtraFields=", run(*asked).stdout)
        if named not in words:
            return NOWHERE, " ".join(asked)
        entry = "\n".join(
            (
                f"MESSAGE={self.text}",
                f"SYSLOG_IDENTIFIER={target['application']}",
                f"OBJECT_SYSTEMD_UNIT={target['unit']}",
                named,
                "",
            )
        )
        taken = run("logger", "--journald", given=entry).returncode == 0
        return WRITTEN if taken else NOWHERE, "systemctl status systemd-journald"

    def mark_proxy(self, target):
        """
        Args:
            target: an application whose log is the one of the front proxy.

        Returns:
            Where the marker went and the command that shows more. The request
            asks for a path only a scanner asks for when the application sends
            nothing but events.
        """
        path = self.marker
        if target["profile"] == "events":
            path = PROBED.format(self.marker)
        url = f"{target['url'].rstrip('/')}/{path}"
        parts = urlsplit(url)
        port = parts.port or {"https": 443, "http": 80}[parts.scheme]
        local = f"{parts.hostname}:{port}:127.0.0.1:{port}"
        asked = ("curl", "--silent", "--show-error", "--connect-to", local)
        code = run(*asked, "--output", os.devnull, url).returncode
        station = {0: WRITTEN, CONNECTION_REFUSED: ELSEWHERE}.get(code, NOWHERE)
        return station, " ".join((*asked, url))

    def mark_container(self, target, pids):
        """
        Args:
            target: an application whose log is the one of its containers.
            pids: the first process of each of them.

        Returns:
            Where the marker went and the command that shows more.
        """
        named = f"label={self.settings['label']}={target['application']}"
        listing = f"container ps --all --filter {named}"
        if not pids:
            return ELSEWHERE, listing
        taken = [pid for pid in pids if write_to(pid, self.text)]
        return WRITTEN if taken else NOWHERE, listing

    def paused(self, target):
        path = Path(target["instance"], self.settings["pause_file"])
        return path.exists() and path.read_text().strip() == "stopped"

    def send(self):
        """
        Returns:
            Per application where its marker went, and what the redaction
            service had counted before.
        """
        running = containers(self.settings["label"])
        results = {}
        for target in self.settings["targets"]:
            application = target["application"]
            before = self.counted(application)
            if self.paused(target):
                station, command = PAUSED, ""
            elif target["log"] == "unit":
                station, command = self.mark_unit(target)
            elif target["log"] == "proxy":
                station, command = self.mark_proxy(target)
            else:
                station, command = self.mark_container(target, running.get(application))
            results[application] = {"station": station, "next": command, **before}
        return results

    def journalled(self):
        """
        Returns:
            The applications the journal names for a line with the marker. A
            line holds the field twice when the unit of the container engine
            names an application too.
        """
        field = self.settings["field"]
        shown = run(
            "journalctl",
            SINCE,
            f"--grep={self.marker}",
            "--output=json",
            f"--output-fields=MESSAGE,{field}",
        )
        found = set()
        for line in shown.stdout.splitlines():
            entry = json.loads(line)
            held = entry.get(field)
            for application in held if isinstance(held, list) else [held]:
                named = application == self.settings["proxy"] and re.search(
                    r'"([^" ]+)" "[^" ]+" "[^" ]+"$', entry["MESSAGE"]
                )
                found.add(named[1] if named else application)
        return found

    def follow(self, application, journalled):
        """
        Args:
            application: an application whose marker was written.
            journalled: the applications the journal names for the marker.

        Returns:
            The last station of the marker and the command that shows more.
        """
        sent, now = self.settings["sent"][application], self.counted(application)
        if application not in journalled:
            return WRITTEN, f"journalctl {SINCE} --grep={self.marker} --output=verbose"
        if now["received"] <= sent["received"]:
            return JOURNAL, "systemctl status wazuh-agent wazuh-relay"
        if now["passed"] <= sent["passed"]:
            return READ, "journalctl --unit=wazuh-relay --lines=20"
        return SENT, f"journalctl {self.settings['field']}={application} --lines=20"

    def trace(self):
        """
        Returns:
            What ``send`` returned, with the last station each marker reached.
        """
        journalled = self.journalled()
        results = {}
        for target in self.settings["targets"]:
            application = target["application"]
            result = dict(self.settings["sent"][application])
            if result["station"] == WRITTEN:
                station, command = self.follow(application, journalled)
                result.update(station=station, next=command)
            results[application] = result
        return results


def main():
    host = Host(json.load(sys.stdin))
    print(json.dumps({"send": host.send, "trace": host.trace}[sys.argv[1]]()))


if __name__ == "__main__":
    main()
