"""Read a file, or every file below a folder, on the server that holds it."""

import base64
import os
from pathlib import Path


def read(path):
    status = path.stat()
    return {
        "content": base64.b64encode(path.read_bytes()).decode(),  # nocheck: cache-read
        "executable": os.access(path, os.X_OK),
        "private": status.st_uid == 0 and not status.st_mode & 0o077,
    }


def survey(root, limit, below):
    """
    Args:
        root: the path to read.
        limit: the bytes all files may hold together.
        below: the places a path may lead to.

    Returns:
        The entry per file, or None when ``root`` is neither file nor folder, or
        leads out of these places.

    Raises:
        ValueError: the folder holds something that is neither, a link that
            leads out, or too much.
    """
    places = [Path(place).resolve() for place in below]

    def leads_out(path):
        return not any(path.resolve().is_relative_to(place) for place in places)

    if leads_out(root):
        return None
    if root.is_file():
        return {"": read(root)}
    if not root.is_dir():
        return None
    files, size = {}, 0
    for path in sorted(root.rglob("*")):
        if leads_out(path):
            raise ValueError(f"{path} leads out of the folders the deploy writes")
        if path.is_file():
            size += path.stat().st_size
            if size > limit:
                raise ValueError(
                    f"{root} holds more than {limit} bytes, so it needs a volume"
                )
            files[str(path.relative_to(root))] = read(path)
        elif path.is_symlink() or not path.is_dir():
            raise ValueError(f"{path} is neither a file nor a folder")
    return files
