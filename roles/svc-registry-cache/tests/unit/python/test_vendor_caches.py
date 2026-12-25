from __future__ import annotations

import json
import re
import socket
import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.filter.mathstuff import FilterModule as MathFilters
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.compose_volumes import compose_volumes
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "svc-registry-cache"
FRONT_CONF = ROLE / "templates" / "front.conf.j2"
VENDOR_ENV = ROLE / "templates" / "vendor.env.j2"
ENV_DIR = "/opt/compose/registry-cache/env/"
TTL = "168h"
CONSTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "01_constructor.yml"
VENDORS = ["docker-registry.kixdesk.com", "ghcr.io", "mcr.microsoft.com"]
TRUSTED_REALMS = {"registry.example": "https://login.example"}
GATEWAY = "192.168.205.1"
EVERY_IPV4 = socket.inet_ntoa(bytes(4))
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE")
VOLUMES = load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES))
DATA_TARGET = VOLUMES["data"]["mounts"][0]["target"]
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": (
        "    base: {{ service_name }}\n"
        "{% if docker_compose_env is defined %}\n"
        '    env_file: ["{{ docker_compose_env }}"]\n'
        "{% endif %}\n"
        "\n"
    ),
    "roles/sys-svc-container/templates/env.j2": "TZ=UTC\n",
}
TODAY = (
    "services:\n"
    "  cache:\n"
    '    container_image: [["svc-registry-cache", "cache"], {}]\n'
    '    compose_only: [["container_name", "cache-registry"], {}]\n'
    "    base: cache\n"
    '    container_healthcheck: [["cache"], {}]\n'
    '    container_ports: [[["cache", "registry", ""]], {}]\n'
    '    container_volumes: [["cache"], {}]\n'
    "    container_networks: [[], {}]\n"
    "\n"
    "compose_volumes: [[], {}]\n"
    "compose_networks: [[], {}]"
)


def _lookup(name, *terms, **kwargs):
    passed = {key: value for key, value in kwargs.items() if value != {}}
    return f"{name}: {json.dumps([list(terms), passed], sort_keys=True)}"


def _query(name, _application_id, port, *, families):
    if name != "bind_any" or families is not True:
        raise ValueError(f"no stub for query({name!r}, families={families!r})")
    return [str(port)]


def _environment():
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    environment.filters.update(CoreFilters().filters())
    environment.filters.update(MathFilters().filters())
    environment.globals["lookup"] = _lookup
    environment.globals["query"] = _query
    environment.globals["NETWORK_RESOLVER_IPV6"] = "off"
    return environment


def _role_var(name):
    expression = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))[name]
    return re.fullmatch(r"\{\{\s*(.*?)\s*\}\}", expression).group(1)


def _bind_host(dual=False, compose_mode=True):
    expression = _environment().compile_expression(
        _role_var("REGISTRY_CACHE_BIND_HOST")
    )
    return expression(
        IS_COMPOSE_MODE=compose_mode,
        DOCKER_EVERY_IPV4_BIND_HOST=EVERY_IPV4 if dual else "",
    )


def _vendor_services(vendors):
    expression = _environment().compile_expression(
        _role_var("REGISTRY_CACHE_VENDOR_SERVICES")
    )
    return expression(REGISTRY_CACHE_VENDORS=vendors)


def _vendor_env_files(vendors):
    expression = _environment().compile_expression(
        _role_var("REGISTRY_CACHE_VENDOR_ENV_FILES")
    )
    return expression(
        REGISTRY_CACHE_VENDOR_SERVICES=_vendor_services(vendors),
        REGISTRY_CACHE_ENV_DIR=ENV_DIR,
    )


def _vendor_env(vendor):
    return dict(
        line.split("=", 1)
        for line in _environment()
        .from_string(read_text(str(VENDOR_ENV)))
        .render(
            registry_cache_vendor=vendor,
            REGISTRY_CACHE_PROXY_TTL=TTL,
            REGISTRY_CACHE_TRUSTED_REALMS=TRUSTED_REALMS,
        )
        .splitlines()
        if line
    )


