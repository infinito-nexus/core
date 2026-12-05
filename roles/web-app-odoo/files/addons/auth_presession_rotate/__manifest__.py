# nocheck: mirrored-unit-test - an Odoo addon manifest, a bare dict literal the registry reads; there is no behaviour to exercise
{  # noqa: B018  Odoo addon manifests are bare dict expressions at module level by design
    "name": "Pre-Session Rotation",
    "version": "1.0.0",
    "category": "Authentication",
    "summary": "Store the session of a successful password sign-in under a fresh id",
    "description": """
Pre-Session Rotation
====================

A password sign-in that still owes its second factor keeps the session id the
sign-in page handed out, so Odoo stores the pre-session under an id the browser
already sent with the assets of that page. On a file session store shared over
NFS by several replicas, a replica that answered such a request caches the
missing session file as absent and keeps it absent for up to the directory
attribute timeout, so the second-factor page lands there without the
pre-session and returns to /web/login.

This module rotates the session id on every successful password sign-in, as
Odoo already does once a sign-in completes, so the pre-session is born under an
id no replica has looked up. It is loaded through server_wide_modules.
    """,
    "author": "Infinito.Nexus",
    "website": "https://infinito.nexus",
    "depends": ["web"],
    "data": [],
    "installable": True,
    "auto_install": False,
    "application": False,
    "license": "Other proprietary",
}
