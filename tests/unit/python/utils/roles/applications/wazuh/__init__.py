from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import dump_yaml, invalidate
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

if TYPE_CHECKING:
    from collections.abc import Mapping

FULL = {
    "tier": 2,
    "log": "stdout",
    "profile": "full",
    "login_probe": True,
    "reasons": {},
}


class MadeUpRoles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()

    def write(self, path: str, text: str) -> None:
        """
        Args:
            path: the file, relative to the made-up checkout.
            text: its content.
        """
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        invalidate(target)

    def role(
        self,
        name: str,
        monitoring: object = None,
        *,
        compose: str | None = None,
        entry: Mapping[str, Any] | None = None,
        services: Mapping[str, Any] | None = None,
    ) -> Path:
        """
        Args:
            name: the role name.
            monitoring: the contract, left out when ``None``.
            compose: the compose template; the role has no container without one.
            entry: further keys of the primary entry.
            services: further entries of ``meta/services.yml``.

        Returns:
            The directory of the role.
        """
        primary = {"lifecycle": "beta", **(entry or {})}
        if monitoring is not None:
            primary["monitoring"] = monitoring
        dump_yaml(
            self.roles_dir / name / ROLE_FILE_META_SERVICES,
            {entity_name(name): primary, **(services or {})},
        )
        if compose is not None:
            self.write(f"roles/{name}/{ROLE_FILE_TEMPL_COMPOSE}", compose)
        return self.roles_dir / name

    def app(self, name: str, **changes: object) -> Path:
        """
        Args:
            name: the role name.
            changes: keys of the contract that differ from :data:`FULL`.

        Returns:
            The directory of a role with a virtual host, a container and an image.
        """
        return self.role(
            name,
            {**FULL, **changes},
            compose="services: {}\n",
            entry={"image": "docker.io/demo/demo"},
            services={"openresty": {"enabled": True, "shared": True}},
        )
