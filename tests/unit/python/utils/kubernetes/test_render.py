# covers: utils/kubernetes/** utils/networks/**
import base64
import itertools
import unittest
from typing import ClassVar

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    OBJECT_LIMIT,
    VOLUMES_LABEL,
    Context,
    Volume,
    WrittenFile,
    seconds,
)
from utils.kubernetes.render import render
from utils.networks.kubernetes import CONSUMERS, PROVIDER, READER

ROLE = "web-app-demo"
ENTRY = "svc-entry"
FILES = {"/env/app.env": b"TOKEN=one\n", "/cfg/app.conf": b"mode = a\n"}
PIDS = 512
NODE_LOSS_SECONDS = 45
DNS_RULE = {"to": [{"ipBlock": {"cidr": "192.0.2.53/32"}}]}
RESOURCES = {"cpus": 2, "mem_limit": "1g", "mem_reservation": "512m"}
REPLICATED = {"data": Volume("longhorn", "replicated", "5Gi")}
SEVERAL = dict.fromkeys(("data", "cache", "own"), REPLICATED["data"])
SHARED = {"data": Volume("longhorn-rwx", "shared", "5Gi")}
CHECK = {
    "test": ["CMD", "true"],
    "interval": "30s",
    "timeout": "5s",
    "retries": 3,
    "start_period": "2m",
}


def service(**extra):
    return {"image": "app:1", "user": "10:20", **RESOURCES, **extra}


def build(
    services,
    storage=None,
    files=None,
    role=ROLE,
    rights=None,
    waiter="",
    runtimes=(),
    **sections,
):
    content = {**FILES, **(files or {})}

    def written(source):
        if source in content:
            return {"": WrittenFile(content[source])}
        folder = f"{source}/"
        return {
            path.removeprefix(folder): WrittenFile(found)
            for path, found in content.items()
            if path.startswith(folder)
        } or None

    return render(
        {"services": services, **sections},
        Context(
            role,
            storage or {},
            written,
            PIDS,
            NODE_LOSS_SECONDS,
            ENTRY,
            ("192.0.2.10",),
            DNS_RULE,
            rights=rights or {},
            waiter_image=waiter,
            runtimes=runtimes,
        ),
    )


def objects(rendered, kind):
    return {
        item["metadata"]["name"]: item
        for item in rendered.manifests()
        if item["kind"] == kind
    }


def pod(rendered, name="app", kind="Deployment"):
    return objects(rendered, kind)[name]["spec"]["template"]


def secret(rendered, holds):
    (found,) = [
        item
        for name, item in objects(rendered, "Secret").items()
        if name.rpartition("-")[0] == holds
    ]
    return found


def container(rendered, name="app"):
    return pod(rendered, name)["spec"]["containers"][0]


class TestForeignFiles(unittest.TestCase):
    def test_a_file_of_the_server_never_reaches_a_pod(self):
        foreign = "/etc/shadow"
        for key, asked, sections in (
            ("env_file", foreign, {}),
            ("env_file", {"path": foreign}, {}),
            ("configs", "it", {"configs": {"it": {"file": foreign}}}),
            ("secrets", "it", {"secrets": {"it": {"file": foreign}}}),
            ("volumes", f"{foreign}:/it:ro", {}),
        ):
            with self.subTest(key=key), self.assertRaises(RenderError) as caught:
                build({"app": service(**{key: [asked]})}, **sections)
            for part in (ROLE, "'app'", repr(key), repr(foreign)):
                self.assertIn(part, str(caught.exception))

    def test_a_folder_is_no_config(self):
        with self.assertRaisesRegex(RenderError, "'/opt/app' is a folder"):
            build(
                {"app": service(configs=["it"])},
                files={"/opt/app/one": b"1"},
                configs={"it": {"file": "/opt/app"}},
            )


