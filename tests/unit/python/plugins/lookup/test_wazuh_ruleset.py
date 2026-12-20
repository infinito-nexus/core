from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup.wazuh_ruleset import LookupModule
from utils.roles.applications.wazuh import (
    CONTAINER_COMM,
    DEPLOY_TAG,
    DEPLOYED_CODE_RULE_IDS,
    DEPLOYED_CODE_TAG,
    FIM_TAG,
    GIT_SETTINGS_RULE_IDS,
    GIT_SETTINGS_TAG,
    JOURNALD_DECODER,
    JOURNALD_PROGRAM,
    SELFTEST_TAG,
    SYSTEM_TAGS,
    WATCH_TAG,
)
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

_SELFTEST = {"program": SELFTEST_TAG, "decoder": SELFTEST_TAG}
_DEPLOY = {"program": DEPLOY_TAG, "decoder": DEPLOY_TAG}
_FIM = {"program": FIM_TAG, "decoder": FIM_TAG}
_WATCH = {"program": WATCH_TAG, "decoder": WATCH_TAG}
_GIT_SETTINGS = {"program": GIT_SETTINGS_TAG, "decoder": GIT_SETTINGS_TAG}
_DEPLOYED_CODE = {"program": DEPLOYED_CODE_TAG, "decoder": DEPLOYED_CODE_TAG}
_EMPTY = {
    "selftest": _SELFTEST,
    "deploy": _DEPLOY,
    "fim": _FIM,
    "watch": _WATCH,
    "git_settings": _GIT_SETTINGS,
    "deployed_code": _DEPLOYED_CODE,
    "rule_ids": {
        "git_settings": GIT_SETTINGS_RULE_IDS,
        "deployed_code": DEPLOYED_CODE_RULE_IDS,
    },
    "own": [_SELFTEST, _DEPLOY, _FIM, _WATCH, _GIT_SETTINGS, _DEPLOYED_CODE],
    "journald": {"program": JOURNALD_PROGRAM, "decoder": JOURNALD_DECODER},
    "system_tags": list(SYSTEM_TAGS),
    "container_comm": CONTAINER_COMM,
    "collected": [],
    "entities": [],
    "files": [],
    "samples": [],
}


_DEPLOYMENT_HOST = {
    "groups": None,
    "scope": "deployment",
    "group_names": [],
    "collect_all": True,
    "http_ports": (),
}


_SHORTHAND = {
    True: {"rule_block": 101000},
    False: {"enabled": False, "rule_block": 101000},
}


def _loader_get(wazuh: dict, host: dict):
    applications = {
        role: {"services": {entity_name(role): {"ports": {"local": {"http": 8040}}}}}
        if role in host["http_ports"]
        else {}
        for role in wazuh
    }
    blocks = {
        role: _SHORTHAND[cfg] if isinstance(cfg, bool) else cfg
        for role, cfg in wazuh.items()
    }

    def _config(terms, **_k):
        if terms[0] == "sys-svc-wazuh-agent":
            return [host["collect_all"]]
        role, path, absent = terms
        key = path.rsplit(".", 1)[1]
        if key in blocks[role]:
            return [blocks[role][key]]
        return [absent]

    def _get(name, *a, **k):
        if name == "applications":
            return mock.MagicMock(run=lambda *_a, **_k: [applications])
        if name == "config":
            return mock.MagicMock(run=_config)
        raise AssertionError(name)

    return _get


