# Application Settings Tests ⚙️

Integration tests that enforce the operator-tunable keys of each role's `meta/services.yml` described in [settings.md](../../../../../../docs/contributing/design/role/services/settings.md): every `upload.*` value MUST parse as a size, an application-specific `upload.<name>_max_size` MUST NOT exceed `upload.max_size`, and no role MAY declare the retired `client_max_body_size` in `meta/server.yml`.

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../../../docs/contributing/actions/testing/integration.md).
