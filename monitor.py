from __future__ import annotations
import csv
import time
from pathlib import Path
import docker
from checks import http_probe
from engine_api import project_containers
from model import now_iso


def monitor(client: docker.DockerClient, project: str, url: str, interval: float,
            out: Path, count: int | None = None):
    containers = {c.labels["com.docker.compose.service"]: c for c in project_containers(client, project)}
    services = sorted(containers)
    fields = ["timestamp", *services, "http_status", "http_time_s", "detail"]
    new_file = not out.exists()
    with out.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            w.writeheader()
        print(" | ".join(fields))
        n = 0
        try:
            while count is None or n < count:
                started = time.monotonic()
                row = {"timestamp": now_iso()}
                for svc in services:
                    try:
                        containers[svc].reload()
                        row[svc] = containers[svc].attrs["State"]["Status"]
                    except docker.errors.NotFound:
                        fresh = {c.labels["com.docker.compose.service"]: c
                                 for c in project_containers(client, project)}
                        containers.update(fresh)
                        row[svc] = fresh[svc].status if svc in fresh else "absent"
                r = http_probe(url, timeout=5)
                row["http_status"] = r["status"] if r["status"] is not None else "ERR"
                row["http_time_s"] = r["elapsed_s"]
                row["detail"] = (f"hits={r['hits']}" if r.get("hits") is not None
                                 else (r.get("error") or "")[:60])
                w.writerow(row)
                f.flush()
                print(" | ".join(str(row[k]) for k in fields))
                n += 1
                time.sleep(max(0.0, interval - (time.monotonic() - started)))
        except KeyboardInterrupt:
            print("\nМоніторинг зупинено (Ctrl+C).")
