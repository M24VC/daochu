"""Free area references only. Reject HTML redirects and invalid or empty rasters."""

from common import *
import io, datetime, zipfile, struct, math, time
from PIL import Image
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

WSF_URL = "https://download.geoservice.dlr.de/WSF3D/files/global/WSF3D_V02_BuildingHeight.tif"
GH_ROOT = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/GHS_BUILT_H_AGBH_E2018_GLOBE_R2023A_54009_100/V1-0/tiles/"
SESSION = requests.Session()
SESSION.trust_env = False
SESSION.headers.update({"User-Agent": "daochu/0.1", "Accept-Encoding": "identity"})
SESSION.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(total=2, backoff_factor=0.8, status_forcelist=[429, 502, 503, 504])
    ),
)


def validate_grid(grid):
    good = np.isfinite(grid) & (grid >= 2) & (grid <= 250)
    if not good.any():
        raise ValueError("No usable building-height cells in region")
    return np.where(good, grid, 0).astype("<f4")


def valid_cache(kind):
    p = DATA / (kind + ".npy")
    meta = DATA / (kind + "-status.json")
    step = 10 if kind == "wsf" else 100
    if not (p.exists() and meta.exists()):
        return False
    info = read(meta)
    if info.get("status") != "ok" or info.get("sha256") != digest(p):
        return False
    grid = np.load(p, allow_pickle=False)
    return grid.shape == (H // step, W // step) and (grid >= 2).any() and np.isfinite(grid).all()


def zip_raster(raw):
    if raw[:4] != b"PK\x03\x04" or not zipfile.is_zipfile(io.BytesIO(raw)):
        raise ValueError("Expected ZIP with GeoTIFF, received HTML or invalid data")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members = [i for i in z.infolist() if i.filename.lower().endswith((".tif", ".tiff"))]
        if len(members) != 1 or members[0].file_size > 800000000:
            raise ValueError("Invalid raster archive")
        tif = z.read(members[0])
        if tif[:4] not in [b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"]:
            raise ValueError("Invalid GeoTIFF header")
        return tif


def ghs(log):
    import rasterio as rio
    from rasterio.warp import reproject
    from rasterio.transform import from_origin

    grid = np.zeros((H // 100, W // 100), np.float32)
    a, b, c, d = Transformer.from_crs(3826, "ESRI:54009", always_xy=True).transform_bounds(
        E, N, E1, N1
    )
    for row in range(9 - int(d // 1e6), 10 - int(b // 1e6)):
        for col in range(19 + int(a // 1e6), 20 + int(c // 1e6)):
            url = GH_ROOT + f"GHS_BUILT_H_AGBH_E2018_GLOBE_R2023A_54009_100_V1_0_R{row}_C{col}.zip"
            with SESSION.get(url, stream=True, timeout=(8, 35)) as r:
                entry = dict(
                    url=url,
                    response=r.url,
                    content_type=r.headers.get("Content-Type", ""),
                    status=r.status_code,
                )
                log.append(entry)
                r.raise_for_status()
                if "html" in entry["content_type"].lower():
                    raise ValueError("HTML maintenance page, no ZIP")
                if int(r.headers.get("Content-Length", "0")) > 256000000:
                    raise ValueError("Unexpected archive size")
                raw = r.content
                entry["bytes"] = len(raw)
                tif = zip_raster(raw)
            with rio.MemoryFile(tif) as mem, mem.open() as ds:
                if (
                    ds.driver != "GTiff"
                    or not ds.crs
                    or ds.count != 1
                    or not all(abs(v - 100) < 1 for v in ds.res)
                ):
                    raise ValueError("Unexpected GHSL metadata")
                reproject(
                    rio.band(ds, 1),
                    grid,
                    dst_crs="EPSG:3826",
                    dst_transform=from_origin(E, N1, 100, 100),
                    init_dest_nodata=False,
                )
                entry["crs"] = str(ds.crs)
    return validate_grid(grid[::-1])


def wsf(log):
    # BigTIFF directory + the offsets, lengths and compressed blocks of the regional window only.
    def part(start, size):
        if not (0 < size <= 2000000):
            raise ValueError("Invalid range")
        end = start + size - 1
        with SESSION.get(
            WSF_URL, headers={"Range": f"bytes={start}-{end}"}, stream=True, timeout=(10, 35)
        ) as r:
            if r.status_code != 206 or not r.headers.get("Content-Range", "").startswith(
                f"bytes {start}-{end}/"
            ):
                raise ValueError("Server did not honour bounded HTTP range")
            data = r.content
            if len(data) != size:
                raise ValueError("Short range")
            log.append(
                dict(
                    url=WSF_URL,
                    offset=start,
                    bytes=size,
                    last_modified=r.headers.get("Last-Modified"),
                )
            )
            return data

    raw = part(0, 65536)
    if raw[:8] != b"II+\x00\x08\x00\x00\x00":
        raise ValueError("WSF V02 BigTIFF expected")
    off = struct.unpack_from("<Q", raw, 8)[0]
    num = struct.unpack_from("<Q", raw, off)[0]
    tags = {
        t: (typ, n, v)
        for t, typ, n, v in (struct.unpack_from("<HHQQ", raw, off + 8 + 20 * i) for i in range(num))
    }
    if [tags[k][2] for k in (258, 259, 277, 317, 339)] != [
        16,
        5,
        1,
        1,
        2,
    ] or b"BuildingHeight" not in raw:
        raise ValueError("WSF encoding changed")
    sx, sy = struct.unpack_from("<2d", raw, tags[33550][2])
    x0, y0 = struct.unpack_from("<2d", raw, tags[33922][2] + 24)
    bw, bh = tags[322][2], tags[323][2]
    stride = math.ceil(tags[256][2] / bw)
    lon, lat = INV.transform(*np.meshgrid(np.arange(E + 5, E1, 10), np.arange(N + 5, N1, 10)))
    u = np.floor((lon - x0) / sx).astype(int)
    v = np.floor((y0 - lat) / sy).astype(int)
    keys = v // bh * stride + u // bw
    grid = np.zeros_like(lon, dtype=np.float32)
    for key in np.unique(keys):

        def item(k):
            typ, n, base = tags[k]
            fmt = {16: "<Q", 4: "<I"}[typ]
            size = struct.calcsize(fmt)
            if not 0 <= key < n:
                raise ValueError("Outside WSF raster")
            return struct.unpack(fmt, part(int(base + key * size), size))[0]

        start, length = item(324), item(325)
        if not length:
            continue
        # Decode one LZW strip with libtiff. Never materialise the global raster.
        payload = part(start, length)
        offset = 8 + 2 + 10 * 12 + 4
        header = b"II*\x00\x08\x00\x00\x00" + struct.pack("<H", 10)
        for tag, typ, value in [
            (256, 4, bw),
            (257, 4, bh),
            (258, 3, 16),
            (259, 3, 5),
            (262, 3, 1),
            (273, 4, offset),
            (277, 3, 1),
            (278, 4, bh),
            (279, 4, length),
            (339, 3, 2),
        ]:
            header += struct.pack("<HHII", tag, typ, 1, value)
        with Image.open(io.BytesIO(header + b"\0" * 4 + payload)) as im:
            tile = np.asarray(im, dtype=np.float32)
        mask = keys == key
        grid[mask] = tile[v[mask] % bh, u[mask] % bw] * 0.1
    return validate_grid(grid)


def refresh(kind, force=False):
    if not force and valid_cache(kind):
        return True
    meta = DATA / (kind + "-status.json")
    log = []
    info = dict(date=str(datetime.date.today()), requests=log)
    try:
        grid = {"wsf": wsf, "ghs": ghs}[kind](log)
        path = DATA / (kind + ".npy")
        tmp = path.with_suffix(".tmp.npy")
        np.save(tmp, grid)
        os.replace(tmp, path)
        positive = grid[grid > 0]
        info.update(
            status="ok",
            sha256=digest(path),
            positive=int(positive.size),
            total=int(grid.size),
            percentiles=np.percentile(positive, [0, 10, 50, 90, 100]).round(2).tolist(),
        )
    except (
        OSError,
        ValueError,
        requests.RequestException,
        zipfile.BadZipFile,
        struct.error,
        KeyError,
    ) as exc:
        info.update(status="unavailable", reason=str(exc))
        if valid_cache(kind):
            save(DATA / (kind + "-failure.json"), info)
            return True
    save(meta, info)
    print(
        kind,
        info["status"],
        info.get("reason") or (info["positive"], info["total"], info["percentiles"]),
        sum(x.get("bytes", 0) for x in log),
        flush=True,
    )
    return info["status"] == "ok"


if __name__ == "__main__":
    for kind in ("wsf", "ghs"):
        refresh(kind)
