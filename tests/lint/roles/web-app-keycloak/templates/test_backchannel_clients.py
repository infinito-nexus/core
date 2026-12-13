from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_META_FORMS

CLIENT_ID_CONSUMERS = (
    "roles/*/templates/**/*.j2",
    "roles/*/vars/*.yml",
    "roles/*/tasks/**/*.yml",
    f"roles/*/{ROLE_FILE_META_FORMS}",
)
CLIENT_ID_LOOKUP = re.compile(
    r"lookup\(\s*'config'\s*,\s*[^,()]+,\s*'services\.sso\.oidc\.clients\.\w+'\s*"
    r"(?P<tail>[,)])(?P<fallback>\s*\|\s*default\b)?"
)


def client_id_consumers() -> dict[str, str]:
    sources = {}
    for pattern in CLIENT_ID_CONSUMERS:
        for path in PROJECT_ROOT.glob(pattern):
            source = read_text(str(path))
            if CLIENT_ID_LOOKUP.search(source):
                sources[str(path.relative_to(PROJECT_ROOT))] = source
    return sources


def silent_client_fallbacks(sources: dict[str, str]) -> list[str]:
    """Return every per-app client id lookup that would not fail on a missing entry.

    Args:
        sources: role files keyed by their path.
    """
    return [
        f"{path}: {match.group(0)}"
        for path, source in sources.items()
        for match in CLIENT_ID_LOOKUP.finditer(source)
        if match.group("tail") == "," or match.group("fallback")
    ]


class TestPerAppClientIdsFailLoudly(unittest.TestCase):
    def setUp(self) -> None:
        self.consumers = client_id_consumers()

    def test_no_per_app_client_id_falls_back_to_another_client(self) -> None:
        self.assertEqual(silent_client_fallbacks(self.consumers), [])

    def test_a_lookup_with_a_fallback_is_caught(self) -> None:
        sources = {
            "default-argument": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse', OIDC.CLIENT.ID) }}",
            "default-filter": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse') | default(OIDC.CLIENT.ID) }}",
            "strict": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse') }}",
        }
        self.assertEqual(
            [finding.split(":")[0] for finding in silent_client_fallbacks(sources)],
            ["default-argument", "default-filter"],
        )


if __name__ == "__main__":
    unittest.main()
