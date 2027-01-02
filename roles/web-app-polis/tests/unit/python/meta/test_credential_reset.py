# covers: roles/web-app-polis/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.inventory.provision.reset import reset_credentials
from cli.administration.inventory.ruamel_io import load_document
from utils.cache.files import PROJECT_ROOT

GENERATOR = (
    "cli.administration.inventory.provision.reset.generate_credentials_for_roles"
)
APPLICATION = "web-app-polis"
STORED = """\
        {name}: !vault |
          $ANSIBLE_VAULT;1.1;AES256
          6174726573740a
"""


def _after_reset(*names: str) -> set[str]:
    """Args:
        names: the credentials of Polis the inventory holds.

    Returns:
        The credentials that keep their value at a reset.
    """
    with tempfile.TemporaryDirectory() as temporary:
        inventory = Path(temporary, "localhost.yml")
        inventory.write_text(
            f"---\napplications:\n  {APPLICATION}:\n    secrets:\n      credentials:\n"
            + "".join(STORED.format(name=name) for name in names),
            encoding="utf-8",
        )
        with patch(GENERATOR):
            reset_credentials(
                application_ids=[APPLICATION],
                roles_dir=PROJECT_ROOT / "roles",
                host_vars_file=inventory,
                vault_password_file=Path(temporary, ".password"),
                project_root=PROJECT_ROOT,
                env=None,
                schema=True,
                users=False,
                exclude=set(),
            )
        application = load_document(inventory)["applications"][APPLICATION]
        return set(application["secrets"]["credentials"])


class TestCredentialReset(unittest.TestCase):
    def test_stored_values_stay_readable_and_the_other_secrets_are_renewed(self):
        kept = _after_reset(
            "database_password",
            "participant_signing_key",
            "mail_link_key",
            "encryption_password",
        )
        self.assertEqual(kept, {"encryption_password"})


if __name__ == "__main__":
    unittest.main()
