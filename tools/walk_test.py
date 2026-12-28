"""Run with the web dev server on port 8872. Check the TS sweep against independent GEOS polygons."""
import gzip
import json
import math
import random
from pathlib import Path

import msgpack
import shapely as sh
from playwright.sync_api import sync_playwright
from pyproj import Transformer

LAND = Path(__file__).resolve().parents[1] / 'landscape'
DATA = next(d / 'region' for d in [LAND / 'out', LAND / 'sample'] if (d / 'region/index.json').exists())


def fixtures():
    config = json.loads((DATA / 'index.json').read_text(encoding='utf8'))
    e, n, x, y = config['bounds']
    buildings, roads = [], []
    for i, j in config['tiles']:
        tile = msgpack.unpackb(gzip.decompress((DATA / f'{i}-{j}.bin').read_bytes()))

        def points(p):
            return [(i * 500 + a / 100, j * 500 + b / 100) for a, b in zip(p[::2], p[1::2])]

        for row in tile['b']:
            opts = row[9] if len(row) > 9 else {}
            rings = list(map(points, opts.get('ground', [] if opts.get('clear') else row[7])))
            for count in opts.get('islands', [len(rings)] if rings else []):
                buildings.append(sh.make_valid(sh.Polygon(rings[0], rings[1:count])))
                rings = rings[count:]
            for a, b in opts.get('piers', []):
                u, v = i * 500 + a, j * 500 + b
                buildings.append(sh.box(u - .38, v - .38, u + .38, v + .38))
        for kind, width, raised, _, coords, *_ in tile['ways']:
            if not raised and width >= 3 and kind not in ('rail', 'track', 'wall', 'fence'):
                roads.append(sh.LineString(points(coords)))
    return x - e, y - n, sh.STRtree(buildings), roads


TRIAL = '''async ({width, height, starts}) => {
  const {Collision, Grid, radius} = await import('/collide.ts')
  const {unpack} = await import('/world.ts')
  const scene = new Collision(width, height), all = new Grid()
  scene.layers.set('buildings', all)
  const config = await (await fetch('/region/index.json')).json()
  for (const [i, j] of config.tiles) {
    const tile = await unpack(`/region/${i}-${j}.bin`)
    all.buildings(500 * i, 500 * j, tile.b)
  }
  const tracks = starts.map(([x, y, theta], k) => {
    let pos = scene.stand(x, y), hit = false, stuck = false
    const path = [[pos.x, pos.y]]
    for (let i = 0; i < 240; i++) {
      const dt = i % 40 === 0 ? .1 : 1 / 60
      const length = dt * ((i < 120) === (k % 2 === 0) ? 15 : 3)
      const next = scene.move(pos.x, pos.y, Math.cos(theta)*length, Math.sin(theta)*length)
      const moved = Math.hypot(next.x - pos.x, next.y - pos.y)
      if (moved < length - 1e-6) hit = true
      if (moved < 1e-5) {
        // A head-on stop is expected. A trap means no way to back out or slide.
        let escape = false
        for (let j = 0; j < 16; j++) {
          const a = j * Math.PI / 8
          const alt = scene.move(next.x, next.y, .2*Math.cos(a), .2*Math.sin(a))
          if (Math.hypot(alt.x-next.x, alt.y-next.y) >= .1) { escape = true; break }
        }
        if (!escape) stuck = true
      }
      pos = next
      path.push([pos.x, pos.y])
    }
    return {path, hit, stuck}
  })
  const demo = new Collision(100, 100), grid = new Grid()
  demo.layers.set('example', grid)
  const upper = [[1000,1000,3000,1000,3000,3000,1000,3000]]
  const opts = {clear: 3, ground: [[1300,1000,3000,1000,3000,3000,1300,3000],
    [1600,1600,2000,1600,2000,2000,1600,2000]], piers: [[11,12]]}
  grid.buildings(0, 0, [['', '', 9, 3, 0, '', [], upper, 0, opts]])
  grid.add([[40, 1, 40, 60]])
  grid.add([[50, 20]], .15)
  grid.box(60, 20, 1, 2, 0, 1)
  const checks = [demo.move(11, 16, 0, 10).y === 26, demo.move(11, 16, 0, -10).y > 12.6,
    demo.stand(18, 18).x === 18, Math.abs(demo.stand(14, 15).x - 12.71) < .015,
    Math.abs(demo.move(39, 5, 2, 3).y - 8) < .001, demo.move(39, 5, 2, 3).x < 39.711,
    demo.move(49, 20, 2, 0).x < 49.561, demo.move(57, 20, 2, 0).x < 57.711]
  return {tracks, checks, radius}
}'''


