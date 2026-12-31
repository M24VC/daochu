import * as T from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { Grid } from './collide'
import type { Walking } from './walking'
import { Roadside } from './roadside'
import { retry } from './world'

type Model = {
  bounds: number[][]
  distances: number[]
  solid: boolean
  sign?: { faceMaterial: string; layout: string; uvRect: number[] }
}
type Library = {
  models: Model[]
  bundles: string[]
  words: Record<string, Record<string, number[]>>
  night: { on: [number, number, number] }
}
type Part = { material: T.MeshStandardMaterial; geometry: T.BufferGeometry }
type Tile = { cables?:number[][][]; roadside?: number[][]; group: T.Group; lod: number; streetKit: number[][]; ownerIds: string[] }
type Detail = { distance: (x: number, y: number) => number; data: { hide: string[] } }
const base = new URL('shared/', document.baseURI)
async function resource(path: string) {
  const r = await fetch(new URL(path, base), { signal: AbortSignal.timeout(9000) })
  if (!r.ok) throw Error(`${path} ${r.status}`)
  return r
}
// One request per atlas. Failed optional assets must never block terrain or movement.
function loader() {
  const manager = new T.LoadingManager(),
    cache = new Map<string, Promise<T.Texture>>()
  const textures = new T.TextureLoader()
  textures.load = (url, ok, _, fail) => {
    if (!cache.has(url))
      cache.set(
        url,
        retry(async () => {
          const bitmap = await createImageBitmap(await (await resource(url)).blob(), {
            premultiplyAlpha: 'none',
            colorSpaceConversion: 'none',
          })
          const t = new T.Texture(bitmap)
          t.needsUpdate = true
          return t
        }),
      )
    cache.get(url)!.then(ok, fail)
    return new T.Texture()
  }
  manager.addHandler(/\.webp$/i, textures)
  return new GLTFLoader(manager)
}
const footing = new T.BoxGeometry(),
  cement = new T.MeshLambertMaterial({ color: 0x928e80 })
