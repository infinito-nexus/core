# covers: library/kubernetes_image.py
from __future__ import annotations

import importlib.util
import unittest

from . import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "library_kubernetes_image", str(PROJECT_ROOT / "library" / "kubernetes_image.py")
)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

REGISTRY = "images.example"
BUILT = f"{REGISTRY}/app_custom:1.2"
OTHER_ROLE = f"{REGISTRY}/web-app-y/app_custom:0000000000000000"


class Server:
    """A server whose k3s and Docker answer from two tables.

    Args:
        docker: id by name of the images Docker holds.
        cluster: names of the images k3s holds.
    """

    def __init__(self, docker: dict[str, str], *cluster: str) -> None:
        self.docker = docker
        self.cluster = set(cluster)
        self.pinned: set[str] = set()
        self.broken = False

    def run(self, command: list[str]) -> str:
        match command:
            case ["docker", "image", "ls", "--no-trunc", "--format", _, name]:
                return f"{self.docker.get(name, '')}\n"
            case ["docker", "tag", old, new]:
                self.docker[new] = self.docker[old]
            case ["docker", "image", "rm", name]:
                del self.docker[name]
            case [*_, "images", "ls", "--quiet"]:
                return "\n".join(self.cluster)
            case [*_, "images", "label", name, _]:
                self.pinned |= {name} & self.cluster
            case ["k3s", "crictl", "pull", name]:
                self.cluster.add(name)
            case ["k3s", "crictl", "rmi", *names]:
                self.cluster -= set(names)
            case _:
                raise AssertionError(command)
        return ""

    def copy(self, source: list[str], target: list[str]) -> None:
        if self.broken:
            raise _MOD.ImageError("no space left on device")
        assert source[-1] in self.docker
        assert target[-2:] == ["import", "-"]
        self.cluster.add(source[-1])

    def images(self) -> object:
        return _MOD.Images(self.run, self.copy, REGISTRY, "web-app-x")


class Registry(Server):
    """A Docker that pushes to a registry; the server has no k3s.

    Args:
        docker: id by name of the images Docker holds.
        answer: what ``docker push`` prints.
    """

    def __init__(self, docker: dict[str, str], answer: str) -> None:
        super().__init__(docker)
        self.answer = answer
        self.received: list[str] = []

    def run(self, command: list[str]) -> str:
        if command[:2] == ["docker", "push"]:
            assert command[2] in self.docker
            self.received.append(command[2])
            return self.answer
        assert command[0] == "docker", command
        return super().run(command)


class TestPush(unittest.TestCase):
    DIGEST = "sha256:" + "b" * 64

    def test_the_cluster_name_carries_the_digest_of_the_answer(self) -> None:
        answer = f"5f70bf18a086: Pushed\n1: digest: {self.DIGEST} size: 527\n"
        server = Registry({BUILT: "sha256:" + "a" * 64}, answer)
        names, changed = server.images().push([BUILT])
        self.assertEqual(
            {BUILT: f"{REGISTRY}/web-app-x/app_custom@{self.DIGEST}"}, names
        )
        self.assertTrue(changed)
        self.assertEqual({BUILT}, set(server.docker))

    def test_an_image_the_registry_holds_is_no_change(self) -> None:
        answer = (
            f"5f70bf18a086: Layer already exists\n1: digest: {self.DIGEST} size: 1\n"
        )
        server = Registry({BUILT: "sha256:" + "a" * 64}, answer)
        self.assertFalse(server.images().push([BUILT])[1])

    def test_an_answer_without_a_digest_is_refused(self) -> None:
        server = Registry({BUILT: "sha256:" + "a" * 64}, "5f70bf18a086: Pushed\n")
        with self.assertRaisesRegex(_MOD.ImageError, "named no digest"):
            server.images().push([BUILT])
        self.assertEqual({BUILT}, set(server.docker))

    def test_an_image_docker_lost_is_refused(self) -> None:
        with self.assertRaisesRegex(_MOD.ImageError, "deploy the role to build it"):
            Registry({}, "").images().push([BUILT])


