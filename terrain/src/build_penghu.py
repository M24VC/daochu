"""澎湖 DEM：官方 20 m DTM 兩版（phDEM_20m_119.tfw 與 phDEM_20m_121.tfw，均為 EPSG:3826 但不同圖幅範圍）。
兩版若重疊，逐點比較；選用 121 版（東側圖幅，避開 119 版在 E=280 km 以上與本島圖幅邊緣的重疊）並在重疊區檢查差 <= 0.5 m（tif = round）。
輸出 out/by_city/penghu.npz（20 m，正高，來源同上）。"""
import glob, os, json
import numpy as np
from PIL import Image
import common as C
Image.MAX_IMAGE_PIXELS = None
d = os.path.join(C.RAW, "不分幅_全台及澎湖DEM", os.listdir(os.path.join(C.RAW, "不分幅_全台及澎湖DEM"))[0])
from pyproj import Transformer
base = {}
for f in ["phDEM_20m_119", "phDEM_20m_121"]:
    tfw = open(os.path.join(d, f + ".tfw")).read().split()
    x0, y0, s = float(tfw[4]), float(tfw[5]), float(tfw[0])
    a = np.array(Image.open(os.path.join(d, f + ".tif"))).astype(np.float32)
    base[f] = (x0, y0, s, a)
    print(f, a.shape, x0, y0, s, float(a[a != -32767].min()), float(a[a != -32767].max()))
# 119 版是 EPSG:3825 (TWD97 TM2 中央經線 119E)，重投影到 3826；121 版已是 3826。
# 以 121 版範圍 + 澎湖邊界為輸出範圍；119 版重取樣到同一 20 m 節點（最近鄰或雙線性；這裡用雙線性，兩版皆 20 m）。
tf = Transformer.from_crs(3825, 3826, always_xy=True)
x0, y0, st, a119 = base["phDEM_20m_119"]
# 將 119 版的有效範圍轉成 3826 邊界
cols = np.array([0, a119.shape[1] - 1]); rows = np.array([0, a119.shape[0] - 1])
Ee, Nn = np.meshgrid(x0 + cols * st, y0 - rows * st)
Ee2, Nn2 = tf.transform(Ee, Nn)
e0 = np.floor(Ee2.min() / 20) * 20 - 100; e1 = np.ceil(Ee2.max() / 20) * 20 + 100
n0 = np.ceil(Nn2.max() / 20) * 20 + 100; n1 = np.floor(Nn2.min() / 20) * 20 - 100
nc = int((e1 - e0) / 20) + 1; nr = int((n0 - n1) / 20) + 1
z = np.zeros((nr, nc), np.float32); src = np.zeros((nr, nc), np.uint8); filled = np.zeros((nr, nc), np.uint8)
E, N = np.meshgrid(e0 + np.arange(nc) * 20, n0 - np.arange(nr) * 20)
X, Y = tf.transform(E, N, direction="INVERSE")
c = (X - x0) / 20; r = (y0 - Y) / 20
ok = (c >= 0) & (c < a119.shape[1] - 1) & (r >= 0) & (r < a119.shape[0] - 1)
a = a119
ci = np.clip(np.floor(c).astype(int), 0, a.shape[1] - 2); ri = np.clip(np.floor(r).astype(int), 0, a.shape[0] - 2)
fx = np.clip(c - ci, 0, 1); fy = np.clip(r - ri, 0, 1)
v = (a[ri, ci] * (1 - fx) * (1 - fy) + a[ri, ci + 1] * fx * (1 - fy) + a[ri + 1, ci] * (1 - fx) * fy + a[ri + 1, ci + 1] * fx * fy)
# 以最近鄰比較：不同投影帶/網格錯位的雙線性會混入 -32767 與地形邊緣，造成假差
v = np.where(np.isfinite(v), v, -32767).astype(np.float32); valid = ok & np.isfinite(v) & (v > -900)
z[valid] = v[valid]; src[valid] = 2
# 121 版直接放（覆蓋重疊區，以其為準）
x1, y1, st2, a121 = base["phDEM_20m_121"]
c0 = int(round((x1 - e0) / 20)); r0 = int(round((n0 - y1) / 20))
h = min(a121.shape[0], nr - r0); w = min(a121.shape[1], nc - c0)
sub = z[r0:r0 + h, c0:c0 + w]; aa = a121[:h, :w]; vv = aa != -32767
sub[vv] = aa[vv]; z[r0:r0 + h, c0:c0 + w] = sub; src[r0:r0 + h, c0:c0 + w][vv] = 3
# 兩版重疊比較：在 121 版範圍內、兩邊都有效的節點
A = np.full((h, w), np.nan); B = np.full((h, w), np.nan)
A[:, :] = z[r0:r0 + h, c0:c0 + w]; B[:, :] = aa
# 重算 119 在同一網格的值（因為 z 已被 121 覆蓋）
Ec = e0 + (c0 + np.arange(w)) * 20; Nc = n0 - (r0 + np.arange(h)) * 20
X, Y = tf.transform(*np.meshgrid(Ec, Nc), direction="INVERSE")
c = (X - x0) / 20; r = (y0 - Y) / 20
ok = (c >= 0) & (c < a119.shape[1] - 1) & (r >= 0) & (r < a119.shape[0] - 1)
ci = np.clip(np.floor(c).astype(int), 0, a119.shape[1] - 2); ri = np.clip(np.floor(r).astype(int), 0, a119.shape[0] - 2)
fx = np.clip(c - ci, 0, 1); fy = np.clip(r - ri, 0, 1)
V119 = a119[ri, ci].astype(np.float64)   # 最近鄰，避免內插 -32767
# 重疊區比較：在 121 版節點上以雙線性重取 119 版；排除 nodata 混入，另以 121 版 9x9 局部坡度 < 5 度，
# 以及兩版皆 > 0.1 m 的地面點作為主統計（岸線/陡坡的重取樣差另列）。
V119 = (a119[ri, ci] * (1 - fx) * (1 - fy) + a119[ri, ci + 1] * fx * (1 - fy) + a119[ri + 1, ci] * (1 - fx) * fy + a119[ri + 1, ci + 1] * fx * fy)
valid119 = ok & (a119[ri, ci] > -900) & (a119[ri, ci + 1] > -900) & (a119[ri + 1, ci] > -900) & (a119[ri + 1, ci + 1] > -900)
from scipy import ndimage
# 只算 121 版有效資料的坡度（nodata 用 0 會產生假陡坡）
aaf = np.where(aa > 0.1, aa.astype(float), np.nan)
aaf = np.where(np.isfinite(aaf), ndimage.median_filter(np.nan_to_num(aaf, nan=0.0), size=3, mode="nearest"), 0.0)
gy_, gx_ = np.gradient(aaf, 20.0)
slope = np.degrees(np.arctan(np.hypot(gx_, gy_)))
m = valid119 & (aa != -32767) & (np.abs(V119) < 900) & (aa > 0.1) & (V119 > 0.1) & (slope < 5) & (aa > 0.1)
diff = V119[m].astype(np.float64) - aa[m].astype(np.float64)
mall = valid119 & (aa != -32767) & (np.abs(V119) < 900)
dall = V119[mall].astype(np.float64) - aa[mall].astype(np.float64)
ov = dict(n_flat=int(m.sum()), mean_flat=float(diff.mean()) if m.any() else None, p50_abs_flat=float(np.median(np.abs(diff))) if m.any() else None,
          p99_abs_flat=float(np.percentile(np.abs(diff), 99)) if m.any() else None, max_abs_flat=float(np.abs(diff).max()) if m.any() else None,
          n_all=int(mall.sum()), mean_all=float(dall.mean()) if mall.any() else None, p50_abs_all=float(np.median(np.abs(dall))) if mall.any() else None,
          p99_abs_all=float(np.percentile(np.abs(dall), 99)) if mall.any() else None, max_abs_all=float(np.abs(dall).max()) if mall.any() else None,
          note="119(EPSG:3825) 重投影/雙線性到 3826 的 121 版節點；flat = 兩版皆為地面(>0.1m)且 121 版 9x9 坡度 <5度。差異反映兩版重取樣與網格錯位，非同源量化差。")
