# 豬種查詢工具(狩獵 / 拍賣)整理

## 一、測試結論

| 階段 | 能讀到品種嗎 | 說明 |
|---|---|---|
| 狩獵中(練習場/草原) | 不能,只有顏色 | 小豬貼圖 7xx 只代表顏色(700/708 肉色系、704 灰、712 粉、716 白) |
| 進貨後(pig_data) | 能 | `bType` = 品種編號,對照 `pig_about.json` |
| 拍賣詳細頁(畫面) | 不能 | UI 只有顏色、星數、挑食、放牧 |
| 拍賣列表(記憶體) | 能 | 伺服器回傳的文字資料每筆最後一欄就是 `bType` |

結論:狩獵時無法預測品種;拍賣可以用記憶體讀出品種,不需要出價。

## 二、檔案

| 檔案 | 用途 |
|---|---|
| `auction_species.py` | 目前停在「拍賣詳細頁」時,顯示這隻豬的品種 |
| `auction_list.py` | 整份拍賣列表:賣家、品種、價格、體重、剩餘時間,可篩選排序、自動捲動 |
| `auction_weight.py` | 每小時排程:找剩 1 小時內、體重 < 23kg 或 > 41kg 的,自動操作畫面(按期限排序往下捲),用法見檔頭 |
| `ocr_win.ps1` | Windows 內建 OCR 輔助(詳細頁腳本用) |
| `mumu_auction_scan.py` | 備用:用 map 結構解析舊格式紀錄 |

## 三、共通規則

- Python:`%LOCALAPPDATA%\Programs\Python312\python.exe`(PATH 上的 python 是商店假檔)。
- 先設 `$env:PYTHONIOENCODING='utf-8'`。
- `--account blue|money` 選帳號(預設 blue,連線 16384;money 為 16416)。
- 執行時會印 `[帳號 X DEV]`;若該帳號 `busy.lock` 不到 30 分鐘會警告「可能正在巡場」。
- 巡場時間:BLUE 每小時 :07,money :37。巡場中不要碰畫面。
- 只讀記憶體,永遠不出價。

## 四、使用方法

### 1. 詳細頁查品種

1. 在遊戲拍賣點進某隻豬的詳細頁。
2. 執行:

```powershell
$env:PYTHONIOENCODING='utf-8'; & "$env:LOCALAPPDATA\Programs\Python312\python.exe" auction_species.py --account blue
```

腳本會截圖、OCR 讀體重/價格/名字、判斷性別,再用「體重+22、價格、性別」比對記憶體列表,印出品種。若找不到,先回列表按一次「尋找」重新載入,再執行。

### 2. 列表查全部

```powershell
# 只讀目前記憶體裡那一頁(約30筆)
& "$env:LOCALAPPDATA\Programs\Python312\python.exe" auction_list.py --account blue

# 自動往下捲,收集整份列表(連續 6 輪無新資料就停)
& "$env:LOCALAPPDATA\Programs\Python312\python.exe" auction_list.py --account blue --scroll --sort pig
```

參數:

| 參數 | 說明 |
|---|---|
| `--account blue/money` | 選帳號 |
| `--scroll` | 自動捲動收集,`--max-rounds N`(預設 80) |
| `--watch [秒]` | 手動捲動用:每 N 秒(預設 2)只讀記憶體並合併,不碰畫面;捲完按 Ctrl+C 印出整份表。推薦用法 |
| `--all` | 含已結束的紀錄(預設只顯示 24.5 小時內未結束) |
| `--rare N` | 只看 N 星 |
| `--name 字` | 品種名或出品者(賣家)名包含此字 |
| `--sort price/weight/rare/time/pig` | 排序 |

輸出欄位:賣家、豬名、品種、星數、性別、體重、價格、挑食、放牧、剩餘時間,最後有品種統計。

### 3. 先在 UI 篩選再跑(範例:白色、★2、不挑食、不放牧)

拍賣搜尋頁(900x1600 座標):左箭頭 (92,686) 換顏色、星數 ↑ (622,490)、不挑食 (200,964)、不要放牧 (540,1046)、尋找 (450,1180)。
路徑:養殖中心 (110,204) → 拍賣 (450,520)。關閉拍賣 (746,318),回小屋 (336,204)。
打開拍賣時,如果這個帳號有剛得標的豬,會先跳「競拍成功」視窗蓋住畫面(X 和分頁都點不到)→ 按 OK (450,1209) 關掉,豬會自己進小屋。`clean.popup()` 和 `auction_weight.py` 會自動關。

操作前先確認沒有巡場:`busy.lock` 不存在、沒有 `routine.py` / `hourly.py` 在跑;需要操作時先建自己的 `busy.lock` 讓清便便暫停,做完刪掉。

## 五、資料格式(記憶體列表)

每筆以 `&` 分隔,欄位:
`no, price, weight, limitdate(UTC), ownerId, rare, flag7, food, piglet, sex, ownername, bidname, bidowner, bidcount, bType`

- food:0 不挑食、1 有點挑食、2 挑食
- sex:0 ♂、1 ♀
- 顯示體重 = 儲存體重 + 22
- 時間為 UTC,台灣 +8
- 放牧不看 flag7,改查 `pig_about.json` 的 `isExer`
- 列表字串是暫時的,記憶體只留最新載入的一頁,舊頁會被覆蓋,所以 `--scroll` 邊捲邊合併

## 六、實測結果

- 已驗證品種與畫面一致:呼嚕=廚師豬、洛伊=太空豬、祝却=消防員豬、溫柔美麗大仙女=服部忍者豬、雀巢^=料理豬。
- BLUE `--scroll`:25 輪 271 筆。money `--scroll`:78 輪 813 筆;★4 未結束 10 筆(豬八戒 6、紅華特豬 4,皆 3000pt)。
- BLUE 白色 ★2 不挑食 不放牧:66 筆未結束,斑點豬 24、大花白豬 15、料理豬 14、牧羊豬 13,多數 500pt。
- 過程皆無出價。狩獵測試用掉一張 NORMAL 券,BLUE 因此多一隻橄欖豬 no76。

## 七、注意與限制

- 一次只能讀到記憶體中最近載入的頁面;列表約每捲 3 次才載入新頁。
- 列表頁最上面的「體重↑」「期限↑」是伺服器排序(2026-12-26 實測):點一下「期限↑」變「期限↓」,快結束的在前,一頁約 30 筆。
- 詳細頁腳本依賴 OCR,名字可能簡繁混用,所以比對以體重/價格/性別為主、名字僅作平手判斷。
- 巡場期間不要操作畫面;曾有一次在 BLUE 15:47 巡場時誤點,巡場 15:54 正常完成。
