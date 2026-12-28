from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.env.parser import parse_static_env
from utils.github.variant.baseline import BASELINE_FLOOR

from ._migration_helpers import (
    COMPAT,
    DEFAULTS,
    checkout_fixups,
    reread,
    stages_here,
)

ROLE = Path("roles/sys-front-tls-selfsigned/tasks")
TASKS = (ROLE / "00_core.yml", ROLE / "01_generate_leaf.yml")
SAN = f"dashboard.{parse_static_env(DEFAULTS)['INFINITO_DOMAIN']}"
CA = (
    "req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -subj /CN=ci "
    "-days 1 -addext basicConstraints=critical,CA:TRUE "
    "-addext keyUsage=critical,keyCertSign,cRLSign -addext subjectKeyIdentifier=hash"
)
LEAF = (
    "genrsa -out leaf.key 2048",
    "req -new -key leaf.key -out leaf.csr -config leaf.cnf",
    (
        "x509 -req -in leaf.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out leaf.pem "
        "-days 1 -sha256 -extfile leaf.cnf -extensions"
    ),
)


def _openssl(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["openssl", *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def _baseline_role(root: Path) -> bool:
    """Args:
        root: the checkout the floor release's leaf tasks land in.

    Returns:
        whether the floor release is fetched.
    """
    for task in TASKS:
        shown = subprocess.run(
            ["git", "show", f"{BASELINE_FLOOR}:{task.as_posix()}"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if shown.returncode != 0:
            return False
        (root / task).parent.mkdir(parents=True, exist_ok=True)
        (root / task).write_text(shown.stdout, encoding="utf-8")
    return True


def _leaf_inputs(root: Path) -> tuple[str, str]:
    """Args:
        root: the baseline checkout whose leaf tasks are read.

    Returns:
        the rendered openssl config and the extension section the sign task
        passes to ``-extensions``.
    """
    conf_task, sign_task = (load_yaml_str(reread(root / task)) for task in TASKS)
    content = next(
        t["ansible.builtin.copy"]["content"]
        for t in conf_task
        if "ansible.builtin.copy" in t
    )
    conf = (
        jinja2.Environment(autoescape=True)
        .from_string(content)
        .render(
            tls_selfsigned_key_bits=2048,
            tls_selfsigned_subject={"C": "DE", "O": "infinito", "OU": "ci"},
            _ss_cn=SAN,
            _ss_san=[SAN],
        )
    )
    argv = next(
        t["ansible.builtin.command"]["argv"]
        for t in sign_task
        if "x509" in t.get("ansible.builtin.command", {}).get("argv", [])
    )
    return conf, argv[argv.index("-extensions") + 1]


def strict_verdict(root: Path, work: Path) -> str:
    """Args:
        root: the baseline checkout whose leaf tasks sign the certificate.
        work: scratch directory for the CA, key, CSR and leaf.

    Returns:
        the output of ``openssl verify -x509_strict`` for a leaf the tasks sign.
    """
    conf, extensions = _leaf_inputs(root)
    (work / "leaf.cnf").write_text(conf, encoding="utf-8")
    steps = [CA.split(), *(step.split() for step in LEAF)]
    steps[-1].append(extensions)
    for step in steps:
        done = _openssl(step, work)
        if done.returncode != 0:
            raise AssertionError(f"openssl {step[0]} failed: {done.stderr}")
    verified = _openssl(
        ["verify", "-x509_strict", "-CAfile", "ca.pem", "leaf.pem"], work
    )
    return verified.stdout + verified.stderr


class TestBaselineLeafAkid(unittest.TestCase):
    def _signed(self, fixed: bool) -> str:
        with tempfile.TemporaryDirectory() as raw:
            root, work = Path(raw) / "baseline", Path(raw) / "work"
            root.mkdir()
            work.mkdir()
            if not _baseline_role(root):
                self.skipTest(f"{BASELINE_FLOOR} is not fetched")
            if fixed:
                stages_here(root)
                result = checkout_fixups(root, COMPAT)
                self.assertEqual(result.returncode, 0, result.stderr)
            return strict_verdict(root, work)

    def test_the_floor_release_signs_a_strictly_valid_leaf_after_the_fixup(
        self,
    ) -> None:
        self.assertIn("leaf.pem: OK", self._signed(fixed=True))

    def test_negative_control_the_floor_release_alone_fails_strict_verification(
        self,
    ) -> None:
        version = _openssl(["version"], PROJECT_ROOT).stdout.split()[1]
        if int(version.split(".")[0]) < 4:
            self.skipTest("OpenSSL before 4 adds the key identifiers on its own")
        self.assertIn("Missing Authority Key Identifier", self._signed(fixed=False))

    def test_a_baseline_with_the_leaf_extension_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stages_here(root)
            for task in TASKS:
                (root / task).parent.mkdir(parents=True, exist_ok=True)
                (root / task).write_text(
                    read_text(str(PROJECT_ROOT / task)), encoding="utf-8"
                )
            result = checkout_fixups(root, COMPAT)
            after = [reread(root / task) for task in TASKS]
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("drop this fixup", result.stderr)
        self.assertEqual(after, [read_text(str(PROJECT_ROOT / task)) for task in TASKS])


if __name__ == "__main__":
    unittest.main()
