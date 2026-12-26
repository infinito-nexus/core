"""
Args:
    argv: the server and its options, kept in ``arguments.json``.

Environment:
    REFUSED_NAME: the name of a function a visitor calls and Frappe refuses.
    DATABASE_PORT: the local port no database listens on.
    ERPNEXT_SIGNIN_LOG_FD: the descriptor that takes the sign-in line.
"""

import json
import os
import socket
import sys
from pathlib import Path

Path("arguments.json").write_text(json.dumps(sys.argv[1:]))
name = os.environ["REFUSED_NAME"]
print(f"Failed to get method for command {name}")
print(f"Unknown filter {name}", file=sys.stderr)
os.write(int(os.environ["ERPNEXT_SIGNIN_LOG_FD"]), b"signin line\n")
socket.create_connection(("localhost", int(os.environ["DATABASE_PORT"])))
