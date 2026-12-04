from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

ALGORITHM = "RS256"
TOKEN_TYPE = "Bearer"  # noqa: S105 - the typ claim value, not a secret
LEEWAY_SECONDS = 30
JWKS_TTL_SECONDS = 300
KEYS_MAX_AGE_SECONDS = 3600
REFETCH_INTERVAL_SECONDS = 30
FETCH_TIMEOUT_SECONDS = 10
MIN_RSA_BITS = 2048
OWNER_CLAIM = "owner"
USERNAME_CLAIM = "preferred_username"
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
BEARER_ERROR = "invalid_token"
ENVIRONMENT_SUFFIXES = (
    "ISSUER",
    "JWKS_URL",
    "AUDIENCE",
    "AZP",
    "AGENTS",
    "ONION_SUFFIX",
)
BASE64URL = str.maketrans("-_", "+/")


class RefusedError(PermissionError):
    pass


class UnavailableError(RuntimeError):
    pass


def _segment(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    return base64.b64decode(padded.translate(BASE64URL), validate=True)


def _integer(value: str) -> int:
    return int.from_bytes(_segment(value), "big")


def rsa_sha256_valid(
    modulus: int, exponent: int, signature: bytes, message: bytes
) -> bool:
    """
    Args:
        modulus: the RSA public modulus ``n``.
        exponent: the RSA public exponent ``e``.
        signature: the raw signature bytes of the token.
        message: the signed ``<header>.<payload>`` bytes.

    Returns:
        Whether ``signature`` is the RSASSA-PKCS1-v1_5 SHA-256 signature of
        ``message`` under that key.
    """
    length = (modulus.bit_length() + 7) // 8
    padding = length - 3 - len(SHA256_DIGEST_INFO) - hashlib.sha256().digest_size
    if len(signature) != length or padding < 8:
        return False
    value = int.from_bytes(signature, "big")
    if value >= modulus:
        return False
    encoded = pow(value, exponent, modulus).to_bytes(length, "big")
    expected = (
        b"\x00\x01"
        + b"\xff" * padding
        + b"\x00"
        + SHA256_DIGEST_INFO
        + hashlib.sha256(message).digest()
    )
    return hmac.compare_digest(encoded, expected)


def signing_keys(jwks: Mapping[str, Any]) -> dict[str, tuple[int, int]]:
    """
    Args:
        jwks: the realm's JSON Web Key Set.

    Returns:
        ``kid`` to ``(n, e)`` of every RSA key meant for signatures; encryption
        keys, keys of another algorithm and moduli below ``MIN_RSA_BITS`` are
        left out.

    Raises:
        UnavailableError: the key set is not a JSON Web Key Set.
    """
    keys = {}
    try:
        for key in jwks.get("keys") or []:
            if key.get("kty") != "RSA" or key.get("use", "sig") != "sig":
                continue
            if key.get("alg", ALGORITHM) != ALGORITHM or not key.get("kid"):
                continue
            modulus = _integer(key["n"])
            if modulus.bit_length() < MIN_RSA_BITS:
                continue
            keys[str(key["kid"])] = (modulus, _integer(key["e"]))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise UnavailableError(f"malformed key set: {error!r}") from error
    return keys


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, f"redirect to {newurl} refused", headers, fp
        )


