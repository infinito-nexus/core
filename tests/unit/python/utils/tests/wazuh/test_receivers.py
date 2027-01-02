# covers: utils/tests/wazuh/receivers.py
from __future__ import annotations

import http.client
import json
import smtplib
import time
import unittest
import unittest.mock
from email.message import EmailMessage

from utils.tests.wazuh import receivers
from utils.tests.wazuh.receivers import MAIL, TELEGRAM

LOCAL = "127.0.0.1"
TEXT = "Hoch: jemand öffnete eine Shell\n.\nEnde"


class TestTheStandInsKeepWhatTheyAreSent(unittest.TestCase):
    def setUp(self) -> None:
        servers = []
        for owner, name in (
            (receivers.http.server, "ThreadingHTTPServer"),
            (receivers.socketserver, "ThreadingTCPServer"),
        ):
            made = getattr(owner, name)

            def kept(*given, made=made):
                servers.append(made(*given))
                return servers[-1]

            patched = unittest.mock.patch.object(owner, name, kept)
            patched.start()
            self.addCleanup(patched.stop)
        opened = receivers.receivers(LOCAL, 0, 0)
        self.kept = opened.__enter__()
        self.addCleanup(opened.__exit__, None, None, None)
        self.telegram, self.mail = (one.server_address[1] for one in servers)

    def test_a_telegram_message_is_answered_and_kept(self) -> None:
        connection = http.client.HTTPConnection(LOCAL, self.telegram, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/bot1/sendMessage", json.dumps({"text": TEXT}))
        self.assertTrue(json.load(connection.getresponse())["ok"])
        (one,) = self.kept
        self.assertEqual((TELEGRAM, TEXT), (one["kind"], one["text"]))
        self.assertLessEqual(one["at"], time.time())

    def test_a_mail_is_read_with_its_subject(self) -> None:
        sent = EmailMessage()
        sent["From"], sent["To"] = "a@mail.test", "b@mail.test"
        sent["Subject"] = "[Hoch] geöffnet"
        sent.set_content(TEXT)
        with smtplib.SMTP(LOCAL, self.mail, timeout=10) as server:
            server.send_message(sent)
        (one,) = self.kept
        self.assertEqual((MAIL, "b@mail.test"), (one["kind"], one["to"]))
        self.assertEqual("[Hoch] geöffnet", one["subject"])
        self.assertEqual(TEXT, one["text"].strip())


if __name__ == "__main__":
    unittest.main()
