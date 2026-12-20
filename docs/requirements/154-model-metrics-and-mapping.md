# 154 - Model Metrics and Automatic Model Mapping

## User Story

As an operator, I want every model entry of [151](151-role-model-manifest.md) to carry price and capability metrics, and a deterministic mapper that picks per task (main, fallback, auxiliary tasks, mixture of agents) the cheapest model that is good enough, so that the cheapest model in relation to price and performance is the default everywhere, a model change cannot slip through with stale metrics, and future model updates keep using the best model for each task without manual remapping.

## Decisions

- Operator decisions 2026-12-17: 2e3ab80a (metrics on the model entry, automatic mapping, a hash that proves the metrics were revised after a model change, helper tools in core), b0465033 (defaults in core with an updater, only where deterministic; an inventory overrides each default), 5a279658 (the switches live in the core role, the values in the inventory), 9589630a (all Codex subscription models and all current Claude models are offered), 634fe270 (a public leaderboard as orientation, the scores curated through a skill), 121e9bd0 (the cheapest model over a minimum score), d864c7d2 (a subscription model costs 0 per token; an exhausted quota falls back along the chain).
- Every model entry of `meta/models.yml` gains a `metrics` block:
  - `price`: `input` and `output` in USD per million tokens, or `subscription: <plan>` for models paid by a flat plan (Codex through a ChatGPT plan, Claude through subscription keys);
  - `scores`: an integer 0 to 100 per task (`chat`, `code`, `reasoning`, `vision`, `summary`, `title`, `extract`);
  - `reference`: the leaderboard values the updater recorded, for orientation only;
  - `identity_sha256`: the sha256 of the canonical JSON of the entry's identity (`provider`, `model`, `version`, `family`).
- Prices come from the LiteLLM registry the updater of 151 already reads (`input_cost_per_token`, `output_cost_per_token`).
- Scores are curated, with a public leaderboard as orientation: the updater records the leaderboard's value per task under `metrics.reference` (source, date, value) wherever the leaderboard lists the model, and never writes `scores`. A repository skill `i8-model-metrics` walks an agent or a human through the curation: read `reference`, the provider's model card and the previous scores, set `scores`, run `metrics hash`, and name the sources in the commit. A model the leaderboard does not list (for example a Codex subscription model) is curated from the provider's model card alone.
- Mapping rule: per task a threshold `min_score` lives once in the mapper's config; among the models whose score reaches it, the lowest price wins; a tie goes to the higher score, then to the lower `rank`.
- A subscription model counts as price 0 while its plan has quota. Quota exhaustion is handled at run time by the fallback chain, not by the mapper: the mapper emits the ordered list, subscription models first.
- The mapper is a filter `ai_models_for_task` next to `ai_models_for_host` of 151, applied after the host filter. Its output feeds:
  - the Hermes main model and `fallback_providers`;
  - `services.hermes.auxiliary.<task>` (vision, compression, approval, review, mcp, title_generation, memory_query_rewrite, tts_audio_tags, voice_chat, triage_specifier, kanban_decomposer);
  - `services.hermes.moa` (reference models and aggregator of the default preset).
- An inventory value for any of these keys wins over the mapped default; `null` disables the auxiliary task.
- Helper tools under `cli/contributing/models/`: `metrics hash <role>` rewrites `identity_sha256` after a human revised the scores; `metrics map --host <facts.json>` prints the mapping table per task with the reason of each pick.
- The updater of 151 refreshes `price` from the registry. When it moves `model` or `version`, it leaves `identity_sha256` stale on purpose, so the pull request stays red until a human revises the scores and runs `metrics hash`.

## Out of Scope

- Deploy-time benchmarks of model quality or speed.
- Live quota tracking of subscription plans.
- Model ids inlined in inventories (operator data, out of scope in 151 as well).

## Approach

```mermaid
flowchart LR
    M[meta/models.yml metrics] --> H{identity_sha256 matches?}
    H -->|no| L[lint fails: revise scores, run metrics hash]
    H -->|yes| F[ai_models_for_host]
    F --> T[ai_models_for_task: cheapest over min_score]
    T --> D[Hermes main, fallback, auxiliary, moa defaults]
    I[inventory override] --> D
    R[LiteLLM registry prices] --> U[updater 151] --> M
    B[public leaderboard] --> U
    S[skill i8-model-metrics: curate scores, run metrics hash] --> M
```

## Acceptance Criteria

### Metrics

- [ ] The schema lint of 151 accepts `metrics` with `price`, `scores`, `reference` and `identity_sha256` and rejects unknown tasks, scores outside 0 to 100, and a price that is neither per token nor `subscription`.
- [ ] Every remote model in core carries `metrics`, including the Codex subscription models and the current Claude models.
- [ ] A lint fails, naming the model, when `identity_sha256` does not match the entry's identity.
- [ ] `metrics hash <role>` rewrites only `identity_sha256`; a second run is a no-op.

### Mapping

- [ ] `ai_models_for_task` returns, per task, the cheapest model over `min_score`, subscription models first, ties by score then rank.
- [ ] The Hermes role renders main model, `fallback_providers`, every `auxiliary.<task>` and the default `moa` preset from the mapping when the inventory sets nothing.
- [ ] An inventory value replaces the mapped default for exactly its key; `null` drops the auxiliary task.
- [ ] `metrics map` prints the table of task, picked model, price, score and reason.

### Updater

- [ ] The updater refreshes `price` from the registry and leaves `identity_sha256` untouched when it moves a model.
- [ ] The updater records the leaderboard value per task under `metrics.reference` and never changes `scores`.
- [ ] The skill `i8-model-metrics` exists and leads from `reference` to curated `scores` and a matching `identity_sha256`.

### Documentation

- [ ] `docs/contributing/design/role/models.md` documents the metrics block, the mapping rule, the hash workflow and the override path.

## Tests

- [ ] Unit tests of the mapper over fixture catalogs: a cheap model under the threshold loses to a dearer one over it (negative control), a subscription model wins while it reaches the threshold, ties resolve by score then rank.
- [ ] Hash lint tests: a fixture with a changed `model` and an unchanged hash fails; the same fixture after `metrics hash` passes.
- [ ] Rendering tests of the Hermes configuration with no inventory values, with one override, and with an auxiliary task set to `null`.
- [ ] Updater tests on recorded registry and leaderboard fixtures: price and `reference` move, `scores` and the hash stay; network access raises.
