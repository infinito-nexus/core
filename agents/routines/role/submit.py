from __future__ import annotations

from agents.routines.contract import Step, mermaid
from agents.routines.contract import build as _build

STEPS = [
    Step(
        "audit",
        "Audit the role repository at its release tag with `python -m cli.contributing.role.audit <path>`",
        nxt="verify",
    ),
    Step(
        "verify",
        "Check the verify run's three hashes with `python -m cli.contributing.role.verify check --repository <path> --role <role> --job-list <job-list.json>`",
        nxt="ready",
    ),
    Step(
        "ready",
        "Audit and verify both exit 0",
        "decision",
        branches=(("green", "entry"), ("red", "refused")),
    ),
    Step(
        "entry",
        "Write the registry entry from the repository at its tag with `python -m cli.contributing.role.submit`",
        nxt="approve",
    ),
    Step(
        "approve",
        "Ask the owner to approve the entry before it goes into a pull request on core",
        "ask",
        nxt="handover",
    ),
    Step(
        "handover",
        "Hand the owner the registry diff for the core pull request; the submission job checks it and a maintainer merges",
        "terminal",
    ),
    Step(
        "refused",
        "Report the failing check with its fix; nothing is submitted",
        "terminal",
    ),
]
MERMAID = mermaid(STEPS)


def build():
    return _build("role_submit", STEPS)
