# `run_after` Dependency Tests ⏭️

Integration tests that enforce invariants of `run_after` in each role's `meta/services.yml`: every entry MUST name a role whose service the role declares as enabled and shared, and the resulting ordering graph MUST be acyclic, so no role lists itself.

Tests in this directory MUST only cover `run_after` semantics. Checks that target the `dependencies:` key MUST live in the sibling [`../../dependencies/`](../../dependencies/) cluster; broader `meta/services.yml` shape checks MUST live one level up in [`../`](../).

For framework, directory layout, and `make test-integration` usage see [integration.md](../../../../../../docs/contributing/actions/testing/integration.md).
