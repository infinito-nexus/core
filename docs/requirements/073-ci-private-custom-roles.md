# 073 - Private Custom Roles in the Public CI

## User Story

As an operator, I want a manual CI run of the public `infinito-nexus/core` repository to deploy custom roles (`web-app-cst-*`, see [046](046-custom-roles.md)) whose code lives in private repositories, so that they are tested like every in-tree role while the public repository, its dispatch inputs and its run logs never reveal where that code lives.

## Acceptance Criteria

### Selection

- [ ] [entry-manual-steer.yml](../../.github/workflows/entry-manual-steer.yml) offers a boolean `custom_roles` input, off by default; off pulls no custom role.
- [ ] On, the run pulls the roles the environment secret `CUSTOM_ROLES_DECLARATION` of the `custom-roles` environment declares; the dispatch inputs never carry a URL, a repository or a secret name.
- [ ] The secret holds only an `applications` block in the declaration format of [declaration.py](../../cli/administration/roles/declaration.py): `custom: true` and a `source` of `url`, `version` and `path` per `web-app-cst-*` group.
- [ ] Every `source.url` is an `https://github.com/<owner>/<repo>` URL under one owner and every `source.version` is a tag or a full commit SHA; anything else stops the run naming the role, not the value.
- [ ] The operator names the pulled roles in `whitelist` or `priority` like in-tree roles; validation, discovery and every deploy row pull them before reading `roles/`, so the existing checks accept those names.

### Access

- [ ] A dedicated GitHub App with the single permission Contents: read and no webhook is installed on the private role repositories only, never on every repository of its account. The `updater` App (`BOT_APP_*`) is never used for this.
- [ ] Its credentials `CUSTOM_ROLES_APP_CLIENT_ID` and `CUSTOM_ROLES_APP_PRIVATE_KEY` and the declaration `CUSTOM_ROLES_DECLARATION` are secrets of the `custom-roles` environment only, never repository or organization secrets.
- [ ] Only the jobs that pull (validation, discovery, every deploy row) declare `environment: custom-roles`, and only when `custom_roles` is on; every other run, including every pull request run, enters no environment and waits for no approval.
- [ ] The callers pass the three secret names to the reusable workflows explicitly; their values resolve only inside a job that entered the environment.
- [ ] The environment admits only branches of its deployment branch policy and waits for a required reviewer, so neither a fork pull request nor a `pull_request_target` run can obtain the App key.
- [ ] Each job that pulls mints one installation token with `actions/create-github-app-token`, `permission-contents: read`, and only the declared repositories of that owner.
- [ ] The token reaches git through a credential helper scoped to `https://github.com` for the pull process only; it never appears in a declaration, a URL, a command line or the log.

### Privacy of the run log

- [ ] Before the token step logs its owner and repositories, the run masks every `url`, `version`, `path` and repository (unless it equals a declared role name) and every owner (unless it is the run's own owner) of the declaration.
- [ ] The runner drops a job output that holds a masked value, so the discover job hands the deploy matrix on with every string character `\u`-escaped. Prepare refuses, naming only the group and field or the secret's line number, any masked value that could still occur inside such output. A refused value is made only of lowercase hex digits, `u`, `\` and JSON punctuation and is at most about five characters long, for example `42`, `cafe`, `2024`, `a` or a line `}`. A value whose base64 or JSON-escaped form, which the runner masks too, is such a string is also refused. Longer values, mixed-case values and values with any other character pass. The declaration therefore belongs in YAML block style.
- [ ] The pull prints one line per role naming the role only; a refused pull names the role and withholds every URL, version and commit SHA.
- [ ] The declaration is written mode 0600 into a 0700 directory under the runner's temporary directory and deleted once the pull ends; it never enters the checkout or an uploaded artifact.
- [ ] With `custom_roles` on, no job that pulled uploads an artifact or writes the Playwright summary, and the run opens no failure issue: the rescue diagnostics, the inventory and the Playwright traces carry the private roles' configuration and content, which `::add-mask::` never reaches.
- [ ] The live job log of a `custom_roles` run stays public with the private roles' task names and output (operator decision 2026-12-06); the run hides their URLs, repository names, owners and secrets only.

### Operator setup

- [ ] `make ci-custom-roles-setup` walks the operator step by step: it checks the `gh` login, asks role, repository, ref and path per entry and checks the declaration with the same code the run uses.
- [ ] It finds the App or prints the registration page of the repositories' owner preset to a private App with Contents: read only and no webhook, and refuses an App that grants more.
- [ ] It lists every declared repository the App is not installed on and every installation that reaches all repositories of its account, together with the install URL.
- [ ] It creates or updates the `custom-roles` environment through `gh api` with a required reviewer and a deployment branch policy of selected branches, adding only missing branch patterns.
- [ ] It stores the three environment secrets through `gh secret set --env custom-roles` on stdin; the client ID is read without echo, the private key from the downloaded file, and an empty answer keeps a stored credential. No secret reaches a command line or the terminal, and a rerun changes only what differs.

### Tests

- [ ] Unit tests feed a declaration to the prepare, pull and setup code and assert the outputs, the masks, the environment protection and the stored secrets.
- [ ] Negative controls prove that no declaration URL, version or commit SHA reaches stdout or stderr of a successful or refused pull, and that no App credential reaches a command line or the setup's output.
