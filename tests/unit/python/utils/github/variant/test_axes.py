# covers: meta/categories.yml meta/distros.yml meta/packages.yml roles/**
from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import ClassVar

from utils.github.variant import axes, network, pins, pools
from utils.github.variant import topology as topology_axis
from utils.packages.schema import PackagesShapeError
from utils.roles.display import display_names
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
)
from utils.symbol_glossary import keycap, to_emoji

_REACTIVE = "{{ 'svc-net-tor' in group_names }}"

_VARIANTS = {
    "web-app-a": [
        {"services": {"tor": {"enabled": True}}},
        {"services": {"tor": {"enabled": False}}},
    ],
    "web-app-b": [{"services": {"tor": {"enabled": _REACTIVE}}}],
    "web-app-c": [{"services": {}}],
    "web-app-single": [
        {
            "services": {"tor": {"enabled": _REACTIVE}},
            "networks": {"reachability": {"single_mode": True}},
        }
    ],
    "web-app-clear": [
        {
            "services": {"tor": {"enabled": _REACTIVE}},
            "networks": {"reachability": {"modes": ["clearnet"]}},
        }
    ],
    "web-app-dark": [
        {
            "services": {"tor": {"enabled": _REACTIVE}},
            "networks": {"reachability": {"modes": ["tor"]}},
        }
    ],
}

_ALL = ("clearnet", "tor", "multi")

_PARTNER_META = {
    ("web-svc-relay", ROLE_FILE_META_DOMAINS): {"canonical": ["relay.example"]},
    ("web-svc-relay", ROLE_FILE_META_SERVICES): {"tor": {"enabled": False}},
    ("svc-engine", ROLE_FILE_META_SERVICES): {"tor": {"enabled": False}},
    ("web-svc-dark", ROLE_FILE_META_DOMAINS): {"canonical": ["dark.example"]},
    ("web-svc-dark", ROLE_FILE_META_SERVICES): {"tor": {"enabled": _REACTIVE}},
    ("web-svc-dark", ROLE_FILE_META_NETWORKS): {"reachability": {"modes": ["tor"]}},
}


def _partner_meta(app: str, filename: str) -> dict:
    return _PARTNER_META.get((app, filename), {})


def _row(name: str, variant: int, modes: tuple[str, ...], **extra) -> dict:
    return {"name": name, "variant": variant, "modes": modes, **extra}


def _assign(rows, **kwargs) -> list[dict[str, str]]:
    """:func:`axes.assign` on the full declared pools, which is what an
    unnarrowed run hands it."""
    kwargs.setdefault("distros", axes.DISTROS)
    kwargs.setdefault("filesystems", axes.FILESYSTEMS)
    kwargs.setdefault("architectures", axes.ARCHITECTURES)
    return axes.assign(rows, **kwargs)


class TestResolveNetworkInput(unittest.TestCase):
    def test_known_inputs_pass_through(self) -> None:
        for value in network.NETWORK_INPUTS:
            self.assertEqual(network.resolve_network_input(value), value)

    def test_unknown_and_empty_fall_back_to_auto(self) -> None:
        self.assertEqual(network.resolve_network_input("nonsense"), "auto")
        self.assertEqual(network.resolve_network_input(""), "auto")

    def test_the_retired_tor_axis_values_are_not_network_modes(self) -> None:
        for value in ("enforced", "exclusive", "disabled"):
            self.assertEqual(network.resolve_network_input(value), "auto")


class TestResolveSweep(unittest.TestCase):
    def test_a_number_is_read(self) -> None:
        self.assertEqual(axes.resolve_sweep("7"), 7)

    def test_garbage_reads_as_zero(self) -> None:
        self.assertEqual(axes.resolve_sweep("x"), 0)
        self.assertEqual(axes.resolve_sweep(""), 0)


class TestRowStates(unittest.TestCase):
    def test_a_capable_row_takes_every_network_mode(self) -> None:
        self.assertEqual(network.row_states("web-app-b", 0, _VARIANTS), _ALL)
        self.assertEqual(network.row_states("web-app-a", 0, _VARIANTS), _ALL)

    def test_a_role_without_a_bond_takes_multi_when_its_deploy_pulls_tor(self) -> None:
        self.assertEqual(
            network.row_states("web-app-c", 0, _VARIANTS, pulls_tor=True),
            ("clearnet", "multi"),
        )

    def test_a_gate_pinned_false_ignores_a_pulled_in_provider(self) -> None:
        self.assertEqual(
            network.row_states("web-app-a", 1, _VARIANTS, pulls_tor=True),
            ("clearnet",),
        )

    def test_the_services_closure_decides_whether_tor_is_pulled_in(self) -> None:
        provider = network.tor_provider()
        self.assertTrue(network.row_pulls_tor({"services": ["svc-db-x", provider]}))
        self.assertFalse(network.row_pulls_tor({"services": ["svc-db-x"]}))
        self.assertFalse(network.row_pulls_tor({}))

    def test_an_incapable_row_only_takes_clearnet(self) -> None:
        self.assertEqual(network.row_states("web-app-a", 1, _VARIANTS), ("clearnet",))
        self.assertEqual(network.row_states("web-app-c", 0, _VARIANTS), ("clearnet",))

    def test_a_single_mode_role_never_takes_multi(self) -> None:
        self.assertEqual(
            network.row_states("web-app-single", 0, _VARIANTS), ("clearnet", "tor")
        )

    def test_restricted_modes_narrow_the_node_modes(self) -> None:
        self.assertEqual(
            network.row_states("web-app-clear", 0, _VARIANTS), ("clearnet",)
        )
        self.assertEqual(network.row_states("web-app-dark", 0, _VARIANTS), ("tor",))

    def test_the_provider_never_takes_clearnet(self) -> None:
        provider = network.tor_provider()
        self.assertIsNotNone(provider)
        self.assertEqual(network.row_states(provider), ("tor", "multi"))


class TestPickMode(unittest.TestCase):
    def test_a_single_offer_is_always_taken(self) -> None:
        for position in range(4):
            self.assertEqual(axes.pick_mode(("host",), position, 0), "host")

    def test_two_offers_alternate_by_position(self) -> None:
        offered = ("compose", "swarm")
        picks = [axes.pick_mode(offered, position, 0) for position in range(4)]
        self.assertEqual(picks, ["compose", "swarm", "compose", "swarm"])

    def test_the_sweep_flips_which_offer_leads(self) -> None:
        offered = ("compose", "swarm")
        self.assertEqual(axes.pick_mode(offered, 0, 0), "compose")
        self.assertEqual(axes.pick_mode(offered, 0, 1), "swarm")

    def test_an_empty_offer_is_a_bug_not_a_fallback(self) -> None:
        with self.assertRaises(ValueError):
            axes.pick_mode((), 0, 0)


