import base64
import json

DAEMON_FLAGS = {
    "data-root": ("--data-root",),
    "default-address-pools": ("--default-address-pool",),
    "default-runtime": ("--default-runtime",),
    "dns": ("--dns",),
    "dns-opts": ("--dns-opt",),
    "dns-search": ("--dns-search",),
    "firewall-backend": ("--firewall-backend",),
    "insecure-registries": ("--insecure-registry",),
    "ip6tables": ("--ip6tables",),
    "log-driver": ("--log-driver",),
    "log-opts": ("--log-opt",),
    "mtu": ("--mtu",),
    "registry-mirrors": ("--registry-mirror",),
    "runtimes": ("--add-runtime",),
    "storage-driver": ("--storage-driver", "-s"),
    "userland-proxy": ("--userland-proxy",),
}


def daemon_config_parsed(slurped):
    """Return the daemon config a slurp read off the host.

    Args:
        slurped: the registered result of slurping daemon.json, failed when
            the file is absent.

    Returns:
        The parsed file, or an empty config when there is no file or it holds
        only whitespace, which dockerd reads as empty too.
    """
    raw = base64.b64decode(slurped.get("content") or "").strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise TypeError(f"daemon.json holds a {type(parsed).__name__}, not an object")
    return parsed


def daemon_config_merge(current, rendered, managed):
    """Return the daemon config with the role's keys replaced by its render.

    Args:
        current: the parsed daemon.json on the host.
        rendered: the parsed render of daemon.json.j2.
        managed: the keys the role decides; one the render leaves out goes.

    Returns:
        ``current`` without the managed keys, updated with ``rendered``.
    """
    merged = {key: value for key, value in current.items() if key not in managed}
    merged.update(rendered)
    return merged


def daemon_flag_conflicts(exec_start, keys):
    """Return the daemon.json keys dockerd already receives as a flag.

    Args:
        exec_start: ``systemctl show --property=ExecStart --value`` of docker.service.
        keys: the keys the role writes, each one listed in ``DAEMON_FLAGS``.

    Returns:
        The sorted keys set both ways, which dockerd refuses to start with.
    """
    tokens = exec_start.split()
    return sorted(
        {
            key
            for key in keys
            for flag in DAEMON_FLAGS[key]
            if any(token == flag or token.startswith(f"{flag}=") for token in tokens)
        }
    )


class FilterModule:
    def filters(self):
        return {
            "daemon_config_merge": daemon_config_merge,
            "daemon_config_parsed": daemon_config_parsed,
            "daemon_flag_conflicts": daemon_flag_conflicts,
        }
