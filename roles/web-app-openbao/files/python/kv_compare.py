"""Compare the fields an OpenBao KV v2 key holds with the wanted ones.

Args:
    stdin: the wanted fields as one JSON line, then the ``bao kv get -format=json``
        answer for the key, empty when it holds no version.

Returns:
    stdout: ``{"held": <the key holds fields>, "same": <they equal the wanted ones>}``.
"""

import json
import sys

want = json.loads(sys.stdin.readline())
held = sys.stdin.read().strip()
held = ((json.loads(held).get("data") or {}).get("data") or {}) if held else {}
print(json.dumps({"held": bool(held), "same": held == want}))
