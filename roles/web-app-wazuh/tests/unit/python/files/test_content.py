# covers: roles/web-app-wazuh/files/python/content.py roles/web-app-wazuh/files/wazuh/integration.yml roles/web-app-wazuh/files/wazuh/samples.yml roles/web-app-wazuh/files/wazuh/decoders/application.yml utils/roles/applications/wazuh/content.py utils/roles/applications/wazuh/messages.py
from __future__ import annotations

import copy
import io
import json
import re
import runpy
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from tests.utils.wazuh.content_manager import (
    CHANNELS,
    MAXIMUM,
    UNKNOWN_HELPER,
    ContentManager,
    copy_of,
)
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.channels import TO_ALERTMANAGER, TO_PERSON
from utils.roles.applications.wazuh.content import content_of
from utils.roles.applications.wazuh.messages import plan_of
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-wazuh"
MANAGER = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["manager"]
DECLARED, MESSAGES = MANAGER["content"], MANAGER["messages"]
NOT_READY = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))["WAZUH_CONTENT_NOT_READY"]
CHANGED, UNCHANGED = (0, "CHANGED\n"), (0, "OK\n")
MARK = f"{DECLARED['author']}: "
MONITOR = {
    "title": "Refused sign-ins",
    "severity": "high",
    "count": 3,
    "minutes": 7,
    "where": {
        "event.action": "sign-in",
        "http.response.status_code": [401, 403],
        "url.path|startswith": "/api/",
    },
    "per": ["service.name", "source.address"],
}
OPERATOR = {"resource": {"metadata": {"title": "operator", "author": "Operator"}}}
SILENT = {
    "channels": {},
    "denied": None,
    "named": 3,
    "waits": False,
    "findings": None,
    "counted": {},
}
ALERTMANAGER = ("192.168.56.254:9093", ["en"])
MAIL = (
    {
        "host": "mail.test",
        "port": "25",
        "from": "wazuh@mail.test",
        "domain": "mail.test",
        "external": "true",
        "tls": "false",
        "start_tls": "false",
    },
    "person@mail.test",
)
FINDINGS = f"{MARK}Findings of the rules that send a message"


def _messages(exceptions: tuple[dict, ...] = (), **ways: object) -> dict:
    return plan_of(
        ["web-app-wazuh"],
        PROJECT_ROOT / "roles",
        {**MESSAGES, "exceptions": exceptions},
        "https://wazuh.test",
        **ways,
    )


def _load(
    manager: ContentManager, integrations: list[dict], messages: dict | None = None
) -> tuple[int, str]:
    settings = {
        "url": "https://wazuh.indexer:9200",
        "ca": "root-ca.pem",
        "username": "administrator",
        "password": "s3cret",
        "timeout": 1,
        "author": DECLARED["author"],
        "root": DECLARED["root_decoder"],
        "minutes": DECLARED["minutes"],
        "maximum": DECLARED["limits"]["monitors"],
        "integrations": integrations,
        "messages": messages or SILENT,
    }
    out = io.StringIO()
    with (
        patch("http.client.HTTPSConnection", manager),
        patch("ssl.create_default_context"),
        patch("sys.stdin", io.StringIO(json.dumps(settings))),
        redirect_stdout(out),
        redirect_stderr(io.StringIO()),
    ):
        try:
            runpy.run_path(str(ROLE / "files/python/content.py"), run_name="__main__")
        except SystemExit as end:
            return end.code, out.getvalue()
    raise AssertionError("the loader ended without an exit code")


