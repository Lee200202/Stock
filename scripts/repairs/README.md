# 單日修正計畫（scripts/repairs/）

雲端複核、LINE 裁示與每週檢討，會把某一天的修正寫成 `<日期>-<種類>.json` 放在這裡，再由套用工作流程（daily-review-apply、line-ruling-apply、regenerate-verified）套到正式資料。

- 計畫只在套用「那一天」時讀取。套用後，試算表裡有收據，計畫就用完了。
- 每日清理（`cloud-cleanup.yml` → `scripts/cloud_cleanup.py`）會刪掉日期超過 7 天、而且進 main 也超過 7 天的計畫。這是 2026/12/08 管理者的決定：「只跑一次的東西，跑完、測試完成就刪除」。
- 要找舊計畫，看 git 歷史；沒合併的每日分支，差異封存在 `docs/雲端排程/封存/`。
- 回歸測試要用的範例計畫，放在 `scripts/fixtures/repairs/`，不放這裡。
