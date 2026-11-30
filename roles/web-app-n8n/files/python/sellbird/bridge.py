"""Decide what one signed Sellbird webhook delivery does to the CRM.

The Verify Code node of ``files/workflows/sellbird-*.json`` runs this module.
The provisioner prepends its source to the node's glue, so it imports only the
standard library and keeps every name it defines prefixed or public on purpose.

A delivery passes four gates in order: the ``Sellbird-Signature`` HMAC of one
bridge user within the replay window (401 otherwise), the ``Sellbird-Delivery``
id not seen before (200 without a write otherwise), the per-user rate limit
(429 otherwise) and a known event type (200 without a write otherwise). Only
then does :func:`plan_request` name the one CRM call the workflow executes.
"""

import base64
import hashlib
import hmac
import json

REPLAY_WINDOW_SECONDS = 300
RATE_WINDOW_SECONDS = 60
DEDUP_RETENTION_SECONDS = 3 * 24 * 3600
SOURCE_TAG = "source=sellbird"
EVENTS = ("lead.created", "reply.received", "meeting.booked", "stage.changed")
SIGNATURE_HEADER = "sellbird-signature"
DELIVERY_HEADER = "sellbird-delivery"
LEAD_STATUS = {
    "new": "New",
    "contacted": "Assigned",
    "talking": "In Process",
    "meeting": "In Process",
    "proposal": "In Process",
    "won": "Converted",
    "customer": "Converted",
    "lost": "Dead",
    "not_interested": "Dead",
    "opted_out": "Dead",
}
DEFAULT_LEAD_STATUS = "In Process"
MEETING_MINUTES = 30


def parse_signature(header):
    """Return ``(timestamp, [v1 digests])`` of a ``Sellbird-Signature`` value.

    Args:
        header: the raw header, ``t=<unix seconds>,v1=<hex>[,v1=<hex>...]``.

    Returns:
        The parsed pair, or ``None`` when the header is missing or malformed.
    """
    if not isinstance(header, str):
        return None
    timestamp = None
    digests = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            digests.append(value.lower())
    if timestamp is None or not digests:
        return None
    return timestamp, digests


def signature_valid(secret, raw_body, header, now):
    """Report whether ``header`` signs ``raw_body`` with ``secret`` in time.

    Args:
        secret: the bridge user's HMAC secret.
        raw_body: the request body exactly as received, as bytes.
        header: the ``Sellbird-Signature`` value.
        now: current unix time in seconds.

    Returns:
        ``True`` only for a matching digest whose timestamp lies at most
        :data:`REPLAY_WINDOW_SECONDS` away from ``now``.
    """
    parsed = parse_signature(header)
    if parsed is None or not secret:
        return False
    timestamp, digests = parsed
    if abs(now - timestamp) > REPLAY_WINDOW_SECONDS:
        return False
    expected = hmac.new(
        secret.encode(), str(timestamp).encode() + b"." + raw_body, hashlib.sha256
    ).hexdigest()
    matched = False
    for digest in digests:
        matched = hmac.compare_digest(expected, digest) or matched
    return matched


def signing_user(users, raw_body, header, now):
    """Return the name of the bridge user whose secret signed the delivery.

    Every secret is tried, so the time taken does not tell which user matched.

    Args:
        users: ``{name: {"secret": ...}}`` of every bridge user.
        raw_body: the request body as bytes.
        header: the ``Sellbird-Signature`` value.
        now: current unix time in seconds.

    Returns:
        The user name, or ``None`` when no secret matches.
    """
    found = None
    for name in sorted(users):
        if signature_valid(users[name].get("secret", ""), raw_body, header, now):
            found = found or name
    return found


def seen(state, delivery, now):
    """Report whether ``delivery`` was accepted before, dropping expired ids.

    Args:
        state: the workflow's persisted state, mutated in place.
        delivery: the ``Sellbird-Delivery`` id.
        now: current unix time in seconds.
    """
    deliveries = state.setdefault("deliveries", {})
    for key in [
        k for k, at in deliveries.items() if now - at > DEDUP_RETENTION_SECONDS
    ]:
        del deliveries[key]
    return delivery in deliveries