JWKS_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def transport_secured(url: str, onion_suffix: str) -> bool:
    """
    Args:
        url: a key set URL.
        onion_suffix: host suffix of the tor network, rendered from the
            network registry.

    Returns:
        Whether the URL may be fetched: ``https``, or plain ``http`` to a host
        carrying ``onion_suffix``.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return True
    return (
        parts.scheme == "http"
        and bool(onion_suffix)
        and (parts.hostname or "").endswith(onion_suffix)
    )


def fetch_jwks(
    url: str,
    opener: urllib.request.OpenerDirector = JWKS_OPENER,
    *,
    onion_suffix: str,
) -> dict:
    """
    Args:
        url: the realm's ``/protocol/openid-connect/certs`` endpoint.
        opener: performs the request.
        onion_suffix: host suffix of the tor network, see
            :func:`transport_secured`.

    Returns:
        The parsed key set.
    """
    if not transport_secured(url, onion_suffix):
        raise UnavailableError(f"key set URL {url} is neither https nor onion")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})  # noqa: S310 - scheme checked by transport_secured above
    try:
        with opener.open(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            return json.loads(response.read())
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        ValueError,
        OSError,
    ) as error:
        raise UnavailableError(f"key set unreadable at {url}: {error}") from error


class Verifier:
    """
    Args:
        issuer: the realm issuer every token MUST name in ``iss``.
        jwks_url: the realm's key set endpoint.
        audience: the value ``aud`` MUST contain.
        azp: the client ids a token MAY be issued to.
        agents: agent client id to the one account it MAY speak for.
        fetch: reads the key set from ``jwks_url``.
        clock: returns the current time in seconds.
    """

    def __init__(
        self,
        issuer: str,
        jwks_url: str,
        audience: str,
        azp: Iterable[str],
        agents: Mapping[str, str] | None = None,
        *,
        fetch: Callable[[str], Mapping[str, Any]],
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not issuer or not jwks_url or not audience:
            raise ValueError("issuer, key set URL and audience are all required")
        self.issuer = issuer
        self.jwks_url = jwks_url
        self.audience = audience
        self.azp = frozenset(azp)
        self.agents = dict(agents or {})
        if self.azp & set(self.agents):
            raise ValueError("a client is either a caller or an agent, never both")
        self._fetch = fetch
        self._clock = clock
        self._keys: dict[str, tuple[int, int]] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._lock = threading.Lock()

    def is_agent(self, client: str) -> bool:
        return client in self.agents

    def _claim_fetch(self, now: float) -> bool:
        with self._lock:
            if (
                self._attempted_at is not None
                and now - self._attempted_at < REFETCH_INTERVAL_SECONDS
            ):
                return False
            self._attempted_at = now
            return True

    def _refresh(self, now: float) -> None:
        try:
            keys = signing_keys(self._fetch(self.jwks_url))
        except UnavailableError:
            if self._fetched_at is None:
                raise
            return
        self._keys = keys
        self._fetched_at = now

    def _key(self, kid: str) -> tuple[int, int]:
        now = self._clock()
        stale = self._fetched_at is None or now - self._fetched_at >= JWKS_TTL_SECONDS
        if (stale or kid not in self._keys) and self._claim_fetch(now):
            self._refresh(now)
        if self._fetched_at is None:
            raise UnavailableError("key set not loaded yet")
        if now - self._fetched_at >= KEYS_MAX_AGE_SECONDS:
            raise UnavailableError("cached key set is older than its maximum age")
        key = self._keys.get(kid)
        if key is None:
            raise RefusedError(f"{BEARER_ERROR}: unknown key")
        return key

    def _decode(self, token: str) -> tuple[dict, dict, bytes, bytes]:
        parts = token.split(".")
        if len(parts) != 3:
            raise RefusedError(f"{BEARER_ERROR}: not a signed token")
        try:
            header = json.loads(_segment(parts[0]))
            claims = json.loads(_segment(parts[1]))
            signature = _segment(parts[2])
        except (ValueError, RecursionError) as error:
            raise RefusedError(f"{BEARER_ERROR}: undecodable") from error
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise RefusedError(f"{BEARER_ERROR}: undecodable")
        return header, claims, signature, f"{parts[0]}.{parts[1]}".encode()

    def _check_claims(self, claims: Mapping[str, Any]) -> None:
        now = self._clock()
        for name, holds in CLAIM_CHECKS.items():
            if not holds(self, claims, now):
                raise RefusedError(f"{BEARER_ERROR}: {name}")

    def verify(self, token: str) -> dict:
        """
        Args:
            token: the bearer the caller presented.

        Returns:
            The token's claims once the signature, issuer, audience, lifetime,
            type and client all hold.
        """
        header, claims, signature, signed = self._decode(token)
        if header.get("alg") != ALGORITHM:
            raise RefusedError(f"{BEARER_ERROR}: algorithm")
        modulus, exponent = self._key(str(header.get("kid") or ""))
        if not rsa_sha256_valid(modulus, exponent, signature, signed):
            raise RefusedError(f"{BEARER_ERROR}: signature")
        self._check_claims(claims)
        return claims


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def issuer_holds(verifier: Verifier, claims: Mapping[str, Any], _now: float) -> bool:
    return claims.get("iss") == verifier.issuer


def audience_holds(verifier: Verifier, claims: Mapping[str, Any], _now: float) -> bool:
    audience = claims.get("aud")
    audiences = [audience] if isinstance(audience, str) else audience
    return isinstance(audiences, list) and verifier.audience in audiences


def expiry_holds(_verifier: Verifier, claims: Mapping[str, Any], now: float) -> bool:
    expiry = claims.get("exp")
    return _is_number(expiry) and now <= expiry + LEEWAY_SECONDS


def not_before_holds(
    _verifier: Verifier, claims: Mapping[str, Any], now: float
) -> bool:
    if "nbf" not in claims:
        return True
    not_before = claims["nbf"]
    return _is_number(not_before) and now + LEEWAY_SECONDS >= not_before


def issued_at_holds(_verifier: Verifier, claims: Mapping[str, Any], now: float) -> bool:
    if "iat" not in claims:
        return True
    issued_at = claims["iat"]
    return _is_number(issued_at) and issued_at <= now + LEEWAY_SECONDS


def type_holds(_verifier: Verifier, claims: Mapping[str, Any], _now: float) -> bool:
    return claims.get("typ") == TOKEN_TYPE


def agent_binding_holds(account: str, claims: Mapping[str, Any]) -> bool:
    """
    Args:
        account: the one account the token's agent client may speak for.
        claims: claims of a token issued to an agent client.

    Returns:
        Whether ``account`` is the token's own ``preferred_username`` and the
        token names an ``owner``.
    """
    return (
        bool(account)
        and claims.get(USERNAME_CLAIM) == account
        and bool(str(claims.get(OWNER_CLAIM) or ""))
    )


def client_holds(verifier: Verifier, claims: Mapping[str, Any], _now: float) -> bool:
    client = str(claims.get("azp") or "")
    if verifier.is_agent(client):
        return agent_binding_holds(verifier.agents[client], claims)
    return client in verifier.azp


def holds_group(claims: Mapping[str, Any], group_path: str, groups_claim: str) -> bool:
    """
    Args:
        claims: verified token claims.
        group_path: Keycloak group path, e.g. ``/roles/web-app-gitea/mcp``.
        groups_claim: the claim carrying the caller's group paths.

    Returns:
        Whether the token lists ``group_path`` among its groups.
    """
    groups = claims.get(groups_claim)
    return isinstance(groups, list) and group_path in groups


CLAIM_CHECKS = {
    "issuer": issuer_holds,
    "audience": audience_holds,
    "expiry": expiry_holds,
    "not before": not_before_holds,
    "issued at": issued_at_holds,
    "type": type_holds,
    "client": client_holds,
}


def bearer(authorization: str) -> str:
    """
    Args:
        authorization: the ``Authorization`` header value, possibly empty.

    Returns:
        The token after ``Bearer ``, or an empty string.
    """
    prefix = f"{TOKEN_TYPE} "
    return authorization[len(prefix) :] if authorization.startswith(prefix) else ""


def from_environment(environ: Mapping[str, str], prefix: str) -> Verifier:
    """
    Args:
        environ: the process environment.
        prefix: ``ADAPTER_OIDC`` or ``BROKER_OIDC``; the variables
            ``<prefix>_ISSUER``, ``_JWKS_URL``, ``_AUDIENCE``, ``_AZP`` (a
            JSON list of client ids), ``_AGENTS`` (a JSON object of agent
            client id to account) and ``_ONION_SUFFIX`` (the tor host suffix,
            rendered from ``network_suffix``) configure the verifier.

    Returns:
        The configured verifier.
    """
    issuer, jwks_url, audience, azp, agents, onion_suffix = (
        environ[f"{prefix}_{suffix}"] for suffix in ENVIRONMENT_SUFFIXES
    )
    if not onion_suffix:
        raise ValueError(f"{prefix}_ONION_SUFFIX is empty")
    allowed = json.loads(azp)
    if not isinstance(allowed, list) or not all(isinstance(c, str) for c in allowed):
        raise ValueError(f"{prefix}_AZP is not a JSON list of client ids")
    accounts = json.loads(agents)
    if not isinstance(accounts, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v for k, v in accounts.items()
    ):
        raise ValueError(f"{prefix}_AGENTS is not a JSON object of client to account")
    return Verifier(
        issuer,
        jwks_url,
        audience,
        allowed,
        accounts,
        fetch=functools.partial(fetch_jwks, onion_suffix=onion_suffix),
    )
