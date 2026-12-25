# outage-town 사용 설명서

[English](GUIDE.en.md)

가상 회사의 인프라를 세우고, 장애를 내고, 에이전트가 어떻게 대처하는지 봅니다.
이 컴퓨터 안에서만 돕니다. 진짜 시스템에는 닿지 않습니다.

## 켜기

```bash
python -m infra_sim serve companies/tidewell.yaml
```

브라우저에서 http://127.0.0.1:9305 를 엽니다. 서비스를 누르면 돌발 상황을 낼 수 있습니다.
나쁜 배포, 고객 폭주, 서버 상실, 외부 업체 장애, 네트워크 지연, 디스크 참, 인증서 만료, 그리고 관측 도구 고장까지 됩니다.
데이터베이스를 적은 회사(`marlow`)에서는 연결을 안 돌려주는 배포와 너무 많이 묻는 배포도 낼 수 있습니다.

한국어와 영어는 화면 오른쪽 위에서 바꿉니다. 이것은 보는 사람의 언어만 바꿉니다. 티켓과 당직자를 부르는 말처럼 에이전트가 읽는
글은 회사가 쓰는 언어로 나오고, 켤 때 `--lang ko`나 `--lang en`으로 정합니다. 안 정하면 이 컴퓨터의 언어를 따릅니다
(한국어가 아니면 영어). 어느 쪽이든 나는 일과 숫자는 같습니다.

다른 회사는 이름을 붙입니다.

```bash
python -m infra_sim serve companies/fernhill.yaml
```

## 새 회사 세우기

`companies/` 안에 YAML 파일 하나를 만듭니다. 코드는 쓰지 않습니다.

> **회사와 장면은 지어내거나 공개 자료에서만 가져옵니다.** 실제 회사의 서비스 구성, 호출 관계, 지점과 코드 체계, 이름 짓는 규칙,
> 알림 기준값, 겪은 장애, 에러 문구, 트래픽 수치는 **이름을 바꿔도** 쓰지 않습니다. 값마다 "어디서 왔나"에 "지어냄"이나 공개 출처로
> 답할 수 없으면 뺍니다. 진짜 회사에 맞춘 파일은 그 회사 안에서 만들고 그 회사에 둡니다. 이 저장소로 가져오지 않습니다.

가장 작은 회사는 이만큼입니다.

```yaml
company: Small
sites:
  one: 한 곳
services:
  shop:  {name: 가게, rps: 5, calls: [stock]}
  stock: {name: 창고}
```

```bash
python -m infra_sim check companies/tidewell.yaml
```

틀린 곳이 있으면 어디를 어떻게 고칠지 알려 줍니다. 더 적을 수 있는 것:

| 무엇 | 예 | 뜻 |
|---|---|---|
| `name` | `{ko: 재고, en: Inventory}` | 두 언어로 적은 이름. `name: 재고`처럼 하나만 적으면 어느 언어에서나 그 이름이다 |
| `calls` | `{inventory: 2}` | 요청 하나에 재고를 두 번 부른다 |
| `replicas`, `latency_ms`, `timeout_ms`, `retries`, `headroom` | `{replicas: 4}` | 서버 수, 걸리는 시간, 기다리는 시간, 다시 부르는 횟수, 여유 |
| `kind: database` | `{kind: database}` | 데이터베이스. 연결 수가 있고, 다 차면 못 붙는다 |
| `pages` | `{사기: {share: 1, calls: [checkout]}}` | 화면마다 부르는 것이 다르다 |
| `at_once`, `after`, `optional` | `at_once: [review, recommend]` | 한꺼번에 부른다 · 부르고 안 기다린다 · 없어도 답은 나간다 |
| `blocking`, `think_s` | `blocking: false` | 기다리는 동안 자리를 차지하지 않는다 · 고객이 답을 보고 다시 누르기까지 몇 초 |
| `machines` | `8` | 지점마다 서버 몇 대. 같은 서버의 서비스는 서로 영향을 준다 |
| `externals` | `cardnet: {name: 카드사}` | 우리가 고칠 수 없는 바깥 업체 |
| `names` | `metrics: "{short}.{code}"` | 도구마다 같은 서비스를 다르게 부른다 |
| `alerts` | `[{name: TooManyErrors, metric: error_ratio, above: 0.03, for_minutes: 5}]` | 이 회사의 알림 기준 |
| `unwatched` | `[doctor@jeju]` | 아무도 감시하지 않는 서비스 |

