"""terrain 內部共用工具（建置用，非對外介面）。"""
import json, os, glob
import numpy as np
from pyproj import Transformer
from shapely.geometry import Polygon, LineString, box, MultiPolygon
from shapely.ops import polygonize, linemerge, unary_union

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TER = os.path.join(ROOT, "terrain")
OUT = os.path.join(TER, "out")
RAW = os.path.join(OUT, "raw_dem")
BYCITY = os.path.join(OUT, "by_city")
DATA = os.path.join(ROOT, "data", "raw")

TO3826 = Transformer.from_crs(4326, 3826, always_xy=True)
TO4326 = Transformer.from_crs(3826, 4326, always_xy=True)

OSMREF = os.path.join(TER, "reference", "osm")
OSMEX = os.path.join(ROOT, "osm_extract", "out")
CITIES = {
    "keelung": dict(name="基隆市", boundary=os.path.join(DATA, "keelung_boundary_full.json"), county_zip="分幅_基隆市*",
                    ctrl=os.path.join(TER, "reference", "keelung_ele_points_osm.json"), water=os.path.join(DATA, "keelung_water.json"),
                    buildings=os.path.join(DATA, "keelung_buildings.json")),
    "miaoli": dict(name="苗栗縣", boundary=os.path.join(DATA, "miaoli_boundary.json"), county_zip="分幅_苗栗縣*",
                   ctrl=os.path.join(DATA, "miaoli_ele_points.json"), water=os.path.join(DATA, "miaoli_water.json"),
                   buildings=os.path.join(DATA, "miaoli_buildings.json")),
}
for _id, _nm, _zip in [("newtaipei", "新北市", "分幅_新北市*"), ("taipei", "臺北市", "分幅_臺北市*"),
                       ("hsinchu_county", "新竹縣", "分幅_新竹縣*"), ("taichung", "臺中市", "分幅_臺中市*")]:
    CITIES[_id] = dict(name=_nm, boundary=os.path.join(OSMREF, _id + "_boundary.json"), county_zip=_zip,
                       ctrl=os.path.join(OSMREF, _id + "_ele.json"), water=os.path.join(OSMREF, _id + "_water.json"),
                       landuse=os.path.join(OSMREF, _id + "_landuse.json"), streams=os.path.join(OSMREF, _id + "_streams.json"))


# ---- 第 2B 步：其餘縣市（來源：osm_extract/out/<id>/<id>_{boundary,water}.json）----
_B2 = [("taoyuan", "桃園市", "分幅_桃園市*"), ("hsinchu_city", "新竹市", "分幅_新竹市*"),
       ("changhua", "彰化縣", "分幅_彰化縣*"), ("nantou", "南投縣", "分幅_南投縣*"),
       ("yunlin", "雲林縣", "分幅_雲林縣*"), ("chiayi_city", "嘉義市", "分幅_嘉義市*"),
       ("chiayi_county", "嘉義縣", "分幅_嘉義縣*"), ("tainan", "臺南市", "分幅_臺南市*"),
       ("kaohsiung", "高雄市", "分幅_高雄市*"), ("pingtung", "屏東縣", "分幅_屏東縣*"),
       ("yilan", "宜蘭縣", "分幅_宜蘭縣*"), ("hualien", "花蓮縣", "分幅_花蓮縣*"),
       ("taitung", "臺東縣", "分幅_臺東縣*")]
CITIES["penghu"] = dict(name="澎湖縣", boundary=os.path.join(OSMEX, "penghu", "penghu_boundary.json"), county_zip=None,
                        ctrl=os.path.join(OSMREF, "penghu_ele.json"), water=os.path.join(OSMEX, "penghu", "penghu_water.json"))
for _id, _nm, _zip in _B2:
    CITIES[_id] = dict(name=_nm, boundary=os.path.join(OSMEX, _id, _id + "_boundary.json"), county_zip=_zip,
                       ctrl=os.path.join(OSMREF, _id + "_ele.json"), water=os.path.join(OSMEX, _id, _id + "_water.json"),
                       landuse=os.path.join(OSMREF, _id + "_landuse.json"), streams=os.path.join(OSMREF, _id + "_streams.json"))
