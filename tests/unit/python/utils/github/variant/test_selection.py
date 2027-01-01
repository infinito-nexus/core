# covers: meta/categories.yml meta/distros.yml
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from utils.github.variant import selection
from utils.github.variant.pools import ENGINES
from utils.symbol_glossary import to_emoji


def _row(name: str, variant: int) -> dict:
    return {"name": name, "variant": variant}


class TestParseAscii(unittest.TestCase):
    def test_a_bare_role_pins_nothing(self) -> None:
        pin = selection.parse("web-app-a")
        self.assertEqual(pin, selection.Pin("web-app-a"))
        self.assertFalse(pin.pinned)

    def test_every_axis_is_read(self) -> None:
        self.assertEqual(
            selection.parse("web-app-a#0,2@swarm+tor%debian/zfs:arm64"),
            selection.Pin(
                "web-app-a", (0, 2), "swarm", "tor", "debian", "zfs", "arm64"
            ),
        )

    def test_the_distro_and_filesystem_are_optional_like_the_rest(self) -> None:
        pin = selection.parse("web-app-a@swarm")
        self.assertIsNone(pin.distro)
        self.assertIsNone(pin.filesystem)

    def test_a_filesystem_alone_still_counts_as_a_narrowing(self) -> None:
        pin = selection.parse("web-app-a/ext4")
        self.assertEqual(pin.filesystem, "ext4")
        self.assertTrue(pin.pinned)

    def test_an_unknown_distro_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a%debain")

    def test_an_unknown_filesystem_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a/xfs")

    def test_an_architecture_alone_still_counts_as_a_narrowing(self) -> None:
        pin = selection.parse("web-app-a:arm64")
        self.assertEqual(pin.architecture, "arm64")
        self.assertTrue(pin.pinned)

    def test_an_unknown_architecture_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a:riscv64")

    def test_the_token_round_trips_through_describe(self) -> None:
        token = "web-app-a#0,2@swarm+tor%debian/zfs:arm64"
        self.assertEqual(selection.describe(selection.parse(token)), token)

    def test_every_network_word_pins_its_network_mode(self) -> None:
        for word in ("clearnet", "tor", "multi"):
            with self.subTest(word=word):
                self.assertEqual(
                    selection.parse(f"web-app-a@compose+{word}").network, word
                )

    def test_a_role_id_ending_in_tor_is_not_read_as_an_axis(self) -> None:
        self.assertEqual(selection.parse("svc-net-tor"), selection.Pin("svc-net-tor"))

    def test_an_unknown_mode_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a@swrm")

    def test_an_unknown_network_mode_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a+onion")

    def test_an_unparsable_token_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a#zwei")


