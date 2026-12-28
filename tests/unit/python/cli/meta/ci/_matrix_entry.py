from __future__ import annotations


def entry(app: str, variant: str, mode: str, **fields: object) -> dict:
    made = {
        "id": "",
        "pinned": "false",
        "apps": app,
        "variant": variant,
        "mode": mode,
        "network": "clearnet",
        "priority": "false",
        "covered": "0",
        "clone": "false",
        "part": "",
    } | {name: str(value).lower() for name, value in fields.items()}
    return made | {"row": f"{mode}-{app}-{variant}-{made['network']}"}