class TestTheLoader(unittest.TestCase):
    def setUp(self) -> None:
        self.manager = ContentManager()
        self.content = copy.deepcopy(
            content_of(["web-app-wazuh"], PROJECT_ROOT / "roles")
        )

    def operator(self, title: str) -> str:
        body = copy.deepcopy(OPERATOR)
        body["resource"]["metadata"]["title"] = title
        return self.manager._answer(
            "POST", "/_plugins/_content_manager/integrations", body
        )["message"]

    @staticmethod
    def gone() -> dict:
        rule = {
            "metadata": {"title": "Gone"},
            "detection": {"condition": "one", "one": {"service.name": "gone"}},
        }
        entry = {**MONITOR, "title": "Gone"}
        return {
            "category": "other",
            "metadata": {"title": "infinito-gone", "description": ""},
            "decoders": [{"name": "decoder/gone/0", "metadata": {"title": "gone"}}],
            "rules": [rule],
            "monitors": [entry],
            "samples": [],
        }

    def rules(self, space: str) -> dict[str, str]:
        held = self.manager.live[space]["rules"]
        return {key: one["metadata"]["title"] for key, one in held.items()}

    def detectors(self) -> set[str]:
        return {one["name"] for one in self.manager.watchers["detector"].values()}

    def monitors(self) -> dict[str, dict]:
        return {one["name"]: one for one in self.manager.watchers["monitor"].values()}

    def test_every_rule_is_looked_after_by_the_detector_of_its_integration(
        self,
    ) -> None:
        _load(self.manager, self.content)
        self.assertEqual({"infinito-applications"}, self.detectors())
        self.assertEqual(set(self.rules("custom")), self.manager.rules_watched())
        (detector,) = self.manager.watchers["detector"].values()
        self.assertEqual(
            ["wazuh-events-v5-applications"],
            detector["inputs"][0]["detector_input"]["indices"],
        )

    def test_a_monitor_counts_what_its_entry_names(self) -> None:
        self.content[0]["monitors"] = [MONITOR]
        _load(self.manager, self.content)
        held = self.monitors()[f"{MARK}{MONITOR['title']}"]
        query = held["inputs"][0]["search"]["query"]
        window, *chosen = query["query"]["bool"]["filter"]
        edges = window["range"]["event.start"]
        pause = DECLARED["minutes"]
        self.assertEqual(
            (f"{{{{period_end}}}}||-{7 + pause}m", f"{{{{period_end}}}}||-{pause}m"),
            (edges["from"], edges["to"]),
        )
        self.assertFalse(edges["include_lower"])
        self.assertTrue(edges["include_upper"])
        self.assertEqual(
            [
                {"term": {"event.action": {"value": "sign-in"}}},
                {"terms": {"http.response.status_code": [401, 403]}},
                {"prefix": {"url.path": {"value": "/api/"}}},
            ],
            chosen,
        )
        self.assertEqual(
            [
                {"service_name": {"terms": {"field": "service.name"}}},
                {"source_address": {"terms": {"field": "source.address"}}},
            ],
            query["aggregations"]["group"]["composite"]["sources"],
        )
        trigger = held["triggers"][0]["bucket_level_trigger"]
        self.assertEqual("2", trigger["severity"])
        self.assertEqual("params.count >= 3", trigger["condition"]["script"]["source"])

    def test_the_manager_may_hold_every_monitor_the_role_plans_for(self) -> None:
        most = DECLARED["limits"]["monitors"]
        self.content[0]["monitors"] = [
            {**MONITOR, "title": f"Number {number}"} for number in range(most)
        ]
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertEqual(most, len(self.monitors()))
        self.manager.settings.clear()
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertEqual({MAXIMUM: str(most)}, self.manager.settings)

    def test_the_monitors_of_an_operator_keep_their_room(self) -> None:
        most = DECLARED["limits"]["monitors"]
        held = self.manager.watchers["monitor"]
        for number in range(most):
            held[f"theirs-{number}"] = {"name": f"Mine {number}", "inputs": []}
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertEqual({MAXIMUM: str(2 * most)}, self.manager.settings)
        self.manager.settings[MAXIMUM] = str(5 * most)
        self.assertEqual(UNCHANGED, _load(self.manager, self.content))
        self.assertEqual({MAXIMUM: str(5 * most)}, self.manager.settings)

    def test_a_refusal_says_which_content_is_in_use(self) -> None:
        _load(self.manager, self.content)
        broken = copy.deepcopy(self.content)
        broken[0]["samples"][0]["fields"]["message"] = "other"
        said, _ = _load(self.manager, broken)
        self.assertIn("The content Wazuh had before is still in use.", said)
        with patch.object(
            self.manager,
            "_watch",
            lambda *_: self.manager._refuse("no more monitors"),
        ):
            self.manager.watchers["monitor"].clear()
            said, _ = _load(self.manager, self.content)
        self.assertIn("no more monitors", said)
        self.assertNotIn("is still in use", said)
        self.assertIn("uses the new content only in part", said)

    def test_a_rule_a_role_drops_leaves_its_detector_first(self) -> None:
        _load(self.manager, self.content)
        dropped = self.content[0]["rules"].pop()["metadata"]["title"]
        for sample in self.content[0]["samples"]:
            sample["rules"] = [
                title for title in sample.get("rules", ()) if title != dropped
            ]
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertNotIn(dropped, self.rules("custom").values())
        self.assertEqual(set(self.rules("custom")), self.manager.rules_watched())

    def test_what_an_operator_watches_stays(self) -> None:
        source = {"description": "mine", "custom_rules": [{"id": "theirs"}]}
        theirs = {
            "detector": {
                "name": "infinito-of-an-operator",
                "inputs": [{"detector_input": source}],
            },
            "monitor": {"name": "Mine", "inputs": []},
        }
        for kind, body in theirs.items():
            self.manager.watchers[kind]["theirs"] = copy.deepcopy(body)
        _load(self.manager, [*self.content, self.gone()])
        _load(self.manager, self.content)
        for kind, body in theirs.items():
            self.assertEqual(body, self.manager.watchers[kind]["theirs"])

    def test_what_somebody_changed_in_our_monitor_is_put_back(self) -> None:
        _load(self.manager, self.content)
        for held in self.manager.watchers["monitor"].values():
            held["enabled"] = False
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertTrue(all(one["enabled"] for one in self.monitors().values()))
        self.assertEqual(UNCHANGED, _load(self.manager, self.content))

    def test_a_sample_that_finds_another_rule_stops_the_deploy(self) -> None:
        _load(self.manager, self.content)
        working = copy.deepcopy(
            (self.manager.live["custom"], self.manager.watchers["detector"])
        )
        rule = self.content[0]["rules"][0]
        chosen = rule["detection"][rule["detection"]["condition"]]
        chosen["event.action"] = "sign-in"
        said, _ = _load(self.manager, self.content)
        self.assertIn(f"finds ['{rule['metadata']['title']}'], not []", said)
        self.assertEqual(
            working, (self.manager.live["custom"], self.manager.watchers["detector"])
        )

    def test_the_decoder_of_the_role_reaches_the_space_the_engine_uses(self) -> None:
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        policy = self.manager.policy("custom")
        root = self.manager.live["custom"]["decoders"][policy["root_decoder"]]
        self.assertEqual(DECLARED["root_decoder"], root["name"])
        self.assertEqual(["infinito-applications"], self.manager.titles("custom"))
        self.assertEqual(["kept"], policy["filters"])

    def test_a_second_deploy_changes_nothing(self) -> None:
        _load(self.manager, self.content)
        self.manager.calls.clear()
        self.assertEqual(UNCHANGED, _load(self.manager, self.content))
        self.assertEqual([], self.manager.calls)

    def test_a_broken_decoder_leaves_the_working_one_in_use(self) -> None:
        _load(self.manager, self.content)
        working = copy.deepcopy(self.manager.live["custom"])
        broken = {
            "a helper nobody knows": (
                {"service.name": f"{UNKNOWN_HELPER}(1)"},
                "builder",
            ),
            "another name": (
                {"service.name": "$_line.infinito.source2"},
                "service.name",
            ),
        }
        for case, (entry, message) in broken.items():
            with self.subTest(case=case):
                content = copy.deepcopy(self.content)
                content[0]["decoders"][0]["normalize"][0]["map"].append(entry)
                if case == "another name":
                    content[0]["decoders"][0]["normalize"][0]["map"] = [entry]
                said, _ = _load(self.manager, content)
                self.assertIn(message, said)
                self.assertEqual(working, self.manager.live["custom"])
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        self.assertEqual(UNCHANGED, _load(self.manager, self.content))

    def test_an_engine_that_still_loads_the_content_is_asked_again(self) -> None:
        self.manager.loading = 1
        self.assertEqual(NOT_READY, _load(self.manager, self.content)[0])
        self.assertEqual([], self.manager.titles("custom"))
        self.assertEqual(CHANGED, _load(self.manager, self.content))

    def test_every_wrong_sample_is_named(self) -> None:
        for sample in self.content[0]["samples"]:
            sample["fields"]["message"] = "other"
        said, _ = _load(self.manager, self.content)
        for sample in self.content[0]["samples"]:
            self.assertIn(sample["name"], said)

    def test_content_a_role_no_longer_has_goes(self) -> None:
        self.assertEqual(CHANGED, _load(self.manager, [*self.content, self.gone()]))
        self.assertIn("infinito-gone", self.manager.titles("custom"))
        self.assertEqual({"infinito-applications", "infinito-gone"}, self.detectors())
        self.assertIn(f"{MARK}Gone", self.monitors())
        self.assertEqual(CHANGED, _load(self.manager, self.content))
        for space in ("draft", "test", "custom"):
            self.assertEqual(["infinito-applications"], self.manager.titles(space))
            self.assertNotIn("Gone", self.rules(space).values())
        self.assertEqual({"infinito-applications"}, self.detectors())
        self.assertNotIn(f"{MARK}Gone", self.monitors())

    def test_the_draft_of_an_operator_is_neither_moved_nor_removed(self) -> None:
        key = self.operator("half-done")
        said, _ = _load(self.manager, self.content)
        self.assertIn("half-done", said)
        self.assertIn(key, self.manager.live["draft"]["integrations"])
        self.assertEqual([], self.manager.titles("test"))

    def test_a_policy_an_operator_changes_is_not_moved(self) -> None:
        for field, value in {"filters": ["theirs"], "enabled": False}.items():
            with self.subTest(field=field):
                manager = ContentManager()
                manager.policy("draft")[field] = value
                said, _ = _load(manager, self.content)
                self.assertIn(f"differ in {field}", said)
                self.assertNotEqual(value, manager.policy("test")[field])

    def test_a_name_somebody_else_uses_is_not_taken_over(self) -> None:
        key = self.operator("infinito-applications")
        said, _ = _load(self.manager, self.content)
        self.assertIn("belongs to 'Operator'", said)
        self.assertEqual([key], list(self.manager.live["draft"]["integrations"]))

    def test_the_root_decoder_of_somebody_else_is_not_replaced(self) -> None:
        for space in ("draft", "test", "custom"):
            held = {"id": "theirs", "name": "decoder/theirs/0", "metadata": {}}
            self.manager.live[space]["decoders"]["theirs"] = held
            self.manager.policy(space)["root_decoder"] = "theirs"
        said, _ = _load(self.manager, self.content)
        self.assertIn("decoder/theirs/0", said)
        self.assertEqual("theirs", self.manager.policy("custom")["root_decoder"])

    def test_an_answer_that_breaks_off_is_asked_for_again(self) -> None:
        self.manager.broken = 1
        self.assertEqual((NOT_READY, ""), _load(self.manager, self.content))
        self.assertEqual(CHANGED, _load(self.manager, self.content))

    def test_an_indexer_that_is_still_starting_is_asked_again(self) -> None:
        self.manager.starting = 1
        self.assertEqual((NOT_READY, ""), _load(self.manager, self.content))
        self.assertEqual(CHANGED, _load(self.manager, self.content))


