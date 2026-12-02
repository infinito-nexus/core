"""Exception: Open WebUI 0.11.0 ships aiodns, whose c-ares refuses ``.onion``
names before reading the ``extra_hosts`` pin in ``/etc/hosts``, so onion
back-channel logouts answer 400. Backport of upstream 0.11.1 c5ec01b1f9;
drop once the image is at 0.11.1 or later.
"""

from __future__ import annotations

import aiohttp
import aiohttp.connector
import aiohttp.resolver

aiohttp.DefaultResolver = aiohttp.resolver.ThreadedResolver
aiohttp.resolver.DefaultResolver = aiohttp.resolver.ThreadedResolver
aiohttp.connector.DefaultResolver = aiohttp.resolver.ThreadedResolver
