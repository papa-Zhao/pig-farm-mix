# 養豬場MIX 自動巡場

用 Windows 工作排程器 + Python + ADB,自動照顧兩個「養豬場MIX」遊戲帳號(MuMu 模擬器)。

| 帳號 | 模擬器 | 目標 |
|---|---|---|
| BLUE | 127.0.0.1:16384 | 收集圖鑑 1–6 卷 186 種 |
| 賺錢號(money) | 127.0.0.1:16416 | 賺點數 |

## 使用注意

- **這個資料夾就是正在執行的程式。** 工作排程器直接從這裡跑,改檔、切換分支、還原舊版都會立刻影響下一輪巡場。
- 不要搬動或改名根目錄的程式:排程和程式之間都用這裡的檔名互相呼叫。
- `strategy.json`、`breed_keep.json`、`game_guard.json` 是設定,程式也會自己更新。還原舊版前先看差異。

## 暫停和恢復

想自己用模擬器、關掉模擬器時,先暫停全部排程(正在跑的那輪會自己跑完)。**只關模擬器不算暫停**:下一輪巡場會把它開回來(`game_guard.py`)。

```powershell
powershell -ExecutionPolicy Bypass -File windows_tasks.ps1 -Pause
```

```powershell
powershell -ExecutionPolicy Bypass -File windows_tasks.ps1 -Resume
```

電腦重開後會自己恢復(自動登入 → MuMu 和兩台模擬器自己開 → 排程照時間跑);停電後要有人按電源鍵,除非 BIOS 設定來電自動開機。

## 改程式的流程

巡場途中只換其中一個檔會新舊混用而出錯,所以在副本改,再一次換上線:

```powershell
python deploy.py new C:\Temp\pig      # 做一份副本,在那裡改和測
python deploy.py go C:\Temp\pig       # 副本跑 selftest.py → 等兩台都沒在巡場 → 一次換完
```

- `selftest.py`:不碰遊戲的自我檢查,幾秒鐘(語法、設定檔、圖鑑網站兩頁一致、lock、巡場收尾、餵食、使用者在用時收手、通知、拍賣頁)。
- 換上線後看下一輪巡場的 `logs/hourly_auto*.log`,再 commit + push。

## 排程(Windows 工作排程器)

| 工作 | 時間 | 指令 |
|---|---|---|
| 養豬場 BLUE 自動巡場 | 每 48 分鐘(00:38 起) | `pythonw hourly.py --auto` |
| 養豬場 賺錢號 自動巡場 | 每 48 分鐘(00:46 起) | `pythonw hourly.py money --auto` |
| 養豬場 BLUE 週任務 | 每天 21:00、週一 08:00 | `pythonw weekly_missions.py` |
| 養豬場 賺錢號 週任務 | 每天 21:10、週一 08:10 | `pythonw weekly_missions.py money` |
| pig-sweeper-blue / money | 每 5 分鐘 | `pythonw sweeper.py [money]` |
| 養豬場 拍賣體重 | 每小時 :45 | `pythonw auction_weight.py --notify` |

以上的完整定義在 [windows_tasks.ps1](windows_tasks.ps1):直接跑只比對,加 `-Apply` 會建立或改正(換電腦、排程不見時用)。

```powershell
powershell -ExecutionPolicy Bypass -File windows_tasks.ps1
```

為什麼是 48 分鐘:最多的豬在木屑地板上 47 分鐘才餓(從遊戲程式讀出來的,`mumu_pig_state.hunger_min`),上一輪餵過的下一輪剛好都餓了。時刻寫在 `patrol_times.py`,要和 `windows_tasks.ps1` 一起改。

自動巡場餵完後會留在小屋等快餓的豬,等到這輪開始後第 10 分鐘(`hourly.py` 的 `STAY_MIN`),所以一輪常要 5~12 分鐘(第 16 分鐘後不再開始餵新的豬,`routine.py` 的 `FEED_TAIL`);等待時你切到別頁操作,這輪就收手(進貨、配種留到下一輪),不會把畫面拉回小屋。07:45~08:30 開始的不多等,把遊戲留給週任務和日報。

