from __future__ import annotations

import argparse
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

Transport = Callable[[str, str, "bytes | None"], int]


def snapshot_name(prefix: str, now: float) -> str:
    """Args:
        prefix: the name prefix.
        now: the epoch time of the snapshot.

    Returns:
        A snapshot name that sorts by time and never starts with the
        restore-request prefix of the Incus host helper.
    """
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now))}"


def https_transport(api: str, cert_dir: str, server_certificate: str) -> Transport:
    """Args:
        api: the Incus API endpoint, ``https://<host>:<port>``.
        cert_dir: the folder holding the instance's ``client.crt`` and
            ``client.key``.
        server_certificate: the PEM file of the Incus server, the only
            certificate the server may present; like the Incus client with a
            pinned certificate, the host name is not matched against it.

    Returns:
        A function that sends one request and returns its HTTP status.

    Raises:
        ValueError: no server certificate was given to pin.
    """
    if not server_certificate:
        raise ValueError("no Incus server certificate to pin")
    context = ssl.create_default_context(cafile=server_certificate)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    folder = Path(cert_dir)
    context.load_cert_chain(str(folder / "client.crt"), str(folder / "client.key"))

    def send(method: str, path: str, body: bytes | None) -> int:
        url = api.rstrip("/") + path
        request = urllib.request.Request(url, data=body, method=method)  # noqa: S310 - the Incus API endpoint comes from the deploy
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, context=context, timeout=30) as reply:  # noqa: S310 - the Incus API endpoint comes from the deploy
                return reply.status
        except urllib.error.HTTPError as error:
            return error.code

    return send


def take_snapshot(
    send: Transport,
    instance: str,
    project: str,
    name: str,
    tries: int = 60,
    pause: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Args:
        send: sends one request to the Incus API.
        instance: the instance to snapshot, this one.
        project: its Incus project.
        name: the snapshot name.
        tries: how often to look for the finished snapshot.
        pause: seconds between two looks.
        sleep: waits between two looks.

    Returns:
        True once the snapshot exists, False when Incus refused it or it
        never appeared.
    """
    own = f"/1.0/instances/{urllib.parse.quote(instance)}/snapshots"
    query = "?project=" + urllib.parse.quote(project)
    if send("POST", own + query, json.dumps({"name": name}).encode()) not in (
        200,
        201,
        202,
    ):
        return False
    for _ in range(tries):
        if send("GET", f"{own}/{urllib.parse.quote(name)}{query}", None) == 200:
            return True
        sleep(pause)
    return False


def main(
    argv: list | None = None,
    transport: Callable[..., Transport] = https_transport,
    now: Callable[[], float] = time.time,
) -> int:
    """Args:
        argv: the command line without the program name.
        transport: builds the request sender from the API and certificates.
        now: the clock.

    Returns:
        The exit code, non-zero when no snapshot was taken.
    """
    parser = argparse.ArgumentParser(prog="hermes-snapshot")
    parser.add_argument("--api", required=True)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--cert-dir", required=True)
    parser.add_argument("--server-certificate", required=True)
    parser.add_argument("--prefix", default="hermes")
    options = parser.parse_args(argv)
    name = snapshot_name(options.prefix, now())
    reason = "Incus refused it or it never appeared"
    try:
        send = transport(options.api, options.cert_dir, options.server_certificate)
        taken = take_snapshot(send, options.instance, options.project, name)
    except (OSError, ValueError) as error:
        taken, reason = False, str(error)
    if not taken:
        print(
            f"ALERT: snapshot {name} of {options.instance} was not taken: {reason}",
            file=sys.stderr,
        )
        return 1
    print(f"snapshot {name} of {options.instance} taken")
    return 0


if __name__ == "__main__":
    sys.exit(main())
