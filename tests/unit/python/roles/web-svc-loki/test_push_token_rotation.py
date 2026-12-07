"""A push token rotation never answers a host collector 401, and stays bounded."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar
from jinja2 import Environment, FunctionLoader, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.install.interpreters import LUA_INTERPRETER
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles" / "web-svc-loki"
CORE = ROLE / "tasks" / "00_core.yml"
RETIRE = ROLE / "tasks" / "utils" / "rotation" / "retire.yml"
VHOST = ROLE / "templates" / "proxy.conf.j2"
SERVER_STAGE = PROJECT_ROOT / "tasks" / "stages" / "02_server.yml"
FACT = "loki_retired_push_digests"
COLLECTOR = "sys-svc-log-collector"
RETIRE_INCLUDE = ("web-svc-loki", "utils/rotation/retire.yml")
TENANT = "tenant"
GRACE = 1800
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

filter_loader.add_directory(str(ROLE / "filter_plugins"))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


OLD = _digest("token-of-pass-one")
NEW = _digest("token-of-pass-two")
OTHER = _digest("token-nobody-deployed")


def _render(template: str, **variables):
    """Render one Ansible expression.

    Args:
        template: the Jinja source, as a task or vars file holds it.
        variables: the host variables it reads.
    """
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _module(task: dict, name: str):
    return task.get(f"ansible.builtin.{name}", task.get(name))


def _fact(path, **variables) -> dict[str, int]:
    """The carried digests the set_fact task of a task file assigns.

    Args:
        path: the task file.
        variables: the host variables its expression reads.
    """
    for task in load_yaml_any(str(path)):
        spec = _module(task, "set_fact")
        if isinstance(spec, dict) and FACT in spec:
            value = spec[FACT]
            return dict(
                _render(value, **variables) if isinstance(value, str) else value
            )
    raise AssertionError(f"{path} sets no {FACT}")


def _carried(vhost: str | None, current: str, *, leaked: bool):
    """The digests the preload keeps accepting next to the current one.

    Args:
        vhost: the vhost an earlier deploy left, None on a first deploy.
        current: the digest of the push token this deploy presents.
        leaked: the rotation answers a leak.
    """
    register = (
        {"content": base64.b64encode(vhost.encode()).decode()}
        if vhost is not None
        else {"skipped": True, "changed": False}
    )
    return _fact(
        CORE,
        loki_vhost_deployed=register,
        LOKI_PUSH_TOKEN_SHA256=current,
        LOKI_PUSH_TOKEN_GRACE=GRACE,
        CREDENTIALS_LEAKED=leaked,
    )


def _vhost(current: str, retired: dict[str, int]) -> str:
    """The gateway vhost the role renders.

    Args:
        current: the digest of the current push token.
        retired: the carried digests with their expiry.
    """
    env = Environment(
        loader=FunctionLoader(
            lambda name: read_text(str(VHOST)) if name == VHOST.name else ""
        ),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.globals["lookup"] = lambda *_args, **_kwargs: ""
    return env.get_template(VHOST.name).render(
        domain="loki.example.test",
        application_id="web-svc-loki",
        webserver_client_max_body_size="16m",
        LOKI_PUSH_PATH="/loki/api/v1/push",
        LOKI_TENANT=TENANT,
        LOKI_GATEWAY_LOCAL_PORT=3311,
        LOKI_GATEWAY_INTERNAL_PORT=3500,
        LOKI_PUSH_TOKEN_SHA256=current,
        **{FACT: retired},
    )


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


def _when(task: dict) -> str:
    when = task.get("when", [])
    conditions = when if isinstance(when, list) else [when]
    return "{{ " + " and ".join(f"({c})" for c in conditions or ["true"]) + " }}"


def _server_stage_order() -> tuple[int, int, dict]:
    collector = retire = None
    retire_task: dict = {}
    for index, task in enumerate(load_yaml_any(str(SERVER_STAGE))):
        if COLLECTOR in (task.get("loop") or []):
            collector = index
        spec = _module(task, "include_role") or {}
        if (spec.get("name"), spec.get("tasks_from")) == RETIRE_INCLUDE:
            retire, retire_task = index, task
    if collector is None or retire is None:
        raise AssertionError("the server stage redeploys no collector or no retire")
    return collector, retire, retire_task


class TestPushTokenRotation(unittest.TestCase):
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

    def test_the_replaced_token_expiry_is_epoch_seconds_east_of_utc(self):
        self.addCleanup(time.tzset)
        with unittest.mock.patch.dict(os.environ, {"TZ": "Asia/Tokyo"}):
            time.tzset()
            before = int(time.time())
            expiry = _carried(_vhost(OLD, {}), NEW, leaked=False)[OLD]
            after = int(time.time())
        self.assertGreaterEqual(expiry, before + GRACE)
        self.assertLessEqual(expiry, after + GRACE)

    def test_a_later_deploy_keeps_the_original_expiry(self):
        pending = _vhost(NEW, {OLD: self.now + 120})
        self.assertEqual({OLD: self.now + 120}, _carried(pending, NEW, leaked=False))

    def test_a_later_deploy_drops_an_expired_token(self):
        expired = _vhost(NEW, {OLD: self.now - 1})
        self.assertEqual({}, _carried(expired, NEW, leaked=False))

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

    def test_an_unchanged_token_carries_nothing(self):
        self.assertEqual({}, _carried(_vhost(NEW, {}), NEW, leaked=False))

    def test_a_first_deploy_accepts_only_the_current_token(self):
        first = _vhost(NEW, _carried(None, NEW, leaked=False))
        self.assertEqual(401, _status(first, OLD, self.now))
        self.assertEqual(200, _status(first, NEW, self.now))

    def test_the_retire_runs_only_after_every_collector_redeployed(self):
        collector, retire, task = _server_stage_order()
        self.assertLess(collector, retire)
        self.assertTrue(_render(_when(task), **{FACT: {OLD: self.now}}))
        self.assertFalse(_render(_when(task), **{FACT: {}}))
        self.assertFalse(_render(_when(task)))


if __name__ == "__main__":
    unittest.main()
