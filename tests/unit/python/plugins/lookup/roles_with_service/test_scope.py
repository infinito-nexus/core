# covers: ansible.cfg meta/categories.yml plugins/lookup/roles_with_service.py roles/** utils/cache/__init__.py utils/cache/yaml.py utils/domains/__init__.py utils/domains/primary_domain.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/dashboard.py utils/roles/applications/mcp.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
import unittest

from tests.utils.recording_applications import RecordingApplications

from ._harness import RolesWithServiceHarness


class RolesWithServiceScopeTests(RolesWithServiceHarness, unittest.TestCase):
    def test_group_names_scopes_to_deployed_consumers(self):
        applications = {
            "web-app-foo": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["foo.example.com"]},
            },
            "web-app-bar": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["bar.example.com"]},
            },
        }
        result = self._run(
            ["logout"], applications, vars_={"group_names": ["web-app-foo"]}
        )[0]
        self.assertEqual([r["id"] for r in result], ["web-app-foo"])

    def test_scope_all_ignores_group_names(self):
        applications = {
            "web-svc-logout": {
                "services": {"matomo": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["logout.example.com"]},
            },
        }
        gn = {"group_names": ["web-app-matomo"]}
        self.assertEqual(
            [r["id"] for r in self._run(["matomo"], applications, vars_=gn)[0]],
            [],
            "default host scope drops a consumer absent from this host's group_names",
        )
        all_scoped = self._run(["matomo"], applications, vars_=gn, scope="all")[0]
        self.assertEqual(
            [r["id"] for r in all_scoped],
            ["web-svc-logout"],
            "scope='all' returns deployment-scoped consumers regardless of group_names",
        )

    def test_deployment_scope_spans_hosts_but_not_the_whole_repository(self):
        applications = {
            "web-app-foo": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["foo.example.com"]},
            },
            "web-app-bar": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["bar.example.com"]},
            },
            "web-app-undeployed": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["undeployed.example.com"]},
            },
        }
        vars_ = {
            "group_names": ["web-app-foo"],
            "groups": {
                "web-app-foo": ["host-a"],
                "web-app-bar": ["host-b"],
                "web-app-undeployed": [],
            },
        }
        result = self._run(["logout"], applications, vars_=vars_, scope="deployment")[0]
        self.assertEqual(
            sorted(r["id"] for r in result),
            ["web-app-bar", "web-app-foo"],
            "a role deployed on another host of the same deployment is "
            "reachable; a role in the repository but in no group is not",
        )

    def test_self_provider_is_excluded(self):
        applications = {
            "web-svc-logout": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["logout.example.com"]},
            },
            "web-app-foo": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["foo.example.com"]},
            },
        }
        result = self._run(["logout"], applications)[0]
        self.assertEqual([r["id"] for r in result], ["web-app-foo"])

    def test_absent_group_names_keeps_all_consumers(self):
        applications = {
            "web-app-foo": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["foo.example.com"]},
            },
            "web-app-bar": {
                "services": {"logout": {"enabled": True, "shared": True}},
                "domains": {"canonical": ["bar.example.com"]},
            },
        }
        result = self._run(["logout"], applications)[0]
        self.assertEqual([r["id"] for r in result], ["web-app-bar", "web-app-foo"])


class RolesWithServiceReadTests(RolesWithServiceHarness, unittest.TestCase):
    @staticmethod
    def _applications() -> RecordingApplications:
        return RecordingApplications(
            {
                f"web-app-{name}": {
                    "services": {service: {"enabled": True, "shared": True}},
                    "domains": {"canonical": [f"{name}.example.com"]},
                }
                for name, service in (
                    ("foo", "logout"),
                    ("bar", "logout"),
                    ("other", "matomo"),
                )
            }
        )

    def test_the_host_scope_reads_the_deployed_roles_only(self):
        applications = self._applications()
        result = self._run(
            ["logout"], applications, vars_={"group_names": ["web-app-foo"]}
        )[0]
        self.assertEqual(["web-app-foo"], [entry["id"] for entry in result])
        self.assertEqual({"web-app-foo"}, set(applications.read))
        self.assertEqual([], applications.viewed)

    def test_the_whole_scope_reads_the_consumers_only(self):
        applications = self._applications()
        result = self._run(["logout"], applications, scope="all")[0]
        self.assertEqual(
            ["web-app-bar", "web-app-foo"], [entry["id"] for entry in result]
        )
        self.assertEqual({"web-app-bar", "web-app-foo"}, set(applications.read))
        self.assertEqual([(("services", "logout"),)], applications.viewed)

    def test_a_direction_reads_the_services_of_every_role(self):
        applications = self._applications()
        self._run(["mcp"], applications, topic="mcp", direction="server", scope="all")
        self.assertEqual([(("services",),), (("mcp",),)], applications.viewed)


if __name__ == "__main__":
    unittest.main()
