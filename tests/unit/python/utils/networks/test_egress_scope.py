from __future__ import annotations

import unittest
from typing import Any

from utils.networks.egress_scope import scope_networks
from utils.networks.egress_scope_views import (
    compose_findings,
    inspect_breaching,
    inspect_findings,
    joined_networks,
    mounted_volumes,
)
from utils.networks.render import BRIDGE_NAME_OPTION

ROLE = "web-app-agent"
OWN = "agent"
BRIDGE = "wgs0123456789ab"
SUBNET = "192.168.240.0/24"
COMPOSITIONS = "/opt/compose/"
INSTANCE = f"{COMPOSITIONS}{OWN}/"
CA_FILE = "/etc/infinito.example/ca/root-ca.crt"
WRITABLE = [f"{INSTANCE}config/", f"{INSTANCE}volumes/"]
SCOPE = {
    OWN: {
        "bridge": BRIDGE,
        "subnet": SUBNET,
        "writable": WRITABLE,
        "readable": [INSTANCE, CA_FILE],
    }
}
DNS = ["10.128.0.1", "10.128.0.2"]
DOCKER_SOCK = "/var/run/docker.sock"
GATEWAY = {"Gateway": "192.168.240.1"}
REFUSED_SOURCES = (
    "/etc",
    "/dev",
    "/sys",
    "/sys/fs/cgroup",
    "/var/lib/docker",
    "/run/docker",
    "/var/run/docker",
    "/run/user/1000",
    "/var/run/docker.sock",
    "/run",
    "/",
    "/proc/1/root",
    "/opt/compose",
    "/opt/compose/other/data",
    f"{INSTANCE}../other",
    "/etc/infinito.example/ca",
    "relative/path",
)
WRITABLE_SOURCES = (
    f"{INSTANCE}volumes/data",
    f"{INSTANCE}config/manifest.webmanifest",
    f"{COMPOSITIONS}/{OWN}//config/",
)
READ_ONLY_SOURCES = (
    INSTANCE.rstrip("/"),
    f"{INSTANCE}compose.yml",
    f"{INSTANCE}.env/env",
    CA_FILE,
)


def _network(name: str = OWN, **fields: Any) -> dict:
    return {
        "Name": name,
        "Driver": "bridge",
        "Options": {BRIDGE_NAME_OPTION: BRIDGE},
        "IPAM": {"Config": [{"Subnet": SUBNET}]},
        **fields,
    }


NETWORKS = [_network(), _network("agent_backend")]


def _inspected(networks: tuple[str, ...] = (OWN,), **host: Any) -> dict:
    mounts = host.pop("Mounts", [])
    return {
        "Id": "c1",
        "Name": "/agent-app",
        "Config": {"Labels": {"com.docker.compose.project": OWN}},
        "HostConfig": {"NetworkMode": OWN, "Dns": DNS, **host},
        "NetworkSettings": {"Networks": dict.fromkeys(networks, GATEWAY)},
        "Mounts": mounts,
    }


def _bound(source: str, rw: bool = True) -> list[dict]:
    return [{"Type": "bind", "Source": source, "Destination": "/x", "RW": rw}]


def _own_network(**fields: Any) -> dict:
    return {
        "name": OWN,
        "driver": "bridge",
        "driver_opts": {BRIDGE_NAME_OPTION: BRIDGE},
        "ipam": {"config": [{"subnet": SUBNET}]},
        **fields,
    }


def _config(declared: dict | None = None, top: dict | None = None, **service: Any):
    return {
        "name": OWN,
        "services": {"app": {"dns": list(reversed(DNS)), **service}},
        "networks": {
            "default": _own_network(),
            "backend": {"name": "agent_backend", "internal": True},
            **(declared or {}),
        },
        **(top or {}),
    }


def _inspect(
    container: dict, networks: list[dict] = NETWORKS, volumes: list | None = None
) -> list[str]:
    return inspect_findings([container], SCOPE, networks, volumes, DNS)


def _compose(config: dict) -> list[str]:
    return compose_findings(config, SCOPE, DNS)


def _bind(source: str, read_only: bool = False) -> dict:
    return {"type": "bind", "source": source, "target": "/x", "read_only": read_only}


