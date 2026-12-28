# covers: plugins/action/package_install.py utils/packages/calls.py utils/packages/outcome.py
import unittest
import unittest.mock as mock

from plugins.action.package_install import ActionModule
from utils.packages.calls import PACMAN_REFRESH, ModuleCall, RetryPolicy

BUILD = ModuleCall(
    "kewlfft.aur.aur",
    {"name": ["nfs-ganesha"]},
    become_user="aur_builder",
    retry=RetryPolicy(attempts=3, seconds=0),
)
MISSING = "warning: failed to retrieve some files"


class TestStaleIndex(unittest.TestCase):
    def _calls(self, *results):
        action = ActionModule.__new__(ActionModule)
        pending = list(results)

        def execute(call, _task_vars, _facts):
            return {"changed": True} if call is PACMAN_REFRESH else pending.pop(0)

        action._execute = mock.Mock(side_effect=execute)
        self.result = action._attempt(BUILD, {}, {})
        return [entry.args[0] for entry in action._execute.call_args_list]

    def test_the_index_is_refreshed_before_the_next_try(self):
        for key in ("msg", "stdout", "stderr"):
            with self.subTest(key):
                calls = self._calls({"failed": True, key: MISSING}, {"changed": True})
                self.assertEqual(calls, [BUILD, PACMAN_REFRESH, BUILD])
                self.assertFalse(self.result.get("failed"))

    def test_another_failure_keeps_the_index(self):
        calls = self._calls(
            {"failed": True, "msg": "makepkg: a failure occurred in build()"},
            {"changed": True},
        )
        self.assertEqual(calls, [BUILD, BUILD])

    def test_the_last_failure_is_reported_as_the_build(self):
        calls = self._calls(*[{"failed": True, "msg": MISSING} for _ in range(3)])
        self.assertEqual(calls, [BUILD, PACMAN_REFRESH] * 2 + [BUILD])
        self.assertTrue(self.result["failed"])
        self.assertEqual(self.result["module"], BUILD.module)


if __name__ == "__main__":
    unittest.main()
