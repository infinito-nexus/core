"""Try what a cluster can do with small test objects, and remove them again.

The objects live in a namespace of their own. The module touches nothing else.

Args:
    kubeconfig: path of the access file of the deploy account.
    namespace: the namespace the test objects live in.
    image: a public image with ``httpd`` and ``nc`` of BusyBox.
    program: what the test pods run, a shell program that takes the name of
        one of its functions and the arguments of that function.
    pushed_image: the image that was pushed to the registry, with its digest.
        Empty when no push was tried or the push failed.
    pull_config: the access of the servers to the registry, as the content of
        a ``config.json`` of Docker. Empty for a registry that asks for none.
    resolver: the address the apps ask for names.
    domain: the domain the name of every Service ends in.
    dns_rule: the egress rule that leaves the way to the name service open for
        an app.
    closed_ranges: the ranges no app reaches as part of the internet.
    timeout: seconds one test may take.

Returns:
    missing: a line for every test that failed. The caller decides what follows.
"""

import base64
import functools
import json
import time

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.cluster import RESTRICTED, ClusterError, caller
from ansible.module_utils.kubernetes.probe_pods import (
    CLOSED_PORT,
    NOT_CLOSED,
    OPEN_PORT,
    UNASKED_PORT,
    UNREACHED,
    container,
    ending,
    hindrance,
    names_refusal,
    pod,
    ready_address,
)
from ansible.module_utils.kubernetes.ranges import left_out

ARGUMENT_SPEC = {
    "kubeconfig": {"type": "path", "required": True},
    "namespace": {"type": "str", "required": True},
    "image": {"type": "str", "required": True},
    "program": {"type": "str", "required": True},
    "pushed_image": {"type": "str", "required": True},
    "pull_config": {"type": "str", "required": True, "no_log": True},
    "resolver": {"type": "str", "required": True},
    "domain": {"type": "str", "required": True},
    "dns_rule": {"type": "dict", "required": True},
    "closed_ranges": {"type": "list", "elements": "str", "required": True},
    "timeout": {"type": "int", "required": True},
}

LEVEL_REFUSAL = "violates PodSecurity"
PROBE_LABEL = "infinito.nexus/check"
KINDS = ("deployment", "job", "networkpolicy", "secret", "service")
POLL_SECONDS = 2


