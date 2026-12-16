"""Generalist lint guard for the role-mapping SPOT.

For every role under ``roles/`` and every entry in
:data:`utils.roles.mapping.ROLE_FILES`, this test cross-checks the
schema's ``mandatory`` / ``allowed`` policy against what the role
actually ships on disk:

* **Forbidden file present.** The role's type set is not permitted to
  carry the file. Either declare a marker that legitimises the file
  (e.g. add ``application_id`` to ``vars/main.yml``) or remove the
  file.
* **Mandatory file missing.** At least one of the role's types
  requires the file. Create the file or change the role's type by
  removing the marker that pulls the type in.
* **Forbidden entry present.** The dotted path is set in the file but
  no type the role belongs to permits it.
* **Mandatory entry missing.** A type the role belongs to requires
  the dotted path, but it is absent or empty in the file.

A role MAY carry several types simultaneously; the role's effective
policy is the UNION over its types: a file/entry is required when ANY
type requires it, allowed when ANY type allows it, and forbidden only
when no type allows it.

Policy resolution per (file, role_type):

1. an explicit type entry overrides everything else;
2. otherwise the :data:`utils.roles.mapping.ROLE_TYPE_ALL` wildcard
   acts as the fallback;
3. otherwise the file/entry is implicitly forbidden for that type.
"""

from __future__ import annotations

import unittest

from utils.roles.type import get_role_types
from utils.roles.validation.mapping import KINDS, role_violations

from . import PROJECT_ROOT

_ROLES_DIR = PROJECT_ROOT / "roles"


class TestRoleMapping(unittest.TestCase):
    def test_role_files_match_mapping_spot(self):
        found: dict[str, list[str]] = {kind: [] for kind in KINDS}

        for role_dir in sorted(
            p
            for p in _ROLES_DIR.iterdir()
            if p.is_dir() and not p.name.startswith("__")
        ):
            type_label = ", ".join(sorted(get_role_types(role_dir)))
            rel_role = role_dir.relative_to(PROJECT_ROOT)
            for kind, location in role_violations(role_dir):
                found[kind].append(f"{rel_role}/{location} (role types: {type_label})")

        sections: list[str] = []
        for kind in KINDS:
            if found[kind]:
                sections.append(f"{kind} ({len(found[kind])}):")
                sections.extend(f"  - {item}" for item in found[kind])

        if sections:
            self.fail(
                "Role mapping violations vs. utils/roles/mapping.py:\n"
                + "\n".join(sections)
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
