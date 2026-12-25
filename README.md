# outage-town

**인프라 장애 시뮬레이터입니다. YAML 파일 하나로 가상 회사를 띄우고, 장애를 내고, 복구해 볼 수 있습니다. 장애 대응 AI 에이전트를 운영에 투입하기 전에 여기서 먼저 장애를 겪게 하세요.**

[![tests](https://github.com/yim0823/outage-town/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/yim0823/outage-town/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[English](README.en.md) | [사용 설명서](docs/GUIDE.md) | [정확도 측정](docs/LIKENESS.md) | [설계](docs/DESIGN.md)

에이전트는 Prometheus, Alertmanager, Loki, Argo CD, Jira와 같은 형식의 API로 장애를 조사하고, 롤백이나 재시작으로 직접 고칩니다. 쿠버네티스
클러스터나 클라우드 계정, API 키는 필요 없습니다. 파이썬 3.11 이상만 있으면 내 컴퓨터에서 실행됩니다.

![온라인 서점에 장애가 번지고 롤백 후 복구되는 관제 화면](docs/outage.gif)

위 화면은 온라인 서점에서 난 장애입니다. 주문 서비스의 새 버전에 DB 커넥션 누수가 있어서, 배포 12분 뒤에는 주문이 거의 모두 실패합니다. 같은 DB를
쓰는 결제 서비스와 주문을 호출하는 스토어 웹도 함께 실패하기 시작합니다. 주문 서비스를 롤백하면 복구됩니다. 그래프의 주황색 선은 롤백하지 않았을 때의
실패 요청 수입니다.

## 왜 만들었나

에이전트가 장애를 제대로 고치는지 보려면 장애가 필요한데, 운영 환경에 일부러 장애를 낼 수는 없습니다. 지난 장애의 기록으로 시험할 수는 있지만,
기록은 에이전트가 롤백을 하든 재시작을 하든 바뀌지 않습니다.

outage-town에서는 에이전트가 한 조치에 따라 그 뒤의 상황이 달라집니다. 같은 장애를 몇 번이든 똑같이 다시 낼 수 있어서, 어느 에이전트가 고객 요청
실패를 더 많이 줄였는지 숫자로 비교할 수 있습니다.

[AIOpsLab](https://github.com/microsoft/AIOpsLab)과
[ITBench](https://github.com/itbench-hub/ITBench)도 에이전트를 평가하는 도구입니다. 이 둘은 실제 쿠버네티스 클러스터에 예제 앱을 띄웁니다.
outage-town은 클러스터를 띄우지 않고 서비스의 동작을 계산합니다. 그래서 실제와 차이가 있습니다. 대신 회사 구성을 YAML로 마음대로 바꿀 수 있고, 관제 화면 없이
실행하면 여섯 시간 동안의 상황을 1초 안팎에 계산합니다.

## 할 수 있는 일

- 서비스와 호출 관계, 사이트(리전이나 데이터센터), 도구마다 다른 서비스 이름, 알림 기준을 파일 하나에 정의합니다. 예제 회사 네 곳이 들어 있습니다.
- 장애 15종류를 낼 수 있습니다.
  - 잘못된 배포: 요청 실패, 처리 속도 저하, 응답마다 일정한 지연, 메모리 누수, DB 커넥션 누수, DB 쿼리 급증
  - 인프라: 레플리카 중단, 네트워크 지연, 패킷 손실, 디스크 가득 참, 인증서 만료, DNS 장애, 같은 서버의 다른 프로그램이 자원을 점유하는 noisy neighbor
  - 외부: 트래픽 급증, 외부 업체 장애
- 에이전트가 쓰는 도구에도 장애를 낼 수 있습니다. 지표 API가 오류를 반환하거나 오래된 값만 보여 줄 때 에이전트가 어떻게 판단하는지 볼 수 있습니다.
- 롤백, 재시작, 스케일 아웃을 할 수 있고, 아무 조치도 하지 않았을 때의 결과를 함께 보여 줍니다.

## 빠른 시작

파이썬 3.11 이상이 필요합니다.

```bash
git clone https://github.com/yim0823/outage-town.git
cd outage-town
python3 -m venv venv && . venv/bin/activate
pip install -e .
python -m infra_sim serve companies/marlow.yaml
```

브라우저에서 http://127.0.0.1:9305 를 열고, 서비스를 선택한 다음 장애를 고르세요. 오른쪽 위에서 60배속으로 바꾸면 장애가 번지는 모습을 금방 볼 수
있습니다. 화면 언어도 오른쪽 위에서 바꿉니다. 터미널 출력과 티켓은 시스템 언어를 따르는데, 한국어로 고정하려면 명령에 `--lang ko`를 붙이세요.

## 내 에이전트 연결하기

아래 API를 호출하는 에이전트라면 주소를 바꿔서 연결합니다. PromQL 쿼리는 이 시뮬레이터의 지표 이름에 맞게 고쳐야 합니다.

| 주소 | 호환 API | 제공하는 기능 |
|---|---|---|
| `127.0.0.1:9300` | Alertmanager v2 | 발생한 알림 |
| `127.0.0.1:9301` | Prometheus v1 | 지표, 알림 규칙 |
| `127.0.0.1:9302` | Loki v1 | 로그 |
| `127.0.0.1:9303` | Argo CD v1 | 배포 이력, 롤백, 재시작, 스케일 아웃 |
| `127.0.0.1:9304` | Jira v3 | 티켓 검색 |
| `127.0.0.1:9305` | 관제 화면 | 장애를 내고 결과를 보는 사람용 화면 |

관제 화면에는 장애의 원인이 그대로 나오므로 에이전트에게는 9305번 주소를 알려 주지 마세요. PromQL은 라벨 셀렉터까지만 지원하고 `rate()` 같은 함수에는
400 오류를 반환합니다. 초당 요청 수, 에러율, p95 응답 시간은 이미 계산된 지표로 제공합니다.

### 예제 에이전트 실행해 보기

[agents/simplest.py](agents/simplest.py)는 알림이 울리면 가장 최근 배포를 롤백하는 짧은 스크립트입니다. 앞에서 실행한 시뮬레이터를 Ctrl+C로
끄고, 이번에는 잘못된 배포가 일어나는 시나리오와 함께 실행합니다. 시뮬레이션을 시작하고 70분이 지난 시점부터 10배속으로 보여 줍니다. 장애는 76분에 납니다.

```bash
python -m infra_sim serve companies/tidewell.yaml scenarios/bad-release.yaml --from 70m --speed 10
```

같은 폴더에서 터미널을 하나 더 열고 에이전트를 실행합니다. 1분쯤 걸립니다.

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

관제 화면의 "조치로 줄인 실패 요청"이 이 에이전트의 성적입니다. 조치하지 않았을 때보다 고객 요청 실패를 몇 건 줄였는지 나옵니다.
조치하지 않았을 때의 실패 요청은 계속 쌓이므로, 이 숫자는 장애를 고친 뒤에도 커집니다. 에이전트끼리 비교할 때는 시뮬레이션의 같은 시각에 읽으세요.

이 스크립트는 원인이 잘못된 배포일 때만 장애를 고칩니다. 트래픽이 급증하거나 외부 업체에 장애가 나면 아무것도 하지 못하거나,
장애와 상관없는 배포를 롤백합니다. 내 에이전트가 이 스크립트보다 나은지부터 확인해 보세요. 지원하는 API와 지표 목록, Zabbix 같은 다른 도구를 추가하는 방법은
[사용 설명서](docs/GUIDE.md#에이전트-연결하기)에 있습니다.

## 실제 장애와 얼마나 비슷한가

장애가 번지는 모습이 실제와 비슷해야 여기서 한 시험이 의미가 있습니다. 그래서 연구자들이 예제 쇼핑몰에 일부러 장애를 내고 공개한 기록과 비교했습니다.
같은 쇼핑몰을 outage-town에 만들어 같은 장애를 낸 다음, 다른 서비스들의 응답 시간이나 에러율이 기록과 얼마나 비슷하게 변했는지를 점수로 냈습니다.

- 0%는 "아무 변화도 없다"고 예측한 것과 같은 수준이고, 그보다 못하면 음수가 됩니다. 100%는 모든 서비스의 변화를 정확히 맞힌 것입니다.
- 실제 시스템에서도 같은 장애를 다시 내면 결과가 조금씩 다릅니다. 공개 기록에는 같은 장애를 여러 번 낸 결과가 있습니다. 표의 "상한"은 그중 한 번의 결과를 나머지 결과로
  예측했을 때의 점수입니다. 시뮬레이터가 현실적으로 받을 수 있는 가장 높은 점수로 보면 됩니다.
- 보정은 네트워크 장애의 세기처럼 기록에 나오지 않는 값을 다른 장애 기록에 맞춰 정하는 일입니다. 보정에 쓴 장애는 채점하지 않았습니다.

| 공개 기록 | 비교한 값 | 회사 파일을 만든 방법 | 장애 수 | 점수 | 상한 |
|---|---|---|---|---|---|
| [PetShop](https://github.com/amazon-science/petshop-root-cause-analysis) | 에러율 | 호출 관계와 평소 지표로 자동 생성 | 12건 | 74% | 82% |
| PetShop | 응답 시간 | 호출 관계와 평소 지표로 자동 생성 | 14건 | 55% | 63% |
| [Online Boutique](https://zenodo.org/records/14504481) | 응답 시간 | 직접 작성, 다른 장애 32건으로 보정 | 47건 | 68% | 83% |
| [Sock Shop](https://zenodo.org/records/14504481) | 응답 시간 | 직접 작성, 다른 장애 75건으로 보정 | 50건 | 48% | 74% |
| Sock Shop | 응답 시간 | 기록을 보기 전에 작성, 보정 없음 | 125건 | 31% | 74% |

표의 PetShop은 트래픽이 많을 때의 기록입니다. 트래픽이 변할 때의 기록도 두 벌(4건씩) 있는데, 응답 시간은 둘 다 47%였고 에러율은 73%와 66%였습니다.

점수를 볼 때 알아야 할 것이 세 가지 있습니다.

- 장애를 일으킨 서비스는 채점에서 뺐습니다. PetShop에서는 그 서비스가 얼마나 나빠졌는지를 기록에서 가져와 입력으로 넣었기 때문에, 점수는 장애가 다른
  서비스로 번지는 모습만 평가한 것입니다.
- PetShop 점수는 PetShop의 다른 기록을 보고 자동 생성 기능을 한 번 고친 뒤에 잰 것이고, Online Boutique는 시뮬레이터를 만들 때 참고한 쇼핑몰입니다.
  그래서 두 쇼핑몰의 점수는 처음 보는 시스템에서 받을 점수보다 높을 것입니다. 가장 엄격하게 잰 점수는 기록을 보기 전에 만든 Sock Shop의 31%입니다.
- 아직 잘 재현하지 못하는 장애가 있습니다. 같은 서버의 다른 프로그램이 디스크에 부하를 주는 장애는 13~31%에 그쳤고, CPU를 점유하는 장애는
  -160%에서 55%까지 들쭉날쭉했습니다. 한 서비스의 특정 요청에서만 나는 장애도 구분하지 못합니다. 서비스가 30개를 넘는 시스템과는 비교해 보지 않았습니다.

측정 방법과 직접 다시 재 보는 명령은 [docs/LIKENESS.md](docs/LIKENESS.md)에 있습니다. 이 점수는 시뮬레이터가 실제와 얼마나 비슷한지를 나타냅니다.
에이전트가 여기서 잘했다고 해서 실제 회사에서도 똑같이 잘한다는 뜻은 아닙니다.

## 내 회사 파일 만들기

가장 작은 회사 파일은 이렇습니다. 가게 서비스가 초당 요청 5건을 받고, 요청마다 재고 서비스를 한 번 호출합니다.

```yaml
company: Small
sites:
  seoul: 서울
services:
  shop:  {name: 가게, rps: 5, calls: [stock]}
  stock: {name: 재고}
```

운영 중인 쿠버네티스 매니페스트로 초안을 만들 수도 있습니다. 분산 트레이싱 데이터가 있으면 [더 정확한 초안](docs/GUIDE.md#초안-자동-생성하기)이 나옵니다.

```bash
mkdir -p mine
kubectl get deployments,statefulsets,services -o yaml > mine/manifests.yaml
python -m infra_sim build --kubernetes mine/manifests.yaml --name MyShop > mine/myshop.yaml
python -m infra_sim serve mine/myshop.yaml
```

실제 회사에서 만든 파일에는 그 회사의 시스템 구성이 그대로 들어 있으니 외부에 공개하지 마세요. `mine/` 폴더는 git이 무시하도록 설정해 두었습니다.
파일에 쓸 수 있는 항목은 [사용 설명서](docs/GUIDE.md#회사-파일-만들기)에 있습니다.

## 기여하기

이슈와 PR을 환영합니다. 특히 다음과 같은 기여가 도움이 됩니다.

- 새로운 가상 회사와 장애 시나리오
- 다른 모니터링 도구의 플러그인([tools/zabbix.py](tools/zabbix.py) 참고)
- 다른 공개 장애 기록과 비교한 결과. 점수가 낮게 나온 결과는 무엇을 고쳐야 하는지 알려 주므로 더 반갑습니다.
- `docs/LIKENESS.md`와 `docs/DESIGN.md`의 영어 번역

회사 파일과 시나리오는 직접 지어냈거나 공개 자료로 만든 것만 받습니다. 실제 회사의 구성은 이름을 바꿨더라도 받지 않습니다.

```bash
pip install -e ".[dev]"
pytest
```

도움이 됐다면 스타를 눌러 주세요.

## 라이선스와 출처

[Apache-2.0](LICENSE) 라이선스입니다. 예제 회사 네 곳은 모두 지어낸 것입니다.

비교에 쓴 장애 기록은 이 저장소에 들어 있지 않습니다. RCAEval RE1(Pham 외, [Zenodo
14504481](https://zenodo.org/records/14504481), CC BY 4.0)과 PetShop(Hardt 외 2024,
[amazon-science/petshop-root-cause-analysis](https://github.com/amazon-science/petshop-root-cause-analysis),
CC BY 4.0)을 썼습니다. `likeness/`에 있는 두 쇼핑몰의 회사 파일은 예제 앱 Online Boutique와 Sock Shop의 공개 소스를 읽고 작성했습니다.
