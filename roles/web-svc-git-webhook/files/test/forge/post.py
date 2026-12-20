"""
Outputs:
    stdout: the HTTP status of the one Gitea or GitLab push delivery posted.

Args:
    argv[1]: the provider, ``gitea`` or ``gitlab``.
    argv[2]: the receiver's base URL.
    argv[3]: the delivery ID.
    argv[4]: the pushed commit.
    argv[5]: how to sign: ``valid``, ``bad`` or ``none``.
    argv[6]: the default branch.

Environment:
    SIGN_SECRET: the Gitea secret.
    GITLAB_SIGNING_TOKEN: the GitLab signing token (``whsec_<base64>``).
"""

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

provider, base, delivery, sha, mode, branch = sys.argv[1:7]
commit = {"id": sha, "added": [], "modified": ["README.md"], "removed": []}
if provider == "gitea":
    body = json.dumps(
        {
            "ref": f"refs/heads/{branch}",
            "before": "a" * 40,
            "after": sha,
            "commits": [commit],
            "repository": {"full_name": "infinito/core", "default_branch": branch},
            "sender": {"login": "gitea-user"},
        }
    ).encode()
    headers = {"X-Gitea-Event": "push", "X-Gitea-Delivery": delivery}
    if mode != "none":
        digest = hmac.new(
            os.environ["SIGN_SECRET"].encode(), body, hashlib.sha256
        ).hexdigest()
        headers["X-Gitea-Signature"] = digest if mode == "valid" else "0" * 64
else:
    body = json.dumps(
        {
            "object_kind": "push",
            "ref": f"refs/heads/{branch}",
            "before": "a" * 40,
            "after": sha,
            "commits": [commit],
            "user_username": "gitlab-user",
            "project": {
                "path_with_namespace": "infinito/core",
                "default_branch": branch,
            },
        }
    ).encode()
    headers = {
        "X-Gitlab-Event": "Push Hook",
        "webhook-id": delivery,
        "X-Gitlab-Token": "plain-secret",
    }
    if mode != "none":
        stamp = str(int(time.time()))
        key = base64.b64decode(
            os.environ["GITLAB_SIGNING_TOKEN"].removeprefix("whsec_")
        )
        signature = base64.b64encode(
            hmac.new(
                key, f"{delivery}.{stamp}.".encode() + body, hashlib.sha256
            ).digest()
        ).decode()
        headers.update(
            {
                "webhook-timestamp": stamp,
                "webhook-signature": f"v1,{signature}"
                if mode == "valid"
                else "v1,AAAA",
            }
        )
request = urllib.request.Request(  # noqa: S310 - http:// URL of the receiver this test started
    f"{base}/{provider}",
    data=body,
    headers={"Content-Type": "application/json", **headers},
)
try:
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - same fixed receiver URL
        print(response.status)
except urllib.error.HTTPError as error:
    print(error.code)
