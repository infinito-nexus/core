"""Branch-name check run before the first push: the name must match a pattern of
utils/github/branch_name.py, which tests/lint/repository/naming applies
locally. A wrong name after a push is repaired by a new pull request that
references the old one, never by a rename.
"""

from __future__ import annotations

from utils.github.branch_name import matched_prefix


def prefix_ok(branch: str) -> bool:
    """Return whether ``branch`` has an allowed prefix and follows its pattern.

    Args:
        branch: the branch name.
    """
    return matched_prefix(branch) is not None