class Probe:
    """The test objects in the namespace of the check.

    Args:
        run: calls kubectl, as for ``Account``.
        namespace: the namespace of the check.
        image: a public image with ``httpd`` and ``nc`` of BusyBox.
        program: what the test pods run, as the argument of the module.
        timeout: seconds one test may take.
    """

    def __init__(self, run, namespace, image, program, timeout):
        self.run = run
        self.namespace = namespace
        self.image = image
        self.program = program
        self.timeout = timeout

    def runs(self, function, *arguments):
        """
        Args:
            function: the function of the program.
            arguments: what it is given.

        Returns:
            A container that runs it.
        """
        return container(
            self.image, "sh", "-c", self.program, "sh", function, *arguments
        )

    def named(self, kind, version, name, **fields):
        return {
            "apiVersion": version,
            "kind": kind,
            "metadata": {
                "name": f"check-{name}",
                "namespace": self.namespace,
                "labels": {PROBE_LABEL: name},
            },
            **fields,
        }

    def job(self, name, spec):
        template = {"metadata": {"labels": {PROBE_LABEL: name}}, "spec": spec}
        fields = {
            "backoffLimit": 0,
            "activeDeadlineSeconds": self.timeout,
            "template": template,
        }
        return self.named("Job", "batch/v1", name, spec=fields)

    def apply(self, *items):
        document = {"apiVersion": "v1", "kind": "List", "items": list(items)}
        self.run(
            ["apply", "--server-side", "--field-manager=infinito-check", "-f", "-"],
            json.dumps(document),
        )

    def clear(self):
        self.run(
            [
                "delete",
                ",".join(KINDS),
                "--namespace",
                self.namespace,
                "--selector",
                PROBE_LABEL,
                "--ignore-not-found",
                "--cascade=foreground",
                f"--timeout={self.timeout}s",
            ]
        )

    def pods(self, name):
        scope = ["--namespace", self.namespace, "--selector", f"{PROBE_LABEL}={name}"]
        return json.loads(self.run(["get", "pod", *scope, "-o", "json"]))["items"]

    def awaited(self, look):
        """
        Args:
            look: returns what is waited for, or None as long as it is not there.

        Returns:
            What ``look`` found, None when the time is over.
        """
        started = time.monotonic()
        while True:
            found = look()
            if found is not None or time.monotonic() - started >= self.timeout:
                return found
            time.sleep(POLL_SECONDS)

    def reason(self, name):
        """
        Args:
            name: the test the pod belongs to.

        Returns:
            Why its pod does not run, as far as the cluster says so.
        """
        return hindrance(self.pods(name))

    def server(self):
        """
        Returns:
            The address of the test server once it listens, None if it never does.
        """
        listening = {"tcpSocket": {"port": CLOSED_PORT}, "periodSeconds": 1}
        spec = pod(
            containers=[
                {
                    "name": "server",
                    "readinessProbe": listening,
                    **self.runs("listen"),
                }
            ]
        )
        labels = {PROBE_LABEL: "server"}
        fields = {
            "replicas": 1,
            "selector": {"matchLabels": labels},
            "template": {"metadata": {"labels": labels}, "spec": spec},
        }
        self.apply(self.named("Deployment", "apps/v1", "server", spec=fields))
        return self.awaited(lambda: ready_address(self.pods("server")))

    def ended(self, name, field):
        """
        Args:
            name: the test the pod belongs to.
            field: the list of container states to look at.

        Returns:
            How the container in that list ended, with its exit code and the
            message it left. None while it runs.
        """
        return ending(self.pods(name), field)

    def policy(self, name, pods, direction, rule):
        """
        Args:
            name: the name of the policy.
            pods: the test whose pods it closes.
            direction: ``Ingress`` or ``Egress``.
            rule: what stays open in that direction.

        Returns:
            The policy.
        """
        fields = {
            "podSelector": {"matchLabels": {PROBE_LABEL: pods}},
            "policyTypes": [direction],
            direction.lower(): [rule],
        }
        return self.named("NetworkPolicy", "networking.k8s.io/v1", name, spec=fields)

    def closed(self, name, trials, policies, refusal):
        """
        Args:
            name: the test.
            trials: what its pod runs before the policies exist, and after,
                each a function of the program with its arguments.
            policies: the policies.
            refusal: says what is wrong from how the first trial ended.

        Returns:
            What the first trial found, else the exit code of the second one.
        """
        before, after = (self.runs(*trial) for trial in trials)
        spec = pod(
            restartPolicy="Never",
            initContainers=[{"name": "before", **before}],
            containers=[{"name": "after", **after}],
        )
        self.apply(self.job(name, spec))
        first = self.awaited(lambda: self.ended(name, "initContainerStatuses"))
        if first is None:
            return f"the test pod did not start: {self.reason(name)}"
        if first["exitCode"]:
            return refusal(first)
        self.apply(*policies)
        second = self.awaited(lambda: self.ended(name, "containerStatuses"))
        if second is None:
            return f"the test did not end in time: {self.reason(name)}"
        return second["exitCode"]

    def policies(self, address):
        """
        Args:
            address: the address of the test server.

        Returns:
            What is wrong with network policies, None when they deny. The client
            reaches two ports before the policies exist. One policy then closes
            the first port at the server, the other one the second port at the
            client. A third port stays open, so a connection that fails for
            another reason does not pass for a denial.
        """

        def tcp(*ports):
            return {"ports": [{"port": port, "protocol": "TCP"} for port in ports]}

        found = self.closed(
            "client",
            (("reached", address), ("closed", address)),
            (
                self.policy(
                    "incoming", "server", "Ingress", tcp(OPEN_PORT, UNASKED_PORT)
                ),
                self.policy(
                    "outgoing", "client", "Egress", tcp(OPEN_PORT, CLOSED_PORT)
                ),
            ),
            lambda _ended: "two pods of one namespace do not reach each other",
        )
        if found == 1:
            return (
                "a pod still reaches a port that a policy closes, or no longer one "
                "that it leaves open; install a network plugin that enforces "
                "NetworkPolicy in both directions"
            )
        return found or None

    def names(self, address, resolver, domain, dns_rule):
        """
        Args:
            address: the address of the test server.
            resolver: the address the apps ask for names.
            domain: the domain the name of every Service ends in.
            dns_rule: the egress rule that leaves the way to the name service
                open for an app.

        Returns:
            Which of the three values does not fit the cluster, None when a pod
            finds a Service by its name, with every other way closed.
        """
        service = {
            "selector": {PROBE_LABEL: "server"},
            "ports": [{"port": OPEN_PORT, "protocol": "TCP"}],
        }
        self.apply(self.named("Service", "v1", "names", spec=service))
        name = f"check-names.{self.namespace}.svc.{domain}"
        found = self.closed(
            "names",
            (("found", name, resolver), ("still_found", name, resolver, address)),
            (self.policy("names", "names", "Egress", dns_rule),),
            lambda ended: names_refusal(
                ended.get("message") or "", self.namespace, name, resolver, domain
            ),
        )
        if found == UNREACHED:
            return (
                f"a pod no longer finds {name} once a policy leaves only "
                "NETWORK_KUBERNETES_DNS_RULE open; let that rule name the pods and "
                "ports that answer for names in this cluster"
            )
        if found == NOT_CLOSED:
            return "not tried, because the cluster enforces no policy"
        return found or None

    def ranges(self, closed):
        """
        Args:
            closed: the ranges no app reaches as part of the internet.

        Returns:
            Which address of the test server or of the node it runs on lies in
            none of them.
        """
        places = {}
        for item in self.pods("server"):
            status = item.get("status") or {}
            for place, field in (("pod", "podIP"), ("server", "hostIP")):
                if status.get(field):
                    places[f"the address of a {place}"] = status[field]
        return "; ".join(left_out(closed, places))

    def entry(self):
        """
        Returns:
            What is wrong with the way in from outside, None when a Service of
            type LoadBalancer gets an address.
        """
        fields = {
            "type": "LoadBalancer",
            "selector": {PROBE_LABEL: "server"},
            "ports": [{"port": OPEN_PORT, "protocol": "TCP"}],
        }
        self.apply(self.named("Service", "v1", "entry", spec=fields))
        asked = ["get", "service", "check-entry", "--namespace", self.namespace]

        def address():
            status = json.loads(self.run([*asked, "-o", "json"])).get("status") or {}
            return (status.get("loadBalancer") or {}).get("ingress") or None

        if self.awaited(address):
            return None
        return (
            f"a Service of type LoadBalancer got no address in {self.timeout} seconds"
        )

    def pull(self, image, config):
        """
        Args:
            image: the pushed image with its digest.
            config: the access to the registry, empty when it needs none.

        Returns:
            Why a pod cannot pull the image, None when it can.
        """
        spec = pod(
            restartPolicy="Never",
            containers=[
                {
                    "name": "pull",
                    **container(image, "true"),
                    "imagePullPolicy": "Always",
                }
            ],
        )
        items = []
        if config:
            data = {".dockerconfigjson": base64.b64encode(config.encode()).decode()}
            kind = "kubernetes.io/dockerconfigjson"
            items.append(self.named("Secret", "v1", "pull", type=kind, data=data))
            spec["imagePullSecrets"] = [{"name": "check-pull"}]
        self.apply(*items, self.job("pull", spec))
        ended = self.awaited(lambda: self.ended("pull", "containerStatuses"))
        if ended and ended["exitCode"] == 0:
            return None
        return self.reason("pull")

    def level(self):
        """
        Returns:
            What is wrong with the level of Pod Security, None when the cluster
            takes a pod with the rights of an app and refuses one that gives up
            no right. Both are only tried, no pod is created.
        """

        def refusal(spec):
            item = self.named("Pod", "v1", "level", spec=spec)
            try:
                self.run(["create", "--dry-run=server", "-f", "-"], json.dumps(item))
            except ClusterError as exc:
                return str(exc)
            return ""

        app = refusal(
            pod(containers=[{"name": "level", **container(self.image, "true")}])
        )
        if app:
            return f"the cluster refuses a pod with the rights of an app: {app}"
        plain = refusal({"containers": [{"name": "level", "image": self.image}]})
        if LEVEL_REFUSAL in plain:
            return None
        return (
            f"the level {RESTRICTED} is not enforced, a pod that gives up no right gets "
            f"this answer: {plain or 'accepted'}"
        )


