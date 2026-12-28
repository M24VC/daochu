"""Sample the same two triangles per 5 m square as the near terrain mesh."""

import math


def terrain(z, x, y):
    rows, cols = z.shape
    u = max(0, min(cols - 1, x / 5))
    v = max(0, min(rows - 1, y / 5))
    i, j = min(int(u), cols - 2), min(int(v), rows - 2)
    a, b = u - i, v - j
    if a + b < 1:
        return z[j, i] * (1 - a - b) + a * z[j, i + 1] + b * z[j + 1, i]
    return z[j + 1, i + 1] * (a + b - 1) + (1 - b) * z[j, i + 1] + (1 - a) * z[j + 1, i]


def wall_profile(z, rings, east, north):
    """Heights in grid units. Interior extrema of a wall occur on triangle edges.

    Coordinates are encoded centimetres relative to the owner tile. Use the
    full region grid because the footprint may extend into adjacent tiles.
    """
    for ring in rings:
        x, y = ring[-2:]
        for k in range(0, len(ring), 2):
            u, v = ring[k : k + 2]
            cuts = {0.0}
            for a, b in [(x, u), (y, v), (x + y, u + v)]:
                for t in range((min(a, b) // 500 + 1) * 500, max(a, b), 500):
                    cuts.add((t - a) / (b - a))
            for t in cuts:
                yield terrain(z, east + (x + (u - x) * t) / 100, north + (y + (v - y) * t) / 100)
            x, y = u, v


def finished_grade(z, rings, east, north):
    # The serialized base remains an integer in 5 cm units. A wall can reach
    # higher ground between its corners, not just at its endpoints.
    return math.ceil(max(wall_profile(z, rings, east, north)) - 1e-7)


def bench_sites(z, buildings, lines, water, props, origin, tile_size):
    """Blend local cut and fill toward each footprint before selecting its plinth.

    Work on one continuous DTM, with a hard exclusion for all nodes that can
    affect a road, rail, mapped water or street furniture. No centreline moves.
    """
    import numpy as np
    from scipy.ndimage import gaussian_filter
    from rasterio.features import rasterize
    from affine import Affine
    import shapely as sh

    east, north = origin
    tf = Affine(5, 0, east - 2.5, 0, 5, north - 2.5)
    fixed = [l.buffer(w / 2 + 4, quad_segs=3) for l, k, w, *_ in lines] + [
        p.buffer(4) for p in water
    ]
    protected = (
        rasterize(
            [(p, 1) for p in fixed],
            out_shape=z.shape,
            transform=tf,
            dtype="uint8",
            all_touched=True,
        )
        if fixed
        else np.zeros(z.shape, "uint8")
    )
    for (i, j), items in props.items():
        for _, x, y, *_ in items:
            a, b = int((i * tile_size + x) // 5), int((j * tile_size + y) // 5)
            protected[b : b + 2, a : a + 2] = 1
    sum_z = np.zeros(z.shape, float)
    weights = np.zeros_like(sum_z)
    for p, _, ty, *_ in buildings:
        if ty == "station":
            continue
        x0, y0, x1, y1 = p.bounds
        i0 = max(0, math.floor((x0 - east - 9) / 5))
        i1 = min(z.shape[1], math.ceil((x1 - east + 9) / 5) + 1)
        j0 = max(0, math.floor((y0 - north - 9) / 5))
        j1 = min(z.shape[0], math.ceil((y1 - north + 9) / 5) + 1)
        box = np.s_[j0:j1, i0:i1]
        tile = z[box]
        if np.ptp(tile) < 14 or protected[box].all():
            continue
        X, Y = np.meshgrid(east + np.arange(i0, i1) * 5, north + np.arange(j0, j1) * 5)
        d = sh.distance(p, sh.points(X, Y))
        if not (d < 3.6).any():
            continue
        level = np.median(tile[d < 3.6])
        w = np.clip((9 - d) / 5, 0, 1) ** 2
        weights[box] += w
        sum_z[box] += w * level
    target = sum_z / np.maximum(weights, 1e-8)
    delta = np.clip(target - z, -50, 50) * np.minimum(weights, 1)
    # Avoid introducing sudden full-height cuts against protected surfaces.
    delta[protected != 0] = 0
    delta = 0.64 * delta + 0.36 * gaussian_filter(delta, 0.85)
    delta[(protected != 0) | (weights == 0)] = 0
    return z + np.rint(delta).astype(z.dtype)