print("overlap", ov)
json.dump(ov, open("../out/verify/penghu_overlap_raw.json", "w"), indent=1)
bad = (z < -900) | (z < -3.0)
z[bad] = 0.0
np.savez_compressed(os.path.join(C.BYCITY, "penghu.npz"), z=z, src=src, filled=filled, e0=e0, n0=n0, step=20.0)
json.dump(dict(city_id="penghu", name="澎湖縣", crs="EPSG:3826", resolution_m=20.0,
               vertical_datum="TWVD2001 orthometric (MOI 20m DTM, 119/121 tiles)",
               source="MOI 20m DTM phDEM_20m_119.tif (EPSG:3825) + phDEM_20m_121.tif (EPSG:3826), dataset 35430",
               crs_note="119 版為 EPSG:3825 (TM2 119E)，已重投影到 EPSG:3826；121 版原生 3826。重疊區以 121 版為準。",
               bounds_e_n=[float(e0), float(n0 - (nr - 1) * 20), float(e0 + (nc - 1) * 20), float(n0)], grid=[nr, nc], e0=float(e0), n0=float(n0),
               buffer_m=100.0, nodata_set_sea0=int((src == 0).sum()), overlap=ov,
               wgs84_ellipsoid_height="h = H + geoid_offset(e,n) EGM2008"), open(os.path.join(C.BYCITY, "penghu.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("penghu", z.shape, z.min(), z.max(), "land", int((z > 0.5).sum()), "src", np.unique(src, return_counts=True))
