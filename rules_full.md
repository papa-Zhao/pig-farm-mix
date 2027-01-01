# 養豬場MIX 巡場規則 — 完整版(只在 MODE=FULL / STOP 時讀)

Placeholders come from your account's full file (blue_full.md / money_full.md): `{adb}`, `{mem}`, `{routine}`, `{lock}`, cleaner files, report slug.

## Scripts
- **routine.py** (hourly.py runs it; by hand only as `{routine} --no-ship` — after fixing a STOP rerun hourly.py instead, see shared_rules.md): closes 不好-dialogs / pig panels, goes to 豬豬小屋, ships sick pigs (auto, 2026-12-09) and every 【可出貨】 pig (except state-file pigs with `parent_for`), feeds every 【可餵】 pig by the Feeding rules (verified from memory), prints a status line per pig plus `需要AI:` lines. Trust its output: don't re-check with screenshots, info panels or `{mem}`. Handle by hand ONLY its `需要AI:` lines. Exit code 2 = wrong screen or memory failure → look at the screenshot it names, fix, delete your lock, run hourly.py again once.
- hourly.py already runs these by itself (auto steps) — run them by hand only to redo a step that printed 需要AI:
  - `buy.py [money] --grade C|B|A --n N`: 進貨, verifies each purchase in memory, then runs `{routine} --no-ship` to feed new piglets. Pigs from a 狩獵 or born from 配種 get their first meal the same way at the end of hourly.py's 進貨 step (since 2026-12-29).
  - `equip.py [money] --item 木屑地板|擴張 [--dry]`: checks the dialog's item name and the 「購買並…」 button by template before buying (never presses 「取消設置」), checks pt dropped by the price, updates equipment (木屑地板到期 +7 days / 小屋上限 +1). Other equipment (放牧場, 廣場擴張, 生產藥, vaccines) stays manual.
  - 空調機 (2026-12-11, automatic): every run hourly.py calls `equip.py [money] --item 空調機`, which checks the pen picture and memory node 10025; only if one is missing does it open the shop, and it rebuys (2000pt, keeping reserve + picky food cost) when the button is 「購買並…」. 「需要AI:空調機…」 = the pen looks wrong but the shop says 已設置 (or the dialog didn't match): look at the screenshot, never press 取消設置, and record what a broken aircon looks like.
  - `weekly_missions.py [money]` (2026-12-14, replaces missions.py; NOT run by hourly.py, only by Task Scheduler): opens 任務, OCRs every mission (name / progress / reward icon / deadline) with ocr_boxes.ps1, claims lit 獲得, saves weekly_blue.json / weekly_money.json, logs a (週任務) line. `--dry` = read only, `--close` = close the window, `--learn-reward 名稱 [n]` = save the n-th weekly reward icon as templates\mission_reward\名稱.png (unknown icons are saved as unknown_*.png: rename them). What the patrol does for each open mission is decided by weekly_goal.py (2026-12-29).
  - `pt_ocr.py <image>`: reads pt from a 900x1600 screenshot (templates\pt; the first unknown glyph is saved as 7, the only digit not seen yet).
- Shipping: after a shipment the truck drives off; routine.py waits for it (templates\truck.png, up to 4 min) before the next pig. A failed shipment is retried by the next auto run; only 3 failures in a row for the same pig become 需要AI (counter in ship_retry_*.json).
- 自動巡場 lines (from the hours the AI didn't run) may list 需要AI items: they are old — trust the fresh routine output of this run; only handle them if still true.
- **Screenshots** from `{adb} shot` are 450x800: ×2 = tap coordinates (all coordinates in these files are 900x1600). Read `*_shot_full.png` only when small text can't be read. Screenshot only when you must decide something from the screen — not after every step of a known button sequence.
- Coordinates / how-tos: the account's ui file (`farm_ui.json` / `money_ui.json`) — look up one key (e.g. Select-String), add new ones. Observations go to the end of the history file (append only).

## Pop-ups
Close with X/OK/不好, never back. clean.py / routine.py close single-OK notices (升級到等級N…) on the pen tab by themselves (templates\btn_ok.png). 拍賣「競拍成功」 (the user bids with this account; the window shows up when auction_weight.py opens the auction, hourly :45; X and the tabs don't react) → OK, closed by itself since 2026-12-26; the pig enters the pen on its own. An 「要看影片獲得養成提示嗎?」 you didn't open → 不好. Any pig info panel left open → close it.

## Reading the pen from memory
`{mem}` (read-only) prints per pig: screen position, 圖檔, 「已長成 pNoNNN」/「小豬(圖7xx)」, farm no, sex, arrival, nType, bType (the species it will become), last fed / minutes since, times eaten, and a 「→」 line from `pig_about.json`: name, ★, liked foods, 最少餵食次數 with counted meals, 餵食間距 【可餵】/【還不能餵,再N分】, 成豬時間 + expected grown time, codex slot, 【可出貨】/【未長成】, 疫苗✓/✗, 【病豬】 (901). 疫苗? = same sprite, can't tell → panel. 「status=N 沒見過」 → open that pig's panel once, append what it shows to the history file. This is THE source for species, hunger, feed count, growth, vaccine and sickness.
- Floor: 木屑地板 = 餵食間距 58 分的豬 47 分、其他 ×0.75(遊戲程式的算法,mumu_pig_state.hunger_min), 成豬時間 ×0.81. The script reads `equipment.木屑地板到期` from the state file — set it right away when you buy/renew (`"YYYY-MM-DD HH:MM"`, +7 days), null once expired.
- 需要AI「新活動豬 #N」 (event_new.py, 2026-12-23): look it up as the wake prompt says (browser only, `event_new.py js` → `add`); not listed → leave it, the pig is raised with default values and the daily report looks again every day.
- pNo not in pig_about.json: look it up on pigfarmmix.net/#/list (built-in browser, JS `angular.element(document.querySelector('table')).scope().pigListOriginal`; eatable ids 1 雜糧 2 素食MIX 3 紅薯 4 玉米 5 草本飼料 6 橡子 7 高級MIX 8 松露; eat_times = 最少餵食次數), add the row to pig_about.json in the same column order.
- Script fails / fewer pigs than the pen: warn line, fall back to info panels. New picky piglet with 喜歡食物 「?」: 看影片就可以獲得養成提示 → 好, wait ~35 s (ads OFF), match on the site; need = LARGEST eat_times among candidates.

## Feeding (only for 需要AI feeding lines)
Re-run `{mem}` right before. Feed only 【可餵】 pigs (sleeping too). 1) 不挑食: 雜糧 only. 2) Picky, one liked food: that food until counted ≥ 最少餵食次數. 3) Picky, two+: each once (state `fed_by_food`), then the cheapest, until counted ≥ need. Never feed after that; never 雜糧 to a picky pig.
How: tap the food (y 1380) → check price → 好 (318,1000) → swipe from (450,800) to just in front of the pig; confirm it ate. After a failed feed don't buy more food: drag the food already on the ground, re-reading `{mem}` for the pig's position. routine.py feeds non-picky pigs first and retries a drop 5 times.

