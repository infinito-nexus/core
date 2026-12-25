from __future__ import annotations

import unittest

from ._recorded_task import RecordedTask


class ProbeScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ())

    def test_the_probe_gets_each_word_of_its_arguments_apart(self):
        done = self.task.run(
            "probe.sh",
            {
                "PROBE_SCRIPT": 'printf \'<%s>\' "$0" "$@"; exit 5',
                "PROBE_ARGS": " https://one.example  *  ",
            },
        )
        self.assertEqual(done.stdout, "<probe><https://one.example><*>", done.stderr)
        self.assertEqual(done.returncode, 5)

    def test_a_task_without_a_probe_text_fails(self):
        for case, env in {"unset": {}, "empty": {"PROBE_SCRIPT": ""}}.items():
            with self.subTest(case):
                done = self.task.run("probe.sh", env)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("PROBE_SCRIPT", done.stderr)


if __name__ == "__main__":
    unittest.main()
