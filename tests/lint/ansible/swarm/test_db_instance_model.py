"""Enforce the 041 instance model's backup contract in every HA-capable engine role."""

from __future__ import annotations

import re
import unittest

from utils.cache.yaml import load_yaml
from utils.roles.db.backup import BACKUP_SQL
from utils.roles.db.instances import (
    PRIMARY_PROBE_HTTP,
    build_instances,
    engine_word,
    ha_engines,
    ha_spec,
)
from utils.roles.entity.name import get_entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT


class TestDbInstanceBackup(unittest.TestCase):
    """baudolo finds a database container by the engine word after ``_`` or
    ``-`` in its name and maps it to a ``databases.csv`` instance, so an HA
    instance that lost the word would silently go undumped."""

    def test_ha_instance_names_keep_engine_word(self):
        nodes = ["mgr-01", "mgr-02", "mgr-03"]
        offenders = []
        for app_id in sorted(
            r for r in ha_engines() if ha_spec(r)["backup"] == BACKUP_SQL
        ):
            engine = engine_word(app_id)
            model = build_instances(
                app_id, nodes, deployment_mode="swarm", swarm_nodes=nodes
            )
            for instance in model["instances"]:
                task = f"{engine}_{instance['service']}.1.abc"
                match = re.search(rf"(_|-)({engine})", task)
                if not match or task[: match.start()] != engine:
                    offenders.append(instance["service"])
        self.assertEqual(offenders, [], "HA instance names must keep the engine word")

    def test_unbacked_engines_disable_backup(self):
        offenders = []
        for role in sorted(r for r in ha_engines() if not ha_spec(r)["backup"]):
            services = load_yaml(
                PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES
            )
            entity = get_entity_name(role)
            if not (services.get(entity, {}).get("backup") or {}).get("disabled"):
                offenders.append(role)
        self.assertEqual(
            offenders,
            [],
            "an HA engine without ha.backup must disable its backup in meta",
        )

    def test_declared_primary_probes_exist(self):
        missing = [
            spec["primary_probe"]
            for spec in (ha_spec(role) for role in sorted(ha_engines()))
            if spec["primary_probe"]
            and spec["primary_probe"] != PRIMARY_PROBE_HTTP
            and not (PROJECT_ROOT / spec["primary_probe"]).is_file()
        ]
        self.assertEqual(missing, [], "ha.primary_probe must name a script in the repo")

    def test_backed_up_engines_declare_a_primary_probe(self):
        offenders = [
            role
            for role in sorted(ha_engines())
            if ha_spec(role)["backup"] and not ha_spec(role)["probe"]
        ]
        self.assertEqual(
            offenders,
            [],
            "the backup gate needs ha.primary_probe for every ha.backup engine",
        )


if __name__ == "__main__":
    unittest.main()
