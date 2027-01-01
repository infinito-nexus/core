from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ._case import QUIET, BackupCase, deployment

if TYPE_CHECKING:
    from pathlib import Path

BOARD, NOTES = "web-app-board", "web-app-notes"


class EngineCase(BackupCase):
    """
    Attributes:
        KEY: the engine, which is also the name of its cluster.
        ENGINE: its role.
        OPERATED: the database it has from its first start.
        ADMINISTRATOR: the login that may do everything in it.
    """

    KEY, ENGINE = "postgres", "svc-db-postgres"
    OPERATED, ADMINISTRATOR = "postgres", "postgres"

    def with_central(self, name: str) -> dict[str, Any]:
        """
        Args:
            name: the name of the database of an app.
        """
        place = {"role": self.ENGINE, "cluster": self.KEY, "engine": self.KEY}
        return {**QUIET, "central": [{**place, "name": name}]}

    def setUp(self) -> None:
        super().setUp()
        self.apps = {
            self.ENGINE: QUIET,
            BOARD: self.with_central("board"),
            NOTES: self.with_central("notes"),
        }
        self.write_cluster(
            {
                self.ENGINE: {
                    "deployments": [],
                    "claims": ["instance-1", "instance-2"],
                    "engine": self.KEY,
                    "instances": {"instance-1": "replica", "instance-2": "primary"},
                },
                BOARD: {
                    "deployments": [deployment("board", "uploads")],
                    "claims": ["uploads"],
                },
                NOTES: {"deployments": [deployment("notes")], "claims": []},
            }
        )
        (self.root / "engine").mkdir()
        self.give_database(self.OPERATED, self.ADMINISTRATOR)
        self.give_database("board", "board", vector="public")
        self.give_database("notes", "notes")
        self.write("first")

    def give_database(self, name: str, owner: str, **extensions: str) -> Path:
        """
        Args:
            name: the name of a database of the engine.
            owner: its owner.
            extensions: the schema of each of its extensions.
        """
        folder = self.root / "engine" / name
        folder.mkdir()
        (folder / "owner").write_text(owner)
        (folder / "extensions.json").write_text(json.dumps(extensions))
        (folder / "text").write_text(name)
        return folder

    def write(self, word: str) -> None:
        for path in (
            self.volume(BOARD, "uploads") / "marker",
            self.text("board"),
            self.text("notes"),
        ):
            path.write_text(word)

    def text(self, name: str) -> Path:
        return self.root / "engine" / name / "text"

    def words(self) -> dict[str, str]:
        return {
            "files": self.word(self.volume(BOARD, "uploads") / "marker"),
            "board": self.word(self.text("board")),
            "notes": self.word(self.text("notes")),
        }

    def engine(self) -> dict[str, dict[str, str]]:
        """
        Returns:
            What the engine holds of each database, by the name of the part.
        """
        return {
            folder.name: {path.name: self.word(path) for path in folder.iterdir()}
            for folder in (self.root / "engine").iterdir()
        }


class MariaDBCase(EngineCase):
    KEY, ENGINE = "mariadb", "svc-db-mariadb"
    OPERATED, ADMINISTRATOR = "mysql", "root"

    def give_database(self, name: str, owner: str, **extensions: str) -> Path:
        """
        Args:
            name: the name of a database of the engine.
            owner: its owner.
            extensions: nothing this engine has.
        """
        folder = super().give_database(name, owner, **extensions)
        code = "".join(f"code {kind} of {name}\n" for kind in ("trigger", "view"))
        (folder / "code").write_text(code)
        return folder
