# covers: roles/web-app-bigbluebutton/meta/legal.yml roles/web-app-bigbluebutton/meta/variants.yml roles/sys-front-inj-legal/vars/main.yml
import unittest

from tests.unit.python.utils.legal._places import places_without_bar


class TestBigBlueButtonShowsTheLegalLinksWithoutTheBar(unittest.TestCase):
    def test_every_variant_without_the_bar_hands_the_consent_script_a_place(
        self,
    ) -> None:
        places = places_without_bar("web-app-bigbluebutton")
        self.assertTrue(places, "no variant switches the bar off")
        for index, place in places.items():
            with self.subTest(variant=index):
                self.assertTrue(place, "Greenlight has no option for an imprint")


if __name__ == "__main__":
    unittest.main()
