"""Build the indexer queries of the CLI test and read its count answers.

Args:
    argv[1]: the command:
        ``filter``: argv[2:] are triples of query type, field and value; prints a
            bool query with one filter clause per triple, e.g. ``term rule.id 100110``.
        ``phrase``: argv[2] is a text; prints a query_string query for it as one phrase.
        ``count``: reads a ``_count`` answer on stdin and prints its count.
"""

import json
import sys

command, args = sys.argv[1], sys.argv[2:]
if command == "filter":
    clauses = [{args[i]: {args[i + 1]: args[i + 2]}} for i in range(0, len(args), 3)]
    print(json.dumps({"query": {"bool": {"filter": clauses}}}))
elif command == "phrase":
    print(json.dumps({"query": {"query_string": {"query": f'"{args[0]}"'}}}))
elif command == "count":
    print(json.load(sys.stdin)["count"])
else:
    sys.exit(f"unknown command {command!r}")
