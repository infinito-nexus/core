import sqlite3
import threading

STATE_LOCK = threading.Lock()
STATEMENT_MARKER = "-- name: "


def load_statements(path):
    """
    Args:
        path: a SQL file of statements, each headed by a ``-- name: <name>`` line.

    Returns:
        Statement name to its SQL text.
    """
    statements = {}
    for block in path.read_text(encoding="utf-8").split(STATEMENT_MARKER)[1:]:
        name, _, sql = block.partition("\n")
        statements[name.strip()] = sql.strip().rstrip(";")
    return statements


class DeliveryStore:
    """
    Args:
        path: SQLite file of the delivery IDs and signed-body digests already accepted; tables missing from an older file are added. The ID header is not signed, so a body re-posted under a new ID is caught by its digest.
        keep_seconds: how long an ID or digest is remembered.
        statements: the named statements ``load_statements`` read.
    """

    def __init__(self, path, keep_seconds, statements):
        self.keep_seconds = keep_seconds
        self.sql = statements
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(self.sql["create_seen"])
        self.db.execute(self.sql["create_seen_body"])
        self.db.commit()

    def first_time(self, delivery, digest, now):
        """
        Args:
            delivery: the provider-prefixed delivery ID.
            digest: the provider-prefixed sha256 of the signed body.
            now: the current time.

        Returns:
            False when the ID or the body digest was already accepted, else True after recording both.
        """
        cutoff = int(now) - self.keep_seconds
        with STATE_LOCK:
            self.db.execute(self.sql["forget_seen"], (cutoff,))
            self.db.execute(self.sql["forget_seen_body"], (cutoff,))
            try:
                self.db.execute(self.sql["remember_seen"], (delivery, int(now)))
                self.db.execute(self.sql["remember_seen_body"], (digest, int(now)))
            except sqlite3.IntegrityError:
                self.db.rollback()
                return False
            self.db.commit()
            return True
