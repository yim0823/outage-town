# outage-town

**설정 파일 한 장이면 회사가 서고, 장애가 나고, 고칠 수 있습니다.**

[![tests](https://github.com/yim0823/outage-town/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/yim0823/outage-town/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[English](README.en.md) · [사용 설명서](docs/GUIDE.md) · [진짜와 얼마나 닮았나](docs/LIKENESS.md) · [설계](docs/DESIGN.md)

![장애가 번지고, 되돌리자 가라앉는 모습](docs/outage.gif)

온라인 서점의 주문 서비스에 데이터베이스 연결을 돌려주지 않는 버전이 나갔습니다. 12분 뒤 주문이 전부 실패합니다. 같은 데이터베이스를
쓰는 결제와 앞의 매장 화면까지 번집니다. 이전 버전으로 되돌리자 가라앉습니다. 주황 선은 손대지 않았다면 갔을 길입니다.

자율주행차는 도로에 나가기 전에 시뮬레이션에서 수없이 부딪힙니다. **서버 장애를 대신 고치겠다는 AI 에이전트는 어디서 연습할까요?**
진짜 회사에서는 같은 장애를 두 번 낼 수 없습니다. 여기서는 몇 번이고 낼 수 있습니다.

## 무엇을 할 수 있나

- **회사를 세웁니다.** 서비스, 지점, 서로 부르는 관계, 도구마다 다른 이름, 알림 기준까지 YAML 한 장에 적습니다. 지어낸 회사 넷이 들어 있습니다.
- **장애를 냅니다.** 15가지입니다. 나쁜 배포 여섯(실패, 느려짐, 멈칫, 메모리 누수, 데이터베이스 연결 고갈, 질문 폭증), 고객 폭주, 서버 상실,
  서버를 빼앗는 이웃, 외부 업체 장애, 네트워크 지연과 손실, 디스크 참, 인증서 만료, DNS 장애.
- **관측 도구도 고장 냅니다.** 지표가 멈추거나, 로그가 오류를 내거나, 옛 값을 보여 줍니다.
- **고칩니다.** 롤백, 재시작, 늘리기를 하면 그 뒤가 정말 달라집니다. 손대지 않은 똑같은 회사와 나란히 보여 줍니다.
- **똑같이 다시 냅니다.** 같은 설정, 같은 조치면 숫자까지 같습니다. 여섯 시간이 1초 남짓에 지나갑니다.

쿠버네티스도, 클라우드 계정도, API 키도 필요 없습니다. 파이썬만 있으면 이 컴퓨터 안에서 돕니다.

## 1분이면 봅니다

```bash
git clone https://github.com/yim0823/outage-town.git
cd outage-town
python3 -m venv venv && . venv/bin/activate
pip install -e .
python -m infra_sim serve companies/marlow.yaml
```

http://127.0.0.1:9305 를 열고, 서비스를 누르고, 장애를 고르세요. 60배로 돌리면 번지는 것이 금방 보입니다.
한국어와 영어는 화면 오른쪽 위에서 바꿉니다. 터미널에 나오는 말까지 정하려면 명령에 `--lang ko`를 붙입니다.

## 진짜 장애 기록과 견줬습니다

"그럴듯해 보인다"로는 부족해서 쟀습니다. 연구자들이 진짜 서버에 예제 상점을 띄우고 **일부러 고장 낸 공개 기록** 셋을 골라, 같은 상점을
여기에 세우고 같은 고장을 냈습니다. 다른 서비스가 몇 배로 느려졌는지, 얼마나 실패했는지를 진짜와 견준 점수입니다.

| 공개 기록 | 회사 파일을 어떻게 만들었나 | 잰 장애 | outage-town | 현실끼리 |
|---|---|---|---|---|
| [PetShop](https://github.com/amazon-science/petshop-root-cause-analysis)(손님 많을 때), 요청 실패 | **자동** (연결 관계와 평소 지표만) | 12건 | **74%** | 82% |
| PetShop(손님 많을 때), 응답 시간 | **자동** | 14건 | **55%** | 63% |
| [Online Boutique](https://zenodo.org/records/14504481), 응답 시간 | 손으로 쓰고, 다른 서비스의 장애로 배움 | 47건 | **68%** | 83% |
| [Sock Shop](https://zenodo.org/records/14504481), 응답 시간 | 손으로 쓰고, 다른 서비스의 장애로 배움 | 50건 | **48%** | 74% |
| Sock Shop, 응답 시간 | 기록을 보기 전에 쓰고, 아무것도 안 배움 | 125건 | 31% | 74% |

- **0%** 는 "아무 일도 안 난다"고 말하는 것과 같고, **100%** 는 모든 서비스를 정확히 맞힌 것입니다.
- **현실끼리** 는 같은 장애를 다른 날 또 낸 기록으로 맞혔을 때의 점수입니다. 현실도 자기를 이만큼만 닮으니 사실상 천장입니다.
- 장애를 일으킨 서비스는 빼고, 번진 서비스만 셉니다. PetShop은 처음 맞은 서비스가 얼마나 아팠는지를 알려 주고 시작합니다.
- PetShop의 자동 생성기는 같은 앱의 다른 기록(손님 적을 때)을 보고 한 번 고쳤습니다. 손님 수가 바뀌는 나머지 기록 둘에서는 응답 시간
  47%, 요청 실패 66~73%였습니다.

어떻게 쟀고 어디까지 믿을 수 있는지, 각자 다시 재는 명령까지 [docs/LIKENESS.md](docs/LIKENESS.md)에 있습니다.

### 아직 못 닮는 것

- 다른 프로그램이 서버의 디스크를 차지한 장애는 13~31%에 그칩니다. CPU를 차지한 장애는 들쭉날쭉합니다.
- 같은 서비스의 어떤 요청만 아픈 장애는 구분하지 못합니다.
- 견준 상점은 모두 서비스 30개 안쪽의 예제 앱입니다. 큰 회사에서도 이만큼 닮는다는 증거는 아직 없습니다.

여기 점수로 진짜 회사에서의 성능을 말하지 마세요. 틀린 장면을 찾아 에이전트를 고치는 데 쓰는 물건입니다.

## 내 에이전트를 당직으로 세우기

시뮬레이터는 어떤 에이전트도 모릅니다. 흔히 쓰는 도구의 API 모양으로만 답하므로, 그 API를 읽을 줄 알면 붙습니다.

| 주소 | 흉내 내는 도구 | 보이는 것 |
|---|---|---|
| `127.0.0.1:9300` | Alertmanager v2 | 울리는 알림 |
| `127.0.0.1:9301` | Prometheus v1 | 지표, 알림 규칙 |
| `127.0.0.1:9302` | Loki v1 | 로그 |
| `127.0.0.1:9303` | Argo CD v1 | 배포 이력, **롤백 · 재시작 · 늘리기** |
| `127.0.0.1:9304` | Jira v3 | 티켓 |
| `127.0.0.1:9305` | 관제 화면 | 사람용입니다. 정답이 보이니 에이전트에게는 주지 마세요 |

가장 단순한 당직자가 들어 있습니다. 알림이 울리면 가장 최근 배포를 되돌립니다. 앞에서 켠 회사는 Ctrl+C로 끄고,
장애가 예정된 회사를 켭니다.

```bash
python -m infra_sim serve companies/tidewell.yaml scenarios/bad-release.yaml --from 70m --speed 10
```

터미널을 하나 더 열어 같은 폴더에서 당직을 세웁니다. 1분쯤 걸립니다.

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

나쁜 배포일 때만 맞습니다. [agents/simplest.py](agents/simplest.py)는 표준 라이브러리만 쓴 짧은 파일이니, 여기서부터 이겨 보세요.
Zabbix처럼 다른 도구를 쓰는 회사라면 [파일 하나로 끼웁니다](docs/GUIDE.md#에이전트-붙이기).

## 내 회사 세우기

가장 작은 회사는 이만큼입니다.

```yaml
company: Small
sites:
  one: 한 곳
services:
  shop:  {name: 가게, rps: 5, calls: [stock]}
  stock: {name: 창고}
```

손으로 쓰지 않아도 됩니다. 쿠버네티스 매니페스트나, 추적 도구의 서비스 지도와 평소 지표에서 초안을 뽑습니다.

```bash
mkdir -p mine
python -m infra_sim build --kubernetes manifests.yaml --name MyShop > mine/myshop.yaml
```

지난 장애 기록이 있으면 `compare`로 내 회사와 얼마나 닮았는지도 잴 수 있습니다. 자세한 것은 [사용 설명서](docs/GUIDE.md)에 있습니다.

> **진짜 회사에서 뽑은 파일에는 그 회사의 구성이 그대로 들어 있습니다.** 공개된 곳에 올리지 마세요. `mine/` 폴더는 git이 무시합니다.

## 함께 만들기

이슈와 PR을 환영합니다. 특히 이런 것이 반갑습니다.

- 지어낸 회사와 장면
- 끼워 쓰는 도구 파일([tools/zabbix.py](tools/zabbix.py)가 본보기)
- 공개된 다른 장애 기록과 견준 결과. 점수가 낮게 나온 것일수록 좋습니다
- `docs/`의 닮은 정도 문서와 설계 문서의 영어 번역

회사 파일과 장면은 지어냈거나 공개 자료에서 온 것만 받습니다. 실제 회사의 것은 이름을 바꿨어도 받지 않습니다.

```bash
pip install -e ".[dev]"
pytest
```

쓸모가 있었다면 별을 눌러 주세요. 같은 것을 찾는 다음 사람이 발견하기 쉬워집니다.

## 라이선스와 출처

[Apache-2.0](LICENSE). 들어 있는 회사 넷은 모두 지어낸 것입니다.

견줄 때 쓴 기록은 이 저장소에 넣지 않았습니다. RCAEval RE1(Pham 외, [Zenodo 14504481](https://zenodo.org/records/14504481), CC BY 4.0)과
PetShop(Hardt 외 2024, [amazon-science/petshop-root-cause-analysis](https://github.com/amazon-science/petshop-root-cause-analysis), CC BY 4.0)입니다.
`likeness/`의 두 상점은 공개 예제 앱 Online Boutique와 Sock Shop의 공개 소스를 읽고 쓴 설명입니다.
