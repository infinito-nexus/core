from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.handler.yaml import YamlHandler
from utils.roles.applications.services.database import has_single_database_service
from utils.roles.applications.services.registry import is_explicit_truth

if TYPE_CHECKING:
    from pathlib import Path

_DATABASE = ("database_password", "alphanumeric")
_BY_SERVICE = {
    "sso": ("sso_proxy_cookie_secret", "random_hex_16"),
    "seaweedfs": ("objstore_secret_key", "alphanumeric"),
    "rabbitmq": ("rabbitmq_password", "alphanumeric"),
    "elasticsearch": ("elasticsearch_password", "alphanumeric"),
    "typesense": ("typesense_password", "alphanumeric"),
}


def role_config(role_path: Path) -> dict[str, Any]:
    meta_dir = role_path / "meta"
    config: dict[str, Any] = {}
    for topic in ("services", "server", "rbac", "volumes"):
        topic_path = meta_dir / f"{topic}.yml"
        if not topic_path.exists():
            continue
        topic_data = YamlHandler.load_yaml(topic_path) or {}
        if isinstance(topic_data, dict) and topic_data:
            config[topic] = topic_data
    return config


def service_credentials(app_id: str, config: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        app_id: the application the config belongs to.
        config: its config as :func:`role_config` returns it.

    Returns:
        The name of each credential the enabled services need although no
        ``meta/secrets.yml`` declares it, mapped to the algorithm that
        generates it.
    """
    services = config.get("services")
    if not isinstance(services, dict):
        return {}
    has_database = has_single_database_service({app_id: config}, app_id)
    needed = dict([_DATABASE] if has_database else [])
    for service, (name, algorithm) in _BY_SERVICE.items():
        entry = services.get(service)
        if isinstance(entry, dict) and is_explicit_truth(entry.get("enabled")):
            needed[name] = algorithm
    return needed
