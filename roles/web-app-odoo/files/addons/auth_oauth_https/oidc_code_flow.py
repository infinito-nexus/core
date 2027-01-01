import base64
import hashlib
import json
import secrets
from hmac import compare_digest

import requests

TOKEN_REQUEST_TIMEOUT_SECONDS = 10


class CodeFlowError(Exception):
    pass


def serves(issuer, validation_endpoint):
    """
    Args:
        issuer: issuer URL of the platform realm, None while SSO is off.
        validation_endpoint: userinfo URL of an OAuth provider row.

    Returns:
        Whether the provider is that realm.
    """
    return bool(issuer) and str(validation_endpoint).startswith(
        issuer.rstrip("/") + "/"
    )


def _challenge(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def start(derive_verifier):
    """
    Args:
        derive_verifier: maps a nonce to the PKCE verifier only this session derives.

    Returns:
        ``(binding, query)``: the entries the state brings back and the
        parameters of the authorization request.
    """
    nonce = secrets.token_urlsafe(32)
    challenge = _challenge(derive_verifier(nonce))
    return (
        {"n": nonce, "b": challenge},
        {
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )


def read_state(raw_state):
    """
    Args:
        raw_state: state parameter of the callback, which anyone can send.

    Returns:
        The state, whose provider id ``p`` is an integer and whose database
        ``d`` is a name.
    """
    try:
        state = json.loads(raw_state)
    except ValueError:
        raise CodeFlowError("the state is not JSON") from None
    if not isinstance(state, dict) or type(state.get("p")) is not int:
        raise CodeFlowError("the state names no provider")
    if not isinstance(state.get("d"), str) or not state["d"]:
        raise CodeFlowError("the state names no database")
    return state


def _session_verifier(state, derive_verifier):
    nonce, bound = state.get("n"), state.get("b")
    if not isinstance(nonce, str) or not isinstance(bound, str):
        raise CodeFlowError("the state is bound to no session")
    verifier = derive_verifier(nonce)
    if not compare_digest(
        _challenge(verifier).encode(), bound.encode(errors="replace")
    ):
        raise CodeFlowError("the state belongs to another session")
    return verifier


def redeem(params, state, derive_verifier, client):
    """
    Args:
        params: query parameters of the callback.
        state: what read_state returned for them.
        derive_verifier: as for start.
        client: dict with token_url, client_id, client_secret and redirect_uri.

    Returns:
        The access token issued to this client for the code of the callback.
    """
    if "access_token" in params:
        raise CodeFlowError("the callback carries a token instead of a code")
    verifier = _session_verifier(state, derive_verifier)
    if not params.get("code"):
        raise CodeFlowError(f"the realm sent no code: {params.get('error')!r:.80}")
    try:
        response = requests.post(
            client["token_url"],
            data={
                "grant_type": "authorization_code",
                "code": params["code"],
                "redirect_uri": client["redirect_uri"],
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "code_verifier": verifier,
            },
            timeout=TOKEN_REQUEST_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        answer = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError) as error:
        raise CodeFlowError(
            f"the token endpoint failed: {type(error).__name__}"
        ) from None
    token = answer.get("access_token") if isinstance(answer, dict) else None
    if not token:
        raise CodeFlowError(
            f"the token endpoint gave no token, status {response.status_code}"
        )
    return token
