"""Exception: the receiver imports ``replay_store`` as a top-level module,
because the deploy mounts it next to the receiver, so the role's copy is
registered in ``sys.modules`` before the receiver is loaded by path.
"""

import sys

from tests.utils import PROJECT_ROOT
from tests.utils.git_forge import load_script

FILES = PROJECT_ROOT / "roles/web-svc-git-webhook/files"
STATEMENTS_FILE = FILES / "sql/receiver.sql"

replay_store = sys.modules.setdefault(
    "replay_store", load_script("replay_store", FILES / "python/replay_store.py")
)
receiver = load_script("git_webhook_receiver", FILES / "python/receiver.py")
SQL = replay_store.load_statements(STATEMENTS_FILE)
