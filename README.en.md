# Daochu

Daochu generates a walkable 3D landscape of Taiwan from open data and renders it in the browser. The name is a Mandarin pun: 島處走走 sounds like "walk around everywhere", with "everywhere" spelled using the character for island.

[中文](README.md)

![Overview of the Miaoli sample](docs/images/overview.jpg)

## Status

Early development. The repository includes a 5 × 5 km sample around Miaoli City. No other area has been generated yet.

- Terrain, roads, water, railways and building footprints come from open data.
- Most building heights are estimated from building type. Facades, roofs and vegetation are procedural and do not show the real appearance.
- Do not use it for navigation, surveying or engineering.

## Run it locally

You need Node.js 24. The sample is included, so there is nothing else to download.

```
cd landscape/web
npm ci
npm run dev
```

Open http://127.0.0.1:8871/. Drag to look, use WASD to move, F to fly and Shift to go faster.

## How it works

Python scripts merge OpenStreetMap, Overture Maps, ESA WorldCover and Taiwan's 20 m terrain model into 500 m tiles. Each tile stores footprints, types and seeds instead of meshes. Web workers build the geometry in the browser with three.js, which keeps the 25 km² sample under 2 MB.

A single command that rebuilds everything from raw sources does not exist yet.

## License

Code is [MIT](LICENSE). The sample and generated data carry their own terms, listed in [DATA_LICENSES.md](DATA_LICENSES.md).
