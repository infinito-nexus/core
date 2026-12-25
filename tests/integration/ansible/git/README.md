# Git Clone Tests 🌿

Integration tests that run the git clone tasks of several roles through real Ansible against a local repository and a stand-in `git` executable, so no remote host is involved.

Tests in this directory MUST only cover clone and fetch tasks that more than one role shares as a pattern. A test for the clone of a single role MUST live in that role under `tests/integration/python/`.

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../docs/contributing/actions/testing/integration.md).
