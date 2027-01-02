# covers: roles/svc-bkp-volume-2-local/** roles/svc-bkp-volume-2-local/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-semaphore/files/opentofu/interface.json roles/web-app-semaphore/files/opentofu/roots/incus/variables.tf.json roles/web-app-semaphore/tests/e2e/playwright/test-provision.js roles/web-app-semaphore/files/python/provision/__init__.py roles/web-app-semaphore/files/python/provision/inputs.py roles/web-app-semaphore/files/python/provision/schema.py roles/web-app-semaphore/meta/services.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import base64
import contextlib
import functools
import io
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock
import urllib.parse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_PLAYWRIGHT_SPEC,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION = "svc-bkp-volume-2-local"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
SEMAPHORE_FILES = PROJECT_ROOT / "roles" / "web-app-semaphore" / "files"
SEMAPHORE_PYTHON = SEMAPHORE_FILES / "python"
INTERFACE = SEMAPHORE_FILES / "opentofu" / "interface.json"
E2E_PROVIDER = "incus"
WORKSPACE_FILES = ROLE / "tests" / "e2e" / "cli" / "workspace"
DRILL = WORKSPACE_FILES / "drill.py"
SEMAPHORE_SERVICES = SEMAPHORE_FILES.parent / ROLE_FILE_META_SERVICES
SEMAPHORE_VARS = load_yaml_str(
    read_text(str(SEMAPHORE_FILES.parent / ROLE_FILE_VARS_MAIN))
)
OWNER = SEMAPHORE_VARS["SEMAPHORE_WORKSPACES_GITEA_OWNER"]
BRANCH = SEMAPHORE_VARS["SEMAPHORE_WORKSPACES_REPOSITORY_BRANCH"]
ROOT_VARIABLES = (
    SEMAPHORE_FILES / "opentofu" / "roots" / E2E_PROVIDER / "variables.tf.json"
)
TEST_PROVISION = (
    SEMAPHORE_FILES.parent
    / Path(ROLE_FILE_PLAYWRIGHT_SPEC).parent
    / "test-provision.js"
)
COMMIT_VALUES = re.compile(
    r"function commitValues\(.*?JSON\.stringify\(\{(.*?)\}\)", re.DOTALL
)
COMMIT_VALUES_KEY = re.compile(r"^\s*(\w+):", re.MULTILINE)
WORKSPACE = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
ALIAS = f"ws-{WORKSPACE}"
TEMPLATE = f"provision-{E2E_PROVIDER} {ALIAS}"
GIT_URL = f"ssh://git@gitea.example:2201/{OWNER}/{ALIAS}.git"
READ_KEY = "ssh-ed25519 read-key-public-half"
REGION_HOST = "target"
API = "/api/v1"
KEY_RAW = bytes(range(32))
KEY_BLOB = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + KEY_RAW
SEMAPHORE_PYTHON_PATH = str(SEMAPHORE_PYTHON)


def _module(name: str, path: str) -> object:
    """Args:
        name: the module name the file is loaded under.
        path: the Python file.

    Returns:
        The loaded module.
    """
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@functools.cache
def provision_inputs() -> object:
    """Returns:
    ``provision.inputs``, the module the provision runner reads the survey of
    an order template with, importable as the runner imports it.
    """
    if SEMAPHORE_PYTHON_PATH not in sys.path:
        sys.path.insert(0, SEMAPHORE_PYTHON_PATH)
    return _module(
        "provision.inputs", str(SEMAPHORE_PYTHON / "provision" / "inputs.py")
    )


def configured_order() -> dict[str, str]:
    """Returns:
    ``services.test.workspace_order`` of the role's services file.
    """
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["test"]["workspace_order"]


@functools.cache
def drill() -> object:
    """Returns:
    The role's ``tests/e2e/cli/workspace/drill.py``, loaded as a module.
    """
    spec = spec_from_file_location("bkp_workspace_drill", str(DRILL))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def role_catalog() -> dict:
    """Returns:
    The incus catalog of ``web-app-semaphore``, every region host rendered
    for an inventory that holds the Incus target.
    """
    catalog = load_yaml_any(str(SEMAPHORE_SERVICES))["semaphore"]["workspaces"][
        "catalog"
    ][E2E_PROVIDER]
    return {
        flavor: {
            **entry,
            "regions": {
                region: {**place, "host": REGION_HOST}
                for region, place in entry["regions"].items()
            },
        }
        for flavor, entry in catalog.items()
    }


@functools.cache
def root_variables() -> frozenset[str]:
    """Returns:
    The variables the incus root module declares.
    """
    return frozenset(json.loads(read_text(str(ROOT_VARIABLES)))["variable"])


