"""The pods of the central Redis on Kubernetes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.db.cluster.instances import (
    DATA,
    engine_manifests,
    held_back,
    held_file,
    is_outdated_inside,
    links,
)
from utils.roles.db.cluster.objects import confined, resources

if TYPE_CHECKING:
    from collections.abc import Mapping

REDIS = "redis"
SENTINEL = "sentinel"
SCRIPTS = "scripts"
SECRETS = "secrets"
SCRIPT_FOLDER = "/scripts"
SECRET_FOLDER = "/run/secrets/redis"  # noqa: S105 - a folder, no password
DATA_FOLDER = "/data"
CONFIG = "redis.conf"
LOGIN_FILE = "sentinel_password"


def _environment(settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    own = settings["sentinel"]
    plain = {
        "SCRIPTS": SCRIPT_FOLDER,
        "INSTANCES": links(settings["name"], settings["instances"]),
        "OWN_ADDRESS": settings["loopback"],
        "REDIS_PORT": settings["instance_ports"][REDIS],
        "SENTINEL_PORT": settings["instance_ports"][SENTINEL],
        "MASTER_NAME": own["master_name"],
        "SENTINEL_USER": own["user"],
        "PASSWORD_FILE": f"{SECRET_FOLDER}/{LOGIN_FILE}",
        "ANSWER_SECONDS": settings["keeper"]["answer_seconds"],
        "INTERVAL_SECONDS": settings["keeper"]["interval_seconds"],
        "PATIENCE": settings["keeper"]["patience"],
        "SILENCE_SECONDS": settings["keeper"]["silence_seconds"],
        "QUORUM": own["quorum"],
        "REDIS_CONF": f"{SECRET_FOLDER}/{CONFIG}",
        "COMPLETE_FILE": f"{DATA_FOLDER}/complete",
        "HEARD_FILE": f"{DATA_FOLDER}/heard",
        "SENTINEL_CONF": f"{DATA_FOLDER}/sentinel/sentinel.conf",
        "DOWN_AFTER_MS": own["down_after_ms"],
        "FAILOVER_MS": own["failover_ms"],
        "PARALLEL_SYNCS": own["parallel_syncs"],
        "LEAVE_SECONDS": settings["leave"]["seconds"],
        "LEAVE_TRIES": settings["leave"]["tries"],
        "PAUSE_MS": settings["leave"]["pause_ms"],
    }
    index = "metadata.labels['apps.kubernetes.io/pod-index']"
    return [
        {"name": "ORDINAL", "valueFrom": {"fieldRef": {"fieldPath": index}}},
        *({"name": key, "value": str(value)} for key, value in plain.items()),
    ]


def _script(name: str) -> list[str]:
    return ["/bin/sh", f"{SCRIPT_FOLDER}/{name}"]


def _pod(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    scripts = held_file(role, "ConfigMap", SCRIPTS, settings["scripts"])
    secrets = held_file(
        role,
        "Secret",
        SECRETS,
        {CONFIG: settings["config"], LOGIN_FILE: settings["internal"][LOGIN_FILE]},
    )
    shared = {
        "image": settings["image"],
        "imagePullPolicy": "IfNotPresent",
        "env": _environment(settings),
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": confined(),
        "volumeMounts": [
            {"name": DATA, "mountPath": DATA_FOLDER},
            {"name": SCRIPTS, "mountPath": SCRIPT_FOLDER, "readOnly": True},
            {"name": SECRETS, "mountPath": SECRET_FOLDER, "readOnly": True},
        ],
    }
    ask = ["redis-cli", "-h", settings["loopback"], "-p"]
    port = settings["instance_ports"][REDIS]
    return {
        "serviceAccountName": "",
        "sysctls": {},
        "objects": [scripts, secrets],
        "volumes": [
            {"name": SCRIPTS, "configMap": {"name": scripts["metadata"]["name"]}},
            {
                "name": SECRETS,
                "secret": {
                    "secretName": secrets["metadata"]["name"],
                    "defaultMode": 0o440,
                },
            },
        ],
        "containers": [
            {
                **shared,
                "name": REDIS,
                "command": _script("redis.sh"),
                "ports": [{"name": REDIS, "containerPort": port}],
                "resources": resources(settings["sizes"][REDIS]),
                "livenessProbe": {
                    "exec": {"command": [*ask, str(port), "ping"]},
                    "periodSeconds": 10,
                    "timeoutSeconds": 5,
                    "failureThreshold": 6,
                },
                "lifecycle": {"preStop": {"exec": {"command": _script("leave.sh")}}},
            },
            {
                **shared,
                "name": SENTINEL,
                "command": _script("sentinel.sh"),
                "ports": [
                    {
                        "name": SENTINEL,
                        "containerPort": settings["instance_ports"][SENTINEL],
                    }
                ],
                "resources": resources(settings["sizes"][SENTINEL]),
            },
            {
                **shared,
                "name": "keeper",
                "command": _script("keeper.sh"),
                "resources": resources(settings["keeper"]),
                "readinessProbe": {
                    "exec": {"command": _script("ready.sh")},
                    "periodSeconds": 2,
                    "timeoutSeconds": 5,
                    "failureThreshold": 2,
                },
            },
        ],
    }


def _whole(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **settings,
        "port_name": REDIS,
        "proxy_ports": [settings["port"]],
        "api_port": 0,
        "pod": _pod(role, settings),
        "proxy": {**settings["proxy"], "is_secret": True},
    }


def redis_manifests(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`utils.roles.db.cluster.instances.engine_manifests`
            takes, without the pod. Beside that the ``image``, the ``config`` of
            Redis, the ``scripts`` by their names, the ``loopback`` address, the
            ``sizes`` of Redis and of Sentinel, ``sentinel`` with its settings,
            ``keeper`` with ``answer_seconds``, ``interval_seconds``,
            ``patience`` and its own sizes, and ``leave`` with the ``seconds`` a
            writer has to hand over, the ``tries`` after which one without a
            replica ends at once, and the ``pause_ms`` it takes no write.

    Returns:
        ``base`` and ``waves`` of the engine. Each pod runs Redis, a Sentinel and
        the keeper, which decides after a start whether the instance may open.
    """
    return engine_manifests(role, _whole(role, settings))


def redis_held_back(role: str, settings: Mapping[str, Any]) -> list[str]:
    return held_back(role, _whole(role, settings))


def redis_starts_anew(role: str, settings: Mapping[str, Any]) -> bool:
    return is_outdated_inside(_whole(role, settings))
