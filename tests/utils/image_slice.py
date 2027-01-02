from __future__ import annotations

import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.files import read_text

if TYPE_CHECKING:
    from collections.abc import Iterator

DOCKERFILE = PROJECT_ROOT / "Dockerfile"

_STAGE = re.compile(r"^FROM\s+\S+\s+AS\s+(?P<name>\S+)$", re.IGNORECASE)
_COPY = re.compile(
    r"^COPY\s+(?P<stage>--from=\S+\s+)?(?P<source>\S+)\s+"
    r"\$\{INFINITO_SRC_DIR\}/(?P<target>\S+)$"
)


def _instructions() -> list[tuple[str, str]]:
    stage = ""
    found: list[tuple[str, str]] = []
    pending = ""
    for raw in read_text(str(DOCKERFILE)).splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        pending = f"{pending} {line}" if pending else line
        if pending.endswith("\\"):
            pending = pending[:-1].rstrip()
            continue
        start = _STAGE.match(pending)
        if start:
            stage = start.group("name")
        else:
            found.append((stage, pending))
        pending = ""
    return found


def stage_runs(stage: str) -> list[str]:
    return [
        text
        for name, text in _instructions()
        if name == stage and text.startswith("RUN ")
    ]


@contextmanager
def copy_roots() -> Iterator[dict[str, Path]]:
    """
    Yields:
        The folder a ``COPY`` reads from, by its ``--from`` flag. Without the
        flag, which is the empty key, that is the build context.
    """
    with TemporaryDirectory() as raw:
        neutral = Path(raw)
        subprocess.run(
            [
                "bash",
                str(PROJECT_ROOT / "scripts/install/neutral.sh"),
                str(PROJECT_ROOT),
                str(neutral / "neutral"),
            ],
            check=True,
        )
        yield {"": PROJECT_ROOT, "--from=neutral": neutral}


def materialise(destination: Path, stages: frozenset[str]) -> None:
    with copy_roots() as roots:
        for stage, text in _instructions():
            match = _COPY.match(text)
            if stage not in stages or not match:
                continue
            root = roots[(match.group("stage") or "").strip()]
            source = root / match.group("source").lstrip("/")
            target = destination / match.group("target")
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                shutil.copy2(source, target)
