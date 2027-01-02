# covers: playbooks/**
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any

_ROOT = Path(PROJECT_ROOT)
_ROLE_KEYS = frozenset(
    {
        "roles",
        "include_role",
        "import_role",
        "ansible.builtin.include_role",
        "ansible.builtin.import_role",
    }
)


def _runs_a_role(node: object) -> bool:
    """
    Args:
        node: a parsed playbook or any node below it.

    Returns:
        Whether a play lists roles or a task includes or imports one.
    """
    if isinstance(node, dict):
        return bool(_ROLE_KEYS & node.keys()) or any(
            _runs_a_role(value) for value in node.values()
        )
    if isinstance(node, list):
        return any(_runs_a_role(item) for item in node)
    return False


def _sub_playbooks() -> list[Path]:
    return sorted(
        path
        for path in map(
            Path, iter_project_files(extensions=(".yml",), globs=("playbooks/**",))
        )
        if len(path.relative_to(_ROOT).parts) == 3
    )


class TestPlaybookRolesLink(unittest.TestCase):
    def test_a_playbook_below_the_root_that_runs_a_role_links_the_root_roles(self):
        roles = (_ROOT / "roles").resolve()
        unlinked = [
            str(playbook.relative_to(_ROOT))
            for playbook in _sub_playbooks()
            if _runs_a_role(load_yaml_any(str(playbook)))
            and not (
                (playbook.parent / "roles").is_symlink()
                and (playbook.parent / "roles").resolve() == roles
            )
        ]
        self.assertEqual(
            unlinked,
            [],
            "lookup('path_absolute') anchors on playbook_dir, so a role these "
            "playbooks run cannot reach another role's files without a roles "
            "link to the root tree",
        )

    def test_the_lab_mesh_playbook_is_seen(self):
        self.assertIn(_ROOT / "playbooks" / "lab" / "mesh.yml", _sub_playbooks())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
