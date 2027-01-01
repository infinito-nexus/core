from __future__ import annotations

from typing import Any

from utils.roles.db.cloudnativepg.apps import consumer_manifests
from utils.roles.db.cloudnativepg.checks import (
    cluster_gaps,
    image_steps,
    lost_places,
    memory_gaps,
    name_gaps,
    release_gaps,
    version_gaps,
    volume_gaps,
)
from utils.roles.db.cloudnativepg.engine import (
    engine_manifests,
    held_back,
    instances_service,
)
from utils.roles.db.cloudnativepg.sign_in import sign_in_manifests


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "postgres_cluster_gaps": cluster_gaps,
            "postgres_consumer_manifests": consumer_manifests,
            "postgres_engine_manifests": engine_manifests,
            "postgres_held_back": held_back,
            "postgres_image_steps": image_steps,
            "postgres_instances_service": instances_service,
            "postgres_lost_places": lost_places,
            "postgres_memory_gaps": memory_gaps,
            "postgres_name_gaps": name_gaps,
            "postgres_release_gaps": release_gaps,
            "postgres_sign_in_manifests": sign_in_manifests,
            "postgres_version_gaps": version_gaps,
            "postgres_volume_gaps": volume_gaps,
        }
