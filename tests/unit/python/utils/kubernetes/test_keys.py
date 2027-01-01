# covers: utils/kubernetes/keys.py
from __future__ import annotations

import unittest

from utils.kubernetes.errors import RenderError
from utils.kubernetes.keys import (
    check_keys,
    check_volumes,
    scratch_options,
    without_effect,
)

PIDS = 100


def _check(**service: object) -> None:
    check_keys("web-app-x", "app", service, PIDS)


class TestCheckKeys(unittest.TestCase):
    def test_what_the_backend_translates_or_reads_elsewhere_passes(self) -> None:
        _check(
            image="app:1",
            restart="always",
            networks={"default": None},
            deploy={
                "replicas": 2,
                "labels": {"a": "b"},
                "restart_policy": {"condition": "any"},
            },
            depends_on={"db": {"condition": "service_healthy"}},
            env_file=["app.env", {"path": "db.env"}],
            tmpfs="/run:size=1m,mode=0700",
            volumes=[
                "data:/data",
                "/etc/app:/etc/app:ro",
                {"type": "tmpfs", "target": "/tmp", "tmpfs": {"mode": 1023}},
            ],
            pids_limit=PIDS,
        )

    def test_an_unsupported_key_without_a_value_asks_for_nothing(self) -> None:
        for empty in (None, "", False, [], {}):
            with self.subTest(empty):
                _check(privileged=empty)

    def test_a_refusal_names_role_service_key_and_reason(self) -> None:
        for service, *parts in (
            ({"privileged": True}, "'privileged'", "privileged exception"),
            ({"blkio_config": {}}, "'blkio_config'", "does not know"),
            ({"deploy": {"placement": {}}}, "'deploy.placement'", "does not know"),
            *(
                (
                    {"deploy": {"restart_policy": {"condition": "any", key: value}}},
                    f"'deploy.restart_policy.{key}'",
                    "does not know",
                )
                for key, value in (
                    ("max_attempts", 3),
                    ("delay", "5s"),
                    ("window", "2m"),
                )
            ),
            ({"healthcheck": {"intervall": "5s"}}, "'healthcheck.intervall'", "not"),
            ({"depends_on": {"db": {"restart": True}}}, "'depends_on.restart'", "not"),
            ({"env_file": [{"required": False}]}, "'env_file.required'", "not"),
            ({"volumes": [{"volume": {"nocopy": True}}]}, "'volumes.volume'", "not"),
            ({"volumes": ["data:/data:nocopy"]}, "'volumes.nocopy'", "not"),
            ({"tmpfs": ["/run:noexec"]}, "'tmpfs.noexec'", "does not know"),
            ({"pids_limit": PIDS + 1}, "'pids_limit'", f"grants a pod {PIDS}"),
            ({"networks": {"b": {"aliases": ["c"]}}}, "'networks.b'", "bare"),
        ):
            with self.subTest(service), self.assertRaises(RenderError) as caught:
                _check(**service)
            for part in ("web-app-x", "'app'", *parts):
                self.assertIn(part, str(caught.exception))


class TestCheckVolumes(unittest.TestCase):
    def test_a_volume_with_a_name_only_passes(self) -> None:
        check_volumes(
            "web-app-x", {"a": None, "b": {"name": "b"}, "c": {"external": False}}
        )

    def test_a_volume_with_a_driver_or_from_elsewhere_is_named(self) -> None:
        for entry in ({"driver_opts": {"o": "noexec"}}, {"external": True}):
            with self.subTest(entry), self.assertRaises(RenderError) as caught:
                check_volumes("web-app-x", {"data": entry})
            for part in ("web-app-x", "'data'", f"'{next(iter(entry))}'"):
                self.assertIn(part, str(caught.exception))


class TestWithoutEffect(unittest.TestCase):
    def test_every_level_is_looked_at(self) -> None:
        for service, key in (
            ({"container_name": "app"}, "container_name"),
            ({"deploy": {"labels": ["a=b"]}}, "deploy.labels"),
            ({"tmpfs": ["/run:size=1m,uid=5"]}, "tmpfs.uid"),
            ({"volumes": [{"tmpfs": {"mode": 1023}}]}, "volumes.tmpfs.mode"),
            (
                {"sysctls": ["net.ipv6.conf.all.disable_ipv6=1"]},
                "sysctls.net.ipv6.conf.all.disable_ipv6",
            ),
        ):
            with self.subTest(key):
                self.assertEqual([key], list(without_effect(service)))

    def test_what_has_an_effect_or_no_value_is_not_named(self) -> None:
        service = {"image": "app:1", "labels": {}, "tmpfs": "/run:size=1m,exec"}
        self.assertEqual({}, without_effect(service))


class TestScratchOptions(unittest.TestCase):
    def test_options_with_and_without_a_value(self) -> None:
        self.assertEqual({}, scratch_options("/run"))
        self.assertEqual(
            {"size": "16m", "exec": ""}, scratch_options("/run:size=16m,exec")
        )


if __name__ == "__main__":
    unittest.main()