`python health.py` 檢查整套流程(登入期限、有沒有少巡、餵食準時率、排程的狀態和定義、通知、圖鑑網站兩頁一不一致、使用者的圖鑑進度有沒有備份到 `logs/my_codex/`、沒存的程式、日報說明的副本);日報每天會跑。手機通知走 Telegram 機器人,不用 AI(`notify.py`;token 放在 `%USERPROFILE%\.pigfarm`,不進 repo)。叫醒 AI 靠 Claude CLI 的登入,**登入有期限**(看 `claude auth status`),到期前一週日報會提醒,只有本人能用 `claude auth login` 重新登入。CLI 建議的 `claude setup-token`(一年期)以前不能用,是因為那種登入抓不到 Google 日曆連接器;改用 Telegram 後不再需要連接器,但還沒試過。

另外,Claude 桌面版的排程任務 `pig-farm-ai-checkin` 每天約 08:15 出一份日報。說明檔的副本在 [scheduled-tasks/pig-farm-ai-checkin/SKILL.md](scheduled-tasks/pig-farm-ai-checkin/SKILL.md);實際執行的是 `~/.claude/scheduled-tasks/pig-farm-ai-checkin/SKILL.md`,改那份之後要複製過來再提交:

```powershell
Copy-Item "$env:USERPROFILE\.claude\scheduled-tasks\pig-farm-ai-checkin\SKILL.md" scheduled-tasks\pig-farm-ai-checkin\
```

## 文件

| 檔案 | 內容 |
|---|---|
| [shared_rules.md](shared_rules.md) | 兩帳號共用的巡場規則(快速版,先讀這份) |
| [rules_full.md](rules_full.md) | 詳細規則 |
| [blue_full.md](blue_full.md)、[money_full.md](money_full.md) | 各帳號的處理步驟 |
| [wake_blue.md](wake_blue.md)、[wake_money.md](wake_money.md) | 用 CLI 叫醒 AI 時給它的指示 |
| [docs/pig-farm-mix-guide.md](docs/pig-farm-mix-guide.md) | 遊戲攻略整理 |
| [docs/pig-farm-mix-pig-list.md](docs/pig-farm-mix-pig-list.md) | 全品種資料與配種配方(程式會讀) |
| [docs/pig-farm-mix-hunting-list.md](docs/pig-farm-mix-hunting-list.md)、[docs/pig-farm-mix-hunt-only-odds.md](docs/pig-farm-mix-hunt-only-odds.md) | 狩獵品種與機率 |
| [docs/hunt-auto.md](docs/hunt-auto.md) | 自動狩獵的做法 |
| [docs/weekly-missions.md](docs/weekly-missions.md) | 每週任務:全部 9 種、各等級的數量和獎勵、怎麼自動解 |
| [docs/auction-species-tools.md](docs/auction-species-tools.md) | 拍賣品種讀取工具 |
| [hunt_test_report.md](hunt_test_report.md) | 全球狩獵 5 區實測結果 |
| [賺錢號方案.html](賺錢號方案.html) | 賺錢號最初的方案(2026-12-09) |

## 程式

**巡場主流程**
- `hourly.py`:每輪巡場的開頭和收尾,呼叫其他程式
- `routine.py`:出貨、餵食、留種
- `buy.py`:進貨;`equip.py`:買設備;`pasture.py`:放牧場;`plaza.py`:豬豬廣場
- `feed10.py`:餵滿 10 次的判斷;`grow_weight.py`:長成時的體重條件;`old_pig.py`:養老豬;`ship_price.py`:出貨售價預估
- `sweeper.py`:便便掃除機檢查;`game_guard.py`:遊戲重開、模擬器沒開就打開、遊戲強制更新時安靜等使用者更新;`event_dates.py`:活動哪天開始和結束;`event_board.py`:活動看板(報名、領獎,見 `docs/events.md`);`event_plan.py`:活動期間先把活動做完(空位買長得最快的,拿滿最高獎再改回平常的養法);`event_stamps.py`:集章活動指定的 9 種豬(讀名單、去哪抓、哪幾頭不餵);`event_tell.py`:活動開始前一天用 Telegram 通知使用者(`sweeper.py` 叫它);`weekly_missions.py`:讀週任務、領獎
- `gamelock.py`:遊戲 lock 的共用寫法(誰在用、等待、只刪自己的)
- `soft_retry.py`:小失敗先重試;`wake_ai.py`:叫醒 AI;`notify.py`:傳通知到手機(Telegram);`logfmt.py`:紀錄排版

