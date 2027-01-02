"""Compile the code of an Ansible module once per test run, not once per task."""

from __future__ import annotations

import os
import sys

FOLDER = os.environ.get("MODULE_CODE_FOLDER")

if FOLDER:
    import _imp
    import marshal
    import zipimport

    _compile = zipimport._compile_source
    _PREFIX = f"{FOLDER}/{sys.implementation.cache_tag}-{sys.flags.optimize}-"

    def _compile_once(pathname, source):
        """
        Args:
            pathname: the path of the source in the zip file of this task.
            source: its bytes.

        Returns:
            The code object, which names ``pathname`` as its file.
        """
        entry = f"{_PREFIX}{_imp.source_hash(1, source).hex()}-{len(source)}"
        try:
            with open(entry, "rb") as stored:  # noqa: PTH123
                code = marshal.loads(stored.read())  # noqa: S302 - the folder has mode 0700 and belongs to this test run
            _imp._fix_co_filename(code, pathname)
        except (EOFError, OSError, TypeError, ValueError):
            code = _compile(pathname, source)
            _store(entry, marshal.dumps(code))
        return code

    def _store(entry, content):
        """
        Args:
            entry: the file other processes look for.
            content: what it holds; readers never see a part of it.
        """
        part = f"{entry}.{os.getpid()}"
        try:
            with open(part, "wb") as stored:  # noqa: PTH123
                stored.write(content)
            os.replace(part, entry)  # noqa: PTH105
        except OSError:
            return

    zipimport._compile_source = _compile_once
