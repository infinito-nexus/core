# covers: meta/distros.yml
import unittest

from ansible.modules import yum_repository

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str
from utils.packages.calls import STATE_PRESENT
from utils.packages.plan import build_plan
from utils.packages.registry import build_registry, resolve
from utils.packages.signed_source import YUM_SOURCE_DIR
from utils.packages.source_files import source_files

PACKAGE = "wazuh-agent"


def _facts(family: str) -> dict:
    return {"os_family": family, "distribution": family}


class TestTheFilesOfASignedSource(unittest.TestCase):
    def _plan(self, family: str) -> list:
        spec = resolve(build_registry(PROJECT_ROOT)[PACKAGE], family, family)
        return build_plan(spec, STATE_PRESENT)

    def test_debian_names_every_file_the_install_writes(self) -> None:
        written = [
            call.args["dest"] for call in self._plan("Debian") if "dest" in call.args
        ]
        self.assertEqual(2, len(written))
        self.assertEqual(written, source_files(PACKAGE, _facts("Debian"), PROJECT_ROOT))

    def test_redhat_names_the_key_and_the_file_the_module_writes(self) -> None:
        plan = self._plan("RedHat")
        keys = [call.args["dest"] for call in plan if "dest" in call.args]
        (source,) = (
            call.args for call in plan if call.module.endswith("yum_repository")
        )
        options = load_yaml_str(yum_repository.DOCUMENTATION)["options"]
        folder = source.get("reposdir", options["reposdir"]["default"])
        file = source.get("file", source["name"])
        self.assertEqual(
            sorted([*keys, f"{folder}/{file}.repo"]),
            sorted(source_files(PACKAGE, _facts("RedHat"), PROJECT_ROOT)),
        )
        self.assertEqual(options["reposdir"]["default"], YUM_SOURCE_DIR)


if __name__ == "__main__":
    unittest.main()
