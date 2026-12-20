from __future__ import annotations

_CPU_GRANULARITY = 0.01
_FULL_PERCENT = 100


def _is_zero(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    try:
        return float(str(value).strip()) == 0
    except (TypeError, ValueError):
        return False


def resolve_cpus(value, host_cpus):
    """Return the share a percentage names, the value itself otherwise.

    A percentage is read against every CPU the host has, not against the
    fair-share default, so ``100%`` is the whole machine and lands exactly on
    the ceiling docker accepts.

    Args:
        value: the configured ``cpus``, either a plain number as docker takes
            it or a percentage such as ``"50%"``.
        host_cpus: the host's CPU count, normally ``RESOURCE_HOST_CPUS``.

    Raises:
        ValueError: the percentage is unreadable or outside 0 to 100, or the
            value is a bare zero, which docker reads as *uncapped* rather than
            as none.
    """
    text = str(value).strip()
    if not text.endswith("%"):
        if _is_zero(value):
            raise ValueError(
                f"cpus: {value!r} leaves the container uncapped; "
                "write '100%' to ask for every CPU the host has"
            )
        return value
    try:
        percent = float(text[:-1])
    except ValueError as e:
        raise ValueError(f"cpus: {value!r} must be a number followed by %") from e
    if not 0 <= percent <= _FULL_PERCENT:
        raise ValueError(
            f"cpus: {value!r} is outside 0% to 100%; docker refuses more CPUs "
            "than the host has"
        )
    return max(round(float(host_cpus) * percent / _FULL_PERCENT, 2), _CPU_GRANULARITY)
