"""The paused page shows the sleeping beaver, the paused notice and every
contact channel, and every word on it comes from the catalogue entry or the
contact data."""

from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "sys-svc-app-control"
TEMPLATE = ROLE / "templates" / "paused.html.j2"
STYLE = ROLE / "files" / "paused.css"
SOURCE = load_yaml(ROLE / "files" / "paused_i18n.yml")
BRANDS = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["APP_CONTROL_CONTACT_BRANDS"]
APART = re.compile(
    r"@(?:keyframes|media\s*\(prefers-reduced-motion)[^{]*"
    r"\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}"
)
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
COMBINATOR = re.compile(r"[\s>+~]+")
SIMPLE = re.compile(r"[.#]?[\w-]+")
DECLARATION = re.compile(r"([-\w]+):\s*([^;]+)")
ARGUMENTS = re.compile(r"\([^)]*\)")
TIME = re.compile(r"[\d.]+m?s")
ROUNDS = re.compile(r"infinite|[\d.]+")

TEXTS = {key: f"{key} from the catalogue" for key in SOURCE} | {"dir": "rtl"}
CONTACT = {
    "email": "ops@example.org",
    "phone": "+49 30 1234 567",
    "newsletter": "https://news.example.org/subscribe",
    "mastodon": "@ops@social.example.org",
    "web-app-bluesky": "",
    "matrix": "   ",
    "telegram": "https://t.me/ops",
    "signal": " ops.42 ",
}
LISTED = {
    channel: address.strip() for channel, address in CONTACT.items() if address.strip()
}
LABELS = {
    "email": TEXTS["channel_email"],
    "phone": TEXTS["channel_phone"],
    "newsletter": TEXTS["channel_newsletter"],
    "mastodon": BRANDS["mastodon"],
    "telegram": "telegram",
    "signal": "signal",
}


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.texts: list[tuple[str, str]] = []
        self.links: list[str] = []
        self.classes: set[str] = set()
        self.elements: list[set[str]] = []
        self.root: dict[str, str] = {}
        self.style = ""

    def handle_starttag(self, tag, attrs):
        attributes = {name: value or "" for name, value in attrs}
        if tag == "html":
            self.root = attributes
        if tag == "a":
            self.links.append(attributes["href"])
        classes = attributes.get("class", "").split()
        self.classes.update(classes)
        self.elements.append({tag, *(f".{name}" for name in classes)})
        self.stack.append(tag)

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop() != tag:
            continue

    def handle_data(self, data):
        if "style" in self.stack:
            self.style += data
            return
        text = data.strip()
        if text:
            self.texts.append((self.stack[-1], text))

    def text_of(self, tag: str) -> list[str]:
        return [text for owner, text in self.texts if owner == tag]

    def looks(self) -> list[dict[str, str]]:
        """The declarations of every element for a reader who allows motion.

        Returns:
            One ``{property: value}`` mapping per element, in page order. A
            selector counts by its last part, so ``.a .b`` reaches every ``.b``.
        """
        rules = [
            (COMBINATOR.split(selector.strip())[-1].split(":")[0], body)
            for selectors, body in RULE.findall(APART.sub("", self.style))
            for selector in selectors.split(",")
        ]
        return [
            {
                name: value
                for last, body in rules
                if set(SIMPLE.findall(last)) <= names
                for name, value in DECLARATION.findall(body)
            }
            for names in self.elements
        ]


def _seconds(time: str) -> float:
    return float(time[:-2]) / 1000 if time.endswith("ms") else float(time[:-1])


def _movement_end(look: dict[str, str]) -> float:
    """The second at which the last animation of an element comes to rest.

    Args:
        look: the declarations of the element.
    """
    ends = []
    for one in ARGUMENTS.sub("", look["animation"]).split(","):
        duration, delay, *_ = [*filter(TIME.fullmatch, one.split()), "0s", "0s"]
        rounds, *_ = [*filter(ROUNDS.fullmatch, one.split()), "1"]
        timing = {
            "animation-duration": duration,
            "animation-delay": delay,
            "animation-iteration-count": rounds,
            **look,
        }
        ends.append(
            _seconds(timing["animation-delay"])
            + _seconds(timing["animation-duration"])
            * float(timing["animation-iteration-count"].replace("infinite", "inf"))
        )
    return max(ends)


