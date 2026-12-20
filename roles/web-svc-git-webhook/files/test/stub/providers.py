"""
Args:
    argv[1]: the GitHub and Gitea secret.
    argv[2]: the GitLab signing token.
    argv[3]: the base URL of the pull request API stub, plain http; its host is the one opted in to plain http.

Outputs:
    stdout: the WEBHOOK_PROVIDERS map of the throwaway receiver.
"""

import json
import sys
import urllib.parse

secret, signing, stub = sys.argv[1:4]
stub_host = urllib.parse.urlsplit(stub).hostname
print(
    json.dumps(
        {
            "/github": {
                "provider": "github",
                "secret": secret,
                "api_url": stub,
                "token": "stub-token",
                "plain_http_host": stub_host,
            },
            "/gitea": {
                "provider": "gitea",
                "secret": secret,
                "api_url": f"{stub}/gitea",
                "token": "stub-token",
                "plain_http_host": stub_host,
            },
            "/gitlab": {
                "provider": "gitlab",
                "secret": signing,
                "api_url": f"{stub}/gitlab",
                "token": "stub-token",
                "plain_http_host": stub_host,
            },
        }
    )
)
