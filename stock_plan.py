r"""進貨順序:狩獵和 A/B/C 進貨放在同一層,依「每欄位每天拿到未收集圖鑑的機率」排。

    python stock_plan.py blue [自由點數]     # 印出排序,第一名是狩獵時印出它的狩獵規則(不碰遊戲)

2026-12-25 使用者:先排「地區唯一圖鑑」(hunt_plan.unique_field:只在一個「場地×券別」抓得到、進貨買不到的未收集品種)。
  第一層:抓得到地區唯一圖鑑的狩獵,依唯一值(同下面公式,分數換成地區唯一圖鑑的機率)排,一律在第二層前面。
  第二層:其他狩獵和 A/B/C 進貨,依排序值排。
排序值 = 分數 ÷ (佔欄小時 + 花費 ÷ PT_PER_HOUR) × 24
  - 分數 = 拿到未收集圖鑑的機率,每種圖鑑再乘權重 1/√可用管道數(hunt_plan.weight,使用者 2026-12-16 選 F)。
      進貨 X級:Σ 未收集且沒在養的品種的實際進貨機率(hunt_plan.buy_rates,網站資料,跟實際進貨紀錄吻合)。
      狩獵(場地+券別):hunt_plan.pools 的 score = 一張券(5 隻、3 繩)照最好的做法平均抓到多少(2026-12-29;以前只看最好顏色的比例 × 0.9,低估約一半)。
      已收集、但養大配種還能配出新圖鑑的品種(hunt_plan.parents)也有價值:♀ 借公豬 1 次 ×0.6、2 次 ×0.36 …,兩邊同樣算(2026-12-29)。
  - 佔欄小時 = 平均成豬時間(木屑地板)+ 等下一輪巡場出貨。小屋一直是滿的(7/7),欄位才是瓶頸:
      ★4、5 的豬要佔 13~20 小時,★1、2 只要 6~8 小時。
  - 花費換算成欄位時間:一個欄位一小時大約賺 PT_PER_HOUR pt,所以 500pt 約等於多佔 2.5 小時。
沿革:12-16 使用者定「每 pt」再改「pt 的權重降低,點數賺得很快」(÷ √花費);12-22 使用者同意校正機率和佔欄時間:
  以前進貨假設池內每種機率相同(C 低估一半、A 高估一倍),而且沒算成豬時間。
同分時:分數高的先、狩獵在進貨後面。
限制(不能用的選項不列):
  - 進貨要場主等級夠(A 要 3 級)、自由點數 ≥ 價格。BLUE 的 strategy.json buy_grade 不再當上限(2026-12-16 起由機率決定),
    reserve_pt 照用(自由點數 = pt − 挑食飼料 − reserve_pt,hourly 算好傳進來)。
  - 狩獵規則同 hunt_daily.options:稀有券每天 2 次、沒券時每週最多買 7 張(hunt_daily.SPECIAL_WEEKLY_BUY);普通券不限,沒券且自由點數 ≥500 用 pt 買;每次巡場最多 3 次。
hourly.py(BLUE --auto)每一格空位呼叫 rank():第一名是進貨 → 那一級把能買的空位一次買完;
第一名是狩獵 → 跑 hunt_auto;沒留下豬(沒抓到/放生/失敗)→ 那一格改用排名最高的進貨等級買 1 頭。
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hunt_daily as HD                     # noqa: E402
import hunt_plan                            # noqa: E402
import strategy                             # noqa: E402

# 每一格的花費:進貨 = 該級價格;狩獵 = 一張券的價值。普通券 500pt(商店價)。
# 稀有券來自任務獎勵和每週用 pt 買的(最多 7 張)(2026-12-25 使用者同意花這筆)→ 也算 500pt(= 一次狩獵的機會成本;若照商店價 10000 永遠排不到,券會一直放著)
TICKET_COST = {"NORMAL": 500, "SPECIAL": 500}
PT_PER_HOUR = 200                           # 一個欄位一小時約賺多少 pt(12-15~12-22 兩帳號實際出貨:A 200、C 228)
GROW = 0.8 * 1.013                          # 木屑地板 ×0.8、實測修正 ×1.013(同 mumu_pig_state)
WAIT_H = 0.4                                # 長成後平均等多久才輪到巡場出貨(每 48 分一輪的一半)


def slot_hours(life):
    """基礎成豬時數 → 佔欄位幾小時。"""
    return (life or 12) * GROW + WAIT_H


def buy_options(acc, free_pt=None, owned=None):
    have, _ = hunt_plan.collected(acc)
    par = hunt_plan.parents(acc, have)
    owned = set(HD.owned_now() if owned is None else owned) | hunt_plan.plaza_owned(acc)
    about, rates = hunt_plan.about(), hunt_plan.buy_rates()
    out, why = [], []
    for grade, price in strategy.GRADE_PRICE.items():
        pool = {n: r for n, r in rates.get(grade, {}).items() if n in about}
        if not pool:
            why.append(f"{grade}級:pig-list 讀不到進貨機率")
            continue
        if not strategy.unlocked(acc, grade):
            why.append(f"{grade}級未解鎖")
            continue
        if free_pt is not None and free_pt < price:
            why.append(f"{grade}級:自由點數 {free_pt} 不夠 {price}")
            continue
        new = [n for n in pool if n not in have and n not in owned]
        raw = sum(pool[n] for n in new)
        breed = sum(r * sum(par.get(n, (0, 0))) / 2 for n, r in pool.items())      # 公母各半
        p = sum(pool[n] * hunt_plan.weight(n) for n in new) + breed
        life = sum(r * (about[n]["life"] or 12) for n, r in pool.items()) / sum(pool.values())
        out.append(dict(kind="buy", grade=grade, price=price, p=round(p, 3), new=len(new), life=life,
                        why=f"進貨 {grade}級({price}pt):品種池 {len(pool)} 種,未收集且沒在養 {len(new)} 種"
                            f"(機率 {raw:.0%},加權 {p:.3f},其中能配種的 {breed:.3f})"))
    return out, why


def cost(o):
    return o["price"] if o["kind"] == "buy" else TICKET_COST[o["btn"]]


def rank(acc="blue", free_pt=None, done=(), owned=None):
    """回傳 (依排序值排好的選項, 不能用的原因)。每個選項多了 cost(pt)、hours(佔欄小時)、value(排序值,見檔頭)。"""
    hunts, w1 = HD.options(acc, free_pt, done, owned)
    buys, w2 = buy_options(acc, free_pt, owned)
    opts = buys + hunts
    for o in opts:
        o["cost"], o["hours"] = cost(o), round(slot_hours(o.get("life")), 1)
        o["value"] = round(o["p"] / (o["hours"] + o["cost"] / PT_PER_HOUR) * 24, 3)
        o["uniq_value"] = round(o.get("uniq", 0) / (o["hours"] + o["cost"] / PT_PER_HOUR) * 24, 3)
    # 2026-12-25 使用者:有彩色蘑菇就先用在最難抓的場地(hunt_plan.mushroom_picks);沒有蘑菇時順序不變
    opts.sort(key=lambda o: (-(o.get("mushroom") or {}).get("gain", 0), -o["uniq_value"], -o["value"], -o["p"], o["kind"] == "hunt"))
    return opts, w1 + w2


def best_buy(opts):
    return next((o for o in opts if o["kind"] == "buy"), None)


def label(o):
    return f"進貨 {o['grade']}級" if o["kind"] == "buy" else f"狩獵 {o['field']}{o['ticket']}券"


def line(o):
    tag = f"[地區唯一 {o['uniq_value']:.2f}] " if o.get("uniq_value") else ""
    return f"{tag}{o['value']:.2f}  {label(o)}  ({o['p']:.3f} / {o['hours']:g}h / {o['cost']}pt)"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    acc = sys.argv[1] if len(sys.argv) > 1 else "blue"
    free = int(sys.argv[2]) if len(sys.argv) > 2 else None
    opts, why = rank(acc, free)
    print(f"排序值 = 分數 ÷ (佔欄小時 + 花費/{PT_PER_HOUR}) × 24;括號 = 分數 / 佔欄小時 / 花費")
    for i, o in enumerate(opts, 1):
        print(f"  {i}. {line(o)}  {o['why']}")
    if why:
        print("不能用:" + ";".join(why))
    if opts and opts[0]["kind"] == "hunt":
        print("--- 第一名是狩獵,規則:")
        print("\n".join(hunt_plan.describe(opts[0]["plan"])))
        b = best_buy(opts)
        print(f"狩獵沒留下豬 → 改買 {b['grade']}級 1 頭" if b else "狩獵沒留下豬 → 沒有可買的等級")
