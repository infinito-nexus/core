from __future__ import annotations

import posixpath
import unittest

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles" / "svc-dns-knot"
VARS = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))
VOLUMES = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_META_VOLUMES)))
FROZEN_TYPES = frozenset({"config", "secret"})
CONF_FILE_SOURCE = (
    "{{ [ lookup('container', 'svc-dns-knot', 'directories.volumes'), 'knot.conf' ]"
    " | path_join }}"
)
MOUNT_TARGET_VAR = "{{ lookup('volume', application_id, 'conf').target }}"


def resolver(volumes, variables):
    """Args:
        volumes: the parsed ``meta/volumes.yml`` of svc-dns-knot.
        variables: the parsed ``vars/main.yml`` of svc-dns-knot.

    Returns:
        A function rendering one expression of either file with the
        ``container`` and ``volume`` lookups and the filters they use.
    """
    environment = jinja2.Environment(
        undefined=jinja2.StrictUndefined,
        autoescape=jinja2.select_autoescape(default_for_string=False),
    )
    environment.filters["path_join"] = lambda parts: posixpath.join(*parts)
    environment.filters["basename"] = posixpath.basename

    def lookup(kind, application, key):
        if kind == "container":
            return posixpath.join("/opt/compose", application, key)
        return {"target": volumes[key]["mounts"][0]["target"]}

    def resolve(text, **context):
        return environment.from_string(text).render(
            lookup=lookup, application_id=variables["application_id"], **context
        )

    return resolve


def conf_findings(volumes, variables):
    """Args:
        volumes: the parsed ``meta/volumes.yml`` of svc-dns-knot.
        variables: the parsed ``vars/main.yml`` of svc-dns-knot.

    Returns:
        One message per way the knot.conf that knotd rereads on ``knotc
        reload`` can differ from the file ``utils/render.yml`` writes after a
        workspace apply: a mount frozen at deploy, a bind of anything but the
        directory of that file, a writable bind, and a server path outside the
        mount.
    """
    resolve = resolver(volumes, variables)
    entry = volumes["conf"]
    conf_file = resolve(
        variables["KNOT_CONF_FILE"],
        KNOT_VOLUMES_DIR=resolve(variables["KNOT_VOLUMES_DIR"]),
    )
    server_path = resolve(variables["KNOT_CONF_TARGET"], KNOT_CONF_FILE=conf_file)
    if entry["type"] in FROZEN_TYPES:
        return [f"conf is a {entry['type']}, so it keeps the content of the deploy"]
    findings = []
    source = resolve(entry["source"])
    if source != posixpath.dirname(conf_file):
        findings.append(f"conf binds {source}, not the directory of {conf_file}")
    if entry.get("read_only") is not True:
        findings.append("conf is writable for the server")
    (mount,) = entry["mounts"]
    expected = posixpath.join(mount["target"], posixpath.basename(conf_file))
    if server_path != expected:
        findings.append(f"knotd reads {server_path}, the bind shows {expected}")
    return findings


class TestConfMount(unittest.TestCase):
    def test_a_reload_reads_the_configuration_a_workspace_apply_renders(self):
        self.assertEqual(conf_findings(VOLUMES, VARS), [])

    def test_negative_control_a_secret_frozen_at_deploy_fails(self):
        volumes = {
            **VOLUMES,
            "conf": {
                "type": "secret",
                "source": CONF_FILE_SOURCE,
                "mode": "0400",
                "mounts": [{"service": "knot", "target": "/config/knot.conf"}],
            },
        }
        variables = {**VARS, "KNOT_CONF_TARGET": MOUNT_TARGET_VAR}
        self.assertNotEqual(conf_findings(volumes, variables), [])

    def test_negative_control_a_single_file_bind_fails(self):
        volumes = {
            **VOLUMES,
            "conf": {
                **VOLUMES["conf"],
                "source": CONF_FILE_SOURCE,
                "mounts": [{"service": "knot", "target": "/etc/knot/knot.conf"}],
            },
        }
        variables = {**VARS, "KNOT_CONF_TARGET": MOUNT_TARGET_VAR}
        self.assertNotEqual(conf_findings(volumes, variables), [])

    def test_negative_control_a_server_path_outside_the_bind_fails(self):
        variables = {**VARS, "KNOT_CONF_TARGET": MOUNT_TARGET_VAR}
        self.assertNotEqual(conf_findings(VOLUMES, variables), [])


if __name__ == "__main__":
    unittest.main()
