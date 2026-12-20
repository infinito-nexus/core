from utils.cache.base import _decrypt_ansible_encrypted_strings


def litellm_key_env(provider, index):
    """The environment variable holding a provider's key at *index*.

    Args:
        provider: provider name, e.g. ``anthropic``.
        index: zero-based position of the key in the provider's pool.

    Returns:
        ``<PROVIDER>_API_KEY`` for the first key, so a single-key deployment
        keeps the variable it always had, then ``<PROVIDER>_API_KEY_2`` onwards.
    """
    base = f"{provider.upper()}_API_KEY"
    return base if index == 0 else f"{base}_{index + 1}"


def litellm_key_pools(primary_keys, extra_keys):
    """Every distinct nonempty key per provider, the primary key first.

    Args:
        primary_keys: provider -> the single key of ``<provider>_api_key``.
        extra_keys: provider -> the list of ``<provider>_api_keys``; a provider
            absent from it has no list slot. Items may be vault-encrypted
            individually; they are decrypted here.

    Returns:
        provider -> list of keys, empty for a provider without any key.

    Raises:
        ValueError: an extra-key slot holds something other than a list of
            strings, which the inventory schema cannot type-check itself, or
            holds keys while the primary key is empty, which
            ``lookup('api_enabled', provider)`` would read as no key at all.
    """
    pools = {}
    for provider, vaulted_primary in primary_keys.items():
        primary = _decrypt_ansible_encrypted_strings(vaulted_primary)
        extras = _decrypt_ansible_encrypted_strings(extra_keys.get(provider, []))
        if not isinstance(extras, list) or not all(
            isinstance(key, str) for key in extras
        ):
            raise ValueError(f"{provider}_api_keys must be a list of strings")
        if any(key.strip() for key in extras) and not (primary or "").strip():
            raise ValueError(
                f"{provider}_api_keys holds keys but {provider}_api_key is empty;"
                f" set one key as {provider}_api_key and the others as the list"
            )
        pool = []
        for raw in [primary, *extras]:
            key = (raw or "").strip()
            if key and key not in pool:
                pool.append(key)
        pools[provider] = pool
    return pools


def litellm_key_counts(pools):
    """
    Args:
        pools: provider -> list of keys, as ``litellm_key_pools`` returns it.

    Returns:
        provider -> number of keys, without the key values.
    """
    return {provider: len(keys) for provider, keys in pools.items()}


def litellm_key_probes(models, key_plan):
    """One validation probe per declared model and key of its provider.

    Args:
        models: remote model declarations already narrowed to keyed providers.
        key_plan: provider -> keys as ``litellm_key_plan`` returns them; only
            the keys it lists are probed, so an expired key fails no deploy.

    Returns:
        Each declaration repeated per key, carrying ``key_env``: the variable
        the probe reads, so every key is billed exactly what a single key is.
    """
    return [
        {**model, "key_env": litellm_key_env(model["provider"], key["index"])}
        for model in models
        for key in key_plan[model["provider"]]
    ]


def litellm_key_retry_policies(models, key_counts):
    """LiteLLM ``model_group_retry_policy`` for every alias of a pooled provider.

    Args:
        models: remote model declarations the gateway serves.
        key_counts: provider -> number of keys in its pool.

    Returns:
        alias -> retries per exception type for each alias whose provider holds
        more than one key, one fewer than its keys so a request can reach every
        other key once. A 400 such as Anthropic's "credit balance is too low"
        is not retried by LiteLLM without ``BadRequestErrorRetries``; with it,
        each retry skips the deployment that already answered 400. A content
        policy refusal is a 400 that every key repeats, so it is not retried.
        Aliases of single-key providers get no entry.
    """
    pools = {}
    for model in models:
        count = key_counts.get(model["provider"], 0)
        if count > 1:
            pools[model["alias"]] = max(count, pools.get(model["alias"], 0))
    return {
        alias: {
            "BadRequestErrorRetries": count - 1,
            "AuthenticationErrorRetries": count - 1,
            "RateLimitErrorRetries": count - 1,
            "ContentPolicyViolationErrorRetries": 0,
        }
        for alias, count in pools.items()
    }


def litellm_key_watch_keys(key_counts, quotas, providers):
    """
    Args:
        key_counts: provider -> number of keys in its pool.
        quotas: provider -> quota entries aligned with the pool, as
            ``litellm_key_plan`` reads them; an entry's ``label`` names the key.
        providers: the providers the watcher has a probe for.

    Returns:
        One ``{provider, index, env, label}`` per key of those providers; a key
        without a label is named ``<provider> key <n>``. No key value appears.
    """
    keys = []
    for provider in providers:
        if provider not in key_counts:
            continue
        entries = list((quotas or {}).get(provider) or [])
        for index in range(key_counts[provider]):
            entry = entries[index] if index < len(entries) else {}
            unlabelled = f"{provider} key {index + 1}"
            label = entry.get("label") or unlabelled
            keys.append(
                {
                    "provider": provider,
                    "index": index,
                    "env": litellm_key_env(provider, index),
                    "label": str(label),
                }
            )
    return keys


class FilterModule:
    def filters(self):
        return {
            "litellm_key_watch_keys": litellm_key_watch_keys,
            "litellm_key_env": litellm_key_env,
            "litellm_key_pools": litellm_key_pools,
            "litellm_key_counts": litellm_key_counts,
            "litellm_key_probes": litellm_key_probes,
            "litellm_key_retry_policies": litellm_key_retry_policies,
        }
