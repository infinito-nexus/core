"""Pull and merge request API stub for the throwaway receiver.

Answers every GET the way GitHub, Gitea (path prefix ``/gitea/``) or GitLab
(``/gitlab/``) answers the "pull requests of this commit" query: the merged
commit has one merged request into the default branch, every other commit has
none.

Args:
    argv[1]: the merged commit's SHA.
    argv[2]: the default branch.
    argv[3]: the port to listen on.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

MERGED, BRANCH, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])


class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        merged = MERGED in self.path
        if self.path.startswith("/gitea/"):
            answer = (
                {"number": 1, "merged": True, "base": {"ref": BRANCH}}
                if merged
                else {"number": 2, "merged": False, "base": {"ref": BRANCH}}
            )
        elif self.path.startswith("/gitlab/"):
            answer = (
                [{"iid": 1, "state": "merged", "target_branch": BRANCH}]
                if merged
                else []
            )
        else:
            answer = (
                [
                    {
                        "number": 1,
                        "merged_at": "2026-10-26T00:00:00Z",
                        "base": {"ref": BRANCH},
                    }
                ]
                if merged
                else []
            )
        body = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


HTTPServer(("0.0.0.0", PORT), Stub).serve_forever()  # noqa: S104 - reached only on the test's own Docker network
