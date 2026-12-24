"""圖鑑已收錄、codex_img 卻沒有圖的豬(2026-12-24)。

出貨登記(routine.note_codex_pending)只認得巡場自己出的貨;使用者手動出貨、拍賣的豬(#145 埃及豬)不會登記,
圖就一直沒裁。所以改以 codex_scan.py 讀到的「已收錄」名單為準,缺圖的一起交給 codex_sync.py 補裁。
codex_sync.py / daily_prep.py / hourly.py 共用;只讀檔,不碰遊戲。
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN = {"blue": "codex_blue.json", "money": "codex_money.json"}


def missing(acct):
    """acct = blue / money。回傳該帳號圖鑑已收錄但沒有 codex_img\\<pNo>.png 的 pNo(掃描檔讀不到 → [])。"""
    try:
        rows = json.load(open(os.path.join(HERE, SCAN[acct]), encoding="utf-8-sig")).get("collected", [])
    except (OSError, ValueError):
        return []
    nos = {int(x["pNo"]) for x in rows if x.get("pNo") is not None}
    return sorted(n for n in nos if not os.path.exists(os.path.join(HERE, "codex_img", f"{n}.png")))


if __name__ == "__main__":
    for a in SCAN:
        print(a, missing(a))
