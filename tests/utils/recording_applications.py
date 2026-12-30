"""A lazy ``applications`` payload that records what a reader asks it for."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.applications import LazyApplications, _select

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping


class RecordingApplications(LazyApplications):
    """
    Args:
        configs: application id to its rendered config, or to the exception its
            render raises.

    Attributes:
        read: the ids whose whole config was read, in order.
        viewed: the key paths of every view.
    """

    def __init__(self, configs: Mapping[str, Any]) -> None:
        self._configs = dict(configs)
        self.read: list[str] = []
        self.viewed: list[tuple] = []

    def __getitem__(self, application_id: str) -> Any:
        config = self._configs[application_id]
        self.read.append(application_id)
        if isinstance(config, Exception):
            raise config
        return config

    def __contains__(self, application_id: object) -> bool:
        return application_id in self._configs

    def __iter__(self) -> Iterator[str]:
        return iter(self._configs)

    def __len__(self) -> int:
        return len(self._configs)

    def view(self, paths: tuple) -> dict[str, Any]:
        self.viewed.append(paths)
        return {
            application_id: _select(config, paths)[0]
            for application_id, config in self._configs.items()
        }

    def materialize(self) -> dict[str, Any]:
        raise AssertionError("every application was rendered")
