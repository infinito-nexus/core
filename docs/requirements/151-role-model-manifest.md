# 151 - Role Model Manifest and Model Updater

## User Story

As an operator, I want every AI or ML model a role uses (remote LLMs, Hugging Face weights, GGUF files, speech and translation models, embeddings) declared in one scannable file per role, and a scheduled updater that opens a pull request when a pinned model is deprecated or a newer version of the same family exists, so that a provider retirement such as `anthropic/claude-sonnet-4-5` on 2026-11-30 no longer surfaces as a 404 in a running deploy.

## Decisions

- Operator decisions 2026-12-14 (decisions 9e6e9339, fcda5e99, 7fb2ea35, 0039387d, 5d268900).
- A new optional meta file `roles/<role>/meta/models.yml` holds model **identity**: `kind` (`remote`, `huggingface`, `argos`, `github_release`), `purpose` (`chat`, `embed`, `stt`, `tts`, `translate`, `route`, `extract`, `segment`), and per kind `provider`, `model`, `family`, `repo`, `alias`, `context`, `serve`, `traits`, `api_base`. It holds no Jinja, so the updater and the lints read it raw.
- File pins stay in `meta/networks.yml` under `cache.artefacts` (url, revision, sha256, bytes). That block is the generic transport contract of [095](095-shared-artefact-cache.md) and other repositories consume it; [cache.md](../contributing/environment/cache.md) keeps it model-agnostic. A file belongs to the model whose `repo` (or kind, for Argos and GitHub releases) matches its url; a model lists no files.
- `remote_models` of [svc-ai-litellm](../../roles/svc-ai-litellm/meta/services.yml) and `AI_LOCAL_MODEL_DECLARATIONS` of [16_ai.yml](../../group_vars/all/16_ai.yml) move into the models.yml of their roles. Model ids in other `services.yml` keys and in `vars/` move there as well.
- The role `config` lookup reads `models.yml` like every `meta/*.yml` (`lookup('config', role, 'models.<key>.alias')`); inventories override per key and drop a model with `null`.
- The updater is `cli/contributing/update/models`, run by a job in [cron-update.yml](../../.github/workflows/cron-update.yml) that opens one pull request per role through `scripts/github/update/open/role_prs.sh`, like the other updaters. A human merges.
- Sources, all public and keyless:
  - remote: the LiteLLM registry `model_prices_and_context_window.json` (`deprecation_date`, `litellm_provider`, `mode`);
  - huggingface: `huggingface.co/api/models/<repo>/revision/main` (commit, per-file sha256 and size);
  - argos: the argospm index (package version per language pair);
  - github_release: the release API of the same repository.
