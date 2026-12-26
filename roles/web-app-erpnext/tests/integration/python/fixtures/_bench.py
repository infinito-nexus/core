"""
Args:
    worker: the only command.
    --queue: the queues it serves.
    --quiet: leaves out the line that announces a job.

Environment:
    FRAPPE_LOG_FORMAT: ``json`` leaves out the arguments of the failed job.
    REFUSED_NAME: the text of a visitor the job fails on.
"""

import argparse
import os
import sys

parser = argparse.ArgumentParser()
parser.add_argument("command", choices=["worker"])
parser.add_argument("--queue", required=True)
parser.add_argument("--quiet", action="store_true")
options = parser.parse_args()
if not options.quiet:
    print("job(message='code 123456')", file=sys.stderr)
if os.environ.get("FRAPPE_LOG_FORMAT") != "json":
    print("arguments: code 123456", file=sys.stderr)
print(f"Job failed: {os.environ['REFUSED_NAME']}")
