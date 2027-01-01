#!/usr/bin/env python3
"""Stand in for the ``nc`` of the image, which stays when the server hangs up."""

import socket
import sys
import threading
import time

connection = socket.create_connection((sys.argv[1], int(sys.argv[2])))


def answers() -> None:
    while data := connection.recv(4096):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


threading.Thread(target=answers, daemon=True).start()
for line in sys.stdin.buffer:
    connection.sendall(line)
time.sleep(60)
