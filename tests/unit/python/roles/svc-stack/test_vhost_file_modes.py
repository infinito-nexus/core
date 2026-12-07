from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import stat
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.module_utils.testing import patch_module_args
from jinja2 import Environment, select_autoescape

from plugins.lookup.nginx import LookupModule as NginxLookup
from utils.cache.files import PROJECT_ROOT, iter_project_files_with_content
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

ROLES = PROJECT_ROOT / "roles"
VHOST = ROLES / "svc-stack" / "tasks" / "proxy" / "vhost.yml"
DOMAIN_TASKS = ROLES / "svc-stack" / "tasks" / "proxy" / "domain.yml"
REDIRECT = ROLES / "web-opt-rdr-domains" / ROLE_FILE_TASKS_MAIN
WRITER = "stack_host_contents"
SERVERS_MARKERS = ("files.domain", "configuration.servers")
DOMAIN = "app.example"
ENV = Environment(autoescape=select_autoescape(default_for_string=False))
ENV.filters["bool"] = bool


def _load_writer_module():
    spec = importlib.util.spec_from_file_location(
        "library_stack_host_contents_modes",
        str(PROJECT_ROOT / "library" / "stack_host_contents.py"),
    )
    if spec is None or spec.loader is None:
        raise ImportError("stack_host_contents module not loadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_WRITER = _load_writer_module()


def _walk(tasks):
    for task in tasks or []:
        yield task
        for key in ("block", "rescue", "always"):
            yield from _walk(task.get(key))


def _named(path, prefix):
    return next(
        task
        for task in _walk(load_yaml_any(str(path)))
        if str(task.get("name", "")).startswith(prefix)
    )


def _value(expression, variables):
    text = " ".join(str(expression).split())
    if not text.startswith("{{"):
        return text
    return ENV.compile_expression(text.removeprefix("{{").removesuffix("}}"))(
        **variables
    )


def _role_tasks():
    for name, _content in sorted(
        iter_project_files_with_content(extensions=(".yml",), exclude_tests=True)
    ):
        path = Path(name)
        if path.is_relative_to(ROLES) and "tasks" in path.parts:
            yield path, list(_walk(load_yaml_any(str(path))))


class _StackHost:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.nginx = NginxLookup()
        self.nginx._loader = mock.MagicMock()

    def volume(self, applications, app_id, key, **_kwargs):
        return str(self.root / key.split(".")[1])

    def loader(self, name, *args, **kwargs):
        if name == "applications":
            return mock.MagicMock(run=lambda *_a, **_k: [{}])
        return mock.MagicMock(run=lambda *_a, **_k: ["https"])

    def lookup(self, name, *terms, **kwargs):
        if name == "nginx":
            return self.nginx.run(list(terms), variables={}, **kwargs)[0]
        if name == "tls":
            return {"enabled": True, "mode": "self_signed"}[terms[1]]
        if name == "path_absolute":
            return terms[0]
        return f"# {name} {terms[0]}\n"


class TestEveryServersConfigIsRootOnly(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.host = _StackHost(Path(self._tmp.name))
        for target, kwargs in (
            ("plugins.lookup.nginx.get", {"side_effect": self.host.volume}),
            ("plugins.lookup.nginx.get_canonical_volumes", {"return_value": {}}),
        ):
            mock.patch(target, **kwargs).start()
        loader = mock.patch("plugins.lookup.nginx.lookup_loader").start()
        loader.get.side_effect = self.host.loader
        self.addCleanup(mock.patch.stopall)
        self.servers = Path(
            self.host.lookup("nginx", "directories.configuration.servers")
        )
        self.lua = Path(self.host.lookup("nginx", "directories.configuration.lua"))
        for directory in (self.servers / "http", self.servers / "https", self.lua):
            directory.mkdir(parents=True)

    def _deploy(self, files, mode):
        output = io.StringIO()
        with (
            patch_module_args({"files": files, "mode": mode, "diff_paths": []}),
            contextlib.redirect_stdout(output),
            contextlib.suppress(SystemExit),
        ):
            _WRITER.main()
        result = json.loads(output.getvalue())
        self.assertNotIn("failed", result, result)
        return [Path(entry["path"]) for entry in files]

    def _assert_modes(self, written):
        self.assertTrue(any(path.is_relative_to(self.servers) for path in written))
        for path in written:
            mode = stat.S_IMODE(path.stat().st_mode)
            with self.subTest(path=str(path.relative_to(self.host.root))):
                if path.is_relative_to(self.servers):
                    self.assertEqual(mode & stat.S_IRWXO, 0, oct(mode))
                else:
                    self.assertTrue(path.is_relative_to(self.lua))
                    self.assertTrue(mode & stat.S_IROTH, oct(mode))

    def test_every_servers_writer_is_exercised_here(self):
        writers = set()
        other_writers = []
        for path, tasks in _role_tasks():
            for task in tasks:
                if WRITER in task:
                    writers.add(path)
                dests = [
                    str(args.get("dest", ""))
                    for args in task.values()
                    if isinstance(args, dict)
                ]
                if any(m in dest for dest in dests for m in SERVERS_MARKERS):
                    other_writers.append(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(writers, {VHOST, REDIRECT})
        self.assertEqual(other_writers, [])

    def test_the_vhost_write_hides_its_configs_and_keeps_the_lua_worker_readable(self):
        deploy = _named(VHOST, "🚀 Deploy NGINX config")[WRITER]
        frozen = next(
            task["vars"]
            for task in _walk(load_yaml_any(str(DOMAIN_TASKS)))
            if "front_proxy_domain_conf_dst_resolved" in task.get("vars", {})
        )
        variables = {
            "lookup": self.host.lookup,
            "IS_STACK_HOST": True,
            "front_proxy_domain": DOMAIN,
            "front_proxy_application_id": "web-app-example",
            "front_proxy_template_src": "proxy.conf.j2",
            "front_proxy_render_vars": {},
        }
        variables["front_proxy_domain_conf_dst_resolved"] = _value(
            frozen["front_proxy_domain_conf_dst_resolved"], variables
        )
        files = _value(deploy["files"], variables)
        self.assertEqual(len(files), 3)
        self._assert_modes(self._deploy(files, _value(deploy["mode"], variables)))

    def test_the_redirect_write_hides_its_configs(self):
        source = _named(REDIRECT, "🧩 Resolve the tls state")["vars"]["redirect_source"]
        deploy = _named(REDIRECT, "🌐 Deploy the NGINX redirect")[WRITER]
        variables = {
            "lookup": self.host.lookup,
            "item": {"source": DOMAIN, "target": "https://target.example"},
            "redirect_source_tls": True,
        }
        files = _value(source["files"], variables)
        self.assertEqual(len(files), 2)
        self._assert_modes(self._deploy(files, _value(deploy["mode"], variables)))


if __name__ == "__main__":
    unittest.main()