class TestParseLabel(unittest.TestCase):
    def _label(self, mode: str, network: str) -> str:
        return f"{to_emoji(mode)}{to_emoji(network)}web-app-a#2"

    def test_the_glyphs_carry_mode_and_network_mode(self) -> None:
        self.assertEqual(
            selection.parse(self._label("swarm", "tor")),
            selection.Pin("web-app-a", (2,), "swarm", "tor"),
        )

    def test_every_network_glyph_pins_its_network_mode(self) -> None:
        for word in ("clearnet", "tor", "multi"):
            with self.subTest(word=word):
                self.assertEqual(
                    selection.parse(self._label("compose", word)).network, word
                )

    def test_the_priority_star_is_not_part_of_the_name(self) -> None:
        pasted = f"{self._label('compose', 'tor')} {to_emoji('priority')}"
        self.assertEqual(selection.parse(pasted).app, "web-app-a")

    def test_the_scanner_glyph_is_not_part_of_the_name(self) -> None:
        for engine in ENGINES:
            with self.subTest(engine=engine):
                pasted = (
                    f"{to_emoji('swarm')}{to_emoji('tor')}{to_emoji(engine)}web-app-a#2"
                )
                self.assertEqual(
                    selection.parse(pasted),
                    selection.Pin("web-app-a", (2,), "swarm", "tor"),
                )

    def test_a_host_label_pins_the_mode_only(self) -> None:
        pasted = f"{to_emoji('host')}{to_emoji('test_host')}web-app-a"
        self.assertEqual(
            selection.parse(pasted), selection.Pin("web-app-a", (), "host")
        )

    def test_the_distro_and_filesystem_glyphs_are_read_too(self) -> None:
        pasted = (
            f"{to_emoji('swarm')}{to_emoji('tor')}"
            f"{to_emoji('fedora')}{to_emoji('btrfs')}web-app-a#2"
        )
        self.assertEqual(
            selection.parse(pasted),
            selection.Pin("web-app-a", (2,), "swarm", "tor", "fedora", "btrfs"),
        )

    def test_the_architecture_glyph_is_read_too(self) -> None:
        pasted = (
            f"{to_emoji('swarm')}{to_emoji('tor')}{to_emoji('fedora')}"
            f"{to_emoji('btrfs')}{to_emoji('arm64')}web-app-a#2"
        )
        self.assertEqual(
            selection.parse(pasted),
            selection.Pin(
                "web-app-a", (2,), "swarm", "tor", "fedora", "btrfs", "arm64"
            ),
        )

    def test_a_full_label_with_mesh_and_engine_glyphs_reads_every_axis(
        self,
    ) -> None:
        pasted = (
            f"{to_emoji('host')}{to_emoji('test_host')}{to_emoji('direct')}"
            f"{to_emoji('ubuntu')}{to_emoji('zfs')}{to_emoji('amd64')}"
            f"{to_emoji('trivy')}web-app-a#0"
        )
        self.assertEqual(
            selection.parse(pasted),
            selection.Pin(
                "web-app-a", (0,), "host", None, "ubuntu", "zfs", "amd64", False
            ),
        )

    def test_a_title_pasted_with_its_caller_path_aborts_rather_than_guessing(
        self,
    ) -> None:
        """``/`` opens the filesystem axis, so a pasted caller path must abort
        loudly instead of splitting the token somewhere inside the path."""
        pasted = "🎶 Orchestrate CI / test-deploy-chunk-1 / " + self._label(
            "swarm", "tor"
        )
        with self.assertRaises(SystemExit):
            selection.parse(pasted)

    def test_the_two_spellings_may_not_contradict_each_other(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse(f"{to_emoji('swarm')}web-app-a@compose")

    def test_a_full_swarm_job_title_pastes_back_every_axis(self) -> None:
        """The direct and standalone glyphs carry a variation selector, which
        the parser strips from the token before it reads the glyphs."""
        pasted = (
            f"{to_emoji('swarm')}{to_emoji('tor')}{to_emoji('direct')}"
            f"{to_emoji('arch')}{to_emoji('zfs')}{to_emoji('ha')}web-app-a#0"
        )
        self.assertEqual(
            selection.parse(pasted),
            selection.Pin(
                "web-app-a", (0,), "swarm", "tor", "arch", "zfs", None, False, "ha"
            ),
        )

    def test_the_standalone_glyph_pins_the_standalone_topology(self) -> None:
        pasted = f"{to_emoji('swarm')}{to_emoji('standalone')}web-app-a"
        self.assertEqual(selection.parse(pasted).topology, "standalone")


class TestParseTopologyAscii(unittest.TestCase):
    def test_the_tilde_pins_the_db_topology(self) -> None:
        self.assertEqual(
            selection.parse("web-app-a#0@swarm+tor%arch/zfs&direct~ha"),
            selection.Pin(
                "web-app-a", (0,), "swarm", "tor", "arch", "zfs", None, False, "ha"
            ),
        )

    def test_an_unknown_topology_aborts(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-a~cluster")

    def test_the_topology_pin_selects_only_entries_of_that_topology(self) -> None:
        pin = selection.parse("web-app-a~ha")
        self.assertTrue(
            selection.covers(pin, {"apps": "web-app-a", "db_topology": "ha"})
        )
        self.assertFalse(
            selection.covers(pin, {"apps": "web-app-a", "db_topology": "standalone"})
        )


class TestNames(unittest.TestCase):
    def test_the_query_filters_on_role_ids_only(self) -> None:
        pins = selection.parse_list("web-app-a#0@swarm web-app-b+tor")
        self.assertEqual(selection.names(pins), "web-app-a web-app-b")

    def test_a_role_pinned_twice_is_named_once(self) -> None:
        pins = selection.parse_list("web-app-a#0 web-app-a#1")
        self.assertEqual(selection.names(pins), "web-app-a")


_ROWS = [_row("web-app-a", 0), _row("web-app-a", 1), _row("web-app-b", 0)]


class TestApply(unittest.TestCase):
    def test_no_selection_keeps_every_row_untouched(self) -> None:
        self.assertEqual(selection.apply(_ROWS, []), _ROWS)

    def test_a_pinned_variant_drops_the_other_variants(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-a#1"))
        self.assertEqual([row["variant"] for row in kept], [1])

    def test_the_pinned_axes_ride_along_on_the_row(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-a#0@swarm+tor"))
        self.assertEqual(kept[0]["pin_mode"], "swarm")
        self.assertEqual(kept[0]["pin_network"], "tor")

    def test_an_unpinned_row_carries_open_axes(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-b"))
        self.assertEqual([kept[0]["pin_mode"], kept[0]["pin_network"]], [None, None])
        self.assertEqual(
            [kept[0]["pin_distro"], kept[0]["pin_filesystem"]], [None, None]
        )

    def test_the_pinned_distro_and_filesystem_ride_along_too(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-a#0%debian/zfs"))
        self.assertEqual(kept[0]["pin_distro"], "debian")
        self.assertEqual(kept[0]["pin_filesystem"], "zfs")

    def test_only_an_explicit_variant_marks_the_row_pinned(self) -> None:
        explicit = selection.apply(_ROWS, selection.parse_list("web-app-a#0"))
        name_only = selection.apply(_ROWS, selection.parse_list("web-app-b"))
        self.assertEqual(
            [explicit[0]["pin_explicit"], name_only[0]["pin_explicit"]], [True, False]
        )

    def test_the_pinned_architecture_rides_along_too(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-a#0:arm64"))
        self.assertEqual(kept[0]["pin_architecture"], "arm64")

    def test_one_variant_that_failed_on_two_architectures_comes_back_twice(
        self,
    ) -> None:
        kept = selection.apply(
            _ROWS, selection.parse_list("web-app-a#0:amd64 web-app-a#0:arm64")
        )
        self.assertEqual([row["pin_architecture"] for row in kept], ["amd64", "arm64"])

    def test_one_variant_that_failed_on_two_distros_comes_back_twice(self) -> None:
        kept = selection.apply(
            _ROWS, selection.parse_list("web-app-a#0%debian web-app-a#0%fedora")
        )
        self.assertEqual([row["pin_distro"] for row in kept], ["debian", "fedora"])

    def test_one_variant_that_failed_in_two_modes_comes_back_twice(self) -> None:
        kept = selection.apply(
            _ROWS,
            selection.parse_list("web-app-a#0@compose+tor web-app-a#0@swarm+tor"),
        )
        self.assertEqual(
            [(row["variant"], row["pin_mode"], row["pin_network"]) for row in kept],
            [(0, "compose", "tor"), (0, "swarm", "tor")],
        )

    def test_one_variant_that_failed_in_two_network_modes_comes_back_twice(
        self,
    ) -> None:
        kept = selection.apply(
            _ROWS,
            selection.parse_list("web-app-a#0@swarm+tor web-app-a#0@swarm+multi"),
        )
        self.assertEqual([row["pin_network"] for row in kept], ["tor", "multi"])

    def test_the_same_narrowing_written_twice_stays_one_deploy(self) -> None:
        kept = selection.apply(
            _ROWS,
            selection.parse_list("web-app-a#0@swarm+tor web-app-a#0@swarm+tor"),
        )
        self.assertEqual(len(kept), 1)

    def test_a_bare_role_loses_to_a_token_that_narrows_the_same_row(self) -> None:
        kept = selection.apply(
            _ROWS, selection.parse_list("web-app-a web-app-a#0@swarm+tor")
        )
        self.assertEqual(
            [(row["variant"], row["pin_mode"]) for row in kept],
            [(0, "swarm"), (1, None)],
        )

    def test_an_explicit_variant_survives_an_equal_role_token_before_it(
        self,
    ) -> None:
        kept = selection.apply(
            _ROWS, selection.parse_list("web-app-a@compose web-app-a#0@compose")
        )
        self.assertEqual(
            [(row["variant"], row["pin_explicit"]) for row in kept],
            [(0, True), (1, False)],
        )

    def test_two_pins_on_one_role_keep_their_own_axes(self) -> None:
        kept = selection.apply(
            _ROWS, selection.parse_list("web-app-a#0@swarm web-app-a#1@compose")
        )
        self.assertEqual([row["pin_mode"] for row in kept], ["swarm", "compose"])

    def test_the_query_order_survives_the_selection(self) -> None:
        kept = selection.apply(_ROWS, selection.parse_list("web-app-b web-app-a"))
        self.assertEqual([row["name"] for row in kept], [row["name"] for row in _ROWS])

    def test_a_pin_that_matches_nothing_aborts_instead_of_running_empty(self) -> None:
        with self.assertRaises(SystemExit):
            selection.apply(_ROWS, selection.parse_list("web-app-b#7"))

    def test_a_bare_role_that_matches_nothing_is_tolerated(self) -> None:
        self.assertEqual(selection.apply(_ROWS, selection.parse_list("web-app-c")), [])

    def test_a_pin_on_an_undiscovered_role_is_tolerated_like_a_bare_one(self) -> None:
        self.assertEqual(
            selection.apply(_ROWS, selection.parse_list("web-app-c#0,2")), []
        )


class TestMain(unittest.TestCase):
    def test_a_pasted_label_prints_in_ascii_form(self) -> None:
        pasted = f"{to_emoji('swarm')}{to_emoji('tor')}web-app-a#2 web-app-b%debian"
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(selection.main([pasted]), 0)
        self.assertEqual(out.getvalue(), "web-app-a#2@swarm+tor web-app-b%debian\n")


if __name__ == "__main__":
    unittest.main()
