"""
Environment:
    REGISTRY_CACHE_TEST_DATA_TARGET: storage root of a vendor cache inside its
        container.
    REGISTRY_CACHE_TEST_FRONT: ``<gateway>:<port>`` of the vendor front.
    REGISTRY_CACHE_TEST_FRONT_CONTAINER: the front container, whose access log
        records every request a pull makes.
    REGISTRY_CACHE_TEST_IMAGES: JSON list of ``{image, version, digest}``, one
        image per vendor registry to prove.
    REGISTRY_CACHE_TEST_TIMEOUT: seconds to wait for a log line, a stored
        blob or the copy without a network to appear.
    REGISTRY_CACHE_TEST_VENDOR_PORT: port a vendor cache listens on inside
        its container.
    REGISTRY_CACHE_TEST_VENDOR_SERVICES: JSON map of vendor registry to the
        compose service of its cache.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

BLOBS = Path("docker/registry/v2/blobs/sha256")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
REQUEST = re.compile(
    r'"(?:GET|HEAD) /v2/(?P<path>\S+) HTTP/[0-9.]+" (?P<status>[0-9]{3})\b'
)
ACCEPT = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
KINDS = ("manifests", "blobs")
SERVED = 200
POLL_SECONDS = 1
WINDOW_GAP_SECONDS = 2


def requests(log: str, image: str) -> dict[str, set[int]]:
    """Args:
        log: the front's access log.
        image: ``<vendor>/<repository>``, the path the front routes.

    Returns:
        Every manifest or blob digest of *image* the log shows requested,
        with the statuses the front answered it with.
    """
    prefix = f"{image}/"
    found: dict[str, set[int]] = {}
    for match in REQUEST.finditer(log):
        path = match["path"]
        if not path.startswith(prefix):
            continue
        kind, _, reference = path[len(prefix) :].partition("/")
        if kind in KINDS and DIGEST.fullmatch(reference):
            found.setdefault(f"{kind}/{reference}", set()).add(int(match["status"]))
    return found


def snapshot(root: Path) -> dict[str, tuple[int, int, int]]:
    """Args:
        root: the storage root of one vendor cache on the host.

    Returns:
        Every stored blob, manifests included, by digest, with the inode,
        size and modification time of its data file.
    """
    stored: dict[str, tuple[int, int, int]] = {}
    for data in (root / BLOBS).glob("*/*/data"):
        stat = data.stat()
        stored[f"sha256:{data.parent.name}"] = (
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
        )
    return stored


def misses(
    requested: dict[str, set[int]],
    before: dict[str, tuple[int, int, int]],
    after: dict[str, tuple[int, int, int]],
    index: str,
) -> list[str]:
    """Args:
        requested: what ``requests`` read for the second pull.
        before: ``snapshot`` of the vendor cache before the second pull.
        after: ``snapshot`` of the vendor cache after the second pull.
        index: the pinned digest the pull names.

    Returns:
        Why the second pull was not served from the cache; empty for a hit.
    """
    found = []
    if f"manifests/{index}" not in requested:
        found.append(f"the pull never asked the front for {index}")
    if not any(key.startswith("blobs/") for key in requested):
        found.append("the pull fetched no blob, so the cache served nothing")
    for key, statuses in sorted(requested.items()):
        digest = key.partition("/")[2]
        if statuses != {SERVED}:
            found.append(f"{key} answered {sorted(statuses)}")
        if digest not in before:
            found.append(f"{key} was not cached before the pull, so it came upstream")
        elif after.get(digest) != before[digest]:
            found.append(f"{key} was stored again, so it came upstream")
    return found


def run(*argv: str) -> str:
    """Args:
        argv: a ``container`` command line without the executable.

    Returns:
        Its stdout and stderr.
    """
    done = subprocess.run(
        ["container", *argv],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout + done.stderr


def cache_container(service: str) -> str:
    """Args:
        service: the compose service of one vendor cache.

    Returns:
        The id of its running container.
    """
    ids = run(
        "ps", "-q", "--filter", f"label=com.docker.compose.service={service}"
    ).split()
    if len(ids) != 1:
        raise SystemExit(f"FAIL: {len(ids)} running containers for {service}")
    return ids[0]


def storage_root(cache: str, target: str) -> Path:
    """Args:
        cache: the container of one vendor cache.
        target: its storage root inside the container.

    Returns:
        The host path of that storage root.
    """
    mounts = json.loads(run("inspect", "--format", "{{json .Mounts}}", cache))
    sources = [m["Source"] for m in mounts if m.get("Destination") == target]
    if len(sources) != 1:
        raise SystemExit(f"FAIL: {cache} mounts no single volume at {target}")
    return Path(sources[0])


def serves(cache: str, url: str, seconds: float) -> bool:
    """Args:
        cache: the container to ask from inside.
        url: a manifest or blob it may serve.
        seconds: how long the answer may take.

    Returns:
        Whether it answers with that content in time.
    """
    argv = ["wget", "-q", "-O", "/dev/null", "--header", f"Accept: {ACCEPT}", url]
    try:
        done = subprocess.run(
            ["container", "exec", cache, *argv],
            capture_output=True,
            check=False,
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0


def outage_misses(cache: str, paths: list[str], port: str, timeout: int) -> list[str]:
    """Args:
        cache: the container of one vendor cache.
        paths: every ``<repository>/<manifests|blobs>/<reference>`` it has
            served before.
        port: the port it listens on inside the container.
        timeout: seconds to wait for the answers.

    Returns:
        What a copy of the cache, started on its storage without a network,
        does not serve of *paths*; empty when it serves them all.
    """
    config = json.loads(run("inspect", "--format", "{{json .Config}}", cache))
    env = [flag for item in config["Env"] for flag in ("--env", item)]
    isolation = ["--network", "none", f"--volumes-from={cache}:ro"]
    command = [*config["Entrypoint"], *config["Cmd"]]
    process = ["--entrypoint", command[0], config["Image"], *command[1:]]
    copy = f"registry-cache-outage-{uuid.uuid4().hex}"
    try:
        run("create", "--name", copy, *isolation, *env, *process)
        run("start", copy)
        deadline = time.time() + timeout
        gone = []
        for path in paths:
            url = f"http://127.0.0.1:{port}/v2/{path}"
            while True:
                left = max(deadline - time.time(), POLL_SECONDS)
                served = serves(copy, url, left)
                if served or time.time() >= deadline:
                    break
                time.sleep(POLL_SECONDS)
            if not served:
                gone.append(path)
        state = run(
            "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", copy
        ).strip()
        return [
            f"without a network the cache does not serve {path} ({state})"
            for path in gone
        ]
    finally:
        subprocess.run(
            ["container", "rm", "--force", copy], capture_output=True, check=False
        )


def settled_requests(
    front: str, since: float, image: str, index: str, deadline: float
) -> dict[str, set[int]]:
    """Args:
        front: the front container.
        since: epoch second the pull started.
        image: ``<vendor>/<repository>``.
        index: the pinned digest the pull names.
        deadline: epoch second to give up waiting for the log.

    Returns:
        The requests of the pull once two reads of the log agree.
    """
    previous: dict[str, set[int]] | None = None
    while True:
        current = requests(run("logs", "--since", f"{since:.6f}", front), image)
        if current == previous and f"manifests/{index}" in current:
            return current
        if time.time() >= deadline:
            return current
        previous = current
        time.sleep(POLL_SECONDS)


def stored(
    root: Path, digests: set[str], deadline: float
) -> dict[str, tuple[int, int, int]]:
    """Args:
        root: the storage root of one vendor cache on the host.
        digests: what the first pull requested.
        deadline: epoch second to give up waiting for the cache to commit.

    Returns:
        ``snapshot`` of the cache once it holds every digest, or at the deadline.
    """
    while True:
        current = snapshot(root)
        if digests <= current.keys() or time.time() >= deadline:
            return current
        time.sleep(POLL_SECONDS)


def pull(reference: str) -> float:
    """Args:
        reference: what to pull.

    Returns:
        The epoch second the pull started.
    """
    started = time.time()
    run("pull", "--quiet", reference)
    return started


def remove(reference: str) -> None:
    """Args:
    reference: what to remove from the local image store, if present.
    """
    subprocess.run(["container", "rmi", reference], capture_output=True, check=False)


def prove(entry: dict[str, str], env: dict[str, str]) -> tuple[list[str], int]:
    """Args:
        entry: one ``{image, version, digest}`` of REGISTRY_CACHE_TEST_IMAGES.
        env: the process environment.

    Returns:
        Why the image's second pull missed the cache or what of it was gone
        without the vendor, empty for a hit, and how many blobs that pull
        fetched.
    """
    image, digest = entry["image"], entry["digest"]
    vendor, repository = image.split("/", 1)
    services = json.loads(env["REGISTRY_CACHE_TEST_VENDOR_SERVICES"])
    if vendor not in services:
        return [f"the front serves no {vendor}"], 0
    front = env["REGISTRY_CACHE_TEST_FRONT"]
    container = env["REGISTRY_CACHE_TEST_FRONT_CONTAINER"]
    timeout = int(env["REGISTRY_CACHE_TEST_TIMEOUT"])
    cache = cache_container(services[vendor])
    root = storage_root(cache, env["REGISTRY_CACHE_TEST_DATA_TARGET"])
    tagged = f"{front}/{image}:{entry['version']}"
    reference = f"{tagged}@{digest}"
    pinned = f"{front}/{image}@{digest}"

    remove(pinned)
    started = pull(reference)
    first = settled_requests(container, started, image, digest, started + timeout)
    digests = {key.partition("/")[2] for key in first}
    before = stored(root, digests, time.time() + timeout)
    remove(pinned)
    time.sleep(WINDOW_GAP_SECONDS)
    started = pull(reference)
    second = settled_requests(container, started, image, digest, started + timeout)
    after = snapshot(root)
    pull(tagged)
    remove(tagged)
    remove(pinned)
    blobs = sum(key.startswith("blobs/") for key in second)
    parts = [f"manifests/{entry['version']}", *sorted(second)]
    outage = outage_misses(
        cache,
        [f"{repository}/{part}" for part in parts],
        env["REGISTRY_CACHE_TEST_VENDOR_PORT"],
        timeout,
    )
    return misses(second, before, after, digest) + outage, blobs


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def main() -> int:
    signal.signal(signal.SIGTERM, _terminate)
    env = dict(os.environ)
    if not json.loads(env["REGISTRY_CACHE_TEST_VENDOR_SERVICES"]):
        print("SKIP: the registry cache serves no vendor registry on this host")
        return 0
    failed = False
    for entry in json.loads(env["REGISTRY_CACHE_TEST_IMAGES"]):
        vendor = entry["image"].split("/", 1)[0]
        pinned = f"{entry['image']}@{entry['digest']}"
        try:
            found, blobs = prove(entry, env)
        except subprocess.CalledProcessError as exc:
            command = " ".join(exc.cmd[:2])
            found, blobs = [f"{command}: {exc.stdout}{exc.stderr}".strip()], 0
        if found:
            failed = True
            print(f"vendor-cache MISS {vendor} {pinned}: " + "; ".join(found))
        else:
            print(
                f"vendor-cache HIT {vendor} {pinned}: {blobs} blobs from the cache, "
                f"{entry['version']} served without a network"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