def _run(roles_dir: Path, wazuh: dict, **host) -> dict:
    """
    Args:
        roles_dir: directory holding the role fixtures.
        wazuh: ``{role: services.wazuh}``; every key is an application.
            ``True`` is shorthand for ``{rule_block: 101000}``, ``False`` for
            ``{enabled: false, rule_block: 101000}``.
        host: overrides of ``_DEPLOYMENT_HOST``:
            groups: inventory groups; None means one host per application.
            scope: the lookup's ``scope`` kwarg; ``None`` omits it.
            group_names: this host's groups for ``scope=host``.
            collect_all: ``services.svc-wazuh-agent.collection.all_apps``.
            http_ports: roles publishing ``services.<entity>.ports.local.http``.
    """
    unknown = set(host) - set(_DEPLOYMENT_HOST)
    if unknown:
        raise TypeError(f"unknown host settings: {sorted(unknown)}")
    host = {**_DEPLOYMENT_HOST, **host}
    groups = host["groups"]
    if groups is None:
        groups = {role: ["localhost"] for role in wazuh}
    lm = LookupModule()
    lm._loader = mock.MagicMock()
    lm._templar = mock.MagicMock()
    with (
        mock.patch("plugins.lookup.wazuh_ruleset.ROLES_DIR", roles_dir),
        mock.patch("plugins.lookup.wazuh_ruleset.lookup_loader") as loader_mock,
    ):
        loader_mock.get.side_effect = _loader_get(wazuh, host)
        scope_kwargs = {} if host["scope"] is None else {"scope": host["scope"]}
        return lm.run(
            [],
            variables={"groups": groups, "group_names": host["group_names"]},
            **scope_kwargs,
        )[0]


def _ship(roles_dir: Path, role: str, *kinds: str) -> None:
    target = roles_dir / role / "files" / "wazuh"
    target.mkdir(parents=True, exist_ok=True)
    for kind in kinds:
        (target / f"{kind}.xml").write_text("<group/>\n")


def _compose(roles_dir: Path, role: str) -> None:
    compose = roles_dir / role / ROLE_FILE_TEMPL_COMPOSE
    compose.parent.mkdir(parents=True, exist_ok=True)
    compose.write_text("services: {}\n")


def _write_samples(roles_dir: Path, role: str, content: str) -> None:
    target = roles_dir / role / "files" / "wazuh"
    target.mkdir(parents=True, exist_ok=True)
    (target / "samples.yml").write_text(content)


