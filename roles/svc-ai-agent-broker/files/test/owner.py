"""
Environment:
    TOKEN:  a Keycloak access token; prints the broker's owner key of its
            subject, ``sub:<sub>``.
"""

import base64
import json
import os

payload = os.environ["TOKEN"].split(".")[1]
claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
print("sub:" + claims["sub"])