def live(browser, buildings):
    """Exercise real spawn, mode, map and form handlers with the same interior point."""
    config = json.loads((DATA / 'index.json').read_text(encoding='utf8'))
    e, n, x, y = config['bounds']
    view = sh.Point(config['views'][0][:2])
    nearby = buildings.query(view, 'dwithin', distance=500)
    candidates = (buildings.geometries[i].representative_point() for i in nearby
                  if buildings.geometries[i].area > 50)
    target = min((p for p in candidates if 0 < p.x < x-e and 0 < p.y < y-n), key=view.distance)
    lon, lat = Transformer.from_crs(3826, 4326, always_xy=True).transform(e+target.x, n+target.y)
    page = browser.new_page(viewport={'width': 800, 'height': 500})
    page.set_default_timeout(30000)
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
    page.goto(f'http://127.0.0.1:8872/?lat={lat}&lon={lon}', wait_until='domcontentloaded')
    page.wait_for_function('window.tw && tw.stats().firstReady && !tw.stats().waiting')

    def stand():
        page.wait_for_function('''([x, y]) => {
          const s = tw.stats()
          return !s.waiting && s.alt < 1.67 && Math.hypot(s.x - x, s.y - y) > .2
        }''', arg=[target.x, target.y])
        s = page.evaluate('tw.stats()')
        pt = sh.Point(s['x'], s['y'])
        assert not s['errors'] and not buildings.query(pt, 'dwithin', distance=.289).size
        return pt

    first = stand()
    inside = [target.x, target.y, 0, 8, -85]
    page.evaluate('(v) => tw.go(v)', inside)
    page.wait_for_function('tw.stats().alt === 8')
    page.evaluate('() => new Promise(done => requestAnimationFrame(() => done()))')
    assert page.evaluate('[tw.stats().x, tw.stats().y]') == inside[:2]
    page.keyboard.press('f')
    assert stand().distance(first) < .03
    page.evaluate('''([u,v]) => {
      const map = document.querySelector('#map'), r = map.getBoundingClientRect()
      map.onclick({clientX:r.left + r.width*u, clientY:r.bottom - r.height*v})
    }''', [target.x/(x-e), target.y/(y-n)])
    assert stand().distance(first) < .03
    page.fill('#ll', f'{lat},{lon}')
    page.locator('form button').click()
    assert stand().distance(first) < .03
    assert not errors, errors
    page.close()
    print('spawn, flight, landing, minimap, coordinates: OK')


def main():
    width, height, buildings, roads = fixtures()
    rng = random.Random(35201)
    starts = []
    for _ in range(10000):
        if len(starts) == 256:
            break
        p = rng.choice(roads).interpolate(rng.random(), normalized=True)
        if 4 < p.x < width - 4 and 4 < p.y < height - 4 and not buildings.query(p, 'dwithin', distance=.3).size:
            starts.append([p.x, p.y, rng.uniform(0, 2 * math.pi)])
    assert len(starts) == 256, "Not enough road samples"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        page = browser.new_page()
        page.goto('http://127.0.0.1:8872/region/index.json', timeout=10000)
        out = page.evaluate(TRIAL, dict(width=width, height=height, starts=starts))
        page.close()
        live(browser, buildings)
        browser.close()
    assert all(out['checks']), out['checks']
    paths = [row['path'] for row in out['tracks']]
    lines = sh.linestrings(paths)
    positions = sh.points([p for path in paths for p in path])
    crossed = buildings.query(lines, 'intersects').shape[1]
    overlap = buildings.query(positions, 'dwithin', distance=out['radius'] - 1e-6).shape[1]
    stopped = sum(t['stuck'] for t in out['tracks'])
    print(f"roads={len(paths)} steps={len(positions)-len(paths)} contacts={sum(t['hit'] for t in out['tracks'])} "
          f"intersections={crossed} disc_overlaps={overlap} stuck={stopped} checks={len(out['checks'])}")
    assert not (crossed or overlap or stopped)


if __name__ == '__main__':
    main()