def rate_limited(state, user, now, limit):
    """Count one event of ``user`` and report whether it exceeds ``limit``.

    Args:
        state: the workflow's persisted state, mutated in place.
        user: the bridge user name.
        now: current unix time in seconds.
        limit: events allowed per :data:`RATE_WINDOW_SECONDS`.
    """
    window = [
        at
        for at in state.setdefault("rate", {}).get(user, [])
        if now - at < RATE_WINDOW_SECONDS
    ]
    if len(window) >= limit:
        state["rate"][user] = window
        return True
    state["rate"][user] = [*window, now]
    return False


def _tagged(text):
    lines = [SOURCE_TAG]
    if text:
        lines.append(str(text))
    return "\n".join(lines)


def _person(event):
    return (event.get("data") or {}).get("person") or {}


def _names(person):
    first, _, last = str(person.get("name") or "").strip().partition(" ")
    return first, last or first or str(person.get("email") or "")


def lead_status(stage):
    """Return the CRM lead status a Sellbird stage maps to.

    Args:
        stage: the Sellbird stage name.
    """
    return LEAD_STATUS.get(str(stage or "").lower(), DEFAULT_LEAD_STATUS)


def _espocrm(event, assignee, lead_id):
    kind = event["type"]
    data = event.get("data") or {}
    person = _person(event)
    first, last = _names(person)
    if kind == "lead.created" or (kind == "stage.changed" and not lead_id):
        return {
            "method": "POST",
            "path": "/api/v1/Lead",
            "body": {
                "firstName": first,
                "lastName": last,
                "emailAddress": person.get("email"),
                "accountName": person.get("company"),
                "status": lead_status(data.get("to") or person.get("stage")),
                "source": "Other",
                "description": _tagged(data.get("found_via")),
                "assignedUserId": assignee,
            },
        }
    if kind == "stage.changed":
        return {
            "method": "PUT",
            "path": f"/api/v1/Lead/{lead_id}",
            "body": {"status": lead_status(data.get("to"))},
        }
    parent = {"parentType": "Lead", "parentId": lead_id} if lead_id else {}
    if kind == "reply.received":
        return {
            "method": "POST",
            "path": "/api/v1/Note",
            "body": {
                "type": "Post",
                "post": _tagged(data.get("text")),
                "assignedUserId": assignee,
                **parent,
            },
        }
    meeting = data.get("meeting") or {}
    return {
        "method": "POST",
        "path": "/api/v1/Meeting",
        "body": {
            "name": f"Sellbird: {person.get('name') or person.get('email')}",
            "status": "Planned",
            "dateStart": meeting.get("starts_at"),
            "duration": MEETING_MINUTES * 60,
            "description": _tagged(person.get("email")),
            "assignedUserId": assignee,
            **parent,
        },
    }


def _suitecrm_resource(kind, attributes, record_id=None):
    data = {"type": kind, "attributes": attributes}
    if record_id:
        data["id"] = record_id
    return {"data": data}


def _suitecrm(event, assignee, lead_id):
    kind = event["type"]
    data = event.get("data") or {}
    person = _person(event)
    first, last = _names(person)
    path = "/legacy/Api/V8/module"
    if kind == "lead.created" or (kind == "stage.changed" and not lead_id):
        return {
            "method": "POST",
            "path": path,
            "body": _suitecrm_resource(
                "Leads",
                {
                    "first_name": first,
                    "last_name": last,
                    "email1": person.get("email"),
                    "account_name": person.get("company"),
                    "status": lead_status(data.get("to") or person.get("stage")),
                    "lead_source": "Other",
                    "description": _tagged(data.get("found_via")),
                    "assigned_user_id": assignee,
                },
            ),
        }
    if kind == "stage.changed":
        return {
            "method": "PATCH",
            "path": path,
            "body": _suitecrm_resource(
                "Leads", {"status": lead_status(data.get("to"))}, lead_id
            ),
        }
    parent = {"parent_type": "Leads", "parent_id": lead_id} if lead_id else {}
    if kind == "reply.received":
        return {
            "method": "POST",
            "path": path,
            "body": _suitecrm_resource(
                "Notes",
                {
                    "name": f"Sellbird reply: {person.get('email')}",
                    "description": _tagged(data.get("text")),
                    "assigned_user_id": assignee,
                    **parent,
                },
            ),
        }
    meeting = data.get("meeting") or {}
    return {
        "method": "POST",
        "path": path,
        "body": _suitecrm_resource(
            "Meetings",
            {
                "name": f"Sellbird: {person.get('name') or person.get('email')}",
                "status": "Planned",
                "date_start": meeting.get("starts_at"),
                "duration_hours": 0,
                "duration_minutes": MEETING_MINUTES,
                "description": _tagged(person.get("email")),
                "assigned_user_id": assignee,
                **parent,
            },
        ),
    }


