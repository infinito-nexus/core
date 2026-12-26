#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import yaml

PULL_TIMEOUT = 1800
COPY_TIMEOUT = 1800
INSPECT_TIMEOUT = 60
BUILDER = "registry-mirror"
MACHINES = {"x86_64": "amd64", "aarch64": "arm64"}
DEFAULT_VARIANTS = {"amd64": "v1", "arm64": "v8"}
MASKED_LOGIN = "xxxxx:xxxxx@"
NODE_PLATFORM = "{{json .Description.Platform}}"
DAEMON_ROUTE = (
    '{"mirrors":{{json .RegistryConfig.Mirrors}},"http":{{json .HTTPProxy}},'
    '"https":{{json .HTTPSProxy}},"no":{{json .NoProxy}}}'
)


def run(cmd: list[str], timeout: int = 600) -> int:
    print(f">>> {' '.join(cmd)}", file=sys.stderr)
    try:
        return subprocess.run(cmd, check=False, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f">>> TIMEOUT after {timeout}s: {' '.join(cmd)}", file=sys.stderr)
        return 124


def daemon_answer(cmd: list[str]) -> str:
    return subprocess.run(
        cmd, check=True, stdout=subprocess.PIPE, text=True, timeout=INSPECT_TIMEOUT
    ).stdout


def buildx(args: list[str], env: dict[str, str], timeout: int) -> str | None:
    cmd = ["docker", "buildx", *args]
    print(f">>> {' '.join(cmd)}", file=sys.stderr)
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.PIPE,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print(f">>> TIMEOUT after {timeout}s: {' '.join(cmd)}", file=sys.stderr)
        return None
    return proc.stdout if proc.returncode == 0 else None


