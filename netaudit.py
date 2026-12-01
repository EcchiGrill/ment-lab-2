#!/usr/bin/env python3
from __future__ import annotations
import argparse
import os
import socket
import sys
import time
from pathlib import Path
import docker
import paramiko
from checks import classify_differences, compare, http_chain_check, network_map, port_policy
from engine_api import collect_api, connect
from monitor import monitor
from report import print_summary, save_inventory, save_report
from ssh_cli import CommandError, RemoteDocker, SSHError, collect_cli, resolve_ssh_target


def cmd_check(a) -> int:
    with RemoteDocker(a.target) as rd:
        if a.cmd:
            print(rd.run(a.cmd), end="")
            return 0
        print(rd.run("docker info --format "
                     "'Server: {{.ServerVersion}}  OS: {{.OperatingSystem}}  Kernel: {{.KernelVersion}}  "
                     "Containers: {{.Containers}} (running {{.ContainersRunning}})'"), end="")
        print(rd.run("docker compose version"), end="")
        print(rd.run(f"docker compose -p {a.project} ps"), end="")
    return 0


def cmd_inventory(a) -> int:
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rd = RemoteDocker(a.target)
    client = connect(a.target)
    try:
        cli = collect_cli(rd, a.project)
        if a.pause_between:
            print(f"Пауза {a.pause_between} с між опитуваннями CLI та API ...")
            time.sleep(a.pause_between)
        api = collect_api(client, a.project)

        comparison = compare(cli, api)
        if comparison["differences"]:
            comparison["differences"] = classify_differences(
                comparison["differences"], collect_cli(rd, a.project), collect_api(client, a.project))

        checks = {
            "network_map": network_map(api),
            "port_policy": port_policy(api, set(a.allow_publish)),
            "http": http_chain_check(a.proxy_url, timeout=5),
            "comparison": comparison,
        }
    finally:
        rd.close()
        client.close()

    save_inventory(out / "inventory.json", cli, api, checks)
    save_report(out / "report.csv", cli, api, checks)
    print_summary(cli, api, checks)
    print(f"\nЗбережено: {out / 'inventory.json'}, {out / 'report.csv'}")
    ok = checks["port_policy"]["ok"] and checks["http"]["chain_ok"] and comparison["equal"]
    return 0 if ok else 1


def cmd_monitor(a) -> int:
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    client = connect(a.target)
    print(f"Моніторинг {a.project} кожні {a.interval} с -> {out / 'monitoring.csv'} (Ctrl+C - стоп)")
    try:
        monitor(client, a.project, a.proxy_url, a.interval, out / "monitoring.csv", a.count)
    finally:
        client.close()
    return 0


def main() -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--target", default=os.getenv("LAB_SSH_TARGET", "lab-host"),
                        help="SSH-ціль: аліас із ~/.ssh/config або user@host[:port] (за замовч. lab-host)")
    common.add_argument("--project", default="lab1", help="назва Compose-проєкту ЛР1")
    common.add_argument("--proxy-url", help="URL веб-проксі (за замовч. http://<HostName>:8080/)")
    common.add_argument("--out-dir", default="results", help="каталог для файлів результатів")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("check", parents=[common], help="перевірка SSH і Docker Engine")
    s.add_argument("--cmd", help="виконати довільну команду замість стандартних перевірок")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("inventory", parents=[common], help="інвентаризація, перевірки, порівняння CLI/API")
    s.add_argument("--allow-publish", nargs="+", default=["proxy"],
                   help="сервіси, яким дозволено публікувати порти на хост")
    s.add_argument("--pause-between", type=float, default=0,
                   help="пауза (с) між збором CLI та API - для демонстрації зміни стану")
    s.set_defaults(func=cmd_inventory)

    s = sub.add_parser("monitor", parents=[common], help="періодичний моніторинг (додаткове завдання)")
    s.add_argument("--interval", type=float, default=10, help="інтервал опитування, с")
    s.add_argument("--count", type=int, help="кількість ітерацій (за замовч. - до Ctrl+C)")
    s.set_defaults(func=cmd_monitor)

    a = p.parse_args()
    if not a.proxy_url:
        a.proxy_url = f"http://{resolve_ssh_target(a.target)['hostname']}:8080/"
    try:
        return a.func(a)
    except SSHError as exc:
        print(f"[ПОМИЛКА] Вузол недоступний: {exc}", file=sys.stderr)
        return 2
    except CommandError as exc:
        print(f"[ПОМИЛКА] Команда завершилась невдало: {exc}", file=sys.stderr)
        return 3
    except docker.errors.DockerException as exc:
        print(f"[ПОМИЛКА] Docker Engine API: {exc}", file=sys.stderr)
        return 4
    except (paramiko.SSHException, paramiko.ssh_exception.NoValidConnectionsError,
            TimeoutError, ConnectionRefusedError, socket.gaierror) as exc:
        print(f"[ПОМИЛКА] Вузол недоступний (Docker SDK через SSH): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
