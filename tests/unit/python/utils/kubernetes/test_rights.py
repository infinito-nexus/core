# covers: utils/kubernetes/** utils/roles/mapping.py tests/unit/python/utils/kubernetes/test_render.py
import unittest

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import Rights
from utils.kubernetes.rights import declared_rights, problems, role_rights
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from .test_render import (
    ENTRY,
    REPLICATED,
    ROLE,
    build,
    container,
    objects,
    pod,
    service,
)

LEVEL = "pod-security.kubernetes.io/enforce"
REDIS_FILE = f"roles/svc-db-redis/{ROLE_FILE_META_SERVICES}"
ROOT = {"app": Rights(reason="it starts other users")}


def level(rendered):
    (namespace,) = objects(rendered, "Namespace").values()
    return namespace["metadata"]["labels"][LEVEL]


class TestAccount(unittest.TestCase):
    def test_a_service_without_a_user_is_told_what_to_write_where(self):
        for user in (None, "", "0:0", "0"):
            with (
                self.subTest(user),
                self.assertRaisesRegex(
                    RenderError,
                    f"'app'.*roles/{ROLE}/meta/services.yml.*rights.*user",
                ),
            ):
                build({"app": service(user=user)})

    def test_the_number_in_meta_stands_for_a_missing_one_and_for_root(self):
        for user in (None, "0:0"):
            with self.subTest(user):
                rendered = build(
                    {"app": service(user=user)}, rights={"app": Rights(user="7:8")}
                )
                security = container(rendered)["securityContext"]
                self.assertEqual(
                    (security["runAsUser"], security["runAsGroup"]), (7, 8)
                )

    def test_a_number_in_both_places_is_refused(self):
        with self.assertRaisesRegex(RenderError, "keep one of them"):
            build({"app": service(user="7")}, rights={"app": Rights(user="7")})