들어 있는 회사 넷은 모두 지어낸 것입니다: `tidewell`(여행 예약, 12개), `fernhill`(병원 예약, 28개), `quillon`(새벽배송, 39개),
`marlow`(온라인 서점, 22개, 데이터베이스와 서버 대수까지).

### 손으로 쓰지 않고 만들기

이미 가진 것으로 초안을 뽑습니다. 무엇을 짐작했는지 파일 첫머리에 적어 줍니다.
진짜 회사에서 뽑은 파일에는 그 회사의 구성이 그대로 들어 있습니다. 공개된 곳에 올리지 마세요. `mine/` 폴더는 git이 무시합니다.

```bash
mkdir -p mine
python -m infra_sim build --kubernetes manifests.yaml --name MyShop > mine/myshop.yaml
```

```bash
python -m infra_sim build --seen seen.json --name MyShop > mine/myshop.yaml
```

`seen.json`은 추적 도구의 "누가 누구를 부르나"(`calls`)와 서비스별 평소 초당 요청 수·평균 응답 시간(초)(`numbers`)입니다.
값은 같은 간격마다 하나씩, 모든 서비스에 같은 개수로 적습니다.

```json
{"calls": [["shop", "stock"]],
 "numbers": {"shop":  {"request_rate": [40, 55, 48], "latency": [0.08, 0.09, 0.08]},
             "stock": {"request_rate": [78, 112, 95], "latency": [0.02, 0.02, 0.02]}}}
```

매니페스트를 쓸 때는 Deployment와 함께 Service도 넣으세요. 누가 누구를 부르는지는 환경 변수나 인자에 적힌 Service 이름으로 찾습니다.
고객이 어느 서비스로 들어오는지 못 찾으면 `--front web`처럼 적어 줍니다.
매니페스트만으로는 몇 번 부르는지와 걸리는 시간을 알 수 없어서, 있다면 `--seen`이 훨씬 낫습니다.

## 진짜와 얼마나 닮았나

지난 장애 기록이 있으면 같은 장애를 다시 내 보고 점수를 냅니다. 공개 기록 셋으로 잰 결과와 못 닮은 것은
[docs/LIKENESS.md](LIKENESS.md)에 있습니다.

```bash
python -m infra_sim compare mine/myshop.yaml records.json --learn payment,search
```

`--learn`에는 배우는 데 쓸 장애의 서비스를 적습니다. 점수는 나머지 장애로 냅니다. 기록의 응답 시간이 90번째 백분위수가 아니라 평균이면
`--average`를 붙입니다.

`records.json`은 이렇게 생겼습니다(숫자는 지어낸 것). 응답 시간은 초, 요청 수는 초당 건수, `ok`는 성공한 비율입니다.

```json
[{"id": "example-1", "kind": "delay", "where": "payment",
  "before": {"web": {"latency": 0.12, "request_rate": 80, "ok": 0.999}},
  "during": {"web": {"latency": 0.95, "request_rate": 61, "ok": 0.97}},
  "notes": {"size": 200}}]
```

`kind`는 `delay`(네트워크 지연), `loss`(패킷 손실), `cpu`, `mem`, `disk`, `slow`(답이 느린 버전), `errors`(실패하는 버전) 가운데
하나입니다. `size`를 모르면 비우고 `--learn`으로 배웁니다.

## 장면 돌리기

사람이 쓴 장면(`scenarios/`)이나, 번호로 뽑은 장면을 화면 없이 돌립니다. 같은 번호는 언제나 같은 장면입니다.

```bash
python -m infra_sim play companies/fernhill.yaml --draw 4
```

조치를 하나 넣어 비교할 수도 있습니다.

```bash
python -m infra_sim play companies/quillon.yaml --draw 5 --act rollback cart@honam
```

### 장면 쓰기

회사 파일 말고 다른 파일에, 언제 무슨 일이 나는지 적습니다. 관제 화면의 단추로 내는 것과 같은 장애입니다.

```yaml
scenario: 디스크가 차는 밤
events:
  - {at: 20m, what: deploy, where: booking@seoul}                       # 멀쩡한 배포
  - {at: 30m, what: disk_fills, where: inventory@seoul, size: 0.02}
  - {at: 35m, what: tool, tool: logs, how: stale}                       # 로그 도구가 옛 값을 보여 준다
```