export class Streetside {
  private road = new Roadside()
  private lib!: Library
  private models = new Map<number, Part[][]>()
  private variants = new Map<string, T.BufferGeometry>()
  private lamps = new Map<T.Material, T.MeshStandardMaterial>()
  private tiles = new Map<
    string,
    { tick:()=>void; tile: Tile; version: number; detail?: Detail; refresh: (p: T.Vector3) => void; dispose: () => void }
  >()
  private last = new T.Vector3(Infinity, 0, 0)
  constructor(private walk: Walking) {
    this.open().catch(console.warn)
  }
  private async open() {
    const lib: Library = await retry(async () => (await resource('streetside.json')).json()),
      glb = loader()
    this.lib = lib
    retry(async ()=>(await resource('roadside_props.json')).json())
      .then(data=>this.road.open(glb,data,lib.words)).catch(console.warn)
    const materials = new Map<string, T.MeshStandardMaterial>()
    await Promise.all(
      lib.bundles
        .map(async (path) => {
          const { scene } = await retry(async () =>
            glb.parseAsync(await (await resource(path)).arrayBuffer(), base.href),
          )
          const missing = new Set<number>()
          for (const node of scene.children) {
            const { item, lod } = node.userData
            const levels = this.models.get(item) ?? [[], [], []]
            this.models.set(item, levels)
            node.traverse((o) => {
              if (!(o instanceof T.Mesh)) return
              const m: T.MeshStandardMaterial = o.material
              if (!m.map) {
                missing.add(item)
                return
              }
              if (!materials.has(m.name)) materials.set(m.name, m)
              levels[lod].push({ geometry: o.geometry, material: materials.get(m.name)! })
            })
          }
          for (const id of missing) this.models.delete(id)
        })
        .map((p) => p.catch(console.warn)),
    )
  }
  private letter(g: T.BufferGeometry, sign: NonNullable<Model['sign']>, word: number) {
    const key = g.uuid + '/' + word
    if (!this.variants.has(key)) {
      const copy = g.clone(),
        uv = copy.attributes.uv,
        [l, b, r, t] = sign.uvRect,
        [x, y, u, v] = Object.values(this.lib.words[sign.layout])[word]
      for (let i = 0; i < uv.count; i++)
        uv.setXY(i, x + ((uv.getX(i) - l) * (u - x)) / (r - l), y + ((uv.getY(i) - b) * (v - y)) / (t - b))
      this.variants.set(key, copy)
    }
    return this.variants.get(key)!
  }
  private install(key: string, tile: Tile, detail?: Detail) {
    const group = new T.Group(),
      hidden = new Set(detail?.data.hide)
    tile.group.add(group)
    const grid = new Grid(),
      origin = tile.group.position,
      draws = new Map<T.Material, { row: number[]; matrix: T.Matrix4; lod: number; g: T.BufferGeometry }[]>()
    const add = (
      material: T.Material,
      row: number[],
      matrix: T.Matrix4,
      lod: number,
      g: T.BufferGeometry,
    ) => {
      if (!draws.has(material)) draws.set(material, [])
      draws.get(material)!.push({ row, matrix, lod, g })
    }
    for (const row of tile.streetKit) {
      const [id, x, y, z, a, scale, lit, , , , word] = row,
        levels = this.models.get(id)
      if (
        !levels ||
        (detail && (hidden.has(tile.ownerIds[row[7]]) || detail.distance(origin.x + x, y - origin.z) < 12))
      )
        continue
      const m = this.lib.models[id],
        matrix = new T.Matrix4()
          .makeRotationY(a)
          .scale(new T.Vector3(scale, scale, scale))
          .setPosition(x, z, -y)
      if (m.solid) {
        const [[l, , b], [r, , t]] = m.bounds,
          c = Math.cos(a),
          s = Math.sin(a),
          u = ((l + r) * scale) / 2,
          v = ((b + t) * scale) / 2
        grid.box(
          origin.x + x + c * u + s * v,
          y - origin.z + s * u - c * v,
          ((r - l) * scale) / 2,
          ((t - b) * scale) / 2,
          c,
          s,
        )
        add(
          cement,
          row,
          matrix
            .clone()
            .multiply(
              new T.Matrix4().makeScale(r - l, 0.1, t - b).setPosition((r + l) / 2, -0.05, (b + t) / 2),
            ),
          -1,
          footing,
        )
      }
      levels.forEach((parts, lod) => {
        for (let { material, geometry } of parts) {
          if (m.sign?.faceMaterial === material.name) {
            geometry = this.letter(geometry, m.sign, word)
            if (lit) {
              if (!this.lamps.has(material)) this.lamps.set(material, material.clone())
              material = this.lamps.get(material)!
            }
          }
          add(material, row, matrix, lod, geometry)
        }
      })
    }
    const batches: T.BatchedMesh[] = [],
      refreshers: ((p: T.Vector3) => void)[] = []
    for (const [mat, list] of draws) {
      const unique = [...new Set(list.map((o) => o.g))]
      const batch = new T.BatchedMesh(
        list.length,
        unique.reduce((n, g) => n + g.attributes.position.count, 0),
        unique.reduce((n, g) => n + g.index!.count, 0),
        mat,
      )
      batch.sortObjects = false
      batch.frustumCulled = false
      batch.receiveShadow = true
      batch.castShadow = mat !== cement
      const ids = new Map(unique.map((g) => [g, batch.addGeometry(g)]))
      for (const { matrix, g } of list) batch.setMatrixAt(batch.addInstance(ids.get(g)!), matrix)
      batches.push(batch)
      group.add(batch)
      refreshers.push((p) => {
        for (let j = 0; j < list.length; j++) {
          const {
              row: [id, x, y, z],
              lod,
            } = list[j],
            [near, far] = this.lib.models[id].distances
          const d = Math.hypot(x + origin.x - p.x, origin.z - y - p.z, z - p.y) / list[j].row[5]
          batch.setVisibleAt(
            j,
            d < Math.max(65, far * 2.5) && (lod < 0 || lod === (d < near ? 0 : d < far ? 1 : 2)),
          )
        }
      })
    }
    const equipment=this.road.install(group,origin,tile.roadside??[],tile.cables??[],(x,y)=>!!detail && detail.distance(x,y)<12)
    this.walk.streetKit(key, grid)
    return {
      tile,
      tick:equipment.tick,
      version: this.models.size + Number(this.road.ready),
      detail,
      refresh: (p: T.Vector3) => { refreshers.forEach((f) => f(p));equipment.refresh(p) },
      dispose: () => {
        equipment.dispose()
        group.removeFromParent()
        this.walk.layers.delete('kit:' + key)
        for (const b of batches) b.dispose()
      },
    }
  }
  update(p: T.Vector3, loaded: Map<string, Tile>, night: number, detail?: Detail) {
    if (!this.models.size) return
    const moved = this.last.distanceToSquared(p) > 1
    if (moved) this.last.copy(p)
    for (const [k, t] of this.tiles)
      if (loaded.get(k) !== t.tile || t.version !== this.models.size + Number(this.road.ready) || t.detail !== detail) {
        t.dispose()
        this.tiles.delete(k)
      }
    for (const [k, t] of loaded) {
      if (t.lod !== 0 || (!t.streetKit.length && !t.roadside?.length)) continue
      if (!this.tiles.has(k)) {
        const data = this.install(k, t, detail)
        data.refresh(p)
        this.tiles.set(k, data)
      } else if (moved) this.tiles.get(k)!.refresh(p)
    }
    for (const m of this.lamps.values()) m.emissive.setRGB(...this.lib.night.on).multiplyScalar(night)
  }
  tick() {
    for (const t of this.tiles.values()) t.tick()
  }
}
