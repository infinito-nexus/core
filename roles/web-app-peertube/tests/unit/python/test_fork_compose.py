# covers: roles/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING, Any

from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from jinja2 import DictLoader

from plugins.lookup.compose_only import LookupModule as ComposeOnlyLookup
from plugins.lookup.container_image import LookupModule as ContainerImageLookup
from plugins.lookup.image import LookupModule as ImageLookup
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from ._inventory import (
    APP,
    COMMIT,
    FORK_BUILD,
    FORK_IMAGE,
    REPOSITORY,
    ROLE,
    UPSTREAM,
    environment,
    render,
    with_fork,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

CLONE = "/opt/compose/peertube/services/repository"
OTHER_COMMIT = "76543210fedcba9876543210fedcba9876543210"
PREFIX = {"compose": "", "swarm": "registry.example:5000/"}
KEYS_OF_THE_IMAGE = {"image", "build", "pull_policy"}
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


class _Applications(LookupBase):
    def __init__(self, services: dict[str, Any]):
        super().__init__()
        self._services = services

    def run(self, terms, variables, **kwargs):
        return [{APP: {"services": self._services}}]


def compose_text(peertube: Mapping[str, Any], mode: str, clone: str) -> str:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        mode: the deployment mode, ``compose`` or ``swarm``.
        clone: where svc-stack puts the checkout of a role that has one.

    Returns:
        The rendered compose file with the image lookups live.
    """
    services = {
        "peertube": render(
            f"{{{{ lookup('config', '{APP}', 'services.peertube') }}}}", peertube
        )
    }
    variables = {
        "application_id": APP,
        "DEPLOYMENT_MODE": mode,
        "swarm": {"registry": {"host": "registry.example", "port": "5000"}},
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "applications":
            return _Applications(services)
        if name == "image":
            return ImageLookup()
        return real_get(name, *args, **kwargs)

    live = {"compose_only": ComposeOnlyLookup, "container_image": ContainerImageLookup}

    def lookup(name, *terms, **kwargs):
        if name in live:
            return live[name]().run(list(terms), variables=variables, **kwargs)[0]
        return ""

    env = environment(DictLoader(INCLUDES))
    env.globals["lookup"] = lookup
    build = {
        name: render(f"{{{{ {name} }}}}", peertube)
        for name in ("PEERTUBE_CUSTOM", "PEERTUBE_DOCKERFILE", "PEERTUBE_PIN")
    }
    if checkout("url", peertube):
        build["compose_repository_path"] = clone
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return env.from_string(read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))).render(
            **build,
            application_id=APP,
            DOCKER_BIND_HOST="127.0.0.1",
            PEERTUBE_CONTAINER="peertube",
            PEERTUBE_LIVE_ENABLED=True,
        )


def service(peertube: Mapping[str, Any], mode: str) -> dict[str, Any]:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        mode: the deployment mode, ``compose`` or ``swarm``.

    Returns:
        The rendered ``peertube`` compose service.
    """
    rendered = load_yaml_str(compose_text(peertube, mode, CLONE))
    return rendered["services"]["peertube"]


def checkout(key: str, peertube: Mapping[str, Any]) -> str:
    """
    Args:
        key: ``url`` or ``ref``.
        peertube: what the inventory sets below ``services.peertube``.

    Returns:
        What svc-stack reads to clone the repository of the role.
    """
    return render(
        f"{{{{ lookup('config', '{APP}', 'services.stack.checkout.{key}', '') }}}}",
        peertube,
    )


class TestUpstreamImage(unittest.TestCase):
    def test_the_default_runs_the_upstream_image_without_a_build(self) -> None:
        for mode, prefix in PREFIX.items():
            with self.subTest(mode=mode):
                rendered = service(UPSTREAM, mode)
                self.assertEqual(
                    rendered["image"], f"{prefix}chocobozzz/peertube:v9.0.1"
                )
                self.assertNotIn("build", rendered)
                self.assertNotIn("pull_policy", rendered)

    def test_the_default_clones_no_repository(self) -> None:
        self.assertEqual(checkout("url", UPSTREAM), "")


class TestForkImage(unittest.TestCase):
    def test_a_fork_changes_only_the_image_of_the_service(self) -> None:
        for mode in PREFIX:
            upstream = service(UPSTREAM, mode)
            for fork in (FORK_IMAGE, FORK_BUILD):
                with self.subTest(mode=mode, fork=fork):
                    rendered = service(fork, mode)
                    changed = {
                        key
                        for key in upstream.keys() | rendered.keys()
                        if upstream.get(key) != rendered.get(key)
                    }
                    self.assertIn("image", changed)
                    self.assertLessEqual(changed, KEYS_OF_THE_IMAGE)

    def test_the_inventory_names_the_image_and_its_tag(self) -> None:
        for mode, prefix in PREFIX.items():
            with self.subTest(mode=mode):
                rendered = service(FORK_IMAGE, mode)
                self.assertEqual(
                    rendered["image"],
                    f"{prefix}registry.example/fork/peertube:v9.0.1-audio-tracks",
                )
                self.assertNotIn("build", rendered)

    def test_a_published_image_clones_no_repository(self) -> None:
        self.assertEqual(checkout("url", FORK_IMAGE), "")


class TestForkBuild(unittest.TestCase):
    def test_the_service_builds_the_checkout_it_is_given(self) -> None:
        for mode in PREFIX:
            for clone in (CLONE, "/srv/another/checkout"):
                with self.subTest(mode=mode, clone=clone):
                    rendered = load_yaml_str(compose_text(FORK_BUILD, mode, clone))
                    build = rendered["services"]["peertube"]["build"]
                    self.assertEqual(build["context"], clone)
                    self.assertEqual(
                        build["dockerfile"],
                        render("{{ PEERTUBE_DOCKERFILE }}", FORK_BUILD),
                    )

    def test_the_built_image_carries_the_version_as_its_tag(self) -> None:
        for mode, prefix in PREFIX.items():
            for version in ("v9.0.1", "v8.3.2"):
                with self.subTest(mode=mode, version=version):
                    rendered = service({**FORK_BUILD, "version": version}, mode)
                    self.assertEqual(
                        rendered["image"], f"{prefix}peertube_custom:{version}"
                    )

    def test_another_commit_changes_the_compose_file(self) -> None:
        other = with_fork(FORK_BUILD, commit=OTHER_COMMIT)
        for mode in PREFIX:
            with self.subTest(mode=mode):
                self.assertNotEqual(
                    compose_text(FORK_BUILD, mode, CLONE),
                    compose_text(other, mode, CLONE),
                )

    def test_the_built_image_names_its_commit(self) -> None:
        for commit in (COMMIT, OTHER_COMMIT):
            with self.subTest(commit=commit):
                rendered = service(with_fork(FORK_BUILD, commit=commit), "compose")
                self.assertEqual(
                    rendered["build"]["labels"],
                    {"org.opencontainers.image.revision": commit},
                )

    def test_compose_asks_a_registry_for_every_image_but_the_built_one(self) -> None:
        for name, peertube in (
            ("upstream", UPSTREAM),
            ("image", FORK_IMAGE),
            ("build", FORK_BUILD),
        ):
            with self.subTest(image=name):
                rendered = service(peertube, "compose")
                asks = rendered.get("pull_policy") != "never"
                self.assertEqual(asks, "build" not in rendered)

    def test_the_checkout_gets_the_configured_address_and_commit(self) -> None:
        for address, commit in (
            (REPOSITORY, COMMIT),
            ("file:///srv/peertube", OTHER_COMMIT),
        ):
            with self.subTest(address=address):
                build = with_fork(FORK_BUILD, repository=address, commit=commit)
                self.assertEqual(checkout("url", build), address)
                self.assertEqual(checkout("ref", build), commit)


if __name__ == "__main__":
    unittest.main()
