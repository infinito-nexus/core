from __future__ import annotations

import shlex
from typing import Any


def wazuh_flags(values: Any, flag: str) -> str:
    """
    Args:
        values: a list of values, or a mapping rendered as ``key=value`` each.
        flag: the option every value follows, e.g. ``--env``.

    Returns:
        One shell-quoted ``<flag> <value>`` pair per value, space-joined.
    """
    items = (
        [f"{key}={value}" for key, value in values.items()]
        if isinstance(values, dict)
        else list(values)
    )
    return " ".join(f"{flag} {shlex.quote(str(item))}" for item in items)


def wazuh_logtest_lines(lines: list[str], prefix: str) -> str:
    """
    Args:
        lines: the sample's message lines.
        prefix: the syslog header logtest predecodes, ending in ``<program>[1]: ``.

    Returns:
        Every line behind the prefix, shell-quoted and space-joined.
    """
    return " ".join(shlex.quote(f"{prefix}{line}") for line in lines)


def wazuh_sample_failures(results: list[dict[str, Any]]) -> list[str]:
    """
    Args:
        results: the failed loop results of a logtest task; each ``item`` holds
            ``role``, ``rule``, ``level`` and ``lines`` (an app sample) or
            ``line`` (a Docker attribution sample), optionally ``decoder``.

    Returns:
        One sentence per sample logtest did not match to its rule.
    """
    failures = []
    for result in results:
        item = result["item"]
        sample = item["lines"] if "lines" in item else item["line"]
        decoder = f" with decoder {item['decoder']}" if "decoder" in item else ""
        failures.append(
            f"Role {item['role']}: sample {sample} expected rule {item['rule']} at level "
            f"{item['level']}{decoder}. wazuh-logtest output: {result.get('stdout', '')}"
        )
    return failures


class FilterModule:
    def filters(self):
        return {
            "wazuh_flags": wazuh_flags,
            "wazuh_logtest_lines": wazuh_logtest_lines,
            "wazuh_sample_failures": wazuh_sample_failures,
        }
