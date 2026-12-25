# outage-town

**An infrastructure outage simulator. Describe a company in one YAML file, break it, and fix it. Let your AI incident-response agent work through a few outages here before you let it near production.**

[![tests](https://github.com/yim0823/outage-town/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/yim0823/outage-town/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[한국어](README.md) | [User guide](docs/GUIDE.en.md) | [Accuracy (in Korean)](docs/LIKENESS.md) | [Design (in Korean)](docs/DESIGN.md)

Your agent investigates through APIs compatible with Prometheus, Alertmanager, Loki, Argo CD, and Jira, and fixes things by rolling back, restarting, or
scaling out. You don't need a Kubernetes cluster, a cloud account, or an API key. All it needs is Python 3.11 or later.

![Control room: an outage spreads through an online bookstore, then clears after a rollback](docs/outage.en.gif)

This is an outage at an online bookstore. A new release of the checkout service leaks database connections, and 12 minutes after the deploy almost every
checkout fails. Payment, which uses the same database, starts failing too, and so does the storefront that calls checkout. Rolling back checkout fixes it.
The orange line shows how many requests would have failed without the rollback.

## Why this exists

To find out whether an agent can handle an outage, you need an outage, and you can't cause one in production just to test it. You could replay recordings
of past incidents, but a recording doesn't change when the agent rolls something back.

In outage-town, what the agent does changes what happens next. You can also replay the same outage as many times as you like, so you can compare agents by
how many failed customer requests each one prevented.

[AIOpsLab](https://github.com/microsoft/AIOpsLab) and [ITBench](https://github.com/itbench-hub/ITBench) also evaluate agents. They deploy sample apps to a
real Kubernetes cluster. outage-town computes how the services behave instead of running a cluster, so it is less faithful. In return, you can model your own
architecture in YAML, and without the control room, six simulated hours take about a second.

## What you can do

- Define services, the calls between them, sites (regions or data centers), alert rules, and the different names each tool uses for the same service, all
  in one file. Four example companies are included.
- Cause 15 kinds of failure:
  - Bad releases: failing requests, slow processing, a fixed delay on every response, memory leaks, DB connection leaks, DB query surges
  - Infrastructure: replicas down, network latency, packet loss, full disks, expired certificates, DNS failures, noisy neighbors
  - Outside causes: traffic spikes, vendor outages
- Break the tools your agent uses as well, and see what your agent does when the metrics API returns errors or stale data.
- Roll back, restart, or scale out, and compare the result with what would have happened with no action.

## Quick start

You need Python 3.11 or later.

```bash
git clone https://github.com/yim0823/outage-town.git
cd outage-town
python3 -m venv venv && . venv/bin/activate
pip install -e .
python -m infra_sim serve companies/marlow.yaml
```

Open http://127.0.0.1:9305, select a service, and pick a failure. Set the speed to 60x at the top right to watch it spread quickly. The
language switch is there too. On a Korean-language system, terminal output and tickets are in Korean. Add `--lang en` to the command to force English.

## Connect your agent

If your agent already uses any of the APIs below, point it at these addresses. You will probably have to rewrite its PromQL queries, because the simulator
has its own metric names.

| Address | Compatible API | What it offers |
|---|---|---|
| `127.0.0.1:9300` | Alertmanager v2 | Firing alerts |
| `127.0.0.1:9301` | Prometheus v1 | Metrics, alert rules |
| `127.0.0.1:9302` | Loki v1 | Logs |
| `127.0.0.1:9303` | Argo CD v1 | Deploy history, rollback, restart, scale |
| `127.0.0.1:9304` | Jira v3 | Ticket search |
| `127.0.0.1:9305` | Control room | For people: cause failures and watch the result |

The control room shows the cause of every failure, so don't give your agent port 9305. PromQL support stops at label selectors: functions such as `rate()`
return a 400 error. Requests per second, error rate, and p95 latency are available as ready-made metrics.

### Try the example agent

[agents/simplest.py](agents/simplest.py) is a short script that waits for an alert and rolls back the newest release. Stop the simulator you started above
with Ctrl+C, and start it again with a scenario that contains a bad release. This starts 70 minutes in, a few minutes before the failure, at 10x speed:

```bash
python -m infra_sim serve companies/tidewell.yaml scenarios/bad-release.yaml --from 70m --speed 10
```

Open a second terminal in the same folder and run the agent. It takes about a minute.

```bash
. venv/bin/activate
python agents/simplest.py
```

```text
On call. Waiting for an alert.
Alert: ErrorRatioHigh error_ratio > 0.05 for 3m
The newest release is inventory-seo v4.9.0. Rolling it back.
All alerts resolved.
```

The agent's score is "Failed requests avoided" in the control room: how many fewer customer requests failed than with no action. The number keeps growing
even after the fix, because without it requests would still be failing. Compare agents at the same simulated time.

This script only helps when a bad release is the cause. In a traffic spike or a vendor outage, it either does nothing or rolls back a release that had
nothing to do with it. Start by checking whether your agent does better than that. The [user guide](docs/GUIDE.en.md#connecting-an-agent) lists the
supported requests and metrics, and explains how to add other tools such as Zabbix.

## How realistic is it?

Testing here only means something if outages spread the way they do in real systems. To check, we used public recordings from researchers who broke sample
online shops on purpose. We modeled the same shops in outage-town, caused the same failures, and scored how closely the change in each service's response time or
error rate matched the recording.

- 0% is as good as predicting that nothing changes, and a score below 0% is worse than that. 100% means every service was predicted exactly.
- Real systems do not behave identically twice either. The researchers caused the same failure more than once, so we also scored each real recording
  against the other recordings of the same failure. That is the "Ceiling" column, and it is the best a simulator can realistically do.
- The recordings leave some values out, such as how severe a network failure was. Calibration means estimating those values from a separate set of
  incidents, which are not scored.

| Public recordings | Compared | How the company file was made | Incidents | Score | Ceiling |
|---|---|---|---|---|---|
| [PetShop](https://github.com/amazon-science/petshop-root-cause-analysis) | Error rate | Generated from the call graph and baseline metrics | 12 | 74% | 82% |
| PetShop | Response time | Generated from the call graph and baseline metrics | 14 | 55% | 63% |
| [Online Boutique](https://zenodo.org/records/14504481) | Response time | Written by hand, calibrated on 32 other incidents | 47 | 68% | 83% |
| [Sock Shop](https://zenodo.org/records/14504481) | Response time | Written by hand, calibrated on 75 other incidents | 50 | 48% | 74% |
| Sock Shop | Response time | Written before seeing the recordings, no calibration | 125 | 31% | 74% |

The PetShop rows use its high-traffic recordings. PetShop also has two smaller sets of 4 incidents each, recorded while traffic was changing. Both scored
47% for response time. For error rate, they scored 73% and 66%.

Keep three things in mind when you read these scores:

- The service that was broken on purpose is not scored. For PetShop, one input also came from the recording: how badly the broken service was
  hit. The scores only cover how the failure spread to other services.
- The PetShop and Online Boutique scores are probably higher than you would get on a system the simulator has never seen. The tool that generates company
  files was revised once after we looked at other PetShop recordings, and we used Online Boutique as a guide while building the simulator. The strictest
  test is the 31% on Sock Shop, where the company file was written before anyone looked at the data.
- Some failures are not reproduced well yet. When another program puts heavy load on a node's disk, scores are only 13% to 31%. When it hogs the CPU, they
  range from -160% to 55%. The simulator also cannot model a failure that affects only some callers of a service, and it has not been compared with systems
  of more than 30 services.

[docs/LIKENESS.md](docs/LIKENESS.md) (in Korean) describes the method and has the commands to reproduce the scores. They measure how realistic the simulator is.
An agent that does well here will not necessarily do as well at a real company.

## Model your own company

This is the smallest company file. The shop gets 5 requests per second and calls the stock service once for each.

```yaml
company: Small
sites:
  east: East
services:
  shop:  {name: Shop, rps: 5, calls: [stock]}
  stock: {name: Stock}
```

You can also draft one from the Kubernetes manifests you already have. If you have distributed tracing, you can get a [better
draft](docs/GUIDE.en.md#generating-a-draft) from that.

```bash
mkdir -p mine
kubectl get deployments,statefulsets,services -o yaml > mine/manifests.yaml
python -m infra_sim build --kubernetes mine/manifests.yaml --name MyShop > mine/myshop.yaml
python -m infra_sim serve mine/myshop.yaml
```

A file generated from a real company describes that company's systems, so don't publish it. Git is set up to ignore the `mine/` folder. The
[user guide](docs/GUIDE.en.md#writing-a-company-file) lists every key you can use.

## Contributing

Issues and pull requests are welcome. These would help most:

- New companies and scenarios
- Plugins for other monitoring tools (see [tools/zabbix.py](tools/zabbix.py))
- Comparisons with other public incident recordings. Low scores are especially useful, because they show what to fix.
- English translations of `docs/LIKENESS.md` and `docs/DESIGN.md`

Companies and scenarios must be made up or based on public material. We cannot accept a real company's architecture, even with the names changed.

```bash
pip install -e ".[dev]"
pytest
```

If this is useful to you, a star helps other people find it.

## License and data

[Apache-2.0](LICENSE). The four example companies are made up.

The recordings used for the comparison are not in this repository. They are RCAEval RE1 (Pham et al., [Zenodo
14504481](https://zenodo.org/records/14504481), CC BY 4.0) and PetShop (Hardt et al. 2024,
[amazon-science/petshop-root-cause-analysis](https://github.com/amazon-science/petshop-root-cause-analysis), CC BY 4.0). The two shop files in `likeness/`
were written by reading the public source code of the sample apps Online Boutique and Sock Shop.
