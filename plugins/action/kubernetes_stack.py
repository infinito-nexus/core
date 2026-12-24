"""Translate the Compose files of a role and bring them into the cluster.

The files lie on the host the task runs on. They are read from there,
translated here, and applied there by the module of the same name.

Args:
    role: the role id, which is also the namespace.
    files: the Compose file and its overrides, the last one wins.
    written_below: directories the deploy wrote. A bind mount of a file or a
        folder there becomes Secrets, any other bind mount is refused.
    registry: the registry name of the images the role builds.
    services: the services of the role's configuration, with their ``min_storage``.
    primary: the service whose ``min_storage`` counts where none is declared.
    storage_classes: the StorageClass per kind of volume.
    pids_limit: how many processes the cluster grants one pod.
    node_loss_seconds: how long a pod stays on a server that no longer answers.
    closed_ranges: the addresses of the servers and the ranges of pods and
        Services, which an app does not reach as part of the internet.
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
from typing import Any

from ansible.plugins.action import ActionBase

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
from utils.kubernetes.render import render
from utils.kubernetes.storage import declared_volumes
from utils.kubernetes.written import FOLDER_LIMIT
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID


class ActionModule(ActionBase):
    TRANSFERS_FILES = False
    _supports_check_mode = False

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
            if not any(PurePosixPath(path).is_relative_to(root) for root in roots):
                return None
            found = self._execute_module(
                module_name="written_files",
                module_args={"path": path, "limit": FOLDER_LIMIT},
                task_vars=task_vars,
            )
            if found.get("failed"):
                raise RenderError(f"{path}: {found.get('msg')}")
            if not found["exists"]:
                return None
            return {
                name: WrittenFile(
                    base64.b64decode(file["content"]),
                    file["executable"],
                    file["private"],
                )
                for name, file in found["files"].items()
            }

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
        found = self._execute_module(
            module_name="kubernetes_image",
            module_args={
                "state": "imported",
                "role": args["role"],
                "registry": args["registry"],
                "images": sorted(names),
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
        role, read = args["role"], self._reader(task_vars)
        model: dict[str, Any] = {}
        for path in args["files"]:
            model = merge(model, load_yaml_str(read(path).decode()) or {})
        model = interpolate(model, {}, role)
        images = self._import(model["services"], args, task_vars)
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
                read_file=read,
                written=self._written(args["written_below"], task_vars),
                pids_limit=int(args["pids_limit"]),
                node_loss_seconds=int(args["node_loss_seconds"]),
                entry=REVERSE_PROXY_APPLICATION_ID,
                closed_ranges=tuple(args["closed_ranges"]),
            ),
        )
        return json.dumps({"base": rendered.base, "waves": rendered.waves}), images

    def run(
        self, tmp: Any = None, task_vars: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        task_vars = task_vars or {}
        result = super().run(tmp, task_vars)
        args = self._task.args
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
                },
                task_vars=task_vars,
            ),
        }