def _vendor_env_findings(services, env_files):
    findings = []
    for service, env_file in env_files.items():
        entry = services[service]
        if entry.get("env_file") != [env_file]:
            findings.append(f"{service} binds {entry.get('env_file')}")
        if "environment" in entry:
            findings.append(f"{service} declares environment inline")
    return findings


def _render(path, vendors):
    return (
        _environment()
        .from_string(read_text(str(path)))
        .render(
            application_id="svc-registry-cache",
            entity_name="cache",
            IS_COMPOSE_MODE=True,
            REGISTRY_CACHE_BIND_HOST=_bind_host(),
            REGISTRY_CACHE_FLAVOR="registry",
            REGISTRY_CACHE_CONTAINER="cache-registry",
            REGISTRY_CACHE_DATA_TARGET=DATA_TARGET,
            REGISTRY_CACHE_VENDORS=vendors,
            REGISTRY_CACHE_VENDOR_SERVICES=_vendor_services(vendors),
            REGISTRY_CACHE_VENDOR_ENV_FILES=_vendor_env_files(vendors),
            REGISTRY_CACHE_VENDOR_PORT=5000,
            REGISTRY_CACHE_FRONT_CONTAINER="cache-registry-front",
            REGISTRY_CACHE_FRONT_HOST=GATEWAY,
            REGISTRY_CACHE_FRONT_LISTEN_PORT=443,
            REGISTRY_CACHE_FRONT_TLS_TARGET="/etc/nginx/tls",
            REGISTRY_CACHE_FRONT_CERT_NAME=f"{GATEWAY}.crt",
            REGISTRY_CACHE_FRONT_KEY_NAME=f"{GATEWAY}.key",
            REGISTRY_CACHE_FRONT_RESOLVER="127.0.0.11",
        )
    )


def _compose(vendors):
    return load_yaml_str(_render(ROLE / ROLE_FILE_TEMPL_COMPOSE, vendors))


def _stub_args(value):
    return json.loads(value) if isinstance(value, str) else value


def _server_lines(vendors):
    return [line.strip() for line in _render(FRONT_CONF, vendors).splitlines()]


def _locations(vendors):
    blocks: dict[str, list[str]] = {}
    current = None
    for line in _server_lines(vendors):
        match = re.fullmatch(r"location (?:= )?(\S+) \{", line)
        if match:
            current = blocks.setdefault(match.group(1), [])
        elif line == "}":
            current = None
        elif current is not None:
            current.append(line)
    return blocks


def _admitted_methods(vendors):
    lines = _server_lines(vendors)
    first_location = next(
        i for i, line in enumerate(lines) if line.startswith("location")
    )
    for index, line in enumerate(lines[:first_location]):
        match = re.fullmatch(r"if \(\$request_method !~ (\S+)\) \{", line)
        if match and lines[index + 1] == "return 405;":
            pattern = re.compile(match.group(1))
            return {method for method in METHODS if pattern.search(method)}
    return set(METHODS)


class TestWithoutVendors(unittest.TestCase):
    def test_the_compose_render_is_byte_identical_to_today(self):
        self.assertEqual(_render(ROLE / ROLE_FILE_TEMPL_COMPOSE, []), TODAY)

    def test_an_empty_vendor_volume_map_renders_todays_top_level_volumes(self):
        applications = {
            "svc-registry-cache": {
                "services": load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
            }
        }
        self.assertEqual(
            compose_volumes(
                applications,
                "svc-registry-cache",
                extra_volumes={},
                dir_var_lib="/var/lib/infinito",
            ),
            compose_volumes(
                applications, "svc-registry-cache", dir_var_lib="/var/lib/infinito"
            ),
        )


