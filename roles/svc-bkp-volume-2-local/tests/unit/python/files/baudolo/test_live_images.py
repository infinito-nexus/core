import importlib.util
from unittest import TestCase, main

from . import PROJECT_ROOT

MODULE = (
    PROJECT_ROOT
    / "roles"
    / "svc-bkp-volume-2-local"
    / "files"
    / "python"
    / "baudolo"
    / "live_images.py"
)
SPEC = importlib.util.spec_from_file_location("baudolo_live_images", MODULE)
LIVE_IMAGES = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LIVE_IMAGES)
COMMAND = ["baudolo", LIVE_IMAGES.FLAG, "app:2", "proxy:2", "--only-sql"]


def docker(images):
    return lambda argv: images.get(argv[-1])


class TestWithRunningImages(TestCase):
    def test_a_container_of_the_previous_release_stays_running(self):
        ask = docker({"app": "app:2\n", "app-proxy": "proxy:1\n"})
        self.assertEqual(
            LIVE_IMAGES.with_running_images(COMMAND, ["app", "app-proxy"], ask),
            ["baudolo", LIVE_IMAGES.FLAG, "proxy:1", "app:2", "proxy:2", "--only-sql"],
        )

    def test_a_container_that_does_not_exist_adds_nothing(self):
        self.assertEqual(
            LIVE_IMAGES.with_running_images(COMMAND, ["gone"], docker({})), COMMAND
        )

    def test_a_command_without_the_list_stays_unchanged(self):
        command = ["baudolo", "--only-sql"]
        self.assertEqual(
            LIVE_IMAGES.with_running_images(command, ["app"], docker({"app": "app:1"})),
            command,
        )


if __name__ == "__main__":
    main()
