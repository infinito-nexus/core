# covers: roles/web-app-polis/templates/compose.yml.j2 roles/web-app-polis/files/** roles/web-app-polis/vars/main.yml roles/web-app-polis/meta/services.yml
from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from ._render import NO_MAIL, ROLE, environment, role_vars

DOCKERFILE = read_text(str(ROLE / "files" / "Dockerfile"))


def services() -> dict:
    """
    Returns:
        The services of the compose template, with the lookups that write
        whole keys left out.
    """
    env = environment(NO_MAIL, "guest")
    known = role_vars(env)
    answer = env.globals["lookup"]

    def lookup(name, *terms, **options):
        if name in ("config", "container", "email", "rbac_group_path", "users"):
            return answer(name, *terms, **options)
        return ""

    env.globals["lookup"] = lookup
    env.loader.mapping.update(
        {
            "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
            "roles/sys-svc-container/templates/base.yml.j2": "",
        }
    )
    source = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
    text = env.from_string(source).render(**known, DOCKER_BIND_HOST="127.0.0.1")
    return load_yaml_str(text)["services"]


class TestBuilds(unittest.TestCase):
    def setUp(self) -> None:
        self.builds = {
            name: service["build"]
            for name, service in services().items()
            if service and "build" in service
        }
        self.assertTrue(self.builds)

    def test_each_built_service_has_a_stage_of_its_own(self) -> None:
        stages = set(re.findall(r"^FROM \S+ AS (\S+)$", DOCKERFILE, re.MULTILINE))
        targets = [build["target"] for build in self.builds.values()]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertEqual(set(targets) - stages, set())

    def test_every_build_gets_exactly_the_arguments_the_dockerfile_asks_for(
        self,
    ) -> None:
        asked = set(re.findall(r"^ARG (\w+)$", DOCKERFILE, re.MULTILINE))
        for name, build in self.builds.items():
            with self.subTest(service=name):
                self.assertEqual(set(build["args"]), asked)
                self.assertTrue(all(build["args"].values()))


class TestPatchList(unittest.TestCase):
    def test_every_patch_beside_the_dockerfile_reaches_the_build(self) -> None:
        known = role_vars(environment(NO_MAIL, "guest"))
        shipped = {path.name for path in (ROLE / "files" / "patch").iterdir()}
        self.assertEqual(set(known["POLIS_PATCH_FILES"]), shipped)


if __name__ == "__main__":
    unittest.main()
