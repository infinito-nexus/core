from __future__ import annotations

from agents.routines.contract import Step, mermaid
from agents.routines.contract import build as _build

STEPS = [
    Step(
        "audit",
        "Run `python -m cli.contributing.role.audit <path>` on the repository root",
        nxt="clean",
    ),
    Step(
        "clean",
        "Exit 0 means no findings; exit 1 prints one line per finding with its fix",
        "decision",
        branches=(("clean", "report"), ("findings", "fix")),
    ),
    Step(
        "fix",
        "Apply the fix each finding names; a misplaced role moves into its own repository through the create call the finding prints",
        nxt="audit",
    ),
    Step(
        "report",
        "Report the audited root and every finding fixed on the way",
        "terminal",
    ),
]
MERMAID = mermaid(STEPS)


def build():
    return _build("role_audit", STEPS)
