"""Fallback shape for a generation that cannot state its own.

baudolo owns these values and writes them into every generation's manifest, so
:func:`utils.recovery.manifest.layout_of` is what callers ask. These literals
answer only for generations written before the manifest existed - those cannot
describe themselves, and nothing else can tell a reader what they used.

``STAMP_FILE`` is the checksum baudolo writes last; a generation without it is
not whole.

``COMPRESSED_SUFFIX`` is what baudolo 8 appended to the dump names: a dump is
looked up under the name a layout states and under that name without it, the
pair ``baudolo-restore`` itself tries, so generations from before 8 restore.

Literals rather than an import because the code that reads a generation runs on
swarm nodes, the NFS server and bare rescue hosts, which carry a git checkout
and no baudolo; this module must stay import-free for that reason. The
agreement is enforced by
``tests/lint/repository/dependencies/test_baudolo_pin.py``.
"""

from __future__ import annotations

SQL_DIR = "sql"
FILES_DIR = "files"
DUMP_SUFFIX = ".backup.sql.gz"
CLUSTER_SUFFIX = ".cluster.backup.sql.gz"
COMPRESSED_SUFFIX = ".gz"

MANIFEST_FILE = "manifest.json"
STAMP_FILE = "directory_stemp.json"
MANIFEST_SCHEMA = 1
