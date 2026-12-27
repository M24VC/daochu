import * as T from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { height } from './world'

// All scene tiles share one set of meshes per asset/LOD. Keep masked foliage and flat colours separate.
type SetOfMeshes = { parts: T.InstancedMesh[]; n: number; limit: number }
const tree = (id: number) => id >= 6 && id <= 10
const loader = new GLTFLoader()
const white = new T.Color('white'),
  dummy = new T.Object3D(),
  tint = new T.Color()
function pack(root: T.Group, limit: number, level: number) {
  const chunks: T.BufferGeometry[] = [],
    parts: T.InstancedMesh[] = []
  const install = (g: T.BufferGeometry, mat: T.MeshLambertMaterial) => {
    const o = new T.InstancedMesh(g, mat, limit)
    o.instanceMatrix.setUsage(T.DynamicDrawUsage)
    o.castShadow = level < 2
    o.receiveShadow = true
    o.frustumCulled = false
    o.count = 0
    o.visible = false
    o.setColorAt(0, white)
    parts.push(o)
  }
  root.updateMatrixWorld(true)
  root.traverse((o: any) => {
    if (!o.isMesh || o.material.name === 'contact_shadow' || o.material.name === 'plate_bg') return
    const g: T.BufferGeometry = o.geometry.clone().applyMatrix4(o.matrixWorld)
    if (o.material.alphaTest > 0 && o.material.map) {
      const m = new T.MeshLambertMaterial({
        map: o.material.map,
        alphaTest: level === 2 ? 0.34 : 0.28,
        side: T.DoubleSide,
        color: 0xfaf2e8,
      })
      m.emissive.setRGB(0.018, 0.037, 0.012)
      m.emissiveIntensity = 0.73
      install(g, m)
      return
    }
    const light = o.material.color.clone()
    if (o.material.name === 'glass') light.setHex(0x3b535e)
    if (o.material.name === 'paint') light.lerp(new T.Color(0xa7a8a6), 0.37)
    for (const name of Object.keys(g.attributes))
      if (!['position', 'normal'].includes(name)) g.deleteAttribute(name)
    const arr = new Float32Array(g.attributes.position.count * 3)
    for (let i = 0; i < arr.length; i += 3) light.toArray(arr, i)
    g.setAttribute('color', new T.BufferAttribute(arr, 3))
    if (!g.index) g.setIndex(Array.from({ length: arr.length / 3 }, (_, i) => i))
    chunks.push(g)
  })
  if (chunks.length)
    install(
      mergeGeometries(chunks)!,
      new T.MeshLambertMaterial({ vertexColors: true, side: T.DoubleSide }),
    )
  return { parts, n: 0, limit }
}
// 網站可能放在子路徑，不能用根目錄網址。
const shared = new URL('shared/', document.baseURI).href

