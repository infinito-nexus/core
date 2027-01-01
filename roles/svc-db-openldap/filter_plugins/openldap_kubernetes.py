from __future__ import annotations

import secrets
from functools import partial
from typing import Any

from utils.roles.db.cluster.checks import (
    cluster_gaps,
    lost_places,
    name_gaps,
    release_gaps,
    volume_gaps,
)
from utils.roles.db.cluster.instances import (
    held_images,
    held_volumes,
    instance_names,
    ready_instances,
)
from utils.roles.db.openldap_cluster import (
    OPENLDAP,
    directory_of,
    first_directory,
    held_directories,
    lost_directory,
    openldap_held_back,
    openldap_manifests,
    openldap_starts_anew,
)


def new_directory(_taken: list[list[str]]) -> str:
    """
    Args:
        _taken: the directories the instances hold, of which there are none.

    Returns:
        A name no other directory has.
    """
    return secrets.token_hex(8)


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "openldap_cluster_gaps": cluster_gaps,
            "openldap_directory_of": directory_of,
            "openldap_engine_manifests": openldap_manifests,
            "openldap_first_directory": first_directory,
            "openldap_held_back": openldap_held_back,
            "openldap_held_directories": held_directories,
            "openldap_held_images": partial(held_images, container=OPENLDAP),
            "openldap_held_volumes": held_volumes,
            "openldap_instance_names": instance_names,
            "openldap_lost_directory": lost_directory,
            "openldap_lost_places": lost_places,
            "openldap_name_gaps": name_gaps,
            "openldap_new_directory": new_directory,
            "openldap_ready_instances": ready_instances,
            "openldap_release_gaps": partial(release_gaps, product="Debian"),
            "openldap_starts_anew": openldap_starts_anew,
            "openldap_volume_gaps": volume_gaps,
        }
