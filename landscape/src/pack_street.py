"""Pack the MIT street kit into mesh libraries with two shared WebP maps."""

import json
from pathlib import Path
import shutil
import struct
import sys


def chunk(kind, data):
    data += (b" " if kind == b"JSON" else b"\0") * (-len(data) % 4)
    return struct.pack("<I", len(data)) + kind + data


def pack(src, out):
    manifest = json.loads((src / "street_props.json").read_text("utf8"))
    models = manifest["models"]
    assert len(models) == 45 and all(m["license"] == "MIT" for m in models)
    names = [manifest["textures"][k] for k in ("objects", "signs")]
    for name in names:
        shutil.copyfile(src / name, out / name)
    index = []
    bundles = []
    for m in models:
        assert sorted(l["lod"] for l in m["lods"]) == [0, 1, 2]
        edges = [l["boundsM"] for l in m["lods"]]
        bounds = [[fn(v[j][k] for v in edges) for k in range(3)] for j, fn in enumerate([min, max])]
        index.append(
            dict(
                id=m["id"],
                kind=m["category"],
                anchor=m["placement"],
                solid=m["blocksWalking"],
                distances=m["switchDistancesMeters"],
                bounds=bounds,
                sign=m.get("sign"),
                lamp=bool(m.get("nightEmissive")),
            )
        )
    # Round robin keeps all three levels of an object in one package and balances size.
    for i in range(3):
        doc = dict(
            asset=dict(version="2.0", copyright="M24VC / MIT"),
            scene=0,
            scenes=[{"nodes": []}],
            nodes=[],
            meshes=[],
            bufferViews=[],
            accessors=[],
            materials=[],
            buffers=[{}],
            extensionsUsed=["EXT_texture_webp"],
            extensionsRequired=["EXT_texture_webp"],
        )
        binary = bytearray()
        for j in range(i, len(models), 3):
            for lod in models[j]["lods"]:
                data = (src / lod["path"]).read_bytes()
                sz = struct.unpack_from("<I", data, 12)[0]
                g = json.loads(data[20 : 20 + sz])
                assert len(g["meshes"]) == len(g["nodes"]) == 1
                assert [o["uri"] for o in g["images"]] == names[: len(g["images"])]
                if len(g["images"]) == 2:
                    for k in ["images", "textures", "samplers"]:
                        doc[k] = g[k]
                vb = len(doc["bufferViews"])
                ab = len(doc["accessors"])
                for view in g["bufferViews"]:
                    view["byteOffset"] = len(binary) + view.get("byteOffset", 0)
                    doc["bufferViews"].append(view)
                binary.extend(data[28 + sz :])
                assert len(binary) % 4 == 0
                for accessor in g["accessors"]:
                    accessor["bufferView"] += vb
                    doc["accessors"].append(accessor)
                mesh = g["meshes"][0]
                for part in mesh["primitives"]:
                    part["attributes"] = {k: n + ab for k, n in part["attributes"].items()}
                    part["indices"] += ab
                    material = g["materials"][part["material"]]
                    if material not in doc["materials"]:
                        doc["materials"].append(material)
                    part["material"] = doc["materials"].index(material)
                k = len(doc["nodes"])
                doc["meshes"].append(mesh)
                doc["scenes"][0]["nodes"].append(k)
                doc["nodes"].append(
                    dict(mesh=k, name=f'item_{j}_{lod["lod"]}', extras=dict(item=j, lod=lod["lod"]))
                )
        doc["buffers"][0]["byteLength"] = len(binary)
        body = chunk(b"JSON", json.dumps(doc, separators=(",", ":")).encode()) + chunk(b"BIN\0", binary)
        path = out / f"streetside_{i}.glb"
        path.write_bytes(struct.pack("<4sII", b"glTF", 2, len(body) + 12) + body)
        bundles.append(path.name)
    name = "streetside.json"
    (out / name).write_text(
        json.dumps(
            dict(
                models=index,
                bundles=bundles,
                words=manifest["signOptions"],
                night=manifest["night"],
                license="MIT",
                source="M24VC street kit",
                confidence="estimated",
                pending_survey=True,
            ),
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "utf8",
    )
    sizes = {f: (out / f).stat().st_size for f in [*names, *bundles, name]}
    print(sizes, sum(sizes.values()))
    assert max(sizes.values()) <= 1_000_000 and sum(sizes.values()) <= 3_000_000


if __name__ == "__main__":
    pack(Path(sys.argv[1]), Path(__file__).resolve().parents[1] / "sample/shared")
