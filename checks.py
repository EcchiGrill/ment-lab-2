from __future__ import annotations
import time
import requests

COMPARED_FIELDS = ("service", "image", "state", "started_at", "networks", "ports")


def network_map(snapshot: dict) -> dict[str, list[dict]]:
    """Таблиця «мережа -> підключені контейнери» за NetworkSettings.Networks."""
    table: dict[str, list[dict]] = {}
    for c in snapshot["containers"]:
        for n in c["networks"]:
            table.setdefault(n["name"], []).append({"service": c["service"], "ip": n["ip"]})
    return {k: sorted(v, key=lambda x: x["ip"]) for k, v in sorted(table.items())}


def port_policy(snapshot: dict, allowed: set[str]) -> dict:
    """Лише сервіси з `allowed` (веб-проксі) можуть мати прив'язку порту до хоста."""
    violations, published = [], {}
    for c in snapshot["containers"]:
        binds = [f"{p['host_ip'] or '*'}:{p['host_port']}->{p['container_port']}/{p['protocol']}"
                 for p in c["ports"]]
        if binds:
            published[c["service"]] = binds
        if binds and c["service"] not in allowed:
            violations.append({"service": c["service"], "id": c["id"][:12], "ports": binds})
    for svc in allowed:
        if svc not in published:
            violations.append({"service": svc, "id": "", "ports": [],
                               "reason": "веб-проксі не має опублікованого порту"})
    return {"ok": not violations, "published": published, "violations": violations,
            "message": "відповідає вимогам" if not violations else "виявлено порушення"}


def http_probe(url: str, timeout: float = 5) -> dict:
    """Один GET через веб-проксі; помилка мережі не перериває роботу, а фіксується в результаті."""
    t0 = time.perf_counter()
    try:
        r = requests.get(url, timeout=timeout)
    except requests.RequestException as exc:
        return {"ok": False, "status": None, "elapsed_s": round(time.perf_counter() - t0, 3),
                "error": type(exc).__name__}
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:200]}
    return {
        "ok": r.status_code == 200,
        "status": r.status_code,
        "elapsed_s": round(r.elapsed.total_seconds(), 4),
        "upstream": r.headers.get("X-Upstream-Addr", ""),
        "hits": body.get("hits"),
        "app_hostname": body.get("hostname"),
        "error": body.get("error"),
    }


def http_chain_check(url: str, timeout: float = 5) -> dict:
    """Два послідовні запити: лічильник у Redis має зрости -> працює ланцюжок proxy -> app -> db."""
    first = http_probe(url, timeout)
    second = http_probe(url, timeout)
    chain_ok = (first["ok"] and second["ok"]
                and isinstance(first["hits"], int) and isinstance(second["hits"], int)
                and second["hits"] > first["hits"])
    return {"url": url, "requests": [first, second], "chain_ok": chain_ok,
            "hits_delta": (second["hits"] - first["hits"]) if chain_ok else None}


def _as_set(value):
    """Списки порівнюються без урахування порядку елементів."""
    if isinstance(value, list):
        return frozenset(tuple(sorted(d.items())) if isinstance(d, dict) else d for d in value)
    return value


def compare(cli: dict, api: dict) -> dict:
    """Зіставлення контейнерів за повним ID і порівняння полів."""
    by_cli = {c["id"]: c for c in cli["containers"]}
    by_api = {c["id"]: c for c in api["containers"]}
    diffs = []
    for cid in sorted(by_cli.keys() - by_api.keys()):
        diffs.append({"id": cid, "service": by_cli[cid]["service"], "field": "presence",
                      "cli": "є", "api": "немає"})
    for cid in sorted(by_api.keys() - by_cli.keys()):
        diffs.append({"id": cid, "service": by_api[cid]["service"], "field": "presence",
                      "cli": "немає", "api": "є"})
    rows = []
    for cid in sorted(by_cli.keys() & by_api.keys()):
        a, b = by_cli[cid], by_api[cid]
        for f in COMPARED_FIELDS:
            same = _as_set(a[f]) == _as_set(b[f])
            rows.append({"id": cid, "service": a["service"], "field": f,
                         "cli": a[f], "api": b[f], "match": same})
            if not same:
                diffs.append({"id": cid, "service": a["service"], "field": f, "cli": a[f], "api": b[f]})
    return {"matched_ids": len(by_cli.keys() & by_api.keys()),
            "cli_count": len(by_cli), "api_count": len(by_api),
            "equal": not diffs, "rows": rows, "differences": diffs}


def classify_differences(diffs: list[dict], cli2: dict, api2: dict) -> list[dict]:
    """Повторне опитування обох джерел для перевірки відмінностей.

    Якщо в повторному знімку CLI і API збігаються -> відмінність спричинена зміною стану
    контейнера між опитуваннями; якщо розбіжність лишається -> помилка обробки даних.
    """
    recheck = compare(cli2, api2)
    still = {(d["id"], d["field"]) for d in recheck["differences"]}
    out = []
    for d in diffs:
        cause = ("помилка обробки (розбіжність повторюється)" if (d["id"], d["field"]) in still
                 else "зміна стану між опитуваннями (при повторному опитуванні CLI = API)")
        out.append({**d, "cause": cause})
    return out
