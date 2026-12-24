import base64
import hashlib
import re

from ansible.errors import AnsibleFilterError

from utils.csp.tokens import dedup_preserve, sort_tokens
from utils.csp.vhost_hashes import register_snippet, vhost_snippets
from utils.domains.primary_domain import get_domain
from utils.networks.reachability import TOR, network, network_of
from utils.roles.applications.config import get
from utils.tls.common import (
    align_domain_to_consumer,
    issuer_applications,
    iter_domains,
    resolve_enabled,
)

_PLAINTEXT = {"https": "http", "wss": "ws"}
_TLS_SCHEME = re.compile(r"^(https|wss)(?=://)")
_URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://")


def _aligned_url(applications, domains, application_id, target_id, protocol, vhost):
    """Provider URL for CSP tokens, aligned to the vhost the header belongs to.

    Args:
        applications: merged applications tree.
        domains: the host's merged domain map.
        application_id: the consuming application.
        target_id: the provider application.
        protocol: scheme a provider on a TLS network answers on.
        vhost: the vhost the header is rendered for; empty aligns to the
            consumer's primary domain.

    Returns:
        ``<scheme>://<host>`` with the host in the vhost's network and the
        scheme of that host, so the token matches what the page loads.
    """
    domain = align_domain_to_consumer(
        domains,
        target_id,
        get_domain(domains, target_id),
        consumer=application_id,
        variables={"domain": vhost} if vhost else None,
    )
    enabled = resolve_enabled(
        (applications or {}).get(target_id) or {},
        protocol == "https",
        primary_domain=domain,
    )
    return f"{'https' if enabled else 'http'}://{domain}"


