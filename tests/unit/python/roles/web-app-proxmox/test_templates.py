from __future__ import annotations

import hashlib
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from ._render import PROXMOX, ROLE

SCRIPT = read_text(str(ROLE / "files" / "shell" / "templates.sh"))
TASK = load_yaml_any(str(ROLE / "tasks" / "02_templates.yml"), default_if_missing=[])[0]
IMAGE = b"debian cloud image\n"
PIN = hashlib.sha256(IMAGE).hexdigest()
TEMPLATES = PROXMOX["workspaces"]["templates"]


class TestTemplates(unittest.TestCase):
    def test_the_task_runs_the_script_where_pveum_runs(self):
        cmd = TASK["ansible.builtin.shell"]["cmd"]
        self.assertIn("(PROXMOX_GUEST_EXEC + ['sh', '-s'])", cmd)
        self.assertEqual(
            TASK["ansible.builtin.shell"]["stdin"],
            "{{ lookup('file', 'shell/templates.sh') }}",
        )
        self.assertEqual(
            TASK["environment"]["PROXMOX_IMAGE_SHA256"],
            "{{ PROXMOX_WORKSPACES.image.sha256 }}",
        )
        self.assertRegex(PROXMOX["workspaces"]["image"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(TEMPLATES, {"kvm": 9000, "emulated": 9001})


if __name__ == "__main__":
    unittest.main()