**維護**
- `deploy.py`:副本換上線;`selftest.py`:自我檢查;`health.py`:系統健康;`repo_sync.py`:程式自己改的資料檔存上 GitHub(日報最後一步);`windows_tasks.ps1`:Windows 排程定義

**決策**
- `strategy.py`:策略設定與進出貨紀錄;`stock_plan.py`:BLUE 每一格要進貨還是狩獵
- `weekly_goal.py`:每週任務能自動解的都解(2026-12-29):還差幾頭,巡場要多餵哪頭、多配幾次、先進貨還是先狩獵;`python weekly_goal.py` 印現況
- `breed.py`、`breed_routes.py`、`codex_breed.py`:自動配種與留種路線
- `event_pigs.py`:活動豬資料;`event_new.py`:攻略還沒收錄的新活動豬(先讀遊戲自己的資料表 `pig_table.py`、再查攻略),和圖鑑網站的更新(新豬、換成遊戲裁圖;兩頁改好、一次傳完)

**狩獵**
- `hunt_auto.py`、`hunt_plan.py`、`hunt_daily.py`、`hunt_test_report.py`
- `mumu_hunt.py`、`hunt.py`:狩獵練習場(`hunt.py` 是 BlueStacks 舊版,仍被其他程式引用)

**圖鑑、日報、帳號狀態**
- `codex_scan.py`、`codex_sync.py`、`codex_web_sync.py`、`codex_missing.py`(已收錄但缺圖的,自動補裁)、`codex_medal.py`(重量小章/大章;活動豬順便裁圖)、`codex_crop.ps1`
- `daily_prep.py`(`site` = 圖鑑網站每天要更新的都在這一支)、`daily_report.py`、`account_state.py`、`rank_info.py`

**讀遊戲畫面和記憶體(只讀)**
- `game_layout.py`:遊戲物件在記憶體裡的類別位址(豬、固定物件、飼料)。遊戲每次更新位址都會變,巡場開頭看到安裝路徑換了就自動重找(約 1 秒,不靠舊位址),結果存 `game_layout.json`;找不到 → 需要AI、那輪不動豬。手動檢查:`python game_layout.py [money]`
- `mumu_mem.py`(`read_many`:掃整個遊戲記憶體的壓縮讀法,4 秒 → 1 秒;`FAST` 目前只有 `routine.py`、`sweeper.py` 打開,別支要先把靠掃描慢撐出來的等待改成看時間)、`mumu_dev.py`、`mumu_pig_state.py`、`mumu_poop.py`;`adb_path.py`:adb 的位置
- `pen_count.py`、`pen_label.py`、`pen_list.py`、`pt_ocr.py`、`ocr_boxes.ps1`、`ocr_win.ps1`、`bubble_log.py`
- `auction_list.py`、`auction_species.py`、`mumu_auction_scan.py`
- `auction_weight.py`:每小時找拍賣場剩 1 小時內(排程多看 35 分鐘,免得兩台都在巡場時太晚報)、拿得到小章(只餵最低次數,機率 98% 以上;每種豬上限不同,`medal_odds.py` 算)或大於 41kg 的小豬(使用者拚大小獎章用),只看不出價;使用者已經有那種章的品種不提醒。改巡場時間要一起改裡面的 `patrol`
- `auction_mine.py`:使用者自己的帳號「出品中」的小豬是什麼品種(用兩個 AI 帳號的拍賣列表查,查不到就寫查不到),只看不出價
- `ai_adb.ps1`、`money_adb.ps1`:手動截圖和點擊;`ad_dns.ps1`:廣告 DNS

