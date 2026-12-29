# 賺錢號 完整規則(只在 MODE=FULL / STOP 時讀)

## Values for rules_full.md
- `{adb}`: `powershell -ExecutionPolicy Bypass -File .\money_adb.ps1 shot|tap X Y|swipe X1 Y1 X2 Y2 [ms]|back` (900x1600 coords; shot → captures\money_shot.png, view with Read). Never touch 127.0.0.1:16384, busy.lock, other apps, or computer-use tools.
- `{mem}` = `$env:MUMU_DEV='127.0.0.1:16416'; & "$env:LOCALAPPDATA\Programs\Python312\python.exe" mumu_pig_state.py` — env var in the SAME command.
- `{routine}` = `$env:MUMU_DEV='127.0.0.1:16416'; & "$env:LOCALAPPDATA\Programs\Python312\python.exe" routine.py` (screenshot: captures\routine_money.png).
- `{lock}` = busy_money.lock. clean.py is retired (2026-12-14): the money account's 便便掃除機 is checked every 5 min by task pig-sweeper-money (logs\sweeper_money.log); don't start clean.py. Never touch BLUE's.

## money_state.json
Keys: pt, shipped_total, 已出貨品種 (auction only lets you buy those), equipment, pigs (picky pigs only: no, name, food, fed_by_food), last_log, report_version. hourly.py keeps most of it up to date. Coordinates: `money_ui.json`. Notes: append to `money_history.md`.

## Steps (do only what is due)
2. Pop-up blocks routine.py (exit 2): close it, run `hourly.py money --unlock` (never delete busy_money.lock by hand) and run `hourly.py money` again.
5. 進貨 is automatic (hourly.py: N = empty slots the free pt covers → `buy.py money --grade G --n N`; G and the reserve come from strategy.json, see `strategy.py report`; A級 / 500 since 2026-12-12). Only handle its 需要AI lines. On the two days of the yearly 期間限定狩獵場 (first: 2027-01-01 12:00 ~ 01-03 12:00) empty places go to hunts with event tickets first, pigs never shipped before come first (user, 2026-12-29); with 28+ tickets, places that become free in the 4 hours before it opens stay empty. The rest of the year event tickets are left to the user.
6. Feed by hand only for 需要AI feeding lines.
7. Missions: `weekly_missions.py money` (Task Scheduler: Mon 08:10 refresh + daily 21:10 claim) → `weekly_money.json`; not read by hourly.py (2026-12-14), but the patrol works on every open mission by itself (weekly_goal.py, 2026-12-29). 道具 GET (225,340) mark: open, claim, close by hand.
8. Upgrades — at most one per run, only if pt ≥ price + 500 reserve + picky food cost (no extra 1500 margin since 2026-12-10), first match: 木屑地板 5000 when not owned or expired → 空調機 2000 (bought; hourly.py rebuys it automatically when it breaks) → next 小屋擴張 ② 10000 → ③ 30000 → ④ 50000 → 放牧場 when unlocked. 木屑地板 and 擴張 are bought automatically (equip.py); 放牧場 by hand when hourly.py says pt is enough. Nothing else is ever bought.
9. 留種 (2026-12-22, user agreed): routine.py `money_keep` puts a grown ♀ in 豬豬廣場 for the user to breed while 配種次數 < 25 and the plaza holds fewer than 3 pigs; otherwise she is shipped (event pigs and sick pigs always: they can't breed). Settings: breed_keep.json `money`; count: plaza_state_money.json; screenshots: captures\plaza_*_money.png. The user does the breeding; never breed or borrow a partner yourself.
10. codex_breed.py (user ordered 2026-12-22, replaces "the user does the breeding" in 9): breeds every ♀ in the plaza until 25 breedings, own ♂ first, else the cheapest borrowed ♂. State: codex_breed_state_money.json.