class TestKeys(unittest.TestCase):
    def test_an_unknown_key_names_role_service_and_key(self):
        with self.assertRaises(RenderError) as caught:
            build({"app": service(blkio_config={})})
        for part in (ROLE, "'app'", "'blkio_config'"):
            self.assertIn(part, str(caught.exception))

    def test_a_key_without_a_translation_fails(self):
        for key, value in {
            "privileged": True,
            "network_mode": "host",
            "devices": ["/dev/dri"],
            "stop_signal": "SIGQUIT",
            "user": "haproxy",
            "security_opt": ["label:disable"],
            "extra_hosts": ["host.docker.internal:host-gateway"],
            "runtime": "runsc",
            "cap_add": ["NET_ADMIN"],
            "sysctls": {"net.core.somaxconn": 1024},
        }.items():
            with self.subTest(key), self.assertRaisesRegex(RenderError, f"'{key}'"):
                build({"app": service(**{key: value})})

    def test_a_pod_starts_in_the_runtime_the_role_names_or_not_at_all(self):
        rendered = build(
            {"app": service(runtime="sandbox"), "other": service()},
            runtimes=("sandbox",),
        )
        self.assertEqual(pod(rendered)["spec"]["runtimeClassName"], "sandbox")
        self.assertNotIn("runtimeClassName", pod(rendered, "other")["spec"])
        with self.assertRaisesRegex(RenderError, "'app'.*'runtime'.*'other'"):
            build({"app": service(runtime="other")}, runtimes=("sandbox",))

    def test_the_pod_network_decides_about_ipv6(self):
        rendered = build(
            {"app": service(sysctls={"net.ipv6.conf.all.disable_ipv6": "1"})}
        )
        self.assertNotIn("sysctls", pod(rendered)["spec"]["securityContext"])
        self.assertEqual(
            ["sysctls.net.ipv6.conf.all.disable_ipv6"], list(rendered.unused)
        )

    def test_a_nested_key_without_a_translation_fails(self):
        gpu = {"reservations": {"devices": [{"driver": "nvidia"}]}}
        for key, extra in {
            "deploy.placement": {"deploy": {"placement": {"constraints": ["a==b"]}}},
            "deploy.resources.reservations.devices": {"deploy": {"resources": gpu}},
            "networks.back": {"networks": {"back": {"aliases": ["db"]}}},
            "tmpfs.noexec": {"tmpfs": ["/run:noexec"]},
        }.items():
            with self.subTest(key), self.assertRaisesRegex(RenderError, f"'{key}'"):
                build({"app": service(**extra)})

    def test_a_volume_with_a_driver_fails(self):
        with self.assertRaisesRegex(RenderError, "'data'.*'driver'"):
            build({"app": service()}, volumes={"data": {"driver": "nfs"}})

    def test_more_processes_than_the_cluster_grants_fail(self):
        build({"app": service(pids_limit=PIDS)})
        for asked in (PIDS + 1, -1):
            with (
                self.subTest(asked),
                self.assertRaisesRegex(RenderError, "grants a pod"),
            ):
                build({"app": service(pids_limit=asked)})

    def test_a_network_that_separates_or_leads_out_fails(self):
        for entry, joined in (
            ({"internal": True}, ()),
            ({"external": True}, ()),
            (None, {"back": None}),
        ):
            with (
                self.subTest(entry),
                self.assertRaisesRegex(RenderError, "'back' is written by hand"),
            ):
                build(
                    {"app": service(networks=joined)},
                    networks={"default": {}, "back": entry},
                )

    def test_a_network_beside_the_default_one_changes_nothing(self):
        services = {"app": service(networks={"default": {}, "back": None})}
        rendered = build(services, networks={"default": {}, "back": None})
        self.assertEqual({"closed"}, set(objects(rendered, "NetworkPolicy")))

    @staticmethod
    def openings(rendered):
        return {
            name: [
                (
                    rule["from"][0]["namespaceSelector"]["matchExpressions"][0][
                        "values"
                    ],
                    [port["port"] for port in rule["ports"]],
                )
                for rule in item["spec"]["ingress"]
            ]
            for name, item in objects(rendered, "NetworkPolicy").items()
            if name.startswith("opens-")
        }

    def test_a_service_is_closed_before_its_secrets_arrive(self):
        rendered = build(
            {"app": service(environment={"TOKEN": "x"}, ports=["127.0.0.1:8001:80"])},
            networks={"default": {}, ENTRY: {PROVIDER: True}},
        )
        kinds = [item["kind"] for item in rendered.base]
        policies = ["closed", "opens-app"]
        self.assertEqual(["Namespace", *["NetworkPolicy"] * len(policies)], kinds[:3])
        self.assertEqual(set(policies), set(objects(rendered, "NetworkPolicy")))
        self.assertIn("Secret", kinds[3:])

    def test_the_policies_follow_the_networks_of_the_role(self):
        services = {
            "login": service(ports=["127.0.0.1:16000:4180/tcp"]),
            "web": service(
                ports=["127.0.0.1:8001:80"],
                expose=["9000"],
                networks={"default": {}, ENTRY: {}, ROLE: {}, "svc-db-x": {}},
            ),
            "worker": service(ports=["5000"], networks={"default": {}, ENTRY: {}}),
        }
        networks = {
            "default": {},
            ROLE: {CONSUMERS: ["web-app-a"]},
            "svc-db-x": {PROVIDER: True},
        }
        behind_proxy = build(services, networks={**networks, ENTRY: {PROVIDER: True}})
        self.assertEqual(
            {"closed", "opens-login", "opens-web", "uses-svc-db-x"},
            set(objects(behind_proxy, "NetworkPolicy")),
        )
        self.assertEqual(
            {
                "opens-login": [([ENTRY], [4180])],
                "opens-web": [(["web-app-a"], [80, 9000]), ([ENTRY], [80])],
            },
            self.openings(behind_proxy),
        )
        self.assertEqual(
            {"opens-web": [(["web-app-a"], [80, 9000])]},
            self.openings(build(services, networks=networks)),
        )

    def test_a_service_without_a_port_on_a_used_network_is_named(self):
        shared = {"default": {}, ROLE: {}}
        services = {
            "app": service(expose=["80"], networks=shared),
            "alerts": service(networks=shared),
        }
        networks = {"default": {}, ROLE: {CONSUMERS: ["web-app-a"]}}
        with self.assertRaisesRegex(RenderError, "no port: alerts$"):
            build(services, networks=networks)
        services["alerts"]["restart"] = "no"
        self.assertEqual(
            {"opens-app": [(["web-app-a"], [80])]},
            self.openings(build(services, networks=networks)),
        )

    def test_a_reader_reaches_one_port_of_one_service(self):
        mark = {"role": "web-app-r", "service": "app_web", "port": 9100}
        services = {
            "app_web": service(expose=["80", "9100"]),
            "worker": service(expose=["9100"]),
        }
        rendered = build(services, networks={"default": {READER: mark}})
        self.assertEqual(
            {"opens-app-web": [(["web-app-r"], [9100])]}, self.openings(rendered)
        )

    def test_the_mark_of_a_reader_stands_on_the_default_network_only(self):
        mark = {"role": "web-app-r", "service": "app", "port": 80}
        with self.assertRaisesRegex(RenderError, "'back' is written by hand"):
            build(
                {"app": service(expose=["80"])},
                networks={"default": {}, "back": {READER: mark}},
            )

    def test_a_published_port_is_named_before_the_network(self):
        with self.assertRaisesRegex(RenderError, "only the edge publishes"):
            build(
                {"app": service(ports=["2201:22"])},
                networks={"back": {"internal": True}},
            )

    def test_security_settings_reach_the_container(self):
        rendered = build(
            {
                "app": service(
                    user="10:20",
                    read_only=True,
                    cap_drop=["ALL"],
                    security_opt=["no-new-privileges:true"],
                )
            }
        )
        self.assertEqual(
            container(rendered)["securityContext"],
            {
                "capabilities": {"drop": ["ALL"]},
                "readOnlyRootFilesystem": True,
                "runAsNonRoot": True,
                "runAsUser": 10,
                "runAsGroup": 20,
                "allowPrivilegeEscalation": False,
            },
        )

    def test_a_service_behind_a_profile_is_not_started(self):
        rendered = build({"app": service(), "tool": service(profiles=["tool"])})
        self.assertEqual(list(objects(rendered, "Deployment")), ["app"])

    def test_compose_command_is_not_expanded_by_kubernetes(self):
        rendered = build({"app": service(entrypoint="sh -c", command=["echo $(id)"])})
        self.assertEqual(container(rendered)["command"], ["sh", "-c"])
        self.assertEqual(container(rendered)["args"], ["echo $$(id)"])


