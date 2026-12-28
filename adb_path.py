r"""adb 的位置,所有程式都從這裡拿(2026-12-28)。

一直用 BlueStacks 附的,但 BlueStacks 12-08 起就沒在用了:哪天被移除,改用 MuMu 自己的(12-28 兩台實測都能用)。
BlueStacks 的還在就不要換:兩個版本同時用會互相關掉對方的 adb 服務。
"""
import os

PATHS = (r"C:\Program Files\BlueStacks_polar\HD-Adb.exe", r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe")
ADB = next((p for p in PATHS if os.path.exists(p)), PATHS[0])
