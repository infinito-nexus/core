# covers: roles/svc-db-postgres/** roles/svc-db-postgres/tests/unit/*/**

from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-db-postgres"
CONSUMER = "web-app-demo"


def _statements_after_connect(sql: str) -> list[str]:
    """Args:
        sql: a provisioning script.

    Returns:
        Its statements from the first one that runs inside the application's
        database on, comments dropped and whitespace collapsed.
    """
    body = re.split(r"^\\connect .*$", sql, maxsplit=1, flags=re.MULTILINE)[1]
    plain = re.sub(r"--.*$", "", body, flags=re.MULTILINE)
    parts = re.split(r";|\\gexec", plain)
    return [" ".join(part.split()) for part in parts if part.strip()]


def _ha_statements() -> list[str]:
    env = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return _statements_after_connect(
        env.get_template("sql/provision.sql.j2").render(
            **dict.fromkeys(
                ("database_name", "database_username", "database_password"), "demo"
            ),
            database_consumer_id=CONSUMER,
            lookup=lambda *_: {CONSUMER: ["pg_trgm", "vector"]},
        )
    )


class TestProvisionHa(unittest.TestCase):
    def test_the_ha_form_enters_the_database_like_the_standalone_form(self) -> None:
        standalone = _statements_after_connect(
            read_text(str(ROLE / "files" / "sql" / "provision.sql"))
        )
        self.assertEqual(standalone[0], _ha_statements()[0])

    def test_every_extension_goes_to_the_schema_the_standalone_form_names(self) -> None:
        created = [
            re.fullmatch(r'CREATE EXTENSION IF NOT EXISTS "(\w+)" (.*)', statement)
            for statement in _ha_statements()
            if statement.startswith("CREATE EXTENSION")
        ]
        self.assertEqual(
            {"pg_trgm": "WITH SCHEMA public", "vector": "WITH SCHEMA public"},
            {match[1]: match[2] for match in created if match},
        )


if __name__ == "__main__":
    unittest.main()