def _render(source: str, added_style: str = "") -> _Page:
    env = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["combine"] = lambda base, other: {**base, **other}
    env.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None
    rendered = env.from_string(source).render(
        paused_entry={"key": "de", "value": TEXTS},
        APP_CONTROL_CONTACT_BRANDS=BRANDS,
        APP_CONTROL_PAUSED_STYLE=read_text(str(STYLE)) + added_style,
        service_provider={"contact": CONTACT},
    )
    page = _Page()
    page.feed(rendered)
    page.close()
    return page


def _foreign_texts(page: _Page) -> list[str]:
    allowed = (
        {value for key, value in TEXTS.items() if key != "dir"}
        | set(LISTED.values())
        | set(LABELS.values())
    )
    return [text for _, text in page.texts if text not in allowed]


def _template() -> str:
    return read_text(str(TEMPLATE))


class TestPausedPage(unittest.TestCase):
    def setUp(self) -> None:
        self.page = _render(_template())

    def test_the_page_carries_the_language_and_direction_of_its_entry(self) -> None:
        self.assertEqual(self.page.root, {"lang": "de", "dir": "rtl"})

    def test_the_scene_is_the_beaver_sleeping_behind_the_pause_sign(self) -> None:
        self.assertLessEqual(
            {"scene", "beaver", "z", "z1", "z2", "z3"}, self.page.classes
        )
        self.assertEqual(
            [text for owner, text in self.page.texts if owner == "title"],
            [TEXTS["title"], TEXTS["illustration"]],
        )

    def test_the_beaver_and_its_sleep_marks_are_animated(self) -> None:
        for selector in (".beaver", ".z"):
            with self.subTest(selector=selector):
                self.assertRegex(
                    self.page.style,
                    rf"(?m)^{re.escape(selector)}\{{[^}}]*animation:(?!none)\w+",
                )

    def assert_comes_to_rest(self, page: _Page) -> None:
        moving = [look for look in page.looks() if "animation" in look]
        self.assertTrue(moving)
        self.assertLessEqual(max(map(_movement_end, moving)), 5)

    def test_every_movement_ends_within_five_seconds(self) -> None:
        self.assert_comes_to_rest(self.page)

    def test_negative_control_an_endless_movement_is_reported(self) -> None:
        for rule in (
            ".beaver,.z1{animation:breathe 4s infinite}",
            ".z{animation-iteration-count:infinite}",
            ".scene .beaver{animation:breathe 4s infinite}",
            "h1{animation:breathe 900ms 6}",
        ):
            with self.subTest(rule=rule), self.assertRaises(self.failureException):
                self.assert_comes_to_rest(_render(_template(), rule))

    def test_the_sleep_marks_stay_visible_once_they_rest(self) -> None:
        for look in self.page.looks():
            with self.subTest(look=look):
                self.assertNotEqual(look.get("opacity"), "0")

    def test_the_page_states_that_the_service_is_paused(self) -> None:
        self.assertEqual(self.page.text_of("h1"), [TEXTS["heading"]])
        self.assertEqual(self.page.text_of("p"), [TEXTS["notice"]])
        self.assertEqual(self.page.text_of("h2"), [TEXTS["contact"]])

    def test_every_declared_contact_channel_is_listed_with_its_label(self) -> None:
        self.assertEqual(
            self.page.text_of("dt"), [LABELS[channel] for channel in LISTED]
        )
        addresses = self.page.text_of("dd") + self.page.text_of("a")
        self.assertEqual(sorted(addresses), sorted(LISTED.values()))

    def test_mail_phone_and_web_channels_are_links(self) -> None:
        self.assertEqual(
            self.page.links,
            [
                "mailto:ops@example.org",
                "tel:+49301234567",
                "https://news.example.org/subscribe",
                "https://t.me/ops",
            ],
        )

    def test_every_word_comes_from_the_catalogue_entry_or_the_contact_data(
        self,
    ) -> None:
        self.assertEqual(_foreign_texts(_render(_template())), [])

    def test_negative_control_a_literal_text_in_the_template_is_reported(
        self,
    ) -> None:
        drifted = _template().replace("<h2>", "<h2>Contact us: ")
        self.assertNotEqual(drifted, _template())
        self.assertTrue(_foreign_texts(_render(drifted)))

    def test_negative_control_a_skipped_channel_breaks_the_listing(self) -> None:
        drifted = _template().replace(
            "if raw | trim %}", "if raw | trim and channel != 'phone' %}"
        )
        self.assertNotEqual(drifted, _template())
        self.assertNotIn(LABELS["phone"], _render(drifted).text_of("dt"))


if __name__ == "__main__":
    unittest.main()
