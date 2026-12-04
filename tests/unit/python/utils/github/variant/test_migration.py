from __future__ import annotations

import unittest

from utils.github.variant import axes, label, migration, selection
from utils.github.variant.vpn import wants_vpn
from utils.symbol_glossary import to_emoji

_BASELINES = {"web-app-old": "v9.1.0"}


def _baselines(app: str) -> str:
    return _BASELINES.get(app, "")


def _row(name: str, modes: tuple[str, ...] = ("compose",), **extra) -> dict:
    return {"name": name, "variant": 0, "modes": modes} | extra


def _assign(rows, **kwargs) -> list[dict[str, str]]:
    kwargs.setdefault("distros", axes.DISTROS)
    kwargs.setdefault("filesystems", axes.FILESYSTEMS)
    kwargs.setdefault("architectures", axes.ARCHITECTURES)
    kwargs.setdefault("baselines", _baselines)
    return axes.assign(rows, sweep=0, network_input="clearnet", **kwargs)


class TestRotation(unittest.TestCase):
    def test_the_rotation_is_deterministic_and_covers_both_states(self) -> None:
        picks = [migration.wants_migration(position, 0) for position in range(8)]
        self.assertEqual(
            picks, [migration.wants_migration(position, 0) for position in range(8)]
        )
        self.assertEqual(set(picks), {True, False})

    def test_consecutive_sweep_blocks_flip_a_row(self) -> None:
        self.assertNotEqual(
            migration.wants_migration(0, 0), migration.wants_migration(0, 8)
        )

    def test_it_never_moves_in_lockstep_with_the_mesh(self) -> None:
        pairs = {
            (wants_vpn(position, 0), migration.wants_migration(position, 0))
            for position in range(8)
        }
        self.assertEqual(len(pairs), 4)

    def test_a_row_without_baseline_never_migrates(self) -> None:
        for mode in migration.MIGRATION_MODES:
            self.assertFalse(
                migration.rotated_migration(
                    "", position=4, sweep=0, pin=True, migration_mode=mode
                )
            )

    def test_the_held_axis_wins_over_the_rotation(self) -> None:
        self.assertTrue(
            migration.rotated_migration(
                "v1.0.0", position=0, sweep=0, migration_mode="enabled"
            )
        )
        self.assertFalse(
            migration.rotated_migration(
                "v1.0.0", position=4, sweep=0, migration_mode="disabled"
            )
        )

    def test_unknown_input_falls_back_to_auto(self) -> None:
        self.assertEqual(migration.resolve_migration_mode("bogus"), "auto")
        self.assertEqual(migration.resolve_migration_mode("Enabled"), "enabled")