class TestTake(unittest.TestCase):
    def test_a_built_image_reaches_the_cluster_and_stays_there(self) -> None:
        server = Server({BUILT: "sha256:" + "a" * 64})
        names, changed = server.images().take([BUILT])
        self.assertEqual({BUILT}, set(names))
        self.assertTrue(changed)
        self.assertEqual({names[BUILT]}, server.cluster)
        self.assertEqual(server.cluster, server.pinned)
        self.assertEqual({BUILT}, set(server.docker))

    def test_an_unchanged_image_is_not_imported_again(self) -> None:
        server = Server({BUILT: "sha256:" + "a" * 64})
        first, _changed = server.images().take([BUILT])
        server.broken = True
        self.assertEqual((first, False), server.images().take([BUILT]))

    def test_new_content_gets_a_new_name(self) -> None:
        server = Server({BUILT: "sha256:" + "a" * 64})
        first, _changed = server.images().take([BUILT])
        server.docker[BUILT] = "sha256:" + "b" * 64
        second, changed = server.images().take([BUILT])
        self.assertTrue(changed)
        self.assertNotEqual(first, second)

    def test_an_image_docker_lost_keeps_its_name_in_the_cluster(self) -> None:
        server = Server({BUILT: "sha256:" + "a" * 64}, OTHER_ROLE)
        first, _changed = server.images().take([BUILT])
        server.docker.clear()
        self.assertEqual((first, False), server.images().take([BUILT]))

    def test_two_tags_of_one_name_stay_apart_once_docker_lost_them(self) -> None:
        tags = [BUILT, f"{BUILT}-2", f"{REGISTRY}/app_custom"]
        server = Server({name: f"sha256:{i}" for i, name in enumerate(tags)})
        first, _changed = server.images().take(tags)
        self.assertEqual(3, len(set(first.values())))
        server.docker.clear()
        self.assertEqual((first, False), server.images().take(tags))
        server.cluster.remove(first[BUILT])
        with self.assertRaisesRegex(_MOD.ImageError, "holds 0 images"):
            server.images().take(tags)

    def test_an_image_nobody_holds_asks_for_a_build(self) -> None:
        with self.assertRaisesRegex(_MOD.ImageError, "deploy the role"):
            Server({}, OTHER_ROLE).images().take([BUILT])

    def test_two_roles_never_share_a_name(self) -> None:
        self.assertNotEqual(
            _MOD.cluster_name(REGISTRY, "web-app-x", BUILT, "sha256:a"),
            _MOD.cluster_name(REGISTRY, "web-app-y", BUILT, "sha256:a"),
        )

    def test_a_failed_import_leaves_no_second_name_in_docker(self) -> None:
        server = Server({BUILT: "sha256:" + "a" * 64})
        server.broken = True
        with self.assertRaisesRegex(_MOD.ImageError, "no space left"):
            server.images().take([BUILT])
        self.assertEqual({BUILT}, set(server.docker))


class TestHold(unittest.TestCase):
    NEW = f"{REGISTRY}/web-app-x/app_custom:bbbb"
    OLD = f"{REGISTRY}/web-app-x/app_custom:aaaa"

    def test_a_server_fetches_the_image_and_drops_the_older_one(self) -> None:
        server = Server({}, self.OLD, OTHER_ROLE, "nginx:1")
        self.assertTrue(server.images().hold([self.NEW]))
        self.assertEqual({self.NEW, OTHER_ROLE, "nginx:1"}, server.cluster)
        self.assertEqual({self.NEW}, server.pinned)

    def test_a_role_that_builds_no_image_any_more_leaves_none_behind(self) -> None:
        server = Server({}, self.OLD, OTHER_ROLE, "nginx:1")
        self.assertTrue(server.images().hold([]))
        self.assertEqual({OTHER_ROLE, "nginx:1"}, server.cluster)
        self.assertFalse(server.images().hold([]))

    def test_a_server_that_holds_it_changes_nothing(self) -> None:
        server = Server({}, self.NEW)
        self.assertFalse(server.images().hold([self.NEW]))


if __name__ == "__main__":
    unittest.main()
