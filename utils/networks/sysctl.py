"""The kernel setting that keeps IPv6 off in a container.

:mod:`utils.networks.dual_stack` renders it, and the CI checks under
:mod:`cli.meta.ci.ipv6` read it back with the runner host's Python, which has
no Ansible to import the render's dependencies with.
"""

IPV6_OFF_SYSCTL = "net.ipv6.conf.all.disable_ipv6"
