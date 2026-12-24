"""The Secrets, claims and mounts a role's services need."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.compose import pairs, parse_env_file
from utils.kubernetes.errors import RenderError, unsupported
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    OBJECT_LIMIT,
    ROLE_LABEL,
    SERVICE_LABEL,
    SHARED,
    Context,
    dns_label,
)
from utils.kubernetes.written import Mounted, mounted
from utils.sizes import docker_to_bytes

_READABLE_BY_ALL = 0o004
_GROUP_READ = 0o040
_SCRATCH_OPTIONS = frozenset({"exec", "gid", "mode", "rw", "size", "uid"})
_SHARED_MEMORY = "/dev/shm"  # noqa: S108 - mount point inside the container


class Content:
    """What the pods of one render pass mount and read.

    Args:
        model: the merged and interpolated Compose document.
        context: what the render needs beside it.
    """

    def __init__(self, model: Mapping[str, Any], context: Context) -> None:
        self.context = context
        self.role = context.role
        self.model = model
        self.services: dict[str, Mapping[str, Any]] = {
            name: service
            for name, service in (model.get("services") or {}).items()
            if not service.get("profiles")
        }
        self.secrets: dict[str, dict[str, Any]] = {}
        self.claims: dict[str, dict[str, Any]] = {}
        self.writers: dict[str, list[str]] = {}

    def fail(self, service: str, key: str, reason: str) -> RenderError:
        return unsupported(self.role, service, key, reason)

    def metadata(self, name: str, service: str = "") -> dict[str, Any]:
        labels = {ROLE_LABEL: self.role, MANAGED_LABEL: MANAGER}
        if service:
            labels[SERVICE_LABEL] = service
        return {"name": name, "namespace": self.role, "labels": labels}

    def secret(self, name: str, data: Mapping[str, bytes], source: str) -> str:
        """Add a Secret.

        Args:
            name: its name.
            data: its content per key.
            source: the file or key named when the content is too large.

        Returns:
            The digest of the content.
        """
        encoded = {
            key: base64.b64encode(value).decode() for key, value in sorted(data.items())
        }
        size = sum(len(key) + len(value) for key, value in encoded.items())
        if size > OBJECT_LIMIT:
            raise RenderError(
                f"{self.role}: {source} makes a Secret of {size} bytes; "
                f"Kubernetes accepts {OBJECT_LIMIT}"
            )
        self.secrets[name] = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": self.metadata(name),
            "type": "Opaque",
            "data": encoded,
        }
        return hashlib.sha256(json.dumps(encoded).encode()).hexdigest()

    def environment(
        self, name: str, label: str, service: Mapping[str, Any]
    ) -> tuple[dict[str, Any], str]:
        values: dict[str, bytes] = {}
        files = service.get("env_file") or []
        for item in [files] if isinstance(files, (str, Mapping)) else files:
            path = item["path"] if isinstance(item, Mapping) else item
            content = self.context.read_file(path).decode()
            values.update(
                {k: v.encode() for k, v in parse_env_file(content, path).items()}
            )
        declared = pairs(
            service.get("environment"),
            "=",
            f"{self.role}: service {name!r}: environment",
        )
        for key, value in declared.items():
            if value is None:
                raise self.fail(name, "environment", f"{key} carries no value")
            text = str(value).lower() if isinstance(value, bool) else str(value)
            values[key] = text.encode()
        if not values:
            return {}, ""
        secret = f"{label}-env"
        digest = self.secret(secret, values, f"service {name!r}: env_file")
        return {"envFrom": [{"secretRef": {"name": secret}}]}, digest

    def files(
        self, name: str, service: Mapping[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], int | None]:
        volumes: list[dict[str, Any]] = []
        mounts: list[dict[str, Any]] = []
        digests: list[str] = []
        group: int | None = None
        for section in ("configs", "secrets"):
            for reference in service.get(section) or []:
                entry = (
                    {"source": reference}
                    if isinstance(reference, str)
                    else dict(reference)
                )
                source = entry["source"]
                declared = (self.model.get(section) or {}).get(source) or {}
                path = declared.get("file")
                if not path:
                    raise self.fail(name, section, f"{source!r} names no file")
                secret = dns_label(f"{section[:-1]}-{source}", self.role)
                digests.append(
                    self.secret(secret, {"content": self.context.read_file(path)}, path)
                )
                mode = entry.get("mode", 0o444)
                mode = int(mode, 8) if isinstance(mode, str) else int(mode)
                owner, owner_group = (
                    int(entry.get("uid", 0)),
                    int(entry.get("gid", 0)),
                )
                if (owner or owner_group) and not mode & _READABLE_BY_ALL:
                    if not owner_group:
                        raise self.fail(
                            name,
                            section,
                            f"{source!r} is readable by uid {owner} alone; a Secret "
                            "belongs to root, so the entry needs a gid",
                        )
                    if group not in (None, owner_group):
                        raise self.fail(
                            name, section, "a pod has one file group, two are asked for"
                        )
                    group = owner_group
                    mode |= _GROUP_READ
                target = entry.get("target") or (
                    f"/run/secrets/{source}" if section == "secrets" else f"/{source}"
                )
                volumes.append(
                    {
                        "name": secret,
                        "secret": {"secretName": secret, "defaultMode": mode},
                    }
                )
                mounts.append(
                    {
                        "name": secret,
                        "mountPath": target,
                        "subPath": "content",
                        "readOnly": True,
                    }
                )
        return volumes, mounts, digests, group

    def scratch(
        self, name: str, key: str, target: str, size: Any
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        volume = dns_label(f"tmp-{target}", f"{self.role}: service {name!r}: {key}")
        empty: dict[str, Any] = {"medium": "Memory"}
        if size is not None:
            empty["sizeLimit"] = str(docker_to_bytes(size))
        return {"name": volume, "emptyDir": empty}, {
            "name": volume,
            "mountPath": target,
        }

    def bind(self, name: str, source: str, target: str, read_only: bool) -> Mounted:
        """
        Args:
            name: the Compose service, for an error.
            source: a path of the host.
            target: the path in the container.
            read_only: whether the service only reads it.

        Returns:
            What the deploy wrote there, as Secrets and a mount.
        """
        files = self.context.written(source)
        if files is None:
            raise self.fail(
                name, "volumes", f"{source!r} is a path of the host file system"
            )
        if "" not in files and not read_only:
            raise self.fail(
                name,
                "volumes",
                f"{source!r} is a folder the service may write to, and a Secret is "
                "read-only; it needs a volume, or ':ro' when the service only reads",
            )
        return mounted(self.role, source, target, files)

    def storage(
        self, name: str, service: Mapping[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], bool]:
        volumes: dict[str, dict[str, Any]] = {}
        mounts: list[dict[str, Any]] = []
        digests: list[str] = []
        exclusive = False
        declared = self.model.get("volumes") or {}
        for item in service.get("volumes") or []:
            if isinstance(item, Mapping):
                kind, source = item.get("type", "volume"), item.get("source")
                target, read_only = item["target"], bool(item.get("read_only"))
                if kind == "tmpfs":
                    volume, mount = self.scratch(
                        name, "volumes", target, (item.get("tmpfs") or {}).get("size")
                    )
                    volumes[volume["name"]] = volume
                    mounts.append(mount)
                    continue
            else:
                source, _, rest = str(item).partition(":")
                target, _, options = rest.partition(":")
                read_only = "ro" in options.split(",")
            if source not in declared:
                bound = self.bind(name, str(source), target, read_only)
                volumes[bound.volume["name"]] = bound.volume
                mounts.append(bound.mount)
                digests.extend(
                    self.secret(secret, data, bound.sources[secret])
                    for secret, data in bound.secrets.items()
                )
                continue
            spec = self.context.volumes.get(source)
            if spec is None:
                raise self.fail(
                    name, "volumes", f"volume {source!r} declares no class and size"
                )
            claim = dns_label(source, self.role)
            self.claims[claim] = {
                "apiVersion": "v1",
                "kind": "PersistentVolumeClaim",
                "metadata": self.metadata(claim),
                "spec": {
                    "accessModes": [
                        "ReadWriteMany" if spec.kind == SHARED else "ReadWriteOnce"
                    ],
                    "storageClassName": spec.storage_class,
                    "resources": {"requests": {"storage": spec.size}},
                },
            }
            if spec.kind != SHARED:
                exclusive = True
                users = self.writers.setdefault(source, [])
                if name not in users:
                    users.append(name)
            volumes[claim] = {
                "name": claim,
                "persistentVolumeClaim": {"claimName": claim},
            }
            mounts.append({"name": claim, "mountPath": target, "readOnly": read_only})
        tmpfs = service.get("tmpfs") or []
        for item in [tmpfs] if isinstance(tmpfs, str) else tmpfs:
            target, _, options = str(item).partition(":")
            settings = dict(
                option.partition("=")[::2] for option in options.split(",") if option
            )
            for option in settings.keys() - _SCRATCH_OPTIONS:
                raise self.fail(name, "tmpfs", f"{option!r} has no translation")
            volume, mount = self.scratch(name, "tmpfs", target, settings.get("size"))
            volumes[volume["name"]] = volume
            mounts.append(mount)
        if service.get("shm_size") is not None:
            volume, mount = self.scratch(
                name, "shm_size", _SHARED_MEMORY, service["shm_size"]
            )
            volumes[volume["name"]] = volume
            mounts.append(mount)
        return list(volumes.values()), mounts, digests, exclusive
