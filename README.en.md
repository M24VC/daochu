# Daochu

Daochu generates a walkable 3D landscape of Taiwan from open data and renders it in the browser. The name is a Mandarin pun: 島處走走 sounds like "walk around everywhere", with "everywhere" spelled using the character for island.

**[Open the demo](https://daochu.m24vc.com)**

[繁體中文](README.md) · English · [日本語](README.ja.md) · [한국어](README.ko.md)

![Overview of the Miaoli sample](docs/images/overview.jpg)

| Street | Fields |
|---|---|
| ![Street](docs/images/street.jpg) | ![Fields](docs/images/fields.jpg) |

## Status

Early development. The repository includes a 5 × 5 km sample around Miaoli City. No other area has been generated yet.

- Terrain, roads, water, railways and building footprints come from open data.
- Most building heights are estimated from regional averages on a grid of about 90 m. Facades, signs, street furniture and vegetation are also estimated and do not show the real appearance.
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

Python scripts merge OpenStreetMap, Overture Maps, ESA WorldCover, WSF 3D and Taiwan's 20 m terrain model into 500 m tiles. Each tile stores footprints, types and seeds instead of meshes. Web workers build the geometry in the browser with three.js, which keeps the 25 km² sample at about 2.6 MB, plus about 6.4 MB of shared models and textures.

A single command that rebuilds everything from raw sources does not exist yet.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) (in Chinese). Issues in English are welcome. When you report a problem, include the coordinates shown on screen.

## License

Code is [MIT](LICENSE). The sample and generated data carry their own terms, listed in [DATA_LICENSES.md](DATA_LICENSES.md).
