from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

_CALLBACK = re.compile(r"'callback'\s*=>\s*'\\?([\w\\]+)::(\w+)'")


def observers(root: Path) -> list[tuple[Path, str, str]]:
    """
    Args:
        root: repository root holding ``roles/``.

    Returns:
        ``(events.php, class, method)`` for every observer callback a role's
        Moodle plugin declares.
    """
    return [
        (events, name, method)
        for events in sorted(root.glob("roles/*/files/**/db/events.php"))
        for name, method in _CALLBACK.findall(read_text(str(events)))
    ]


def unresolved(root: Path) -> list[str]:
    """
    Args:
        root: repository root holding ``roles/``.

    Returns:
        ``<events.php>: <class>::<method>`` for every callback whose class file
        below the plugin's ``classes/`` declares no such method.
    """
    found: list[str] = []
    for events, name, method in observers(root):
        source = events.parent.parent.joinpath(
            "classes", *name.split("\\")[1:]
        ).with_suffix(".php")
        declared = source.is_file() and re.search(
            rf"\bfunction\s+{re.escape(method)}\s*\(",
            read_text(str(source)),
        )
        if not declared:
            found.append(f"{events.relative_to(root)}: {name}::{method}")
    return found


class TestEventObserversResolve(unittest.TestCase):
    def test_every_observer_callback_names_a_declared_method(self) -> None:
        self.assertTrue(observers(PROJECT_ROOT))
        found = unresolved(PROJECT_ROOT)
        self.assertFalse(
            found,
            "Moodle calls these observer callbacks on their event, but the "
            "class file below the plugin's classes/ declares no such method:\n  "
            + "\n  ".join(found),
        )


class TestObserverResolution(unittest.TestCase):
    EVENTS = (
        "<?php\n$observers = [\n    [\n"
        "        'eventname' => '\\core\\event\\user_loggedin',\n"
        "        'callback' => '\\local_x\\observer::{method}',\n"
        "    ],\n];\n"
    )
    OBSERVER = (
        "<?php\nnamespace local_x;\nclass observer {\n"
        "    public static function user_loggedin($event): void {}\n}\n"
    )

    def _unresolved(self, method: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp, "roles", "web-app-x", "files", "local", "x")
            plugin.joinpath("db").mkdir(parents=True)
            plugin.joinpath("classes").mkdir()
            plugin.joinpath("db", "events.php").write_text(
                self.EVENTS.format(method=method), encoding="utf-8"
            )
            plugin.joinpath("classes", "observer.php").write_text(
                self.OBSERVER, encoding="utf-8"
            )
            return unresolved(Path(tmp))

    def test_a_declared_callback_resolves(self) -> None:
        self.assertEqual([], self._unresolved("user_loggedin"))

    def test_a_callback_to_a_missing_method_is_reported(self) -> None:
        self.assertEqual(
            ["roles/web-app-x/files/local/x/db/events.php: local_x\\observer::gone"],
            self._unresolved("gone"),
        )


if __name__ == "__main__":
    unittest.main()
