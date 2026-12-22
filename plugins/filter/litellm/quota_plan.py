import calendar
import re
from datetime import date

CATEGORIES = ("credit", "paid", "openrouter", "free", "local")
UNBOUND_DURATION = "3650d"
CYCLE_DURATION = "1mo"
DAILY_DURATION = "1d"
MONTH_DAY = re.compile(r"^\*-\*-(0[1-9]|[12][0-9]|3[01])$")
LAST_DAY = "*-*~01"
DAILY = "*-*-*"
FORMS = (
    f"'*-*-DD' (DD 01-31), '{LAST_DAY}' (last day of the month)"
    f" or '{DAILY}' (every day)"
)


def _clamped(year, month, day):
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def cycle_end(spec, today):
    """
    Args:
        spec: a systemd OnCalendar subset: ``*-*-DD`` (DD 01-31; a month
            without that day ends on its last day), ``*-*~01`` (the last day
            of every month) or ``*-*-*`` (every day).
        today: the date the cycle is measured from.

    Returns:
        The cycle end on or after *today*, or None when *spec* is not one of
        the three recurring forms.
    """
    if spec == DAILY:
        return today
    if spec == LAST_DAY:
        return _clamped(today.year, today.month, 31)
    match = MONTH_DAY.match(spec)
    if match is None:
        return None
    day = int(match.group(1))
    end = _clamped(today.year, today.month, day)
    if end >= today:
        return end
    year, month_index = divmod(today.year * 12 + today.month, 12)
    return _clamped(year, month_index + 1, day)


def _set(entry, field):
    raw = entry.get(field)
    return None if raw in (None, "") else str(raw)


def _ends(entry, where, day):
    renews, expires = _set(entry, "renews"), _set(entry, "expires")
    if expires is not None and cycle_end(expires, day) is not None:
        if renews is not None:
            raise ValueError(
                f"{where} sets a cycle in renews and in expires; expires takes a date"
            )
        renews, expires = expires, None
    cycle = None if renews is None else cycle_end(renews, day)
    if renews is not None and cycle is None:
        raise ValueError(f"{where}.renews {renews!r} must be {FORMS}")
    period = DAILY_DURATION if renews == DAILY else CYCLE_DURATION
    if expires is None:
        return cycle, None, period
    try:
        return cycle, date.fromisoformat(expires), period
    except ValueError:
        raise ValueError(
            f"{where}.expires {expires!r} must be a date like 2027-01-31;"
            f" a renewal goes into renews as {FORMS}"
        ) from None


def _budget_usd(entry, provider, where, rates):
    budget, tokens = entry.get("budget"), entry.get("tokens")
    if budget is not None and tokens is not None:
        raise ValueError(f"{where} sets both budget and tokens; keep one")
    if budget is not None:
        currency = str(budget.get("currency", "")).upper()
        if currency not in rates["currency_usd"]:
            raise ValueError(f"{where}.budget.currency {currency!r} has no rate")
        return float(budget["amount"]) * float(rates["currency_usd"][currency])
    if tokens is not None:
        prices = rates["token_price_usd_per_mtok"]
        if provider not in prices:
            raise ValueError(f"{where}.tokens needs a token price for {provider}")
        return int(tokens) / 1_000_000 * float(prices[provider])
    return None


def _duration(entry, cycle, period, end, day):
    if entry.get("per"):
        return str(entry["per"])
    if cycle is not None:
        return period
    if end is not None:
        return f"{max((end - day).days, 1)}d"
    return UNBOUND_DURATION


def _valid_keys(provider, count, entries, day, rates):
    if len(entries) > count:
        raise ValueError(
            f"quotas.{provider} lists {len(entries)} entries for {count} keys"
        )
    keys = []
    for index in range(count):
        entry = entries[index] if index < len(entries) else {}
        where = f"quotas.{provider}[{index}]"
        cycle, end, period = _ends(entry, where, day)
        if end is None or end >= day:
            budget = _budget_usd(entry, provider, where, rates)
            lapses = min((moment for moment in (cycle, end) if moment), default=None)
            duration = _duration(entry, cycle, period, end, day)
            keys.append((lapses, index, budget, duration))
    return keys


