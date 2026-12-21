#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

PULL_TIMEOUT = 1800


def run(cmd: list[str], timeout: int = 600) -> int:
    print(f">>> {' '.join(cmd)}", file=sys.stderr)
    try:
        return subprocess.run(cmd, check=False, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f">>> TIMEOUT after {timeout}s: {' '.join(cmd)}", file=sys.stderr)
        return 124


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


def _pull_and_tag(upstream: str, image: str) -> None:
    rc = run(["docker", "pull", upstream], timeout=PULL_TIMEOUT)
    if rc != 0:
        raise RuntimeError(f"docker pull {upstream} failed (rc={rc})")
    rc = run(["docker", "tag", upstream, image])
    if rc != 0:
        raise RuntimeError(f"docker tag {upstream} {image} failed (rc={rc})")


def seed(*, images: list[str], prefix: str) -> int:
    """
    Args:
        images: references carrying the registry prefix, e.g. the image of a
            node-local compose project that ``docker stack deploy`` never sees.
        prefix: registry host with trailing slash, e.g. ``"host:5000/"``.

    Returns:
        0 once every image has a manifest in the registry.
    """
    for image in dict.fromkeys(images):
        if not image.startswith(prefix):
            raise RuntimeError(f"{image} lacks the registry prefix {prefix}")
        if manifest_exists(image):
            print(f">>> skip seed (already in registry): {image}", file=sys.stderr)
            continue
        upstream = image[len(prefix) :]
        _pull_and_tag(upstream, image)
        rc = run(["docker", "push", image])
        if rc != 0:
            raise RuntimeError(f"docker push {image} failed (rc={rc})")
        run(["docker", "rmi", image, upstream])
    return 0


def sync(*, compose_file: Path, prefix: str) -> int:
    with compose_file.open() as f:
        doc = yaml.safe_load(f)  # nocheck: direct-yaml

    services = (doc or {}).get("services") or {}
    if not isinstance(services, dict):
        return 0

    targets: list[str] = []
    pulled: list[tuple[str, str]] = []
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

        if image.startswith(prefix):
            targets.append(image)
            upstream = image[len(prefix) :]
            if "build" in svc or manifest_exists(image) or upstream in locally_built:
                continue
            _pull_and_tag(upstream, image)
            pulled.append((upstream, image))
            continue

        if "build" in svc:
            new_image = f"{prefix}{image}"
            rc = run(["docker", "tag", image, new_image])
            if rc != 0:
                raise RuntimeError(f"docker tag {image} {new_image} failed (rc={rc})")
            svc["image"] = new_image
            targets.append(new_image)
            changed = True
            continue

        new_image = f"{prefix}{image}"
        svc["image"] = new_image
        targets.append(new_image)
        changed = True
        if manifest_exists(new_image):
            continue
        _pull_and_tag(image, new_image)
        pulled.append((image, new_image))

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

    pushed_file = compose_file.parent / ".pushed-images.json"
    pushed = json.loads(pushed_file.read_text()) if pushed_file.is_file() else {}
    for image in targets:
        image_id = (
            local_image_id(image) if image.removeprefix(prefix) in locally_built else ""
        )
        if manifest_exists(image) and pushed.get(image, "") == image_id:
            print(f">>> skip push (already in registry): {image}", file=sys.stderr)
            continue
        rc = run(["docker", "push", image])
        if rc != 0:
            raise RuntimeError(f"docker push {image} failed (rc={rc})")
        if image_id:
            pushed[image] = image_id
    pushed_file.write_text(json.dumps(pushed, indent=2, sort_keys=True))

    for upstream, image in dict.fromkeys(pulled):
        run(["docker", "rmi", image, upstream])

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Cache upstream images and retag locally-built compose images "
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
        help=(
            "Registry-prefixed image to mirror without a compose file, "
            "e.g. for a node-local project no stack deploy pushes; repeatable"
        ),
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
        return seed(images=args.image, prefix=prefix)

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
