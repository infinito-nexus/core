# covers: roles/sys-svc-wazuh-agent/files/python/relay.py roles/sys-svc-wazuh-agent/meta/services.yml roles/sys-ctl-hlth-container/files/python/redact.py group_vars/all/22_logging.yml roles/svc-prx-openresty/meta/services.yml
from __future__ import annotations

import json
import re
import time
import unittest
from pathlib import Path

from tests.utils.wazuh.relay import (
    HOSTS,
    NOW,
    PROXY,
    ROLE,
    access,
    declared_relay,
    event,
    journal,
    load_relay,
    settings,
)
from utils import PROJECT_ROOT
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.tests.wazuh.relay import declared_forms

from ._sign_ins import CLIENT, KEYCLOAK, NEXTCLOUD, SIGN_INS, keycloak

relay = load_relay()
APPLICATION, PRIVATE = "web-app-pixelfed", NEXTCLOUD
SECRET = "Canary-Value-1"
LINE_BYTES = 16384
SECONDS_PER_LINE = 1.0
WRONG_PASSWORD = SIGN_INS[0].text
TOLD = {"failed", "ok", "address", "host"}
SENDERS = {form["name"]: form.get("application", PRIVATE) for form in declared_forms()}
VIEW = (
    'cloud.example - 203.0.113.7 [29/Dec/2026:08:26:40 +0000] "GET /?id=1 HTTP/1.1" '
    '200 12 "User-Agent: curl/8" "ReqTime: 0.012" "UpstreamTime: 0.011" '
    '"ReqLength: 90" "BytesSent: 300" "ConnRequests: 1" "X-Forwarded-For: 192.0.2.9" '
    '"Scheme: https" "Protocol: HTTP/1.1" "ServerName: cloud.example" "Referer: -" '
    '"web-app-pixelfed" "sqli" "-"'
)
REPORT = {
    "application": PRIVATE,
    "event": "container-shell",
    "instance": "nextcloud",
    "image": "nextcloud:31",
    "text": "a shell was opened in the container nextcloud",
}
ORDINARY = {
    "a chat message": '{"timestamp":"1","msg":"signin result=failed for you?"}',
    "a mail subject": "queued mail subject=Login failed for login:x",
    "a file": (
        '{"level":2,"app":"files","remoteAddr":"","user":"erika","method":"GET",'
        '"scriptName":"","reqId":"a","message":"Login failed: Kuendigung.pdf"}'
    ),
    "a request to a room": (
        "2026-12-29 08:26:40,123 - synapse.access.http.8008 - 460 - INFO - PUT-1 - "
        '203.0.113.7 - 200 "PUT /_matrix/client/v3/rooms/!lab/send HTTP/1.1"'
    ),
    "a job": (
        '{"severity":"INFO","class":"Mailer","message":"to=erika@example.test '
        'Failed Login: username=erika ip=203.0.113.7"}'
    ),
    "a request": (
        '{"level":"info","ts":1796971477.5,"logger":"http.log.access.log0",'
        '"request":{"client_ip":"203.0.113.7","uri":"/private/Kuendigung.pdf"}}'
    ),
}


class RelayCase(unittest.TestCase):
    def filter(self, **profiles: str) -> object:
        return relay.Filter(settings(Path("/tmp"), **profiles))

    def payload(self, application: str, text: str, **profiles: str) -> bytes | None:
        """
        Args:
            application: the tag of the line.
            text: its message.
            profiles: the profile per application, with ``_`` for ``-``.

        Returns:
            What the agent sends of the line, ``None`` for nothing.
        """
        chosen = self.filter(**profiles)
        return chosen.payload(chosen.read(journal(application, text), NOW))

    def sent(self, application: str, text: str, **profiles: str) -> dict | None:
        payload = self.payload(application, text, **profiles)
        return None if payload is None else event(payload)

    def facts(self, application: str, text: str, **profiles: str) -> dict[str, str]:
        found = dict(self.sent(application, text, **profiles)["infinito"])
        del found["source"]
        return found


