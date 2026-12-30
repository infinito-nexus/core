# covers: utils/kubernetes/**
import unittest

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import OBJECT_LIMIT, WrittenFile
from utils.kubernetes.written import FOLDER_LIMIT, mounted

ROLE = "web-app-demo"
FOLDER = "/opt/compose/demo/volumes/conf.d/"


def folder(files):
    return mounted(ROLE, FOLDER, "/etc/demo", files)


def projected(bound):
    """
    Returns:
        ``(content, mode)`` per path the pod sees in the folder.
    """
    return {
        item["path"]: (
            bound.secrets[source["secret"]["name"]][item["key"]],
            item["mode"],
        )
        for source in bound.volume["projected"]["sources"]
        for item in source["secret"]["items"]
    }


class TestFile(unittest.TestCase):
    def test_a_file_keeps_its_right_to_run_and_who_may_read_it(self):
        for executable, private, mode in (
            (False, False, 0o444),
            (True, False, 0o555),
            (False, True, 0o400),
            (True, True, 0o500),
        ):
            with self.subTest(executable=executable, private=private):
                file = WrittenFile(b"x", executable, private)
                bound = mounted(ROLE, "/opt/start", "/start", {"": file})
                self.assertEqual(mode, bound.volume["secret"]["defaultMode"])
                self.assertEqual("content", bound.mount["subPath"])


class TestFolder(unittest.TestCase):
    def test_the_pod_sees_every_file_at_its_path(self):
        bound = folder(
            {
                "app.conf": WrittenFile(b"one"),
                "sub/start.sh": WrittenFile(b"two", executable=True),
            }
        )
        self.assertEqual(
            {"app.conf": (b"one", 0o444), "sub/start.sh": (b"two", 0o555)},
            projected(bound),
        )
        self.assertEqual(
            {"name": bound.volume["name"], "mountPath": "/etc/demo", "readOnly": True},
            bound.mount,
        )

    def test_a_large_folder_takes_several_secrets(self):
        half = WrittenFile(b"x" * (OBJECT_LIMIT // 2))
        files = {f"{name}.conf": half for name in "abc"}
        bound = folder(files)
        self.assertEqual(3, len(bound.secrets))
        self.assertEqual(set(files), set(projected(bound)))
        self.assertEqual(set(bound.secrets), set(bound.sources))

    def test_an_error_can_name_the_file_that_is_too_large(self):
        bound = folder(
            {"a": WrittenFile(b"x"), "b/big": WrittenFile(b"x" * OBJECT_LIMIT)}
        )
        self.assertIn(f"{FOLDER}b/big", bound.sources.values())

    def test_a_folder_above_the_limit_is_refused(self):
        part = WrittenFile(b"x" * (OBJECT_LIMIT // 2))
        files = {str(index): part for index in range(FOLDER_LIMIT // OBJECT_LIMIT * 2)}
        with self.assertRaisesRegex(RenderError, "needs a volume"):
            folder(files)

    def test_an_empty_folder_stays_empty(self):
        bound = folder({})
        self.assertEqual({}, bound.secrets)
        self.assertEqual({}, bound.volume["emptyDir"])


if __name__ == "__main__":
    unittest.main()
