# covers: roles/sys-svc-wazuh-agent/files/python/relay.py roles/sys-svc-wazuh-agent/meta/services.yml roles/sys-ctl-hlth-container/files/python/redact.py group_vars/all/22_logging.yml roles/svc-*/meta/services.yml roles/web-app-n8n/meta/services.yml roles/web-app-seaweedfs/meta/services.yml roles/web-svc-*/meta/services.yml utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import unittest
from pathlib import Path

from tests.utils.wazuh.relay import NOW, PROXY, event, journal, load_relay, settings
from utils import PROJECT_ROOT
from utils.roles.applications.wazuh.monitoring import read_role

relay = load_relay()
WRITTEN = "Kuendigung"
FILE = f"/var/lib/data/mail/erika/{WRITTEN}.pdf"
QUOTED = f'{{"level":"error","error":"cannot work on \\"{WRITTEN}\\""}}'
LINES = {
    "svc-ai-agent-broker": f'{{"event": "agent_failed", "error": "{WRITTEN}"}}',
    "svc-ai-agent-orchestrator": f'{{"event": "channel_dispatch", "recipient": "{WRITTEN}"}}',
    "svc-ai-freellmapi": QUOTED,
    "svc-ai-jupyter": f"[E 2026-12-29 08:26:40 ServerApp] print('{WRITTEN}')",
    "svc-ai-libretranslate-engine": QUOTED,
    "svc-ai-ltengine": QUOTED,
    "svc-ai-nllb-engine": QUOTED,
    "svc-ai-s1": QUOTED,
    "svc-ai-searxng": f"2026-12-29 08:26:40 ERROR:searx.engines: no result for {WRITTEN}",
    "svc-ai-speech": QUOTED,
    "svc-ai-tika": f"INFO  [qtp-9] 08:26:40,123 TikaResource tika ({WRITTEN}.pdf)",
    "svc-bkp-local-2-device": f'file has vanished: "{FILE}"',
    "svc-bkp-nfs-2-local": f'rsync: [sender] send_files failed to open "{FILE}"',
    "svc-bkp-remote-2-local": f'file has vanished: "{FILE}"',
    "svc-bkp-volume-2-local": f'file has vanished: "{FILE}"',
    "svc-db-elasticsearch": f'{{"level":"WARN","message":"Failed to parse query [{WRITTEN}]"}}',
    "svc-db-mariadb": f"Query (0x7f01): CALL store_note('{WRITTEN}')",
    "svc-db-openldap": f'conn=1003 op=1 SRCH base="ou=users" filter="(cn={WRITTEN})"',
    "svc-db-postgres": f"2026-12-29 08:26:40.123 UTC [77] 10.0.0.5 STATEMENT:  CALL store_post('{WRITTEN}')",
    "svc-db-qdrant": f"2026-12-29T08:26:40Z INFO storage: creating collection {WRITTEN}",
    "svc-db-rabbitmq": f"2026-12-29 08:26:40 [error] <0.1.0> payload: <<{WRITTEN}>>",
    "svc-db-redis": f"7:M 29 Dec 2026 08:26:40.123 # argv[2]: '{WRITTEN}'",
    "svc-db-typesense": f"I20261229 08:26:40.123 7 SLOW SEARCH: 1204 ms, q={WRITTEN}",
    "svc-storage-nfs-server": f"nfs-ganesha-7[svc_1] vfs_open :FSAL :CRIT :{FILE}",
    "web-app-n8n": f"Error: the node cannot read '{WRITTEN}'",
    "web-app-seaweedfs": f'{{"level":"INFO","msg":"list /buckets/chat/{WRITTEN}.pdf"}}',
    "web-svc-collabora": f"wsd-00001 2026-12-29 08:26:40 [docbroker] ERR {WRITTEN}.odt",
    "web-svc-coturn": f"0: session 001: realm <example> user <1796971477:{WRITTEN}>",
    "web-svc-libretranslate": QUOTED,
    "web-svc-loki": f'level=warn msg="parse error" query="{{}} |= {WRITTEN}"',
    "web-svc-onlyoffice": f"[2026-12-29] [ERROR] nodeJS - cannot convert {WRITTEN}.docx",
    "web-svc-seaweedfs": f'{{"level":"ERROR","msg":"/buckets/chat/{WRITTEN}.pdf: EOF"}}',
    "web-svc-translate": QUOTED,
}
REFUSED = (
    "2026/12/29 08:26:40 [error] 7#7: *1 connect() failed (111: Connection refused) "
    "while connecting to upstream, client: 203.0.113.7, server: cloud.example, "
    f'request: "GET /files/{WRITTEN}.pdf HTTP/1.1", upstream: '
    f'"http://127.0.0.1:1/files/{WRITTEN}.pdf", host: "cloud.example"'
)


def declared(role: str) -> str:
    return read_role(PROJECT_ROOT / "roles" / role).contract.profile


class TestContentOfOtherRoles(unittest.TestCase):
    def payload(self, role: str, text: str) -> bytes | None:
        """
        Args:
            role: the shared service that writes the line.
            text: the line.

        Returns:
            What the agent sends of it with the profile the role declares.
        """
        chosen = relay.Filter(settings(Path("/tmp"), **{role: declared(role)}))
        return chosen.payload(chosen.read(journal(role, text), NOW))

    def test_what_somebody_wrote_in_an_app_stays_on_the_host(self) -> None:
        for role, line in LINES.items():
            with self.subTest(role=role):
                self.assertIn(WRITTEN, line)
                self.assertIsNone(self.payload(role, line))

    def test_the_front_proxy_names_no_file_of_an_app(self) -> None:
        sent = event(self.payload(PROXY, REFUSED))
        self.assertIn("server: cloud.example", sent["message"])
        self.assertNotIn(WRITTEN, sent["message"])


if __name__ == "__main__":
    unittest.main()
