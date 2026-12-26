# covers: roles/**
from __future__ import annotations

import unittest

from utils.github.variant import axes, baseline, label, migration, selection
from utils.github.variant.vpn import wants_vpn
from utils.symbol_glossary import to_emoji

_BASELINES = {
    "web-app-old": baseline.Baseline(
        "web-app-old",
        "v9.1.0",
        (
            baseline.Selection(
                "db", "postgres", "16", "18", "v9.1.0", baseline.LOWER_MAJOR, "16"
            ),
        ),
    )
}


_SWARM_LESS = {"web-app-legacy": "web-app-old"}

_AMD64_ONLY = {"web-app-x86": "web-app-old"}

_ARM64_LATER = {"web-app-split": "v10.0.0"}

_ONE_VARIANT_BASELINE = {"web-app-grown": "web-app-old"}


def _baselines(
    app: str, mode: str, architecture: str, variant: str
) -> baseline.Baseline:
    if app in _ONE_VARIANT_BASELINE:
        if any(int(index) > 0 for index in variant.split(",") if index):
            return baseline.Baseline(app, "", ())
        return _BASELINES[_ONE_VARIANT_BASELINE[app]]._replace(role=app)
    if app in _SWARM_LESS:
        if mode == "swarm":
            return baseline.Baseline(app, "", ())
        return _BASELINES[_SWARM_LESS[app]]._replace(role=app)
    if app in _AMD64_ONLY:
        if architecture == "arm64":
            return baseline.Baseline(app, "", ())
        return _BASELINES[_AMD64_ONLY[app]]._replace(role=app)
    if app in _ARM64_LATER:
        found = _BASELINES["web-app-old"]._replace(role=app)
        return (
            found._replace(tag=_ARM64_LATER[app]) if architecture == "arm64" else found
        )
    return _BASELINES.get(app, baseline.Baseline(app, "", ()))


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

    def test_latest_migrates_every_row_with_a_baseline(self) -> None:
        for pin in (None, True):
            with self.subTest(pin=pin):
                (entry,) = _assign(
                    [_row("web-app-old", pin_migration=pin)],
                    migration_mode="latest",
                )
                self.assertEqual(entry["migration"], "true")

    def test_disabled_never_asks_for_a_baseline(self) -> None:
        def refuse(app: str, mode: str, architecture: str, variant: str) -> str:
            raise AssertionError(
                f"resolved a {mode}:{architecture}#{variant} baseline for {app}"
            )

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

    def test_a_mode_no_release_can_deploy_stays_fresh(self) -> None:
        for mode, migrated in (("compose", "true"), ("swarm", "false")):
            with self.subTest(mode=mode):
                (entry,) = _assign(
                    [_row("web-app-legacy", (mode,))], migration_mode="enabled"
                )
                self.assertEqual(
                    (entry["migration"], bool(entry["baseline"])),
                    (migrated, migrated == "true"),
                )

    def test_a_priority_row_migrates_only_where_a_baseline_deploys(self) -> None:
        entries = _assign(
            [_row("web-app-legacy", ("compose", "swarm"), priority=True)],
            migration_mode="auto",
        )
        self.assertEqual(
            {e["mode"] for e in entries if e["migration"] == "true"}, {"compose"}
        )

    def test_a_pinned_migration_rotates_only_over_modes_with_a_baseline(self) -> None:
        for position in range(4):
            with self.subTest(position=position):
                rows = [
                    _row("web-app-new", variant=index) for index in range(position)
                ] + [_row("web-app-legacy", ("compose", "swarm"), pin_migration=True)]
                entry = _assign(rows, migration_mode="auto")[-1]
                self.assertEqual(
                    (entry["mode"], entry["migration"]), ("compose", "true")
                )

    def test_a_pinned_migration_in_a_mode_without_baseline_is_refused(self) -> None:
        with self.assertRaisesRegex(SystemExit, "swarm"):
            _assign(
                [
                    _row(
                        "web-app-legacy",
                        ("compose", "swarm"),
                        pin_mode="swarm",
                        pin_migration=True,
                    )
                ],
                migration_mode="auto",
            )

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
        for mode, pin in (("enabled", False), ("latest", False), ("disabled", True)):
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

    def test_an_upgrade_title_carries_the_upgrade_glyph_and_no_tag(self) -> None:
        entry = _assign([_row("web-app-old")], migration_mode="enabled")[0]
        self.assertIn(migration.migration_glyph(True), entry["label"])
        self.assertNotIn(migration.migration_glyph(False), entry["label"])
        self.assertNotIn(entry["baseline"], entry["label"])
        parsed = label.parse_label(entry["label"])
        self.assertEqual((parsed.mode, parsed.migration), ("compose", True))

    def test_every_fresh_title_carries_the_fresh_glyph(self) -> None:
        for mode in migration.MIGRATION_MODES:
            with self.subTest(mode=mode):
                entries = _assign(
                    [_row("web-app-new"), _row("web-app-old", variant=4)],
                    migration_mode=mode,
                )
                fresh = [e for e in entries if e["migration"] == "false"]
                self.assertTrue(fresh)
                for entry in fresh:
                    self.assertIn(migration.migration_glyph(False), entry["label"])
                    self.assertIs(label.parse_label(entry["label"]).migration, False)

    def test_a_migrating_row_lands_only_on_an_architecture_with_a_baseline(
        self,
    ) -> None:
        rows = [_row("web-app-x86", variant=position) for position in range(8)]
        upgraded = _assign(rows, migration_mode="enabled")
        fresh = _assign(rows, migration_mode="disabled")
        self.assertEqual(
            {(e["architecture"], e["baseline"]) for e in upgraded},
            {("amd64", "v9.1.0")},
        )
        self.assertIn("arm64", {e["architecture"] for e in fresh})

    def test_each_architecture_upgrades_from_its_own_baseline(self) -> None:
        rows = [_row("web-app-split", variant=position) for position in range(8)]
        entries = _assign(rows, migration_mode="enabled")
        self.assertEqual(
            {(e["architecture"], e["baseline"]) for e in entries},
            {("amd64", "v9.1.0"), ("arm64", "v10.0.0")},
        )

    def test_a_pinned_architecture_without_a_baseline_installs_fresh(self) -> None:
        (entry,) = _assign(
            [_row("web-app-x86", pin_architecture="arm64")], migration_mode="auto"
        )
        self.assertEqual(
            (entry["architecture"], entry["migration"]), ("arm64", "false")
        )

    def test_a_pinned_migration_on_an_architecture_without_baseline_is_refused(
        self,
    ) -> None:
        with self.assertRaisesRegex(SystemExit, "arm64"):
            _assign(
                [_row("web-app-x86", pin_architecture="arm64", pin_migration=True)],
                migration_mode="auto",
            )

    def test_a_variant_the_baseline_lacks_stays_fresh(self) -> None:
        entries = _assign(
            [_row("web-app-grown", variant=index) for index in range(3)],
            migration_mode="enabled",
        )
        self.assertEqual(
            [(e["variant"], e["migration"]) for e in entries],
            [("0", "true"), ("1", "false"), ("2", "false")],
        )

    def test_an_upgrade_row_carries_the_dependency_versions(self) -> None:
        entry = _assign([_row("web-app-old")], migration_mode="enabled")[0]
        self.assertEqual(
            baseline.parse_versions(entry["dependencies"]), [("postgres", "16", "18")]
        )
        fresh = _assign([_row("web-app-old")], migration_mode="disabled")[0]
        self.assertEqual(fresh["dependencies"], "")


class TestSelection(unittest.TestCase):
    def test_the_ascii_form_pins_the_axis(self) -> None:
        self.assertTrue(selection.parse("web-app-old#0@compose^on").migration)
        self.assertFalse(selection.parse("web-app-old^off").migration)
        self.assertIsNone(selection.parse("web-app-old#0").migration)

    def test_an_unknown_state_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse("web-app-old^maybe")

    def test_a_pasted_title_pins_the_state_its_glyph_shows(self) -> None:
        for migrated in (True, False):
            with self.subTest(migrated=migrated):
                pin = selection.parse(
                    f"{to_emoji('swarm')}{migration.migration_glyph(migrated)}"
                    "web-app-old#1"
                )
                self.assertEqual(
                    (pin.app, pin.mode, pin.migration),
                    ("web-app-old", "swarm", migrated),
                )

    def test_a_pasted_glyph_against_the_ascii_state_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            selection.parse(f"{migration.migration_glyph(False)}web-app-old^on")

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
