# covers: roles/web-app-friendica/templates/nginx/page_argument.conf.j2
# covers: roles/web-app-friendica/meta/server.yml
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.install.interpreters import LUA_INTERPRETER
from utils.roles.mapping import ROLE_FILE_META_SERVER

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-friendica"
GUARD = re.compile(r"access_by_lua_block \{\n(?P<body>.*)\n\}", re.DOTALL)
HARNESS = """
local arguments = {}
for index = 3, #arg do arguments[arg[index]] = "login" end
ngx = {
  HTTP_FORBIDDEN = 403,
  exit = function(status) error({ status = status }) end,
  req = { get_uri_args = function()
    if arg[2] == "cut" then return arguments, "truncated" end
    return arguments
  end },
}
local ok, err = pcall(dofile, arg[1])
if ok then
  io.write("200")
elseif type(err) == "table" then
  io.write(tostring(err.status))
else
  io.stderr:write(tostring(err))
  os.exit(1)
end
"""


def status(names: list[str], read: str) -> int:
    """
    Args:
        names: the decoded names of the query arguments.
        read: "cut" when the query holds more arguments than nginx reads, else "whole".

    Returns:
        The status the guard answers with, 200 when it lets the request pass.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the guard")
    template = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVER))["vhosts"][
        "default"
    ]["location_extra_template"]
    guard = GUARD.search(read_text(str(ROLE_DIR / "templates" / template)))
    if guard is None:
        raise AssertionError("the location holds no guard")
    with tempfile.TemporaryDirectory() as work:
        harness, block = Path(work, "harness.lua"), Path(work, "block.lua")
        harness.write_text(HARNESS)
        block.write_text(guard["body"])
        result = subprocess.run(
            [interpreter, str(harness), str(block), read, *names],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the guard failed: {result.stderr}")
    return int(result.stdout)


class TestPageArgument(unittest.TestCase):
    def test_a_query_that_names_a_page_is_refused(self) -> None:
        for name in ("pagename", " pagename", "/pagename", "pagename[]", "pagename[a]"):
            with self.subTest(name=name):
                self.assertEqual(403, status(["page", name], "whole"))

    def test_every_other_query_passes(self) -> None:
        for names in ([], ["page"], ["pagenames"], ["xpagename"], ["q", "limit"]):
            with self.subTest(names=names):
                self.assertEqual(200, status(names, "whole"))

    def test_a_query_too_long_to_read_is_refused(self) -> None:
        self.assertEqual(403, status(["page"], "cut"))


if __name__ == "__main__":
    unittest.main()
