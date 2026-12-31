import * as T from 'three'
import { Grid, type Point } from './collide'
import type { Walking } from './walking'
import {paintLights} from './materials'
import { Fleet } from './fleet'
import { Network, loadTiles, dist,size } from './network'
import { phaseClock } from './roadside'
import { Simulation } from './simulation'

export function startTraffic(
  scene: T.Scene,
  base: string,
  tiles: number[][],
  floor: (x: number, y: number) => number,
  walk: Walking,
  night: T.IUniform<number>,
  fail: (error: unknown) => void,
  prepare: (group: T.Object3D) => Promise<void>,
) {
  const group = new T.Group()
  const fleet = new Fleet(group),
    frustum = new T.Frustum(),
    matrix = new T.Matrix4(),
    ball = new T.Sphere()
  const available = new Set(tiles.map(([i, j]) => `${i}-${j}`))
  let sim: Simulation | undefined,
    key = '',
    ready = false,
    request = 0,
    last = { x: Infinity, y: Infinity }
  fleet
    .load(night, fail, prepare)
    .then(() => {
      scene.add(group)
      ready = true
    })
    .catch(fail)
  function region(x: number, y: number) {
    const i = Math.floor(x / 500),
      j = Math.floor(y / 500),
      next = `${i}-${j}`
    if (next === key) return
    key = next
    const keys: string[] = [],
      token = ++request
    for (let a = i - 1; a <= i + 1; a++)
      for (let b = j - 1; b <= j + 1; b++) if (available.has(`${a}-${b}`)) keys.push(`${a}-${b}`)
    loadTiles(base, keys, fail)
      .then((data) => {
        if (request !== token || !data.length) return
        const net = new Network(data)
        if (sim) sim.replace(net)
        else sim = new Simulation(net)
      })
      .catch(fail)
  }
  function visible(p: Point & { lift?: number }) {
    ball.center.set(p.x, floor(p.x, p.y) + (p.lift ?? 0) + 1, -p.y)
    ball.radius = 6.2
    return frustum.intersectsSphere(ball)
  }
  return {
    stats: () => ({
      ready,
      clock: sim?.clock,
      actors: sim?.actors.map(({ id, x, y, car, speed, model, distance }) => ({
        id,
        x,
        y,
        car,
        speed,
        model,
        distance,
      })),
    }),
    tick(dt: number, cam: T.Camera, q: number, flying: boolean) {
      const eye = { x: cam.position.x, y: -cam.position.z }
      region(eye.x, eye.y)
      if (!ready || !sim) return
      if (dist(last, eye) > 420) {
        sim.actors = []
        walk.layers.delete('traffic')
      }
      last = eye
      cam.updateMatrixWorld()
      frustum.setFromProjectionMatrix(matrix.multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse))
      const player = flying ? undefined : { ...eye, u: 0, v: 1, lift: walk.lift }
      for (let t = dt; t > 0; t -= 0.05) sim.step(Math.min(t, 0.05), eye, q, visible, player)
      // An entirely unavailable model must not become an invisible obstacle.
      for (let i = sim.actors.length - 1; i >= 0; i--)
        if (!fleet.hasModel(sim.actors[i].model)) sim.actors.splice(i, 1)
      const grid = new Grid()
      for (const a of sim.actors) {
        if (dist(a, eye) > 12 || Math.abs((a.lift ?? 0) - walk.lift) > 2) continue
        if(a.car)grid.box(a.x,a.y,size(a.model).half,size(a.model).width,a.u,a.v)
        else grid.add([[a.x, a.y]], 0.38)
      }
      walk.layers.set('traffic', grid)
      paintLights(sim.clock,eye.x,eye.y,q,floor,sim.map.lamps,sim.actors,id=>size(id).half)
      phaseClock.seconds=sim.clock
      fleet.draw(sim.actors, sim.map.legacyLights, sim.clock, eye, floor,(x,y)=>walk.surface(x,y,floor))
    },
  }
}
