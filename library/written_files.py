"""Read a file, or every file below a folder, in one module call.

Args:
    path: a file or a folder. A link to a file is read, a link to a folder is
        refused, because its content would be missing without notice.
    limit: how many bytes the files may hold together. A folder above it is
        refused before its content is read.
    below: the files and folders the deploy writes, the only places ``path`` and
        every link in it may lead to.

Returns:
    exists: whether ``path`` is a file or a folder in one of these places.
    files: ``content`` in base64, ``executable`` and ``private`` (only root may
        read it) per file, by the path below the folder; a file itself has the
        path ``""``.
"""

from pathlib import Path

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.folder import survey


def main():
    module = AnsibleModule(
        argument_spec={
            "path": {"type": "path", "required": True},
            "limit": {"type": "int", "required": True},
            "below": {"type": "list", "elements": "path", "required": True},
        },
        supports_check_mode=True,
    )
    try:
        files = survey(
            Path(module.params["path"]), module.params["limit"], module.params["below"]
        )
    except (OSError, ValueError) as exc:
        module.fail_json(msg=str(exc))
    module.exit_json(changed=False, exists=files is not None, files=files or {})


if __name__ == "__main__":
    main()