class TestNoSecretLeavesTheHost(RelayCase):
    def assert_hidden(self, text: str, application: str = APPLICATION) -> str:
        message = self.sent(application, text, web_app_pixelfed="full")["message"]
        self.assertNotIn(SECRET, message)
        return message

    def test_a_secret_is_overwritten_wherever_a_request_can_hold_it(self) -> None:
        for place, text in {
            "query": f'"GET /reset?code={SECRET} HTTP/1.1" 200',
            "query without a name": f'"GET /open?{SECRET} HTTP/1.1" 200',
            "second value": f'"GET /list?page=2&hint={SECRET} HTTP/1.1" 200',
            "encoded query": f"redirect to /login%3Fstate%3D{SECRET}",
            "query in JSON": f'{{"url":"/open\\u003Fhint={SECRET}"}}',
            "referer": access(APPLICATION, "GET / HTTP/1.1", referer=f"/a?x={SECRET}"),
            "header": f"Authorization: Bearer {SECRET}",
            "cookie": f"Cookie: session={SECRET}",
            "form": f"body: name=alice&password={SECRET}",
            "token": f'{{"access_token": "{SECRET}"}}',
            "path": f'"GET /password/reset/{SECRET} HTTP/1.1" 200',
            "path in capitals": f'"GET /Password/Reset/{SECRET} HTTP/1.1" 200',
            "query behind a quote": f'"GET /find?name=O\'Brien-{SECRET} HTTP/1.1" 200',
            "query behind a backslash": f'"GET /find?name=a\\b-{SECRET} HTTP/1.1" 200',
        }.items():
            with self.subTest(place=place):
                self.assert_hidden(text)

    def test_the_error_line_of_a_web_server_keeps_no_request(self) -> None:
        message = self.assert_hidden(
            "2026/12/29 08:26:40 [error] 7#7: *1 connect() failed (111: Connection "
            "refused) while connecting to upstream, client: 203.0.113.7, server: "
            f'cloud.example, request: "GET /files/{SECRET}.pdf HTTP/1.1", '
            f'upstream: "http://127.0.0.1:1/files/{SECRET}.pdf", host: "cloud.example"'
        )
        self.assertIn("client: 203.0.113.7, server: cloud.example", message)

    def test_every_part_of_a_message_with_line_breaks_is_redacted(self) -> None:
        self.assert_hidden(f"first\npassword={SECRET}\nGET /a?{SECRET}")

    def test_what_a_rule_needs_stays_readable(self) -> None:
        text = access(APPLICATION, "GET /wp-login.php HTTP/1.1", "probe")
        self.assertEqual(text, self.assert_hidden(text))

    def test_no_line_holds_the_service_up(self) -> None:
        checked = self.filter(web_app_pixelfed="full")
        starts = ["?", "/password/reset/", ', request: "', "%3F?", "\\", "a?"]
        for start in starts + [one.text[:-9] for one in SIGN_INS]:
            for text in (start * LINE_BYTES, start + '"a":1,' * LINE_BYTES):
                with self.subTest(start=start):
                    given = journal(APPLICATION, text[:LINE_BYTES])
                    began = time.perf_counter()
                    checked.payload(checked.read(given, NOW))
                    self.assertLess(time.perf_counter() - began, SECONDS_PER_LINE)

    def test_a_form_names_only_what_a_rule_reads(self) -> None:
        declared = declared_relay()
        for form in declared["forms"] + declared["views"]:
            with self.subTest(form=form["name"]):
                pattern = re.compile(form["pattern"])
                self.assertEqual(pattern.groups, len(pattern.groupindex))
                self.assertLessEqual(set(pattern.groupindex), TOLD)


