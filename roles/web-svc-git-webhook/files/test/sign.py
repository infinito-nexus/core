"""Print GitHub's ``X-Hub-Signature-256`` value for the body on stdin.

Environment:
    SIGN_SECRET: the webhook secret, never passed in the argv.
"""

import hashlib
import hmac
import os
import sys

digest = hmac.new(
    os.environ["SIGN_SECRET"].encode(), sys.stdin.buffer.read(), hashlib.sha256
).hexdigest()
print(f"sha256={digest}")
