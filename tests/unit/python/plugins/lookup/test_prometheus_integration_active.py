# covers: ansible.cfg
from __future__ import annotations

import unittest
import unittest.mock as mock

from plugins.lookup.prometheus_integration_active import LookupModule
from tests.utils.recording_applications import RecordingApplications


def _make_applications(
    *app_ids: str,
    prometheus_deps: tuple = (),
) -> dict:
    """Build a minimal applications dict.

    Apps listed in *prometheus_deps* get services.prometheus.enabled: true.
    """
    apps = {}
    for app_id in app_ids:
        if app_id in prometheus_deps:
            apps[app_id] = {"services": {"prometheus": {"enabled": True}}}
        else:
            apps[app_id] = {}
    return apps


def _run(applications: dict, application_id: str, group_names: list) -> bool:
    lm = LookupModule()
    lm._loader = mock.MagicMock()
    with mock.patch(
        "plugins.lookup.prometheus_integration_active.lookup_loader"
    ) as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda *_a, **_k: [applications]
        )
        return lm.run(
            [],
            variables={
                "applications": applications,
                "application_id": application_id,
                "group_names": group_names,
            },
        )[0]


def _run_explicit(applications: dict, application_id: str, group_names: list) -> bool:
    """Invoke with application_id as explicit term 0 — the template usage pattern."""
    lm = LookupModule()
    lm._loader = mock.MagicMock()
    with mock.patch(
        "plugins.lookup.prometheus_integration_active.lookup_loader"
    ) as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda *_a, **_k: [applications]
        )
        return lm.run(
            [application_id],
            variables={
                "applications": applications,
                "group_names": group_names,
            },
        )[0]


class TestPrometheusIntegrationActiveDeploymentCheck(unittest.TestCase):
    """group_names gate — web-app-prometheus must be on this host."""

    def test_false_when_prometheus_not_in_group_names(self):
        apps = _make_applications("web-app-gitea", prometheus_deps=("web-app-gitea",))
        result = _run(apps, "web-app-gitea", [])
        self.assertFalse(result)

    def test_false_when_prometheus_not_deployed_even_with_dep(self):
        apps = _make_applications("web-app-gitea", prometheus_deps=("web-app-gitea",))
        result = _run(apps, "web-app-gitea", ["web-app-gitea"])
        self.assertFalse(result)


class TestPrometheusIntegrationActivePrometheusVhost(unittest.TestCase):
    """When the current app IS web-app-prometheus the result is always True."""

    def test_true_for_prometheus_vhost_itself(self):
        apps = _make_applications("web-app-prometheus")
        result = _run(apps, "web-app-prometheus", ["web-app-prometheus"])
        self.assertTrue(result)

    def test_true_for_prometheus_vhost_even_without_service_dep(self):
        apps = {"web-app-prometheus": {}}
        result = _run(apps, "web-app-prometheus", ["web-app-prometheus"])
        self.assertTrue(result)


class TestPrometheusIntegrationActiveServiceDep(unittest.TestCase):
    """services.prometheus.enabled gate for non-prometheus vhosts."""

    def test_true_when_app_declares_prometheus_dep(self):
        apps = _make_applications("web-app-gitea", prometheus_deps=("web-app-gitea",))
        result = _run(apps, "web-app-gitea", ["web-app-prometheus", "web-app-gitea"])
        self.assertTrue(result)

    def test_false_when_app_has_no_prometheus_dep(self):
        apps = _make_applications("web-app-gitea")
        result = _run(apps, "web-app-gitea", ["web-app-prometheus", "web-app-gitea"])
        self.assertFalse(result)

    def test_false_when_prometheus_dep_disabled(self):
        apps = {"web-app-gitea": {"services": {"prometheus": {"enabled": False}}}}
        result = _run(apps, "web-app-gitea", ["web-app-prometheus", "web-app-gitea"])
        self.assertFalse(result)


class TestPrometheusIntegrationActiveExplicitTerm(unittest.TestCase):
    """application_id passed as explicit term 0 — matches template invocation pattern.

    Templates call lookup('prometheus_integration_active', application_id).
    'applications' is read from available_variables.
    """

    def test_true_when_app_declares_prometheus_dep_explicit(self):
        apps = _make_applications("web-app-gitea", prometheus_deps=("web-app-gitea",))
        result = _run_explicit(
            apps, "web-app-gitea", ["web-app-prometheus", "web-app-gitea"]
        )
        self.assertTrue(result)

    def test_false_when_app_has_no_prometheus_dep_explicit(self):
        apps = _make_applications("web-app-gitea")
        result = _run_explicit(
            apps, "web-app-gitea", ["web-app-prometheus", "web-app-gitea"]
        )
        self.assertFalse(result)

    def test_true_for_prometheus_vhost_explicit(self):
        apps = _make_applications("web-app-prometheus")
        result = _run_explicit(apps, "web-app-prometheus", ["web-app-prometheus"])
        self.assertTrue(result)


class TestPrometheusIntegrationActiveReads(unittest.TestCase):
    DEPLOYED = ("web-app-prometheus", "web-app-gitea")

    def test_only_the_asked_application_is_read(self):
        apps = RecordingApplications(
            _make_applications(*self.DEPLOYED, prometheus_deps=("web-app-gitea",))
        )
        self.assertTrue(_run_explicit(apps, "web-app-gitea", list(self.DEPLOYED)))
        self.assertEqual(["web-app-gitea"], apps.read)

    def test_an_unknown_application_has_no_integration(self):
        apps = RecordingApplications(_make_applications(*self.DEPLOYED))
        self.assertFalse(_run_explicit(apps, "web-app-absent", list(self.DEPLOYED)))

    def test_a_failing_render_is_no_missing_integration(self):
        failure = AttributeError("a variable of the render")
        apps = RecordingApplications({"web-app-gitea": failure})
        with self.assertRaises(AttributeError) as raised:
            _run_explicit(apps, "web-app-gitea", list(self.DEPLOYED))
        self.assertIs(failure, raised.exception)


if __name__ == "__main__":
    unittest.main()
