"""terrain_lib — 全台統一高程查詢。

座標 EPSG:3826 (TWD97 TM2)，高程公尺。資料：內政部 20 m DTM（TWVD2001 正高）。
介面見 terrain/README.md；請勿更動既有函式簽名。
"""
import json
import os
import numpy as np

__all__ = ["load", "available", "Terrain", "geoid_offset", "geoid_offsets"]

_HERE = os.path.dirname(os.path.abspath(__file__))
_TER = os.path.abspath(os.path.join(_HERE, ".."))
_DEFAULT_DIR = os.path.join(_TER, "out", "by_city")
_EGM = os.path.join(_TER, "reference", "egm2008_25min_taiwan.npz")
_CACHE = {}
_GEOID = {}
_TF = {}


def _to_lonlat(e, n):
    if "t" not in _TF:
        from pyproj import Transformer
        _TF["t"] = Transformer.from_crs(3826, 4326, always_xy=True)
    return _TF["t"].transform(e, n)


def _geoid_grid():
    if not _GEOID:
        d = np.load(_EGM)
        _GEOID.update(N=d["N"].astype(np.float64), lon0=float(d["lon0"]), lat1=float(d["lat1"]), step=float(d["step"]))
    return _GEOID


def geoid_offsets(E, N):
    """向量版。回傳 EGM2008 大地起伏 N（公尺）：橢球高 h = 正高 H + N。範圍外為 nan。

    注意：這是 EGM2008，不是台灣官方 TWGEOID。EGM2008 與 TWVD2001 的差異本專案
    無法獨立判定（見 REPORT.md），不確定度先視為 <= 1 m（未驗證）。
    """
    E = np.asarray(E, float); N = np.asarray(N, float)
    g = _geoid_grid()
    lon, lat = _to_lonlat(E, N)
    x = (np.asarray(lon) - g["lon0"]) / g["step"]
    y = (g["lat1"] - np.asarray(lat)) / g["step"]
    G = g["N"]
    ok = (x >= 0) & (y >= 0) & (x <= G.shape[1] - 1.000001) & (y <= G.shape[0] - 1.000001)
    xi = np.clip(np.floor(np.where(ok, x, 0)).astype(int), 0, G.shape[1] - 2)
    yi = np.clip(np.floor(np.where(ok, y, 0)).astype(int), 0, G.shape[0] - 2)
    fx = np.where(ok, x - xi, 0); fy = np.where(ok, y - yi, 0)
    v = (G[yi, xi] * (1 - fx) * (1 - fy) + G[yi, xi + 1] * fx * (1 - fy)
         + G[yi + 1, xi] * (1 - fx) * fy + G[yi + 1, xi + 1] * fx * fy)
    return np.where(ok, v, np.nan)


def geoid_offset(e, n):
    """單點 EGM2008 大地起伏（公尺），h_ellipsoid = H_orthometric + geoid_offset。範圍外回傳 None。"""
    v = float(geoid_offsets(np.array([e]), np.array([n]))[0])
    return None if np.isnan(v) else v


