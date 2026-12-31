# Certificate & TLS Unit Tests 🔐

Unit tests for the certificate and TLS helper modules in `utils/`: `cert_utils.py` (wildcard/exact match logic, newest-certificate selection), `tls/common.py` (flavor handling, SAN overrides, domain normalisation) and `tls/aligned.py` (the address a page uses for its provider).

Tests in this directory MUST only cover the pure-function behaviour of `utils.cert_utils`, `utils.tls.common` and `utils.tls.aligned`. Lookup-plugin integration that depends on these modules MUST live under `tests/unit/python/plugins/lookup/`.

For framework and `make test-unit` usage see [unit.md](../../../../../docs/contributing/actions/testing/unit.md).