CRM_PLANNERS = {"espocrm": _espocrm, "suitecrm": _suitecrm}


def plan_request(crm, event, assignee, lead_id):
    """Return the one CRM call an accepted event makes.

    Args:
        crm: ``espocrm`` or ``suitecrm``.
        event: the decoded Sellbird event.
        assignee: CRM user id the record is assigned to.
        lead_id: CRM id of the person's lead, or ``None`` when unknown.

    Returns:
        ``{"method", "path", "body"}`` relative to the CRM's base URL.
    """
    return CRM_PLANNERS[crm](event, assignee, lead_id)


def _headers(raw):
    return {str(key).lower(): value for key, value in (raw or {}).items()}


def verify(request, config, state):
    """Decide one delivery and plan its CRM call.

    Args:
        request: ``{"headers", "body_b64", "now"}`` of the webhook call.
        config: ``{"crm", "rate_limit", "users": {name: {"secret",
            "crm_user"}}}`` rendered by the provisioner.
        state: the workflow's persisted state, mutated in place.

    Returns:
        ``{"status": <http code>, "reason": str}`` plus, for an accepted
        event, ``user``, ``delivery``, ``person`` and ``request``.
    """
    headers = _headers(request.get("headers"))
    now = int(request.get("now") or 0)
    raw_body = base64.b64decode(request.get("body_b64") or "")
    user = signing_user(config["users"], raw_body, headers.get(SIGNATURE_HEADER), now)
    if user is None:
        return {"status": 401, "reason": "signature"}
    delivery = str(headers.get(DELIVERY_HEADER) or "")
    if not delivery:
        return {"status": 400, "reason": "delivery"}
    if seen(state, delivery, now):
        return {"status": 200, "reason": "duplicate"}
    if rate_limited(state, user, now, int(config["rate_limit"])):
        return {"status": 429, "reason": "rate"}
    try:
        event = json.loads(raw_body)
    except ValueError:
        return {"status": 400, "reason": "body"}
    if not isinstance(event, dict) or event.get("type") not in EVENTS:
        state["deliveries"][delivery] = now
        return {"status": 200, "reason": "ignored"}
    person_id = str(_person(event).get("id") or "")
    lead_id = state.setdefault("leads", {}).get(f"{user}:{person_id}")
    state["deliveries"][delivery] = now
    return {
        "status": 202,
        "reason": "accepted",
        "user": user,
        "delivery": delivery,
        "person": f"{user}:{person_id}",
        "remember": lead_id is None
        and event["type"] in ("lead.created", "stage.changed"),
        "request": plan_request(
            config["crm"], event, config["users"][user]["crm_user"], lead_id
        ),
    }


def verify_items(items, config):
    """Run :func:`verify` over the Code node's single input item.

    Args:
        items: the node input, ``[{"json": {"headers", "body_b64", "now",
            "state"}}]`` from the Load state node.
        config: the rendered bridge configuration.

    Returns:
        ``[{"json": decision | {"state": state}}]`` for the Save state node.
    """
    payload = items[0]["json"]
    state = payload.get("state") or {}
    decision = verify(payload, config, state)
    return [{"json": {**decision, "state": state}}]
