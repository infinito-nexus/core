"""Listen where Anubis would with this environment, then end."""

import os
import socket

for name in ("BIND", "METRICS_BIND"):
    if os.environ.get(f"{name}_NETWORK") != "unix":
        raise SystemExit(f"{name}: Anubis takes a socket file for a TCP address")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(os.environ[name])
        server.listen()
