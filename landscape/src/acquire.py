"""Range-only Overture Parquet reader and regional land-cover extracts."""

from common import *
import io, requests, threading, zipfile, datetime, math
from concurrent.futures import ThreadPoolExecutor
import pyarrow.parquet as pq
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

local = threading.local()
UA = "daochu/0.1"
release = C["release"]
stac = "https://stac.overturemaps.org/" + release + "/"


def get(url, **kw):
    if not hasattr(local, "session"):
        s = requests.Session()
        s.trust_env = False
        s.headers.update({"User-Agent": UA, "Accept-Encoding": "identity"})
        s.mount(
            "https://",
            HTTPAdapter(
                max_retries=Retry(total=2, backoff_factor=1, status_forcelist=[429, 502, 503, 504])
            ),
        )
        local.session = s
    r = local.session.get(url, timeout=60, **kw)
    r.raise_for_status()
    return r


def catalog(url):
    p = ROOT / "data" / "catalog" / release / url[len(stac) :]
    p.parent.mkdir(exist_ok=True, parents=True)
    if not p.exists():
        save(p, get(url).json())
    return read(p)


class Ranges(io.RawIOBase):
    def __init__(self, asset):
        self.url = asset["href"]
        self.size = asset["file:size"]
        self.pos = 0
        self.total = 0
        assert self.url.startswith(
            "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/release/" + release + "/"
        )
        self.folder = DATA / hashlib.sha256(self.url.encode()).hexdigest()[:16]
        self.folder.mkdir(exist_ok=True)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = [0, self.pos, self.size][whence] + offset
        return self.pos

    def read(self, n=-1):
        a = self.pos
        b = min(a + n, self.size)
        assert 0 <= n <= 64000000, n
        self.pos = b
        if a >= b:
            return b""
        path = self.folder / f"{a}-{b}.bin"
        if not path.exists():
            with get(self.url, headers={"Range": f"bytes={a}-{b-1}"}, stream=True) as r:
                assert r.status_code == 206 and len(r.content) == b - a
                path.write_bytes(r.content)
        self.total += b - a
        return path.read_bytes()


def part(j, kind):
    if not sh.intersects(sh.box(*BBOX), sh.box(*j["bbox"])):
        return [], None
    f = Ranges(j["assets"]["aws"])
    pf = pq.ParquetFile(f, pre_buffer=False)
    meta = pf.metadata
    cols = {meta.schema.column(i).path: i for i in range(meta.num_columns)}
    groups = []
    rows = []
    for i in range(meta.num_row_groups):
        rg = meta.row_group(i)
        bb = [rg.column(cols["bbox." + k]).statistics for k in ("xmin", "ymin", "xmax", "ymax")]
        if not sh.intersects(sh.box(*BBOX), sh.box(bb[0].min, bb[1].min, bb[2].max, bb[3].max)):
            continue
        groups.append(i)
        tbl = pf.read_row_group(
            i,
            columns=[
                "id",
                "geometry",
                "class",
                "subtype",
                "height",
                "num_floors",
                "roof_shape",
                "sources",
            ],
            use_threads=False,
        )
        geom = sh.from_wkb(tbl["geometry"].to_numpy(), on_invalid="ignore")
        keep = np.flatnonzero(sh.intersects(geom, sh.box(*BBOX)))
        for d, g in zip(tbl.take(keep).to_pylist(), geom[keep]):
            d["geometry"] = sh.to_geojson(g)
            rows.append(d)
    print(kind, j["id"], groups, len(rows), f.total, flush=True)
    return rows, dict(asset=f.url, bytes=f.total, groups=groups)


def overture(kind):
    target = DATA / (kind.split("/")[-1] + ".json")
    if target.exists():
        return
    urls = [
        a["href"] for a in catalog(stac + kind + "/collection.json")["links"] if a["rel"] == "item"
    ]
    with ThreadPoolExecutor(5) as pool:
        items = list(pool.map(catalog, urls))
    parts = [j for j in items if sh.intersects(sh.box(*BBOX), sh.box(*j["bbox"]))]
    print(kind, "STAC", len(items), [j["id"] for j in parts], flush=True)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda j: part(j, kind), parts))
    save(
        target,
        dict(
            date=str(datetime.date.today()),
            release=release,
            inputs=[x[1] for x in results],
            rows=[r for x in results for r in x[0]],
        ),
    )


