"""Translate the Compose files of a role and bring them into the cluster.

The files lie on the host the task runs on. They are read from there,
translated here, and applied there by the module of the same name.

Args:
    role: the role id, which is also the namespace.
    access: the files ``svc-k8s-api`` wrote for a customer's cluster, as
        ``KUBERNETES_ACCESS`` names them. The images the role builds then go to
        the registry of the inventory, and its pods get the access to it. Empty
        for the own cluster of ``svc-k3s-member``.
    files: the Compose file and its overrides, the last one wins.
    written_below: files and directories the deploy wrote. A bind mount, a
        config, a secret or an env file from there becomes a Secret, any other
        path is refused, and so is a link that leads out.
    registry: the registry name of the images the role builds.
    services: the services of the role's configuration, with their
        ``min_storage`` and ``rights``. The rights of a service that comes from
        the template of another role stand with that role, see
        :func:`utils.kubernetes.rights.role_rights`.
    primary: the service whose ``min_storage`` counts where none is declared.
    storage_classes: the StorageClass per kind of volume.
    pids_limit: how many processes the cluster grants one pod.
    node_loss_seconds: how long a pod stays on a server that no longer answers.
    closed_ranges: the addresses of the servers and the ranges of pods and
        Services, which an app does not reach as part of the internet.
    dns_rule: who answers for names, as one egress rule of a NetworkPolicy.
    waiter_image: the image of the step that waits for the network rules of a
        pod. It runs in the own cluster only: the step sees the rules by the
        API they close, and a customer's API may lie in the internet.
    runtimes: the runtimes the cluster offers beside its ordinary one, each the
        name of a RuntimeClass.
    timeout: seconds one start wave may take.
    grace: seconds a container may stay in a state it does not leave by itself.
    recreate: whether pods that did not change start anew as well.

Returns:
    images: the images the role built, as the cluster names them.
"""

from __future__ import annotations

import base64
import json
from functools import cache
from pathlib import PurePosixPath
from posixpath import normpath
from typing import Any

from ansible.plugins.action import ActionBase
from ansible.plugins.loader import lookup_loader

from utils.cache.yaml import load_yaml_str
from utils.kubernetes.compose import interpolate, merge
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    ROLE_LABEL,
    Context,
    WrittenFile,
)
from utils.kubernetes.policy import close_ports
from utils.kubernetes.registry import logins_for
from utils.kubernetes.render import render
from utils.kubernetes.rights import role_rights
from utils.kubernetes.storage import declared_volumes
from utils.kubernetes.written import FOLDER_LIMIT, written_files
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID

PULL_SECRET = "registry-access"  # noqa: S105 - the name of a Secret, not a credential
PULL_KEY = ".dockerconfigjson"
PULL_TYPE = "kubernetes.io/dockerconfigjson"


def pull_secret(role: str, config: bytes) -> dict[str, Any]:
    """
    Args:
        role: the role id.
        config: a ``config.json`` of Docker.

    Returns:
        The Secret with which the pods of the role read the registry.
    """
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": PULL_SECRET,
            "namespace": role,
            "labels": {ROLE_LABEL: role, MANAGED_LABEL: MANAGER},
        },
        "type": PULL_TYPE,
        "data": {PULL_KEY: base64.b64encode(config).decode()},
    }


