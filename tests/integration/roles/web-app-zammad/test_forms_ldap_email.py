from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-zammad"
LDAP_SQL = ROLE / "files" / "sql" / "select" / "ldap-source.sql"
EMAIL_SQL = ROLE / "files" / "sql" / "select" / "email-channel.sql"
SECRET = "not-in-the-report"
SQL_PATTERN = re.compile(r"regexp_match\(([a-z.]+), '((?:[^']|'')*)'\)")
DUMP = """
require "json"
require "yaml"
puts({
  "ldap" => {"host" => "ldap.example", "port" => 389, "bind_pw" => ARGV[0],
             "user_attributes" => {"host" => "x", "port" => "y"}}.to_yaml,
  "email" => {
    "inbound" => {"adapter" => "imap", "options" => {
      "host" => "imap.example", "port" => 143, "password" => ARGV[0]}},
    "outbound" => {"adapter" => "smtp", "options" => {
      "host" => "smtp.example", "port" => 587, "password" => ARGV[0]}},
  }.to_yaml,
}.to_json)
"""


def _patterns(sql) -> dict[str, list[re.Pattern]]:
    found: dict[str, list[re.Pattern]] = {}
    for column, pattern in SQL_PATTERN.findall(read_text(str(sql))):
        found.setdefault(column, []).append(re.compile(pattern.replace("''", "'")))
    return found


def _first(pattern: re.Pattern, text: str) -> str | None:
    match = pattern.search(text)
    return match.group(1) if match else None


@unittest.skipIf(shutil.which("ruby") is None, "ruby is not installed")
class TestTheReadsParseTheRailsStoreYaml(unittest.TestCase):
    def setUp(self) -> None:
        result = subprocess.run(
            ["ruby", "-e", DUMP, SECRET],
            capture_output=True,
            text=True,
            check=True,
        )
        self.stored = json.loads(result.stdout)

    def test_the_ldap_read_takes_the_top_level_host_and_port(self) -> None:
        patterns = _patterns(LDAP_SQL)["latest.preferences"]
        found = [_first(pattern, self.stored["ldap"]) for pattern in patterns]
        self.assertEqual(["ldap.example", "389"], found)

    def test_the_email_read_takes_host_and_port_per_direction(self) -> None:
        patterns = _patterns(EMAIL_SQL)
        blocks = {
            direction: _first(pattern, self.stored["email"])
            for direction, pattern in zip(
                ("inbound", "outbound"), patterns["latest.options"], strict=True
            )
        }
        found = [
            _first(patterns["inbound.block"][0], blocks["inbound"]),
            _first(patterns["inbound.block"][1], blocks["inbound"]),
            _first(patterns["outbound.block"][0], blocks["outbound"]),
            _first(patterns["outbound.block"][1], blocks["outbound"]),
        ]
        self.assertEqual(["imap.example", "143", "smtp.example", "587"], found)
        self.assertNotIn(SECRET, " ".join(found))


if __name__ == "__main__":
    unittest.main()
