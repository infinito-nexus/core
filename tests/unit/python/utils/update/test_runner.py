# covers: utils/cache/files.py utils/update/runner.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.update.runner import bump_text, bump_workflows, newest_ubuntu_label

_BADGE = "<br>![Endpoint Badge](https://img.shields.io/endpoint?url=x)"
_PREVIEW = "[![preview](https://img.shields.io/badge/preview-0969DA)](https://x)"
_README = "\n".join(
    [
        "| Image | Architecture | YAML Label | Included Software |",
        "| --------------------|--------------|---------------------|------------------|",
        f"| Ubuntu 28.04 {_PREVIEW}{_BADGE} | x64 | `ubuntu-28.04` | [ubuntu-28.04] |",
        f"| Ubuntu 26.04{_BADGE} | x64 | `ubuntu-26.04` | [ubuntu-26.04] |",
        f"| Ubuntu 26.04 Arm64{_BADGE} | arm64 | `ubuntu-26.04-arm` | [x] |",
        f"| Ubuntu 24.04{_BADGE} | x64 | `ubuntu-latest` or `ubuntu-24.04` | [x] |",
        f"| Ubuntu Slim{_BADGE} | x64 | `ubuntu-slim` | [ubuntu-slim] |",
        f"| macOS 26 Arm64{_BADGE} | arm64 | `macos-26` | [macOS-26-arm64] |",
    ]
)


class TestNewestUbuntuLabel(unittest.TestCase):
    def test_picks_newest_ga_x64_label(self) -> None:
        self.assertEqual("ubuntu-26.04", newest_ubuntu_label(_README, "x64"))

    def test_picks_newest_ga_arm64_label(self) -> None:
        preview = f"| Ubuntu 28.04 Arm64 {_PREVIEW} | arm64 | `ubuntu-28.04-arm` | x |"
        self.assertEqual(
            "ubuntu-26.04-arm", newest_ubuntu_label(f"{_README}\n{preview}", "arm64")
        )

    def test_none_without_an_ubuntu_row(self) -> None:
        self.assertIsNone(
            newest_ubuntu_label("| Image | x |\n| macOS | arm64 |", "x64")
        )


class TestBumpText(unittest.TestCase):
    def test_raises_older_and_keeps_newer(self) -> None:
        text = (
            "jobs:\n"
            "  a:\n    runs-on: ubuntu-22.04\n"
            "  b:\n    runs-on: ubuntu-24.04\n"
            "  c:\n    runs-on: ubuntu-28.04\n"
            "  d:\n    runs-on: ubuntu-24.04-arm\n"
            "# runs on ubuntu-24.04 elsewhere\n"
        )
        self.assertEqual(
            "jobs:\n"
            "  a:\n    runs-on: ubuntu-26.04\n"
            "  b:\n    runs-on: ubuntu-26.04\n"
            "  c:\n    runs-on: ubuntu-28.04\n"
            "  d:\n    runs-on: ubuntu-24.04-arm\n"
            "# runs on ubuntu-24.04 elsewhere\n",
            bump_text(text, "ubuntu-26.04"),
        )

    def test_an_arm64_label_raises_arm64_labels_only(self) -> None:
        text = (
            "  a:\n    runs-on: ubuntu-24.04\n"
            "  b:\n    runs-on: ubuntu-24.04-arm\n"
            "  c:\n    runs-on: ubuntu-28.04-arm\n"
        )
        self.assertEqual(
            text.replace("ubuntu-24.04-arm", "ubuntu-26.04-arm"),
            bump_text(text, "ubuntu-26.04-arm"),
        )

    def test_a_label_inside_an_expression_is_raised(self) -> None:
        line = (
            "    runs-on: ${{ matrix.architecture == 'arm64' && 'ubuntu-%s' "
            "|| 'ubuntu-%s' }}\n"
        )
        old = line % ("24.04-arm", "24.04")
        self.assertEqual(
            line % ("26.04-arm", "24.04"), bump_text(old, "ubuntu-26.04-arm")
        )
        self.assertEqual(line % ("24.04-arm", "26.04"), bump_text(old, "ubuntu-26.04"))

    def test_the_labels_of_the_deploy_matrix_are_raised(self) -> None:
        table = 'RUNNERS = {"amd64": "ubuntu-%s", "arm64": "ubuntu-%s"}\n'
        old = table % ("24.04", "24.04-arm")
        self.assertEqual(
            table % ("26.04", "26.04-arm"),
            bump_text(bump_text(old, "ubuntu-26.04"), "ubuntu-26.04-arm"),
        )


class TestBumpWorkflows(unittest.TestCase):
    def test_rewrites_only_changed_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "old.yml").write_text("runs-on: ubuntu-24.04\n", encoding="utf-8")
            (root / "new.yml").write_text("runs-on: ubuntu-26.04\n", encoding="utf-8")

            changed = bump_workflows(root, "ubuntu-26.04")

            self.assertEqual([root / "old.yml"], changed)
            self.assertEqual(
                "runs-on: ubuntu-26.04\n", read_text(str(root / "old.yml"))
            )


if __name__ == "__main__":
    unittest.main()
