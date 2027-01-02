# covers: roles/web-app-semaphore/files/python/** roles/svc-net-platform-monitoring/vars/main.yml roles/svc-prx-openresty/meta/volumes.yml roles/web-app-prometheus/meta/**
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import unittest
import unittest.mock as mock
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.parse import unquote

from ansible.errors import AnsibleFilterError

import plugins.filter.platform.monitoring as platform_filters
import utils.monitoring.addresses as addresses
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.openbao_client import OpenBaoError
from utils.platform_monitoring import (
    AGENT_KEY_PATTERN,
    FEDERATE_MATCHES,
    FEDERATED,
    GLOBAL_EXCEPTIONS,
    INTERNAL_NETWORKS,
    KINDS,
    ROLE,
    VARIABLE,
    agent_key_line,
    agent_key_reference,
    canonical_host,
    checkmk_host_name,
    configuration_base,
    digest_entry,
    digest_path,
    digest_reference,
    federate_matches,
    federation_domain,
    host_segment,
    internal_address,
    main,
    refusals,
    share,
    stack_host,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

platform_monitoring_agent_key_line = platform_filters.platform_monitoring_agent_key_line
platform_monitoring_share = platform_filters.platform_monitoring_share


def load_helper(path, name):
    """Args:
    path: a script of a role.
    name: the module name it loads under.

    Returns:
        The loaded module.
    """
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEMAPHORE_PYTHON = PROJECT_ROOT / "roles" / "web-app-semaphore" / "files" / "python"
MONITORING = SEMAPHORE_PYTHON / "monitor.py"
RELEASE_HOST = SEMAPHORE_PYTHON / "release" / "host.py"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
ROLE_VARS = ROLE_DIR / ROLE_FILE_VARS_MAIN
ALL_ON = dict.fromkeys(KINDS, True)
WORKSPACE = "0a1b2c3d-0000-4000-8000-00000000abcd"


class MemoryBao:
    """Args:
    held: ``(mount, path)`` to the fields each secret holds before the run.
    public_key: what ``read_all`` answers for every secret.
    """

    def __init__(self, held, public_key):
        self.held = dict(held)
        self.public_key = public_key
        self.writes = []

    def request(self, method, endpoint, _body):
        mount, kind, path = endpoint.split("/", 2)
        key = (unquote(mount), unquote(path))
        if method == "DELETE":
            self.held.pop(key, None)
            return 204, None
        assert (method, kind) == ("GET", "data"), (method, endpoint)
        if key not in self.held:
            return 404, None
        return 200, {"data": {"data": self.held[key]}}

    def write(self, mount, path, data):
        self.writes.append((mount, path, data))
        self.held[(mount, path)] = data

    def write_create_only(self, mount, path, data):
        if (mount, path) in self.held:
            return False
        self.write(mount, path, data)
        return True

    def read_all(self, _mount, _path):
        return {"public_key": self.public_key}

    def list_tree(self, _mount, _folder):
        return []


def converged_fields(host, token, public_key):
    """Args:
    host: MONITOR_HOST of an apply that shares every kind.
    token: the federation token the run mints.
    public_key: the platform monitoring public key OpenBao holds.

    Returns:
        ``(mount, path, field, value)`` of every field the monitoring
        template's ``converge_secrets`` writes to OpenBao for ``host``.
    """
    load_helper(MONITORING, "monitoring_converge_under_test")
    openbao = sys.modules["monitoring.openbao"]
    alias = f"ws-{WORKSPACE}"
    client = MemoryBao(
        {
            ("platform", f"monitoring/inventory/{alias}"): {
                "digest_file": digest_path("/etc/nginx/conf.d/")
            }
        },
        public_key,
    )
    openbao.converge_secrets(
        client,
        {
            "alias": alias,
            "action": "apply",
            "host": host,
            "label": None,
            "entry": {"prometheus": True, "share": dict.fromkeys(KINDS, True)},
        },
        lambda: token,
    )
    return [
        (mount, path, field, value)
        for mount, path, data in client.writes
        for field, value in data.items()
    ]


class ShareSchemaTests(unittest.TestCase):
    def test_an_absent_value_shares_every_kind(self):
        self.assertEqual(share(None), ALL_ON)
        self.assertEqual(refusals(None, VARIABLE), [])

    def test_an_absent_key_shares_its_kind(self):
        self.assertEqual(share({}), ALL_ON)
        self.assertEqual(share({"traffic": False}), {**ALL_ON, "traffic": False})

    def test_every_kind_switches_off_alone(self):
        for kind in KINDS:
            with self.subTest(kind):
                shared = share({kind: False})
                self.assertFalse(shared[kind])
                self.assertTrue(all(shared[other] for other in KINDS if other != kind))

    def test_an_unknown_key_is_refused(self):
        self.assertEqual(
            refusals({"agent": True, "logs": True}, VARIABLE),
            ["platform_monitoring.logs is no share kind"],
        )
        with self.assertRaises(ValueError):
            share({"logs": False})

    def test_a_kind_that_is_no_boolean_is_refused(self):
        for value in ("false", 0, 1, None, [], "yes"):
            with self.subTest(value=value):
                self.assertEqual(
                    refusals({"agent": value}, VARIABLE),
                    ["platform_monitoring.agent is no boolean"],
                )

    def test_a_value_that_is_no_mapping_is_refused(self):
        for value in (False, "all", ["agent"]):
            with self.subTest(value=value):
                self.assertEqual(len(refusals(value, "here")), 1)
                self.assertTrue(
                    refusals(value, "here")[0].startswith("here is no mapping")
                )


class FederateMatchTests(unittest.TestCase):
    def test_all_on_answers_every_federated_kind(self):
        self.assertEqual(
            federate_matches(ALL_ON),
            [selector for kind in FEDERATED for selector in FEDERATE_MATCHES[kind]],
        )

    def test_all_three_off_answers_nothing(self):
        self.assertEqual(
            federate_matches({**ALL_ON, **dict.fromkeys(FEDERATED, False)}), []
        )

    def test_a_kind_switched_off_drops_its_selectors_only(self):
        for kind in FEDERATED:
            with self.subTest(kind):
                selectors = federate_matches({**ALL_ON, kind: False})
                for other in FEDERATED:
                    for selector in FEDERATE_MATCHES[other]:
                        if other == kind:
                            self.assertNotIn(selector, selectors)
                        else:
                            self.assertIn(selector, selectors)

    def test_reachability_and_agent_add_no_series(self):
        self.assertEqual(
            federate_matches({**ALL_ON, "reachability": False, "agent": False}),
            federate_matches(ALL_ON),
        )

    def test_the_digest_reference_is_the_path_the_monitoring_template_writes(self):
        digest = hashlib.sha256(b"minted-token").hexdigest()
        written = [
            f"{mount}/{path}#{field}"
            for mount, path, field, value in converged_fields(
                "target", "minted-token", AgentKeyTests.KEY
            )
            if value == digest
        ]
        self.assertEqual(
            [digest_reference(WORKSPACE, "target")],
            [{"openbao": reference} for reference in written],
        )

    def test_the_agent_key_reference_is_the_path_the_monitoring_template_mirrors(self):
        written = [
            f"{mount}/{path}#{field}"
            for mount, path, field, value in converged_fields(
                "2001:db8::1", "minted-token", AgentKeyTests.KEY
            )
            if value == AgentKeyTests.KEY
        ]
        self.assertEqual(
            [agent_key_reference(WORKSPACE, "2001:db8::1")],
            [{"openbao": reference} for reference in written],
        )

    def test_the_digest_sits_in_the_nginx_configuration_base(self):
        base = "/etc/nginx/conf.d/"
        self.assertEqual(Path(digest_path(base)).parent, Path(base))


class AgentKeyTests(unittest.TestCase):
    KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyMaterial0123456789abcdefgh"

    def test_the_line_runs_the_agent_only_from_the_checkmk_address(self):
        line = agent_key_line(f"{self.KEY} platform@checkmk", "192.0.2.7", WORKSPACE)
        self.assertEqual(
            line,
            f"command=\"echo '<<<infinito_workspace>>>'; echo ws-{WORKSPACE}; "
            f'exec check_mk_agent",restrict,from="192.0.2.7" {self.KEY} '
            "infinito-platform-monitoring",
        )
        self.assertRegex(line, AGENT_KEY_PATTERN)

    def test_a_line_written_before_the_binding_is_still_ours(self):
        legacy = (
            f'command="check_mk_agent",restrict,from="192.0.2.7" {self.KEY} '
            "infinito-platform-monitoring"
        )
        self.assertRegex(legacy, AGENT_KEY_PATTERN)
        self.assertNotRegex(
            legacy.replace("check_mk_agent", "sh -c id; check_mk_agent"),
            AGENT_KEY_PATTERN,
        )

    def test_an_ipv6_address_is_accepted(self):
        self.assertIn(
            'from="2001:db8::7"', agent_key_line(self.KEY, "2001:db8::7", WORKSPACE)
        )

    def test_options_cannot_be_smuggled_in(self):
        for key, address, workspace in (
            (f'command="sh" {self.KEY}', "192.0.2.7", WORKSPACE),
            (f"{self.KEY}\nssh-ed25519 AAAA other", "192.0.2.7", WORKSPACE),
            ("", "192.0.2.7", WORKSPACE),
            (self.KEY, '192.0.2.7",permitopen="*', WORKSPACE),
            (self.KEY, "checkmk.example.org", WORKSPACE),
            (self.KEY, "", WORKSPACE),
            (self.KEY, "192.0.2.7", ""),
            (self.KEY, "192.0.2.7", None),
            (self.KEY, "192.0.2.7", f"ws-{WORKSPACE}"),
            (self.KEY, "192.0.2.7", f'{WORKSPACE}; id",permitopen="*'),
        ):
            with (
                self.subTest(key=key, address=address, workspace=workspace),
                self.assertRaises(ValueError),
            ):
                agent_key_line(key, address, workspace)

    def test_a_loopback_or_unset_checkmk_source_is_refused_by_name(self):
        for address in (
            "127.0.0.1",
            "127.0.1.1",
            "::1",
            "0.0.0.0",  # noqa: S104 a source the rule refuses, never bound
            "::",
            "",
            None,
        ):
            with (
                self.subTest(address=address),
                self.assertRaisesRegex(
                    ValueError, "PLATFORM_CHECKMK_ADDRESS.*networks.internet.ip4"
                ),
            ):
                agent_key_line(self.KEY, address, WORKSPACE)

    def test_the_role_and_the_release_match_the_same_line(self):
        role_vars = load_yaml(str(ROLE_VARS))
        self.assertEqual(role_vars["CHECKMK_AGENT_KEY_PATTERN"], AGENT_KEY_PATTERN)
        spec = spec_from_file_location("release_host_under_test", RELEASE_HOST)
        release = module_from_spec(spec)
        spec.loader.exec_module(release)
        self.assertEqual(release.MONITORING_KEY_LINE.pattern, AGENT_KEY_PATTERN)
        self.assertEqual(role_vars["CHECKMK_AGENT_SCRIPT"], release.AGENT_SCRIPT)
        self.assertEqual(role_vars["CHECKMK_AGENT_MARKER"], release.AGENT_MARKER)


class StackHostTests(unittest.TestCase):
    def test_a_swarm_writes_the_digest_on_its_first_manager(self):
        inventory = {"svc-swarm-manager": {"hosts": ["manager", "standby"]}}
        self.assertEqual(stack_host(inventory, "worker"), "manager")

    def test_a_manager_of_a_child_group_is_the_stack_host(self):
        inventory = {
            "svc-swarm-manager": {"children": ["mgr"]},
            "mgr": {"hosts": ["10.0.0.2"]},
            "customers": {"hosts": ["1.2.3.4"]},
        }
        self.assertEqual(stack_host(inventory, "1.2.3.4"), "10.0.0.2")

    def test_the_order_is_the_one_ansible_gives_groups(self):
        inventory = {
            "svc-swarm-manager": {"children": ["mgr", "other"], "hosts": ["z"]},
            "mgr": {"children": ["deep"], "hosts": ["10.0.0.2"]},
            "deep": {"hosts": ["d1"]},
            "other": {"hosts": ["o1"]},
        }
        self.assertEqual(stack_host(inventory, "1.2.3.4"), "z")
        del inventory["svc-swarm-manager"]["hosts"]
        self.assertEqual(stack_host(inventory, "1.2.3.4"), "10.0.0.2")
        del inventory["mgr"]["hosts"], inventory["other"]["hosts"]
        self.assertEqual(stack_host(inventory, "1.2.3.4"), "d1")

    def test_an_ambiguous_deep_manager_fails_loud(self):
        inventory = {
            "svc-swarm-manager": {"children": ["a", "b"]},
            "a": {"children": ["a1"]},
            "b": {"children": ["b1"]},
            "a1": {"hosts": ["m1"]},
            "b1": {"hosts": ["m2"]},
        }
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            stack_host(inventory, "1.2.3.4")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(
                    ["stack-host", "1.2.3.4"],
                    io.StringIO(json.dumps(inventory)),
                    io.StringIO(),
                ),
                1,
            )

    def test_a_single_host_writes_it_on_itself(self):
        self.assertEqual(
            stack_host({"all": {"children": ["ungrouped"]}}, "target"), "target"
        )
        self.assertEqual(stack_host({"svc-swarm-manager": {}}, "target"), "target")

    def test_the_release_script_asks_on_the_command_line(self):
        out = io.StringIO()
        inventory = io.StringIO(json.dumps({"svc-swarm-manager": {"hosts": ["m"]}}))
        self.assertEqual(main(["stack-host", "w"], inventory, out), 0)
        self.assertEqual(out.getvalue(), "m\n")
        out = io.StringIO()
        self.assertEqual(
            main(["digest-file", str(PROJECT_ROOT)], io.StringIO(), out), 0
        )
        self.assertEqual(
            out.getvalue(), digest_path(configuration_base(PROJECT_ROOT)) + "\n"
        )
        out = io.StringIO()
        self.assertEqual(main(["host-segment", "Target"], io.StringIO(), out), 0)
        self.assertEqual(out.getvalue(), "target\n")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["digest"], io.StringIO(), io.StringIO()), 2)
            self.assertEqual(
                main(["host-segment", "." * 2], io.StringIO(), io.StringIO()), 1
            )

    def test_a_digest_entry_starts_with_the_host_segment(self):
        digest = "a" * 64
        segment = host_segment("2001:DB8::1")
        self.assertEqual(digest_entry(digest, "2001:DB8::1"), f"{segment} {digest}")
        self.assertNotIn(" ", segment)
        for bad in ("A" * 64, "a" * 63, ""):
            with self.subTest(digest=bad), self.assertRaises(ValueError):
                digest_entry(bad, "target")

    def test_no_ipv6_literal_and_hostname_share_a_segment(self):
        self.assertEqual(host_segment("2001:DB8::1"), "2001_db8__1")
        for name in ("2001_db8__1", "a_b", "fe80--1."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                host_segment(name)
        self.assertEqual(host_segment("fe80--1"), "fe80--1")
        self.assertNotEqual(host_segment("fe80::1"), host_segment("fe80--1"))


def pinned(domain):
    """Returns:
    ``applications`` pinning ``domain`` as the canonical domain of
    ``web-app-prometheus``.
    """
    return {"web-app-prometheus": {"server": {"domains": {"canonical": [domain]}}}}


class FederationDomainTests(unittest.TestCase):
    def test_the_domain_is_derived_from_the_primary_domain_without_a_pin(self):
        self.assertEqual(
            federation_domain({"DOMAIN_PRIMARY": "target.example.org"}),
            "prometheus.target.example.org",
        )

    def test_a_pin_inside_the_primary_domain_wins(self):
        for domain in ("metrics.target.example.org", "target.example.org"):
            with self.subTest(domain=domain):
                variables = {
                    "DOMAIN_PRIMARY": "target.example.org",
                    "applications": pinned(domain),
                }
                self.assertEqual(federation_domain(variables), domain)

    def test_negative_control_a_pin_outside_the_primary_domain_is_derived_over(self):
        for domain in (
            "metrics.example.net",
            "eviltarget.example.org",
            "target.example.org.evil.net",
            "x..y",
        ):
            with self.subTest(domain=domain):
                variables = {
                    "DOMAIN_PRIMARY": "target.example.org",
                    "applications": pinned(domain),
                }
                self.assertEqual(
                    federation_domain(variables), "prometheus.target.example.org"
                )

    def test_negative_control_nothing_to_derive_from_refuses(self):
        for variables in (
            {},
            {"DOMAIN_PRIMARY": "Target.example.org"},
            {"DOMAIN_PRIMARY": "{{ lookup('pipe', 'id') }}"},
            {"applications": pinned("prometheus.target.example.org")},
        ):
            with self.subTest(variables=variables), self.assertRaises(ValueError):
                federation_domain(variables)

    def test_the_release_asks_for_no_federation_domain(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(
                    ["federation-domain", "target.example.org"],
                    io.StringIO("{}"),
                    io.StringIO(),
                ),
                2,
            )


class InternalAddressTests(unittest.TestCase):
    INTERNAL = addresses.INTERNAL_VECTORS
    EXTERNAL = addresses.EXTERNAL_VECTORS

    def test_every_globally_reachable_exception_lies_inside_an_internal_block(self):
        for network in GLOBAL_EXCEPTIONS:
            with self.subTest(network=network):
                self.assertTrue(
                    any(
                        network.version == block.version and network.subnet_of(block)
                        for block in INTERNAL_NETWORKS
                    )
                )

    def test_every_internal_vector_is_internal(self):
        for value in self.INTERNAL:
            with self.subTest(value=value):
                self.assertTrue(internal_address(value))

    def test_the_vectors_hold_without_the_is_global_of_ipaddress(self):
        class Unknowing:
            def __init__(self, address):
                self.address = address

            def __getattr__(self, name):
                return True if name == "is_global" else getattr(self.address, name)

        original = addresses.routable
        with mock.patch.object(
            addresses, "routable", lambda address: original(Unknowing(address))
        ):
            self.assertEqual(
                [value for value in self.INTERNAL if not internal_address(value)], []
            )
            self.assertEqual(
                [value for value in self.EXTERNAL if internal_address(value)], []
            )

    def test_negative_control_every_external_vector_is_external(self):
        for value in self.EXTERNAL:
            with self.subTest(value=value):
                self.assertFalse(internal_address(value))


class CheckmkHostNameTests(unittest.TestCase):
    WS = "ws-0a1b2c3d-0000-4000-8000-00000000abcd"

    def test_every_spelling_of_a_host_maps_to_its_canonical_form(self):
        for host, canonical in (
            ("2001:db8::1", "2001:db8::1"),
            ("2001:DB8::1", "2001:db8::1"),
            ("2001:db8:0::1", "2001:db8::1"),
            ("2001:0db8::1", "2001:db8::1"),
            ("203.0.113.10", "203.0.113.10"),
            ("target", "target"),
            ("Target", "target"),
            ("Host-A.Example.ORG", "host-a.example.org"),
        ):
            with self.subTest(host=host):
                self.assertEqual(canonical_host(host), canonical)
                self.assertEqual(host_segment(host), host_segment(canonical))

    def test_only_an_ambiguous_legacy_ipv4_form_is_refused(self):
        for host in ("01.2.3.4", "1.2.3.04", "127.1", "0x7f000001", "2130706433"):
            with (
                self.subTest(host=host),
                self.assertRaisesRegex(ValueError, "ambiguous legacy IPv4 form"),
            ):
                canonical_host(host)
        for host in ("fe80::1%x", "[2001:db8::1]", "bad host", "-target", "", None):
            with self.subTest(host=host), self.assertRaises(ValueError):
                canonical_host(host)

    def test_a_host_that_gives_a_dot_segment_is_refused(self):
        for host in (".", "." * 2, "", "..."):
            with self.subTest(host=host), self.assertRaises(ValueError):
                host_segment(host)

    def test_the_sanitising_rules(self):
        for host, name in (
            ("target", "target"),
            ("shop.example.org", "shop.example.org"),
            ("db-1-a", "db-1-a"),
            ("2001:db8::1", "2001_db8__1"),
            ("Mixed", "mixed"),
        ):
            with self.subTest(host=host):
                self.assertEqual(checkmk_host_name(self.WS, host), f"{self.WS}-{name}")
        for host in ("db_1-a", "a b/c@d", "ümlaut"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                checkmk_host_name(self.WS, host)

    def test_an_ipv6_host_never_collides_with_a_hostname(self):
        for address, hostname in (
            ("fe80::1", "fe80--1"),
            ("2001:db8::1", "2001-db8--1"),
        ):
            with self.subTest(address=address):
                self.assertNotEqual(host_segment(address), host_segment(hostname))
                self.assertNotEqual(
                    checkmk_host_name(self.WS, address),
                    checkmk_host_name(self.WS, hostname),
                )

    def test_an_ipv6_scope_id_is_refused_so_no_two_zones_collide(self):
        for host in ("fe80::1%a:b", "fe80::1%a_b", "fe80::1%eth0"):
            with (
                self.subTest(host=host),
                self.assertRaisesRegex(ValueError, "scope id"),
            ):
                host_segment(host)

    def test_the_monitoring_template_names_hosts_with_the_same_function(self):
        spec = spec_from_file_location("monitoring_under_test", MONITORING)
        spec.loader.exec_module(module_from_spec(spec))
        module = sys.modules["monitoring.survey"]
        self.assertEqual(
            module.checkmk_host_name.__code__.co_filename,
            checkmk_host_name.__code__.co_filename,
        )
        self.assertEqual(
            module.path_host.__code__.co_filename, host_segment.__code__.co_filename
        )
        self.assertEqual(module.path_host("fe80::1"), host_segment("fe80::1"))


class FilterTests(unittest.TestCase):
    def test_a_workspace_federates_to_the_platform_prometheus_alone(self):
        self.assertEqual(
            platform_filters.platform_monitoring_federate_sources(
                WORKSPACE, "198.51.100.7"
            ),
            ["198.51.100.7"],
        )
        self.assertEqual(
            platform_filters.platform_monitoring_federate_sources("", ""), []
        )

    def test_negative_control_a_workspace_without_a_clean_address_fails(self):
        for address in (
            "",
            None,
            "prometheus.example.org",
            "fe80::1%eth0",
            "1.2.3",
            "127.0.0.1",
            "::1",
            "0.0.0.0",  # noqa: S104 a source the rule refuses, never bound
        ):
            with (
                self.subTest(address=address),
                self.assertRaisesRegex(
                    AnsibleFilterError,
                    "PLATFORM_PROMETHEUS_ADDRESS.*networks.internet.ip4",
                ),
            ):
                platform_filters.platform_monitoring_federate_sources(
                    WORKSPACE, address
                )

    def test_the_agent_url_comes_from_the_platform_values_only(self):
        self.assertEqual(
            platform_filters.platform_monitoring_agent_url(
                "checkmk.platform.example.org", "cmk", "ab" * 32
            ),
            "https://checkmk.platform.example.org/cmk/check_mk/agents/check_mk_agent.linux",
        )

    def test_negative_control_a_malformed_platform_value_fails_the_deploy(self):
        good = ("checkmk.platform.example.org", "cmk", "ab" * 32)
        for index, value, finding in (
            (0, "", "PLATFORM_CHECKMK_SERVER"),
            (0, "evil.example.org/x?", "PLATFORM_CHECKMK_SERVER"),
            (1, "../x", "PLATFORM_CHECKMK_SITE"),
            (2, "", "PLATFORM_CHECKMK_AGENT_SHA256"),
            (2, "AB" * 32, "PLATFORM_CHECKMK_AGENT_SHA256"),
            (2, "ab" * 31, "PLATFORM_CHECKMK_AGENT_SHA256"),
        ):
            values = list(good)
            values[index] = value
            with (
                self.subTest(values=values),
                self.assertRaisesRegex(AnsibleFilterError, finding),
            ):
                platform_filters.platform_monitoring_agent_url(*values)

    def test_a_broken_share_fails_the_deploy_with_its_key(self):
        with self.assertRaisesRegex(AnsibleFilterError, "platform_monitoring.logs"):
            platform_monitoring_share({"logs": True})

    def test_a_broken_agent_key_fails_the_deploy(self):
        with self.assertRaisesRegex(AnsibleFilterError, "no IP address"):
            platform_monitoring_agent_key_line(AgentKeyTests.KEY, "", WORKSPACE)

    def test_a_deploy_outside_a_workspace_writes_no_agent_line(self):
        with self.assertRaisesRegex(AnsibleFilterError, "WORKSPACE"):
            platform_monitoring_agent_key_line(AgentKeyTests.KEY, "192.0.2.7", "")

    def test_the_derived_reference_is_read_through_the_openbao_session(self):
        reference = digest_reference(WORKSPACE, "2001:db8::1")
        self.assertEqual(
            reference["openbao"],
            f"monitoring/ws-{WORKSPACE}/federation/2001_db8__1#federation_token_sha256",
        )
        with mock.patch.object(
            platform_filters, "resolve", return_value="ab" * 32
        ) as resolve:
            self.assertEqual(
                platform_filters.platform_monitoring_resolve(
                    reference, "federation_token_sha256"
                ),
                "ab" * 32,
            )
        self.assertEqual(
            resolve.call_args.args[:3],
            (
                reference,
                "secrets.credentials.federation_token_sha256",
                "svc-net-platform-monitoring",
            ),
        )

    def test_a_refused_openbao_read_fails_the_deploy(self):
        with (
            mock.patch.object(
                platform_filters, "resolve", side_effect=OpenBaoError("HTTP 403")
            ),
            self.assertRaisesRegex(AnsibleFilterError, "HTTP 403"),
        ):
            platform_filters.platform_monitoring_resolve(
                agent_key_reference(WORKSPACE, "h"), "agent_public_key"
            )


if __name__ == "__main__":
    unittest.main()
