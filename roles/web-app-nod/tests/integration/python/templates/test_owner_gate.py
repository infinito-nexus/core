# covers: roles/web-app-nod/templates/nginx/** roles/web-app-nod/tests/unit/python/templates/nginx/** roles/web-app-nod/tests/integration/python/templates/** utils/install/interpreters.py
"""Runs the Lua block of the gate against requests of the owner and of others."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.install.interpreters import LUA_INTERPRETER

unit = importlib.import_module(
    "roles.web-app-nod.tests.unit.python.templates.nginx.test_gate"
)

ACCESS_BLOCK = re.compile(r"access_by_lua_block \{\n(?P<body>.*?)\n\}\n", re.DOTALL)
HARNESS = """
local account, claimed, block = arg[1], arg[2], arg[3]
local authorization = "Bearer from-the-browser"
ngx = {
  var = setmetatable(
    { authrequest_username = account },
    { __index = function() return claimed end }
  ),
  HTTP_FORBIDDEN = 403,
  exit = function(status) error({ status = status }) end,
  req = { set_header = function(name, value)
    if name:lower() == "authorization" then authorization = value end
  end },
}
local ok, err = pcall(dofile, block)
if ok then
  io.write("200 " .. authorization)
elseif type(err) == "table" then
  io.write(tostring(err.status) .. " " .. authorization)
else
  io.stderr:write(tostring(err))
  os.exit(1)
end
"""
OWNER = "biber"
REFUSED = (403, "Bearer from-the-browser")


def answer(owner: str, account: str) -> tuple[int, str]:
    """What the gate does with a request.

    Everything the browser can set claims to be the owner.

    Args:
        owner: account name of the one person Nod serves.
        account: account name the sign-in reports.

    Returns:
        The status, and the Authorization header the request ends with.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the block of the gate")
    block = ACCESS_BLOCK.search(unit.render("owner.conf.j2", owner, tls=True) + "\n")
    if block is None:
        raise AssertionError("the gate holds no access_by_lua_block")
    with tempfile.TemporaryDirectory() as work:
        harness, body = Path(work, "harness.lua"), Path(work, "block.lua")
        harness.write_text(HARNESS)
        body.write_text(block.group("body"))
        result = subprocess.run(
            [interpreter, str(harness), account, owner, str(body)],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the block of the gate failed: {result.stderr}")
    status, _, authorization = result.stdout.partition(" ")
    return int(status), authorization


class TestOwnerGate(unittest.TestCase):
    def test_the_owner_enters_with_the_token_of_nod(self) -> None:
        self.assertEqual(answer(OWNER, OWNER), (200, f"Bearer {unit.TOKEN}"))

    def test_everybody_else_is_refused_and_never_gets_the_token(self) -> None:
        for account in ("administrator", "", OWNER.upper(), f"{OWNER} ", f"{OWNER}2"):
            with self.subTest(account=account):
                self.assertEqual(answer(OWNER, account), REFUSED)

    def test_a_quote_in_a_name_opens_nothing(self) -> None:
        for name in ('x" or true or "', "x\\", "jürgen"):
            with self.subTest(name=json.dumps(name)):
                self.assertEqual(answer(name, name)[0], 200)
                self.assertEqual(answer(name, "administrator"), REFUSED)


if __name__ == "__main__":
    unittest.main()
