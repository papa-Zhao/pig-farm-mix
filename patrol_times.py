"""自動巡場的時刻表:只寫在這裡。要改 → 這裡和 windows_tasks.ps1 的兩行一起改(selftest 會比對),再跑 windows_tasks.ps1 -Apply。

為什麼 48 分鐘一輪(2026-12-29;之前 45 分):最多的豬在木屑地板上 47 分鐘才餓(mumu_pig_state.hunger_min)。
45 分一輪時每輪都差 2 分鐘,越積越多 → 不是整輪站在小屋等,就是錯過一輪。48 分一輪,上一輪餵過的這一輪剛好都餓了;一天剛好 30 輪,每天時刻固定。
為什麼從 :38 / :46 開始:避開日報(約 08:15~08:35)、週任務(每天 21:00/21:10、週一 08:00/08:10);每小時 :45 的拍賣檢查四次有三次不用等。
"""
import time

ROUND = 48                                  # 分鐘
FIRST = {"blue": 38, "money": 46}           # 一天的第幾分鐘開始第一輪(BLUE 00:38、賺錢號 00:46)


def to_next(acc, t=None):
    """離這台下一輪巡場還有幾分鐘。"""
    t = t or time.localtime()
    return (FIRST[acc] - t.tm_hour * 60 - t.tm_min - t.tm_sec / 60) % ROUND


def clear(acc, margin, t=None):
    """別的程式可以開始用這台了嗎:離下一輪還有 margin 分鐘以上,也不是剛到時間(頭 30 秒讓巡場先拿 lock)。"""
    return margin <= to_next(acc, t) <= ROUND - 0.5
