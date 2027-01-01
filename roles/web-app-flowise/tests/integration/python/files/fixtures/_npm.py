#!/usr/bin/env python3
"""Stand-in for npm that keeps the package manifest and installs one package.

Args:
    init: write ``package.json`` named after the working directory, as npm does.
    pkg set KEY=VALUE...: set the dotted keys in ``package.json``.
    install [--FLAG...] NAME@VERSION: write the package below ``node_modules``.
"""

import json
import sys
from pathlib import Path

MANIFEST = Path("package.json")


def init(_args):
    MANIFEST.write_text(
        json.dumps({"name": Path.cwd().name, "version": "1.0.0"}), encoding="utf-8"
    )


def pkg(args):
    with MANIFEST.open(encoding="utf-8") as file:
        manifest = json.load(file)
    for pair in args[1:]:
        path, _, value = pair.partition("=")
        *parents, leaf = path.split(".")
        node = manifest
        for parent in parents:
            node = node.setdefault(parent, {})
        node[leaf] = value
    MANIFEST.write_text(json.dumps(manifest), encoding="utf-8")


def install(args):
    (spec,) = [arg for arg in args if not arg.startswith("--")]
    name, _, version = spec.rpartition("@")
    folder = Path("node_modules") / name
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(
        json.dumps({"name": name, "version": version}), encoding="utf-8"
    )


{"init": init, "pkg": pkg, "install": install}[sys.argv[1]](sys.argv[2:])
