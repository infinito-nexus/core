# covers: ansible.cfg plugins/lookup/** utils/**
"""A lookup that is asked about one application reads no other one."""

from __future__ import annotations

import importlib
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from tests.utils.recording_applications import RecordingApplications

NAMED = "web-app-demo"
CONFIG = {
    "services": {
        "demo": {
            "name": "demo",
            "image": "example/demo",
            "version": "1",
            "container": "demo",
            "mem_limit": "2g",
            "ports": {"local": {"http": 8000}, "internal": {"http": 80}},
            "gpu": {"enabled": False},
        },
    },
    "volumes": {"data": {"name": "demo_data", "mounts": []}},
    "networks": {},
}
VARIABLES = {
    "application_id": NAMED,
    "group_names": [NAMED, "web-app-prometheus"],
    "groups": {NAMED: ["localhost"]},
    "inventory_hostname": "localhost",
    "DEPLOYMENT_MODE": "compose",
    "RBAC": {"GROUP": {"NAME": "roles"}},
    "storage": {},
    "DIR_COMPOSITIONS": "/opt/compose/",
    "DIR_VAR_LIB": "/var/lib/demo/",
}
CALLS = {
    "compose_volumes": ([], {}),
    "container_depends_on": ([NAMED], {}),
    "container_ports": ([["demo", "http"]], {}),
    "container_service": ([NAMED, "demo"], {}),
    "container_volumes": (["demo"], {}),
    "gpu": ([NAMED], {}),
    "image": ([NAMED, "demo"], {}),
    "nfs_tmpfs_mountpoints": ([], {"volumes": {}}),
    "node_max_old_space_size": ([NAMED, "demo"], {}),
    "objstore": ([NAMED], {}),
    "prometheus_integration_active": ([NAMED], {}),
    "rbac_group_path": ([], {"application_id": NAMED, "role": "administrator"}),
    "service_memory_mb": ([NAMED, "demo", 0.5], {}),
}


def _answer(name: str, applications) -> list:
    """
    Args:
        name: the lookup to run.
        applications: the payload its ``applications`` lookup returns.

    Returns:
        What the lookup returns for ``NAMED``.
    """
    module = importlib.import_module(f"plugins.lookup.{name}")
    terms, kwargs = CALLS[name]
    loader = DataLoader()
    lookup = module.LookupModule(
        loader=loader, templar=Templar(loader=loader, variables=VARIABLES)
    )
    payload = mock.MagicMock()
    payload.run.return_value = [applications]
    other = mock.MagicMock()
    other.run.side_effect = lambda terms, **_kwargs: list(terms)
    with mock.patch.object(module, "lookup_loader") as plugins:
        plugins.get.side_effect = lambda plugin, **_kwargs: (
            payload if plugin == "applications" else other
        )
        return lookup.run(list(terms), variables=dict(VARIABLES), **kwargs)


class TestNamedApplication(unittest.TestCase):
    def test_only_the_named_application_is_read(self):
        for name in CALLS:
            with self.subTest(lookup=name):
                applications = RecordingApplications(
                    {"web-app-first": CONFIG, NAMED: CONFIG, "web-app-last": CONFIG}
                )
                answer = _answer(name, applications)
                self.assertEqual({NAMED}, set(applications.read))
                self.assertEqual([], applications.viewed)
                self.assertEqual(answer, _answer(name, {NAMED: CONFIG}))

    def test_an_error_of_the_render_stays_that_error(self):
        for name in CALLS:
            with self.subTest(lookup=name):
                failure = AnsibleError("a variable of the render")
                with self.assertRaisesRegex(AnsibleError, "a variable of the render"):
                    _answer(name, RecordingApplications({NAMED: failure}))


if __name__ == "__main__":
    unittest.main()
