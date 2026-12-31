# covers: tasks/utils/rbac/** roles/web-app-homeassistant/** roles/web-app-jellyfin/** roles/sys-ctl-mtn-rbac-sync/** roles/svc-db-openldap/files/python/ldap/** roles/svc-bkp-volume-2-local/files/python/baudolo/maintenance.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from ._hook import PodHook

HOOKS = {
    "container": ("web-app-homeassistant", "utils/ldap.yml"),
    "host": ("web-app-jellyfin", "utils/photo_sync.yml"),
}


class TestTheHookReachesThePod(unittest.TestCase):
    def test_a_hook_of_either_kind_runs_from_the_stack_host(self) -> None:
        for kind, (role, file) in HOOKS.items():
            with self.subTest(kind):
                hook = PodHook(self, (role, 0), file, "app:1000")
                self.assertIn("RBAC_SYNC_HOST_NODE", hook.facts)
                done = hook.run()
                self.assertEqual(
                    f"[{role}] reached the pod\n", done.stdout, done.stderr
                )


if __name__ == "__main__":
    unittest.main()
