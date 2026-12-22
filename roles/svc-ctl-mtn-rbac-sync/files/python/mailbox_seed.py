import json
import sys

from ldap_client import (
    SCOPE_ONE_LEVEL,
    SUCCESS,
    TYPE_OR_VALUE_EXISTS,
    DirectoryError,
    present,
)
from ldap_mailbox import mailbox_address, sole_login

OBJECT_CLASS = "objectClass"


def mailbox_additions(dn, values, ldap, mailbox):
    """Return the values that seed an entry's mailbox, empty for an entry that holds a primary address.

    Args:
        dn: the DN of the entry.
        values: ``{lowercased attribute: [values]}`` of the entry.
        ldap: the ``ldap`` block of ``config.json``.
        mailbox: the content of ``mailbox.json``.

    Raises:
        ValueError: the entry holds no or several logins.
    """
    attributes = ldap["attributes"]
    if values.get(attributes["mail"].lower()):
        return {}
    login = sole_login(dn, values.get(attributes["id"].lower(), []), attributes["id"])
    additions = {}
    classes = {value.lower() for value in values.get(OBJECT_CLASS.lower(), [])}
    if mailbox["object_class"].lower() not in classes:
        additions[OBJECT_CLASS] = [mailbox["object_class"]]
    additions[attributes["mail"]] = [mailbox_address(login, mailbox["domain"])]
    return additions


def seed_entry(connection, dn, values, ldap, mailbox):
    """Give one entry without a primary address its mailbox address; return whether it succeeded.

    Args:
        connection: an open, bound ``ldap_client.Connection`` the seed writes through.
        dn: the DN of the entry.
        values: ``{lowercased attribute: [values]}`` of the entry.
        ldap: the ``ldap`` block of ``config.json``.
        mailbox: the content of ``mailbox.json``.
    """
    try:
        additions = mailbox_additions(dn, values, ldap, mailbox)
    except ValueError as error:
        print(f"[mailbox] FAILED {error}", file=sys.stderr, flush=True)
        return False
    if not additions:
        return True
    mail = ldap["attributes"]["mail"]
    code = connection.add_values(dn, additions)
    if code == SUCCESS:
        print(f"[mailbox] CHANGED {dn} {mail}={additions[mail][0]}", flush=True)
        return True
    if code == TYPE_OR_VALUE_EXISTS:
        print(f"[mailbox] SKIPPED {dn} was seeded concurrently", flush=True)
        return True
    print(
        f"[mailbox] FAILED {dn} modify answered result code {code}",
        file=sys.stderr,
        flush=True,
    )
    return False


def seed_query(ldap):
    """Return the ``(base, scope, filter, attributes)`` of the search over every account.

    Args:
        ldap: the ``ldap`` block of ``config.json``.
    """
    attributes = ldap["attributes"]
    return (
        ldap["users_dn"],
        SCOPE_ONE_LEVEL,
        present(attributes["id"]),
        [attributes["id"], attributes["mail"], OBJECT_CLASS],
    )


def bind_for_seed(connection, mailbox):
    """Bind as the account that seeds mailboxes.

    Args:
        connection: an open ``ldap_client.Connection``.
        mailbox: the content of ``mailbox.json``.

    Raises:
        DirectoryError: the directory refused the bind.
    """
    code = connection.bind(mailbox["bind_dn"], mailbox["bind_password"])
    if code != SUCCESS:
        raise DirectoryError(f"bind answered result code {code}")


def seed_mailboxes(connection, ldap, mailbox):
    """Give every account without a primary address its mailbox address; return whether all succeeded.

    Args:
        connection: an open ``ldap_client.Connection``, closed afterwards.
        ldap: the ``ldap`` block of ``config.json``.
        mailbox: the content of ``mailbox.json``.
    """
    try:
        try:
            bind_for_seed(connection, mailbox)
        except DirectoryError as error:
            print(f"[mailbox] FAILED {error}", file=sys.stderr)
            return False
        results = [
            seed_entry(connection, dn, values, ldap, mailbox)
            for dn, values in connection.search(*seed_query(ldap))
        ]
        return all(results)
    finally:
        connection.close()


def watch_mailboxes(listener, writer, ldap, mailbox):
    """Seed every account the directory reports as added or changed, until the directory ends the search.

    The search first reports every current account, so a run also seeds what
    was created while nothing listened. A deleted account arrives without
    values and is passed over.

    Args:
        listener: an open ``ldap_client.Connection`` that holds the followed search.
        writer: an open ``ldap_client.Connection`` the seed writes through, since
            the listener's connection carries the open search.
        ldap: the ``ldap`` block of ``config.json``.
        mailbox: the content of ``mailbox.json``.

    Raises:
        DirectoryError: a bind was refused, or the directory ended the search.
        OSError: a connection broke.
    """
    bind_for_seed(listener, mailbox)
    bind_for_seed(writer, mailbox)
    for dn, values in listener.follow(*seed_query(ldap)):
        if values:
            seed_entry(writer, dn, values, ldap, mailbox)


def read_mailbox(path):
    """Return ``(mailbox, True)``, or ``(None, False)`` after one line saying why it is unreadable.

    Args:
        path: the ``mailbox.json`` the deploy wrote.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8")), True
    except (OSError, ValueError) as error:
        print(f"[mailbox] FAILED {type(error).__name__}: {error}", file=sys.stderr)
        return None, False
