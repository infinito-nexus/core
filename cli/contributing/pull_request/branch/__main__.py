#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, NamedTuple

from cli.contributing.update.branch.github import upsert_comment
from cli.contributing.update.merge import github as merge_github
from cli.contributing.update.supersede.pulls import close
from utils.github.branch_name import (
    AUTOFIX,
    FORMS,
    SCOPE_PREFIXES,
    broken_rule,
    matched_prefix,
    suggested_name,
)
from utils.github.markdown import code_span

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh

MARKER = "<!-- infinito-nexus:branch-name -->"
RULE_PAGE = "docs/contributing/artefact/git/branch.md"
CLOSED = (
    "🚫 Closed automatically: the name of the branch breaks the naming rule of "
    "this repository, so the tests do not start for this pull request."
)
KEPT_OPEN = (
    "⚠️ The name of the branch breaks the naming rule of this repository, so "
    "the tests do not start for this pull request. It stays open, but only a "
    "new pull request from a branch with an allowed name gets tested."
)
BODY = """{headline}

- Branch: {branch}
- Broken rule: {reason}
- Suggested name: `{name}`

Your commits stay on your branch. GitHub cannot rename the branch of a fork \
from here, so please do it yourself. Check the branch out and run:

```sh
{rename} {name}
{delete}git push -u origin {name}
```

Then [open a new pull request](https://github.com/{repo}/compare/{owner}:{name}?expand=1) \
and write `Replaces #{number}` into its text.

| Case | Allowed form | Example |
|---|---|---|
{forms}

The prefix must also fit the files you change, see \
[branch.md](https://github.com/{repo}/blob/HEAD/{page})."""


class Head(NamedTuple):
    ref: str
    repo: str
    default_branch: str
    author_type: str


def stays_open(head: Head, repo: str) -> bool:
    """
    Args:
        head: the head branch of a pull request and who opened it.
        repo: ``owner/name`` the pull request targets.

    Returns:
        ``True`` for a branch of *repo* itself that a bot opened or an alert
        autofix made.
    """
    return head.repo == repo and (
        head.author_type == "Bot" or head.ref.startswith(f"{AUTOFIX}-")
    )


def explanation(head: Head, repo: str, number: int, reason: str) -> str:
    """
    Args:
        head: the head branch of a pull request and who opened it.
        repo: ``owner/name`` the pull request targets.
        number: the pull request.
        reason: the sentence that names the broken rule.

    Returns:
        the comment that says what is wrong and how to go on. It deletes the
        old branch first when the new name lies below it, because Git cannot
        hold ``fix/x`` and ``fix/x/pr-7`` in one repository.
    """
    on_default = head.ref == head.default_branch
    name = suggested_name("" if on_default else head.ref, number)
    below = name.startswith(f"{head.ref}/")
    return BODY.format(
        headline=KEPT_OPEN if stays_open(head, repo) else CLOSED,
        branch=code_span(head.ref),
        reason=reason,
        name=name,
        rename="git switch -c" if on_default else "git branch -m",
        delete=f"git push origin --delete {head.ref}\n" if below else "",
        repo=repo,
        owner=head.repo.partition("/")[0],
        number=number,
        forms="\n".join(
            f"| {form.case} | `{form.form}` | `{form.example}` |" for form in FORMS
        ),
        page=RULE_PAGE,
    )


def enforce(gh: Gh, repo: str, number: int, head: Head) -> None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name`` the pull request targets.
        number: the pull request.
        head: its head branch and who opened it.
    """
    reason = broken_rule(head.ref)
    if reason is None:
        print(f"#{number}: the branch name is allowed.")
        return
    upsert_comment(gh, repo, number, MARKER, explanation(head, repo, number, reason))
    if stays_open(head, repo):
        print(f"#{number} stays open: {reason}")
        return
    close(gh, repo, number)
    print(f"#{number} closed: {reason}")


def check_scope(ref: str, scope: str) -> int:
    """
    Args:
        ref: the head branch of a pull request.
        scope: the scope its changed files have.

    Returns:
        ``0`` when the name breaks no rule and its prefix belongs to *scope*,
        ``1`` otherwise.
    """
    expected = SCOPE_PREFIXES[scope]
    prefix = matched_prefix(ref)
    if prefix in expected:
        print(f"Validated branch prefix {prefix!r} for scope {scope!r}.")
        return 0
    reason = broken_rule(ref) or f"Expected one of: {', '.join(expected)}."
    print(
        f"ERROR: Branch {ref!r} does not match scope {scope!r}. {reason}",
        file=sys.stderr,
    )
    return 1


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Judge the head branch name of a pull request."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scope_cmd = commands.add_parser("scope", help="Compare it with the PR scope")
    scope_cmd.add_argument("--ref", required=True, help="Head branch name")
    scope_cmd.add_argument("--scope", required=True, choices=sorted(SCOPE_PREFIXES))

    enforce_cmd = commands.add_parser(
        "enforce", help="Explain a wrong name on the pull request and close it"
    )
    enforce_cmd.add_argument("--repo", required=True, help="owner/name")
    enforce_cmd.add_argument("--pr", required=True, type=int, help="Pull request")
    enforce_cmd.add_argument("--ref", required=True, help="Head branch name")
    enforce_cmd.add_argument("--head-repo", required=True, help="owner/name")
    enforce_cmd.add_argument(
        "--head-default-branch", required=True, help="Default branch of --head-repo"
    )
    enforce_cmd.add_argument(
        "--author-type", required=True, help="Account type of the author"
    )

    args = parser.parse_args(argv)
    if args.command == "scope":
        return check_scope(args.ref, args.scope)
    head = Head(args.ref, args.head_repo, args.head_default_branch, args.author_type)
    enforce(merge_github.run_gh, args.repo, args.pr, head)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
