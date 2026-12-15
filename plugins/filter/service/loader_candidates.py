from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence


def service_loader_candidates(
    ordered: Sequence[Mapping[str, str]],
    required_ids_per_host: Sequence[Collection[str]],
    group_names_per_host: Sequence[Collection[str]],
    closure_per_host: Sequence[Collection[str]],
) -> list[Mapping[str, str]]:
    """Args:
        ordered: the service loader's ordered entries, each with `id` and `role`.
        required_ids_per_host: per play host, the service keys some deployed role requires.
        group_names_per_host: per play host, its inventory groups.
        closure_per_host: per play host, the whitelist's dependency closure, empty without a whitelist.

    Returns:
        the entries of `ordered`, in their order, that at least one play host preloads.
    """
    hosts = list(
        zip(
            required_ids_per_host,
            group_names_per_host,
            closure_per_host,
            strict=True,
        )
    )
    return [
        entry
        for entry in ordered
        if any(
            (entry["id"] in required_ids or entry["role"] in group_names)
            and (not closure or entry["role"] in closure)
            for required_ids, group_names, closure in hosts
        )
    ]


class FilterModule:
    def filters(self):
        return {"service_loader_candidates": service_loader_candidates}
