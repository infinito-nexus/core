# Act Deploy Scripts

This directory holds the executable act deploy flows under `scripts/tests/deploy/act/`.

For local deploy flows, use [../local/README.md](../local/README.md).
For the canonical Make target index that invokes these helpers, see [make.md](../../../../docs/contributing/tools/make.md).

## Entry Points

| Command | What it does | Notes |
|---|---|---|
| `workflow.sh` | Runs any workflow file through `act`. | Supports custom job, matrix, container, network, and image settings. Runs the matrix rows of a job one after the other, because they share one Docker daemon. Binds `INFINITO_VULNERABILITY_DB_HOST_PATH` into the job container at the same path. A bound checkout (`ACT_BIND=true`, or pulled `roles/web-app-cst-*`) passes `INFINITO_DOTENV_HOST_OWNED=true`, so the job's `make dotenv` keeps the host `.env`. Invoked via `make act-workflow ACT_WORKFLOW=<file>`. |
