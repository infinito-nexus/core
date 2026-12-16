from __future__ import annotations

from agents.routines.contract import Step, mermaid
from agents.routines.contract import build as _build

STEPS = [
    Step(
        "schema",
        "Print the manifest fields with `python -m cli.contributing.role.repository schema`",
        nxt="manifest",
    ),
    Step(
        "manifest",
        "Ask the owner for every required manifest field; the licence is an SPDX id the owner names, never a default",
        "ask",
        nxt="render",
    ),
    Step(
        "render",
        "Render the repository with `python -m cli.contributing.role.repository render --target <dir>`, the manifest on stdin",
        nxt="audit",
    ),
    Step(
        "audit",
        "Audit the rendered root with `python -m cli.contributing.role.audit <dir>`; exit 0 is clean",
        "decision",
        branches=(("clean", "report"), ("findings", "manifest")),
    ),
    Step(
        "report",
        "Report the repository root and the printed `gh repo edit --add-topic` step the owner runs",
        "terminal",
    ),
]
MERMAID = mermaid(STEPS)


def build():
    return _build("role_create", STEPS)
