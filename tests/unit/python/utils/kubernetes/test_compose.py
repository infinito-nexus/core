# covers: utils/kubernetes/compose.py utils/kubernetes/errors.py
import unittest

from utils.kubernetes.compose import interpolate, merge, parse_env_file
from utils.kubernetes.errors import RenderError


class TestInterpolate(unittest.TestCase):
    def test_every_form_compose_knows(self):
        variables = {"A": "1", "EMPTY": ""}
        for text, expected in {
            "$$A": "$A",
            "$A-${A}": "1-1",
            "${B:-x}": "x",
            "${EMPTY:-x}": "x",
            "${EMPTY-x}": "",
        }.items():
            with self.subTest(text):
                self.assertEqual(interpolate(text, variables, "w"), expected)

    def test_an_unset_variable_names_itself_and_the_place(self):
        with self.assertRaisesRegex(RenderError, r"w\.command: variable B"):
            interpolate({"command": ["$B"]}, {}, "w")


class TestMerge(unittest.TestCase):
    def test_mappings_merge_lists_append_and_commands_are_replaced(self):
        base = {
            "command": ["a"],
            "volumes": ["v:/v"],
            "environment": ["A=1", "B=1"],
        }
        override = {
            "command": ["b"],
            "volumes": ["w:/w", "v:/v"],
            "environment": {"B": "2"},
        }
        self.assertEqual(
            merge(base, override),
            {
                "command": ["b"],
                "volumes": ["v:/v", "w:/w"],
                "environment": {"A": "1", "B": "2"},
            },
        )

    def test_the_test_of_a_health_check_is_replaced(self):
        merged = merge(
            {"healthcheck": {"test": ["CMD", "old"], "retries": 3}},
            {"healthcheck": {"test": ["CMD", "new"]}},
        )
        self.assertEqual(
            {"healthcheck": {"test": ["CMD", "new"], "retries": 3}}, merged
        )

    def test_a_list_and_another_form_do_not_lose_the_first_one(self):
        for key, base, override in (
            ("env_file", "a.env", ["b.env"]),
            ("networks", ["x"], {"y": {}}),
            ("depends_on", {"x": {}}, ["y"]),
        ):
            with self.subTest(key), self.assertRaisesRegex(RenderError, key):
                merge({key: base}, {key: override})


class TestEnvFile(unittest.TestCase):
    def test_values_stay_raw(self):
        self.assertEqual(
            parse_env_file('# c\n\nA="q"\nB=x=y\nC=\n', "f"),
            {"A": '"q"', "B": "x=y", "C": ""},
        )

    def test_a_line_without_a_value_names_file_and_line(self):
        with self.assertRaisesRegex(RenderError, "f:2"):
            parse_env_file("A=1\nBROKEN\n", "f")


class TestMounts(unittest.TestCase):
    def test_an_override_replaces_the_mount_on_the_same_target(self):
        self.assertEqual(
            merge(["data:/d", "/a:/etc/x"], ["/b:/etc/x:ro"], "volumes"),
            ["data:/d", "/b:/etc/x:ro"],
        )


if __name__ == "__main__":
    unittest.main()