def rasters():
    import rasterio as rio
    from rasterio.warp import reproject, Resampling
    from rasterio.transform import from_origin

    wc = DATA / "cover.npy"
    log = []
    if not wc.exists():
        grid = np.zeros((H // 10, W // 10), np.uint8)
        for y in range(int(BBOX[1] // 3) * 3, int(BBOX[3]) + 1, 3):
            for x in range(int(BBOX[0] // 3) * 3, int(BBOX[2]) + 1, 3):
                url = f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N{y:02}E{x:03}_Map.tif"
                from PIL import Image
                import zlib

                def block(start, count):
                    with get(
                        url, headers={"Range": f"bytes={start}-{start+count-1}"}, stream=True
                    ) as r:
                        assert r.status_code == 206 and len(r.content) == count
                        return r.content

                # Read the COG directory, then just the deflated source tiles touched by sample centres.
                old = Image.MAX_IMAGE_PIXELS
                Image.MAX_IMAGE_PIXELS = None
                try:
                    im = Image.open(io.BytesIO(block(0, 65536)))
                finally:
                    Image.MAX_IMAGE_PIXELS = old
                t = im.tag_v2
                assert t[259] == 8 and t[317] == 1 and t[258] == (8,)
                w, h = t[322], t[323]
                sx, sy = t[33550][:2]
                x0, y0 = t[33922][3:5]
                lon, lat = INV.transform(
                    *np.meshgrid(np.arange(E + 5, E1, 10), np.arange(N1 - 5, N, -10))
                )
                u = np.floor((lon - x0) / sx).astype(int)
                v = np.floor((y0 - lat) / sy).astype(int)
                ok = (u >= 0) & (v >= 0) & (u < im.width) & (v < im.height)
                index = v // h * math.ceil(im.width / w) + u // w
                total = 65536
                for i in np.unique(index[ok]):
                    mask = (index == i) & ok
                    data = block(t[324][i], t[325][i])
                    total += len(data)
                    grid[mask] = np.frombuffer(zlib.decompress(data), np.uint8).reshape(h, w)[
                        v[mask] % h, u[mask] % w
                    ]
                log.append([url, total, str(datetime.date.today())])
        assert grid.any()
        save(DATA / "worldcover.json", log)
        np.save(wc, grid[::-1])
        print("WorldCover", np.unique(grid, return_counts=True), flush=True)
    gh = DATA / "ghs.npy"
    if gh.exists():
        return
    tag = "GHS_BUILT_H_AGBH_E2018_GLOBE_R2023A_54009_100_V1_0"
    logs = []
    a, b, c, d = Transformer.from_crs(3826, "ESRI:54009", always_xy=True).transform_bounds(
        E, N, E1, N1
    )
    grid = np.zeros((H // 100, W // 100), np.float32)
    for row in range(9 - int(d // 1e6), 10 - int(b // 1e6)):
        for col in range(19 + int(a // 1e6), 20 + int(c // 1e6)):
            url = f"https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/GHS_BUILT_H_AGBH_E2018_GLOBE_R2023A_54009_100/V1-0/tiles/{tag}_R{row}_C{col}.zip"
            try:
                r = get(url)
                logs.append([url, r.url, len(r.content), str(datetime.date.today())])
                save(DATA / "ghs.json", logs)
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    name = next(n for n in z.namelist() if n.endswith(".tif"))
                    with rio.MemoryFile(z.read(name)) as mem, mem.open() as ds:
                        reproject(
                            rio.band(ds, 1),
                            grid,
                            dst_crs="EPSG:3826",
                            dst_transform=from_origin(E, N1, 100, 100),
                            init_dest_nodata=False,
                        )
            except (requests.RequestException, zipfile.BadZipFile) as exc:
                print("GHS unavailable", exc, flush=True)
                return
    np.save(gh, grid[::-1])


if __name__ == "__main__":
    for k in list(os.environ):
        if k.lower().endswith("proxy") and "127.0.0.1:9" in os.environ[k]:
            del os.environ[k]
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(rasters)
        for k in ["base/land_use", "buildings/building"]:
            overture(k)
        task.result()
