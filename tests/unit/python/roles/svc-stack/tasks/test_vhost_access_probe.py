from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.filter.mathstuff import FilterModule as MathFilters
from jinja2.nativetypes import NativeEnvironment

from tests.utils.nginx_access import classes_lookup
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

DOMAIN = PROJECT_ROOT / "roles/svc-stack/tasks/proxy/domain.yml"
DECLARED = [200, 302]
NARROWED = {"public": ["lan"], "internal": ["mesh", "docker"], "administrator": ["any"]}


def probe_codes(classes=None) -> list[int]:
    """
    Args:
        classes: ``ACCESS_CLASSES``; the shipped defaults when None.

    Returns:
        The status codes the deferred probe of a vhost accepts.
    """
    (task,) = [
        task
        for task in load_yaml_any(str(DOMAIN))
        if "front_proxy_probe" in (task.get("vars") or {})
    ]
    expression = task["vars"]["front_proxy_probe"]["status_codes"]
    answers = classes_lookup(classes)
    env = NativeEnvironment()
    env.filters.update(CoreFilters().filters())
    env.filters.update(MathFilters().filters())
    env.filters["accepted_status_codes"] = lambda _apps, _app, _domain: list(DECLARED)

    def lookup(kind, *_args, **_kwargs):
        return {
            "applications": {},
            "tls": "app.example.org",
            "access_classes": answers,
        }[kind]

    return list(
        env.from_string(expression).render(
            lookup=lookup,
            front_proxy_application_id="web-app-example",
            front_proxy_domain="app.example.org",
        )
    )


class TestVhostAccessProbe(unittest.TestCase):
    def test_the_probe_accepts_403_when_public_is_narrowed(self) -> None:
        self.assertEqual(sorted(probe_codes(NARROWED)), [200, 302, 403])

    def test_the_probe_keeps_its_codes_when_public_is_open(self) -> None:
        self.assertEqual(sorted(probe_codes()), DECLARED)


if __name__ == "__main__":
    unittest.main()