class TestResources(unittest.TestCase):
    EXPECTED: ClassVar[dict] = {
        "limits": {"cpu": "2000m", "memory": str(1024**3)},
        "requests": {"cpu": "500m", "memory": str(512 * 1024**2)},
    }

    def test_limits_and_requests_follow_the_database_rule(self):
        self.assertEqual(
            container(build({"app": service()}))["resources"], self.EXPECTED
        )

    def test_the_swarm_form_gives_the_same_result(self):
        rendered = build(
            {
                "app": {
                    "image": "app:1",
                    "user": "10:20",
                    "deploy": {
                        "resources": {
                            "limits": {"cpus": "2", "memory": "1g"},
                            "reservations": {"memory": "512m"},
                        }
                    },
                }
            }
        )
        self.assertEqual(container(rendered)["resources"], self.EXPECTED)

    def test_a_missing_limit_fails(self):
        for key in RESOURCES:
            incomplete = service()
            del incomplete[key]
            with self.subTest(key), self.assertRaisesRegex(RenderError, f"'{key}'"):
                build({"app": incomplete})

    def test_a_promised_cpu_share_becomes_the_request(self):
        promise = {"resources": {"reservations": {"cpus": "1.5"}}}
        resources = container(build({"app": service(deploy=promise)}))["resources"]
        self.assertEqual(resources["requests"]["cpu"], "1500m")

    def test_more_cpu_promised_than_allowed_fails(self):
        promise = {"resources": {"reservations": {"cpus": "1.5"}}}
        with self.assertRaisesRegex(RenderError, "more than its limit"):
            build({"app": service(cpus="1.0", deploy=promise)})

    def test_several_pods_spread_over_the_nodes(self):
        spec = pod(build({"app": service(deploy={"replicas": 2})}))["spec"]
        (rule,) = spec["topologySpreadConstraints"]
        self.assertEqual(rule["topologyKey"], "kubernetes.io/hostname")

    def test_a_pod_leaves_a_lost_node_after_the_time_of_the_cluster(self):
        tolerations = pod(build({"app": service()}))["spec"]["tolerations"]
        self.assertEqual(
            {item["key"]: item["tolerationSeconds"] for item in tolerations},
            {
                "node.kubernetes.io/not-ready": NODE_LOSS_SECONDS,
                "node.kubernetes.io/unreachable": NODE_LOSS_SECONDS,
            },
        )

    def test_a_lost_copy_of_the_name_service_costs_less_than_one_normal_wait(self):
        normal_seconds, normal_attempts = 5, 2
        spec = pod(build({"app": service()}))["spec"]
        asks = {
            item["name"]: int(item["value"]) for item in spec["dnsConfig"]["options"]
        }
        waits = asks.get("timeout", normal_seconds)
        attempts = asks.get("attempts", normal_attempts)
        self.assertLess(waits * attempts, normal_seconds)
        self.assertEqual({"options"}, set(spec["dnsConfig"]))
        self.assertNotIn("ndots", asks)

    def test_replicas_are_kept(self):
        rendered = build({"app": service(deploy={"replicas": 3})})
        self.assertEqual(objects(rendered, "Deployment")["app"]["spec"]["replicas"], 3)

    def test_an_update_never_starts_a_pod_beside_the_old_one(self):
        def strategy(replicas):
            rendered = build({"app": service(deploy={"replicas": replicas})})
            return objects(rendered, "Deployment")["app"]["spec"]["strategy"]

        self.assertEqual(strategy(1), {"type": "Recreate"})
        self.assertEqual(strategy(2)["rollingUpdate"]["maxSurge"], 0)


