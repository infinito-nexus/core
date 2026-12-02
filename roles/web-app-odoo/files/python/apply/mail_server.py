"""Env (from the container):
    ODOO_SMTP_ENABLED     ``true`` keeps the record, ``false`` removes it
    ODOO_SMTP_HOST        SMTP host
    ODOO_SMTP_PORT        SMTP port
    ODOO_SMTP_ENCRYPTION  ``none``, ``starttls`` or ``ssl``
    ODOO_SMTP_USER        login, empty without SMTP AUTH

Globals (prepended to the script on stdin):
    SMTP_PASSWORD_B64     base64 password, empty without SMTP AUTH

Prints ``MAIL_SERVER_CHANGED`` or ``MAIL_SERVER_UNCHANGED``.
"""

import base64
import os

NAME = "infinito.mail_server"

SHELL = globals()
env = SHELL["env"]
SMTP_PASSWORD = base64.b64decode(SHELL["SMTP_PASSWORD_B64"]).decode()
servers = env["ir.mail_server"].sudo().with_context(active_test=False)
record = servers.search([("name", "=", NAME)], limit=1)
wanted = {
    "name": NAME,
    "active": True,
    "sequence": 1,
    "from_filter": False,
    "smtp_host": os.environ["ODOO_SMTP_HOST"],
    "smtp_port": int(os.environ["ODOO_SMTP_PORT"]),
    "smtp_encryption": os.environ["ODOO_SMTP_ENCRYPTION"],
    "smtp_authentication": "login",
    "smtp_user": os.environ["ODOO_SMTP_USER"] or False,
    "smtp_pass": SMTP_PASSWORD or False,
}

changed = True
if os.environ["ODOO_SMTP_ENABLED"] != "true":
    if record:
        record.unlink()
    else:
        changed = False
elif not record:
    servers.create(wanted)
elif any(record[field] != value for field, value in wanted.items()):
    record.write(wanted)
else:
    changed = False

if changed:
    env.cr.commit()
    print("MAIL_SERVER_CHANGED")
else:
    print("MAIL_SERVER_UNCHANGED")
