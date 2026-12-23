# Settings Lint ⚙️

Configuration-file invariants: `.claude/settings.json` permission lists stay sorted, and `.quality/comments.yml` declares every catalogued `nocheck:` rule as a core directive while a dotted quality rule id stays a quality waiver.

Tests in this directory MUST only cover repository settings files (Claude Code config, IDE rule files, agent permission catalogues, `.quality/` declarations), reading other files only as the input a setting must match, such as the suppression catalogue. Code conventions MUST live elsewhere under `tests/lint/repository/`.

For framework and `make test-lint` usage see [lint.md](../../../../docs/contributing/actions/testing/lint.md).