class TestOrder(unittest.TestCase):
    def test_a_parked_one_shot_waits_to_be_started(self):
        for replicas, parked in ((0, True), (1, False)):
            with self.subTest(replicas):
                job = service(restart="no", deploy={"replicas": replicas})
                (found,) = objects(build({"install": job}), "Job").values()
                self.assertEqual(found["spec"]["suspend"], parked)

    def test_a_restart_on_failure_alone_makes_no_job(self):
        restart = {"restart_policy": {"condition": "on-failure"}}
        for extra in ({"restart": "on-failure"}, {"deploy": restart}):
            with self.subTest(extra):
                rendered = build({"app": service(**extra)})
                self.assertEqual({"app"}, set(objects(rendered, "Deployment")))

    def test_a_task_that_ends_serves_no_port(self):
        with self.assertRaisesRegex(RenderError, "serves nobody"):
            build({"app": service(restart="no", expose=["8080"])})

    def test_a_one_shot_is_a_job_before_its_dependents(self):
        done = {"migrate": {"condition": "service_completed_successfully"}}
        rendered = build({"web": service(depends_on=done), "migrate": service()})
        self.assertEqual(
            [[item["kind"] for item in wave] for wave in rendered.waves],
            [["Job"], ["Deployment"]],
        )

    def test_a_changed_job_gets_a_new_name(self):
        def name(image):
            job = service(image=image, restart="no")
            (found,) = objects(build({"migrate": job}), "Job")
            return found

        self.assertEqual(name("app:1"), name("app:1"))
        self.assertNotEqual(name("app:1"), name("app:2"))

    def test_a_cycle_fails(self):
        with self.assertRaisesRegex(RenderError, "wait for each other"):
            build({"a": service(depends_on=["b"]), "b": service(depends_on=["a"])})


