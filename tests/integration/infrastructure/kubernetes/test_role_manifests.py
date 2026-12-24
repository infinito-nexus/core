"""Every role and variant renders to valid manifests, or refuses as recorded."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from utils.cache.yaml import dump_yaml_str, load_yaml, load_yaml_str
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import SHARED, Context, Volume, WrittenFile
from utils.kubernetes.render import render as manifests
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID

from ._render import PROJECT_ROOT, RUNTIME, jobs, render

REFUSALS = load_yaml(str(Path(__file__).with_name("refusals.yml")))["refusals"]
RESOURCES = load_yaml(str(PROJECT_ROOT / "group_vars/all/17_resource.yml"))
WRITTEN = (
    "/opt/compose/",
    "/etc/infinito.nexus/selfsigned",
    "/etc/letsencrypt/live/",
    "/etc/nginx/",
    "/usr/share/nginx/well-known/",
    "/var/www/",
)
SCHEMA_CACHE = PROJECT_ROOT / "build" / "kubeconform-cache"
# Exception: every worker loads all of Ansible, so one per core of a large host fills its memory.
MAX_WORKERS = 4


def _written(path: str) -> dict[str, WrittenFile] | None:
    file = WrittenFile(b"KEY=value")
    if path.endswith((".crt", ".pem")):
        return {"": file}
    if not path.startswith(WRITTEN):
        return None
    if "." in path.rsplit("/", 1)[-1].lstrip("."):
        return {"": file}
    return {"one.conf": file, "sub/two.sh": WrittenFile(b"#!/bin/sh", executable=True)}


def _context(role: str, model: dict[str, Any]) -> Context:
    return Context(
        role=role,
        volumes={
            name: Volume("fixture", SHARED, "1Gi")
            for name in model.get("volumes") or {}
        },
        read_file=lambda path: b"KEY=value",
        written=_written,
        pids_limit=RESOURCES["KUBERNETES_POD_PIDS_LIMIT"],
        node_loss_seconds=RESOURCES["KUBERNETES_NODE_LOSS_SECONDS"],
        entry=REVERSE_PROXY_APPLICATION_ID,
        closed_ranges=("10.42.0.0/16", "192.0.2.10"),
    )


class TestRoleManifests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = Path(scratch.name)

    def translate(self) -> dict[str, str]:
        refused: dict[str, str] = {}
        workers = min(MAX_WORKERS, len(os.sched_getaffinity(0)))
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            for role, variant, result in pool.map(render, jobs(), chunksize=8):
                key = f"{role}#{variant}"
                if "error" in result:
                    refused[key] = result["error"]
                    continue
                model = load_yaml_str(result["text"])
                try:
                    rendered = manifests(model, _context(role, model))
                except RenderError as exc:
                    refused[key] = str(exc)
                    continue
                (self.out / f"{role}-{variant}.yml").write_text(
                    "---\n".join(map(dump_yaml_str, rendered.manifests()))
                )
        return refused

    def test_every_variant_renders_or_refuses_as_recorded(self):
        refused = self.translate()
        unexpected = {
            key: reason
            for key, reason in refused.items()
            if key not in REFUSALS or REFUSALS[key] not in reason
        }
        stale = sorted(set(REFUSALS) - set(refused))
        self.assertEqual(
            (unexpected, stale),
            ({}, []),
            "a role refuses for a reason refusals.yml does not record, or renders "
            "although refusals.yml says it refuses; update refusals.yml",
        )
        binary = shutil.which("kubeconform")
        self.assertIsNotNone(binary, "run `make install-lint` for kubeconform")
        SCHEMA_CACHE.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [
                binary,
                "-strict",
                "-summary",
                "-kubernetes-version",
                RUNTIME["kubernetes_version"],
                "-cache",
                str(SCHEMA_CACHE),
                str(self.out),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
