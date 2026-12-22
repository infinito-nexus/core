"""Turn the model sources LiteLLM serves into one ordered route list.

The proxy config used to grow a loop per source, so the rule for "how is this
alias called" lived in four places that drifted apart: the LM Studio branch
published no context window although its README promised one, and a mock needed
a fifth branch. Here the sources meet once, the template renders one loop, and
every shape is a unit test instead of a rendered fixture.

Order is the contract: the first route of the list is what ``LITELLM_CHAT_MODEL``
names, so a locally served model outranks a declared one, and the earlier
backend outranks the later.
"""

from plugins.filter.litellm.key_pool import litellm_key_env


def _local_route(
    alias, model, api_base, *, max_tokens, timeout, context, traits, api_key=None
):
    params = {
        "model": model,
        "api_base": api_base,
        "rpm": 1000,
        "max_tokens": max_tokens,
        "timeout": timeout,
    }
    if api_key:
        params["api_key"] = api_key
    if context:
        params["num_ctx"] = context
    return {"alias": alias, "params": params, "context": context, "traits": traits}


def _key_limits(key):
    limits = {}
    if "order" in key:
        limits["order"] = key["order"]
    if key.get("max_budget") is not None:
        limits["max_budget"] = key["max_budget"]
        limits["budget_duration"] = key["budget_duration"]
    return limits


def _remote_params(model, timeout):
    params = {"model": model["model"], "timeout": timeout}
    if "max_output_tokens" in model:
        bound = model["max_output_tokens"]
        if isinstance(bound, bool) or not isinstance(bound, int) or bound <= 0:
            raise ValueError(
                "Declared model max_output_tokens must be a positive integer"
            )
        params["max_tokens"] = int(bound)
    if "api_base" in model:
        if not isinstance(model["api_base"], str) or not model["api_base"]:
            raise ValueError("Declared model api_base must be a nonempty string")
        if type((model.get("traits") or {}).get("local")) is not bool:
            raise ValueError(
                "Declared models with api_base require explicit traits.local"
            )
        params["api_base"] = model["api_base"]
    return params


def _declared_variants(model, key_plan, mock_provider, max_tokens, timeout):
    if model.get("provider") == mock_provider:
        return [
            (
                {
                    "model": f"openai/{model['alias']}",
                    "api_key": mock_provider,
                    "mock_response": model["response"],
                    "max_tokens": max_tokens,
                },
                None,
            )
        ]
    params = _remote_params(model, timeout)
    variants = []
    for key in key_plan[model["provider"]]:
        key_env = litellm_key_env(model["provider"], key["index"])
        variants.append(
            (
                {
                    "model": params["model"],
                    "api_key": f"os.environ/{key_env}",
                    **params,
                    **_key_limits(key),
                },
                key_env,
            )
        )
    return variants


def _ollama_routes(models, url, max_tokens, timeout):
    routes = []
    for model in models:
        alias = model["alias"]
        route = _local_route(
            alias,
            f"ollama/{alias}",
            url,
            max_tokens=max_tokens,
            timeout=timeout,
            context=model.get("context"),
            traits=model.get("traits"),
        )
        if "think" in model:
            route["params"]["think"] = model["think"]
        routes.append(route)
    return routes


def _lmstudio_routes(models, served, url, max_tokens, timeout):
    routes = []
    taken = set(served)
    for model in models:
        alias = model["alias"]
        if alias in taken:
            continue
        taken.add(alias)
        routes.append(
            _local_route(
                alias,
                f"openai/{model['name']}",
                f"{url}/v1",
                max_tokens=max_tokens,
                timeout=timeout,
                context=model.get("context"),
                traits=model.get("traits"),
                api_key="lm-studio",
            )
        )
    return routes


def _router_route(alias):
    return {
        "alias": alias,
        "params": {
            "model": f"openai/{alias}",
            "api_key": alias,
            "mock_response": "litellm.InternalServerError",
        },
        "context": None,
        "traits": None,
    }


def litellm_model_routes(
    ollama_models,
    lmstudio_models,
    declared_models,
    *,
    ollama_url,
    lmstudio_url,
    max_tokens,
    timeout,
    mock_provider,
    key_plan,
    router_alias=None,
):
    """Every model LiteLLM publishes, as ``{alias, params, context, traits}``.

    Args:
        ollama_models: preload entries svc-ai-ollama serves; empty when it is
            not a backend of this deployment. An entry's ``think`` becomes the
            route's ``think``, which LiteLLM sends as the top-level ``think``
            of Ollama's request and which outranks a client's
            ``reasoning_effort``.
        lmstudio_models: preload entries svc-ai-lmstudio serves, same rule. An
            alias Ollama already serves is dropped here rather than published
            twice.
        declared_models: the remote models of ``meta/models.yml`` already narrowed to
            the providers this host holds a key for. An entry whose provider is
            ``mock`` answers from its own ``response`` and calls nothing. An
            optional ``max_output_tokens`` becomes the remote route's
            ``max_tokens``; without it the route carries no bound and the
            client's own limit applies.
        ollama_url: base URL of the Ollama API.
        lmstudio_url: base URL of the LM Studio API, without the ``/v1`` suffix.
        max_tokens: output bound of the local Ollama, LM Studio and mock
            routes.
        timeout: upstream timeout every calling route carries.
        mock_provider: the provider name that marks a mock, passed in rather
            than hardcoded so this and the Ansible side cannot drift apart.
        key_plan: provider -> keys as ``litellm_key_plan`` returns them. A
            declared model is published once per listed key under the same
            alias, each copy reading its own key variable and carrying the
            key's ``order`` and quota (``max_budget``, ``budget_duration``), so
            LiteLLM's router uses the keys in that order and fails over when
            one is rate limited, rejected or out of quota; an expired key is
            absent. Each such route names its variable as ``key_env``, which
            the key watcher's deployment filter matches its state against.
        router_alias: when given and at least one route exists, one further
            route under that alias. The pre-call hook rewrites it to whichever
            route can serve the request, so this entry exists to make the alias
            listable and MUST never answer: it raises, because a router that
            silently served the default would hide its own failure behind a
            plausible reply.

    Returns:
        The routes in publication order: Ollama, then LM Studio, then declared,
        then the router alias. ``key_env`` is set on keyed declared routes
        only.
    """
    routes = _ollama_routes(ollama_models or [], ollama_url, max_tokens, timeout)
    served = {route["alias"] for route in routes}
    routes.extend(
        _lmstudio_routes(
            lmstudio_models or [], served, lmstudio_url, max_tokens, timeout
        )
    )
    for model in declared_models or []:
        routes.extend(
            {
                "alias": model["alias"],
                "params": variant,
                "context": model.get("context"),
                "traits": model.get("traits"),
                "key_env": key_env,
            }
            for variant, key_env in _declared_variants(
                model, key_plan, mock_provider, max_tokens, timeout
            )
        )
    if router_alias and routes:
        routes.append(_router_route(router_alias))
    return routes


class FilterModule:
    """Expose the LiteLLM route builder to the proxy config template."""

    def filters(self):
        return {"litellm_model_routes": litellm_model_routes}