class Terrain:
    """單一縣市的 DEM。資料點為節點（點取樣），節點間雙線性內插。"""

    def __init__(self, z, e0, n0, step, meta):
        self.z = np.ascontiguousarray(z, dtype=np.float32)
        self.e0 = float(e0)
        self.n0 = float(n0)          # 第 0 列（最北）節點的 N
        self.step = float(step)
        self.meta = meta
        self.nr, self.nc = self.z.shape
        self._grad = None

    # ---- 範圍 ----
    @property
    def bounds(self):
        """(e_min, n_min, e_max, n_max)，可查詢範圍（含 100 m 外圍緩衝）。"""
        return (self.e0, self.n0 - (self.nr - 1) * self.step, self.e0 + (self.nc - 1) * self.step, self.n0)

    def _locate(self, E, N):
        x = (np.asarray(E, float) - self.e0) / self.step
        y = (self.n0 - np.asarray(N, float)) / self.step
        ok = np.isfinite(x) & np.isfinite(y) & (x >= 0) & (y >= 0) & (x <= self.nc - 1) & (y <= self.nr - 1)
        return x, y, ok

    def _bilinear(self, A, x, y, ok):
        xs = np.where(ok, x, 0.0); ys = np.where(ok, y, 0.0)
        xi = np.minimum(np.floor(xs).astype(np.int64), self.nc - 2)
        yi = np.minimum(np.floor(ys).astype(np.int64), self.nr - 2)
        fx = xs - xi; fy = ys - yi
        v = (A[yi, xi] * (1 - fx) * (1 - fy) + A[yi, xi + 1] * fx * (1 - fy)
             + A[yi + 1, xi] * (1 - fx) * fy + A[yi + 1, xi + 1] * fx * fy)
        return np.where(ok, v, np.nan)

    # ---- 高程 ----
    def heights(self, E, N):
        """向量版，回傳與輸入同形的 float64 陣列；範圍外為 nan。"""
        E = np.asarray(E, float); N = np.asarray(N, float)
        E, N = np.broadcast_arrays(E, N)
        x, y, ok = self._locate(E, N)
        return self._bilinear(self.z, x, y, ok).astype(np.float64)

    def height(self, e, n):
        """單點；範圍外回傳 None。"""
        v = float(self.heights(np.array([e]), np.array([n]))[0])
        return None if np.isnan(v) else v

    def ellipsoid_heights(self, E, N):
        """WGS84 橢球高 = 正高 + EGM2008 大地起伏（見 geoid_offsets 的警語）。"""
        return self.heights(E, N) + geoid_offsets(E, N)

    def ellipsoid_height(self, e, n):
        h = self.height(e, n)
        g = geoid_offset(e, n)
        return None if h is None or g is None else h + g

    # ---- 坡度 ----
    def _gradients(self):
        if self._grad is None:
            gy, gx = np.gradient(self.z.astype(np.float64), self.step)   # gy: 向列增加（向南）
            self._grad = (gx, -gy)   # dz/dE, dz/dN
        return self._grad

    def slope_degs(self, E, N):
        """向量版坡度（度）。以節點中央差分梯度雙線性內插；範圍外為 nan。"""
        E = np.asarray(E, float); N = np.asarray(N, float)
        E, N = np.broadcast_arrays(E, N)
        x, y, ok = self._locate(E, N)
        gx, gn = self._gradients()
        sx = self._bilinear(gx, x, y, ok); sn = self._bilinear(gn, x, y, ok)
        return np.degrees(np.arctan(np.hypot(sx, sn)))

    def slope_deg(self, e, n):
        v = float(self.slope_degs(np.array([e]), np.array([n]))[0])
        return None if np.isnan(v) else v

    # ---- 建物基準 ----
    @staticmethod
    def _poly_array(polygon_xy):
        p = np.asarray(polygon_xy, float).reshape(-1, 2)
        if len(p) > 1 and np.allclose(p[0], p[-1], rtol=0.0, atol=1e-6):
            p = p[:-1]
        return p

    @staticmethod
    def _center(p):
        # 面積重心；退化或在外時退回頂點平均
        x, y = p[:, 0], p[:, 1]
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        cr = x * y2 - x2 * y
        a = cr.sum() / 2.0
        if abs(a) > 1e-9:
            cx = ((x + x2) * cr).sum() / (6 * a)
            cy = ((y + y2) * cr).sum() / (6 * a)
            return cx, cy
        return x.mean(), y.mean()

    def footprint_base(self, polygon_xy, dense=False):
        """建物基準高程（正高，公尺）。
        預設(dense=False)為任務書規則：外框頂點與中心取樣的最小值，再抬高 0.0。
        dense=True：改取 footprint 內部加密取樣（約每 10 m）的最小值，保證不浮空（Keelung 驗證：預設規則
        有約 1% 建物因凹地形出現最多 1.7 m 浮空，dense=True 可消除）。
        部分取樣點落在範圍外時只用範圍內的點；全部在範圍外回傳 None。"""
        p = self._poly_array(polygon_xy)
        if dense:
            st = self.footprint_stats(p)
            return None if st is None else float(st["z_min"]) + 0.0
        cx, cy = self._center(p)
        E = np.append(p[:, 0], cx); N = np.append(p[:, 1], cy)
        h = self.heights(E, N)
        h = h[np.isfinite(h)]
        if h.size == 0:
            return None
        return float(h.min()) + 0.0

    def footprint_stats(self, polygon_xy, spacing=None):
        """footprint 範圍的地形統計，供判斷基座/擋土牆。

        回傳 dict: base(=footprint_base 預設規則), base_dense(=footprint_base(dense=True)), z_min, z_max, relief(=z_max-z_min), z_center,
        slope_deg(平面擬合坡度), max_slope_deg(取樣點最大坡度), n_samples, partial(是否有點在範圍外)。
        取樣 = 頂點 + 中心 + 內部規則點（間距預設 = DEM 解析度/2，最多 400 點）。
        """
        from shapely import contains_xy
        from shapely.geometry import Polygon
        p = self._poly_array(polygon_xy)
        cx, cy = self._center(p)
        sp = spacing or self.step / 2.0
        minx, miny = p.min(0); maxx, maxy = p.max(0)
        nx = max(int((maxx - minx) / sp), 1) + 1
        ny = max(int((maxy - miny) / sp), 1) + 1
        while nx * ny > 400:
            sp *= 1.5
            nx = max(int((maxx - minx) / sp), 1) + 1
            ny = max(int((maxy - miny) / sp), 1) + 1
        gx, gy = np.meshgrid(np.linspace(minx, maxx, nx), np.linspace(miny, maxy, ny))
        gx, gy = gx.ravel(), gy.ravel()
        try:
            poly = Polygon(p)
            if not poly.is_valid:
                poly = poly.buffer(0)
            ins = contains_xy(poly, gx, gy)
        except Exception:
            ins = np.zeros(gx.shape, bool)
        E = np.concatenate([p[:, 0], [cx], gx[ins]]); N = np.concatenate([p[:, 1], [cy], gy[ins]])
        h = self.heights(E, N); s = self.slope_degs(E, N)
        okm = np.isfinite(h)
        if not okm.any():
            return None
        cen = self.heights(np.array([cx]), np.array([cy]))
        vh = self.heights(p[:, 0], p[:, 1])
        vals = np.concatenate([vh, cen]); vals = vals[np.isfinite(vals)]
        base = float(vals.min()) if vals.size else None
        E, N, h, s = E[okm], N[okm], h[okm], s[okm]
        if len(h) >= 3 and np.ptp(E) + np.ptp(N) > 1e-6:
            A = np.c_[E - E.mean(), N - N.mean(), np.ones(len(E))]
            try:
                coef = np.linalg.lstsq(A, h, rcond=None)[0]
                fit = float(np.degrees(np.arctan(np.hypot(coef[0], coef[1]))))
            except np.linalg.LinAlgError:
                fit = float(np.nanmean(s))
        else:
            fit = float(np.nanmean(s))
        return dict(base=base, base_dense=float(h.min()), z_min=float(h.min()), z_max=float(h.max()), relief=float(h.max() - h.min()),
                    z_center=self.height(cx, cy), slope_deg=fit, max_slope_deg=float(np.nanmax(s)),
                    n_samples=int(len(h)), partial=bool((~okm).any()))

    # ---- 其他 ----
    def geoid_offset(self, e, n):
        return geoid_offset(e, n)

    def __repr__(self):
        return "Terrain(%s, %dx%d @ %.0f m, bounds=%s)" % (self.meta.get("city_id"), self.nr, self.nc, self.step,
                                                           tuple(round(b) for b in self.bounds))


