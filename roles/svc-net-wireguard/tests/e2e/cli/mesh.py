"""Read what the mesh CLI wrote, for the svc-net-wireguard CLI test.

Usage:
  python mesh.py address <host_vars_dir> <host> <mesh>
  python mesh.py address6 <host_vars_dir> <host> <mesh>
  python mesh.py ssh-args

Args:
  address: print the IPv4 address <host> holds on <mesh>, or nothing.
  address6: print the IPv6 address <host> holds on a dual <mesh>, or nothing.
  ssh-args: print the SSH options a mesh hop uses, one per line.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

from cli.administration.inventory.mesh.transport import (
    mesh_address,
    mesh_ssh_args,
    repo_ssh_args,
)
from cli.administration.inventory.mesh.write import host_vars_path
from cli.administration.inventory.ruamel_io import load_document
from utils.networks.mesh import owned_interface


def address6(host_vars_dir: Path, host: str, mesh: str) -> str:
    path = host_vars_path(host_vars_dir, host)
    if not path.exists():
        return ""
    entry = owned_interface(load_document(path).get("applications", {}), host, mesh)
    value = (entry or {}).get("address6")
    return value if isinstance(value, str) else ""


def main(argv: list[str]) -> int:
    command, *args = argv
    if command == "address":
        host_vars_dir, host, mesh = args
        print(mesh_address(Path(host_vars_dir), host, mesh) or "")
        return 0
    if command == "address6":
        host_vars_dir, host, mesh = args
        print(address6(Path(host_vars_dir), host, mesh))
        return 0
    if command == "ssh-args":
        print("\n".join(shlex.split(mesh_ssh_args(repo_ssh_args()))))
        return 0
    print(f"unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
