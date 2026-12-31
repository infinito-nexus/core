#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-postgres/tests/integration/python/files/test_receiver_guard.py
# The server of the instance runs it, because only there the receiver is a
# process that a signal reaches. PostgreSQL has no statement that ends one.
# Input: the numbers of the processes, one per line
exec xargs --no-run-if-empty kill