class TestStorage(unittest.TestCase):
    MOUNT: ClassVar[dict] = {"volumes": ["data:/data"]}

    def test_a_replicated_volume_stops_the_old_pod_first(self):
        rendered = build(
            {"app": service(**self.MOUNT)}, REPLICATED, volumes={"data": {}}
        )
        strategy = objects(rendered, "Deployment")["app"]["spec"]["strategy"]
        self.assertEqual(strategy, {"type": "Recreate"})
        claim = objects(rendered, "PersistentVolumeClaim")["data"]["spec"]
        self.assertEqual(claim["accessModes"], ["ReadWriteOnce"])
        self.assertEqual(claim["resources"]["requests"]["storage"], "5Gi")

    def test_a_new_pod_waits_until_the_old_one_has_left_the_volume(self):
        rendered = build(
            {"app": service(**self.MOUNT)}, REPLICATED, volumes={"data": {}}
        )
        affinity = pod(rendered)["spec"]["affinity"]["podAntiAffinity"]
        (rule,) = affinity["requiredDuringSchedulingIgnoredDuringExecution"]
        self.assertEqual("kubernetes.io/hostname", rule["topologyKey"])
        self.assertEqual(
            objects(rendered, "Deployment")["app"]["spec"]["selector"],
            rule["labelSelector"],
        )

    def test_a_pod_without_a_volume_waits_for_no_other(self):
        spec = pod(build({"app": service(tmpfs=["/tmp"])}))["spec"]
        self.assertNotIn("affinity", spec)

    def test_a_replicated_volume_takes_one_replica(self):
        with self.assertRaisesRegex(RenderError, "3 replicas"):
            build(
                {"app": service(deploy={"replicas": 3}, **self.MOUNT)},
                REPLICATED,
                volumes={"data": {}},
            )

    def test_services_of_one_volume_run_on_one_server(self):
        chain = {
            "web": service(volumes=["data:/data", "cache:/cache:ro"]),
            "worker": service(**self.MOUNT),
            "beat": service(volumes=["cache:/cache"]),
            "alone": service(volumes=["own:/own"]),
        }
        rendered = build(chain, SEVERAL, volumes={key: {} for key in SEVERAL})
        found = {
            name: item["spec"]["template"]
            for name, item in objects(rendered, "Deployment").items()
        }
        self.assertNotIn("podAffinity", found["alone"]["spec"]["affinity"])
        for name in ("web", "worker", "beat"):
            with self.subTest(name):
                together = found[name]["spec"]["affinity"]["podAffinity"]
                (rule,) = together["requiredDuringSchedulingIgnoredDuringExecution"]
                self.assertEqual("kubernetes.io/hostname", rule["topologyKey"])
                for other in ("web", "worker", "beat"):
                    self.assertLessEqual(
                        rule["labelSelector"]["matchLabels"].items(),
                        found[other]["metadata"]["labels"].items(),
                    )
                self.assertFalse(
                    rule["labelSelector"]["matchLabels"].items()
                    <= found["alone"]["metadata"]["labels"].items()
                )

    def test_a_pod_of_a_group_waits_for_the_old_one_of_its_own_service_alone(self):
        names = ("a", "b", "c")
        rendered = self.together(**dict.fromkeys(names, self.MOUNT))
        found = {
            name: item["spec"]["template"]
            for name, item in objects(rendered, "Deployment").items()
        }
        for name in names:
            affinity = found[name]["spec"]["affinity"]
            self.assertEqual({"podAffinity", "podAntiAffinity"}, set(affinity))
            (rule,) = affinity["podAntiAffinity"][
                "requiredDuringSchedulingIgnoredDuringExecution"
            ]
            wanted = rule["labelSelector"]["matchLabels"].items()
            kept_apart = [
                other
                for other in names
                if wanted <= found[other]["metadata"]["labels"].items()
            ]
            with self.subTest(name):
                self.assertEqual([name], kept_apart)

    def test_a_task_runs_beside_the_services_of_its_volume(self):
        rendered = build(
            {"app": service(**self.MOUNT), "seed": service(restart="no", **self.MOUNT)},
            REPLICATED,
            volumes={"data": {}},
        )
        (job,) = objects(rendered, "Job").values()
        self.assertIn("podAffinity", job["spec"]["template"]["spec"]["affinity"])

    def together(self, **services):
        return build(
            {name: service(**extra) for name, extra in services.items()},
            SEVERAL,
            files={"/srv/key": b"key"},
            volumes={key: {} for key in SEVERAL},
            configs={"key": {"file": "/srv/key"}},
        )

    def test_a_volume_of_several_services_has_one_owner(self):
        reads = {"volumes": ["data:/data:ro"]}
        private = [{"source": "key", "target": "/key", "gid": "50", "mode": "0400"}]
        writes = {"user": "10:20", **self.MOUNT}
        for name, other, reason in (
            ("user", {"user": "30:20", **self.MOUNT}, "user 30 writes to it too"),
            ("group", {"user": "10:40", **self.MOUNT}, "to group 40"),
            ("reader", {"user": "30:40", **reads}, "to group 40"),
            ("file", {"user": "10:20", "configs": private, **self.MOUNT}, "group 50"),
        ):
            with self.subTest(name), self.assertRaises(RenderError) as caught:
                self.together(a=writes, b=other)
            for part in ("'b'", "'volumes'", "'data'", "'a'", reason):
                self.assertIn(part, str(caught.exception))

    def test_a_service_may_read_the_volume_of_another_user(self):
        rendered = self.together(
            reader={"user": "30:20", "volumes": ["data:/data:ro"]},
            owner={"user": "10:20", **self.MOUNT},
        )
        self.assertEqual({"reader", "owner"}, set(objects(rendered, "Deployment")))

    def test_two_volumes_make_two_groups(self):
        rendered = self.together(
            a=self.MOUNT,
            b=self.MOUNT,
            c={"user": "30:40", "volumes": ["cache:/cache"]},
            d={"user": "30:40", "volumes": ["cache:/cache"]},
        )
        marks = {
            name: item["spec"]["template"]["metadata"]["labels"][VOLUMES_LABEL]
            for name, item in objects(rendered, "Deployment").items()
        }
        self.assertEqual({"a": "a", "b": "a", "c": "c", "d": "c"}, marks)
        for name, item in objects(rendered, "Deployment").items():
            with self.subTest(name):
                chosen = item["spec"]["selector"]["matchLabels"]
                self.assertNotIn(VOLUMES_LABEL, chosen)

    def test_a_service_of_a_shared_volume_runs_once(self):
        for deploy, key in (
            ({"replicas": 2}, "deploy.replicas"),
            ({"mode": "global"}, "deploy.mode"),
        ):
            with self.subTest(key), self.assertRaises(RenderError) as caught:
                self.together(a=self.MOUNT, b={"deploy": deploy, **self.MOUNT})
            for part in ("'b'", repr(key)):
                self.assertIn(part, str(caught.exception))

    def locked(self, command):
        return [
            path for program, path in itertools.pairwise(command) if program == "flock"
        ]

    def test_only_a_volume_of_several_services_is_filled_under_a_lock(self):
        rendered = build(
            {
                "a": service(volumes=["own:/own", "data:/data"]),
                "b": service(**self.MOUNT),
                "alone": service(volumes=["cache:/cache"]),
            },
            SEVERAL,
            volumes={key: {} for key in SEVERAL},
        )
        commands = {
            name: item["spec"]["template"]["spec"]["initContainers"][0]["command"]
            for name, item in objects(rendered, "Deployment").items()
        }
        locks = {name: self.locked(command) for name, command in commands.items()}
        self.assertEqual(
            {"a": ["/.infinito-volumes/1"], "b": ["/.infinito-volumes/0"], "alone": []},
            locks,
        )

    def test_every_pod_takes_the_locks_of_two_volumes_in_one_order(self):
        rendered = self.together(
            a={"volumes": ["data:/data", "cache:/cache"]},
            b={"volumes": ["cache:/cache", "data:/data"]},
        )
        orders = []
        for item in objects(rendered, "Deployment").values():
            step = item["spec"]["template"]["spec"]["initContainers"][0]
            mounted = {m["mountPath"]: m["name"] for m in step["volumeMounts"]}
            orders.append([mounted[path] for path in self.locked(step["command"])])
        self.assertEqual([["cache", "data"]] * 2, orders)

    def test_a_shared_volume_serves_several_pods(self):
        rendered = build(
            {"a": service(**self.MOUNT), "b": service(**self.MOUNT)},
            SHARED,
            volumes={"data": {}},
        )
        claim = objects(rendered, "PersistentVolumeClaim")["data"]["spec"]
        self.assertEqual(claim["accessModes"], ["ReadWriteMany"])

    def test_a_user_other_than_root_may_write_to_its_volume(self):
        for user, group in {"10:20": 20, "10": 10}.items():
            with self.subTest(user):
                rendered = build(
                    {"app": service(user=user, **self.MOUNT)},
                    REPLICATED,
                    volumes={"data": {}},
                )
                security = pod(rendered)["spec"]["securityContext"]
                self.assertEqual(security.get("fsGroup"), group)

    def test_a_volume_is_filled_before_the_app_and_by_its_user(self):
        rendered = build(
            {"app": service(user="10:20", **self.MOUNT)},
            REPLICATED,
            volumes={"data": {}},
        )
        (filler,) = pod(rendered)["spec"]["initContainers"]
        self.assertEqual(filler["image"], container(rendered)["image"])
        self.assertEqual(filler["securityContext"]["runAsUser"], 10)
        self.assertNotIn("initContainers", pod(build({"app": service()}))["spec"])

    def test_nothing_of_the_app_runs_before_the_network_rules_count(self):
        rendered = build(
            {
                "app": service(user="10:20", **self.MOUNT),
                "task": service(restart="no"),
            },
            REPLICATED,
            waiter="shell:1",
            volumes={"data": {}},
        )
        templates = [
            item["spec"]["template"]["spec"] for wave in rendered.waves for item in wave
        ]
        self.assertEqual(len(templates), 2)
        for spec in templates:
            first, *others = spec["initContainers"]
            self.assertEqual(first["image"], "shell:1")
            self.assertNotIn("volumeMounts", first)
            self.assertNotEqual(first["securityContext"]["runAsUser"], 0)
            self.assertNotIn("shell:1", [step["image"] for step in others])

    def test_a_volume_without_a_class_fails(self):
        with self.assertRaisesRegex(RenderError, "no class and size"):
            build({"app": service(**self.MOUNT)}, volumes={"data": {}})

    def test_a_file_the_deploy_wrote_becomes_a_secret(self):
        def rendered(content):
            return build(
                {"app": service(volumes=["/opt/app/Proxy.cfg:/proxy.cfg"])},
                files={"/opt/app/Proxy.cfg": content},
            )

        first, second = rendered(b"one"), rendered(b"two")
        mount = container(first)["volumeMounts"][0]
        self.assertEqual((mount["mountPath"], mount["readOnly"]), ("/proxy.cfg", True))
        (volume,) = pod(first)["spec"]["volumes"]
        self.assertEqual(mount["name"], volume["name"])
        self.assertIn(volume["secret"]["secretName"], objects(first, "Secret"))
        self.assertNotEqual(pod(first), pod(second))

    def test_a_pod_that_still_runs_keeps_the_files_it_started_with(self):
        def names(content):
            rendered = build(
                {"app": service(volumes=["/opt/app/conf.d:/etc/conf.d:ro"])},
                files={"/opt/app/conf.d/one.conf": content},
            )
            found = objects(rendered, "Secret")
            self.assertTrue(all(item["immutable"] for item in found.values()))
            return set(found)

        self.assertEqual(names(b"1"), names(b"1"))
        self.assertTrue(names(b"1").isdisjoint(names(b"2")))

    def test_a_change_in_a_written_folder_rolls_the_pod(self):
        def rendered(files):
            return build(
                {"app": service(volumes=["/opt/app/conf.d:/etc/conf.d:ro"])},
                files=files,
            )

        one = {"/opt/app/conf.d/one.conf": b"1"}
        first = rendered(one)
        self.assertEqual(
            container(first)["volumeMounts"][0]["mountPath"], "/etc/conf.d"
        )
        source = pod(first)["spec"]["volumes"][0]["projected"]["sources"][0]["secret"]
        self.assertIn(source["name"], objects(first, "Secret"))
        for changed in (
            {"/opt/app/conf.d/one.conf": b"2"},
            {**one, "/opt/app/conf.d/two.conf": b"2"},
        ):
            with self.subTest(sorted(changed)):
                self.assertNotEqual(pod(first), pod(rendered(changed)))

    def test_a_folder_the_service_writes_to_needs_a_volume(self):
        with self.assertRaisesRegex(RenderError, "may write to"):
            build(
                {"app": service(volumes=["/opt/app/data:/data"])},
                files={"/opt/app/data/seed": b"1"},
            )

    def test_a_host_path_is_refused(self):
        with self.assertRaisesRegex(RenderError, "host file system"):
            build({"app": service(volumes=["/srv/x:/x"])})