CITIES["tainan"]["ctrl"] = os.path.join(OSMREF, "tainan_ele_bbox.json")
CITIES["penghu"]["ctrl"] = os.path.join(OSMREF, "penghu_ele_bbox.json")
CITIES["nantou"]["ctrl"] = os.path.join(OSMREF, "nantou_ele_bbox.json")   # 行政區查詢 502，改 bbox 4 塊合併
CITIES["hsinchu_city"]["ctrl"] = os.path.join(OSMREF, "hsinchu_city_ele_bbox2.json")   # 行政區查詢回 0；改用較大 bbox（24.70–24.90N, 120.85–121.05E）
CITIES["hsinchu_city"]["ctrl_note"] = "OSM 行政區查詢回傳 0 個 ele 節點；改用 bbox 查詢（24.72–24.86N, 120.88–121.03E），仍不足 20 點時驗證標示無法判定"

def clear_proxy():
    for k in list(os.environ):
        if "proxy" in k.lower() and k.upper() != "NO_PROXY":
            os.environ.pop(k)

def dominant_use_areas(cid):
    """市區指標的替代來源：osm_extract 的 buildings（若存在）或 osm_extract 的 water 旁邊的 landuse 不存在時，
    用 osm_extract/out/<id>/<id>_buildings.json 的建物密度。回傳建物中心點陣列。"""
    p = os.path.join(OSMEX, cid, cid + "_buildings.json")
    if not os.path.exists(p):
        return None
    j = json.load(open(p, encoding="utf-8"))
    els = j.get("elements", j if isinstance(j, list) else [])
    pts = []
    for e in els:
        g = e.get("geometry")
        if g:
            pts.append((np.mean([q["lon"] for q in g]), np.mean([q["lat"] for q in g])))
    if not pts:
        return np.zeros((0, 2))
    E, N = TO3826.transform(np.array(pts)[:, 0], np.array(pts)[:, 1])
    return np.c_[E, N]

def load_boundary(city_id):
    cfg = CITIES[city_id]
    if "bbox_ll" in cfg:
        lo0, la0, lo1, la1 = cfg["bbox_ll"]
        xs, ys = TO3826.transform([lo0, lo1, lo0, lo1], [la0, la0, la1, la1])
        return box(min(xs), min(ys), max(xs), max(ys))
    return load_boundary_path(cfg["boundary"])

def _clean_geom(u):
    """移除非陸地/保留海域多邊形（面積 > 20 km² 且中心離島 > 100 km 者）以及來源明確標示的離島區塊。
    用於高雄：osm_extract 邊界含東沙(80 km²)、太平島(0.003 km²)等海域外框；依任務指示不輸出。"""
    import shapely
    from pyproj import Geod
    parts = list(getattr(u, "geoms", [u]))
    keep = []
    for p in parts:
        lo, la = TO4326.transform(p.centroid.x, p.centroid.y)
        # 台灣本島附近（含澎湖/小琉球/蘭嶼/綠島）以經緯範圍保留；其餘離島（東沙 116.7E、太平 114.4E）排除
        if not (118.0 <= lo <= 122.5 and 21.0 <= la <= 26.5):
            continue
        keep.append(p)
    return unary_union(keep)

def glo_tiles_for(u):
    """回傳涵蓋 (Multi)Polygon 的 GLO-30 1° 圖幅 (lat, lon)。用於沒有 20 m DTM 的澎湖。"""
    minx, miny, maxx, maxy = u.bounds
    out = []
    for la in range(20, 27):
        for lo in range(117, 123):
            x0, y0 = TO3826.transform(lo, la + 1); x1, y1 = TO3826.transform(lo + 1, la)
            if not box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)).intersects(u):
                continue
            out.append((la, lo))
    return out