class TestRestricted(unittest.TestCase):
    def test_every_container_gets_the_full_set(self):
        rendered = build(
            {"app": service(user="10:20", volumes=["data:/data"])},
            REPLICATED,
            volumes={"data": {}},
        )
        spec = pod(rendered)["spec"]
        expected = {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
            "runAsNonRoot": True,
            "runAsUser": 10,
            "runAsGroup": 20,
        }
        for item in (*spec["containers"], *spec["initContainers"]):
            with self.subTest(item["name"]):
                self.assertEqual(item["securityContext"], expected)
        self.assertFalse(spec["automountServiceAccountToken"])
        self.assertEqual(level(rendered), "restricted")
        self.assertEqual(objects(rendered, "ValidatingAdmissionPolicy"), {})

    def test_an_added_capability_needs_a_service_that_runs_as_root(self):
        for added in (["CHOWN"], ["NET_BIND_SERVICE", "CHOWN"]):
            with (
                self.subTest(added),
                self.assertRaisesRegex(RenderError, "'cap_add'.*CHOWN"),
            ):
                build({"app": service(cap_add=added)})
        rendered = build({"app": service(user="0:0", cap_add=["CHOWN"])}, rights=ROOT)
        self.assertEqual(
            container(rendered)["securityContext"]["capabilities"],
            {"drop": ["ALL"], "add": ["CHOWN"]},
        )

    def test_a_program_with_the_capability_of_a_low_port_may_start(self):
        rendered = build({"app": service(cap_add=["NET_BIND_SERVICE"])})
        security = container(rendered)["securityContext"]
        self.assertEqual(
            security["capabilities"], {"drop": ["ALL"], "add": ["NET_BIND_SERVICE"]}
        )
        self.assertIs(security["allowPrivilegeEscalation"], False)
        self.assertEqual(security["runAsUser"], 10)

    def test_each_named_folder_is_an_empty_one_on_the_disk(self):
        rights = {"app": Rights(user="7", writable=("/tmp", "/var/run"))}
        rendered = build({"app": service(user=None)}, rights=rights)
        volumes = {item["name"]: item for item in pod(rendered)["spec"]["volumes"]}
        found = {
            mount["mountPath"]: volumes[mount["name"]]["emptyDir"]
            for mount in container(rendered)["volumeMounts"]
        }
        self.assertEqual(found, {"/tmp": {}, "/var/run": {}})

    def test_a_filled_folder_starts_with_the_files_of_the_image(self):
        rights = {"app": Rights(user="7", writable=("/run",), filled=("/etc/x",))}
        rendered = build({"app": service(user=None)}, rights=rights)
        spec = pod(rendered)["spec"]
        volumes = {item["name"]: item for item in spec["volumes"]}
        mounted = {
            mount["mountPath"]: mount for mount in container(rendered)["volumeMounts"]
        }
        volume = mounted["/etc/x"]["name"]
        self.assertEqual(volumes[volume]["emptyDir"], {})
        (step,) = spec["initContainers"]
        ((path, target),) = [step["command"][4:]]
        self.assertEqual(path, "/etc/x")
        self.assertEqual(
            step["volumeMounts"],
            [{"name": volume, "mountPath": target.rpartition("/")[0]}],
        )
        self.assertEqual(mounted["/etc/x"]["subPath"], target.rpartition("/")[2])
        self.assertNotIn("subPath", mounted["/run"])
        self.assertEqual(step["securityContext"]["runAsUser"], 7)

    def test_no_step_runs_in_the_image_for_a_volume_that_starts_empty(self):
        services = {"app": service(user=None, volumes=["data:/data"])}
        kept = {"volumes": {"data": {}}}
        named = Rights(user="7", empty=("/data/",))
        with_step = build(
            services, REPLICATED, rights={"app": Rights(user="7")}, **kept
        )
        self.assertEqual(len(pod(with_step)["spec"]["initContainers"]), 1)
        rendered = build(services, REPLICATED, rights={"app": named}, **kept)
        self.assertNotIn("initContainers", pod(rendered)["spec"])
        self.assertEqual(
            [mount["mountPath"] for mount in container(rendered)["volumeMounts"]],
            ["/data"],
        )

    def test_an_empty_folder_that_is_no_volume_is_refused(self):
        for extra in ({}, {"tmpfs": ["/data"]}):
            with (
                self.subTest(extra),
                self.assertRaisesRegex(RenderError, "'rights.empty'.*is no volume"),
            ):
                build(
                    {"app": service(**extra)}, rights={"app": Rights(empty=("/data",))}
                )

    def test_the_group_of_the_user_reads_the_files_of_the_deploy(self):
        rendered = build(
            {"app": service(volumes=["/opt/app/tls.key:/tls.key:ro"])},
            files={"/opt/app/tls.key": b"key"},
        )
        self.assertEqual(pod(rendered)["spec"]["securityContext"]["fsGroup"], 20)

    def test_a_folder_that_is_mounted_already_is_refused(self):
        for named, extra in (
            (Rights(writable=("/run",)), {"tmpfs": ["/run"]}),
            (Rights(writable=("/a.b", "/a-b")), {}),
            (Rights(writable=("/run",), filled=("/run",)), {}),
        ):
            rights = {"app": named}
            with (
                self.subTest(named),
                self.assertRaisesRegex(RenderError, "mounted already"),
            ):
                build({"app": service(**extra)}, rights=rights)

    def test_a_low_port_is_free_for_a_user_other_than_root(self):
        ports = ["127.0.0.1:8001:80", "127.0.0.1:8002:443"]
        security = pod(build({"app": service(ports=ports)}))["spec"]["securityContext"]
        self.assertEqual(
            security["sysctls"],
            [{"name": "net.ipv4.ip_unprivileged_port_start", "value": "80"}],
        )
        high = build({"app": service(ports=["127.0.0.1:8001:8080"])})
        self.assertNotIn("sysctls", pod(high)["spec"]["securityContext"])

    def test_a_low_port_that_stays_closed_to_root_is_refused_by_name(self):
        ports = ["127.0.0.1:8001:443", "127.0.0.1:8002:80"]
        start = "net.ipv4.ip_unprivileged_port_start"
        for closed in ({}, {"cap_add": ["CHOWN"]}, {"sysctls": {start: 443}}):
            with (
                self.subTest(closed),
                self.assertRaisesRegex(
                    RenderError, f"{ROLE}.*'app'.*'ports'.* 80 .*NET_BIND_SERVICE"
                ),
            ):
                build({"app": service(user="0:0", ports=ports, **closed)}, rights=ROOT)

    def test_a_low_port_that_is_open_to_root_is_rendered(self):
        start = "net.ipv4.ip_unprivileged_port_start"
        for extra in (
            {"ports": ["127.0.0.1:8001:80"], "cap_add": ["NET_BIND_SERVICE"]},
            {"ports": ["127.0.0.1:8001:80"], "sysctls": {start: 80}},
            {"ports": ["127.0.0.1:8001:8080"]},
        ):
            with self.subTest(extra):
                build({"app": service(user="0:0", **extra)}, rights=ROOT)


