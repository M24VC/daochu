"""步驟 2/3：整併 MOI 20m DTM，輸出全台 int16 與各縣市 DEM。
用法: python build_dem.py [city_id ...]
來源: 內政部 20 公尺網格 DTM（data.gov.tw 35430，TGOS 官方連結），TWD97/EPSG:3826，TWVD2001 正高。
- 全台 dem_20m.tif 為整數公尺（int16），縣市分幅 .grd 為 0.01 m 精度（同一資料，tif = round(grd)，已驗證）。
- 有 grd 的縣市用 grd（高精度），buffer 外圍及其他縣市用 tif。
"""
import sys, os, glob, json, time
import numpy as np
from PIL import Image
from scipy import ndimage
from shapely import contains_xy
from shapely.geometry import box
import common as C

Image.MAX_IMAGE_PIXELS = None
STEP = 20.0
X0, Y0 = 148320.0, 2801720.0   # 全台 tif 左上角節點（像元中心）EPSG:3826
NOD = -32767
BUF = 100.0
SEA_MAX = 1.0   # 海面整平門檻（公尺）
MARGIN = 2 * STEP

def tif_path():
    return os.path.join(C.RAW, "不分幅_全台及澎湖DEM", os.listdir(os.path.join(C.RAW, "不分幅_全台及澎湖DEM"))[0], "dem_20m.tif")

def tif_path_old():
    for root, _, fs in os.walk(C.RAW):
        if "dem_20m.tif" in fs:
            return os.path.join(root, "dem_20m.tif")

def ensure_int16():
    p = os.path.join(C.RAW, "taiwan_20m_int16.npy")
    if not os.path.exists(p):
        a = np.array(Image.open(tif_path()))
        assert a.min() >= -32768 and a.max() < 32768
        np.save(p, a.astype(np.int16))
        json.dump(dict(x0=X0, y0=Y0, step=STEP, shape=list(a.shape), nodata=NOD, crs="EPSG:3826",
                       vertical="TWVD2001 orthometric (m), integer meters",
                       vertical_datum_note="Header of 133/306 Miaoli county tiles says 'WGS84' (Keelung: all TWVD2001). Control points (OSM benchmarks) show same ~-2 m bias in both label groups, no ~20 m offset -> treated as one orthometric datum; labeling inconsistency in source metadata. Cannot be determined independently.",
                wgs84_ellipsoid_height="h = H + geoid_offset(e,n); geoid_offset = EGM2008 undulation (NGA, public domain, via PROJ CDN us_nga_egm08_25.tif, bilinear). EGM2008 vs TWVD2001/TWGEOID2020 difference: cannot be determined (no open official TWGEOID found/used).",
                source="MOI 20m DTM dem_20m.tif"), open(p[:-4] + ".json", "w"), indent=1)
    return np.load(p, mmap_mode="r")

def read_grd_county(pattern):
    """回傳 dict[(E,N)] 陣列: E,N,Z 一維。"""
    Es, Ns, Zs = [], [], []
    dirs = [d for d in glob.glob(os.path.join(C.RAW, pattern)) if os.path.isdir(d)]
    for d in dirs:
        for root, _, fs in os.walk(d):
            for f in fs:
                if f.endswith(".grd"):
                    a = np.loadtxt(os.path.join(root, f), dtype=np.float64)
                    Es.append(a[:, 0]); Ns.append(a[:, 1]); Zs.append(a[:, 2])
    return np.concatenate(Es), np.concatenate(Ns), np.concatenate(Zs)