class TestProbes(unittest.TestCase):
    def test_the_health_check_becomes_startup_and_readiness(self):
        app = container(build({"app": service(healthcheck=CHECK)}))
        self.assertEqual(app["readinessProbe"]["failureThreshold"], 3)
        self.assertEqual(app["readinessProbe"]["periodSeconds"], 30)
        self.assertEqual(app["startupProbe"]["failureThreshold"], 7)
        self.assertNotIn("livenessProbe", app)

    def test_the_startup_probe_asks_at_the_start_interval(self):
        check = {**CHECK, "start_interval": "5s"}
        app = container(build({"app": service(healthcheck=check)}))
        self.assertEqual(app["startupProbe"]["periodSeconds"], 5)
        self.assertEqual(app["startupProbe"]["failureThreshold"], 42)
        self.assertEqual(app["readinessProbe"]["periodSeconds"], 30)

    def test_a_shell_check_runs_in_a_shell(self):
        check = {**CHECK, "test": ["CMD-SHELL", "a || b"]}
        command = container(build({"app": service(healthcheck=check)}))[
            "readinessProbe"
        ]["exec"]["command"]
        self.assertEqual(command, ["/bin/sh", "-c", "a || b"])

    def test_durations(self):
        self.assertEqual(seconds("1m30s"), 90)
        self.assertEqual(seconds(5), 5)
        with self.assertRaises(RenderError):
            seconds("soon")


