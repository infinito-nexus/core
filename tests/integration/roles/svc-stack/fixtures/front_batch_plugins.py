from __future__ import annotations

STUB_LATE_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [[{"id": terms[0], "role": kwargs["role"], "phase": "late",
                  "tls_mode": "off", "errors": []}]]
"""

STUB_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{RESULT}]
"""

STUB_PROBE = """import json
import os

from ansible.module_utils.basic import AnsibleModule


def main():
    module = AnsibleModule(
        argument_spec={key: {"type": "raw"} for key in (
            "urls", "method", "status_codes", "attempts", "delay", "timeout",
            "validate_certs", "follow_redirects", "workers")},
    )
    answers = json.loads(os.environ["STUB_PROBE_STATUS"])
    module.exit_json(changed=False, status={name: answers[name] for name in module.params["urls"]})


main()
"""