class TestAxesDecouple(unittest.TestCase):
    def test_a_row_walks_all_six_combinations_in_six_sweeps(self) -> None:
        row = _row("web-app-b", 0, ("compose", "swarm"))
        seen = {
            (entry["mode"], entry["network"])
            for sweep in range(6)
            for entry in _assign(
                [row], sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
            )
        }
        self.assertEqual(len(seen), 6)

    def test_a_two_state_row_walks_all_four_combinations_in_four_sweeps(self) -> None:
        row = _row("web-app-single", 0, ("compose", "swarm"))
        seen = {
            (entry["mode"], entry["network"])
            for sweep in range(4)
            for entry in _assign(
                [row], sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
            )
        }
        self.assertEqual(len(seen), 4)


class TestGlyphBinding(unittest.TestCase):
    def test_the_multi_mode_wears_the_rainbow(self) -> None:
        self.assertEqual("🌈", to_emoji("multi"))


class TestArtifactSlug(unittest.TestCase):
    def test_the_entry_carries_the_slug_the_reporter_looks_for(self) -> None:
        from cli.meta.ci.report_failures import Failure, artifact_name

        rows = [_row("web-app-b", 0, ("compose", "swarm"), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        for entry in entries:
            with self.subTest(entry["label"]):
                self.assertEqual(
                    f"rescue-diagnostics-{entry['artifact']}",
                    artifact_name(
                        entry["apps"],
                        Failure(
                            entry["mode"],
                            entry["variant"],
                            entry["network"],
                            entry["distro"],
                            entry["filesystem"],
                            entry["architecture"],
                            entry["vpn"] == "true",
                        ),
                    ),
                )

    def test_the_network_mode_keeps_runs_of_one_variant_apart(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(len(entries), 3)
        self.assertEqual(len({e["artifact"] for e in entries}), len(entries))

    def test_a_variantless_row_gets_no_dangling_separator(self) -> None:
        self.assertEqual(
            axes.artifact_slug("host", "sys-front-proxy", "", "clearnet"),
            "host-sys-front-proxy",
        )

    def test_only_a_network_beyond_clearnet_adds_a_shard(self) -> None:
        self.assertEqual(
            axes.artifact_slug("compose", "web-app-b", "0", "multi"),
            "compose-web-app-b-0-multi",
        )
        self.assertEqual(
            axes.artifact_slug("compose", "web-app-b", "0", "tor"),
            "compose-web-app-b-0-tor",
        )


class TestNetworkStates(unittest.TestCase):
    def test_a_capable_row_covers_every_mode_under_auto(self) -> None:
        self.assertEqual(
            network.network_states("compose", states=_ALL, network_input="auto"),
            list(_ALL),
        )

    def test_an_incapable_row_only_runs_clearnet(self) -> None:
        self.assertEqual(
            network.network_states(
                "compose", states=("clearnet",), network_input="auto"
            ),
            ["clearnet"],
        )

    def test_host_carries_no_network_axis(self) -> None:
        self.assertEqual(
            network.network_states("host", states=_ALL, network_input="auto"),
            ["clearnet"],
        )

    def test_a_named_input_narrows_to_that_mode(self) -> None:
        for value in _ALL:
            with self.subTest(value):
                self.assertEqual(
                    network.network_states("compose", states=_ALL, network_input=value),
                    [value],
                )

    def test_a_named_input_the_row_cannot_take_drops_it(self) -> None:
        self.assertEqual(
            network.network_states(
                "compose", states=("clearnet",), network_input="multi"
            ),
            [],
        )

    def test_only_clearnet_disables_the_tor_provider(self) -> None:
        self.assertEqual(network.disabled_services("clearnet"), "tor")
        self.assertEqual(network.disabled_services("tor"), "")
        self.assertEqual(network.disabled_services("multi"), "")

    @mock.patch.object(network, "_meta", side_effect=_partner_meta)
    def test_a_partner_the_node_serves_no_network_of_is_disabled(self, _meta) -> None:
        deployed = ["web-svc-relay", "web-svc-dark", "svc-engine"]
        self.assertEqual(network.disabled_services("tor", deployed), "web-svc-relay")
        self.assertEqual(
            network.disabled_services("clearnet", deployed), "tor web-svc-dark"
        )
        self.assertEqual(network.disabled_services("multi", deployed), "")

        (entry,) = _assign(
            [_row("web-app-a", 0, ("compose",), pin_network="tor", services=deployed)],
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
        )
        self.assertEqual(entry["disable"], "web-svc-relay")

    def test_a_swarm_row_disables_the_compose_only_partners_it_deploys(self) -> None:
        deployed = ["svc-ai-litellm", "svc-ai-freellmapi", "svc-db-postgres"]
        self.assertEqual(
            network.disabled_services("multi", deployed, mode="swarm"),
            "svc-ai-freellmapi",
        )
        self.assertEqual(
            network.disabled_services("clearnet", deployed, mode="swarm"),
            "tor svc-ai-freellmapi",
        )
        for mode in ("compose", "host", None):
            with self.subTest(mode=mode):
                self.assertEqual(
                    network.disabled_services("multi", deployed, mode=mode), ""
                )

    def test_a_kubernetes_row_disables_the_partners_that_do_not_declare_it(
        self,
    ) -> None:
        offers = {
            "svc-ai-litellm": {"compose": True, "swarm": True, "kubernetes": True},
            "svc-db-postgres": {"compose": True, "swarm": True, "kubernetes": False},
        }
        with mock.patch.object(
            network,
            "role_deploy_modes",
            side_effect=lambda _role_dir, role_name: offers[role_name],
        ):
            self.assertEqual(
                network.disabled_services("clearnet", offers, mode="kubernetes"),
                "tor svc-db-postgres",
            )

    def test_host_only_roles_without_a_stack_stay_in_a_cluster_row(self) -> None:
        for mode in ("swarm", "kubernetes"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    network.disabled_services(
                        "multi", ["svc-net-wireguard", "svc-opt-swapfile"], mode=mode
                    ),
                    "",
                )

    def test_a_host_role_that_switches_kubernetes_off_leaves_that_row_only(
        self,
    ) -> None:
        offers = {
            "svc-bkp-cron": {"host": True, "swarm": False, "kubernetes": False},
            "svc-opt-tuning": {"host": True, "swarm": False},
        }
        with mock.patch.object(
            network,
            "role_deploy_modes",
            side_effect=lambda _role_dir, role_name: offers[role_name],
        ):
            for mode, expected in {"kubernetes": "svc-bkp-cron", "swarm": ""}.items():
                with self.subTest(mode=mode):
                    self.assertEqual(
                        network.disabled_services("multi", offers, mode=mode), expected
                    )

    def test_the_swarm_entry_carries_the_compose_only_token(self) -> None:
        deployed = ["svc-ai-litellm", "svc-ai-freellmapi"]
        entries = _assign(
            [
                _row(
                    "web-app-c",
                    0,
                    ("compose", "swarm"),
                    pin_network="clearnet",
                    priority=True,
                    services=deployed,
                )
            ],
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
        )
        self.assertEqual(
            {e["mode"]: e["disable"] for e in entries},
            {"compose": "tor", "swarm": "tor svc-ai-freellmapi"},
        )


class TestCombinations(unittest.TestCase):
    def test_two_modes_on_the_network_axis_yield_six_runs(self) -> None:
        self.assertEqual(
            network.combinations(
                ("compose", "swarm"), states=_ALL, network_input="auto"
            ),
            [
                ("compose", "clearnet"),
                ("compose", "tor"),
                ("compose", "multi"),
                ("swarm", "clearnet"),
                ("swarm", "tor"),
                ("swarm", "multi"),
            ],
        )

    def test_a_stackless_role_yields_compose_triple_plus_one_host(self) -> None:
        self.assertEqual(
            network.combinations(
                ("compose", "host"), states=_ALL, network_input="auto"
            ),
            [
                ("compose", "clearnet"),
                ("compose", "tor"),
                ("compose", "multi"),
                ("host", "clearnet"),
            ],
        )

    def test_an_incapable_variant_keeps_one_run_per_mode(self) -> None:
        self.assertEqual(
            network.combinations(
                ("compose", "swarm"), states=("clearnet",), network_input="auto"
            ),
            [("compose", "clearnet"), ("swarm", "clearnet")],
        )


class TestPriorityCoverage(unittest.TestCase):
    def test_a_priority_row_runs_every_combination_in_one_sweep(self) -> None:
        rows = [_row("web-app-b", 0, ("compose", "swarm"), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            {(e["mode"], e["network"]) for e in entries},
            {(mode, state) for mode in ("compose", "swarm") for state in _ALL},
        )

    def test_a_regular_row_still_takes_exactly_one_combination(self) -> None:
        rows = [_row("web-app-b", 0, ("compose", "swarm"))]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(len(entries), 1)

    def test_priority_coverage_does_not_move_with_the_sweep(self) -> None:
        rows = [_row("web-app-b", 0, ("compose", "swarm"), priority=True)]
        shapes = {
            frozenset(
                (e["mode"], e["network"])
                for e in _assign(
                    rows, sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
                )
            )
            for sweep in range(4)
        }
        self.assertEqual(len(shapes), 1)

    def test_every_priority_job_gets_a_distinct_label(self) -> None:
        rows = [_row("web-app-b", 0, ("compose", "swarm"), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(len({e["label"] for e in entries}), len(entries))

    def test_an_incapable_priority_variant_skips_its_tor_runs(self) -> None:
        rows = [_row("web-app-a", 1, ("compose", "swarm"), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual({e["network"] for e in entries}, {"clearnet"})

    def test_a_single_mode_priority_row_never_runs_multi(self) -> None:
        rows = [_row("web-app-single", 0, ("compose",), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual([e["network"] for e in entries], ["clearnet", "tor"])


class TestAssign(unittest.TestCase):
    def test_every_row_becomes_one_entry(self) -> None:
        rows = [
            _row("web-app-a", 0, ("compose", "swarm")),
            _row("web-app-a", 1, ("compose", "swarm")),
        ]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual([e["variant"] for e in entries], ["0", "1"])

    def test_the_label_opens_with_the_mode_glyph(self) -> None:
        rows = [_row("web-app-a", 0, ("compose",))]
        entry = _assign(
            rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
        )[0]
        self.assertTrue(entry["label"].startswith(to_emoji("compose")))

    def test_a_host_row_carries_no_network_glyph(self) -> None:
        rows = [_row("web-app-b", 0, ("host",))]
        entry = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )[0]
        self.assertEqual(entry["network"], "clearnet")
        for state in _ALL:
            self.assertNotIn(to_emoji(state), entry["label"])

    def test_a_priority_row_leaves_the_star_to_its_batch(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), priority=True)]
        entry = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )[0]
        self.assertNotIn(to_emoji("priority"), entry["label"])
        self.assertEqual(entry["priority"], "true")

    def test_a_named_input_keeps_only_the_rows_that_can_take_it(self) -> None:
        rows = [
            _row("web-app-a", 0, ("compose",)),
            _row("web-app-a", 1, ("compose",)),
        ]
        entries = _assign(
            rows, sweep=0, network_input="tor", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            [(e["variant"], e["network"]) for e in entries], [("0", "tor")]
        )

    def test_a_named_input_never_rotates_a_row_onto_a_mode_that_cannot_take_it(
        self,
    ) -> None:
        row = _row("web-app-b", 0, ("compose", "host"))
        for sweep in range(4):
            with self.subTest(sweep=sweep):
                entries = _assign(
                    [row], sweep=sweep, network_input="tor", variants_per_app=_VARIANTS
                )
                self.assertEqual(
                    [(e["mode"], e["network"]) for e in entries], [("compose", "tor")]
                )

    def test_a_row_no_mode_can_serve_under_the_input_is_dropped(self) -> None:
        rows = [_row("web-app-a", 1, ("compose", "host"))]
        self.assertEqual(
            _assign(rows, sweep=0, network_input="multi", variants_per_app=_VARIANTS),
            [],
        )

    def test_a_row_without_a_bond_rides_the_multi_node_its_deploy_pulls_tor_into(
        self,
    ) -> None:
        provider = network.tor_provider()
        pulling = [_row("web-app-c", 0, ("compose",), services=[provider])]
        entries = _assign(
            pulling, sweep=0, network_input="multi", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            [(e["network"], e["disable"]) for e in entries], [("multi", "")]
        )
        plain = [_row("web-app-c", 0, ("compose",))]
        self.assertEqual(
            _assign(plain, sweep=0, network_input="multi", variants_per_app=_VARIANTS),
            [],
        )

    def test_the_clearnet_input_serves_every_row_without_tor(self) -> None:
        rows = [_row("web-app-a", 0, ("compose",)), _row("web-app-a", 1, ("compose",))]
        entries = _assign(
            rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
        )
        self.assertEqual([e["network"] for e in entries], ["clearnet", "clearnet"])
        self.assertEqual([e["disable"] for e in entries], ["tor", "tor"])

    def test_a_row_without_tor_disables_the_provider(self) -> None:
        rows = [_row("web-app-a", 1, ("compose",))]
        entry = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )[0]
        self.assertEqual(entry["disable"], "tor")

    def test_tor_and_multi_rows_keep_the_provider(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            {e["network"]: e["disable"] for e in entries},
            {"clearnet": "tor", "tor": "", "multi": ""},
        )

    def test_a_host_row_carries_the_local_glyph_where_network_rows_carry_theirs(
        self,
    ) -> None:
        entries = _assign(
            [
                _row("web-app-a", 0, ("host",)),
                _row("web-app-a", 0, ("compose",), pin_network="tor"),
            ],
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
        )
        host, compose = entries
        self.assertTrue(host["label"].startswith(to_emoji("host") + axes.LOCAL_GLYPH))
        self.assertTrue(
            compose["label"].startswith(to_emoji("compose") + to_emoji("tor"))
        )
        self.assertEqual(axes.parse_label(host["label"]).mode, "host")

    def test_every_mode_carries_the_same_axis_slots_and_a_host_rides_direct(
        self,
    ) -> None:
        entries = _assign(
            [
                _row("web-app-a", 0, ("host",)),
                _row("web-app-a", 0, ("compose",), pin_network="tor"),
                _row("web-app-a", 0, ("swarm",)),
                _row("web-app-a", 0, ("kubernetes",)),
            ],
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
        )
        prefixes = {
            entry["mode"]: entry["label"].split(display_names().encode("web-app-a"))[0]
            for entry in entries
        }
        self.assertEqual(set(axes.MODES), set(prefixes))
        self.assertEqual(
            1, len({len(prefix.replace("️", "")) for prefix in prefixes.values()})
        )
        for mode in ("host", "kubernetes"):
            with self.subTest(mode=mode):
                self.assertIn(axes.LOCAL_GLYPH, prefixes[mode])
                self.assertIn(to_emoji("direct"), prefixes[mode])

    def test_the_provider_row_never_takes_the_clearnet_state(self) -> None:
        provider = network.tor_provider()
        self.assertIsNotNone(provider)
        for sweep in range(4):
            for value in network.NETWORK_INPUTS:
                with self.subTest(sweep=sweep, network_input=value):
                    entries = _assign(
                        [_row(provider, 0, ("compose", "swarm"), priority=True)],
                        sweep=sweep,
                        network_input=value,
                    )
                    self.assertEqual(
                        [e["disable"] for e in entries], [""] * len(entries)
                    )
                    self.assertNotIn("clearnet", [e["network"] for e in entries])


class TestMeshRotation(unittest.TestCase):
    _ROWS = tuple(_row("web-app-b", 0, ("compose", "swarm")) for _ in range(8))

    def _entries(self, sweep: int) -> list[dict[str, str]]:
        return _assign(
            self._ROWS, sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
        )

    def test_every_sweep_lands_swarm_rows_on_both_arms(self) -> None:
        for sweep in range(8):
            with self.subTest(sweep=sweep):
                arms = {e["vpn"] for e in self._entries(sweep) if e["mode"] == "swarm"}
                self.assertEqual(arms, {"true", "false"})

    def test_a_compose_row_never_carries_the_mesh(self) -> None:
        for sweep in range(8):
            with self.subTest(sweep=sweep):
                arms = {
                    e["vpn"] for e in self._entries(sweep) if e["mode"] == "compose"
                }
                self.assertEqual(arms, {"false"})


class TestPinnedAxes(unittest.TestCase):
    def _entries(self, row: dict) -> list[dict[str, str]]:
        return _assign([row], sweep=0, network_input="auto", variants_per_app=_VARIANTS)

    def test_a_pinned_mode_replaces_the_rotation(self) -> None:
        row = _row("web-app-b", 0, ("compose", "swarm"), pin_mode="swarm")
        self.assertEqual([e["mode"] for e in self._entries(row)], ["swarm"])

    def test_a_pinned_network_mode_replaces_the_rotation(self) -> None:
        row = _row("web-app-b", 0, ("compose",), pin_network="multi")
        self.assertEqual([e["network"] for e in self._entries(row)], ["multi"])

    def test_an_open_axis_still_rotates(self) -> None:
        row = _row("web-app-b", 0, ("compose", "swarm"), pin_network="clearnet")
        picks = {
            _assign(
                [row], sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
            )[0]["mode"]
            for sweep in range(2)
        }
        self.assertEqual(picks, {"compose", "swarm"})

    def test_pinning_tor_keeps_the_rotation_off_host(self) -> None:
        row = _row("web-app-b", 0, ("compose", "host"), pin_network="tor")
        for sweep in range(4):
            with self.subTest(sweep=sweep):
                entries = _assign(
                    [row], sweep=sweep, network_input="auto", variants_per_app=_VARIANTS
                )
                self.assertEqual([e["mode"] for e in entries], ["compose"])

    def test_a_pin_narrows_the_priority_cross_product(self) -> None:
        row = _row(
            "web-app-b", 0, ("compose", "swarm"), priority=True, pin_mode="compose"
        )
        entries = self._entries(row)
        self.assertEqual(
            {(e["mode"], e["network"]) for e in entries},
            {("compose", state) for state in _ALL},
        )

    def test_a_fully_pinned_priority_row_runs_exactly_once(self) -> None:
        row = _row(
            "web-app-b",
            0,
            ("compose", "swarm"),
            priority=True,
            pin_mode="swarm",
            pin_network="clearnet",
            pin_vpn=False,
        )
        self.assertEqual(len(self._entries(row)), 1)

    def test_a_held_mesh_axis_overrides_a_priority_rows_pin(self) -> None:
        row = _row(
            "web-app-b", 0, ("swarm",), priority=True, pin_mode="swarm", pin_vpn=False
        )
        entries = _assign(
            [row],
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
            vpn_mode="enforced",
        )
        self.assertNotEqual(entries, [])
        self.assertEqual({e["vpn"] for e in entries}, {"true"})

    def test_a_priority_rows_pin_still_narrows_a_rotating_axis(self) -> None:
        row = _row(
            "web-app-b", 0, ("swarm",), priority=True, pin_mode="swarm", pin_vpn=False
        )
        self.assertEqual({e["vpn"] for e in self._entries(row)}, {"false"})

    def test_an_unoffered_mode_aborts_the_matrix(self) -> None:
        row = _row("web-app-b", 0, ("compose",), pin_mode="swarm")
        with self.assertRaises(SystemExit):
            self._entries(row)

    def test_an_impossible_network_mode_aborts_the_matrix(self) -> None:
        row = _row("web-app-a", 1, ("compose",), pin_network="tor")
        with self.assertRaises(SystemExit):
            self._entries(row)

    def test_multi_on_a_single_mode_role_aborts_the_matrix(self) -> None:
        row = _row("web-app-single", 0, ("compose",), pin_network="multi")
        with self.assertRaises(SystemExit):
            self._entries(row)

    def test_a_pin_fighting_the_runs_network_axis_aborts(self) -> None:
        row = _row("web-app-b", 0, ("compose",), pin_network="tor")
        with self.assertRaises(SystemExit):
            _assign(
                [row], sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
            )

    def test_a_mesh_pin_on_a_mode_that_cannot_mesh_aborts(self) -> None:
        """Only swarm meshes, so ``@compose…&vpn`` asks for a combination that
        cannot exist. Intersecting it away instead left no state, dropped the
        row, and reported a green run for a row that never deployed."""
        row = _row("web-app-b", 0, ("compose",), pin_vpn=True, priority=True)
        with self.assertRaises(SystemExit):
            self._entries(row)

    def test_an_unpinned_mode_is_refused_only_when_no_mode_can_mesh(self) -> None:
        meshable = _row("web-app-b", 0, ("compose", "swarm"), pin_vpn=True)
        self.assertNotEqual(self._entries(meshable), [])
        hostbound = _row("web-app-b", 0, ("compose", "host"), pin_vpn=True)
        with self.assertRaises(SystemExit):
            self._entries(hostbound)


class TestResolvePool(unittest.TestCase):
    def test_an_empty_input_opens_the_whole_declared_set(self) -> None:
        self.assertEqual(
            pools.resolve_pool("", axes.DISTROS, "distro"), tuple(axes.DISTROS)
        )
        self.assertEqual(
            pools.resolve_pool(None, axes.FILESYSTEMS, "filesystem"), axes.FILESYSTEMS
        )

    def test_a_named_subset_keeps_the_declaration_order(self) -> None:
        self.assertEqual(
            pools.resolve_pool("ext4 zfs", axes.FILESYSTEMS, "filesystem"),
            ("zfs", "ext4"),
        )

    def test_a_typo_aborts_instead_of_narrowing_to_nothing(self) -> None:
        with self.assertRaises(SystemExit):
            pools.resolve_pool("debain", axes.DISTROS, "distro")


class TestDistroAndFilesystemAxes(unittest.TestCase):
    def _rows(self, count: int) -> list[dict]:
        return [_row("web-app-b", 0, ("compose",)) for _ in range(count)]

    def test_consecutive_rows_spread_over_the_pool(self) -> None:
        entries = _assign(
            self._rows(len(axes.DISTROS)),
            sweep=0,
            network_input="auto",
            variants_per_app=_VARIANTS,
        )
        self.assertEqual([e["distro"] for e in entries], list(axes.DISTROS))

    def test_the_sweep_moves_every_row_on_to_the_next_distro(self) -> None:
        picks = [
            _assign(
                self._rows(1),
                sweep=sweep,
                network_input="auto",
                variants_per_app=_VARIANTS,
            )[0]["distro"]
            for sweep in range(len(axes.DISTROS))
        ]
        self.assertEqual(set(picks), set(axes.DISTROS))

    def test_a_narrowed_pool_is_the_only_thing_drawn_from(self) -> None:
        entries = _assign(
            self._rows(4),
            sweep=0,
            network_input="auto",
            distros=("debian",),
            filesystems=("btrfs",),
            variants_per_app=_VARIANTS,
        )
        self.assertEqual({e["distro"] for e in entries}, {"debian"})
        self.assertEqual({e["filesystem"] for e in entries}, {"btrfs"})

    def test_a_priority_row_spreads_its_combinations_over_the_pool(self) -> None:
        rows = [_row("web-app-b", 0, ("compose", "swarm"), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            len({e["distro"] for e in entries}),
            min(len(entries), len(axes.DISTROS)),
            "a priority row must walk the pool, not repeat one distribution; "
            "once it has more combinations than the pool has members, the "
            "rotation wraps and every distribution is proven at least once",
        )

    def test_a_pinned_distro_replaces_the_rotation(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), pin_distro="fedora")]
        entries = _assign(
            rows, sweep=3, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(entries[0]["distro"], "fedora")

    def test_a_pinned_filesystem_replaces_the_rotation(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), pin_filesystem="ext4")]
        entries = _assign(
            rows, sweep=1, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(entries[0]["filesystem"], "ext4")

    def test_collapsing_two_tokens_keeps_the_stronger_filesystem_claim(self) -> None:
        """The token that named the kind may be the one collapsing into a token
        that did not; losing its demand would let the deploy fall back to a
        filesystem the operator named against."""
        rows = [
            _row("web-app-b", 0, ("compose",), pin_distro="debian"),
            _row("web-app-b", 0, ("compose",), pin_filesystem="zfs"),
        ]
        entries = _assign(
            rows,
            sweep=0,
            network_input="clearnet",
            distros=("debian",),
            filesystems=("zfs",),
            architectures=("amd64",),
            variants_per_app=_VARIANTS,
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["enforce_filesystem"], "true")

    def test_a_pin_outside_the_runs_pool_aborts_the_matrix(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), pin_distro="arch")]
        with self.assertRaises(SystemExit):
            _assign(
                rows,
                sweep=0,
                network_input="auto",
                distros=("debian",),
                variants_per_app=_VARIANTS,
            )

    def test_the_glyphs_follow_the_network_slot_in_the_label(self) -> None:
        entry = _assign(
            [_row("web-app-b", 0, ("compose",))],
            sweep=0,
            network_input="clearnet",
            distros=("debian",),
            filesystems=("zfs",),
            variants_per_app=_VARIANTS,
        )[0]
        self.assertTrue(
            entry["label"].startswith(
                to_emoji("compose")
                + to_emoji("clearnet")
                + to_emoji("direct")
                + to_emoji("debian")
                + to_emoji("zfs")
            )
        )


class TestEngineAxis(unittest.TestCase):
    def _entries(self, count: int, sweep: int, **kwargs) -> list[dict[str, str]]:
        names = [f"web-app-engine{index}" for index in range(count)]
        return _assign(
            [_row(name, 0, ("compose",)) for name in names],
            sweep=sweep,
            network_input="auto",
            variants_per_app={name: [{"services": {}}] for name in names},
            **kwargs,
        )

    def test_every_row_draws_a_scanner(self) -> None:
        entries = self._entries(40, 0)
        self.assertEqual({e["engine"] for e in entries}, set(pools.ENGINES))

    def test_the_sweep_moves_a_row_on_to_the_next_engine(self) -> None:
        picks = {
            self._entries(1, sweep)[0]["engine"] for sweep in range(len(pools.ENGINES))
        }
        self.assertEqual(picks, set(pools.ENGINES))

    def test_the_engine_never_moves_in_lockstep_with_the_distro(self) -> None:
        entries = self._entries(60, 0, distros=("arch", "debian", "ubuntu"))
        self.assertEqual(len({(e["distro"], e["engine"]) for e in entries}), 9)

    def test_the_label_carries_the_engine_glyph(self) -> None:
        entry = self._entries(1, 0)[0]
        self.assertIn(to_emoji(entry["engine"]), entry["label"])

    def test_the_engine_is_read_back_from_the_label(self) -> None:
        entry = self._entries(1, 0)[0]
        self.assertEqual(axes.parse_label(entry["label"]).engine, entry["engine"])


class TestSortKey(unittest.TestCase):
    def _entries(self) -> list[dict[str, str]]:
        rows = [
            _row("web-app-b", 0, ("swarm",)),
            _row("web-app-a", 1, ("compose",)),
            _row("web-app-a", 0, ("compose",)),
        ]
        return _assign(rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS)

    def test_rows_sort_by_name_then_variant(self) -> None:
        ordered = sorted(self._entries(), key=axes.sort_key)
        self.assertEqual(
            [(e["apps"], e["variant"]) for e in ordered],
            [("web-app-a", "0"), ("web-app-a", "1"), ("web-app-b", "0")],
        )

    def test_the_mode_sorts_in_deploy_order_not_alphabetically(self) -> None:
        entries = [
            {"apps": "web-app-a", "variant": "0", "mode": mode, "network": "clearnet"}
            for mode in reversed(axes.MODES)
        ]
        ordered = sorted(entries, key=axes.sort_key)
        self.assertEqual([e["mode"] for e in ordered], list(axes.MODES))

    def test_clearnet_sorts_ahead_of_tor_ahead_of_multi(self) -> None:
        entries = [
            {"apps": "web-app-a", "variant": "0", "mode": "compose", "network": state}
            for state in ("multi", "tor", "clearnet")
        ]
        ordered = sorted(entries, key=axes.sort_key)
        self.assertEqual([e["network"] for e in ordered], list(_ALL))

    def test_a_variantless_row_sorts_ahead_of_variant_zero(self) -> None:
        entries = [
            {"apps": "web-app-a", "variant": "0", "mode": "compose", "network": "tor"},
            {"apps": "web-app-a", "variant": "", "mode": "compose", "network": "tor"},
        ]
        ordered = sorted(entries, key=axes.sort_key)
        self.assertEqual([e["variant"] for e in ordered], ["", "0"])


class TestParseLabel(unittest.TestCase):
    def _title(self, mode: str, app: str, variant: str, **kw) -> str:
        rows = [_row(app, int(variant), (mode,), **kw)]
        return _assign(rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS)[
            0
        ]["label"]

    def test_a_label_round_trips_through_the_parser(self) -> None:
        for mode in axes.MODES:
            with self.subTest(mode):
                title = self._title(mode, "web-app-a", "0")
                label = axes.parse_label(title)
                self.assertIsNotNone(label)
                self.assertEqual(label.mode, mode)
                self.assertEqual(label.variant, "0")
                self.assertEqual(display_names().decode(label.name), "web-app-a")

    def test_the_network_mode_survives_the_round_trip(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), priority=True)]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        parsed = {axes.parse_label(e["label"]).network for e in entries}
        self.assertEqual(parsed, set(_ALL))

    def test_a_host_label_reads_back_as_clearnet(self) -> None:
        title = self._title("host", "web-app-a", "0")
        self.assertEqual(axes.parse_label(title).network, "clearnet")

    def test_the_trailing_star_of_an_older_title_stays_out_of_the_name(
        self,
    ) -> None:
        title = self._title("compose", "web-app-a", "0", priority=True)
        label = axes.parse_label(f"{title} {to_emoji('priority')}")
        self.assertEqual(label.mode, "compose")
        self.assertEqual(label.variant, "0")
        self.assertEqual(display_names().decode(label.name), "web-app-a")

    def test_a_reusable_workflow_prefix_is_tolerated(self) -> None:
        title = "🎶 Orchestrate CI / test-deploy-chunk-1 / " + self._title(
            "swarm", "web-app-a", "0"
        )
        self.assertEqual(axes.parse_label(title).mode, "swarm")

    def test_a_starred_batch_in_the_caller_path_is_tolerated(self) -> None:
        title = f"🎶 Orchestrate CI / {keycap(0)} Batch {to_emoji('priority')} / "
        label = axes.parse_label(
            title + self._title("swarm", "web-app-a", "0", priority=True)
        )
        self.assertEqual(label.mode, "swarm")
        self.assertEqual(label.variant, "0")
        self.assertEqual(display_names().decode(label.name), "web-app-a")

    def test_the_distro_and_filesystem_survive_the_round_trip(self) -> None:
        entry = _assign(
            [_row("web-app-a", 0, ("swarm",))],
            sweep=0,
            network_input="multi",
            distros=("centos",),
            filesystems=("btrfs",),
            variants_per_app=_VARIANTS,
        )[0]
        label = axes.parse_label(entry["label"])
        self.assertEqual(
            (label.network, label.distro, label.filesystem),
            ("multi", "centos", "btrfs"),
        )
        self.assertEqual(display_names().decode(label.name), "web-app-a")

    def test_a_non_deploy_job_yields_nothing(self) -> None:
        self.assertIsNone(axes.parse_label("🎲 Pick distro(s)"))
        self.assertIsNone(axes.parse_label("🧹 Lint"))


