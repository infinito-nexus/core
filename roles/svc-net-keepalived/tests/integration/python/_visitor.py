"""
Args:
    argv[1]: address to ask
    argv[2]: comma separated names of the servers whose answer ends the visit
    argv[3]: seconds after which the visitor gives up
"""

import http.client
import json
import sys
import time

ADDRESS, WANTED, PATIENCE = sys.argv[1], sys.argv[2].split(","), float(sys.argv[3])


def answer() -> str:
    connection = http.client.HTTPConnection(ADDRESS, timeout=0.3)
    try:
        connection.request("GET", "/", headers={"Host": "app.invalid"})
        return json.load(connection.getresponse())["server"]
    except (OSError, http.client.HTTPException):
        return ""
    finally:
        connection.close()


deadline = time.monotonic() + PATIENCE
while time.monotonic() < deadline:
    server = answer()
    if server in WANTED:
        print(time.monotonic(), server)
        sys.exit(0)
    time.sleep(0.02)
sys.exit(f"none of {WANTED} answered on {ADDRESS} within {PATIENCE} s")