**已停用但仍被引用**
- `clean.py`:清便便已由掃除機取代,裡面的共用函式還有很多程式在用,不能刪
- `cleaner_status.py`

**一次性的分析和校正工具(巡場用不到)**
- 分析用的 12-07~12-09 狩獵紀錄(`debug/throws.jsonl`、`logs/watch*.pkl`、`logs/run*`)2026-12-23 已清掉,要用得先重新錄
- `analyze_throws.py`、`breakdown.py`、`err_zone.py`、`level_stats.py`、`miss_grid.py`、`streak_stats.py`
- `sim_forced.py`、`sim_multi.py`、`sim_predict.py`
- `memscan.py`、`mumu_calib.py`、`mumu_calib2.py`、`mumu_diag.py`、`mumu_dump.py`、`mumu_fit.py`、`mumu_node.py`、`mumu_nodecheck.py`、`mumu_pigs.py`、`mumu_scan.py`、`mumu_test_touch.py`、`mumu_track.py`、`mumu_vptr.py`

`圖鑑網站/` 是圖鑑網頁的本機副本:首頁 `index.html`、V3 整合版 `v3.html`、`farm.svg`(豬的圖片只在線上)。線上版以 Claude artifact 為準:改網頁先把線上的抓下來,`python event_new.py sync index.html v3.html 版本` 蓋掉本機的,從那份改,傳上去之後再 sync 一次新版本(本機是哪一版記在 `site_pics.json`,日報靠它判斷線上有沒有被改過;豬名是收集紀錄的鍵,不要改)。兩頁各存一份豬的資料,新豬要兩頁都加(`event_new.py page` 會一起改)。豬圖也由它比對:`codex_img/` 的遊戲裁圖和網站上那張不同就上傳,不要用「網站已經有圖」判斷。改之前可以在 Claude 用 `.claude/launch.json` 的「圖鑑網站本機預覽」先看。

## 資料檔

| 檔案 | 內容 |
|---|---|
| `pig_about.json` | 圖鑑 1–6 卷的品種資料 |
| `breed_tree.json` | 配種路線原始資料 |
| `farm_ui.json`、`money_ui.json` | 畫面按鈕座標 |
| `clouds.json`、`hit_table.json` | 狩獵命中率模型 |
| `templates/` | 畫面辨識用的樣板圖 |

## 不在版控裡的東西

執行狀態(`farm_state.json`、`pending_*.json`、`codex_blue.json` 等)、巡場歷史、`logs/`、`captures/`、`debug/`、`codex_img/` 都只留在本機,清單見 [.gitignore](.gitignore)。根目錄新增的 `.json` 預設會被忽略,設定或資料類的要自己在 `.gitignore` 放行。

使用者在圖鑑網站勾選時,網頁會另外存一份到他自己的 Neon 資料庫,`codex_web_sync.py` 的 `pull()` 用唯讀帳號讀回來;連線字串只放 `%USERPROFILE%\.pigfarm\neon_reader.txt`。

`local_ids.json` 也只留在本機,格式是 `{"site_user": "圖鑑網站的使用者 ID"}`,`codex_web_sync.py` 會讀。這個 repo 是公開的,帳號 ID、內網 IP、密碼一類的東西都放在被忽略的檔案裡,不要寫進程式或文件。

## 環境

- Windows 11、Python 3.12(`pip install -r requirements.txt`)
- MuMu 模擬器(開 root)、ADB 用 `C:\Program Files\BlueStacks_polar\HD-Adb.exe`(BlueStacks 移除後會自動改用 MuMu 自己的,見 `adb_path.py`)

## 版本控管

改完程式或文件並測試後:

```powershell
git add -A
git commit -m "說明改了什麼、為什麼"
git push
```

看某個檔案改過什麼:`git log -p -- routine.py`。只還原一個檔案:`git restore --source=<版本> -- routine.py`。
