from __future__ import annotations

import contextlib
import re
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.manager.credential_key import OVERRIDE_SECTION
from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.applications.config import config_value, get
from utils.roles.applications.services.database import (
    REALIGN_CONFIG_KEY,
    REALIGN_TARGET,
    get_database_service_config,
    resolve_database_service_key,
)
from utils.roles.db.instances import DbInstancesError
from utils.roles.db.kubernetes import CLIENTS, admin_call, write_host
from utils.roles.db.primary import (
    client_command,
    ha_client_service,
    ha_primary_address,
    resolver_subshell,
)
from utils.roles.entity.name import entity_name
from utils.roles.pod import pod_target

DATABASE_SECRET_WANTS = ("all", "password", "url_full")

HA_UNAVAILABLE = {
    "reach_host": "no database port is published, exec into 'address' instead",
    "service_name": (
        "it would name the HAProxy endpoint, resolve the primary via "
        "roles/sys-svc-compose/tasks/utils/swarm/resolve/primary.yml instead"
    ),
    "container": (
        "the engine has no single container, exec into 'address' or run "
        "'client' instead"
    ),
}

CONTAINER_WANTS = (
    "address",
    "client",
    "client_service",
    "container",
    "reach_host",
    "service_name",
)
POD_WANTS = ("address", "client", "client_service", "container")


