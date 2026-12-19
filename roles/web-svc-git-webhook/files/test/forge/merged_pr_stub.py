"""
Args:
    argv[1]: the merged commit's SHA; it has one merged request into the default branch, every other commit has none.
    argv[2]: the default branch.
    argv[3]: the port to listen on.

Outputs:
    HTTP: every GET answered the way GitHub, Gitea (path prefix ``/gitea/``) or GitLab (``/gitlab/``) answers the "pull requests of this commit" query.
"""

import sys

from server import serve

MERGED, BRANCH, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])


def gitea(merged):
    return {"number": 1 if merged else 2, "merged": merged, "base": {"ref": BRANCH}}


def gitlab(merged):
    return [{"iid": 1, "state": "merged", "target_branch": BRANCH}] if merged else []


def github(merged):
    pull = {"number": 1, "merged_at": "2026-10-26T00:00:00Z", "base": {"ref": BRANCH}}
    return [pull] if merged else []


def answer(path):
    merged = MERGED in path
    if path.startswith("/gitea/"):
        return 200, gitea(merged), {}
    if path.startswith("/gitlab/"):
        return 200, gitlab(merged), {}
    return 200, github(merged), {}


serve(answer, ("0.0.0.0", PORT))  # noqa: S104 - reached only on the test's own Docker network