class TestWazuhRuleset(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.roles_dir = Path(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_opted_in_role_ships_both_files(self):
        _ship(self.roles_dir, "web-app-pixelfed", "decoders", "rules")
        self.assertEqual(
            _run(self.roles_dir, {"web-app-pixelfed": True})["files"],
            [
                {
                    "src": str(
                        self.roles_dir / "web-app-pixelfed/files/wazuh/decoders.xml"
                    ),
                    "kind": "decoders",
                    "name": "pixelfed_decoders.xml",
                },
                {
                    "src": str(
                        self.roles_dir / "web-app-pixelfed/files/wazuh/rules.xml"
                    ),
                    "kind": "rules",
                    "name": "pixelfed_rules.xml",
                },
            ],
        )

    def test_opted_in_role_is_an_entity_with_its_block(self):
        result = _run(
            self.roles_dir,
            {"web-app-pixelfed": {"enabled": True, "rule_block": 101200}},
        )
        self.assertEqual(
            result["entities"],
            [
                {
                    "entity": "pixelfed",
                    "role": "web-app-pixelfed",
                    "program": "web-app-pixelfed",
                    "decoder": "infinito-pixelfed",
                    "rule_block": 101200,
                    "docker": {
                        "oom": 101296,
                        "healthcheck": 101297,
                        "swarm": 101298,
                        "compose": 101299,
                    },
                    "canary": False,
                    "secret_probes": [],
                }
            ],
        )

    def test_selftest_source_comes_from_the_helper(self):
        self.assertEqual(_run(self.roles_dir, {})["selftest"], _SELFTEST)

    def test_rules_only_role_contributes_rules(self):
        _ship(self.roles_dir, "web-app-pixelfed", "rules")
        result = _run(self.roles_dir, {"web-app-pixelfed": True})
        self.assertEqual([f["name"] for f in result["files"]], ["pixelfed_rules.xml"])

    def test_tag_only_role_is_an_entity_without_files(self):
        result = _run(self.roles_dir, {"web-app-pixelfed": True})
        self.assertEqual(result["files"], [])
        self.assertEqual([e["entity"] for e in result["entities"]], ["pixelfed"])

    def test_a_role_without_rule_block_is_collected_without_rules(self):
        _compose(self.roles_dir, "web-app-pixelfed")
        result = _run(self.roles_dir, {"web-app-pixelfed": {"enabled": True}})
        self.assertEqual([c["role"] for c in result["collected"]], ["web-app-pixelfed"])
        self.assertEqual(result["entities"], [])

    def test_disabled_role_is_skipped(self):
        _ship(self.roles_dir, "web-app-pixelfed", "decoders", "rules")
        self.assertEqual(
            _run(self.roles_dir, {"web-app-pixelfed": False}),
            _EMPTY,
        )

    def test_role_outside_inventory_is_skipped(self):
        _ship(self.roles_dir, "web-app-pixelfed", "rules")
        self.assertEqual(
            _run(self.roles_dir, {"web-app-pixelfed": True}, groups={}),
            _EMPTY,
        )

    def test_role_group_without_hosts_is_skipped(self):
        _ship(self.roles_dir, "web-app-pixelfed", "rules")
        self.assertEqual(
            _run(
                self.roles_dir,
                {"web-app-pixelfed": True},
                groups={"web-app-pixelfed": []},
            ),
            _EMPTY,
        )

    def test_wazuh_role_is_skipped(self):
        _ship(self.roles_dir, "web-app-wazuh", "rules")
        self.assertEqual(
            _run(self.roles_dir, {"web-app-wazuh": True}),
            _EMPTY,
        )

    def test_wazuh_role_samples_are_selftest_samples(self):
        _write_samples(
            self.roles_dir,
            "web-app-wazuh",
            "- log: plain\n  rule: 100100\n  level: 0\n",
        )
        self.assertEqual(
            _run(self.roles_dir, {"web-app-wazuh": True})["samples"],
            [
                {
                    "role": "web-app-wazuh",
                    "program": SELFTEST_TAG,
                    "decoder": SELFTEST_TAG,
                    "lines": ["plain"],
                    "rule": 100100,
                    "level": 0,
                }
            ],
        )

    def test_wazuh_role_sample_with_program_uses_that_own_tag(self):
        _write_samples(
            self.roles_dir,
            "web-app-wazuh",
            f"- log: deploy start run=x\n  rule: 100120\n  level: 3\n  program: {DEPLOY_TAG}\n",
        )
        self.assertEqual(
            _run(self.roles_dir, {"web-app-wazuh": True})["samples"],
            [
                {
                    "role": "web-app-wazuh",
                    "program": DEPLOY_TAG,
                    "decoder": DEPLOY_TAG,
                    "lines": ["deploy start run=x"],
                    "rule": 100120,
                    "level": 3,
                }
            ],
        )

    def test_wazuh_role_journald_sample_uses_the_journald_decoder(self):
        _write_samples(
            self.roles_dir,
            "web-app-wazuh",
            f"- log: Suppressed 5 messages from docker.service\n  rule: 100140\n  level: 7\n  program: {JOURNALD_PROGRAM}\n",
        )
        sample = _run(self.roles_dir, {"web-app-wazuh": True})["samples"][0]
        self.assertEqual(
            (sample["program"], sample["decoder"]), (JOURNALD_PROGRAM, JOURNALD_DECODER)
        )

    def test_opted_in_role_samples_carry_tag_and_decoder(self):
        _write_samples(
            self.roles_dir,
            "web-app-pixelfed",
            "- log: [a, b]\n  rule: 101002\n  level: 10\n",
        )
        self.assertEqual(
            _run(self.roles_dir, {"web-app-pixelfed": True})["samples"],
            [
                {
                    "role": "web-app-pixelfed",
                    "program": "web-app-pixelfed",
                    "decoder": "infinito-pixelfed",
                    "lines": ["a", "b"],
                    "rule": 101002,
                    "level": 10,
                }
            ],
        )

    def test_disabled_role_samples_are_skipped(self):
        _write_samples(
            self.roles_dir, "web-app-pixelfed", "- log: a\n  rule: 101000\n  level: 0\n"
        )
        self.assertEqual(
            _run(self.roles_dir, {"web-app-pixelfed": False})["samples"], []
        )

    def test_host_scope_keeps_only_this_hosts_roles(self):
        result = _run(
            self.roles_dir,
            {"web-app-pixelfed": True, "web-app-zammad": True},
            scope="host",
            group_names=["web-app-zammad"],
        )
        self.assertEqual([e["entity"] for e in result["entities"]], ["zammad"])

    def test_deployment_scope_covers_every_inventory_role(self):
        result = _run(
            self.roles_dir,
            {"web-app-pixelfed": True, "web-app-zammad": True},
            group_names=["web-app-zammad"],
        )
        self.assertEqual(
            [e["entity"] for e in result["entities"]], ["pixelfed", "zammad"]
        )

    def test_missing_scope_fails(self):
        with self.assertRaises(AnsibleError):
            _run(self.roles_dir, {"web-app-pixelfed": True}, scope=None)

    def test_duplicate_entity_name_fails(self):
        _ship(self.roles_dir, "web-app-pixelfed", "rules")
        _ship(self.roles_dir, "web-svc-pixelfed", "rules")
        with self.assertRaises(AnsibleError):
            _run(
                self.roles_dir,
                {"web-app-pixelfed": True, "web-svc-pixelfed": True},
            )

    def test_result_is_sorted(self):
        _ship(self.roles_dir, "web-app-zammad", "decoders", "rules")
        _ship(self.roles_dir, "web-app-akaunting", "rules")
        result = _run(
            self.roles_dir, {"web-app-zammad": True, "web-app-akaunting": True}
        )
        self.assertEqual(
            [f["name"] for f in result["files"]],
            ["zammad_decoders.xml", "akaunting_rules.xml", "zammad_rules.xml"],
        )
        self.assertEqual(
            [e["entity"] for e in result["entities"]], ["akaunting", "zammad"]
        )

    def test_a_role_with_containers_is_collected_without_opting_in(self):
        _compose(self.roles_dir, "web-app-matomo")
        result = _run(self.roles_dir, {"web-app-matomo": {}})
        self.assertEqual(
            result["collected"],
            [
                {
                    "entity": "matomo",
                    "role": "web-app-matomo",
                    "program": "web-app-matomo",
                    "decoder": "infinito-matomo",
                    "files": [],
                }
            ],
        )
        self.assertEqual(result["entities"], [])

    def test_a_role_without_containers_is_not_collected(self):
        self.assertEqual(_run(self.roles_dir, {"sys-ctl-hlth-btrfs": {}}), _EMPTY)

    def test_an_explicit_opt_out_leaves_collection(self):
        _compose(self.roles_dir, "web-app-matomo")
        for enabled in (False, "False", "false"):
            with self.subTest(enabled=enabled):
                self.assertEqual(
                    _run(self.roles_dir, {"web-app-matomo": {"enabled": enabled}}),
                    _EMPTY,
                )

    def test_the_operator_switch_caps_collection_to_the_roles_with_rules(self):
        _compose(self.roles_dir, "web-app-matomo")
        _compose(self.roles_dir, "web-app-pixelfed")
        result = _run(
            self.roles_dir,
            {"web-app-matomo": {}, "web-app-pixelfed": True},
            collect_all=False,
        )
        self.assertEqual([c["role"] for c in result["collected"]], ["web-app-pixelfed"])

    def test_an_opted_in_role_is_collected_too(self):
        result = _run(self.roles_dir, {"web-app-pixelfed": True})
        self.assertEqual([c["role"] for c in result["collected"]], ["web-app-pixelfed"])

    def test_the_canary_and_the_secret_probes_come_from_the_role(self):
        target = self.roles_dir / "web-app-pixelfed" / "files" / "wazuh"
        target.mkdir(parents=True)
        (target / "secret_probes.yml").write_text("- secret: pw\n  path: /login\n")
        entity = _run(
            self.roles_dir,
            {"web-app-pixelfed": True},
            http_ports=("web-app-pixelfed",),
        )["entities"][0]
        self.assertEqual(
            (entity["canary"], entity["secret_probes"]),
            (True, [{"secret": "pw", "path": "/login"}]),
        )

    def test_canary_false_switches_a_published_port_off(self):
        entity = _run(
            self.roles_dir,
            {"web-app-pixelfed": {"rule_block": 101000, "canary": False}},
            http_ports=("web-app-pixelfed",),
        )["entities"][0]
        self.assertFalse(entity["canary"])


if __name__ == "__main__":
    unittest.main()