class TestContent(unittest.TestCase):
    CONFIG: ClassVar[dict] = {"configs": {"conf": {"file": "/cfg/app.conf"}}}

    def services(self):
        return {
            "app": service(
                env_file=["/env/app.env"],
                configs=[{"source": "conf", "target": "/etc/app.conf"}],
            ),
            "other": service(),
        }

    def pods(self, files=None):
        rendered = build(self.services(), files=files, **self.CONFIG)
        return {name: pod(rendered, name) for name in ("app", "other")}

    def test_env_and_files_become_secrets(self):
        rendered = build(self.services(), **self.CONFIG)
        token = secret(rendered, "app-env")["data"]["TOKEN"]
        self.assertEqual(base64.b64decode(token), b"one")
        content = secret(rendered, "config-conf")["data"]["content"]
        self.assertEqual(base64.b64decode(content), b"mode = a\n")

    def test_changed_content_rolls_only_the_pods_that_use_it(self):
        before = self.pods()
        for path in FILES:
            with self.subTest(path):
                after = self.pods({path: FILES[path] + b"B=2\n"})
                self.assertNotEqual(before["app"], after["app"])
                self.assertEqual(before["other"], after["other"])

    def test_no_value_outside_a_secret(self):
        rendered = build(self.services(), **self.CONFIG)
        for item in rendered.manifests():
            if item["kind"] != "Secret":
                self.assertNotIn("one", str(item).split())

    def test_content_above_the_limit_names_the_file(self):
        with self.assertRaisesRegex(RenderError, "/cfg/app.conf"):
            build(
                self.services(),
                files={"/cfg/app.conf": b"x" * OBJECT_LIMIT},
                **self.CONFIG,
            )

    def test_a_file_for_one_user_needs_a_group(self):
        entry = {"source": "conf", "target": "/c", "uid": "10", "mode": 0o400}
        with self.assertRaisesRegex(RenderError, "needs a gid"):
            build({"app": service(configs=[entry])}, **self.CONFIG)
        rendered = build(
            {"app": service(configs=[{**entry, "gid": "20"}])}, **self.CONFIG
        )
        spec = pod(rendered)["spec"]
        self.assertEqual(spec["securityContext"]["fsGroup"], 20)
        self.assertEqual(spec["volumes"][0]["secret"]["defaultMode"], 0o440)

    def test_a_user_other_than_root_reads_its_private_file(self):
        entry = {"source": "conf", "target": "/c", "mode": "0400"}
        for user, group in {"10:20": 20, "10": 10}.items():
            with self.subTest(user):
                rendered = build(
                    {"app": service(user=user, configs=[entry])}, **self.CONFIG
                )
                security = pod(rendered)["spec"]["securityContext"]
                self.assertEqual(security.get("fsGroup"), group)


