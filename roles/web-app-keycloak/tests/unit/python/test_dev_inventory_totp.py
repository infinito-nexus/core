# covers: roles/web-app-keycloak/** tests/unit/*/roles/web-app-keycloak/** utils/** group_vars/** plugins/** library/** templates/** inventories/development/default.yml
import json
import tempfile
import unittest
from pathlib import Path

from cli.administration.deploy.development.common import DEV_INVENTORY_VARS_FILE
from cli.administration.inventory.provision.host_vars import (
    apply_vars_overrides,
    apply_vars_overrides_from_file,
)
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROOT = Path(PROJECT_ROOT)
VARS_FILE = ROOT / DEV_INVENTORY_VARS_FILE


def _totp_enforced(document: dict) -> object:
    return document["applications"]["web-app-keycloak"]["services"]["keycloak"][
        "realm"
    ]["totp_enforced"]


class TestDevInventorySwitchesTotpEnforcementOff(unittest.TestCase):
    def test_provision_carries_the_override_into_host_vars(self) -> None:
        variant_bake = {
            "applications": {
                "web-app-keycloak": {
                    "services": {"keycloak": {"email": {"policy": "external"}}}
                }
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            host_vars = Path(directory) / "localhost.yml"
            apply_vars_overrides_from_file(
                host_vars_file=host_vars, vars_file=VARS_FILE
            )
            apply_vars_overrides(
                host_vars_file=host_vars, json_str=json.dumps(variant_bake)
            )
            self.assertIs(False, _totp_enforced(load_yaml_any(str(host_vars))))


if __name__ == "__main__":
    unittest.main()