class TestTheProfileDecidesWhatLeavesTheHost(RelayCase):
    def test_a_form_stands_for_the_lines_it_is_named_after_alone(self) -> None:
        forms = declared_relay()["forms"]
        self.assertEqual(
            {form["name"] for form in forms}, {one.form for one in SIGN_INS}
        )
        for one in SIGN_INS:
            with self.subTest(line=one.text):
                self.assertEqual(
                    [one.form],
                    [
                        form["name"]
                        for form in forms
                        if re.match(form["pattern"], one.text)
                    ],
                )

    def test_an_ordinary_line_of_a_private_application_stays(self) -> None:
        for name, text in ORDINARY.items():
            for sender in SENDERS.values():
                with self.subTest(line=name, sender=sender):
                    self.assertIsNone(self.sent(sender, text))

    def test_only_the_role_a_form_is_bound_to_may_use_it(self) -> None:
        free = [one for one in declared_relay()["forms"] if "application" not in one]
        self.assertEqual(1, len(free))
        for one in SIGN_INS:
            for sender in set(SENDERS.values()) | {"web-app-new"}:
                with self.subTest(line=one.text, sender=sender):
                    allowed = one.form == free[0]["name"] or sender == SENDERS[one.form]
                    self.assertEqual(allowed, self.sent(sender, one.text) is not None)

    def test_the_lines_of_wazuh_itself_do_not_come_back_to_it(self) -> None:
        text = access(WATCHER, "GET /?file=/etc/passwd HTTP/1.1", "lfi")
        full = {WATCHER.replace("-", "_"): "full"}
        self.assertIsNone(self.payload(WATCHER, "a finding", **full))
        self.assertIsNotNone(self.payload(PROXY, text, **full))

    def test_a_name_of_any_length_ends_in_one_message(self) -> None:
        report = {**REPORT, "instance": "x" * 100_000, "image": "\x01" * 100_000}
        payload = self.payload(ROLE.name, json.dumps(report))
        self.assertLessEqual(len(payload), relay.PAYLOAD_BYTES)
        self.assertEqual(PRIVATE, event(payload)["infinito"]["application"])

    def test_no_application_and_no_tag_is_too_long_for_a_message(self) -> None:
        for tag, text in (
            (ROLE.name, json.dumps({**REPORT, "application": "x" * 61_000})),
            ("x" * 61_000, "a line"),
        ):
            with self.subTest(tag=tag[:20]):
                line = self.filter().read(journal(tag, text), NOW)
                self.assertLessEqual(len(line.application), relay.LONGEST_FACT)
                payload = self.payload(tag, text, **{line.source: "full"})
                self.assertLessEqual(len(payload), relay.PAYLOAD_BYTES)
                self.assertTrue(event(payload)["message"])

    def test_half_a_character_does_not_stop_the_service(self) -> None:
        found = self.sent(ROLE.name, json.dumps({**REPORT, "text": "a \ud800 b"}))
        self.assertEqual("a ? b", found["message"])

    def test_a_form_is_bound_to_a_role_that_exists(self) -> None:
        for sender in SENDERS.values():
            self.assertTrue((PROJECT_ROOT / "roles" / sender).is_dir(), sender)

    def test_nothing_rides_along_behind_a_sign_in(self) -> None:
        text = f"{WRONG_PASSWORD}\nDear Bob"
        found = self.sent(PRIVATE, text, web_app_nextcloud="events")
        self.assertEqual(WRONG_PASSWORD, found["message"])

    def test_the_inventory_can_ask_for_every_line_and_take_it_back(self) -> None:
        text = ORDINARY["a chat message"]
        self.assertEqual(
            text, self.sent(PRIVATE, text, web_app_nextcloud="full")["message"]
        )
        self.assertIsNone(self.sent("web-app-matrix", text, web_app_nextcloud="full"))
        self.assertIsNone(self.sent(PRIVATE, text, web_app_nextcloud="events"))

    def test_an_application_nobody_described_counts_as_private(self) -> None:
        self.assertIsNone(self.sent("web-app-new", "Dear Bob"))
        self.assertIsNotNone(self.sent("web-app-new", WRONG_PASSWORD))

    def test_a_request_to_a_private_application_stays_unless_it_is_an_attack(
        self,
    ) -> None:
        for attack, leaves in {"-": False, "sqli": True}.items():
            with self.subTest(attack=attack):
                text = access(PRIVATE, "GET /files/Kuendigung.pdf HTTP/1.1", attack)
                found = self.sent(PROXY, text, web_app_nextcloud="events")
                self.assertEqual(leaves, found is not None)

    def test_an_unknown_profile_stops_the_service(self) -> None:
        with self.assertRaises(ValueError):
            self.filter(web_app_nextcloud="event")


