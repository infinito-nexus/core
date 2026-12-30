"""Converge RomM's accounts on the role groups of the directory.

Environment:
    RBAC_MEMBERS: JSON ``{role: [{username, email, name}]}`` of the roles
                  ``administrator``, ``editor`` and ``player``.
    ROMM_RBAC_PROTECTED: JSON list of usernames the run never changes.
"""

import asyncio
import json
import os
import sys
import types
import uuid
from collections import Counter


def plan(members):
    """Return the wanted accounts by address, and why a member gets none.

    Args:
        members: ``{role: [members]}``.
    """
    people = {}
    for role, group in members.items():
        for person in group:
            entry = people.setdefault(
                person["username"],
                {"email": (person["email"] or "").lower(), "roles": set()},
            )
            entry["roles"].add(role)
    shared = Counter(person["email"] for person in people.values())
    accounts, refused = {}, []
    for source, person in sorted(people.items()):
        email = person["email"]
        if not email:
            refused.append(f"{source} has no email address")
        elif shared[email] > 1:
            refused.append(f"{source} shares the email address with another member")
        else:
            accounts[email] = {"source": source, "roles": person["roles"]}
    return accounts, refused


def address_of(user):
    """Return the address of a RomM account in lower case, empty without one.

    Args:
        user: the RomM account.
    """
    return (user.email or "").lower()


def stem_of(app, account, email):
    """Return the username RomM derives for a member.

    Args:
        app: RomM's handlers and models, see ``main``.
        account: the wanted account of the member.
        email: the address of the member.
    """
    return app.sanitize(account["source"], fallback=email.split("@")[0]).lower()


def owners(app, stored, accounts):
    """Return ``{address: RomM account}`` of every member who has one.

    Args:
        app: RomM's handlers and models, see ``main``.
        stored: the RomM accounts.
        accounts: the wanted accounts of ``plan``.
    """
    held = {address_of(user): user for user in stored}
    found = {email: held[email] for email in accounts if email in held}
    left = {
        user.username.lower(): user
        for user in stored
        if address_of(user) not in accounts
    }
    for email, account in accounts.items():
        if email not in found:
            renamed = left.pop(stem_of(app, account, email), None)
            if renamed is not None:
                found[email] = renamed
    return found


def rights_of(app, account):
    """Return the RomM role and the permission group of a member.

    Args:
        app: RomM's handlers and models, see ``main``.
        account: the wanted account of the member.
    """
    roles = account["roles"]
    return (
        app.roles.ADMIN if "administrator" in roles else app.roles.USER,
        app.editor_group if "editor" in roles else None,
    )


def changes_of(app, user, email, account):
    """Return the fields of a stored account that differ from the wanted ones.

    Args:
        app: RomM's handlers and models, see ``main``.
        user: the RomM account.
        email: the address of its member, None when nobody owns it.
        account: the wanted account of that member, None when nobody owns it.
    """
    wanted = {"enabled": account is not None, "role": app.roles.USER}
    if account is not None:
        wanted["role"], group = rights_of(app, account)
        if group is not None or user.permission_group_id == app.editor_group:
            wanted["permission_group_id"] = group
    changes = {
        field: value for field, value in wanted.items() if getattr(user, field) != value
    }
    if user.has_password:
        changes["hashed_password"] = app.placeholder()
    if account is not None and address_of(user) != email:
        changes.update(email=email, oidc_issuer=None, oidc_sub=None)
    return changes


async def align(app, stored, address, accounts):
    """Change the stored accounts and return one line per changed one.

    Args:
        app: RomM's handlers and models, see ``main``.
        stored: the RomM accounts.
        address: ``{account id: address of its member}``.
        accounts: the wanted accounts of ``plan``.
    """
    lines = []
    for user in stored:
        email = address.get(user.id)
        changes = changes_of(app, user, email, accounts.get(email))
        if not changes:
            continue
        if changes.keys() & {"enabled", "role", "permission_group_id"}:
            app.permissions.replace_user_overrides(user.id, [])
        await app.auth.apply_user_update(
            user.id, changes, revoke_sessions_for=user.username
        )
        for token in app.tokens.get_token_ids_by_users([user.id]):
            app.tokens.delete_token(token)
        lines.append(f"CHANGED {user.username} {' '.join(sorted(changes))}")
    return lines


def create(app, missing, taken):
    """Create the missing accounts and return one line per account.

    Args:
        app: RomM's handlers and models, see ``main``.
        missing: the wanted accounts nobody holds yet.
        taken: usernames no new account may get, in lower case.
    """
    lines = []
    for email, account in missing.items():
        base = name = stem_of(app, account, email)
        number = 1
        while name in taken:
            number += 1
            name = f"{base}-{number}"
        taken.add(name)
        role, group = rights_of(app, account)
        app.users.add_user(
            app.user_model(
                username=name,
                hashed_password=app.placeholder(),
                email=email,
                role=role,
                enabled=True,
                permission_group_id=group,
            )
        )
        lines.append(f"CHANGED {name} created")
    return lines


async def converge(app, accounts, protected):
    """Return one line per account that was created or changed.

    Args:
        app: RomM's handlers and models, see ``main``.
        accounts: the wanted accounts of ``plan``.
        protected: usernames the run never changes.
    """
    everyone = app.users.get_users()
    protected = {name.lower() for name in protected}
    stored = [user for user in everyone if user.username.lower() not in protected]
    found = owners(app, stored, accounts)
    address = {user.id: email for email, user in found.items()}
    missing = {email: accounts[email] for email in accounts if email not in found}
    taken = protected | {user.username.lower() for user in everyone}
    lines = await align(app, stored, address, accounts)
    return lines + create(app, missing, taken)


def main(environ):
    """Converge every account, print the changes and fail when a member got none.

    Args:
        environ: the process environment.
    """
    from handler.auth.base_handler import auth_handler
    from handler.database import (
        db_client_token_handler,
        db_permission_handler,
        db_user_handler,
    )
    from models.permission import SystemGroupKey
    from models.user import Role, User
    from utils.validation import sanitize_username

    app = types.SimpleNamespace(
        auth=auth_handler,
        users=db_user_handler,
        tokens=db_client_token_handler,
        permissions=db_permission_handler,
        user_model=User,
        roles=Role,
        editor_group=db_permission_handler.get_system_group(SystemGroupKey.EDITOR).id,
        sanitize=sanitize_username,
        placeholder=lambda: str(uuid.uuid4()),
    )
    accounts, refused = plan(json.loads(environ["RBAC_MEMBERS"]))
    lines = asyncio.run(
        converge(app, accounts, json.loads(environ["ROMM_RBAC_PROTECTED"]))
    )
    print("\n".join(lines) if lines else "UNCHANGED")
    if refused:
        sys.exit("no RomM account: " + "; ".join(refused))


if __name__ == "__main__":
    main(os.environ)
