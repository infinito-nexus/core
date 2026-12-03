def _config_matches(desired, current):
    return all(str(current.get(key)) == str(value) for key, value in desired.items())


def kc_drifted_protocol_mappers(current, desired):
    """Return the live protocol mappers whose definition left the desired one.

    Args:
        current: protocol mappers Keycloak holds, each with id, name,
            protocolMapper and config.
        desired: protocol mappers of the realm dictionary, matched by name.

    Returns:
        The ``current`` mappers whose type differs from or whose config lacks a
        value of the desired mapper of the same name.
    """
    wanted = {mapper["name"]: mapper for mapper in desired}
    return [
        mapper
        for mapper in current
        if mapper["name"] in wanted
        and (
            mapper.get("protocolMapper") != wanted[mapper["name"]]["protocolMapper"]
            or not _config_matches(
                wanted[mapper["name"]].get("config") or {}, mapper.get("config") or {}
            )
        )
    ]


def kc_missing_protocol_mappers(desired, current, drifted):
    """Return the desired protocol mappers to create.

    Args:
        desired: protocol mappers of the realm dictionary.
        current: protocol mappers Keycloak holds.
        drifted: the ``current`` mappers about to be deleted for drift.

    Returns:
        The ``desired`` mappers whose name no kept ``current`` mapper carries.
    """
    dropped = {mapper["id"] for mapper in drifted}
    kept = {mapper["name"] for mapper in current if mapper["id"] not in dropped}
    return [mapper for mapper in desired if mapper["name"] not in kept]


AUDIENCE_MAPPER = "oidc-audience-mapper"
AUDIENCE_KEY = "included.custom.audience"


def kc_retired_adapter_audience_mappers(current, desired, prefix):
    """Return the live MCP adapter audience mappers the realm dictionary retired.

    Args:
        current: protocol mappers Keycloak holds.
        desired: protocol mappers of the realm dictionary.
        prefix: ``MCP_ADAPTER_AUDIENCE_PREFIX``; an audience equal to it (the
            retired shared audience) or starting with ``<prefix>-`` belongs to
            this repository, any other audience to the operator.

    Returns:
        The ``current`` audience mappers whose audience is an adapter audience
        that no desired mapper names, and whose name no desired mapper carries,
        so drift of a still desired mapper stays with
        ``kc_drifted_protocol_mappers`` and an operator's mapper is never
        returned.
    """
    names = {mapper["name"] for mapper in desired}
    audiences = {(mapper.get("config") or {}).get(AUDIENCE_KEY) for mapper in desired}
    return [
        mapper
        for mapper in current
        if mapper.get("protocolMapper") == AUDIENCE_MAPPER
        and mapper["name"] not in names
        and (audience := (mapper.get("config") or {}).get(AUDIENCE_KEY))
        not in audiences
        and (audience == prefix or str(audience).startswith(f"{prefix}-"))
    ]


class FilterModule:
    def filters(self):
        return {
            "kc_drifted_protocol_mappers": kc_drifted_protocol_mappers,
            "kc_missing_protocol_mappers": kc_missing_protocol_mappers,
            "kc_retired_adapter_audience_mappers": kc_retired_adapter_audience_mappers,
        }
