# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import stat
import unittest
from pathlib import PurePosixPath

from ansible.module_utils.parsing.convert_bool import boolean
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup.container_volumes import container_volumes
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._volumes import load_volumes, resolve_user_id

ROLE_ID = "web-app-semaphore"
ROLE = PROJECT_ROOT / "roles" / ROLE_ID
TLS_VARS = PROJECT_ROOT / "group_vars" / "all" / "02_tls.yml"
RUNNER = "provision-runner"
CA_VOLUME = "semaphore_provision_ca"
PLANTED_ROLE = "x-planted-semaphore-ca"
SELF_SIGNED = "self_signed"
LETSENCRYPT = "letsencrypt"
INSTANCE_DIR = "directories.instance"
INSTANCE_HOST = "/opt/compositions/web-app-semaphore"


def renderer(tls_mode):
    """Args:
        tls_mode: the ``TLS_MODE`` of the deploy.

    Returns:
        A function that renders one Jinja expression of the role against the
        group_vars CA layout, with every runner enabled.
    """
    tls = load_yaml_any(str(TLS_VARS))
    engine = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    engine.filters["bool"] = boolean
    engine.filters["path_join"] = lambda parts: str(PurePosixPath(*parts))
    context = {"CA_TRUST": tls["CA_TRUST"], "TLS_MODE": tls_mode}
    context["CA_TRUST_CERT_CONTAINER_SELFSIGNED"] = engine.from_string(
        tls["CA_TRUST_CERT_CONTAINER_SELFSIGNED"]
    ).render(**context)

    def lookup(name, application_id, key):
        if (name, application_id) == ("config", ROLE_ID) and key.endswith(".enabled"):
            return True
        if (name, application_id, key) == ("container", ROLE_ID, INSTANCE_DIR):
            return INSTANCE_HOST
        raise AssertionError(f"unexpected lookup {name!r} {application_id!r} {key!r}")

    def render(expression):
        if resolve_user_id(expression) != expression:
            return str(resolve_user_id(expression))
        return engine.from_string(expression).render(**context, lookup=lookup)

    return render


def closed_parent(path, block):
    """Args:
        path: a file of the provision runner.
        block: the rendered mount block of the provision runner.

    Returns:
        The target of a tmpfs above ``path`` that other uids cannot pass,
        empty when there is none.
    """
    for volume in block.get("volumes", []):
        if not isinstance(volume, dict) or volume.get("type") != "tmpfs":
            continue
        mode = volume.get("tmpfs", {}).get("mode", 0o1777)
        target = PurePosixPath(volume["target"])
        if target in PurePosixPath(path).parents and not mode & stat.S_IXOTH:
            return str(target)
    return ""


def ca_findings(applications, application_id, variables, tls_mode):
    """Args:
        applications: the applications ``container_volumes`` reads.
        application_id: the role whose volumes it renders.
        variables: the role's ``vars/main.yml``.
        tls_mode: the ``TLS_MODE`` of the deploy.

    Returns:
        One message per way the CA file the provision task and its sandboxes
        are told to read is not a file every uid of the provision runner can
        read on every node.
    """
    render = renderer(tls_mode)
    provision = render(variables["SEMAPHORE_PROVISION_VARIABLES"]["PROVISION_CA_FILE"])
    sandbox = render(variables["SEMAPHORE_SANDBOX_CA"])
    findings = []
    if provision != sandbox:
        findings.append(
            f"PROVISION_CA_FILE names {provision!r}, SEMAPHORE_SANDBOX_CA {sandbox!r}"
        )
    block = load_yaml_str(
        container_volumes(applications, application_id, RUNNER, render_jinja=render)
    )
    held = [entry for entry in block.get("configs", []) if entry["target"] == provision]
    if provision and not held:
        findings.append(f"{RUNNER} holds no config at {provision!r}")
    findings.extend(
        f"{RUNNER} holds {provision!r} with mode {oct(entry['mode'])}, closed to other uids"
        for entry in held
        if not entry.get("mode", 0o444) & stat.S_IROTH
    )
    closed = closed_parent(provision, block) if provision else ""
    if closed:
        findings.append(f"{provision!r} lies below the closed tmpfs {closed!r}")
    if not provision and held:
        findings.append(f"{RUNNER} holds a CA config without a CA file to read")
    return findings


class TestProvisionCaFile(unittest.TestCase):
    def setUp(self):
        self.volumes = load_volumes()
        self.variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.tls = load_yaml_any(str(TLS_VARS))

    def planted(self, change):
        volumes = copy.deepcopy(self.volumes)
        change(volumes)
        return {PLANTED_ROLE: {"volumes": volumes}}

    def test_every_uid_of_the_runner_reads_the_self_signed_ca(self):
        self.assertEqual(ca_findings({}, ROLE_ID, self.variables, SELF_SIGNED), [])

    def test_no_ca_without_self_signed_tls(self):
        self.assertEqual(ca_findings({}, ROLE_ID, self.variables, LETSENCRYPT), [])

    def test_negative_control_the_unmounted_trust_store_path_is_reported(self):
        def unmounted(volumes):
            del volumes[CA_VOLUME]

        findings = ca_findings(
            self.planted(unmounted), PLANTED_ROLE, self.variables, SELF_SIGNED
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("holds no config", findings[0])

    def test_negative_control_the_ca_below_the_closed_tmp_is_reported(self):
        injected = self.tls["CA_TRUST"]["inject_cert_container"]

        def below_tmp(volumes):
            volumes[CA_VOLUME]["mounts"][0]["target"] = injected

        variables = copy.deepcopy(self.variables)
        variables["SEMAPHORE_PROVISION_VARIABLES"]["PROVISION_CA_FILE"] = injected
        variables["SEMAPHORE_SANDBOX_CA"] = injected
        findings = ca_findings(
            self.planted(below_tmp), PLANTED_ROLE, variables, SELF_SIGNED
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("closed tmpfs", findings[0])

    def test_negative_control_a_sandbox_ca_apart_from_the_task_ca_is_reported(self):
        variables = copy.deepcopy(self.variables)
        variables["SEMAPHORE_SANDBOX_CA"] = self.tls["CA_TRUST"][
            "inject_cert_container"
        ]
        findings = ca_findings({}, ROLE_ID, variables, SELF_SIGNED)
        self.assertEqual(len(findings), 1)
        self.assertIn("SEMAPHORE_SANDBOX_CA", findings[0])

    def test_negative_control_a_ca_closed_to_other_uids_is_reported(self):
        def owner_only(volumes):
            volumes[CA_VOLUME]["mode"] = "0400"

        findings = ca_findings(
            self.planted(owner_only), PLANTED_ROLE, self.variables, SELF_SIGNED
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("closed to other uids", findings[0])


if __name__ == "__main__":
    unittest.main()