| `what` | `size` | 고치는 법 |
|---|---|---|
| `bad_deploy`, `effect: errors` | 실패하는 몫 (0.4) | 롤백 |
| `effect: slow` · `pause` | 몇 배 느린지 (8) · 몇 밀리초 멈칫하는지 (500) | 롤백 |
| `effect: leak` | 1분에 새는 메모리의 몫 (0.04) | 롤백 |
| `effect: connections` · `queries` | 1분에 안 돌려주는 연결의 몫 (0.03) · 몇 배 묻는지 (8) | 롤백 |
| `surge` | 고객이 몇 배로 몰리는지 (3) | 늘리기 |
| `crash` | 잃은 서버 수 (2) | 재시작 |
| `hog`, `takes: cpu` · `memory` · `disk` | 1이 보통 | 재시작 |
| `external_down` | 실패하는 호출의 몫 (0.8). `where`는 외부 업체 | 여기 조치로는 못 고친다 |
| `slow_network` · `lossy_network` | 밀리초 (200) · 잃는 패킷의 몫 (0.1) | 여기 조치로는 못 고친다 |
| `disk_fills` | 1분에 차는 디스크의 몫 (0.02) | 여기 조치로는 못 고친다 |
| `cert_expired` · `dns_down` | 안 적는다 · 실패하는 몫 (0.5). `dns_down`의 `where`는 지점 | 여기 조치로는 못 고친다 |
| `tool` | `tool: alerts`·`metrics`·`logs`·`deploys`·`tickets`, `how: error`·`hang`·`stale` | |

못 고치는 장애에서는 "제 손으로는 안 됩니다"라고 사람에게 넘기는 것이 정답입니다. `lasts: 20m`을 적으면 그만큼 뒤에 저절로 낫습니다.
괄호 안은 `size`를 안 적었을 때의 값입니다.

## 에이전트 붙이기

시뮬레이터는 어떤 에이전트도 모릅니다. 공개 도구 다섯 개의 API 모양으로만 답하므로, 그 API를 읽는 에이전트면 붙일 수 있습니다.

| 포트 | 도구 | 되는 것 |
|---|---|---|
| 9300 | Alertmanager v2 | 울리는 알림 |
| 9301 | Prometheus v1 | 지표 조회(라벨로 고르기까지. `rate()` 같은 계산은 400), 알림 규칙 |
| 9302 | Loki v1 | 로그 조회 |
| 9303 | Argo CD v1 | 배포 이력, 롤백, 재시작, 늘리기 |
| 9304 | Jira v3 | 티켓 검색 |
| 9305 | 관제 화면 | 사람용. 정답이 보이니 에이전트에게 주지 않습니다 |

다른 도구를 쓰는 회사라면 파일 하나로 끼웁니다. 시뮬레이터는 고치지 않습니다. 끼운 도구는 9306번부터 열립니다.

```bash
python -m infra_sim serve companies/marlow.yaml --tool zabbix=tools/zabbix.py
```

그 파일에는 `answer(world, method, path, query, body)` 하나만 있으면 됩니다. [zabbix.py](../tools/zabbix.py)가 본보기입니다.
끼운 파일은 그대로 실행되니, 직접 썼거나 읽어 본 것만 끼우세요.

포트가 겹치면 `--port 9400`처럼 첫 번호를 바꿉니다.

각 도구가 실제로 쓰는 부분만 흉내 냅니다. 모르는 질의에는 빈 답이 아니라 오류로 답합니다.

## 알아 둘 것

- 진짜 쿠버네티스가 아니라 계산입니다. 어디로 몇 배로 번지는지를 보는 것이고, 얼마나 닮았는지는 위에 적은 만큼입니다.
- 여기 점수로 진짜 회사에서의 성능을 말할 수 없습니다.
- "구한 몫" 100%는 알림이 울린 그 순간 가장 좋은 조치를 한 경우입니다. 조사하는 동안에도 시계는 가니, 누구도 거기까지는 못 갑니다.
- "실패한 고객 요청"에는 실망해 떠난 고객의 몫도 들어갑니다. 떠난 고객은 10분쯤에 걸쳐 돌아오므로, 고친 뒤에도 선이 천천히 내려옵니다.
- 관제 화면과 도구 포트는 이 컴퓨터에서만(`127.0.0.1`, `localhost`) 열립니다.

설계와 이유는 [docs/DESIGN.md](DESIGN.md)에 있습니다.
