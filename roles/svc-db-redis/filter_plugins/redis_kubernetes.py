from __future__ import annotations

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
)
from utils.roles.db.redis_cluster import (
    REDIS,
    redis_held_back,
    redis_manifests,
    redis_starts_anew,
)


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "redis_cluster_gaps": cluster_gaps,
            "redis_engine_manifests": redis_manifests,
            "redis_held_back": redis_held_back,
            "redis_held_images": partial(held_images, container=REDIS),
            "redis_held_volumes": held_volumes,
            "redis_instance_names": instance_names,
            "redis_lost_places": lost_places,
            "redis_name_gaps": name_gaps,
            "redis_release_gaps": partial(release_gaps, product="Redis"),
            "redis_starts_anew": redis_starts_anew,
            "redis_volume_gaps": volume_gaps,
        }