@functools.cache
def commit_values_keys() -> tuple[str, ...]:
    """Returns:
    The keys of the object ``commitValues`` of ``test-provision.js`` hands
    ``JSON.stringify``, in its order.
    """
    body = COMMIT_VALUES.search(read_text(str(TEST_PROVISION))).group(1)
    return tuple(COMMIT_VALUES_KEY.findall(body))


def commit_values_text(values: dict[str, str]) -> str:
    """Args:
        values: the values of an order line.

    Returns:
        The text ``JSON.stringify`` gives ``commitValues``' object for them:
        its key order and no whitespace.
    """
    pairs = (
        f"{json.dumps(key)}:{json.dumps(values[key])}" for key in commit_values_keys()
    )
    return "{" + ",".join(pairs) + "}"


def tfvars_findings(
    content: bytes, name: str, catalogs: Path, checkout: Path
) -> list[str]:
    """Args:
        content: the bytes of a committed tfvars file.
        name: ``<SALES_ORDER>-<LINE>`` of the order.
        catalogs: the catalog directory the provision runner mounts.
        checkout: an absent directory that becomes the workspace checkout.

    Returns:
        One message per reason the provision runner refuses the file, runs
        another root with it, or it differs from what ``commitValues``
        writes, empty when it is the incus line of the order.
    """
    relative = f"provision/{name}.tfvars.json"
    (checkout / "provision").mkdir(parents=True)
    (checkout / relative).write_bytes(content)
    inputs = provision_inputs()
    interface = json.loads(read_text(str(INTERFACE)))
    try:
        values = inputs.load_tfvars(checkout, name, interface)
        provider = inputs.select_provider(
            inputs.load_catalogs(catalogs, interface), values
        )
    except inputs.RefusedError as error:
        return [str(error)]
    findings = []
    if provider != E2E_PROVIDER:
        findings.append(f"the {provider} root runs the line, not {E2E_PROVIDER}")
    if set(values) != root_variables():
        findings.append(
            f"the line sets {sorted(values)}, not {sorted(root_variables())}"
        )
    if content.decode("utf-8") != commit_values_text(values):
        findings.append("the file differs from the bytes commitValues writes")
    return findings