def load(city_id, data_dir=None):
    """載入縣市地形（有快取）。city_id 同 config/cities.json 的 id，例如 'keelung'、'miaoli'。"""
    d = data_dir or _DEFAULT_DIR
    key = (os.path.abspath(d), city_id)
    if key in _CACHE:
        return _CACHE[key]
    npz = os.path.join(d, city_id + ".npz")
    if not os.path.exists(npz):
        raise FileNotFoundError("no terrain for city %r in %s" % (city_id, d))
    a = np.load(npz)
    mp = os.path.join(d, city_id + ".json")
    meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    meta.setdefault("city_id", city_id)
    meta["resolution_m"] = float(a["step"])
    meta["extent_e_n"] = [float(v) for v in (a["e0"], a["n0"] - (a["z"].shape[0] - 1) * float(a["step"]),
                                             a["e0"] + (a["z"].shape[1] - 1) * float(a["step"]), a["n0"])]
    t = Terrain(a["z"], a["e0"], a["n0"], float(a["step"]), meta)
    _CACHE[key] = t
    return t


def available(data_dir=None):
    """已建置的地形 id 清單（out/by_city/<id>.npz）。meta['dsm'] 為 True 者是 GLO-30 補強區（DSM、30 m、精度較低、僅內部使用）。"""
    d = data_dir or _DEFAULT_DIR
    return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".npz"))
