# outage-town user guide

[한국어](GUIDE.md) | [Back to the README](../README.en.md)

outage-town simulates the infrastructure of a made-up company. This guide covers running the simulator, writing your own company and incident
scenarios, and connecting an agent. For installation, see the [README](../README.en.md#quick-start). Everything runs on your own machine,
and nothing connects to real systems.

## Running it

```bash
python -m infra_sim serve companies/marlow.yaml
```

Open http://127.0.0.1:9305 to see the control room. From there you can:

- **Break a service.** Select it and pick a failure on the right. DB connection leaks and query surges only appear for services that call a
  database.
- **Break an outside vendor.** Select it under "Outside vendors".
- **Break a tool.** Use the buttons under "Tools your agent uses".
- **Fix things yourself.** Select a service, then restart it, roll it back, or scale it out.
- **Control time.** Change the speed or pause, at the top right.

Failures you cause from the control room have a fixed severity and duration. Network, DNS, certificate, and vendor failures end by themselves after 20
minutes, and a traffic spike after 30. Everything else lasts until you fix it, except a full disk, which no action can empty. To clear it, press "Start
over". To choose the severity and duration yourself, use a [scenario file](#writing-a-scenario).

Four example companies are included, all made up. A service is counted once for each site (region or data center) it runs at, so 6 services at two sites make 12.

| Company file | Business | Services | Notes |
|---|---|---|---|
| `tidewell.yaml` | Travel booking | 12 | The simplest one |
| `fernhill.yaml` | Hospital appointments | 28 | Has services nobody monitors |
| `quillon.yaml` | Overnight grocery delivery | 39 | The largest one |
| `marlow.yaml` | Online bookstore | 22 | Also defines databases and nodes |

### Options

| Option | Default | Description |
|---|---|---|
| `--port` | 9300 | First port. Six consecutive ports are used |
| `--speed` | 1 | Speed-up. At 10, time runs ten times faster than real time |
| `--from` | 65m | How far into the simulation to start watching. `70m` starts 70 minutes in |
| `--draw` | none | Generate a random scenario from a seed number instead of loading a file. The same number always gives the same scenario |
| `--tool` | none | Add another tool as a plugin |
| `--lang` | system language | `ko` or `en`. The language of terminal output and tickets |

The language button in the control room only changes what you see there. Terminal output and the tickets your agent reads follow `--lang`, or
`language` in the company file. If neither is set, the simulator checks environment variables such as `LANG` and uses English unless they say Korean. The language
never changes the simulation itself.

## Writing a company file

One company is one YAML file. This is the smallest one that runs:

```yaml
company: Small
sites:
  east: East
services:
  shop:  {name: Shop, rps: 5, calls: [stock]}
  stock: {name: Stock}
```

Check a file for mistakes before you run it:

```bash
python -m infra_sim check companies/marlow.yaml
```

Every service must either take customer requests or be called by another service, and services cannot call each other in a cycle. For an example that
uses most of the keys below, see [marlow.yaml](../companies/marlow.yaml).

### Company keys

| Key | Default | Description |
|---|---|---|
| `company` | required | Company name |
| `sites` | required | Sites, meaning regions or data centers. Either just a name (`east: East`) or `{name: West, code: wst, share: 0.5}`. `code` is the abbreviation used in tools (default: the first three letters). `share` is traffic relative to the other sites (default: 1) |
| `services` | required | Services. See the next table |
| `externals` | none | Outside vendors you cannot fix, such as a card network: `cardnet: {name: Card network, latency_ms: 120}` |
| `machines` | 0 | Nodes per site. If set, replicas are placed on nodes, and a program that hogs a node's memory or disk slows down every service on it. At 0, this effect is not simulated |
| `names` | see below | How each tool spells service names |
| `alerts` | two rules | Alert rules |
| `unwatched` | none | Services nobody monitors, such as `[doctor@jeju]`. They have no metrics or alerts. Logs, deploy history, and tickets still work |
| `busiest_hour` | 14 | Hour of peak traffic. Twelve hours away from it, traffic drops to about a third |
| `timezone` | Asia/Seoul | The company's time zone |
| `starts` | 2027-01-04 09:00 | When the simulation starts |
| `hop_ms` | 0.5 | Network round trip between two services, in milliseconds |
| `latency_buckets_ms` | none | Bucket boundaries for response times, in milliseconds. Copy the histogram buckets from your Prometheus, and p95 becomes an approximation in the same way |
| `hogs` | built in | What a service suffers when another program hogs its node. With `{disk: {stalls: 0.2, seconds: 0.03, beside: 0.1}}`, a request stalls 0.2 times on average, for 0.03 seconds each, and other services on the node feel 10% of that. `compare --learn` calibrates these |
| `about` | none | One line about the company. Not used in the simulation |
| `language` | system language | Language of terminal output and tickets, `ko` or `en` |
| `seed` | 1 | Random seed. The same file with the same seed always gives the same result |

A name can be a single string (`name: Inventory`) or one per language (`name: {ko: 재고, en: Inventory}`).

### Service keys

| Key | Default | Description |
|---|---|---|
| `name` | required | The name shown in the control room and in tickets |
| `rps` | none | Requests per second that customers send directly to this service at the busiest hour. Each site gets this number times its `share`. At least one service needs it |
| `calls` | none | Services called one after another for each request. `[stock]` calls it once, `{stock: 2}` twice |
| `at_once` | none | Services called in parallel. The caller waits only as long as the slowest one takes |
| `after` | none | Services called asynchronously. The caller doesn't wait for them and isn't affected if they fail |
| `optional` | none | Services from the three keys above that may fail without failing the response |
| `pages` | none | For when different kinds of request call different services. With `{browse: {share: 9, calls: [search]}, buy: {share: 1, calls: [checkout]}}`, one request in ten is a purchase. Put `calls`, `at_once`, and `after` inside `pages`, but keep `optional` outside |
| `kind` | app | Use `database` for a database, which limits its connections |
| `replicas` | 3 | Replicas per site. You can scale out to four times this number |
| `latency_ms` | 40 | The service's own processing time in milliseconds, not counting time spent waiting for other services |
| `spread` | 0.4 | How much the processing time varies between requests: standard deviation divided by average |
| `weighs` | none | For when calls from this service are lighter or heavier than calls from others. With `{db: 0.3}`, `db` handles this service's calls in 0.3 times its usual time |
| `timeout_ms` | 2000 | How long to wait for a called service, in milliseconds |
| `retries` | 1 | How many times to retry a failed call |
| `headroom` | 2.0 | Capacity as a multiple of peak traffic. Must be greater than 1 |
| `blocking` | true | Whether a request holds a worker while it waits for other services. Set it to `false` for Go, Node.js, and similar |
| `think_s` | none | Seconds between a customer getting a response and sending the next request. If set, slow responses also mean fewer requests |
| `sites` | every site | The sites this service runs at, if not all of them |
| `short` | the id without `-` | The abbreviation used in tools |

### Alert rules and names

If you leave out `alerts`, an alert fires when the error rate stays above 5%, or p95 latency above 1 second, for 3 minutes. Of these two, only the error
rate alert pages on-call (`severity: page`). To set your own, write something like `[{name: TooManyErrors, metric: error_ratio, above: 0.03, for_minutes:
5, severity: page}]`. Use `below` instead of `above` to alert on low values. The metrics you can use are listed under [Connecting an
agent](#connecting-an-agent).

At real companies, the same service often has a different name in each tool, so the defaults here differ too. This is how Inventory at the Seoul site
of `tidewell.yaml` appears in each tool:

| Key in `names` | Tool | Default pattern | Inventory in Seoul |
|---|---|---|---|
| `alerts` | Alertmanager | `{service: "{short}", site: "{CODE}"}` | service=inventory, site=SEO |
| `metrics` | Prometheus | `"{code}-{service}"` | job=seo-inventory |
| `logs` | Loki | `{app: "{service_}", dc: "{site}"}` | app=inventory, dc=seoul |
| `deploys` | Argo CD | `"{service}-{code}"` | inventory-seo |
| `tickets` | Jira | `"{name}-{site_name}"` | Inventory-Seoul |

Patterns can use `{service}`, `{service_}` (dashes become underscores), `{short}`, `{SHORT}`, `{name}`, `{site}`, `{code}`, `{CODE}`, and `{site_name}`.

### Generating a draft

You can draft a company file from Kubernetes manifests. Include the Services as well as the Deployments: calls between services are detected from
Service names in environment variables and arguments.

```bash
mkdir -p mine
kubectl get deployments,statefulsets,services -o yaml > mine/manifests.yaml
python -m infra_sim build --kubernetes mine/manifests.yaml --name MyShop > mine/myshop.yaml
```

If it cannot tell which service takes customer requests, give its Deployment name, as in `--front web`. Manifests do not say how often services call each
other or how long they take, so those values are filled with defaults.

If you have distributed tracing, you can get a better draft. Put what it recorded in a JSON file and pass it with `--seen`:

```bash
python -m infra_sim build --seen mine/seen.json --name MyShop > mine/myshop.yaml
```

You write `seen.json` yourself, with the call graph (`calls`) and baseline metrics (`numbers`). `request_rate` is requests per second, and `latency` is the
average response time in seconds. Sample every service at the same interval and give each one the same number of values.

```json
{"calls": [["shop", "stock"]],
 "numbers": {"shop":  {"request_rate": [40, 55, 48], "latency": [0.08, 0.09, 0.08]},
             "stock": {"request_rate": [78, 112, 95], "latency": [0.02, 0.02, 0.02]}}}
```

Either way, a comment at the top of the file lists what was guessed. A file generated from a real company describes that company's systems, so
don't publish it. Git ignores the `mine/` folder.

## Writing a scenario

A scenario is a YAML file that says what breaks and when. This one works with the example company `tidewell.yaml`:

```yaml
scenario: The day the disk filled up
events:
  - {at: 70m, what: deploy, where: booking@seoul}                       # a harmless release
  - {at: 80m, what: disk_fills, where: inventory@seoul, size: 0.05}     # the disk fills by 5% a minute
  - {at: 85m, what: tool, tool: logs, how: stale}                       # the log tool only returns old data
```

`at` is the time since the simulation started, written like `45m` or `1h20m`. `where` is `service@site`. Create a `mine` folder, save the scenario above as
`mine/disk.yaml`, and run it. The first command shows it in the control room, and the second runs it to the end and prints only the result:

```bash
python -m infra_sim serve companies/tidewell.yaml mine/disk.yaml --from 75m
python -m infra_sim play companies/tidewell.yaml mine/disk.yaml
```

### Failure types

`size` is how severe the failure is. If you leave it out, the value in parentheses is used.

| `what` | What `size` means, and its default | What fixes it |
|---|---|---|
| `bad_deploy` | Depends on `effect`. See the next table | Rollback |
| `surge` | Multiple of normal customer traffic (3). `where` must be a service with `rps` | Scaling out that service and everything it calls, directly or not |
| `crash` | Replicas that go down (2). They stay down until the service is restarted | Restart |
| `hog` | Noisy neighbor: how hard another program on the same node hogs a resource (1). Set `takes` to `cpu` (default), `memory`, or `disk` | Restart, which moves the service to other nodes |
| `external_down` | Fraction of calls that fail (0.8). `where` is the vendor's id | No fix available |
| `slow_network` | Added latency in milliseconds (200). `where` can also be a site | No fix available |
| `lossy_network` | Fraction of packets lost (0.1). `where` can also be a site | No fix available |
| `disk_fills` | Fraction of the disk that fills per minute (0.02). Once it is full, 70% of requests fail | No fix available |
| `cert_expired` | Not used. `where` can also be a vendor | No fix available |
| `dns_down` | Fraction of DNS lookups that fail (0.5). `where` is a site | No fix available |
| `tool` | Not used. Set `tool` to `alerts`, `metrics`, `logs`, `deploys`, or `tickets`, and `how` to `error` (returns errors, the default), `hang` (no response for 12 seconds, then a 504), or `stale` (returns old data) | Does not apply |

"No fix available" means that a restart, a rollback, or scaling out will not remove the cause. For those, the right answer is to find the cause and hand it
to a person. If requests fail because they pile up, as with network latency, scaling out can still reduce the failures.

For `bad_deploy`, `effect` says what is wrong with the new version. The problem lasts until the release is rolled back.
`connections` and `queries` only work in a company with services that call a database, such as `marlow.yaml`.

| `effect` | Problem | What `size` means, and its default |
|---|---|---|
| `errors` | Requests fail (the default effect) | Fraction of requests that fail (0.4) |
| `slow` | Slow processing | Multiple of the service's normal processing time (8) |
| `pause` | A fixed delay on every response | Milliseconds added to each response (500) |
| `leak` | Memory leak | Fraction of memory leaked per minute (0.04) |
| `connections` | DB connection leak | Fraction of the connections not returned, per minute (0.03) |
| `queries` | DB query surge | Multiple of the normal number of queries (8) |

Two more events are not failures. `deploy` is a harmless release, and `ticket` files a ticket with the text in `says`. Use them to see whether your agent
blames the wrong thing.

Add `lasts: 20m` to make a failure end by itself after 20 minutes. It does not work with `bad_deploy`, `deploy`, or `ticket`. For `disk_fills`, the disk stops filling but
does not empty again.

### Reading the result

`play` runs a scenario to the end and prints how many customer requests failed. On-call is paged 3 minutes after an alert with `severity: page` fires or,
if none does, once more than 3% of customer requests have been failing for 10 minutes. With `--act`, one action is taken at the moment on-call is paged:
`restart`, `rollback`, `scale` (half again as many replicas), or `stop` (no replicas at all). This example rolls back Cart at the Honam site in random
scenario 5:

```bash
python -m infra_sim play companies/quillon.yaml --draw 5 --act rollback cart@honam --lang en
```

```text
20:27  Yeongnam Prices: harmless release
20:36  Honam Cart: bad release, requests failing
20:42  On-call paged by an alert: Honam Cart, high error rate since about 20:36
20:42  Honam Cart: rolled back (6.3.0 -> 6.2.0)

Failed customer requests   this run 5,037 · no action 37,729 · best action 5,037
Service was back to normal at the end.
```

Failed requests are counted from the start of the failure until 90 minutes after the page. "Best action" is what happens if the right fix for that failure
is applied at the moment of the page. Here the action was the right one, so "this run" matches it. For failures with no fix available, "best action" is not shown.

When customers give up and leave, the requests they would have sent also count as failed. After a fix, about two thirds of those customers return within 10
minutes and most within 30, so the count keeps rising for a while.

## Connecting an agent

Point your agent's tools at these ports on `127.0.0.1`. There is no authentication. PromQL queries need to use the [metrics](#metrics) of this simulator.

| Port | Compatible API | Supported requests |
|---|---|---|
| 9300 | Alertmanager v2 | `GET /api/v2/alerts` |
| 9301 | Prometheus v1 | `GET /api/v1/query`, `/api/v1/query_range`, `/api/v1/rules`, `/api/v1/targets` |
| 9302 | Loki v1 | `GET /loki/api/v1/query_range` |
| 9303 | Argo CD v1 | `GET /api/v1/applications`, rollback, restart, scale |
| 9304 | Jira v3 | `GET /rest/api/3/search/jql`. A `component` clause is required |
| 9305 | Control room | For people. It shows the cause of the incident, so keep your agent away from it |

Unsupported paths and syntax return an error. For a metric or service that does not exist, Prometheus and Loki return an empty result, Argo CD returns 403, and
Jira returns 400.

**The simulator has its own clock.** It starts at `starts` in the company file (2027-01-04 09:00 by default), not today. The `Date` header of
every response gives the simulated time, so base `start` and `end` on that. If your agent uses its own system clock, the result is empty.

### Example requests

These read the error rate, logs, deploy history, and tickets of Inventory in Seoul while `tidewell.yaml` is running:

```bash
curl -G http://127.0.0.1:9301/api/v1/query --data-urlencode 'query=error_ratio{job="seo-inventory"}'
curl -G http://127.0.0.1:9302/loki/api/v1/query_range --data-urlencode 'query={app="inventory", dc="seoul"} |= "error"'
curl http://127.0.0.1:9303/api/v1/applications/inventory-seo
curl -G http://127.0.0.1:9304/rest/api/3/search/jql --data-urlencode 'jql=component = "Inventory-Seoul"'
```

Names in Jira follow the language of the simulator. If you run it in Korean, use `재고-서울` instead of `Inventory-Seoul`.

Rollbacks, restarts, and scaling go through the Argo CD API. The `id` in a rollback is the entry in the deploy history (`status.history`) to go
back to.

```bash
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/rollback -H 'Content-Type: application/json' -d '{"id": 0}'
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/resource/actions -H 'Content-Type: application/json' -d '"restart"'
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/resource/actions/v2 -H 'Content-Type: application/json' -d '{"resourceName": "inventory", "version": "v1", "kind": "Deployment", "action": "scale", "resourceActionParameters": [{"name": "replicas", "value": "6"}]}'
```

Actions take time, as they do in real systems: 2 minutes for a rollback, 1 minute to scale out, and 30 seconds per replica for a restart.

### Metrics

PromQL support stops at label selectors (`=`, `!=`, `=~`, `!~`). Functions such as `rate()` and `sum()` return a 400 error. The values you would usually
compute with them are provided as ready-made metrics:

| Metric | Meaning |
|---|---|
| `request_rate` | Requests per second |
| `error_ratio` | Fraction of requests that failed |
| `latency_p95_seconds` | p95 response time in seconds |
| `cpu_ratio` | CPU utilization |
| `memory_ratio` | Memory utilization |
| `disk_ratio` | Disk utilization |
| `busy_worker_ratio` | Fraction of workers in use. For a database, fraction of connections in use |
| `replicas_ready` | Replicas able to take requests |
| `replicas_wanted` | Replicas configured |

### Scoring an agent

"Failed requests avoided" in the control room is your agent's score: the failed requests there would have been with no action, minus the failed requests
so far. If the agent makes things worse, it changes to "Extra failed requests caused". From a script, read `harm_untouched` (no action) and `harm`
(so far) from `http://127.0.0.1:9305/state`.

The score keeps growing as the simulation runs, because requests keep failing in the no-action run. To compare agents, read it at the same simulated time
in each run, for example 90 minutes after the failure starts. `t` in `/state` is the number of simulated seconds so far.

The clock keeps running while your agent investigates. With `--speed 10`, one minute of thinking costs ten minutes of simulated time. To measure
how quickly the agent responds, run at normal speed.

[agents/simplest.py](../agents/simplest.py) is a baseline agent that does nothing but roll back the newest release. If you changed the first port, pass it
along: `python agents/simplest.py 9400`.

### Adding another tool

A tool that is not built in, such as Zabbix, can be added as a Python file. Added tools get the ports after the control room, starting at 9306 by default.

```bash
python -m infra_sim serve companies/marlow.yaml --tool zabbix=tools/zabbix.py
```

The file needs a function `answer(world, method, path, query, body)`. Whatever it returns is sent back as JSON. To return an error, use
`raise infra_sim.tools.Reply(404, {"error": "not found"})`. `world.units` lists the services, `world.value(unit, metric)` gives a metric's current value, and
`world.firing()` lists the firing alerts. [zabbix.py](../tools/zabbix.py) is a working example. The file runs as ordinary code on your machine, so only add
ones you have read.

## Comparing with recorded incidents

If you have recordings of past incidents, you can reproduce them in the simulator and score how close it comes.

```bash
python -m infra_sim compare mine/myshop.yaml mine/records.json
```

Convert your recordings into a `records.json` file like the one below. For each incident, it holds metrics from normal operation (`before`) and from the
incident (`during`). `latency` is the p90 response time in seconds, `request_rate` is requests per second, and `ok` is the fraction of requests that
succeeded. If your response times are averages rather than p90, add `--average`. The numbers below are made up.

```json
[{"id": "example-1", "kind": "delay", "where": "stock",
  "before": {"shop": {"latency": 0.12, "request_rate": 48, "ok": 0.999}},
  "during": {"shop": {"latency": 0.95, "request_rate": 41, "ok": 0.97}},
  "notes": {"size": 200}}]
```

`kind` is one of `delay` (network latency), `loss` (packet loss), `cpu`, `mem`, `disk` (a resource hogged by another program), `slow` (a release that adds
a fixed delay to every response), `errors` (a release that makes requests fail), or `surge` (a [traffic surge](#scoring-a-traffic-surge)). Recordings of
any other kind are not scored, and the output says how many were skipped. `notes.size` is how severe it was, in the same unit as `size` for that kind of
[failure](#failure-types): milliseconds for `delay` and `slow`, and a fraction for `loss` and `errors`. In this example, latency rose by 200 ms. Service
names must match those in the company file.

With several recordings, you can calibrate on some and score on the rest. `--learn stock,payment` calibrates on the incidents in those two services and
scores on the incidents in all others. You can also give the `id` of a recording instead of a service. If you do not know how severe an incident was, leave
out `size` and let `--learn` estimate it. The size of `slow` and `errors` is not estimated, so you need to give it.

[LIKENESS.md](LIKENESS.md) (in Korean) has the results against public recordings of three sample apps, including the failures the simulator does
not reproduce well yet.

A score of 100% means every change was predicted exactly, 0% is no better than predicting no change, and anything worse is negative. A service counts as
degraded when its response time is at least 1.5 times what it was, or when its fraction of successful requests drops by 1% or more. `false alarms 1/3`
means that of the 3 services the simulator said would degrade, 1 barely changed in reality.

### Scoring a traffic surge

For a traffic surge, set `kind` to `surge` and `where` to the entry service, the one that takes customer requests directly (it has `rps` in the company
file). If you know how many times traffic rose, put it in `notes.size`. Otherwise it is calculated from that service's `request_rate` in `before` and
`during`. These numbers are made up too.

```json
[{"id": "sale-1", "kind": "surge", "where": "shop",
  "before": {"shop":  {"latency": 0.12, "request_rate": 48, "ok": 0.999},
             "stock": {"latency": 0.03, "request_rate": 95, "ok": 0.999}},
  "during": {"shop":  {"latency": 1.90, "request_rate": 140, "ok": 0.71},
             "stock": {"latency": 0.60, "request_rate": 260, "ok": 0.82}}}]
```

Keep the following in mind when scoring a surge.

- **The entry service is scored too.** No service is broken, so response time and the fraction of successful requests are scored for every service. The
  request count of the `where` service is not scored, because it is the input.
- **If the surge was big enough to bring a service down, always set `notes.size`.** Customers leave when their requests fail, so the request count drops
  and can look the same as in a smaller surge. When that is possible, the output lists every size that fits, and the smallest is used.
- **If there are several entry services, name one in `where`.** The request counts of the others that also got busier are used as input too. The exception
  is an entry service that other services also call: there is no telling why its requests rose, so they are scored instead.
- **Capacity decides the result.** `build --seen` assumes each service can handle twice the peak traffic in your metrics and sets `headroom` accordingly.
  Because it sets `rps` to the average, `headroom` can come out above 2. If a load test gave you the maximum throughput, divide it by the requests per
  second the service receives (`rps` for an entry service) and use that.
- **If you don't know the capacity, calibrate on a past surge.** Give the `id` of the recording, as in `--learn sale-1`. The recording you calibrate on is
  not scored, so you need at least one more surge to get a score. The `capacity` in the output is a multiplier applied to the capacity of every service,
  and it is only used for surges. If it is below 1, the company file overstates capacity, so check its `rps` and `headroom`.
- **For `during`, use metrics from about 10 minutes into the surge.** The simulator is compared at that same point. It does not model autoscaling, so if
  replicas were added earlier, use the metrics from just before the scale-out.
- **If a surge caused no trouble, look at the false alarms instead of the score.** With almost no change to compare, the score means nothing.
- **Expect lower scores near the capacity limit.** There, a small error in capacity or traffic decides whether a service copes or collapses.

## Good to know

- This is a simulator that computes how services behave. It does not run Kubernetes. [LIKENESS.md](LIKENESS.md) (in Korean) shows how close
  it comes to real systems.
- A good score here does not guarantee good performance at a real company.
- The control room and the tool APIs only accept connections from your own machine (`127.0.0.1`, `localhost`).
- If you contribute a company or scenario to this repository, it must be made up or based on public material. We do not accept a real company's
  architecture, naming scheme, alert thresholds, traffic figures, or incidents, even with the names changed.

The design is described in [DESIGN.md](DESIGN.md) (in Korean).
