from __future__ import annotations

from pathlib import Path

from ansible import constants

from .model import AccessRefusedError


def refuse_symlinks(host_vars_dir: Path, hosts: list[str]) -> None:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        hosts: the edge hosts.

    Raises:
        AccessRefusedError: when a host's host_vars file is a symlink.
    """
    linked = [host for host in hosts if (host_vars_dir / f"{host}.yml").is_symlink()]
    if linked:
        raise AccessRefusedError(
            f"the host_vars of {', '.join(linked)} are symlinks, which a write would "
            "replace by regular files; point --host-vars-dir at the directory they "
            "resolve to"
        )


def vars_candidates(host_vars_dir: Path, host: str) -> list[Path]:
    """
    Args:
        host_vars_dir: the host_vars directory.
        host: the host.

    Returns:
        The entries Ansible's host_vars lookup (``DataLoader.find_vars_files``)
        tries for the host, in its order.
    """
    base = str(host_vars_dir / host)
    return [
        Path(base + ext if "." in ext or not ext else f"{base}.{ext}")
        for ext in ("", *constants.YAML_FILENAME_EXTENSIONS)
    ]


def refuse_foreign_files(
    host_vars_dir: Path, readable: list[Path], hosts: list[str]
) -> None:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        readable: the host_vars directory of every ``--inventory``.
        hosts: the edge hosts.

    Raises:
        AccessRefusedError: when ``<host>.yml`` under ``host_vars_dir`` is not
            the only host_vars entry Ansible finds for an edge host.
    """
    for host in hosts:
        problem = foreign_file(host_vars_dir, readable, host)
        if problem:
            raise AccessRefusedError(f"{host}: {problem}")


def foreign_file(host_vars_dir: Path, readable: list[Path], host: str) -> str | None:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        readable: the host_vars directory of every ``--inventory``.
        host: the edge host.

    Returns:
        Why a write of the host's ``<host>.yml`` would miss what Ansible reads,
        or None when that file stands alone.
    """
    own = host_vars_dir / f"{host}.yml"
    candidates = vars_candidates(host_vars_dir, host)
    if own not in candidates:
        return (
            f"Ansible never reads {own}, the only host_vars file infinito access "
            "writes, because .yml is not among its YAML_FILENAME_EXTENSIONS "
            f"({', '.join(constants.YAML_FILENAME_EXTENSIONS)})"
        )
    present = [path for path in candidates if path.exists()]
    elsewhere = other_inventory_files(host_vars_dir, readable, host)
    if elsewhere:
        return (
            "host_vars of the host lie under several --inventory directories ("
            f"{', '.join(map(str, [*present, *elsewhere]))}), which Ansible merges "
            f"by inventory order, so a write of {own} may never take effect; keep "
            f"them in {own} alone"
        )
    return shadowing(own, present)


def other_inventory_files(
    host_vars_dir: Path, readable: list[Path], host: str
) -> list[Path]:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        readable: the host_vars directory of every ``--inventory``.
        host: the edge host.

    Returns:
        The host's existing host_vars files under every other ``--inventory``.
    """
    return [
        path
        for directory in dict.fromkeys(readable)
        if directory != host_vars_dir
        for path in vars_candidates(directory, host)
        if path.exists()
    ]


def shadowing(own: Path, present: list[Path]) -> str | None:
    """
    Args:
        own: the host's ``<host>.yml``.
        present: the host's existing host_vars files in Ansible's read order.

    Returns:
        Why ``own`` does not stand alone among them, or None when it does.
    """
    if present in ([], [own]):
        return None
    ignored = ", ".join(str(path) for path in present[1:])
    if present[0] == own:
        return (
            f"Ansible reads {own} and ignores {ignored}; delete {ignored} or "
            "reconcile it with the host's settings by hand, as copying it into "
            f"{own} would turn values Ansible never read live"
        )
    return (
        f"Ansible reads {present[0]}, not {own}, the only host_vars file infinito "
        f"access writes{f', and ignores {ignored}' if ignored else ''}; move the "
        f"variables of {present[0]} into {own} and remove {present[0]}"
    )
