from __future__ import annotations

from pathlib import Path

WEB_URL = "https://infinito.nexus"
DOCS_URL = "https://docs.infinito.nexus"
LICENSE_NAME = "Business Source License 1.1"
LICENSE_URL = "https://s.infinito.nexus/license"
AUTHOR = "Kevin Veen-Birkenbach"
AUTHOR_URL = "https://cybermaster.space"

EXIT_TOKENS = frozenset({"exit", "quit", ":q"})
STRIPPABLE_PREFIXES = ("cli",)
ROOT_NAV_COMMAND = "infinito"
LS_COMMAND = "ls"
LS_DESC_LIMIT = 30
HELP_ALIASES = frozenset({"help", "?", "h"})
PROMPT_PREFIX = "🖥️  "

# nocheck: project-root-import  not a project-root walk; resolves cli/ for category dispatch
CLI_ROOT = Path(__file__).resolve().parents[1]
RESERVED_DIRS = frozenset({"core", "__pycache__"})
