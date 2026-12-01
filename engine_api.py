from __future__ import annotations
import docker
from model import normalize_container, now_iso


def connect(target: str) -> docker.DockerClient:
    """target - аліас із ~/.ssh/config або user@host; SDK тунелює API через SSH (paramiko)."""
    return docker.DockerClient(base_url=f"ssh://{target}", version="auto", timeout=10)


def project_containers(client: docker.DockerClient, project: str):
    return client.containers.list(
        all=True,
        filters={"label": f"com.docker.compose.project={project}"},
    )


def container_to_record(container) -> dict:
    attrs = container.attrs
    nets = {name: n.get("IPAddress", "") for name, n in
            (attrs["NetworkSettings"].get("Networks") or {}).items()}
    ports = []
    # {"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}, ...], "6379/tcp": None}
    for cport, bindings in (attrs["NetworkSettings"].get("Ports") or {}).items():
        for b in bindings or []:
            ports.append({"container_port": cport, "host_ip": b["HostIp"], "host_port": b["HostPort"]})
    return normalize_container(
        service=container.labels["com.docker.compose.service"],
        cid=container.id,
        image=attrs["Config"]["Image"],
        state=attrs["State"]["Status"],
        started_at=attrs["State"]["StartedAt"],
        networks=nets,
        ports=ports,
    )


def collect_api(client: docker.DockerClient, project: str) -> dict:
    """Знімок Compose-проєкту, зібраний через Docker Engine API."""
    containers = [container_to_record(c) for c in project_containers(client, project)]
    return {"source": "api", "host": client.info()["Name"], "project": project,
            "collected_at": now_iso(), "containers": sorted(containers, key=lambda c: c["service"])}
