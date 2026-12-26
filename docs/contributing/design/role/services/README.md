# Services 🧱

This directory contains contributor guidance for Infinito.Nexus shared services.
Its scope is the model that defines how shared services are declared, discovered,
loaded, injected, and consumed, plus the per-service contracts that role authors
and consumers MUST follow.

## Pages 📚

| Page | Purpose |
|---|---|
| [layout.md](layout.md) | Per-role `meta/<topic>.yml` shape, file-root convention, services-inlining rule, `meta/secrets.yml` (incl. the `default:` field), per-role `networks:` and per-entity `ports` shape, `run_after`/`lifecycle` placement. |
| [base.md](base.md)     | Service registration, discovery, load order, injection model, lookup plugins. |
| [email.md](email.md)   | `email` lookup plugin contract. |
| [mcp.md](mcp.md)       | `mcp` service block: fields, allowed values, endpoint metadata, client discovery. |
| [lifecycle.md](lifecycle.md) | Role lifecycle stages and what each one promises. |
| [legal.md](legal.md) | `meta/legal.yml`: fields, vocabularies and validation of the personal-data facts the legal pages are generated from. |
| [settings.md](settings.md) | Operator-tunable application values (upload sizes, registration, log level, telemetry, workers, timeouts, database pool) and how templates read them. |
