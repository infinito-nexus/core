# Role Model Manifest 🧠

Every AI or ML model a role uses is declared once, in the role's optional `meta/models.yml`. The file holds the model's **identity**; the bytes of a file model stay pinned under `cache.artefacts` in the same role's `meta/networks.yml`, the transport contract of [cache.md](../../environment/cache.md#pinned-artefacts-). The file holds no Jinja, so the lints and the model updater read it raw. [schema.py](../../../../utils/models/schema.py) implements the schema and the binding rule.

## Schema 📐

The file is a mapping from a model key to its entry. A key matches `[a-z0-9][a-z0-9_-]*`, without dots, so `lookup('config', <role>, 'models.<key>.<field>')` can address it.

| Key | Kinds | Meaning |
|---|---|---|
| `kind` | all, required | `remote`, `huggingface`, `argos`, `github_release` or `ollama` |
| `purpose` | all, required | `chat`, `embed`, `stt`, `tts`, `translate`, `route`, `extract` or `segment` |
| `version` | all, required | semver `MAJOR.MINOR.PATCH`: major is the generation, minor the point release, patch a new revision or digest of the same release |
| `requires` | all, required | mapping of `arch` (list of `amd64`, `arm64`), `ram_mb` (positive integer) and `accel` (list of `cpu`, `cuda`, `rocm`, `vulkan`); a missing key constrains nothing, and a missing `ram_mb` is the size of the files bound to the model |
| `rank` | all, required | mapping of purpose to a positive integer, lower first; it names a rank for the model's own purpose |
| `family` | `remote` required, others optional | the line the updater never leaves; a Hugging Face model's family defaults to its repository |
| `provider`, `model` | `remote` | the provider and the LiteLLM model id; a `mock` provider declares `response` instead of `model` |
| `api_base`, `max_output_tokens`, `response` | `remote` | the endpoint, the route's output bound and the canned answer of a mock |
| `repo` | `huggingface`, `github_release`, required | `<owner>/<repo>` |
| `tag`, `digest` | `ollama`, required | the registry tag and its manifest digest `sha256:<64 hex>` |
| `alias` | all | the name consumers call the model by |
| `context` | all | the context window in tokens |
| `traits` | all | router traits LiteLLM publishes |
| `serve` | all | backend options of the serving role: `name`, `file`, `quant`, `renderer`, `parser`, `parameters`, `think` |
| `deprecates` | all | the provider's retirement date `YYYY-MM-DD` |

Any other key, kind or purpose is a schema breach. A model the updater must not move carries `# nocheck: unwatched-model <reason>` on its key line.

## Binding 🔗

A file belongs to the model whose source matches its url: a `huggingface.co` file to the `huggingface` model with the same `<owner>/<repo>`, a GitHub release asset to the `github_release` model of that repository, and an `argos-net.com` package to the role's `argos` model. A model lists no files. Every `cache.artefacts` entry of a role binds to exactly one model of that role, and every file model (`huggingface`, `argos`, `github_release`) to at least one artefact.

## Consumption and Override 🎛️

The role `config` lookup reads `meta/models.yml` like every `meta/*.yml`, under `models`. The `ai_models` filter of [ai_models.py](../../../../plugins/filter/litellm/ai_models.py) turns that mapping into consumer entries: a remote model into its LiteLLM route declaration, a Hugging Face model that serves one `serve.file` into the pinned local model entry the Ollama and LM Studio roles preload. `AI_REMOTE_MODELS` and `AI_LOCAL_MODELS` in [16_ai.yml](../../../../group_vars/all/16_ai.yml) derive from the manifests of [svc-ai-litellm](../../../../roles/svc-ai-litellm/meta/models.yml) and [svc-ai-models](../../../../roles/svc-ai-models/meta/models.yml).

An inventory overrides per key under `applications.<role>.models.<key>`: a mapping merges into the shipped entry, a new key adds a model, and `<key>: null` drops a shipped one. A variant uses the same path. The retired list `applications.svc-ai-litellm.services.litellm.remote_models` stops the deploy.

## Hardware-Aware Selection 🖥️

`AI_LOCAL_MODELS` holds the local models the host picks, not every declared one. The `ai_models_for_host` filter of [ai_models.py](../../../../plugins/filter/litellm/ai_models.py) reads the stack host's architecture and memory facts, whether Ollama gets a GPU there (`lookup('gpu', 'svc-ai-ollama', 'ollama')`, which adds `cuda`) and Ollama's `mem_limit`. The smaller of host memory and that limit is the budget. Per purpose, best `rank` first, it takes every local model whose `requires.arch` and `requires.accel` fit while the memory of all models taken so far stays within the budget; `cpu` is always available. A model that sets no `requires.ram_mb` needs the size of its bound files. svc-ai-models seeds no file of a local chat model the host did not pick.

A model meant only for small hosts narrows `requires.arch`: LFM3-1.7B declares `arm64`, so an amd64 host keeps the list it had before, while a Pi with 4 GiB for Ollama serves Llama 3.2 1B first and LFM3-1.7B next to it. The list `applications.svc-ai-models.services.models.pick` replaces the pick with the named model keys, in their order; the shipped empty list keeps the hardware pick.

`serve.think` reaches the LiteLLM route of an Ollama model as `think`, which LiteLLM sends as the top-level `think` of Ollama's request and which outranks a client's `reasoning_effort`; `false` switches a thinking model's reasoning off.

## Lints 🧪

| Lint | Rule |
|---|---|
| [test_models_schema.py](../../../../tests/lint/ansible/roles/meta/models/test_models_schema.py) | every manifest keeps the schema |
| [test_models_binding.py](../../../../tests/lint/ansible/roles/meta/models/test_models_binding.py) | artefacts and file models bind one to one, as above |
| [test_model_ids_declared.py](../../../../tests/lint/ansible/roles/meta/models/test_model_ids_declared.py) | a declared alias, model id, repository or tag written in `roles/`, `group_vars/`, `plugins/`, `library/`, `utils/` or `cli/` outside a manifest fails unless the line carries `# nocheck: model-id <reason>`; a url that embeds the identifier is not a use |
| [test_models_deprecation.py](../../../../tests/lint/ansible/roles/meta/models/test_models_deprecation.py) | a remote model whose `deprecates` date has passed fails |
| [test_model_pin_age.py](../../../../tests/lint/ansible/roles/meta/models/test_model_pin_age.py) | a pin line (`model`, `digest` in a manifest, `revision`, `sha256` in a networks file) whose `git blame` author date is older than `MAX_AGE_DAYS` (90) produces a warning naming the pin and its age |

`MAX_AGE_DAYS` lives once, in [checks.py](../../../../utils/models/checks.py); the updater reads the same key.

## Updater 🔄

The scheduled updater `cli/contributing/update/models` is not built yet. It will read the manifests and the artefacts through [schema.py](../../../../utils/models/schema.py) (`models`, `binding`, `registry_key`) and open one pull request per role when a pinned model is deprecated or a newer version of the same family exists.
