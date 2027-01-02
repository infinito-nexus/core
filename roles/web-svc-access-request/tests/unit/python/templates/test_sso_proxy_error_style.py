# covers: roles/web-svc-access-request/** roles/web-svc-access-request/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-front-inj-design/templates/css/tokens.css.j2 roles/web-svc-design/meta/services.yml
from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser

from utils.design.palette import build_palette, contrast

from .test_sso_proxy_error_page import DESIGN, _render

PALETTE = build_palette(DESIGN["colors"]["base"])
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
COMBINATOR = re.compile(r"[\s>+~]+")
SIMPLE = re.compile(r"[.:]?[\w-]+")
TOKEN = re.compile(r"var\((--design-[\w-]+)\)")
LENGTH = re.compile(r"([\d.]+)(rem|vw)")
REM = 16
SECTION_AND_BOX_PADDING = 2 * (1.5 + 1.25) * REM + 2
WIDEST_BOLD_DIGIT_EM = 0.7
FOCUS = (":focus", ":focus-visible")
STATES = ((), (":hover",), (":hover", ":active"), FOCUS)


class _Page(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.controls: list[list[str]] = []
        self.viewport: dict[str, str] = {}
        self.style = ""
        self._in_style = False
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = {name: value or "" for name, value in attrs}
        self._in_style = tag == "style"
        if tag in {"a", "button"}:
            classes = attributes["class"].split()
            self.controls.append([tag, *(f".{name}" for name in classes)])
        if attributes.get("name") == "viewport":
            self.viewport = dict(
                part.strip().split("=", 1) for part in attributes["content"].split(",")
            )

    def handle_endtag(self, tag):
        self._in_style = self._in_style and tag != "style"

    def handle_data(self, data):
        if self._in_style:
            self.style += data

    def rules(self) -> list[tuple[set[str], str]]:
        """The page's own rules, the one that wins last.

        Returns:
            ``(simple selectors of the last part, declarations)`` per selector.
        """
        selectors = [
            (selector.strip(), body)
            for group, body in RULE.findall(self.style)
            for selector in group.split(",")
        ]
        selectors.sort(key=lambda rule: rule[0].count(".") + rule[0].count(":"))
        return [
            (set(SIMPLE.findall(COMBINATOR.split(selector)[-1])), body)
            for selector, body in selectors
        ]

    def look(self, *names: str) -> dict[str, str]:
        """The declarations the page's own sheet gives an element.

        Args:
            names: tag, ``.class`` and ``:state`` names of the element.
        """
        declared = (
            line.split(":", 1)
            for wanted, body in self.rules()
            if wanted <= set(names)
            for line in body.split(";")
            if ":" in line
        )
        return {
            name.strip(): value.strip()
            for name, value in declared
            if value.strip() != "inherit"
        }


def _color(value: str, mode: str) -> str:
    return PALETTE[mode][TOKEN.search(value).group(1)]


def _pixels(size: str, width: int) -> float:
    return min(
        float(number) * (REM if unit == "rem" else width / 100)
        for number, unit in LENGTH.findall(size)
    )


class TestSsoProxyErrorStyle(unittest.TestCase):
    def setUp(self) -> None:
        self.page = _Page(_render())

    def assert_readable(self, look: dict[str, str]) -> None:
        self.assertLessEqual({"color", "background-color"}, set(look))
        for mode in PALETTE:
            with self.subTest(mode=mode):
                self.assertGreaterEqual(
                    contrast(
                        _color(look["color"], mode),
                        _color(look["background-color"], mode),
                    ),
                    4.5,
                )

    def test_every_control_is_readable_in_every_state_and_mode(self) -> None:
        self.assertTrue(self.page.controls)
        for control in self.page.controls:
            for state in STATES:
                with self.subTest(control=control, state=state):
                    self.assert_readable(self.page.look(*control, *state))

    def test_no_control_takes_its_look_from_a_foreign_sheet(self) -> None:
        own = set().union(*(names for names, _ in self.page.rules()))
        for tag, *classes in self.page.controls:
            with self.subTest(tag=tag, classes=classes):
                self.assertLessEqual(set(classes), own)

    def test_the_texts_of_the_box_are_readable_in_both_modes(self) -> None:
        for names in ((".error-box",), (".error-box", ".error-title")):
            with self.subTest(names=names):
                self.assert_readable(self.page.look(*names))

    def test_every_focused_control_shows_a_ring_that_stands_out(self) -> None:
        ground = self.page.look(".error-box").get("background-color", "")
        for control in self.page.controls:
            outline = self.page.look(*control, *FOCUS).get("outline", "")
            with self.subTest(control=control):
                self.assertIn("solid", outline.split())
                self.assertGreaterEqual(_pixels(outline, 0), 2)
                for mode in PALETTE:
                    self.assertGreaterEqual(
                        contrast(_color(outline, mode), _color(ground, mode)), 3
                    )

    def test_the_status_code_stays_inside_the_box_on_a_phone(self) -> None:
        size = self.page.look(".status-code")["font-size"]
        for width in (320, 390):
            with self.subTest(width=width):
                self.assertLessEqual(
                    3 * WIDEST_BOLD_DIGIT_EM * _pixels(size, width),
                    width - SECTION_AND_BOX_PADDING,
                )

    def test_the_reader_may_zoom_the_page_to_twice_its_size(self) -> None:
        self.assertNotIn(self.page.viewport.get("user-scalable"), {"no", "0"})
        limit = self.page.viewport.get("maximum-scale")
        self.assertTrue(limit is None or float(limit) >= 2)


if __name__ == "__main__":
    unittest.main()