- A pull request opens when a pinned model is deprecated or its deprecation is less than 60 days away, or when a newer version of the **same family** exists. The updater never crosses family or provider. For Hugging Face, the family is the repository: a newer commit that changes a pinned file moves `revision`, `sha256` and `bytes` of every bound file together.
- A model the updater must not move carries `# nocheck: unwatched-model <reason>` on its key line (for example a router alias, or laya, whose revision the `laya` package verifies).
- Enforcement: a lint rejects model identifiers outside `meta/models.yml`; `kvb-code-refactor` names model pins as a check item in a separate skills pull request.
- `gpt-3.5-turbo` in [web-app-matrix](../../roles/web-app-matrix/vars/main.yml) (retired 2026-10-23) and `openai/gpt-4o-mini` (retires 2027-01-14) both move to `openai/gpt-5.4-mini` (decision 137969f70e3cf2ee). The Claude 5 family (`claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-2`) is declared next to it.
- Hardware-aware selection (decision 5c6c4994aca5df35, A1 + A5): each model declares `requires` (`arch`, `ram_mb`, `accel` from `cpu`, `cuda`, `rocm`, `vulkan`) and a `rank` per purpose. A filter `ai_models_for_host` reads the host facts (architecture, memory, GPU, the serving container's memory limit) and keeps the best-ranked models per purpose that fit. `ram_mb` defaults to the size the updater reads from the upstream metadata. An inventory override always wins. A deploy-time speed benchmark is a later requirement.
- Pin age (B1, B2, B4): `max_age_days` (default 90) lives once in the updater's config. A lint warns when the `git blame` author date of a pin line (`revision`, `sha256`, `model`) is older than that. The updater exits non-zero when upstream has had a newer same-family version for longer than `max_age_days`; a pin with nothing newer upstream stays green, and the lint says so once the updater has cached its answer.
- Integrity (C1 to C4): files keep `sha256`, `bytes` and the Hugging Face commit `revision`; models pulled from the Ollama registry pin the manifest digest (`<tag>@sha256:<digest>`); every model carries a semver `version` (major = generation, minor = point release, patch = new revision or digest of the same release); remote models pin the provider's dated snapshot id where one exists. The updater opens patch and minor bumps as ordinary pull requests and a major bump as a separate pull request marked breaking.
- The Pi 5 backup model next to `llama3.2:1b` is LFM3-1.7B from `LiquidAI/LFM3-1.7B-GGUF`, file `LFM3-1.7B-QAD-Q4_0.gguf` (decision 2fb2df5d6e9e7ed8), with thinking switched off; it is licensed under the LFM Open License v1.0 and is declared for small CPU hosts through `requires`, not as a default for every host.

## Out of Scope

- Model ids inlined in inventories and in `inventories/development/tools.yml.j2`: operator data, a later requirement.
- Paid or keyed provider APIs (`/v1/models`).
- Runtime health probes of LiteLLM models during a deploy.

## Approach

```mermaid
flowchart LR
    M[roles/*/meta/models.yml] --> L[lints: schema, binding, ids declared, not deprecated]
    N[roles/*/meta/networks.yml cache.artefacts] --> L
    M --> C[config lookup and ai_models filter] --> V[group_vars 16_ai.yml, role vars]
    M --> U[cli.contributing.update.models]
    N --> U
    R[LiteLLM registry / HF API / argos index / GitHub releases] --> U
    U --> P[role_prs.sh: one PR per role]
```

## Acceptance Criteria

### Manifest

- [ ] `utils/roles/mapping.py` declares `meta/models.yml` as an optional application role file.
- [ ] svc-ai-litellm, svc-ai-models, svc-ai-speech, svc-ai-libretranslate-engine, svc-ai-nllb-engine, svc-ai-ltengine, svc-ai-s1, web-app-openwebui and web-app-matrix declare their models in `meta/models.yml`.
- [ ] `remote_models` and `AI_LOCAL_MODEL_DECLARATIONS` are gone; `AI_REMOTE_MODELS` and `AI_LOCAL_MODELS` derive from the manifests, and LiteLLM renders the same model list as before for the default and every variant.
- [ ] A deploy fails loudly when an inventory still sets `services.litellm.remote_models`.
- [ ] Every model declares `version` (semver), `requires` and `rank`; registry models pin a manifest digest.

### Hardware-aware selection

- [ ] `ai_models_for_host` picks, per purpose, the best-ranked models whose `requires` fit the host's architecture, memory, accelerator and container memory limit.
- [ ] An arm64 host with 4 GB for Ollama gets the small CPU models (LFM3-1.7B, Llama 3.2 1B); an amd64 host with a GPU gets its larger models; an inventory list replaces the pick.

### Lints

- [ ] A schema lint rejects unknown kinds, purposes and keys, and a remote model without `family`.
- [ ] Every `cache.artefacts` entry of a role binds to exactly one model, and every file model binds to at least one artefact.
- [ ] A model identifier outside `meta/models.yml` (roles, group_vars, plugins, library, utils, cli) fails a lint unless the line carries a `nocheck` reason.
- [ ] A remote model whose recorded `deprecates` date has passed fails a lint.
- [ ] A pin line whose `git blame` date is older than `max_age_days` produces a warning naming the pin and its age.

### Updater

- [ ] Deprecated or soon-deprecated remote models get `deprecates` recorded; a same-family successor rewrites `model` (and `alias` when it equalled the model).
- [ ] A changed Hugging Face file at `main` rewrites `revision`, the url ref, `sha256` and `bytes` of every bound artefact together; a file missing at `main` is reported, not bumped.
- [ ] A newer Argos package rewrites url, revision, sha256, bytes and unpacked bytes.
- [ ] Unwatched models are skipped; cross-family and cross-provider candidates and dated snapshots are ignored.
- [ ] Each role gets its own pull request; a bump that changes the svc-ai-models store floor updates `min_storage` in the same pull request.
- [ ] The updater exits non-zero, naming the pin, when upstream has had a newer same-family version for longer than `max_age_days`.
- [ ] Patch and minor bumps open ordinary pull requests; a major bump opens a separate pull request marked breaking.
- [ ] An Ollama registry model whose tag moved to a new digest is bumped as a patch.

### Documentation

- [ ] `docs/contributing/design/role/models.md` documents the schema, the binding rule, the override path and the updater.

## Tests

- [ ] Unit tests of the schema loader, the binding rule and the `ai_models` filter.
- [ ] Updater unit tests run offline on recorded fixtures (registry, HF revision, argos index); network access raises.
- [ ] Negative controls: a cross-family candidate, a dated snapshot and a deprecation 61 days away produce no edit; the deprecation lint fails on a fixture with a past date.
- [ ] Selection tests over fixture host facts (arm64 4 GB CPU, amd64 GPU, inventory override); the age lint and the updater gate run against a fixture repository with backdated commits, with one negative control each (89 days, nothing newer upstream).
- [ ] Existing LiteLLM, svc-ai-models, s1, speech and nllb tests pass against the migrated manifests.
