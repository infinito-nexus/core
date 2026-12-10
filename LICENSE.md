# Infinito.Nexus Community License (Non-Commercial)

Copyright (c) 2026 Kevin Veen-Birkenbach
All rights reserved.

The source code of this software is publicly available for transparency,
learning, and private use.

Permission is hereby granted to use, study, and modify this software for
private, educational, and non-commercial purposes only.

Commercial use, hosting for third parties, Software-as-a-Service (SaaS),
resale, sublicensing, or offering this software as part of a commercial service
is strictly prohibited without explicit written permission from the copyright holder.

Redistribution of modified versions is not permitted without permission.

## Deployed software

Infinito.Nexus deploys third-party software. It neither contains nor distributes that software: each deployment fetches it from its upstream sources (container images, packages, repositories) onto the target host, and the licence of each deployed application applies to it. This licence covers Infinito.Nexus itself: its roles, scripts, templates and configuration.

## Third-party test fixtures

Some test fixtures under [`tests/`](tests/) are verbatim copies of third-party source files, kept so that tests can check a patch against the exact upstream code. Each keeps its own licence, named in a `.LICENSE` file beside it; this licence does not cover them.

## Extensions of deployed software

Some roles install files into a deployed application to extend it, such as plugins, add-ons, hooks or initializers that the application loads into its own process. Where the licence of that application requires such an extension to be licensed under it or under a compatible licence, those files are additionally licensed under the licence of that application, for that combination only. This grant does not extend to any other part of Infinito.Nexus.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
