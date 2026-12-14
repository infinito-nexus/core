"""Whether an external IPv6 client relays mail through an SMTP port published on IPv6.

A client container joins the outer network of the infinito container and
opens an SMTP session to the infinito container's IPv6 address on it, at
port 25, for every container of the inner Docker that publishes that host
port on an IPv6 address. It greets, sends the null reverse path and names a
recipient in a domain no role hosts. The greeting and the reverse path must be
accepted, which proves the session reached the mail server, and the recipient
must be refused permanently.

CLI: ``python -m cli.meta.ci.ipv6.relay --container <infinito container>
--client <image> --recipient <address>``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address
from typing import TYPE_CHECKING

from cli.meta.ci.ipv6.isolation import uplink
from cli.meta.ci.ipv6.reachability import checked

if TYPE_CHECKING:
    from cli.meta.ci.ipv6.reachability import Runner

SMTP_PORT = 25
STAGES = ("greeting", "ehlo", "mail", "rcpt")
ACCEPTED = (220, 250, 250)
DIALOGUE = (
    "import smtplib, sys\n"
    "host, port, recipient = sys.argv[1], int(sys.argv[2]), sys.argv[3]\n"
    "client = smtplib.SMTP(timeout=30)\n"
    "steps = (\n"
    "    lambda: client.connect(host, port),\n"
    "    lambda: client.ehlo('relay-probe.invalid'),\n"
    "    lambda: client.mail(''),\n"
    "    lambda: client.rcpt(recipient),\n"
    ")\n"
    "for step in steps:\n"
    "    try:\n"
    "        code, text = step()\n"
    "    except OSError as exc:\n"
    "        print(0, type(exc).__name__)\n"
    "        break\n"
    "    print(code, text.decode(errors='replace').replace('\\n', ' '))\n"
    "client.close()\n"
)


@dataclass(frozen=True)
class Reply:
    """One SMTP reply of the session.

    Args:
        code: the reply code, ``0`` when the client raised instead.
        text: the reply text, or the name of the exception the client raised.
    """

    code: int
    text: str

    def __str__(self) -> str:
        return f"{self.code} {self.text}".strip()


@dataclass(frozen=True)
class Session:
    """The relay attempt through one container's SMTP publish.

    Args:
        container: the container that publishes port 25 on IPv6.
        address: the infinito container's IPv6 address the client dialled.
        replies: the replies in the order of :data:`STAGES`, cut short when the
            client raised.
    """

    container: str
    address: IPv6Address
    replies: tuple[Reply, ...]

    @property
    def failure(self) -> str:
        """Why the session proves no refusal, empty when it does."""
        for stage, code, reply in zip(STAGES, ACCEPTED, self.replies, strict=False):
            if reply.code != code:
                return f"the {stage} got {reply}, so the session never asked to relay"
        if len(self.replies) < len(STAGES):
            stage = STAGES[len(self.replies)]
            return f"the {stage} got no reply"
        rcpt = self.replies[-1]
        if 200 <= rcpt.code < 300:
            return "relayed: the recipient was accepted"
        if not 500 <= rcpt.code < 600:
            return f"the recipient was not refused permanently ({rcpt})"
        return ""


def _on_ipv6(bindings: list[dict] | None) -> bool:
    for binding in bindings or []:
        host = binding["HostIp"]
        if binding["HostPort"] == str(SMTP_PORT) and (
            not host or ip_address(host).version == 6
        ):
            return True
    return False


def publishers(runner: Runner, container: str) -> list[str]:
    """The containers of the inner Docker that publish TCP port 25 on IPv6.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.
    """
    names = checked(
        runner,
        ["docker", "exec", container, "docker", "ps", "--format", "{{.Names}}"],
    ).split()
    if not names:
        return []
    inspected = json.loads(
        checked(runner, ["docker", "exec", container, "docker", "inspect", *names])
    )
    return sorted(
        item["Name"].lstrip("/")
        for item in inspected
        if any(
            key.endswith("/tcp") and _on_ipv6(bindings)
            for key, bindings in (item["NetworkSettings"]["Ports"] or {}).items()
        )
    )


def _parse(output: str) -> tuple[Reply, ...]:
    replies = []
    for line in output.splitlines():
        if not line.strip():
            continue
        code, _, text = line.partition(" ")
        replies.append(Reply(int(code), text.strip()))
    return tuple(replies)


def probe(
    runner: Runner, container: str, found: list[str], client: str, recipient: str
) -> list[Session]:
    """Try to relay through every SMTP publish from the outer network.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.
        found: what :func:`publishers` returned.
        client: the image of the client, a Python with ``smtplib``.
        recipient: an address in a domain no role hosts and whose name
            resolves, so the refusal comes from the relay check rather than
            from the recipient domain lookup.
    """
    if not found:
        return []
    network, via = uplink(runner, container)
    replies = _parse(
        checked(
            runner,
            [
                "docker",
                "run",
                "--rm",
                "--network",
                network,
                client,
                "python",
                "-c",
                DIALOGUE,
                str(via),
                str(SMTP_PORT),
                recipient,
            ],
        )
    )
    return [Session(name, via, replies) for name in found]
