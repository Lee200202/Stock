# 中文分頁標題（2026/12/07）

管理者指定首頁分頁名稱為「盤勢有據｜為家人投資」。原組裝程式只檢查整份HTML有沒有<title>字串；JavaScript的SVG加碼／賣出提示包含該字串，因而誤判。修改前實際解析head找不到title。

Index直接使用appTitle輸出標題；Config統一名稱，分享metadata同名；組裝的後備判斷只查head。組裝後及正式瀏覽器皆讀到唯一head title「盤勢有據｜為家人投資」，分享標題相同。

程式53ea58936已推main，[Pages 47738593175](https://github.com/Lee200202/Stock/actions/runs/47738593175)成功，正式網站以右側瀏覽器實際進入並核對tab標題與document.title。版本manifest、API橋接、公開催稿／Emoji檢查通過。

Apps Script固定版本646的Index、Config、Setup三檔拉回比對一致，原/exec保留由擁有者切換至646；尚未將建立版本當作原部署已更新。Worker無修改。
