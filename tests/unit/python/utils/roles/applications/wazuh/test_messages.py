# covers: utils/roles/applications/wazuh/messages.py utils/roles/applications/wazuh/channels.py utils/roles/applications/wazuh/texts.py
from __future__ import annotations

import ipaddress
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.utils.wazuh.mustache import rendered
from utils import PROJECT_ROOT
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import dump_yaml
from utils.i18n.catalog import (
    build_template,
    catalog_path,
    merge,
    write_catalog,
)
from utils.i18n.languages import LANGUAGES_FILE
from utils.roles.applications.wazuh.channels import TO_ALERTMANAGER, TO_PERSON
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.messages import (
    ALERT,
    LARGEST,
    lists_of,
    plan_of,
)
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.texts import (
    DOMAIN,
    TOLD,
    WORDS,
    text_errors,
)

CHAT, OTHER_ROLE = "web-app-chat", "web-app-foreign"
PAGE = "https://wazuh.test/"
ADDRESS, HOST, RULE_ID = "203.0.113.7", "server-1", "rule-1"
APPLICATION = 'web "app"'
SINCE = "2026-12-29 08:26 UTC"
ENGLISH = {
    **{f"severity.{level}": level.title() for level in TOLD},
    **{f"word.{word}": f"The {word}" for word in WORDS},
    "other.what": "Something",
    "other.next": "Look",
}
OWN = {
    "shell.what": "A shell",
    "shell.next": "End it",
    "guessing.what": "Guessing",
    "guessing.next": "Block it",
}
SETTINGS = {
    "language": "en",
    "minutes": 15,
    "named": 3,
    "account": "mail",
    "page": "/find?in={index}&for={query}",
    "expected": ["guessing"],
    "exceptions": [],
    "denied": ["10.0.0.0/8", "::1/128", "192.0.2.0/30"],
}
MAIL_SERVER = {
    "host": "mail.test",
    "port": "25",
    "from": "wazuh@mail.test",
    "domain": "mail.test",
    "external": "true",
    "tls": "false",
    "start_tls": "false",
}


def german(texts: dict[str, str]) -> dict[str, str]:
    return {key: f"[de] {text}" for key, text in texts.items()}


class MessagesCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(_reset_cache_for_tests)
        root = Path(tmp.name)
        self.roles = root / "roles"
        (root / LANGUAGES_FILE).parent.mkdir()
        shutil.copy(PROJECT_ROOT / LANGUAGES_FILE, root / LANGUAGES_FILE)
        self.integration(WATCHER)
        self.integration(CHAT)
        self.rule(CHAT, "shell", "high")
        self.rule(CHAT, "quiet", "medium")
        monitor = {
            "name": "guessing",
            "title": "Guessing",
            "severity": "critical",
            "count": 10,
            "minutes": 10,
            "where": {"event.action": "sign-in", "url.path|startswith": "/a"},
            "per": ["service.name", "source.address"],
        }
        self.write(CHAT, "monitors.yml", [monitor])
        self.texts(WATCHER, ENGLISH)
        self.texts(CHAT, OWN)

    def write(self, role: str, name: str, content: object) -> None:
        path = self.roles / role / FOLDER / name
        path.parent.mkdir(parents=True, exist_ok=True)
        dump_yaml(path, content)

    def integration(self, role: str) -> None:
        body = {"title": role, "category": "other", "description": role}
        self.write(role, "integration.yml", body)

    def rule(self, role: str, name: str, level: str) -> None:
        body = {
            "metadata": {"title": f"{{{{ service.name }}}}: {name}"},
            "level": level,
            "detection": {"condition": "one", "one": {"event.action": name}},
        }
        self.write(role, f"rules/{name}.yml", body)

    def texts(self, role: str, english: dict[str, str]) -> None:
        folder = self.roles / role
        (folder / "locale").mkdir(parents=True, exist_ok=True)
        dump_yaml(folder / "locale" / f"{DOMAIN}.yml", english)
        messages = {f"{DOMAIN}:{key}": text for key, text in english.items()}
        template = build_template(messages.items(), DOMAIN, set(messages))
        catalog = merge(template, None, "de")
        for key, text in german(english).items():
            catalog.get(english[key], context=f"{DOMAIN}:{key}").string = text
        write_catalog(catalog_path(folder, "de", DOMAIN), catalog)

    def plan(self, *roles: str, **more: object) -> dict:
        settings = {**SETTINGS, **more.pop("settings", {})}
        return plan_of([*roles, WATCHER], self.roles, settings, PAGE, **more)

    def told(self, *languages: str, **more: object) -> dict:
        address = "10.0.0.7:9093"
        return self.plan(CHAT, alertmanager=(address, languages or ("en",)), **more)