class FilterModule:
    """
    Jinja filters for building a robust, CSP3-aware Content-Security-Policy header.
    Safari/CSP2 compatibility is ensured by merging the -elem/-attr variants into the base
    directives (style-src, script-src). We intentionally do NOT mirror back into -elem/-attr
    to allow true CSP3 granularity on modern browsers.
    """

    def filters(self):
        return {
            "build_csp_header": self.build_csp_header,
            "add_csp_hash": self.add_csp_hash,
            "csp_hash": self.get_csp_hash,
        }

    add_csp_hash = staticmethod(register_snippet)

    # -------------------------------
    # Helpers
    # -------------------------------

    @staticmethod
    def is_feature_enabled(
        applications: dict, feature: str, application_id: str
    ) -> bool:
        """
        Returns True if the docker service flag is enabled for this application.

        New flag layout (examples):
          - services.matomo.enabled
          - services.dashboard.enabled
          - services.simpleicons.enabled
          - services.api.enabled
          - services.logout.enabled
          - services.hcaptcha.enabled
          - services.recaptcha.enabled
        """
        return get(
            applications,
            application_id,
            f"services.{feature}.enabled",
            False,
            False,
        )

    @staticmethod
    def get_csp_whitelist(applications, application_id, directive):
        """
        Returns a list of additional whitelist entries for a given directive.
        Accepts both scalar and list in config; always returns a list.
        """
        wl = get(applications, application_id, "csp.whitelist." + directive, False, [])
        if isinstance(wl, list):
            return wl
        if wl:
            return [wl]
        return []

    @staticmethod
    def get_csp_flags(applications, application_id, directive):
        """
        Returns CSP flag tokens (e.g., "'unsafe-eval'", "'unsafe-inline'") for a directive,
        merging sane defaults with app config.

        Defaults:
          - For styles we enable 'unsafe-inline' by default (style-src, style-src-elem, style-src-attr),
            because many apps rely on inline styles / style attributes.
          - For scripts we do NOT enable 'unsafe-inline' by default.
        """
        default_flags = {}
        if directive in ("style-src", "style-src-elem", "style-src-attr"):
            default_flags = {"unsafe-inline": True}

        configured = get(
            applications, application_id, "csp.flags." + directive, False, {}
        )

        merged = {**default_flags, **configured}

        tokens = []
        for flag_name, enabled in merged.items():
            if enabled:
                tokens.append(f"'{flag_name}'")
        return tokens

    @staticmethod
    def allows_any_image(applications, application_id):
        """Returns whether the role keeps ``img-src * data: blob:``, the default."""
        key = "csp.flags.img-src"
        flags = get(applications, application_id, key, False, {"any-origin": True})
        if list(flags) != ["any-origin"] or not isinstance(flags["any-origin"], bool):
            raise AnsibleFilterError(
                f"{application_id}: {key} takes only any-origin with true or false, "
                f"not {flags}"
            )
        return flags["any-origin"]

    @staticmethod
    def get_csp_inline_content(applications, application_id, directive):
        """
        Returns inline script/style snippets to hash for a given directive.
        Accepts both scalar and list in config; always returns a list.
        """
        snippets = get(
            applications, application_id, "csp.hashes." + directive, False, []
        )
        if isinstance(snippets, list):
            return snippets
        if snippets:
            return [snippets]
        return []

    @staticmethod
    def get_csp_hash(content):
        """
        Computes the SHA256 hash of the given inline content and returns
        a CSP token like "'sha256-<base64>'".
        """
        try:
            digest = hashlib.sha256(content.encode("utf-8")).digest()
            b64 = base64.b64encode(digest).decode("utf-8")
        except Exception as exc:
            raise AnsibleFilterError(f"get_csp_hash failed: {exc}") from exc
        return f"'sha256-{b64}'"

    @staticmethod
    def get_extra_values(extra_mapping, directive):
        values = (extra_mapping or {}).get(directive, [])
        if isinstance(values, list):
            return values
        if values:
            return [values]
        return []

    # -------------------------------
    # Main builder
    # -------------------------------

    def build_csp_header(
        self,
        applications,
        application_id,
        domains,
        web_protocol,
        extra_whitelist=None,
        extra_hashes_by_vhost=None,
        domain_primary=None,
        vhost_domain=None,
    ):
        """
        Builds the Content-Security-Policy header value dynamically based on application settings.

        Args:
            applications: merged applications tree.
            application_id: the application the header protects.
            domains: the host's merged domain map.
            web_protocol: scheme providers on a TLS network answer on.
            extra_whitelist: extra sources per directive.
            extra_hashes_by_vhost: ``webserver_csp_hashes_extra_by_vhost``;
                only the inline snippets of ``vhost_domain`` are hashed, none
                when no injection pass opened it.
            domain_primary: the node's ``DOMAIN_PRIMARY``.
            vhost_domain: the vhost the header is rendered for. Provider
                sources follow its network; on a tor vhost, whitelist sources
                under ``domain_primary`` move to the node onion. The SSO
                issuer keeps its one URL, and on its clearnet vhost its
                frame-ancestors also admit those sources on the node onion,
                because pages of every network embed it.

        Key points:
          - CSP3-aware: supports base/elem/attr for styles and scripts.
          - Safari/CSP2 fallback: base directives (style-src, script-src) always include
            the union of their -elem/-attr variants.
          - We do NOT mirror back into -elem/-attr; finer CSP3 rules remain effective
            on modern browsers if you choose to use them.
          - If the app explicitly disables a token on the *base* (e.g. style-src.unsafe-inline: false),
            that token is removed from the merged base even if present in elem/attr.
          - Inline hashes are added ONLY if that directive does NOT include 'unsafe-inline'.
          - Whitelists/flags/hashes read from:
              csp.whitelist.<directive>
              csp.flags.<directive>
              csp.hashes.<directive>
          - “Smart defaults”:
              * internal CDN for style/script elem and connect
              * Matomo endpoints (if services.matomo.enabled) for script-elem/connect
              * Simpleicons service (if services.simpleicons.enabled) for connect
              * img-src stays `* data: blob:` until the role sets
                csp.flags.img-src.any-origin to false; then it holds the
                whitelist, the extras and the origins of the enabled design,
                Matomo, Simpleicons and mirror services
              * API service (if services.api.enabled) for connect
              * reCAPTCHA (if services.recaptcha.enabled) for script-elem/frame-src
              * hCaptcha (if services.hcaptcha.enabled) for script-elem/frame-src
              * frame-ancestors extended for dashboard/logout/keycloak if enabled
        """
        extra_hashes = vhost_snippets(extra_hashes_by_vhost, vhost_domain)
        try:
            extra_whitelist = extra_whitelist or {}
            directives = [
                "default-src",
                "connect-src",
                "frame-ancestors",
                "frame-src",
                "script-src",
                "script-src-elem",
                "script-src-attr",
                "style-src",
                "style-src-elem",
                "style-src-attr",
                "font-src",
                "worker-src",
                "manifest-src",
                "media-src",
            ]
            narrow_images = not self.allows_any_image(applications, application_id)
            if narrow_images:
                directives.append("img-src")

            tokens_by_dir = {}
            explicit_flags_by_dir = {}

            def provider(target_id):
                return _aligned_url(
                    applications,
                    domains,
                    application_id,
                    target_id,
                    web_protocol,
                    vhost_domain,
                )

            for directive in directives:
                explicit_flags = get(
                    applications,
                    application_id,
                    "csp.flags." + directive,
                    False,
                    {},
                )
                explicit_flags_by_dir[directive] = explicit_flags

                tokens = ["'self'"]

                flags = self.get_csp_flags(applications, application_id, directive)
                tokens += flags

                if directive in (
                    "script-src-elem",
                    "connect-src",
                    "style-src-elem",
                    "style-src",
                ):
                    tokens.append(provider("web-svc-cdn"))

                if directive == "img-src" and self.is_feature_enabled(
                    applications, "design", application_id
                ):
                    tokens.append(provider("web-svc-cdn"))

                if directive in (
                    "script-src-elem",
                    "style-src-elem",
                    "style-src",
                    "connect-src",
                    "font-src",
                    "media-src",
                    "img-src",
                ) and self.is_feature_enabled(applications, "tor", application_id):
                    tokens.append(provider("web-svc-mirror"))

                if directive in (
                    "script-src-elem",
                    "connect-src",
                    "img-src",
                ) and self.is_feature_enabled(applications, "matomo", application_id):
                    tokens.append(provider("web-app-matomo"))

                if directive in (
                    "connect-src",
                    "img-src",
                ) and self.is_feature_enabled(
                    applications, "simpleicons", application_id
                ):
                    tokens.append(provider("web-svc-simpleicons"))

                if directive == "connect-src" and self.is_feature_enabled(
                    applications, "api", application_id
                ):
                    tokens.append(
                        _aligned_url(
                            applications,
                            domains,
                            application_id,
                            "web-svc-api",
                            web_protocol,
                            vhost_domain,
                        )
                    )

                if self.is_feature_enabled(
                    applications, "recaptcha", application_id
                ) and directive in ("script-src-elem", "frame-src"):
                    tokens.append("https://www.gstatic.com")  # nocheck: url
                    tokens.append("https://www.google.com")

                if self.is_feature_enabled(applications, "hcaptcha", application_id):
                    if directive == "script-src-elem":
                        tokens.append("https://www.hcaptcha.com")
                        tokens.append("https://js.hcaptcha.com")
                    if directive == "frame-src":
                        tokens.append("https://newassets.hcaptcha.com/")

                if directive == "frame-ancestors":
                    if self.is_feature_enabled(
                        applications, "dashboard", application_id
                    ):
                        tokens.append(
                            align_domain_to_consumer(
                                domains,
                                "web-app-dashboard",
                                get_domain(domains, "web-app-dashboard"),
                                consumer=application_id,
                                variables={"domain": vhost_domain}
                                if vhost_domain
                                else None,
                            )
                        )
                    if self.is_feature_enabled(applications, "logout", application_id):
                        tokens.append(provider("web-svc-logout"))
                        tokens.append(provider("web-app-keycloak"))

                if (
                    directive in ("script-src-attr", "script-src-elem")
                    and self.is_feature_enabled(applications, "logout", application_id)
                    and explicit_flags.get("unsafe-inline") is not False
                ):
                    tokens.append("'unsafe-inline'")

                tokens += self.get_csp_whitelist(
                    applications, application_id, directive
                )
                tokens += self.get_extra_values(extra_whitelist, directive)

                if "'unsafe-inline'" not in tokens:
                    for snippet in self.get_csp_inline_content(
                        applications, application_id, directive
                    ):
                        tokens.append(self.get_csp_hash(snippet))
                    for snippet in self.get_extra_values(extra_hashes, directive):
                        tokens.append(self.get_csp_hash(snippet))

                tokens_by_dir[directive] = dedup_preserve(tokens)

            # ----------------------------------------------------------
            # CSP3 families → ensure CSP2 fallback (Safari-safe)
            # Merge style/script families so base contains union of elem/attr.
            # Respect explicit disables on the base (e.g. unsafe-inline=False).
            # Do NOT mirror back into elem/attr (keep granularity).
            # ----------------------------------------------------------
            def _strip_if_disabled(unioned_tokens, explicit_flags, name):
                """
                Remove a token (e.g. 'unsafe-inline') from the unioned token list
                if it is explicitly disabled in the base directive flags.
                """
                if (
                    isinstance(explicit_flags, dict)
                    and explicit_flags.get(name) is False
                ):
                    tok = f"'{name}'"
                    return [t for t in unioned_tokens if t != tok]
                return unioned_tokens

            def merge_family(base_key, elem_key, attr_key):
                base = tokens_by_dir.get(base_key, [])
                elem = tokens_by_dir.get(elem_key, [])
                attr = tokens_by_dir.get(attr_key, [])
                union = dedup_preserve(base + elem + attr)

                explicit_base = explicit_flags_by_dir.get(base_key, {})
                for flag_name in ("unsafe-inline", "unsafe-eval"):
                    union = _strip_if_disabled(union, explicit_base, flag_name)

                tokens_by_dir[base_key] = union

            merge_family("style-src", "style-src-elem", "style-src-attr")
            merge_family("script-src", "script-src-elem", "script-src-attr")

            _tor_provider = (applications or {}).get(network(TOR).provider)
            node = ""
            if isinstance(_tor_provider, dict):
                node = ((_tor_provider.get("services") or {}).get("tor") or {}).get(
                    "node"
                ) or ""
            served_on = network_of(
                vhost_domain or next(iter_domains(domains.get(application_id)), "")
            )

            issuer_hosts = {
                get_domain(domains, app)
                for app in issuer_applications()
                if app in (domains or {})
            }

            def translatable(token):
                host = _URL_SCHEME.sub("", token).split("/", 1)[0]
                return domain_primary in token and host not in issuer_hosts

            def to_node(token):
                return _TLS_SCHEME.sub(
                    lambda m: _PLAINTEXT[m.group(1)],
                    token.replace(domain_primary, node),
                )

            def to_node_page(token):
                source = to_node(token)
                return source if _URL_SCHEME.match(source) else f"http://{source}"

            if node and domain_primary and served_on == TOR:
                for directive in list(tokens_by_dir.keys()):
                    tokens_by_dir[directive] = dedup_preserve(
                        [
                            to_node(t) if translatable(t) else t
                            for t in tokens_by_dir[directive]
                        ]
                    )
            elif node and domain_primary and application_id in issuer_applications():
                ancestors = tokens_by_dir["frame-ancestors"]
                tokens_by_dir["frame-ancestors"] = dedup_preserve(
                    ancestors + [to_node_page(t) for t in ancestors if translatable(t)]
                )

            for directive, toks in list(tokens_by_dir.items()):
                tokens_by_dir[directive] = sort_tokens(toks)

            parts = []
            parts.extend(
                f"{directive} {' '.join(tokens_by_dir[directive])};"
                for directive in directives
                if directive in tokens_by_dir
            )

            if not narrow_images:
                parts.append("img-src * data: blob:;")

            return " ".join(parts)

        except Exception as exc:
            raise AnsibleFilterError(f"build_csp_header failed: {exc}") from exc