class TestNamespace(unittest.TestCase):
    def test_the_cluster_refuses_a_privileged_pod(self):
        (namespace,) = objects(build({"app": service()}), "Namespace").values()
        self.assertEqual(
            namespace["metadata"]["labels"]["pod-security.kubernetes.io/enforce"],
            "restricted",
        )

    def test_every_pod_runs_under_the_default_seccomp_profile(self):
        security = pod(build({"app": service()}))["spec"]["securityContext"]
        self.assertEqual(security["seccompProfile"], {"type": "RuntimeDefault"})


class TestNetwork(unittest.TestCase):
    def test_every_port_form_names_the_container_port(self):
        rendered = build(
            {
                "app": service(
                    ports=["127.0.0.1:8080:80", "127.0.0.1:53:5353/udp"],
                    expose=["9000"],
                )
            }
        )
        ports = objects(rendered, "Service")["app"]["spec"]["ports"]
        self.assertEqual(
            [(item["port"], item["protocol"]) for item in ports],
            [(80, "TCP"), (5353, "UDP"), (9000, "TCP")],
        )

    def test_a_port_open_on_every_address_is_refused(self):
        for port in (
            "25:25",
            "0.0.0.0:25:25",
            {"target": 25, "published": 25, "mode": "host"},
        ):
            with (
                self.subTest(port=port),
                self.assertRaisesRegex(RenderError, "only the edge publishes"),
            ):
                build({"app": service(ports=[port])})

    def test_the_entry_point_opens_its_ports_on_every_server(self):
        public = {"target": 443, "published": 443, "mode": "host"}
        rendered = build(
            {
                "app": service(
                    ports=[public], expose=["9145"], deploy={"mode": "global"}
                )
            },
            role=ENTRY,
        )
        services = objects(rendered, "Service")
        public, inside = (services[name]["spec"] for name in ("app-public", "app"))
        self.assertEqual(public["type"], "LoadBalancer")
        self.assertEqual(public["externalTrafficPolicy"], "Local")
        self.assertEqual([443], [port["port"] for port in public["ports"]])
        self.assertNotIn("type", inside)
        self.assertEqual({443, 9145}, {port["port"] for port in inside["ports"]})
        self.assertEqual(public["selector"], inside["selector"])
        opened = objects(rendered, "NetworkPolicy")["opens-app"]["spec"]["ingress"]
        self.assertEqual(opened, [{"ports": [{"port": 443, "protocol": "TCP"}]}])
        self.assertIn("app", objects(rendered, "DaemonSet"))

    def test_the_new_entry_point_runs_before_the_old_one_stops(self):
        rendered = build({"app": service(deploy={"mode": "global"})}, role=ENTRY)
        strategy = objects(rendered, "DaemonSet")["app"]["spec"]["updateStrategy"]
        self.assertEqual(
            strategy["rollingUpdate"], {"maxSurge": 1, "maxUnavailable": 0}
        )

    def test_the_old_entry_point_answers_until_no_visitor_is_sent_to_it(self):
        rendered = build({"app": service(deploy={"mode": "global"})}, role=ENTRY)
        pod = objects(rendered, "DaemonSet")["app"]["spec"]["template"]["spec"]
        pause = pod["containers"][0]["lifecycle"]["preStop"]["sleep"]["seconds"]
        self.assertGreater(pause, 0)
        self.assertLess(pause, pod.get("terminationGracePeriodSeconds", 30))

    def test_a_port_of_one_address_never_opens_to_everyone(self):
        for address in ("10.0.0.1", "[2001:db8::1]"):
            with (
                self.subTest(address),
                self.assertRaisesRegex(RenderError, "one address of the server"),
            ):
                build({"app": service(ports=[f"{address}:9000:9000"])}, role=ENTRY)
        for address in ("0.0.0.0", "[::]"):  # noqa: S104  test string, not a bind
            with self.subTest(address):
                build({"app": service(ports=[f"{address}:443:443"])}, role=ENTRY)

    def test_a_port_on_loopback_and_on_every_address_is_public(self):
        ports = ["127.0.0.1:443:443", "443:443"]
        for order in (ports, ports[::-1]):
            with self.subTest(order):
                rendered = build({"app": service(ports=order)}, role=ENTRY)
                spec = objects(rendered, "Service")["app-public"]["spec"]
                self.assertEqual(spec["type"], "LoadBalancer")

    def test_a_public_port_keeps_its_number(self):
        with self.assertRaisesRegex(RenderError, "changes the number"):
            build({"app": service(ports=["443:8443"])}, role=ENTRY)

    def test_one_copy_per_server_takes_no_replicated_volume(self):
        with self.assertRaisesRegex(RenderError, "one copy per server"):
            build(
                {"app": service(volumes=["data:/data"], deploy={"mode": "global"})},
                REPLICATED,
                volumes={"data": None},
            )

    def test_a_service_without_a_public_port_is_not_reached_from_outside(self):
        rendered = build({"app": service(expose=["8080"])}, role=ENTRY)
        self.assertEqual({"app"}, set(objects(rendered, "Service")))

    def test_a_service_without_a_port_still_resolves(self):
        rendered = build({"app": service()})
        self.assertEqual(
            objects(rendered, "Service")["app"]["spec"]["clusterIP"], "None"
        )


if __name__ == "__main__":
    unittest.main()
