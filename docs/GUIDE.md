# outage-town 사용 설명서

[English](GUIDE.en.md) | [README로 돌아가기](../README.md)

outage-town은 가상 회사의 인프라를 시뮬레이션합니다. 이 문서는 시뮬레이터를 실행하고, 내 회사와 장애 시나리오를 만들고, 에이전트를 연결하는 방법을
설명합니다. 설치 방법은 [README](../README.md#빠른-시작)에 있습니다. 모든 것이 내 컴퓨터 안에서만 실행되고 실제 시스템에는 접속하지 않습니다.

## 실행하기

```bash
python -m infra_sim serve companies/marlow.yaml
```

브라우저에서 http://127.0.0.1:9305 를 열면 관제 화면이 나옵니다. 관제 화면에서는 다음과 같은 일을 할 수 있습니다.

- **서비스 장애 내기**: 서비스를 선택하고 오른쪽의 "장애 내기"에서 고릅니다. DB 커넥션 누수와 DB 쿼리 급증은 데이터베이스를 호출하는 서비스를
  선택했을 때만 나옵니다.
- **외부 업체 장애 내기**: "외부 업체" 칸에서 업체를 선택합니다.
- **도구에 장애 내기**: "에이전트가 쓰는 도구" 칸의 버튼을 누릅니다.
- **직접 조치하기**: 서비스를 선택하고 재시작, 롤백, 스케일 아웃 가운데 하나를 누릅니다.
- **시간 조절하기**: 오른쪽 위에서 배속을 바꾸거나 일시정지합니다.

관제 화면에서 낸 장애는 세기와 지속 시간이 정해져 있습니다. 네트워크, DNS, 인증서, 외부 업체 장애는 20분 뒤에, 트래픽 급증은 30분 뒤에 저절로 끝납니다. 나머지는
조치할 때까지 계속됩니다. 가득 찬 디스크만은 어떤 조치로도 비울 수 없으므로 "처음부터"를 눌러 다시 시작해야 합니다. 세기와 지속 시간을 직접 정하려면 [시나리오 파일](#장애-시나리오-만들기)을
쓰세요.

예제 회사는 네 곳이고 모두 지어낸 것입니다. 같은 서비스라도 사이트(리전이나 데이터센터)마다 하나로 셉니다. 서비스 6개를 두 사이트에서 운영하면 12개입니다.

| 회사 파일 | 업종 | 서비스 수 | 특징 |
|---|---|---|---|
| `tidewell.yaml` | 여행 예약 | 12개 | 가장 단순한 예제 |
| `fernhill.yaml` | 병원 예약 | 28개 | 모니터링하지 않는 서비스가 있음 |
| `quillon.yaml` | 새벽 배송 | 39개 | 가장 큰 예제 |
| `marlow.yaml` | 온라인 서점 | 22개 | 데이터베이스와 서버(노드)까지 정의 |

### 실행 옵션

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--port` | 9300 | 시작 포트. 여기서부터 연속으로 여섯 개를 사용 |
| `--speed` | 1 | 배속. 10이면 실제 시간보다 10배 빠르게 진행 |
| `--from` | 65m | 시뮬레이션의 몇 분 시점부터 볼지. `70m`이면 시작 후 70분 시점부터 보여 줌 |
| `--draw` | 없음 | 시나리오 파일 대신 시드 번호로 무작위 시나리오를 생성. 번호가 같으면 시나리오도 같음 |
| `--tool` | 없음 | 다른 도구를 플러그인으로 추가 |
| `--lang` | 시스템 언어 | `ko` 또는 `en`. 터미널 출력과 티켓의 언어 |

관제 화면 오른쪽 위의 언어 버튼은 화면에 보이는 언어만 바꿉니다. 터미널 출력과 에이전트가 읽는 티켓의 언어는 `--lang`이나 회사 파일의 `language`로
정합니다. 둘 다 없으면 `LANG` 같은 환경 변수를 따르고, 한국어가 아니면 영어로 나옵니다. 언어를 바꿔도 시뮬레이션 결과는 같습니다.

## 회사 파일 만들기

회사 하나가 YAML 파일 하나입니다. 가장 작은 회사 파일은 이렇습니다.

```yaml
company: Small
sites:
  seoul: 서울
services:
  shop:  {name: 가게, rps: 5, calls: [stock]}
  stock: {name: 재고}
```

파일을 만들었으면 틀린 곳이 없는지 검사합니다.

```bash
python -m infra_sim check companies/marlow.yaml
```

모든 서비스는 고객 요청을 직접 받거나 다른 서비스의 호출을 받아야 합니다. 서비스끼리 순환 호출하는 구성은 만들 수 없습니다. 항목을 대부분 사용한 예제는
[marlow.yaml](../companies/marlow.yaml)입니다.

### 회사 항목

| 키 | 기본값 | 설명 |
|---|---|---|
| `company` | 필수 | 회사 이름 |
| `sites` | 필수 | 사이트(리전이나 데이터센터) 목록. `seoul: 서울`처럼 이름만 적거나 `{name: 부산, code: bsn, share: 0.5}`처럼 적음. `code`는 도구에서 쓰는 약어(기본값은 앞 세 글자), `share`는 다른 사이트와 비교한 트래픽 비율(기본값 1) |
| `services` | 필수 | 서비스 목록. 항목은 아래 표 참고 |
| `externals` | 없음 | 카드사처럼 직접 고칠 수 없는 외부 업체. `cardnet: {name: 카드사, latency_ms: 120}` |
| `machines` | 0 | 사이트마다 있는 서버(노드) 수. 값을 지정하면 서비스를 서버에 나누어 배치하고, 다른 프로그램이 서버의 메모리나 디스크를 점유할 때 그 서버의 서비스가 함께 느려짐. 0이면 이 영향을 계산하지 않음 |
| `names` | 아래 설명 | 도구마다 서비스 이름을 표기하는 규칙 |
| `alerts` | 규칙 2개 | 알림 규칙 |
| `unwatched` | 없음 | 모니터링하지 않는 서비스 목록. `[doctor@jeju]`처럼 적음. 지표와 알림이 없고 로그, 배포 이력, 티켓은 볼 수 있음 |
| `busiest_hour` | 14 | 트래픽이 가장 많은 시각. 12시간 뒤에는 약 3분의 1로 줄어듦 |
| `timezone` | Asia/Seoul | 회사의 시간대 |
| `starts` | 2027-01-04 09:00 | 시뮬레이션이 시작되는 시각 |
| `hop_ms` | 0.5 | 서비스 사이 네트워크의 왕복 시간(밀리초) |
| `latency_buckets_ms` | 없음 | 응답 시간을 나누어 세는 구간의 경계(밀리초). 실제 회사의 Prometheus 히스토그램 버킷을 적으면 p95도 그 도구처럼 근삿값이 됨 |
| `hogs` | 기본값 있음 | 다른 프로그램이 서버 자원을 점유할 때 받는 영향. `{disk: {stalls: 0.2, seconds: 0.03, beside: 0.1}}`이면 요청마다 평균 0.2번, 한 번에 0.03초씩 멈추고, 같은 서버의 다른 서비스는 그 10%를 겪음. `compare --learn`이 보정하는 값 |
| `about` | 없음 | 회사를 소개하는 한 줄. 시뮬레이션에는 쓰지 않음 |
| `language` | 시스템 언어 | 터미널 출력과 티켓의 언어. `ko` 또는 `en` |
| `seed` | 1 | 난수 시드. 같은 파일과 같은 시드는 항상 같은 결과를 냄 |

이름은 `name: 재고`처럼 하나만 적거나 `name: {ko: 재고, en: Inventory}`처럼 두 언어로 적습니다.

### 서비스 항목

| 키 | 기본값 | 설명 |
|---|---|---|
| `name` | 필수 | 화면과 티켓에 나오는 이름 |
| `rps` | 없음 | 가장 바쁜 시각에 고객에게 직접 받는 초당 요청 수. 사이트마다 이 값에 사이트의 `share`를 곱한 만큼 받음. 적어도 한 서비스에는 지정해야 함 |
| `calls` | 없음 | 요청 하나를 처리할 때 차례로 호출하는 서비스. `[stock]`은 한 번, `{stock: 2}`는 두 번 호출 |
| `at_once` | 없음 | 동시에 호출하는 서비스. 가장 느린 응답이 올 때까지 기다림 |
| `after` | 없음 | 비동기로 호출하는 서비스. 응답을 기다리지 않고, 실패해도 영향을 받지 않음 |
| `optional` | 없음 | 위 세 항목에 적은 서비스 가운데 실패해도 응답을 보낼 수 있는 것 |
| `pages` | 없음 | 요청 종류마다 호출하는 서비스가 다를 때 사용. `{browse: {share: 9, calls: [search]}, buy: {share: 1, calls: [checkout]}}`이면 요청 열 건 가운데 한 건이 구매. `calls`, `at_once`, `after`는 `pages` 안에 적고 `optional`은 밖에 적음 |
| `kind` | app | 데이터베이스는 `database`로 적음. 커넥션 수에 한도가 생김 |
| `replicas` | 3 | 사이트마다 있는 레플리카 수. 스케일 아웃은 이 값의 4배까지 가능 |
| `latency_ms` | 40 | 다른 서비스를 기다리는 시간을 뺀 자체 처리 시간(밀리초) |
| `spread` | 0.4 | 자체 처리 시간이 요청마다 얼마나 다른지. 표준편차를 평균으로 나눈 값 |
| `weighs` | 없음 | 이 서비스의 호출이 다른 서비스의 호출보다 가볍거나 무거울 때 사용. `{db: 0.3}`이면 `db`가 이 서비스의 호출을 평소의 0.3배 시간에 처리 |
| `timeout_ms` | 2000 | 호출한 서비스의 응답을 기다리는 최대 시간(밀리초) |
| `retries` | 1 | 호출이 실패했을 때 재시도하는 횟수 |
| `headroom` | 2.0 | 가장 바쁜 시각 트래픽의 몇 배까지 처리할 수 있는지. 1보다 커야 함 |
| `blocking` | true | 다른 서비스의 응답을 기다리는 동안 워커를 점유하는지. Go나 Node.js처럼 점유하지 않는 서비스는 `false` |
| `think_s` | 없음 | 고객이 응답을 받고 다음 요청을 보내기까지의 시간(초). 값을 지정하면 응답이 느려질 때 요청 수도 줄어듦 |
| `sites` | 모든 사이트 | 일부 사이트에만 있는 서비스일 때 사이트 목록 |
| `short` | id에서 `-`를 뺀 것 | 도구에서 쓰는 약어 |

### 알림 규칙과 이름 표기

`alerts`를 적지 않으면 에러율이 5%를 넘거나 p95 응답 시간이 1초를 넘는 상태가 3분 이어질 때 알림이 울립니다. 이 가운데 온콜 호출로 이어지는 것은 에러율
알림뿐입니다(`severity: page`). 직접 정하려면 `[{name: TooManyErrors, metric: error_ratio, above: 0.03,
for_minutes: 5, severity: page}]`처럼 적습니다. 값이 기준보다 낮을 때 울리게 하려면 `above` 대신 `below`를 씁니다. 사용할 수 있는 지표는
[에이전트 연결하기](#에이전트-연결하기)에 있습니다.

실제 회사에서는 같은 서비스를 도구마다 다르게 부르는 일이 흔합니다. 그래서 기본값도 도구마다 다르게 정해 두었습니다. 다음은 `tidewell.yaml`의 서울 재고
서비스가 도구마다 어떻게 보이는지입니다.

| `names`의 키 | 도구 | 기본 규칙 | 서울 재고 서비스의 표기 |
|---|---|---|---|
| `alerts` | Alertmanager | `{service: "{short}", site: "{CODE}"}` | service=inventory, site=SEO |
| `metrics` | Prometheus | `"{code}-{service}"` | job=seo-inventory |
| `logs` | Loki | `{app: "{service_}", dc: "{site}"}` | app=inventory, dc=seoul |
| `deploys` | Argo CD | `"{service}-{code}"` | inventory-seo |
| `tickets` | Jira | `"{name}-{site_name}"` | 재고-서울 |

규칙에는 `{service}`, `{service_}`(대시를 밑줄로 바꾼 것), `{short}`, `{SHORT}`, `{name}`, `{site}`, `{code}`,
`{CODE}`, `{site_name}`을 쓸 수 있습니다.

### 초안 자동 생성하기

쿠버네티스 매니페스트로 회사 파일의 초안을 만들 수 있습니다. 매니페스트에는 Deployment와 함께 Service도 넣어 주세요. 환경 변수나 실행 인자에 적힌 Service
이름을 보고 호출 관계를 찾습니다.

```bash
mkdir -p mine
kubectl get deployments,statefulsets,services -o yaml > mine/manifests.yaml
python -m infra_sim build --kubernetes mine/manifests.yaml --name MyShop > mine/myshop.yaml
```

고객 요청을 받는 서비스를 찾지 못했다는 오류가 나오면 `--front web`처럼 그 서비스의 Deployment 이름을 직접 지정합니다. 매니페스트에는 호출 횟수와 처리 시간이 없어서 이
값은 기본값으로 채워집니다.

분산 트레이싱을 쓰고 있다면 그 데이터를 JSON 파일로 정리해 `--seen`으로 넣으세요. 더 정확한 초안이 나옵니다.

```bash
python -m infra_sim build --seen mine/seen.json --name MyShop > mine/myshop.yaml
```

`seen.json`은 직접 만들어야 합니다. 서비스 사이의 호출 관계(`calls`)와 평소 지표(`numbers`)를 적습니다. `request_rate`는 초당 요청 수,
`latency`는 평균 응답 시간(초)입니다. 같은 시간 간격으로 측정한 값을 서비스마다 같은 개수로 적습니다.

```json
{"calls": [["shop", "stock"]],
 "numbers": {"shop":  {"request_rate": [40, 55, 48], "latency": [0.08, 0.09, 0.08]},
             "stock": {"request_rate": [78, 112, 95], "latency": [0.02, 0.02, 0.02]}}}
```

두 방법 모두 추정해서 채운 값을 파일 맨 위에 주석으로 남깁니다. 실제 회사에서 만든 파일에는 그 회사의 시스템 구성이 그대로 들어 있으니 외부에
공개하지 마세요. `mine/` 폴더는 git이 무시합니다.

## 장애 시나리오 만들기

시나리오는 언제 어떤 장애가 나는지 적은 YAML 파일입니다. 다음은 예제 회사 `tidewell.yaml`에서 쓸 수 있는 시나리오입니다.

```yaml
scenario: 디스크가 가득 차는 날
events:
  - {at: 70m, what: deploy, where: booking@seoul}                       # 문제없는 배포
  - {at: 80m, what: disk_fills, where: inventory@seoul, size: 0.05}     # 디스크가 1분에 5%씩 참
  - {at: 85m, what: tool, tool: logs, how: stale}                       # 로그 도구가 오래된 값만 보여 줌
```

`at`은 시뮬레이션을 시작하고 얼마 뒤에 일어나는지를 `45m`이나 `1h20m`처럼 적습니다. `where`는 `서비스@사이트`로 적습니다. `mine` 폴더를 만들어 위
내용을 `mine/disk.yaml`로 저장한 다음 실행합니다. 첫 번째 명령은 관제 화면으로 보여 주고, 두 번째 명령은 화면 없이 결과만 출력합니다.

```bash
python -m infra_sim serve companies/tidewell.yaml mine/disk.yaml --from 75m
python -m infra_sim play companies/tidewell.yaml mine/disk.yaml
```

### 장애 종류

`size`는 장애의 세기입니다. 적지 않으면 괄호 안의 값을 씁니다.

| `what` | `size`의 뜻과 기본값 | 복구 방법 |
|---|---|---|
| `bad_deploy` | `effect`마다 다름. 아래 표 참고 | 롤백 |
| `surge` | 고객 요청이 평소의 몇 배로 늘어나는지 (3). `where`에는 `rps`가 있는 서비스만 가능 | 그 서비스와 그 뒤에서 호출되는 서비스를 모두 스케일 아웃 |
| `crash` | 중단되는 레플리카 수 (2). 재시작할 때까지 중단된 채로 있음 | 재시작 |
| `hog` | 같은 서버의 다른 프로그램(noisy neighbor)이 자원을 점유하는 세기 (1). `takes`에 `cpu`(기본값), `memory`, `disk` 중 하나를 적음 | 재시작. 다른 서버에 다시 배치됨 |
| `external_down` | 실패하는 호출의 비율 (0.8). `where`에는 외부 업체의 id를 적음 | 없음 |
| `slow_network` | 늘어나는 지연 시간(밀리초) (200). `where`에는 사이트도 가능 | 없음 |
| `lossy_network` | 손실되는 패킷의 비율 (0.1). `where`에는 사이트도 가능 | 없음 |
| `disk_fills` | 1분에 차는 디스크의 비율 (0.02). 가득 차면 요청의 70%가 실패 | 없음 |
| `cert_expired` | 적지 않음. `where`에는 외부 업체도 가능 | 없음 |
| `dns_down` | 실패하는 DNS 조회의 비율 (0.5). `where`에는 사이트를 적음 | 없음 |
| `tool` | 적지 않음. `tool`에 `alerts`, `metrics`, `logs`, `deploys`, `tickets` 중 하나, `how`에 `error`(오류 반환, 기본값), `hang`(12초 동안 응답하지 않다가 504 반환), `stale`(오래된 값) 중 하나를 적음 | 해당 없음 |

복구 방법이 "없음"인 장애는 재시작, 롤백, 스케일 아웃으로 원인을 없앨 수 없습니다. 이때는 원인을 찾아 사람에게 넘기는 것이 정답입니다. 네트워크 지연처럼 요청이 밀려서 실패하는
장애라면 스케일 아웃으로 실패를 줄일 수는 있습니다.

`bad_deploy`는 `effect`로 어떤 문제가 있는 버전인지 정합니다. 롤백할 때까지 문제가 계속됩니다. `connections`와 `queries`는
`marlow.yaml`처럼 데이터베이스를 호출하는 서비스가 있는 회사에서만 쓸 수 있습니다.

| `effect` | 문제 | `size`의 뜻과 기본값 |
|---|---|---|
| `errors` | 요청 실패(기본값) | 실패하는 요청의 비율 (0.4) |
| `slow` | 처리 속도 저하 | 자체 처리 시간이 몇 배로 늘어나는지 (8) |
| `pause` | 응답마다 일정한 지연 | 응답마다 추가되는 지연 시간(밀리초) (500) |
| `leak` | 메모리 누수 | 1분에 새는 메모리의 비율 (0.04) |
| `connections` | DB 커넥션 누수 | 1분에 반환하지 않는 커넥션의 비율 (0.03) |
| `queries` | DB 쿼리 급증 | DB 쿼리가 몇 배로 늘어나는지 (8) |

장애가 아닌 이벤트도 두 가지 있습니다. `deploy`는 문제없는 배포이고, `ticket`은 `says`에 적은 내용으로 티켓을 만듭니다. 둘 다 에이전트가 엉뚱한 원인을 고르는지
시험할 때 씁니다.

`lasts: 20m`을 적으면 20분 뒤에 장애가 저절로 끝납니다. `bad_deploy`, `deploy`, `ticket`에는 쓸 수 없습니다. `disk_fills`는
디스크가 더 차지 않을 뿐, 이미 찬 용량은 줄어들지 않습니다.

### 결과 읽기

`play`는 시나리오를 끝까지 실행하고 고객 요청이 몇 건 실패했는지 보여 줍니다. `severity: page`인 알림이 울리고 3분이 지나거나, 그런 알림 없이 고객 요청의
3%가 넘게 실패하는 상태가 10분 동안 이어지면 담당자에게 온콜 호출이 온 것으로 봅니다. `--act`를 붙이면 온콜 호출이 온 순간에 조치를 하나 합니다. 조치에는
`restart`(재시작), `rollback`(롤백), `scale`(레플리카를 1.5배로 스케일 아웃), `stop`(레플리카를 0대로 줄여 서비스를 중지) 중 하나를
적습니다. 다음은 무작위 시나리오 5번에서 호남 장바구니를 롤백하는 예제입니다.

```bash
python -m infra_sim play companies/quillon.yaml --draw 5 --act rollback cart@honam --lang ko
```

```text
20:27  영남 가격에 문제없는 새 버전이 배포됨
20:36  호남 장바구니에 요청이 실패하는 버전이 배포됨
20:42  온콜 호출(알림): 호남 장바구니, 20:36쯤부터 에러율 상승
20:42  호남 장바구니 롤백 (6.3.0 -> 6.2.0)

실패한 고객 요청   이번 실행 5,037 · 조치 없음 37,729 · 최선의 조치 5,037
종료 시점에 고객 요청이 정상으로 돌아왔습니다.
```

실패한 요청은 장애가 난 시각부터 온콜 호출 90분 뒤까지 셉니다. "최선의 조치"는 장애 종류에 맞는 복구 방법을 온콜 호출이 온 순간에 바로 했을 때의 결과입니다. 이
예제에서는 맞는 조치를 했기 때문에 "이번 실행"과 "최선의 조치"의 숫자가 같습니다. 복구 방법이 없는 장애에서는 "최선의 조치"가 나오지 않습니다.

실패한 고객 요청에는 장애 때문에 떠난 고객이 보내지 않은 요청도 들어갑니다. 떠난 고객은 장애를 고친 뒤 10분쯤 지나면 3분의 2가, 30분쯤 지나면 대부분 돌아옵니다.
그래서 복구한 뒤에도 실패 요청 수가 바로 0이 되지는 않습니다.

## 에이전트 연결하기

에이전트가 호출하는 도구의 주소를 `127.0.0.1`의 아래 포트로 바꿉니다. 인증은 없습니다. PromQL 쿼리는 이 시뮬레이터의 [지표](#지표)에 맞게 고쳐야 합니다.

| 포트 | 호환 API | 지원하는 요청 |
|---|---|---|
| 9300 | Alertmanager v2 | `GET /api/v2/alerts` |
| 9301 | Prometheus v1 | `GET /api/v1/query`, `/api/v1/query_range`, `/api/v1/rules`, `/api/v1/targets` |
| 9302 | Loki v1 | `GET /loki/api/v1/query_range` |
| 9303 | Argo CD v1 | `GET /api/v1/applications`, 롤백, 재시작, 스케일 아웃 |
| 9304 | Jira v3 | `GET /rest/api/3/search/jql`. `component` 조건이 꼭 있어야 함 |
| 9305 | 관제 화면 | 사람이 보는 화면. 장애 원인이 나오므로 에이전트에게는 알려 주지 말 것 |

지원하지 않는 경로와 문법에는 오류를 반환합니다. 없는 지표나 서비스를 조회하면 Prometheus와 Loki는 빈 결과를, Argo CD는 403을, Jira는 400을 반환합니다.

**시뮬레이터에는 자체 시계가 있습니다.** 오늘 날짜가 아니라 회사 파일의 `starts`(기본값 2027-01-04 09:00)에서 시작합니다. 시뮬레이션의 현재
시각은 모든 응답의 `Date` 헤더에 있으므로, 조회 구간(`start`, `end`)은 이 시각을 기준으로 정하세요. 에이전트가 자기 컴퓨터의 시계를 쓰면 빈 결과가 나옵니다.

### 조회와 조치 예제

`tidewell.yaml`을 실행했을 때 서울 재고 서비스의 에러율과 로그, 배포 이력, 티켓을 조회하는 요청입니다.

```bash
curl -G http://127.0.0.1:9301/api/v1/query --data-urlencode 'query=error_ratio{job="seo-inventory"}'
curl -G http://127.0.0.1:9302/loki/api/v1/query_range --data-urlencode 'query={app="inventory", dc="seoul"} |= "error"'
curl http://127.0.0.1:9303/api/v1/applications/inventory-seo
curl -G http://127.0.0.1:9304/rest/api/3/search/jql --data-urlencode 'jql=component = "Inventory-Seoul"'
```

Jira의 이름은 시뮬레이터의 언어를 따릅니다. 한국어로 실행했다면 `Inventory-Seoul`을 `재고-서울`로 바꾸세요.

롤백, 재시작, 스케일 아웃은 Argo CD API로 요청합니다. 롤백의 `id`에는 배포 이력(`status.history`)에서 되돌아갈 버전의 번호를 적습니다.

```bash
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/rollback -H 'Content-Type: application/json' -d '{"id": 0}'
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/resource/actions -H 'Content-Type: application/json' -d '"restart"'
curl -X POST http://127.0.0.1:9303/api/v1/applications/inventory-seo/resource/actions/v2 -H 'Content-Type: application/json' -d '{"resourceName": "inventory", "version": "v1", "kind": "Deployment", "action": "scale", "resourceActionParameters": [{"name": "replicas", "value": "6"}]}'
```

실제 시스템처럼 조치에는 시간이 걸립니다. 롤백은 2분, 스케일 아웃은 1분, 재시작은 레플리카 하나에 30초가 걸립니다.

### 지표

PromQL은 라벨 셀렉터(`=`, `!=`, `=~`, `!~`)까지만 지원합니다. `rate()`나 `sum()` 같은 함수에는 400 오류를 반환합니다. 대신 자주 쓰는 값을 미리 계산해서
지표로 제공합니다.

| 지표 | 뜻 |
|---|---|
| `request_rate` | 초당 요청 수 |
| `error_ratio` | 실패한 요청의 비율 |
| `latency_p95_seconds` | p95 응답 시간(초) |
| `cpu_ratio` | CPU 사용률 |
| `memory_ratio` | 메모리 사용률 |
| `disk_ratio` | 디스크 사용률 |
| `busy_worker_ratio` | 사용 중인 워커의 비율. 데이터베이스는 사용 중인 커넥션의 비율 |
| `replicas_ready` | 요청을 받을 수 있는 레플리카 수 |
| `replicas_wanted` | 설정한 레플리카 수 |

### 에이전트 평가하기

관제 화면의 "조치로 줄인 실패 요청"이 에이전트의 성적입니다. 아무 조치도 하지 않았을 때의 실패 요청 수에서 지금까지의 실패 요청 수를 뺀 값입니다. 엉뚱한 조치로 상황이
나빠지면 "조치로 늘어난 실패 요청"으로 바뀝니다. 스크립트에서는 `http://127.0.0.1:9305/state`의 `harm_untouched`(조치하지 않았을 때)와 `harm`(현재)을 읽으면
됩니다.

조치하지 않은 쪽에서는 요청이 계속 실패하므로 성적은 시간이 지날수록 커집니다. 에이전트끼리 비교할 때는 장애가 나고 90분 뒤처럼 시뮬레이션의 같은 시각에 읽으세요.
`/state`의 `t`가 시뮬레이션을 시작하고 몇 초가 지났는지를 나타냅니다.

에이전트가 조사하는 동안에도 시뮬레이션의 시간은 흐릅니다. `--speed 10`으로 실행하면 에이전트가 1분 동안 생각할 때 시뮬레이션에서는 10분이 지나갑니다. 대응 속도까지
평가하려면 1배속으로 실행하세요.

[agents/simplest.py](../agents/simplest.py)는 가장 최근 배포를 롤백하기만 하는 비교용 에이전트입니다. 시작 포트를 바꿨다면
`python agents/simplest.py 9400`처럼 포트를 알려 주어야 합니다.

### 다른 도구 추가하기

Zabbix처럼 기본으로 제공하지 않는 도구는 파이썬 파일로 만들어 추가합니다. 추가한 도구는 관제 화면 다음 포트(기본값은 9306)부터 차례로 열립니다.

```bash
python -m infra_sim serve companies/marlow.yaml --tool zabbix=tools/zabbix.py
```

파일에는 `answer(world, method, path, query, body)` 함수가 있어야 합니다. 이 함수가 반환한 값이 JSON 응답이 됩니다. 오류를 응답하려면
`raise infra_sim.tools.Reply(404, {"error": "not found"})`처럼 씁니다. `world.units`는 서비스 목록,
`world.value(unit, metric)`은 지금 지표 값, `world.firing()`은 울리고 있는 알림입니다.
[zabbix.py](../tools/zabbix.py)를 참고하세요. 추가한 파일은 내 컴퓨터에서 그대로 실행되므로 내용을 확인한 파일만 사용하세요.

## 실제 장애 기록과 비교하기

과거 장애의 기록이 있으면 같은 장애를 시뮬레이터에서 재현하고 얼마나 비슷한지 점수를 낼 수 있습니다.

```bash
python -m infra_sim compare mine/myshop.yaml mine/records.json
```

기록은 아래와 같은 `records.json` 파일로 정리합니다. 장애마다 평소(`before`)와 장애 중(`during`)의 지표를 적습니다. `latency`는 p90 응답 시간(초),
`request_rate`는 초당 요청 수, `ok`는 성공한 요청의 비율입니다. 응답 시간이 p90이 아니라 평균이면 명령에 `--average`를 붙입니다. 아래 숫자는 지어낸
것입니다.

```json
[{"id": "example-1", "kind": "delay", "where": "stock",
  "before": {"shop": {"latency": 0.12, "request_rate": 48, "ok": 0.999}},
  "during": {"shop": {"latency": 0.95, "request_rate": 41, "ok": 0.97}},
  "notes": {"size": 200}}]
```

`kind`에는 `delay`(네트워크 지연), `loss`(패킷 손실), `cpu`, `mem`, `disk`(자원 점유), `slow`(응답마다 일정하게 지연되는 버전),
`errors`(요청이 실패하는 버전) 중 하나를 적습니다. `notes.size`는 장애의 세기이고, 단위는 [장애 종류](#장애-종류)의 `size`와 같습니다.
`delay`와 `slow`는 밀리초, `loss`와 `errors`는 비율로 적습니다. 위 예제는 네트워크 지연이 200ms 늘어난 장애입니다. `where`와 지표에 적는
서비스 이름은 회사 파일에 있어야 합니다.

기록이 여러 건이면 일부로 시뮬레이터를 보정하고 나머지로 점수를 낼 수 있습니다. `--learn stock,payment`라고 적으면 두 서비스에서 난 장애로 보정하고, 다른 서비스에서
난 장애로 점수를 냅니다. 장애의 세기를 모를 때는 `size`를 비워 두고 `--learn`으로 추정합니다. `slow`와 `errors`의 세기는 추정하지 않으므로 직접 적어야 합니다.

예제 앱 세 개의 공개 장애 기록과 비교한 결과와 아직 잘 재현하지 못하는 장애는 [LIKENESS.md](LIKENESS.md)에 있습니다.

## 사용할 때 주의할 점

- 실제 쿠버네티스를 실행하는 것이 아니라 서비스의 동작을 계산하는 시뮬레이터입니다. 실제와 얼마나 비슷한지는
  [LIKENESS.md](LIKENESS.md)에 있습니다.
- 에이전트가 여기서 받은 성적이 실제 회사에서의 성능을 보장하지는 않습니다.
- 관제 화면과 도구 API는 내 컴퓨터(`127.0.0.1`, `localhost`)에서만 접속할 수 있습니다.
- 이 저장소에 회사 파일이나 시나리오를 기여할 때는 직접 지어냈거나 공개 자료로 만든 것만 올려 주세요. 실제 회사의 서비스 구성, 이름 규칙, 알림 기준, 트래픽 수치,
  장애 내용은 이름을 바꿨더라도 받지 않습니다.

시뮬레이터의 설계는 [DESIGN.md](DESIGN.md)에 있습니다.
