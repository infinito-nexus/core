import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.utils.image_slice import copy_roots
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.docker.image.toolchain import instructions

_DOCKERFILE = PROJECT_ROOT / "Dockerfile"
_SRC_DIR = "${INFINITO_SRC_DIR}/"
_CHECK = "scripts/install/ansible.sh"


def _materialise_image_slice(destination: Path) -> None:
    """Reproduce what the image holds when it first runs the collection check.

    The Dockerfile copies a handful of paths, runs ``scripts/install/ansible.sh``
    against them, and only afterwards copies the rest of the tree. Anything
    ``utils.install.collections`` imports beyond that slice is absent in the
    layer that executes it, which no import inside a full checkout can show.
    The list is read from the Dockerfile rather than restated here, so a COPY
    added or dropped moves this probe with it.

    The caller must run the slice under ``python -S``. This repository installs
    ``utils`` into site-packages, so without it the interpreter resolves every
    submodule from the checkout however the slice is built, and the probe
    passes on a module that cannot import inside the image.

    Args:
        destination: an empty directory to build the slice in.
    """
    parsed = instructions(read_text(str(_DOCKERFILE)))
    check = next(
        index
        for index, instruction in enumerate(parsed)
        if instruction.keyword == "RUN" and _CHECK in instruction.args
    )
    with copy_roots() as roots:
        for instruction in parsed[:check]:
            if instruction.keyword != "COPY":
                continue
            *sources, target = instruction.args.split()
            if not target.startswith(_SRC_DIR):
                continue
            root = roots[sources.pop(0) if sources[0].startswith("--") else ""]
            into = destination / target.removeprefix(_SRC_DIR)
            for source in (root / rel.lstrip("/") for rel in sources):
                if source.is_dir():
                    shutil.copytree(source, into, dirs_exist_ok=True)
                    continue
                copied = into / source.name if target.endswith("/") else into
                copied.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copied)


_BOOTSTRAP_PROBE = """
import sys


class _NoPyYAML:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "yaml" or fullname.startswith("yaml."):
            raise ImportError("PyYAML is absent during the lint bootstrap")
        return None


sys.meta_path.insert(0, _NoPyYAML())

from pathlib import Path

from utils.install.lint.ansible import collections as lint_collections
from utils.install.collections import declared_pins

for fqcn, version in declared_pins(Path("requirements/requirements.galaxy.yml")):
    print(fqcn, version)
"""


class TestAgainstPyYAML(unittest.TestCase):
    def test_the_parser_runs_with_pyyaml_unimportable(self):
        result = subprocess.run(
            [sys.executable, "-c", _BOOTSTRAP_PROBE],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("community.general", result.stdout)

    def test_the_checker_runs_on_the_slice_the_dockerfile_copies(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slice_root = Path(tmp.name)
        _materialise_image_slice(slice_root)
        requirements = slice_root / "requirements" / "requirements.galaxy.yml"
        self.assertTrue(
            requirements.is_file(),
            "the Dockerfile stopped copying requirements/ before the ansible "
            "install layer; this probe needs it to have something to check",
        )

        result = subprocess.run(
            [
                sys.executable,
                "-S",
                "-m",
                "utils.install.collections",
                str(requirements),
                str(slice_root / "collections"),
            ],
            cwd=str(slice_root),
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotIn(
            "ModuleNotFoundError",
            result.stderr,
            "utils.install.collections reached for a module the image layer "
            "that runs it does not hold; keep it on the standard library",
        )
        self.assertEqual(
            result.returncode,
            1,
            f"an empty collections dir satisfies nothing, so the checker owes "
            f"exit 1 and a list; stderr: {result.stderr}",
        )
        self.assertIn("community.general", result.stdout)


if __name__ == "__main__":
    unittest.main()
