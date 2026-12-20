from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-net-wireguard.test_provider_rendering"
)
PROFILE = _unit.PROFILE
TEMPLATE = _unit.TEMPLATE
render = _unit.render
rule = _unit.rule
sections = _unit.sections
values = _unit.values

FAKE_IP = Path(__file__).with_name("fixtures") / "ip"
RUN_HOOKS = FAKE_IP.with_name("run_hooks.sh")
HOOK_VARIANTS = FAKE_IP.with_name("hooks")
WIDER = {
    **PROFILE,
    "scope": {
        **PROFILE["scope"],
        "bridges": [
            *PROFILE["scope"]["bridges"],
            {"name": "oldbr0", "subnet": "192.168.244.0/24"},
        ],
    },
}


class Kernel:
    def __init__(self, root: str) -> None:
        self.bin = Path(root)
        (self.bin / "ip").symlink_to(FAKE_IP)

    def rules(self) -> list[dict[str, str]]:
        state = self.bin / "rules.json"
        if not state.exists():
            return []
        return json.loads(state.read_text())  # nocheck: cache-read stub state

    def journal(self) -> list[tuple[str, dict[str, str]]]:
        state = self.bin / "journal.json"
        if not state.exists():
            return []
        entries = json.loads(state.read_text())  # nocheck: cache-read stub state
        return [(verb, selector) for verb, selector in entries]

    def hooks(self, rendered: str, *keys: str) -> list[str]:
        """
        Args:
            rendered: a rendered provider interface.
            keys: the wg-quick hooks to run, in order.

        Returns:
            Every hook command that exited non-zero, as wg-quick runs them.
        """
        conf = self.bin / "wg-provider.conf"
        conf.write_text(rendered)
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        done = subprocess.run(
            [str(RUN_HOOKS), str(conf), *keys],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.splitlines()


def variant(key: str, replacement: str = "") -> str:
    """
    Args:
        key: the wg-quick hook whose rendering loop the variant replaces.
        replacement: the path of a loop below fixtures/hooks to render instead;
            empty drops the hook.

    Returns:
        The provider template with that one hook loop replaced.
    """
    source = read_text(TEMPLATE)
    loop = re.search(
        rf"^{{% for [^\n]*%}}\n{key} = [^\n]*\n{{% endfor %}}\n",
        source,
        re.MULTILINE,
    )
    if loop is None:
        raise AssertionError(f"the template renders no {key} loop")
    instead = read_text(str(HOOK_VARIANTS / replacement)) if replacement else ""
    return source.replace(loop.group(0), instead)


def added_rules(rendered: str) -> list[dict[str, str]]:
    return [
        rule(command)[1]
        for command in values(sections(rendered)["Interface"], "PostUp")
    ]


def teardown_findings(rendered: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        failed = kernel.hooks(rendered, "PreUp", "PostUp")
        added = kernel.journal()
        failed += kernel.hooks(rendered, "PreDown")
        removed = kernel.journal()[len(added) :]
        left = kernel.rules()
    expected = [("del", selector) for _, selector in reversed(added)]
    findings = [f"a hook failed: {command}" for command in failed]
    if not added or removed != expected:
        findings.append("PreDown does not delete the PostUp rules in reverse order")
    if left:
        findings.append(f"PreDown left {left}")
    return findings


def restart_findings(rendered: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        clean = kernel.hooks(rendered, "PreUp", "PostUp")
        unclean = kernel.hooks(rendered, "PreUp", "PostUp")
        left = kernel.rules()
    findings = [*clean, *unclean]
    if left != added_rules(rendered):
        findings.append(f"the restart left {left}")
    return findings


def rescope_findings(before: str, after: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        kernel.hooks(before, "PreUp", "PostUp")
        failed = kernel.hooks(after, "PreDown", "PreUp", "PostUp")
        left = kernel.rules()
    findings = [f"a hook failed: {command}" for command in failed]
    if left != added_rules(after):
        findings.append(f"the restart left {left}")
    return findings


class TestProviderHooks(unittest.TestCase):
    def setUp(self) -> None:
        self.rendered = render()

    def test_predown_deletes_what_postup_added(self) -> None:
        self.assertEqual([], teardown_findings(self.rendered))
        unreversed = variant("PreDown", "pre/down/unreversed")
        self.assertTrue(teardown_findings(render(source=unreversed)))

    def test_a_restart_after_an_unclean_stop_finds_no_stale_rule(self) -> None:
        self.assertEqual([], restart_findings(self.rendered))
        controls = {
            "without PreUp": variant("PreUp"),
            "intolerant PreUp": variant("PreUp", "pre/up/intolerant"),
        }
        for name, source in controls.items():
            with self.subTest(control=name):
                self.assertTrue(restart_findings(render(source=source)))

    def test_a_rescoped_restart_keeps_only_the_new_scope_rules(self) -> None:
        wider = render(profile=WIDER)
        self.assertEqual([], rescope_findings(wider, self.rendered))
        self.assertEqual([], rescope_findings(self.rendered, wider))
        per_rule = variant("PreUp", "pre/up/per_rule")
        self.assertTrue(rescope_findings(wider, render(source=per_rule)))
        intolerant = variant("PreDown", "pre/down/intolerant")
        self.assertTrue(
            rescope_findings(self.rendered, render(source=intolerant, profile=WIDER))
        )


if __name__ == "__main__":
    unittest.main()
