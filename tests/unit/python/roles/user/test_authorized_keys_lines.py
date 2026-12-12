from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/user/tasks/01_ssh_authorized_keys.yml"
KEYS = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOne deploy",
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITwo holder  ",
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIThree",
]
JOINED_IN_A_BLOCK = r"""{{
  user_config_effective.authorized_keys
  | default([])
  | map('regex_replace', '\\\\n$', '')
  | map('regex_replace', '\\s+$', '')
  | join('\n')
}}
"""


def write_content():
    """Returns:
    The ``content`` of the task that writes ``authorized_keys``.
    """
    tasks = DataLoader().load_from_file(str(TASKS))
    block = tasks[0]["block"]
    write = next(task for task in block if "ansible.builtin.copy" in task)
    return write["ansible.builtin.copy"]["content"]


def render(content, keys):
    """Args:
    content: the ``content`` expression of the copy task.
    keys: ``user_config_effective.authorized_keys``.

    Returns:
        The file text the task writes.
    """
    templar = Templar(
        loader=DataLoader(),
        variables={"user_config_effective": {"authorized_keys": keys}},
    )
    return templar.template(trust_as_template(content))


class AuthorizedKeysLinesTests(unittest.TestCase):
    def test_every_key_lands_on_a_line_of_its_own(self):
        self.assertEqual(
            render(write_content(), KEYS).splitlines(),
            [key.strip() for key in KEYS],
        )

    def test_one_key_and_no_key_keep_their_file(self):
        self.assertEqual(render(write_content(), KEYS[:1]), f"{KEYS[0]}\n")
        self.assertEqual(render(write_content(), []), "\n")

    def test_negative_control_a_block_scalar_join_runs_the_keys_into_one_line(self):
        self.assertEqual(len(render(JOINED_IN_A_BLOCK, KEYS).splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
