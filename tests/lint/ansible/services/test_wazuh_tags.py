"""Lint: every collected role has a journald tag and a decoder of its own.

A role's journald tag is its ``application_id``. It must not be a tag the
agent or the ruleset reserves and must not contain the name Wazuh's default
``systemd`` decoder claims, and no two collected roles may share an entity,
which names their base decoder. See
:func:`utils.roles.applications.services.wazuh.tag_errors`.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.cache.applications import get_application_defaults
from utils.roles.applications.services.wazuh import tag_errors


class TestWazuhTags(unittest.TestCase):
    def test_collected_tags_are_usable_and_decoders_unique(self):
        errors = tag_errors(get_application_defaults(roles_dir=ROLES_DIR), ROLES_DIR)
        if errors:
            self.fail("Wazuh tag violations:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
