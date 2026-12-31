from __future__ import annotations

import json
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

ROLE = PROJECT_ROOT / "roles/web-app-gitlab"
CONFIG = ROLE / "templates/config/gitlab.yml.j2"


def omniauth(sso: bool) -> dict:
    """
    Args:
        sso: value of both ``GITLAB_OIDC_ENABLED`` and ``GITLAB_LOGIN_SSO``.

    Returns:
        The ``omniauth`` section of the rendered gitlab.yml.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["to_json"] = json.dumps
    environment.filters["bool"] = bool
    rendered = environment.from_string(read_text(str(CONFIG))).render(
        GITLAB_HOSTNAME="gitlab.example.org",
        GITLAB_WEB_PORT=8080,
        GITLAB_TLS_ENABLED=True,
        GITLAB_EMAIL_ENABLED=False,
        GITLAB_OBJSTORE_ENABLED=False,
        GITLAB_OIDC_ENABLED=sso,
        GITLAB_LOGIN_SSO=sso,
        GITLAB_LOGIN_2FA=False,
        GITLAB_OIDC_LABEL="Keycloak",
        GITLAB_OIDC_ISSUER="https://auth.example.org/realms/main",
        GITLAB_OIDC_UID_FIELD="preferred_username",
        GITLAB_OIDC_CLIENT_ID="gitlab",
        GITLAB_OIDC_CLIENT_SECRET="",
        GITLAB_OIDC_REDIRECT_URI="https://gitlab.example.org/users/auth/openid_connect/callback",
        GITLAB_GITALY_TOKEN="",
        GITLAB_GITALY_SERVICE_NAME="gitaly",
        GITLAB_GITALY_PORT=8075,
        GITLAB_SSH_PORT=22,
        GITLAB_SIDEKIQ_HEALTH_PORT=8092,
        IS_KUBERNETES_MODE=False,
    )
    return load_yaml_str(rendered)["production"]["omniauth"]


class TestGitlabOidcAccountLinking(unittest.TestCase):
    def test_no_sso_login_links_an_account_by_email(self) -> None:
        self.assertIs(
            omniauth(sso=True)["auto_link_user"],
            False,
            "Gitlab::Auth::OAuth::User#find_user falls back to find_by_email when "
            "auto_link_user names the provider (gitlab v19.5.3-ee "
            "lib/gitlab/auth/o_auth/user.rb:83-93,163-168,318-324), so a Keycloak user "
            "who holds another account's address signs in as that account",
        )
        self.assertEqual(omniauth(sso=False), {"enabled": False})


if __name__ == "__main__":
    unittest.main()
