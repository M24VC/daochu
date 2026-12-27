"""下載縣市分幅 DEM zip（資料集 35430 官方清單連結）。先 HEAD 估量並檢查 D 槽剩餘空間（< 20 GB 即停止）。用法: python fetch_dem.py 分幅_新北市DEM ..."""
import os, sys, csv, zipfile, shutil, requests
import common as C
C.clear_proxy()
H = {"User-Agent": "daochu/0.1"}
rows = {r["圖資名稱"]: r["連結網址"] for r in csv.DictReader(open(os.path.join(C.TER, "reference", "moi20m_list.csv"), encoding="utf-8-sig"))}
names = sys.argv[1:]
tot = 0
for n in names:
    x = requests.head(rows[n], headers=H, timeout=30, allow_redirects=True); sz = int(x.headers.get("content-length", 0)); tot += sz
    print(n, x.status_code, "%.1f MB" % (sz / 1e6))
free = shutil.disk_usage(os.path.dirname(os.path.abspath(__file__))).free / 1e9
print("total %.1f MB, D: free %.1f GB" % (tot / 1e6, free))
if free < 20:
    print("STOP: free < 20 GB"); sys.exit(2)
for n in names:
    d = os.path.join(C.RAW, n); z = d + ".zip"
    if os.path.isdir(d) and os.listdir(d):
        print("have", n); continue
    os.makedirs(d, exist_ok=True)
    with requests.get(rows[n], headers=H, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(z, "wb") as f:
            for ch in r.iter_content(1 << 20): f.write(ch)
    zipfile.ZipFile(z).extractall(d)
    print("done", n, os.path.getsize(z))
