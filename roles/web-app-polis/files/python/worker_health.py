"""
Env:
    DATABASE_URL: the database the worker polls.
    MATH_ENV: name of the environment the worker computes for.

Exit code:
    0 while the worker of this container holds its advisory lock, else 1.
"""

import os
import socket
import sys

import psycopg2

HOLDS_THE_LOCK = """
SELECT 1
FROM pg_locks
JOIN pg_stat_activity USING (pid)
WHERE locktype = 'advisory' AND granted AND application_name = %s
"""

worker = f"math-python:{os.environ['MATH_ENV']}@{socket.gethostname()}"
cursor = psycopg2.connect(os.environ["DATABASE_URL"]).cursor()
cursor.execute(HOLDS_THE_LOCK, (worker,))
sys.exit(cursor.fetchone() is None)