class TestServiceAccount(unittest.TestCase):
    def test_only_a_service_with_an_account_gets_a_token(self):
        rendered = build(
            {"app": service(), "other": service()},
            rights={"app": Rights(account="caller")},
            waiter="shell:1",
        )
        for name, account in (("app", "caller"), ("other", None)):
            with self.subTest(name):
                spec = pod(rendered, name)["spec"]
                self.assertEqual(spec.get("serviceAccountName"), account)
                self.assertIs(spec["automountServiceAccountToken"], bool(account))
                (step,) = spec["initContainers"]
                told = step["command"][step["command"].index("sh", 1) + 1 :]
                self.assertEqual(told[1:], ["open" if account else "closed"])


class TestException(unittest.TestCase):
    def rendered(self, **extra):
        services = {
            "app": service(user="0:0", **extra),
            "other": service(),
        }
        return build(services, rights=ROOT, role=extra.pop("role", ROLE))

    def test_the_namespace_gets_baseline_and_a_policy(self):
        rendered = self.rendered()
        self.assertEqual(level(rendered), "baseline")
        self.assertFalse(container(rendered)["securityContext"]["runAsNonRoot"])
        self.assertTrue(container(rendered, "other")["securityContext"]["runAsNonRoot"])
        kinds = [item["kind"] for item in rendered.base[:3]]
        self.assertEqual(
            kinds,
            [
                "Namespace",
                "ValidatingAdmissionPolicy",
                "ValidatingAdmissionPolicyBinding",
            ],
        )

    def test_the_policy_names_only_the_workload_with_the_exception(self):
        (policy,) = objects(self.rendered(), "ValidatingAdmissionPolicy").values()
        network, _rise, root, added = policy["spec"]["validations"]
        self.assertIn("hostNetwork", network["expression"])
        self.assertIn("== 'app'", root["expression"])
        self.assertIn("'^app-[a-z0-9]+$'", root["expression"])
        self.assertNotIn("other", root["expression"])
        self.assertIn("ephemeralContainers", added["expression"])
        (binding,) = objects(
            self.rendered(), "ValidatingAdmissionPolicyBinding"
        ).values()
        self.assertEqual(
            binding["spec"]["matchResources"]["namespaceSelector"]["matchLabels"],
            {"kubernetes.io/metadata.name": ROLE},
        )
        self.assertEqual(binding["spec"]["validationActions"], ["Deny"])

    def test_an_exception_nobody_needs_is_refused(self):
        for user, rights in (
            ("7", Rights(reason="old")),
            (None, Rights(user="7", reason="old")),
        ):
            with (
                self.subTest(user),
                self.assertRaisesRegex(RenderError, "has no use; remove it"),
            ):
                build({"app": service(user=user)}, rights={"app": rights})

    def test_a_job_and_a_copy_per_server_are_named_exactly(self):
        job = build({"app": service(user="0", restart="no")}, rights=ROOT)
        (name,) = objects(job, "Job")
        everywhere = build(
            {"app": service(user="0", deploy={"mode": "global"})},
            rights=ROOT,
            role=ENTRY,
        )
        for rendered, exact in ((job, name), (everywhere, "app")):
            with self.subTest(exact):
                (policy,) = objects(rendered, "ValidatingAdmissionPolicy").values()
                root = policy["spec"]["validations"][2]["expression"]
                self.assertIn(f"o.name == '{exact}'", root)


