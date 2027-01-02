# covers: plugins/lookup/deploy_entities.py
import unittest
import unittest.mock

from ansible.errors import AnsibleError

from plugins.lookup.deploy_entities import LookupModule

MODULE = "plugins.lookup.deploy_entities"
GROUPS = ["web-app-matomo", "web-app-nextcloud", "servers"]


class TestDeployEntitiesLookup(unittest.TestCase):
    def _run(self, running, closure=None, side_effect=None):
        deployment = unittest.mock.Mock()
        deployment.run.return_value = [{"running": running}]
        applications = unittest.mock.Mock()
        applications.run.return_value = [{"web-app-matomo": {}}]
        with (
            unittest.mock.patch(
                f"{MODULE}.lookup_loader.get",
                side_effect=lambda name, **kwargs: {
                    "applications": applications,
                    "deployment": deployment,
                }[name],
            ),
            unittest.mock.patch(
                f"{MODULE}.types_from_group_names", return_value=["server"]
            ),
            unittest.mock.patch(
                f"{MODULE}.deploy_closure",
                return_value=closure
                or {"web-app-matomo", "svc-db-mariadb", "web-svc-matomo"},
                side_effect=side_effect,
            ) as closure_mock,
            unittest.mock.patch(
                f"{MODULE}.entity_name", side_effect=lambda role: role.split("-", 2)[-1]
            ),
        ):
            result = LookupModule().run([GROUPS], variables={"group_names": GROUPS})
        return result, closure_mock

    def test_the_entities_of_the_closure_are_returned_once_and_sorted(self):
        result, _closure = self._run(GROUPS)
        self.assertEqual(result, [["mariadb", "matomo"]])

    def test_the_running_applications_seed_the_closure(self):
        _result, closure = self._run(["web-app-matomo"])
        self.assertEqual(closure.call_args.args[1], ["web-app-matomo"])
        self.assertEqual(closure.call_args.kwargs["group_names"], GROUPS)
        self.assertEqual(closure.call_args.kwargs["host_types"], ["server"])

    def test_a_running_application_outside_the_groups_seeds_nothing(self):
        _result, closure = self._run(["web-app-gitea"])
        self.assertEqual(closure.call_args.args[1], [])

    def test_a_closure_error_becomes_an_ansible_error(self):
        with self.assertRaises(AnsibleError):
            self._run(GROUPS, side_effect=ValueError("broken"))

    def test_a_wrong_term_count_is_rejected(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run([GROUPS, GROUPS])


if __name__ == "__main__":
    unittest.main()
