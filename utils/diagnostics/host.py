from __future__ import annotations

import json
import os
import shutil
from typing import TYPE_CHECKING

import best_effort

if TYPE_CHECKING:
    from pathlib import Path

_PROBE_HOSTS = ("deb.debian.org", "ghcr.io", "repo.packagist.org")
_SSHD_LOGIN_SETTINGS = ("permitrootlogin", "authorizedkeysfile", "pubkeyauthentication")
_ROOT_AUTHORIZED_KEYS = "/root/.ssh/authorized_keys"
_DNSMASQ_DIRS = (
    "$(sed -n 's|^ *conf-dir=\\([^,[:space:]]*\\).*|\\1|p' /etc/dnsmasq.conf)"
)
_INZONE_PROBE = f"getent hosts rescue-probe.$(grep -rhs '^ *address=/' /etc/dnsmasq.conf {_DNSMASQ_DIRS} | awk -F/ '{{print $2;exit}}')"


def collect_host(out: Path, app_id: str, context: str, stamp: str) -> None:
    hostname = best_effort.run(["hostname"]).stdout.decode(errors="replace").strip()
    best_effort.write(
        out / "meta.txt",
        f"application_id: {app_id}\ncontext: {context}\ncaptured_utc: {stamp}\nhost: {hostname}\n".encode(),
    )
    best_effort.capture(out, "system.txt", ["uname", "-a"])
    for name, cmd in (
        ("df.txt", ["df", "-h"]),
        ("df-inodes.txt", ["df", "-i"]),
        ("free.txt", ["free", "-m"]),
        ("uptime.txt", ["uptime"]),
        ("systemctl.txt", ["systemctl", "list-units", "--all", "--no-pager"]),
        ("ip-addr.txt", ["ip", "-4", "addr"]),
        ("ip-route.txt", ["ip", "-4", "route"]),
        ("ip-neigh.txt", ["ip", "-4", "neigh"]),
        ("firewall-rules.txt", ["iptables-save"]),
        ("sockets-udp.txt", ["ss", "-lunp"]),
        ("sockets-tcp.txt", ["ss", "-lntp"]),
        ("processes.txt", ["ps", "-eo", "pid,ppid,stat,etimes,rss,comm"]),
        ("dnsmasq-conf-d.txt", ["grep", "-rH", ".", "/etc/dnsmasq.d"]),
        ("resolve-inzone.txt", ["sh", "-c", _INZONE_PROBE]),
        ("zfs-dev.txt", ["ls", "-l", "/dev/zfs"]),
        ("zfs-version.txt", ["zfs", "version"]),
    ):
        best_effort.capture(out, name, cmd)
    collect_resolver_probes(out)
    collect_dnsmasq_introspection(out)
    for path in (
        "/etc/os-release",
        "/etc/resolv.conf",
        "/etc/nsswitch.conf",
        "/etc/hosts",
        "/etc/dnsmasq.conf",
        os.environ["INFINITO_DNS53_SAMPLER_LOG"],
        "/etc/docker/daemon.json",
        "/proc/modules",
        "/proc/devices",
        "/proc/misc",
        "/proc/net/udp",
        "/proc/net/tcp",
        "/proc/net/udp6",
        "/proc/net/tcp6",
        "/proc/net/snmp",
        "/proc/net/netstat",
        "/proc/net/stat/nf_conntrack",
    ):
        best_effort.capture(out, best_effort.source_name(path), ["cat", path])
    best_effort.capture(out, "dmesg.txt", ["dmesg", "-T"])
    for name, cmd in (
        ("journal.txt", ["journalctl", "-b", "--no-pager"]),
        ("journal-warnings.txt", ["journalctl", "-b", "-p", "warning", "--no-pager"]),
        ("journal-errors.txt", ["journalctl", "-b", "-p", "err", "--no-pager"]),
    ):
        best_effort.capture(out, name, cmd, timeout=best_effort.JOURNAL_TIMEOUT)
    collect_service_state(out)
    collect_ssh_login(out, _ROOT_AUTHORIZED_KEYS)


