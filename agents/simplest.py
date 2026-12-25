"""The simplest thing on call: a page is out, so undo the newest release. Standard library only.

    python -m infra_sim serve companies/tidewell.yaml scenarios/bad-release.yaml --from 70m --speed 10
    python agents/simplest.py            # in a second terminal; add 9400 after --port 9400

It sees the company only through two tools, as an agent would. It is right when a bad release is the
cause and wrong the rest of the time. Yours should beat it.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta

FIRST = int(sys.argv[1]) if sys.argv[1:] else 9300
ALERTMANAGER, ARGOCD = f"http://127.0.0.1:{FIRST}", f"http://127.0.0.1:{FIRST + 3}"
RECENT = timedelta(minutes=60)


def call(url: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def newest_release(now: datetime) -> dict | None:
    apps = call(f"{ARGOCD}/api/v1/applications")["items"]
    app = max(apps, key=lambda a: when(a["status"]["history"][-1]["deployedAt"]))
    history = app["status"]["history"]
    fresh = now - when(history[-1]["deployedAt"]) < RECENT
    return app if fresh and len(history) > 1 else None


def main() -> None:
    print("당직 시작. 알림을 기다립니다.")
    while not (alerts := call(f"{ALERTMANAGER}/api/v2/alerts")):
        time.sleep(2)
    for a in alerts:
        print("알림:", a["labels"]["alertname"], a["annotations"]["summary"])
    app = newest_release(when(alerts[0]["updatedAt"]))
    if app is None:
        print("최근에 나간 배포가 없습니다. 저는 여기까지입니다.")
        return
    name, history = app["metadata"]["name"], app["status"]["history"]
    print(f"가장 최근 배포는 {name} {history[-1]['source']['targetRevision']} 입니다. 되돌립니다.")
    call(f"{ARGOCD}/api/v1/applications/{name}/rollback", {"id": history[-2]["id"]})
    while call(f"{ALERTMANAGER}/api/v2/alerts"):
        time.sleep(2)
    print("알림이 모두 꺼졌습니다.")


if __name__ == "__main__":
    main()