class TestEnvironmentReads(unittest.TestCase):
    def test_the_sweep_comes_from_the_environment(self) -> None:
        with mock.patch.dict("os.environ", {"INFINITO_CI_SWEEP": "3"}):
            self.assertEqual(axes.resolve_sweep(), 3)

    def test_the_network_input_comes_from_the_environment(self) -> None:
        with mock.patch.dict("os.environ", {"INFINITO_NETWORK": "multi"}):
            self.assertEqual(network.resolve_network_input(), "multi")


class TestArchitectureAxis(unittest.TestCase):
    """The architecture rotates like the other axes and narrows per role."""

    def test_consecutive_rows_of_one_role_alternate_architectures(self) -> None:
        rows = [_row("web-app-b", index, ("compose",)) for index in range(6)]
        entries = _assign(
            rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
        )
        drawn = [entry["architecture"] for entry in entries]
        self.assertEqual(set(drawn), set(pools.ARCHITECTURES))
        self.assertEqual(
            drawn.count("amd64"),
            drawn.count("arm64"),
            f"six rows must split evenly over both architectures; got {drawn}. "
            f"An uneven split means the rotation is keyed on something that "
            f"does not advance per row, and a role with few rows would then "
            f"never reach one of the two.",
        )

    def test_the_architecture_pairs_with_every_distro_over_a_sweep(self) -> None:
        """Two architectures against five distros only cover all ten pairs
        because the pool sizes are coprime; a pool that stops being coprime
        would silently test half the combinations."""
        rows = [_row("web-app-b", index, ("compose",)) for index in range(10)]
        entries = _assign(
            rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
        )
        pairs = {(entry["distro"], entry["architecture"]) for entry in entries}
        self.assertEqual(len(pairs), len(pools.DISTROS) * len(pools.ARCHITECTURES))

    def test_the_runner_label_follows_the_architecture(self) -> None:
        rows = [_row("web-app-b", index, ("compose",)) for index in range(2)]
        entries = _assign(
            rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
        )
        for entry in entries:
            with self.subTest(entry["architecture"]):
                self.assertEqual(entry["runner"], pools.RUNNERS[entry["architecture"]])

    def test_a_role_declaring_one_architecture_never_draws_the_other(self) -> None:
        rows = [_row("web-app-b", index, ("compose",)) for index in range(4)]
        with mock.patch.object(pins, "get_role_architectures", return_value=["arm64"]):
            entries = _assign(
                rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
            )
        self.assertEqual({entry["architecture"] for entry in entries}, {"arm64"})

    def test_a_service_in_the_closure_narrows_the_row_like_the_role(self) -> None:
        rows = [
            {**_row("web-app-b", index, ("compose",)), "services": ["svc-db-x"]}
            for index in range(4)
        ]
        declared = {"svc-db-x": ["amd64"]}
        with mock.patch.object(
            pins,
            "get_role_architectures",
            side_effect=lambda role: declared.get(role, []),
        ):
            entries = _assign(
                rows, sweep=0, network_input="clearnet", variants_per_app=_VARIANTS
            )
        self.assertEqual({entry["architecture"] for entry in entries}, {"amd64"})

    def test_a_role_and_run_that_permit_nothing_in_common_abort(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",))]
        with (
            mock.patch.object(pins, "get_role_architectures", return_value=["arm64"]),
            self.assertRaises(SystemExit),
        ):
            _assign(
                rows,
                sweep=0,
                network_input="clearnet",
                architectures=("amd64",),
                variants_per_app=_VARIANTS,
            )

    def test_a_pinned_architecture_replaces_the_rotation(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), pin_architecture="arm64")]
        entries = _assign(
            rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS
        )
        self.assertEqual(entries[0]["architecture"], "arm64")

    def test_a_pin_the_role_forbids_aborts_the_matrix(self) -> None:
        rows = [_row("web-app-b", 0, ("compose",), pin_architecture="amd64")]
        with (
            mock.patch.object(pins, "get_role_architectures", return_value=["arm64"]),
            self.assertRaises(SystemExit),
        ):
            _assign(rows, sweep=0, network_input="auto", variants_per_app=_VARIANTS)

    _CENTOS_AMD64_ONLY: ClassVar[dict] = {"web-app-b": {"centos": frozenset({"amd64"})}}

    def _pairs(self, rows, published, sweeps=range(1)) -> set[tuple[str, str]]:
        with mock.patch.object(pins, "published_architectures", return_value=published):
            return {
                (entry["distro"], entry["architecture"])
                for sweep in sweeps
                for entry in _assign(
                    rows,
                    sweep=sweep,
                    network_input="clearnet",
                    variants_per_app=_VARIANTS,
                )
            }

    def test_an_unpublished_pair_is_never_planned_and_every_other_is(self) -> None:
        rows = [_row("web-app-b", index, ("compose",)) for index in range(10)]
        drawn = self._pairs(rows, self._CENTOS_AMD64_ONLY, sweeps=range(4))
        self.assertNotIn(("centos", "arm64"), drawn)
        self.assertEqual(
            drawn,
            {
                (distro, architecture)
                for distro in pools.DISTROS
                for architecture in pools.ARCHITECTURES
            }
            - {("centos", "arm64")},
        )

    def test_a_service_package_narrows_the_row_like_its_own(self) -> None:
        rows = [
            {**_row("web-app-c", index, ("compose",)), "services": ["web-app-b"]}
            for index in range(10)
        ]
        self.assertNotIn(
            ("centos", "arm64"),
            self._pairs(rows, self._CENTOS_AMD64_ONLY, sweeps=range(4)),
        )

    def test_a_published_everywhere_row_draws_what_it_drew_before(self) -> None:
        rows = [_row("web-app-b", index, ("compose",)) for index in range(10)]
        entries = _assign(
            rows, sweep=3, network_input="clearnet", variants_per_app=_VARIANTS
        )
        self.assertEqual(
            [(entry["distro"], entry["architecture"]) for entry in entries],
            [
                (
                    pools.rotate(pools.DISTROS, index, 3),
                    pools.rotate(pools.ARCHITECTURES, index, 3),
                )
                for index in range(10)
            ],
        )

    def test_a_pinned_distro_keeps_the_architecture_it_is_published_for(self) -> None:
        rows = [
            _row("web-app-b", index, ("compose",), pin_distro="centos")
            for index in range(4)
        ]
        self.assertEqual(
            self._pairs(rows, self._CENTOS_AMD64_ONLY), {("centos", "amd64")}
        )

    def test_a_pinned_unpublished_pair_aborts_the_matrix(self) -> None:
        rows = [
            _row(
                "web-app-b",
                0,
                ("compose",),
                pin_distro="centos",
                pin_architecture="arm64",
            )
        ]
        with self.assertRaises(SystemExit) as caught:
            self._pairs(rows, self._CENTOS_AMD64_ONLY)
        self.assertIn("not published", str(caught.exception))

    def test_an_unparsable_registry_refuses_in_one_line(self) -> None:
        with (
            mock.patch.object(
                pins,
                "published_architectures",
                side_effect=PackagesShapeError("meta/packages.yml: app.centos bad"),
            ),
            self.assertRaises(SystemExit) as caught,
        ):
            pins.row_pairs("web-app-b", pools.DISTROS, pools.ARCHITECTURES)
        self.assertEqual(
            str(caught.exception), "web-app-b: meta/packages.yml: app.centos bad"
        )

    def test_the_architecture_survives_the_label_round_trip(self) -> None:
        entry = _assign(
            [_row("web-app-a", 0, ("swarm",))],
            sweep=0,
            network_input="tor",
            architectures=("arm64",),
            variants_per_app=_VARIANTS,
        )[0]
        self.assertEqual(axes.parse_label(entry["label"]).architecture, "arm64")

    def test_the_architecture_keeps_two_deploys_of_one_row_apart(self) -> None:
        """Both architectures of one row upload artifacts, and
        actions/upload-artifact rejects the second upload under one name."""
        slugs = {
            axes.artifact_slug(
                "compose", "web-app-b", "0", False, "debian", "zfs", architecture
            )
            for architecture in pools.ARCHITECTURES
        }
        self.assertEqual(len(slugs), len(pools.ARCHITECTURES))

    def test_every_declared_architecture_has_a_runner(self) -> None:
        """A declared architecture without a label would make the matrix emit
        an empty ``runs-on``, which GitHub answers by queueing the job
        forever."""
        for architecture in pools.ARCHITECTURES:
            with self.subTest(architecture=architecture):
                self.assertTrue(pools.runner_of(architecture))


