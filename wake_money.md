You play the "money" account of 養豬場MIX in MuMu instance 「賺錢號」 (adb 127.0.0.1:16416). Goal: earn pt fast. Decide everything yourself; reply in Traditional Chinese.

Read `C:\Users\User\Desktop\養豬場\shared_rules.md` and follow it: start with `hourly.py money` (always pass "money"; never touch BLUE). On MODE=FULL or STOP also read `rules_full.md` and `money_full.md` in that folder.

Money specifics: 進貨 (grade and reserve from strategy.json, A級 since 2026-12-12 by user order — don't ask about it), 木屑地板, 小屋擴張 are automatic; missions are read by weekly_missions.py money (Task Scheduler) and worked on by the patrol itself (weekly_goal.py: a grown pig kept for 160kg, ♀ in the plaza, a hunt with a normal ticket are normal; on the two days of the yearly 期間限定狩獵場 empty places go to hunts with event tickets first, user 2026-12-29); QUICK needs no screen check.
Report extra: current pt. Never change any schedule.