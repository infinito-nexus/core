from __future__ import annotations


def _flag(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "yes", "1", "on")


def _setting(plugin: dict, key: str, empty):
    config = plugin.get("config") or {}
    if key in config:
        return config[key]
    return plugin.get(key, empty)


def nextcloud_plugin_plan(plugin_items, app_list):
    """Split the addon entries by the work each one still needs.

    Args:
      plugin_items: ``dict2items`` of the role's ``addons`` config, in order;
        an enabled entry turns its ``incompatible_plugins`` off and itself on,
        a disabled entry turns itself off, and a later entry wins.
      app_list: parsed ``occ app:list --output=json``; a disabled app's version
        carries the suffix `` (installed <version>)``.

    Returns:
      dict of app ids:
        disable    - wanted off and enabled right now
        install    - wanted on and not installed, installed at another release
                     than its ``version`` pin, or shipped as a pinned archive
        background - wanted on, not installed, marked ``background_install``,
                     neither pinned nor mandatory; disjoint from ``install``
        enable     - wanted on, installed, not enabled
        configure  - wanted on and already enabled
    """
    enabled_now = (app_list or {}).get("enabled") or {}
    installed = {**((app_list or {}).get("disabled") or {}), **enabled_now}

    wanted: dict[str, bool] = {}
    for item in plugin_items:
        plugin = item["value"]
        if _flag(plugin.get("enabled", False)):
            for incompatible in _setting(plugin, "incompatible_plugins", []) or []:
                wanted[incompatible] = False
            wanted[item["key"]] = True
        else:
            wanted[item["key"]] = False

    plan = {
        "disable": [app for app, on in wanted.items() if not on and app in enabled_now],
        "install": [],
        "background": [],
        "enable": [],
        "configure": [],
    }
    for item in plugin_items:
        key = item["key"]
        plugin = item["value"]
        if not wanted.get(key):
            continue
        pinned = plugin.get("version", "")
        off_pin = pinned and str(installed.get(key)).split(" ")[0] != pinned
        if _setting(plugin, "archive", "") or off_pin:
            plan["install"].append(key)
        elif key not in installed:
            background = _flag(_setting(plugin, "background_install", False))
            mandatory = _flag(_setting(plugin, "mandatory", False))
            plan["background" if background and not mandatory else "install"].append(
                key
            )
        elif key not in enabled_now:
            plan["enable"].append(key)
        else:
            plan["configure"].append(key)
    return plan


class FilterModule:
    def filters(self):
        return {"nextcloud_plugin_plan": nextcloud_plugin_plan}