class TestALineNamesItsApplication(RelayCase):
    def test_a_container_line_carries_its_tag(self) -> None:
        self.assertEqual(
            {
                "infinito": {"application": APPLICATION, "source": APPLICATION},
                "time": "2026-12-29T08:26:40Z",
                "message": "hello: [a] b",
            },
            self.sent(APPLICATION, "hello: [a] b", web_app_pixelfed="full"),
        )

    def test_a_line_of_the_front_proxy_carries_the_application_it_served(self) -> None:
        text = access(APPLICATION, "GET /?id=1'or'1 HTTP/1.1", "sqli")
        self.assertEqual(
            {
                "application": APPLICATION,
                "source": PROXY,
                "address": CLIENT,
                "network": CLIENT,
                "event": "sqli",
            },
            self.sent(PROXY, text, web_app_pixelfed="full")["infinito"],
        )

    def test_a_request_to_no_application_stays_with_the_front_proxy(self) -> None:
        for text in (access("-", "GET / HTTP/1.1"), "nginx: worker started"):
            found = self.sent(PROXY, text, svc_prx_openresty="full")
            self.assertEqual(PROXY, found["infinito"]["application"])

    def test_a_request_without_its_end_stays_on_the_host(self) -> None:
        for text in (access(PRIVATE, "GET /files/letter HTTP/1.1"), VIEW):
            for length in (len(text) // 2, len(text) - 3):
                with self.subTest(text=text, length=length):
                    sent = self.sent(PROXY, text[:length], svc_prx_openresty="full")
                    self.assertIsNone(sent)

    def test_a_line_of_the_front_proxy_for_debugging_says_the_same(self) -> None:
        found = self.sent(PROXY, VIEW, web_app_pixelfed="full")["infinito"]
        self.assertEqual(
            (APPLICATION, CLIENT, "sqli"),
            (found["application"], found["address"], found["event"]),
        )

    def test_a_visitor_of_the_onion_service_has_no_address(self) -> None:
        text = access(PRIVATE, "GET /?id=1 HTTP/1.1", "sqli", onion="onion")
        self.assertEqual(
            {"application": PRIVATE, "event": "sqli"}, self.facts(PROXY, text)
        )

    def test_a_class_the_front_proxy_does_not_know_is_no_attack(self) -> None:
        text = access(PRIVATE, "GET / HTTP/1.1", "container-shell")
        self.assertIsNone(self.sent(PROXY, text))
        found = self.facts(PROXY, text, web_app_nextcloud="full")
        self.assertNotIn("event", found)

    def test_an_error_of_the_front_proxy_names_no_application(self) -> None:
        text = (
            "2026/12/29 08:26:40 [error] 7#7: *1 open() failed, client: 203.0.113.7, "
            'request: "GET /a HTTP/1.1", referrer: "x" "web-app-pixelfed" "sqli" "-"'
        )
        self.assertIsNone(self.sent(PROXY, text))
        found = self.sent(PROXY, text, svc_prx_openresty="full")["infinito"]
        self.assertEqual({"application": PROXY, "source": PROXY}, found)

    def test_a_visitor_cannot_name_another_application(self) -> None:
        forged = '"web-app-other" "sqli" "-"'
        logged = forged.replace('"', "\\x22")
        text = access(APPLICATION, f"GET /{logged} HTTP/1.1", referer=logged)
        found = self.sent(PROXY, text, web_app_pixelfed="full")
        self.assertEqual(APPLICATION, found["infinito"]["application"])
        own = self.sent(APPLICATION, f"hello {forged}", web_app_pixelfed="full")
        self.assertEqual(APPLICATION, own["infinito"]["application"])

    def test_a_line_without_the_head_of_the_journal_is_none(self) -> None:
        self.assertIsNone(relay.read_line(b"hello", NOW))

    def test_a_line_of_december_is_not_put_ahead_in_january(self) -> None:
        january = NOW.replace(year=2027, month=1, day=2)
        self.assertEqual(
            "2026-12-31T23:59:59Z", relay.written_at("Dec 31 23:59:59", january)
        )

    def test_the_longest_line_fits_into_one_message_of_the_agent(self) -> None:
        payload = self.payload(
            APPLICATION, "\x01" * LINE_BYTES, web_app_pixelfed="full"
        )
        self.assertLessEqual(len(payload), relay.PAYLOAD_BYTES)
        self.assertTrue(json.loads(payload)["message"])


class TestEverySignInIsToldInTheSameWords(RelayCase):
    def test_a_sign_in_names_its_end_and_its_visitor(self) -> None:
        for one in SIGN_INS:
            with self.subTest(line=one.text):
                sender = SENDERS[one.form]
                found = self.facts(sender, one.text)
                told = (
                    {"event": "sign-in", "outcome": one.outcome} if one.outcome else {}
                )
                if one.address:
                    told["address"] = one.address
                found.pop("network", None)
                self.assertEqual({"application": sender, **told}, found)

    def test_one_visitor_counts_as_one_whatever_address_it_takes(self) -> None:
        for given, address, network in (
            ("203.0.113.7", "203.0.113.7", "203.0.113.7"),
            ("::ffff:203.0.113.7", "203.0.113.7", "203.0.113.7"),
            ("2001:DB8:1:2:0:0:0:7", "2001:db8:1:2::7", "2001:db8:1:2::/64"),
            ("2001:db8:1:2:ffff::1", "2001:db8:1:2:ffff::1", "2001:db8:1:2::/64"),
        ):
            with self.subTest(given=given):
                text = WRONG_PASSWORD.replace(CLIENT, given)
                found = self.facts(PRIVATE, text)
                self.assertEqual(
                    (address, network), (found["address"], found["network"])
                )

    def test_a_visitor_without_an_address_gets_none(self) -> None:
        for given in ("-", "unknown", "203.0.113"):
            with self.subTest(given=given):
                found = self.facts(PRIVATE, WRONG_PASSWORD.replace(CLIENT, given))
                self.assertEqual({"application", "event", "outcome"}, set(found))

    def test_a_sign_in_at_keycloak_belongs_to_the_application_it_was_for(self) -> None:
        for host, application in (*HOSTS.items(), ("other.example", KEYCLOAK)):
            with self.subTest(host=host):
                more = (
                    ', error="invalid_user_credentials", auth_type="code", '
                    f'redirect_uri="https://{host}/apps/x?[REDACTED]"'
                )
                found = self.facts(KEYCLOAK, keycloak("LOGIN_ERROR", more))
                self.assertEqual(application, found["application"])

    def test_only_keycloak_may_name_another_application(self) -> None:
        more = ', redirect_uri="https://cloud.example/"'
        text = keycloak("LOGIN_ERROR", more)
        self.assertIsNone(self.sent("web-app-matomo", text))
        found = self.facts("web-app-matomo", text, web_app_matomo="full")
        self.assertEqual({"application": "web-app-matomo"}, found)

    def test_an_access_log_names_the_visitor_but_makes_no_line_leave(self) -> None:
        found = self.facts(APPLICATION, ORDINARY["a request"], web_app_pixelfed="full")
        self.assertEqual(
            {"application": APPLICATION, "address": CLIENT, "network": CLIENT}, found
        )


class TestTheReporterOfTheHost(RelayCase):
    def test_a_report_is_a_line_of_the_application_it_is_about(self) -> None:
        found = self.sent(ROLE.name, json.dumps(REPORT))
        self.assertEqual(REPORT["text"], found["message"])
        self.assertEqual(
            {**REPORT, "source": ROLE.name},
            {**found["infinito"], "text": found["message"]},
        )

    def test_no_application_can_write_a_report(self) -> None:
        text = json.dumps(REPORT)
        self.assertIsNone(self.sent("web-app-matomo", text))
        found = self.facts("web-app-matomo", text, web_app_matomo="full")
        self.assertEqual({"application": "web-app-matomo"}, found)

    def test_what_is_no_report_stays(self) -> None:
        chosen = self.filter()
        for text in (
            *("started", "{}", "[]", '"text"', '{"application": "a"}'),
            "[" * 60_000,
        ):
            with self.subTest(text=text[:20]):
                self.assertIsNone(chosen.read(journal(ROLE.name, text), NOW))


if __name__ == "__main__":
    unittest.main()
