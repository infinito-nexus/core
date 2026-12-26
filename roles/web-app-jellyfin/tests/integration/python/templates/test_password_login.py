# covers: roles/web-app-jellyfin/templates/nginx/password_login.conf.j2
from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.install.interpreters import LUA_INTERPRETER

unit = importlib.import_module(
    "roles.web-app-jellyfin.tests.unit.python.templates.test_password_login"
)

GUARD = re.compile(r"access_by_lua_block \{\n(?P<body>.*?)\n  \}\n", re.DOTALL)
HARNESS = """
local method, form, block = arg[1], arg[2], arg[3]
local null = setmetatable({}, { __tostring = function() return "null" end })
ngx = {
  HTTP_UNAUTHORIZED = 401,
  exit = function(status) error({ status = status }) end,
  req = {
    get_method = function() return method end,
    read_body = function() end,
    get_body_data = function() return form end,
  },
}
package.preload["cjson.safe"] = function()
  return { decode = function(text)
    local chunk = loadstring("local null = ...; return " .. text)
    if chunk then return chunk(null) end
  end }
end
local ok, err = pcall(dofile, block)
if ok then
  io.write("200")
elseif type(err) == "table" then
  io.write(tostring(err.status))
else
  io.stderr:write(tostring(err))
  os.exit(1)
end
"""


def status(form: str, method: str) -> int:
    """
    Args:
        form: the decoded body of the sign-in as a Lua value; no value stands for a body that is no JSON.
        method: the request method.

    Returns:
        The status the guard answers with, 200 when it lets the request pass.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the guard")
    guard = GUARD.search(unit.body_for("/Users/AuthenticateByName") or "")
    if guard is None:
        raise AssertionError("the sign-in location holds no guard")
    with tempfile.TemporaryDirectory() as work:
        harness, block = Path(work, "harness.lua"), Path(work, "block.lua")
        harness.write_text(HARNESS)
        block.write_text(guard["body"])
        result = subprocess.run(
            [interpreter, str(harness), method, form, str(block)],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the guard failed: {result.stderr}")
    return int(result.stdout)


class TestPasswordSignInGuard(unittest.TestCase):
    def test_a_password_passes(self) -> None:
        for form in (
            '{ Username = "biber", Pw = "secret" }',
            '{ username = "biber", pw = "secret" }',
        ):
            with self.subTest(form=form):
                self.assertEqual(200, status(form, "POST"))

    def test_a_sign_in_without_a_password_is_refused(self) -> None:
        for form in (
            '{ Username = "biber", Pw = "" }',
            '{ Username = "biber", Pw = null }',
            '{ Username = "biber", Pw = 0 }',
            '{ Username = "biber", Pw = "x", pw = "" }',
            '{ Username = "biber" }',
            "{}",
            '"biber"',
            "",
            "no json",
        ):
            with self.subTest(form=form):
                self.assertEqual(401, status(form, "POST"))

    def test_the_question_of_a_browser_before_the_sign_in_passes(self) -> None:
        self.assertEqual(200, status("", "OPTIONS"))


if __name__ == "__main__":
    unittest.main()
