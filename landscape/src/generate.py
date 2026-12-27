"""One command, from raw sources to region. Cached HTTP inputs stay under data/."""

from common import *
from build import make
from acquire import overture, rasters
from extras import extra
import time

if __name__ == "__main__":
    start = time.perf_counter()
    for key in list(os.environ):
        if key.lower().endswith("proxy") and "127.0.0.1:9" in os.environ[key]:
            del os.environ[key]
    if "--offline" in sys.argv:
        required = ["building.json", "land_use.json", "cover.npy", "ghs.json"]
        missing = [name for name in required if not (DATA / name).is_file()]
        if missing or "--retry-ghs" in sys.argv:
            raise RuntimeError(f"Offline inputs missing or refresh requested: {missing}")
    for layer in ["buildings/building", "base/land_use"]:
        overture(layer)
    if (
        not (DATA / "cover.npy").exists()
        or not (DATA / "ghs.json").exists()
        or "--retry-ghs" in sys.argv
    ):
        rasters()
    extra()
    runs = []
    for r in range(2 if "--verify" in sys.argv else 1):
        make("--pilot" in sys.argv, True)
        result = read(WORK / ("pilot.json" if "--pilot" in sys.argv else "build.json"))
        runs.append([result["hash"], result["seconds"], result["total"]])
    if len(runs) > 1:
        save(WORK / "repeat.json", runs)
        assert runs[0][0] == runs[1][0]
    if "--pilot" not in sys.argv and C.get("street"):
        from street import street

        street()
    print("elapsed", time.perf_counter() - start)
