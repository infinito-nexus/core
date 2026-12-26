#!/usr/bin/env python3
"""Stand in for the docker CLI of an amd64 manager and the registries behind it.

Args:
    STUB_STATE: JSON file that every command reads and rewrites. ``nodes`` holds
        what each node reports as its platform, ``registries`` and ``local`` map
        a reference to a manifest, ``route`` is the answer of ``docker info``,
        ``upstream_away`` and ``referrers`` switch a fault on, ``failing`` is the
        start of the commands that fail, or empty.
        ``requests`` receives every reference a registry was asked for,
        ``route_taken`` the BuildKit registries and the proxies of a copy.
    STUB_LOG: file that receives one line per command.
    STUB_REGISTRY: ``host:port`` of the plain HTTP registry the daemon trusts.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path

HOST = {"os": "linux", "architecture": "amd64"}
DEFAULT_VARIANTS = {"arm64": "v8"}
REFERRER = {"os": "unknown", "architecture": "unknown"}


def digest_of(manifest: dict) -> str:
    """
    Args:
        manifest: a single manifest with its ``digest`` or an index.

    Returns:
        The digest a registry serves it under.
    """
    if "digest" in manifest:
        return manifest["digest"]
    return f"sha256:{hashlib.sha256(json.dumps(manifest).encode()).hexdigest()}"


def published(reference: str, manifest: dict) -> dict[str, dict]:
    """
    Args:
        reference: ``name:tag`` or ``name@digest``.
        manifest: what is pushed there.

    Returns:
        The manifest under its tag, if it has one, and under its own digest.
    """
    tagged, _, pinned = reference.partition("@")
    name = tagged if pinned else tagged.rpartition(":")[0]
    entries = {f"{name}@{digest_of(manifest)}": manifest}
    return entries if pinned else {reference: manifest, **entries}


def fail(message: str) -> None:
    sys.exit(f"ERROR: {message}")


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def same(platform: dict, wanted: str) -> bool:
    system, architecture, *variant = wanted.split("/")
    default = DEFAULT_VARIANTS.get(architecture, "")
    return (platform["os"], platform["architecture"]) == (system, architecture) and (
        platform.get("variant", default) == (variant[0] if variant else default)
    )


class Docker:
    def __init__(self, argv: list[str], state: dict, registry: str) -> None:
        self.argv, self.state, self.registry = argv, state, registry

    def served(self, reference: str, *, plain_http: bool) -> dict:
        self.state["requests"].append(reference)
        if not reference.startswith(f"{self.registry}/"):
            if self.state["upstream_away"]:
                fail(f"{reference}: dial tcp: i/o timeout")
        elif not plain_http:
            fail("http: server gave HTTP response to HTTPS client")
        if reference not in self.state["registries"]:
            fail(f"{reference}: not found")
        return self.state["registries"][reference]

    def builder_config(self, name: str) -> Path:
        return Path(os.environ["BUILDX_CONFIG"]) / f"{name}.toml"

    def buildx_registries(self) -> dict:
        config = self.builder_config(option(self.argv, "--builder"))
        text = config.read_text()  # nocheck: cache-read  builder config
        return tomllib.loads(text)["registry"]

    def buildx_served(self, reference: str) -> dict:
        trusted = self.buildx_registries().get(self.registry, {})
        return self.served(reference, plain_http=trusted.get("http", False))

    def buildx_create(self) -> None:
        if option(self.argv, "--driver") != "docker-container":
            fail("only the docker-container driver takes a BuildKit config")
        name = option(self.argv, "--name")
        source = Path(option(self.argv, "--buildkitd-config"))
        config = source.read_text()  # nocheck: cache-read  builder config
        self.builder_config(name).write_text(config)
        print(name)

    def copy(self, reference: str) -> None:
        manifest = self.buildx_served(reference)
        wanted = [
            value
            for flag, value in zip(self.argv, self.argv[1:], strict=False)
            if flag == "--platform"
        ]
        entries = manifest.get("manifests", [manifest])
        if wanted:
            entries = [
                entry
                for entry in entries
                if any(same(entry["platform"], platform) for platform in wanted)
            ]
        if not entries:
            fail("none of the manifests match the provided platforms")
        if self.state["referrers"]:
            entries = [*entries, {"digest": "sha256:referrer", "platform": REFERRER}]
        if "manifests" in manifest or "--prefer-index=false" not in self.argv:
            manifest = {"manifests": entries}
        target = option(self.argv, "--tag")
        self.state["registries"] |= published(target, manifest)
        self.state["route_taken"] = {
            "registries": self.buildx_registries(),
            "http": os.environ.get("HTTP_PROXY"),
            "https": os.environ.get("HTTPS_PROXY"),
            "no": os.environ.get("NO_PROXY"),
        }

    def inspect_raw(self, reference: str) -> None:
        manifest = self.buildx_served(reference)
        print(json.dumps(manifest if "manifests" in manifest else {"config": {}}))

    def inspect_verbose(self, reference: str) -> None:
        manifest = self.served(reference, plain_http=True)
        if "manifests" in manifest:
            print(json.dumps([{"Descriptor": e} for e in manifest["manifests"]]))
        else:
            print(json.dumps({"Descriptor": manifest}))

    def pull(self, reference: str) -> None:
        manifest = self.served(reference, plain_http=True)
        if "manifests" in manifest:
            host = f"{HOST['os']}/{HOST['architecture']}"
            fitting = [e for e in manifest["manifests"] if same(e["platform"], host)]
            if not fitting:
                fail(f"no matching manifest for {host} in the manifest list entries")
            manifest = fitting[0]
        self.state["local"][reference] = manifest
        print(f"Status: Downloaded newer image for {reference}")

    def local(self, reference: str) -> dict:
        if reference not in self.state["local"]:
            fail(f"No such image: {reference}")
        return self.state["local"][reference]

    def main(self) -> None:
        failing = self.state["failing"]
        if failing and " ".join(self.argv).startswith(failing):
            fail("unexpected status: 500 Internal Server Error")
        match self.argv:
            case ["info", "--format", _]:
                print(json.dumps(self.state["route"]))
            case ["node", "ls", "--quiet"]:
                print("\n".join(self.state["nodes"]))
            case ["node", "inspect", "--format", _, *names]:
                print("\n".join(json.dumps(self.state["nodes"][n]) for n in names))
            case ["buildx", "create", *_]:
                self.buildx_create()
            case ["buildx", "imagetools", "inspect", *_, "--raw", reference]:
                self.inspect_raw(reference)
            case ["buildx", "imagetools", "create", *_, reference]:
                self.copy(reference)
            case ["manifest", "inspect", "--insecure", reference]:
                self.served(reference, plain_http=True)
            case ["manifest", "inspect", "--verbose", "--insecure", reference]:
                self.inspect_verbose(reference)
            case ["pull", reference]:
                self.pull(reference)
            case ["tag", source, target]:
                if "@" in target:
                    fail("refusing to create a tag with a digest reference")
                self.state["local"][target] = self.local(source)
            case ["push", reference]:
                manifest = self.local(reference)
                self.state["registries"] |= published(reference, manifest)
                print(f"The push refers to repository [{reference}]")
            case ["rmi", *references]:
                for reference in references:
                    self.local(reference)
                    del self.state["local"][reference]
            case ["image", "inspect", "--format", _, reference]:
                print(self.local(reference)["digest"])
            case _:
                fail(f"the stub knows no docker {' '.join(self.argv)}")


if __name__ == "__main__":
    path = Path(os.environ["STUB_STATE"])
    known = json.loads(path.read_text())  # nocheck: cache-read  stub state
    with Path(os.environ["STUB_LOG"]).open("a") as log:
        log.write(" ".join(sys.argv[1:]) + "\n")
    try:
        Docker(sys.argv[1:], known, os.environ["STUB_REGISTRY"]).main()
    finally:
        path.write_text(json.dumps(known))
