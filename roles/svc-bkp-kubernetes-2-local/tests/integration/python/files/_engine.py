from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ._case import QUIET, BackupCase, deployment

if TYPE_CHECKING:
    from pathlib import Path

ENGINE, CLUSTER = "svc-db-postgres", "postgres"
BOARD, NOTES = "web-app-board", "web-app-notes"
OPERATED = "postgres"


def with_central(name: str) -> dict[str, Any]:
    """
    Args:
        name: the name of the database of an app.
    """
    place = {"role": ENGINE, "cluster": CLUSTER, "engine": "postgres"}
    return {**QUIET, "central": [{**place, "name": name}]}


class EngineCase(BackupCase):
    def setUp(self) -> None:
        super().setUp()
        self.apps = {
            ENGINE: QUIET,
            BOARD: with_central("board"),
            NOTES: with_central("notes"),
        }
        self.write_cluster(
            {
                ENGINE: {
                    "deployments": [],
                    "claims": ["postgres-1", "postgres-2"],
                    "instances": {"postgres-1": "replica", "postgres-2": "primary"},
                },
                BOARD: {
                    "deployments": [deployment("board", "uploads")],
                    "claims": ["uploads"],
                },
                NOTES: {"deployments": [deployment("notes")], "claims": []},
            }
        )
        (self.root / "engine").mkdir()
        self.give_database(OPERATED, "postgres")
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
