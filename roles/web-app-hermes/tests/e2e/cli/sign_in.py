import json
import os

print(
    json.dumps(
        {
            "provider": "basic",
            "username": os.environ["HERMES_DASHBOARD_BASIC_AUTH_USERNAME"],
            "password": os.environ["HERMES_DASHBOARD_BASIC_AUTH_PASSWORD"],
        }
    )
)
