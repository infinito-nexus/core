# covers: utils/kubernetes/backup/cluster.py
from __future__ import annotations

import json
import os
import unittest
import unittest.mock as mock

from utils.kubernetes.backup.cluster import Cluster
from utils.kubernetes.backup.errors import BackupError


class TestListed(unittest.TestCase):
    def listed(self, *names: str) -> list[dict]:
        """
        Args:
            names: the names the cluster gives its objects.
        """
        cluster = Cluster(["kubectl"], 1, 1)
        items = [{"metadata": {"name": name}} for name in names]
        answer = json.dumps({"items": items})
        with mock.patch.object(cluster, "run", return_value=answer):
            return cluster.listed("role", "persistentvolumeclaims")

    def test_a_name_that_leads_out_of_the_backup_is_refused(self) -> None:
        above = ".."  # nocheck: project-root-import  a hostile claim name, no path of the repository
        for name in (
            "/etc",
            f"{above}/{above}/older",
            above,
            os.curdir,
            "",
            "a/b",
            "-n",
            "a\n",
            "x" * 254,
        ):
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(BackupError, "is no name"),
            ):
                self.listed(name)

    def test_a_name_that_comes_twice_is_refused(self) -> None:
        with self.assertRaisesRegex(BackupError, "'data' is no name"):
            self.listed("data", "other", "data")

    def test_a_name_that_kubernetes_allows_is_kept(self) -> None:
        for name in ("data", "a", "web-app-shop.data-0", "x" * 253):
            with self.subTest(name=name):
                (item,) = self.listed(name)
                self.assertEqual(item["metadata"]["name"], name)


if __name__ == "__main__":
    unittest.main()