## Shipping
Only 【可出貨】; 【未長成】 never. Check the truck is back first (top right of the pen). Swipe onto the truck (720,440) 1500 ms → confirm the 「要去哪裡呢?」 dialog is showing (a pig info panel or 「小豬不能出貨」 means the wrong pig/no drag: close it and redo) → 出貨 (390,990) → 關閉 (450,890) → OK (630,1140). 「按完出貨鈕,豬還在記憶體裡」: re-run `{mem}`; if the pig is gone it was shipped — fix the state (shipped_total, pigs) yourself and delete its key in ship_retry_*.json.

## Sick pigs
放牧場 (BLUE, 2026-12-11): routine.py calls pasture.py by itself (sends piglets that need grazing, feeds ranch pigs, brings back 已放牧 / grown ones; ranch pigs count toward the pen cap). The ranch tab still looks like 豬豬小屋; the bottom-left sign goes back. `python pasture.py` lists both sides; `--send NO` / `--back NO` move one pig.

routine.py ships them automatically. Only if it prints 病豬 自動出貨失敗: swipe the sick pig (position printed) onto the truck as above, then run `hourly.py [money] --unlock` and rerun hourly.py (note the hand shipment with `--done --log`). No vaccinations (user, 2026-12-09).

## Poop cleaner
hourly.py's 清便便 line covers alive/stuck/log, restarts a stale cleaner and clears a stuck flag once routine.py has a clean pen screen. If it still shows 卡住 (as 需要AI): read the stuck file's screenshot, close whatever is open, delete the stuck file, warn line. Look after ONLY your own emulator's cleaner.

