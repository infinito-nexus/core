"""
Environment:
    PORT:     broker port.
    TOKEN:    caller access token; empty sends no Authorization header.
    MODEL:    agent platform; empty asks ``GET /v1/models`` instead of a chat.
    TIMEOUT:  seconds the request may take.
    FORGED:   "true" also sends X-OpenWebUI-User headers naming the
              administrator, which the broker MUST ignore.

Prints ``STATUS <code>`` and, on 200, ``CONTENT <first 80 chars>`` of a chat
or ``MODELS <space separated ids>`` of the model list.
"""

import json
import os
import urllib.error
import urllib.request

BASE = f"http://127.0.0.1:{os.environ['PORT']}/v1"
MODEL = os.environ["MODEL"]

request = (
    urllib.request.Request(  # noqa: S310 - fixed http://127.0.0.1 target
        f"{BASE}/chat/completions",
        data=json.dumps(
            {
                "model": MODEL,
                "messages": [
                    {"role": "user", "content": "Reply with exactly the word: pong"}
                ],
                "stream": False,
            }
        ).encode(),
        method="POST",
    )
    if MODEL
    else urllib.request.Request(f"{BASE}/models")  # noqa: S310 - fixed http://127.0.0.1 target
)
request.add_header("Content-Type", "application/json")
if os.environ["TOKEN"]:
    request.add_header("Authorization", f"Bearer {os.environ['TOKEN']}")
if os.environ["FORGED"] == "true":
    request.add_header("X-OpenWebUI-User-Id", "administrator")
    request.add_header("X-OpenWebUI-User-Email", "administrator@localhost")
try:
    with urllib.request.urlopen(  # noqa: S310 - fixed http://127.0.0.1 target
        request, timeout=int(os.environ["TIMEOUT"])
    ) as response:
        body = json.loads(response.read())
        print(f"STATUS {response.status}")
        if MODEL:
            content = (body.get("choices") or [{}])[0].get("message", {}).get(
                "content"
            ) or ""
            print(f"CONTENT {content.strip()[:80]}")
        else:
            print("MODELS " + " ".join(m["id"] for m in body.get("data") or []))
except urllib.error.HTTPError as error:
    print(f"STATUS {error.code}")
