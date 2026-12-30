"""Count distinct occupied cells. Never export addresses or address point geometry."""

from functools import lru_cache
import numpy as np
import shapely as sh
from common import DATA, E, N, FWD, C, read


@lru_cache(maxsize=1)
def sites():
    path = DATA / "address.json"
    if not path.is_file():
        return None
    data = read(path)["rows"]
    # Taiwan is covered by multiple local government releases. Ignore sources
    # outside the region and do not turn duplicate unit records into storeys.
    prefix = "tw/" + C["code"].lower() + "/"
    pts = [
        sh.from_geojson(r["geometry"])
        for r in data
        if any((s.get("dataset") or "").startswith(prefix) for s in r.get("sources") or [])
    ]
    if not pts:
        return None
    x, y = FWD.transform(*sh.get_coordinates(pts).T)
    cells = np.unique(np.floor((np.column_stack([x, y]) - [E, N]) / 2), axis=0)
    return sh.STRtree(sh.points(2 * cells + [E + 1, N + 1]))
