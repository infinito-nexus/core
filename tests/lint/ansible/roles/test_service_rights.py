"""Lint: the ``rights`` block of a service names known rights and a reason.

On Kubernetes no pod runs as root. A service that cannot do without it needs an
exception with its reason in the role's ``meta/services.yml``::

    <service>:
      rights:
        exception:
          reason: why this service cannot run without root

The render reads the same block, see :mod:`utils.kubernetes.rights`.
"""

from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.kubernetes.rights import problems
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT


class TestServiceRights(unittest.TestCase):
    def test_every_security_block_is_complete(self) -> None:
        files = sorted((PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_SERVICES}"))
        self.assertTrue(files)
        offenders = []
        for path in files:
            services = load_yaml_any(str(path), default_if_missing={}) or {}
            offenders += [
                f"{path.relative_to(PROJECT_ROOT)}: {name}: {problem}"
                for name, service in services.items()
                if isinstance(service, dict) and "rights" in service
                for problem in problems(service["rights"])
            ]
        self.assertEqual([], offenders, "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
