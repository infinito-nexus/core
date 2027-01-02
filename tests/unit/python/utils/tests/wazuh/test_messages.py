# covers: utils/tests/wazuh/messages.py
from __future__ import annotations

import unittest
import unittest.mock
from datetime import UTC, datetime

from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import entries_of
from utils.roles.applications.wazuh.texts import Texts
from utils.tests.wazuh import messages
from utils.tests.wazuh.manager import ROLES_DIR
from utils.tests.wazuh.messages import (
    ADDRESS,
    GUESSING,
    HOSTS,
    LANGUAGE,
    SAMPLES,
    SECONDS,
    SHELL,
    USER,
    attack,
    configuration,
    faults,
)
from utils.tests.wazuh.receivers import MAIL, TELEGRAM

APPLICATION, BEGAN = "web-app-chat", 1000.0
RAW = {SHELL: "sh opened", GUESSING: "wrong password"}


def message(kind: str, finding: str, **changes: object) -> dict:
    """
    Args:
        kind: the receiver.
        finding: what the message is about.
        changes: what replaces a part of a good message.
    """
    texts = Texts(ROLES_DIR).of(WATCHER, LANGUAGE)
    _, count, hosts = SAMPLES[finding]
    title = (
        f"[{texts['severity.high']}] {APPLICATION}: {texts[f'{finding}.what']} "
        f"({count}×)"
    )
    source = ADDRESS if kind == MAIL else ""
    body = (
        f"{' '.join(hosts)}\n{texts[f'{finding}.next']}\nhttps://wazuh.test\n{source}"
    )
    text = f"{title}\n{body}"
    return {"kind": kind, "at": BEGAN + 1, "subject": title, "text": text, **changes}


class TestWhatIsWrongWithTheMessages(unittest.TestCase):
    def found(self, *kept: dict) -> list[str]:
        return faults(kept, (TELEGRAM, MAIL), APPLICATION, RAW, BEGAN)

    def good(self) -> dict[tuple[str, str], dict]:
        return {
            (kind, finding): message(kind, finding)
            for kind in (TELEGRAM, MAIL)
            for finding in SAMPLES
        }

    def test_one_good_message_per_finding_and_receiver_is_no_fault(self) -> None:
        self.assertEqual([], self.found(*self.good().values()))

    def test_a_missing_and_a_second_message_are_faults(self) -> None:
        good = self.good()
        lost = [one for key, one in good.items() if key != (MAIL, SHELL)]
        self.assertEqual(1, len(self.found(*lost)))
        again = [*good.values(), good[TELEGRAM, GUESSING]]
        self.assertEqual(1, len(self.found(*again)))

    def test_what_a_message_must_not_do_is_a_fault(self) -> None:
        good = self.good()
        for (kind, finding), change in (
            ((MAIL, SHELL), {"at": BEGAN + SECONDS + 1}),
            ((TELEGRAM, SHELL), {"text": good[TELEGRAM, SHELL]["text"] + USER}),
            ((MAIL, SHELL), {"text": good[MAIL, SHELL]["text"] + RAW[SHELL]}),
            (
                (TELEGRAM, GUESSING),
                {"text": good[TELEGRAM, GUESSING]["text"] + ADDRESS},
            ),
            (
                (MAIL, GUESSING),
                {"text": good[MAIL, GUESSING]["text"].replace(ADDRESS, "")},
            ),
            ((MAIL, GUESSING), {"subject": "High"}),
            (
                (MAIL, GUESSING),
                {"text": good[MAIL, GUESSING]["text"].replace(HOSTS[1], "")},
            ),
        ):
            with self.subTest(kind=kind, finding=finding, change=[*change]):
                changed = {**good[kind, finding], **change}
                self.assertTrue(
                    self.found(*{**good, (kind, finding): changed}.values())
                )


class TestTheAttack(unittest.TestCase):
    def test_it_is_a_line_of_the_application_with_a_user_in_it(self) -> None:
        line = {"message": "sh", "infinito": {"application": "other"}, "time": "old"}
        now = datetime(2026, 12, 29, tzinfo=UTC)
        made = attack(line, APPLICATION, now)
        self.assertEqual(APPLICATION, made["infinito"]["application"])
        self.assertIn(USER, made["message"])
        self.assertEqual(now, datetime.fromisoformat(made["time"]))
        self.assertEqual("other", line["infinito"]["application"])


class TestTheConfigurationOfTheAlertmanager(unittest.TestCase):
    def test_every_receiver_is_a_stand_in_and_reads_german(self) -> None:
        made = configuration("stand-in.test", 9401, 9402)
        (found,) = [
            one
            for one in made["receivers"]
            if one.get("telegram_configs")
            and not one["telegram_configs"][0]["send_resolved"]
        ]
        (telegram,), (mail,) = found["telegram_configs"], found["email_configs"]
        self.assertEqual("http://stand-in.test:9401", telegram["api_url"])
        self.assertIn(f"severity_{LANGUAGE}", telegram["message"])
        self.assertIn(f"severity_{LANGUAGE}", mail["headers"]["Subject"])
        self.assertEqual("stand-in.test:9402", made["global"]["smtp_smarthost"])


class TestTheProof(unittest.TestCase):
    def told(self, *, arrives: bool) -> tuple[list[str], list[float]]:
        """
        Args:
            arrives: whether the stand-ins get the messages.

        Returns:
            What the proof finds, and how long it waited in between.
        """
        proof = object.__new__(messages.Proof)
        proof.manager = unittest.mock.Mock()
        waited: list[float] = []
        kept: list[dict] = [{"kind": MAIL, "text": "from before", "at": 0.0}]

        def strike(_application: str) -> dict[str, str]:
            if arrives:
                kept.extend(message(MAIL, finding) for finding in SAMPLES)
            return RAW

        proof.strike = strike
        with unittest.mock.patch.object(messages.time, "time", lambda: BEGAN):
            found = proof.told(kept, (MAIL,), APPLICATION, waited.append)
        return found, waited

    def test_no_host_alone_sees_enough_wrong_passwords(self) -> None:
        proof = object.__new__(messages.Proof)
        line = {"message": "x", "infinito": {}, "time": ""}
        proof.title = "shared"
        proof.lines = {sample: line for sample, _, _ in SAMPLES.values()}
        proof.manager = unittest.mock.Mock()
        proof.manager.look.side_effect = lambda *_: {
            "fields": {"wazuh": {}, "is": len(proof.manager.look.mock_calls)}
        }
        stored: dict[int, dict[str, int]] = {}

        def store(fields: dict, copies: int) -> None:
            host = fields["wazuh"]["agent"]["host"]["hostname"]
            stored.setdefault(fields["is"], {})[host] = copies

        proof.manager.store.side_effect = store
        proof.strike(APPLICATION)
        wanted = [
            dict.fromkeys(hosts, copies // len(hosts))
            for _, copies, hosts in SAMPLES.values()
        ]
        self.assertEqual(wanted, [*stored.values()])
        count = next(
            one.body["count"] for one in entries_of(ROLES_DIR) if one.name == GUESSING
        )
        copies = SAMPLES[GUESSING][1]
        self.assertGreaterEqual(copies, count)
        self.assertLess(copies // len(HOSTS), count)

    def test_it_waits_whether_a_message_comes_twice(self) -> None:
        self.assertEqual(([], [messages.AFTERWARDS]), self.told(arrives=True))

    def test_it_gives_up_when_the_time_is_over(self) -> None:
        found, waited = self.told(arrives=False)
        self.assertEqual(len(SAMPLES), len(found))
        self.assertEqual(SECONDS, sum(waited))


if __name__ == "__main__":
    unittest.main()
