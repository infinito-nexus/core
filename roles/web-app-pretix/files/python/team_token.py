"""Give a team of one Pretix organizer its API token.

Runs inside ``pretix shell_scoped --override``: teams and events are
django-scopes-scoped, so an unscoped query raises rather than returning
everything.

Pretix has no API endpoint for creating team tokens, only the web UI, and the
model takes an explicit value, so the deployment pins its own credential rather
than capturing a generated one.

A token belongs to a team and a team belongs to an organizer. The same value in
two organizers would make Pretix's token lookup return two rows and answer 500,
so a token is pinned in a single organizer: the named one, or without a name the
first one by slug. A named organizer that does not exist is reported as missing.
Without a name and without any organizer there is nothing to attach the token
to, so that case converges to a no-op.

``shell_scoped`` feeds this to IPython, which ends an indented block at the
first blank or dedented line and leaves a block that ends the input unrun. A
blank line inside a block therefore runs the rest of that block at top level,
outside its guard, so the whole body lives in one blank-line-free function and
the last statement is a top-level print of a marker the task matches on.

Environment:
    TEAM_ORDER: JSON object::

        {"organizer": "<slug>" or null,
         "team": "<name>",
         "seeded": {<permission fields a new team starts with>},
         "enforced": {<permission fields the team holds after every run>},
         "label": "<name of the token>"}
    TEAM_TOKEN: token value to pin on the team.

Output:
    PRETIX_RESULT=CHANGED, UNCHANGED or MISSING on its own line.
"""

import json
import os
import secrets

from pretix.base.models import Organizer
from pretix.base.models.organizer import Team, TeamAPIToken

ORDER = json.loads(os.environ["TEAM_ORDER"])
TOKEN = os.environ["TEAM_TOKEN"]


def converge():
    named = ORDER["organizer"] is not None
    organizers = Organizer.objects.order_by("slug")
    if named:
        organizers = organizers.filter(slug=ORDER["organizer"])
    organizer = organizers.first()
    if organizer is None:
        return "MISSING" if named else "UNCHANGED"
    team, changed = Team.objects.get_or_create(
        organizer=organizer,
        name=ORDER["team"],
        defaults={**ORDER["seeded"], **ORDER["enforced"]},
    )
    moved = [
        key for key, value in ORDER["enforced"].items() if getattr(team, key) != value
    ]
    for key in moved:
        setattr(team, key, ORDER["enforced"][key])
    if moved:
        team.save()
    withdrawn = (
        TeamAPIToken.objects.filter(token=TOKEN)
        .exclude(team=team, name=ORDER["label"])
        .update(token=secrets.token_hex(32), active=False)
    )
    _, token_created = TeamAPIToken.objects.update_or_create(
        team=team,
        name=ORDER["label"],
        defaults={"token": TOKEN, "active": True},
    )
    return "CHANGED" if changed or moved or withdrawn or token_created else "UNCHANGED"


print("PRETIX_RESULT=" + converge())
