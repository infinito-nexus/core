#!/usr/bin/env bash
# Param:
#   SLUG       <owner>/<repo> of the role repository
#   RUN_ID     id of the verify run the registry entry records
#   GH_TOKEN   token gh reads the run and its artefact with
# Writes run.json and verify-run/job-list.json into the working directory.
set -euo pipefail

gh api "repos/${SLUG}/actions/runs/${RUN_ID}" >run.json
gh run download "${RUN_ID}" --repo "${SLUG}" --name job-list --dir verify-run
