"""補強區（金門、連江、基隆離岸島）：以 Copernicus GLO-30（DSM，30 m，EGM2008 正高）重取樣到 20 m 節點格網（EPSG:3826）。
輸出格式與 build_dem.py 相同（out/by_city/<id>.npz/.json）。高程是 DSM、有效解析度 30 m、精度較低；僅內部使用。
用法: python build_glo.py [id ...]"""
import sys, os, json, requests
import numpy as np
from PIL import Image
import common as C
C.clear_proxy()
Image.MAX_IMAGE_PIXELS = None
H = {"User-Agent": "daochu/0.1"}
STEP = 20.0
GLO = os.path.join(C.TER, "reference", "glo30")
ATTR = ("Produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 "
        "provided under COPERNICUS by the European Union and ESA; all rights reserved. (attribution text per Copernicus DEM licence; wording to be re-checked against the official licence document)")
_T = {}

def tile(la, lo):
    k = (la, lo)
    if k in _T:
        return _T[k]
    name = "N%02d_00_E%03d_00" % (la, lo)
    p = os.path.join(GLO, name + ".tif")
    if not os.path.exists(p):
        n = "Copernicus_DSM_COG_10_%s_DEM" % name
        r = requests.get("https://copernicus-dem-30m.s3.amazonaws.com/%s/%s.tif" % (n, n), headers=H, timeout=600)
        if r.status_code != 200:
            print("no tile", name, r.status_code); _T[k] = None; return None
        open(p, "wb").write(r.content); print("downloaded", name, len(r.content))
    _T[k] = np.array(Image.open(p)).astype(np.float64)
    return _T[k]

def sample(lon, lat):
    out = np.zeros(lon.shape)
    la_i = np.floor(lat).astype(int); lo_i = np.floor(lon).astype(int)
    for la in np.unique(la_i):
        for lo in np.unique(lo_i):
            m = (la_i == la) & (lo_i == lo)
            a = tile(int(la), int(lo))
            if a is None or not m.any():
                continue
            x = (lon[m] - lo) * 3600 - 0.5; y = (la + 1 - lat[m]) * 3600 - 0.5
            xi = np.clip(np.floor(x).astype(int), 0, 3598); yi = np.clip(np.floor(y).astype(int), 0, 3598); fx = x - xi; fy = y - yi
            out[m] = a[yi, xi] * (1 - fx) * (1 - fy) + a[yi, xi + 1] * fx * (1 - fy) + a[yi + 1, xi] * (1 - fx) * fy + a[yi + 1, xi + 1] * fx * fy
    return out

def build(cid):
    cfg = C.CITIES[cid]; lo0, la0, lo1, la1 = cfg["bbox_ll"]
    # 先預載需要的圖幅（不存在者視為海）
    for la in range(int(np.floor(la0)), int(np.floor(la1)) + 1):
        for lo in range(int(np.floor(lo0)), int(np.floor(lo1)) + 1):
            tile(la, lo)
    xs, ys = C.TO3826.transform([lo0, lo1, lo0, lo1], [la0, la0, la1, la1])
    b = 100.0 + 2 * STEP
    e0 = np.floor((min(xs) - b) / STEP) * STEP; e1 = np.ceil((max(xs) + b) / STEP) * STEP
    n1 = np.ceil((max(ys) + b) / STEP) * STEP; n0 = np.floor((min(ys) - b) / STEP) * STEP
    nc = int((e1 - e0) / STEP) + 1; nr = int((n1 - n0) / STEP) + 1
    z = np.zeros((nr, nc), np.float32)
    for r0 in range(0, nr, 400):
        r1 = min(nr, r0 + 400)
        EE, NN = np.meshgrid(e0 + np.arange(nc) * STEP, n1 - np.arange(r0, r1) * STEP)
        lon, lat = C.TO4326.transform(EE.ravel(), NN.ravel())
        z[r0:r1] = sample(np.array(lon), np.array(lat)).reshape(EE.shape)
    nneg = int((z < 0).sum()); z[z < 0] = 0.0     # 水面遮罩外的負值（海/潮間帶）整平為 0
    os.makedirs(C.BYCITY, exist_ok=True)
    np.savez_compressed(os.path.join(C.BYCITY, cid + ".npz"), z=z, src=np.full(z.shape, 3, np.uint8), filled=np.zeros(z.shape, np.uint8), e0=e0, n0=n1, step=STEP)
    meta = dict(city_id=cid, name=cfg["name"], crs="EPSG:3826",
                crs_note="SPEC 規定一律 EPSG:3826；此區遠離 121E 中央經線（金門約 118.4E），TM2 比例尺誤差約 7.5e-4（75 cm/km）；官方離島常用 EPSG:3825(119E)。",
                resolution_m=STEP, effective_resolution_m=30.0, dsm=True,
                precision_warning="DSM（含樹冠/建物）、有效解析度 30 m、精度較低；與 MOI 20 m DTM 不同源，與鄰接資料不保證連續。",
                vertical_datum="EGM2008 orthometric height (GLO-30 native); NOT verified against TWVD2001 (cannot be determined)",
                wgs84_ellipsoid_height="h = H + geoid_offset(e,n) with EGM2008 (same model as the DSM's own vertical reference, so internally consistent)",
                source="Copernicus DEM GLO-30 (AWS Open Data, https://copernicus-dem-30m.s3.amazonaws.com), resampled bilinear to a 20 m node lattice",
                attribution=ATTR, internal_use_only=True, internal_use_note="金門、連江成果在法律確認前只作內部使用，不進入預設公開入口",
                bounds_e_n=[float(e0), float(n1 - (nr - 1) * STEP), float(e0 + (nc - 1) * STEP), float(n1)], grid=[nr, nc], e0=float(e0), n0=float(n1),
                buffer_m=100.0, negative_cells_set_to_0=nneg, bbox_lonlat=cfg["bbox_ll"],
                sea_note="GLO-30 水面遮罩內為 0；無獨立海岸線，不另做海面整平")
    json.dump(meta, open(os.path.join(C.BYCITY, cid + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(cid, z.shape, "zmax %.1f" % z.max(), "land cells(>0.5)", int((z > 0.5).sum()))

if __name__ == "__main__":
    for cid in (sys.argv[1:] or [k for k, v in C.CITIES.items() if v.get("source") == "glo30"]):
        build(cid)
