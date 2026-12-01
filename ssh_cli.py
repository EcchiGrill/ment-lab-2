from __future__ import annotations
import os
import shlex
import socket
import paramiko
from model import normalize_container, now_iso

CMD_TIMEOUT = 10  # с, тайм-аут на виконання однієї команди


class SSHError(Exception):
    """Вузол недоступний або не вдалося автентифікуватися."""


class CommandError(Exception):
    """Команда на хості завершилась з ненульовим кодом."""

    def __init__(self, cmd: str, code: int, stderr: str):
        super().__init__(f"'{cmd}' -> exit {code}: {stderr.strip()}")
        self.cmd, self.code, self.stderr = cmd, code, stderr


def resolve_ssh_target(target: str) -> dict:
    """'alias' | 'user@host' | 'user@host:port' -> параметри для paramiko з урахуванням ~/.ssh/config."""
    user, _, hostport = target.rpartition("@")
    host, _, port = hostport.partition(":")
    params = {"hostname": host, "port": int(port) if port else 22, "username": user or None}

    cfg_path = os.path.expanduser("~/.ssh/config")
    if os.path.exists(cfg_path):
        cfg = paramiko.SSHConfig.from_path(cfg_path).lookup(host)
        params["hostname"] = cfg.get("hostname", host)
        if not port and "port" in cfg:
            params["port"] = int(cfg["port"])
        if not user and "user" in cfg:
            params["username"] = cfg["user"]
        if "identityfile" in cfg:
            params["key_filename"] = cfg["identityfile"]
    return params


class RemoteDocker:
    """SSH-сесія до Linux-хоста, на якому розгорнуто ЛР1."""

    def __init__(self, target: str, connect_timeout: int = 5):
        self.target = target
        self.params = resolve_ssh_target(target)
        self.client = paramiko.SSHClient()
        self.client.load_system_host_keys()                       
        self.client.set_missing_host_key_policy(paramiko.RejectPolicy())
        try:
            self.client.connect(**self.params, timeout=connect_timeout,
                                banner_timeout=connect_timeout, auth_timeout=connect_timeout)
        except (socket.timeout, TimeoutError, OSError, paramiko.SSHException) as exc:
            raise SSHError(f"SSH {self.params['hostname']}:{self.params['port']} недоступний: "
                           f"{type(exc).__name__}: {exc}") from exc

    def run(self, cmd: str, timeout: int = CMD_TIMEOUT) -> str:
        """Виконує команду, повертає stdout; ненульовий код -> CommandError."""
        _, stdout, stderr = self.client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode()
        err = stderr.read().decode()
        code = stdout.channel.recv_exit_status()
        if code != 0:
            raise CommandError(cmd, code, err)
        return out

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def parse_ps(text: str) -> list[dict]:
    """'<ID> <IMAGE> <STATE>' на рядок."""
    rows = []
    for line in text.splitlines():
        if line.strip():
            cid, image, state = line.split(maxsplit=2)
            rows.append({"id": cid, "image": image, "state": state.strip()})
    return rows


def parse_networks(text: str) -> dict[str, str]:
    """'<network> <ip>' на рядок (ip може бути порожнім для зупиненого контейнера)."""
    nets = {}
    for line in text.splitlines():
        parts = line.split()
        if parts:
            nets[parts[0]] = parts[1] if len(parts) > 1 else ""
    return nets


def parse_port(text: str) -> list[dict]:
    """'80/tcp -> 0.0.0.0:8080' та '80/tcp -> [::]:8080'."""
    ports = []
    for line in text.splitlines():
        if "->" not in line:
            continue
        cport, host = (s.strip() for s in line.split("->"))
        host_ip, _, host_port = host.rpartition(":")
        ports.append({"container_port": cport, "host_ip": host_ip, "host_port": host_port})
    return ports


def collect_cli(rd: RemoteDocker, project: str) -> dict:
    """Знімок Compose-проєкту, зібраний через Docker CLI."""
    hostname = rd.run("hostname").strip()
    ps_out = rd.run(
        f"docker ps -a --no-trunc --filter label=com.docker.compose.project={shlex.quote(project)} "
        "--format '{{.ID}} {{.Image}} {{.State}}'"
    )
    containers = []
    for row in parse_ps(ps_out):
        cid = row["id"]
        service, started_at = rd.run(
            "docker inspect --format "
            "'{{index .Config.Labels \"com.docker.compose.service\"}} {{.State.StartedAt}}' " + cid
        ).split()
        nets = parse_networks(rd.run(
            "docker inspect --format "
            "'{{range $name, $network := .NetworkSettings.Networks}}"
            "{{println $name $network.IPAddress}}{{end}}' " + cid
        ))
        ports = parse_port(rd.run(f"docker port {cid}"))
        containers.append(normalize_container(
            service=service, cid=cid, image=row["image"], state=row["state"],
            started_at=started_at, networks=nets, ports=ports,
        ))
    return {"source": "cli", "host": hostname, "project": project,
            "collected_at": now_iso(), "containers": sorted(containers, key=lambda c: c["service"])}
