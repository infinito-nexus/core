# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import unittest
import unittest.mock

from ansible.plugins.loader import lookup_loader

from .test_resolve_render_once import (
    DOMAIN,
    resolve_tasks,
    run_tasks,
)


class TestShallowMatchesBuiltinForEveryRole(unittest.TestCase):
    def test_the_shallow_lookup_never_deep_copies_the_task_variables(self) -> None:
        real_get = lookup_loader.get
        copies = []

        def get(name, *args, **kwargs):
            plugin = real_get(name, *args, **kwargs)
            if name == "template":
                original = plugin.run

                def watched(terms, variables=None, **options):
                    copies.append(type(variables).__name__)
                    return original(terms, variables=variables, **options)

                plugin.run = watched
            return plugin

        with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
            run_tasks(resolve_tasks(), "web-svc-logout", f"x.app.{DOMAIN}", True)
        self.assertTrue(copies)
        self.assertEqual(set(copies), {"_SharedVariables"})


if __name__ == "__main__":
    unittest.main()
