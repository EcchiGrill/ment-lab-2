from __future__ import annotations
from datetime import datetime, timezone


def now_iso() -> str:
    """Поточний час машини керування з часовим поясом, ISO 8601."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def norm_time(value: str) -> str:
    """'2026-11-30T21:56:01.123456789Z' -> '2026-11-30T21:56:01.123456Z' (UTC, мікросекунди).

    Docker повертає наносекунди, а datetime підтримує лише мікросекунди,
    тому дробова частина обрізається до 6 знаків в обох джерелах однаково.
    """
    if not value or value.startswith("0001-01-01"):
        return ""
    main, _, frac = value.rstrip("Z").partition(".")
    frac = (frac + "000000")[:6]
    dt = datetime.fromisoformat(f"{main}.{frac}").replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def norm_ports(ports: list[dict]) -> list[dict]:
    """Прив'язки портів: однакові назви полів і типи, IPv6 без квадратних дужок, сортування."""
    res = []
    for p in ports:
        cport, _, proto = p["container_port"].partition("/")
        res.append({
            "container_port": int(cport),
            "protocol": proto or "tcp",
            "host_ip": p["host_ip"].strip("[]"),
            "host_port": int(p["host_port"]),
        })
    return sorted(res, key=lambda x: (x["container_port"], x["protocol"], x["host_ip"], x["host_port"]))


EMPTY_IP = {"", "invalid", "<no value>"}


def norm_networks(nets: dict[str, str]) -> list[dict]:
    """Мережі контейнера: зупинений контейнер не має IP - в обох джерелах це порожній рядок."""
    return [{"name": n, "ip": "" if ip in EMPTY_IP else ip} for n, ip in sorted(nets.items())]


def normalize_container(*, service, cid, image, state, started_at, networks, ports) -> dict:
    return {
        "service": service,
        "id": cid,
        "image": image,
        "state": state.lower(),
        "started_at": norm_time(started_at),
        "networks": norm_networks(networks),
        "ports": norm_ports(ports),
    }
