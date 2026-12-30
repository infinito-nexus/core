# Callback Plugin Tests 📣

Integration tests that exercise custom Ansible callback plugins end-to-end through real playbook runs with the project's `ansible.cfg`.

Tests in this directory MUST only cover callback plugins shipped under `plugins/callback/`. Tests that validate action, connection, filter or lookup plugins MUST live elsewhere under `tests/integration/`. The play of a test lives in [`fixtures/`](fixtures/play.yml), the plugins it needs in `tests/utils/ansible/`.

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../docs/contributing/actions/testing/integration.md).
