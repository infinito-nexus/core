import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_HANDLERS_MAIN,
    ROLE_FILE_META_SERVICES,
)

ROLE = PROJECT_ROOT / "roles/sys-svc-compose"

DEFAULTS = DataLoader().load_from_file(
    str(ROLE / ROLE_FILE_DEFAULTS_MAIN), trusted_as_template=True
)
PRUNE = DataLoader().load_from_file(str(ROLE / ROLE_FILE_META_SERVICES))["svc-compose"][
    "prune"
]
ROLE_VARIABLES = {
    **DEFAULTS,
    "COMPOSE_PRUNE_FREE_FLOOR_MIB": PRUNE["free_floor_mib"],
    "COMPOSE_PRUNE_REPEAT_BELOW_PERCENT": PRUNE["repeat_below_percent"],
}
HANDLERS = DataLoader().load_from_file(
    str(ROLE / ROLE_FILE_HANDLERS_MAIN), trusted_as_template=True
)
PRUNE_HANDLER, NODES_HANDLER = (h for h in HANDLERS if "ansible.builtin.script" in h)
RECORD_HANDLER = next(h for h in HANDLERS if "ansible.builtin.set_fact" in h)


def handler_env(handler, last_free_mib):
    """
    Args:
        handler: the prune handler of the stack host or of the other nodes.
        last_free_mib: compose_prune_last_free_mib when the handler runs.

    Returns:
        The environment the handler passes prune.sh under the role defaults
        and the prune values of meta/services.yml.
    """
    variables = {**ROLE_VARIABLES, "compose_prune_last_free_mib": last_free_mib}
    rendered = Templar(loader=DataLoader(), variables=variables).template(
        handler["environment"]
    )
    return {key: str(value) for key, value in rendered.items()}


SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose/files/shell/prune.sh"

KEEP_LABEL = "nexus.infinito.prune=keep"

