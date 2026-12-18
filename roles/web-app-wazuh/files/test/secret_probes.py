"""Send an app's secret probes and print every synthetic secret they carried.

An app declares its probes in ``files/wazuh/secret_probes.yml``: requests
through its own paths, each carrying one synthetic secret, so check I can
prove the secret never reaches Wazuh. The deploy hands them over as JSON.
Each probe is a mapping with:

    secret: the probe's name; the secret is ``SYNTH<NAME>-<run>`` in capitals.
    path: the request path, ``{secret}`` replaced by the secret.
    data: optional form fields, ``{secret}`` replaced; the request is a POST.
    headers: optional request headers, ``{secret}`` replaced.
    referer: optional ``Referer`` path on the app, ``{secret}`` replaced.

Args:
    argv[1]: the probes, a JSON list.
    argv[2]: the app's local base URL.
    argv[3]: the app's ``Host`` header.
    argv[4]: the run ID.

Exit codes:
    0: every probe was sent; the secrets are on stdout, one per line.
    1: the list holds no probe, or a probe lacks ``secret`` or ``path``.
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

probes, base, host, run = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
if not probes:
    sys.exit("the app declares no secret probe")


def fill(value, secret):
    return value.replace("{secret}", secret)


for probe in probes:
    if "secret" not in probe or "path" not in probe:
        sys.exit(f"every probe needs secret and path, got {probe}")
    secret = f"SYNTH{probe['secret'].upper()}-{run}"
    headers = {"Host": host}
    headers.update(
        {k: fill(v, secret) for k, v in (probe.get("headers") or {}).items()}
    )
    if "referer" in probe:
        headers["Referer"] = base + fill(probe["referer"], secret)
    data = probe.get("data")
    body = (
        urllib.parse.urlencode({k: fill(v, secret) for k, v in data.items()}).encode()
        if data
        else None
    )
    request = urllib.request.Request(  # noqa: S310 - the app's local http:// base URL from the test env
        base + fill(probe["path"], secret), data=body, headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=30):  # noqa: S310 - same local base URL
            pass
    except urllib.error.HTTPError as error:
        error.close()
    print(secret)