def _ranked(keys, credit_first, day):
    keys = sorted(
        keys, key=lambda key: ((key[0] is None) == credit_first, key[0] or day, key[1])
    )
    return [
        {
            "index": index,
            "order": rank,
            "max_budget": None if budget is None else round(budget, 6),
            "budget_duration": None if budget is None else duration,
        }
        for rank, (_expires, index, budget, duration) in enumerate(keys, 1)
    ]


def litellm_key_plan(quotas, key_counts, today, rates, chain):
    """
    Args:
        quotas: provider -> list of quota entries aligned with the key pool
            (index 0 is ``<provider>_api_key``, then ``<provider>_api_keys``);
            an entry may set ``label``, ``renews``, ``expires``, ``budget``
            (``amount``, ``currency``) or ``tokens``, and ``per``.
            ``renews`` is a recurring cycle end (``*-*-DD``, ``*-*~01``,
            ``*-*-*``, see ``cycle_end``) and without ``per`` budgets one
            cycle at a time, a day for ``*-*-*``, else a month;
            ``expires`` is the ISO date the key stops working. A recurring
            form in ``expires`` reads as ``renews``. A key ranks by whichever
            comes first, its next cycle end or its expiry.
        key_counts: provider -> number of keys in its pool.
        today: ISO date of the render; keys whose expiry lies before it are
            dropped, also when they renew.
        rates: ``currency_usd`` (currency -> USD per unit) and
            ``token_price_usd_per_mtok`` (provider -> USD per million tokens,
            used to turn a token quota into a budget).
        chain: category order; ``credit`` (keys with an expiry) before
            ``paid`` (keys without) or the other way round.

    Returns:
        provider -> list of keys. A provider without quota entries lists
        every key as ``{index}``, so LiteLLM balances across them. A provider
        with entries lists ``{index, order, max_budget, budget_duration}`` for
        every key still valid, ranked by the chain: keys with an expiry
        soonest first, keys without one in pool order; budgets are None
        without a quota.

    Raises:
        ValueError: more quota entries than keys, or an invalid entry such as
            a ``renews`` that is no recurring form, an ``expires`` that is
            neither an ISO date nor a recurring form, or a cycle in both.
    """
    day = date.fromisoformat(str(today))
    credit_first = list(chain).index("credit") < list(chain).index("paid")
    return {
        provider: _ranked(
            _valid_keys(provider, count, list(quotas[provider]), day, rates),
            credit_first,
            day,
        )
        if quotas.get(provider)
        else [{"index": index} for index in range(count)]
        for provider, count in key_counts.items()
    }


def litellm_fallbacks(primary_aliases, groups, chain):
    """
    Args:
        primary_aliases: aliases of keyed providers that get a fallback list.
        groups: category -> aliases (``openrouter``, ``free``, ``local``).
        chain: category order, every category of ``CATEGORIES`` once.

    Returns:
        A list of ``{alias: [fallback aliases]}`` in chain order, without the
        alias itself and without empty lists.

    Raises:
        ValueError: the chain is not a permutation of ``CATEGORIES``.
    """
    if sorted(chain) != sorted(CATEGORIES):
        raise ValueError(f"routing.chain must list each of {list(CATEGORIES)} once")
    fallbacks = []
    for alias in primary_aliases:
        targets = []
        for category in chain:
            for target in groups.get(category, []):
                if target != alias and target not in targets:
                    targets.append(target)
        if targets:
            fallbacks.append({alias: targets})
    return fallbacks


class FilterModule:
    def filters(self):
        return {
            "litellm_key_plan": litellm_key_plan,
            "litellm_fallbacks": litellm_fallbacks,
        }
