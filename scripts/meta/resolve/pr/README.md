# Pull Request Resolvers 🔀

This directory contains Pull Request-specific resolver scripts used by the PR workflow.

Examples in this folder:

- `scope.sh` resolves whether a Pull Request is agents-only, documentation-only, or full scope
- `branch_prefix.sh` validates that the PR branch name matches a pattern of [branch_name.py](../../../../utils/github/branch_name.py) and that its prefix belongs to the detected scope; see [branch.md](../../../../docs/contributing/artefact/git/branch.md) for the naming rule and the CI impact of each prefix
- `part.sh` resolves which part of the pipeline runs: the fast tests of a draft, the deploys of a commit whose fast tests are green, or everything
- `merge_ref.sh` resolves the merge ref used for forked PR workflows

These scripts keep PR scope detection, branch-prefix validation, and fork merge-ref resolution together in one place. The `🧩 Subset` label's PR-body parser lives in the `cli.meta.ci.subset_roles` module; the dispatcher [pr_affected_roles.sh](../../../github/resolve/pr_affected_roles.sh) selects between it and the diff resolver. See the "Subset label" section in [pipeline.md](../../../../docs/contributing/artefact/git/pipeline.md).
