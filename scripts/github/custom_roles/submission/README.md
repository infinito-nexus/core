# Submission 🧩

Helpers of the workflows around official `i8-role-*` repositories:

| Script | Called by |
|---|---|
| [submission_rows.sh](submission_rows.sh) | `entry-pr-change-role-submission.yml`: the matrix of registry entries a pull request adds or changes. |
| [fetch_verify_run.sh](fetch_verify_run.sh) | `entry-pr-change-role-submission.yml`: the recorded verify run and its `job-list.json`. |
| [recompute_jobs.sh](recompute_jobs.sh) | `entry-pr-change-role-submission.yml`: the job-list hash at the role's pinned core release. |
| [install_core.sh](install_core.sh) | Every job that runs core's CLIs from a checkout. |
| [dispatch.sh](dispatch.sh) | `entry-push-tag-dispatch-roles.yml`: the core release event to every role repository. |
