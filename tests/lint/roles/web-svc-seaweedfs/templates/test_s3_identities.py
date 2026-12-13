import importlib
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-svc-seaweedfs.templates.test_s3_identities"
)
VARS = _unit.VARS
SEMAPHORE = _unit.SEMAPHORE
EXPORT_TASK_PY = _unit.EXPORT_TASK_PY
SEMAPHORE_VARS = load_yaml_str(read_text(str(SEMAPHORE / ROLE_FILE_VARS_MAIN)))
SEMAPHORE_SECRETS = load_yaml_str(read_text(str(SEMAPHORE / ROLE_FILE_META_SECRETS)))


class TestS3Identities(unittest.TestCase):
    def test_the_export_identity_takes_the_keys_semaphore_hands_to_openbao(self):
        export = VARS["SEAWEEDFS_EXPORT"]
        login = SEMAPHORE_VARS["SEMAPHORE_EXPORT_S3_LOGIN"]
        task = read_text(str(EXPORT_TASK_PY))
        self.assertIn(f'\nPLATFORM_MOUNT = "{login["mount"]}"\n', task)
        self.assertIn(f'\nS3_LOGIN_PATH = "{login["path"]}"\n', task)
        for field in ("access_key", "secret_key"):
            with self.subTest(field=field):
                credential = f"secrets.credentials.export_s3_{field}"
                self.assertIn(credential, export[field])
                self.assertIn("SEAWEEDFS_EXPORT_OWNER", export[field])
                self.assertIn(credential, login["data"][field])
                self.assertIn(f"export_s3_{field}", SEMAPHORE_SECRETS["credentials"])


if __name__ == "__main__":
    unittest.main()
