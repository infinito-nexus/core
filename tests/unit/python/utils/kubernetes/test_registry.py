# covers: utils/kubernetes/registry.py utils/kubernetes/errors.py
import json
import unittest

from utils.kubernetes.errors import RenderError
from utils.kubernetes.registry import logins_for, opens

DOCKER_HUB_KEY = "https://index.docker.io/v1/"  # nocheck: url
IMAGE = "images.example:5000/team/web-app-x/app:1-abc@sha256:0"


class TestRegistry(unittest.TestCase):
    def test_an_entry_opens_its_own_host_and_path(self) -> None:
        for entry, expected in (
            ("images.example:5000", True),
            ("https://images.example:5000/v2/", True),
            ("*.example:5000", True),
            ("images.example:5000/team", True),
            ("images.example:5000/tea", False),
            ("images.example:5000/other", False),
            ("images.example", False),
            ("other.example:5000", False),
        ):
            with self.subTest(entry=entry):
                self.assertEqual(expected, opens(entry, IMAGE))

    def test_the_old_name_of_docker_hub_opens_its_images(self) -> None:
        self.assertTrue(opens(DOCKER_HUB_KEY, "docker.io/team/app:1"))

    def test_only_the_sign_in_of_the_images_leaves(self) -> None:
        own = {"images.example:5000": {"auth": "eDp5"}}
        config = {
            "auths": {**own, "other.example": {"auth": "eTp6"}},
            "credsStore": "desktop",
        }
        kept = logins_for("web-app-x", [IMAGE], json.dumps(config).encode())
        self.assertEqual({"auths": own}, json.loads(kept))

    def test_no_sign_in_at_all_means_an_open_registry(self) -> None:
        self.assertEqual(b"", logins_for("web-app-x", [IMAGE], b"{}"))

    def test_sign_ins_for_other_registries_only_are_refused_by_name(self) -> None:
        config = json.dumps({"auths": {"other.example": {"auth": "eTp6"}}}).encode()
        with self.assertRaisesRegex(RenderError, r"web-app-x.*images\.example:5000"):
            logins_for("web-app-x", [IMAGE], config)


if __name__ == "__main__":
    unittest.main()
