from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def findings_query(since: float, applications: Iterable[str]) -> dict[str, Any]:
    """
    Args:
        since: the time of the first line that counts.
        applications: the applications to look for.

    Returns:
        The search for one finding of each of them.
    """
    names = list(applications)
    return {
        "size": 0,
        "query": {
            "bool": {
                "filter": [
                    {"range": {"@timestamp": {"gte": int(since * 1000)}}},
                    {"terms": {"service.name": names}},
                ]
            }
        },
        "aggregations": {
            "application": {
                "terms": {"field": "service.name", "size": len(names) or 1},
                "aggregations": {
                    "title": {"terms": {"field": "wazuh.rule.title", "size": 1}}
                },
            }
        },
    }


def found_titles(answer: Mapping[str, Any]) -> dict[str, str]:
    """
    Args:
        answer: what the indexer returns for :func:`findings_query`.

    Returns:
        Per application the title of one of its findings.
    """
    groups = answer.get("aggregations", {}).get("application", {}).get("buckets", ())
    return {
        group["key"]: group["title"]["buckets"][0]["key"]
        for group in groups
        if group["title"]["buckets"]
    }