class TestScopeNetworks(unittest.TestCase):
    def test_each_role_keeps_to_its_bridge_subnet_and_instance_directory(
        self,
    ) -> None:
        found = scope_networks(
            [ROLE], {ROLE: BRIDGE}, {ROLE: SUBNET}, COMPOSITIONS, [CA_FILE, ""]
        )
        self.assertEqual(SCOPE, found)
        empty = scope_networks([ROLE], {}, {}, COMPOSITIONS, [])
        self.assertEqual(
            {"bridge": "", "subnet": "", "writable": WRITABLE, "readable": [INSTANCE]},
            empty[OWN],
        )


class TestRunningContainers(unittest.TestCase):
    def test_a_container_inside_its_scope_passes(self) -> None:
        for label, container in {
            "own network": _inspected(),
            "no network at all": _inspected((), NetworkMode="none", Dns=[]),
            "a safe capability": _inspected(CapAdd=["CAP_CHOWN", "setuid"]),
            "no new privileges": _inspected(SecurityOpt=["no-new-privileges:true"]),
            "own namespaces": _inspected(
                CgroupnsMode="private", IpcMode="private", PidMode="", UTSMode=""
            ),
            "the default runtime and a local log": _inspected(
                Runtime="runc", LogConfig={"Type": "journald"}, Sysctls={}
            ),
            "a tmpfs": _inspected(Mounts=[{"Type": "tmpfs", "Source": ""}]),
            "a plain named volume": _inspected(
                Mounts=[{"Type": "volume", "Name": "data", "Source": "/var/lib/x"}]
            ),
        }.items():
            with self.subTest(label):
                volumes = [{"Name": "data", "Driver": "local", "Options": None}]
                self.assertEqual([], _inspect(container, volumes=volumes))
        self.assertEqual([], inspect_findings(None, SCOPE, None, None, DNS))

    def test_each_breach_is_one_finding(self) -> None:
        for label, (container, breaches) in {
            "host mode": (_inspected((), NetworkMode="host"), 1),
            "another container's namespace": (
                _inspected((), NetworkMode="container:abc"),
                1,
            ),
            "an internal network beside the scope": (
                _inspected((OWN, "agent_backend")),
                1,
            ),
            "the docker bridge": (_inspected(("bridge",), NetworkMode="bridge"), 2),
            "no resolvers": (_inspected(Dns=[]), 1),
            "another resolver": (_inspected(Dns=["9.9.9.9"]), 1),
            "privileged": (_inspected(Privileged=True), 1),
            "host pid": (_inspected(PidMode="host"), 1),
            "another container's pid": (_inspected(PidMode="container:x"), 1),
            "host ipc": (_inspected(IpcMode="host"), 1),
            "another container's ipc": (_inspected(IpcMode="container:x"), 1),
            "shareable ipc": (_inspected(IpcMode="shareable"), 1),
            "host user namespace": (_inspected(UsernsMode="host"), 1),
            "host cgroup namespace": (_inspected(CgroupnsMode="host"), 1),
            "host uts": (_inspected(UTSMode="host"), 1),
            "seccomp unconfined": (_inspected(SecurityOpt=["seccomp=unconfined"]), 1),
            "apparmor unconfined": (_inspected(SecurityOpt=["apparmor=unconfined"]), 1),
            "volumes from": (_inspected(VolumesFrom=["other"]), 1),
            "a device": (
                _inspected(Devices=[{"PathOnHost": "/dev/net/tun"}]),
                1,
            ),
            "a device cgroup rule": (_inspected(DeviceCgroupRules=["c 10:200 rwm"]), 1),
            "a gpu request": (
                _inspected(DeviceRequests=[{"Driver": "nvidia", "Count": -1}]),
                1,
            ),
            "another runtime": (_inspected(Runtime="nvidia"), 1),
            "a cgroup parent": (_inspected(CgroupParent="/system.slice"), 1),
            "a sysctl": (_inspected(Sysctls={"net.ipv4.ip_forward": "1"}), 1),
            "a remote log driver": (_inspected(LogConfig={"Type": "syslog"}), 1),
            "a bind in Binds only": (_inspected(Binds=["/etc:/host-etc:ro"]), 1),
            "a cluster mount of the engine socket": (
                _inspected(Mounts=[{"Type": "cluster", "Source": DOCKER_SOCK}]),
                1,
            ),
            "an npipe mount": (
                _inspected(Mounts=[{"Type": "npipe", "Source": "x"}]),
                1,
            ),
            "a writable CA bind in Binds only": (
                _inspected(Binds=[f"{CA_FILE}:/ca"]),
                1,
            ),
            "privileged without a network": (
                _inspected((), NetworkMode="none", Privileged=True),
                1,
            ),
        }.items():
            with self.subTest(label):
                self.assertEqual(breaches, len(_inspect(container)))

    def test_only_safe_capabilities_pass(self) -> None:
        for cap in ("SYS_MODULE", "sys_admin", "CAP_BPF", "SYS_PTRACE", "NET_RAW"):
            with self.subTest(cap=cap):
                self.assertEqual(1, len(_inspect(_inspected(CapAdd=[cap]))))

    def test_binds_pass_only_inside_the_allowlist(self) -> None:
        for source in REFUSED_SOURCES:
            with self.subTest(source=source):
                mounts = _bound(source, rw=False)
                self.assertEqual(1, len(_inspect(_inspected(Mounts=mounts))))
        for source in READ_ONLY_SOURCES:
            with self.subTest(source=source, rw=True):
                mounts = _bound(source)
                self.assertEqual(1, len(_inspect(_inspected(Mounts=mounts))))
            with self.subTest(source=source, rw=False):
                mounts = _bound(source, rw=False)
                self.assertEqual([], _inspect(_inspected(Mounts=mounts)))
        for source in WRITABLE_SOURCES:
            with self.subTest(source=source):
                self.assertEqual([], _inspect(_inspected(Mounts=_bound(source))))
        unflagged = [{"Type": "bind", "Source": CA_FILE, "Destination": "/ca"}]
        self.assertEqual(1, len(_inspect(_inspected(Mounts=unflagged))))

    def test_a_named_volume_passes_only_local_and_unbound(self) -> None:
        mount = [{"Type": "volume", "Name": "data", "Source": "/var/lib/x"}]
        for label, volume in {
            "bound to the engine's directory": {
                "Driver": "local",
                "Options": {"type": "none", "o": "bind", "device": "/var/run"},
            },
            "bound to the instance root": {
                "Driver": "local",
                "Options": {"type": "none", "o": "bind", "device": INSTANCE},
            },
            "another driver": {"Driver": "nfs", "Options": {}},
            "uninspected": None,
        }.items():
            with self.subTest(label):
                volumes = [{"Name": "data", **volume}] if volume else []
                found = _inspect(_inspected(Mounts=mount), volumes=volumes)
                self.assertEqual(1, len(found))
        inside = {"type": "none", "o": "bind", "device": f"{INSTANCE}volumes/data"}
        volumes = [{"Name": "data", "Driver": "local", "Options": inside}]
        self.assertEqual([], _inspect(_inspected(Mounts=mount), volumes=volumes))

    def test_a_refused_volume_names_its_option_keys_only(self) -> None:
        mount = [{"Type": "volume", "Name": "data", "Source": "/var/lib/x"}]
        options = {
            "type": "cifs",
            "o": "username=u,password=hunter2",
            "device": "//nas/x",
        }
        volumes = [{"Name": "data", "Driver": "local", "Options": options}]
        (finding,) = _inspect(_inspected(Mounts=mount), volumes=volumes)
        self.assertNotIn("hunter2", finding)
        self.assertIn("device", finding)

    def test_the_scope_network_must_be_the_scope_s_own_bridge(self) -> None:
        for label, network in {
            "macvlan": _network(Driver="macvlan"),
            "another bridge name": _network(Options={BRIDGE_NAME_OPTION: "br-x"}),
            "no bridge name": _network(Options={}),
            "another subnet": _network(IPAM={"Config": [{"Subnet": "10.9.0.0/24"}]}),
            "a second IPv4 subnet": _network(
                IPAM={"Config": [{"Subnet": SUBNET}, {"Subnet": "10.9.0.0/24"}]}
            ),
        }.items():
            with self.subTest(label):
                self.assertEqual(1, len(_inspect(_inspected(), [network])))
        self.assertEqual(3, len(_inspect(_inspected(), [])))
        dual = _network(IPAM={"Config": [{"Subnet": SUBNET}, {"Subnet": "fd00::/64"}]})
        self.assertEqual([], _inspect(_inspected(), [dual]))

    def test_only_breaching_containers_are_named_for_removal(self) -> None:
        bad = {**_inspected(Privileged=True), "Id": "c2"}
        found = inspect_breaching([_inspected(), bad], SCOPE, NETWORKS, [], DNS)
        self.assertEqual(["c2"], found)
        self.assertEqual(
            [], inspect_breaching([_inspected()], SCOPE, NETWORKS, [], DNS)
        )

    def test_joined_networks_and_mounted_volumes_are_listed_once(self) -> None:
        mounts = [{"Type": "volume", "Name": "data"}, {"Type": "bind", "Name": ""}]
        containers = [
            _inspected((OWN, "postgres"), Mounts=mounts),
            _inspected((OWN,), Mounts=mounts),
        ]
        self.assertEqual([OWN, "postgres"], joined_networks(containers))
        self.assertEqual(["data"], mounted_volumes(containers))
        self.assertEqual([], joined_networks(None))
        self.assertEqual([], mounted_volumes(None))


