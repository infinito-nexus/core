# covers: ansible.cfg meta/categories.yml plugins/lookup/roles_with_service.py roles/** utils/cache/__init__.py utils/cache/yaml.py utils/domains/__init__.py utils/domains/primary_domain.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/dashboard.py utils/roles/applications/mcp.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
import unittest
import unittest.mock

from ._harness import RolesWithServiceHarness


class RolesWithServiceDirectionTests(RolesWithServiceHarness, unittest.TestCase):
    def _mcp_role(self, direction: str, **mcp_extra) -> dict:
        mcp = {
            "enabled": True,
            "shared": True,
            "direction": direction,
            "transport": "streamable_http",
            "auth": "bearer_token",
            "auth_subject": "user",
            "endpoint": {
                "service_key": "baserow",
                "path": "/mcp",
                "port_key": "http",
            },
        }
        mcp.update(mcp_extra)
        return {
            "services": {
                "mcp": mcp,
                "baserow": {"ports": {"local": {"http": 8021}}},
            },
            "domains": {"canonical": ["srv.example.com"]},
        }

    def test_direction_filter_excludes_other_direction(self):
        applications = {
            "web-app-server": self._mcp_role("server"),
            "web-app-client": self._mcp_role("client"),
        }
        result = self._run(["mcp"], applications, direction="server")[0]
        self.assertEqual([r["id"] for r in result], ["web-app-server"])

    def test_direction_filter_includes_both(self):
        applications = {"web-app-duplex": self._mcp_role("both")}
        result = self._run(["mcp"], applications, direction="server")[0]
        self.assertEqual([r["id"] for r in result], ["web-app-duplex"])

    def test_direction_entry_carries_endpoint_metadata(self):
        applications = {"web-app-server": self._mcp_role("server")}
        entry = self._run(["mcp"], applications, direction="server")[0][0]
        self.assertEqual(entry["transport"], "streamable_http")
        self.assertEqual(entry["auth"], "bearer_token")
        self.assertEqual(entry["auth_subject"], "user")
        self.assertEqual(
            entry["endpoint"],
            {
                "service_key": "baserow",
                "path": "/mcp",
                "port": 8021,
            },
        )

    def test_direction_entry_carries_the_implementation(self):
        applications = {
            "web-app-adapter": self._mcp_role("server", implementation="adapter"),
            "web-app-plain": self._mcp_role("server"),
        }
        entries = self._run(["mcp"], applications, direction="server")[0]
        self.assertEqual(
            {e["id"]: e["implementation"] for e in entries},
            {"web-app-adapter": "adapter", "web-app-plain": None},
        )

    def test_direction_endpoint_port_falls_back_to_internal(self):
        role = self._mcp_role("server")
        role["services"]["baserow"] = {"ports": {"internal": {"http": 80}}}
        applications = {"web-app-server": role}
        entry = self._run(["mcp"], applications, direction="server")[0][0]
        self.assertEqual(entry["endpoint"]["port"], 80)

    def test_the_internal_port_wins_without_any_exposure_declaration(self):
        role = self._mcp_role("server")
        role["services"]["baserow"]["ports"]["internal"] = {"http": 80}
        applications = {"web-app-server": role}
        entry = self._run(["mcp"], applications, direction="server")[0][0]
        self.assertEqual(entry["endpoint"]["port"], 80)

    def test_an_exposure_declaration_does_not_change_the_port(self):
        role = self._mcp_role("server")
        role["services"]["mcp"]["exposure"] = "public"
        role["services"]["baserow"]["ports"]["internal"] = {"http": 80}
        applications = {"web-app-server": role}
        entry = self._run(["mcp"], applications, direction="server")[0][0]
        self.assertEqual(entry["endpoint"]["port"], 80)

    def test_the_consumers_are_derived_once_for_all_providers(self):
        refusing = self._mcp_role("server")
        refusing["services"]["flowise"] = {"mcp_consumer": False}
        flowise = self._mcp_role("both")
        flowise["services"]["flowise"] = {"mcp_consumer": True}
        applications = {
            "web-app-flowise": flowise,
            "web-app-open": self._mcp_role("server"),
            "web-app-refusing": refusing,
        }
        with (
            unittest.mock.patch.object(
                self.mod,
                "declared_mcp_consumers",
                side_effect=self.mod.declared_mcp_consumers,
            ) as derived,
            unittest.mock.patch(
                "utils.roles.applications.mcp.declared_mcp_consumers",
                side_effect=AssertionError("derived again for one provider"),
            ),
        ):
            entries = self._run(["mcp"], applications, direction="server")[0]
        self.assertEqual(
            {
                "web-app-flowise": [],
                "web-app-open": ["web-app-flowise"],
                "web-app-refusing": [],
            },
            {entry["id"]: entry["allowed_consumers"] for entry in entries},
        )
        derived.assert_called_once()

    def test_without_direction_kwarg_shape_is_unchanged(self):
        applications = {"web-app-server": self._mcp_role("server")}
        entry = self._run(["mcp"], applications)[0][0]
        self.assertEqual(
            sorted(entry), ["canonical_domain", "canonical_url", "id", "iframe"]
        )


if __name__ == "__main__":
    unittest.main()
