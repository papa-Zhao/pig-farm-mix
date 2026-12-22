"""小失敗先重試、連續失敗才叫醒 AI(2026-12-15)。

餵食卡住、放牧拖不進去、放進廣場失敗,下一輪自動巡場多半就好了,不值得叫醒 AI。
bump(key) 記一次失敗並回傳「連續」次數;成功時 bump(key, reset=True) 清掉。
超過 STALE_H 小時沒再失敗的舊紀錄不算連續(豬已出貨/已解決)。
紀錄檔:soft_retry_ai.json(BLUE)/ soft_retry_money.json(賺錢號)。
"""
import json, os, time

from mumu_mem import IS_BLUE

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "soft_retry_ai.json" if IS_BLUE else "soft_retry_money.json")
STALE_H = 4                                 # 兩次失敗間隔超過這麼久就重新算


def _load():
    try:
        return json.load(open(PATH, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def bump(key, reset=False):
    d, now = _load(), time.time()
    d = {k: v for k, v in d.items() if now - v[1] < STALE_H * 3600}
    if reset:
        d.pop(key, None)
        n = 0
    else:
        n = d.get(key, [0, now])[0] + 1
        d[key] = [n, now]
    json.dump(d, open(PATH, "w", encoding="utf-8"), ensure_ascii=False)
    return n
