# 160 - Shared Role Code in One Module

## User Story

As a contributor changing code that several roles run, I want that code to live in one shared module instead of in the `files/` folder of whichever role wrote it first, so that its owner, its tests and its consumers are visible and a change to it is not filed under an unrelated role.

## Context (2026-12-20)

- Requirement [140](140-role-local-test-layout.md) moves every role test into its role. 138 of the 3841 moved tests declare `covers:` values in other roles; 92 of those values are Python modules under another role's `files/`.
- `roles/svc-ai-s1/files/python/infinito_decider/` is imported by `roles/web-svc-translate/files/python/translate_gateway/` and staged by `roles/svc-ai-litellm` (`templates/router_hook.py.j2`, `meta/volumes.yml`).
- `roles/svc-db-openldap/files/python/ldap/` (client, mailbox) is used by `roles/sys-ctl-mtn-mailbox-watch` and `roles/sys-ctl-mtn-rbac-sync`.
- `roles/svc-bkp-volume-2-local/files/python/baudolo/` is read by other backup roles' tests.
- Roles copy their `files/` into images and hosts, so moving shared code changes what each consumer stages.
- The other foreign `covers:` values (templates, `meta/`, `vars/`, `tasks/` of other roles) are role interfaces and stay allowed dependencies (operator pick on decision 8cc937eb, 2026-12-20).

## Decisions (operator-confirmed 2026-12-20; do not re-litigate)

1. **A role owns its tests by folder.** A role-local test may cover files of other roles; those are dependencies, not a reason to keep the test under `tests/`.
2. **Shared production code moves out of a single role's `files/`.** This requirement carries the move; requirement 140 does not.

## Open Decisions

- Target: a Python package under `utils/`, or a library role that the consumers stage from.

## Approach

```mermaid
flowchart TD
    A["🔎 List every Python module under roles/*/files/ that another role imports or stages"] --> B{"🗳️ Target picked: utils/ or library role"}
    B --> C["🚚 git mv the shared modules, keep history"]
    C --> D["🔧 Consumers stage the shared module: Dockerfiles, volumes, templates"]
    D --> E["🧪 Unit tests move with the module; covers: lines follow"]
    E --> F{"🚀 Deploy of every consumer green?"}
    F -- "🔴 no: fix" --> D
    F -- "🟢 yes" --> G["📏 Lint: no role imports Python from another role's files/"]
```

## Acceptance Criteria

- [ ] A tracked list names every Python module under `roles/*/files/` that another role imports or stages, with its consumers.
- [ ] Each listed module lives in the shared location the operator picked, and `git log --follow` shows its history before the move.
- [ ] Every consumer role stages the module from the shared location; no role copies Python from another role's `files/`.
- [ ] A lint fails a role whose files import or stage Python from another role's `files/`.
- [ ] The unit tests of the moved modules sit next to the shared location, and no role-local test needs a `covers:` value naming a moved module under a role.
- [ ] A local deploy of `web-svc-translate`, `svc-ai-litellm`, `sys-ctl-mtn-mailbox-watch` and `sys-ctl-mtn-rbac-sync` is green.
