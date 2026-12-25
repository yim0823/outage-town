# outage-town

**One YAML file is one company. It runs, it breaks, and it can be fixed.**

[![tests](https://github.com/yim0823/outage-town/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/yim0823/outage-town/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[한국어](README.md) · [User guide](docs/GUIDE.en.md) · [How close is it?](docs/LIKENESS.md) (Korean) · [Design](docs/DESIGN.md) (Korean)

![An outage spreads, then a rollback ends it](docs/outage.en.gif)

An online bookstore ships a checkout release that never gives its database connections back. Twelve minutes later every
checkout fails, and the trouble reaches payment, which shares the database, and the storefront in front. A rollback ends it. The
orange line is where the same company would have gone if nobody had touched it.

Self-driving cars crash thousands of times in simulation before they meet a road. **Where does an AI agent that wants to be on
call practise?** A real company cannot have the same outage twice. This one can, as often as you like.

## What it does

- **Builds a company.** Services, sites, who calls whom, what each tool calls them, alert rules: one YAML file. Four made-up
  companies are included.
- **Breaks it, in 15 ways.** Six kinds of bad release (errors, slowness, stalls, a memory leak, leaked database connections, too
  many queries), a surge of customers, lost servers, a noisy neighbour, a vendor outage, slow and lossy networks, a full disk, an
  expired certificate, DNS.
- **Breaks the monitoring too.** Metrics freeze, logs return errors, dashboards show old values.
- **Lets you fix it.** Roll back, restart, scale, and what follows really changes. An untouched twin runs beside it.
- **Repeats itself exactly.** Same file, same actions, same numbers. Six hours pass in about a second.

No Kubernetes, no cloud account, no API key. It is Python, and it stays on your machine.

## See it in a minute

```bash
git clone https://github.com/yim0823/outage-town.git
cd outage-town
python3 -m venv venv && . venv/bin/activate
pip install -e .
python -m infra_sim serve companies/marlow.yaml
```

Open http://127.0.0.1:9305, click a service, and pick something to break. At 60x you can watch it spread. English and Korean
switch at the top right; if your computer is set to Korean and you want everything in English, add `--lang en` to the command.

## Checked against real recorded incidents

"It looks plausible" was not enough, so we measured. Researchers have run demo shops on real servers, **broken them on purpose,
and published the recordings**. We built the same shops here, broke them the same way, and compared how much slower the other
services got, or how often they failed.

| Public recording | Where the company file came from | Incidents | outage-town | Reality vs. itself |
|---|---|---|---|---|
| [PetShop](https://github.com/amazon-science/petshop-root-cause-analysis) (busy hours), failures | **generated** from the call graph and everyday metrics | 12 | **74%** | 82% |
| PetShop (busy hours), response time | **generated** | 14 | **55%** | 63% |
| [Online Boutique](https://zenodo.org/records/14504481), response time | by hand, tuned on other services' incidents | 47 | **68%** | 83% |
| [Sock Shop](https://zenodo.org/records/14504481), response time | by hand, tuned on other services' incidents | 50 | **48%** | 74% |
| Sock Shop, response time | by hand before opening the recordings, untuned | 125 | 31% | 74% |

- **0%** is as good as saying "nothing will happen"; **100%** is every service exactly right.
- **Reality vs. itself** predicts one run from another run of the same incident. Reality repeats itself only this well, so it is
  the practical ceiling.
- The service that was broken is not counted, only those it spread to. For PetShop, how badly the first service was hit is given.
- The PetShop generator was revised once after seeing another recording of the same app (quiet hours). On the two remaining
  recordings, where traffic changes, it scored 47% on response time and 66–73% on failures.

The method, its limits, and the commands to measure it yourself are in [docs/LIKENESS.md](docs/LIKENESS.md) (Korean).

### What it does not get right yet

- Another program eating a server's disk: 13–31%. Eating its CPU: erratic.
- Trouble that hits only some of a service's requests.
- All three shops are demo apps of under 30 services. There is no evidence yet that a large company would come out this close.

Do not quote a score from here as performance at a real company. Use it to find the incidents your agent gets wrong.

## Put your agent on call

The simulator knows no agent. It answers in the shape of everyday tools' APIs, so anything that reads those can be put on call.

| Address | Speaks like | Shows |
|---|---|---|
| `127.0.0.1:9300` | Alertmanager v2 | firing alerts |
| `127.0.0.1:9301` | Prometheus v1 | metrics, alert rules |
| `127.0.0.1:9302` | Loki v1 | logs |
| `127.0.0.1:9303` | Argo CD v1 | release history, **rollback · restart · scale** |
| `127.0.0.1:9304` | Jira v3 | tickets |
| `127.0.0.1:9305` | the control room | for people: the answer is on it, so keep it from your agent |

The simplest possible responder is included: when a page is out, it undoes the newest release. Stop the first company with
Ctrl+C, then start one with trouble on its way,

```bash
python -m infra_sim serve companies/tidewell.yaml scenarios/bad-release.yaml --from 70m --speed 10
```

and put it on call from a second terminal, in the same folder. It takes about a minute.

```bash
. venv/bin/activate
python agents/simplest.py
```

```text
On call. Waiting for an alert.
Alert: ErrorRatioHigh error_ratio > 0.05 for 3m
The newest release is inventory-seo v4.9.0. Rolling it back.
All alerts are off.
```

It is right only when a bad release is the cause. [agents/simplest.py](agents/simplest.py) is one short file with no
dependencies. Beat it. A tool of your own plugs in as [one file](docs/GUIDE.en.md#connect-an-agent):
`--tool zabbix=tools/zabbix.py`.

## Your own company

The smallest company is this:

```yaml
company: Small
sites:
  one: Only
services:
  shop:  {name: Shop, rps: 5, calls: [stock]}
  stock: {name: Stock}
```

Or have it drafted, from Kubernetes manifests or from a tracing tool's service map and everyday metrics:

```bash
mkdir -p mine
python -m infra_sim build --kubernetes manifests.yaml --name MyShop > mine/myshop.yaml
```

With recordings of your own past incidents, `compare` measures how close the copy comes. What else a company file
or a scenario can say is in the [user guide](docs/GUIDE.en.md).

> **A file drafted from a real company describes that company.** Do not publish it. Git ignores the `mine/` folder.

## Contributing

Issues and pull requests are welcome, above all: made-up companies and scenarios, plug-in tools
([tools/zabbix.py](tools/zabbix.py) is the example), English versions of the two Korean documents in
`docs/`, and comparisons with other public recordings, the worse the score the better. Companies and scenarios must be invented
or come from public sources. A real company's, renamed or not, will not be merged.

```bash
pip install -e ".[dev]"
pytest
```

If this was useful, a star helps the next person find it.

## Licence and sources

[Apache-2.0](LICENSE). All four companies are made up.

The recordings are not in this repository: RCAEval RE1 (Pham et al., [Zenodo 14504481](https://zenodo.org/records/14504481),
CC BY 4.0) and PetShop (Hardt et al. 2024,
[amazon-science/petshop-root-cause-analysis](https://github.com/amazon-science/petshop-root-cause-analysis), CC BY 4.0). The two
shops in `likeness/` are descriptions written after reading the public source of the demo apps Online Boutique and Sock Shop.
