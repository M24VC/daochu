"""Refresh the local preview build. Keep older hashed chunks for open tabs."""

from common import *
import subprocess

web = ROOT / "web"
stage = WORK / "preview"
dest = web / "dist"
os.environ["npm_config_cache"] = str(WORK / "npm")
subprocess.run(["node", "node_modules/typescript/bin/tsc", "--noEmit"], cwd=web, check=True)
subprocess.run(
    ["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(stage)], cwd=web, check=True
)
for p in sorted(stage.rglob("*")):
    if not p.is_file() or p.name == "index.html":
        continue
    target = dest / p.relative_to(stage)
    target.parent.mkdir(exist_ok=True, parents=True)
    if not target.exists() or digest(target) != digest(p):
        temp = target.with_suffix(target.suffix + ".next")
        shutil.copyfile(p, temp)
        os.replace(temp, target)
shutil.copyfile(stage / "index.html", dest / "index.next")
os.replace(dest / "index.next", dest / "index.html")
