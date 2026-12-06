from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path

from ansible.module_utils.testing import patch_module_args
from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

VHOST_TASKS = PROJECT_ROOT / "roles/svc-stack/tasks/proxy/vhost.yml"
MODULE_PATH = PROJECT_ROOT / "library" / "stack_host_contents.py"
DOMAIN = "app.example.org"
DOMAIN_TEMPLATE = "proxy.conf.j2"


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "library_stack_host_contents_vhost_modes", str(MODULE_PATH)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


class TestTheVhostWriteKeepsTheDomainConfRootOnly(unittest.TestCase):
    def setUp(self) -> None:
        self.args = next(
            task for task in load_yaml_any(VHOST_TASKS) if "stack_host_contents" in task
        )["stack_host_contents"]
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for directory in ("lua", "http", "https"):
            (self.root / directory).mkdir()
        self.env = NativeEnvironment(undefined=StrictUndefined)
        self.env.filters.update(CoreFilters().filters())
        self.module = _load_module()

    def _lookup(self, tls: bool):
        def lookup(name, *terms, **kwargs):
            if name == "nginx" and terms[0] == "files.lua":
                return str(self.root / "lua" / f"{terms[1]}.lua")
            if name == "nginx" and terms[0] == "files.domain":
                return str(self.root / kwargs["protocol"] / f"{terms[1]}.conf")
            if name == "tls":
                return tls
            if name == "path_absolute":
                return terms[0]
            if name in ("template", "template_shallow"):
                return f"{Path(terms[0]).name}\n"
            raise AssertionError(f"unexpected lookup {name}{terms}")

        return lookup

    def _deploy(self, tls: bool) -> dict[str, Path]:
        """Args:
            tls: whether the vhost serves TLS, which adds the http redirect.

        Returns:
            the written paths keyed by the template each one was rendered from.
        """
        protocol = "https" if tls else "http"
        variables = {
            "lookup": self._lookup(tls),
            "IS_STACK_HOST": True,
            "front_proxy_domain": DOMAIN,
            "front_proxy_application_id": "web-app-example",
            "front_proxy_domain_conf_dst_resolved": str(
                self.root / protocol / f"{DOMAIN}.conf"
            ),
            "front_proxy_template_src": DOMAIN_TEMPLATE,
            "front_proxy_render_vars": {},
        }
        files = self.env.from_string(self.args["files"]).render(**variables)
        output = io.StringIO()
        with (
            patch_module_args(
                {"files": files, "mode": self.args["mode"], "diff_paths": []}
            ),
            contextlib.redirect_stdout(output),
            contextlib.suppress(SystemExit),
        ):
            self.module.main()
        result = json.loads(output.getvalue())
        self.assertNotIn("failed", result, result)
        return {entry["content"].strip(): Path(entry["path"]) for entry in files}

    @staticmethod
    def _mode(path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    def test_the_domain_conf_is_closed_to_group_and_others(self) -> None:
        for tls in (True, False):
            with self.subTest(tls=tls):
                written = self._deploy(tls)
                self.assertEqual(self._mode(written[DOMAIN_TEMPLATE]) & 0o077, 0)

    def test_the_worker_read_lua_and_the_redirect_stay_world_readable(self) -> None:
        written = self._deploy(tls=True)
        for template in ("body_filter.lua.j2", "http.conf.j2"):
            with self.subTest(template=template):
                self.assertTrue(self._mode(written[template]) & stat.S_IROTH)

    def test_a_domain_conf_left_world_readable_by_an_older_deploy_is_closed(
        self,
    ) -> None:
        stale = self.root / "https" / f"{DOMAIN}.conf"
        stale.write_text(f"{DOMAIN_TEMPLATE}\n", encoding="utf-8")
        stale.chmod(0o644)
        self._deploy(tls=True)
        self.assertEqual(self._mode(stale) & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