class TestRenderedCompose(unittest.TestCase):
    def test_a_service_inside_its_scope_passes(self) -> None:
        for label, service in {
            "implicit default": {},
            "default by key": {"networks": {"default": None}},
            "default as a list": {"networks": ["default"]},
            "no network at all": {"network_mode": "none", "dns": []},
            "a safe capability": {"cap_add": ["NET_BIND_SERVICE"]},
            "no new privileges": {"security_opt": ["no-new-privileges:true"]},
            "a bind inside the instance": {
                "volumes": [_bind(f"{INSTANCE}volumes/data")]
            },
            "a named volume": {"volumes": ["data:/data"]},
            "volume, tmpfs and image mounts": {
                "volumes": [
                    {"type": "volume", "source": "data", "target": "/d"},
                    {"type": "tmpfs", "target": "/t"},
                    {"type": "image", "source": "img:1", "target": "/i"},
                ]
            },
            "own namespaces": {"ipc": "private", "cgroup": "private"},
            "the default runtime and a local log": {
                "runtime": "runc",
                "logging": {"driver": "journald", "options": {"tag": "x"}},
            },
            "a build of the instance": {
                "build": {"context": INSTANCE, "dockerfile": "Dockerfile", "args": {}},
                "pull_policy": "never",
            },
            "its env file": {"env_file": [{"path": f"{INSTANCE}.env/env"}]},
            "harmless keys": {
                "image": "x",
                "restart": "always",
                "healthcheck": {"test": ["CMD", "true"]},
                "ports": [{"target": 80}],
                "mem_limit": "1g",
                "x-note": "free",
            },
        }.items():
            with self.subTest(label):
                top = {"volumes": {"data": {}}}
                self.assertEqual([], _compose(_config(top=top, **service)))
        self.assertEqual([], compose_findings(None, SCOPE, DNS))

    def test_each_breach_is_one_finding(self) -> None:
        for label, (service, breaches) in {
            "host mode": ({"network_mode": "host"}, 1),
            "another service's namespace": ({"network_mode": "service:db"}, 1),
            "the docker bridge": ({"network_mode": "bridge"}, 2),
            "an internal network beside the scope": (
                {"networks": {"default": {}, "backend": {}}},
                1,
            ),
            "an undeclared network": ({"networks": {"default": {}, "x": {}}}, 1),
            "no resolvers": ({"dns": None}, 1),
            "one resolver as a string": ({"dns": "9.9.9.9"}, 1),
            "privileged": ({"privileged": True}, 1),
            "host pid": ({"pid": "host"}, 1),
            "another container's pid": ({"pid": "container:x"}, 1),
            "another service's pid": ({"pid": "service:db"}, 1),
            "host ipc": ({"ipc": "host"}, 1),
            "another container's ipc": ({"ipc": "container:x"}, 1),
            "another service's ipc": ({"ipc": "service:db"}, 1),
            "host user namespace": ({"userns_mode": "host"}, 1),
            "host cgroup namespace": ({"cgroup": "host"}, 1),
            "host uts": ({"uts": "host"}, 1),
            "seccomp unconfined": ({"security_opt": ["seccomp=unconfined"]}, 1),
            "sys module": ({"cap_add": ["cap_sys_module"]}, 1),
            "volumes from": ({"volumes_from": ["db"]}, 1),
            "a device": ({"devices": [{"source": "/dev/fuse", "target": "/f"}]}, 1),
            "a device string": ({"devices": ["/dev/net/tun:/dev/net/tun"]}, 1),
            "a device cgroup rule": ({"device_cgroup_rules": ["c 10:200 rwm"]}, 1),
            "a privileged post_start hook": (
                {"post_start": [{"command": ["sh"], "privileged": True}]},
                1,
            ),
            "a pre_stop hook": ({"pre_stop": [{"command": ["sh"]}]}, 1),
            "another runtime": ({"runtime": "nvidia"}, 1),
            "gpus": ({"gpus": "all"}, 1),
            "reserved devices": (
                {
                    "deploy": {
                        "resources": {
                            "reservations": {"devices": [{"capabilities": ["gpu"]}]}
                        }
                    }
                },
                1,
            ),
            "a cgroup parent": ({"cgroup_parent": "/system.slice"}, 1),
            "a sysctl": ({"sysctls": {"net.ipv4.ip_forward": 1}}, 1),
            "sysctls as a list": ({"sysctls": ["a.b=1", "c.d=2"]}, 2),
            "a remote log driver": ({"logging": {"driver": "gelf"}}, 1),
            "an unknown key": ({"storage_opt": {"size": "1G"}}, 1),
            "an unknown build key": (
                {"build": {"context": INSTANCE, "ssh": ["default"]}},
                1,
            ),
            "a build of the host": ({"build": {"context": "/etc"}}, 1),
            "a Dockerfile outside the instance": (
                {"build": {"context": INSTANCE, "dockerfile": "../../../etc/x"}},
                1,
            ),
            "a remote build context": ({"build": "https://example.org/x.git"}, 1),
            "an env file of the host": ({"env_file": ["/etc/shadow"]}, 1),
            "a cluster mount of the engine socket": (
                {
                    "volumes": [
                        {"type": "cluster", "source": DOCKER_SOCK, "target": "/s"}
                    ]
                },
                1,
            ),
            "an npipe mount": ({"volumes": [{"type": "npipe", "source": "x"}]}, 1),
            "an unknown mount type": ({"volumes": [{"type": "x", "target": "/s"}]}, 1),
            "a mount without a type": ({"volumes": [{"target": "/s"}]}, 1),
        }.items():
            with self.subTest(label):
                self.assertEqual(breaches, len(_compose(_config(**service))))

    def test_a_build_cache_is_read_only_from_a_registry_or_the_allowlist(
        self,
    ) -> None:
        for entry, breaches in {
            "registry.example/app:1": 0,
            "type=registry,ref=registry.example/app:cache": 0,
            f"type=local,src={INSTANCE}cache": 0,
            "type=local,src=/etc": 1,
            "type=local,src=cache": 1,
            "type=local": 1,
            f"type=local,src={INSTANCE}cache,src=/etc": 1,
            "TYPE=Local,SRC=/etc": 1,
            "type=gha": 1,
            "src=/etc": 1,
        }.items():
            with self.subTest(entry):
                build = {"context": INSTANCE, "cache_from": [entry]}
                self.assertEqual(breaches, len(_compose(_config(build=build))))
        cache_to = {"context": INSTANCE, "cache_to": [f"type=local,dest={INSTANCE}"]}
        self.assertEqual(1, len(_compose(_config(build=cache_to))))

    def test_binds_pass_only_inside_the_allowlist(self) -> None:
        for source in REFUSED_SOURCES[:-1]:
            for label, volume in {
                "long": _bind(source, read_only=True),
                "short": f"{source}:/x:ro",
            }.items():
                with self.subTest(source=source, syntax=label):
                    found = _compose(_config(volumes=[volume]))
                    self.assertEqual(1, len(found))
        for source in READ_ONLY_SOURCES:
            for label, (volume, breaches) in {
                "long rw": (_bind(source), 1),
                "short rw": (f"{source}:/x", 1),
                "short rw flag": (f"{source}:/x:rw", 1),
                "long ro": (_bind(source, read_only=True), 0),
                "short ro": (f"{source}:/x:ro,z", 0),
            }.items():
                with self.subTest(source=source, syntax=label):
                    found = _compose(_config(volumes=[volume]))
                    self.assertEqual(breaches, len(found))
        for source in WRITABLE_SOURCES:
            with self.subTest(source=source):
                self.assertEqual([], _compose(_config(volumes=[f"{source}:/x"])))

    def test_project_volumes_secrets_and_configs_keep_to_the_allowlist(
        self,
    ) -> None:
        engine = {"type": "none", "o": "bind", "device": "/var/run"}
        for label, top in {
            "a volume bound to the engine's directory": {
                "volumes": {"engine": {"driver_opts": engine}}
            },
            "a volume bound to the instance root": {
                "volumes": {"root": {"driver_opts": {**engine, "device": INSTANCE}}}
            },
            "an external volume": {"volumes": {"shared": {"external": True}}},
            "an external volume on the engine": {
                "volumes": {"shared": {"external": True, "driver_opts": engine}}
            },
            "another volume driver": {"volumes": {"nfs": {"driver": "rexray"}}},
            "a remote mount": {
                "volumes": {"nfs": {"driver_opts": {"type": "nfs", "o": "addr=x"}}}
            },
            "a secret of the docker socket": {
                "secrets": {"sock": {"file": "/var/run/docker.sock"}}
            },
            "a config from /etc": {"configs": {"passwd": {"file": "/etc/passwd"}}},
        }.items():
            with self.subTest(label):
                self.assertEqual(1, len(_compose(_config(top=top))))
        inside = {"type": "none", "o": "bind", "device": f"{INSTANCE}volumes/data"}
        for top in (
            {"volumes": {"data": {"driver_opts": inside}}},
            {"configs": {"manifest": {"file": f"{INSTANCE}config/manifest"}}},
            {"configs": {"ca": {"file": CA_FILE}}},
            {"secrets": {"token": {"environment": "TOKEN"}}},
        ):
            with self.subTest(top=top):
                self.assertEqual([], _compose(_config(top=top)))

    def test_the_scope_network_must_stay_the_scope_s_own_bridge(self) -> None:
        for label, network in {
            "macvlan by override": _own_network(driver="macvlan"),
            "ipvlan by override": _own_network(driver="ipvlan"),
            "another bridge name": _own_network(
                driver_opts={BRIDGE_NAME_OPTION: "br-x"}
            ),
            "no bridge name": _own_network(driver_opts={}),
            "another subnet": _own_network(
                ipam={"config": [{"subnet": "10.9.0.0/24"}]}
            ),
            "no subnet": _own_network(ipam={}),
        }.items():
            with self.subTest(label):
                self.assertEqual(1, len(_compose(_config({"default": network}))))
        external = {"name": OWN, "external": True}
        self.assertEqual(3, len(_compose(_config({"default": external}))))
        self.assertEqual([], _compose(_config({"default": _own_network()})))

    def test_both_views_judge_the_same_shape_alike(self) -> None:
        shapes = (
            ({"networks": {"default": {}, "backend": {}}}, _inspected((OWN, "x"))),
            ({"network_mode": "host"}, _inspected((), NetworkMode="host")),
            ({"dns": ["9.9.9.9"]}, _inspected(Dns=["9.9.9.9"])),
            ({"privileged": True}, _inspected(Privileged=True)),
            ({"cap_add": ["SYS_ADMIN"]}, _inspected(CapAdd=["SYS_ADMIN"])),
            ({"volumes": ["/etc:/e"]}, _inspected(Mounts=_bound("/etc"))),
            ({"volumes": [f"{CA_FILE}:/ca"]}, _inspected(Mounts=_bound(CA_FILE))),
            ({"volumes": [f"{INSTANCE}:/i"]}, _inspected(Mounts=_bound(INSTANCE))),
            ({"volumes_from": ["db"]}, _inspected(VolumesFrom=["db"])),
            ({"uts": "host"}, _inspected(UTSMode="host")),
            ({"pid": "container:x"}, _inspected(PidMode="container:x")),
            ({"ipc": "container:x"}, _inspected(IpcMode="container:x")),
            ({"runtime": "nvidia"}, _inspected(Runtime="nvidia")),
            ({"gpus": "all"}, _inspected(DeviceRequests=[{"Driver": "nvidia"}])),
            ({"cgroup_parent": "/x"}, _inspected(CgroupParent="/x")),
            ({"sysctls": {"a.b": 1}}, _inspected(Sysctls={"a.b": "1"})),
            (
                {"logging": {"driver": "syslog"}},
                _inspected(LogConfig={"Type": "syslog"}),
            ),
            (
                {"volumes": [{"type": "cluster", "source": DOCKER_SOCK}]},
                _inspected(Mounts=[{"Type": "cluster", "Source": DOCKER_SOCK}]),
            ),
            ({}, _inspected()),
        )
        for service, inspected in shapes:
            with self.subTest(service=service):
                self.assertEqual(
                    len(_compose(_config(**service))),
                    len(_inspect(inspected, [*NETWORKS, {"Name": "x"}])),
                )


if __name__ == "__main__":
    unittest.main()
