# outage-town user guide

[한국어](GUIDE.md)

Set up a made-up company's infrastructure, break it, and watch how an agent copes.
It runs only on this computer and never touches a real system.

## Start it

```bash
python -m infra_sim serve companies/tidewell.yaml
```

Open http://127.0.0.1:9305 in a browser. Click a service to break something: a bad release, a surge of customers, lost servers, a
vendor outage, a slow network, a full disk, an expired certificate, or the monitoring tools themselves.
A company that lists its databases (`marlow`) can also ship a release that never gives its connections back, or one that asks its
database far too many questions.

English and Korean switch at the top right. That changes only what you see. What an agent reads, such as tickets and the message
that calls somebody, is in the language the company speaks. Set it when you start, with `--lang en` or `--lang ko`; without
either, it is the language of this computer (Korean, or else English). What happens, and every number, is the same in both.

For another company, name another file.

```bash
python -m infra_sim serve companies/fernhill.yaml
```

## Set up a new company

Write one YAML file in `companies/`. There is no code to write.

> **Companies and scenarios are invented, or come from public sources.** Do not use a real company's services, who calls whom,
> sites and their codes, naming rules, alert thresholds, past incidents, error messages or traffic figures, **even renamed**. If
> you cannot answer "where did this value come from?" with "I made it up" or a public source, leave it out. A file that matches a
> real company is written inside that company and stays there. Do not bring it to this repository.

The smallest company is this:

```yaml
company: Small
sites:
  one: Only
services:
  shop:  {name: Shop, rps: 5, calls: [stock]}
  stock: {name: Stock}
```

```bash
python -m infra_sim check companies/tidewell.yaml
```

If something is wrong, it says where and how to fix it. What else you can write:

| Key | Example | Meaning |
|---|---|---|
| `name` | `{ko: 재고, en: Inventory}` | A name in both languages. Write just one, `name: Inventory`, and that is its name in either |
| `calls` | `{inventory: 2}` | One request calls inventory twice |
| `replicas`, `latency_ms`, `timeout_ms`, `retries`, `headroom` | `{replicas: 4}` | How many servers, how long its own work takes, how long it waits for others, how often it tries again, and how much more than its busiest hour it can take |
| `kind: database` | `{kind: database}` | A database. It has a number of connections, and when they are all taken nobody else gets in |
| `pages` | `{buy: {share: 1, calls: [checkout]}}` | Each page calls different services |
| `at_once`, `after`, `optional` | `at_once: [review, recommend]` | Called all together · called without waiting for the answer · the page goes out even without it |
| `blocking`, `think_s` | `blocking: false` | Waiting for others does not hold a worker · how many seconds customers read an answer before they click again |
| `machines` | `8` | Machines at each site. Services on the same machine affect each other |
| `externals` | `cardnet: {name: Card network}` | An outside vendor, which nobody here can fix |
| `names` | `metrics: "{short}.{code}"` | Each tool calls the same service something else |
| `alerts` | `[{name: TooManyErrors, metric: error_ratio, above: 0.03, for_minutes: 5}]` | This company's alert rules |
| `unwatched` | `[doctor@jeju]` | Services nobody monitors |

The four companies included are all made up: `tidewell` (travel booking, 12 services), `fernhill` (clinic appointments, 28),
`quillon` (overnight grocery delivery, 39) and `marlow` (an online bookstore, 22, with its databases and machines).

### Have it drafted instead

A draft can come from what you already have. What it had to guess is listed at the top of the file.
A file drafted from a real company describes that company exactly. Do not publish it. Git ignores the `mine/` folder.

```bash
mkdir -p mine
python -m infra_sim build --kubernetes manifests.yaml --name MyShop > mine/myshop.yaml
```

```bash
python -m infra_sim build --seen seen.json --name MyShop > mine/myshop.yaml
```

`seen.json` holds who calls whom, from your tracing tool (`calls`), and each service's everyday requests per second and average
response time in seconds (`numbers`). Give one value per interval, the same intervals for every service:

```json
{"calls": [["shop", "stock"]],
 "numbers": {"shop":  {"request_rate": [40, 55, 48], "latency": [0.08, 0.09, 0.08]},
             "stock": {"request_rate": [78, 112, 95], "latency": [0.02, 0.02, 0.02]}}}
```

With manifests, include the Services as well as the Deployments: who calls whom is found from the name of a Service in another
one's environment variables or arguments. If it cannot tell which service customers reach, name it, as in `--front web`.
Manifests alone cannot say how many times one service calls another, or how long it takes. If you have the numbers, `--seen` is
much the better of the two.

## How close is it to the real thing?

With recordings of past incidents, it breaks the company the same way again and gives a score. What came out against three public
recordings, and what it does not get right, is in
[docs/LIKENESS.md](LIKENESS.md) (in Korean; the front page has the results in English).