def collect_ssh_login(out: Path, authorized_keys: str) -> None:
    """Args:
    out: the snapshot directory.
    authorized_keys: the ``authorized_keys`` file of root.
    """
    settings = best_effort.run(["sshd", "-T"])
    kept = [
        line
        for line in settings.stdout.decode(errors="replace").splitlines()
        if line.split()[:1] and line.split()[0].lower() in _SSHD_LOGIN_SETTINGS
    ]
    best_effort.write(
        out / "sshd-login.txt",
        ("\n".join(kept) + "\n").encode()
        if kept
        else f"[no login setting, exit {settings.returncode}]\n".encode()
        + settings.stderr,
    )
    keys = best_effort.run(["ssh-keygen", "-l", "-f", authorized_keys])
    best_effort.record(
        out / "root-authorized-keys.txt",
        without_key_comments(keys.stdout) + keys.stderr,
        keys.returncode,
    )


def without_key_comments(listing: bytes) -> bytes:
    """Args:
    listing: ``ssh-keygen -l`` output, one ``bits fingerprint comment (type)``
        line per key; the comment often names a person.

    Returns:
        the listing with every key's comment dropped.
    """
    return "".join(
        " ".join(fields[:2] + fields[2:][-1:]) + "\n"
        for fields in (
            line.split() for line in listing.decode(errors="replace").splitlines()
        )
        if fields
    ).encode()


def collect_dnsmasq_introspection(out: Path) -> None:
    """fd table and rlimits of every live dnsmasq process."""
    for pid in " ".join(best_effort.list_lines(["pidof", "dnsmasq"])).split():
        best_effort.capture(
            out, f"dnsmasq-{pid}-fd.txt", ["ls", "-l", f"/proc/{pid}/fd"]
        )
        best_effort.capture(
            out, f"dnsmasq-{pid}-limits.txt", ["cat", f"/proc/{pid}/limits"]
        )


def daemon_json_dns() -> list[str]:
    """Nameservers pinned under the ``dns`` key of /etc/docker/daemon.json.

    A Tor node's resolv.conf names only the local dnsmasq, so probing its
    entries alone cannot say whether the pinned upstream was still alive when
    that dnsmasq went silent. Anything unreadable or keyless yields [].
    """
    proc = best_effort.run(["cat", "/etc/docker/daemon.json"])
    if proc.returncode != 0:
        return []
    try:
        dns = json.loads(proc.stdout.decode(errors="replace")).get("dns")
    except ValueError:
        return []
    if not isinstance(dns, list):
        return []
    return [str(server) for server in dns]


def collect_resolver_probes(out: Path) -> None:
    """Resolve each probed name, once through the stack and once per nameserver."""
    tool = next(
        (
            argv
            for argv in (
                ["dig", "+time=3", "+tries=1"],
                ["nslookup", "-timeout=3"],
            )
            if shutil.which(argv[0])
        ),
        None,
    )
    servers = [
        parts[1]
        for parts in (
            line.split() for line in best_effort.list_lines(["cat", "/etc/resolv.conf"])
        )
        if parts[:1] == ["nameserver"] and len(parts) > 1
    ]
    servers += [server for server in daemon_json_dns() if server not in servers]
    for host in _PROBE_HOSTS:
        best_effort.capture(
            out, f"resolve-{best_effort.source_name(host)}", ["getent", "hosts", host]
        )
        if not tool:
            continue
        for server in servers:
            argv = (
                [*tool, f"@{server}", host, "A"]
                if tool[0] == "dig"
                else [*tool, host, server]
            )
            best_effort.capture(
                out, f"resolve-{best_effort.source_name(f'{host}-via-{server}')}", argv
            )


def collect_service_state(out: Path) -> None:
    """Dump per-service liveness for every loaded service unit.

    ``systemctl list-units`` reports a forking unit as active/running while its
    guessed main process is gone, and the containers carry no ``ps``, so the
    unit table alone cannot answer whether a daemon is still there. MainPID and
    NRestarts can.
    """
    units = [
        line.split()[0]
        for line in best_effort.list_lines(
            ["systemctl", "list-units", "--type=service", "--all", "--no-pager"]
        )
        if line.split() and line.split()[0].endswith(".service")
    ]
    if not units:
        return
    best_effort.capture(
        out,
        "service-state.txt",
        [
            "systemctl",
            "show",
            "--property=Id,ActiveState,SubState,MainPID,NRestarts,ExecMainStatus,ExecMainStartTimestamp",
            *units,
        ],
    )
