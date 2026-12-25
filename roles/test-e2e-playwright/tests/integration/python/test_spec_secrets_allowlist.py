from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT
from ._spec_secrets_process import scratch_text

SYNC = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "local" / "sync" / "role.sh"
SYNC_PATH = ("scripts", "tests", "deploy", "local", "sync", "role.sh")
EXTRA_PATH = ("utils", "tests", "local", "sync_extra_vars.py")
EXTRA = PROJECT_ROOT.joinpath(*EXTRA_PATH)
PACKAGES = (
    ("utils", "__init__.py"),
    ("utils", "tests", "__init__.py"),
    ("utils", "tests", "local", "__init__.py"),
)
INJECTED = 'x"], "TEST_E2E_PLAYWRIGHT_RUNNER": ["npx --reporter=html'
PARAMETERS = {
    "role": 'web-app-x"], "TEST_E2E_PLAYWRIGHT_MASK_ARGV": [], "x": ["y',
    "base": '#001f3f", "TEST_E2E_PLAYWRIGHT_MASK_ARGV": [], "x": "y',
    "keep": 'false", "TEST_E2E_PLAYWRIGHT_MASK_ARGV": [], "x": "y',
    "pw": INJECTED,
}
EXPECTED_EXTRA = {
    "APPLICATIONS_WHITELIST": [PARAMETERS["role"]],
    "sync_scope": "role",
    "sync_task": "",
    "DESIGN_BASE_COLOR": PARAMETERS["base"],
    "sync_playwright": True,
    "TEST_E2E_PLAYWRIGHT_ARGUMENTS": shlex.split(INJECTED),
    "test_e2e_playwright_keep": PARAMETERS["keep"],
}
ROLE_PASTE = (
    '{"APPLICATIONS_WHITELIST": [role], ',
    '{**json.loads("{\\"APPLICATIONS_WHITELIST\\": [\\"" + role + "\\"]}"), ',
)
PW_PASTE = (
    'extra["TEST_E2E_PLAYWRIGHT_ARGUMENTS"] = shlex.split(pw)',
    'extra.update(json.loads("{\\"TEST_E2E_PLAYWRIGHT_ARGUMENTS\\": [\\"" + pw + "\\"]}"))',
)
STUBS = {
    ("scripts", "meta", "env", "load.sh"): "INFINITO_INVENTORY_DIR=/inventory\n",
    ("scripts", "tests", "deploy", "local", "exec", "container.sh"): (
        'printf \'%s\' "$cmd" > "$PROBE_FILE"\n'
    ),
}


def synced_extra(*replacements: tuple[str, str]) -> dict:
    """Run ``role.sh`` with the ``PARAMETERS`` and read the extra vars it hands on.

    Args:
        *replacements: changes to the extra-vars builder ``role.sh`` runs, for
            a negative control.

    Returns:
        The first ``-e`` value of the playbook command, parsed as JSON.
    """
    source = read_text(str(EXTRA))
    for old, new in replacements:
        if source.count(old) != 1:
            raise AssertionError(f"sync_extra_vars.py no longer holds {old!r} once")
        source = source.replace(old, new)
    staged = {
        SYNC_PATH: read_text(str(SYNC)),
        EXTRA_PATH: source,
        **{parts: read_text(str(PROJECT_ROOT.joinpath(*parts))) for parts in PACKAGES},
        **STUBS,
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for parts, text in staged.items():
            root.joinpath(*parts).parent.mkdir(parents=True, exist_ok=True)
            root.joinpath(*parts).write_text(text, encoding="utf-8")
        (root / "bin").mkdir()
        (root / "bin" / "python3").symlink_to(sys.executable)
        probe = root / "cmd"
        subprocess.run(
            ["bash", str(root.joinpath(*SYNC_PATH))],
            capture_output=True,
            check=True,
            env={
                "PATH": f"{root / 'bin'}:/usr/bin:/bin",
                "HOME": tmp,
                **PARAMETERS,
                "PROBE_FILE": str(probe),
            },
        )
        words = shlex.split(scratch_text(probe))
        return json.loads(words[words.index("-e") + 1])


class TestSpecSecretsAllowlist(unittest.TestCase):
    def test_the_sync_writes_every_parameter_through_one_json_dumps(self) -> None:
        self.assertEqual(synced_extra(), EXPECTED_EXTRA)


class TestSpecSecretsAllowlistNegativeControls(unittest.TestCase):
    def test_a_sync_that_pastes_a_parameter_into_the_json_is_caught(self) -> None:
        for paste, injected in (
            (ROLE_PASTE, "TEST_E2E_PLAYWRIGHT_MASK_ARGV"),
            (PW_PASTE, "TEST_E2E_PLAYWRIGHT_RUNNER"),
        ):
            with self.subTest(injected=injected):
                self.assertIn(injected, synced_extra(paste))


if __name__ == "__main__":
    unittest.main()