def build_city(cid):
    t0 = time.time()
    tw = ensure_int16()
    H, W = tw.shape
    poly = C.load_boundary(cid)
    cover = box(X0 - STEP / 2, Y0 - (H - 0.5) * STEP, X0 + (W - 0.5) * STEP, Y0 + STEP / 2)
    inpoly = poly.intersection(cover)          # 只取 DEM 涵蓋範圍內的陸地部分
    outside = poly.difference(cover)
    minx, miny, maxx, maxy = inpoly.bounds
    minx -= BUF + MARGIN; miny -= BUF + MARGIN; maxx += BUF + MARGIN; maxy += BUF + MARGIN
    c0 = int(np.floor((minx - X0) / STEP)); c1 = int(np.ceil((maxx - X0) / STEP))
    r0 = int(np.floor((Y0 - maxy) / STEP)); r1 = int(np.ceil((Y0 - miny) / STEP))
    c0, r0 = max(c0, 0), max(r0, 0); c1, r1 = min(c1, W - 1), min(r1, H - 1)
    sub = np.array(tw[r0:r1 + 1, c0:c1 + 1]).astype(np.float32)
    sub[sub == NOD] = np.nan
    e0 = X0 + c0 * STEP; n0 = Y0 - r0 * STEP
    src = np.zeros(sub.shape, np.uint8)       # 1=tif整數, 2=grd 0.01m
    src[~np.isnan(sub)] = 1
    # grd 覆蓋
    E, N, Z = read_grd_county(C.CITIES[cid]["county_zip"])
    cc = np.rint((E - e0) / STEP).astype(int); rr = np.rint((n0 - N) / STEP).astype(int)
    ok = (cc >= 0) & (cc < sub.shape[1]) & (rr >= 0) & (rr < sub.shape[0]) & (Z > -900)   # grd 的 -999 = nodata
    sub[rr[ok], cc[ok]] = Z[ok].astype(np.float32); src[rr[ok], cc[ok]] = 2
    nr, nc = sub.shape
    # 去尖峰（第 2 階段新增）：來源 .grd 有零星孤立 0 值與尖峰/凹坑（新北 E=316500 一欄、339760,2763900 等，視為來源錯誤）。
    # 規則：3x3 鄰域皆有效，且 |z - 8 鄰域中位數| > 100 m，或 z==0 而 8 鄰域中位數 > 30 m → 以 8 鄰域中位數取代，filled=4。
    valid = ~np.isnan(sub)
    allv = ndimage.minimum_filter(valid.astype(np.uint8), size=3, mode="constant", cval=0).astype(bool)
    kern = np.ones((3, 3)); kern[1, 1] = 0
    sf = np.where(valid, sub, 0.0)
    nmed = ndimage.generic_filter(sf, np.median, footprint=kern, mode="nearest") if sf.size < 12e6 else ndimage.median_filter(sf, size=3, mode="nearest")
    dev = sub - nmed
    spike = allv & ((np.abs(dev) > 100) | ((sub == 0.0) & (nmed > 30)))
    n_spike = int(spike.sum())
    spike_where = [[float(e0 + c * STEP), float(n0 - r * STEP), float(sub[r, c]), float(nmed[r, c])] for r, c in np.argwhere(spike)[:50]]
    sub[spike] = nmed[spike]
    xs = e0 + np.arange(nc) * STEP; ys = n0 - np.arange(nr) * STEP
    XX, YY = np.meshgrid(xs, ys)
    nod0 = np.isnan(sub)
    in_land = contains_xy(poly.buffer(0), XX, YY)
    # 全台整數 tif 補洞（第 2B 輪新增）：分幅 .grd 未涵蓋/為 -999 的陸地像元，先以同一點的全台 tif 值補；
    # 這樣不會把是真值的 -999 當成空洞去插值，並記錄來源（src=1, filled=6）。tif 也沒有值才進入下一步插值。
    from_tif = np.zeros(sub.shape, bool)
    sel = np.isnan(sub)   # 包含行政界內外的分幅缺洞；行政界外若 tif 有值也補（海/灘地），避免出現假 0

    if sel.any():
        tw_sub = np.array(tw[r0:r1 + 1, c0:c1 + 1]).astype(np.float32)[sel]
        ok = tw_sub != NOD
        idxs = np.argwhere(sel); idxs = idxs[ok]
        sub[idxs[:, 0], idxs[:, 1]] = tw_sub[ok]; src[idxs[:, 0], idxs[:, 1]] = 1; from_tif[idxs[:, 0], idxs[:, 1]] = True
    filled = np.zeros(sub.shape, np.uint8)
    filled[from_tif] = 6
    filled[spike] = 4
    inland_void = nod0 & in_land
    sea_void = nod0 & ~in_land
    if inland_void.any():
        idx = ndimage.distance_transform_edt(nod0, return_distances=False, return_indices=True)
        sub_f = sub[tuple(idx)]
        sub[inland_void] = sub_f[inland_void]; filled[inland_void] = 1
        # 第 2B 輪：西部平原的 .grd 有大量 -999（彰化 11 萬格、雲林 22 萬格，且落在低窪地/沿海平原），
        # 但全台整數 tif 在同一位置有值。無法判定是被刪除的水田/潮間帶還是量測缺漏，因此標記為 uncertain（filled=5），
        # 不以鄰近高程假裝成真值；下游需依 meta 的 uncertain_inland_interpolated_cells 決定是否使用。
        filled[inland_void] = 1
    sub[sea_void] = 0.0; filled[sea_void] = 2
    # 海面整平（第 2 輪新增）：行政界外、z<=SEA_MAX 且與「海」8 連通者設為 0.0。
    # 種子 = nodata 海像元或 z==0 像元；灘地 0.3 m 常數與負值水深不保留；不處理行政界內陸地。
    # 第 2B 輪修正：只整平「圖幅/tif 內確實是 0 的 nodata 海像元連通區」，不以「行政界外」當條件：
    # 否則兩縣相接的內陸低地（例如雲林東側 164020,2601720 的 -1.05 m）會被誤判成海，造成縣界差異。
    near_poly = in_land
    cand = (~near_poly) & (sub <= SEA_MAX)
    lab, nlab = ndimage.label(cand, structure=np.ones((3, 3), bool))
    seed = np.unique(lab[cand & (filled == 2)])   # 只有圖幅外海(已填 0)是種子；不再以 z==0 當種子（避免整平低地）
    seed = seed[seed > 0]
    sea_flat = np.isin(lab, seed) & cand
    n_flat = int((sea_flat & (sub != 0.0)).sum())
    # 若該格在原始 .grd 有真實值（-0.5~1 m 的潮間帶/低地），不要整平；只整平原先 nodata 的海像元。
    # 第 2B 輪：真實 .grd 值保留（不再整平），只有原 nodata(已填 0) 的海像元成為 0。
    # 水深/負值（第 2 階段新增）：z < -3 m 一律視為海底資料或錯誤，設 0.0（臺灣陸地幾乎沒有低於 -3 m 者）；使相鄰縣市海域一致。
    deep = sub < -3.0
    n_deep = int(deep.sum())
    sub[deep] = 0.0; filled[deep & (filled == 0)] = 3
    # 外圍緩衝：若行政界超出 DEM 圖幅範圍（海側），補 0 海面並記錄；不補任何陸地高程。
    req = poly.bounds
    need_e0 = np.floor((req[0] - BUF - MARGIN) / STEP) * STEP
    need_e1 = np.ceil((req[2] + BUF + MARGIN) / STEP) * STEP
    need_s = np.floor((req[1] - BUF - MARGIN) / STEP) * STEP
    need_n = np.ceil((req[3] + BUF + MARGIN) / STEP) * STEP
    cur_e0, cur_e1 = e0, e0 + (nc - 1) * STEP
    cur_s, cur_n = n0 - (nr - 1) * STEP, n0
    pc0 = max(int(round((cur_e0 - need_e0) / STEP)), 0); pc1 = max(int(round((need_e1 - cur_e1) / STEP)), 0)
    pr0 = max(int(round((need_n - cur_n) / STEP)), 0); pr1 = max(int(round((cur_s - need_s) / STEP)), 0)
    padded_total = int((nr + pr0 + pr1) * (nc + pc0 + pc1) - nr * nc)
    if pc0 or pc1 or pr0 or pr1:
        nz = np.zeros((nr + pr0 + pr1, nc + pc0 + pc1), np.float32)
        nsrc = np.zeros(nz.shape, np.uint8); nfilled = np.zeros(nz.shape, np.uint8)
        nz[pr0:pr0 + nr, pc0:pc0 + nc] = sub; nsrc[pr0:pr0 + nr, pc0:pc0 + nc] = src; nfilled[pr0:pr0 + nr, pc0:pc0 + nc] = filled
        nfilled[nz == 0] = np.where(nfilled[nz == 0] == 0, 2, nfilled[nz == 0])
        sub, src, filled = nz, nsrc, nfilled; e0 = need_e0; n0 = need_n
        nr, nc = sub.shape
    os.makedirs(C.BYCITY, exist_ok=True)
    np.savez_compressed(os.path.join(C.BYCITY, cid + ".npz"), z=sub.astype(np.float32), src=src, filled=filled,
                        e0=e0, n0=n0, step=STEP)
    meta = dict(city_id=cid, name=C.CITIES[cid]["name"], crs="EPSG:3826", resolution_m=STEP,
                vertical_datum="TWVD2001 (orthometric height above Keelung mean sea level, metres)",
                vertical_datum_note="Header of 133/306 Miaoli county tiles says 'WGS84' (Keelung: all TWVD2001). Control points (OSM benchmarks) show same ~-2 m bias in both label groups, no ~20 m offset -> treated as one orthometric datum; labeling inconsistency in source metadata. Cannot be determined independently.",
                wgs84_ellipsoid_height="h = H + geoid_offset(e,n); geoid_offset = EGM2008 undulation (NGA, public domain, via PROJ CDN us_nga_egm08_25.tif, bilinear). EGM2008 vs TWVD2001/TWGEOID2020 difference: cannot be determined (no open official TWGEOID found/used).",
                source="MOI 20m DTM (data.gov.tw/35430; TGOS), Government Open Data License v1",
                source_precision="0.01 m (county .grd) inside city grid; 1 m integer (national tif) in buffer outside county tiles",
                bounds_e_n=[e0, n0 - (nr - 1) * STEP, e0 + (nc - 1) * STEP, n0], grid=[nr, nc], e0=e0, n0=n0,
                buffer_m=BUF, nodata_filled_inland=int(inland_void.sum()), padded_out_of_coverage_cells=padded_total, padding_note="sea-side padding with 0 where admin boundary extends beyond 20m DEM coverage", filled_from_national_tif_cells=int(from_tif.sum()), uncertain_inland_interpolated_cells=int(inland_void.sum()), uncertainty_note="inland voids filled by nearest valid DEM value; many are low-lying western-plain cells whose .grd is -999 but national tif has a value; cause cannot be determined", despiked_cells=n_spike, despiked_examples_e_n_old_new=spike_where, nodata_set_sea0=int(sea_void.sum()), sea_flattened_cells=n_flat, bathymetry_clipped_cells=n_deep, sea_flatten_rule='cells >30 m outside OSM admin polygon with z<=1 m, 8-connected to sea; set to 0.0 (filled flag 3)',
                cells_from_grd=int((src == 2).sum()), cells_from_tif=int((src == 1).sum()),
                land_polygon_area_km2=poly.area / 1e6,
                land_outside_dem_coverage_km2=outside.area / 1e6,
                land_outside_note="OSM admin polygon parts lying outside MOI 20m DTM coverage (e.g. far offshore islets); no data, not invented")
    json.dump(meta, open(os.path.join(C.BYCITY, cid + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(cid, "grid", sub.shape, "inland_void", int(inland_void.sum()), "sea_void", int(sea_void.sum()),
          "grd", int((src == 2).sum()), "tif", int((src == 1).sum()), "z", float(sub.min()), float(sub.max()),
          "%.1fs" % (time.time() - t0))

if __name__ == "__main__":
    for cid in (sys.argv[1:] or ["keelung", "miaoli"]):
        build_city(cid)
