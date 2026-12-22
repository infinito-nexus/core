# Part of Infinito.Nexus. See LICENSE file for full copyright and licensing details.

import json
import logging
import os

import werkzeug.urls
from odoo import http
from odoo.addons.auth_oauth.controllers.main import OAuthController, OAuthLogin
from odoo.addons.auth_oauth_https import oidc_code_flow
from odoo.http import STORED_SESSION_BYTES, request
from odoo.tools.misc import hmac

_logger = logging.getLogger(__name__)


def _base_url():
    """
    Returns:
        ``web.base.url`` with a trailing slash; the request's own root while the
        parameter is unset.
    """
    base_url = request.env["ir.config_parameter"].get_base_url()
    if base_url:
        if not base_url.endswith("/"):
            base_url += "/"
        return base_url
    return request.httprequest.url_root


def _redirect_uri():
    return _base_url().rstrip("/") + "/auth_oauth/signin"


def _session_verifier(nonce):
    """
    Args:
        nonce: one-time value of a sign-in, readable in its state.

    Returns:
        The PKCE verifier only this browser session derives from the nonce.
    """
    session_id = request.session.sid[:STORED_SESSION_BYTES]
    return hmac(request.env(su=True), "auth_oauth_https", (nonce, session_id))


def _is_realm(provider):
    return oidc_code_flow.serves(
        os.environ.get("ODOO_OIDC_ISSUER_URL"), provider["validation_endpoint"]
    )


class OAuthLoginHTTPS(OAuthLogin):
    def list_providers(self):
        """
        Returns:
            The enabled providers, each with the link that starts its sign-in: a
            code for the platform realm, a token for every other provider.
        """
        try:
            providers = (
                request.env["auth.oauth.provider"]
                .sudo()
                .search_read([("enabled", "=", True)])
            )
        except Exception:
            providers = []

        return_url = _redirect_uri()

        for provider in providers:
            state = self.get_state(provider)
            params = {
                "response_type": "token",
                "client_id": provider["client_id"],
                "redirect_uri": return_url,
                "scope": provider["scope"],
            }
            if _is_realm(provider):
                binding, code_request = oidc_code_flow.start(_session_verifier)
                state.update(binding)
                params.update(code_request)
            params["state"] = json.dumps(state)
            provider["auth_link"] = "{}?{}".format(
                provider["auth_endpoint"],
                werkzeug.urls.url_encode(params),
            )

        return providers

    def get_state(self, provider):
        """
        Args:
            provider: row of the provider the sign-in is for.

        Returns:
            The state the callback brings back, whose redirect ``r`` is an
            address below ``web.base.url``.
        """
        redirect = request.params.get("redirect") or "web"
        base_url = _base_url()

        if not redirect.startswith(("//", "http://", "https://")):
            redirect = "{}{}".format(
                base_url.rstrip("/") + "/",
                redirect.removeprefix("/"),
            )

        state = {
            "d": request.session.db,
            "p": provider["id"],
            "r": werkzeug.urls.url_quote_plus(redirect),
        }
        token = request.params.get("token")
        if token:
            state["t"] = token
        return state


class OAuthCodeFlow(OAuthController):
    def _realm_token(self, params):
        """
        Args:
            params: query parameters of the callback.

        Returns:
            The access token the realm issued to this client; None for another
            provider or database, which stock Odoo answers.
        """
        state = oidc_code_flow.read_state(params["state"])
        if state["d"] != request.db:
            return None
        provider = (
            request.env["auth.oauth.provider"]
            .sudo()
            .search([("id", "=", state["p"]), ("enabled", "=", True)])
        )
        if not provider:
            raise oidc_code_flow.CodeFlowError("the state names no enabled provider")
        if not _is_realm(provider):
            return None
        return oidc_code_flow.redeem(
            params,
            state,
            _session_verifier,
            {
                "token_url": os.environ["ODOO_OIDC_TOKEN_URL"],
                "client_id": provider.client_id,
                "client_secret": os.environ["ODOO_OIDC_CLIENT_SECRET"],
                "redirect_uri": _redirect_uri(),
            },
        )

    @http.route()
    def signin(self, **kw):
        if "state" not in kw:
            return super().signin(**kw)
        try:
            token = self._realm_token(kw)
        except oidc_code_flow.CodeFlowError as error:
            _logger.warning("OAuth2: sign-in refused, %s", error)
            refusal = request.redirect("/web/login?oauth_error=2", 303)
            refusal.autocorrect_location_header = False
            return refusal
        if token:
            kw = {"state": kw["state"], "access_token": token}
        return super().signin(**kw)
