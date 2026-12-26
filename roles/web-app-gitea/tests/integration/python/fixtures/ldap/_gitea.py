"""Stand in for ``gitea admin auth``: like Gitea it changes only the settings whose option is given.

Args:
    GITEA_SOURCES: environment; JSON file with ``{id: {"name": name, "bind_password": password}}``.
"""

import json
import os
import sys
from pathlib import Path

state = Path(os.environ["GITEA_SOURCES"])
sources = json.loads(state.read_bytes())  # nocheck: cache-read tempdir state file
command, *options = sys.argv[3:]
given = dict(zip(options[::2], options[1::2], strict=True))

if command == "list":
    print("ID\tName\tType\tEnabled")
    for source_id, source in sources.items():
        print(f"{source_id}\t{source['name']}\tLDAP (via BindDN)\ttrue")
else:
    if command == "add-ldap":
        source = sources.setdefault(str(len(sources) + 1), {})
    elif command == "update-ldap":
        source = sources[given["--id"]]
    else:
        sys.exit(f"unexpected command {command}")
    for option, setting in (("--name", "name"), ("--bind-password", "bind_password")):
        if option in given:
            source[setting] = given[option]
    state.write_text(json.dumps(sources), encoding="utf-8")
