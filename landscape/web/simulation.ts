import type { Point } from './collide'
import {
  Network,
  Path,
  drive,
  aspect,
  dist,
  shift,
  along as roadPoint,
  type Edge,
  type Pose,
  type Gate,
} from './network'

export type Actor = Pose & {
  id: number
  car: boolean
  model: number
  paint: number
  pace: number
  speed: number
  distance: number
  route: Path
  s: number
  dir: number
  wait: number
  delay: number
  gate: number
  braking: boolean
  idle: number
  blend: number
}
const colors = [0xd8e3ec, 0x344458, 0xe8e4db, 0xa13f38, 0x477086, 0xcc994c, 0x4c7164, 0x665879]
const limits = [
  [6, 6, 110],
  [15, 16, 165],
  [26, 30, 220],
]
const dot = (a: Pose, b: Pose) => a.u * b.u + a.v * b.v
const along = (a: Pose, b: Point) => (b.x - a.x) * a.u + (b.y - a.y) * a.v
const side = (a: Pose, b: Point) => Math.abs((b.x - a.x) * a.v - (b.y - a.y) * a.u)
// Separating axes of both oriented vehicle envelopes. People use a disc.
export function conflicts(a: Pose, car: boolean, b: Pose, vehicle: boolean) {
  if (!car && !vehicle) return dist(a, b) < 0.79
  if (!vehicle || !car) {
    const c = car ? a : b,
      p = car ? b : a
    return (
      Math.hypot(Math.max(0, along(c, p) - 2.25, -along(c, p) - 2.25), Math.max(0, side(c, p) - 1.12)) < 0.5
    )
  }
  const c = Math.abs(dot(a, b)),
    s = Math.abs(a.u * b.v - a.v * b.u)
  const l = 2.28 * (1 + c) + 1.14 * s,
    w = 1.14 * (1 + c) + 2.28 * s
  return Math.abs(along(a, b)) < l && Math.abs(along(b, a)) < l && side(a, b) < w && side(b, a) < w
}
function pose(path: Path, s: number, dir: number, car: boolean) {
  const p = path.pose(s, car ? 1.35 : 0.32)
  p.u *= dir
  p.v *= dir
  if (p.grade) p.grade *= dir
  return p
}
function sidewalk(e: Edge) {
  const route = new Path(),
    offset = e.speed ? e.width / 2 + 0.7 : 0
  route.add(roadPoint(e, 0, offset))
  route.span(e, e.length, offset)
  return route
}
const marked = (path: Path, s: number) => !!path.crossing && s >= path.crossing[0] && s <= path.crossing[1]

