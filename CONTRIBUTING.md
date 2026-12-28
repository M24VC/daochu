# 參與開發

[English](CONTRIBUTING.en.md)

## 回報問題

開 issue，附上座標、截圖與瀏覽器版本。地圖資料本身有錯（路名、外框）請直接到 OpenStreetMap 修正，下次更新資料時會帶進來。

## 送 PR

1. 較大的改動先開 issue 討論。
2. 從 `main` 開分支，一個 PR 只做一件事。
3. 執行檢查：

   ```
   python tools/check.py
   cd landscape/web && npm ci && npm run build
   python ../../tools/smoke.py   # 需要 Chrome 與 pip install playwright
   ```

4. 改到畫面時，附同一位置的前後對照圖。

不要手修單一地點的產出，請改產生規則。不要提交原始資料、街景截圖或個人資訊。模型與貼圖只能放在 `landscape/sample/shared/`，並在 PR 寫明來源與授權。

使用 AI agent 協助開發時，另外遵守 [AGENTS.md](AGENTS.md)。

## 發版

`main` 必須隨時能執行。維護者在有完整成果時發版，並更新 [CHANGELOG.md](CHANGELOG.md)。
