"""Env (rendered into test.env from templates/test.env.j2):
OPENPOST_SIMULATOR_MASTODON_HOST  name under which the simulator plays a Mastodon nobody pinned, empty without the simulator
"""

from __future__ import annotations

import os
import secrets
import time
import urllib.parse
from typing import NamedTuple

from openpost.api import call, check, discard, draft, release, renditions, settle
from openpost.journal import form_value, hits
from openpost.simulator import SCHEDULE_AHEAD_SECONDS, connect, simulator_admin

MASTODON_URL = "https://" + os.environ["OPENPOST_SIMULATOR_MASTODON_HOST"]
STATUSES = "/api/v1/statuses"


class Planned(NamedTuple):
    account: str
    publication: str
    tag: str
    text: str
    since: str
    due: float


def stand_in_account(token: str, workspace: str) -> str:
    status, body = call("GET", f"/accounts?workspace_id={workspace}", token=token)
    found = [
        str(item["id"])
        for item in (body if status == 200 and isinstance(body, list) else [])
        if item.get("instance_url") == MASTODON_URL
    ]
    return found[0] if found else ""


def arrivals(planned: Planned) -> list[dict]:
    journal = simulator_admin(
        "/requests?since=" + urllib.parse.quote(planned.since), post=False
    )
    entries = journal["requests"] if isinstance(journal, dict) else []
    return hits(entries, "POST", STATUSES, planned.tag)


def plan(token: str, workspace: str) -> Planned | None:
    """Args:
        token: session of the signed-in instance admin.
        workspace: id of the workspace the stand-in account connects to.

    Returns:
        The planned post, or None when a step before the schedule failed.
    """
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
    error = connect(token, workspace, "mastodon", 0, MASTODON_URL)
    account = stand_in_account(token, workspace)
    check(
        "a Mastodon nobody pinned connects through OpenPost's callback",
        not error and bool(account),
        error,
    )
    if error or not account:
        return None
    tag = f"openpost-cli-lifecycle-{secrets.token_hex(4)}"
    text = f"Planned for Mastodon {tag}"
    due = time.time() + SCHEDULE_AHEAD_SECONDS
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(due))
    publication = draft(token, workspace, [account], text, "text", "", {}, at)
    status, body = release(token, publication, "schedule")
    states = [item.get("status") for item in renditions(token, str(publication["id"]))]
    check(
        "the Mastodon post is planned",
        status == 200 and states == ["scheduled"],
        f"HTTP {status} {states} {body}",
    )
    planned = Planned(account, str(publication["id"]), tag, text, since, due)
    return planned if status == 200 else None


def arrive_and_delete(token: str, planned: Planned) -> None:
    """
    Args:
        token: session of the signed-in instance admin.
        planned: what plan() returned.
    """
    outcome = settle(token, {"mastodon": planned.publication}).get("mastodon") or [{}]
    check(
        "the planned Mastodon post ends published",
        [item.get("status") for item in outcome] == ["published"],
        outcome,
    )
    posts = arrivals(planned)
    check(
        "Mastodon receives the planned post exactly once, public and unchanged",
        [(form_value(post, "status"), form_value(post, "visibility")) for post in posts]
        == [(planned.text, "public")],
        [post["request"].get("body") for post in posts],
    )
    check(
        "Mastodon does not receive the post before its time",
        bool(posts) and posts[0]["request"]["loggedDate"] / 1000 >= planned.due - 1,
        [post["request"]["loggedDate"] for post in posts],
    )
    status = discard(token, planned.publication)
    gone, _ = call("GET", f"/publications/{planned.publication}", token=token)
    check(
        "the published post can be deleted in OpenPost",
        (status, gone) == (200, 404),
        f"delete HTTP {status}, read HTTP {gone}",
    )
    check(
        "deleting the post sends nothing to Mastodon again",
        len(arrivals(planned)) == len(posts),
        len(arrivals(planned)),
    )
    status, body = call("DELETE", f"/accounts/{planned.account}/grant", token=token)
    check(
        "the Mastodon stand-in can be disconnected",
        status in (200, 204),
        f"HTTP {status} {body}",
    )
