# covers: roles/web-app-polis/tasks/00_core.yml roles/svc-bkp-volume-2-local/tasks/03_seed-database-to-backup.yml
from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from baudolo.databases import read_rows

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

from ..templates._render import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    NO_MAIL,
    ROLE,
    environment,
    role_vars,
)

SEED_FILE = "03_seed-database-to-backup.yml"
SEED = PROJECT_ROOT / "roles" / "svc-bkp-volume-2-local" / "tasks" / SEED_FILE
ROW = "svc_bkp_volume_2_local_seed_row"


def seeded_row():
    """
    Returns:
        The row the deploy writes for the role, read by the backup itself.
    """
    env = environment(NO_MAIL, "guest")
    env.filters["string"] = str
    known = role_vars(env)
    [include] = [
        task
        for task in load_yaml_str(read_text(str(ROLE / "tasks" / "00_core.yml")))
        if SEED_FILE in str(task.get("include_tasks", ""))
    ]
    given = {
        name: env.from_string(value).render(**known)
        for name, value in include["vars"].items()
    }
    [cells] = [
        task["vars"][ROW]
        for task in load_yaml_str(read_text(str(SEED)))
        if ROW in task.get("vars", {})
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "databases.csv"
        with path.open("w", newline="") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(["instance", "database", "username", "password"])
            writer.writerow([env.from_string(cell).render(**given) for cell in cells])
        [row] = read_rows(str(path))
    return row


class TestBackup(unittest.TestCase):
    def test_the_dump_carries_the_roles_that_own_parts_of_the_database(self) -> None:
        row = seeded_row()
        self.assertTrue(row.is_cluster)
        self.assertEqual((row.instance, row.username), ("polis", "polis"))


if __name__ == "__main__":
    unittest.main()