## 活動看板(兩個帳號;平常報名、領獎都由 event_board.py 自己做)
需要AI「活動報名連續 N 次沒成功」「領活動獎勵連續 N 次沒成功」「骰子 / 寶箱活動:…」「活動看板跳出要填資料…」「集章活動指定的 9 種豬讀不到」時(最後一種只做第 5 條):
1. 看 `captures\event_<blue 或 money>_step*.png`(程式那時看到的每個畫面)和 `python event_dates.py --show`(這場哪天開始、結束、領獎到哪天)。
2. 在豬豬小屋點上方看板 (545,410)。只按:參加 (450,856)、領取獎品(小視窗 (450,987);賓果卡、集章卡 y 約 1100)、關閉、OK、公告頁右上角 X (844,75)。報名和領獎都免費。
   一律不按:購買、儲值、特別骰子、特別鑰匙、影片 / 廣告、賓果卡和集章卡最下面 y 約 1190~1250 的分享圖示。獎品要填寄送地址或選課程 → 只有使用者能填:不填,通知裡寫清楚是什麼獎、到哪天。
3. 做好了 → `python event_board.py [money] --done`(這一場不再試),把遊戲留在豬豬小屋。看板上沒有這場、或寫已經領過 → 一樣 `--done`,照實寫。
4. 骰子活動 = 出貨 1 頭得 1 顆普通骰子;寶箱活動 = 出貨 1 頭得 1 把鑰匙。把手上免費的用完(擲 / 開,得到東西就按領取或 OK),剩 0 就關掉,不用 `event_board.py --done`。5 種道具都湊滿 20 個了 → `python event_plan.py [money] --done`(巡場就不再為這場多買 C 級)。這兩種畫面程式還沒看過 → 每一步截圖存成 `captures\event_hand_<帳號>_1.png`、`_2.png`…,通知裡寫存了幾張,之後才寫得成程式。
5. 集章活動指定的 9 種豬讀不到 → 在豬豬小屋點看板 (545,410) 打開集章卡,截圖看卡片上 9 種豬的圖和名字(只看,右邊的 關閉 關掉),查 `pig_about.json` 的 pNo → `python event_stamps.py --set 1,3,4,5,16,26,37,46,900`(兩個帳號共用,填一次就好;雜種豬 肉灰米粉白 = 1~5,老豬 = 900)。有幾種認不出來 → 先填認得的,通知裡寫少了哪幾格。把遊戲留在豬豬小屋。

## 期間限定狩獵場(兩個帳號;一年一次、只開兩天)
需要AI「期間限定狩獵場進不去或中途出錯」時(地圖上的位置程式沒看過;巡場每輪會自己再試,你只要告訴它在哪):
1. 看 `logs\hunt_auto.log`(賺錢號 `logs\hunt_auto_money.log`)最後幾行,和 `captures\hunt\` 檔名有自己帳號(blue / money)、最新的 `*_limited_map.png`(小豬狩獵地圖)、`*_limited.png`(點了之後)、`*_error.png`。
2. 在地圖上找到「期間限定狩獵」那個圖的中心(900x1600 座標),用 python 改 `hunt_state_blue.json`(賺錢號 `hunt_state_money.json`):加 `"limited_xy": [x, y]`、`"limited_fail": 0`(其他欄位不動)。下一輪巡場就會點那裡;兩個帳號的地圖一樣,填一邊另一邊也會用。
3. 圖上根本沒有這個場地(程式已經重開過遊戲再找一次)= 活動還沒開或提早結束 → 不改,照實寫。紀錄寫過「地圖上有期間限定狩獵場,看板沒預告」但其實沒開 → `python event_board.py --hunt off`(不拿掉的話,兩天內配種會停著)。不要自己開狩獵、不要用券、不要改程式。
