from __future__ import annotations

import importlib.util
import unittest

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent"


def _load():
    spec = importlib.util.spec_from_file_location(
        "lookup_wazuh_agent_whodata_state",
        str(ROLE / "lookup_plugins" / "wazuh_agent_whodata_state.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _Templar:
    def template(self, value):
        return value


class TestWhodataState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()
        role_vars = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
        cls.started = role_vars["WAZUH_AGENT_SYSCHECK_STARTED"]
        cls.codes = role_vars["WAZUH_AGENT_WHODATA_CODES"]

    def state(self, log, mode, active):
        return self.mod.whodata_state(log, mode, active, self.started, self.codes)

    def test_inactive_reports_why(self):
        self.assertEqual(
            self.state("", "auto", False), "whodata=unavailable reason=no-bpf-lsm"
        )
        self.assertEqual(
            self.state("", "false", False), "whodata=unavailable reason=switched-off"
        )

    def test_no_start_line_is_unknown(self):
        self.assertEqual(
            self.state("(6048)", "auto", True),
            "whodata=unknown reason=no-syscheckd-start-in-log",
        )

    def test_verdict_comes_from_the_code_in_the_log(self):
        log = f"x (6048) y\n{self.started} (pid: 1)\n"
        self.assertEqual(
            self.state(log, "auto", True), "whodata=ebpf reason=healthcheck-passed"
        )

    def test_codes_order_decides_between_two_verdicts(self):
        log = f"(6913) (6019)\n{self.started} (pid: 1)\n"
        self.assertEqual(
            self.state(log, "auto", True), "whodata=audit reason=engine-started"
        )

    def test_start_without_verdict_is_unknown(self):
        log = f"(9203)\n{self.started} (pid: 1)\n"
        self.assertEqual(
            self.state(log, "auto", True), "whodata=unknown reason=no-verdict-in-log"
        )

    def test_lookup_reads_the_role_vars(self):
        lookup = self.mod.LookupModule()
        lookup._templar = _Templar()
        variables = {
            "WAZUH_AGENT_FIM_WHODATA_MODE": "true",
            "WAZUH_AGENT_FIM_WHODATA_ACTIVE": "True",
            "WAZUH_AGENT_SYSCHECK_STARTED": self.started,
            "WAZUH_AGENT_WHODATA_CODES": self.codes,
        }
        log = f"(6048)\n{self.started} (pid: 1)\n"
        self.assertEqual(
            lookup.run([log], variables=variables),
            ["whodata=ebpf reason=healthcheck-passed"],
        )


if __name__ == "__main__":
    unittest.main()
