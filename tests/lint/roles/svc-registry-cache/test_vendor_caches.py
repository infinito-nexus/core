from __future__ import annotations

import unittest

from plugins.lookup.registry_vendors import registry_of
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.docker.image.ref import DOCKER_HUB_REGISTRIES
from utils.roles.mapping import ROLE_FILE_META_SERVICES

CONSTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "01_constructor.yml"


class TestBootstrapOrder(unittest.TestCase):
    def test_every_role_bootstrapped_up_to_the_cache_pulls_docker_hub_only(self):
        loop = next(
            task["loop"]
            for task in load_yaml_any(str(CONSTRUCTOR))
            if isinstance(task, dict)
            and isinstance(task.get("loop"), list)
            and "svc-registry" in task["loop"]
        )
        groups = loop[: loop.index("svc-registry") + 1]
        offenders = []
        for services_file in sorted(
            PROJECT_ROOT.glob(f"roles/*/{ROLE_FILE_META_SERVICES}")
        ):
            role = services_file.parent.parent.name
            if not any(role.startswith(f"{group}-") for group in groups):
                continue
            for key, entry in (load_yaml(str(services_file)) or {}).items():
                image = entry.get("image") if isinstance(entry, dict) else None
                registry = registry_of(str(image)) if image else None
                if registry and registry not in DOCKER_HUB_REGISTRIES:
                    offenders.append(f"{role}.{key}: {image}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
