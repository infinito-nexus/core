import re

from ansible.errors import AnsibleFilterError

from utils.cache.users.accounts import (
    DIRECTORY_ACCOUNT,
    IDENTITY_ACCOUNT,
    holds_directory_only,
)
from utils.cache.users.scope import is_container_scoped


def _accounts(user):
    accounts = user.get("accounts", [])
    if not isinstance(accounts, (list, tuple)):
        raise AnsibleFilterError("accounts must be a list.")
    return accounts


def reserved_usernames(users_dict):
    """
    Return the list of usernames that do NOT have an identity-directory account
    (``identity`` not in ``accounts``). These names are blocked from being
    registered as Keycloak usernames. Usernames are regex-escaped so the result
    is safe to embed in a deny pattern.
    """
    if not isinstance(users_dict, dict):
        raise AnsibleFilterError("reserved_usernames expects a dictionary.")

    results = []

    for user in users_dict.values():
        if not isinstance(user, dict) or is_container_scoped(user):
            continue
        if IDENTITY_ACCOUNT in _accounts(user):
            continue
        username = user.get("username")
        if username:
            results.append(re.escape(str(username)))

    return results


def non_reserved_users(users_dict):
    """
    Return the subset of users that have an identity-directory account
    (``identity`` in ``accounts``). This is the set Keycloak manages.
    """
    if not isinstance(users_dict, dict):
        raise AnsibleFilterError("non_reserved_users expects a dictionary.")

    return _holding(users_dict, {IDENTITY_ACCOUNT})


def directory_users(users_dict):
    """
    Args:
        users_dict: mapping of user key to merged user record.

    Returns:
        The users holding an ``identity`` or a ``directory`` account.
    """
    if not isinstance(users_dict, dict):
        raise AnsibleFilterError("directory_users expects a dictionary.")

    return _holding(users_dict, {IDENTITY_ACCOUNT, DIRECTORY_ACCOUNT})


def is_directory_only(user):
    """
    Args:
        user: one merged user record.

    Returns:
        True when the record holds a ``directory`` account and no ``identity``
        account.
    """
    return holds_directory_only(_accounts(user))


def _holding(users_dict, kinds):
    return {
        key: user
        for key, user in users_dict.items()
        if isinstance(user, dict) and kinds & set(_accounts(user))
    }


class FilterModule:
    """User filters for identity-directory subsets and reserved usernames."""

    def filters(self):
        return {
            "reserved_usernames": reserved_usernames,
            "non_reserved_users": non_reserved_users,
            "directory_users": directory_users,
        }