def tried(probe, pushed_image, pull_config, naming, closed):
    """
    Args:
        probe: the test objects.
        pushed_image: the image in the registry, empty when there is none.
        pull_config: the access of the servers to the registry.
        naming: how the apps ask for names, as the arguments of ``names``.
        closed: the ranges no app reaches as part of the internet.

    Returns:
        A line per test that failed, one that broke off included. Nothing of the
        tests is left behind; where the cluster refuses that, a line says so.
    """
    server = functools.cache(probe.server)

    def beside(test):
        if server():
            return test()
        return f"not tried, the test pod did not start: {probe.reason('server')}"

    def pull():
        trouble = pushed_image and probe.pull(pushed_image, pull_config)
        return trouble and f"a pod cannot pull {pushed_image}: {trouble}"

    lines = []
    for topic, test in (
        ("leftovers of an earlier check", probe.clear),
        ("pod security", probe.level),
        ("network policies", lambda: beside(lambda: probe.policies(server()))),
        ("names", lambda: beside(lambda: probe.names(server(), **naming))),
        ("closed ranges", lambda: beside(lambda: probe.ranges(closed))),
        ("way in from outside", probe.entry),
        ("registry", pull),
        ("test objects of this check", probe.clear),
    ):
        try:
            trouble = test()
        except ClusterError as exc:
            trouble = str(exc)
        if trouble:
            lines.append(f"{topic}: {trouble}")
    return lines


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    params = module.params

    run = caller(module, params["kubeconfig"])
    probe = Probe(
        run,
        params["namespace"],
        params["image"],
        params["program"],
        params["timeout"],
    )
    naming = {key: params[key] for key in ("resolver", "domain", "dns_rule")}
    image, closed = params["pushed_image"], params["closed_ranges"]
    missing = tried(probe, image, params["pull_config"], naming, closed)
    module.exit_json(changed=False, missing=missing)


if __name__ == "__main__":
    main()
