from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import load_yaml_any

from ._incus import FILTERS, ROLE, evaluate

DESTROY = load_yaml_any(
    str(ROLE / "tasks" / "workspace" / "destroy.yml"), default_if_missing=[]
)
A = "0c6f7a52-3d1e-4b8a-9f00-2a7b1c9d4e5f"
PROJECT = f"ws-{A}"
OTHER = "ws-9e0c4c30-9aca-41fc-9695-90578dc0aac1"
IMAGE = f"/1.0/images/4b1c9d2e?project={PROJECT}"
VOLUME = f"/1.0/storage-pools/agents/volumes/custom/data?project={PROJECT}"
PROFILE = f"/1.0/profiles/large?project={PROJECT}"
PROJECTS = [
    {
        "name": "default",
        "used_by": ["/1.0/profiles/default", "/1.0/images/aaaa"],
    },
    {
        "name": PROJECT,
        "used_by": [
            f"/1.0/profiles/default?project={PROJECT}",
            IMAGE,
            VOLUME,
            PROFILE,
        ],
    },
    {
        "name": OTHER,
        "used_by": [f"/1.0/images/bbbb?project={OTHER}"],
    },
]
FOREIGN = (
    "/1.0/images/cccc",
    f"/1.0/images/dddd?project={OTHER}",
)
REMOVE = "🗑️ Remove the images, profiles and volumes"
PROJECT_DELETE = "🗑️ Remove the project ws-{{ WORKSPACE }}"


def _removed(tasks: list, projects: list) -> list[str]:
    """Args:
        tasks: the parsed ``destroy.yml``.
        projects: ``incus query /1.0/projects?recursion=1`` of the host.

    Returns:
        The API paths every ``incus query -X DELETE`` task of the destroy
        sends before it removes the project, in the order it sends them.
    """
    removed = []
    for task in tasks:
        if task["name"] == PROJECT_DELETE:
            return removed
        argv = task.get("ansible.builtin.command", {}).get("argv", [])
        if argv[:2] == ["incus", "query"] and "DELETE" in argv:
            removed += evaluate(
                task["loop"],
                {
                    "svc_virt_incus_ws_project": PROJECT,
                    "svc_virt_incus_ws_projects": projects,
                },
            )
    raise LookupError(f"destroy.yml has no task named {PROJECT_DELETE!r}")


def _holding(path: str) -> list:
    """Args:
        path: one ``used_by`` entry besides the project's own image.

    Returns:
        The projects payload whose workspace project lists ``path``.
    """
    return [{"name": PROJECT, "used_by": [IMAGE, path]}]


class TestWorkspaceDestroy(unittest.TestCase):
    def test_destroy_empties_the_project_before_it_removes_it(self):
        removed = _removed(DESTROY, PROJECTS)
        self.assertEqual(sorted(removed), sorted([IMAGE, VOLUME, PROFILE]))
        self.assertEqual(removed[0], PROFILE)

    def test_destroy_keeps_the_default_profile_and_other_projects(self):
        removed = _removed(DESTROY, PROJECTS)
        self.assertNotIn(f"/1.0/profiles/default?project={PROJECT}", removed)
        self.assertFalse([path for path in removed if PROJECT not in path])

    def test_destroy_of_a_workspace_without_a_project_removes_nothing(self):
        self.assertEqual(_removed(DESTROY, PROJECTS[:1]), [])

    def test_negative_control_a_destroy_that_leaves_the_image_is_caught(self):
        mutant = [task for task in DESTROY if not task["name"].startswith(REMOVE)]
        self.assertNotIn(IMAGE, _removed(mutant, PROJECTS))

    def test_a_path_outside_the_project_is_refused(self):
        for foreign in FOREIGN:
            with self.subTest(path=foreign), self.assertRaises(AnsibleFilterError):
                FILTERS.incus_workspace_leftovers(PROJECT, _holding(foreign))


if __name__ == "__main__":
    unittest.main()
