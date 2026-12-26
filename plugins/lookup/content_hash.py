from __future__ import annotations

from pathlib import Path

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase
from ansible.utils.hashing import checksum, checksum_s

HASH_LENGTH = 8


def _folder_checksum(folder: Path) -> str:
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    if not files:
        raise AnsibleError(f"content_hash: no file in folder: {folder}")
    return checksum_s(
        "\n".join(
            f"{checksum(str(path))} {path.relative_to(folder).as_posix()}"
            for path in files
        )
    )


class LookupModule(LookupBase):
    """
    lookup('content_hash', '/path/to/file.js') -> "1f0c3b9a"

    Args:
        terms: paths of local files or folders.

    Returns:
        Per path the first ``HASH_LENGTH`` digits of a SHA-1, the same in
        every clone that holds the same content: of the bytes in the file, or
        of the names and bytes of all files below the folder.
    """

    def run(self, terms, variables=None, **kwargs):
        results = []
        for term in terms:
            path = Path(str(term)).expanduser().resolve()
            if not path.exists():
                raise AnsibleError(f"content_hash: file does not exist: {path}")
            digest = checksum(str(path)) if path.is_file() else _folder_checksum(path)
            results.append(digest[:HASH_LENGTH])
        return results
