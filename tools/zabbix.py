"""One more tool, plugged in from outside: the few calls of Zabbix's public JSON-RPC API that a reader
of problems needs. ``infra_sim`` knows nothing of it, and nothing in there was changed for it.

    python -m infra_sim serve company.yaml --tool zabbix=tools/zabbix.py

Every service at a site is a host group with one host in it. Problems are what the company's alert
rules say about it; items are its numbers.
"""

FOLLOWS = "metrics"  # its agents sit on the same machines: when the metrics break, so does this
SEVERITY = {"warn": "2", "page": "4"}


def answer(world, method, path, query, body):
    from infra_sim.tools import Reply

    if path != "/api_jsonrpc.php" or method != "POST":
        raise Reply(404, {"error": "not found"})
    ask = body if isinstance(body, dict) else {}
    done = {"jsonrpc": "2.0", "id": ask.get("id")}
    call = CALLS.get(ask.get("method"))
    if call is None:
        said = {"code": -32602, "message": "Invalid params.", "data": f'Incorrect API "{ask.get("method")}".'}  # fmt: skip
        return {**done, "error": said}
    return {**done, "result": call(world, _watched(world), ask.get("params") or {})}


def _watched(world) -> dict[str, str]:
    """Group id → the service it is. Nobody watching a service means Zabbix has never heard of it."""
    return {str(100 + i): u for i, u in enumerate(world.units) if world.watched(u)}


def _groups(world, ids, params):
    return [{"groupid": g, "name": world.company.called("metrics", u)} for g, u in ids.items()]


def _hosts(world, ids, params):
    wanted = params.get("groupids") or list(ids)
    return [
        {"hostid": g, "host": world.company.called("metrics", u), "status": "0"}
        for g, u in ids.items()
        if g in map(str, wanted)
    ]


def _problems(world, ids, params):
    wanted = [str(g) for g in params.get("groupids") or ids]
    return [
        {
            "eventid": f"{g}{int(f.since)}",
            "name": f"{f.rule.name}: {f.rule.says}",
            "severity": SEVERITY.get(f.rule.severity, "3"),
            "clock": str(int(world.when(f.since).timestamp())),
        }
        for g in wanted
        for f in world.firing()
        if f.unit == ids.get(g)
    ]


def _items(world, ids, params):
    rows = []
    for h in [str(h) for h in params.get("hostids") or ids]:
        for metric in world.history.get(ids.get(h), {}):
            value = world.value(ids[h], metric)
            if value is not None:
                rows.append({"hostid": h, "key_": metric, "lastvalue": f"{value:g}"})
    return rows


CALLS = {
    "hostgroup.get": _groups,
    "host.get": _hosts,
    "problem.get": _problems,
    "item.get": _items,
}
