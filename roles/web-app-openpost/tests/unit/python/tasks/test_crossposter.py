"""The crossposter runs in Node-RED: what the deploy refuses, and what it hands over to each of its syncs."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.filter.mathstuff import FilterModule as SetFilters
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-openpost"
TASKS = ROLE / "tasks"
VARIABLES = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)
SERVICES = load_yaml(ROLE / ROLE_FILE_META_SERVICES)
SIBLINGS = SERVICES["relay"]["siblings"]
OWNER = "web-app-openpost"
ENGINE = "web-app-nodered"
STACK_HOST = "server"
EVERYTHING = (OWNER, ENGINE, *SIBLINGS.values())


def route(name: str, platform: str, token: str = "") -> dict:
    """
    Args:
        name: the name of the route.
        platform: where it reads.
        token: the token the inventory gives it.
    """
    return {
        "name": name,
        "source": {
            "platform": platform,
            "base_url": f"https://{platform}.example",
            "account": "press",
            "token": token,
        },
        "targets": {"accounts": ["x-press"]},
        "mode": "review",
    }


class Deploy:
    def __init__(
        self,
        *routes: dict,
        groups: tuple[str, ...] = EVERYTHING,
        disabled: tuple[str, ...] = (),
        dedicated: tuple[str, ...] = (),
        stored: tuple[str, ...] = (),
        stack_host: bool = True,
    ) -> None:
        """
        Args:
            routes: the routes of the inventory.
            groups: the applications this host deploys.
            disabled: the platforms whose service is off for OpenPost.
            dedicated: the applications with a database server of their own.
            stored: the applications whose media lie in the object store.
            stack_host: whether this host runs the stack, a worker of a swarm does not.
        """
        self.disabled = disabled
        self.dedicated = dedicated
        self.stored = stored
        self.groups = groups
        self.crossposter = {**SERVICES["crossposter"], "routes": list(routes)}
        self.environment = NativeEnvironment(undefined=StrictUndefined)
        self.environment.filters.update(CoreFilters().filters())
        self.environment.filters.update(SetFilters().filters())
        self.environment.filters["network_suffix"] = lambda network: f".{network}"
        self.scope = {
            "lookup": self.lookup,
            "application_id": OWNER,
            "group_names": list(groups),
            "STACK_HOST": STACK_HOST,
            "IS_STACK_HOST": stack_host,
            "hostvars": {
                STACK_HOST: {
                    "openpost_crossposter_sources": {
                        entry["name"]: f"minted-for-{entry['name']}" for entry in routes
                    }
                }
            },
            "OPENPOST_RELAY_SIBLINGS": SIBLINGS,
            "OPENPOST_URL": "https://publish.example",
            "openpost_crossposter_token": "op-token",
            "openpost_crossposter_workspace": "workspace-1",
            "OPENPOST_CROSSPOSTER": self.crossposter,
        }
        for name in (
            "OPENPOST_CROSSPOSTER_ENABLED",
            "OPENPOST_CROSSPOSTER_ROUTES",
            "OPENPOST_CROSSPOSTER_TOKENS",
            "OPENPOST_CROSSPOSTER_TRUSTED",
            "OPENPOST_CROSSPOSTER_DATABASE_USER",
            "OPENPOST_CROSSPOSTER_DATABASE_PASSWORD",
        ):
            self.scope[name] = self.render(VARIABLES[name])

    def lookup(self, kind: str, application: str, key: str = "") -> object:
        if kind == "database":
            shared = application not in self.dedicated
            whole = {
                "host": "postgres",
                "port": "5432",
                "name": "openpost",
                "username": "openpost",
                "password": "owner-secret",
            }
            return shared if key == "shared" else whole
        if kind == "tls":
            return f"https://{application}.example"
        if kind == "objstore":
            enabled = application in self.stored
            return enabled if key == "enabled" else f"https://s3.example/{application}/"
        if key == "services.crossposter.routes":
            return self.crossposter["routes"]
        if key == "services.crossposter.enabled":
            return self.render(self.crossposter["enabled"])
        if key.startswith("secrets."):
            return "crossposter-secret"
        platform = key.split(".")[1]
        return SIBLINGS.get(platform, ENGINE) in self.groups and (
            platform not in self.disabled
        )

    def render(self, value: object, **more: object) -> object:
        if isinstance(value, dict):
            return {key: self.render(entry, **more) for key, entry in value.items()}
        if not isinstance(value, str):
            return value
        return self.environment.from_string(value).render(**self.scope, **more)

    def refusal(self) -> str:
        """
        Returns:
            What the deploy says when it stops, empty when it goes on.
        """
        (guard,) = (
            task
            for task in load_yaml_any(TASKS / "00_core.yml")
            if task.get("include_tasks") == "crossposter/guard.yml"
        )
        if not self.runs(guard):
            return ""
        for task in load_yaml_any(TASKS / "crossposter/guard.yml"):
            check = task["ansible.builtin.assert"]
            if not self.environment.compile_expression(check["that"])(**self.scope):
                return str(self.render(check["fail_msg"]))
        return ""

    def runs(self, task: dict, **more: object) -> bool:
        """
        Args:
            task: a task or an include.
            more: what earlier tasks found.

        Returns:
            Whether its condition holds.
        """
        if "when" not in task:
            return True
        holds = self.environment.compile_expression(str(task["when"]))
        return bool(holds(**self.scope, **more))

    def syncs(self) -> list[str]:
        """
        Returns:
            The syncs whose switch is on.
        """
        declared = SERVICES["nodered"]["syncs"]
        return [name for name, sync in declared.items() if self.render(sync["enabled"])]

    def settings(self, sync: str) -> dict:
        """
        Args:
            sync: the id of a sync.

        Returns:
            What the engine gets for it.
        """
        (task,) = (
            task
            for task in load_yaml_any(TASKS / "sync/crossposter.yml")
            if "ansible.builtin.set_fact" in task
        )
        own = {
            name: self.render(value, openpost_sync_id=sync)
            for name, value in task["vars"].items()
        }
        facts = task["ansible.builtin.set_fact"]["openpost_sync_settings"]
        return self.render(facts, **own)


class TestGuard(unittest.TestCase):
    def test_a_deploy_that_can_run_every_route_goes_on(self) -> None:
        routes = [route(platform, platform) for platform in SIBLINGS]
        self.assertEqual(Deploy(*routes).refusal(), "")

    def test_without_a_route_nothing_is_asked_for(self) -> None:
        deploy = Deploy(groups=(OWNER,), dedicated=(OWNER, ENGINE))
        self.assertEqual(deploy.refusal(), "")

    def test_routes_without_the_engine_do_not_end_in_silence(self) -> None:
        groups = tuple(name for name in EVERYTHING if name != ENGINE)
        deploy = Deploy(route("press", "mastodon"), groups=groups)
        self.assertIn(f"run in {ENGINE}", deploy.refusal())

    def test_a_worker_of_the_swarm_needs_no_engine_of_its_own(self) -> None:
        deploy = Deploy(route("press", "mastodon"), groups=(OWNER,), stack_host=False)
        self.assertEqual(deploy.refusal(), "")

    def test_a_platform_no_sync_reads_is_named(self) -> None:
        self.assertIn("cannot read: myspace", Deploy(route("a", "myspace")).refusal())

    def test_a_source_that_is_not_on_this_server_is_named(self) -> None:
        deploy = Deploy(route("press", "mastodon"))
        deploy.scope["group_names"] = [OWNER, ENGINE]
        self.assertIn(SIBLINGS["mastodon"], deploy.refusal())

    def test_a_queue_the_engine_cannot_reach_stops_the_deploy(self) -> None:
        for dedicated in (OWNER, ENGINE):
            with self.subTest(dedicated=dedicated):
                deploy = Deploy(route("press", "mastodon"), dedicated=(dedicated,))
                self.assertIn("services.postgres.shared", deploy.refusal())


class TestSwitchedOff(unittest.TestCase):
    def _deploy(self, *routes: dict, switch: bool, groups: tuple[str, ...]) -> Deploy:
        """
        Args:
            routes: the routes of the inventory.
            switch: services.crossposter.enabled of the inventory.
            groups: the applications this host deploys.
        """
        with patch.dict(SERVICES["crossposter"], enabled=switch):
            return Deploy(*routes, groups=groups)

    def setUp(self) -> None:
        routes = [route(platform, platform) for platform in SIBLINGS]
        self.on = Deploy(*routes)
        self.off = self._deploy(*routes, switch=False, groups=EVERYTHING)

    def test_routes_that_are_kept_for_later_start_no_sync(self) -> None:
        self.assertEqual(len(self.on.syncs()), len(SIBLINGS))
        self.assertEqual(self.off.syncs(), [])

    def test_the_probe_waits_for_no_route_and_needs_no_token(self) -> None:
        told = ("OPENPOST_CROSSPOSTER_ROUTES", "OPENPOST_CROSSPOSTER_TOKENS")
        self.assertTrue(all(self.on.scope[name] for name in told))
        self.assertFalse(any(self.off.scope[name] for name in told))

    def test_the_engine_gives_up_the_syncs_and_the_queue_stays(self) -> None:
        connect = load_yaml_any(TASKS / "04_crossposter.yml")[-1]
        self.assertTrue(self.off.runs(connect))
        _, _, take, give_up = load_yaml_any(TASKS / "05_syncs.yml")
        found = {"nodered_sync_ids": self.off.syncs()}
        self.assertTrue(self.off.runs(take, **found))
        self.assertFalse(self.off.runs(give_up, **found))

    def test_nothing_is_asked_of_routes_that_do_not_run(self) -> None:
        groups = tuple(name for name in EVERYTHING if name != ENGINE)
        for switch, silent in ((True, False), (False, True)):
            with self.subTest(switch=switch):
                press = route("press", "mastodon")
                deploy = self._deploy(press, switch=switch, groups=groups)
                self.assertEqual(deploy.refusal() == "", silent)


class TestHandOver(unittest.TestCase):
    def setUp(self) -> None:
        self.deploy = Deploy(
            route("news", "mastodon", token="from-the-inventory"),
            route("review", "mastodon"),
            route("videos", "peertube"),
            route("photos", "pixelfed"),
            disabled=("pixelfed",),
        )

    def test_a_sync_runs_for_every_platform_a_route_reads(self) -> None:
        self.assertEqual(
            self.deploy.syncs(), ["mastodon-openpost", "peertube-openpost"]
        )
        self.assertEqual(Deploy().syncs(), [])

    def test_a_sync_gets_the_routes_of_its_platform_with_their_tokens(self) -> None:
        for sync, tokens in (
            (
                "mastodon-openpost",
                {"news": "from-the-inventory", "review": "minted-for-review"},
            ),
            ("peertube-openpost", {"videos": "minted-for-videos"}),
        ):
            with self.subTest(sync=sync):
                settings = self.deploy.settings(sync)
                self.assertEqual(
                    {
                        entry["name"]: entry["source"]["token"]
                        for entry in settings["routes"]
                    },
                    tokens,
                )
                self.assertEqual(settings["platform"], sync.split("-")[0])

    def test_every_sync_knows_the_routes_of_the_others(self) -> None:
        settings = self.deploy.settings("peertube-openpost")
        self.assertEqual(settings["route_names"], ["news", "review", "videos"])

    def test_the_syncs_do_not_sign_in_as_the_owner_of_the_database(self) -> None:
        database = self.deploy.settings("mastodon-openpost")["database"]
        self.assertEqual(
            database,
            {
                "host": "postgres",
                "port": 5432,
                "database": "openpost",
                "user": SERVICES["crossposter"]["database"]["username"],
                "password": "crossposter-secret",
            },
        )

    def test_media_may_come_from_the_siblings_and_their_object_store(self) -> None:
        deploy = Deploy(
            disabled=("pixelfed",),
            stored=(SIBLINGS["mastodon"], SIBLINGS["pixelfed"]),
        )
        self.assertEqual(
            deploy.scope["OPENPOST_CROSSPOSTER_TRUSTED"],
            [
                "https://web-app-mastodon.example",
                "https://s3.example",
                "https://web-app-peertube.example",
            ],
        )


if __name__ == "__main__":
    unittest.main()
