"""Request one address under many Host names in one module call.

Args:
    address: IP address every request connects to; a name is refused, so no
        resolver picks the family.
    port: TCP port every request connects to.
    path: path every request asks for.
    names: names sent as the Host header, one request each.
    attempts: requests per name before it counts as unanswered.
    delay: seconds between two attempts for one name.
    timeout: seconds per request.
    workers: requests in flight at once.

Returns:
    status: mapping of every name that got an HTTP response to its status.
    unanswered: mapping of every name without any HTTP response to the error
        its last attempt raised.
"""

from __future__ import annotations

import http.client
import ipaddress
import time
from concurrent.futures import ThreadPoolExecutor

from ansible.module_utils.basic import AnsibleModule

ARGUMENT_SPEC = {
    "address": {"type": "str", "required": True},
    "port": {"type": "int", "required": True},
    "path": {"type": "str", "required": True},
    "names": {"type": "list", "elements": "str", "required": True},
    "attempts": {"type": "int", "required": True},
    "delay": {"type": "int", "required": True},
    "timeout": {"type": "int", "required": True},
    "workers": {"type": "int", "required": True},
}


def request(name, params):
    connection = http.client.HTTPConnection(
        params["address"], params["port"], timeout=params["timeout"]
    )
    try:
        connection.request("GET", params["path"], headers={"Host": name})
        return connection.getresponse().status
    finally:
        connection.close()


def probe(name, params):
    error = ""
    for attempt in range(params["attempts"]):
        if attempt:
            time.sleep(params["delay"])
        try:
            return request(name, params), ""
        except (OSError, http.client.HTTPException) as failure:
            error = f"{type(failure).__name__}: {failure}"
    return None, error


def probe_all(names, params):
    with ThreadPoolExecutor(max_workers=params["workers"]) as pool:
        futures = {name: pool.submit(probe, name, params) for name in names}
        return {name: future.result() for name, future in futures.items()}


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=True)
    try:
        ipaddress.ip_address(module.params["address"])
    except ValueError:
        module.fail_json(
            msg=f"address {module.params['address']!r} is not an IP address"
        )
    results = probe_all(sorted(set(module.params["names"])), module.params)
    module.exit_json(
        changed=False,
        status={name: code for name, (code, _) in results.items() if code is not None},
        unanswered={
            name: error for name, (code, error) in results.items() if code is None
        },
    )


if __name__ == "__main__":
    main()
