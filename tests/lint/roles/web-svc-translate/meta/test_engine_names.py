import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-svc-translate"
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
VARS = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
ORDER = SERVICES["translate"]["router"]["order"]
ENGINE_NAMES = re.findall(r"'name': '([^']+)'", VARS["TRANSLATE_ENGINES"])


class TestEngineNames(unittest.TestCase):
    def test_every_routed_engine_has_a_place_in_the_order(self) -> None:
        self.assertEqual(sorted(ORDER), sorted(ENGINE_NAMES))


if __name__ == "__main__":
    unittest.main()
