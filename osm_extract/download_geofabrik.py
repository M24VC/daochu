import hashlib
import json
import os
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "GIT_HTTP_PROXY", "GIT_HTTPS_PROXY"):
    os.environ.pop(key, None)
os.environ["NO_PROXY"] = "*"

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "osm_taiwan"
OUT_DIR.mkdir(parents=True, exist_ok=True)
URL = "https://download.geofabrik.de/asia/taiwan/taiwan-latest.osm.pbf"
MD5_URL = URL + ".md5"
UA = "daochu/0.1"
HEADERS = {"User-Agent": UA}
DEST = OUT_DIR / "taiwan-261204.osm.pbf"
PART = OUT_DIR / "taiwan-261204.osm.pbf.part"

with urllib.request.urlopen(urllib.request.Request(MD5_URL, headers=HEADERS), timeout=60) as response:
    md5_text = response.read().decode("ascii").strip()
expected_md5 = md5_text.split()[0].lower()
print("official_md5", expected_md5, flush=True)

req = urllib.request.Request(URL, headers=HEADERS)
md5 = hashlib.md5()
sha256 = hashlib.sha256()
total = 0
with urllib.request.urlopen(req, timeout=180) as response:
    final_url = response.geturl()
    content_length = int(response.headers.get("Content-Length", "0"))
    last_modified = response.headers.get("Last-Modified")
    print("final_url", final_url, flush=True)
    print("content_length", content_length, flush=True)
    with PART.open("wb") as handle:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
            md5.update(chunk)
            sha256.update(chunk)
            total += len(chunk)
            if total % (32 * 1024 * 1024) < len(chunk):
                print("downloaded", total, flush=True)

actual_md5 = md5.hexdigest()
actual_sha256 = sha256.hexdigest()
size_ok = total == content_length
md5_ok = actual_md5 == expected_md5
print("total", total, "size_ok", size_ok, "md5_ok", md5_ok, flush=True)
if not size_ok or not md5_ok:
    raise SystemExit("verification failed; .part retained")

if DEST.exists():
    DEST.unlink()
PART.replace(DEST)
manifest = {
    "source_page": "https://download.geofabrik.de/asia/taiwan.html",
    "download_url": URL,
    "final_url": final_url,
    "downloaded_at_taipei": datetime.now().astimezone().isoformat(),
    "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
    "last_modified": last_modified,
    "file": str(DEST),
    "size_bytes": total,
    "md5": actual_md5,
    "sha256": actual_sha256,
    "official_md5": expected_md5,
    "official_md5_text": md5_text,
    "user_agent": UA,
    "license": "ODbL; (c) OpenStreetMap contributors",
}
manifest_path = OUT_DIR / "download_manifest.json"
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
(OUT_DIR / "taiwan-latest.osm.pbf.md5").write_text(md5_text + "\n", encoding="ascii")
print("saved", DEST, flush=True)
print("sha256", actual_sha256, flush=True)
print("manifest", manifest_path, flush=True)