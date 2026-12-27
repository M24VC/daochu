from pathlib import Path
import os, sys, json, hashlib, shutil, importlib.util

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
OUT = ROOT / "out"
for p in (WORK / "tmp", OUT, ROOT / "data", WORK / "military_exclusions"):
    p.mkdir(exist_ok=True, parents=True)
for k in ["TEMP", "TMP", "TMPDIR", "CPL_TMPDIR", "XDG_CACHE_HOME"]:
    os.environ[k] = str(WORK / "tmp")
if shutil.disk_usage(ROOT).free < 5 * 1024**3:
    raise RuntimeError("磁碟空間不足 5 GiB")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT.parent / "terrain/src"))
import numpy as np, shapely as sh, terrain_lib as T
from pyproj import Transformer

# Rasterio wheels ship a compatible PROJ database. Do not inherit an unrelated PostGIS installation.
spec = importlib.util.find_spec("rasterio")
if spec and spec.origin:
    proj_data = Path(spec.origin).parent / "proj_data"
    if (proj_data / "proj.db").is_file():
        os.environ["PROJ_DATA"] = os.environ["PROJ_LIB"] = str(proj_data)


C = json.loads((ROOT / "region.json").read_text("utf8"))
CITY = C["city"]
# Resolve the authoritative key on every run, even when region.json was copied from another area.
C["code"] = next(
    t["code"]
    for t in json.loads((ROOT.parent / "config/cities.json").read_text("utf8"))
    if t["id"] == CITY
)
RULES = C["streetRules"]
E, N, E1, N1 = C["bounds"]
W = E1 - E
H = N1 - N
S = C["tile"]
assert W % S == H % S == 0 and S == 500
REG = sh.box(E, N, E1, N1)
FWD = Transformer.from_crs(4326, 3826, always_xy=True)
INV = Transformer.from_crs(3826, 4326, always_xy=True)
BBOX = INV.transform_bounds(E - 30, N - 30, E1 + 30, N1 + 30)
DATA = ROOT / "data" / ("-".join(map(str, [CITY, *C["bounds"], C["release"], C["snapshot"]])))
DATA.mkdir(exist_ok=True)
PRIVATE = WORK / "military_exclusions" / DATA.name
PRIVATE.mkdir(exist_ok=True)
PREPARED = PRIVATE / "prepared.pickle"


def save(p, j):
    p.write_text(json.dumps(j, ensure_ascii=False, indent=2, allow_nan=False), "utf8")


def read(p):
    return json.loads(p.read_text("utf8"))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
