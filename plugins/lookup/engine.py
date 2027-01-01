"""Lookup ``engine``: resolve a central/embedded engine connection for a consumer.

    {{ lookup('engine', 'redis', application_id) }}            # full dict
    {{ lookup('engine', 'redis', application_id, 'url') }}     # one field
    {{ lookup('engine', 'redis', application_id, 'session_path') }}  # phpredis session.save_path

Mirrors the ``database`` lookup but for the non-RDBMS engines registered in
:data:`utils.roles.applications.services.engines.ENGINES` (redis, memcached,
rabbitmq, elasticsearch, typesense, qdrant, unbound). When the consumer declares
``services.<engine>.shared: true`` the connection points at the central
``svc-db-*`` / ``svc-dns-*`` stack with the consumer's own provisioned credentials;
otherwise it points at the embedded sidecar inside the consumer's own stack.

``address`` is the ``container exec`` target: the container name in compose
mode, a ``resolve-container-id`` subshell in swarm mode and a primary-resolving
subshell when the shared engine runs in HA form. ``container`` stays a plain
name and is unavailable in HA form. On kubernetes both are unavailable and a
shared engine's ``host`` is its Service, the write Service for an engine that
can run in HA form.

See ``docs/architecture/central-engines.md``.
"""

from __future__ import annotations

import contextlib
from typing import Any
from urllib.parse import quote

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.manager.credential_key import OVERRIDE_SECTION
from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.applications.config import config_value, get
from utils.roles.applications.services.engines import (
    ENGINES,
    engine_service,
    is_engine_enabled,
    is_engine_shared,
)
from utils.roles.db.instances import DbInstancesError, ha_engines
from utils.roles.db.kubernetes import service_host, write_host
from utils.roles.db.primary import ha_primary_address, resolver_subshell
from utils.roles.entity.name import entity_name

_FIELDS = (
    "engine",
    "enabled",
    "shared",
    "local",
    "host",
    "port",
    "username",
    "password",
    "instance",
    "prefix",
    "url",
    "container",
    "address",
    "session_path",
)
ENGINE_SECRET_FIELDS = {
    "rabbitmq": ("password", "url"),
    "redis": ("password", "url", "session_path"),
    "memcached": ("password", "url"),
}


def redis_session_path(
    host: str, port: int, prefix: str, username: str, password: str
) -> str:
    """Return the phpredis ``session.save_path`` of one consumer.

    Args:
        host: redis host the consumer reaches.
        port: redis port.
        prefix: consumer prefix; session keys become ``<prefix>:session:<id>``.
        username: ACL user, sent only together with a password.
        password: redis password; empty for an embedded sidecar.
    """
    auth = (
        f"&auth[user]={quote(username, safe='')}&auth[pass]={quote(password, safe='')}"
        if password
        else ""
    )
    return f"tcp://{host}:{port}?prefix={quote(prefix, safe='')}:session:{auth}"


def credential(
    applications: dict[str, Any],
    application_id: str,
    key: str,
    *,
    templar: Any,
    variables: dict[str, Any],
    skip_missing_app: bool = False,
) -> str:
    """Args:
        applications: the unrendered applications mapping.
        application_id: the role holding the credential.
        key: the entry below ``secrets.credentials``.
        templar: the lookup's templar, ``None`` to skip the render.
        variables: the variables the render sees.
        skip_missing_app: an absent ``application_id`` yields ``""``.

    Returns:
        The stripped secret, an OpenBao reference read; ``""`` when unset.
    """
    path = f"{OVERRIDE_SECTION}.{key}"
    value = get(
        applications,
        application_id,
        path,
        strict=False,
        default="",
        skip_missing_app=skip_missing_app,
    )
    if value and not isinstance(value, (bool, int, float)):
        value = config_value(
            value,
            application_id=application_id,
            config_path=path,
            applications=applications,
            templar=templar,
            variables=variables,
            caller="engine",
        )
    return str(value or "").strip()


def qdrant_consumer_key(
    applications: dict[str, Any],
    svc_id: str,
    *,
    templar: Any,
    variables: dict[str, Any],
) -> str:
    """Return the engine-wide key a data-owning qdrant consumer presents.

    Args:
        applications: the resolved applications mapping.
        svc_id: the qdrant service role id.
        templar: see ``credential``.
        variables: see ``credential``.

    qdrant has no per-consumer principals, only two engine-wide keys, so a
    consumer that owns data here holds the engine's own key. The read-only key
    is deliberately never returned: it belongs to the MCP adapter, whose whole
    read-only guarantee rests on being unable to present anything else.
    """
    return credential(
        applications,
        svc_id,
        "api_key",
        templar=templar,
        variables=variables,
        skip_missing_app=True,
    )


