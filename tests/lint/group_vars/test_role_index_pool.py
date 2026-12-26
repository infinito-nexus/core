import unittest

from utils.cache.files import iter_project_files_with_content

_RETIRED = "NETWORK_ROLE_" + "SUBNET_POOL"
_SCANNED = (".yml", ".yaml", ".j2", ".py", ".md", ".json", ".sh", ".env")


class TestRoleIndexPool(unittest.TestCase):
    def test_the_retired_pool_is_referenced_nowhere(self):
        holders = [
            path
            for path, content in iter_project_files_with_content(
                extensions=_SCANNED, exclude_dirs=("requirements", "locale")
            )
            if _RETIRED in content
        ]
        self.assertEqual(holders, [], f"{_RETIRED} is still referenced")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
