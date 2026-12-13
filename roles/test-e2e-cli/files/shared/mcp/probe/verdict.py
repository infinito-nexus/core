from __future__ import annotations

import sys


def reject(message):
    sys.stderr.write(f"REJECTED {message}\n")
    sys.exit(1)


def reject_error(label, error):
    if error:
        reject(f"{label} returned {str(error)[:200]}")


def unreachable(message):
    """Fail without the REJECTED marker, so the caller keeps retrying.

    A sidecar that has not finished starting is indistinguishable here from one
    that will never answer. Marking the run REJECTED would settle the caller's
    retry condition on the first attempt and turn a slow start into a failure.
    """
    sys.stderr.write(f"UNREACHABLE {message}\n")
    sys.exit(1)
