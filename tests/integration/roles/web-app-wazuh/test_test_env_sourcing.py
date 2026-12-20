from __future__ import annotations

import json
import subprocess
import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.get.service_script_path import FilterModule as ScriptFilters
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-wazuh"
TEMPLATE = ROLE_DIR / "templates" / "test.env.j2"
VARS = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
PASSWORD = "pa ss$(touch /nonexistent);'q\"`id`"
PROBES = [
    {
        "secret": "pw",
        "path": "/login?next=$(id)",
        "data": {"password": "{secret}'\"`id`"},
    }
]
APP = {
    "entity": "pixelfed",
    "decoder": "pixelfed",
    "role": "web-app-pixelfed",
    "program": "web-app-pixelfed",
    "secret_probes": PROBES,
}
PRINTED = (
    "INDEXER_PASSWORD",
    "ALERTS_INDEX",
    "COLLECTED_TAGS",
    "APP_SECRET_PROBES",
    "FOREIGN_TAG",
)


def _lookup(name: str, *args: object, **_kwargs: object) -> object:
    if name == "applications":
        return {"web-app-wazuh": {}, "web-app-pixelfed": {}, "web-app-matomo": {}}
    if name == "config":
        return False if args[1] == "services.wazuh.enabled" else 8080
    if name == "volume":
        return {"docker_name": "wazuh_manager_logs"}
    return {
        "tls": "pixelfed.example.org",
        "container_service": "pixelfed_pixelfed",
    }[name]


def _render(swarm: bool) -> str:
    env = Environment(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(CoreFilters().filters())
    env.filters.update(ScriptFilters().filters())
    env.filters["entity_name"] = entity_name
    return env.from_string(read_text(str(TEMPLATE))).render(
        lookup=_lookup,
        application_id="web-app-wazuh",
        IS_SWARM_MODE=swarm,
        WAZUH_TEST_APP=APP,
        WAZUH_TEST_FOREIGN_TAG="web-app-matomo",
        WAZUH_RULESET={"collected": [APP]},
        WAZUH_ALERTS_INDEX=VARS["WAZUH_ALERTS_INDEX"],
        WAZUH_APP_CANARY_HOST="127.0.0.1",
        WAZUH_CANARY_MARKER=VARS["WAZUH_CANARY_MARKER"],
        WAZUH_CANARY_RULE_ID=VARS["WAZUH_CANARY_RULE_ID"],
        WAZUH_DEPLOYED_CODE_FAILED_RULE_ID=1,
        WAZUH_DEPLOYED_CODE_MODIFIED_RULE_ID=2,
        WAZUH_DEPLOYED_CODE_UNMERGED_RULE_ID=3,
        WAZUH_DEPLOYED_CODE_UNVERIFIED_RULE_ID=4,
        WAZUH_DEPLOYED_CODE_PROOF_CHECKOUT="",
        WAZUH_DEPLOYED_CODE_CHECKOUTS=[],
        WAZUH_RULESET_DEPLOYED_CODE={"program": "infinito-deployed-code"},
        WAZUH_RULESET_SELFTEST={"decoder": "selftest", "program": "selftest"},
        WAZUH_INDEXER_ADMIN_PASSWORD=PASSWORD,
        WAZUH_INDEXER_INTERNAL_API_URL="https://wazuh-indexer:9200",
        WAZUH_INDEXER_ROOT_CA_CONTAINER="/usr/share/wazuh-indexer/certs/root-ca.pem",
        WAZUH_INDEXER_RESOLVE="wazuh-indexer:9200:127.0.0.1",
        WAZUH_INDEXER_ADMIN_USERNAME="admin",
        BIN_RESOLVE_CONTAINER_ID="/usr/local/bin/resolve-container-id",
        WAZUH_CANARY_WAIT_RETRIES=VARS["WAZUH_CANARY_WAIT_RETRIES"],
        WAZUH_POLL_DELAY=VARS["WAZUH_POLL_DELAY"],
        WAZUH_TEST_IMAGE=VARS["WAZUH_TEST_IMAGE"],
        WAZUH_SERVICE_KEYS=VARS["WAZUH_SERVICE_KEYS"],
        WAZUH_MANAGER_CONTAINER="wazuh-manager",
        WAZUH_INDEXER_CONTAINER="wazuh-indexer",
        WAZUH_DASHBOARD_CONTAINER="wazuh-dashboard",
    )


class TestTestEnvSourcing(unittest.TestCase):
    def test_sourcing_runs_nothing_and_keeps_every_value_whole(self) -> None:
        printer = "".join(f'printf "%s\\n" "${{{key}}}"; ' for key in PRINTED)
        for swarm in (False, True):
            with self.subTest(swarm=swarm):
                result = subprocess.run(
                    ["bash", "-c", f"set -ea; . /dev/stdin; set +ea; {printer}"],
                    input=_render(swarm),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    result.stderr, "", "sourcing test.env must not run anything"
                )
                self.assertEqual(
                    result.stdout.splitlines(),
                    [
                        PASSWORD,
                        VARS["WAZUH_ALERTS_INDEX"],
                        APP["program"],
                        json.dumps(PROBES, separators=(",", ":")),
                        "web-app-matomo",
                    ],
                )


if __name__ == "__main__":
    unittest.main()
