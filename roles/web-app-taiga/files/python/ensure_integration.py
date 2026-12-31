"""Give another application an account of its own in the named projects.

Env:
    TAIGA_INTEGRATION  JSON object with
        account      ``{username, email, full_name}`` of the account, never an administrator
        application  ``{id, name, next_url}`` the token is shown under
        token        the application token the account signs in with
        role         ``{slug, name, permissions}`` of the account in every project
        projects     ``{name, public}`` by the slug of the project, both optional;
                     a missing project is made when it has a name, private unless
                     public says otherwise; the account leaves every other project
        owner        username of the owner of a project that is made
        webhook      ``{name, url, key}`` each project sends its notices with
        people       ``{username, email, emailVerified}`` per user of the realm

Prints one JSON object: ``changed``, and under ``people`` the id of every
account that signs in through the realm, by the username it has there.
"""

import json
import os

from django.apps import apps
from taiga.permissions.services import set_base_permissions_for_project

SIGN_IN = "oidc"

order = json.loads(os.environ["TAIGA_INTEGRATION"])
changes = []


def objects(label):
    return apps.get_model(label).objects


def ensure(label, key, values):
    record, created = objects(label).get_or_create(**key, defaults=values)
    stale = [name for name, value in values.items() if getattr(record, name) != value]
    for name in stale:
        setattr(record, name, values[name])
    if stale:
        record.save()
    if created or stale:
        changes.append(label)
    return record


def remove(label, records):
    if records.exists():
        records.delete()
        changes.append(label)


wanted = order["projects"]
projects = list(objects("projects.Project").filter(slug__in=list(wanted)))
missing = sorted(set(wanted) - {project.slug for project in projects})
unnamed = [slug for slug in missing if "name" not in wanted[slug]]
if unnamed:
    raise SystemExit(f"Taiga has no project {', '.join(unnamed)}")

applications = objects("external_apps.Application").filter(
    id=order["application"]["id"]
)
for holder in objects("users.User").filter(username=order["account"]["username"]):
    signs_in = holder.password or objects("users.AuthData").filter(user=holder).exists()
    tokens = objects("external_apps.ApplicationToken").filter(user=holder)
    made_here = (
        holder.email == order["account"]["email"]
        or tokens.filter(application__in=applications).exists()
    )
    if signs_in or not made_here:
        raise SystemExit(
            f"the account {holder.username} belongs to a person: somebody can sign in "
            "to it, or it has neither the token nor the address of the sync"
        )

for slug in missing:
    project = apps.get_model("projects.Project")(
        slug=slug,
        name=wanted[slug]["name"],
        description=wanted[slug]["name"],
        is_private=not wanted[slug].get("public", False),
        is_epics_activated=True,
        owner=objects("users.User").get(username=order["owner"]),
    )
    set_base_permissions_for_project(project)
    project.save()
    projects.append(project)
    changes.append("projects.Project")

account = ensure(
    "users.User",
    {"username": order["account"]["username"]},
    {
        "email": order["account"]["email"],
        "full_name": order["account"]["full_name"],
        "lang": "en",
        "is_active": True,
        "is_staff": False,
        "is_superuser": False,
        "verified_email": True,
        "accepted_terms": True,
        "read_new_terms": True,
    },
)
application = ensure(
    "external_apps.Application",
    {"id": order["application"]["id"]},
    {
        "name": order["application"]["name"],
        "next_url": order["application"]["next_url"],
    },
)
ensure(
    "external_apps.ApplicationToken",
    {"application": application, "user": account},
    {"token": order["token"]},
)

for project in projects:
    role = ensure(
        "users.Role",
        {"project": project, "slug": order["role"]["slug"]},
        {
            "name": order["role"]["name"],
            "permissions": order["role"]["permissions"],
            "computable": False,
        },
    )
    ensure(
        "projects.Membership",
        {"project": project, "user": account},
        {"role": role, "is_admin": False, "email": account.email},
    )
    ensure(
        "webhooks.Webhook",
        {"project": project, "name": order["webhook"]["name"]},
        {"url": order["webhook"]["url"], "key": order["webhook"]["key"]},
    )

remove(
    "projects.Membership",
    objects("projects.Membership").filter(user=account).exclude(project__in=projects),
)
remove(
    "webhooks.Webhook",
    objects("webhooks.Webhook")
    .filter(name=order["webhook"]["name"], url=order["webhook"]["url"])
    .exclude(project__in=projects),
)

realm = {
    person["email"].lower(): person["username"]
    for person in order["people"]
    if person.get("email") and person.get("emailVerified")
}
signed_in = objects("users.User").filter(
    auth_data__key=SIGN_IN, verified_email=True, is_active=True
)
people = {
    realm[user.email.lower()]: user.id
    for user in signed_in
    if user.email.lower() in realm
}
print(json.dumps({"changed": bool(changes), "people": people}))
