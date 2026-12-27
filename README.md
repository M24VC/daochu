# 島處走走 Daochu

用開放資料自動產生台灣 3D 地景，打開瀏覽器就能到處走走。

[English](README.en.md)

![苗栗鳥瞰](docs/images/overview.jpg)

| 街道 | 農田 |
|---|---|
| ![街道](docs/images/street.jpg) | ![農田](docs/images/fields.jpg) |

## 目前進度

早期開發版。庫內附苗栗市周邊 5 × 5 公里樣區，其他縣市尚未產生。

- 地形、道路、水域、鐵路與建物外框來自開放資料。
- 建物高度大多依類型推估，外牆、窗戶、屋頂與植被都是推估，不代表實際外觀。
- 不適合導航、測量或工程用途。

## 在本機執行

需要 Node.js 24。樣區已附在庫內，不必另外下載資料。

```
cd landscape/web
npm ci
npm run dev
```

開啟 http://127.0.0.1:8871/ 。拖曳轉向，WASD 移動，F 切換飛行，Shift 加速。

## 運作方式

1. `osm_extract/` 從 OpenStreetMap 切出各縣市的道路、建物、水域與鐵路。
2. `terrain/` 整理內政部 20 公尺地形。
3. `landscape/src/` 合併 Overture 建物與 ESA WorldCover 地表分類，輸出 500 公尺瓦片。
4. `landscape/web/` 讀取瓦片，在瀏覽器裡產生建物、道路與植被。

瓦片只存外框、類型與種子，不存整棟模型，所以 25 平方公里樣區不到 2 MB。

**已知缺口**：從零重建全部資料還沒有單一指令，縣市邊界的前置步驟尚未整理進來。只改網頁或樣區顯示不受影響。

## 參與

請看 [CONTRIBUTING.md](CONTRIBUTING.md)。回報問題時附上網址列的座標最有幫助。

## 授權

程式採 [MIT](LICENSE)。樣區與產生的資料另有來源授權，見 [DATA_LICENSES.md](DATA_LICENSES.md)。