def context(part: str, **row: object) -> dict:
    """
    Args:
        part: the one of the message that has a row.
        row: what tells the row apart.

    Returns:
        What an action of the indexer knows.
    """
    held = {
        "since": {"value_as_string": SINCE},
        "source": {"buckets": [{"key": ADDRESS}]},
        **row,
    }
    said = {"buckets": {part: {"who": {"buckets": [held]}}}}
    return {"ctx": {"results": [{"aggregations": {"said": said}}]}}


def found(key: str, count: int, rule: str = RULE_ID) -> dict:
    """
    Args:
        key: the part of the message for the rule.
        count: how many findings it has.
        rule: its id.

    Returns:
        What an action knows about the findings of a rule on one host.
    """
    return context(key, key=[APPLICATION, HOST, rule], doc_count=count)


def tallied(count: int, *hosts: str) -> dict:
    """
    Args:
        count: how many lines a monitor counted.
        hosts: where they were written.

    Returns:
        What an action knows about them.
    """
    return context(
        "all",
        key=APPLICATION,
        doc_count=count + 1,
        total={"value": float(count), "value_as_string": str(count)},
        hosts={"buckets": [{"key": host} for host in hosts or (HOST,)]},
    )


def alerts(action: dict, known: dict) -> list[dict]:
    """
    Returns:
        The alerts the Alertmanager reads out of an action, without the one
        that is over.
    """
    read = json.loads(rendered(action["message_template"]["source"], known))
    return [one for one in read if "endsAt" not in one]