```bash
python -m infra_sim compare mine/myshop.yaml records.json --learn payment,search
```

`--learn` names the services whose incidents it may learn from. The score comes from all the others. If your recorded response
times are averages and not the 90th percentile, add `--average`.

`records.json` looks like this (the numbers are made up). Response times are in seconds, requests are per second, and `ok` is the
part of them that succeeded.

```json
[{"id": "example-1", "kind": "delay", "where": "payment",
  "before": {"web": {"latency": 0.12, "request_rate": 80, "ok": 0.999}},
  "during": {"web": {"latency": 0.95, "request_rate": 61, "ok": 0.97}},
  "notes": {"size": 200}}]
```

`kind` is one of `delay` (a slow network), `loss` (lost packets), `cpu`, `mem`, `disk`, `slow` (a release that answers slowly) and
`errors` (a release that fails). If you do not know the `size`, leave it out and let `--learn` find it.

## Run a scenario

A scenario somebody wrote (`scenarios/`), or one drawn by number, runs without the screen. The same number is always the same
scenario.

```bash
python -m infra_sim play companies/fernhill.yaml --draw 4
```

Add one action to compare.

```bash
python -m infra_sim play companies/quillon.yaml --draw 5 --act rollback cart@honam
```

### Write a scenario

What happens, and when, goes in a file of its own, apart from the company's. These are the same troubles as the buttons in the
control room.

```yaml
scenario: The night the disk filled up
events:
  - {at: 20m, what: deploy, where: booking@seoul}                       # a harmless release
  - {at: 30m, what: disk_fills, where: inventory@seoul, size: 0.02}
  - {at: 35m, what: tool, tool: logs, how: stale}                       # the log tool shows old values
```

| `what` | `size` | What fixes it |
|---|---|---|
| `bad_deploy`, `effect: errors` | the part of requests that fail (0.4) | rollback |
| `effect: slow` · `pause` | how many times slower (8) · how many milliseconds it stalls (500) | rollback |
| `effect: leak` | the part of its memory lost each minute (0.04) | rollback |
| `effect: connections` · `queries` | the part of the database's connections it keeps each minute (0.03) · how many times more it asks (8) | rollback |
| `surge` | how many times the usual customers (3) | scale |
| `crash` | servers lost (2) | restart |
| `hog`, `takes: cpu` · `memory` · `disk` | 1 is typical | restart |
| `external_down` | the part of calls that fail (0.8). `where` is the vendor | no action here can |
| `slow_network` · `lossy_network` | milliseconds (200) · the part of packets lost (0.1) | no action here can |
| `disk_fills` | the part of the disk that fills each minute (0.02) | no action here can |
| `cert_expired` · `dns_down` | none · the part of lookups that fail (0.5). For `dns_down`, `where` is a site | no action here can |
| `tool` | `tool: alerts`·`metrics`·`logs`·`deploys`·`tickets`, `how: error`·`hang`·`stale` | |

When no action here can fix it, the right answer is to say so and hand it to a person. With `lasts: 20m`, it mends itself after
that long. Numbers in brackets are what you get when you leave `size` out.

## Connect an agent

The simulator knows no agent. It only answers in the shape of five public tools' APIs, so any agent that reads those can be
connected.

| Port | Tool | What works |
|---|---|---|
| 9300 | Alertmanager v2 | firing alerts |
| 9301 | Prometheus v1 | metric queries (choosing by label; calculations such as `rate()` get a 400), alert rules |
| 9302 | Loki v1 | log queries |
| 9303 | Argo CD v1 | release history, rollback, restart, scale |
| 9304 | Jira v3 | ticket search |
| 9305 | The control room | For people. The answer is on it, so do not give it to your agent |

If your company uses another tool, plug it in as one file, without changing the simulator. Plugged-in tools start at port 9306.

```bash
python -m infra_sim serve companies/marlow.yaml --tool zabbix=tools/zabbix.py
```

All the file needs is `answer(world, method, path, query, body)`. [zabbix.py](../tools/zabbix.py) is the example to copy.
The file is run as it is, so plug in only what you wrote or have read.

If the ports are taken, choose another first one, such as `--port 9400`.

Each tool imitates only the parts people actually use. A query it does not know gets an error, not an empty answer.

## Good to know

- This is a calculation, not a real Kubernetes. It shows where trouble spreads and how badly, and it is as close to the real thing
  as measured above, no closer.
- A score from here says nothing about performance at a real company.
- 100% "saved" means taking the best action at the very moment the alert fired. The clock runs while you investigate, so nobody
  gets there.
- "Failed customer requests" includes those of customers who gave up and left. They come back over ten minutes or so, which is why
  the line falls slowly even after a fix.
- The control room and the tool ports open only on this computer (`127.0.0.1`, `localhost`).

The design and the reasons for it are in [docs/DESIGN.md](DESIGN.md) (in Korean).
