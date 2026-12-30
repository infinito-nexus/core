from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from . import PROJECT_ROOT
from .test_release_host import load

PROOF = PROJECT_ROOT / "roles/web-app-semaphore/files/python/proof_of_release.py"
DENIED = {
    "unreachable": True,
    "msg": "Failed to connect to the host via ssh: admin@203.0.113.10: "
    "Permission denied (publickey).",
}


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.mod = load(PROOF, "proof_of_release")
        self.counts = {"kept": 2, "removed": dict.fromkeys(self.mod.COUNTS, 1)}
        self.done = {"rc": 0, "stdout": f"noise\n{json.dumps(self.counts)}\n"}

    def report(self, release, proof=None):
        return self.mod.report(
            "203.0.113.10", release, [] if proof is None else [proof]
        )

    def test_every_proof_login_has_to_be_refused(self):
        let_in = {"rc": 0, "stdout": ""}
        code, line = self.mod.report("203.0.113.10", self.done, [DENIED, let_in])
        self.assertEqual(code, 1)
        self.assertIn("still logs in", line["failed"])
        code, line = self.mod.report("203.0.113.10", self.done, [DENIED, {}])
        self.assertEqual(code, 1)
        self.assertIn("unproven", line["failed"])
        self.assertEqual(
            self.mod.report("203.0.113.10", self.done, [DENIED, DENIED])[0], 0
        )

    def test_a_proven_release_ends_with_its_counts(self):
        self.assertEqual(self.report(self.done), (0, None))
        self.assertEqual(
            self.report(self.done, DENIED),
            (0, {"host": "203.0.113.10", "released": True, **self.counts}),
        )

    def test_a_login_after_the_release_fails_it(self):
        for proof in ({"rc": 0, "stdout": ""}, {"rc": 1, "failed": True}):
            with self.subTest(proof=proof):
                code, line = self.report(self.done, proof)
                self.assertEqual(code, 1)
                self.assertFalse(line["released"])
                self.assertIn("still logs in", line["failed"])

    def test_an_unproven_release_fails(self):
        for proof in ({}, {"unreachable": True, "msg": "Connection timed out"}):
            with self.subTest(proof=proof):
                code, line = self.report(self.done, proof)
                self.assertEqual(code, 1)
                self.assertIn("unproven", line["failed"])

    def test_refusals_and_failures_of_the_release_call(self):
        refused = {"rc": 2, "failed": True, "stdout": '{"refused": "no key"}\n'}
        cases = {
            "released already": (DENIED, 2, "refused", "refuses the task agent key"),
            "helper refusal": (refused, 2, "refused", "no key"),
            "no result": ({}, 1, "failed", "ended without its result"),
            "forged counts": (
                {"rc": 0, "stdout": '{"kept": -1, "removed": {}}\n'},
                1,
                "failed",
                "ended without its result",
            ),
        }
        for case, (release, code, kind, text) in cases.items():
            with self.subTest(case):
                got, line = self.report(release, DENIED)
                self.assertEqual(got, code)
                self.assertEqual(set(line), {"host", "released", kind}, line)
                self.assertIn(text, line[kind])

    def test_main_reads_the_tree_files(self):
        with tempfile.TemporaryDirectory() as scratch:
            release = Path(scratch) / "release"
            proof = Path(scratch) / "proof"
            release.write_text(json.dumps(self.done), encoding="utf-8")
            proof.write_text(json.dumps(DENIED), encoding="utf-8")
            stdout = io.StringIO()
            code = self.mod.main(
                ["report", "203.0.113.10", str(release), str(proof)], stdout
            )
        self.assertEqual(code, 0)
        (line,) = stdout.getvalue().splitlines()
        self.assertTrue(json.loads(line)["released"])


if __name__ == "__main__":
    unittest.main()