class TestAssign(unittest.TestCase):
    def test_only_rows_with_a_baseline_migrate_when_enabled(self) -> None:
        entries = _assign(
            [_row("web-app-old"), _row("web-app-new")], migration_mode="enabled"
        )
        self.assertEqual(
            [(e["apps"], e["migration"], e["baseline"]) for e in entries],
            [("web-app-old", "true", "v9.1.0"), ("web-app-new", "false", "")],
        )

    def test_disabled_never_asks_for_a_baseline(self) -> None:
        def refuse(app: str) -> str:
            raise AssertionError(f"resolved a baseline for {app}")

        entries = _assign(
            [_row("web-app-old")], migration_mode="disabled", baselines=refuse
        )
        self.assertEqual(entries[0]["migration"], "false")

    def test_every_mode_can_carry_a_migration_row(self) -> None:
        for mode in ("host", "compose", "swarm"):
            with self.subTest(mode=mode):
                entry = _assign(
                    [_row("web-app-old", (mode,))], migration_mode="enabled"
                )[0]
                self.assertEqual((entry["mode"], entry["migration"]), (mode, "true"))

    def test_auto_rotates_by_position(self) -> None:
        rows = [_row("web-app-old", variant=position) for position in range(8)]
        states = [e["migration"] for e in _assign(rows, migration_mode="auto")]
        expected = [
            "true" if migration.wants_migration(position, 0) else "false"
            for position in range(8)
        ]
        self.assertEqual(states, expected)

    def test_a_priority_row_expands_into_a_fresh_and_a_migration_deploy(self) -> None:
        entries = _assign([_row("web-app-old", priority=True)], migration_mode="auto")
        self.assertEqual(sorted(e["migration"] for e in entries), ["false", "true"])
        self.assertEqual(len({e["artifact"] for e in entries}), 2)

    def test_a_pin_narrows_the_priority_expansion(self) -> None:
        entries = _assign(
            [_row("web-app-old", priority=True, pin_migration=True)],
            migration_mode="auto",
        )
        self.assertEqual([e["migration"] for e in entries], ["true"])

    def test_a_pin_against_the_held_axis_is_refused(self) -> None:
        for mode, pin in (("enabled", False), ("disabled", True)):
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(SystemExit, "contradicts"),
            ):
                _assign([_row("web-app-old", pin_migration=pin)], migration_mode=mode)

    def test_a_pin_matching_the_held_axis_deploys(self) -> None:
        for mode, pin in (("enabled", True), ("disabled", False)):
            with self.subTest(mode=mode):
                (entry,) = _assign(
                    [_row("web-app-old", pin_migration=pin)], migration_mode=mode
                )
                self.assertEqual(entry["migration"], "true" if pin else "false")

    def test_an_off_pin_on_a_role_without_baseline_deploys_when_enabled(self) -> None:
        (entry,) = _assign(
            [_row("web-app-new", pin_migration=False)], migration_mode="enabled"
        )
        self.assertEqual(entry["migration"], "false")

    def test_a_pinned_migration_without_baseline_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            _assign([_row("web-app-new", pin_migration=True)], migration_mode="auto")

    def test_the_title_leads_with_the_glyph_and_the_baseline_tag(self) -> None:
        entry = _assign([_row("web-app-old")], migration_mode="enabled")[0]
        self.assertTrue(entry["label"].startswith(f"{to_emoji('migration')}v9.1.0 "))
        parsed = label.parse_label(entry["label"])
        self.assertEqual(
            (parsed.mode, parsed.migration, parsed.baseline),
            ("compose", True, "v9.1.0"),
        )

    def test_a_fresh_title_reads_back_without_migration(self) -> None:
        entry = _assign([_row("web-app-old")], migration_mode="disabled")[0]
        parsed = label.parse_label(entry["label"])
        self.assertEqual((parsed.migration, parsed.baseline), (False, ""))


class TestSelection(unittest.TestCase):
    def test_the_ascii_form_pins_the_axis(self) -> None:
        self.assertTrue(selection.parse("web-app-old#0@compose^on").migration)
        self.assertFalse(selection.parse("web-app-old^off").migration)
        self.assertIsNone(selection.parse("web-app-old#0").migration)

    def test_an_unknown_state_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-old^maybe")

    def test_a_pasted_migration_title_pins_it_on(self) -> None:
        pin = selection.parse(
            f"{to_emoji('migration')}v9.1.0 {to_emoji('swarm')}web-app-old#1"
        )
        self.assertEqual(
            (pin.app, pin.mode, pin.migration), ("web-app-old", "swarm", True)
        )

    def test_describe_round_trips(self) -> None:
        pin = selection.parse("web-app-old#2@swarm^on")
        self.assertEqual(selection.parse(selection.describe(pin)), pin)

    def test_covers_tells_the_two_deploys_of_a_priority_row_apart(self) -> None:
        pin = selection.parse("web-app-old^on")
        base = {"apps": "web-app-old", "variant": "0", "vpn": "false"}
        self.assertTrue(selection.covers(pin, {**base, "migration": "true"}))
        self.assertFalse(selection.covers(pin, {**base, "migration": "false"}))

    def test_apply_stamps_the_pin_onto_the_row(self) -> None:
        rows = selection.apply(
            [{"name": "web-app-old", "variant": 0}],
            selection.parse_list("web-app-old^on"),
        )
        self.assertEqual(rows[0]["pin_migration"], True)


if __name__ == "__main__":
    unittest.main()
