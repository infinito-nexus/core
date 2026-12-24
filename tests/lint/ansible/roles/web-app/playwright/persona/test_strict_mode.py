"""Lint: persona helpers MUST fail loudly on un-executable journeys
AND deny-check helpers MUST validate response body
content on a 200.

Two independent checks, both backed by source-shape regex against the
persona-helper tree under
``roles/test-e2e-playwright/files/personas/``.

Rule 11 (strict skip): every ``test.skip(...)`` call inside the
persona-flow runners (``biber.js`` / ``admin.js`` / ``guest.js``) MUST
sit in a branch guarded by one of these allowed conditions:

* an explicit env opt-out: ``PERSONA_BIBER_BLOCKED`` /
  ``PERSONA_ADMINISTRATOR_BLOCKED`` / ``PERSONA_GUEST_BLOCKED``
  (matched against ``process.env.<FLAG>``),
* an auth-less persona-collapse case: a guard that AND-combines
  emptiness of ``canonicalDomain`` with ``appBaseUrl``
  (persona-collapse exception),
* a service-gate skip via ``safeSkipUnlessEnabled(...)`` /
  ``skipUnlessServiceEnabled(...)``: that helper itself owns the
  skip-on-disabled-service contract.

The check walks backwards from each ``test.skip(`` occurrence to the
nearest enclosing ``if (`` and asserts that condition contains an
allowed token.

Rule 12 (200-body content check): in every helper under
``roles/test-e2e-playwright/files/personas/utils/``, a branch taken on
``status === 200`` or ``probe.status() === 200`` MUST contain BOTH:

* a body read (``await probe.text()`` / ``await probe.body()``), AND
* a body-content assertion (a ``test()`` of the body / a
  ``.test(body)`` / ``.includes(`` against role-specific markers).

The branch ends at its closing brace, without braces at its semicolon.
"""

from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

PERSONAS_DIR = PROJECT_ROOT / "roles" / "test-e2e-playwright" / "files" / "personas"
_FLOW_FILES: tuple[str, ...] = ("biber.js", "admin.js", "guest.js")

_TEST_SKIP_RE = re.compile(r"\btest\.skip\s*\(", re.MULTILINE)
_CONDITION = r"(?:[^(){};]|\([^(){};]*\))*"
_IF_200_RE = re.compile(
    rf"\bif\s*\({_CONDITION}?\bstatus(?:\(\))?\s*={{2,3}}\s*200\b{_CONDITION}\)\s*"
)

_ALLOWED_SKIP_GUARDS: tuple[str, ...] = (
    "PERSONA_BIBER_BLOCKED",
    "PERSONA_ADMINISTRATOR_BLOCKED",
    "PERSONA_GUEST_BLOCKED",
    "!canonicalDomain",
    "!appBaseUrl",
    "safeSkipUnlessEnabled",
    "skipUnlessServiceEnabled",
)

_BODY_READ_RE = re.compile(r"\bawait\s+\w+\.(?:text|body)\s*\(\s*\)")
_BODY_ASSERT_RE = re.compile(
    r"\.test\s*\(\s*body\s*\)|\bbody\.(?:includes|match|search)\s*\("
)


def _balanced_block_end(text: str, open_brace_idx: int) -> int | None:
    depth = 0
    i = open_brace_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _enclosing_if_condition(text: str, idx: int) -> str | None:
    """Walk backwards from ``idx`` to the nearest enclosing ``if (``
    at the same brace depth and return its full condition string."""
    depth = 0
    i = idx - 1
    while i >= 0:
        ch = text[i]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                j = i - 1
                while j >= 0 and text[j] in " \t\n\r":
                    j -= 1
                if j < 0 or text[j] != ")":
                    return None
                paren_depth = 1
                k = j - 1
                while k >= 0 and paren_depth > 0:
                    if text[k] == ")":
                        paren_depth += 1
                    elif text[k] == "(":
                        paren_depth -= 1
                    k -= 1
                if paren_depth != 0:
                    return None
                cond_start = k + 2
                cond_end = j
                pre = text[: k + 1].rstrip()
                if not pre.endswith("if"):
                    return None
                return text[cond_start:cond_end]
            depth -= 1
        i -= 1
    return None


