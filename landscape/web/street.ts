import * as T from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { unpack } from './world'
import { cut, plain } from './materials'

// Only manifest-selected scenes, in metres relative to the region origin.
// 網站可能放在子路徑，不能用根目錄網址。
const base = new URL('street/', document.baseURI).href

export async function prepareStreet() {
  const root = new T.Group(),
    data = await (await fetch(base + 'index.json')).json(),
    skip = new Set<string>(data.hide),
    railIDs = new Set<number>(data.rail_ids || [])
  const [a, b, c, d] = data.bound,
    [x, y, h] = data.origin
  const loader = new GLTFLoader(),
    ground = await unpack(base + 'height.bin'),
    z = new Int16Array(ground.z.slice().buffer)
  function sample(u: number, v: number) {
    const i = T.MathUtils.clamp(u - a, 0, c - a - 0.001),
      j = T.MathUtils.clamp(v - b, 0, d - b - 0.001),
      r = i % 1,
      s = j % 1,
      k = Math.floor(i) + Math.floor(j) * ground.w
    return (
      ((1 - r) * ((1 - s) * z[k] + s * z[k + ground.w]) +
        r * ((1 - s) * z[k + 1] + s * z[k + ground.w + 1])) *
      0.02
    )
  }
  function distance(x: number, y: number) {
    return Math.max(a - x, b - y, x - c, y - d)
  }
  // These scenes have no image materials. Bake linear vertex colours and transforms in shared batches.
  let positions: number[] = [],
    colors: number[] = [],
    indices: number[] = []
  function flush() {
    if (!indices.length) return
    const g = new T.BufferGeometry()
    g.setAttribute('position', new T.Float32BufferAttribute(positions, 3))
    g.setAttribute('color', new T.Float32BufferAttribute(colors, 3))
    g.setIndex(indices)
    g.computeVertexNormals()
    const obj = new T.Mesh(g, plain)
    obj.castShadow = true
    obj.receiveShadow = true
    root.add(obj)
    positions = []
    colors = []
    indices = []
  }
  for (const [role, file] of data.files) {
    const { scene } = await loader.loadAsync(base + file)
    scene.position.set(x, h, -y)
    scene.updateMatrixWorld(true)
    for (const obj of scene.children) {
      if (data.ignore[role].includes(obj.name)) continue
      obj.traverse((m: any) => {
        if (!m.isMesh) return
        const g = m.geometry,
          attr = g.attributes,
          p = new T.Vector3(),
          col = new T.Color(),
          start = positions.length / 3
        if (m.material.map) throw Error('Detailed street requires mapped material support')
        for (let i = 0; i < attr.position.count; i++) {
          p.fromBufferAttribute(attr.position, i).applyMatrix4(m.matrixWorld)
          positions.push(p.x, p.y, p.z)
          col.copy(m.material.color)
          if (attr.color) col.multiply(new T.Color().fromBufferAttribute(attr.color, i))
          colors.push(col.r, col.g, col.b)
        }
        if (g.index) for (const v of g.index.array) indices.push(start + v)
        else for (let i = 0; i < attr.position.count; i++) indices.push(start + i)
        if (positions.length > 300000) flush()
      })
    }
    flush()
  }
  // A recessed backing closes gaps in the original roadbed without duplicating its surface.
  for (let j = b; j < d; j += 5)
    for (let i = a; i < c; i += 5) {
      const k = positions.length / 3
      for (const [u, v] of [
        [i, j],
        [i + 5, j],
        [i, j + 5],
        [i + 5, j + 5],
      ]) {
        // Keep the backing below adjacent ground as well, even when an overpass crosses a rail tile.
        let below = sample(u, v)
        for (const di of [-4, 0, 4])
          for (const dj of [-4, 0, 4]) below = Math.min(below, sample(u + di, v + dj))
        positions.push(u, below - 1.25, -v)
        colors.push(0.19, 0.19, 0.17)
      }
      indices.push(k, k + 1, k + 2, k + 1, k + 3, k + 2)
    }
  flush()
  function apply(t: any, on: boolean) {
    const { group } = t,
      X = group.position.x,
      Y = -group.position.z
    if (X > c + 100 || X + 600 < a || Y > d + 100 || Y + 600 < b) return
    group.children.forEach((o: any) => {
      if (o.isPoints) {
        const g = o.geometry,
          p = g.attributes.position,
          idx = []
        for (let i = 0; i < p.count; i++)
          if (!on || distance(p.getX(i) + X, Y - p.getZ(i)) > 0) idx.push(i)
        g.setIndex(idx)
        return
      }
      if (!o.isMesh || o.isInstancedMesh) return
      const g = o.geometry,
        u = o.userData
      if (u.rail && !railIDs.size) return
      if (u.ground) {
        const p = g.attributes.position
        for (let k = 0; k < p.count; k++) {
          const i = p.getX(k) + X,
            j = -p.getZ(k) + Y,
            delta = distance(i, j)
          p.setY(
            k,
            on && delta < 12
              ? T.MathUtils.lerp(sample(i, j), t.z[k], T.MathUtils.smoothstep(delta, 0, 12))
              : t.z[k],
          )
        }
        p.needsUpdate = true
        g.computeVertexNormals()
        return
      }
      if (!u.full) u.full = g.index
      if (!on) {
        g.setIndex(u.full)
        return
      }
      if (u.filtered) {
        g.setIndex(u.filtered)
        return
      }
      const idx = [],
        arr = u.full.array,
        ps = g.attributes.position
      for (let i = 0; i < arr.length; i += 3) {
        const k = arr[i]
        const inside = distance(ps.getX(k) + X, Y - ps.getZ(k)) < 0
        if (u.ids ? skip.has(u.meta[u.ids[k]][0]) : inside && (!u.rail || railIDs.has(u.rail[k] >>> 0)))
          continue
        idx.push(k, arr[i + 1], arr[i + 2])
      }
      g.setIndex(idx)
      u.filtered = g.index
    })
  }
  function toggle(on: boolean) {
    root.visible = on
    cut.value.set(...((on ? [a, b, c, d] : [0, 0, -1, -1]) as [number, number, number, number]))
  }
  return { root, data, apply, toggle, sample, distance }
}
