# Docker Registry Cache

## Description

Cluster-local Docker Hub pull-through cache. Worker nodes pull base images via
this mirror instead of going to `registry-1.docker.io` for every node,
eliminating duplicate network transfers and avoiding Docker Hub rate limits.
On its own host it also caches every other registry a role image names
(ghcr.io, quay.io, mcr.microsoft.com and the rest), one cache per vendor.

## Overview

The role deploys a single `registry:3` instance in pull-through proxy mode on its inventory
group's host. Because the group typically holds exactly one host (the swarm
manager), `DEPLOYMENT_MODE` resolves to `compose` for the role; multi-host
fan-out for the cache itself is out of scope for v1.

The cache's healthcheck follows `services.cache.flavor`, so an inventory tunes
it under `services.cache.healthchecks.<flavor>`; a key set under
`services.cache.healthcheck` replaces that selection and fails the render.

Any host that should consume the cache joins the role's group as well. The
shared daemon.json template then emits a `registry-mirrors` block pointing at
`http://<cache-host>:<cache-port>` plus an `insecure-registries` entry so
plain-HTTP communication with the cache is permitted.

## Vendor Registries

Docker's `registry-mirrors` covers Docker Hub only, so the other registries are
cached by rewriting the image reference instead:

- The vendor list is derived from every role image (`image_registries()` in
  [registries.py](../../utils/env/handlers/infinito/cache/registries.py)), so
  a role that adopts an image from a new registry brings its cache with it.
- One more `registry:3` runs per vendor, proxying `https://<vendor>` into its
  own volume. A compromised vendor cache therefore cannot touch the Docker Hub
  cache or another vendor's content.
- One nginx front serves all of them over TLS on the role network's gateway
  address, `<gateway>:5002`, routing `/v2/<vendor>/...` to that vendor's cache.
  It admits `GET` and `HEAD` only and answers every other method with `405`.
  The gateway is neither loopback (Docker skips TLS verification there) nor a
  public address.
- Its certificate is self-signed for that endpoint and trusted in
  `/etc/docker/certs.d/<gateway>:5002/` only, so the anchor vouches for
  nothing else.
- On the cache host in compose mode the image lookup prefixes every vendor
  image with the front, for example `192.168.205.1:5002/ghcr.io/foo/bar:1.0`.
  Docker Hub images keep their plain reference and the mirror. The images of
  this role itself always keep their plain reference: the front and the
  vendor caches start only once those images are pulled, so routing them
  through the front would wait on a front that never comes up. This matters
  as soon as they name a vendor registry, as the GHCR mirror of CI does.

An image that was pulled once stays available while its registry is away.
When the vendor answers with an error or refuses the connection, the cache serves the tag and the blobs it stored, also after a restart.
It drops each of them `services.cache.max_idle_days` days after it stored it, during an outage too, and a layer two images share leaves with the image that was pulled first.
A pull by tag from a vendor that accepts the connection and never answers still times out.

The caches pull without a login, so a private image never enters them.
When a vendor sends its clients to another host for the token of such a pull, `services.vendor.trusted_realms` names that host.
The `registry` image ignores any other login host, and every pull through that cache fails.
It knows this setting from 3.1.4 on.

Vendor pulls on the cache host depend on this role being up: with the front or a vendor cache down, the pull fails.
Docker Hub pulls keep Docker's own fallback to `registry-1.docker.io` when the mirror is unreachable.
Swarm deploys keep the swarm registry prefix and are not routed.
With no vendor listed the role starts neither a vendor cache nor the front.

## Cache Hit Test

The CLI test ([vendor_hit.py](tests/e2e/cli/vendor_hit.py)) proves the vendor caches on the deployed host.
For every image `services.test.vendor_images` pins, one per vendor, it pulls `<front>/<vendor>/<repository>:<tag>@<digest>`, removes the image, and pulls it again.
The second pull counts as a hit when the front's access log shows it requested the pinned manifest and at least one blob, every digest it requested answered 200, and each of those digests was already stored in that vendor's cache volume before the pull and was not stored again by it.
A blob the cache fetched upstream lands as a new file, so it fails the test.
A copy of the cache, started on the same storage read-only and without a network, must also serve the tag and every digest of the second pull.
The test prints one `vendor-cache HIT <vendor>` or `vendor-cache MISS <vendor>: <reasons>` line per vendor, and skips on a host whose cache serves no vendor.

## Features

- Transparent Docker Hub mirror via `registry:3`'s built-in proxy mode.
- One pull-through cache per vendor registry behind a read-only TLS front.
- Idempotent: subsequent role runs reuse the populated cache volume.
- Zero per-image configuration: any image normally pulled from Docker Hub is
  cached on first access and served from local disk afterwards.
- First pull of any image: cache miss, fetched upstream, persisted to disk.
- Subsequent pulls of the same image from any node: served from local cache
  over LAN. On a 3-node cluster pulling identical base images this is the
  difference between three full Hub downloads and one Hub download plus two
  LAN copies.