class TestTheAlertmanagerIsTold(MessagesCase):
    def key_of(self, plan: dict, title: str) -> str:
        found = plan["findings"]["rules"]
        return next(key for key, held in found.items() if held.endswith(title))

    def test_a_finding_carries_all_a_message_needs(self) -> None:
        plan = self.told("en", "de")
        (action,) = plan["findings"]["actions"]
        (told,) = alerts(action, found(self.key_of(plan, "shell"), 50))
        self.assertEqual(
            {
                "alertname": ALERT,
                "finding": "shell",
                "severity": "high",
                "app": APPLICATION,
                "rule": RULE_ID,
                "host": HOST,
            },
            told["labels"],
        )
        notes = told["annotations"]
        self.assertEqual((SINCE, "50"), (notes["since"], notes["count"]))
        self.assertEqual((HOST, ADDRESS), (notes["host"], notes["source"].strip()))
        self.assertEqual("A shell", notes["what_en"])
        self.assertEqual(german(OWN)["shell.next"], notes["next_de"])
        self.assertEqual(german(ENGLISH)["severity.high"], notes["severity_de"])
        self.assertTrue(notes["link"].startswith("https://wazuh.test/find?"))
        self.assertIn(RULE_ID, notes["link"])

    def test_only_urgent_rules_of_deployed_roles_are_told(self) -> None:
        titles = self.told()["findings"]["rules"].values()
        self.assertEqual(["shell"], [one.partition(": ")[2] for one in titles])
        without = self.plan(alertmanager=("10.0.0.7:9093", ["en"]))
        self.assertEqual({}, without["findings"]["rules"])
        self.assertEqual({}, without["counted"])

    def test_a_rule_of_nobody_we_know_is_told_in_general_words(self) -> None:
        plan = self.told()
        self.assertEqual(set(TOLD), set(plan["findings"]["others"].values()))
        (action,) = plan["findings"]["actions"]
        for key, level in plan["findings"]["others"].items():
            told = [
                one
                for rule in (RULE_ID, "rule-2")
                for one in alerts(action, found(key, 1, rule))
            ]
            self.assertEqual({level}, {one["labels"]["severity"] for one in told})
            self.assertEqual(ENGLISH["other.what"], told[0]["annotations"]["what_en"])
            self.assertNotEqual(*(one["labels"] for one in told))

    def test_a_count_names_its_number_and_links_what_was_counted(self) -> None:
        counted = self.told()["counted"]
        (action,) = counted["Guessing"]["actions"]
        (told,) = alerts(action, tallied(12))
        self.assertEqual("12", told["annotations"]["count"])
        self.assertEqual("critical", told["labels"]["severity"])
        self.assertIn("sign-in", told["annotations"]["link"])
        self.assertNotIn("startswith", told["annotations"]["link"])

    def test_an_attack_over_two_hosts_is_one_alert_that_names_both(self) -> None:
        (action,) = self.told()["counted"]["Guessing"]["actions"]
        (first,) = alerts(action, tallied(12, HOST))
        (both,) = alerts(action, tallied(20, HOST, "server-2"))
        self.assertEqual(first["labels"], both["labels"])
        self.assertEqual([HOST, "server-2"], both["annotations"]["host"].split())

    def test_only_what_a_deploy_causes_is_marked(self) -> None:
        plan = self.told()
        (counts,) = plan["counted"]["Guessing"]["actions"]
        (finds,) = plan["findings"]["actions"]
        (marked,) = alerts(counts, tallied(12))
        (other,) = alerts(finds, found(self.key_of(plan, "shell"), 1))
        self.assertIn("deploy", marked["labels"])
        self.assertNotIn("deploy", other["labels"])

    def test_nothing_found_is_still_a_list(self) -> None:
        for held in (self.told()["findings"], self.told()["counted"]["Guessing"]):
            (action,) = held["actions"]
            self.assertEqual([], alerts(action, {"ctx": {"results": []}}))

    def test_a_long_list_is_sent_in_parts_the_indexer_takes(self) -> None:
        one = json.dumps({"labels": {"x": "y" * (LARGEST // 3)}}) + ","
        parts = lists_of([one] * 5)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(part) <= LARGEST for part in parts))
        read = [found for part in parts for found in json.loads(part)]
        self.assertEqual(5, sum("x" in found["labels"] for found in read))

    def test_a_webhook_reaches_the_alertmanager_and_nothing_beside_it(self) -> None:
        plan = self.told()
        ranges = [ipaddress.ip_network(one) for one in plan["denied"]]

        def refused(address: str) -> bool:
            asked = ipaddress.ip_address(address)
            return any(asked in network for network in ranges)

        self.assertFalse(refused("10.0.0.7"))
        for other in ("10.0.0.6", "10.0.0.8", "10.255.255.255", "::1", "192.0.2.1"):
            self.assertTrue(refused(other), other)
        self.assertIn(
            "10.0.0.7:9093", plan["channels"][TO_ALERTMANAGER]["webhook"]["url"]
        )


class TestTheMailOfTheIndexer(MessagesCase):
    def test_a_mail_says_everything_in_the_language_of_its_receiver(self) -> None:
        plan = self.plan(
            CHAT, mail=(MAIL_SERVER, "person@mail.test"), settings={"language": "de"}
        )
        (action,) = plan["counted"]["Guessing"]["actions"]
        known = tallied(12)
        title = rendered(action["subject_template"]["source"], known)
        text = rendered(action["message_template"]["source"], known)
        for part in (
            german(ENGLISH)["severity.critical"],
            german(OWN)["guessing.what"],
        ):
            self.assertIn(part, title)
        for part in (german(OWN)["guessing.next"], HOST, SINCE, ADDRESS, "https://"):
            self.assertIn(part, text)

    def test_only_a_mailbox_on_the_instance_reads_the_source(self) -> None:
        for receiver, changes, named in (
            ("person@MAIL.test", {}, True),
            ("person@elsewhere.test", {}, False),
            ("person@sub.mail.test", {}, False),
            ("person@notmail.test", {}, False),
            ("person@mail.test", {"external": "false"}, False),
        ):
            with self.subTest(receiver=receiver, changes=changes):
                server = {**MAIL_SERVER, **changes}
                plan = self.plan(CHAT, mail=(server, receiver))
                (action,) = plan["counted"]["Guessing"]["actions"]
                text = rendered(action["message_template"]["source"], tallied(12))
                self.assertEqual(named, ADDRESS in text)
                self.assertIn(HOST, text)

    def test_the_server_comes_before_the_channel_that_uses_it(self) -> None:
        channels = self.plan(CHAT, mail=(MAIL_SERVER, "person@mail.test"))["channels"]
        account, channel = channels.values()
        self.assertEqual(["mail", TO_PERSON], list(channels))
        self.assertEqual("none", account["smtp_account"]["method"])
        self.assertEqual("mail", channel["email"]["email_account_id"])

    def test_the_way_to_the_server_is_encrypted_as_it_asks(self) -> None:
        for given, method in (
            ({"tls": True}, "ssl"),
            ({"tls": True, "start_tls": True}, "start_tls"),
        ):
            server = {**MAIL_SERVER, **given}
            channels = self.plan(CHAT, mail=(server, "person@mail.test"))["channels"]
            self.assertEqual(method, channels["mail"]["smtp_account"]["method"])

    def test_only_a_mail_waits_because_nothing_collects_it(self) -> None:
        self.assertTrue(self.plan(CHAT, mail=(MAIL_SERVER, "a@b.test"))["waits"])
        self.assertFalse(self.told()["waits"])

    def test_the_ranges_of_the_indexer_stay_as_they_are(self) -> None:
        self.assertIsNone(self.plan(CHAT, mail=(MAIL_SERVER, "a@b.test"))["denied"])


class TestTheTextsOfTheRoles(MessagesCase):
    def test_every_urgent_rule_has_its_own_text_and_no_text_is_left_over(self) -> None:
        self.assertEqual([], text_errors(self.roles))
        self.rule(CHAT, "stairs", "critical")
        self.rule(CHAT, "shell", "low")
        _reset_cache_for_tests()
        errors = text_errors(self.roles)
        self.assertEqual(4, len(errors), errors)
        for key in ("lacks stairs.what", "nothing uses shell.next"):
            self.assertTrue(any(one.endswith(key) for one in errors), errors)

    def test_the_shared_words_belong_to_the_watcher(self) -> None:
        self.texts(WATCHER, {k: v for k, v in ENGLISH.items() if k != "word.link"})
        _reset_cache_for_tests()
        (error,) = text_errors(self.roles)
        self.assertIn(WATCHER, error)


class TestNobodyIsTold(MessagesCase):
    def test_without_a_receiver_nothing_is_sent(self) -> None:
        plan = self.plan(CHAT)
        self.assertEqual({}, plan["channels"])
        self.assertIsNone(plan["findings"])
        self.assertEqual([], plan["counted"]["Guessing"]["actions"])


EXCEPTION = {
    "rule": "shell",
    "application": CHAT,
    "reason": "the vendor opens one",
    "owner": "Ada",
    "until": "2027-02-28",
}


class TestAnException(MessagesCase):
    def test_it_ends_with_its_last_day(self) -> None:
        plan = self.told(settings={"exceptions": [EXCEPTION]})
        (listed,) = plan["findings"]["excepted"].values()
        self.assertEqual(
            [{"application": CHAT, "before": "2027-03-01"}],
            listed,
        )
        self.assertEqual([], plan["counted"]["Guessing"]["excepted"])

    def test_it_works_for_a_count_too(self) -> None:
        given = {**EXCEPTION, "rule": "guessing"}
        plan = self.told(settings={"exceptions": [given]})
        self.assertEqual(1, len(plan["counted"]["Guessing"]["excepted"]))
        self.assertEqual({}, plan["findings"]["excepted"])

    def test_one_without_a_reason_an_owner_or_an_end_is_refused(self) -> None:
        for missing in ("reason", "owner", "until"):
            given = {**EXCEPTION, missing: ""}
            with (
                self.subTest(missing=missing),
                self.assertRaisesRegex(ValueError, missing),
            ):
                self.told(settings={"exceptions": [given]})

    def test_one_that_can_never_work_is_refused(self) -> None:
        for wrong in (
            {"rule": "quiet"},
            {"rule": "shel"},
            {"until": "soon"},
            {"note": "x"},
            {"application": "web-app-caht"},
        ):
            given = {**EXCEPTION, **wrong}
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.told(settings={"exceptions": [given]})


if __name__ == "__main__":
    unittest.main()
