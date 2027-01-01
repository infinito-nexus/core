"""Lookup ``container_volumes(service)``: render the per-service
``volumes:`` / ``configs:`` / ``secrets:`` block fed from
``meta/volumes.yml``; ``application_id`` comes from the templating
context. Output starts at column 0; callers add the indent
(``| indent(4)`` or whatever depth) so the block sits under the right
service in ``compose.yml.j2``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError, AnsibleFilterError, AnsibleUndefinedVariable
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

# nocheck: lookup-cache-import (raw-volume accessor: canonical meta/volumes.yml shape)
from utils.cache.applications import get_canonical_volumes
from utils.cache.yaml import dump_yaml_str
from utils.roles.applications.mounts import (
    mount_default_read_only,
    mount_when_passes,
    normalize_volumes_meta,
)
from utils.templating.ansible import _trust_as_template, to_plain

if TYPE_CHECKING:
    from collections.abc import Callable


def _coerce_mode_int(value: Any) -> int:
    if isinstance(value, bool):
        raise AnsibleFilterError(
            f"container_volumes: mode must be an octal int or string, got bool: {value!r}"
        )
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        raise AnsibleFilterError("container_volumes: mode is empty")
    try:
        return int(text, 8)
    except ValueError as exc:
        raise AnsibleFilterError(
            f"container_volumes: mode {value!r} is not a valid octal: {exc}"
        ) from exc


_SIZE_UNITS = {"": 1, "b": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def _coerce_size_bytes(value: Any) -> int:
    """Return a tmpfs size as the byte count the long-form mount demands.

    A declaration reads ``512m`` because that is how a human writes it and how
    the short form accepts it. The long form takes an integer, and compose
    rejects the string outright rather than parsing it, so the suffix has to be
    resolved here.
    """
    if isinstance(value, bool):
        raise AnsibleFilterError(
            f"container_volumes: size must be an int or a size string, got bool: {value!r}"
        )
    if isinstance(value, int):
        return value
    text = str(value).strip().lower()
    if not text:
        raise AnsibleFilterError("container_volumes: size is empty")
    number, unit = text[:-1], text[-1]
    if unit.isdigit():
        number, unit = text, ""
    try:
        return int(number) * _SIZE_UNITS[unit]
    except (ValueError, KeyError) as exc:
        raise AnsibleFilterError(
            f"container_volumes: size {value!r} is not a byte count: {exc}"
        ) from exc


def _file_reference(
    semantic_name: str,
    target: str,
    entry: dict[str, Any],
    mount: dict[str, Any],
    render_jinja: Callable[[str], str] | None,
) -> dict[str, Any]:
    """Return the per-service reference of a ``config`` or ``secret`` entry.

    Args:
        semantic_name: the entry's key in ``meta/volumes.yml``.
        target: the path the file appears at in the container.
        entry: the canonical entry; ``mode`` is an octal string, ``uid`` and
            ``gid`` own the file in the container.
        mount: the entry's mount for this service; its ``uid`` and ``gid``
            override the entry's. A value that is not templated must be a
            numeric id.
        render_jinja: renders a templated owner; None leaves it as written.
    """
    reference: dict[str, Any] = {"source": semantic_name, "target": target}
    for owner in ("uid", "gid"):
        value = mount.get(owner, entry.get(owner))
        if value is None:
            continue
        text = str(value)
        if "{{" in text or "{%" in text:
            if render_jinja is not None:
                text = str(render_jinja(text))
        elif isinstance(value, bool) or not text.strip().isdigit():
            raise AnsibleFilterError(
                f"container_volumes: {owner} must be a numeric id, got {value!r}"
            )
        reference[owner] = text
    mode_value = entry.get("mode")
    if mode_value:
        reference["mode"] = _coerce_mode_int(mode_value)
    return reference


def _short_form_volume(source_name: str, target: str, read_only: bool) -> str:
    suffix = ":ro" if read_only else ""
    return f"{source_name}:{target}{suffix}"


def _maintenance_mounts(
    role_data: dict[str, Any],
    maintenance_dir: str | None,
    render_jinja: Callable[[str], str] | None,
) -> list[str]:
    """
    Args:
        role_data: the application's merged config.
        maintenance_dir: DIR_MAINTENANCE, the directory of the maintenance signal.
        render_jinja: renders a Jinja flag; None disables rendering.

    Returns:
        The read-only mount of the maintenance directory when the role sets
        ``services.maintenance.enabled``, otherwise no mount.
    """
    services = role_data.get("services")
    entry = services.get("maintenance") if isinstance(services, dict) else None
    if not isinstance(entry, dict) or entry.get("enabled") is None:
        return []
    if not mount_when_passes({"when": entry["enabled"]}, render_jinja):
        return []
    if not maintenance_dir:
        raise AnsibleFilterError(
            "container_volumes: services.maintenance.enabled is set, but "
            "DIR_MAINTENANCE names no directory to mount"
        )
    return [_short_form_volume(maintenance_dir, maintenance_dir, True)]


def container_volumes(
    applications: dict[str, Any],
    application_id: str,
    service: str,
    *,
    extra_volumes: list[Any] | None = None,
    extra_configs: list[dict[str, Any]] | None = None,
    extra_secrets: list[dict[str, Any]] | None = None,
    render_jinja: Callable[[str], str] | None = None,
    maintenance_dir: str | None = None,
    instance: dict[str, Any] | None = None,
) -> str:
    """Return the per-service mount block (``volumes:`` + ``configs:`` +
    ``secrets:``) as a YAML string starting at column 0.

    Args:
        maintenance_dir: DIR_MAINTENANCE, mounted read-only when the role
            sets ``services.maintenance.enabled``.
        instance: an HA database instance from ``db_instances``; named
            volumes then mount the instance key ``<semantic>_<host_id>``
            that ``compose_volumes(instances=...)`` declares.
    """
    instance_suffix = f"_{instance['host_id']}" if instance else ""
    if not isinstance(applications, dict):
        raise AnsibleFilterError("container_volumes: 'applications' must be a dict")
    if not isinstance(application_id, str) or not application_id.strip():
        raise AnsibleFilterError(
            "container_volumes: 'application_id' must be a non-empty string"
        )
    if not isinstance(service, str) or not service.strip():
        raise AnsibleFilterError(
            "container_volumes: 'service' must be a non-empty string"
        )

    role_data = applications.get(application_id) or {}
    raw_meta_volumes = (
        get_canonical_volumes(application_id) or role_data.get("volumes") or {}
    )
    canonical_entries = normalize_volumes_meta(raw_meta_volumes)

    volumes_block: list[Any] = []
    configs_block: list[dict[str, Any]] = []
    secrets_block: list[dict[str, Any]] = []

    for semantic_name, entry in canonical_entries.items():
        vtype = entry.get("type", "volume")
        volume_level_ro = bool(entry.get("read_only", mount_default_read_only(entry)))

        for mount in entry.get("mounts") or []:
            if not isinstance(mount, dict):
                continue
            if mount.get("service") != service:
                continue
            if not mount_when_passes(mount, render_jinja):
                continue

            target = mount.get("target")
            if not target:
                continue
            target_text = str(target)
            if render_jinja is not None and (
                "{{" in target_text or "{%" in target_text
            ):
                try:
                    target = str(render_jinja(target_text))
                except AnsibleUndefinedVariable as exc:
                    raise AnsibleFilterError(
                        f"container_volumes: failed to render mount target "
                        f"{target_text!r} for application {application_id!r}, "
                        f"service {service!r}: {exc}"
                    ) from exc

            if vtype == "volume":
                read_only = bool(mount.get("read_only", volume_level_ro))
                volumes_block.append(
                    _short_form_volume(
                        semantic_name + instance_suffix, target, read_only
                    )
                )

            elif vtype == "bind":
                source = str(entry.get("source", ""))
                if render_jinja is not None and ("{{" in source or "{%" in source):
                    try:
                        source = str(render_jinja(source))
                    except AnsibleUndefinedVariable as exc:
                        raise AnsibleFilterError(
                            f"container_volumes: failed to render bind source "
                            f"{source!r} for application {application_id!r}, "
                            f"service {service!r}: {exc}"
                        ) from exc
                read_only = bool(mount.get("read_only", volume_level_ro))
                volumes_block.append(_short_form_volume(source, target, read_only))

            elif vtype == "tmpfs":
                tmpfs_entry: dict[str, Any] = {
                    "type": "tmpfs",
                    "target": target,
                }
                tmpfs_options: dict[str, Any] = {}
                if mount.get("size") is not None:
                    tmpfs_options["size"] = _coerce_size_bytes(mount["size"])
                if mount.get("mode") is not None:
                    tmpfs_options["mode"] = _coerce_mode_int(mount["mode"])
                if tmpfs_options:
                    tmpfs_entry["tmpfs"] = tmpfs_options
                volumes_block.append(tmpfs_entry)

            elif vtype in ("config", "secret") and entry.get("per_instance"):
                if not instance:
                    continue
                (configs_block if vtype == "config" else secrets_block).append(
                    _file_reference(
                        semantic_name + instance_suffix,
                        target,
                        entry,
                        mount,
                        render_jinja,
                    )
                )

            elif vtype == "config":
                configs_block.append(
                    _file_reference(semantic_name, target, entry, mount, render_jinja)
                )

            elif vtype == "secret":
                secrets_block.append(
                    _file_reference(semantic_name, target, entry, mount, render_jinja)
                )

    volumes_block.extend(_maintenance_mounts(role_data, maintenance_dir, render_jinja))
    if extra_volumes:
        volumes_block.extend(to_plain(extra_volumes))
    if extra_configs:
        configs_block.extend(to_plain(extra_configs))
    if extra_secrets:
        secrets_block.extend(to_plain(extra_secrets))

    payload: dict[str, Any] = {}
    if volumes_block:
        payload["volumes"] = volumes_block
    if configs_block:
        payload["configs"] = configs_block
    if secrets_block:
        payload["secrets"] = secrets_block

    if not payload:
        return ""

    return dump_yaml_str(payload).rstrip()


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) != 1:
            raise AnsibleError(
                "container_volumes lookup requires exactly one term: the "
                "service; application_id is read from the templating context"
            )
        service = str(terms[0]).strip()
        if not service:
            raise AnsibleError("container_volumes lookup: service must be non-empty")

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        application_id = vars_.get("application_id")
        if templar is not None and application_id is not None:
            application_id = templar.template(application_id)
        application_id = str(application_id or "").strip()
        if not application_id:
            raise AnsibleError(
                "container_volumes lookup: 'application_id' is not set in the "
                "templating context"
            )

        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]

        maintenance_dir = vars_.get("DIR_MAINTENANCE")
        if templar is not None and maintenance_dir is not None:
            maintenance_dir = templar.template(maintenance_dir)

        render_jinja = None
        if templar is not None:
            # Closure captures the templar so mount-level `when:` Jinja
            # expressions are evaluated against the same context the
            # caller template sees, including `{% set %}` vars.
            def render_jinja(expr: str) -> Any:
                if not isinstance(expr, str):
                    return expr
                return templar.template(
                    _trust_as_template(expr),
                    fail_on_undefined=False,
                )

        rendered = container_volumes(
            applications,
            application_id,
            service,
            extra_volumes=kwargs.get("extra_volumes"),
            extra_configs=kwargs.get("extra_configs"),
            extra_secrets=kwargs.get("extra_secrets"),
            render_jinja=render_jinja,
            maintenance_dir=maintenance_dir,
            instance=kwargs.get("instance"),
        )
        if rendered and not rendered.startswith("\n"):
            rendered = "\n" + rendered
        return [rendered]
