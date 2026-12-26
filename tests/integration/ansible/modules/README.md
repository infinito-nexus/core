# Module Tests 🧩

Integration tests that hand a module below [`library/`](../../../../library/) to real Ansible.

A module travels to the host without the rest of the repository. Only a test with real Ansible shows that the shared code below `ansible.module_utils` travels with it.

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../docs/contributing/actions/testing/integration.md).
