from __future__ import annotations
import csv
import json
from pathlib import Path
from checks import port_policy

CSV_FIELDS = ["section", "check", "service", "container_id", "cli", "api", "result", "details"]


def _fmt(v) -> str:
    if isinstance(v, list):
        if v and isinstance(v[0], dict) and "name" in v[0]:
            return " ".join(f"{n['name']}={n['ip'] or '-'}" for n in v)
        if v and isinstance(v[0], dict) and "host_port" in v[0]:
            return " ".join(f"{p['host_ip']}:{p['host_port']}->{p['container_port']}/{p['protocol']}"
                            for p in v)
        return "-" if not v else " ".join(map(str, v))
    return "" if v is None else str(v)


def save_inventory(path: Path, cli: dict, api: dict, checks: dict):
    data = {"snapshots": {"cli": cli, "api": api}, "checks": checks}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_report(path: Path, cli: dict, api: dict, checks: dict):
    rows = []
    add = lambda **kw: rows.append({k: _fmt(kw.get(k, "")) for k in CSV_FIELDS})

    add(section="snapshot", check="host/project", cli=f"{cli['host']}/{cli['project']}",
        api=f"{api['host']}/{api['project']}", result="OK",
        details=f"cli at {cli['collected_at']}; api at {api['collected_at']}")

    for net, members in checks["network_map"].items():
        add(section="network", check="мережа -> контейнери", service=net,
            api=", ".join(f"{m['service']}({m['ip'] or '-'})" for m in members), result="INFO")

    pol = checks["port_policy"]
    cli_binds = {c["service"]: port_policy(cli, set())["published"].get(c["service"], []) for c in cli["containers"]}
    for c in api["containers"]:
        binds = pol["published"].get(c["service"], [])
        bad = any(v["service"] == c["service"] for v in pol["violations"])
        add(section="ports", check="публікація портів на хост", service=c["service"],
            container_id=c["id"][:12], cli=" ".join(cli_binds.get(c["service"], [])) or "-",
            api=" ".join(binds) or "-",
            result="ПОРУШЕННЯ" if bad else "OK")
    add(section="ports", check="підсумок", result="OK" if pol["ok"] else "FAIL", details=pol["message"])

    http = checks["http"]
    for i, r in enumerate(http["requests"], 1):
        add(section="http", check=f"GET #{i} {http['url']}", result="OK" if r["ok"] else "FAIL",
            details=f"status={r['status']} time={r['elapsed_s']}s hits={r.get('hits')} "
                    f"upstream={r.get('upstream', '')} {r.get('error') or ''}".strip())
    add(section="http", check="proxy -> app -> db", result="OK" if http["chain_ok"] else "FAIL",
        details=f"hits +{http['hits_delta']}" if http["chain_ok"] else "лічильник не змінився")

    cmp_ = checks["comparison"]
    for r in cmp_["rows"]:
        add(section="cli_vs_api", check=r["field"], service=r["service"], container_id=r["id"][:12],
            cli=r["cli"], api=r["api"], result="MATCH" if r["match"] else "DIFF")
    for d in cmp_["differences"]:
        if d["field"] == "presence":
            add(section="cli_vs_api", check="presence", service=d["service"], container_id=d["id"][:12],
                cli=d["cli"], api=d["api"], result="DIFF", details=d.get("cause", ""))
    add(section="cli_vs_api", check="підсумок", cli=cmp_["cli_count"], api=cmp_["api_count"],
        result="EQUAL" if cmp_["equal"] else "DIFF",
        details="; ".join(f"{d['service']}.{d['field']}: {d.get('cause', '')}" for d in cmp_["differences"])
        or f"зіставлено за ID: {cmp_['matched_ids']}")

    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)


def print_summary(cli: dict, api: dict, checks: dict):
    print(f"\n== Знімок: host={api['host']} project={api['project']}")
    print(f"{'SERVICE':8} {'ID':14} {'IMAGE':20} {'STATE':9} {'STARTED (UTC)':28} NETWORKS / PORTS")
    for c in api["containers"]:
        print(f"{c['service']:8} {c['id'][:12]:14} {c['image']:20} {c['state']:9} {c['started_at']:28} "
              f"{_fmt(c['networks'])} | {_fmt(c['ports'])}")

    print("\n== Мережа -> підключені контейнери")
    for net, members in checks["network_map"].items():
        print(f"{net:14} " + ", ".join(f"{m['service']} ({m['ip'] or '-'})" for m in members))

    pol = checks["port_policy"]
    print("\n== Публікація портів:", pol["message"])
    for svc, binds in pol["published"].items():
        print(f"   {svc}: {', '.join(binds)}")
    for v in pol["violations"]:
        print(f"   ПОРУШЕННЯ: {v['service']} {v['id']} {', '.join(v['ports'])} {v.get('reason', '')}")

    http = checks["http"]
    print(f"\n== HTTP через веб-проксі {http['url']}")
    for i, r in enumerate(http["requests"], 1):
        print(f"   #{i}: status={r['status']} time={r['elapsed_s']} s hits={r.get('hits')} "
              f"upstream={r.get('upstream')} {r.get('error') or ''}")
    print("   proxy -> app -> db:", f"OK (hits +{http['hits_delta']})" if http["chain_ok"] else "FAIL")

    cmp_ = checks["comparison"]
    print(f"\n== CLI vs API: CLI={cmp_['cli_count']} API={cmp_['api_count']} "
          f"зіставлено за ID={cmp_['matched_ids']} -> {'ЗБІГАЮТЬСЯ' if cmp_['equal'] else 'Є ВІДМІННОСТІ'}")
    for d in cmp_["differences"]:
        print(f"   {d['service']} {d['id'][:12]} {d['field']}: CLI={_fmt(d['cli'])} | API={_fmt(d['api'])}"
              f"\n      -> {d.get('cause', '')}")
