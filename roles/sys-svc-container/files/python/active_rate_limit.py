import sys
from pathlib import Path

EXPORT_DIR = Path("/run/systemd/units")
SETTINGS = ("log-rate-limit-interval", "log-rate-limit-burst")


def read(unit, setting):
    try:
        return str((EXPORT_DIR / f"{setting}:{unit}").readlink())
    except FileNotFoundError:
        return "-"


def main():
    """
    Args:
        argv[1]: the unit name, e.g. docker.service.

    Output:
        "<interval usec> <burst>", the journald log rate limit systemd exported
        to /run/systemd/units when the unit started, each "-" when the unit
        started without its own limit.
    """
    unit = sys.argv[1]
    print(" ".join(read(unit, setting) for setting in SETTINGS))


if __name__ == "__main__":
    main()