class TestDeclared(unittest.TestCase):
    def test_the_blocks_of_the_services_are_read(self):
        found = declared_rights(
            ROLE,
            {
                "app": {
                    "rights": {
                        "user": "7:8",
                        "writable": ["/tmp"],
                        "filled": ["/etc/x"],
                        "empty": ["/data"],
                    }
                },
                "caller": {
                    "rights": {"account": {"name": "caller", "reason": "it lists"}}
                },
                "plain": {"min_storage": "1GB"},
                "scanned": {"security": {"suppressions": []}},
            },
        )
        self.assertEqual(
            found,
            {
                "app": Rights(
                    user="7:8",
                    writable=("/tmp",),
                    filled=("/etc/x",),
                    empty=("/data",),
                ),
                "caller": Rights(account="caller"),
            },
        )

    def test_a_wrong_block_is_refused_with_its_service(self):
        for block, part in (
            ({"usr": 1}, "usr is unknown"),
            ({"user": "tika"}, "must be numbers"),
            ({"user": 620}, "in quotes"),
            ({"user": "0"}, "needs rights.exception.reason"),
            ({"writable": "/tmp"}, "must list"),
            ({"writable": ["tmp"]}, "must list"),
            ({"writable": ["/a/../etc"]}, "must list"),
            ({"filled": "/etc/nginx"}, "rights.filled must list"),
            ({"filled": ["/"]}, "rights.filled must list"),
            ({"empty": "/data"}, "rights.empty must list"),
            ({"account": "caller"}, "name of a service account"),
            ({"account": {"name": "No_name", "reason": "x"}}, "name of a service"),
            ({"account": {"reason": "x"}}, "name of a service account"),
            ({"account": {"name": "caller"}}, "must name in reason"),
            ({"account": {"name": "caller", "reason": " "}}, "must name in reason"),
            (
                {"account": {"name": "caller", "reason": "x", "admin": True}},
                "only the keys name and reason",
            ),
            ({"exception": {}}, "must name in reason"),
            ({"exception": {"reason": " "}}, "must name in reason"),
            ({"exception": {"reason": "x", "host": True}}, "only the key reason"),
            ([], "must be a mapping"),
        ):
            with self.subTest(block):
                self.assertEqual(len(problems(block)), 1)
                with self.assertRaisesRegex(RenderError, f"'app'.*{part}"):
                    declared_rights(ROLE, {"app": {"rights": block}})


