"""The objects of the central MariaDB on Kubernetes."""

from __future__ import annotations

from functools import partial
from typing import Any

from utils.roles.db.cluster.checks import (
    cluster_gaps,
    lost_places,
    name_gaps,
    volume_gaps,
)
from utils.roles.db.cluster.instances import held_images, held_volumes, instance_names
from utils.roles.db.logins import (
    login_manifests,
    login_name,
    logins_mark,
    logins_name,
)
from utils.roles.db.mariadb import sign_in_manifests
from utils.roles.db.mariadb_cluster import (
    MARIADB,
    mariadb_gaps,
    mariadb_held_back,
    mariadb_manifests,
)
from utils.roles.db.sign_in import consumer_name


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "mariadb_cluster_gaps": cluster_gaps,
            "mariadb_consumer_login": login_name,
            "mariadb_consumer_manifests": login_manifests,
            "mariadb_engine_gaps": mariadb_gaps,
            "mariadb_engine_manifests": mariadb_manifests,
            "mariadb_held_back": mariadb_held_back,
            "mariadb_held_images": partial(held_images, container=MARIADB),
            "mariadb_held_volumes": held_volumes,
            "mariadb_instance_names": instance_names,
            "mariadb_logins_mark": logins_mark,
            "mariadb_logins_name": logins_name,
            "mariadb_lost_places": lost_places,
            "mariadb_name_gaps": name_gaps,
            "mariadb_sign_in_manifests": sign_in_manifests,
            "mariadb_sign_in_name": consumer_name,
            "mariadb_volume_gaps": volume_gaps,
        }
