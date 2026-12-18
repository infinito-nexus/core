"""Print the WEBHOOK_PROVIDERS map of the throwaway receiver.

Args:
    argv[1]: the GitHub and Gitea secret.
    argv[2]: the GitLab signing token.
    argv[3]: the base URL of the pull request API stub.
"""

import json
import sys

secret, signing, stub = sys.argv[1:4]
print(
    json.dumps(
        {
            "/github": {
                "provider": "github",
                "secret": secret,
                "api_url": stub,
                "token": "stub-token",
            },
            "/gitea": {
                "provider": "gitea",
                "secret": secret,
                "api_url": f"{stub}/gitea",
                "token": "stub-token",
            },
            "/gitlab": {
                "provider": "gitlab",
                "secret": signing,
                "api_url": f"{stub}/gitlab",
                "token": "stub-token",
            },
        }
    )
)
