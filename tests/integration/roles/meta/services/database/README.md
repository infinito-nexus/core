# Database Service Tests 🗄️

Integration tests that enforce invariants of the `postgres` and `mariadb` services in `roles/*/meta/services.yml`: a database-backed application also declares an object store, and the transport a `svc-db-*` role's over-Tor credential test selects agrees with its onion port mapping.

Tests in this directory MUST only cover database-service declarations. Broader `meta/services.yml` shape checks live one level up in [`../`](../).

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../../../docs/contributing/actions/testing/integration.md).