export class Simulation {
  actors: Actor[] = []
  clock = 0
  private serial = 0
  private spawnAt = 0
  private roads: Edge[] = []
  private crossings: Path[] = []
  private local: Edge[] = []
  private centre = { x: Infinity, y: Infinity }
  private budget = [0, 0, 0]
  private rng: () => number
  map: Network
  constructor(map: Network, random = Math.random) {
    this.map = map
    this.rng = random
  }
  replace(map: Network) {
    this.map = map
    this.centre = { x: Infinity, y: Infinity }
    this.spawnAt = 0
  }
  private seed(car: boolean, eye: Point, visible: (p: Point) => boolean) {
    const rand = this.rng
    if (!this.roads.length) return
    for (let i = 0; i < 22; i++) {
      const close = i < 10 && this.local.length && rand() < 0.83
      const pool = close ? this.local : this.roads
      const e = pool[Math.floor(rand() * pool.length)]
      if (car && (!e.speed || e.width < 2.6 || e.length < 18)) continue
      if (!car && (e.speed > 13 || (e.deck && e.speed))) continue
      const cross = !car && this.crossings.length && rand() < 0.24
      const route = cross
        ? this.crossings[Math.floor(rand() * this.crossings.length)]
        : car
          ? drive(e, rand)
          : sidewalk(e)
      const projection = (eye.x - e.a.x) * e.u + (eye.y - e.a.y) * e.v
      const offset = (car ? 11 : 5) + rand() * (car ? 37 : 16)
      const near = Math.min(
        e.length - (car ? 8 : 2),
        Math.max(car ? 6 : 2, projection + (car || rand() < 0.5 ? -offset : offset)),
      )
      const dir = car || (close && !cross ? near < projection : rand() > 0.5) ? 1 : -1
      const s = cross
        ? dir === 1
          ? 1
          : route.length - 1
        : close
          ? near
          : car
            ? 7 + rand() * (e.length - 15)
            : 1 + rand() * (e.length - 2)
      if (
        s < 0 ||
        s > route.length ||
        (car && (route.length < s + 3 || route.gates.some((g) => g.at < s + 2 && g.exit > s - 4)))
      )
        continue
      const p = pose(route, s, dir, car),
        d = dist(eye, p)
      if (
        d < (car ? 10 : 4) ||
        d > this.budget[2] ||
        visible(p) ||
        this.actors.some((a) => dist(a, p) < (car ? 10 : a.car ? 5 : 2.8))
      )
        continue
      if (car && dist(eye, p) < 13 && along(p, eye) < 0) continue
      if (!this.map.clear(p, car) || !this.map.clear(pose(route, s + dir * (car ? 4 : 1.8), dir, car), car))
        continue
      const model = car ? Math.floor(rand() * 3) : 3 + Math.floor(rand() * 4)
      this.actors.push({
        ...p,
        id: ++this.serial,
        car,
        model,
        route,
        s,
        dir,
        paint: colors[Math.floor(rand() * colors.length)],
        pace: car ? 0.77 + rand() * 0.22 : (model === 6 ? 0.77 : 1.12) + rand() * 0.48,
        speed: 0,
        distance: 0,
        wait: 0,
        delay: 0,
        gate: route.gates.filter((g) => g.exit < s - 4).length,
        braking: false,
        idle: rand() * 3,
        blend: 1,
      })
      return
    }
  }
  private populate(eye: Point, quality: number, visible: (p: Point) => boolean) {
    const [cars, people, range] = limits[quality]
    if (dist(eye, this.centre) > 30 || range !== this.budget[2]) {
      this.centre = { ...eye }
      const amount = this.map.density(eye)
      this.budget = [Math.round(cars * amount), Math.round(people * amount), range]
      this.roads = this.map.roads.filter(
        (e) => e.length > 7 && dist(e.a, eye) < range + e.length && dist(e.b, eye) < range + e.length,
      )
      this.local = this.roads.filter((e) => {
        const t = Math.max(0, Math.min(e.length, (eye.x - e.a.x) * e.u + (eye.y - e.a.y) * e.v))
        return dist(shift(e.a, e.u, e.v, t), eye) < 28
      })
      this.crossings = this.map.stripes.filter((p) => dist(eye, p.points[0]) < range)
    }
    const count = [0, 0]
    this.actors = this.actors.filter((a) => {
      const k = a.car ? 0 : 1,
        d = dist(a, eye)
      if ((d > range + 16 || a.delay > 10 || count[k] >= this.budget[k]) && !visible(a)) return false
      count[k]++
      return true
    })
    for (let k = 0; k < 2; k++)
      for (let i = 0; i < Math.min(5, this.budget[k] - count[k]); i++) this.seed(k === 0, eye, visible)
  }
  private blocked(p: Pose, a: Actor, player?: Pose) {
    if (player && (p.lift ?? 0) < 2 && conflicts(p, a.car, player, false)) return true
    for (const b of this.actors)
      if (a !== b && Math.abs(p.x - b.x) < 6 && Math.abs(p.y - b.y) < 6 && conflicts(p, a.car, b, b.car))
        return true
    return false
  }
  private person(a: Actor, dt: number, player?: Pose) {
    const s = a.s + a.dir * a.pace * dt,
      path = a.route
    if (a.wait > 0) {
      a.wait -= dt
      a.speed = 0
      return
    }
    const p = pose(path, s, a.dir, false)
    if (s < 0 || s > path.length || !this.map.clear(p, false, marked(path, s))) {
      a.dir *= -1
      a.speed = 0
      a.wait = 0.65 + this.rng() * 2
      return
    }
    if (this.blocked(p, a, player)) {
      a.speed = 0
      a.delay += dt
      if (a.delay > 2) {
        a.dir *= -1
        a.wait = 0.5
        a.delay = 0
      }
      return
    }
    Object.assign(a, p)
    a.distance += Math.abs(s - a.s)
    a.s = s
    a.speed = a.pace
    a.delay = 0
    if (!marked(path, s) && this.rng() < dt * 0.023) a.wait = 1 + this.rng() * 3
  }
  private yieldTo(a: Actor, g: Gate) {
    if (g.node.light && aspect(g.node.light, g.axis, this.clock) !== 2) return true
    for (const b of this.actors) {
      if (b === a || !b.car || dist(b, g.node) > 14) continue
      const previous = b.route.gates[b.gate - 1]
      if (previous && dist(previous.node, g.node) < 0.1 && b.s < previous.exit) return true
      const other = b.route.gates[b.gate]
      if (
        other &&
        dist(other.node, g.node) < 0.1 &&
        other.at - b.s < 4 &&
        b.id < a.id &&
        (!g.node.light || aspect(g.node.light, other.axis, this.clock) === 2)
      )
        return true
    }
    return false
  }
  private vehicle(a: Actor, dt: number, player?: Pose) {
    const path = a.route,
      g = path.gates[a.gate],
      left = path.length - a.s
    let limit = path.speedAt(a.s) * a.pace,
      space = left - 0.1
    if (g && g.at - a.s < 26) {
      if (this.yieldTo(a, g)) space = Math.min(space, g.at - a.s)
      if (g.at - a.s < 10) limit = Math.min(limit, g.node.light ? 6 : 3.5)
    }
    if (a.gate && path.gates[a.gate - 1].exit > a.s) limit = Math.min(limit, 5)
    const watch = (b: Point, vehicle: boolean, speed: number) => {
      const ahead = along(a, b)
      if (ahead <= 0 || ahead > 30 || side(a, b) > (vehicle ? 2.28 : 1.65)) return
      space = Math.min(space, ahead - (vehicle ? 6 : 3.65) - Math.max(0, a.speed - speed) * 0.32)
    }
    if (player && (a.lift ?? 0) < 2) watch(player, false, 0)
    for (const b of this.actors) if (b !== a) watch(b, b.car, b.speed)
    limit = Math.min(limit, Math.sqrt(Math.max(0, space * 6)))
    a.braking = limit < a.speed - 0.1 || limit < 0.2
    const v = Math.min(a.speed + dt * 2.7, Math.max(a.speed - dt * 5.4, limit))
    const travel = Math.min(space, v * dt)
    if (travel > 0.00001) {
      const p = pose(path, a.s + travel, 1, true)
      if (this.map.clear(p, true) && !this.blocked(p, a, player)) {
        a.distance += dist(a, p)
        a.s += travel
        a.speed = travel / dt
        a.delay = 0
        Object.assign(a, p)
        if (g && a.s > g.at) a.gate++
        return
      }
    }
    a.speed = 0
    a.braking = true
    if (!g || g.at - a.s > 1 || !g.node.light) a.delay += dt
  }
  step(dt: number, eye: Point, quality: number, visible: (p: Point) => boolean, player?: Pose) {
    this.clock += dt
    if (this.clock >= this.spawnAt) {
      this.populate(eye, quality, visible)
      this.spawnAt = this.clock + 0.28
    }
    for (const a of this.actors) {
      if (a.car) this.vehicle(a, dt, player)
      else {
        this.person(a, dt, player)
        a.blend += ((a.speed > 0 ? 1 : 0) - a.blend) * (1 - Math.exp(-24 * dt))
      }
    }
  }
}