class TestWorkspaceTfvars(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.calls: list[tuple[str, str, object]] = []
        env = {
            "BKP_TEST_WORKSPACE_ORDER": json.dumps(configured_order()),
            "BKP_TEST_GITEA_URL": "https://gitea.example",
            "BKP_TEST_GITEA_BASIC_AUTH_B64": base64.b64encode(b"stub:stub").decode(
                "ascii"
            ),
        }
        for patcher in (
            unittest.mock.patch.dict(os.environ, env),
            unittest.mock.patch.object(drill(), "fetch_json", self.fetch),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def fetch(
        self, method: str, url: str, _headers: dict, payload: object = None
    ) -> None:
        self.calls.append((method, urllib.parse.urlsplit(url).path, payload))

    def result(self) -> str:
        path = self.scratch / "result.json"
        written = {
            "alias": ALIAS,
            "read_key": READ_KEY,
            "templates": {TEMPLATE: {"git_url": GIT_URL, "git_branch": BRANCH}},
            "workspace": WORKSPACE,
        }
        path.write_text(json.dumps(written), encoding="utf-8")
        return str(path)

    def catalogs(self, incus: dict) -> Path:
        directory = self.scratch / "catalogs"
        directory.mkdir()
        for provider in provision_inputs().PROVIDERS:
            catalog = incus if provider == E2E_PROVIDER else {}
            (directory / f"{provider}.json").write_text(
                json.dumps(catalog), encoding="utf-8"
            )
        return directory

    def committed(self) -> tuple[bytes, str]:
        order = configured_order()
        name = f"{order['SALES_ORDER']}-{order['LINE']}"
        drill().commit_order(
            self.result(),
            TEMPLATE,
            str(self.catalogs(role_catalog()) / f"{E2E_PROVIDER}.json"),
        )
        relative = f"provision/{name}.tfvars.json"
        self.assertEqual(len(self.calls), 1, self.calls)
        method, path, payload = self.calls[0]
        self.assertEqual(
            (method, path, payload["branch"]),
            ("POST", f"{API}/repos/{OWNER}/{ALIAS}/contents/{relative}", BRANCH),
        )
        return base64.b64decode(payload["content"]), name

    def test_the_committed_tfvars_are_the_bytes_commit_values_writes_for_incus(
        self,
    ) -> None:
        self.assertEqual(set(commit_values_keys()), root_variables())
        content, name = self.committed()
        findings = tfvars_findings(
            content, name, self.scratch / "catalogs", self.scratch / "checkout"
        )
        self.assertEqual(findings, [])

    def test_negative_control_a_planted_tfvars_file_is_reported(self) -> None:
        content, name = self.committed()
        values = json.loads(content)
        compact = {"separators": (",", ":")}
        cases = {
            "unknown size": json.dumps({**values, "size": "huge"}, **compact),
            "extra key": json.dumps({**values, "image": "debian"}, **compact),
            "other line": json.dumps({**values, "name": f"{name}0"}, **compact),
            "upper dns label": json.dumps({**values, "dns_label": name}, **compact),
            "spaced json": json.dumps(values),
            "sorted keys": json.dumps(values, sort_keys=True, **compact),
        }
        for label, planted in cases.items():
            with self.subTest(planted=label):
                findings = tfvars_findings(
                    planted.encode("utf-8"),
                    name,
                    self.scratch / "catalogs",
                    self.scratch / label.replace(" ", "-"),
                )
                self.assertNotEqual(findings, [])

    def test_the_line_takes_the_smallest_size_in_a_region_with_a_host(self) -> None:
        catalog = {
            "cloud": {
                "sizes": {
                    "large": {"vcpus": 4, "memory_mib": 8192, "disk_gib": 80},
                    "small": {"vcpus": 1, "memory_mib": 1024, "disk_gib": 10},
                },
                "regions": {
                    "west": {"host": REGION_HOST, "pool": "agents"},
                    "east": {"host": REGION_HOST, "pool": "agents"},
                },
            },
            "demo": {
                "sizes": {"tiny": {"vcpus": 1, "memory_mib": 512, "disk_gib": 5}},
                "regions": {"default": {"host": "", "pool": "agents"}},
            },
        }
        key = drill().public_key()
        values = drill().order_values(configured_order(), catalog, key)
        self.assertEqual(
            (values["flavor"], values["size"], values["region"]),
            ("cloud", "small", "east"),
        )
        with self.assertRaises(drill().DrillError):
            drill().order_values(configured_order(), {"demo": catalog["demo"]}, key)

    def test_a_size_without_its_resources_fails_with_its_name(self) -> None:
        catalog = role_catalog()
        flavor = min(catalog)
        size = min(catalog[flavor]["sizes"])
        broken = {
            **catalog,
            flavor: {**catalog[flavor], "sizes": {size: {"vcpus": 1, "memory_mib": 1}}},
        }
        path = self.scratch / f"{E2E_PROVIDER}.json"
        path.write_text(json.dumps(broken), encoding="utf-8")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = drill().main(["order", self.result(), TEMPLATE, str(path)])
        self.assertEqual(code, 1)
        self.assertEqual(
            stderr.getvalue(),
            f"FAIL: workspace drill: size {size} of flavor {flavor} names no disk_gib\n",
        )
        self.assertEqual(self.calls, [])

    def test_the_repository_the_template_clones_is_created_as_the_store_does(
        self,
    ) -> None:
        drill().repository("create", self.result(), TEMPLATE)
        drill().repository("delete", self.result(), TEMPLATE)
        self.assertEqual(
            self.calls,
            [
                (
                    "POST",
                    f"{API}/orgs/{OWNER}/repos",
                    {
                        "name": ALIAS,
                        "private": True,
                        "auto_init": True,
                        "default_branch": BRANCH,
                    },
                ),
                (
                    "POST",
                    f"{API}/repos/{OWNER}/{ALIAS}/keys",
                    {"title": f"read {ALIAS}", "key": READ_KEY, "read_only": True},
                ),
                ("DELETE", f"{API}/repos/{OWNER}/{ALIAS}", None),
            ],
        )

    def test_the_login_key_has_the_shape_of_ssh_ed25519_public_line(self) -> None:
        with unittest.mock.patch(
            "secrets.token_bytes", return_value=KEY_RAW
        ) as token_bytes:
            line = drill().public_key()
        token_bytes.assert_called_once_with(len(KEY_RAW))
        kind, encoded = line.split(" ")
        self.assertEqual(
            (kind, base64.b64decode(encoded, validate=True)), ("ssh-ed25519", KEY_BLOB)
        )
        properties = json.loads(read_text(str(INTERFACE)))["properties"]
        self.assertRegex(line, properties["ssh_public_key"]["pattern"])
        self.assertNotEqual(drill().public_key(), drill().public_key())


if __name__ == "__main__":
    unittest.main()