class TestTheMessages(TestTheLoader):
    def load(self, **ways: object) -> tuple[int, str]:
        return _load(self.manager, self.content, _messages(**ways))

    def test_a_deploy_without_a_receiver_tells_nobody(self) -> None:
        self.assertEqual(CHANGED, self.load())
        self.assertEqual({}, self.manager.channels)
        self.assertNotIn(FINDINGS, self.monitors())
        for held in self.monitors().values():
            trigger = held["triggers"][0]["bucket_level_trigger"]
            self.assertEqual([], trigger["actions"])

    def test_every_monitor_with_a_text_tells_the_alertmanager(self) -> None:
        self.assertEqual(CHANGED, self.load(alertmanager=ALERTMANAGER))
        (channel,) = self.manager.channels.values()
        self.assertIn(ALERTMANAGER[0], channel["webhook"]["url"])
        self.assertIn(FINDINGS, self.monitors())
        for held in self.monitors().values():
            trigger = held["triggers"][0]["bucket_level_trigger"]
            self.assertTrue(trigger["actions"])
            for action in trigger["actions"]:
                self.assertEqual(TO_ALERTMANAGER, action["destination_id"])
        self.manager.calls.clear()
        self.assertEqual(UNCHANGED, self.load(alertmanager=ALERTMANAGER))
        self.assertEqual([], self.manager.calls)

    def test_the_findings_are_told_by_the_id_the_manager_gave_the_rule(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        query = self.monitors()[FINDINGS]["inputs"][0]["search"]["query"]
        parts = query["aggregations"]["said"]["filters"]["filters"]
        told = {
            part["term"]["wazuh.rule.id"]["value"]
            for part in parts.values()
            if "term" in part
        }
        self.assertTrue(told)
        copies = {copy_of(key, "custom") for key in self.rules("custom")}
        self.assertLessEqual(told, copies)
        (others, *_) = [part["bool"] for part in parts.values() if "bool" in part]
        self.assertEqual(
            [{"terms": {"wazuh.rule.id": sorted(told)}}], others["must_not"]
        )

    def test_equal_findings_on_two_hosts_are_told_apart(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        query = self.monitors()[FINDINGS]["inputs"][0]["search"]["query"]
        parts = query["aggregations"]
        raised = {
            name for one in parts["group"]["composite"]["sources"] for name in one
        }
        rows = parts["said"]["aggregations"]["who"]["multi_terms"]["terms"]
        self.assertEqual({one["field"].replace(".", "_") for one in rows}, raised)

    def test_a_message_counts_what_raised_the_alert_on_whatever_host(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        self.assertGreater(len(self.monitors()), 1)
        for name, held in self.monitors().items():
            if name == FINDINGS:
                continue
            with self.subTest(monitor=name):
                query = held["inputs"][0]["search"]["query"]["aggregations"]
                *_, last = query["group"]["composite"]["sources"]
                (counted,) = (one["terms"]["field"] for one in last.values())
                rows = query["said"]["aggregations"]["who"]
                self.assertEqual("service.name", rows["terms"]["field"])
                parts = rows["aggregations"]
                (path,) = parts["total"]["sum_bucket"]["buckets_path"]
                summed = parts[path.partition(".")[0]]["terms"]
                trigger = held["triggers"][0]["bucket_level_trigger"]
                asked = trigger["condition"]["script"]["source"]
                self.assertEqual(counted, summed["field"])
                self.assertEqual(f"params.count >= {summed['min_doc_count']}", asked)

    def test_a_mail_waits_until_equal_findings_are_in(self) -> None:
        for way, waits in (
            ({"mail": MAIL}, True),
            ({"alertmanager": ALERTMANAGER}, False),
        ):
            self.load(**way)
            for name, held in self.monitors().items():
                with self.subTest(monitor=name, waits=waits):
                    query = held["inputs"][0]["search"]["query"]
                    window = query["query"]["bool"]["filter"][0]["range"]
                    trigger = held["triggers"][0]["bucket_level_trigger"]
                    path = trigger["condition"]["buckets_path"]["count"]
                    if not waits:
                        self.assertEqual("_count", path)
                        continue
                    group = query["aggregations"]["group"]["aggregations"]
                    older = group[path.partition(".")[0]]["filter"]["range"]
                    self.assertEqual(window.keys(), older.keys())
                    (all_, some) = (
                        int(re.search(r"-(\d+)m", next(iter(one.values()))["to"])[1])
                        for one in (window, older)
                    )
                    self.assertEqual(all_ + DECLARED["minutes"], some)

    def test_a_webhook_is_refused_every_other_address_again(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        (denied,) = (
            value for value in self.manager.settings.values() if isinstance(value, list)
        )
        address = ALERTMANAGER[0].partition(":")[0]
        self.assertNotIn(f"{address}/32", denied)
        self.assertGreater(len(denied), len(MESSAGES["denied"]))
        self.manager.settings = {
            key: value
            for key, value in self.manager.settings.items()
            if not isinstance(value, list)
        }
        self.assertEqual(CHANGED, self.load(alertmanager=ALERTMANAGER))
        self.assertIn(denied, self.manager.settings.values())
        self.assertEqual(CHANGED, self.load())
        self.assertNotIn(denied, self.manager.settings.values())

    def test_the_way_of_the_messages_can_change(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        self.assertEqual(CHANGED, self.load(mail=MAIL))
        self.assertEqual({TO_PERSON, MESSAGES["account"]}, set(self.manager.channels))
        self.assertEqual(CHANGED, self.load(alertmanager=ALERTMANAGER))
        self.assertEqual([TO_ALERTMANAGER], list(self.manager.channels))
        self.assertEqual(CHANGED, self.load())
        self.assertEqual({}, self.manager.channels)

    def test_a_channel_of_an_operator_stays(self) -> None:
        theirs = {"name": "chat", "description": "", "config_type": "webhook"}
        self.manager.channels["theirs"] = dict(theirs)
        self.load(mail=MAIL)
        self.load()
        self.assertEqual({"theirs": theirs}, self.manager.channels)

    def test_a_channel_somebody_changed_is_put_back(self) -> None:
        self.load(alertmanager=ALERTMANAGER)
        self.manager.channels[TO_ALERTMANAGER]["is_enabled"] = False
        self.manager.calls.clear()
        self.assertEqual(CHANGED, self.load(alertmanager=ALERTMANAGER))
        self.assertTrue(self.manager.channels[TO_ALERTMANAGER]["is_enabled"])
        self.assertIn(f"PUT {CHANNELS}/{TO_ALERTMANAGER}", self.manager.calls)

    def test_an_exception_leaves_out_one_application_until_its_day(self) -> None:
        given = {
            "application": "web-app-gitea",
            "reason": "the vendor does so",
            "owner": "Ada",
            "until": "2027-02-28",
        }
        for rule, monitor in (
            ("container/shell", FINDINGS),
            ("restart-loop", f"{MARK}A container ends again and again"),
        ):
            with self.subTest(rule=rule):
                one = {**given, "rule": rule}
                self.load(alertmanager=ALERTMANAGER, exceptions=(one,))
                query = self.monitors()[monitor]["inputs"][0]["search"]["query"]
                (left_out,) = query["query"]["bool"]["must_not"]
                *_, application, time = left_out["bool"]["filter"]
                self.assertEqual(
                    "web-app-gitea", application["term"]["service.name"]["value"]
                )
                (edges,) = time["range"].values()
                self.assertEqual("2027-03-01", edges["to"])
                self.assertFalse(edges["include_upper"])


if __name__ == "__main__":
    unittest.main()