class TestEmbedded(unittest.TestCase):
    def rights(self, answers, services=None, composed=None):
        """
        Args:
            answers: what a lookup returns, by its name and terms.
            services: the services of the consuming role's configuration.
            composed: the services of its Compose model, one per shared template
                by default.

        Returns:
            Its rights.
        """

        def ask(name, *terms):
            if name == "config":
                provider, path, default = terms
                return answers.get((provider, path), default)
            return answers.get((name, *terms), False)

        names = ("database", "redis", "seaweedfs", "sso-proxy", "sso-proxy-tor")
        return role_rights(
            ROLE,
            services or {},
            composed or {name: {"image": name} for name in names},
            ask,
        )

    def test_each_shared_service_runs_as_the_providing_role_names_it(self):
        found = self.rights(
            {
                ("database", ROLE, "local"): True,
                ("database", ROLE, "host"): "database",
                ("database", ROLE, "type"): "postgres",
                ("database", ROLE, "id"): "svc-db-postgres",
                ("svc-db-postgres", "services.postgres.rights"): {
                    "user": "1:1",
                    "writable": ["/run"],
                },
                ("objstore", ROLE, "local"): True,
                ("objstore", ROLE, "engine"): "seaweedfs",
                ("objstore", ROLE, "id"): "web-svc-seaweedfs",
                ("web-svc-seaweedfs", "services.seaweedfs.rights"): {"user": "2:2"},
                ("sso", ROLE, "is_proxy_gated"): True,
                ("sso", ROLE, "proxy_instances"): [
                    {"service": "sso-proxy"},
                    {"service": "sso-proxy-tor"},
                ],
                ("web-app-keycloak", "services.sso_proxy.rights"): {"user": "3:3"},
                ("svc-db-redis", "services.redis.rights"): {"user": "4:4"},
            }
        )
        self.assertEqual(
            found,
            {
                "database": Rights(user="1:1", writable=("/run",)),
                "seaweedfs": Rights(user="2:2"),
                "sso-proxy": Rights(user="3:3"),
                "sso-proxy-tor": Rights(user="3:3"),
                "redis": Rights(user="4:4"),
            },
        )

    def test_a_service_of_the_role_itself_gets_nothing_from_outside(self):
        named = {("svc-db-redis", "services.redis.rights"): {"user": "4:4"}}
        self.assertEqual(self.rights(named), {})

    def test_what_the_role_declares_itself_counts_alone(self):
        found = self.rights(
            {
                ("engine", "redis", ROLE, "local"): True,
                ("svc-db-redis", "services.redis.rights"): {
                    "user": "4:4",
                    "writable": ["/run"],
                },
            },
            {"redis": {"rights": {"user": "9:9"}}},
        )
        self.assertEqual(found, {"redis": Rights(user="9:9")})

    def test_the_role_may_name_the_user_beside_the_engine_it_picks(self):
        answers = {
            ("database", ROLE, "local"): True,
            ("database", ROLE, "host"): "database",
            ("database", ROLE, "type"): "postgres",
            ("database", ROLE, "id"): "svc-db-postgres",
            ("svc-db-postgres", "services.postgres.rights"): {"user": "4:4"},
        }
        own = {"postgres": {"version": "19", "rights": {"user": "9:9"}}}
        found = self.rights(answers, own)
        self.assertEqual(found["database"], Rights(user="9:9"))
        both = {"database": {}, "postgres": {}}
        found = self.rights(answers, own, both)
        self.assertEqual(found["database"], Rights(user="4:4"))
        self.assertEqual(found["postgres"], Rights(user="9:9"))

    def test_a_service_the_model_does_not_hold_is_left_out(self):
        local = {("engine", "redis", ROLE, "local"): True}
        self.assertEqual(self.rights(local, composed={"app": {}}), {})

    def test_a_missing_number_is_asked_from_the_providing_role(self):
        local = {("engine", "redis", ROLE, "local"): True}
        for user in (None, "0", 0, "root:root"):
            with (
                self.subTest(user),
                self.assertRaisesRegex(
                    RenderError,
                    f"{ROLE}: service 'redis'.*{REDIS_FILE}",
                ),
            ):
                self.rights(local, composed={"redis": {"user": user}})
        found = self.rights(local, composed={"redis": {"user": "5:5"}})
        self.assertEqual(found, {"redis": Rights()})

    def test_a_second_number_is_refused_with_the_file_of_the_first(self):
        with self.assertRaisesRegex(RenderError, f"'5:5'.*{REDIS_FILE} names '4:4'"):
            self.rights(
                {
                    ("engine", "redis", ROLE, "local"): True,
                    ("svc-db-redis", "services.redis.rights"): {"user": "4:4"},
                },
                composed={"redis": {"user": "5:5"}},
            )

    def test_an_exception_counts_in_the_providing_role_only(self):
        with self.assertRaisesRegex(RenderError, "run as root in svc-db-redis only"):
            self.rights(
                {
                    ("engine", "redis", ROLE, "local"): True,
                    ("svc-db-redis", "services.redis.rights"): {
                        "exception": {"reason": "it starts other users"}
                    },
                }
            )

    def test_a_service_account_counts_in_the_providing_role_only(self):
        with self.assertRaisesRegex(RenderError, "exists in svc-db-redis only"):
            self.rights(
                {
                    ("engine", "redis", ROLE, "local"): True,
                    ("svc-db-redis", "services.redis.rights"): {
                        "user": "4:4",
                        "account": {"name": "caller", "reason": "it lists"},
                    },
                }
            )


if __name__ == "__main__":
    unittest.main()
