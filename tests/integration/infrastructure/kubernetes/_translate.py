"""Translate rendered variants into manifests, several at a time."""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from utils.cache.yaml import dump_yaml_str, load_yaml, load_yaml_str
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import REPLICATED, Context, Rights, WrittenFile
from utils.kubernetes.policy import close_ports
from utils.kubernetes.render import render as manifests
from utils.kubernetes.storage import declared_volumes
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._render import PROJECT_ROOT, render

REFUSALS = load_yaml(str(Path(__file__).with_name("refusals.yml")))["refusals"]
MEMBER = load_yaml(
    str(PROJECT_ROOT / "roles/svc-k3s-member" / ROLE_FILE_META_SERVICES)
)["member"]
NETWORKS = load_yaml(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
SANDBOX = load_yaml(str(PROJECT_ROOT / "group_vars/all/19_virt.yml"))["SANDBOX_RUNTIME"]
WRITTEN = (
    "/opt/compose/",
    "/etc/infinito.nexus/php/",
    "/etc/infinito.nexus/selfsigned",
    "/etc/letsencrypt/live/",
    "/etc/nginx/",
    "/usr/share/nginx/well-known/",
    "/var/www/",
)
MAX_WORKERS = 4
"""Every worker loads all of Ansible, so one per core of a large host fills its memory."""


def _single_files(model: dict[str, Any]) -> set[str]:
    named = {
        item.get("file")
        for section in ("configs", "secrets")
        for item in (model.get(section) or {}).values()
    }
    for service in model["services"].values():
        listed = service.get("env_file") or []
        for item in listed if isinstance(listed, list) else [listed]:
            named.add(item["path"] if isinstance(item, dict) else item)
    return named


def _written(files: set[str], path: str) -> dict[str, WrittenFile] | None:
    file = WrittenFile(b"KEY=value")
    if path.endswith((".crt", ".pem")):
        return {"": file}
    if not path.startswith(WRITTEN):
        return None
    if path in files or "." in path.rsplit("/", 1)[-1].lstrip("."):
        return {"": file}
    return {"one.conf": file, "sub/two.sh": WrittenFile(b"#!/bin/sh", executable=True)}


def _context(
    role: str,
    model: dict[str, Any],
    services: dict[str, Any],
    rights: dict[str, Rights],
) -> Context:
    return Context(
        role=role,
        volumes=declared_volumes(
            role, model, services, entity_name(role), {REPLICATED: "fixture"}
        ),
        pids_limit=MEMBER["pod_pids_limit"],
        node_loss_seconds=MEMBER["node_loss_seconds"],
        written=partial(_written, _single_files(model)),
        entry=REVERSE_PROXY_APPLICATION_ID,
        closed_ranges=("10.42.0.0/16", "192.0.2.10"),
        dns_rule=NETWORKS["NETWORK_KUBERNETES_DNS_RULE"],
        rights=rights,
        waiter_image="shell:1",
        runtimes=(SANDBOX,),
    )


def variant_key(job: tuple[str, int]) -> str:
    """
    Args:
        job: the role and the index of its variant.

    Returns:
        The name of this variant in ``refusals.yml``.
    """
    return f"{job[0]}#{job[1]}"


def translate(job: tuple[str, int]) -> tuple[tuple[str, int], str, str]:
    """
    Args:
        job: the role and the index of its variant.

    Returns:
        The job, its manifests as one YAML text, and why it is refused. One of
        the two texts is empty.
    """
    role, _, result = render(job)
    if "error" in result:
        return job, "", result["error"]
    model = load_yaml_str(result["text"])
    try:
        close_ports(role, model)
        context = _context(role, model, result["services"], result["rights"])
        rendered = manifests(model, context)
    except RenderError as exc:
        return job, "", str(exc)
    return job, "---\n".join(map(dump_yaml_str, rendered.manifests())), ""


def translated(
    jobs: list[tuple[str, int]],
) -> list[tuple[tuple[str, int], str, str]]:
    """
    Args:
        jobs: the variants to translate; those of one round belong together,
            because a worker keeps the configuration of the last round.

    Returns:
        What :func:`translate` returns, in the order of ``jobs``.
    """
    workers = min(MAX_WORKERS, len(os.sched_getaffinity(0)))
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        return list(pool.map(translate, jobs, chunksize=8))
