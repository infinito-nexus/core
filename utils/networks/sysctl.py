"""The kernel settings that keep IPv6 off in a container.

:mod:`utils.networks.dual_stack` renders them, and the CI checks under
:mod:`cli.meta.ci.ipv6` read the first back with the runner host's Python, which has
no Ansible to import the render's dependencies with.
"""

IPV6_OFF_SYSCTL = "net.ipv6.conf.all.disable_ipv6"
ENDPOINT_IPV6_OFF = {
    "com.docker.network.endpoint.sysctls": "net.ipv6.conf.IFNAME.disable_ipv6=1"
}
