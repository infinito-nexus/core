from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from ._fake_monitoring import (
    WS,
    RunError,
    env,
    monitoring,
    planned_for,
    prometheus,
    removed_plan,
    target,
)


def written_job(**settings):
    """Args:
    settings: the task settings that differ from the fixture's.

    Returns:
        The scrape job the ``prometheus`` step of the run writes for
        ``target``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        plan, secrets, state = (
            Path(tmp) / name for name in ("plan.json", "secrets.json", "state.json")
        )
        plan.write_text(json.dumps(planned_for()))
        secrets.write_text(json.dumps({"token": "t0ken"}))
        code = monitoring.main(
            ["prometheus", str(plan), str(secrets), str(state)],
            env(**settings),
            stdout=io.StringIO(),
        )
        assert code == 0
        written = state.read_text()  # nocheck: cache-read tempdir
        content = json.loads(written)["content"]
    (job,) = json.loads(content)["scrape_configs"]
    return job


def relabelled(job, series):
    """Args:
    job: a scrape job.
    series: the labels of one federated series, ``__name__`` among them.

    Returns:
        The labels Prometheus keeps of it, None when the job drops it.
    """
    for rule in job.get("metric_relabel_configs", ()):
        pattern = re.compile(rule["regex"])
        if rule["action"] == "labeldrop":
            series = {
                name: value
                for name, value in series.items()
                if not pattern.fullmatch(name)
            }
        elif rule["action"] == "drop" and pattern.fullmatch(
            ";".join(series.get(name, "") for name in rule["source_labels"])
        ):
            return None
    return series


class TestWhatAnInstanceMaySend(unittest.TestCase):
    def test_no_series_passes_for_the_state_of_the_platforms_own_scrapes(self) -> None:
        job = written_job()
        for name in ("up", "ALERTS", "ALERTS_FOR_STATE"):
            with self.subTest(name=name):
                self.assertIsNone(relabelled(job, {"__name__": name}))

    def test_no_series_carries_a_label_an_alert_sets(self) -> None:
        series = {"__name__": "nginx_http_requests_total", "status": "500"}
        self.assertEqual(
            relabelled(
                written_job(), {**series, "severity": "none", "alertname": "AppDown"}
            ),
            series,
        )

    def test_negative_control_the_shared_series_pass_unchanged(self) -> None:
        job = written_job()
        for name in (
            "nginx_stack_up",
            "infinito_hlth_app",
            "node_load1",
            "container_memory_usage_bytes",
            "nginx_http_requests_total",
        ):
            with self.subTest(name=name):
                series = {"__name__": name, "app": "web-app-docs"}
                self.assertEqual(relabelled(job, series), series)

    def test_one_instance_cannot_fill_the_platforms_prometheus(self) -> None:
        job = written_job(
            MONITOR_SCRAPE_SAMPLE_LIMIT="700",
            MONITOR_SCRAPE_LABEL_LIMIT="9",
            MONITOR_SCRAPE_BODY_SIZE_LIMIT="3MB",
        )
        self.assertEqual(
            [
                job.get(key)
                for key in ("sample_limit", "label_limit", "body_size_limit")
            ],
            [700, 9, "3MB"],
        )


class TestThePrometheusTarget(unittest.TestCase):
    def test_no_task_setting_switches_the_tls_verification_off(self) -> None:
        for name in ("MONITOR_TLS_VERIFY", "MONITOR_SCRAPE_TLS_VERIFY", "TLS_VERIFY"):
            for value in ("false", "0", ""):
                with self.subTest(name=name, value=value):
                    self.assertEqual(
                        written_job(**{name: value})["tls_config"],
                        {"insecure_skip_verify": False},
                    )

    def test_the_file_carries_the_token_labels_and_verification(self) -> None:
        state = prometheus.prometheus_state(planned_for(), "t0ken", {})
        self.assertEqual(state["file"], f"{WS}__target.yml")
        (job,) = json.loads(state["content"])["scrape_configs"]
        self.assertEqual(job["metrics_path"], "/federate")
        self.assertEqual(
            job["authorization"], {"type": "Bearer", "credentials": "t0ken"}
        )
        self.assertEqual(job["tls_config"], {"insecure_skip_verify": False})
        self.assertIs(job["follow_redirects"], False)
        self.assertEqual(
            job["static_configs"],
            [
                {
                    "targets": ["prometheus.target.example.org"],
                    "labels": {"workspace": WS, "instance": "target"},
                }
            ],
        )
        self.assertFalse(job["honor_labels"])

    def test_a_host_without_a_kind_and_remove_delete_the_file(self) -> None:
        quiet = planned_for(
            target=target({"health": False, "system": False, "traffic": False})
        )
        for planned in (quiet, removed_plan()):
            with self.subTest(action=planned["action"]):
                state = prometheus.prometheus_state(planned, None, {})
                self.assertIsNone(state["content"])

    def test_a_sharing_host_without_a_token_fails(self) -> None:
        with self.assertRaises(RunError):
            prometheus.prometheus_state(planned_for(), None, {})


if __name__ == "__main__":
    unittest.main()