class ActionModule(ActionBase):
    TRANSFERS_FILES = False
    _supports_check_mode = False

    def _asker(self, task_vars: dict[str, Any]) -> Any:
        def ask(name: str, *terms: Any) -> Any:
            plugin = lookup_loader.get(name, loader=self._loader, templar=self._templar)
            return plugin.run(list(terms), variables=task_vars)[0]

        return ask

    def _reader(self, task_vars: dict[str, Any]) -> Any:
        @cache
        def read(path: str) -> bytes:
            found = self._execute_module(
                module_name="ansible.legacy.slurp",
                module_args={"src": path},
                task_vars=task_vars,
            )
            if found.get("failed"):
                raise RenderError(f"{path}: {found.get('msg')}")
            return base64.b64decode(found["content"])

        return read

    def _written(self, roots: list[str], task_vars: dict[str, Any]) -> Any:
        @cache
        def written(path: str) -> dict[str, WrittenFile] | None:
            place = PurePosixPath(normpath(path))
            if not any(place.is_relative_to(root) for root in roots):
                return None
            found = self._execute_module(
                module_name="written_files",
                module_args={"path": path, "limit": FOLDER_LIMIT, "below": roots},
                task_vars=task_vars,
            )
            if found.get("failed"):
                raise RenderError(f"{path}: {found.get('msg')}")
            if not found["exists"]:
                return None
            return written_files(found["files"])

        return written

    def _import(
        self,
        services: dict[str, dict[str, Any]],
        args: dict[str, Any],
        task_vars: dict[str, Any],
    ) -> list[str]:
        """Bring the images the role builds into the cluster.

        Args:
            services: the services of the role; each one that runs a built image
                gets the name of that image in the cluster.
            args: the arguments of the task.
            task_vars: the variables of the task.

        Returns:
            The names in the cluster.
        """
        names = {item.get("image") for item in services.values() if item.get("build")}
        names.discard(None)
        if not names:
            return []
        access = args["access"]
        found = self._execute_module(
            module_name="kubernetes_image",
            module_args={
                "state": "pushed" if access else "imported",
                "role": args["role"],
                "registry": args["registry"],
                "images": sorted(names),
                **({"docker_config": access["docker_config"]} if access else {}),
            },
            task_vars=task_vars,
        )
        if found.get("failed"):
            raise RenderError(str(found.get("msg")))
        for service in services.values():
            if service.get("image") in names:
                service["image"] = found["images"][service["image"]]
        return sorted(found["images"].values())

    def _translate(
        self, args: dict[str, Any], task_vars: dict[str, Any]
    ) -> tuple[str, list[str]]:
        role, access, read = args["role"], args["access"], self._reader(task_vars)
        model: dict[str, Any] = {}
        for path in args["files"]:
            model = merge(model, load_yaml_str(read(path).decode()) or {})
        model = interpolate(model, {}, role)
        close_ports(role, model)
        images = self._import(model["services"], args, task_vars)
        logins = b""
        if access and images:
            logins = logins_for(role, images, read(access["pull_config"]))
        rendered = render(
            model,
            Context(
                role=role,
                volumes=declared_volumes(
                    role,
                    model,
                    args["services"],
                    args["primary"],
                    args["storage_classes"],
                ),
                written=self._written(args["written_below"], task_vars),
                pids_limit=int(args["pids_limit"]),
                node_loss_seconds=int(args["node_loss_seconds"]),
                entry=REVERSE_PROXY_APPLICATION_ID,
                closed_ranges=tuple(args["closed_ranges"]),
                dns_rule=args["dns_rule"],
                pull_secret=PULL_SECRET if logins else "",
                rights=role_rights(
                    role, args["services"], model["services"], self._asker(task_vars)
                ),
                waiter_image="" if access else args["waiter_image"],
                runtimes=tuple(args["runtimes"]),
            ),
        )
        if rendered.unused:
            named = "; ".join(f"{key}: {why}" for key, why in rendered.unused.items())
            self._display.warning(f"{role}: without effect in a cluster: {named}")
        if logins:
            rendered.base.append(pull_secret(role, logins))
        return json.dumps({"base": rendered.base, "waves": rendered.waves}), images

    def run(
        self, tmp: Any = None, task_vars: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        task_vars = task_vars or {}
        result = super().run(tmp, task_vars)
        args = self._task.args
        access = args["access"]
        try:
            manifests, images = self._translate(args, task_vars)
        except RenderError as exc:
            return {**result, "failed": True, "msg": str(exc)}
        return {
            **result,
            "images": images,
            **self._execute_module(
                module_name="kubernetes_stack",
                module_args={
                    "namespace": args["role"],
                    "labels": {ROLE_LABEL: args["role"], MANAGED_LABEL: MANAGER},
                    "manifests": manifests,
                    "timeout": args["timeout"],
                    "grace": args["grace"],
                    "recreate": args["recreate"],
                    **({"kubeconfig": access["kubeconfig"]} if access else {}),
                },
                task_vars=task_vars,
            ),
        }