def _unproven_200_branches(text: str) -> list[tuple[int, str]]:
    """
    Args:
        text: a persona helper.

    Returns:
        ``(line, problem)`` of every branch on a status of 200 that takes the
        page for the expected one without looking at it.
    """
    found = []
    for match in _IF_200_RE.finditer(text):
        start = match.end()
        braced = text.startswith("{", start)
        end = _balanced_block_end(text, start) if braced else text.find(";", start)
        block = text[start:end]
        line = text[: match.start()].count("\n") + 1
        if not _BODY_READ_RE.search(block):
            found.append((line, "does not read the body with `await probe.text()`"))
        elif not _BODY_ASSERT_RE.search(block):
            found.append((line, "asserts no marker with `<re>.test(body)`"))
    return found


class TestPersonaStrictMode(unittest.TestCase):
    def test_persona_skips_only_via_explicit_opt_out(self):  # nocheck: test.text-presence -- policy lint over every persona flow file  # fmt: skip
        offenders: list[str] = []
        for fname in _FLOW_FILES:
            path = PERSONAS_DIR / fname
            text = read_text(str(path))
            for m in _TEST_SKIP_RE.finditer(text):
                cond = _enclosing_if_condition(text, m.start())
                if cond is None:
                    offenders.append(
                        f"{path.relative_to(PROJECT_ROOT)} line "
                        f"{text[: m.start()].count(chr(10)) + 1}: "
                        f"`test.skip(...)` is NOT inside an `if (...)` "
                        f"branch. Persona skips MUST be guarded by an "
                        f"explicit env opt-out (PERSONA_<X>_BLOCKED) or "
                        f"the auth-less persona-collapse condition."
                    )
                    continue
                if not any(tok in cond for tok in _ALLOWED_SKIP_GUARDS):
                    offenders.append(
                        f"{path.relative_to(PROJECT_ROOT)} line "
                        f"{text[: m.start()].count(chr(10)) + 1}: "
                        f"`test.skip(...)` guard `{cond.strip()}` does "
                        f"NOT reference an allowed opt-out token. "
                        f"Allowed: {', '.join(_ALLOWED_SKIP_GUARDS)}. "
                        f"Per the runtime contract, auto-detection "
                        f"skips are forbidden — only explicit env opt-outs "
                        f"or the auth-less collapse case may skip cleanly."
                    )

        if offenders:
            self.fail(
                "Persona-helper skip violations:\n"
                + "\n".join(f"  - {o}" for o in offenders)
            )

    def test_deny_helpers_validate_body_on_200(self):  # nocheck: test.text-presence -- policy lint over every persona deny helper  # fmt: skip
        helpers = sorted((PERSONAS_DIR / "utils").glob("*.js"))
        self.assertTrue(helpers)
        offenders = [
            f"  - {path.relative_to(PROJECT_ROOT)} line {line}: the branch on a "
            f"status of 200 {problem}"
            for path in helpers
            for line, problem in _unproven_200_branches(read_text(str(path)))
        ]
        self.assertFalse(
            offenders,
            "A 200 with the wrong body is a misconfigured proxy or a page that "
            "should have been denied, and MUST fail loudly:\n" + "\n".join(offenders),
        )

    def test_a_200_nobody_looked_at_is_found(self):
        unproven = (
            "if (status === 200) { return true; }\n"
            "if (ready() && probe.status() === 200) return true;\n"
            "if (status === 200) { const body = await probe.text(); return true; }\n"
        )
        proven = (
            "if (answer.status() === 200) {\n"
            "  const body = await answer.text();\n"
            "  return /Log in/.test(body);\n"
            "}\n"
            "const page = answer.status() === 200 ? await answer.text() : null;\n"
        )
        self.assertEqual(
            [1, 2, 3], [line for line, _ in _unproven_200_branches(unproven + proven)]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
