from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.install.interpreters import LUA_INTERPRETER

unit = importlib.import_module(
    "tests.unit.python.roles.web-svc-loki.test_push_token_rotation"
)

ACCESS_BLOCK = re.compile(r"access_by_lua_block \{\n(?P<body>.*?)\n    \}\n", re.DOTALL)
HARNESS = """
local token, tenant, now, block = arg[1], arg[2], tonumber(arg[3]), arg[4]
ngx = {
  var = { http_authorization = "Bearer " .. token, http_x_scope_orgid = tenant },
  HTTP_UNAUTHORIZED = 401,
  HTTP_FORBIDDEN = 403,
  time = function() return now end,
  exit = function(status) error({ status = status }) end,
}
package.preload["resty.sha256"] = function()
  return { new = function()
    local state = {}
    function state:update(value) self.value = value end
    function state:final() return self.value end
    return state
  end }
end
package.preload["resty.string"] = function()
  return { to_hex = function(value) return value end }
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
FACT = unit.FACT
GRACE = unit.GRACE
NEW = unit.NEW
OLD = unit.OLD
OTHER = unit.OTHER
RETIRE = unit.RETIRE
TENANT = unit.TENANT
_carried = unit._carried
_fact = unit._fact
_vhost = unit._vhost


def _status(vhost: str, digest: str, at: int) -> int:
    """The status the gateway answers a push with.

    Args:
        vhost: the rendered vhost.
        digest: the digest of the bearer token the collector presents.
        at: the epoch second the push arrives.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the gateway's access block")
    block = ACCESS_BLOCK.search(vhost)
    if block is None:
        raise AssertionError("the vhost holds no access_by_lua_block")
    with tempfile.TemporaryDirectory() as work:
        Path(work, "harness.lua").write_text(HARNESS)
        Path(work, "block.lua").write_text(block.group("body"))
        result = subprocess.run(
            [
                interpreter,
                str(Path(work, "harness.lua")),
                digest,
                TENANT,
                str(at),
                str(Path(work, "block.lua")),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the access block failed: {result.stderr}")
    return int(result.stdout)


class TestPushTokenRotationGateway(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.rotated = _vhost(NEW, _carried(_vhost(OLD, {}), NEW, leaked=False))

    def test_the_rotated_gateway_accepts_both_tokens_and_no_other(self):
        self.assertEqual(200, _status(self.rotated, OLD, self.now))
        self.assertEqual(200, _status(self.rotated, NEW, self.now))
        self.assertEqual(401, _status(self.rotated, OTHER, self.now))

    def test_the_replaced_token_expires_even_without_a_retire(self):
        self.assertEqual(401, _status(self.rotated, OLD, self.now + GRACE + 60))
        self.assertEqual(200, _status(self.rotated, NEW, self.now + GRACE + 60))

    def test_the_retire_leaves_only_the_current_token_accepted(self):
        carried = _carried(_vhost(OLD, {}), NEW, leaked=False)
        retired = _vhost(NEW, _fact(RETIRE, **{FACT: carried}))
        self.assertEqual(401, _status(retired, OLD, self.now))
        self.assertEqual(200, _status(retired, NEW, self.now))
        self.assertEqual({}, _carried(retired, NEW, leaked=False))

    def test_a_leaked_rotation_accepts_only_the_new_token_at_once(self):
        leaked = _vhost(NEW, _carried(_vhost(OLD, {}), NEW, leaked=True))
        self.assertEqual(401, _status(leaked, OLD, self.now))
        self.assertEqual(200, _status(leaked, NEW, self.now))

    def test_a_first_deploy_accepts_only_the_current_token(self):
        first = _vhost(NEW, _carried(None, NEW, leaked=False))
        self.assertEqual(401, _status(first, OLD, self.now))
        self.assertEqual(200, _status(first, NEW, self.now))


if __name__ == "__main__":
    unittest.main()
