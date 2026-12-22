from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.criteria.readme import (
    NO_SSO_BANNER,
    README,
    declares_no_sso,
)
from utils.roles.lifecycle_evidence.criteria.services import load_services
from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion, role_file
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from pathlib import Path

OIDC_PROVIDER = "web-app-keycloak"
LDAP_PROVIDER = "svc-db-openldap"
OIDC_FLAVORS = frozenset({"oidc", "oauth2"})


def _on_by_default(entry: object, provider: str) -> bool:
    if not isinstance(entry, dict):
        return False
    enabled = entry.get("enabled")
    return enabled is True or (isinstance(enabled, str) and provider in enabled)


def sso_criterion(role_dir: Path) -> Criterion:
    """Args:
        role_dir: the role directory.

    Returns:
        The ``sso`` criterion: met by an ``sso`` entry whose ``flavor`` is
        ``oidc`` or ``oauth2`` and which is on by default against Keycloak, else by an ``ldap`` entry bound
        to OpenLDAP by default, else by the README banner stating that upstream
        ships neither adapter.
    """
    services = load_services(role_dir)
    meta = (role_file(role_dir, ROLE_FILE_META_SERVICES),)
    sso = services.get("sso")
    flavor = sso.get("flavor") if isinstance(sso, dict) else None
    if _on_by_default(sso, OIDC_PROVIDER) and flavor in OIDC_FLAVORS:
        return Criterion(
            "sso", MET, f"OIDC ({flavor}) against {OIDC_PROVIDER} by default", meta
        )
    if _on_by_default(services.get("ldap"), LDAP_PROVIDER):
        return Criterion("sso", MET, f"LDAP against {LDAP_PROVIDER} by default", meta)
    if declares_no_sso(role_dir):
        return Criterion(
            "sso",
            MET,
            f"README documents with '{NO_SSO_BANNER}' that upstream ships neither "
            "adapter",
            (role_file(role_dir, README),),
        )
    return Criterion(
        "sso",
        FAILED,
        f"neither OIDC against {OIDC_PROVIDER} nor LDAP against {LDAP_PROVIDER} "
        f"is on by default, and the README lacks '{NO_SSO_BANNER}'",
        meta,
    )
