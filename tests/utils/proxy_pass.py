from __future__ import annotations

import re

_SET = re.compile(r'set (\$\w+) "([^"]+)";\s*proxy_pass (.+);')


def variable_of(directive: str) -> str:
    """
    Args:
        directive: what ``render_proxy_pass`` writes for a swarm.

    Returns:
        The nginx variable that holds the upstream.
    """
    return _parts(directive)[0]


def target_of(directive: str) -> str:
    """
    Args:
        directive: what ``render_proxy_pass`` writes for a swarm.

    Returns:
        The address nginx sends the request to, its variable filled in.
    """
    variable, upstream, target = _parts(directive)
    return target.replace(variable, upstream)


def _parts(directive: str) -> tuple[str, str, str]:
    match = _SET.search(directive)
    if match is None:
        raise ValueError(f"no upstream variable in {directive!r}")
    return match[1], match[2], match[3]
