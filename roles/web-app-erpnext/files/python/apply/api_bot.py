import json
import os

import frappe
from frappe.utils.password import remove_encrypted_password
from infinito_rbac.roles import ensure_roles

SITE_NAME = os.environ["SITE_NAME"]
API_BOT_ENABLED = {"true": True, "false": False}[os.environ["API_BOT_ENABLED"].lower()]
API_BOT_LOGIN = os.environ["API_BOT_LOGIN"]
API_BOT_EMAIL = os.environ["API_BOT_EMAIL"]
API_BOT_FIRSTNAME = os.environ["API_BOT_FIRSTNAME"]
API_BOT_LASTNAME = os.environ["API_BOT_LASTNAME"]
API_BOT_PASSWORD = os.environ["API_BOT_PASSWORD"]
API_BOT_EXTRA_ROLES = json.loads(os.environ["API_BOT_EXTRA_ROLES_JSON"])
API_KEY_SECRET = os.environ["API_KEY_SECRET"]
COUNTRY = os.environ["COUNTRY"]
CURRENCY = os.environ["CURRENCY"]
SERVER_SCRIPTS_ENABLED = {"true": True, "false": False}[
    os.environ["SERVER_SCRIPTS_ENABLED"].lower()
]
SCRIPT_MANAGER = "Script Manager"
SCHEDULER_OFF = "scheduler: off"

if not isinstance(API_BOT_EXTRA_ROLES, list) or not all(
    isinstance(role, str) for role in API_BOT_EXTRA_ROLES
):
    raise TypeError("API_BOT_EXTRA_ROLES_JSON is not a JSON list of role names")

API_KEY, API_SECRET = (
    API_KEY_SECRET[: len(API_KEY_SECRET) // 2],
    API_KEY_SECRET[len(API_KEY_SECRET) // 2 :],
)


def upsert_api_bot():
    if frappe.db.exists("User", API_BOT_EMAIL):
        user = frappe.get_doc("User", API_BOT_EMAIL)
    else:
        user = frappe.new_doc("User")
        user.email = API_BOT_EMAIL
    user.username = API_BOT_LOGIN
    user.first_name = API_BOT_FIRSTNAME
    user.last_name = API_BOT_LASTNAME
    user.send_welcome_email = 0
    user.enabled = 1
    user.user_type = "System User"
    user.new_password = API_BOT_PASSWORD
    user.api_key = API_KEY
    user.api_secret = API_SECRET
    user.flags.ignore_permissions = True
    user.flags.ignore_password_policy = True
    user.save()
    align_roles(user)


def retire_api_bot():
    if not frappe.db.exists("User", API_BOT_EMAIL):
        return
    user = frappe.get_doc("User", API_BOT_EMAIL)
    user.enabled = 0
    user.api_key = None
    user.role_profile_name = None
    user.set("role_profiles", [])
    user.set("roles", [])
    user.flags.ignore_permissions = True
    user.save()
    remove_encrypted_password("User", API_BOT_EMAIL, "api_secret")


def extra_roles():
    for line in ensure_roles(API_BOT_EXTRA_ROLES):
        print(line)
    return list(API_BOT_EXTRA_ROLES)


def align_roles(user):
    own = ["System Manager", *([SCRIPT_MANAGER] if SERVER_SCRIPTS_ENABLED else [])]
    granted = list(dict.fromkeys([*own, *extra_roles()]))
    revoked = [] if SERVER_SCRIPTS_ENABLED else [SCRIPT_MANAGER]
    stale = [row for row in user.roles if row.role in revoked]
    for row in stale:
        user.roles.remove(row)
    held = {row.role for row in user.roles}
    missing = [role for role in granted if role not in held]
    for role in missing:
        user.append("roles", {"role": role})
    if stale or missing:
        user.save()


def bypass_setup_wizard():
    frappe.db.set_default("setup_complete", "1")
    if frappe.db.exists("DocType", "System Settings"):
        ss = frappe.get_doc("System Settings")
        if not int(ss.setup_complete or 0):
            ss.enable_scheduler = 1
        ss.setup_complete = 1
        if not ss.language:
            ss.language = "en"
        if not ss.time_zone:
            ss.time_zone = "UTC"
        if not ss.country:
            ss.country = COUNTRY
        if not ss.currency:
            ss.currency = CURRENCY
        ss.flags.ignore_permissions = True
        ss.flags.ignore_mandatory = True
        ss.save()
        if not ss.enable_scheduler:
            print(SCHEDULER_OFF)

    if frappe.db.table_exists("Installed Application"):
        for app in frappe.get_all("Installed Application", pluck="name"):
            frappe.db.set_value("Installed Application", app, "is_setup_complete", 1)
    if frappe.db.get_default("desktop:home_page") == "setup-wizard":
        frappe.db.set_default("desktop:home_page", "")


frappe.init(site=SITE_NAME, sites_path="/home/frappe/frappe-bench/sites")
frappe.connect()
try:
    if API_BOT_ENABLED:
        upsert_api_bot()
    else:
        retire_api_bot()
    bypass_setup_wizard()
    frappe.db.commit()
    frappe.clear_cache()
finally:
    frappe.destroy()
