from __future__ import annotations

import unittest

from utils.cache.files import read_text, repository_files
from utils.update import rolling
from utils.update.inventory import iter_pins

from . import PROJECT_ROOT


def _findings() -> list[str]:
    findings: list[str] = []
    for pin in iter_pins(PROJECT_ROOT, repository_files()):
        if not pin.moving:
            continue
        reason = rolling.declared_reason(
            read_text(str(pin.path)).splitlines(), pin.line
        )
        if reason is not None and len(reason) >= rolling.MIN_REASON_CHARS:
            continue
        state = "undeclared" if reason is None else "declared without a reason"
        findings.append(
            f"- {pin.path.relative_to(PROJECT_ROOT)}:{pin.line} {pin.kind} "
            f"{pin.value!r} is {state}"
        )
    return sorted(findings)


class TestRollingPinsDeclared(unittest.TestCase):
    def test_every_moving_pin_is_declared_rolling(self) -> None:
        findings = _findings()
        self.assertEqual(
            findings,
            [],
            "These pins name something upstream moves under them. Pin a "
            f"release, or mark the pin `# nocheck: {rolling.RULE} -- <reason>` "
            f"on its line or the line above, with a reason of at least "
            f"{rolling.MIN_REASON_CHARS} characters:\n" + "\n".join(findings),
        )


if __name__ == "__main__":
    unittest.main()
