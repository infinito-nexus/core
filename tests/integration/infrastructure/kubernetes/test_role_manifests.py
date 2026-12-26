"""Every role and variant renders to manifests, or refuses as recorded.

``refusals.yml`` lists the roles of this repository. A role that a pull placed
is held to its own word instead: it may refuse only while its
``meta/services.yml`` does not switch Kubernetes on.
"""

from __future__ import annotations

import unittest

from utils.modes import KUBERNETES
from utils.roles.custom import is_pulled
from utils.roles.meta_lookup import get_role_mode_enabled

from ._render import ROLES, jobs
from ._translate import REFUSALS, translated, variant_key


def _expected(role: str, key: str, reason: str) -> bool:
    if key in REFUSALS:
        return REFUSALS[key] in reason
    return is_pulled(ROLES, role) and not get_role_mode_enabled(
        ROLES / role, mode=KUBERNETES
    )


class TestRoleManifests(unittest.TestCase):
    def test_every_variant_renders_or_refuses_as_recorded(self):
        refused = {job: reason for job, _, reason in translated(jobs()) if reason}
        unexpected = {
            variant_key(job): reason
            for job, reason in refused.items()
            if not _expected(job[0], variant_key(job), reason)
        }
        stale = sorted(set(REFUSALS) - set(map(variant_key, refused)))
        self.assertEqual(
            (unexpected, stale),
            ({}, []),
            "a role refuses for a reason refusals.yml does not record, or renders "
            "although refusals.yml says it refuses; update refusals.yml",
        )
