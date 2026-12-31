# covers: roles/*/meta/legal.yml roles/*/meta/services.yml roles/*/meta/variants.yml roles/sys-front-inj-legal/vars/main.yml
import unittest

from tests.unit.python.utils.legal._places import places_with_folded_bar

LINKED_INSIDE = (
    "web-app-baserow",
    "web-app-checkmk",
    "web-app-confluence",
    "web-app-espocrm",
    "web-app-funkwhale",
    "web-app-hermes",
    "web-app-jenkins",
    "web-app-jitsi",
    "web-app-litellm",
    "web-app-pgadmin",
    "web-app-phpmyadmin",
    "web-app-workspace",
    "web-app-worldmonitor",
)


class TestAFoldedBarLeavesALegalLinkInView(unittest.TestCase):
    def test_every_variant_with_a_folded_bar_hands_the_consent_script_a_place(
        self,
    ) -> None:
        for role in LINKED_INSIDE:
            places = places_with_folded_bar(role)
            self.assertTrue(places, f"no variant of {role} starts with a folded bar")
            for index, place in places.items():
                with self.subTest(role=role, variant=index):
                    self.assertTrue(place, "the folded bar hides the only legal links")


if __name__ == "__main__":
    unittest.main()