class LookupModule(LookupBase):
    def _password(
        self,
        applications: dict[str, Any],
        consumer_id: str,
        engine: str,
        svc_cfg: dict[str, Any],
        vars_: dict[str, Any],
    ) -> str:
        """Args:
        applications: the unrendered applications mapping.
        consumer_id: the consumer of the shared engine.
        engine: the engine type.
        svc_cfg: the consumer's ``services.<engine>`` block.
        vars_: the variables the render sees.

        Returns:
            The secret the consumer presents to the central engine.
        """
        read = {"templar": getattr(self, "_templar", None), "variables": vars_}
        svc_id = ENGINES[engine]["svc"]
        if engine == "redis":
            return credential(
                applications, svc_id, "REDIS_PASSWORD", skip_missing_app=True, **read
            )
        if engine == "qdrant":
            return qdrant_consumer_key(applications, svc_id, **read)
        return str(svc_cfg.get("password") or "").strip() or credential(
            applications, consumer_id, f"{engine}_password", **read
        )

    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = terms or []
        if len(terms) not in (2, 3):
            raise AnsibleError(
                "engine: requires engine_type, consumer_id [, want_path]"
            )
        engine = str(terms[0]).strip()
        consumer_id = str(terms[1]).strip()
        want = str(terms[2]).strip() if len(terms) == 3 else "all"
        if engine not in ENGINES:
            raise AnsibleError(
                f"engine: unknown engine '{engine}'; known: {', '.join(ENGINES)}"
            )
        if not consumer_id:
            raise AnsibleError("engine: consumer_id must not be empty")

        vars_ = variables or self._templar.available_variables
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]

        descriptor = ENGINES[engine]
        svc_id = descriptor["svc"]
        port = int(descriptor["port"])
        entity = entity_name(consumer_id)

        enabled = is_engine_enabled(applications, consumer_id, engine)
        shared = is_engine_shared(applications, consumer_id, engine)
        svc_cfg = engine_service(applications, consumer_id, engine)

        central_name = str(
            get(
                applications,
                svc_id,
                f"services.{engine}.name",
                strict=False,
                default=engine,
                skip_missing_app=True,
            )
            or engine
        ).strip()

        username = "default" if engine == "redis" and shared else entity
        prefix = entity
        password = (
            self._password(applications, consumer_id, engine, svc_cfg, vars_)
            if shared
            and (
                want == "all" or want in ENGINE_SECRET_FIELDS.get(engine, ("password",))
            )
            else ""
        )
        templar = getattr(self, "_templar", None)

        def _templated(value: Any) -> str:
            if templar is not None:
                with contextlib.suppress(Exception):
                    value = templar.template(value)
            return str(value or "").strip()

        deployment_mode = require_arm(
            _templated(vars_.get("DEPLOYMENT_MODE", "compose")),
            (COMPOSE, SWARM, KUBERNETES),
            "engine",
        )
        on_kubernetes = deployment_mode == KUBERNETES
        if on_kubernetes and want in ("address", "container"):
            raise AnsibleError(
                f"engine: {want} names a container, and kubernetes mode has none; "
                "connect to 'host' instead"
            )
        host = central_name if shared else engine
        if on_kubernetes and shared:
            try:
                host = (
                    write_host(applications, svc_id, engine)
                    if svc_id in ha_engines()
                    else service_host(engine, svc_id)
                )
            except ValueError as exc:
                raise AnsibleError(f"engine: {exc}") from exc
        instance = central_name if shared else entity

        if engine == "rabbitmq":
            url = (
                f"amqp://{username}:{password}@{host}:{port}/{entity}"
                if shared
                else f"amqp://{host}:{port}/"
            )
        elif engine in ("redis", "memcached"):
            scheme = "redis" if engine == "redis" else "memcached"
            auth = f"{username}:{password}@" if (shared and password) else ""
            url = f"{scheme}://{auth}{host}:{port}"
        elif engine in ("elasticsearch", "typesense", "qdrant"):
            url = f"http://{host}:{port}"
        else:
            url = host

        consumer_name = str(
            get(
                applications,
                consumer_id,
                f"services.{engine}.name",
                strict=False,
                default="",
                skip_missing_app=True,
            )
            or ""
        ).strip()
        container = central_name if shared else (consumer_name or f"{entity}-{engine}")
        stack = entity_name(svc_id) if shared else entity
        address = container
        if deployment_mode == "swarm":
            address = resolver_subshell(
                _templated(vars_.get("BIN_RESOLVE_CONTAINER_ID", ""))
                or "/usr/bin/resolve-container-id",
                stack,
                engine,
            )

        if shared and not on_kubernetes:
            try:
                primary = ha_primary_address(
                    svc_id,
                    vars_.get("groups"),
                    deployment_mode,
                    bin_resolver=_templated(vars_.get("BIN_RESOLVE_DB_PRIMARY", "")),
                    stack=stack,
                    engine=engine,
                )
            except DbInstancesError as exc:
                raise AnsibleError(f"engine: {exc}") from exc
            if primary is not None:
                if want == "container":
                    raise AnsibleError(
                        f"engine: container is unavailable for {svc_id} in HA form; "
                        "the engine has no single container, exec into 'address' "
                        "instead"
                    )
                address = primary
                container = ""

        if on_kubernetes:
            address = container = ""

        resolved = {
            "engine": engine,
            "enabled": enabled,
            "shared": shared,
            "local": bool(enabled and not shared),
            "host": host,
            "port": port,
            "username": username if shared else "",
            "password": password if shared else "",
            "instance": instance,
            "prefix": prefix,
            "url": url,
            "container": container,
            "address": address,
            "session_path": (
                redis_session_path(
                    host,
                    port,
                    prefix,
                    username if shared else "",
                    password if shared else "",
                )
                if engine == "redis"
                else ""
            ),
        }
        if want == "all":
            return [resolved]
        if want not in _FIELDS:
            raise AnsibleError(
                f"engine: unknown want '{want}'; known: {', '.join(_FIELDS)}"
            )
        return [resolved.get(want, "")]
