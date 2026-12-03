"""
Environment:
    GRANT:          "code" signs USERNAME in through the Keycloak login form
                    of CLIENT_ID with PKCE and prints the access token;
                    "password" asks the token endpoint for a password grant
                    and prints ``STATUS <code>`` and, on a refusal,
                    ``ERROR <OAuth error code>``.
    AUTHORIZE_URL:  Keycloak authorization endpoint of the realm.
    TOKEN_URL:      Keycloak token endpoint of the realm.
    CLIENT_ID:      client the token is requested for.
    REDIRECT_URI:   redirect URI registered on CLIENT_ID; never followed.
    USERNAME:       realm username.
    PASSWORD_B64:   base64 password of USERNAME.

Runs inside the broker because curl refuses to resolve the .onion Keycloak URL
of a Tor deployment.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

FORM_ACTION = re.compile(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"')
TIMEOUT = 60


class StopAtRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith(os.environ["REDIRECT_URI"]):
            raise urllib.error.HTTPError(newurl, code, msg, headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def form(fields):
    return urllib.parse.urlencode(fields).encode()


def password_grant(opener):
    try:
        with opener.open(
            os.environ["TOKEN_URL"],
            form(
                {
                    "grant_type": "password",
                    "client_id": os.environ["CLIENT_ID"],
                    "username": os.environ["USERNAME"],
                    "password": password(),
                }
            ),
            timeout=TIMEOUT,
        ) as response:
            print(f"STATUS {response.status}")
    except urllib.error.HTTPError as error:
        print(f"STATUS {error.code}")
        try:
            print(f"ERROR {json.loads(error.read()).get('error', '')}")
        except ValueError:
            print("ERROR")


def password():
    return base64.b64decode(os.environ["PASSWORD_B64"]).decode()


def code_grant(opener):
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    query = urllib.parse.urlencode(
        {
            "client_id": os.environ["CLIENT_ID"],
            "redirect_uri": os.environ["REDIRECT_URI"],
            "response_type": "code",
            "scope": "openid",
            "state": secrets.token_urlsafe(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    with opener.open(
        f"{os.environ['AUTHORIZE_URL']}?{query}", timeout=TIMEOUT
    ) as response:
        page = response.read().decode()
    action = FORM_ACTION.search(page)
    if action is None:
        sys.exit("the authorization endpoint served no login form")
    try:
        opener.open(
            html.unescape(action.group(1)),
            form({"username": os.environ["USERNAME"], "password": password()}),
            timeout=TIMEOUT,
        )
        sys.exit(f"{os.environ['USERNAME']} was not redirected with a code")
    except urllib.error.HTTPError as error:
        location = error.headers.get("Location") or ""
    code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get("code")
    if not code:
        sys.exit(f"{os.environ['USERNAME']} was redirected without a code")
    with opener.open(
        os.environ["TOKEN_URL"],
        form(
            {
                "grant_type": "authorization_code",
                "client_id": os.environ["CLIENT_ID"],
                "redirect_uri": os.environ["REDIRECT_URI"],
                "code": code[0],
                "code_verifier": verifier,
            }
        ),
        timeout=TIMEOUT,
    ) as response:
        print(json.loads(response.read())["access_token"])


opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), StopAtRedirect()
)
{"code": code_grant, "password": password_grant}[os.environ["GRANT"]](opener)