def load_boundary_path(path, names=None, clean=True):
    """回傳 EPSG:3826 的 shapely (Multi)Polygon（OSM 行政界，ODbL）。"""
    j = json.load(open(path, encoding="utf-8"))
    els = j["elements"]
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in els if e["type"] == "node"}
    ways = {e["id"]: e for e in els if e["type"] == "way"}
    rels = [e for e in els if e["type"] == "relation" and (names is None or e.get("tags", {}).get("name") in names)]
    if names is None:
        rels = rels[:1]
    if len(rels) > 1 or names is not None:
        return unary_union([_rel_poly(els, nodes, ways, r) for r in rels])
    rel = rels[0]
    u = _rel_poly(els, nodes, ways, rel)
    if clean and "kaohsiung" in path:
        u = _clean_geom(u)
    if clean and "penghu" in path:
        u = _penghu_geom(u)
    lo, la = TO4326.transform(u.bounds[0], u.bounds[1])
    if lo < 119.0 or la < 21.8:
        print("WARNING boundary outside Taiwan: %s bounds_lonlat=(%.3f,%.3f)" % (path, lo, la))
    return u

def _penghu_geom(u):
    """澎湖 osm_extract 邊界 132.6 km²；依地圖界線保留與 DEM 圖幅交會部分，另排除明顯不屬於澎湖的遠方外部陸地。
    DEM 119/121 圖幅涵蓋範圍: 119版 E 280460–351000, N 2633480–2578080；121版 E 76660–121080, N 2633840–2569940。
    以經緯度 119.2–119.9E, 23.1–23.9N 作最後範圍限制，避免把臺灣本島或金門碼頭納入。"""
    parts = list(getattr(u, "geoms", [u]))
    keep = []
    for p in parts:
        lo, la = TO4326.transform(p.centroid.x, p.centroid.y)
        if 119.2 <= lo <= 119.9 and 23.1 <= la <= 23.9:
            keep.append(p)
    return unary_union(keep)

def _rel_poly(els, nodes, ways, rel):
    def rings(role_inner):
        lines = []
        for m in rel["members"]:
            if m["type"] != "way" or (m.get("role") == "inner") != role_inner:
                continue
            if "geometry" in m:
                pts = [(g["lon"], g["lat"]) for g in m["geometry"]]
            else:
                w = ways.get(m["ref"])
                if not w:
                    continue
                pts = [nodes[n] for n in w["nodes"] if n in nodes]
            if len(pts) >= 2:
                lines.append(LineString(pts))
        if not lines:
            return None
        out = []
        for p in polygonize(linemerge(unary_union(lines))):
            x, y = TO3826.transform(*zip(*p.exterior.coords))
            out.append(Polygon(list(zip(x, y))))
        return unary_union(out) if out else None
    u = rings(False)
    inner = rings(True)
    if inner is not None:
        u = u.difference(inner)
    return u


# ---- GLO-30 補強區（金門、連江、基隆離岸島）：以經緯度範圍定義（行政界多邊形在 OSM 資料中不完整，不用）----
GLO_AREAS = {
    "keelung_mianhua": ("基隆離岸島（棉花嶼一帶）", (122.07, 25.45, 122.13, 25.50)),
    "keelung_pengjia": ("基隆離岸島（彭佳嶼）", (122.04, 25.60, 122.12, 25.66)),
    "kinmen": ("金門縣（金門本島、烈嶼、周邊）", (118.20, 24.38, 118.52, 24.53)),
    "kinmen_wuqiu": ("金門縣烏坵", (119.43, 24.96, 119.50, 25.01)),
    "lienchiang": ("連江縣（南竿、北竿、莒光等）", (119.90, 25.92, 120.26, 26.40)),
    "lienchiang_dongyin": ("連江縣東引", (120.38, 26.13, 120.55, 26.42)),
}
for _id, (_nm, _bb) in GLO_AREAS.items():
    CITIES[_id] = dict(name=_nm, source="glo30", bbox_ll=_bb, ctrl=None, water=None)