class TestVendorCaches(unittest.TestCase):
    def test_every_vendor_gets_its_own_cache_service(self):
        services = _compose(VENDORS)["services"]
        self.assertEqual(
            set(services),
            {
                "cache",
                "front",
                "vendor-docker-registry-kixdesk-com",
                "vendor-ghcr-io",
                "vendor-mcr-microsoft-com",
            },
        )
        for vendor, service in _vendor_services(VENDORS).items():
            with self.subTest(vendor=vendor):
                entry = services[service]
                self.assertEqual(entry["env_file"], [f"{ENV_DIR}{service}.env"])
                self.assertEqual(entry["volumes"], [f"{service}:{DATA_TARGET}"])
                self.assertEqual(entry["base"], "vendor")
                self.assertEqual(
                    _stub_args(entry["container_image"]),
                    [["svc-registry-cache", "cache"], {}],
                )

    def test_every_vendor_reads_its_own_env_file_and_declares_no_environment(self):
        services = _compose(VENDORS)["services"]
        self.assertEqual(_vendor_env_findings(services, _vendor_env_files(VENDORS)), [])
        self.assertNotIn("env_file", services["cache"])
        self.assertNotIn("env_file", services["front"])

    def test_negative_control_a_shared_or_inline_vendor_env_is_reported(self):
        services = _compose(VENDORS)["services"]
        env_files = _vendor_env_files(VENDORS)
        first, second = list(env_files)[:2]
        services[first]["env_file"] = [env_files[second]]
        services[second]["environment"] = {"REGISTRY_PROXY_REMOTEURL": "https://x"}
        self.assertEqual(
            _vendor_env_findings(services, env_files),
            [
                f"{first} binds {[env_files[second]]}",
                f"{second} declares environment inline",
            ],
        )

    def test_every_vendor_env_file_proxies_its_own_registry(self):
        for vendor in VENDORS:
            with self.subTest(vendor=vendor):
                self.assertEqual(
                    _vendor_env(vendor),
                    {
                        "TZ": "UTC",
                        "REGISTRY_PROXY_REMOTEURL": f"https://{vendor}",
                        "REGISTRY_PROXY_TTL": TTL,
                        "REGISTRY_PROXY_EXEC_COMMAND": "printenv",
                        "get": "{}",
                    },
                )

    def test_a_vendor_with_its_login_on_another_host_trusts_that_host_only(self):
        self.assertEqual(
            _vendor_env("registry.example")["REGISTRY_PROXY_TRUSTEDREALMS"],
            "[https://login.example]",
        )
        self.assertNotIn("REGISTRY_PROXY_TRUSTEDREALMS", _vendor_env("ghcr.io"))

    def test_every_vendor_env_file_lives_in_the_role_env_directory(self):
        self.assertEqual(
            _vendor_env_files(VENDORS),
            {
                service: f"{ENV_DIR}{service}.env"
                for service in _vendor_services(VENDORS).values()
            },
        )

    def test_no_vendor_shares_a_volume_with_docker_hub_or_another_vendor(self):
        compose = _compose(VENDORS)
        extra = _stub_args(compose["compose_volumes"])[1]["extra_volumes"]
        names = [spec["name"] for spec in extra.values()]
        self.assertEqual(len(set(names)), len(VENDORS))
        self.assertNotIn("docker_registry_cache_data", names)
        self.assertEqual(set(extra), set(_vendor_services(VENDORS).values()))

    def test_the_front_binds_the_role_network_gateway(self):
        front = _compose(VENDORS)["services"]["front"]
        self.assertEqual(
            _stub_args(front["container_ports"]),
            [[{"ip": GATEWAY, "protocol": "registry", "service": "front"}], {}],
        )

    def test_the_front_routes_each_vendor_to_its_own_cache(self):
        locations = _locations(VENDORS)
        for vendor, service in _vendor_services(VENDORS).items():
            with self.subTest(vendor=vendor):
                body = locations[f"/v2/{vendor}/"]
                self.assertIn(f"set $vendor_backend {service}:5000;", body)
                rewrite = next(line for line in body if line.startswith("rewrite"))
                pattern = rewrite.split()[1]
                self.assertEqual(
                    re.sub(pattern, r"/v2/\1", f"/v2/{vendor}/foo/bar/manifests/1.0"),
                    "/v2/foo/bar/manifests/1.0",
                )
                self.assertIsNone(re.match(pattern, "/v2/elsewhere/foo/manifests/1.0"))
        self.assertEqual(locations["/"], ["return 404;"])

    def test_the_front_answers_the_registry_ping_itself(self):
        self.assertIn("return 200 '{}';", _locations(VENDORS)["/v2/"])

    def test_the_front_admits_get_and_head_only(self):
        self.assertEqual(_admitted_methods(VENDORS), {"GET", "HEAD"})


if __name__ == "__main__":
    unittest.main()
