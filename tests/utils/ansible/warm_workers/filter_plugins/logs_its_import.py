from __future__ import annotations

import os
from pathlib import Path

with Path(os.environ["IMPORT_LOG"]).open("a", encoding="utf-8") as log:
    log.write(f"{os.getpid()}\n")


class FilterModule:
    def filters(self) -> dict:
        return {}
