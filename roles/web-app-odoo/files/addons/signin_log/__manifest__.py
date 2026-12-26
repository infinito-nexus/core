# nocheck: mirrored-unit-test - an Odoo addon manifest, a bare dict literal the registry reads; there is no behaviour to exercise
{  # noqa: B018  Odoo addon manifests are bare dict expressions at module level by design
    "name": "Sign-In Log",
    "version": "1.0.0",
    "category": "Authentication",
    "summary": "Write every refused sign-in as one log line a visitor cannot forge",
    "description": """
Sign-In Log
===========

Odoo writes the login a visitor typed into its log as it came: a line break in
it starts a line of its own, and a long one is split by the container runtime.
XML-RPC and JSON-RPC hide the request while they check a password, so those
lines carry no address, and a wrong password for a user id, a wrong API key, an
unknown passkey and a wrong master password leave no line at all.

This module

* writes every log record as one capped ASCII line, each value that holds a
  space, a quote or a control character in JSON quotes, and indents the lines
  of a traceback, so only Odoo itself starts a line with a time stamp;
* ends every record of a request with the address of the visitor;
* writes ``signin result=failed`` for the refused sign-ins Odoo leaves out.

It is loaded through server_wide_modules. ODOO_SIGNIN_LOG_LINE_MAX_BYTES caps
the message of a line, ODOO_SIGNIN_LOG_TRACEBACK_MAX_LINES the lines of a
traceback. Without them Odoo logs that it failed to load the server-wide module
and starts without it.
    """,
    "author": "Infinito.Nexus",
    "website": "https://infinito.nexus",
    "depends": ["base"],
    "data": [],
    "installable": True,
    "auto_install": False,
    "application": False,
    "post_load": "post_load",
    "license": "Other proprietary",
}
