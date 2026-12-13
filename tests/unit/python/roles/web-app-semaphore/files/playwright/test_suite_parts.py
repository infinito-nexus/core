from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SPECS = ROLE / "files" / "playwright"
GATE = re.compile(
    r"(?<!function )\b(?:requireSuite|requireWorkspaces|skipUnlessWorkspaces)\("
)
PARTNER_GATE = re.compile(r"'([\w-]+)' in SEMAPHORE_PARTNER_WORKSPACE_SUITES")
PARTNER_ENVS = "*/templates/playwright.env.j2"
CONSTANT = re.compile(r'^const ([A-Z][A-Z0-9_]*) = "([^"]*)";$', re.MULTILINE)
STRING = re.compile(r'^"([^"]*)"$')
NESTING = {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}


def _declared() -> set[str]:
    services = load_yaml_any(ROLE / ROLE_FILE_META_SERVICES)
    return set(services["semaphore"]["workspaces"]["suites"])


def _top_level(text: str, separator: str) -> list[str]:
    """Args:
        text: a JavaScript expression list.
        separator: the character to split at outside brackets and strings.

    Returns:
        The stripped pieces of ``text``.
    """
    pieces, depth, quote, start = [], 0, "", 0
    for offset, char in enumerate(text):
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'`":
            quote = char
        elif char in NESTING:
            depth += NESTING[char]
        elif char == separator and depth == 0:
            pieces.append(text[start:offset].strip())
            start = offset + 1
    pieces.append(text[start:].strip())
    return pieces


def _arguments(text: str, start: int) -> list[str]:
    """Args:
        text: a spec file.
        start: the offset just past a gate's opening parenthesis.

    Returns:
        The gate's arguments, none for an empty call.
    """
    depth = 1
    for offset in range(start, len(text)):
        depth += NESTING.get(text[offset], 0)
        if depth == 0:
            inner = text[start:offset].strip()
            return _top_level(inner, ",") if inner else []
    raise ValueError(f"no closing parenthesis after offset {start}")


def _parts(argument: str, constants: dict[str, str]) -> list[str] | None:
    """Args:
        argument: one gate argument.
        constants: the file's top-level string constants.

    Returns:
        Every part the argument can name: a string, a constant holding one,
        or both arms of a conditional; None when one of them is neither.
    """
    conditional = _top_level(argument, "?")
    arms = _top_level(conditional[1], ":") if len(conditional) == 2 else [argument]
    parts = []
    for arm in arms:
        literal = STRING.match(arm)
        if literal is None and arm not in constants:
            return None
        parts.append(literal.group(1) if literal else constants[arm])
    return parts


def _gated(specs: dict[str, str], envs: dict[str, str]) -> tuple[list, list[str]]:
    """Args:
        specs: spec file name -> its text.
        envs: partner ``playwright.env.j2`` path -> its text.

    Returns:
        ``(gates, unnamed)``: ``(file, suite)`` of every suite a spec gate or a
        partner gate names, and one message per spec gate argument that names
        no part.
    """
    gates, unnamed = [], []
    for name, text in sorted(specs.items()):
        file = name.removeprefix("test-").removesuffix(".js")
        constants = dict(CONSTANT.findall(text))
        for gate in GATE.finditer(text):
            for argument in _arguments(text, gate.end()) or ['""']:
                parts = _parts(argument, constants)
                if parts is None:
                    unnamed.append(f"{name}: {argument} names no part")
                    continue
                gates += [(name, f"{file}-{part}" if part else file) for part in parts]
    for name, text in sorted(envs.items()):
        gates += [(name, suite) for suite in PARTNER_GATE.findall(text)]
    return gates, unnamed


def part_findings(
    specs: dict[str, str], envs: dict[str, str], declared: set[str]
) -> list[str]:
    """Args:
        specs: spec file name -> its text.
        envs: partner ``playwright.env.j2`` path -> its text.
        declared: every suite ``meta/services.yml`` declares.

    Returns:
        One message when no gate is found at all, per gate argument that names
        no part, per suite a gate requires that ``meta/services.yml`` does not
        declare, so no variant can ever run the tests behind it, and per
        declared suite no gate requires, so its variant runs nothing of it.
    """
    gates, findings = _gated(specs, envs)
    if not gates:
        findings.insert(0, "no suite gate found")
    findings += [
        f"{name}: {suite} is not declared"
        for name, suite in gates
        if suite not in declared
    ]
    gated = {suite for _, suite in gates}
    findings += [f"{suite} has no gate" for suite in sorted(declared - gated)]
    return findings


def _sources() -> tuple[dict[str, str], dict[str, str]]:
    specs = {path.name: read_text(str(path)) for path in SPECS.glob("test-*.js")}
    envs = {
        str(path.relative_to(PROJECT_ROOT)): read_text(str(path))
        for path in (PROJECT_ROOT / "roles").glob(PARTNER_ENVS)
    }
    return specs, envs


class TestSuiteParts(unittest.TestCase):
    def test_every_gate_names_a_declared_suite_and_every_suite_has_a_gate(
        self,
    ) -> None:
        self.assertEqual(part_findings(*_sources(), _declared()), [])

    def test_negative_control_an_undeclared_or_unnamed_part_is_reported(
        self,
    ) -> None:
        specs = {
            "test-workspace-runners.js": 'const LATE = "9";\nrequireWorkspaces(LATE);\n',
            "test-provision.js": "workspaces.requireWorkspaces(shared);\n",
            "test-workspace-export.js": (
                'const PART = "expiry";\nrequireSuite(cut ? PART : "");\n'
            ),
        }
        envs = {
            "partner.env.j2": (
                "X={{ ('partners-late' in SEMAPHORE_PARTNER_WORKSPACE_SUITES) }}"
            )
        }
        declared = {
            "provision",
            "workspace-export",
            "workspace-export-expiry",
            "partners-early",
        }
        self.assertEqual(
            part_findings(specs, envs, declared),
            [
                "test-provision.js: shared names no part",
                "test-workspace-runners.js: workspace-runners-9 is not declared",
                "partner.env.j2: partners-late is not declared",
                "partners-early has no gate",
                "provision has no gate",
            ],
        )

    def test_negative_control_an_empty_scan_is_reported(self) -> None:
        declared = _declared()
        self.assertEqual(
            part_findings({}, {}, declared),
            [
                "no suite gate found",
                *(f"{suite} has no gate" for suite in sorted(declared)),
            ],
        )


if __name__ == "__main__":
    unittest.main()