CONTAINER_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_CALLS"
if [ "$1" = "info" ]; then
\t[ -n "$STUB_ROOT" ] || exit 1
\tprintf '%s\\n' "$STUB_ROOT"
fi
exit 0
"""

DF_STUB = """#!/usr/bin/env bash
[ -n "$STUB_FREE_MIB" ] || exit 1
free="$STUB_FREE_MIB"
if [ -n "$STUB_FREE_AFTER_MIB" ] && grep -q 'image prune' "$STUB_CALLS"; then
\tfree="$STUB_FREE_AFTER_MIB"
fi
printf 'Avail\\n%sM\\n' "$free"
if [ -n "$STUB_HOST_FREE_MIB" ] && [ "${!#}" = / ]; then
\tprintf '%sM\\n' "$STUB_HOST_FREE_MIB"
fi
"""


class TestPruneScript(unittest.TestCase):
    def run_script(
        self,
        *,
        free_mib,
        free_after_mib="",
        root="/var/lib/docker",
        keep_label=KEEP_LABEL,
        **overrides,
    ):
        """
        Args:
            free_mib: free MiB ``df`` reports before a prune; empty fails the probe.
            free_after_mib: free MiB ``df`` reports once an image prune ran;
                empty keeps free_mib.
            root: the Docker data root ``container info`` reports; empty fails
                it. Omitted, Docker's stock root, since the ``df`` stub ignores
                the path and only its presence matters.
            keep_label: the label argument, None to pass none.
            overrides: PRUNE_* variables replacing the prune handler's
                environment under the role defaults, or STUB_HOST_FREE_MIB,
                the free MiB of ``/``; None leaves one unset.

        Returns:
            The completed process and the logged ``container`` calls.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for name, body in (("container", CONTAINER_STUB), ("df", DF_STUB)):
                stub = bin_dir / name
                stub.write_text(body)
                stub.chmod(0o755)
            calls = Path(tmp) / "calls"
            calls.touch()
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "STUB_CALLS": str(calls),
                "STUB_ROOT": root,
                "STUB_FREE_MIB": free_mib,
                "STUB_FREE_AFTER_MIB": free_after_mib,
                "STUB_HOST_FREE_MIB": "",
                **handler_env(PRUNE_HANDLER, ""),
            }
            for key, value in overrides.items():
                if value is None:
                    env.pop(key, None)
                else:
                    env[key] = value
            args = [] if keep_label is None else [keep_label]
            proc = subprocess.run(
                ["bash", str(SCRIPT), *args],
                check=False,
                env=env,
                capture_output=True,
                text=True,
            )
            logged = calls.read_text()  # nocheck: cache-read stub log written per run
            return proc, logged.splitlines()

    def prunes(self, calls):
        return [call for call in calls if "prune" in call.split()]

    def flush(self, *, free_mib, free_after_mib, last_free_mib):
        """
        Args:
            free_mib: free MiB on the data root when the flush starts.
            free_after_mib: free MiB the prune leaves, if it runs.
            last_free_mib: compose_prune_last_free_mib before the flush.

        Returns:
            Whether the prune ran, and compose_prune_last_free_mib after the flush.
        """
        variables = {
            **ROLE_VARIABLES,
            "STORAGE_CONSTRAINED": True,
            "compose_prune_last_free_mib": last_free_mib,
        }
        proc, calls = self.run_script(
            free_mib=free_mib,
            free_after_mib=free_after_mib,
            **handler_env(PRUNE_HANDLER, last_free_mib),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = {"stdout": proc.stdout}
        templar = Templar(
            loader=DataLoader(),
            variables={**variables, "compose_prune_result": result},
        )
        result["changed"] = templar.evaluate_conditional(PRUNE_HANDLER["changed_when"])
        self.assertEqual(result["changed"], bool(self.prunes(calls)))
        templar = Templar(
            loader=DataLoader(),
            variables={**variables, "compose_prune_result": result},
        )
        if all(templar.evaluate_conditional(cond) for cond in RECORD_HANDLER["when"]):
            last_free_mib = str(
                templar.template(
                    RECORD_HANDLER["ansible.builtin.set_fact"][
                        "compose_prune_last_free_mib"
                    ]
                )
            )
        return result["changed"], last_free_mib

    def test_free_at_the_floor_skips_every_prune(self):
        proc, calls = self.run_script(free_mib="30720")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("prune skipped", proc.stdout)
        self.assertEqual(self.prunes(calls), [])

    def test_free_below_the_floor_prunes(self):
        proc, calls = self.run_script(free_mib="30719")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("prune skipped", proc.stdout)
        self.assertEqual(
            self.prunes(calls),
            [
                "container prune -f",
                f"image prune -af --filter label!={KEEP_LABEL}",
                "volume prune -f",
                "buildx prune -af",
                "builder prune -af",
            ],
        )

    def test_a_nearly_full_host_prunes_a_data_root_on_a_disk_of_its_own(self):
        for free_mib, host_free_mib, pruned in (
            ("45000", "15359", True),
            ("45000", "15360", False),
            ("29000", "45000", True),
            ("45000", "", False),
        ):
            with self.subTest(free_mib=free_mib, host_free_mib=host_free_mib):
                proc, calls = self.run_script(
                    free_mib=free_mib, STUB_HOST_FREE_MIB=host_free_mib
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(bool(self.prunes(calls)), pruned)

    def test_unreadable_data_root_prunes(self):
        proc, calls = self.run_script(free_mib="999999", root="")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)

    def test_unmeasured_free_space_prunes(self):
        proc, calls = self.run_script(free_mib="")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)

    def test_missing_floor_fails_before_any_prune(self):
        proc, calls = self.run_script(free_mib="999999", PRUNE_FREE_FLOOR_MIB=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("PRUNE_FREE_FLOOR_MIB", proc.stderr)
        self.assertEqual(self.prunes(calls), [])

    def test_the_image_prune_spares_images_with_the_keep_label(self):
        proc, calls = self.run_script(free_mib="0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        image_prunes = [call for call in calls if call.startswith("image prune")]
        self.assertEqual(
            image_prunes, [f"image prune -af --filter label!={KEEP_LABEL}"]
        )

    def test_a_missing_keep_label_stops_before_anything_is_pruned(self):
        proc, calls = self.run_script(free_mib="0", keep_label=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(calls, [])

    def test_missing_repeat_share_fails_before_any_prune(self):
        proc, calls = self.run_script(free_mib="1000", PRUNE_REPEAT_BELOW_PERCENT=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("PRUNE_REPEAT_BELOW_PERCENT", proc.stderr)
        self.assertEqual(self.prunes(calls), [])

    def test_unset_last_free_space_fails_before_any_prune(self):
        proc, calls = self.run_script(free_mib="1000", PRUNE_LAST_FREE_MIB=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("PRUNE_LAST_FREE_MIB", proc.stderr)
        self.assertEqual(self.prunes(calls), [])

    def test_worker_above_half_of_what_the_last_prune_kept_skips(self):
        proc, calls = self.run_script(free_mib="12001", PRUNE_LAST_FREE_MIB="24000")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("prune skipped", proc.stdout)
        self.assertEqual(self.prunes(calls), [])

    def test_worker_at_half_of_what_the_last_prune_kept_prunes(self):
        proc, calls = self.run_script(free_mib="12000", PRUNE_LAST_FREE_MIB="24000")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)

    def test_record_below_half_the_floor_never_skips(self):
        for free_mib, last_free_mib in (("3", "0"), ("15000", "15359")):
            with self.subTest(last_free_mib=last_free_mib):
                proc, calls = self.run_script(
                    free_mib=free_mib, PRUNE_LAST_FREE_MIB=last_free_mib
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(len(self.prunes(calls)), 5)

    def test_record_at_half_the_floor_skips_above_half_of_it(self):
        proc, calls = self.run_script(free_mib="7681", PRUNE_LAST_FREE_MIB="15360")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("prune skipped", proc.stdout)
        self.assertEqual(self.prunes(calls), [])

    def test_record_does_not_skip_an_unmeasured_data_root(self):
        proc, calls = self.run_script(
            free_mib="999999", root="", PRUNE_LAST_FREE_MIB="24000"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)

    def test_prune_below_the_floor_reports_what_it_kept(self):
        proc, calls = self.run_script(free_mib="20000", free_after_mib="21500")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)
        self.assertIn("kept 21500 MiB free after the prune", proc.stdout)

    def test_prune_reaching_the_floor_reports_nothing_kept(self):
        proc, calls = self.run_script(free_mib="30000", free_after_mib="30720")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.prunes(calls)), 5)
        self.assertNotIn("kept", proc.stdout)

    def test_a_prune_names_the_free_space_before_and_after_it(self):
        for free_after_mib in ("21500", "40000"):
            with self.subTest(free_after_mib=free_after_mib):
                proc, _ = self.run_script(
                    free_mib="14000",
                    free_after_mib=free_after_mib,
                    STUB_HOST_FREE_MIB="9000",
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    [
                        re.findall(r"(\S+) (\d+) MiB", line)
                        for line in proc.stdout.splitlines()
                        if line.startswith("Free ")
                    ],
                    [
                        [("/", "9000"), ("/var/lib/docker", free_mib)]
                        for free_mib in ("14000", free_after_mib)
                    ],
                )

    def test_a_skipped_prune_reports_no_free_space_after_it(self):
        proc, _ = self.run_script(free_mib="40000")
        self.assertNotIn("Free after", proc.stdout)

    def test_manager_run_prunes_once_per_halving_of_the_space_it_kept(self):
        flushes = [
            ("29000", "29500", True, "29500"),
            ("27000", "27500", False, "29500"),
            ("22000", "22500", False, "29500"),
            ("14751", "15000", False, "29500"),
            ("14750", "16000", True, "16000"),
            ("8001", "8500", False, "16000"),
            ("8000", "8500", True, "8500"),
            ("7000", "7500", True, "7500"),
        ]
        last_free_mib = ""
        for free_mib, free_after_mib, pruned, recorded in flushes:
            with self.subTest(free_mib=free_mib):
                ran, last_free_mib = self.flush(
                    free_mib=free_mib,
                    free_after_mib=free_after_mib,
                    last_free_mib=last_free_mib,
                )
                self.assertEqual(ran, pruned)
                self.assertEqual(last_free_mib, recorded)

    def test_the_other_nodes_prune_whenever_the_stack_host_did(self):
        for constrained, host_pruned, expected in (
            (True, True, True),
            (True, False, False),
            (False, False, False),
        ):
            templar = Templar(
                loader=DataLoader(),
                variables={
                    "STORAGE_CONSTRAINED": constrained,
                    "compose_prune_result": {"changed": host_pruned},
                },
            )
            with self.subTest(constrained=constrained, host_pruned=host_pruned):
                self.assertEqual(
                    all(
                        templar.evaluate_conditional(cond)
                        for cond in NODES_HANDLER["when"]
                    ),
                    expected,
                )

    def test_a_node_does_not_skip_because_of_what_the_stack_host_kept(self):
        for handler, pruned in ((PRUNE_HANDLER, False), (NODES_HANDLER, True)):
            with self.subTest(handler=handler["name"]):
                proc, calls = self.run_script(
                    free_mib="20000", **handler_env(handler, "24000")
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(bool(self.prunes(calls)), pruned)

    def test_host_whose_prune_regains_the_floor_prunes_below_it_every_flush(self):
        last_free_mib = ""
        for free_mib in ("30000", "29000", "30719"):
            with self.subTest(free_mib=free_mib):
                ran, last_free_mib = self.flush(
                    free_mib=free_mib,
                    free_after_mib="40000",
                    last_free_mib=last_free_mib,
                )
                self.assertTrue(ran)
                self.assertEqual(last_free_mib, "")

    def test_prune_regaining_the_floor_clears_a_kept_record(self):
        ran, last_free_mib = self.flush(
            free_mib="12000", free_after_mib="40000", last_free_mib="24000"
        )
        self.assertTrue(ran)
        self.assertEqual(last_free_mib, "")
        ran, last_free_mib = self.flush(
            free_mib="20000", free_after_mib="20500", last_free_mib=last_free_mib
        )
        self.assertTrue(ran)
        self.assertEqual(last_free_mib, "20500")

    def test_free_space_at_the_floor_clears_a_kept_record(self):
        ran, last_free_mib = self.flush(
            free_mib="40000", free_after_mib="40000", last_free_mib="24000"
        )
        self.assertFalse(ran)
        self.assertEqual(last_free_mib, "")
        ran, last_free_mib = self.flush(
            free_mib="20000", free_after_mib="20500", last_free_mib=last_free_mib
        )
        self.assertTrue(ran)
        self.assertEqual(last_free_mib, "20500")


if __name__ == "__main__":
    unittest.main()
