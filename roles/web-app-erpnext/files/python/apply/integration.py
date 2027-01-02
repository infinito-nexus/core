"""Give another application its own account, role and fields in ERPNext.

Env:
    SITE_NAME: the Frappe site.
    ERPNEXT_INTEGRATION: JSON, the order::

        {"account": {"username", "email", "firstname", "lastname", "password"},
         "token": "<api key and api secret, one after the other in equal halves>",
         "role": {"name": "<role>", "rights": {"<doctype>": ["read", ...]}},
         "only": {"<doctype>": ["<the only records of it the account reaches>"]},
         "fields": {"<doctype>": [{"fieldname", "label", "fieldtype", ...}]}}

Output:
    One line of JSON, ``{"changed": bool}``.
"""

import json
import os

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.permissions import (
    add_permission,
    get_rights,
    update_permission_property,
)
from frappe.utils.password import check_password
from infinito_rbac.roles import ensure_roles


def ensure_fields(fields):
    """Args:
        fields: the custom fields by doctype.

    Returns:
        Whether the site lacked one or held one with other values.
    """
    stale = [
        field["fieldname"]
        for doctype, wanted in fields.items()
        for field in wanted
        if frappe.db.get_value(
            "Custom Field",
            {"dt": doctype, "fieldname": field["fieldname"]},
            list(field),
            as_dict=True,
        )
        != field
    ]
    if stale:
        create_custom_fields(fields)
    return bool(stale)


def ensure_rights(role, rights):
    """Args:
        role: the role's name.
        rights: the rights the role holds, by doctype; every other one is off.

    Returns:
        Whether a right moved.
    """
    changed = False
    for doctype, granted in rights.items():
        rule = {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0}
        if not frappe.db.get_value("Custom DocPerm", rule, "name"):
            add_permission(doctype, role, 0, granted[0])
            changed = True
        names = [name for name in get_rights() if name != "select"]
        held = frappe.db.get_value("Custom DocPerm", rule, names, as_dict=True)
        for name in names:
            wanted = int(name in granted)
            if int(held[name] or 0) != wanted:
                update_permission_property(doctype, role, 0, name, wanted)
                changed = True
    return changed


def ensure_only(email, only):
    """Args:
        email: the account's address.
        only: names of the records the account reaches, by doctype; a record may
            still be missing. Doctypes that are not named stay as they are.

    Returns:
        Whether a limit moved.
    """
    changed = False
    for doctype, names in only.items():
        limit = {
            "user": email,
            "allow": doctype,
            "applicable_for": doctype,
            "apply_to_all_doctypes": 0,
        }
        held = {
            row["for_value"]: row["name"]
            for row in frappe.get_all(
                "User Permission", filters=limit, fields=["name", "for_value"]
            )
        }
        for name in set(names) - set(held):
            permission = frappe.new_doc("User Permission")
            permission.update({**limit, "for_value": name})
            permission.flags.ignore_links = True
            permission.insert(ignore_permissions=True)
            changed = True
        for name in set(held) - set(names):
            frappe.delete_doc("User Permission", held[name], ignore_permissions=True)
            changed = True
    return changed


def opens(user, account, token):
    """Args:
        user: the ``User`` document of the account.
        account: the address and the password of the account.
        token: its API key and API secret in equal halves.

    Returns:
        Whether the token or the password opens the account.
    """
    secret = user.get_password("api_secret", raise_exception=False)
    if secret and f"{user.get('api_key')}{secret}" == token:
        return True
    try:
        check_password(account["email"], account["password"])
    except frappe.AuthenticationError:
        return False
    return True


def refuse_person(account, token, role):
    """Args:
        account: the address and the password of the account.
        token: its API key and API secret in equal halves.
        role: the role only the sync gives. An account that holds it and no
            other one is known after a rotation of the token and the password.

    Raises:
        SystemExit: somebody else holds the account.
    """
    email = account["email"]
    if not frappe.db.exists("User", email):
        return
    user = frappe.get_doc("User", email)
    if [row.role for row in user.get("roles")] == [role]:
        return
    if not opens(user, account, token):
        raise SystemExit(
            f"the account {email} belongs to a person: neither the token nor the "
            "password of the sync opens it, and it holds not only the role of the sync"
        )


def ensure_account(account, token, role):
    """Args:
        account: the names, the address and the password of the account.
        token: its API key and API secret in equal halves.
        role: the only role it holds.

    Returns:
        Whether the account was new or held another value.
    """
    half = len(token) // 2
    email = account["email"]
    values = {
        "username": account["username"],
        "first_name": account["firstname"],
        "last_name": account["lastname"],
        "enabled": 1,
        "user_type": "System User",
        "api_key": token[:half],
    }
    if frappe.db.exists("User", email):
        user = frappe.get_doc("User", email)
        secret = user.get_password("api_secret", raise_exception=False)
        same = all(user.get(name) == value for name, value in values.items())
        if (
            same
            and secret == token[half:]
            and [row.role for row in user.get("roles")] == [role]
        ):
            return False
        if not opens(user, account, token):
            user.new_password = account["password"]
    else:
        user = frappe.new_doc("User")
        user.email = email
        user.send_welcome_email = 0
        user.new_password = account["password"]
    user.update(values)
    user.api_secret = token[half:]
    user.set("roles", [])
    user.append("roles", {"role": role})
    user.flags.ignore_permissions = True
    user.flags.ignore_password_policy = True
    user.flags.no_welcome_mail = True
    user.save()
    return True


order = json.loads(os.environ["ERPNEXT_INTEGRATION"])
role = order["role"]
frappe.init(site=os.environ["SITE_NAME"], sites_path="/home/frappe/frappe-bench/sites")
frappe.connect()
try:
    refuse_person(order["account"], order["token"], role["name"])
    changed = [
        ensure_fields(order["fields"]),
        bool(ensure_roles([role["name"]])),
        ensure_rights(role["name"], role["rights"]),
        ensure_account(order["account"], order["token"], role["name"]),
        ensure_only(order["account"]["email"], order["only"]),
    ]
    frappe.db.commit()
    if any(changed):
        frappe.clear_cache()
finally:
    frappe.destroy()
print(json.dumps({"changed": any(changed)}))