_TOPOLOGY_ROWS = [
    _row(f"web-app-t{index}", 0, ("compose", "swarm")) for index in range(20)
]

_TOPOLOGY_VARIANTS = {
    **_VARIANTS,
    **{
        row["name"]: [{"services": {"tor": {"enabled": _REACTIVE}}}]
        for row in _TOPOLOGY_ROWS
    },
}


def _assign_topology(rows, **kwargs) -> list[dict[str, str]]:
    return _assign(rows, variants_per_app=_TOPOLOGY_VARIANTS, **kwargs)


class TestDbTopologyAxis(unittest.TestCase):
    def test_off_by_default(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=False) as env:
            env.pop("INFINITO_CI_DB_TOPOLOGY", None)
            self.assertFalse(topology_axis.resolve_db_topology())

    def test_enabled_by_the_environment(self) -> None:
        with mock.patch.dict("os.environ", {"INFINITO_CI_DB_TOPOLOGY": "true"}):
            self.assertTrue(topology_axis.resolve_db_topology())

    def test_explicit_values(self) -> None:
        for raw in ("true", "on", "1", "enabled", " TRUE "):
            self.assertTrue(topology_axis.resolve_db_topology(raw), raw)
        for raw in ("", "false", "off", "0", "nonsense"):
            self.assertFalse(topology_axis.resolve_db_topology(raw), raw)

    def test_off_keeps_the_pre_existing_keys_unchanged(self) -> None:
        for sweep in range(8):
            off = _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=False
            )
            for entry in off:
                self.assertEqual(entry["db_topology"], "")
                self.assertEqual(entry["kill_primary"], "false")
                self.assertNotIn(to_emoji("ha"), entry["label"])
                self.assertFalse(entry["artifact"].endswith(("-ha", "-standalone")))

    def test_only_swarm_rows_carry_a_topology(self) -> None:
        for sweep in range(8):
            for entry in _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=True
            ):
                if entry["mode"] == "swarm":
                    self.assertIn(entry["db_topology"], topology_axis.TOPOLOGIES)
                else:
                    self.assertEqual(entry["db_topology"], "")
                    self.assertEqual(entry["kill_primary"], "false")

    def test_ha_rows_flag_the_kill_primary_probe(self) -> None:
        for sweep in range(8):
            for entry in _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=True
            ):
                self.assertEqual(
                    entry["kill_primary"],
                    "true" if entry["db_topology"] == "ha" else "false",
                )

    def test_one_sweep_mixes_topologies_across_rows_of_one_parity(self) -> None:
        for parity in (0, 1):
            picks = {
                topology_axis.pick_topology(position, 0)
                for position in range(parity, 16, 2)
            }
            self.assertEqual(
                picks,
                set(topology_axis.TOPOLOGIES),
                "the mode rotation leaves every swarm row of a sweep on one "
                "position parity, so the topology must not read that parity",
            )

    def test_topology_does_not_follow_the_vpn_rotation(self) -> None:
        pairs = {
            (topology_axis.pick_topology(position, 0), (position // 2) % 2)
            for position in range(0, 16, 2)
        }
        self.assertEqual(len(pairs), 4)

    def test_a_pinned_topology_overrides_the_rotation(self) -> None:
        for topology in topology_axis.TOPOLOGIES:
            rows = [
                _row(
                    "web-app-t0", 0, ("swarm",), pin_mode="swarm", pin_topology=topology
                )
            ]
            for sweep in range(8):
                (entry,) = _assign_topology(
                    rows, sweep=sweep, network_input="auto", db_topology=True
                )
                self.assertEqual(entry["db_topology"], topology)

    def test_a_mesh_pin_on_an_ha_row_aborts(self) -> None:
        rows = [
            _row(
                "web-app-t0",
                0,
                ("swarm",),
                pin_mode="swarm",
                pin_vpn=True,
                pin_topology="ha",
            )
        ]
        with self.assertRaises(SystemExit):
            _assign_topology(rows, sweep=0, network_input="auto", db_topology=True)

    def test_a_topology_pin_without_the_axis_aborts(self) -> None:
        rows = [_row("web-app-t0", 0, ("swarm",), pin_topology="ha")]
        with self.assertRaises(SystemExit):
            _assign_topology(rows, sweep=0, network_input="auto", db_topology=False)

    def test_rotates_on_its_own_divisor(self) -> None:
        self.assertEqual(
            topology_axis.pick_topology(0, 0), topology_axis.pick_topology(0, 3)
        )
        self.assertNotEqual(
            topology_axis.pick_topology(0, 3), topology_axis.pick_topology(0, 4)
        )

    def test_every_pairing_is_covered_within_eight_sweeps(self) -> None:
        seen: dict[str, set] = {
            axis: set() for axis in ("network", "mode", "distro", "filesystem")
        }
        for sweep in range(8):
            for entry in _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=True
            ):
                if entry["mode"] != "swarm":
                    continue
                topology = entry["db_topology"]
                for axis in seen:
                    seen[axis].add((topology, entry[axis]))
        networks = {state for _, state in seen["network"]}
        self.assertGreater(len(networks), 1)
        for topology in topology_axis.TOPOLOGIES:
            for state in networks:
                self.assertIn((topology, state), seen["network"])
            self.assertIn((topology, "swarm"), seen["mode"])
            for distro in axes.DISTROS:
                self.assertIn((topology, distro), seen["distro"])
            for filesystem in axes.FILESYSTEMS:
                self.assertIn((topology, filesystem), seen["filesystem"])

    def test_mode_network_topology_cover_every_combination_per_row(self) -> None:
        row = [_row("web-app-t0", 0, ("compose", "swarm"))]
        combos = set()
        for sweep in range(24):
            for entry in _assign_topology(
                row, sweep=sweep, network_input="auto", db_topology=True
            ):
                combos.add((entry["mode"], entry["network"], entry["db_topology"]))
        swarm = {combo for combo in combos if combo[0] == "swarm"}
        networks = {combo[1] for combo in swarm}
        self.assertGreater(len(networks), 1)
        self.assertEqual(
            swarm,
            {
                ("swarm", state, topology)
                for state in networks
                for topology in topology_axis.TOPOLOGIES
            },
        )

    def test_every_application_gets_an_ha_row(self) -> None:
        ha = set()
        for sweep in range(8):
            for entry in _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=True
            ):
                if entry["db_topology"] == "ha":
                    ha.add(entry["apps"])
        self.assertEqual(ha, {row["name"] for row in _TOPOLOGY_ROWS})

    def test_priority_swarm_rows_deploy_both_topologies(self) -> None:
        rows = [_row("web-app-b", 0, ("swarm",), priority=True)]
        entries = _assign_topology(
            rows,
            sweep=0,
            network_input="clearnet",
            vpn_mode="disabled",
            db_topology=True,
        )
        self.assertEqual(
            sorted(entry["db_topology"] for entry in entries), ["ha", "standalone"]
        )
        self.assertEqual(len({entry["artifact"] for entry in entries}), 2)

    def test_an_ha_row_is_never_meshed(self) -> None:
        ha_rows = [
            entry
            for sweep in range(8)
            for entry in _assign_topology(
                _TOPOLOGY_ROWS,
                sweep=sweep,
                network_input="auto",
                vpn_mode="enforced",
                db_topology=True,
            )
            if entry["db_topology"] == "ha"
        ]
        self.assertTrue(ha_rows)
        for entry in ha_rows:
            self.assertEqual(entry["vpn"], "false", entry["label"])

    def test_label_carries_and_parses_the_topology_glyph(self) -> None:
        for sweep in range(8):
            for entry in _assign_topology(
                _TOPOLOGY_ROWS, sweep=sweep, network_input="auto", db_topology=True
            ):
                label = axes.parse_label(entry["label"])
                self.assertIsNotNone(label)
                self.assertEqual(label.db_topology, entry["db_topology"])
                self.assertEqual(label.distro, entry["distro"])
                self.assertEqual(label.filesystem, entry["filesystem"])
                if entry["db_topology"]:
                    self.assertIn(to_emoji(entry["db_topology"]), entry["label"])

    def test_glyphs_are_registered(self) -> None:
        self.assertEqual(to_emoji("ha"), "🔱")
        self.assertEqual(to_emoji("standalone"), "☝️")


if __name__ == "__main__":
    unittest.main()
