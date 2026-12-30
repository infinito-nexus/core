"""Print for each ``address:port`` whether a packet came through: ``_ask.py TARGET...``."""

import socket
import sys
from concurrent.futures import ThreadPoolExecutor


def ask(target: str) -> str:
    address, port = target.split(":")
    try:
        socket.create_connection((address, int(port)), timeout=1).close()
    except ConnectionRefusedError:
        return "through"
    except TimeoutError:
        return "dropped"
    return "answered"


if __name__ == "__main__":
    with ThreadPoolExecutor(len(sys.argv)) as pool:
        print(*pool.map(ask, sys.argv[1:]))