def manifest_exists(image: str) -> bool:
    rc = subprocess.run(
        ["docker", "manifest", "inspect", "--insecure", image],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode
    return rc == 0


def local_image_id(image: str) -> str:
    proc = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        check=False,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def platform_name(platform: dict[str, str]) -> str:
    system = platform["os"]
    architecture = MACHINES.get(platform["architecture"], platform["architecture"])
    variant = platform.get("variant", "")
    if variant in ("", DEFAULT_VARIANTS.get(architecture)):
        return f"{system}/{architecture}"
    return f"{system}/{architecture}/{variant}"


def cluster_platforms() -> set[str]:
    nodes = daemon_answer(["docker", "node", "ls", "--quiet"]).split()
    inspect = ["docker", "node", "inspect", "--format", NODE_PLATFORM]
    needed = set()
    reports = daemon_answer([*inspect, *nodes]).splitlines()
    for node, report in zip(nodes, reports, strict=True):
        platform = {name.lower(): value for name, value in json.loads(report).items()}
        if not platform:
            print(f">>> node {node} reports no platform yet", file=sys.stderr)
            continue
        needed.add(platform_name(platform))
    if not needed:
        raise RuntimeError("no node of the swarm reports its platform")
    return needed


def digests(descriptors: list[dict]) -> dict[str, str]:
    return {
        platform_name(entry["platform"]): entry["digest"]
        for entry in descriptors
        if (entry.get("platform") or {}).get("architecture")
    }


def held_platforms(image: str) -> dict[str, str] | None:
    """
    Returns:
        The manifest digest of each platform the image names, or ``None`` when
        its registry, the only one that is asked, does not serve it.
    """
    proc = subprocess.run(
        ["docker", "manifest", "inspect", "--verbose", "--insecure", image],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if proc.returncode != 0:
        return None
    answer = json.loads(proc.stdout)
    entries = answer if isinstance(answer, list) else [answer]
    return digests([entry["Descriptor"] for entry in entries])


def lacking(needed: set[str], held: dict[str, str] | None) -> list[str]:
    return sorted(needed - held.keys()) if held else []


def buildkit_config(prefix: str, mirrors: list[str]) -> str:
    """
    Args:
        prefix: registry host with trailing slash, reached over plain HTTP.
        mirrors: the Docker Hub mirror URLs of the daemon.

    Returns:
        The BuildKit config that makes buildx use the same registries.
    """
    parsed = [urlsplit(mirror) for mirror in mirrors]
    plain = [
        prefix.rstrip("/"),
        *(url.netloc for url in parsed if url.scheme == "http"),
    ]
    sections = [
        f"[registry.{json.dumps(host)}]\nhttp = true\n" for host in dict.fromkeys(plain)
    ]
    if parsed:
        hosts = json.dumps([url.netloc for url in parsed])
        sections.append(f'[registry."docker.io"]\nmirrors = {hosts}\n')
    return "".join(sections)


def open_builder(state: Path, prefix: str) -> dict[str, str]:
    """Register a builder that takes the daemon's route to the registries.

    Args:
        state: empty directory that holds the builder; nothing is started.
        prefix: registry host with trailing slash.

    Returns:
        The environment every buildx call needs to find that builder.
    """
    route = json.loads(daemon_answer(["docker", "info", "--format", DAEMON_ROUTE]))
    proxies = {
        "HTTP_PROXY": route["http"],
        "HTTPS_PROXY": route["https"],
        "NO_PROXY": route["no"],
    }
    for name, value in proxies.items():
        if MASKED_LOGIN in value and name not in os.environ:
            print(
                f">>> docker info hides the login of the proxy; set {name}",
                file=sys.stderr,
            )
    env = {
        **{name: value for name, value in proxies.items() if value},
        **os.environ,
        "BUILDX_CONFIG": str(state),
    }
    config = state / "buildkitd.toml"
    config.write_text(buildkit_config(prefix, route["mirrors"] or []))
    create = ["create", "--name", BUILDER, "--driver", "docker-container"]
    create += ["--buildkitd-config", str(config)]
    buildx(create, env, INSPECT_TIMEOUT)
    return env


def keep_or_fail(image: str, held: dict[str, str] | None, reason: str) -> None:
    if held is None:
        raise RuntimeError(f"{image} is not in the registry: {reason}")
    print(f">>> keep {image}: {reason}", file=sys.stderr)


def pull_and_push(images: dict[str, dict[str, str] | None], prefix: str) -> None:
    """
    Args:
        images: targets, each with what ``held_platforms`` returned for it.
        prefix: registry host with trailing slash.
    """
    pulled: list[tuple[str, str]] = []
    for image, held in images.items():
        upstream = image.removeprefix(prefix)
        rc = run(["docker", "pull", upstream], timeout=PULL_TIMEOUT)
        if rc != 0:
            keep_or_fail(image, held, f"docker pull {upstream} failed (rc={rc})")
            continue
        rc = run(["docker", "tag", upstream, image])
        if rc != 0:
            raise RuntimeError(f"docker tag {upstream} {image} failed (rc={rc})")
        pulled.append((upstream, image))
    for _, image in pulled:
        rc = run(["docker", "push", image])
        if rc != 0:
            raise RuntimeError(f"docker push {image} failed (rc={rc})")
    for upstream, image in pulled:
        run(["docker", "rmi", image, upstream])


def copy(image: str, prefix: str, platforms: list[str], env: dict[str, str]) -> bool:
    """
    Args:
        image: target in the cluster registry.
        prefix: registry host with trailing slash.
        platforms: what to take of the source, empty for all of it.
        env: the environment ``open_builder`` returned.
    """
    args = ["imagetools", "create", "--builder", BUILDER, "--prefer-index=false"]
    for platform in platforms:
        args += ["--platform", platform]
    args += ["--tag", image, image.removeprefix(prefix)]
    return buildx(args, env, COPY_TIMEOUT) is not None


def copy_needed(
    *,
    image: str,
    prefix: str,
    needed: set[str],
    held: dict[str, str] | None,
    follow_tag: bool,
    env: dict[str, str],
) -> None:
    """Copy the needed platforms, as far as the upstream offers more than is held.

    Args:
        image: target in the cluster registry.
        prefix: registry host with trailing slash.
        needed: the platforms of the nodes.
        held: what ``held_platforms`` returned for the target.
        follow_tag: also copy again when the upstream tag moved.
        env: the environment ``open_builder`` returned.
    """
    upstream = image.removeprefix(prefix)
    inspect = ["imagetools", "inspect", "--builder", BUILDER, "--raw", upstream]
    raw = buildx(inspect, env, INSPECT_TIMEOUT)
    if raw is None:
        keep_or_fail(image, held, f"no registry serves {upstream}")
        return
    source = json.loads(raw)
    offered = digests(source.get("manifests", []))
    usable = {name: offered[name] for name in needed & offered.keys()}
    if held is None:
        outdated = True
    elif follow_tag:
        outdated = not offered or not usable.items() <= held.items()
    else:
        outdated = needed & held.keys() < usable.keys()
    platforms = sorted(needed) if "manifests" in source else []
    if outdated and not copy(image, prefix, platforms, env):
        keep_or_fail(image, held, f"the copy of {upstream} failed")


def mirror(*, images: list[str], prefix: str, follow_tag: bool) -> None:
    """Make the registry serve every image for the platforms of the nodes.

    Args:
        images: references carrying the registry prefix.
        prefix: registry host with trailing slash.
        follow_tag: also mirror again when the upstream tag moved.
    """
    if not images:
        return
    needed = cluster_platforms()
    print(f">>> cluster platforms: {', '.join(sorted(needed))}", file=sys.stderr)
    through_store: dict[str, dict[str, str] | None] = {}
    through_buildx: dict[str, dict[str, str] | None] = {}
    for image in dict.fromkeys(images):
        pinned = "@" in image
        held = held_platforms(image)
        wanted = follow_tag or lacking(needed, held)
        if held is not None and (pinned or not wanted):
            print(f">>> skip push (already in registry): {image}", file=sys.stderr)
        elif pinned or len(needed) > 1:
            through_buildx[image] = held
        else:
            through_store[image] = held
    pull_and_push(through_store, prefix)
    with tempfile.TemporaryDirectory() as state:
        env = open_builder(Path(state), prefix) if through_buildx else {}
        for image, held in through_buildx.items():
            if "@" not in image:
                copy_needed(
                    image=image,
                    prefix=prefix,
                    needed=needed,
                    held=held,
                    follow_tag=follow_tag,
                    env=env,
                )
            elif not copy(image, prefix, [], env) or held_platforms(image) is None:
                raise RuntimeError(f"no copy of {image} under its digest")
    for image in dict.fromkeys(images):
        for name in lacking(needed, held_platforms(image)):
            print(f">>> {image} lacks {name}", file=sys.stderr)


def seed(*, images: list[str], prefix: str, follow_tag: bool) -> int:
    """
    Args:
        images: references carrying the registry prefix that no stack deploys.
        prefix: registry host with trailing slash, e.g. ``"host:5000/"``.
        follow_tag: also mirror again when the upstream tag moved.

    Returns:
        0 once the registry serves every image.
    """
    for image in images:
        if not image.startswith(prefix):
            raise RuntimeError(f"{image} lacks the registry prefix {prefix}")
    mirror(images=images, prefix=prefix, follow_tag=follow_tag)
    return 0


IMAGE_ID_LABEL = "infinito.image-id"


def _label_image_id(svc: dict, image_id: str) -> bool:
    """Pin the local image ID as a container label; True when it changed.

    Args:
        svc: one compose service, mutated in place.
        image_id: ID of the locally built image the service runs.
    """
    labels = svc.get("labels")
    if isinstance(labels, list):
        entry = f"{IMAGE_ID_LABEL}={image_id}"
        if entry in labels:
            return False
        svc["labels"] = [
            *(
                item
                for item in labels
                if not str(item).startswith(f"{IMAGE_ID_LABEL}=")
            ),
            entry,
        ]
        return True
    current = labels if isinstance(labels, dict) else {}
    if current.get(IMAGE_ID_LABEL) == image_id:
        return False
    svc["labels"] = {**current, IMAGE_ID_LABEL: image_id}
    return True


def sync(*, compose_file: Path, prefix: str) -> int:
    with compose_file.open() as f:
        doc = yaml.safe_load(f)  # nocheck: direct-yaml

    services = (doc or {}).get("services") or {}
    if not isinstance(services, dict):
        return 0

    built: list[str] = []
    external: list[str] = []
    changed = False

    locally_built = {
        svc["image"].removeprefix(prefix)
        for svc in services.values()
        if isinstance(svc, dict)
        and "build" in svc
        and isinstance(svc.get("image"), str)
    }

    for svc in services.values():
        if not isinstance(svc, dict):
            continue
        image = svc.get("image")
        if not isinstance(image, str) or not image:
            continue

        name = image.removeprefix(prefix)
        target = f"{prefix}{name}"
        if image != target:
            if "build" in svc:
                rc = run(["docker", "tag", image, target])
                if rc != 0:
                    raise RuntimeError(f"docker tag {image} {target} failed (rc={rc})")
            svc["image"] = target
            changed = True
        (built if name in locally_built else external).append(target)

    for svc in services.values():
        if not isinstance(svc, dict) or not isinstance(svc.get("image"), str):
            continue
        if svc["image"].removeprefix(prefix) not in locally_built:
            continue
        image_id = local_image_id(svc["image"])
        if image_id and _label_image_id(svc, image_id):
            changed = True

    if changed:
        with compose_file.open("w") as f:
            yaml.safe_dump(
                doc, f, sort_keys=False, default_flow_style=False
            )  # nocheck: direct-yaml

    mirror(images=external, prefix=prefix, follow_tag=False)

    pushed_file = compose_file.parent / ".pushed-images.json"
    pushed = json.loads(pushed_file.read_text()) if pushed_file.is_file() else {}
    for image in built:
        image_id = local_image_id(image)
        if manifest_exists(image) and pushed.get(image, "") == image_id:
            print(f">>> skip push (already in registry): {image}", file=sys.stderr)
            continue
        rc = run(["docker", "push", image])
        if rc != 0:
            raise RuntimeError(f"docker push {image} failed (rc={rc})")
        if image_id:
            pushed[image] = image_id
    pushed_file.write_text(json.dumps(pushed, indent=2, sort_keys=True))

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Mirror upstream images and retag locally-built compose images "
            "with the swarm registry prefix, push them, and rewrite "
            "compose.yml so subsequent `docker stack deploy "
            "--resolve-image never` references the registry-qualified names."
        )
    )
    target = ap.add_mutually_exclusive_group(required=True)
    target.add_argument("--chdir", help="Compose instance directory")
    target.add_argument(
        "--image",
        action="append",
        help="Registry-prefixed image to mirror without a compose file; repeatable",
    )
    ap.add_argument(
        "--follow-tag",
        action="store_true",
        help="Mirror an --image again when its upstream tag moved",
    )
    ap.add_argument(
        "--registry-prefix",
        required=True,
        help='Registry host with trailing slash, e.g. "host:5000/"',
    )
    args = ap.parse_args()

    prefix = args.registry_prefix
    if not prefix:
        return 0

    if args.image:
        return seed(images=args.image, prefix=prefix, follow_tag=args.follow_tag)

    compose_file = Path(args.chdir) / "compose.yml"
    if not compose_file.is_file():
        raise RuntimeError(f"compose.yml not found at {compose_file}")

    return sync(compose_file=compose_file, prefix=prefix)


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(rc)
