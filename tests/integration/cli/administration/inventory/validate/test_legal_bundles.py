# covers: inventories/bundles/servers/** ansible.cfg group_vars/** plugins/filter/** plugins/lookup/** roles/*/meta/** roles/web-svc-legal/vars/main.yml
from __future__ import annotations

import contextlib
import io
import unittest

from cli.administration.inventory.validate.legal import validate_legal_pages
from utils import PROJECT_ROOT
from utils.tests.buckets import register

BUNDLES = PROJECT_ROOT / "inventories" / "bundles" / "servers"


class _Bundle:
    bundle = BUNDLES

    def test_the_legal_pages_accept_the_bundle(self) -> None:
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_legal_pages(self.bundle, PROJECT_ROOT / "roles")
        self.assertEqual((errors, warnings.getvalue()), ([], ""))


for _bundle in sorted(path.parent for path in BUNDLES.glob("*/inventory.yml")):
    register(
        globals(),
        f"TestLegalPagesOf_{_bundle.name.replace('-', '_')}",
        _Bundle,
        bundle=_bundle,
    )


if __name__ == "__main__":
    unittest.main()