class LookupModule(LookupBase):
    """
    Resolve database values for a given database_consumer_id.

    API (STRICT):
      - {{ lookup('database', database_consumer_id) }}
      - {{ lookup('database', database_consumer_id, 'url_full') }}

    Notes:
      - want-path is optional and MUST be the second positional argument if used
      - kwarg want= is NOT supported (use positional want-path)
      - client_service, client_host, client_port: valid in every form; the
        swarm service whose local container runs the engine client and the
        host and port that client connects to. Standalone: service_name and
        two empty strings (local socket). HA form: the instance service on
        STACK_HOST (else the first instance) and the write endpoint.
      - kubernetes mode, central engine: host is the engine's write Service.
        The values that name a container are empty, and asking for one other
        than client raises. client is the call that reaches the pod of the
        writer, empty for an engine without a SQL client in this mode.
      - kubernetes mode, engine of the role itself: address, container and
        client_service are its pod, ``<role>/database``, which the
        ``container`` wrapper takes. reach_host and service_name are empty,
        and asking for one raises.
      - 'version' follows the major a deploy keeps, 'pinned_version' does not
      - 'move_major' is resolved only when it is asked for by name
      - 'node' is the swarm node id the data of an own database is bound to
      - 'own_container' is the container of an own database, empty for a
        central one
    """

    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = terms or []
        if len(terms) not in (1, 2):
            raise AnsibleError("database: requires database_consumer_id [, want_path]")

        if "want" in kwargs and str(kwargs.get("want") or "").strip():
            raise AnsibleError(
                "database: kwarg 'want=' is not supported; use positional want_path "
                "like lookup('database', <id>, 'url_full')"
            )

        consumer_id = str(terms[0]).strip()
        if not consumer_id:
            raise AnsibleError("database: database_consumer_id must not be empty")

        want = str(terms[1]).strip() if len(terms) == 2 else ""
        if not want:
            want = "all"

        vars_ = variables or self._templar.available_variables
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]
        path_instances = self._require_var(vars_, "DIR_COMPOSITIONS")
        if (
            isinstance(path_instances, str)
            and "{{" in path_instances
            and self._templar is not None
        ):
            path_instances = self._templar.template(path_instances)

        consumer_entity = entity_name(consumer_id)

        try:
            dbtype = resolve_database_service_key(applications, consumer_id)
        except ValueError as exc:
            raise AnsibleError(f"database: {exc}") from exc

        database_service = get_database_service_config(applications, consumer_id)
        enabled = bool(database_service.get("enabled", False))
        shared = bool(database_service.get("shared", False))
        name_override = str(database_service.get("name") or "").strip()
        managed = bool(enabled and not shared and not name_override)

        if not dbtype:
            resolved = {
                "id": "",
                "enabled": enabled,
                "shared": shared,
                "local": bool(enabled and not shared),
                "managed": managed,
                "type": "",
                "name": consumer_entity,
                "instance": "",
                "address": "",
                "service_name": "",
                "host": "",
                "container": "",
                "own_container": "",
                "network": "",
                "username": consumer_entity,
                "password": "",
                "port": "",
                "env": "",
                "realign_sql": "",
                "realign_target": REALIGN_TARGET,
                "realign_config": REALIGN_CONFIG_KEY,
                "initdb_dir": "",
                "build_dir": "",
                "url_jdbc": "",
                "url_full": "",
                "volume": "",
                "image": "",
                "version": "",
                "pinned_version": "",
                "node": "",
                "reach_host": "127.0.0.1",
                "client_service": "",
                "client_host": "",
                "client_port": "",
                "client": "",
            }
            return [resolved if want == "all" else resolved.get(want, "")]

        central_enabled = shared
        db_id = f"svc-db-{dbtype}"

        if want == "move_major":
            return [self._move_major(applications, consumer_id, db_id, dbtype)]

        central_name = get(
            applications,
            db_id,
            f"services.{dbtype}.name",
            strict=False,
            default="",
            skip_missing_app=True,
        )
        central_name = (str(central_name) if central_name is not None else "").strip()

        declared_name = get(
            applications,
            consumer_id,
            f"services.{dbtype}.name",
            strict=False,
            default="",
        )
        declared_name = (
            str(declared_name) if declared_name is not None else ""
        ).strip()

        name = consumer_entity
        instance = central_name if central_enabled else name
        host = central_name if central_enabled else "database"
        dedicated_container = declared_name or f"{consumer_entity}-database"
        container = dbtype if central_enabled else dedicated_container
        network = dbtype if central_enabled else consumer_entity
        username = consumer_entity

        password = (
            self._password(applications, consumer_id, vars_)
            if want in DATABASE_SECRET_WANTS
            else ""
        )

        port = get(
            applications,
            db_id,
            f"services.{dbtype}.ports.local.{dbtype}",
            strict=False,
            default="",
            skip_missing_app=True,
        )

        default_version = get(
            applications,
            db_id,
            f"services.{dbtype}.version",
            strict=False,
            default="",
            skip_missing_app=True,
        )

        version = get(
            applications,
            consumer_id,
            f"services.{dbtype}.version",
            strict=False,
            default=default_version,
        )
        pinned_version = version
        kept_major = (vars_.get("dedicated_postgres_majors") or {}).get(consumer_id)
        if kept_major and not central_enabled:
            version = re.sub(r"^[0-9.]+", str(kept_major), str(version))
        bound_nodes = vars_.get("dedicated_postgres_nodes") or {}
        node = "" if central_enabled else str(bound_nodes.get(consumer_id, ""))

        default_image = get(
            applications,
            db_id,
            f"services.{dbtype}.image",
            strict=False,
            default=dbtype,
            skip_missing_app=True,
        )

        image = get(
            applications,
            consumer_id,
            f"services.{dbtype}.image",
            strict=False,
            default=default_image,
        )

        env_dir = f"{path_instances}{entity_name(consumer_id)}/.env/"
        env = f"{env_dir}{dbtype}.env"
        realign_sql = f"{env_dir}{dbtype}-realign.sql"
        initdb_dir = f"{path_instances}{entity_name(consumer_id)}/.initdb.d/"
        build_dir = f"{path_instances}{entity_name(consumer_id)}/.postgres-build/"

        volume_prefix = f"{consumer_entity}_" if not central_enabled else ""
        volume = f"{volume_prefix}{host}"

        templar = getattr(self, "_templar", None)

        def _templated(value: Any) -> str:
            if templar is not None:
                with contextlib.suppress(Exception):
                    value = templar.template(value)
            return str(value or "").strip()

        cluster_mode = _templated(vars_.get("DEPLOYMENT_MODE", "compose"))
        forced = _templated(vars_.get("compose_mode_force", ""))
        deployment_mode = require_arm(
            cluster_mode if central_enabled else (forced or cluster_mode),
            (COMPOSE, SWARM, KUBERNETES),
            "database",
        )
        on_kubernetes = deployment_mode == KUBERNETES
        own_pod = on_kubernetes and not central_enabled
        unnamed = [
            key
            for key in CONTAINER_WANTS
            if on_kubernetes and not (own_pod and key in POD_WANTS)
        ]
        pod_client = ""
        if want in unnamed and want != "client":
            raise AnsibleError(
                f"database: {want} names a container, and kubernetes mode has none; "
                "connect to 'host' instead"
            )
        if on_kubernetes and central_enabled:
            try:
                host = write_host(applications, db_id, dbtype)
                if want == "client" or dbtype in CLIENTS:
                    pod_client = admin_call(applications, db_id, dbtype)
            except ValueError as exc:
                raise AnsibleError(f"database: {exc}") from exc

        jdbc_scheme = dbtype if dbtype == "mariadb" else "postgresql"
        url_jdbc = f"jdbc:{jdbc_scheme}://{host}:{port}/{name}"
        url_full = f"{dbtype}://{username}:{password}@{host}:{port}/{name}"

        db_stack = dbtype if central_enabled else consumer_entity
        db_service_key = dbtype if central_enabled else "database"
        service_name = (
            f"{db_stack}_{db_service_key}"
            if deployment_mode == "swarm"
            else db_service_key
        )

        if deployment_mode == "swarm":
            bin_resolver = vars_.get("BIN_RESOLVE_CONTAINER_ID")
            if templar is not None and bin_resolver is not None:
                with contextlib.suppress(Exception):
                    bin_resolver = templar.template(bin_resolver)
            bin_resolver = (
                str(bin_resolver).strip()
                if bin_resolver
                else "/usr/bin/resolve-container-id"
            )
            address = resolver_subshell(bin_resolver, db_stack, db_service_key)
        elif own_pod:
            address = container = pod_target(consumer_id, db_service_key)
        else:
            address = container

        try:
            primary = (
                ha_primary_address(
                    db_id,
                    vars_.get("groups"),
                    deployment_mode,
                    bin_resolver=_templated(vars_.get("BIN_RESOLVE_DB_PRIMARY", "")),
                    stack=db_stack,
                    engine=dbtype,
                )
                if central_enabled and not on_kubernetes
                else None
            )
        except DbInstancesError as exc:
            raise AnsibleError(f"database: {exc}") from exc
        reach_host = "127.0.0.1"
        client_service = address if own_pod else service_name
        client_host = ""
        client_port = ""
        if primary is not None:
            if want in HA_UNAVAILABLE:
                raise AnsibleError(
                    f"database: {want} is unavailable for {db_id} in HA form; "
                    f"{HA_UNAVAILABLE[want]}"
                )
            try:
                client_service = ha_client_service(
                    db_id,
                    vars_.get("groups"),
                    deployment_mode,
                    stack=db_stack,
                    stack_host=_templated(vars_.get("STACK_HOST", "")),
                )
            except DbInstancesError as exc:
                raise AnsibleError(f"database: {exc}") from exc
            client_host = host
            client_port = str(port)
            address = primary
            container = ""
            reach_host = ""
            service_name = ""

        resolved = {
            "id": db_id,
            "enabled": enabled,
            "shared": shared,
            "local": bool(enabled and not shared),
            "managed": managed,
            "type": dbtype,
            "name": name,
            "instance": instance,
            "address": address,
            "service_name": service_name,
            "host": host,
            "container": container,
            "own_container": "" if central_enabled else dedicated_container,
            "network": network,
            "username": username,
            "password": password,
            "port": port,
            "env": env,
            "realign_sql": realign_sql,
            "realign_target": REALIGN_TARGET,
            "realign_config": REALIGN_CONFIG_KEY,
            "initdb_dir": initdb_dir,
            "build_dir": build_dir,
            "url_jdbc": url_jdbc,
            "url_full": url_full,
            "volume": volume,
            "image": image,
            "version": version,
            "pinned_version": pinned_version,
            "node": node,
            "reach_host": reach_host,
            "client_service": client_service,
            "client_host": client_host,
            "client_port": client_port,
            "client": client_command(
                dbtype,
                address=address,
                ha=primary is not None,
                bin_client=_templated(vars_.get("BIN_DB_CLIENT", "")),
                stack=db_stack,
                network=network,
                host=host,
                port=port,
            ),
        }
        resolved.update(dict.fromkeys(unnamed, ""))
        if pod_client:
            resolved["client"] = pod_client

        return [resolved if want == "all" else resolved.get(want, "")]

    @staticmethod
    def _move_major(
        applications: dict[str, Any], consumer_id: str, db_id: str, dbtype: str
    ) -> bool:
        """Args:
        applications: the unrendered applications payload.
        consumer_id: the database consumer.
        db_id: the role that provides the engine and the default.
        dbtype: the engine.

        Returns:
            Whether the consumer's own database may move to the pinned major.
        """
        path = f"services.{dbtype}.upgrade.move_major"
        default = get(
            applications,
            db_id,
            path,
            strict=False,
            default="",
            skip_missing_app=True,
        )
        value = get(applications, consumer_id, path, strict=False, default=default)
        if not isinstance(value, bool):
            raise AnsibleError(
                f"database: applications.{consumer_id}.{path} must be true or false, "
                f"and applications.{db_id}.{path} sets no usable default"
            )
        return value

    def _password(
        self, applications: dict[str, Any], consumer_id: str, vars_: dict[str, Any]
    ) -> Any:
        """Args:
        applications: the unrendered applications payload.
        consumer_id: the database consumer.
        vars_: the variables the render sees.

        Returns:
            The consumer's ``database_password`` as ``lookup('config', ...)``
            returns it: rendered and an OpenBao reference read.
        """
        path = f"{OVERRIDE_SECTION}.database_password"
        value = get(applications, consumer_id, path, strict=False, default="")
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return config_value(
            value,
            application_id=consumer_id,
            config_path=path,
            applications=applications,
            templar=getattr(self, "_templar", None),
            variables=vars_,
            caller="database",
        )

    @staticmethod
    def _require_var(vars_: dict[str, Any], key: str) -> Any:
        if key not in vars_:
            raise AnsibleError(f"database: required variable '{key}' is not set")
        return vars_[key]
