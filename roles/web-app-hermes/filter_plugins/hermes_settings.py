from __future__ import annotations

BOT_DESKTOP_LOCATIONS = ("auto", "terminal", "gateway")


def hermes_bot_desktop_refusals(location: str) -> list[str]:
    """Args:
        location: services.hermes.bot_desktop.location.

    Returns:
        One refusal naming the accepted values when the location is none of
        them; empty otherwise.
    """
    if location in BOT_DESKTOP_LOCATIONS:
        return []
    allowed = ", ".join(BOT_DESKTOP_LOCATIONS)
    return [
        f"services.hermes.bot_desktop.location {location!r} must be one of {allowed}"
    ]


class FilterModule:
    def filters(self) -> dict:
        return {
            "hermes_bot_desktop_refusals": hermes_bot_desktop_refusals,
        }
