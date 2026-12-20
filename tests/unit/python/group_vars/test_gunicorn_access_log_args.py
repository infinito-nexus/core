import argparse
import shlex
import sys
import unittest
import uuid

from plugins.filter.dotenv import _quote_compose_style, _unquote_compose_style
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

ARGS = load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "04_webserver.yml"))[
    "GUNICORN_ACCESS_LOG_ARGS"
]


class _Atoms(dict):
    def __init__(self, secret, **atoms):
        super().__init__(**atoms)
        self.secret = secret

    def __missing__(self, key):
        return self.secret if key.startswith("{") else "-"


class TestGunicornAccessLogArgs(unittest.TestCase):
    def test_the_env_value_reaches_gunicorn_as_a_stdout_access_log_without_the_query(
        self,
    ):
        parser = argparse.ArgumentParser(exit_on_error=False)
        parser.add_argument("--access-logfile", required=True)
        parser.add_argument("--access-logformat", required=True)
        options = parser.parse_args(
            shlex.split(_unquote_compose_style(_quote_compose_style(ARGS)))
        )
        self.assertIs(argparse.FileType("w")(options.access_logfile), sys.stdout)

        secret = uuid.uuid4().hex
        path = f"/{uuid.uuid4().hex}"
        line = options.access_logformat % _Atoms(
            secret,
            h="203.0.113.9",
            t="[19/Dec/2026:10:00:00 +0000]",
            m="GET",
            U=path,
            s="200",
            b="5",
            r=f"GET {path}?token={secret} HTTP/1.1",
            q=f"token={secret}",
            f=f"https://referrer.test/?token={secret}",
        )
        self.assertIn(path, line)
        self.assertNotIn(secret, line)


if __name__ == "__main__":
    unittest.main()
