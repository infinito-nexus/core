import unittest
import unittest.mock

from ansible.errors import AnsibleError

from utils.preflight.context import DeployClosureContext

from . import load_plugin

PLUGIN = load_plugin("form_faults")
LookupModule = PLUGIN.LookupModule
MODULE = PLUGIN.__name__


def _application(name: str) -> dict:
    field = {"source": "services.app.name", "mode": "enforced", "selector": "#name"}
    return {
        "services": {"app": {"name": name}},
        "forms": {"site": {"path": "/settings", "fields": {"title": field}}},
    }


class TestFormFaultsLookup(unittest.TestCase):
    def _run(self, terms, applications, side_effect=None):
        context = DeployClosureContext(
            roles=sorted([*applications, "svc-db-mariadb"]),
            applications=applications,
            config=unittest.mock.Mock(),
            lookup=lambda name: {},
        )
        with unittest.mock.patch(
            f"{MODULE}.deploy_closure_context",
            return_value=context,
            side_effect=side_effect,
        ):
            return LookupModule().run(terms, variables={})

    def test_every_form_with_template_text_is_named_without_its_value(self):
        faults = self._run(
            [["web-app-a"]],
            {
                "web-app-a": _application("{{ secret_path }}"),
                "web-app-b": _application("Shop"),
                "web-app-c": _application("{{ secret_path }}"),
            },
        )[0]
        self.assertEqual(
            ["web-app-a site", "web-app-c site"],
            [fault.split(":")[0] for fault in faults],
        )
        self.assertNotIn("secret_path", " ".join(faults))

    def test_a_value_the_inventory_lacks_is_a_fault(self):
        application = _application("Shop")
        del application["services"]["app"]["name"]
        self.assertEqual(
            1, len(self._run([["web-app-a"]], {"web-app-a": application})[0])
        )

    def test_record_ids_the_locks_refuse_are_a_fault_without_their_text(self):
        for ids, faults in (
            (["web.base.url"], 0),
            ("web.base.url", 1),
            (None, 1),
            (["{{ web.base.url }}"], 1),
        ):
            with self.subTest(ids=ids):
                application = _application("Shop")
                application["services"]["app"]["ids"] = ids
                application["forms"]["site"]["record"] = {
                    "selector": "#key",
                    "source": "services.app.ids",
                }
                found = self._run([["web-app-a"]], {"web-app-a": application})[0]
                self.assertEqual(faults, len(found))
                self.assertNotIn("web.base.url", " ".join(found))

    def test_record_ids_no_shared_lock_reads_are_no_fault(self):
        application = _application("Shop")
        application["services"]["app"]["ids"] = "web.base.url"
        site = application["forms"]["site"]
        site["record"] = {"selector": "#key", "source": "services.app.ids"}
        site["native"] = True
        self.assertEqual([], self._run([["web-app-a"]], {"web-app-a": application})[0])

    def test_a_closure_error_becomes_an_ansible_error(self):
        with self.assertRaises(AnsibleError):
            self._run([[]], {}, side_effect=TypeError("x"))

    def test_anything_but_one_term_is_refused(self):
        for terms in (None, [], [["a"], ["b"]]):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                LookupModule().run(terms)


if __name__ == "__main__":
    unittest.main()
