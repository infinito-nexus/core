from __future__ import annotations

_ESCAPES = str.maketrans({char: f"\\{ord(char):02x}" for char in "\\*()\0"})


def ldap_filter_value(value: str) -> str:
    """Args:
        value: an assertion value of an LDAP search filter, a DN for example.

    Returns:
        ``value`` with every character RFC 4515 reserves written as ``\\xx``.
    """
    return value.translate(_ESCAPES)


class FilterModule:
    def filters(self):
        return {"ldap_filter_value": ldap_filter_value}