export class Furniture {
  sets = new Map<number, SetOfMeshes>()
  last = new T.Vector3(1e6, 1e6, 1e6)
  dirty = true
  ready = false
  async open(scene: T.Scene) {
    const { models } = await (await fetch(shared + 'manifest.json')).json()
    // Always face the viewer at middle distance, including overhead, to avoid revealing
    // intersecting cards at oblique angles. Shading follows the sun on a horizontal crown.
    const crown = await new T.TextureLoader().loadAsync(shared + 'crown.webp')
    crown.colorSpace = T.SRGBColorSpace
    const leaf = new T.MeshLambertMaterial({ map: crown, alphaTest: 0.36, side: T.FrontSide })
    const quad = new T.PlaneGeometry(1, 1)
    for (let i = 0; i < 4; i++) quad.attributes.normal.setXYZ(i, 0, 1, 0)
    leaf.onBeforeCompile = (s) => {
      s.vertexShader = s.vertexShader.replace(
        '#include <project_vertex>',
        `
        vec4 mvPosition=modelViewMatrix*instanceMatrix*vec4(0.,0.,0.,1.);
        vec2 axis=normalize(instanceMatrix[0].xz);
        mvPosition.xy+=mat2(axis.x,axis.y,-axis.y,axis.x)*position.xy*length(instanceMatrix[0].xyz);
        gl_Position=projectionMatrix*mvPosition;`,
      )
    }
    const crowns = new T.InstancedMesh(quad, leaf, 28000)
    crowns.count = 0
    crowns.frustumCulled = false
    crowns.instanceMatrix.setUsage(T.DynamicDrawUsage)
    crowns.setColorAt(0, white)
    scene.add(crowns)
    this.sets.set(60, { parts: [crowns], limit: 28000, n: 0 })
    const requests: number[][] = []
    for (const lod of [2, 1, 0]) for (let id = 0; id < models.length; id++) requests.push([id, lod])
    const next = async () => {
      while (requests.length) {
        const [id, lod] = requests.shift()!
        const file = await loader.loadAsync(`${shared}${id}-${lod}.glb`)
        const batch = pack(file.scene, tree(id) ? (lod === 2 ? 15500 : 800) : 340, lod)
        this.sets.set(id * 3 + lod, batch)
        for (const o of batch.parts) scene.add(o)
      }
    }
    await Promise.all(Array.from({ length: 4 }, next))
    this.ready = true
    this.dirty = true
  }
  place(
    id: number,
    lod: number,
    x: number,
    y: number,
    z: number,
    angle: number,
    size: number,
    c: number,
  ) {
    const set = this.sets.get(id * 3 + lod)
    if (!set || set.n >= set.limit) return
    dummy.rotation.y = angle
    dummy.position.set(x, y, z)
    dummy.scale.setScalar(size)
    dummy.updateMatrix()
    if (id === 20) tint.setRGB(0.41 + c * 0.29, 0.38 + c * 0.22, 0.42 + c * 0.32)
    else if (tree(id)) tint.setRGB(1.22 + c * 0.67, 0.87 + c * 0.49, 0.96 + c * 0.47)
    else if ([2, 3, 4, 5, 11].includes(id))
      tint.setHex([0xfffef6, 0xe4f0ff, 0x7794b3, 0x626667, 0xc66459, 0xf3efde][Math.floor(c * 6) % 6])
    else tint.copy(white)
    for (const part of set.parts) {
      part.setMatrixAt(set.n, dummy.matrix)
      part.setColorAt(set.n, tint)
    }
    set.n++
  }
  update(cam: T.Vector3, items: Map<string, any>, hidden?: (x: number, y: number) => boolean) {
    if (!this.ready) return false
    const high = cam.y > 330
    if (!this.dirty && this.last.distanceToSquared(cam) < (high ? 900 : 25)) return false
    this.last.copy(cam)
    this.dirty = false
    for (const set of this.sets.values()) set.n = 0
    const radius = high ? 1140 : 610
    for (const t of items.values()) {
      const x = t.group.position.x,
        n = -t.group.position.z
      if (Math.abs(x + 250 - cam.x) > radius + 250 || Math.abs(n + 250 + cam.z) > radius + 250) continue
      const a = t.trees
      for (let j = 0; j < a.length; j += 5) {
        const X = x + a[j],
          Z = a[j + 2] - n,
          dx = X - cam.x,
          dz = Z - cam.z,
          d = dx * dx + dz * dz
        if (d > radius * radius) continue
        const val = a[j + 4],
          id = val < 0.45 ? 8 : val < 0.9995 ? 9 : 10
        const dist3 = d + (a[j + 1] - cam.y) ** 2
        if (dist3 > 5000 + val * 3600) {
          if ((d > 90000 && val > 0.42) || (d > 230000 && val > 0.16)) continue
          const H = a[j + 3],
            fade = 1 - 0.84 * Math.max(0, (Math.sqrt(d) / radius - 0.67) / 0.33)
          this.place(
            20,
            0,
            X,
            a[j + 1] + H * 0.49 * fade,
            Z,
            Math.sin(H * 55) * 0.84,
            H * (1.09 + 0.17 * val) * fade,
            val,
          )
          continue
        }
        const level = dist3 < 1420 ? 0 : 1
        this.place(
          id,
          level,
          X,
          a[j + 1] + 0.12,
          Z,
          val * 6.283,
          (a[j + 3] + 2.1) / (id === 8 ? 10.3 : id === 9 ? 8 : 8.4),
          val,
        )
      }
      if (high) continue
      for (const [id, u, v, angle, k] of t.decor) {
        const X = x + u,
          N = n + v,
          d = (X - cam.x) ** 2 + (N + cam.z) ** 2
        if (d > (tree(id) ? 185000 : 49000) || hidden?.(X, N)) continue
        const base = height(t.z, u, v)
        if (id >= 12) {
          this.place(6, d < 1600 ? 0 : 2, X, base + 0.34, -N, k, 0.18, k / 251)
          continue
        }
        this.place(
          id,
          d < 1800 ? 0 : d < 7800 ? 1 : 2,
          X,
          base + (tree(id) ? -0.12 : 0.014),
          -N,
          Math.PI / 2 + angle,
          tree(id) ? 0.82 + k / 980 : 1,
          k / 251,
        )
      }
    }
    for (const { parts, n } of this.sets.values())
      for (const part of parts) {
        part.visible = n > 0
        part.count = n
        if (n) {
          part.instanceMatrix.clearUpdateRanges()
          part.instanceMatrix.addUpdateRange(0, n * 16)
          part.instanceMatrix.needsUpdate = true
          const c = part.instanceColor!
          c.clearUpdateRanges()
          c.addUpdateRange(0, n * 3)
          c.needsUpdate = true
        }
      }
    return true
  }
}
