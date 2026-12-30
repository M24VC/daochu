"""Read back the published tile data. Geometric checks do not assume source completeness."""

from common import *
import pickle, msgpack, gzip, collections


def audit():
    with open(PREPARED, "rb") as f:
        build, ways, land, water, props, zone, stats = pickle.load(f)
    ids = []
    polys = []
    nan = 0
    layer = OUT / "region"
    invalid = []
    edges = {}
    gaps = 0
    ground = []
    bay_widths = []
    decks = {}
    local_rail = []
    profile = []
    grade_invalid = 0
    import re

    original = {key: p for p, key, *_ in build}
    max_shift = 0
    height_counts = collections.Counter()
    segmented = collections.Counter()
    for col, row in read(layer / "index.json")["tiles"]:
        path = layer / f"{col}-{row}.bin"
        t = msgpack.unpackb(gzip.decompress(path.read_bytes()))
        i, j = t["i"], t["j"]
        z = np.frombuffer(t["z"], dtype="<i2").reshape(101, 101).cumsum(axis=1)
        edges[i, j] = z
        for kind, width, bridge, lanes, xy, *_ in t["ways"]:
            if kind == "rail":
                local_rail.append(
                    sh.LineString(np.reshape(xy, (-1, 2)) * 0.01 + [E + i * S, N + j * S])
                )
        nan += int((~np.isfinite(z)).sum())
        for id, ty, h, lv, seed, how, shared, rings, base, options in t["b"]:
            paths = [np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S] for r in rings]
            p = sh.Polygon(paths[0], paths[1:])
            ids.append(id)
            assert re.fullmatch(
                r"B-" + C["code"] + r"-(?:OSM-[wr]\d+|OVT-[0-9a-f-]{36}|EST-[0-9a-f]{8}-[0-9a-f]{8})(?:-\d+)?", id
            ), id
            max_shift = max(max_shift, p.hausdorff_distance(original[id]))
            height_counts[how] += 1
            if options.get("fronts"):
                assert ty == "town" and p.area > 299.5
                segmented[id.split("-")[2]] += 1
                for idx, count in options["fronts"]:
                    assert idx not in shared
                    bay_widths.extend(
                        [
                            float(
                                np.linalg.norm(paths[0][idx] - paths[0][(idx + 1) % len(paths[0])])
                                / count
                            )
                        ]
                        * count
                    )
            if "piers" in options:
                assert ty == "station"
                piers = [
                    sh.box(x - 0.38, y - 0.38, x + 0.38, y + 0.38)
                    for x, y in np.asarray(options["piers"]) + [E + i * S, N + j * S]
                ]
                ground.append(sh.union_all(piers))
                decks[id] = (p, options, ground[-1])
                assert not p.is_empty
            elif "ground" in options:
                shape = [
                    np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S]
                    for r in options["ground"]
                ]
                start = 0
                pieces = []
                for count in options.get("islands", [len(shape)]):
                    pieces.append(sh.Polygon(shape[start], shape[start + 1 : start + count]))
                    start += count
                foot = sh.union_all(pieces)
                grade_invalid += int(not foot.is_valid)
                ground.append(sh.make_valid(foot))
            else:
                ground.append(p)
            if not p.is_valid:
                invalid.append(id)
                p = sh.make_valid(p)
            polys.append(p)
            nan += int((~np.isfinite(sh.get_coordinates(p))).sum() + int(not np.isfinite(h)))
    for (i, j), z in edges.items():
        if (i + 1, j) in edges:
            gaps += int((z[:, -1] != edges[i + 1, j][:, 0]).sum())
        if (i, j + 1) in edges:
            gaps += int((z[-1] != edges[i, j + 1][0]).sum())
    geom = sh.STRtree(polys)
    overlap = []
    dupes = []
    zoneCount = 0
    for i, p in enumerate(polys):
        if p.intersects(zone):
            zoneCount += 1
        for j in geom.query(p, predicate="intersects"):
            if j <= i:
                continue
            q = polys[j]
            a = p.intersection(q).area
            ratio = a / (p.area + q.area - a)
            if ratio > 0.5:
                dupes.append([ids[i], ids[j], ratio])
            if a > 1:
                overlap.append([ids[i], ids[j], round(a, 3)])
    save(WORK / "overlap.json", overlap)
    hit = collections.defaultdict(set)
    center = collections.defaultdict(set)
    cats = collections.defaultdict(set)
    rows = []
    grows = []
    raw_grade = []
    severe = set()
    at_grade = set()
    rail_grade = set()
    touch = collections.defaultdict(set)
    allrails = sh.union_all(local_rail)
    for id, (outline, opt, piers) in decks.items():
        segments = [
            (key, l.intersection(outline), w)
            for l, k, w, b, _, key in ways
            if k == "rail" and l.intersects(outline)
        ]
        for key, segment, w in segments:
            if segment.length < 0.01:
                continue
            miss = segment.difference(allrails.buffer(0.02)).length
            pier_sep = segment.distance(piers) - w / 2
            assert miss < 0.001 and pier_sep > 0, (key, miss, pier_sep)
            profile.append([id, key, round(segment.length, 3), round(miss, 4), round(pier_sep, 3)])
    save(WORK / "rail-continuity.json", profile)
    for l, k, w, b, _, key in ways:
        if b or w < 2.6:
            continue
        q = l.buffer(w / 2, cap_style=2)
        name = "rail" if k == "rail" else "road"
        for i in geom.query(q, predicate="intersects"):
            p = polys[i]
            a = p.intersection(q).area
            if a <= 0:
                continue
            id = ids[i]
            hit[name].add(id)
            cats[k].add(id)
            cross = p.intersection(l).length
            if cross > 0:
                center[name].add(id)
            rows.append([id, key, k, round(a, 3), round(cross, 3)])
            loss = ground[i].intersection(q).area
            if a > 20:
                severe.add(id)
            if loss > 0:
                touch[name].add(id)
                raw_grade.append(
                    [id, key, k, round(loss, 6), round(ground[i].intersection(l).length, 5)]
                )
            if loss > 20:
                at_grade.add(id)
                grows.append([id, key, k, round(loss, 3)])
                if k == "rail":
                    rail_grade.add(id)
    save(WORK / "verified-conflicts.json", rows)
    save(WORK / "residual20.json", grows)
    save(WORK / "ground-contacts.json", raw_grade)
    assert not grade_invalid and max_shift < 0.01
    assert not bay_widths or (
        min(bay_widths) >= RULES["bayMin"] - 0.01 and max(bay_widths) <= RULES["bayMax"] + 0.01
    )
    assert height_counts == stats["heights"]
    result = dict(
        outer20=len(severe),
        grade20=len(at_grade),
        grade_rail20=len(rail_grade),
        grade_road20=len(at_grade - rail_grade),
        grade_road=len(touch["road"]),
        grade_rail=len(touch["rail"]),
        rail_passages=len(profile),
        piers=len([p for _, opt, _ in decks.values() for p in opt["piers"]]),
        bay_count=len(bay_widths),
        bay_width=[round(min(bay_widths, default=0), 3), round(max(bay_widths, default=0), 3)],
        frontages_by_source=dict(segmented),
        max_roundtrip_m=round(max_shift, 5),
        heights=dict(height_counts),
        tiles=len(edges),
        count=len(ids),
        duplicates=len(ids) - len(set(ids)),
        iou50=len(dupes),
        overlap1=len(overlap),
        nonfinite=nan,
        invalid=invalid,
        seams=gaps,
        restricted=zoneCount,
        road=len(hit["road"]),
        rail=len(hit["rail"]),
        crossRoad=len(center["road"]),
        crossRail=len(center["rail"]),
        byType={k: len(v) for k, v in cats.items()},
    )
    save(WORK / "audit.json", result)
    print(result)
    assert not any([nan, gaps, zoneCount, dupes, len(ids) - len(set(ids))])
    assert len(edges) == (W // S) * (H // S)


if __name__ == "__main__":
    audit()
