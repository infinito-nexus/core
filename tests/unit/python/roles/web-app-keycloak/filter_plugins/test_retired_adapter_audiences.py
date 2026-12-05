from __future__ import annotations

import importlib.util
import unittest

from utils.cache.files import PROJECT_ROOT

PLUGIN = PROJECT_ROOT / "roles/web-app-keycloak/filter_plugins/protocol_mappers.py"
PREFIX = "mcp-adapter"
GITEA = f"{PREFIX}-web-app-gitea"
ZAMMAD = f"{PREFIX}-web-app-zammad"

_spec = importlib.util.spec_from_file_location("kc_protocol_mappers", PLUGIN)
mappers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mappers)


def audience_mapper(name: str, audience: str, mapper_id: str) -> dict:
    """
    Args:
        name: the mapper's name.
        audience: the audience it adds.
        mapper_id: the id Keycloak gave it.

    Returns:
        An audience mapper as kcadm holds it.
    """
    return {
        "id": mapper_id,
        "name": name,
        "protocolMapper": "oidc-audience-mapper",
        "config": {"included.custom.audience": audience},
    }


SHARED = audience_mapper(f"audience {PREFIX}", PREFIX, "m-shared")
RENAMED = audience_mapper(f"audience {ZAMMAD}", ZAMMAD, "m-zammad")
OPERATOR = audience_mapper("audience reporting", "reporting-api", "m-operator")
KEPT = audience_mapper(f"audience {GITEA}", GITEA, "m-gitea")
DRIFTED = audience_mapper(f"audience {GITEA}", "stale", "m-drifted")
EXISTING_REALM = [SHARED, RENAMED, OPERATOR, KEPT]
DESIRED = [audience_mapper(f"audience {GITEA}", GITEA, "")]


def retired(current: list[dict], desired: list[dict]) -> list[str]:
    return [
        m["id"]
        for m in mappers.kc_retired_adapter_audience_mappers(current, desired, PREFIX)
    ]


class TestRetiredAdapterAudienceMappers(unittest.TestCase):
    def test_an_existing_realm_loses_exactly_the_retired_adapter_audiences(
        self,
    ) -> None:
        self.assertEqual(["m-shared", "m-zammad"], retired(EXISTING_REALM, DESIRED))

    def test_a_client_that_renders_no_mapper_loses_every_adapter_audience(
        self,
    ) -> None:
        self.assertEqual(
            ["m-shared", "m-zammad", "m-gitea"], retired(EXISTING_REALM, [])
        )

    def test_a_client_audience_mapper_retires_like_a_custom_one(self) -> None:
        def as_client(mapper: dict) -> dict:
            return {
                **mapper,
                "config": {
                    "included.client.audience": mapper["config"][
                        "included.custom.audience"
                    ]
                },
            }

        contract = [as_client(mapper) for mapper in EXISTING_REALM]
        self.assertEqual(
            ["m-shared", "m-zammad"],
            retired(contract, [as_client(mapper) for mapper in DESIRED]),
        )

    def test_a_drifted_desired_mapper_is_left_to_the_drift_converge(self) -> None:
        self.assertEqual([], retired([DRIFTED], DESIRED))

    def test_negative_control_the_drift_converge_alone_keeps_them(self) -> None:
        drifted = mappers.kc_drifted_protocol_mappers(EXISTING_REALM, DESIRED)
        self.assertEqual([], [m["id"] for m in drifted])

    def test_negative_control_the_prefix_alone_spares_the_operators_mapper(
        self,
    ) -> None:
        taken = mappers.kc_retired_adapter_audience_mappers(
            EXISTING_REALM, DESIRED, "reporting-api"
        )
        self.assertEqual(["m-operator"], [m["id"] for m in taken])


if __name__ == "__main__":
    unittest.main()
