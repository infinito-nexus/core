"""Read a file, or every file below a folder, in one module call.

Args:
    path: a file or a folder. A link to a file is read, a link to a folder is
        refused, because its content would be missing without notice.
    limit: how many bytes the files may hold together. A folder above it is
        refused before its content is read.

Returns:
    exists: whether ``path`` is a file or a folder.
    files: ``content`` in base64, ``executable`` and ``private`` (only root may
        read it) per file, by the path below the folder; a file itself has the
        path ``""``.
"""

import base64
import os
from pathlib import Path

from ansible.module_utils.basic import AnsibleModule


def read(path):
    status = path.stat()
    return {
        "content": base64.b64encode(path.read_bytes()).decode(),  # nocheck: cache-read
        "executable": os.access(path, os.X_OK),
        "private": status.st_uid == 0 and not status.st_mode & 0o077,
    }


def survey(root, limit):
    """
    Args:
        root: the path to read.
        limit: the bytes all files may hold together.

    Returns:
        The entry per file, or None when ``root`` is neither file nor folder.

    Raises:
        ValueError: the folder holds something that is neither, or too much.
    """
    if root.is_file():
        return {"": read(root)}
    if not root.is_dir():
        return None
    files, size = {}, 0
    for path in sorted(root.rglob("*")):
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


def main():
    module = AnsibleModule(
        argument_spec={
            "path": {"type": "path", "required": True},
            "limit": {"type": "int", "required": True},
        },
        supports_check_mode=True,
    )
    try:
        files = survey(Path(module.params["path"]), module.params["limit"])
    except (OSError, ValueError) as exc:
        module.fail_json(msg=str(exc))
    module.exit_json(changed=False, exists=files is not None, files=files or {})


if __name__ == "__main__":
    main()
