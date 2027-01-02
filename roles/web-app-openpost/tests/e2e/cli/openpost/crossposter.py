"""Env (rendered into test.env from templates/test.env.j2):
OPENPOST_CROSSPOSTER_DB_USER       database account the crossposter reaches its queue with
OPENPOST_CROSSPOSTER_POLL_SECONDS  interval of the deployed syncs
OPENPOST_CROSSPOSTER_RETRY_SECONDS upper bound of the deployed retry budget, from max_attempts and cap_seconds
OPENPOST_CROSSPOSTER_ROUTES_B64    base64 JSON list of the deployed routes without their tokens, empty list when the crossposter is off
OPENPOST_CROSSPOSTER_TOKENS_B64    base64 JSON map of the source token of every deployed route, a bash array, which is never exported, so it is read from test.env
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import time
import urllib.parse
from pathlib import Path

from openpost.api import (
    DB_CONTAINER,
    DB_NAME,
    DB_PASSWORD,
    DB_USER,
    DEADLINE,
    accounts,
    call,
    check,
    render_media,
)
from openpost.journal import hits, statuses
from openpost.simulator import SCENARIOS, simulator_admin
from openpost.sources import (
    mastodon_post,
    mastodon_statuses,
    peertube_upload,
    pixelfed_post,
)

ROUTES = json.loads(base64.b64decode(os.environ["OPENPOST_CROSSPOSTER_ROUTES_B64"]))
ACCOUNT = os.environ["OPENPOST_CROSSPOSTER_DB_USER"]
POLL_SECONDS = int(os.environ["OPENPOST_CROSSPOSTER_POLL_SECONDS"])
RETRY_SECONDS = int(os.environ["OPENPOST_CROSSPOSTER_RETRY_SECONDS"])
QUIET_POLLS = 3
ACTIVATION_POLLS = 2
HOLD_SECONDS = 10
HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
STATEMENTS = HERE / "sql"
MEMBERS = {
    ("mastodon", "review"): ("x",),
    ("mastodon", "auto"): ("mastodon", "x", "facebook", "instagram"),
    ("pixelfed", "auto"): ("instagram", "x"),
    ("peertube", "auto"): ("youtube",),
}
SETTINGS = {label: settings for label, _, _, _, settings in SCENARIOS if settings}
FORMATS = {"youtube": "youtube.video", "tiktok": "tiktok.photo"}


def source_tokens() -> dict[str, str]:
    settings = dict(
        line.split("=", 1)
        for line in (STAGE / "test.env").read_text().splitlines()
        if "=" in line
    )
    encoded = settings["OPENPOST_CROSSPOSTER_TOKENS_B64"].strip("()")
    return json.loads(base64.b64decode(encoded))


def psql(statement: str, **variables: str) -> subprocess.Popen:
    """
    Args:
        statement: name of a file below ``sql/``.
        variables: what the file reads as ``:'name'``.
    """
    process = subprocess.Popen(
        [
            *("container", "exec", "-i", "-e", "PGPASSWORD"),
            *(DB_CONTAINER, "psql", "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"),
            *(f"--set={name}={value}" for name, value in variables.items()),
            *("-h", "127.0.0.1", "-U", DB_USER, "-d", DB_NAME),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "PGPASSWORD": DB_PASSWORD},
    )
    process.stdin.write((STATEMENTS / f"{statement}.sql").read_text())
    process.stdin.close()
    process.stdin = None
    return process


def sql(statement: str, **variables: str) -> object:
    process = psql(statement, **variables)
    answer, error = process.communicate(timeout=300)
    if process.returncode != 0:
        check(f"the statement {statement} runs", False, error[-400:])
    return json.loads(answer) if answer.strip() else None


def held(statement: str, **variables: str) -> subprocess.Popen:
    process = psql(statement, **variables)
    line = process.stdout.readline()
    while line and line.strip() != "held":
        line = process.stdout.readline()
    check(f"the statement {statement} holds the queue", bool(line))
    return process


def items(source_url: str) -> list[dict]:
    return sql("items", source_url=source_url) or []


def reported(source_url: str) -> bool:
    rows = [
        item
        for item in items(source_url)
        if item["state"] in ("failed", "dead_lettered")
    ]
    return bool(rows) and all(item["notified_at"] for item in rows)


def publications(token: str, workspace: str, nonce: str) -> list[dict]:
    query = urllib.parse.urlencode(
        {"workspace_id": workspace, "search": nonce, "limit": 50}
    )
    status, body = call("GET", f"/publications?{query}", token=token)
    return body if status == 200 and isinstance(body, list) else []


def wait(probe, ready, budget: float) -> object:
    end = min(DEADLINE, time.monotonic() + budget)
    current = probe()
    while not ready(current) and time.monotonic() < end:
        time.sleep(5)
        current = probe()
    return current


def delivered(publication: dict) -> bool:
    found = publication.get("renditions") or []
    return bool(found) and all(item.get("status") == "published" for item in found)


def social_sets(token: str, workspace: str) -> dict[str, dict]:
    status, body = call("GET", f"/social-sets?workspace_id={workspace}", token=token)
    found = body if status == 200 and isinstance(body, list) else []
    return {str(item["name"]): item for item in found}


def fill_sets(token: str, workspace: str) -> None:
    connected = accounts(token, workspace)
    existing = social_sets(token, workspace)
    for route in ROUTES:
        chosen = existing.get(route["social_set"])
        if chosen is None:
            check(f"route {route['name']}: social set exists", False, route)
            continue
        members = [
            {
                "social_account_id": connected[platform][0],
                "default_settings": SETTINGS.get(platform, {}),
                **(
                    {"default_output_profile": FORMATS[platform]}
                    if platform in SETTINGS
                    else {}
                ),
            }
            for platform in MEMBERS[(route["platform"], route["mode"])]
            if connected.get(platform)
        ]
        status, body = call(
            "PUT",
            f"/social-sets/{chosen['id']}",
            {
                "name": chosen["name"],
                "is_default": bool(chosen.get("is_default")),
                "accounts": members,
            },
            token,
        )
        check(
            f"route {route['name']}: its social set takes {len(members)} target(s)",
            status == 200 and bool(members),
            f"HTTP {status} {body}",
        )


def check_account() -> None:
    foreign = sql("foreign", account=ACCOUNT)
    check(
        "the database account of the crossposter reaches none of OpenPost's own tables",
        foreign == [],
        foreign,
    )


def check_former_program(token: str, workspace: str, route: dict, source: str) -> None:
    nonce = f"cp-{secrets.token_hex(4)}"
    former = held("former", seconds=str(POLL_SECONDS * (QUIET_POLLS + 1)))
    text = f"Held {nonce} #{route['tags'][0]}"
    mastodon_post(route["base_url"], source, text, None, "")
    time.sleep(POLL_SECONDS * QUIET_POLLS)
    early = publications(token, workspace, nonce)
    check(
        "nothing is published while the former crossposter holds the queue",
        former.poll() is None and not early,
        early,
    )
    former.communicate(timeout=300)
    found = wait(
        lambda: publications(token, workspace, nonce), bool, POLL_SECONDS * 6 + 60
    )
    check("the post follows once the former crossposter is gone", bool(found), found)


def check_listing(states: set[str]) -> None:
    listed = sql("states") or []
    check(
        "the queue lists every crossposted state seen in this run",
        states <= set(listed),
        listed,
    )


def mastodon_scenarios(
    token: str, workspace: str, route: dict, source: str
) -> set[str]:
    base, tag, seen = route["base_url"], route["tags"][0], set()
    if route["mode"] == "review":
        nonce = f"cp-{secrets.token_hex(4)}"
        status = mastodon_post(base, source, f"Review {nonce} #{tag}", None, "")
        check("a reviewed Mastodon status is posted", "error" not in status, status)
        found = wait(
            lambda: publications(token, workspace, nonce),
            bool,
            POLL_SECONDS * 4,
        )
        check(
            "a review route leaves an unscheduled OpenPost draft",
            len(found) == 1 and found[0].get("status") == "draft",
            found,
        )
        seen.add("drafted")
        return seen
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
    simulator_admin("/scenarios/reset", post=True)
    nonce = f"cp-{secrets.token_hex(4)}"
    name, mime, image = render_media("image")
    status = mastodon_post(
        base, source, f"Auto {nonce} [simulate-503] #{tag}", (name, mime, image), ""
    )
    check("an automatic Mastodon status is posted", "error" not in status, status)
    targets = len(MEMBERS[("mastodon", "auto")])
    found = wait(
        lambda: publications(token, workspace, nonce),
        lambda found: sum(map(delivered, found)) >= targets,
        POLL_SECONDS * 6 + 300,
    )
    check(
        "an auto route delivers the status to every target of its social set",
        sum(map(delivered, found)) == targets,
        [(item.get("status"), item.get("renditions")) for item in found],
    )
    journal = simulator_admin(
        "/requests?since=" + urllib.parse.quote(since), post=False
    )
    entries = journal["requests"] if isinstance(journal, dict) else []
    tweets = hits(entries, "POST", "/2/tweets", nonce)
    check(
        "X answers 503 once and receives the resent post exactly once",
        statuses(tweets) == [503, 201],
        statuses(tweets),
    )
    check(
        "the X text carries no source link",
        bool(tweets)
        and status.get("url", "-") not in str(tweets[-1]["request"]["body"]),
    )
    check(
        "Facebook and Instagram receive the post",
        bool(hits(entries, "POST", r"/v[0-9.]+/(424242|525252)/(feed|photos)", nonce))
        and bool(hits(entries, "POST", r"/v[0-9.]+/17841400000000000/media", nonce)),
    )
    copies = [
        item
        for item in mastodon_statuses(base, source, route["account"])
        if nonce in str(item.get("content"))
        and (item.get("application") or {}).get("name") == "OpenPost"
    ]
    check(
        "OpenPost delivers one copy to the local Mastodon target",
        len(copies) == 1,
        copies,
    )
    seen.add("published")
    failing = post_failures(route, source) if DB_CONTAINER else []
    optout = f"cp-{secrets.token_hex(4)}"
    mastodon_post(base, source, f"Kept {optout} #{tag} #nocrosspost", None, "")
    warned = f"cp-{secrets.token_hex(4)}"
    mastodon_post(base, source, f"Spoiler {warned} #{tag}", None, "spoiler")
    drafts = wait(
        lambda: publications(token, workspace, warned),
        bool,
        POLL_SECONDS * 4,
    )
    check(
        "a status with a content warning stays a draft even on an auto route",
        bool(drafts) and all(item.get("status") == "draft" for item in drafts),
        drafts,
    )
    time.sleep(POLL_SECONDS * QUIET_POLLS)
    check(
        "a status carrying the opt-out hashtag is never forwarded",
        not publications(token, workspace, optout),
    )
    check(
        "the copy OpenPost published on Mastodon is not forwarded again",
        len(publications(token, workspace, nonce)) == len(found),
        len(publications(token, workspace, nonce)),
    )
    seen.add("drafted")
    if DB_CONTAINER:
        replayed = {"nonce": nonce, "before": str(int(status["id"]) - 1)}
        check_replay(token, workspace, route, source, replayed, len(found))
        check_former_program(token, workspace, route, source)
    return seen | check_failures(failing)


def post_failures(route: dict, source: str) -> list[str]:
    base, tag = route["base_url"], route["tags"][0]
    rejected = mastodon_post(
        base,
        source,
        f"Rejected cp-{secrets.token_hex(4)} [simulate-400] #{tag}",
        None,
        "",
    )
    exhausted = mastodon_post(
        base,
        source,
        f"Exhausted cp-{secrets.token_hex(4)} [simulate-503-always] #{tag}",
        None,
        "",
    )
    return [str(rejected.get("url")), str(exhausted.get("url"))]


def check_failures(urls: list[str]) -> set[str]:
    if not DB_CONTAINER:
        print(
            "[SKIP] crossposter failure reports: the database task runs on another swarm node"
        )
        return set()
    found = wait(
        lambda: [url for url in urls if reported(url)],
        lambda found: len(found) == len(urls),
        POLL_SECONDS * 6 + RETRY_SECONDS,
    )
    check(
        "the mail server accepts the reports of a provider rejection and an exhausted retry budget for the administrator",
        len(found) == len(urls),
        {url: items(url) for url in urls},
    )
    states = {item["state"] for url in urls for item in items(url)} - {"published"}
    check(
        "the rejection ends failed and the outage ends dead-lettered",
        states == {"failed", "dead_lettered"},
        states,
    )
    return {"failed", "dead_lettered"}


def check_replay(
    token: str,
    workspace: str,
    route: dict,
    source: str,
    replayed: dict[str, str],
    expected: int,
) -> None:
    nonce = replayed["nonce"]
    sql("rewind", route=route["name"], cursor=replayed["before"])
    time.sleep(POLL_SECONDS * QUIET_POLLS)
    check(
        "replaying the source after a cursor reset creates no second publication",
        len(publications(token, workspace, nonce)) == expected,
        len(publications(token, workspace, nonce)),
    )
    old = f"cp-{secrets.token_hex(4)}"
    holder = held("restart", route=route["name"], seconds=str(HOLD_SECONDS))
    mastodon_post(route["base_url"], source, f"Old {old} #{route['tags'][0]}", None, "")
    holder.communicate(timeout=60)
    time.sleep(POLL_SECONDS * QUIET_POLLS)
    check(
        "re-activating a route forwards none of the posts that already exist",
        not publications(token, workspace, old)
        and route["name"] in (sql("cursors") or {}),
    )


def pixelfed_scenarios(
    token: str, workspace: str, route: dict, source: str
) -> set[str]:
    nonce = f"cp-{secrets.token_hex(4)}"
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
    name, mime, image = render_media("image")
    status = pixelfed_post(
        route["base_url"],
        source,
        f"Pixel {nonce} #{route['tags'][0]}",
        (name, mime, image),
    )
    check("a Pixelfed post is published", "error" not in status, status)
    found = wait(
        lambda: publications(token, workspace, nonce),
        lambda found: len(found) >= 2 and all(map(delivered, found)),
        POLL_SECONDS * 6 + 300,
    )
    check(
        "a Pixelfed post reaches Instagram and X",
        len(found) >= 2 and all(map(delivered, found)),
        [(item.get("status"), item.get("renditions")) for item in found],
    )
    journal = simulator_admin(
        "/requests?since=" + urllib.parse.quote(since), post=False
    )
    entries = journal["requests"] if isinstance(journal, dict) else []
    check(
        "Instagram receives a JPEG container for the Pixelfed image",
        bool(hits(entries, "POST", r"/v[0-9.]+/17841400000000000/media", nonce)),
    )
    return {"published"}


def peertube_scenarios(
    token: str, workspace: str, route: dict, source: str
) -> set[str]:
    nonce = f"cp-{secrets.token_hex(4)}"
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
    name, mime, video = render_media("video")
    uploaded = peertube_upload(
        route["base_url"],
        source,
        route["account"],
        f"Video {nonce}",
        route["tags"][0],
        (name, mime, video),
    )
    check("a PeerTube video is uploaded", "error" not in uploaded, uploaded)
    found = wait(
        lambda: publications(token, workspace, nonce),
        lambda found: bool(found) and all(map(delivered, found)),
        POLL_SECONDS * 6 + 600,
    )
    check(
        "a PeerTube video reaches YouTube",
        bool(found) and all(map(delivered, found)),
        [(item.get("status"), item.get("renditions")) for item in found],
    )
    journal = simulator_admin(
        "/requests?since=" + urllib.parse.quote(since), post=False
    )
    entries = journal["requests"] if isinstance(journal, dict) else []
    check(
        "YouTube receives one upload of the PeerTube MP4",
        len(hits(entries, "PUT", "/upload/youtube/v3/videos", "")) >= 1,
    )
    return {"published"}


SCENARIO_RUNNERS = {
    "mastodon": mastodon_scenarios,
    "pixelfed": pixelfed_scenarios,
    "peertube": peertube_scenarios,
}


def check_crossposter(token: str, workspace: str) -> None:
    fill_sets(token, workspace)
    time.sleep(POLL_SECONDS * ACTIVATION_POLLS)
    if DB_CONTAINER:
        check_account()
    else:
        print("[SKIP] crossposter queue: the database task runs on another swarm node")
    seen: set[str] = set()
    tokens = source_tokens()
    for route in sorted(ROUTES, key=lambda route: route["mode"] != "review"):
        seen |= SCENARIO_RUNNERS[route["platform"]](
            token, workspace, route, tokens[route["name"]]
        )
    if DB_CONTAINER:
        check_listing(seen)
