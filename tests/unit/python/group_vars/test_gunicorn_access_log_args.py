import shlex
import unittest

from plugins.filter.dotenv import _quote_compose_style, _unquote_compose_style
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

ARGS = load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "04_webserver.yml"))[
    "GUNICORN_ACCESS_LOG_ARGS"
]


class TestGunicornAccessLogArgs(unittest.TestCase):
    def test_the_env_value_reaches_gunicorn_as_a_stdout_access_log_without_the_query(self):
        argv = shlex.split(_unquote_compose_style(_quote_compose_style(ARGS)))
        self.assertEqual(argv[:3], ["--access-logfile", "-", "--access-logformat"])
        log_format = argv[3]
        self.assertIn("%(U)s", log_format)
        for atom in ("%(r)s", "%(q)s", "%(f)s", "%({"):
            self.assertNotIn(atom, log_format)


if __name__ == "__main__":
    unittest.main()
